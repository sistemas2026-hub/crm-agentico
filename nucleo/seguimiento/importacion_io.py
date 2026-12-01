# -*- coding: utf-8 -*-
"""
================================================================================
 IMPORTACION -- LOS EFECTOS  (lo unico de esta funcion que sale del proceso)
================================================================================

'importacion.py' decide y no toca nada. Este modulo hace: habla con el sistema
del ISP, escribe casos en el CRM, y aplica lo que aquel decidio.

La separacion no es estetica. Las decisiones -- que entra, a quien le toca,
como se clasifica la autoria-- son las que hay que poder probar en todos sus
caminos de fallo, y probarlas es barato solo mientras no haya red ni base de
por medio. Del otro lado quedan las llamadas, que se prueban distinto y se
rompen por otros motivos.

QUIEN CONSUME ESTO
------------------
'cli/importar_tickets.py' (una persona, a mano) y el reloj del motor (cada
hora, cuando se encienda). Los dos llaman a las MISMAS funciones: un camino
manual que se parece al automatico es un camino manual que miente el dia que
hay que usarlo.

NADA DE ESTO ESCRIBE EN WISPHUB
-------------------------------
Contra el proveedor, solo GET. Responder y cerrar viven en operativo.py y esta
fase no los toca.
================================================================================
"""

from __future__ import annotations

from datetime import datetime, timezone

from nucleo.herramientas import http as ejecutor_http
from nucleo.observabilidad.registro import id_interno, ref_sesion, registrar
from nucleo.persistencia import db as persistencia
from nucleo.seguimiento import importacion as imp

# El nombre de la herramienta de listado SI puede vivir aca: es del catalogo
# generico, no de una empresa. El proveedor y la cuenta con la que firma no --
# esos salen de 'config.importacion_tickets' (ver ARQUITECTURA.md: el nucleo no
# conoce a ningun cliente, y tests/test_nucleo_sin_tenants.py lo comprueba).
HERRAMIENTA_LISTADO = "listar_tickets_recientes"

# TODAS las herramientas del catalogo que este modulo busca por nombre.
#
# Existe para que el reloj pueda decir ANTES de correr si el tenant tiene lo
# que hace falta -- las herramientas en el catalogo y sus credenciales
# resolubles -- sin repetir la lista en otro archivo. Guarda contra la deriva:
# tests/test_reloj.py relee este mismo modulo, junta cada nombre que se le pide
# a _herramienta, y exige que todos esten declarados aca abajo.
HERRAMIENTAS = frozenset({
    HERRAMIENTA_LISTADO,
    "consultar_ticket_por_id",
    "consultar_tickets_conocidos",
    "consultar_casos_externos",
    "importar_caso_externo",
    "reconciliar_caso_externo",
    "sincronizar_respuestas_externas",
    # Agregada el 26/09/2026. El modulo ya la usaba por nombre desde f90d3ec
    # --linea 439, _herramienta(config, "fijar_nombre_cliente_externo")-- y no
    # estaba declarada aca, que es justo la deriva que esta lista existe para
    # evitar. La guarda de tests/test_reloj.py lo venia diciendo en rojo; lo
    # que faltaba era correrla.
    "fijar_nombre_cliente_externo",
})


def _puerta(tenant, herramienta, actor: str = ""):
    """
    La frontera de acciones externas  --  paso 10.14A.

    Las tres funciones de este modulo que ESCRIBEN en el CRM ('aplicar',
    'aplicar_reconciliacion', 'sincronizar_respuestas') pasan por aqui. Con
    'actor' entran por la puerta humana --alguien corrio el CLI y la accion
    queda atribuida--; sin actor, por la autonoma, que es como llegan desde el
    reloj, y entonces consultan el interruptor.

    El import va adentro para no atar este modulo a la cadena
    frontera -> interruptor -> persistencia en las pruebas que corren sin base.
    """
    from nucleo.seguridad import frontera

    #  'herramienta' puede llegar como objeto del catalogo o como nombre. Con
    #  el objeto se puede leer 'efecto_externo'; con el nombre no, y entonces
    #  se cae al default externo -- que es el lado conservador.
    nombre = getattr(herramienta, "nombre", herramienta)
    externo = (frontera.efecto_externo(herramienta)
               if hasattr(herramienta, "nombre") else True)
    return frontera.puerta(tenant, nombre, actor=actor,
                           evidencia="importacion", origen="importacion",
                           efecto_externo=externo)


def _herramienta(config, nombre):
    return next((h for h in config.herramientas if h.nombre == nombre), None)


# Los codigos de estado son del proveedor y viven en la config del tenant, no
# aca -- salvo esta tabla, que es la traduccion entre la etiqueta que el
# proveedor DEVUELVE y el codigo que ACEPTA como filtro. Son dos vocabularios
# distintos para el mismo campo: '?estado=Nuevo' devuelve cero sin error.
# Verificado el 09/09/2026: 1=Nuevo (102), 2=En Progreso (9), 4=Cerrado (936),
# y 102+9+936 = 1.047 = el total sin filtro.
CODIGO_DE_ESTADO = {"nuevo": 1, "en progreso": 2, "cerrado": 4}


