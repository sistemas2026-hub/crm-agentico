# -*- coding: utf-8 -*-
"""
================================================================================
 EL CENSO DE UNA CAJA LLENA  --  02/12/2026
================================================================================
El usuario: «en el proceso de instalacion, en algunos casos se realiza un censo
en caso de que la caja a la que se conectara el cliente este llena; toca
validar los precintos de esa caja y confirmar que entre ellos haya un usuario
cancelado, y ocupar ese puerto para la instalacion».

El tecnico anota la caja y el precinto de cada puerto ocupado. Aca se busca,
por cada precinto, el cliente del proveedor que lo tiene, y el CODIGO decide
--no el modelo-- si ese puerto se puede ocupar:

    ningun cliente con ese precinto          -> revisar  (sin_cliente)
    todos en un estado que libera            -> libre    (cancelado)
        ... pero alguno con OTRA caja cargada  -> revisar  (otra_caja)
    ninguno en un estado que libera          -> ocupado  (en_uso)
    unos si y otros no                       -> revisar  (varios)
    no se pudo leer                          -> no_se_pudo

LO QUE SE MIDIO ANTES DE ESCRIBIR ESTO (02/12/2026, 7.750 clientes de la
primera empresa, solo lecturas; ver la skill de WispHub):
  - El filtro del precinto compara EXACTO: «94» no trae «9429». Por eso basta
    preguntar, sin traer listas enteras.
  - 194 precintos estan en mas de un cliente, 59 de ellos entre clientes que
    NO estan cancelados: un precinto repetido no libera por si solo.
  - El 44 % de los clientes no tiene la caja cargada. Exigir que coincida
    mandaria casi todo a la oficina; por eso una caja VACIA no contradice, y
    solo una caja cargada y DISTINTA manda a revisar.

FALLA CERRADO. Sin la herramienta declarada, o sin `estados_que_liberan`, no
hay censo (`disponible` = False): ningun puerto sale libre por omision. Un
estado que no esta en la lista no libera, aunque se parezca a «cancelado».

LO QUE SALE DE ACA, Y LO QUE NO. La ficha del proveedor trae contraseñas,
documento y GPS. De cada fila se usan tres cosas --id, estado y caja-- y la
caja ni siquiera sale: solo si coincidio. En otro proveedor ese campo puede
ser una contraseña de verdad.
================================================================================
"""
from __future__ import annotations

import time

LIBRE, OCUPADO, REVISAR, NO_SE_PUDO = "libre", "ocupado", "revisar", "no_se_pudo"

#: Cuantos precintos por censo. Una caja tiene 8, 16 o 32 puertos; mas que esto
#: no es una caja, y cada precinto es una consulta al proveedor.
MAXIMO_DE_PRECINTOS = 48
#: Hasta cuantos clientes por precinto se esperan (medido: 4 el que mas). Una
#: respuesta con mas filas que estas no es un precinto: es un filtro ignorado.
MAXIMO_POR_PRECINTO = 10
LARGO_DEL_PRECINTO = 32


class CensoInvalido(ValueError):
    """Lo que llego no se puede censar. El texto va tal cual."""


def herramienta(config):
    """La que busca por precinto, POR SU MARCA (CLAUDE.md 3.1)."""
    return next((h for h in (config.herramientas or [])
                 if getattr(h, "busca_cliente_por_precinto", False)), None)


def herramienta_de_pon(config):
    """La que lee en que puerto PON esta una ONU, POR SU MARCA (03/12/2026)."""
    return next((h for h in (config.herramientas or [])
                 if getattr(h, "lee_pon_de_onu", False)), None)


def disponible(config) -> bool:
    """Si esta empresa puede censar: la herramienta Y los estados que liberan."""
    censo = getattr(config, "censo_de_caja", None)
    return herramienta(config) is not None and bool(getattr(censo, "estados_que_liberan", None))


