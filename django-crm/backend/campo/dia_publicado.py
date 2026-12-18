"""
================================================================================
 EL DIA PUBLICADO  --  28/10/2026
================================================================================
Lo que quedo publicado para un dia: por cuadrilla, cada orden con su barrio, su
prioridad y su estado, a quien se la dieron, QUIEN la asigno y a que hora --el
Supervisor o una persona--, y si a esa gente le llego el aviso. Mas lo que no
quedo con ninguna cuadrilla de ese dia: lo que tiene a alguien que hoy no sale,
y lo que espera sin nadie (lo que quedo afuera por el cupo).

Pedido del usuario el 28/10: «cuando el supervisor publique, salga en
Programacion lo que publico», con la pantalla de Programacion despues de
Despacho. Despacho es lo que FALTA; esto es lo que QUEDO.

SOLO LEE. Las reglas son las del reparto, no una copia: la orden es de la
cuadrilla cuya gente la tiene (`cuadrillas.destinatarios`), una orden
programada para otro dia no cuenta (`reparto._para_otro_dia`), y lo que espera
es lo que el reparto puede mover (`reparto.ESTADOS_QUE_ESPERAN`).

QUIEN LA ASIGNO sale de la bitacora de la orden (`EventoTrabajo`), el ultimo
de: `asignada_por_el_supervisor` (sin persona: el Supervisor),
`publicada_por_una_persona` (el boton «Publicar» de Cuadrillas, desde el
28/10/2026), `asignacion` y `reasignacion` (Despachar a mano). Lo publicado con
el boton ANTES de esa fecha no dejo quien: dice «sin registro», que es la
verdad, y no se adivina.

EL AVISO: si el aviso de la asignacion SALIO AL TELEFONO. No alcanza con que
exista la notificacion (`avisos.VERBO_ASIGNADO` con la orden, o
`avisos.VERBO_JORNADA` con su numero): se crea aunque nadie tenga telefono, y
entonces el envio ni se intenta. Lo que dice si salio es el registro del envio
(`AvisoEnviado`): «push» en sus canales = Google lo ACEPTO para un telefono
(aceptado, no leido). Medido en produccion el 28/10/2026: la pantalla decia
«Avisado» en dos ordenes de un tecnico y «Sin telefono registrado» en la
tercera --las tres del mismo tecnico, que no tiene telefono--.

Por eso, en este orden: enviado al telefono; si no, nadie de la orden tiene
telefono; si no, se aviso y no llego al telefono; si no, sin aviso.
================================================================================
"""

from __future__ import annotations

import datetime as dt
import logging

logger = logging.getLogger(__name__)

#: De la bitacora de la orden, los eventos que dicen quien se la dio a quien.
EVENTOS_DE_ASIGNACION = ("asignada_por_el_supervisor", "publicada_por_una_persona",
                         "asignacion", "reasignacion")

SUPERVISOR = "supervisor"
PERSONA = "persona"

AVISADO = "avisado"
NO_LLEGO = "no_llego"
SIN_AVISO = "sin_aviso"
SIN_TELEFONO = "sin_telefono"

#: Cuantos dias atras se buscan los avisos: una orden del dia puede haberse
#: asignado la vispera, y sin tope la consulta crece con la historia.
DIAS_DE_AVISOS = 7

_RANGO_PRIORIDAD = {"alta": 0, "media": 1, "baja": 2}


def _nombre(profile) -> str:
    """Un compañero, no un cliente: su nombre va."""
    try:
        return (profile.user.name or profile.user.email or "Alguien").strip()
    except AttributeError:
        return "Alguien"


def _activas():
    from campo.models import OrdenTrabajo
    return (OrdenTrabajo.ASIGNADA, OrdenTrabajo.CORRECCION_REQUERIDA,
            OrdenTrabajo.EN_CAMINO, OrdenTrabajo.EN_SITIO, OrdenTrabajo.BLOQUEADA)


def _terminadas():
    from campo.models import OrdenTrabajo
    return (OrdenTrabajo.COMPLETADA_CAMPO, OrdenTrabajo.CERRADA)


#: Por que una orden espera cuadrilla (28/10/2026).
CABE = "cabe"
CUPO_LLENO = "cupo_lleno"
NO_RECIBE = "no_recibe"
SIN_CUADRILLA = "sin_cuadrilla"
SIN_ZONA = "sin_zona"
SIN_LABOR = "sin_labor"