def listar_tickets(config, tenant, desde, hasta, tope=5000) -> list[dict]:
    """
    Los tickets de la ventana. Si hay estados permitidos, UNA PETICION POR
    ESTADO y el filtro va en el servidor.

    Una peticion por estado y no una sola con los dos valores: probado el
    09/09/2026, '?estado=1&estado=2' NO los une -- se queda con el ultimo y
    devuelve 9 en vez de 111. Mandar la lista habria importado un solo estado
    en silencio, que es la peor forma de fallar.

    Filtrar en el servidor no es una optimizacion menor: en el piloto son 111
    tickets traidos en vez de 1.047, y los 936 cerrados no viajan siquiera.
    """
    herr = _herramienta(config, HERRAMIENTA_LISTADO)
    if herr is None:
        raise SystemExit(
            f"Falta la herramienta '{HERRAMIENTA_LISTADO}' en la config de "
            f"'{tenant}'. Esta en tenants/{tenant}.config.yaml -- si la config "
            f"vigente sale de la base, cargala con cli/cargar_config.py o corre "
            f"esto con --config-yaml.")

    estados = config.importacion_tickets.estados_descubrimiento
    codigos = [CODIGO_DE_ESTADO.get(imp.normalizar(e)) for e in estados]
    sin_traducir = [e for e, c in zip(estados, codigos) if c is None]
    if sin_traducir:
        # Fail-closed: un estado que no se sabe traducir no se pide "por las
        # dudas sin filtro" -- eso traeria los 936 cerrados.
        raise SystemExit(
            f"No se como pedirle al proveedor los estados {sin_traducir}. "
            f"Conocidos: {sorted(CODIGO_DE_ESTADO)}.")
    # Sin estados configurados no se pide nada: no hay ningun ticket que pueda
    # pasar el filtro, asi que traerlos seria trafico para descartarlo entero.
    if not codigos:
        return []

    filas = []
    for codigo in codigos:
        offset = 0
        while len(filas) < tope:
            datos = ejecutor_http.ejecutar(
                herr, {"fecha_creacion_0": desde, "fecha_creacion_1": hasta,
                       "estado": codigo, "limit": 100, "offset": offset},
                tenant, variables_tenant=config.variables_tenant)
            pagina = datos.get("results") if isinstance(datos, dict) else None
            if not pagina:
                break
            filas.extend(pagina)
            if not (isinstance(datos, dict) and datos.get("next")):
                break
            offset += 100
    return filas


def listar_abiertos(config, tenant, ahora=None) -> list[dict]:
    """
    TODOS los tickets abiertos del proveedor de los ultimos
    'conciliar_meses', tramo por tramo y de a una consulta (20/10/2026).

    Sin fechas, el proveedor devuelve solo el ultimo mes: medido ese dia, 226
    de 788 abiertos, el mas viejo el 94433. Por eso los tramos.

    ENTERA O NADA: si un tramo falla, la excepcion sale. Una lista a medias
    haria sospechosos a cientos de casos que siguen abiertos alla.
    """
    conf = config.importacion_tickets
    filas, vistos = [], set()
    for desde, hasta in imp.tramos_de_conciliacion(conf.conciliar_meses, ahora):
        for t in listar_tickets(config, tenant, desde, hasta):
            tid = str(t.get("id_ticket") or "")
            if tid and tid not in vistos:
                vistos.add(tid)
                filas.append(t)
    return filas


class SinHerramienta(LookupError, RuntimeError):
    """La empresa no declara la herramienta. Es RuntimeError para quien ya lo
    capturaba asi, y LookupError para quien distingue "no configurado" de "el
    ISP no contesto" (avisos.hecho_del_ticket)."""


def leer_ticket(config, tenant, id_ticket) -> dict:
    """
    Un ticket suelto, para reconciliar uno que salio de la ventana.

    Va contra 'consultar_ticket_por_id' y NO contra 'consultar_ticket', que se
    le parece y no sirve: esa apunta a '/api/tickets/' sin marcador, asi que
    devuelve el listado entero. Como el listado tambien es un dict no vacio, la
    reconciliacion lo daba por leido y proponia vaciar 'external_status'.
    """
    herr = _herramienta(config, "consultar_ticket_por_id")
    if herr is None:
        raise SinHerramienta(
            "falta 'consultar_ticket_por_id' en el catalogo: sin ella no se "
            "puede leer un ticket por su numero")
    return ejecutor_http.ejecutar(
        herr, {"id_ticket": str(id_ticket)}, tenant,
        variables_tenant=config.variables_tenant)


def resolver_servicios(config, tenant):
    """
    {id_servicio: ficha} para una lista de servicios UNICOS.

    Reusa la misma eleccion de herramienta que la pantalla del ticket
    (_ficha_cliente en api.py): la que declara el filtro por 'id_servicio'.
    Elegir "la primera que apunte a /api/clientes/" devolveria el primer
    cliente de la empresa con aspecto de respuesta correcta.
    """
    herr = next((h for h in config.herramientas
                 if h.tipo == "http" and "id_servicio" in (h.filtros_verificados or {})),
                None)

    def resolver(ids):
        salida = {}
        if herr is None:
            return salida
        for sid in ids:
            try:
                datos = ejecutor_http.ejecutar(
                    herr, {"id_servicio": str(sid)}, tenant,
                    variables_tenant=config.variables_tenant)
                fila = (datos.get("results") or [None])[0] \
                    if isinstance(datos, dict) else None
                if isinstance(fila, dict):
                    # Solo lo que el importador necesita. La fila cruda trae 54
                    # campos, incluidas cuatro contraseñas y el GPS del
                    # domicilio: nada de eso tiene por que salir de aca.
                    #
                    # 'nombre' SI sale, y es el unico dato personal de los
                    # cuatro. Entra porque el tablero del Supervisor no tiene
                    # otra forma de nombrar al cliente: 'Case.account' es la
                    # via del CRM y la tabla 'accounts' esta vacia -- no
                    # desenlazada, vacia-- asi que los 177 casos importados
                    # mostraban "No disponible en la fuente" (medido el
                    # 25/09/2026). La llamada ya se hacia y la respuesta ya
                    # traia el nombre; lo unico que pasaba es que se tiraba.
                    #
                    # Los otros tres datos personales de la misma fila
                    # --cedula, telefono, direccion-- NO entran. Nombrar a
                    # quien espera una decision es lo que hace falta para
                    # decidir; su cedula no.
                    salida[str(sid)] = {"sn_onu": fila.get("sn_onu") or "",
                                        "usuario": fila.get("usuario") or "",
                                        "estado": fila.get("estado") or "",
                                        "nombre": fila.get("nombre") or ""}
            except Exception as e:                          # noqa: BLE001
                # El id de servicio del ISP identifica a un cliente y es secuencial (se enumera): HMAC, no hash plano.
                registrar("importacion", "no se pudo resolver un servicio",
                          servicio=ref_sesion(sid), error=e)
        return salida

    return resolver