def _precintos(crudos) -> list[str]:
    """Los precintos tal como se anotaron, sin repetir. NO se les quitan los
    ceros: el filtro compara texto, y «0123» y «123» son dos precintos
    distintos (249 de la primera empresa empiezan con cero)."""
    if not isinstance(crudos, list) or not crudos:
        raise CensoInvalido("Anota al menos un precinto.")
    salida, vistos = [], set()
    for p in crudos:
        if not isinstance(p, (str, int)) or isinstance(p, bool):
            raise CensoInvalido("Cada precinto va como texto.")
        t = str(p).strip()
        if not t:
            continue
        if len(t) > LARGO_DEL_PRECINTO:
            raise CensoInvalido(f"Un precinto va hasta {LARGO_DEL_PRECINTO} caracteres.")
        if t not in vistos:
            vistos.add(t)
            salida.append(t)
    if not salida:
        raise CensoInvalido("Anota al menos un precinto.")
    if len(salida) > MAXIMO_DE_PRECINTOS:
        raise CensoInvalido(f"Un censo va hasta {MAXIMO_DE_PRECINTOS} precintos.")
    return salida


def _filas(herr, config, tenant: str, precinto: str) -> list[dict]:
    """Los clientes con ese precinto, o `_NoSePudoLeer`."""
    from nucleo.herramientas import http as ejecutor_http
    from nucleo.seguimiento.alta_de_cliente import _filas as filas_de, _NoSePudoLeer

    pb = herr.parametros_de_busqueda_por_precinto
    args = dict(getattr(herr, "argumentos_fijos", None) or {})
    args[pb.filtro] = precinto
    try:
        crudo = ejecutor_http.ejecutar(herr, args, tenant, variables_tenant=config.variables_tenant)
    except Exception as e:                                       # noqa: BLE001
        raise _NoSePudoLeer(type(e).__name__) from None
    filas = filas_de(crudo)
    total = crudo.get("count") if isinstance(crudo, dict) else None
    #  Mas filas de las que puede tener un precinto, o un total mayor que lo
    #  que vino: o el filtro se ignoro, o falta una pagina. Ninguna de las dos
    #  es una respuesta sobre ESE precinto.
    if len(filas) > MAXIMO_POR_PRECINTO or (isinstance(total, int) and total != len(filas)):
        raise _NoSePudoLeer("respuesta_que_no_es_de_un_precinto")
    return filas


def clasificar(filas: list[dict], caja_anotada: str, pb, censo) -> tuple[str, str]:
    """`(veredicto, motivo)` de UN precinto. Sin red: es la regla sola."""
    from nucleo.seguimiento.alta_de_cliente import _del_proveedor, _llano

    if not filas:
        return REVISAR, "sin_cliente"
    #  Un estado que al compararse queda VACIO nunca libera, ni aunque la
    #  lista traiga uno asi: una fila sin estado no es una fila cancelada
    #  (auditoria de frontera, 02/12/2026; el esquema ademas lo rechaza).
    liberan = {_llano(e) for e in censo.estados_que_liberan} - {""}
    sin_dato = {_llano(c) for c in censo.cajas_sin_dato}

    def libera_esta(f) -> bool:
        estado = _llano(_del_proveedor(f, pb.campo_estado))
        return bool(estado) and estado in liberan

    libera = [libera_esta(f) for f in filas]
    if not any(libera):
        return OCUPADO, "en_uso"
    if not all(libera):
        return REVISAR, "varios"
    if pb.campo_caja:
        anotada = _llano(caja_anotada)
        for f in filas:
            #  QUE EL CAMPO NO VENGA no es lo mismo que que venga vacio: una
            #  caja vacia no contradice (44 % de los clientes, medido); un
            #  campo ausente es un nombre mal escrito o un proveedor que lo
            #  renombro, y entonces la comparacion no se hizo.
            if not _tiene(f, pb.campo_caja):
                return NO_SE_PUDO, "no_se_pudo_leer"
            valor = _del_proveedor(f, pb.campo_caja)
            caja = _llano("" if valor is None else valor)
            if caja and caja not in sin_dato and caja != anotada:
                return REVISAR, "otra_caja"
    return LIBRE, "cancelado"


def _tiene(fila: dict, campo: str) -> bool:
    """Si la fila trae ese campo, sin importar mayusculas (como `_del_proveedor`)."""
    buscado = campo.lower()
    return any(str(k).lower() == buscado for k in fila)