def _por_que_espera(org, fecha, esperan, labores) -> dict:
    """{orden_id: (motivo, texto)} de las ordenes sin nadie.

    Pregunta del usuario el 28/10/2026, con la pantalla a la vista: «¿por que
    si hay mas tickets asigno solo 4 a la cuadrilla 3?». La respuesta sale de
    la MISMA cuenta con la que el Supervisor publica
    (`publicacion_del_reparto.propuesta`), no de una copia: con la carga de
    cada cuadrilla, su tope, sus zonas y su labor.

    Si la cuenta no se puede hacer, no se dice nada: vacio, no un motivo
    inventado.
    """
    from django.utils import timezone

    from campo import reparto as R
    from campo.zonas import ZonaOperativa
    from operaciones import publicacion_del_reparto as pub

    try:
        detalle = pub.propuesta(org, fecha, timezone.now())["detalle"]
    except Exception:                                            # noqa: BLE001
        return {}
    nombre_zona = {str(i): n for i, n in
                   ZonaOperativa.objects.filter(org=org).values_list("id", "nombre")}
    zona_de_barrio = R.zona_de_barrio(org)
    sobrantes = set(detalle["sobrantes"])
    sin_cuadrilla = set(detalle["sin_cuadrilla"])
    sin_zona = set(detalle["sin_zona"])
    sin_labor = set(detalle["sin_clasificar"])

    salida = {}
    for o in esperan:
        clave = str(o.id)
        barrio = R._localidad_de(o) or ""
        zona_id = zona_de_barrio.get(barrio) if barrio else None
        zona = nombre_zona.get(str(zona_id), "su zona")
        labor_cod = R._labor_de(o)
        labor = labores.get(labor_cod, labor_cod) or "su labor"
        if clave in detalle["cabe"]:
            j = detalle["cabe"][clave]
            salida[clave] = (CABE, f"Cabe en {j.cuadrilla.nombre}: sale en la "
                                   "próxima publicación.")
        elif clave in sobrantes:
            salida[clave] = (CUPO_LLENO, f"Cupo lleno: las cuadrillas que cubren "
                                         f"{zona} con {labor} ya tienen su tope.")
        elif clave in sin_cuadrilla:
            no_recibe = next(
                ((j, por) for j, por in detalle["no_reciben"]
                 if j.labor == labor_cod
                 and str(zona_id) in {str(z.id) for z in j.zonas.all()}), None)
            if no_recibe:
                j, por = no_recibe
                causa = ("alguien declaró ausencia" if por == pub.AUSENTE
                         else "nadie de la cuadrilla tiene cuenta")
                salida[clave] = (NO_RECIBE, f"{j.cuadrilla.nombre} cubre {zona} "
                                            f"con {labor}, pero no recibe: {causa}.")
            else:
                salida[clave] = (SIN_CUADRILLA, f"Ninguna cuadrilla de este día "
                                                f"cubre {zona} con {labor}.")
        elif clave in sin_zona:
            salida[clave] = (SIN_ZONA, (
                f"El barrio {barrio} no está en ninguna zona: se carga en "
                "Cuadrillas → Zonas operativas." if barrio
                else "No se sabe su barrio."))
        elif clave in sin_labor:
            salida[clave] = (SIN_LABOR, "Su tipo de trabajo no tiene labor.")
    return salida


def _personas_de(org, jornadas, reciben, por_jornada, zona) -> dict:
    """{jornada.id: [persona]}: lo que la app de cada uno deberia tener.

    Pregunta del usuario el 28/10/2026: «¿y si en Programacion a una cuadrilla
    le salen 5 y en la app le salen menos?». La tarjeta cuenta las ordenes de
    TODA la cuadrilla; la app muestra las de la cuenta con que se entro. Lo
    que publica el Supervisor va a todos los que reciben, pero lo que se
    despacha a mano va a uno solo. Por persona:

        {"nombre", "ordenes": n,          las de esta tarjeta que son suyas
         "telefono": bool,                si tiene un telefono registrado
         "ultimo_contacto": iso | None,   la ultima vez que su cuenta hablo
                                          con /api/campo/ (`ContactoDeDispositivo`)
         "sin_bajar": n}                  asignadas DESPUES de ese contacto

    `sin_bajar` afirma solo lo seguro: una orden asignada despues del ultimo
    contacto (mas el freno con que se anota) todavia no puede estar en su
    telefono. Lo contrario no se afirma: haber hablado despues no prueba que
    la app haya bajado la lista. Lo terminado no cuenta: ya lo tuvo.
    """
    from campo.avisos import DispositivoDeTecnico
    from campo.seguimiento import ContactoDeDispositivo

    ids = {r["profile"].id for j in jornadas for r in reciben[j.id]}
    con_telefono = set(DispositivoDeTecnico.objects.filter(
        org=org, activo=True, profile_id__in=ids).values_list("profile_id", flat=True))
    contacto = dict(ContactoDeDispositivo.objects.filter(
        org=org, profile_id__in=ids).values_list("profile_id", "visto_en"))
    freno = dt.timedelta(seconds=ContactoDeDispositivo.SEGUNDOS_DE_FRENO)

    salida = {}
    for j in jornadas:
        filas = []
        for r in reciben[j.id]:
            pid = r["profile"].id
            visto = contacto.get(pid)
            suyas = [(o, a) for o in por_jornada[j.id] for a in o.asignaciones.all()
                     if a.profile_id == pid]
            sin_bajar = sum(
                1 for o, a in suyas
                if o.estado_operativo not in _terminadas()
                and (visto is None or a.created_at > visto + freno))
            filas.append({
                "nombre": r.get("nombre") or _nombre(r["profile"]),
                #  QUIEN ES, NO SOLO COMO SE LLAMA  --  14/11/2026
                #
                #  Programacion traia el nombre y nada mas, y con un nombre no
                #  se puede mover una orden a nadie: el selector de
                #  «mover a otro tecnico» necesita a quien apuntar.
                #
                #  ES EL ID DEL PROFILE, no el de `PersonaDeCampo`. Son dos
                #  objetos distintos con dos tablas distintas, y `asignar()`
                #  (campo/services/despacho.py) busca un Profile: mandarle el
                #  otro id devuelve 404 y el sintoma --«no existe esa
                #  persona»-- no senala aca.
                #
                #  NO ES UN DATO DE CLIENTE: es un companero, igual que su
                #  nombre, que esta pantalla ya muestra.
                "profile": str(pid),
                "ordenes": len(suyas),
                "telefono": pid in con_telefono,
                "ultimo_contacto": visto.astimezone(zona).isoformat() if visto else None,
                "sin_bajar": sin_bajar,
            })
        salida[j.id] = filas
    return salida