def contacto_del_servicio(config, tenant: str, servicio: str, *,
                          con_estado: bool = False) -> dict | None:
    """
    Nombre y telefono CRUDO del titular de un servicio, para un aviso
    proactivo (30/10/2026, PRD §8.17). None si el servicio no existe; lanza si
    el ISP no contesta (quien llama decide si reintenta).

    Es la otra mitad de lo que resolver_servicios deja afuera a proposito: el
    telefono. Sale para UNA cosa -- saber a que movil mandar el aviso -- y por
    eso no pasa por el importador ni por ninguna fila: lo usa
    nucleo/seguimiento/avisos.py en memoria y lo descarta. El campo es el que
    la empresa declara como su identidad (autenticacion.campo_identidad).
    """
    #  De LECTURA: el catalogo tambien declara el filtro en una que escribe
    #  ('actualizar_sn_onu', PUT). La frontera la frenaria igual; aca ni se elige.
    herr = next((h for h in config.herramientas
                 if h.tipo == "http" and getattr(h, "metodo", "GET") == "GET"
                 and getattr(h, "solo_lectura", False)
                 and "id_servicio" in (h.filtros_verificados or {})),
                None)
    if herr is None:
        return None
    datos = ejecutor_http.ejecutar(herr, {"id_servicio": str(servicio)}, tenant,
                                   variables_tenant=config.variables_tenant)
    fila = (datos.get("results") or [None])[0] if isinstance(datos, dict) else None
    #  Que la fila sea LA pedida: un filtro que el ISP ignora devuelve el primer
    #  cliente de la empresa con aspecto de respuesta correcta, y el aviso le
    #  llegaria a otra persona sin nadie en el medio (auditorias, 30/10/2026).
    if not isinstance(fila, dict) or str(fila.get("id_servicio") or "") != str(servicio):
        return None
    contacto = {"nombre": fila.get("nombre") or "",
                "telefono": fila.get(config.autenticacion.campo_identidad) or ""}
    if con_estado:
        #  El recordatorio a suspendidos (01/12/2026) mira el estado EN VIVO
        #  antes de escribir: el padron tiene horas, y a quien reactivaron
        #  esta mañana no se le dice "su servicio esta suspendido".
        contacto["estado"] = str(fila.get("estado") or "")
    return contacto


def ticket_para_aviso(config, tenant: str, numero: str) -> dict | None:
    """
    {servicio, asunto} de un ticket del ISP, para confirmar el hecho de un
    aviso (avisos.hecho_del_ticket). None si el ISP devolvio otro ticket o
    ninguno. LookupError si la empresa no declara como leer un ticket.
    La descripcion -- texto libre -- no sale de aca.
    """
    t = leer_ticket(config, tenant, numero)
    if not isinstance(t, dict) or str(t.get("id_ticket") or "") != str(numero):
        return None
    servicio = t.get("servicio") if isinstance(t.get("servicio"), dict) else {}
    return {"servicio": str(servicio.get("id_servicio") or ""), "asunto": t.get("asunto") or ""}


def casos_de_este_proveedor(config, tenant: str) -> list[dict]:
    """Los casos con referencia externa, para reconciliar. Por la API, no por SQL."""
    herr = _herramienta(config, "consultar_casos_externos")
    if herr is None:
        raise SystemExit("falta 'consultar_casos_externos' en el catalogo")
    casos, desde = [], 0
    while True:
        r = ejecutor_http.ejecutar(
            herr, {"provider": config.importacion_tickets.proveedor,
                   "limit": 200, "offset": desde},
            tenant, variables_tenant=config.variables_tenant)
        if not isinstance(r, dict):
            break
        casos.extend(r.get("casos") or [])
        desde = r.get("next_offset")
        if not desde:
            break
    return casos