def censar(config, tenant: str, caja, precintos) -> dict:
    """El veredicto de cada precinto anotado en esa caja. Nunca levanta por el
    proveedor: un precinto que no se pudo leer sale `no_se_pudo`, y los demas
    se siguen leyendo."""
    from nucleo.seguimiento.alta_de_cliente import _del_proveedor, _NoSePudoLeer

    if not disponible(config):
        return {"disponible": False, "precintos": []}
    caja_t = " ".join(str(caja or "").split())
    if not caja_t:
        raise CensoInvalido("Anota la caja.")
    lista = _precintos(precintos)
    herr = herramienta(config)
    pb = herr.parametros_de_busqueda_por_precinto
    salida = []
    filas_de: dict[str, list[dict]] = {}
    for p in lista:
        try:
            filas = _filas(herr, config, tenant, p)
        except _NoSePudoLeer:
            salida.append({"precinto": p, "veredicto": NO_SE_PUDO, "motivo": "no_se_pudo_leer",
                           "servicios": [], "nombres": []})
            continue
        filas_de[p] = filas
        veredicto, motivo = clasificar(filas, caja_t, pb, config.censo_de_caja)
        salida.append({
            "precinto": p, "veredicto": veredicto, "motivo": motivo,
            #  Para la OFICINA (abre la ficha si tiene que limpiarla); la app
            #  del tecnico no lo muestra. El estado es vocabulario, no PII.
            "servicios": [str(_del_proveedor(f, pb.campo_id) or "") for f in filas],
            "estados": [str(_del_proveedor(f, pb.campo_estado) or "") for f in filas],
            #  El nombre, para la columna de la oficina (03/12/2026). Solo si
            #  la empresa dijo donde viene; nunca va al log.
            "nombres": ([_texto_llano(_del_proveedor(f, pb.campo_nombre)) for f in filas]
                        if pb.campo_nombre else []),
        })
    #  LA EVIDENCIA VA DESPUES DE LOS VEREDICTOS, Y NO LOS TOCA (03/12/2026,
    #  decision del usuario): el PON y la direccion se suman a cada precinto
    #  como señal para el tecnico y la oficina. Libre/ocupado/revisar los
    #  decidio `clasificar` arriba y quedan como estan.
    pon_de_la_caja = _sumar_pon(config, tenant, pb, filas_de, salida)
    _sumar_direccion(config, pb, filas_de, salida)
    return {"disponible": True, "pon_de_la_caja": pon_de_la_caja, "precintos": salida}


def _texto_llano(valor) -> str:
    """Solo texto: un objeto anidado arrastraria lo que trae (credenciales
    incluidas) a la pantalla de la oficina (revisor de PII, 03/12/2026)."""
    return " ".join(valor.split()) if isinstance(valor, str) else ""


SE_PARECE, NO_SE_PARECE = "se_parece", "no_se_parece"


def _sumar_direccion(config, pb, filas_de: dict, salida: list[dict]) -> None:
    """Pone `direccion` y `similitud_de_direccion` en cada precinto.

    Entran las direcciones de TODOS los clientes de la caja, cancelados
    incluidos: la casa de un cancelado no se mudo, y es justo el precinto
    mal leido que sale libre el que no tiene otra señal (no tiene PON).
    Sin umbral configurado no hay aviso, pero el numero se calcula igual:
    es lo que se mide para elegir el umbral.
    """
    from nucleo.seguimiento import direcciones
    from nucleo.seguimiento.alta_de_cliente import _del_proveedor

    for x in salida:
        x["direccion"], x["similitud_de_direccion"] = SIN_DATO, None
    if not pb.campo_direccion:
        return
    dueños, textos = [], []
    for p, filas in filas_de.items():
        for f in filas:
            dueños.append(p)
            textos.append(_del_proveedor(f, pb.campo_direccion))
    umbral = config.censo_de_caja.umbral_de_direccion
    peor: dict[str, float] = {}
    #  Agrupadas por precinto (auditoria independiente): las filas de un mismo
    #  precinto --un cliente recontratado en la misma casa-- no se comparan
    #  entre si, porque se parecerian a si mismas.
    for p, valor in zip(dueños, direcciones.parecidos(textos, grupos=dueños)):
        if valor is not None:
            peor[p] = min(valor, peor.get(p, 1.0))
    for x in salida:
        valor = peor.get(x["precinto"])
        if valor is None:
            continue
        x["similitud_de_direccion"] = round(valor, 2)
        if umbral is not None:
            x["direccion"] = NO_SE_PARECE if valor < umbral else SE_PARECE