def jornadas_y_ordenes(org, fecha) -> tuple:
    """(jornadas, reciben, receptores, ordenes) de `fecha`: las cuadrillas del
    dia, quienes de cada una reciben, y LAS ORDENES DEL DIA --las vivas con
    gente (salvo las programadas para otro dia) y las que se terminaron ESE
    dia--. Sale de `del_dia` (29/10/2026) para que el orden del dia que arma
    el Supervisor (`campo.orden_del_dia`) ordene exactamente lo que
    Programacion muestra."""
    from django.db.models import Q

    from campo import reparto as R
    from campo.cuadrillas import JornadaDeCuadrilla, con_destinatarios, destinatarios
    from campo.models import OrdenTrabajo

    zona = R._zona_de(org)
    jornadas = list(
        con_destinatarios(JornadaDeCuadrilla.objects.filter(org=org, fecha=fecha))
        .prefetch_related("zonas").order_by("cuadrilla__nombre"))
    reciben = {j.id: destinatarios(j)["reciben"] for j in jornadas}
    receptores = {j.id: {r["profile"].id for r in reciben[j.id]} for j in jornadas}

    ordenes = []
    for o in (OrdenTrabajo.objects
              .filter(org=org, asignaciones__isnull=False)
              .filter(Q(estado_operativo__in=_activas())
                      | Q(estado_operativo__in=_terminadas(),
                          completada_campo_en__date__gte=fecha - dt.timedelta(days=1)))
              .distinct()
              .select_related("tipo_trabajo_version__work_type")
              .prefetch_related("asignaciones__profile__user")):
        if o.estado_operativo in _activas():
            if R._para_otro_dia(o, fecha, zona):
                continue
        elif (o.completada_campo_en is None
              or o.completada_campo_en.astimezone(zona).date() != fecha):
            continue
        ordenes.append(o)
    return jornadas, reciben, receptores, ordenes


def jornada_de_la_persona(org, profile, fecha):
    """La `JornadaDeCuadrilla` con que `profile` sale en `fecha`, o None. La
    regla de quien RECIBE sus ordenes (`cuadrillas.destinatarios`); la usan
    `mi-dia/` y la novedad de la cuadrilla (30/10/2026)."""
    from campo.cuadrillas import JornadaDeCuadrilla, destinatarios

    for j in (JornadaDeCuadrilla.objects.filter(org=org, fecha=fecha)
              .select_related("cuadrilla", "cuadrilla__lider", "lider")
              .prefetch_related("zonas").order_by("cuadrilla__nombre", "id")):
        if profile.id in {r["profile"].id for r in destinatarios(j)["reciben"]}:
            return j
    return None


def de_la_persona(org, profile, fecha) -> dict | None:
    """La jornada con que `profile` sale en `fecha`, como la muestra la app:
    su cuadrilla, su labor y sus zonas. None si ese dia no sale con ninguna.

    Pedido del usuario (29/10/2026): que Inicio salude con «tu labor para hoy
    es …» y que cambie cuando cambia en Programacion. «Sale con esta
    cuadrilla» es la regla de quien RECIBE sus ordenes
    (`cuadrillas.destinatarios`): la misma que decide a quien le llega el
    trabajo, para que el saludo no diga una cuadrilla y las ordenes otra.
    """
    from campo.labores import nombres_de_labor

    j = jornada_de_la_persona(org, profile, fecha)
    if j is None:
        return None
    nombres = nombres_de_labor(org)
    return {"cuadrilla": j.cuadrilla.nombre,
            "labor": j.labor,
            "labor_nombre": nombres.get(j.labor, j.labor),
            #  La de apoyo (30/10/2026): «y apoyás Instalación».
            "apoyo": j.labor_de_apoyo,
            "apoyo_nombre": (nombres.get(j.labor_de_apoyo, j.labor_de_apoyo)
                             if j.labor_de_apoyo else ""),
            "zonas": sorted(z.nombre for z in j.zonas.all())}


def por_jornada_de(jornadas, receptores, ordenes) -> tuple:
    """({jornada.id: [orden]}, [sin jornada]): cada orden va a la cuadrilla
    de alguien que la tiene asignada."""
    por, sin = {j.id: [] for j in jornadas}, []
    for o in ordenes:
        quienes = {a.profile_id for a in o.asignaciones.all()}
        destino = next((j for j in jornadas if quienes & receptores[j.id]), None)
        (por[destino.id] if destino else sin).append(o)
    return por, sin