def tickets_conocidos(config, tenant: str, ids: list[str]) -> tuple[set, set]:
    """
    De estos tickets: cuales ya tienen caso, y cuales los abrio Dexter.

    Le pregunta al CRM en vez de leer sus tablas. No es una vuelta larga: el
    motor NO PUEDE leerlas -- corre con su propio usuario de base desde el
    incidente del 18/08/2026, en que compartia credencial con Django. El
    primer dry-run en produccion lo encontro asi:

        psycopg.errors.InsufficientPrivilege:
        permission denied for table solicitudes_solicitudservicio

    La salida no era un GRANT. Habria deshecho esa separacion de credenciales
    y habria atado 'nucleo/' al esquema interno de otra app: el dia que
    'solicitudes' renombre una columna, se rompe el importador y nadie sabe por
    que. Ahora Django contesta pertenencia y por dentro cambia lo que quiera.

    Devuelve (con_caso, registrados_por_dexter). La segunda UNE lo que dice el
    CRM con 'conversations.ticket_operativo', que si es del dominio del motor.
    Las dos fuentes hacen falta: mirar una sola es el error que ya se cometio
    en la auditoria, y clasifico como externos dos tickets nuestros.
    """
    con_caso: set = set()
    del_crm: set = set()

    herr = _herramienta(config, "consultar_tickets_conocidos")
    if herr is not None and ids:
        # En tandas: el endpoint acepta hasta 500 ids por consulta y la URL no
        # puede crecer sin limite.
        # Tandas de 150 contra un tope de servidor de 200: el margen deja
        # lugar por si algun dia los ids del proveedor son mas largos.
        for arranque in range(0, len(ids), 150):
            tanda = ids[arranque:arranque + 150]
            try:
                r = ejecutor_http.ejecutar(
                    herr, {"provider": config.importacion_tickets.proveedor,
                           "ids": ",".join(tanda)},
                    tenant, variables_tenant=config.variables_tenant)
                if isinstance(r, dict):
                    con_caso |= {str(x) for x in (r.get("con_caso") or [])}
                    del_crm |= {str(x) for x in (r.get("creados_por_dexter") or [])}
            except Exception as e:                          # noqa: BLE001
                # Es un fallo GLOBAL, no de un ticket: sin saber que ya existe
                # se crearia de nuevo todo. Que reviente aca es lo correcto.
                raise RuntimeError(
                    f"no se pudo consultar los tickets conocidos: "
                    f"{type(e).__name__}") from e

    # La otra fuente de autoria, esta si del dominio del motor.
    #
    # AISLAMIENTO: esta consulta leia las conversaciones de TODAS las empresas.
    #
    # 'motor_user' tiene BYPASSRLS y lo necesita para UNA consulta -- la que
    # averigua a que organizacion pertenece el tenant, antes de poder fijar
    # cual. 'sesion()' baja a 'app_backend' en la linea siguiente, asi que esa
    # ventana dura una consulta. Una conexion CRUDA, como habia aca, se queda
    # arriba con el privilegio puesto.
    #
    # Y este conjunto decide AUTORIA: si el numero de ticket esta adentro, el
    # importador concluye "lo abrio Dexter" y lo persiste en
    # 'Case.external_created_by_type'. Con dos ISP en la misma base, el ticket
    # 92100 de la empresa B haria que el 92100 de la empresa A se marcara como
    # abierto por Dexter cuando lo abrio una persona.
    #
    # DOS CAPAS, a proposito:
    #   'sesion()'            baja de rol y fija el tenant, asi que la politica
    #                         'organization_id = asistente.org_actual()' acota
    #                         la consulta sola. Es fail-closed: sin contexto,
    #                         org_actual() devuelve NULL y no iguala ninguna fila.
    #   el WHERE explicito    no confia en que la politica siga ahi. Si alguien
    #                         la desactiva, o si esta consulta termina algun dia
    #                         corriendo bajo un rol que la evade, el filtro sigue.
    #                         RLS es la defensa de fondo, no el unico filtro.
    from nucleo.persistencia.db import sesion

    with sesion(tenant) as (cur, org):
        cur.execute("select trim(ticket_operativo) as t "
                    "from asistente.conversations "
                    "where organization_id = %s "
                    "  and coalesce(trim(ticket_operativo),'') <> ''",
                    (org,))
        conv = {str(f["t"]).strip() for f in cur.fetchall()}

    registrar("registro", "tickets de Dexter", en_conversaciones=len(conv),
              en_solicitudes=len(del_crm), con_caso=len(con_caso))
    return con_caso, conv | del_crm


# =============================================================================
#  APLICAR  --  la unica parte que escribe, y solo con --aplicar
# =============================================================================