#: Cuantas PETICIONES se le hacen a la red por censo (03/12/2026). El
#: proveedor de la primera empresa da 1.000 por hora COMPARTIDAS con todo el
#: asistente; un censo de 48 precintos no puede gastar 48. Son peticiones y no
#: llamadas (auditoria independiente): con el reintento en hexadecimal una
#: llamada puede ser dos, y un tope que contara llamadas dejaba pasar 48.
MAXIMO_DE_PETICIONES_ONU = 24
#: El censo espera al motor 150 s del lado de la plataforma, y si se pasa se
#: pierden TAMBIEN los veredictos, que ya estaban. SmartOLT colgado (no caido
#: rapido) con 24 consultas de 15 s eran 360 s (auditoria independiente).
#: Esto es lo que se le da a la red, en total; lo que no entra queda sin_dato.
PRESUPUESTO_SMARTOLT_SEGUNDOS = 40
#: Fallos seguidos que cortan: la red no esta contestando, y seguir solo gasta
#: cupo y tiempo.
FALLOS_SEGUIDOS_QUE_CORTAN = 3
COINCIDE, OTRO_PON, SIN_DATO = "coincide", "otro_pon", "sin_dato"

_ahora = time.monotonic


def _pon_de(herr, config, tenant: str, sn: str) -> dict | None:
    """`{olt, nombre_olt, tarjeta, puerto, caja}` de esa ONU, o None si no se
    pudo leer o le falta la OLT, la tarjeta o el puerto. Nunca levanta."""
    from nucleo.herramientas import http as ejecutor_http
    from nucleo.observabilidad.registro import registrar
    from nucleo.seguimiento.alta_de_cliente import _del_proveedor

    pp = herr.parametros_de_pon
    args = dict(getattr(herr, "argumentos_fijos", None) or {})
    args[pp.argumento_serial] = sn
    try:
        crudo = ejecutor_http.ejecutar(herr, args, tenant, variables_tenant=config.variables_tenant)
    except Exception as e:                                       # noqa: BLE001
        #  POR TIPO: el mensaje de un cliente HTTP puede traer la URL, y en
        #  ella el serial.
        registrar("censo_de_caja", "no se pudo leer el PON de una ONU", tenant=tenant,
                  error=type(e).__name__)
        return None
    if not isinstance(crudo, dict):
        return None

    def campo(nombre: str) -> str:
        #  `None` es vacio; el CERO no: la tarjeta 0 existe (medido el
        #  03/12/2026), y `0 or ""` la borraria si llegara como numero.
        valor = _del_proveedor(crudo, nombre) if nombre else None
        return " ".join(("" if valor is None else str(valor)).split())

    pon = {"olt": campo(pp.campo_olt), "nombre_olt": campo(pp.campo_nombre_olt),
           "tarjeta": campo(pp.campo_tarjeta), "puerto": campo(pp.campo_puerto),
           "caja": campo(pp.campo_caja)}
    #  Un PON a medias no es un PON: dos ONUs sin tarjeta «coincidirian».
    if not (pon["olt"] and pon["tarjeta"] and pon["puerto"]):
        return None
    return pon


def _clave(pon: dict) -> tuple[str, str, str]:
    return (pon["olt"], pon["tarjeta"], pon["puerto"])