def del_dia(org, fecha, *, con_revision=True) -> dict:
    """Lo publicado para `fecha`. Ver el encabezado.

    `con_revision=False` deja cada fila sin lo que dice el Supervisor del
    cierre: para quien solo necesita las cuadrillas y sus ordenes (el material
    del dia). Revisar es lo caro de esta funcion, y el material lo pagaba
    entero, en paralelo con la pantalla, para leer la prioridad de cada orden.

        {"fecha", "cuadrillas": [{jornada, cuadrilla, labor, zonas, tope,
                                  ordenes: [fila], posicion}],
         "con_alguien_que_no_sale": [fila], "esperan": [orden],
         "por_revisar": [fila],
         "cuentas": {publicadas, por_el_supervisor, por_personas,
                     sin_registro, avisadas, esperan, por_revisar,
                     cuadrillas, en_camino, completadas, pendientes,
                     cumplimiento, con_novedad}}
    """
    from django.db.models import Q
    from django.utils import timezone

    from campo import material_del_dia as MD
    from campo import novedades as N
    from campo import orden_del_dia as OD
    from campo import reparto as R
    from campo import tiempos_del_dia as TD
    from campo.avisos import AvisoEnviado, DispositivoDeTecnico
    from campo.cuadrillas import configuracion_de_reparto
    from campo.labores import nombres_de_labor
    from campo.models import EventoTrabajo, OrdenTrabajo
    from campo.niveles import asuntos_de_las_ordenes
    from campo.services import avisos
    from campo.services import salud_seguimiento as SS
    from common.models import Notification

    zona = R._zona_de(org)
    jornadas, reciben, receptores, ordenes = jornadas_y_ordenes(org, fecha)

    #  POR REVISAR (31/10/2026): lo terminado en campo que nadie cerro, DE
    #  CUALQUIER DIA. Las del dia salen en su cuadrilla; las de antes no salian
    #  en ningun lado: en produccion la OT #4, terminada el 30 y sin aprobar, el
    #  31 no estaba ni en Hoy ni en Cerradas (el usuario: «en la supervisor no
    #  sale el ticket»). Quedan aca hasta que alguien la apruebe y la cierre.
    del_dia_ids = {o.id for o in ordenes}
    por_revisar = [
        o for o in (OrdenTrabajo.objects
                    .filter(org=org, estado_operativo=OrdenTrabajo.COMPLETADA_CAMPO)
                    .select_related("tipo_trabajo_version__work_type")
                    .prefetch_related("asignaciones__profile__user")
                    .order_by("completada_campo_en", "numero"))
        if o.id not in del_dia_ids]
    #  Los tiempos, el asunto, quien la asigno y el aviso se calculan para las
    #  dos listas; las cuadrillas y las cuentas del dia siguen siendo del dia.
    todas = [*ordenes, *por_revisar]
    asunto_de = asuntos_de_las_ordenes(org, todas)

    #  EL SEGUIMIENTO (30/10/2026): cuanto lleva cada orden y si dejo de
    #  reportar. Lo que no se pudo calcular no tumba Programacion.
    ahora = timezone.now()
    try:
        tiempos = TD.tiempos_de(todas, zona=zona, ahora=ahora, fecha=fecha)
    except Exception:                                            # noqa: BLE001
        logger.warning("Programacion: no se pudieron calcular los tiempos")
        tiempos = {}
    salud = {}
    try:
        config = SS.configuracion_de(org)
        #  Todo lo que la regla lee, en cinco consultas para todas (30/11/2026).
        precarga = SS.precargar(ordenes, ahora=ahora)
        for o in ordenes:
            if o.estado_operativo in SS.EN_EJECUCION:
                s = SS.calcular(o, ahora=ahora, config=config, precarga=precarga)
                salud[o.id] = {"tipo": s["tipo"], "etiqueta": s["etiqueta"],
                               "minutos_desde_la_referencia": s.get("minutos_desde_la_referencia")}
    except Exception:                                            # noqa: BLE001
        logger.warning("Programacion: no se pudo leer la regla de los 30 minutos")

    #  LO QUE DICE EL SUPERVISOR DEL CIERRE, de todas las ordenes de la
    #  pantalla de una vez (21/11/2026). Antes cada tarjeta lo pedia por su
    #  cuenta: las del dia se revisaban dos veces por pedido, y todas se
    #  recalculaban cada 15 segundos aunque nada hubiera cambiado. Ver
    #  `campo/revision_sin_repetir.py`. No tumba Programacion.
    from campo import revision_sin_repetir as RSR

    if not con_revision:
        revisiones = {}
    else:
        try:
            revisiones = RSR.de_las_ordenes(org, todas, ahora=ahora, zona=zona)
        except Exception as e:                                   # noqa: BLE001
            #  SI FALLA TODO, CADA TARJETA LO DICE: sin esto quedaban sin
            #  revision y sin botones, que se lee como «no hay nada que
            #  revisar».
            logger.warning("Programacion: no se pudieron revisar los cierres "
                           "(%s)", type(e).__name__)
            revisiones = RSR.de_error(todas, type(e).__name__)

    #  QUIEN LA ASIGNO: el ultimo evento de asignacion de cada orden.
    ultimo = {}
    for ev in (EventoTrabajo.objects
               .filter(org=org, orden_id__in=[o.id for o in todas],
                       tipo__in=EVENTOS_DE_ASIGNACION)
               .select_related("profile__user").order_by("created_at", "id")):
        ultimo[ev.orden_id] = ev

    #  EL AVISO: la notificacion de la asignacion, si salio al telefono, y si
    #  hay telefono. Ver el encabezado.
    perfiles = {a.profile_id for o in todas for a in o.asignaciones.all()}
    con_telefono = set(
        DispositivoDeTecnico.objects.filter(org=org, activo=True,
                                            profile_id__in=perfiles)
        .values_list("profile_id", flat=True))
    desde = dt.datetime.combine(fecha - dt.timedelta(days=DIAS_DE_AVISOS),
                                dt.time(0, 0), tzinfo=zona)
    #  Lo que Google acepto, con la clave que arma `services/avisos.py`:
    #  `asignacion|<orden>|<revision>` y `jornada|<perfil>|<fecha>|<huella>`.
    orden_al_telefono, jornada_al_telefono = set(), set()
    for clave, canales in (AvisoEnviado.objects
                           .filter(org=org, created_at__gte=desde)
                           .filter(Q(clave__startswith="asignacion|")
                                   | Q(clave__startswith="jornada|"))
                           .values_list("clave", "canales")):
        if "push" not in (canales or []):
            continue
        partes = clave.split("|")
        if partes[0] == "asignacion" and len(partes) >= 2:
            orden_al_telefono.add(partes[1])
        elif partes[0] == "jornada" and len(partes) >= 3:
            jornada_al_telefono.add((partes[1], partes[2]))
    notificado, al_telefono = set(), set()
    for n in (Notification.objects
              .filter(org=org, recipient_id__in=perfiles, created_at__gte=desde,
                      verb__in=(avisos.VERBO_ASIGNADO, avisos.VERBO_JORNADA))
              .values("recipient_id", "verb", "entity_id", "data")):
        datos = n["data"] or {}
        if n["verb"] == avisos.VERBO_ASIGNADO and n["entity_id"]:
            clave = (n["recipient_id"], str(n["entity_id"]))
            notificado.add(clave)
            if str(n["entity_id"]) in orden_al_telefono:
                al_telefono.add(clave)
        salio = (str(n["recipient_id"]), str(datos.get("fecha") or "")) in jornada_al_telefono
        for numero in datos.get("ordenes") or []:
            notificado.add((n["recipient_id"], numero))
            if salio:
                al_telefono.add((n["recipient_id"], numero))

    #  LOS RECORDATORIOS DE CADA ORDEN (31/10/2026). El log de la cuadrilla
    #  solo muestra lo abierto, asi que al terminarse la orden el recordatorio
    #  desaparecia de todos lados: el usuario probo la vibracion con la OT #4 y
    #  no habia donde ver si el Supervisor se lo mando. Desde que se creo la
    #  orden mas vieja de la pantalla; la clave la arma `services/avisos.py`:
    #  `sin_reporte|<orden>|<referencia>`.
    recordatorios = {}
    if todas:
        ids = {str(o.id) for o in todas}
        for clave, canales, cuando in (
                AvisoEnviado.objects
                .filter(org=org, clave__startswith=f"{avisos.CLAVE_SIN_REPORTE}|",
                        created_at__gte=min(o.created_at for o in todas))
                .order_by("created_at").values_list("clave", "canales", "created_at")):
            partes = clave.split("|")
            if len(partes) > 2 and partes[1] in ids:
                local = cuando.astimezone(zona)
                recordatorios.setdefault(partes[1], []).append({
                    "cuando": local.strftime("%H:%M" if local.date() == fecha
                                             else "%d/%m %H:%M"),
                    "llego": "push" in (canales or []),
                })

    #  EL BLOQUEO ABIERTO DE CADA ORDEN  --  20/11/2026, OT #328
    #
    #  El tecnico detuvo una orden y en esta pantalla no se veia: la barra de
    #  progreso dibuja `bloqueada` en el mismo casillero que `en_sitio`, la
    #  tarjeta no decia por que estaba parada, y la unica pantalla que la
    #  destrababa era otra (`/supervisor-noc/planes-semanales`). La app no
    #  ofrece nada sobre una orden bloqueada --a proposito--, asi que la orden
    #  quedaba sin salida por ningun lado.
    #
    #  UNA CONSULTA PARA TODAS, no una por tarjeta. Y solo los que DETUVIERON:
    #  un bloqueo anotado sin parar el trabajo no necesita que nadie lo
    #  devuelva.
    bloqueos_abiertos = {}
    if todas:
        from campo.bloqueos import BloqueoDeTrabajo

        for b in (BloqueoDeTrabajo.objects
                  .filter(org=org, orden_id__in=[o.id for o in todas],
                          resuelto_en__isnull=True, detuvo_el_trabajo=True)
                  .select_related("abierto_por__user")):
            local = b.abierto_en.astimezone(zona)
            bloqueos_abiertos[b.orden_id] = {
                "quien": _nombre(b.abierto_por) if b.abierto_por_id else "",
                "desde": local.strftime("%H:%M" if local.date() == fecha
                                        else "%d/%m %H:%M"),
                "categoria": b.categoria or "",
                "motivo": b.motivo or "",
                "necesita": b.necesita or "",
            }

    #  POR QUE SE DEVOLVIO  --  21/11/2026, OT #281
    #
    #  Una orden devuelta decia «Corrección requerida» y nada mas: ni que se
    #  le pidio rehacer ni por que. El motivo existia --lo recibe el tecnico
    #  en el telefono y queda en el ticket del ISP-- y en la pantalla donde la
    #  oficina decide no se veia. Costo tres despliegues a ciegas: el usuario
    #  veia ordenes devueltas y nadie podia decir cual regla las devolvia.
    #
    #  SOLO MIENTRAS ESPERA LA CORRECCION: cuando el tecnico manda el reporte
    #  otra vez deja de estar en `requiere_correccion` y esto desaparece.
    #  LA ULTIMA devolucion, que es la que el tecnico tiene pendiente. Y una
    #  consulta para todas, no una por tarjeta.
    devoluciones = {}
    devueltas = [o for o in todas
                 if o.estado_validacion == OrdenTrabajo.REQUIERE_CORRECCION]
    if devueltas:
        #  CON SU PROPIO NOMBRE (21/11/2026). Se llamaba `ultimo`, igual que
        #  el diccionario de «quien la asigno» de arriba, y lo pisaba: con
        #  una sola orden devuelta en la pantalla, TODAS las demas pasaban a
        #  decir «sin registro» y la devuelta decia que la asigno quien la
        #  devolvio. `fila()` lee esa variable al armarse, despues de esto.
        ultima_devolucion = {}
        for ev in (EventoTrabajo.objects
                   .filter(org=org, orden_id__in=[o.id for o in devueltas],
                           tipo="correccion_requerida")
                   .select_related("profile__user").order_by("created_at")):
            ultima_devolucion[ev.orden_id] = ev
        for o in devueltas:
            ev = ultima_devolucion.get(o.id)
            if ev is None:
                continue
            datos = ev.datos if isinstance(ev.datos, dict) else {}
            esquema = getattr(o.tipo_trabajo_version, "esquema", None) or {}
            titulos = {e.get("id"): str(e.get("titulo") or "").strip()
                       for e in esquema.get("evidencias") or []
                       if isinstance(e, dict)}
            local = ev.created_at.astimezone(zona)
            devoluciones[o.id] = {
                #  Sin persona es la devolucion automatica.
                "quien": _nombre(ev.profile) if ev.profile_id else "el Supervisor",
                "cuando": local.strftime("%H:%M" if local.date() == fecha
                                         else "%d/%m %H:%M"),
                "rehacer": [titulos.get(r) or str(r)
                            for r in datos.get("requisitos_a_corregir") or []],
                "motivo": str(datos.get("observacion") or "").strip()[:500],
            }

    def fila(o) -> dict:
        quienes = sorted(o.asignaciones.all(),
                         key=lambda a: (not a.es_principal, _nombre(a.profile)))
        ids = [a.profile_id for a in quienes]
        ev = ultimo.get(o.id)
        if ev is None:
            por, por_nombre, cuando = "", "", None
        elif ev.tipo == "asignada_por_el_supervisor":
            por, por_nombre, cuando = SUPERVISOR, "Supervisor", ev.created_at
        else:
            por = PERSONA
            por_nombre = _nombre(ev.profile) if ev.profile_id else "Una persona"
            cuando = ev.created_at
        def hay(conjunto):
            return any((p, str(o.id)) in conjunto or (p, o.numero) in conjunto
                       for p in ids)

        if hay(al_telefono):
            aviso = AVISADO
        elif not set(ids) & con_telefono:
            aviso = SIN_TELEFONO
        elif hay(notificado):
            aviso = NO_LLEGO
        else:
            aviso = SIN_AVISO
        version = o.tipo_trabajo_version
        return {
            "id": str(o.id),
            "numero": o.numero,
            "tipo": getattr(getattr(version, "work_type", None), "nombre", "") or "",
            "barrio": R._localidad_de(o) or "",
            "prioridad": o.prioridad or "",
            "estado": o.estado_operativo,
            "estado_texto": o.get_estado_operativo_display(),
            "tecnicos": [_nombre(a.profile) for a in quienes],
            "asignada_por": por,
            "asignada_por_nombre": por_nombre,
            "asignada_en": cuando.astimezone(zona).isoformat() if cuando else None,
            "aviso": aviso,
            #  29/10/2026, pedido del usuario: el cliente, cuando vence y su
            #  lugar en el orden del dia (el que sigue la app).
            #  27/11/2026: el del CONTRATO si la orden tiene uno. En el
            #  proveedor la instalacion se abre sobre un cliente DE PASO, y la
            #  tarjeta decia su nombre («MARIO SABANAGRANDE»).
            "cliente": _cliente_del_contrato(o) or o.cliente_nombre or "",
            "asunto": asunto_de.get(o.id, ""),
            #  30/10/2026: el cuadro del seguimiento dice A DONDE va la
            #  cuadrilla (la orden en curso, o la que sigue).
            "direccion": o.cliente_direccion or "",
            #  DONDE QUEDA EL CLIENTE (05/11/2026). El usuario empezo a
            #  cargarle coordenadas a sus clientes y no las veia: la orden las
            #  guardaba desde siempre y no llegaban a ninguna pantalla.
            #
            #  `null` cuando la orden no las tiene, y eso NO se rellena con
            #  nada: no se geocodifica la direccion ni se usa la del barrio.
            #  Un punto inventado en el mapa se lee como un hecho, y mandar a
            #  un tecnico a una coordenada adivinada es peor que no mostrarle
            #  ninguna. La pantalla dice «sin ubicacion» y se puede corregir.
            "destino": ({"latitud": o.gps_lat, "longitud": o.gps_lng}
                        if o.gps_lat is not None and o.gps_lng is not None
                        else None),
            "vence_en": o.sla_vence_en.astimezone(zona).isoformat() if o.sla_vence_en else None,
            "orden_del_dia": (o.orden_del_dia if o.orden_del_dia_fecha == fecha else None),
            "siguiente": False,
            #  30/10/2026: cuanto lleva, y la regla de los 30 minutos.
            "tiempos": tiempos.get(o.id),
            "seguimiento": salud.get(o.id),
            "recordatorios": recordatorios.get(str(o.id), []),
            #  20/11/2026: si esta detenida, quien la paro y por que. `None`
            #  cuando no hay bloqueo abierto que haya detenido el trabajo.
            "bloqueo": bloqueos_abiertos.get(o.id),
            #  21/11/2026: si esta devuelta, quien, que se pidio rehacer y por
            #  que. `None` cuando no espera una correccion.
            "devolucion": devoluciones.get(o.id),
            #  30/10/2026 (`revision_del_cierre.py`): lo terminado que nadie
            #  valido trae lo que dice el Supervisor. Indica, no decide.
            "revision": revisiones.get(o.id),
            #  30/10/2026: una completada sin revision tiene que decir por que
            #  (aprobada y sin cerrar, sin presentar): en produccion la OT #3
            #  quedo asi, sin revision y sin poder llegar a Cerradas.
            "validacion": o.estado_validacion,
            "validacion_texto": o.get_estado_validacion_display(),
            #  La vuelta arma la clave de la decision: aprobar dos veces la
            #  misma vuelta es una sola decision; otra vuelta, otra.
            "vuelta": o.vuelta,
            #  27/11/2026: una instalacion que valida una persona la cierra el
            #  TECNICO con «Finalizar trabajo» (que cierra tambien el ticket).
            #  La pantalla no le ofrece «Cerrar» a la oficina.
            "la_cierra_el_tecnico": _la_cierra_el_tecnico(o),
        }

    def _es_instalacion(o) -> bool:
        version = getattr(o, "tipo_trabajo_version", None)
        return (getattr(getattr(version, "work_type", None), "labor", "") or "") == "instalacion"

    def _la_cierra_el_tecnico(o) -> bool:
        if o.estado_operativo != "completada_campo" or not _es_instalacion(o):
            return False
        try:
            from campo.instalacion import requiere_validacion_humana

            return requiere_validacion_humana(o)
        except Exception:                                        # noqa: BLE001
            return False

    def _cliente_del_contrato(o) -> str:
        #  Solo en instalaciones: las demas no tienen contrato y no se gasta
        #  una consulta por orden en preguntarlo.
        if not _es_instalacion(o):
            return ""
        try:
            from campo.contrato import vigente_de

            c = vigente_de(o)
        except Exception:                                        # noqa: BLE001
            return ""
        cliente = ((c.datos or {}).get("cliente") or {}) if c else {}
        return " ".join(x for x in (str(cliente.get("nombre") or "").strip(),
                                   str(cliente.get("apellido") or "").strip()) if x)

    def en_orden(lista):
        """EN EL ORDEN DE LA APP (29/10/2026): el que arma el Supervisor, con la
        misma regla que el telefono (`orden_del_dia.como_la_app`)."""
        return sorted(lista, key=lambda o: OD.como_la_app(o, fecha))

    def filas_de(lista):
        """Las filas en el orden de la app, con la SIGUIENTE marcada: la primera
        que todavia no empezo ni termino --la que el tecnico hace al llegar,
        o con la que arranca el dia--."""
        filas_ = [fila(o) for o in en_orden(lista)]
        siguiente = next((f for f in filas_ if f["estado"] in _activas()
                          and f["estado"] not in OD._empezadas()), None)
        if siguiente is not None:
            siguiente["siguiente"] = True
        return filas_

    por_jornada, sin_jornada = por_jornada_de(jornadas, receptores, ordenes)

    esperan = [
        o for o in (OrdenTrabajo.objects
                    .filter(org=org, estado_operativo__in=R.ESTADOS_QUE_ESPERAN,
                            asignaciones__isnull=True)
                    .select_related("tipo_trabajo_version__work_type"))
        if not R._para_otro_dia(o, fecha, zona)]

    labores = nombres_de_labor(org)
    tope = configuracion_de_reparto(org).tope_por_cuadrilla
    filas = [fila(o) for o in ordenes]
    por_que = _por_que_espera(org, fecha, esperan, labores) if esperan else {}
    personas = _personas_de(org, jornadas, reciben, por_jornada, zona)

    #  POR CUADRILLA (30/10/2026): sus novedades del dia, el material cargado,
    #  la primera orden sin reporte, el resumen y el log.
    novedades_de = {}
    for n in (N.NovedadDeCuadrilla.objects.filter(org=org, fecha=fecha)
              .select_related("jornada__cuadrilla", "profile__user", "org")):
        if n.jornada_id:
            novedades_de.setdefault(n.jornada_id, []).append(n)
    try:
        actas = {j.id: MD.acta_de(fecha, j.id) for j in jornadas}
        cargado = MD.cargadas(org, actas.values())
    except Exception:                                            # noqa: BLE001
        actas, cargado = {}, {}

    def sin_reporte_de(lista):
        o = next((o for o in lista if (salud.get(o.id) or {}).get("tipo") == SS.VENCIDO), None)
        return ({"numero": o.numero, "minutos": salud[o.id]["minutos_desde_la_referencia"]}
                if o is not None else None)

    #  DONDE ESTA CADA CUADRILLA (31/10/2026). Va en lo que Programacion ya
    #  carga --y ya refresca cada 15 s-- en vez de en una ruta aparte: el mapa
    #  se actualiza solo con el sondeo que existe, y no se abre una segunda
    #  superficie de permisos sobre el dato mas sensible. Esta ruta ya exige
    #  rol de gestion (`dia_publicado_views._exigir_gestion`).
    try:
        from campo import ubicacion_de_cuadrilla as UB
        posiciones = UB.de_las_cuadrillas(org, fecha, ahora=ahora)
    except Exception:                                            # noqa: BLE001
        logger.warning("Programacion: no se pudieron leer las posiciones")
        posiciones = {}

    def posicion_de(j):
        """La posicion de la cuadrilla: la MAS RECIENTE de su gente.

        Una cuadrilla es varias personas y un punto en el mapa. Se toma la mas
        fresca y se dice de quien es: promediar coordenadas inventaria un lugar
        donde no hay nadie, y mostrar la mas vieja seria decir que la cuadrilla
        esta donde ya no esta."""
        mejor = None
        for r in reciben[j.id]:
            p = posiciones.get(str(r["profile"].id))
            if p is None:
                continue
            if mejor is None or p["minutos"] < mejor["minutos"]:
                mejor = {**p, "de": _nombre(r["profile"])}
        return mejor

    def seguimiento_de(j):
        lista = por_jornada[j.id]
        try:
            sin_reporte = sin_reporte_de(lista)
            return {
                "resumen_del_dia": TD.resumen_de_la_cuadrilla(
                    lista, tiempos, asuntos=asunto_de, ahora=ahora, zona=zona,
                    fecha=fecha),
                "novedades": [N.a_json(n, ahora) for n in novedades_de.get(j.id, [])],
                "sin_reporte": sin_reporte,
                #  SOLO LO ABIERTO (30/10/2026, el usuario: «es el historial
                #  del ticket anterior, no tiene que salir»). Lo de una orden
                #  terminada vive en su tarjeta, en la pestaña Cerradas.
                "log": TD.log_del_dia(
                    [o for o in lista if o.estado_operativo not in
                     (*TD.TERMINADAS, OrdenTrabajo.CANCELADA)],
                    fecha=fecha, zona=zona, tiempos=tiempos,
                    novedades=novedades_de.get(j.id, []),
                    #  El material del dia no es seguimiento de una orden
                    #  (30/10/2026): se ve en la tarjeta de la cuadrilla.
                    material=None,
                    sin_reporte=sin_reporte, ahora=ahora),
            }
        except Exception:                                        # noqa: BLE001
            logger.warning("Programacion: no se pudo armar el seguimiento de una cuadrilla")
            return {"resumen_del_dia": None, "novedades": [], "sin_reporte": None, "log": []}

    return {
        "fecha": fecha.isoformat(),
        "cuadrillas": [{
            "jornada": str(j.id),
            "cuadrilla": j.cuadrilla.nombre,
            "labor": labores.get(j.labor, j.labor),
            #  La de apoyo (30/10/2026, labor-de-apoyo.md), con su nombre; vacia
            #  si no tiene.
            "apoyo": (labores.get(j.labor_de_apoyo, j.labor_de_apoyo)
                      if j.labor_de_apoyo else ""),
            "zonas": [z.nombre for z in j.zonas.all()],
            "tope": j.cuadrilla.tope_diario or tope,
            "ordenes": filas_de(por_jornada[j.id]),
            "personas": personas[j.id],
            #  None cuando nadie de la cuadrilla reporto: la pantalla dice
            #  «sin señal», que NO es lo mismo que «no se movio».
            "posicion": posicion_de(j),
            **seguimiento_de(j),
        } for j in jornadas],
        "con_alguien_que_no_sale": [fila(o) for o in en_orden(sin_jornada)],
        "esperan": [{
            "id": str(o.id), "numero": o.numero,
            "tipo": getattr(getattr(o.tipo_trabajo_version, "work_type", None),
                            "nombre", "") or "",
            "barrio": R._localidad_de(o) or "",
            "prioridad": o.prioridad or "",
            "motivo": por_que.get(str(o.id), ("", ""))[0],
            "por_que": por_que.get(str(o.id), ("", ""))[1],
        } for o in sorted(esperan, key=lambda o: (
            _RANGO_PRIORIDAD.get(o.prioridad or "", 3), o.numero))],
        #  La mas vieja primero: es la que lleva mas tiempo esperando.
        "por_revisar": [{**fila(o), "terminada_el": (
            o.completada_campo_en.astimezone(zona).strftime("%d/%m %H:%M")
            if o.completada_campo_en else "")} for o in por_revisar],
        "cuentas": {
            "publicadas": len(filas),
            #  LA FRANJA DE INDICADORES (31/10/2026). El codigo calcula, la
            #  pantalla muestra: una cuenta sumada en el navegador no se puede
            #  probar y cada pantalla la sumaria distinto.
            "cuadrillas": len(jornadas),
            #  Cuadrillas EN CAMINO, no ordenes: la pregunta es cuantas
            #  cuadrillas van en ruta.
            "en_camino": sum(1 for j in jornadas
                             if any(o.estado_operativo == OrdenTrabajo.EN_CAMINO
                                    for o in por_jornada[j.id])),
            "completadas": sum(1 for f in filas if f["estado"] in _terminadas()),
            "pendientes": sum(1 for f in filas if f["estado"] in _activas()),
            #  Entero, redondeado: el porcentaje se calcula UNA vez, aca.
            "cumplimiento": (round(100 * sum(1 for f in filas
                                             if f["estado"] in _terminadas()) / len(filas))
                             if filas else 0),
            "con_novedad": sum(1 for j in jornadas if novedades_de.get(j.id)),
            "por_el_supervisor": sum(1 for f in filas if f["asignada_por"] == SUPERVISOR),
            "por_personas": sum(1 for f in filas if f["asignada_por"] == PERSONA),
            "sin_registro": sum(1 for f in filas if not f["asignada_por"]),
            "avisadas": sum(1 for f in filas if f["aviso"] == AVISADO),
            "esperan": len(esperan),
            "por_revisar": len(por_revisar),
        },
    }