def _cuerpo_de(v, config) -> dict:
    """
    Lo que se le manda al CRM por un candidato. Ni un campo mas.

    'name' lleva el asunto del proveedor tal cual: es lo que quien atiende
    reconoce en la cola, y traducirlo lo desalinearia de WispHub. La
    descripcion NO copia la del ticket -- ese campo es texto libre de un
    operador y ya se sabe que trae PII embebida (PRD 7.4); lo que se guarda es
    la referencia para ir a buscarla.
    """
    proveedor = config.importacion_tickets.proveedor
    partes = [f"Importado de {proveedor}, ticket #{v.external_ticket_id}.",
              f"Servicio {v.external_service_id}." if v.external_service_id else "",
              f"Abierto por {v.external_created_by}." if v.external_created_by else ""]
    if v.identidad_es_placeholder:
        partes.append("Cuelga del registro de instalaciones: el cliente todavia "
                      "no existe como tal.")
    # La prioridad que le puso el proveedor va COMO TEXTO, no como prioridad del
    # caso. El ticket que destapo esto decia 'Alta' y el caso nacio 'Normal':
    # el dato estaba y lo ignorabamos. Ponerlo a la vista evita que alguien lea
    # ese 'Normal' como un juicio de Dexter -- hoy no lo es, es una constante de
    # configuracion. Cuando Dexter calcule prioridad de verdad, esta linea
    # servira ademas para comparar los dos criterios.
    if v.prioridad_proveedor:
        partes.append(f"Prioridad en {proveedor}: {v.prioridad_proveedor}.")

    # Lo que escribio quien abrio el ticket, al final y separado de la
    # referencia: arriba queda lo que este sistema sabe con certeza, abajo el
    # texto libre del otro lado.
    referencia = " ".join(x for x in partes if x)
    descripcion = f"{referencia}\n\n{v.descripcion}".strip() if v.descripcion \
        else referencia

    return {
        "provider": proveedor,
        "external_ticket_id": v.external_ticket_id,
        "external_service_id": v.external_service_id,
        "external_status": v.external_status,
        "external_status_at": None,
        "external_created_by": v.external_created_by,
        "external_created_by_type": v.external_created_by_type,
        # Quien es el cliente, no quien abrio el ticket: los dos campos suenan
        # parecido y dicen cosas distintas. 'external_created_by' es una cuenta
        # del ISP (ocho en 1.162 tickets medidos, una de ellas la de la API
        # compartida); esto es la persona del servicio.
        "external_client_name": v.cliente_nombre,
        "external_fetched_at": datetime.now(timezone.utc).isoformat(),
        #  EL AREA, Y NO SOLO EL RESPONSABLE  --  16/10/2026
        #  --------------------------------------------------
        #  'v.area' sale de 'destinos[departamento|asunto].area' y hasta hoy
        #  solo servia para ELEGIR a quien se le asigna. El caso del otro lado
        #  guardaba la persona y no el area, asi que el area habia que
        #  deducirla de vuelta desde el responsable -- y esa deduccion es falsa
        #  en cuanto un ticket se asigna a alguien de otra area.
        #
        #  MEDIDO en produccion: el Supervisor NOC leia y proponia sobre
        #  tickets de cartera y de ventas, porque estaban asignados a tecnicos.
        #  El dato correcto siempre estuvo aca; faltaba mandarlo.
        "area": v.area,
        "assigned_to": v.responsable,
        "priority": v.prioridad or "Normal",
        # El estado que le corresponde por el que tiene alla, no un fijo.
        "status": imp.estado_inicial(v.external_status),
        "name": (v.asunto or "Ticket importado")[:64],
        "description": descripcion,
    }


def aplicar(config, tenant, veredictos, actor: str = "") -> dict:
    """
    Crea los casos de los candidatos. Un fallo por ticket no corta el lote.

    La idempotencia NO la pone este bucle: la pone
    UNIQUE(org, provider, external_ticket_id) del otro lado. Aca se puede
    reintentar sin miedo porque el writer devuelve 'created=false' y el caso
    que ya estaba, sin tocarle nada.
    """
    herr = _herramienta(config, "importar_caso_externo")
    if herr is None:
        raise SystemExit("falta 'importar_caso_externo' en el catalogo")

    resumen = {"creados": 0, "ya_estaban": 0, "fallidos": 0, "ids": []}
    for v in veredictos:
        if v.resultado != imp.CANDIDATO:
            continue
        try:
            with _puerta(tenant, herr, actor):
                r = ejecutor_http.ejecutar(herr, _cuerpo_de(v, config), tenant,
                                           variables_tenant=config.variables_tenant)
            if isinstance(r, dict) and r.get("created"):
                resumen["creados"] += 1
            else:
                resumen["ya_estaban"] += 1
            resumen["ids"].append(v.external_ticket_id)
        except Exception as e:                              # noqa: BLE001
            resumen["fallidos"] += 1
            registrar("importacion", "fallo al importar un ticket",
                      ticket=ref_sesion(v.external_ticket_id), error=e)
    return resumen


def fijar_nombre_cliente(config, tenant, servicio: str, nombre: str,
                         actor: str = "") -> dict:
    """
    Le pide al CRM que escriba el nombre del cliente de un servicio.

    Por HTTP y con el token del importador, NO con un UPDATE. El motor resuelve
    el dato en el proveedor; la tabla 'case' es del CRM y la escribe el CRM.
    Esa frontera no es estilo: medido el 25/09/2026, el rol al que baja
    'nucleo/persistencia/db.py' no tiene ningun privilegio sobre public."case",
    y la RLS de esa tabla compara contra 'app.current_org' -- una variable que
    este lado no fija. Un UPDATE desde aca habria informado "0 actualizados"
    sin un error.

    Se mandan DOS datos y nada mas: el id del servicio y el nombre. El CRM
    decide a que casos les toca y cual ya tenia.
    """
    herr = _herramienta(config, "fijar_nombre_cliente_externo")
    if herr is None:
        raise SystemExit("falta 'fijar_nombre_cliente_externo' en el catalogo")

    with _puerta(tenant, herr, actor):
        r = ejecutor_http.ejecutar(
            herr, {"external_service_id": str(servicio),
                   "external_client_name": str(nombre)},
            tenant, variables_tenant=config.variables_tenant)
    return r if isinstance(r, dict) else {}