def _sumar_pon(config, tenant: str, pb, filas_de: dict, salida: list[dict]) -> dict | None:
    """Pone `pon` en cada precinto de `salida` y devuelve el PON de la caja.

    El PON de la caja es el que comparte la MAYORIA ESTRICTA de los
    PRECINTOS con PON leido, y solo si son al menos 2. Un precinto vota si
    todas sus ONUs leidas estan en el mismo PON; uno con ONUs en PON distintos
    no vota. Por precinto y no por ONU (auditoria independiente): un precinto
    mal leido con cuatro clientes de otra caja imponia su PON y marcaba a los
    buenos. Sin mayoria, la caja no tiene PON y nadie «no coincide»: un dato
    que falta nunca se lee como sospechoso.
    """
    from nucleo.seguimiento.alta_de_cliente import _del_proveedor, _llano

    herr = herramienta_de_pon(config)
    con_onu = {_llano(e) for e in config.censo_de_caja.estados_con_onu} - {""}
    for x in salida:
        x["pon"] = SIN_DATO
        x["pon_donde_figura"] = None
    if herr is None or not con_onu or not pb.campo_sn_onu:
        return None

    #  Cada serial UNA vez, con tope de peticiones, de tiempo y de fallos.
    por_llamada = 2 if getattr(herr, "reintentar_identificador_como", None) else 1
    inicio, peticiones, fallos_seguidos = _ahora(), 0, 0
    pon_de_sn: dict[str, dict | None] = {}
    sns_de: dict[str, list[str]] = {}
    for p, filas in filas_de.items():
        for f in filas:
            if _llano(_del_proveedor(f, pb.campo_estado)) not in con_onu:
                continue
            sn = str(_del_proveedor(f, pb.campo_sn_onu) or "").strip()
            if not sn:
                continue
            sns_de.setdefault(p, []).append(sn)
            if (sn in pon_de_sn or peticiones + por_llamada > MAXIMO_DE_PETICIONES_ONU
                    or fallos_seguidos >= FALLOS_SEGUIDOS_QUE_CORTAN
                    or _ahora() - inicio > PRESUPUESTO_SMARTOLT_SEGUNDOS):
                continue
            peticiones += por_llamada
            pon_de_sn[sn] = _pon_de(herr, config, tenant, sn)
            fallos_seguidos = 0 if pon_de_sn[sn] is not None else fallos_seguidos + 1

    #  El voto de cada precinto: su PON, si todas sus ONUs leidas coinciden.
    votos: list[tuple] = []
    for p, sns in sns_de.items():
        claves = {_clave(pon_de_sn[sn]) for sn in sns if pon_de_sn.get(sn) is not None}
        if len(claves) == 1:
            votos.append(next(iter(claves)))
    cuenta: dict[tuple, int] = {}
    for clave in votos:
        cuenta[clave] = cuenta.get(clave, 0) + 1
    if not cuenta:
        return None
    ganador, veces = max(cuenta.items(), key=lambda kv: kv[1])
    if len(votos) < 2 or veces * 2 <= len(votos):
        return None

    leidos = [pon for pon in pon_de_sn.values() if pon is not None]
    cajas: dict[str, int] = {}
    nombre_olt = ""
    for pon in leidos:
        if _clave(pon) == ganador:
            nombre_olt = nombre_olt or pon["nombre_olt"]
            if pon["caja"]:
                cajas[pon["caja"]] = cajas.get(pon["caja"], 0) + 1
    caja = max(cajas.items(), key=lambda kv: kv[1])[0] if cajas else ""

    for x in salida:
        señales = {(COINCIDE if _clave(pon_de_sn[sn]) == ganador else OTRO_PON)
                   for sn in sns_de.get(x["precinto"], [])
                   if pon_de_sn.get(sn) is not None}
        #  La PEOR de sus filas: un precinto repetido con una en otro PON es
        #  sospechoso.
        x["pon"] = OTRO_PON if OTRO_PON in señales else (COINCIDE if señales else SIN_DATO)
        #  EN CUAL (03/12/2026): la oficina veia «otro puerto» sin saber cual.
        #  El primero distinto del de la caja; topologia, como el de la caja.
        x["pon_donde_figura"] = next(
            (dict(pon_de_sn[sn]) for sn in sns_de.get(x["precinto"], [])
             if pon_de_sn.get(sn) is not None and _clave(pon_de_sn[sn]) != ganador), None)
    return {"olt": ganador[0], "nombre_olt": nombre_olt, "tarjeta": ganador[1],
            "puerto": ganador[2], "caja": caja}