def casos_sin_nombre_de_cliente(config, tenant: str) -> dict:
    """
    {servicio: [ticket, ...]} de los casos a los que les falta el nombre.

    Sale de 'consultar_casos_externos', la misma lectura paginada que usa la
    reconciliacion: por la API, no por SQL. La respuesta trae el id del
    servicio y un booleano -- nunca el nombre-- asi que preguntar "a quien le
    falta" no devuelve ningun dato personal.
    """
    pendientes: dict[str, list[str]] = {}
    for caso in casos_de_este_proveedor(config, tenant):
        if caso.get("tiene_nombre_cliente"):
            continue
        servicio = str(caso.get("external_service_id") or "").strip()
        if not servicio:
            # Un caso sin servicio no se puede resolver: no hay con que
            # preguntarle al proveedor. Se cuenta aparte, no se descarta en
            # silencio.
            pendientes.setdefault("", []).append(
                str(caso.get("external_ticket_id") or ""))
            continue
        pendientes.setdefault(servicio, []).append(
            str(caso.get("external_ticket_id") or ""))
    return pendientes


def aplicar_reconciliacion(config, tenant, cambios, actor: str = "") -> dict:
    """Persiste los external_* de los casos ya conocidos. Nunca el estado."""
    herr = _herramienta(config, "reconciliar_caso_externo")
    if herr is None:
        raise SystemExit("falta 'reconciliar_caso_externo' en el catalogo")

    # 'sin_cambios' es, en la practica, siempre 0: toda fila que se escribe
    # refresca 'external_fetched_at', asi que el endpoint la cuenta como
    # actualizada aunque el proveedor haya contestado exactamente lo mismo.
    # Se conserva porque distingue "el endpoint dijo que no toco nada" de un
    # fallo, pero el numero que informa cuantos casos cambiaron ALGO es
    # 'con_diferencia' (ver Cambio.hay_diferencia), no este.
    resumen = {"actualizados": 0, "sin_cambios": 0, "fallidos": 0}
    for c in cambios:
        if not c.despues:
            #  Nada que escribir: un fallo pasajero, o un 404 dentro de su
            #  hora de gracia (20/10/2026). Mandar solo el id seria una
            #  escritura vacia que el endpoint contaria como actualizacion.
            continue
        cuerpo = {k: v for k, v in c.despues.items() if v is not None}
        cuerpo["id_caso"] = c.caso_id
        try:
            with _puerta(tenant, herr, actor):
                r = ejecutor_http.ejecutar(herr, cuerpo, tenant,
                                           variables_tenant=config.variables_tenant)
            if isinstance(r, dict) and r.get("actualizados"):
                resumen["actualizados"] += 1
            else:
                resumen["sin_cambios"] += 1
        except Exception as e:                              # noqa: BLE001
            resumen["fallidos"] += 1
            registrar("importacion", "fallo al reconciliar un caso",
                      caso_id=id_interno(c.caso_id), error=e)
    return resumen

# =============================================================================
#  EL CICLO COMPLETO  --  lo que corre el reloj, y tambien el CLI
# =============================================================================

def sincronizar_respuestas(config, tenant, cambios, actor: str = "") -> dict:
    """
    Manda el hilo de cada ticket al caso que le corresponde.

    Ni una llamada al proveedor: las respuestas ya vinieron en el mismo payload
    que 'reconciliar' leyo para saber el estado. Lo unico que sale de aca son
    escrituras al CRM, y solo por los casos que TIENEN hilo.

    El endpoint hace upsert por huella, asi que repetir la misma pasada cada
    hora no duplica nada y aca no hace falta llevar la cuenta de que se mando
    antes. Un fallo por caso no corta el lote: el hilo del siguiente no tiene
    por que perderse porque uno no se pudo escribir.
    """
    herr = _herramienta(config, "sincronizar_respuestas_externas")
    resumen = {"hilos": 0, "respuestas": 0, "nuevas": 0, "fallidos": 0}
    if herr is None:
        # Sin la herramienta en el catalogo no se sincroniza, y se dice. No es
        # un error del barrido: es una config a la que le falta una pieza.
        resumen["error"] = "falta 'sincronizar_respuestas_externas' en el catalogo"
        return resumen

    proveedor = config.importacion_tickets.proveedor
    for c in cambios:
        if not c.respuestas or not c.caso_id:
            continue
        resumen["hilos"] += 1
        resumen["respuestas"] += len(c.respuestas)
        try:
            with _puerta(tenant, herr, actor):
                r = ejecutor_http.ejecutar(
                    herr, {"id_caso": c.caso_id, "provider": proveedor,
                           "respuestas": c.respuestas},
                    tenant, variables_tenant=config.variables_tenant)
            if isinstance(r, dict):
                resumen["nuevas"] += int(r.get("nuevas") or 0)
        except Exception as e:                              # noqa: BLE001
            resumen["fallidos"] += 1
            registrar("importacion", "fallo al sincronizar el hilo de un caso",
                      caso_id=id_interno(c.caso_id), error=e)
    return resumen


def barrido(config, tenant: str, *, aplicar_cambios: bool = False) -> dict:
    """
    Una pasada entera del subsistema de importacion:

        B. descubrir tickets nuevos y crear sus casos
        C. reconciliar los casos que ya existen

    (La A -- cerrar conversaciones vencidas -- no es de aca: la corre el reloj
    antes de llamar a esto, y es de otro dominio.)

    UNA SOLA COMPUERTA PARA LAS DOS
    -------------------------------
    Quien decide si esto corre es 'imp.debe_correr(cada_horas)', del lado del
    reloj. O sea que 'cada_horas = 0' apaga el subsistema ENTERO: ni se importa
    ni se reconcilia. Es deliberado y es la unica semantica que se puede
    explicar en una frase -- "cada_horas manda sobre importacion_tickets".
    Separarlo en dos frecuencias daria un estado raro de sostener ("no importa
    nada pero sigue hablando con el proveedor todas las horas") y un segundo
    interruptor que alguien tendria que recordar. Si algun dia hace falta
    refrescar sin importar, eso es una clave nueva y explicita en la config, no
    una excepcion escondida aca.

    SIN CHECKPOINT, a proposito. La ventana movil es la red de recuperacion:
    cada pasada mira los ultimos 'ventana_dias' completos, asi que lo que no se
    pudo hacer en un ciclo se vuelve a intentar en el siguiente sin que nadie
    tenga que acordarse de donde quedo. Un ciclo que falla entero no deja nada
    desincronizado porque no habia nada que avanzar.

    DOS CLASES DE FALLO, Y SE TRATAN DISTINTO
    -----------------------------------------
    Global -- no se pudo listar, la credencial no sirve, la config es
    invalida: no hay lote que procesar, se devuelve el error y se sale. No es
    grave: dentro de una hora se vuelve a mirar la misma ventana.

    Por ticket -- un caso que no se pudo persistir: se anota y se sigue con
    los demas. Que uno falle no es motivo para no importar los otros veinte, y
    el que fallo reaparece en la proxima pasada mientras los ya creados se
    cortan solos contra la unicidad.
    """
    conf = config.importacion_tickets
    if not conf.proveedor:
        return {"tenant": tenant, "error_global":
                "'proveedor' no esta declarado en importacion_tickets"}
    desde, hasta = imp.ventana(conf)
    # Contadores SEPARADOS. Importar y reconciliar son dos trabajos distintos
    # sobre datos distintos -- uno crea casos que no existian, el otro refresca
    # los que ya estan -- y sumarlos en un solo 'fallidos' hace ilegible el
    # unico numero que alguien mira cuando algo anda mal.
    resumen = {
        "tenant": tenant, "ventana": [desde, hasta], "error_global": "",
        "importacion": {"inspeccionados": 0, "candidatos": 0,
                        "creados": 0, "ya_estaban": 0, "fallidos": 0},
        "reconciliacion": {"alcanzados": 0, "con_diferencia": 0,
                           "actualizados": 0, "sin_cambios": 0,
                           "fallidos": 0, "errores_lectura": 0,
                           "respuestas": {}},
        #  LA CONCILIACION (20/10/2026). 'abiertos_en_proveedor' en None es
        #  "no se pudo pedir la lista entera": esa vuelta no sospecha de nadie.
        "conciliacion": {"activa": conf.conciliar_meses > 0,
                         "abiertos_en_proveedor": None, "sospechosos": 0,
                         "eliminados": 0, "transitorios": 0,
                         "eliminados_pospuestos": 0, "lista_descartada": False},
    }

    # -----------------------------------------------------------------------
    #  B. DESCUBRIMIENTO E IMPORTACION  --  entera dentro de un try
    # -----------------------------------------------------------------------
    # Todo el paso B va aislado, no solo el listado. Antes 'aplicar' quedaba
    # fuera del try y una excepcion suya salia de esta funcion: la
    # reconciliacion no llegaba a correr. Que no se pueda importar no es
    # motivo para dejar de refrescar los casos que YA existen -- son dos
    # trabajos sobre datos distintos.
    registro: set = set()
    abiertos = None
    try:
        areas = persistencia.areas_de_colaboradores(tenant)
        tickets = None
        if conf.conciliar_meses > 0:
            #  LA CONCILIACION: todos los abiertos, no solo los de la ventana.
            #  El descubrimiento importa los que falten y la reconciliacion
            #  relee primero los que ya no estan abiertos alla.
            try:
                tickets = listar_abiertos(config, tenant)
                abiertos = {str(t.get("id_ticket")) for t in tickets
                            if t.get("id_ticket")}
                resumen["conciliacion"]["abiertos_en_proveedor"] = len(abiertos)
            except Exception as e:                          # noqa: BLE001
                #  SI LA LISTA FALLA, SE IMPORTA IGUAL (auditor independiente,
                #  20/10/2026): con un tramo viejo que da 500 siempre, o un
                #  429 en cualquiera de las ~30 consultas, se perdia ademas la
                #  importacion de los tickets nuevos. Esta vuelta no concilia;
                #  importa con la ventana de siempre.
                tickets = None
                resumen["conciliacion"]["error"] = type(e).__name__
                registrar("importacion", "la lista de abiertos fallo: esta "
                          "vuelta no concilia", tenant=tenant, error=e)
        if tickets is None:
            tickets = listar_tickets(config, tenant, desde, hasta)
        ids = [str(t.get("id_ticket")) for t in tickets if t.get("id_ticket")]
        conocidos, registro = tickets_conocidos(config, tenant, ids)
        _importar(config, tenant, tickets, conocidos, registro, areas, conf,
                  resumen, aplicar_cambios)
    except Exception as e:                                  # noqa: BLE001
        resumen["error_global"] = f"{type(e).__name__}: {e}"
        registrar("importacion", "el descubrimiento fallo", tenant=tenant, error=e)

    _reconciliar(config, tenant, conf, registro, resumen, aplicar_cambios,
                 abiertos=abiertos)
    return resumen


def _importar(config, tenant, tickets, conocidos, registro, areas, conf,
              resumen, aplicar_cambios) -> None:
    """El paso B. Escribe sus numeros en resumen['importacion']."""
    veredictos = imp.descubrir(
        config, tickets,
        conocidos=conocidos,
        registrados_por_dexter=registro,
        areas_por_persona=areas,
        cuenta_api=conf.cuenta_api,
        servicio_placeholder=(config.variables_tenant or {}).get(
            "WISPHUB_ID_SERVICIO_INSTALACIONES", ""),
        resolver_servicio=resolver_servicios(config, tenant))

    resumen["importacion"]["inspeccionados"] = len(veredictos)
    resumen["importacion"]["candidatos"] = sum(
        1 for v in veredictos if v.resultado == imp.CANDIDATO)

    if aplicar_cambios and resumen["importacion"]["candidatos"]:
        creado = aplicar(config, tenant, veredictos)
        creado.pop("ids", None)
        resumen["importacion"].update(creado)


def _reconciliar(config, tenant, conf, registro, resumen, aplicar_cambios,
                 abiertos=None) -> None:
    """
    El paso C: refrescar lo que el proveedor dice de los casos que ya existen.

    Va DESPUES de importar y en su propio try/except, y las dos cosas importan:

      despues   los casos recien creados SI entran a esta misma
                reconciliacion: 'casos_de_este_proveedor' se consulta despues
                de importar, asi que los ve. Medido el 10/09/2026 -- 34
                alcanzados antes de importar dos, 36 despues. Cuesta un GET
                por caso nuevo y a cambio estrenan 'external_status_at' sin
                esperar una hora. (Este comentario decia lo contrario y era
                falso: el orden de las llamadas manda, no la intencion.)
                DESDE EL 19/10/2026 ESO VALE SOLO SI HAY LUGAR: la vuelta
                relee como mucho 'reconciliar_por_vuelta', los de lectura mas
                vieja primero, y un caso recien creado nace con la fecha de
                lectura de ahora. Con mas elegibles que el tope, espera su
                turno (ver 'importacion.de_esta_vuelta').

      aislada   que la reconciliacion falle NO puede deshacer ni ensuciar lo ya
                importado. Los casos creados estan creados; esto solo refresca
                columnas 'external_*'. El fallo se anota y la proxima pasada
                vuelve a intentar -- no hay checkpoint que quede a medias.

    'Case.status' no aparece en ningun lado de este camino: lo que el
    proveedor dice vive en 'external_status'. La ausencia es el invariante
    entero de la fase, y ademas el endpoint la impone (CAMPOS_RECONCILIACION
    en cases/importacion_views.py) por si alguien la olvidara aca.
    """
    try:
        casos = casos_de_este_proveedor(config, tenant)
        if abiertos is not None and not imp.lista_creible(conf, casos, abiertos):
            #  UNA LISTA QUE NO CUBRE NI LA MITAD no es la lista: no se sospecha
            #  ni se elimina con ella (auditor independiente, 20/10/2026).
            registrar("importacion", "la lista de abiertos no es creible: "
                      "esta vuelta no concilia", tenant=tenant,
                      en_la_lista=len(abiertos))
            resumen["conciliacion"]["lista_descartada"] = True
            abiertos = None
        cambios = imp.reconciliar(
            config, casos,
            leer_ticket=lambda t: leer_ticket(config, tenant, t),
            cuenta_api=conf.cuenta_api,
            # Del mismo 'tickets_conocidos' que uso el descubrimiento. Alcanza
            # porque 'clasificar_creador_persistente' no degrada un caso que
            # YA tiene 'dexter' guardado: la evidencia vive en la fila, no en
            # esta lista.
            registrados_por_dexter=registro,
            #  La lista entera de abiertos del proveedor, o None: con ella se
            #  releen primero los que ya no estan abiertos alla.
            abiertos_en_proveedor=abiertos)
        rec = resumen["reconciliacion"]
        rec["alcanzados"] = len(cambios)
        con = resumen["conciliacion"]
        con["sospechosos"] = len(imp.sospechosos_de(conf, casos, abiertos))
        #  Con getattr: un contador no puede tumbar la reconciliacion entera.
        con["eliminados"] = sum(
            1 for c in cambios
            if (getattr(c, "despues", None) or {}).get("external_status")
            == imp.ESTADO_ELIMINADO)
        con["transitorios"] = sum(
            1 for c in cambios if getattr(c, "transitorio", False))
        con["eliminados_pospuestos"] = sum(
            1 for c in cambios
            if "eliminacion pospuesta" in (getattr(c, "error", "") or ""))
        if con["eliminados_pospuestos"]:
            #  Mas borrados que el tope en una vuelta: se declararon los mas
            #  viejos y el resto sigue en la proxima. Queda dicho por si no
            #  son borrados reales.
            registrar("importacion",
                      "mas tickets eliminados que el tope de la vuelta: el "
                      "resto sigue en la proxima", tenant=tenant,
                      pospuestos=con["eliminados_pospuestos"])
        rec["errores_lectura"] = sum(1 for c in cambios if c.error)
        rec["con_diferencia"] = sum(1 for c in cambios if c.hay_diferencia)
        if aplicar_cambios and cambios:
            rec.update(aplicar_reconciliacion(config, tenant, cambios))
            rec["respuestas"] = sincronizar_respuestas(config, tenant, cambios)
        else:
            rec["respuestas"] = {
                "hilos": sum(1 for c in cambios if c.respuestas),
                "respuestas": sum(len(c.respuestas) for c in cambios),
                "nuevas": 0, "seco": True}
    except Exception as e:                                  # noqa: BLE001
        resumen["reconciliacion"]["error"] = f"{type(e).__name__}: {e}"
        registrar("importacion", "la reconciliacion fallo", tenant=tenant, error=e)
