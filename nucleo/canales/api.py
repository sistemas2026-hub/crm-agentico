# -*- coding: utf-8 -*-
"""
================================================================================
 CANAL API  -  el motor alcanzable por HTTP
================================================================================

Envoltorio delgado sobre nucleo/modelo/motor.py: no agrega logica de negocio,
solo expone POST /chat para que cualquier cliente HTTP (una pagina web, un
proxy de otro sistema, mas adelante un webhook real) pueda hablarle al motor
sin importar Python directamente.

Estado de sesion en memoria del proceso -- es el estado "caliente" del turno
(rapido, sin ida y vuelta a disco). La conversacion tambien se persiste
(nucleo/persistencia/db.py) para que un proceso aparte (un scheduler, por
ejemplo) pueda saber cuando fue el ultimo contacto sin depender de que este
proceso siga vivo -- pero si el proceso se reinicia, la sesion "caliente"
(nivel de verificacion, id_cliente ya resuelto) se pierde igual; solo el
historial de mensajes sobrevive.

Simplificacion deliberada de esta version: no hay verificacion automatica por
"posesion del canal" (el numero de telefono) como si tienen los scripts de
cli/ -- ahi es codigo ad-hoc fuera de nucleo/ (no puede vivir aca sin nombrar
un proveedor concreto). Generalizar eso -- una herramienta
'verifica_identidad' que se dispare sola al abrir la sesion, no por el
modelo -- queda pendiente. Por ahora toda sesion nueva arranca sin verificar
y se verifica DURANTE la conversacion, con una herramienta como
'verificar_identidad_por_cedula' si el rol la tiene.
================================================================================
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
from pathlib import Path
import contextlib
import threading
import uuid
import time
from datetime import date, datetime, timedelta, timezone

import requests
from flask import Flask, g, jsonify, request
from werkzeug.exceptions import HTTPException

from nucleo.canales import canal as canales
from nucleo.canales import en_vuelo
from nucleo.canales import (avisos, cotejo, media, transcripcion, vision,
                            whatsapp)
from nucleo.canales.errores import estado_http_de, fallo, mensaje_publico
from nucleo.relevo import desenlaces
from nucleo.relevo import historial as regla_historial
from nucleo.relevo import proyeccion
from nucleo.relevo import revalidacion
from nucleo.relevo import transiciones
from nucleo.relevo import autorizacion as autorizacion_relevo
from nucleo.relevo.control import control_efectivo
from nucleo.conectores import catalogo as conectores
from nucleo.config import editor, fuente
from nucleo.config.fusion import fusionar_roles, modelo_fusionado
from nucleo.canales import acciones_de_agente
from nucleo.config.organizacion import PLANTILLAS_DE_SALA, organizacion_de

#  Las salas que la pantalla sabe dibujar, para ofrecerlas al editar.
#
#  Son NOMBRES, no geometria: cuanto mide una sala y donde van sus muebles vive
#  en el frontend ('centro-mando/plantillas.js'), igual que los iconos de
#  'AreaDeTrabajo'. Esta lista existe para que un formulario pueda ofrecer las
#  opciones sin tenerlas escritas dentro, que es lo que obligaria a tocar dos
#  sitios cada vez que el catalogo crezca.
from nucleo.habilidades import analista
from nucleo.herramientas import http as ejecutor_http
from nucleo.herramientas import cuenta as ejecutor_cuenta
from nucleo.herramientas import localidades as sincronizador_localidades
from nucleo.herramientas import onu_por_mac
from nucleo.ingesta import corpus as ingesta
from nucleo.ingesta.docx import procesar
from nucleo.seguimiento import activar_onu
from nucleo.seguimiento import alta_de_cliente
from nucleo.seguimiento import borrador
from nucleo.seguimiento import contrato_del_proveedor
from nucleo.seguimiento import cierre_por_propuesta
from nucleo.seguimiento import cierre_por_validacion
from nucleo.seguimiento import coordenada_del_cliente
from nucleo.seguimiento import nota_en_el_ticket
from nucleo.seguridad import interruptor
from nucleo.seguridad import listas_blancas
from nucleo.seguridad import idempotencia
from nucleo.modelo import cliente, motor
from nucleo.observabilidad import consumo
from nucleo.observabilidad import eventos_consumo
from nucleo.persistencia import db as persistencia
from nucleo.recuperacion.busqueda import recuperar
from nucleo.recuperacion.prompt import piezas_del_system
from nucleo.seguimiento import agendamiento
from nucleo.seguimiento import avisos as avisos_proactivos
from nucleo.seguimiento import estado_escalada
from nucleo.seguimiento import operativo
from nucleo.seguimiento import buscar_cliente, encuesta, ticket_desde_dexter
from nucleo.seguimiento import importacion_io
from nucleo.persistencia import encuestas as encuestas_db
from nucleo.config.schema import MensajeAutomatico as _MensajeAutomatico
from nucleo.config.schema import COLORES_DE_ETIQUETA

MensajeAutomaticoVacio = _MensajeAutomatico()
from nucleo.seguimiento import verificacion_accion
from nucleo.seguimiento.forzado import (puede_intentar_algo, por_que_posponer,
                                        decidir_pedido_humano_de,
                                        pidio_hablar_con_humano,
                                        decidir_pedido_humano,
                                        escalada_forzada,
                                        motivos_por_hecho,
                                        PIDE_HUMANO, PREGUNTAR, CONFIRMA)
from nucleo.seguimiento import escalamiento
from nucleo.seguimiento import resumen
from nucleo.seguimiento import supervisor
from nucleo.seguridad import secretos
from nucleo.seguridad import verificacion
from nucleo.seguridad.verificacion import Sesion
from nucleo.observabilidad.registro import id_interno, ref_proveedor, ref_sesion, registrar

#  EL CHAT DEL SUPERVISOR NOC  --  dos topes, y los dos tienen motivo.
#
#  El de mensajes: quien llama arma el historial, y sin tope una conversacion
#  larga llegaria entera y se pagarian tokens por todo. Resumir es de Django; el
#  limite vive donde se gasta.
#
#  El de tiempo: mas largo que un turno de WhatsApp porque aqui quien espera es
#  un colaborador mirando una pantalla, no un cliente en una conversacion. Sigue
#  siendo un tope -- ninguna llamada al modelo queda sin limite (ver TIMEOUTS en
#  nucleo/modelo/cliente.py).
TOPE_MENSAJES_SUPERVISOR = 40
SEGUNDOS_TIMEOUT_SUPERVISOR = 120

app = Flask(__name__)

_configs: dict = {}    # tenant -> TenantConfig, cacheado por proceso
_servidas: dict = {}   # tenant -> (config_version servida, monotonic de la ultima comprobacion)
_sesiones: dict = {}   # canales.clave_sesion(tenant, canal, id_sesion) -> {"sesion": Sesion, "historial": [...]}

# ════════════════════════════════════════════════════════════════════════════
#  CONTROL DE CONCURRENCIA
#
#  El webhook contesta a Meta al instante y lanza UN HILO POR MENSAJE. Es
#  simple y tiene baja latencia, y con poco volumen alcanza. Lo que no tiene
#  es freno: cincuenta mensajes seguidos son cincuenta hilos, cada uno
#  llamando al modelo, abriendo su conexion y pegandole a los sistemas del
#  ISP. Nada limita eso hoy.
#
#  Dos problemas distintos, y por eso dos mecanismos:
#
#  1. ORDEN. Dos mensajes del MISMO cliente con medio segundo de diferencia
#     se atienden en paralelo, y el segundo puede contestarse antes que el
#     primero -- el cliente escribe "no tengo internet" y despues "ya volvio",
#     y recibe el diagnostico despues de la confirmacion. Eso no es un
#     problema de escala: la escala solo lo vuelve frecuente. El lock por
#     conversacion lo cierra, y va SIEMPRE PUESTO porque es correccion, no
#     capacidad.
#
#  2. AISLAMIENTO. Los datos de cada empresa ya estan aislados
#     (organization_id en cada consulta), pero la CAPACIDAD no: una empresa
#     con un corte masivo llena los hilos y las demas esperan detras. El
#     semaforo por tenant convierte la avalancha de una en una fila de esa
#     una. Nace APAGADO (max_turnos_simultaneos = None): encenderlo introduce
#     espera, y eso se decide por empresa y midiendo, no por defecto.
#
#  LIMITACION EXPLICITA DE ESTA FASE, Y NO ES UN DETALLE
#  -----------------------------------------------------
#  El lock y el semaforo son estructuras EN MEMORIA DE ESTE PROCESO. Hoy
#  alcanzan porque el motor corre con UN worker (gunicorn --workers 1). El dia
#  que haya dos workers, dos contenedores o escalado horizontal dejan de ser
#  globales:
#
#      worker A  ->  lock de la conversacion 123
#      worker B  ->  OTRO lock de la conversacion 123
#      los dos procesan a la vez
#
#  O sea que esto protege lo que hay, no lo que venga. Antes de subir a mas de
#  un worker hay que mover la exclusion a algo compartido -- un lock consultivo
#  de Postgres (pg_advisory_lock) sobre el id de la conversacion es lo mas
#  barato, porque la base ya esta y ya es el punto de serializacion de todo lo
#  demas. Queda dicho aca y no en un documento aparte: quien suba los workers
#  va a leer este archivo, no ese documento.
# ════════════════════════════════════════════════════════════════════════════

# clave de sesion -> [Lock, cuantos lo estan usando]. El contador es para
# poder BORRAR la entrada: sin eso el diccionario crece un lock por cada
# conversacion que existio, para siempre.
_locks_conversacion: dict = {}
_locks_maestro = threading.Lock()

# tenant -> (semaforo, tope con el que se creo). El tope se relee de la config
# en cada turno; si cambia, el semaforo se rehace. Lo que estaba en vuelo con
# el semaforo viejo no se pierde -- lo suelta en el suyo, que deja de usarse.
_semaforos_tenant: dict = {}
_semaforos_maestro = threading.Lock()

# Cuanto espera un turno por su lugar antes de rendirse. Generoso a proposito:
# rendirse deja al cliente sin respuesta, y eso es peor que tardar. El tope
# esta atado al timeout de gunicorn (180 s) -- pasarse de ahi solo cambia
# quien corta la llamada.
SEGUNDOS_ESPERA_TURNO = 150


@contextlib.contextmanager
def _turno_en_orden(tenant: str, clave, maximo):
    """
    El turno corre solo, y dentro del cupo de su empresa.

    ORDEN DE ADQUISICION: primero el lock de la conversacion, despues el
    semaforo del tenant. Al reves, los mensajes apilados de UN cliente
    ocuparian los cupos de toda la empresa mientras esperan su turno entre
    ellos. Siempre en este orden -- dos ordenes distintos es como se arma un
    abrazo mortal.

    Si no consigue lugar a tiempo levanta TimeoutError: quien llama decide.
    No se atiende igual "por si acaso": atender fuera de orden es justo lo que
    esto viene a impedir.
    """
    with _locks_maestro:
        par = _locks_conversacion.setdefault(clave, [threading.Lock(), 0])
        par[1] += 1
    lock = par[0]
    tomado = lock.acquire(timeout=SEGUNDOS_ESPERA_TURNO)
    try:
        if not tomado:
            raise TimeoutError("no se consiguio el turno de la conversacion")
        semaforo = None
        if maximo:
            with _semaforos_maestro:
                actual = _semaforos_tenant.get(tenant)
                if actual is None or actual[1] != maximo:
                    actual = (threading.BoundedSemaphore(maximo), maximo)
                    _semaforos_tenant[tenant] = actual
                semaforo = actual[0]
            if not semaforo.acquire(timeout=SEGUNDOS_ESPERA_TURNO):
                raise TimeoutError("la empresa esta en su tope de turnos simultaneos")
        try:
            yield
        finally:
            if semaforo is not None:
                semaforo.release()
    finally:
        if tomado:
            lock.release()
        with _locks_maestro:
            par[1] -= 1
            if par[1] <= 0:
                _locks_conversacion.pop(clave, None)

# Cuantos mensajes se vuelven a poner en contexto cuando este proceso no tiene
# la conversacion en memoria (un reinicio, un despliegue). Ver
# persistencia.historial_para_el_modelo.
#
# Veinte y no "todos": el historial en RAM crece de a poco durante una sesion
# viva, pero volcar una conversacion de 200 mensajes de golpe seria pagar de
# una vez un prompt que nadie decidio. Y no es config del tenant: es un
# equilibrio entre costo y memoria del MOTOR, igual para toda empresa.
MENSAJES_A_REHIDRATAR = 20

# Cada cuanto se le pregunta a la base si la version cambio. Acota las dos
# cosas que importan: cuanto puede quedarse vieja una config (este intervalo)
# y cuantas consultas agrega (una cada tantos segundos, no una por turno).
SEGUNDOS_ENTRE_COMPROBACIONES = 15.0


def _config_de(tenant: str):
    # La base manda; el YAML es semilla y respaldo. Ver nucleo/config/fuente.py.
    # Es la misma fila que escribe el editor (nucleo/config/editor.py), asi que
    # leer y guardar apuntan al mismo lugar.
    #
    # Ademas de vaciarse cuando guarda la interfaz (olvidar_config), este cache
    # COMPRUEBA la version contra la base cada tantos segundos. Es lo que
    # arregla el caso silencioso: 'cli/cargar_config.py' escribe en la base
    # desde otro proceso -- o desde otra maquina-- y no puede avisarle a este.
    # Sin la comprobacion, el motor seguia sirviendo la config vieja sin error,
    # sin aviso y sin forma de notarlo salvo reiniciando. Paso el 25/08/2026:
    # se probo dos veces contra un motor que no podia haber tomado el cambio.
    ahora = time.monotonic()
    servida = _configs.get(tenant)

    if servida is not None:
        version, comprobada_en = _servidas.get(tenant, (None, 0.0))
        if ahora - comprobada_en < SEGUNDOS_ENTRE_COMPROBACIONES:
            return servida
        try:
            en_base = fuente.version_en_base(tenant)
        except Exception as e:
            # No poder comprobar la version no es motivo para cortar una
            # conversacion: se sigue sirviendo lo que ya hay y se reintenta en
            # el proximo intervalo. Una config de hace un minuto es mucho mejor
            # que un turno fallido.
            registrar("config", "no se pudo comprobar la version; se sigue con la servida",
                      tenant=tenant, version=version, error=e)
            _servidas[tenant] = (version, ahora)
            return servida
        if en_base == version:
            _servidas[tenant] = (version, ahora)
            return servida
        registrar("config", "la base tiene otra version: recargando",
                  tenant=tenant, en_base=en_base, servida=version)
        _configs.pop(tenant, None)

    # Se pregunta la version ANTES de bajar la config, no despues. Si alguien
    # guarda entre las dos consultas, quedar con la version vieja anotada
    # provoca una recarga de mas en el proximo intervalo; al reves quedaria
    # anotada una version mas nueva que la que se sirve, y no se recargaria
    # nunca -- que es justo el bug que esto viene a cerrar.
    try:
        version = fuente.version_en_base(tenant)
    except Exception:
        version = None
    _configs[tenant] = fuente.cargar(tenant)
    _servidas[tenant] = (version, ahora)
    return _configs[tenant]


def _evidencias_de(tenant: str, conversation_id: str | None) -> int:
    """
    Cuantas imagenes mando el cliente en esta conversacion.

    Solo el NUMERO: quien lea el ticket necesita saber que hay fotos para ir a
    buscarlas, no recibirlas ahi. Las imagenes ya se guardan colgadas de la
    conversacion desde antes (ver _guardar_adjunto); esta etapa no las
    interpreta, solo las cuenta.

    Nunca rompe el turno: sin el conteo la ficha sale igual, con una linea
    menos.
    """
    if not conversation_id:
        return 0
    try:
        with persistencia.sesion(tenant) as (cur, _org):
            cur.execute(
                """select count(*) as n from asistente.media
                   where conversation_id = %s and tipo = 'image'""",
                (conversation_id,))
            fila = cur.fetchone()
        return int((fila or {}).get("n") or 0)
    except Exception as e:                            # noqa: BLE001
        registrar("escalamiento", "no se pudieron contar las evidencias", error=e)
        return 0


def _primer_mensaje_del_cliente(historial: list[dict]) -> str:
    """
    Lo primero que escribio el cliente, sin resumir.

    Es el respaldo cuando no hay resumen del evaluador. No es tan bueno como
    una sintesis, pero es de el y es cierto -- que es mas de lo que se puede
    decir de un texto de relleno. Misma eleccion que ya hace la bandeja
    (conversaciones/[id]/+page.svelte::primerPedido); aca se repite para el
    ticket de la operacion, que a diferencia de la pantalla no tiene el
    historial a mano para resolverlo solo.
    """
    for mensaje in historial or []:
        if mensaje.get("role") == "user" and (mensaje.get("content") or "").strip():
            return mensaje["content"].strip()
    return ""


def _mensaje_de_escalada(config, motivo: str | None) -> str:
    """
    Lo que se le dice al cliente al pasarlo a una persona.

    El del motivo si lo hay, y si no el general. No todos los motivos son una
    queja: el texto generico habla de una molestia, y suena mal cuando el
    cliente pidio un tramite y todo salio bien -- visto el 28/08/2026 con un
    cambio de clave de WiFi, donde el cliente no se habia quejado de nada.

    Nunca queda vacio por elegir mal la clave: un motivo sin texto propio cae
    al generico, que siempre existe.
    """
    esc = config.escalamiento
    propio = (esc.mensajes_por_motivo or {}).get(motivo or "", "")
    return (propio or esc.mensaje or "").strip()


def _pregunta_de_cierre(config) -> str:
    """
    Lo que se le pregunta al cliente antes de cerrarle la conversacion.

    Vacio si el tenant no la declaro, y entonces se cierra como antes. No hay
    texto de reserva a proposito: los otros mensajes de reserva existen porque
    quedarse callado seria peor, y aca callarse significa exactamente lo que
    la empresa pidio -- no preguntar.
    """
    return (config.conversaciones.pregunta_antes_de_cerrar or "").strip()


def _pregunta_pide_humano(config) -> str:
    """
    Lo que se le pregunta al cliente cuando SUENA a que querria una persona
    pero no la pidio.

    Vacia si el tenant no la declaro, y entonces no se pregunta nunca: el
    comportamiento de siempre. Ver Escalamiento.pregunta_pide_humano.
    """
    return (config.escalamiento.pregunta_pide_humano or "").strip()


def _decidir_pedido_humano(config, historial):
    """
    (decision, evidencia) de los tres niveles.

    El cuerpo se mudo a nucleo/seguimiento/forzado.py cuando aparecio un
    segundo llamador (cli/evaluar.py): una sola implementacion, o la prueba
    termina midiendo su propia copia. Se deja este nombre porque lo usan
    varios puntos de este archivo.
    """
    return decidir_pedido_humano_de(config, historial)


# Lo que se le dice al modelo segun como haya terminado la comprobacion. El
# estado lo calcula el codigo; esto solo lo traduce a una instruccion, porque
# saber "ACCION_CONFIRMADA" no le dice al modelo que hacer con eso.
#
# El texto de ACCION_CONFIRMADA es el mas importante de los cuatro: confirmar
# que el equipo reinicio NO es confirmar que el cliente tiene internet. Ese
# dato no lo tiene ningun endpoint -- lo tiene el cliente, y hay que
# preguntarselo.
_INSTRUCCION_VERIFICACION = {
    verificacion_accion.CONFIRMADA:
        "El equipo hizo lo que se le pidio y volvio a responder. Eso NO "
        "significa que el cliente ya tenga servicio: preguntale si le volvio, "
        "con esas palabras, y espera su respuesta antes de dar nada por "
        "resuelto.",
    verificacion_accion.NO_CONFIRMADA:
        "Se midio y el efecto no aparecio. NO le digas que quedo resuelto y "
        "NO repitas la accion. El caso pasa a una persona del equipo.",
    verificacion_accion.NO_VERIFICABLE:
        "No se pudo comprobar -- no que haya fallado, sino que no hubo con "
        "que medir. No afirmes que se resolvio ni que no se resolvio; dile al "
        "cliente que estas confirmando y que un compañero sigue el caso.",
    verificacion_accion.PENDIENTE:
        "Todavia no se puede comprobar: hace falta que pase mas tiempo. NO "
        "afirmes que quedo resuelto. Si el cliente pregunta, dile que estas "
        "esperando para confirmar.",
}


def _resolver_verificacion_pendiente(config, tenant: str, estado: dict) -> dict | None:
    """
    Mide y cierra la verificacion que dejo un turno anterior, si ya vencio.

    Devuelve None cuando no hay nada que comprobar. Si hay, devuelve el estado
    calculado, la nota que se le inyecta al modelo, y --cuando corresponda-- el
    motivo con el que hay que escalar.

    Corre al empezar el turno y no al final del anterior por lo unico que
    importa: el equipo necesita minutos para volver, y bloquear el turno
    esperandolo deja al cliente mirando "escribiendo" por algo que no depende
    de nosotros. Cuando vuelve a escribir, el plazo ya paso.
    """
    conversacion = estado.get("conversacion_id")
    if not conversacion:
        return None
    pendiente = persistencia.verificacion_pendiente_de(tenant, conversacion)
    if not pendiente:
        return None

    herramienta = next((h for h in config.herramientas
                        if h.nombre == pendiente["herramienta"]), None)
    if herramienta is None or not herramienta.verificacion:
        # La herramienta dejo de declarar verificacion (cambio de config entre
        # un turno y otro). No se puede medir contra un criterio que ya no
        # existe, y dejarla pendiente para siempre trabaria el cierre.
        persistencia.resolver_verificacion(
            tenant, pendiente["id"], verificacion_accion.NO_VERIFICABLE,
            "la herramienta ya no declara como comprobarse", None,
            pendiente["intentos"])
        return None

    if not pendiente["vencida"]:
        return {"estado": verificacion_accion.PENDIENTE,
                "nota": _nota_verificacion(pendiente["herramienta"],
                                           verificacion_accion.PENDIENTE, "")}

    intentos = int(pendiente["intentos"]) + 1
    medicion_posterior = motor.medir_para_verificar(
        config, herramienta.verificacion, estado["sesion"],
        config.identidad.slug, config.variables_tenant)
    resultado, por_que = verificacion_accion.evaluar(
        herramienta.verificacion.comprobaciones,
        pendiente["medicion_previa"] or {}, medicion_posterior,
        intentos, int(pendiente["max_intentos"]))
    persistencia.resolver_verificacion(
        tenant, pendiente["id"], resultado, por_que, medicion_posterior, intentos)
    if resultado in (verificacion_accion.NO_CONFIRMADA, verificacion_accion.NO_VERIFICABLE):
        #  CONDICION 4 (PRD §2, Fase D): el efecto no aparecio, o no se pudo
        #  medir -- sin verificacion posible, una persona. La herramienta
        #  pierde la autonomia ganada en esta empresa, si la tenia.
        _degradar_autonomia(tenant, pendiente["herramienta"], "una verificacion no confirmo el efecto",
                            {"verificacion": str(pendiente["id"])})
    # El 'por que' queda en la fila (resolver_verificacion), no en el log: lo
    # arma la medicion de un equipo externo y puede traer sus datos.
    registrar("verificacion", "accion comprobada",
              herramienta=pendiente["herramienta"], resultado=resultado,
              intento=intentos, max_intentos=pendiente["max_intentos"],
              verificacion_id=str(pendiente["id"]))

    salida = {"estado": resultado,
              "nota": _nota_verificacion(pendiente["herramienta"], resultado, por_que)}
    if (resultado in (verificacion_accion.NO_CONFIRMADA,
                      verificacion_accion.NO_VERIFICABLE)
            and herramienta.verificacion.escalar_si_no_confirma):
        salida["motivo_escalada"] = herramienta.verificacion.escalar_si_no_confirma
        salida["por_que"] = f"'{pendiente['herramienta']}' termino en {resultado}: {por_que}"
    return salida


def _cerrar_el_traspaso(config, tenant: str, conversation_id, mensaje_id,
                        respuesta: str, id_sesion: str, *, evaluador_fallo: bool,
                        se_intento: bool, caso_creado: bool,
                        ticket_creado: bool, reservado: bool = False) -> str:
    """
    Decide en que termino el traspaso, lo deja escrito, y --si no quedo
    confirmado-- impide que la respuesta lo prometa.

    Devuelve el texto que de verdad sale al cliente.

    LA GARANTIA, EN UNA LINEA: el texto del tenant solo REEMPLAZA al del
    modelo dentro de la rama de escalada. Cuando esa rama no corre --porque el
    evaluador se cayo-- el modelo queda libre de prometer lo que quiera, y el
    02/09/2026 prometio "tu caso ya quedo en manos de un colaborador humano"
    sin caso, sin ticket y sin escalada. Esto cierra esa puerta desde afuera.

    NO_DETERMINADO no se convierte en escalada: no se toca
    'escalada_a_humano' --eso pausaria al bot y afirmaria un traspaso que no
    ocurrio-- pero la conversacion queda marcada para que una persona la mire,
    que es un registro real y no una promesa.
    """
    estado, por_que = estado_escalada.calcular(
        evaluador_fallo, se_intento, caso_creado, ticket_creado)
    if not estado or not conversation_id:
        return respuesta

    necesita_persona = estado == estado_escalada.NO_DETERMINADO
    persistencia.registrar_estado_escalada(
        tenant, conversation_id, estado, por_que, necesita_atencion=necesita_persona)
    registrar("escalamiento", "traspaso registrado",
              conversation_id=str(conversation_id), estado=estado)

    if estado == estado_escalada.CONFIRMADO:
        return respuesta
    # Con el control humano reservado en la base, prometer una persona es
    # cierto aunque no haya caso ni ticket: la conversacion ya esta en la cola
    # de personas. El estado NO_CONFIRMADO queda anotado igual (el efecto
    # externo fallo), pero la respuesta no se reemplaza.
    if reservado:
        return respuesta

    # No quedo confirmado: la respuesta no puede prometer una persona. Se
    # revisa SOLO en este camino, que es lo que vuelve segura la comparacion
    # por frases -- en un turno normal ni se ejecuta.
    frase = estado_escalada.promete_traspaso(
        respuesta, config.escalamiento.frases_de_traspaso)
    if not frase:
        return respuesta

    registrar("escalamiento", "la respuesta prometia un traspaso sin nada registrado: se reemplaza",
              conversation_id=str(conversation_id),
              mensaje_id=str(mensaje_id) if mensaje_id else None)
    respuesta = _mensaje_si_no_quedo(config)
    if mensaje_id:
        # El mensaje ya se guardo con el texto del modelo: sin esto, la
        # bandeja mostraria la promesa que el cliente nunca recibio.
        try:
            persistencia.actualizar_contenido_mensaje(tenant, mensaje_id, respuesta)
        except Exception as e:
            registrar("persistencia", "no se pudo corregir el mensaje", error=e)
    return respuesta


def _hay_verificacion_pendiente(tenant: str, conversation_id) -> bool:
    """
    Si esta conversacion tiene una accion ejecutada y todavia sin comprobar.

    Ante la duda dice que NO hay: un fallo al leer la base no puede dejar
    conversaciones imposibles de cerrar para siempre. Es la eleccion menos
    mala de las dos -- la otra es un cliente atrapado.
    """
    if not conversation_id:
        return False
    return bool(persistencia.verificacion_pendiente_de(tenant, conversation_id))


def _nota_verificacion(herramienta: str, resultado: str, por_que: str) -> str:
    """El resultado, ya calculado, en la forma en que el modelo lo recibe."""
    detalle = f" ({por_que})" if por_que else ""
    return ("(Nota del sistema, no del cliente) Comprobacion de "
            f"'{herramienta}': {resultado}{detalle}. "
            + _INSTRUCCION_VERIFICACION.get(resultado, ""))


def _mensaje_de_cierre(config) -> str:
    """
    Lo que se le dice al cliente cuando el mismo da el caso por resuelto.

    El de reserva vive aca por lo mismo que el de la escalada fallida: es el
    ultimo mensaje de la conversacion, y quedarse callado por tener un campo
    vacio en la config seria terminar mal un caso que salio bien.
    """
    return ((config.escalamiento.mensaje_cierre_cliente or "").strip()
            or "Listo, cierro tu caso. Si necesitas algo mas, escribime "
               "cuando quieras.")


def _mensaje_si_no_quedo(config) -> str:
    """
    Lo que se le dice al cliente cuando el traspaso NO se pudo registrar.

    Tiene que pedirle que vuelva a escribir, y no es por cortesia: la
    conversacion no quedo marcada, asi que el reintento ocurre en el proximo
    turno -- y el proximo turno empieza con un mensaje suyo. Sin ese mensaje
    no hay reintento y el caso no existe para nadie.

    El texto es del tenant, pero el de reserva vive aca: es justo el momento
    en que algo ya fallo, y quedarse callado por tener un campo vacio en la
    config seria fallar dos veces.
    """
    return ((config.escalamiento.mensaje_si_falla or "").strip()
            or "No pude dejar registrado tu caso en este momento. Escribeme "
               "de nuevo en un par de minutos y lo intento otra vez.")


def olvidar_config(tenant: str) -> None:
    """Descarta la copia cacheada para que el proximo turno relea de la base.
    Se llama tras cada guardado del editor: sin esto, un cambio hecho desde la
    interfaz no se veria hasta reiniciar el proceso.

    Se descarta en vez de reemplazarse por lo que devolvio el editor, aunque
    sea el mismo objeto: asi lo que se sirve es siempre lo que quedo ESCRITO,
    y un guardado que no llego a la base se nota en el siguiente turno en vez
    de quedar tapado por una copia en memoria que dice lo contrario."""
    _configs.pop(tenant, None)
    _servidas.pop(tenant, None)


_TOKEN_SERVICIO = os.environ.get("MOTOR_SERVICE_TOKEN")
if _TOKEN_SERVICIO:
    registrar("auth", "MOTOR_SERVICE_TOKEN activo: /chat, /agentes y el resto de "
                      "rutas internas exigen el token de servicio.")
else:
    registrar("auth", "MOTOR_SERVICE_TOKEN no esta configurado -- las rutas "
                      "internas quedan abiertas a quien alcance el motor por red. Ver "
                      "DESPLIEGUE.md, 'Autenticar /chat y /agentes en el motor'.")

# Rutas que se autentican con OTRO mecanismo (no el token de servicio), asi
# que quedan afuera de la comprobacion de abajo:
#   - el webhook de WhatsApp: Meta lo firma (verify_token en el handshake,
#     X-Hub-Signature-256 en los mensajes), y Meta no puede mandar un header
#     nuestro -- exigirselo lo dejaria afuera a el, no a un atacante.
#   - /salud: lo pega el healthcheck de Dokploy, sin credenciales, y no
#     devuelve nada mas que {"estado": "ok"}.
_RUTAS_SIN_TOKEN = {"/salud"}
_PREFIJOS_SIN_TOKEN = ("/canales/whatsapp/",)


@app.before_request
def _exigir_token_de_servicio():
    """
    Hoy lo unico que separa /chat, /agentes y el resto de internet es el
    'PathPrefix' de una regla de Traefik -- una sola capa, cuando el resto
    del proyecto usa dos por principio (PRD.md 7.4: las reglas duras se
    aplican en codigo, no solo en la configuracion de alrededor). Una regla
    mal escrita al agregar un dominio y cualquiera puede conversar con el
    asistente a costa de la empresa, o leer como esta configurado cada
    agente. Ver DESPLIEGUE.md.

    Si 'MOTOR_SERVICE_TOKEN' no esta configurado, no se bloquea nada -- el
    valor por defecto no puede romper un despliegue que todavia no cargo la
    variable (arranque local, el compose de desarrollo). Una vez cargada,
    es fail-closed: falta o no coincide, 401.
    """
    if not _TOKEN_SERVICIO:
        return None
    if request.path in _RUTAS_SIN_TOKEN or request.path.startswith(_PREFIJOS_SIN_TOKEN):
        return None
    recibido = request.headers.get("X-Servicio-Token", "")
    if recibido != _TOKEN_SERVICIO:
        return jsonify({"error": "Token de servicio invalido o ausente."}), 401
    return None


@app.before_request
def _autor_de_la_edicion():
    """
    QUIEN edita, para el historial de la config (13/11/2026). El proxy del
    CRM manda 'autor' armado desde la SESION (lib/server/v2/autor.js) en el
    cuerpo, o en la query para un DELETE, que no lleva cuerpo. Solo se
    ANOTA: no autoriza nada ni cambia que se puede editar -- eso lo sigue
    decidiendo el proxy (solo ADMIN) y el token de servicio de arriba. Lo
    lee editor.anotar_version; se limpia al terminar el pedido.
    """
    if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
        return None
    cuerpo = request.get_json(silent=True)
    autor = cuerpo.get("autor") if isinstance(cuerpo, dict) else None
    autor = autor if isinstance(autor, str) else request.args.get("autor")
    if autor and autor.strip():
        g.token_autor_edicion = editor.AUTOR_DE_LA_EDICION.set(autor.strip()[:120])
    return None


@app.teardown_request
def _soltar_autor_de_la_edicion(_error=None):
    token = g.pop("token_autor_edicion", None)
    if token is not None:
        editor.AUTOR_DE_LA_EDICION.reset(token)


@app.errorhandler(Exception)
def _error_no_manejado(e):
    """
    Una excepcion que ninguna ruta atrapo. Sin esto Flask la registra con su
    traza completa, y la ultima linea de una traza es str(e): un error de
    PostgreSQL con el valor que fallo, uno de requests con la URL. Ver
    nucleo/observabilidad/registro.py (D20).

    LOS HTTPException NO SON FALLOS DEL MOTOR y conservan su codigo: un 404 de
    ruta inexistente, un 405, o cualquier abort(401/403/409/503) sigue siendo
    ese codigo, nunca un 500. Se responden con un JSON generico (el nombre
    estandar del codigo) en vez de la pagina HTML de werkzeug, que repite la
    'description' de quien hizo abort(); y se conservan sus cabeceras propias
    (Allow en un 405, WWW-Authenticate en un 401). Las redirecciones de ruteo
    (308 por la barra final) pasan tal cual.

    Las rutas que devuelven su error con jsonify(..., 4xx) ni pasan por aca:
    eso es una respuesta, no una excepcion.
    """
    if isinstance(e, HTTPException):
        if e.code is None or e.code < 400:
            return e
        respuesta = jsonify({"error": e.name})
        respuesta.status_code = e.code
        for nombre, valor in e.get_headers():
            if nombre.lower() not in ("content-type", "content-length"):
                respuesta.headers[nombre] = valor
        return respuesta
    registrar("http", "error no manejado", metodo=request.method,
              ruta=request.url_rule.rule if request.url_rule else None, error=e)
    return jsonify({"error": "Error interno del motor."}), 500


def _error_al_guardar(e: Exception):
    """Todo lo que no sea un problema de la configuracion en si (la base
    inalcanzable, el tenant sin cargar) es un fallo del servidor, no del
    formulario: no se devuelve 400 porque no hay nada que el usuario pueda
    corregir escribiendo distinto."""
    return fallo(500, "guardado_fallido", "No se pudo guardar la configuracion en la base.",
                 componente="editor", e=e)


def _agente_supervisor_json(config) -> dict | None:
    """
    El supervisor (nucleo/seguimiento/supervisor.py) no es un Rol real: no
    esta en config.roles, no tiene 'puede_consultar' ni conversa con nadie --
    revisa en segundo plano cada conversacion que se cierra y propone aportes
    al manual. Se arma a mano (no via _agente_json, que asume un Rol de
    verdad) para que la pantalla de Agentes pueda mostrar que existe, sin
    forzarlo al mismo molde de tarjeta editable que un agente conversacional.

    Solo aparece si el manual esta configurado -- mismo guard que
    supervisor.revisar(), que sin 'manual.casos' ni siquiera llama al modelo.
    """
    if not config.manual.casos:
        return None
    return {
        "nombre": "supervisor",
        "descripcion": (
            "Revisa cada conversacion cerrada y propone aportes al manual de "
            "procedimientos. No conversa con nadie ni tiene herramientas: "
            "corre solo, y cada aporte queda pendiente hasta que una persona "
            "lo aprueba o lo descarta desde /manual."),
        "modelo": config.llm.overrides.get("rol:supervisor"),
        "automatico": True,
        "herramientas": [],
    }


def _agente_json(nombre: str, rol, config) -> dict:
    herramientas = motor.herramientas_del_rol(config, rol)
    return {
        "nombre": nombre,
        "descripcion": rol.descripcion.strip(),
        #  Para personas (13/11/2026): ver Rol.nombre_visible. Vacios = la
        #  pantalla cae a la clave y al cargo.
        "nombre_visible": rol.nombre_visible,
        "resumen": rol.resumen,
        "pausado": rol.pausado,
        "area": rol.area,
        "cargo": rol.cargo,
        "orientado_a": rol.orientado_a,
        #  Lo que el formulario edita desde el 02/11/2026: para que al abrir la
        #  edicion se vea lo que el agente ya tiene, no un default.
        "atiende": rol.atiende,
        "exige_verificacion": rol.exige_verificacion,
        "nunca_revelar": list(rol.nunca_revelar),
        "motivos_escalada": list(rol.motivos_escalada),
        "en_el_router": nombre in next(
            (h.areas_destino or [] for h in config.herramientas if h.deriva_rol), []),
        # El system prompt REAL, partido en piezas con su origen. Sin esto,
        # para saber por que un agente contesto algo hay que reconstruirlo de
        # memoria cruzando cuatro secciones de la configuracion -- y el
        # trabajo termina en el prompt aunque la causa este en otro lado (ver
        # 'confirmar_identidad' faltante en la base, agosto 2026).
        "prompt_piezas": piezas_del_system(config, nombre),
        "herramientas": [
            {
                "nombre": h.nombre, "descripcion": h.descripcion.strip(), "tipo": h.tipo,
                #  Para personas (13/11/2026): ver Herramienta.resumen. La
                #  'descripcion' de arriba le habla al modelo.
                "resumen": h.resumen,
                "campos_permitidos": rol.campos_permitidos.get(h.nombre, []),
                # Lo que separa mirar de HACER. 'agendar_visita_tecnica' crea
                # una visita real, con costo y logistica; en la tarjeta se veia
                # igual que una consulta porque este dato no viajaba. Es lo
                # primero que hay que ver para revisar que puede hacer un
                # agente, no un detalle.
                "solo_lectura": h.solo_lectura,
                #  DECLARADO, NO APLICADO: el validador se lo exige a toda
                #  escritura y nada lo frena en ejecucion (motor.py, comentario
                #  de _ejecutar_propuesta_de_accion). Se sigue mandando por
                #  compatibilidad; la pantalla NO debe leerlo como "pide
                #  confirmacion" -- hasta el 13/11/2026 lo hacia, y afirmaba un
                #  freno que no existe.
                "requiere_confirmacion": h.requiere_confirmacion,
                #  EL freno real (13/11/2026): con True el motor no ejecuta, deja
                #  la accion pendiente hasta que una persona la apruebe. Si un
                #  agente la hace sola por autonomia ganada lo dice
                #  /reportes/autonomia-ganada (por agente), no este campo.
                "aprobacion_humana": h.aprobacion_humana,
                "irreversible": h.irreversible,
                #  True por omision (falla cerrado): False solo si la empresa la
                #  DECLARO no critica. Un True no es una clasificacion hecha.
                "critica": h.critica,
            }
            for h in herramientas
        ],
    }


def _sesion_nueva(tenant: str, id_sesion: str, canal: str,
                  horas_inactividad: int | None = None) -> dict:
    """
    El estado en memoria de una conversacion que el proceso no tenia, LEIDO
    de la base cuando hay una conversacion abierta con esta persona.

    Sin esto, un reinicio del motor equivalia a borrarle la memoria al
    asistente en mitad de una conversacion: la marca de escalamiento se perdia
    y el bot volvia a atender a alguien a quien ya se le habia dicho que lo
    pasaba con una persona, y la verificacion se perdia y habia que pedirle la
    cedula de nuevo.

    Lo que NO se rehidrata es el historial de mensajes: son dos decisiones
    distintas. El escalamiento y la identidad son estado, chico y acotado; el
    historial es contexto que viaja al modelo en cada turno y crece sin techo.
    Restaurarlo se puede hacer, pero cambia el costo de cada llamada y merece
    decidirse aparte.

    Un fallo al leer NO impide atender: se arranca en blanco, que es
    exactamente lo que pasaba antes. Peor que empezar sin memoria es no
    contestarle a un cliente.
    """
    estado = {"sesion": Sesion(identificador_canal=id_sesion),
              "historial": [], "escalada": False, "caso_id": None, "rol_activo": None,
              "repreguntado_agendamiento": False, "nota_pendiente": None,
              # Un agendamiento que quedo a medias, para poder retomarlo en el
              # turno siguiente aunque el modelo no vuelva a pedir escalar.
              "agendamiento_pendiente": None,
              # Distinto de 'escalada': esa se apaga a proposito cuando no hay
              # humano a quien esperar (ver mas abajo), y sin esta bandera esa
              # misma pausa apagada volvia a habilitar la evaluacion en el
              # turno siguiente y se creaba un caso duplicado.
              "ya_escalada": False,
              # Esta conversacion ya tuvo su vuelta extra antes de escalar
              # (ver escalamiento.merece_un_intento).
              #
              # YA NO VIVE SOLO EN MEMORIA, y este comentario decia lo
              # contrario hasta el 27/09/2026. Se persiste en
              # 'datos_sesion' --ver CAMPOS_ROUTING_PERSISTIBLES en
              # nucleo/seguridad/verificacion.py-- porque "si el motor se
              # reinicia se concede un intento mas" no era un costo
              # aceptable: cada despliegue le regalaba una vuelta extra a
              # CADA conversacion en curso, y una conversacion que siempre
              # recibe una vuelta mas no escala nunca. Se escribe en el
              # mismo turno que la decide (_persistir_routing), que es
              # la mitad que la cuarta auditoria encontro faltando.
              "intento_antes_de_escalar": False,
              # La conversacion abierta de este usuario, si ya habia una.
              "conversacion_id": None,
              # Por que se escalo, para que el aviso de la pausa siga
              # hablando el mismo idioma que el del traspaso.
              "motivo_escalada": None,
              # Ya se le pregunto al cliente si se puede cerrar. Vive en
              # memoria, como 'intento_antes_de_escalar': si el motor se
              # reinicia se le vuelve a preguntar una vez, que es el error
              # barato de los dos posibles.
              "cierre_propuesto": False}
    try:
        previo = persistencia.estado_de_conversacion_abierta(
            tenant, canal, id_sesion, horas_inactividad)
    except Exception as e:
        registrar("sesion", "no se pudo leer el estado previo",
                  tenant=tenant, canal=canal, sesion=ref_sesion(id_sesion), error=e)
        return estado
    if not previo:
        return estado

    # La pausa solo tiene sentido si hay un HUMANO al que esperar. Una
    # conversacion escalada pero agendada sola (nucleo/seguimiento/
    # agendamiento.py) no tiene caso de BottleCRM abierto que la retome --
    # pausarla la dejaria muda con ese cliente para siempre.
    estado["escalada"] = previo["escalada"] and previo["necesita_atencion_humana"]
    # Sin el 'and': lo que interesa aca no es si el bot esta en pausa, sino si
    # esta conversacion YA tiene un caso creado. Son cosas distintas.
    #
    # Y POR ESO TAMBIEN MIRA 'caso_id', no solo la bandera de escalada.
    #
    # 'escalada_a_humano' dejo de significar "tiene caso" el dia que se pudo
    # devolver una conversacion al asistente: 'devolver_al_asistente' la apaga
    # pero NO cierra el caso, a proposito -- sigue abierto para que cuando el
    # cliente diga que ya quedo se cierren los tres juntos.
    #
    # El camino en memoria ya lo tenia bien: al devolver, api.py apaga la
    # pausa y deja 'ya_escalada' como estaba, con su comentario explicando que
    # es lo que evita un segundo caso. Lo que se perdia era al RECONSTRUIR la
    # sesion desde la base, donde 'ya_escalada' volvia en false. O sea que la
    # proteccion vivia solo en memoria -- y con autodeploy encendido este
    # proceso se reinicia varias veces por dia.
    #
    # La secuencia es corta: escala (caso A abierto) -> una persona responde y
    # devuelve -> el motor se reinicia -> el cliente escribe -> el bot no
    # resuelve y escala -> caso B, con el A todavia abierto. Y escalar() no
    # comprueba nada: siempre crea uno.
    #
    # Cuando el caso se cierra DE VERDAD no hace falta nada de esto: la rama
    # de atender_turno que detecta el cierre pone 'ya_escalada' en false a
    # mano, y ahi un caso nuevo es legitimo y no un duplicado.
    estado["ya_escalada"] = bool(previo["escalada"] or previo["caso_id"])
    estado["caso_id"] = previo["caso_id"]
    # Cual es la conversacion en curso. Hace falta ANTES de que el turno
    # cree la suya: el camino pausado decide si un "ok" del cliente puede
    # cerrar el caso, y para eso tiene que poder preguntar por esta fila.
    estado["conversacion_id"] = previo["conversation_id"]
    estado["motivo_escalada"] = previo["motivo_escalada"]
    # Se guarda tal cual vino de la base, sin validar todavia contra la
    # config (esta funcion no la recibe) -- atender_turno() la revalida
    # antes de usarla, por si el rol cambio o se borro desde entonces.
    estado["rol_activo"] = previo["rol_efectivo"]

    # La identidad se restaura solo mientras la conversacion siga ABIERTA (es
    # la unica que devuelve la consulta): al cerrarse, la siguiente empieza de
    # cero y hay que verificar otra vez. Esa es la frontera -- se continua una
    # conversacion, no se recuerda a una persona para siempre.
    if previo["id_cliente"]:
        estado["sesion"].verificado = True
        estado["sesion"].nivel = max(estado["sesion"].nivel, 1)
        estado["sesion"].id_cliente = previo["id_cliente"]
        estado["sesion"].nombre = previo["nombre_cliente"]
        # Y los identificadores tecnicos que capturo la verificacion (el
        # serial de la ONU, la interfaz). Sin esto la conversacion volvia
        # verificada pero MUDA para cualquier herramienta que los necesite:
        # el cliente recibia un diagnostico a ciegas y nada lo denunciaba
        # -- la guarda fallaba cerrado y el modelo seguia por el camino
        # alternativo. Visto en produccion el 15/08/2026.
        for campo, valor in (previo.get("datos_sesion") or {}).items():
            if campo in Sesion.CAMPOS_PERSISTIBLES and valor:
                setattr(estado["sesion"], campo, valor)

    # El estado de ROUTING se restaura SIEMPRE, tambien sin identidad
    # resuelta -- fuera del 'if' de arriba a proposito. El anti-rebote se
    # llena al derivar, que pasa antes de que nadie verifique nada: dejarlo
    # dentro habria protegido solo a las conversaciones ya verificadas y
    # ninguna otra. Ver Sesion.CAMPOS_ROUTING_PERSISTIBLES.
    #
    # La copia de listas y el que no todo lo persistido sea una lista los
    # resuelve la funcion, que vive junto a la declaracion de los campos y por
    # eso se puede probar sin base. Ver verificacion.rehidratar_routing.
    verificacion.rehidratar_routing(estado["sesion"], previo.get("datos_sesion"))
    # Y la vuelta extra antes de escalar viaja con ella: desde el 26/09/2026
    # sobrevive a un reinicio del motor, que con --workers 1 y autodeploy le
    # regalaba una posposicion mas a cada conversacion en curso.
    estado["intento_antes_de_escalar"] = bool(
        getattr(estado["sesion"], "intento_antes_de_escalar", False))

    visitadas = getattr(estado["sesion"], "areas_visitadas", [])
    registrar("sesion", "se retoma la conversacion abierta",
              conversation_id=str(previo["conversation_id"]),
              escalada=bool(previo["escalada"]),
              verificado=bool(previo["id_cliente"]),
              areas_visitadas=list(visitadas))
    return estado


def _sincronizar_respuesta_en_memoria(historial: list[dict], desde: int,
                                      respuesta: str) -> None:
    """Deja la ULTIMA respuesta del asistente agregada en este turno (a partir
    del indice 'desde') con el texto que de verdad salio. No toca lo anterior
    al turno ni agrega nada si el turno no produjo respuesta."""
    for msg in reversed(historial[desde:]):
        if msg.get("role") == "assistant":
            if msg.get("content") != respuesta:
                msg["content"] = respuesta
            return


# --- D24: el control puede cambiar mientras el modelo piensa -----------------
#
# La compuerta de B3.3b lee el control ANTES de llamar al modelo, y el modelo
# tarda segundos. Si en ese intervalo una persona interviene, la respuesta que
# vuelve se calculo con un control que ya no existe. Por eso el turno guarda que
# autorizo (conversacion y relevo_version) y lo vuelve a comprobar en dos
# puntos, siempre fuera de cualquier transaccion:
#
#   1. al volver del modelo, antes de guardar la respuesta o tocar la memoria;
#   2. justo antes del POST a Meta (whatsapp_webhook).
#
# PUNTO DE NO RETORNO: una intervencion impide todo envio de la IA cuyo POST al
# proveedor todavia no empezo cuando la intervencion queda durable. Un POST que
# ya estaba en vuelo puede completar. No se sostiene una transaccion abierta
# esperando a Meta (P-A); la garantia absoluta pediria una reserva durable de
# salida (outbox), que no es de esta fase.
#
# Contadores por proceso, para que operaciones vea si esto pasa seguido. Los
# logs llevan el id de la conversacion y versiones: nunca el telefono ni el
# contenido.
contadores_relevo = {"control_no_determinado": 0,
                     "respuesta_ia_descartada_por_cambio_de_control": 0,
                     "accion_ia_cancelada_por_cambio_de_control": 0}


def _contar_relevo(evento: str, **campos) -> None:
    contadores_relevo[evento] = contadores_relevo.get(evento, 0) + 1
    # Campos con nombre y no un texto armado: ver nucleo/observabilidad/registro.py (D20).
    registrar("relevo", "contador", contador=evento, **campos)


def _autorizacion_de(control_actual: dict | None) -> dict:
    """Lo que autorizo el turno: la conversacion abierta (None si no habia) y
    su relevo_version (0 si no habia: una conversacion nueva nace en 0)."""
    if control_actual is None:
        return {"conversation_id": None, "relevo_version": 0}
    return {"conversation_id": control_actual["conversation_id"],
            "relevo_version": control_actual["relevo_version"]}


def _turno_sigue_autorizado(tenant: str, canal: str, id_sesion: str,
                            autorizacion: dict, *, exigir_ia: bool) -> bool:
    """
    True solo si la conversacion sigue abierta, es la misma, no cambio de
    relevo_version y (si se pide) su control efectivo sigue siendo 'ia'. Si la
    base no responde, False: falla cerrado.

    'exigir_ia' es False en el segundo punto porque el mismo turno puede haber
    escalado (y entonces el control es humano con la version que ESE turno
    escribio, que ya esta en la autorizacion): lo que se compara es que nadie
    mas haya movido la version.
    """
    try:
        actual = persistencia.control_de_conversacion_abierta(tenant, canal, id_sesion)
    except Exception as e:
        _contar_relevo("control_no_determinado",
                       conversation_id=id_interno(autorizacion.get("conversation_id")),
                       punto="al_revalidar", error=e)
        return False
    return autorizacion_relevo.regla_turno(autorizacion, actual, exigir_ia=exigir_ia)


def _escalada_sigue_vigente(tenant: str, escalada: dict) -> bool:
    """SYNC_ESCALADA (autorizacion.regla_escalada), leido de la base. Si la base
    no responde, False: falla cerrado."""
    try:
        vigencia = persistencia.vigencia_de_escalada(
            tenant, escalada["conversation_id"], escalada["version"],
            autorizacion_relevo.INVALIDAN_ESCALADA)
    except Exception as e:
        _contar_relevo("control_no_determinado",
                       conversation_id=id_interno(escalada.get("conversation_id")),
                       punto="vigencia_de_escalada", error=e)
        return False
    return autorizacion_relevo.regla_escalada(vigencia)


def _efecto_del_turno(tenant: str, canal: str, id_sesion: str, estado: dict, que: str, *,
                      clase: str = autorizacion_relevo.AUTONOMO_IA) -> bool:
    """
    D25: si un efecto que escribe, originado por este turno, todavia puede
    empezar. Se pregunta justo antes de iniciarlo. Las reglas de cada clase
    viven en nucleo/relevo/autorizacion.py; aca solo se lee la base.

    Una denegacion AUTONOMO_IA dura todo el turno: despues de una intervencion
    la IA no vuelve a preguntar ni reintenta. SYNC_ESCALADA no se revoca por
    eso: su obligacion es de la escalada, no de la IA.
    """
    autorizacion = estado["autorizacion_turno"]
    if clase == autorizacion_relevo.SYNC_ESCALADA:
        escalada = estado.get("escalada_del_turno")
        permitido = bool(escalada) and _escalada_sigue_vigente(tenant, escalada)
    elif clase == autorizacion_relevo.AUTOMATICO_EN_PAUSA:
        permitido = _turno_sigue_autorizado(tenant, canal, id_sesion, autorizacion, exigir_ia=False)
    elif autorizacion.get("revocada"):
        permitido = False
    else:
        permitido = _turno_sigue_autorizado(
            tenant, canal, id_sesion, autorizacion,
            exigir_ia=not autorizacion.get("legado_retomado"))
        if not permitido:
            autorizacion["revocada"] = True
    if not permitido:
        _contar_relevo("accion_ia_cancelada_por_cambio_de_control",
                       conversation_id=id_interno(autorizacion.get("conversation_id")),
                       version=autorizacion.get("relevo_version"), efecto=que, clase=clase)
    return permitido


def eventos_identidad_de(llamadas) -> list[dict]:
    """Los eventos del embudo de identidad que dejo el turno, listos para la
    base: lo que motor.evento_identidad clasifico, mas la herramienta. Funcion
    aparte para poder afirmarla sin hilo ni base."""
    return [dict(l["identidad"], herramienta=l.get("herramienta"))
            for l in (llamadas or []) if l and l.get("identidad")]


def _quitar_respuesta_de_memoria(historial: list, desde: int | None = None) -> None:
    """Saca de la memoria lo que produjo el modelo en este turno y deja el
    mensaje del cliente. 'desde' es el largo antes del modelo; sin el, se corta
    despues del ultimo mensaje del cliente."""
    if desde is None:
        ultimos = [i for i, m in enumerate(historial) if m.get("role") == "user"]
        if not ultimos:
            return
        del historial[ultimos[-1] + 1:]
        return
    del historial[desde:]


class _CierreCancelado(Exception):
    """El cierre por confirmacion no empieza: cambio el control (D25)."""


# Lo que un rol que NO puede verificar no tiene por que estar pidiendo. Sin
# tildes y en minuscula, porque asi se compara.
_PIDE_IDENTIDAD = ("cedula", "documento de identidad", "numero de documento",
                   "dni", "numero de identificacion", "tu documento")

# Lo que se le dice al modelo al reencauzarlo. No es un regaño ni una regla
# nueva: es la que YA tiene, repetida en el unico momento en que se puede
# comprobar que no la siguio.
INSTRUCCION_REENCAUZAR = (
    "AVISO INTERNO (no se lo menciones al cliente): en tu respuesta anterior "
    "le pediste un dato de identidad, y vos no verificas identidad ni tenes "
    "herramienta para hacerlo. El dato que te de no lo vas a poder usar. "
    "Llama a derivar_a_area con el area que corresponda: alli SI se verifica "
    "y alli se le va a pedir lo que haga falta. No le anuncies el pase ni le "
    "pidas que espere. "
    "Y si la descripcion de derivar_a_area te pide verificar identidad antes "
    "de derivar: esa condicion es para los roles que SI pueden verificarla. "
    "No es tu caso. Si esperas a verificar, esta conversacion no avanza nunca."
)


def _sin_tildes(texto: str) -> str:
    reemplazos = {"a": "áà", "e": "éè", "i": "íì", "o": "óò", "u": "úùü"}
    salida = texto.lower()
    for llano, acentuadas in reemplazos.items():
        for x in acentuadas:
            salida = salida.replace(x, llano)
    return salida


def _derivo_en_este_turno(config, rol: str, llamadas) -> bool:
    """Se llamo una herramienta que deriva, EN ESTE TURNO.

    No es lo mismo que "ya no pide identidad": una respuesta que deja de
    nombrar la cedula sin derivar tampoco resolvio nada, y contarla como
    derivacion vuelve inutil la medicion que justifica esta guarda.
    """
    cfg_rol = (getattr(config, "roles", None) or {}).get(rol)
    if cfg_rol is None:
        return False
    catalogo = {h.nombre: h for h in getattr(config, "herramientas", []) or []}
    derivadoras = {n for n in (getattr(cfg_rol, "puede_consultar", None) or [])
                   if n in catalogo and getattr(catalogo[n], "deriva_rol", None)}
    return any((l or {}).get("herramienta") in derivadoras for l in (llamadas or []))


def debe_reencauzar_a_derivacion(config, rol: str, respuesta: str, llamadas) -> bool:
    """
    Este turno pidio un dato de identidad SIN poder verificarlo ni haber
    derivado?

    DE DONDE SALE. El 22/09/2026, en produccion, 'cliente_final' le pidio a un
    cliente el nombre y el "DNI" para darse de baja, el cliente los mando, y
    el asistente volvio a pedirlos. Ocho horas dando vueltas, cero
    herramientas. Su instruccion dice tres veces que no verifica y que derive
    a facturacion; ademas 'DNI' no aparece en ninguna parte de esa
    instruccion. El modelo se invento un flujo.

    POR QUE NO ALCANZA EL PROMPT, dicho por el propio PRD (7.4): el prompt es
    guia, nunca la garantia. Ya hay tres frases ahi y no bastaron. Lo que
    puede garantizar algo es el codigo, y este es el unico momento en que se
    puede COMPROBAR que no la siguio: cuando la respuesta ya esta escrita.

    TRES CONDICIONES, Y LAS TRES HACEN FALTA:

      no puede verificar   ninguna herramienta suya declara verifica_identidad.
                           Si puede, pedir la cedula es su trabajo y no hay
                           nada que corregir.
      no derivo            si derivo, quien contesta es el area -- y el area SI
                           debe pedirla. Prohibirselo marcaria como falla el
                           comportamiento correcto (se probo, y fallaba).
      pide identidad       la frase pide el dato. Nombrar la cedula para decir
                           "en facturacion te la van a pedir" no alcanza: eso
                           queda cubierto por la condicion de arriba, porque
                           para decirlo tuvo que derivar.
    """
    cfg_rol = (getattr(config, "roles", None) or {}).get(rol)
    if cfg_rol is None:
        return False
    catalogo = {h.nombre: h for h in getattr(config, "herramientas", []) or []}
    suyas = [catalogo[n] for n in (getattr(cfg_rol, "puede_consultar", None) or [])
             if n in catalogo]
    if any(getattr(h, "verifica_identidad", False) for h in suyas):
        return False
    if not any(getattr(h, "deriva_rol", None) for h in suyas):
        # Sin a donde derivar, reencauzar solo produciria otra vuelta igual.
        return False
    derivadoras = {h.nombre for h in suyas if getattr(h, "deriva_rol", None)}
    if any((l or {}).get("herramienta") in derivadoras for l in (llamadas or [])):
        return False
    texto = _sin_tildes(respuesta or "")
    return any(p in texto for p in _PIDE_IDENTIDAD)


def decision_del_router(rol_evaluado: str, rol_final: str, sesion,
                        cfg_rol, llamadas) -> dict:
    """
    Los campos con los que queda registrado POR QUE este turno derivo, o por
    que no.

    ESTA SEPARADA PARA PODER PROBARLA, y no es un detalle de estilo: el
    corredor de casos dorados (cli/evaluar.py) llama a motor.responder()
    DIRECTO y no pasa por atender_turno, asi que nada de lo que se agregue
    alrededor del modelo lo ven los casos dorados. Una funcion pura si se
    puede probar sin base, sin modelo y sin red.

    SIN PII: numeros y nombres de rol. 'identidad' dice en que estado quedo el
    turno, nunca con que dato se llego a el -- la cedula que el cliente ofrece
    no aparece por ningun lado.
    """
    if sesion is not None and getattr(sesion, "verificado", False):
        identidad = "verificada"
    elif sesion is not None and getattr(sesion, "id_cliente_pendiente", None):
        # Localizada pero SIN confirmar: es el estado intermedio que existe
        # justo para que esta distincion se pueda auditar despues.
        identidad = "candidata"
    else:
        identidad = "sin_verificar"
    return {
        "rol": rol_evaluado,
        "identidad": identidad,
        "herramientas_disponibles": len(getattr(cfg_rol, "puede_consultar", None) or []),
        "herramientas_usadas": len(llamadas or []),
        # Vacio cuando no derivo. Se compara contra el rol EVALUADO, no contra
        # una bandera: si el turno termino en otra area, eso es la derivacion.
        "derivo_a": rol_final if rol_final != rol_evaluado else "",
    }


def atender_turno(config, tenant: str, rol: str, id_sesion: str,
                  mensaje: str, canal: str, profile_id: str | None = None,
                  nombre_colaborador: str = "",
                  evento_id: str | None = None,
                  conversacion_ya_guardada: str | None = None) -> dict:
    """
    Un turno, atendido EN ORDEN y dentro del cupo de su empresa.

    Es un envoltorio fino sobre el turno de verdad (`_atender_turno`), y esta
    separado para no reindentar quinientas lineas -- no para esconder nada.
    Todo lo que decide el turno sigue abajo; lo unico que pasa aca es esperar
    el lugar.

    POR QUE ACA Y NO EN EL WEBHOOK: por esta funcion entran los TRES caminos
    --el webhook de WhatsApp, /chat y la devolucion a la IA-- y el orden hay
    que sostenerlo en los tres. Ponerlo en el webhook dejaria a los otros dos
    sin proteccion y con la sensacion de que la tienen.

    Si no consigue lugar en `SEGUNDOS_ESPERA_TURNO` devuelve 'sin_turno' y NO
    atiende: contestar fuera de orden es lo que esto viene a impedir, y
    contestar tarde de mas es peor que no contestar -- el cliente ya escribio
    otra cosa. Queda en el log, que es donde se ve si el tope quedo corto.
    """
    clave = canales.clave_sesion(tenant, canal, id_sesion)
    maximo = getattr(config.limites, "max_turnos_simultaneos", None)
    try:
        with _turno_en_orden(tenant, clave, maximo):
            return _atender_turno(config, tenant, rol, id_sesion, mensaje, canal,
                                  profile_id, nombre_colaborador, evento_id,
                                  conversacion_ya_guardada)
    except TimeoutError as e:
        registrar("turno", "no se consiguio lugar para atender el turno",
                  tenant=tenant, canal=canal, tope=maximo, error=e)
        return {"respuesta": "", "verificado": False, "pausada": True,
                "sin_turno": True}


def _persistir_routing(tenant, conversacion_id, estado) -> None:
    """
    El UNICO escritor del estado de routing del turno.

    Se llama dos veces: despues de la derivacion --que llena
    'areas_visitadas'-- y despues de la decision de posponer. Las dos pasan por
    aca para que compartan la regla de "una escritura por CAMBIO": la segunda no
    repite lo que la primera ya dejo.

    Y ESCRIBE LA VUELTA EXTRA EN EL TURNO EN QUE SE DECIDE.

    POR QUE EXISTE, y no alcanzaba el bloque de persistencia de mas arriba:
    ese bloque corre ANTES de esta decision dentro del mismo turno (medido el
    27/09/2026 por la cuarta auditoria: el guardado esta cerca de la linea
    2039 y la decision cerca de la 2312, las dos en _atender_turno). O sea que
    el flag puesto en este turno recien se escribia en el turno SIGUIENTE, que
    es justo el turno en que se consume -- y un despliegue entre los dos
    seguia regalandole una vuelta extra a cada conversacion en curso, que es
    exactamente el defecto que este mecanismo vino a cerrar.

    Solo escribe cuando hubo posposicion, asi que el turno normal no paga
    ninguna escritura extra -- el mismo criterio del otro bloque.

    NUNCA rompe el turno: un fallo de persistencia no puede dejar sin
    respuesta a quien esta esperando.
    """
    sesion = estado.get('sesion')
    if sesion is None or not conversacion_id:
        return
    try:
        routing = verificacion.routing_a_persistir(sesion)
        #  UNA escritura por CAMBIO, no una por sitio de llamada. Los dos
        #  bloques que persisten el routing en este turno --el de la derivacion
        #  y este-- pasan por aca, y el segundo no repite lo que el primero ya
        #  dejo. La quinta auditoria (27/09/2026) midio que sin esto el turno
        #  que pospone despues de derivar hacia DOS idas a la base, la segunda
        #  un superconjunto de la primera, cuando el diseño dice una.
        if routing and routing != estado.get("_routing_persistido"):
            persistencia.guardar_estado_routing(tenant, conversacion_id, routing)
            estado["_routing_persistido"] = dict(routing)
    except (Exception, SystemExit) as e:                      # noqa: BLE001
        #  SystemExit ADEMAS de Exception, y no es paranoia: la capa de
        #  conexion la lanza (nucleo/persistencia/conexion.py, cuando falta una
        #  variable de entorno) y NO hereda de Exception, asi que un
        #  'except Exception' la deja escapar y el turno muere sin contestarle
        #  a quien esta esperando. Es la deuda D11 de CLAUDE.md, y el resto del
        #  repo ya la resolvio asi en cinco lugares (db.py, reloj.py,
        #  programador/ejecutor.py). La quinta auditoria midio que esta funcion
        #  era el sexto sitio y le faltaba.
        registrar("persistencia", "no se pudo guardar la posposicion", error=e)


def _aplicar_posposicion(config, rol_cfg, estado, *, forzado: bool,
                         motivo: str | None) -> bool:
    """
    Aplica la decision de posponer una escalada, y devuelve si se pospuso.

    ESTA FUNCION EXISTE PARA QUE LA DECISION SE PUEDA MEDIR POR SU EFECTO.
    Vivia inline en _atender_turno, y el 26/09/2026 el auditor independiente
    demostro que eso dejaba el enganche sin ninguna prueba que lo cubriera:
    aplico cinco mutaciones --entre ellas 'ya_intento=False', que pospone en
    CADA turno y no escala nunca-- y la guarda quedo EN VERDE con las cinco,
    porque solo podia afirmar sobre el texto del fuente. Extraida, el ciclo
    de dos vueltas se afirma como efecto: ver
    tests/test_escalada_del_rol_de_entrada.py::prueba_7.

    Lo que no cambia: la decision entera sigue siendo de
    forzado.por_que_posponer y aca no se recompone ninguna condicion.
    'ya_intento' sale del estado de la sesion, que es lo que convierte la
    posposicion en UNA vuelta y no en una espera sin final.
    """
    razon, nota = por_que_posponer(
        config, rol_cfg, estado["historial"],
        forzado=forzado,
        ya_intento=estado["intento_antes_de_escalar"],
        motivo=motivo or "")
    if not razon:
        return False
    estado["intento_antes_de_escalar"] = True
    # En la sesion tambien, porque es lo que se persiste: sin esta linea la
    # vuelta se consumiria solo en memoria y un reinicio la regalaria de nuevo.
    if estado.get("sesion") is not None:
        estado["sesion"].intento_antes_de_escalar = True
    estado["nota_pendiente"] = nota
    # Evento FIJO y la razon como campo: registro.py exige texto constante en
    # el evento (tests/test_registro_sin_pii.py), y asi se busca 'se pospone'
    # en el log y se filtra por razon.
    registrar("escalamiento", "se pospone una vuelta antes de escalar",
              conversation_id=id_interno(estado.get("conversacion_id")),
              razon=razon, motivo=motivo)
    return True


def _atender_turno(config, tenant: str, rol: str, id_sesion: str,
                   mensaje: str, canal: str, profile_id: str | None = None,
                   nombre_colaborador: str = "",
                   evento_id: str | None = None,
                   conversacion_ya_guardada: str | None = None) -> dict:
    """
    Un turno completo de conversacion: pausa por escalamiento, modelo,
    persistencia y evaluacion de escalamiento.

    Se extrajo de /chat sin cambiarle el comportamiento para que el webhook de
    WhatsApp (mas abajo) haga lo MISMO en vez de una copia parecida. Un canal
    con su propia version de esta logica se desincroniza: es exactamente como
    aparecio el bot que seguia contestando despues de escalar.

    'profile_id': quien pregunta, cuando /chat lo resolvio (app web). None en
    el webhook de WhatsApp -- ahi no hay un colaborador del CRM de por medio,
    solo se propaga a asistente.tool_calls.profile_id para la auditoria por
    persona (ver supabase/202608180800_tool_calls_profile_id.sql).

    'evento_id': el identificador ESTABLE del mensaje entrante, cuando el canal
    tiene uno. En WhatsApp es el wamid, y es estable porque Meta reentrega el
    mismo mensaje con el mismo id -- por eso sirve como identidad de la
    solicitud para el control de repeticion de operaciones externas (ver
    nucleo/seguridad/idempotencia.py). En /chat no existe: ahi el turno recibe
    un identificador propio y el control protege el reintento DENTRO del turno,
    no la reentrega del turno entero. Eso esta dicho tambien en la migracion,
    y no se disimula: la garantia vale lo que valga este dato.

    Devuelve {'respuesta', 'verificado', 'pausada'}. Levanta motor.ErrorMotor
    si el rol o el mensaje no son atendibles -- quien llama decide si eso es un
    400 (HTTP) o una linea de registro (webhook, donde no hay a quien
    devolverle un error).

    'conversacion_ya_guardada': el id de la conversacion cuando el mensaje
    entrante YA ESTA en la base y este turno no tiene que volver a escribirlo.
    Existe por un solo caso: devolverle la conversacion a la IA cuando el
    cliente escribio mientras la tenia una persona. Ese mensaje se guardo
    cuando llego; atenderlo ahora sin esto lo dibujaria DOS VECES en el hilo.

    Apagado por defecto, y eso es lo que importa: el webhook y /chat no pasan
    nada, asi que su camino no cambia en un solo byte. Los seis lugares donde
    el turno guarda el mensaje del cliente --uno por rama-- pasan por el mismo
    ayudante de abajo, que sin la bandera hace exactamente lo de siempre.

    'canal' se normaliza ANTES de cualquier lectura o escritura: un canal
    desconocido levanta canales.CanalInvalido sin haber tocado la base ni la
    memoria. /chat ya lo valida antes de llamar; esto cubre a cualquier otro
    llamador.
    """

    def _guardar_del_cliente(*extra, **opciones):
        """El mensaje entrante, guardado UNA SOLA VEZ.

        Devuelve (conversation_id, message_id), igual que registrar_mensaje:
        dos ramas usan el primero para cerrar el caso y el camino normal usa
        el segundo para colgarle el adjunto a la burbuja correcta.

        Con 'conversacion_ya_guardada' no escribe nada y devuelve ese id con
        message_id en None -- no hay burbuja nueva a la que colgarle nada,
        porque el mensaje ya estaba.
        """
        if conversacion_ya_guardada:
            return conversacion_ya_guardada, None
        return persistencia.registrar_mensaje(
            tenant, canal, id_sesion, rol, "user", mensaje, *extra,
            origen="cliente", **opciones)

    clave = canales.clave_sesion(tenant, canal, id_sesion)
    canal = clave[1]
    # Antes de nada: si la conversacion anterior de esta persona quedo abierta
    # pero ya paso el plazo de inactividad, se la resume y se la cierra. Asi el
    # turno que sigue empieza limpio en vez de pegarse a un hilo de dias --
    # medido el 18/08/2026, uno llego a 67 mensajes y 180 horas mezclando tres
    # problemas, y el modelo terminaba repitiendo preguntas ya contestadas y
    # citando mediciones de cuatro horas antes como si fueran de ahora.
    # La hora en que ESTE mensaje llego. Se toma antes de todo -- del cierre
    # por inactividad, del modelo, de las herramientas-- porque es lo unico
    # que despues permite saber cuanto espero el cliente. Ver el comentario en
    # persistencia.registrar_mensaje: sin esto los dos mensajes del turno
    # quedaban sellados al terminar, y la base decia 0.1s de espera SIEMPRE.
    llego_en = datetime.now(timezone.utc)

    horas = config.limites.horas_inactividad_cierra
    if horas:
        try:
            vencida = persistencia.conversacion_vencida(tenant, canal, id_sesion, horas)
            if vencida:
                previo = vencida["resumen_previo"] or ""
                #  Se reusa solo si cuenta todo; si hubo mensajes despues, se
                #  redacta de nuevo y el previo queda de respaldo: si el nuevo
                #  no sale, mejor el de antes que ninguno.
                texto = ((previo if vencida.get("resumen_vigente", True) else "")
                         or resumen.redactar(config, vencida["historial"])
                         or previo)
                persistencia.guardar_resumen(tenant, vencida["conversation_id"], texto)
                # La sesion en memoria tambien se descarta: si no, el turno
                # nuevo arrancaria con el historial viejo igual y el cierre no
                # habria servido de nada.
                _sesiones.pop(clave, None)
                registrar("conversacion", "cerrada por inactividad y resumida",
                          conversation_id=str(vencida["conversation_id"]),
                          horas=horas, caracteres_resumen=len(texto))
        except Exception as e:
            registrar("conversacion", "no se pudo cerrar por inactividad", error=e)

    nueva = clave not in _sesiones
    if nueva:
        _sesiones[clave] = _sesion_nueva(tenant, id_sesion, canal, horas)
    estado = _sesiones[clave]
    # Quien esta escribiendo, para poder firmar a su nombre lo que se escriba
    # en un sistema externo. Se refresca en CADA turno y no solo al abrir la
    # conversacion: la misma sesion puede retomarla otra persona del equipo, y
    # firmar con el nombre de quien la abrio seria atribuirle algo que no
    # escribio.
    if nombre_colaborador:
        estado["sesion"].nombre_colaborador = nombre_colaborador

    # Poner al modelo en contexto cuando este proceso no tiene memoria de esta
    # persona -- porque es la primera vez, o porque el motor se reinicio.
    #
    # SON DOS COSAS DISTINTAS Y VAN EN ESTE ORDEN:
    #
    #   1. el resumen de la conversacion ANTERIOR, ya cerrada (si la hubo)
    #   2. los ultimos mensajes de la conversacion EN CURSO, si sigue abierta
    #
    # Primero lo viejo, despues lo reciente: es el orden en que ocurrio, y es
    # el que evita que el modelo confunda una cosa con la otra. Justamente eso
    # paso el 07/09/2026 -- sin el paso 2, el unico contexto era el resumen de
    # hacia seis horas, y el asistente contesto sobre esa falla en vez de la
    # conversacion de television que tenia nueve minutos.
    if nueva and not estado["historial"]:
        anterior = persistencia.resumen_anterior(tenant, canal, id_sesion)
        if anterior:
            texto_previo, horas_previo = anterior
            estado["historial"].append(
                resumen.como_contexto(texto_previo, horas_previo))

        # El hilo en curso. Solo si hay una conversacion abierta: si no la
        # hay, no hay nada que retomar y el resumen de arriba es todo el
        # contexto que corresponde.
        if estado.get("conversacion_id"):
            retomado = persistencia.historial_para_el_modelo(
                tenant, estado["conversacion_id"], MENSAJES_A_REHIDRATAR)
            if retomado:
                estado["historial"].extend(retomado)
                registrar("sesion", "se retomo el historial: el proceso no lo tenia en memoria",
                          conversation_id=str(estado["conversacion_id"]),
                          mensajes=len(retomado))

    # --- si la conversacion ya se derivo a otra area, seguir ahi -------------
    # Solo aplica cuando el rol que pide el LLAMADOR ya es cliente_final (para
    # WhatsApp, siempre lo mismo hoy): nunca se pisa un rol interno/colaborador
    # con uno derivado. 'rol_activo' se revalida contra la config actual, no
    # se confia ciegamente en lo que quedo grabado -- un rol pudo borrarse o
    # cambiar de 'orientado_a' desde la ultima vez.
    nota_continuidad = None
    rol_pedido = config.roles.get(rol)
    if (rol_pedido is not None and rol_pedido.orientado_a == "cliente_final"
            and estado.get("rol_activo")):
        rol_activo_cfg = config.roles.get(estado["rol_activo"])
        if rol_activo_cfg is not None and rol_activo_cfg.orientado_a == "cliente_final":
            # Si ademas el historial en memoria esta vacio (se perdio en un
            # reinicio -- ver _sesion_nueva(), no rehidrata mensajes), el
            # especialista arranca sin ningun rastro de por que esta
            # atendiendo. Confirmado en vivo (agosto 2026): sin avisarlo,
            # el modelo podia derivar de nuevo a otra area sin motivo real,
            # solo por no saber que ya estaba en la correcta.
            if rol != estado["rol_activo"] and not estado["historial"]:
                nota_continuidad = (
                    "(Nota del sistema, no del cliente) Esta conversacion ya "
                    "fue derivada a tu area en un mensaje anterior que no "
                    "esta disponible en este historial (se perdio por un "
                    "reinicio del sistema, no por el cliente). Atende el "
                    "mensaje que sigue con naturalidad, sin pedirle que "
                    "repita lo que ya conto si no hace falta. NO vuelvas a "
                    "derivar a otra area salvo que el mensaje ACTUAL sea "
                    "claramente de un tema distinto al tuyo.")
            rol = estado["rol_activo"]

    # Desde aca, todo lo que se agregue al historial es de ESTE turno. Lo usa
    # _sincronizar_respuesta_en_memoria() al final para no tocar turnos previos.
    inicio_turno = len(estado["historial"])
    # Si ESTE turno reservo el control humano (escalada). Lo lee el candado del
    # traspaso al final: con la reserva hecha, prometer una persona es cierto.
    reservado_turno = False

    # --- repregunta pendiente del verificador de agendamiento -----------------
    # nucleo/seguimiento/agendamiento.py dejo esto en un turno anterior porque
    # el checklist del manual quedo con UN dato puntual sin confirmar. Se
    # inyecta como nota de sistema para este turno (no via 'nota_continuidad':
    # esta conversacion sigue con su historial intacto, no es el caso de
    # amnesia por reinicio) y se consume una sola vez.
    if estado.get("nota_pendiente"):
        estado["historial"].append({"role": "system", "content": estado["nota_pendiente"]})
        estado["nota_pendiente"] = None

    # --- ¿quedo algo sin comprobar del turno anterior? ----------------------
    # Va antes de TODO lo que puede cortar el turno, incluida la pausa por
    # escalada. Si esperara a la parte donde habla el modelo, una conversacion
    # que paso a una persona no resolveria nunca su comprobacion pendiente --
    # y como esa pendiente traba el cierre, el caso quedaria atascado hasta el
    # barrido por inactividad.
    veredicto_accion = _resolver_verificacion_pendiente(config, tenant, estado)

    # --- QUIEN CONTROLA LA CONVERSACION: LO DICE LA BASE ---------------------
    # B3.3b. Antes lo decidia estado["escalada"], la memoria del proceso: una
    # devolucion, una intervencion o un reinicio en otro lado no se enteraban.
    # Ahora se lee en cada turno con control_efectivo() (nucleo/relevo/control.py),
    # la misma regla que las guardas: legado -> las banderas de siempre;
    # gobernada -> la columna control. La memoria solo refleja lo leido.
    #
    # Si la base no responde, FALLA CERRADO: sin saber quien controla, no se
    # corre el modelo. Un silencio es un problema; que la IA le conteste a un
    # cliente que una persona esta atendiendo es otro peor.
    try:
        control_actual = persistencia.control_de_conversacion_abierta(tenant, canal, id_sesion)
    except Exception as e:
        _contar_relevo("control_no_determinado",
                       conversation_id=id_interno(estado.get("conversacion_id")),
                       punto="antes_del_modelo_no_se_corre", error=e)
        return {"respuesta": "", "verificado": estado["sesion"].verificado,
                "pausada": True, "control_desconocido": True}
    # Lo que autoriza ESTE turno (D24). Se vuelve a comprobar al salir del
    # modelo y antes de enviar.
    estado["autorizacion_turno"] = _autorizacion_de(control_actual)
    estado["escalada_del_turno"] = None
    if control_actual is None:
        estado["escalada"] = False
    else:
        estado["escalada"] = control_actual["control_efectivo"] == "humano"
        if estado["escalada"] and control_actual["control_motivo"] == "intervencion":
            # Una persona tomo la conversacion por su cuenta. La IA no corre y
            # NO se usa nada de la escalada: ni el acuse "ya te estamos
            # atendiendo", ni el cierre por confirmacion, ni el CRM. Quien
            # intervino esta ahi; el mensaje queda guardado para que lo lea.
            estado["historial"].append({"role": "user", "content": mensaje})
            try:
                _guardar_del_cliente()
            except Exception as e:
                registrar("persistencia", "no se pudo guardar el mensaje durante la intervencion",
                          error=e)
            return {"respuesta": "", "verificado": estado["sesion"].verificado, "pausada": True}

    # --- si ya se escalo, el bot NO contesta ---------------------------------
    # Va antes de motor.responder() a proposito. Marcar la conversacion como
    # escalada y despues dejar que el modelo siga respondiendo deja al cliente
    # hablando con un bot justo despues de que se le dijo que lo iba a atender
    # una persona. Se verifica contra el CRM en vez de confiar en la marca:
    # cuando el humano cierra el caso, el asistente retoma solo.
    if estado["escalada"]:
        seguir_en_pausa = escalamiento.caso_sigue_abierto(config, estado["caso_id"])
        if not seguir_en_pausa and estado.get("conversacion_id"):
            # Caso cerrado en el CRM. En una conversacion que ya esta en el
            # modelo nuevo (relevo_version > 0) eso NO la devuelve a la IA:
            # queda un aviso para la persona y la pausa sigue, porque el unico
            # camino de vuelta es devolver_a_ia(). En el legado (version 0)
            # se retoma como siempre, hasta la reconciliacion de G8.
            try:
                if transiciones.caso_externo_cerrado(tenant, estado["conversacion_id"]).gobernada:
                    seguir_en_pausa = True
            except Exception as e:
                registrar("relevo", "no se pudo registrar el cierre externo del caso", error=e)
        if seguir_en_pausa:
            estado["historial"].append({"role": "user", "content": mensaje})
            # ¿El cliente esta diciendo que ya quedo?
            #
            # El bot no contesta mientras hay una persona atendiendo, pero
            # SIGUE leyendo: el "listo, gracias" con el que de verdad termina
            # un caso llega justo aca, y sin esto no tenia ningun efecto -- al
            # cliente le volvia "tu caso ya esta con un compañero", y el caso,
            # el ticket y el chat quedaban abiertos esperando que alguien se
            # acordara de cerrarlos a mano.
            #
            # Y "resuelta" NO alcanza por si sola. El evaluador la pone en true
            # tambien cuando el cliente se despide -- asi esta escrito, y para
            # el flujo normal esta bien: ahi el asistente ya resolvio y el
            # "gracias" cierra. Aca no: el trabajo lo tiene una persona y
            # todavia no lo hizo.
            #
            # Paso el 28/08/2026. El cliente contesto "ok" al aviso del PROPIO
            # asistente ("tu pedido quedo registrado") y se cerro todo -- chat,
            # caso y ticket -- con el cambio de clave sin aplicar y sin que
            # ninguna persona hubiera escrito nunca. Un "ok" a nadie no
            # confirma nada.
            #
            # Asi que se exige el hecho: que alguien del equipo le haya
            # respondido. Recien ahi un "ok" significa "si, ya quedo".
            #
            # Y ESE HECHO SE MIRA PRIMERO, antes de gastar la llamada.
            #
            # El cierre exige las dos cosas -- que el cliente lo confirme Y
            # que una persona le haya escrito-- asi que sin lo segundo el
            # veredicto del modelo no puede cerrar nada por definicion. Se
            # estaba pagando una llamada por cada mensaje de un cliente que
            # espera, para descartar el resultado dos lineas mas abajo.
            # Reordenarlo no cambia nada de lo que ve el cliente: las dos
            # ramas de salida son las mismas y en el mismo orden.
            hubo_humano = persistencia.atendida_por_humano(
                tenant, estado["conversacion_id"])
            cerrado = False
            veredicto = {}
            if hubo_humano:
                try:
                    # Este camino no pasa por motor.responder --el bot esta en
                    # pausa, no compone nada-- asi que abre su PROPIO
                    # acumulador en vez de seguir uno que todavia no existe.
                    # Pero cuenta igual: es una llamada al modelo, y hasta hoy
                    # tampoco se contaba.
                    with consumo.abrir(config):
                        veredicto = escalamiento.evaluar(config, rol, estado["historial"]) or {}
                    # Un "si" explicito cierra por si solo, aunque la pregunta
                    # se le haya hecho dos turnos antes: el cliente contesto lo
                    # que se le pregunto, y volver a preguntarle lo mismo es no
                    # escucharlo. Visto en la prueba: dijo "listo entonces, ya
                    # puedes cerrar" y se le repregunto.
                    cerrado = bool(veredicto.get("resuelta")
                                   or veredicto.get("confirma_cierre"))
                except Exception as e:
                    registrar("escalamiento", "no se pudo evaluar el turno pausado", error=e)
            if cerrado and _hay_verificacion_pendiente(tenant, estado["conversacion_id"]):
                registrar("verificacion", "el cliente da por cerrado, pero hay una accion "
                                          "sin comprobar -- no se cierra",
                          conversation_id=str(estado["conversacion_id"]))
                cerrado = False
            # Y aunque haya respondido una persona: primero se le PREGUNTA.
            # Cerrar con lo que el modelo dedujo de un "ok" ya salio mal una
            # vez; con una pregunta explicita, lo que cierra el caso es la
            # respuesta del cliente y no una interpretacion.
            # Ya se le pregunto: cierra solo si CONTESTO que si. Con
            # 'resuelta' a secas alcanzaba con que la conversacion volviera a
            # parecer terminada, y una pregunta nueva del cliente la cerraba.
            if (estado["cierre_propuesto"] and _pregunta_de_cierre(config)
                    and not veredicto.get("confirma_cierre")):
                cerrado = False
                estado["cierre_propuesto"] = False
            elif (cerrado and _pregunta_de_cierre(config)
                    and not veredicto.get("confirma_cierre")):
                estado["cierre_propuesto"] = True
                cerrado = False
                respuesta = _pregunta_de_cierre(config)
                estado["historial"].append({"role": "assistant", "content": respuesta})
                try:
                    _guardar_del_cliente()
                    persistencia.registrar_mensaje(tenant, canal, id_sesion, rol, "assistant", respuesta,
                                                   origen="sistema")
                except Exception as e:
                    registrar("persistencia", "no se pudo guardar la pregunta de cierre", error=e)
                return {"respuesta": respuesta,
                        "verificado": estado["sesion"].verificado,
                        "pausada": True}
            if not cerrado:
                # Dijo que le falta algo: la proxima vez se le vuelve a
                # preguntar en vez de darlo por cerrado de una.
                estado["cierre_propuesto"] = False

            # D25: el evaluador tardo; si mientras tanto alguien movio el relevo
            # (tomo, solto, intervino), el cierre automatico no empieza. Control
            # humano es lo esperado aca, asi que se compara solo la version.
            if cerrado and not _efecto_del_turno(tenant, canal, id_sesion, estado,
                                                 "cierre_confirmado_en_pausa",
                                                 clase=autorizacion_relevo.AUTOMATICO_EN_PAUSA):
                cerrado = False

            if cerrado:
                respuesta = _mensaje_de_cierre(config)
                try:
                    conv, _ = _guardar_del_cliente()
                    persistencia.registrar_mensaje(
                        tenant, canal, id_sesion, rol, "assistant", respuesta, origen="sistema")
                    hecho = operativo.cerrar_todo(
                        config, tenant,
                        {"id": conv, "caso_id": estado["caso_id"],
                         "ticket_operativo": persistencia.ticket_operativo_de(tenant, conv)},
                        (config.escalamiento.texto_cierre_confirmado or "").strip()
                        or "El cliente confirmo que su caso quedo resuelto.")
                    # La memoria solo se limpia si la base cerro de verdad. Si
                    # la transicion se nego --queda una accion viva o una
                    # verificacion sin resolver-- dejar aca 'escalada = False'
                    # haria justo lo que D9/D10 costaron: que la memoria diga
                    # una cosa y la base otra.
                    if hecho["conversacion"]:
                        estado["escalada"] = False
                        estado["caso_id"] = None
                except Exception as e:
                    registrar("operativo", "no se pudo cerrar tras la confirmacion del cliente", error=e)
                estado["historial"].append({"role": "assistant", "content": respuesta})
                return {"respuesta": respuesta,
                        "verificado": estado["sesion"].verificado,
                        "cerrada": True, "pausada": True}

            # Si YA hay una persona escribiendole, el bot se calla.
            #
            # Repetirle "un compañero lo va a aplicar" a alguien que acaba de
            # leer "ya se realizo su cambio" no es redundante: lo contradice,
            # y el cliente no sabe a cual creerle. Su mensaje queda guardado y
            # la persona lo ve en la bandeja, que es donde esta mirando.
            if hubo_humano:
                try:
                    _guardar_del_cliente()
                except Exception as e:
                    registrar("persistencia", "no se pudo guardar el mensaje del cliente", error=e)
                return {"respuesta": "", "verificado": estado["sesion"].verificado,
                        "pausada": True}

            # EL ANUNCIO NO SE REPITE.
            #
            # Aca el cliente ya fue escalado y vuelve a escribir. Antes se le
            # devolvia el mensaje del motivo -- el mismo "te paso con un
            # compañero" que ya habia leido-- y sonaba a que el pase nunca
            # habia ocurrido. Medido el 08/09/2026: escalada 19:56:30, el
            # cliente contesta "ok" a las 19:56:57 y recibe el anuncio
            # identico, palabra por palabra.
            #
            # Lo que corresponde en este turno es el ESTADO ("ya esta con
            # alguien"), no el anuncio. Configurable por tenant, con un texto
            # interno de respaldo para que nunca quede mudo.
            respuesta = (config.escalamiento.mensaje_ya_escalada or "").strip() or \
                "Tu caso ya esta con un compañero del equipo, que lo va a " \
                "revisar y te escribe por aca."
            estado["historial"].append({"role": "assistant", "content": respuesta})
            try:
                _guardar_del_cliente()
                persistencia.registrar_mensaje(tenant, canal, id_sesion, rol, "assistant", respuesta,
                                               origen="sistema")
            except Exception as e:
                registrar("persistencia", "no se pudo guardar el turno pausado", error=e)
            return {"respuesta": respuesta,
                    "verificado": estado["sesion"].verificado,
                    "pausada": True}
        # El caso se cerro y la conversacion es de legado: el asistente
        # vuelve a atender desde este turno, como hasta hoy.
        estado["escalada"] = False
        estado["caso_id"] = None
        # Y vuelve a poder escalar: el caso anterior ya no esta abierto, asi
        # que un caso nuevo no seria un duplicado sino uno legitimo.
        estado["ya_escalada"] = False
        # Este turno decidio retomar un legado cuyas banderas siguen en la
        # base: al volver del modelo no se exige control 'ia' (seguiria
        # diciendo humano), solo que nadie haya movido la version (D24).
        estado["autorizacion_turno"]["legado_retomado"] = True

    # El resultado ya calculado entra al contexto del modelo ANTES de que
    # redacte: si llegara despues, le contestaria al cliente sin saber si el
    # equipo volvio. Le llega un ESTADO, no dos mediciones para que opine.
    if veredicto_accion:
        estado["historial"].append(
            {"role": "system", "content": veredicto_accion["nota"]})

    # --- agente en pausa (13/11/2026) ----------------------------------------
    # Una persona lo freno desde la pantalla de Agentes (Rol.pausado). Mismo
    # camino que el tope de gasto de abajo, por las mismas razones: NO se llama
    # al modelo, el cliente no se queda sin respuesta, y la conversacion queda
    # marcada para una persona sin afirmar un traspaso con caso y ticket que no
    # ocurrio (NO_DETERMINADO, no 'escalada_a_humano').
    #
    # 'rol' aca ya es el agente que atiende ESTE turno (el derivado, si hubo
    # derivacion -- ver 'rol_activo' mas arriba). Pausar al de entrada pasa a
    # personas todo lo que entra; pausar a un especialista, solo lo suyo.
    #
    # El aviso se dice UNA vez: si lo ultimo que contesto el asistente ya fue
    # el aviso, el turno queda en silencio (sigue marcado). Repetirle la misma
    # frase a cada mensaje del cliente es peor que callar.
    rol_del_turno = config.roles.get(rol)
    if rol_del_turno is not None and getattr(rol_del_turno, "pausado", False):
        respuesta = (
            "En este momento te va a atender una persona del equipo. Ya le dejé "
            "tu mensaje y te escribe por aquí."
            if rol_del_turno.orientado_a == "cliente_final" else
            "Este agente está en pausa: un administrador lo detuvo desde Agentes. "
            "Tu consulta quedó marcada para una persona.")
        ya_avisado = next((m.get("content") for m in reversed(estado["historial"])
                           if m.get("role") == "assistant"), None) == respuesta
        registrar("agentes", "turno de un agente en pausa: pasa a una persona sin llamar al modelo",
                  tenant=tenant, agente=rol, repetido=ya_avisado)
        estado["historial"].append({"role": "user", "content": mensaje})
        if not ya_avisado:
            estado["historial"].append({"role": "assistant", "content": respuesta})
        try:
            conv_id, _ = _guardar_del_cliente()
            if not ya_avisado:
                persistencia.registrar_mensaje(
                    tenant, canal, id_sesion, rol, "assistant", respuesta, origen="sistema")
            if conv_id:
                persistencia.registrar_estado_escalada(
                    tenant, conv_id, estado_escalada.NO_DETERMINADO,
                    f"agente en pausa: {rol}", necesita_atencion=True)
        except Exception as e:
            registrar("agentes", "no se pudo registrar el turno de un agente en pausa", error=e)
        return {"respuesta": "" if ya_avisado else respuesta,
                "verificado": bool(getattr(estado["sesion"], "verificado", False)),
                "pausada": True}

    # --- tope de gasto de la empresa ----------------------------------------
    # Va aca y no despues: si esperara al final, el turno que descubre el tope
    # ya lo gasto. El control tiene que correr ANTES de la primera llamada al
    # modelo o cuenta un turno tarde, siempre.
    #
    # 'frenar' NO deja al cliente sin respuesta. El tope existe para que no se
    # dispare la factura, no para que alguien con el internet caido se quede
    # hablando solo: se le contesta, se marca la conversacion para que una
    # persona la tome, y no se le pide nada al modelo.
    #
    # Se marca 'necesita_atencion_humana' pero NO 'escalada_a_humano': lo
    # segundo afirma un traspaso con caso y ticket, y aca no hubo ninguno --
    # mismo criterio que NO_DETERMINADO en _cerrar_escalada(). Prometer un
    # traspaso que no ocurrio es peor que no prometerlo.
    gasto = consumo.estado_del_gasto(config, tenant)
    if gasto["accion"] == "avisar":
        registrar("consumo", "gasto del mes cerca del tope", tenant=tenant,
                  gastado_usd=gasto["gastado"], tope_usd=gasto["tope"],
                  porcentaje=round(gasto["porcentaje"] * 100))
    elif gasto["accion"] == "frenar":
        registrar("consumo", "TOPE ALCANZADO: el turno pasa a una persona sin llamar al modelo",
                  tenant=tenant, gastado_usd=gasto["gastado"], tope_usd=gasto["tope"])
        respuesta = (config.limites.mensaje_al_alcanzar_tope or "").strip() or (
            "En este momento no puedo atender por este medio. Un compañero "
            "del equipo va a continuar con esta conversacion.")
        estado["historial"].append({"role": "user", "content": mensaje})
        estado["historial"].append({"role": "assistant", "content": respuesta})
        try:
            conv_id, _ = _guardar_del_cliente()
            persistencia.registrar_mensaje(
                tenant, canal, id_sesion, rol, "assistant", respuesta, origen="sistema")
            if conv_id:
                persistencia.registrar_estado_escalada(
                    tenant, conv_id, estado_escalada.NO_DETERMINADO,
                    "tope de gasto del mes alcanzado", necesita_atencion=True)
        except Exception as e:
            # Igual se le contesta: quedarse callado ademas de sin servicio
            # seria el peor de los dos mundos.
            registrar("consumo", "no se pudo registrar el turno frenado", error=e)
        return {"respuesta": respuesta,
                "verificado": bool(getattr(estado["sesion"], "verificado", False)),
                "pausada": True}

    # El unico lugar que abre el contador de consumo: este es el turno que se
    # atiende de verdad. Los corredores de casos dorados y los bancos de
    # prueba llaman al mismo motor y no lo abren, asi que sus miles de
    # llamadas al modelo no entran en la facturacion de nadie ni disparan el
    # tope de gasto -- ver nucleo/observabilidad/consumo.py.
    # El mensaje de esta respuesta, para poder completarle la medicion al
    # final del turno (ver el cierre de esta funcion). Se declara aca y no
    # dentro del try de persistencia porque ese try se traga sus fallos: si no
    # se pudo guardar, esto queda en None y no se intenta actualizar nada.
    mensaje_id_turno = None

    # La ficha del turno se conserva despues del 'with': trae los tokens y el
    # costo de ESTE turno, y hasta ahora se volcaban solo al agregado diario
    # (asistente.usage_daily). Con el agregado se puede decir cuanto cuesta
    # una llamada en promedio, pero no CUAL turno salio caro ni por que --
    # que es justo lo que hace falta para bajar de los 4-11 segundos que
    # tarda el modelo. Las columnas por mensaje existian y estaban vacias.
    antes_del_modelo = len(estado["historial"])
    # D25: mientras el modelo corre, cada herramienta que escribe le pregunta a
    # este autorizador justo antes de empezar.
    with consumo.abrir(config) as ficha_consumo, autorizacion_relevo.autorizando(
            lambda que: _efecto_del_turno(tenant, canal, id_sesion, estado, que)):
        # Con que rol se EVALUO este turno. Se guarda antes de la derivacion,
        # que mas abajo pisa 'rol' con el area nueva: sin esto, el registro de
        # la decision diria que fue facturacion quien decidio derivar a
        # facturacion.
        rol_evaluado = rol
        # ── ESTE AGENTE EMPIEZA A TRABAJAR AHORA ─────────────────────────────
        #
        # 'tool_calls' se escribe cuando la llamada TERMINA, asi que hasta hoy
        # no habia forma de distinguir una herramienta lenta de una recien
        # terminada -- y por eso el motor se niega a emitir 'waiting_tool'. Esta
        # fila es lo que faltaba.
        #
        # VA EN UN HILO, Y NO ES UN DETALLE. Un viaje a la base cuesta 1.054 ms
        # de mediana; escribir esto en el camino critico le agregaria un segundo
        # a CADA respuesta del cliente para que una pantalla que quiza nadie
        # mira pueda animar un personaje. Es exactamente el costo que la traza
        # dejo de cobrarle al cliente unas lineas mas abajo, y volver a pagarlo
        # aca seria deshacerlo.
        #
        # El identificador se genera ACA y no en la base: el cierre lo necesita
        # enseguida, y esperar el 'returning' volveria a poner el viaje en el
        # camino critico. Apertura y cierre son idempotentes sobre esta clave,
        # asi que da igual cual de los dos hilos llegue primero.
        ejecucion_id = str(uuid.uuid4())
        threading.Thread(
            target=persistencia.abrir_ejecucion,
            args=(tenant, rol_evaluado, ejecucion_id, None),
            daemon=True).start()
        # El origen se calcula UNA vez y se guarda: si se reencauza, la
        # segunda vuelta lo reusa con un sufijo. Generarlo de nuevo daria un
        # uuid distinto, y las dos vueltas del mismo turno quedarian sin
        # forma de juntarse al revisar la traza.
        origen_del_turno = (f"evento:{evento_id}" if evento_id
                            else f"turno:{uuid.uuid4()}")
        respuesta, registro_herramientas, medios_pendientes = motor.responder(
            config, rol, mensaje, estado["historial"], estado["sesion"],
            nota_continuidad=nota_continuidad,
            origen=origen_del_turno)

        # ── REENCAUZAR: PIDIO IDENTIDAD SIN PODER VERIFICARLA ───────────────
        #
        # Una sola vez, y en la capa donde sirve. La leccion del 09/09/2026 es
        # que un reintento solo sirve donde puede entrar informacion nueva: la
        # redaccion final corre sin catalogo, asi que pedirle tres veces que
        # reescriba devuelve tres veces la misma frase. Aca se vuelve a entrar
        # al BUCLE DEL AGENTE, que es donde todavia puede llamar
        # derivar_a_area -- y llamarla es justamente lo que le falto.
        #
        # UNA, nunca en bucle: si la segunda tampoco deriva, se manda lo que
        # haya. Una guarda que puede dar vueltas es peor que el problema que
        # arregla, y el cliente esperando no tiene la culpa.
        if debe_reencauzar_a_derivacion(config, rol, respuesta, registro_herramientas):
            registrar("router", "pidio identidad sin poder verificar: se reencauza",
                      rol=rol, herramientas_usadas=len(registro_herramientas or []))
            # La respuesta descartada sale de la memoria: si se queda, el
            # modelo la ve como algo que ya dijo y la sostiene -- que es
            # exactamente como esta conversacion se quedo ocho horas pidiendo
            # lo mismo.
            _quitar_respuesta_de_memoria(estado["historial"], antes_del_modelo)
            # EL AVISO VA AL HISTORIAL, NO POR 'nota_continuidad'.
            #
            # Ese parametro se inyecta UNICAMENTE dentro de 'if not historial'
            # (nucleo/modelo/motor.py): existe para la amnesia por reinicio, y
            # el comentario de mas arriba en este mismo archivo ya lo decia.
            # Con historial --o sea, siempre que haya un turno previo, que es
            # el caso que motivo esta guarda-- la nota se descartaba en
            # silencio y el reintento corria con el MISMO payload que la
            # primera vuelta. Eso convertia la guarda en un turno de modelo
            # regalado: la leccion del 09/09/2026 al reves.
            posicion_aviso = len(estado["historial"])
            estado["historial"].append({"role": "system",
                                        "content": INSTRUCCION_REENCAUZAR})
            respuesta, registro_herramientas, medios_pendientes = motor.responder(
                config, rol, mensaje, estado["historial"], estado["sesion"],
                origen=f"{origen_del_turno}:reencauzado")
            # Era para ESTA vuelta. Si se queda, los turnos siguientes leen
            # "en tu respuesta anterior le pediste un dato de identidad"
            # cuando ya no es cierto.
            if (posicion_aviso < len(estado["historial"])
                    and estado["historial"][posicion_aviso].get("content")
                    == INSTRUCCION_REENCAUZAR):
                estado["historial"].pop(posicion_aviso)
            # 'derivo' se mide por la herramienta que corrio EN ESTE TURNO.
            # Ni por 'sesion.rol_siguiente' --el motor lo deja puesto entre
            # turnos a proposito (motor.py, "NO se limpia aca"), asi que una
            # derivacion vieja diria que si-- ni por la ausencia del sintoma:
            # una respuesta que deja de nombrar la cedula sin derivar tampoco
            # resolvio nada, y contarla como exito arruina la unica medicion
            # que puede decir si esta guarda sirve.
            registrar("router", "resultado del reencauzamiento",
                      rol=rol, herramientas_usadas=len(registro_herramientas or []),
                      derivo=_derivo_en_este_turno(config, rol,
                                                   registro_herramientas))

    # --- D24, punto 1: el control no cambio mientras el modelo pensaba ------
    # Si cambio (una persona intervino, se cerro, otra version), la respuesta
    # se DESCARTA: no se guarda como dicha, no entra a la memoria y no se
    # envia. El consumo del modelo ya ocurrio y queda medido; el texto no se
    # registra en ningun lado. El mensaje del cliente si se guarda: lo escribio
    # y quien tomo la conversacion tiene que leerlo.
    if not _turno_sigue_autorizado(
            tenant, canal, id_sesion, estado["autorizacion_turno"],
            exigir_ia=not estado["autorizacion_turno"].get("legado_retomado")):
        _quitar_respuesta_de_memoria(estado["historial"], antes_del_modelo)
        estado["historial"].append({"role": "user", "content": mensaje})
        if estado["sesion"] is not None:
            estado["sesion"].rol_siguiente = None
        _contar_relevo("respuesta_ia_descartada_por_cambio_de_control",
                       conversation_id=id_interno(estado["autorizacion_turno"].get("conversation_id")),
                       version=estado["autorizacion_turno"].get("relevo_version"),
                       punto="al_volver_del_modelo")
        try:
            _guardar_del_cliente(horas, creado_en=llego_en)
        except Exception as e:
            registrar("persistencia", "no se pudo guardar el mensaje del turno descartado",
                      error=e)
        return {"respuesta": "", "verificado": estado["sesion"].verificado,
                "pausada": True, "descartada": True}

    # --- si este turno derivo a otra area, persistir YA con el rol nuevo -----
    # 'rol_siguiente' lo pone motor._ejecutar_derivacion() cuando el modelo
    # llamo una herramienta 'deriva_rol' este mismo turno. Se consume ahora:
    # el mensaje del asistente en ESTE turno (el aviso breve de "te paso con
    # el area X") ya queda grabado con 'rol_efectivo' = el area nueva, que es
    # lo que _rol_de_cliente()/el bloque de arriba leen para el PROXIMO
    # mensaje de este mismo cliente.
    if estado["sesion"] is not None and estado["sesion"].rol_siguiente:
        rol = estado["sesion"].rol_siguiente
        estado["rol_activo"] = rol
        estado["sesion"].rol_siguiente = None

    # ── POR QUE ESTE TURNO DERIVO, O POR QUE NO ──────────────────────────────
    #
    # Nace de un caso del 22/09/2026 que costo dos horas reconstruir: el router
    # le pidio la cedula a un cliente en vez de derivar, y con lo que quedaba
    # guardado no habia forma de saber POR QUE. La traza tenia lo que se
    # ejecuto --nada-- y el hilo tenia lo que respondio. Faltaba el medio: con
    # que rol se evaluo, si habia identidad, cuantas herramientas tenia a mano
    # y que eligio.
    #
    # Doce corridas contra el motor real no lo reprodujeron. Cuando algo pasa
    # una vez y no se repite, lo unico que queda es que la PROXIMA vez haya
    # dejado rastro.
    #
    # SIN PII, y por eso son numeros y nombres de rol, nunca texto del cliente
    # ni el dato de identidad que ofrecio. 'identidad' dice en que estado
    # quedo, no con que se llego a el.
    try:
        registrar("router", "decision del turno",
                  **decision_del_router(rol_evaluado, rol, estado["sesion"],
                                        config.roles.get(rol_evaluado),
                                        registro_herramientas))
    except Exception:
        # Observabilidad, no funcionalidad: si esto falla, el turno sigue.
        pass

    conversation_id = None
    mensaje_id = None
    mensaje_usuario_id = None
    try:
        # El id del turno del CLIENTE se conserva: es a esa burbuja a la que
        # hay que colgarle la foto que mando, para que aparezca en el hilo
        # donde la mando y no en una lista aparte al final.
        _, mensaje_usuario_id = _guardar_del_cliente(horas, creado_en=llego_en)
        # 'latencia_ms' es lo que el cliente ESPERO: desde que su mensaje
        # llego hasta que la respuesta estuvo lista. La columna existia y
        # nadie la llenaba -- por eso no habia con que responder "¿cuanto
        # tarda?" salvo adivinando.
        conversation_id, mensaje_id = persistencia.registrar_mensaje(
            tenant, canal, id_sesion, rol, "assistant", respuesta, horas,
            # 'ia' aunque una guarda del codigo reescriba despues el texto
            # (actualizar_contenido_mensaje): sigue siendo el turno del
            # asistente, del lado maquina. 'sistema' queda para los textos
            # fijos que salen sin turno del modelo.
            origen="ia",
            latencia_ms=int(
                (datetime.now(timezone.utc) - llego_en).total_seconds() * 1000),
            # De ESTE turno, no del dia. 'n_llamadas' es cuantas veces se
            # hablo con el modelo para producir una sola respuesta: es la otra
            # palanca sobre la latencia, junto con el tamaño del prompt, y no
            # se veia en ningun lado.
            tokens_entrada=ficha_consumo.tokens_entrada,
            tokens_salida=ficha_consumo.tokens_salida,
            costo_usd=ficha_consumo.costo_usd,
            llamadas_modelo=ficha_consumo.n_llamadas,
            modelo=config.llm.modelo_por_defecto)
        mensaje_id_turno = mensaje_id
        if estado["autorizacion_turno"].get("conversation_id") is None and conversation_id:
            estado["autorizacion_turno"]["conversation_id"] = str(conversation_id)
        # La sesion viva se queda con el id. Solo lo tenia cuando venia de una
        # conversacion ANTERIOR: si la creo este mismo proceso, quedaba en
        # None y las reglas que preguntan por esta fila --si ya la atendio una
        # persona, sobre todo-- respondian que no sin poder mirar.
        estado["conversacion_id"] = conversation_id
        # LA TRAZA VA EN UN HILO, Y FUERA DEL CAMINO CRITICO.
        #
        # Eran N inserciones --una por herramienta-- y cada una es una ida a
        # Postgres. Medido contra produccion: 1.054 ms de mediana por viaje.
        # Un diagnostico llama a cinco herramientas, asi que la traza costaba
        # casi seis segundos, y se pagaban ANTES de mandarle la respuesta al
        # cliente, que ya estaba escrita hacia rato.
        #
        # Dos cambios, no uno: ahora es UNA insercion para todas las filas
        # (registrar_llamadas_herramienta), y ademas corre en un hilo aparte.
        #
        # POR QUE SE PUEDE. Nadie lee esta traza durante el turno: es
        # auditoria, la mira una persona despues, en "Ver proceso". Lo que SI
        # tiene que estar guardado antes de responder son los mensajes, y esos
        # siguen siendo sincronos.
        #
        # LO QUE SE ACEPTA A CAMBIO. Si el proceso muere en ese segundo, se
        # pierde la traza de un turno. Se pierde la auditoria de una
        # conversacion, no la conversacion. Al reves --hacer esperar al
        # cliente seis segundos para que la auditoria este a salvo-- es
        # cobrarle al cliente el costo de nuestro registro.
        def _guardar_traza(cid=conversation_id, llamadas=list(registro_herramientas),
                           ejec=ejecucion_id, agente=rol_evaluado):
            try:
                # El cierre de la ejecucion viaja DENTRO de la misma ida que la
                # traza. Por eso el ciclo de vida completo cuesta un viaje mas
                # por turno y no dos.
                cierre = {
                    "id": ejec,
                    "agente": agente,
                    "conversation_id": str(cid) if cid else None,
                    "estado": "terminada",
                    "n_llamadas": len(llamadas),
                    # Que una herramienta fallara no convierte el turno en
                    # fallido: el agente contesto igual. Lo que el puesto
                    # muestra como alerta es esto, no el estado del turno.
                    "hubo_fallo": any(not l.get("exito", True) for l in llamadas),
                }
                persistencia.registrar_llamadas_herramienta(
                    tenant, cid, rol, llamadas, profile_id=profile_id,
                    ejecucion=cierre)
                # Fase 1 del ciclo de identidad (23/09/2026): el embudo del
                # turno va en la misma ida de auditoria, despues de responder,
                # y con la misma regla -- perderlo no tumba la atencion.
                eventos = eventos_identidad_de(llamadas)
                if eventos:
                    persistencia.registrar_eventos_identidad(tenant, cid, rol, eventos)
                for llamada in llamadas:
                    # La accion quedo hecha pero sin comprobar: se anota para
                    # medirla en un turno siguiente, cuando pase el plazo.
                    if llamada.get("verificacion_pendiente"):
                        persistencia.guardar_verificacion_pendiente(
                            tenant, cid, llamada["herramienta"],
                            llamada["verificacion_pendiente"])
            except Exception as e:
                registrar("traza", "no se pudo guardar", error=e)

        # SIEMPRE, aunque el turno no haya llamado a ninguna herramienta: una
        # ejecucion que se abre y no se cierra se queda 'iniciada', y la
        # pantalla la leeria como alguien trabajando sin parar. Antes el hilo
        # solo arrancaba si habia traza que guardar.
        #
        # Y POR en_vuelo, como el turno: un despliegue espera a que la traza
        # quede escrita en vez de cortarla a la mitad. 'esperar' la ve igual:
        # vuelve a mirar hasta que no quede nadie (tests/test_turnos_en_vuelo.py,
        # parte 1b). Los dos motivos son compatibles y los dos se quedan.
        en_vuelo.lanzar(_guardar_traza, nombre="traza", ref=id_interno(conversation_id))
        # Mismo motivo que el bucle de arriba: un archivo generado por una
        # herramienta 'agregado' exportable (ver nucleo/herramientas/
        # informes.py) no se pudo guardar dentro de motor.responder() porque
        # todavia no existia conversation_id. El 'media_id' que el modelo ya
        # vio en su turno (crudo['archivo_id']) es el MISMO que se inserta
        # aca -- no hace falta avisarle nada nuevo, solo completar el guardado.
        for medio in medios_pendientes:
            try:
                persistencia.guardar_media(
                    tenant, conversation_id, medio["media_id"], medio["tipo"],
                    medio["contenido"], mime=medio.get("mime"),
                    descripcion=medio.get("descripcion"), mensaje_id=mensaje_id)
            except Exception as e:
                registrar("informes", "no se pudo guardar el archivo generado", error=e)
        # Las marcas de televisor que se nombraron y no tienen guia propia.
        #
        # Mismo motivo que el bucle de arriba: cuando la herramienta resolvio
        # la guia todavia no existia 'conversation_id', y sin el la marca es un
        # nombre suelto -- quien la revise no puede leer que le pasaba a ese
        # cliente ni si la guia general le sirvio.
        #
        # Se drena la lista para que una conversacion larga no vuelva a anotar
        # lo mismo en cada turno. La deduplicacion de verdad la hace el indice
        # unico de la tabla; esto solo evita el viaje.
        if estado["sesion"] is not None and estado["sesion"].marcas_tv_sin_guia:
            for marca in estado["sesion"].marcas_tv_sin_guia:
                persistencia.registrar_marca_tv_desconocida(
                    tenant, conversation_id, marca)
            estado["sesion"].marcas_tv_sin_guia = []
        # Las acciones que el turno dejo propuestas: recien aca existe el
        # conversation_id con el que ligarlas (B5). Hasta este punto no se
        # pueden aprobar --sin conversacion son indistinguibles del legado, que
        # esta bloqueado-- asi que la ventana falla cerrado.
        if estado["sesion"] is not None and estado["sesion"].acciones_por_vincular:
            for pendiente in estado["sesion"].acciones_por_vincular:
                try:
                    herr = next((h for h in config.herramientas
                                 if h.nombre == pendiente["herramienta"]), None)
                    aprob = getattr(herr, "aprobacion", None) if herr else None
                    persistencia.vincular_accion_a_conversacion(
                        tenant, pendiente["accion_id"], conversation_id,
                        aprob.vigencia_minutos if aprob else None)
                    #  AUTONOMIA GANADA (31/10/2026, PRD §2, Fase C). Recien
                    #  ligada a su conversacion la accion se puede aprobar. Se
                    #  ANOTA aca y se decide al final del turno, despues del
                    #  escalamiento: un turno que escala no ejecuta solo.
                    estado.setdefault("autonomas_por_ejecutar", []).append(
                        (pendiente["accion_id"], herr))
                except Exception as e:
                    # La accion existe y sigue sin conversacion: no se puede
                    # aprobar, que es el lado seguro. Se registra para que no
                    # quede invisible.
                    registrar("acciones", "no se pudo ligar la accion a su conversacion",
                              tenant=tenant, error=e)
            estado["sesion"].acciones_por_vincular = []
        # Recien aca existe conversation_id (ver el docstring de
        # motor.responder): antes de esto no habia donde persistir a quien
        # verifico _ejecutar_confirmacion. Se repite cada turno una vez
        # verificado -- es un UPDATE idempotente, mas simple que rastrear si
        # ya se guardo antes.
        if estado["sesion"] is not None and estado["sesion"].verificado and estado["sesion"].id_cliente:
            try:
                persistencia.identificar_cliente(
                    tenant, conversation_id,
                    estado["sesion"].id_cliente, estado["sesion"].nombre,
                    # Lo capturado al verificar, para que sobreviva a un
                    # reinicio -- ver Sesion.CAMPOS_PERSISTIBLES.
                    #
                    # Van TODOS los campos, incluidos los que valen None, y no
                    # solo los que traen dato. Desde que 'datos_sesion' se
                    # fusiona en vez de reemplazarse (para no pisar el
                    # anti-rebote), omitir un campo ya no lo borra: deja el
                    # valor ANTERIOR. Y una segunda verificacion en la misma
                    # conversacion puede dejar 'sn_onu' en None -- pasa con el
                    # ~32% de los clientes activos, que no lo tienen cargado.
                    # El resultado seria la identidad de un cliente conviviendo
                    # con el serial de ONU de otro, y las herramientas de
                    # SmartOLT diagnosticando el equipo equivocado sin que nada
                    # avise. Mandando el None explicito, el '||' lo sobrescribe
                    # y la rehidratacion lo ignora por falsy.
                    {c: getattr(estado["sesion"], c, None)
                     for c in Sesion.CAMPOS_PERSISTIBLES})
            except Exception as e:
                registrar("persistencia", "no se pudo guardar la identidad", error=e)

        # El anti-rebote, aparte y SIN exigir identidad verificada: se llena
        # al derivar, y derivar pasa antes de que nadie verifique. Solo se
        # escribe si hay algo que proteger, asi que el turno normal -- el que
        # no deriva -- no paga ninguna escritura extra.
        #  Pasa por el MISMO escritor que la posposicion, para que los dos
        #  sitios de este turno compartan el "una escritura por cambio" y el
        #  segundo no repita lo que este ya dejo. Ver _persistir_routing.
        _persistir_routing(tenant, conversation_id, estado)
    except Exception as e:  # nunca se rompe el turno por un fallo de persistencia
        registrar("persistencia", "no se pudo guardar el turno", error=e)

    # Solo conversaciones con un cliente final pueden terminar en un ticket
    # humano -- escalar la sesion de un colaborador no tiene destino. 'ya
    # escalada' vive en memoria del proceso (no en la base) porque evita una
    # lectura extra en cada turno; si el proceso se reinicia, en el peor caso
    # se re-evalua una vez mas, y escalar() es idempotente en la practica
    # (crea un ticket nuevo, pero no revienta nada).
    rol_cfg = config.roles.get(rol)
    cerrada = False
    # Lo que hace falta para saber, al final del turno, si el traspaso ocurrio
    # de verdad. Se declaran aca --y no dentro de la rama de escalada-- porque
    # justamente el caso que hay que cubrir es cuando esa rama NO corre.
    evaluador_fallo = False
    se_intento_escalar = False
    caso_creado = False
    ticket_creado = False
    # Los tres niveles de "quiero una persona" (ver forzado.py). Se declara
    # aca por lo mismo: la rama de abajo no corre para un colaborador interno
    # ni en una conversacion ya escalada, y el final del turno lo lee igual.
    decision_humano, evidencia_humano = None, ""
    preguntar_por_humano = False
    # 'ya_escalada' frena la creacion de un SEGUNDO caso, no la evaluacion
    # entera: una conversacion que volvio de manos de una persona sigue
    # necesitando que alguien note cuando el cliente da el tema por cerrado.
    # Atado a esa bandera, el asistente contestaba con normalidad y no cerraba
    # nunca -- ni el chat, ni el caso, ni el ticket.
    if (conversation_id and rol_cfg and rol_cfg.orientado_a == "cliente_final"
            and not estado["escalada"]):
        try:
            # Dentro del acumulador del turno: esta es una llamada al modelo
            # como cualquier otra, y hasta hoy no se contaba en ningun lado --
            # abrir() envuelve solo motor.responder(), y esto corre despues.
            # El gasto diario y el tope quedaban cortos en una llamada POR
            # TURNO de cliente.
            with consumo.seguir_anotando(ficha_consumo):
                evaluacion = escalamiento.evaluar(config, rol, estado["historial"])
        except Exception as e:
            # NO es lo mismo que 'evaluacion = None' por decision: el
            # evaluador no llego a opinar. Se anota para poder distinguirlo
            # al final del turno -- ver estado_escalada.calcular.
            registrar("escalamiento", "fallo al evaluar", error=e)
            evaluacion = None
            evaluador_fallo = True

        # Escalamiento POR HECHO, no por juicio. Si una herramienta declarada
        # con 'escalar_si_falla' (schema.py) fallo en este turno, la
        # conversacion escala aunque el evaluador haya dicho que no.
        #
        # No es desconfianza del evaluador en general: es que en los casos
        # limite responde distinto a la misma pregunta. Medido el 18/08/2026
        # sobre el mismo historial y la misma config, en llamadas seguidas:
        # escalar=true una vez, false la siguiente. Y para entonces el agente
        # ya le habia dicho al cliente que un colaborador iba a seguir su
        # caso -- o sea que la mitad de las veces le prometia una persona que
        # no llegaba nunca.
        # "El cliente pidio una persona" es un HECHO de la conversacion, no
        # una lectura: o lo dijo o no lo dijo. Si el evaluador elige ese
        # motivo y no hay ni un mensaje SUYO que lo pida, no se acepta.
        #
        # El 02/09/2026 clasifico asi un "hola, cual es mi plan? cedula
        # 000021": el asistente habia derivado a otro agente interno y se lo
        # narro como "te paso con un compañero del equipo", y el evaluador
        # leyo esa frase --suya, no del cliente-- como el pedido. Abrio un
        # caso que nadie pidio.
        #
        # Se descarta el MOTIVO, no se cambia por otro: si el evaluador no
        # supo por que escalaba, el turno sigue normal. Lo que de verdad
        # necesite una persona va a volver por su propio camino -- la
        # escalada forzada por hechos no pasa por aca, y si el cliente lo
        # pide de verdad, lo dice y ahi si hay evidencia.
        motivo_humano = config.escalamiento.motivo_pide_humano
        if (motivo_humano and evaluacion and evaluacion.get("escalar")
                and evaluacion.get("motivo") == motivo_humano
                and config.escalamiento.frases_pide_humano
                and not pidio_hablar_con_humano(
                    estado["historial"], config.escalamiento.frases_pide_humano)):
            registrar("escalamiento", "se descarta el motivo: el cliente nunca pidio una persona",
                      conversation_id=id_interno(estado.get("conversacion_id")),
                      motivo=motivo_humano)
            evaluacion = {**evaluacion, "escalar": False}

        # El otro lado del mismo candado. Descartar el motivo cuando no hay
        # evidencia deja el caso contrario sin resolver: el cliente SI la
        # pide, o dice que si cuando se le pregunta, y todo depende de que el
        # evaluador haya acertado. Es un hecho de la conversacion, asi que se
        # decide leyendola -- ver decidir_pedido_humano en forzado.py.
        decision_humano, evidencia_humano = _decidir_pedido_humano(
            config, estado["historial"])
        if decision_humano:
            # La evidencia es lo que ESCRIBIO el cliente: no va al log.
            registrar("escalamiento", "pedido de una persona",
                      conversation_id=id_interno(estado.get("conversacion_id")),
                      decision=decision_humano)

        # Si esta conversacion YA tuvo su caso, no se abre otro: lo que
        # sigue vivo es la deteccion del cierre. Sin este freno, una vuelta
        # despues de que una persona la atendio podia crear un caso duplicado.
        if estado["ya_escalada"] and evaluacion:
            evaluacion = {**evaluacion, "escalar": False}

        forzado, motivo_forzado = escalada_forzada(config, registro_herramientas)
        # Una accion que se ejecuto y no se pudo confirmar escala por el
        # motivo que declara su propia herramienta, no por lo que el modelo
        # opine del resultado. Va despues de escalada_forzada y solo si esa no
        # encontro nada: una herramienta que fallo AHORA pesa mas que una
        # comprobacion de un turno anterior.
        if not forzado and (veredicto_accion or {}).get("motivo_escalada"):
            forzado = veredicto_accion["motivo_escalada"]
            motivo_forzado = veredicto_accion.get("por_que", "")
        # Y lo mismo cuando el que lo pidio fue el cliente: o lo dijo claro, o
        # se le pregunto y contesto que si. Las dos son cosas que dijo EL, no
        # lecturas de su tono, y por eso no dependen de que el evaluador
        # coincida: el 18/08/2026 se midio que ante el mismo historial
        # responde distinto en llamadas seguidas.
        #
        # Va despues de las herramientas a proposito: una que fallo en este
        # turno describe mejor lo que hay que hacer que "pidio una persona".
        # De cualquiera de las dos formas termina en manos de alguien.
        if not forzado and decision_humano in (PIDE_HUMANO, CONFIRMA):
            forzado = config.escalamiento.motivo_pide_humano
            motivo_forzado = (
                f"el cliente pidio hablar con una persona: "
                f"\"{evidencia_humano[:120]}\"" if decision_humano == PIDE_HUMANO
                else f"se le pregunto si queria una persona y dijo que si: "
                     f"\"{evidencia_humano[:120]}\"")
        if estado["ya_escalada"]:
            forzado, motivo_forzado = None, ""
        if forzado:
            evaluacion = dict(evaluacion or {})
            if not evaluacion.get("escalar"):
                # motivo_forzado cita al cliente: queda en la evaluacion, no en el log.
                registrar("escalamiento", "escalada forzada",
                          conversation_id=id_interno(estado.get("conversacion_id")),
                          motivo=forzado)
            evaluacion["escalar"] = True
            evaluacion["motivo"] = forzado
            evaluacion["necesita_humano"] = True
            # El resumen y la etiqueta los deja el evaluador si los trajo; si
            # no vino nada (fallo entero), se completa lo minimo para que el
            # caso no llegue mudo a la bandeja.
            evaluacion.setdefault("etiqueta", "")
            # El resumen por defecto cuenta lo UNICO que se sabe con
            # certeza: que forzo la escalada. Antes decia siempre que una
            # consulta no habia devuelto datos y que habia que revisar a
            # mano -- escrito para el caso de una herramienta que FALLA, y
            # falso cuando lo que paso fue lo contrario: una herramienta que
            # salio bien y dejo un pedido para aplicar. Visto el 28/08/2026
            # en un cambio de clave de WiFi, con el caso creado y el pedido
            # anotado, mientras el resumen hablaba de un diagnostico fallido.
            #
            # Y si lo que forzo la escalada fue una herramienta que TOMO un
            # pedido, el resumen es el pedido mismo: es lo que hay que hacer,
            # y tiene que estar en el primer renglon del caso y no adentro de
            # la traza. Solo cuando el motivo salio de 'escalar_al_completar':
            # si escalo porque algo FALLO, un pedido tomado en el mismo turno
            # no es lo que hay que resolver.
            pedido = ""
            if forzado in motivos_por_hecho(config):
                pedido = next((l.get("resumen") for l in (registro_herramientas or [])
                               if l.get("resumen")), "")
            # Sin pedido tomado NO se inventa un resumen. Aca iba una frase
            # escrita para quien programo esto ("El evaluador no dejo
            # resumen... escalo porque 'ping_cliente' no pudo ejecutarse"):
            # nombra una pieza interna y una herramienta, dos cosas que no
            # significan nada para quien abre el caso en la bandeja, y se
            # llevaba el primer renglon, que es el mas leido. La bandeja ya
            # resuelve mejor el hueco: muestra el primer mensaje del cliente
            # y lo rotula "lo que escribio, sin resumir", asi que quien lee
            # sabe si tiene una sintesis o una cita. Un resumen vacio deja
            # que ese respaldo aparezca; uno de relleno se lo tapa.
            if pedido:
                evaluacion.setdefault("resumen", f"Pedido del cliente: {pedido}")
                # Y el proximo paso EMPIEZA por el pedido, exacto, aunque el
                # evaluador haya escrito el suyo: quien lo aplica tiene que
                # leer QUE poner sin buscarlo en el chat (pedido del usuario,
                # 01/12/2026, PRD §8.54). El evaluador lo parafrasea --
                # "aplicar el cambio de clave registrado" -- y el valor solo
                # lo tiene exacto este texto, que armo el codigo.
                evaluacion["siguiente_paso"] = resumen.paso_con_el_pedido(
                    evaluacion.get("siguiente_paso", ""), pedido)
        # De que es esta conversacion. Se guarda SIEMPRE que el evaluador
        # haya clasificado, escale o no: el 'caso_manual' ya se calculaba en
        # cada turno pero solo se leia para decidir el agendamiento
        # automatico, y despues se tiraba -- una conversacion que el
        # asistente resolvio solo terminaba en la bandeja sin ninguna
        # etiqueta de que trataba. Ver supabase/202608180923_caso_conversacion.sql.
        # 'etiqueta' va junto con el caso y por el mismo motivo: sale de la
        # misma llamada al evaluador y hasta el 15/09/2026 se persistia SOLO
        # al escalar. Medido: 62 de 178 conversaciones reales sin etiquetar.
        if evaluacion and (evaluacion.get("caso_manual") or evaluacion.get("etiqueta")):
            persistencia.marcar_caso(tenant, conversation_id,
                                     evaluacion.get("caso_manual"),
                                     evaluacion.get("etiqueta") or "")

        # Un agendamiento pospuesto tiene que VOLVER, aunque el modelo no
        # pida escalar de nuevo. Cuando el verificador pide un dato que
        # faltaba, la escalada se pospone un turno (mas abajo) -- y hasta el
        # 21/08/2026 el caso solo regresaba si el modelo, por su cuenta,
        # volvia a decidir escalar. Medido contra la ONU de prueba: en el
        # turno siguiente el modelo pregunto por el tomacorriente en vez de
        # escalar, la verificacion no volvio a correr nunca, y la
        # conversacion quedo colgada -- el agente prometiendole un tecnico al
        # cliente en cada turno, sin un solo ticket detras. Es exactamente la
        # falla con la que se abrio este trabajo.
        if estado.get("agendamiento_pendiente") and not (evaluacion or {}).get("escalar"):
            registrar("agendamiento", "se retoma el caso pospuesto: el modelo no "
                                      "volvio a escalar por su cuenta",
                      conversation_id=id_interno(estado.get("conversacion_id")))
            evaluacion = {**(evaluacion or {}), **estado["agendamiento_pendiente"],
                         "escalar": True}

        if evaluacion and evaluacion.get("escalar"):
            # Se consume aca: si hace falta posponer otra vez, la rama de
            # abajo lo vuelve a guardar. Sin esto, un caso ya resuelto
            # (ticket o humano) seguiria retomandose cada turno.
            estado["agendamiento_pendiente"] = None
            necesita_humano = evaluacion.get("necesita_humano", True)
            nota_ticket = ""
            posponer = False
            # Tiene que existir SIEMPRE, no solo dentro de la rama de
            # agendamiento: mas abajo decide que se le promete al cliente, y
            # esa promesa no puede depender de una variable que a veces no se
            # asigno. Ver el comentario del aviso final.
            id_ticket_auto = None
            # El ticket que deja el trabajo anotado en la operacion. Se
            # cuenta aparte del de visita a proposito -- ver mas abajo.
            id_ticket_operativo = None

            # --- una vuelta mas antes de pasarlo a un humano ----------------
            # Solo para los motivos que el tenant declaro (por defecto,
            # ninguno). Ver escalamiento.merece_un_intento y el campo en
            # nucleo/config/schema.py.
            #
            # La nota le pide al modelo que ACTUE, no que contenga. Es la
            # diferencia que importa con un cliente furioso: "entiendo tu
            # frustracion, lamento las molestias" repetido suena a libreto y
            # lo enfurece mas; "ya vi tu equipo, la señal esta bien, te lo
            # estoy reiniciando" lo calma, porque es lo que vino a buscar.
            # Nadie pasa a un humano sin haber intentado nada.
            #
            # Vale para CUALQUIER motivo que haya elegido el modelo, y por eso
            # esta aparte de 'intentar_resolver_antes': aquello es una lista
            # que el tenant declara motivo por motivo; esto es la regla de
            # abajo de todo, y no depende de acertar que motivo va a elegir.
            #
            # Lo que la hizo falta: a las 14:50 se le agrego al evaluador la
            # instruccion de no leer un tramite como un pedido de hablar con
            # una persona. Funciono en la prueba, y a las 22:01 volvio a pasar
            # exactamente lo mismo -- mismo mensaje, otra conversacion, motivo
            # 'solicitud_explicita', traza vacia. El caso se abrio sin
            # identidad verificada, sin pedido tomado y sin ticket.
            #
            # Una escalada forzada por una herramienta NO pasa por aca: esa ya
            # tiene un hecho detras, que es justo lo que aca falta.
            #
            # LA DECISION ENTERA VIVE EN forzado.por_que_posponer, y aca solo
            # se aplica. Es una sola funcion por una razon medida el
            # 25/09/2026, dos veces el mismo dia: una funcion correcta y un
            # camino real que no la usaba -- un auditor puso el api.py
            # anterior y la prueba siguio en verde. Si esta rama vuelve a
            # tener un 'if' propio, la prueba que importa esa funcion deja de
            # afirmar sobre lo que corre.
            #
            # Desde ese dia hay ademas una tercera razon para posponer: el rol
            # de entrada declara una sola herramienta, la de derivar. Para el,
            # "manos vacias" era su estado permanente y su escalada se
            # posponia SIEMPRE, con una nota que le pedia identificar al
            # cliente y avanzar con un procedimiento -- dos cosas que no puede
            # hacer. Ahora se pospone UNA vez con una nota que le pide lo
            # unico que puede: derivar. Si tampoco deriva, la siguiente no se
            # pospone y se escala. Respeta 'intentar_resolver_antes' del tenant
            # y no elige destino por el modelo. Ver el docstring de la funcion.
            if _aplicar_posposicion(config, rol_cfg, estado, forzado=forzado,
                                    motivo=evaluacion.get("motivo")):
                posponer = True
                # Se persiste ACA, en el turno que decide. Ver el
                # docstring de _persistir_routing: el bloque de
                # persistencia de arriba ya paso cuando llegamos aca.
                _persistir_routing(tenant, conversation_id, estado)

            # --- verificacion automatica de agendamiento --------------------
            # Solo corre si el tenant declaro ESTE caso puntual en
            # 'escalamiento.agendamiento_automatico' (apagado por defecto,
            # ver nucleo/config/schema.py:Escalamiento). Ver
            # nucleo/seguimiento/agendamiento.py para el detalle.
            caso_manual = evaluacion.get("caso_manual")
            herramienta_auto = (config.escalamiento.agendamiento_automatico.get(caso_manual)
                                if caso_manual else None)
            # Dos motivos distintos para saltear la verificacion, y los dos
            # valen:
            #
            # 'not posponer' -- si ya se pospuso arriba, esta escalada no va a
            # ocurrir en este turno y 'verificar' es otra llamada al modelo.
            #
            # 'not forzado' -- cuando la escalada la fuerza una herramienta que
            # no pudo ejecutarse, no hay nada que verificar ni que repreguntar.
            # El verificador veria el checklist incompleto y pospondria la
            # escalada para pedirle un dato mas al cliente: un dato que no
            # cambia nada, porque lo que falta no lo tiene el cliente sino
            # nuestro sistema. Visto el 18/08/2026 -- la escalada forzada se
            # activaba y quedaba atrapada justo aca, asi que al cliente se le
            # prometia un colaborador que no llegaba nunca.
            # Antes que nada, el veto: hay trazas con las que agendar es un
            # ERROR aunque todo lo demas de al derecho. La caida compartida
            # es la que lo motiva -- desde la ONU de un cliente se ve igual
            # que su fibra cortada, que es la evidencia que agenda sola.
            # Treinta reportes de la misma caida = treinta tecnicos
            # despachados por una falla que no esta en ninguna de las casas.
            veto = (agendamiento.veto_de_agendamiento(config, caso_manual,
                                                      estado["historial"])
                    if herramienta_auto and caso_manual else None)
            if veto:
                registrar("agendamiento", "VETADO: no se agenda visita individual, el caso "
                                          "sigue el camino normal", veto=veto)
                herramienta_auto = None

            # Y solo si el rol tiene con que completar un checklist. Un rol sin
            # herramientas no verifica identidad, y agendar() rechaza sin
            # sesion.id_cliente: sin esto, la escalada del rol de entrada
            # --que desde el 25/09/2026 ya no se pospone-- entraba aca por
            # primera vez, gastaba la llamada del verificador y, si este
            # devolvia una pregunta, volvia a posponer. El mismo limbo, un
            # turno mas corto.
            if (herramienta_auto and not posponer and not forzado
                    and puede_intentar_algo(config, rol_cfg)):
                # Primero lo barato: si la traza ya prueba por si sola que
                # corresponde visita (evidencia de la RED, no del relato del
                # cliente), se agenda sin consultar el manual -- y sin gastar
                # la llamada al modelo que cuesta el verificador. Ver
                # 'evidencia_suficiente' en schema.py: el checklist que el RAG
                # recupera esta escrito para una persona que atiende, y en
                # estas ramas pide datos que no existen (el 21/08/2026 exigia
                # "¿que mensaje aparece en el dispositivo?" a alguien sin
                # ninguna conexion de la cual leer un mensaje).
                directo = agendamiento.evidencia_ya_alcanza(
                    config, caso_manual, estado["historial"])
                if directo:
                    registrar("agendamiento", "evidencia suficiente: se agenda sin pasar por "
                                              "el checklist del manual", evidencia=directo)
                    veredicto = {"checklist_completo": True,
                                 "corresponde_agendar": True,
                                 # Mismo respaldo que el ticket de la
                                 # operacion: sin resumen, lo que escribio el
                                 # cliente. Un tecnico que recibe la visita
                                 # con la descripcion vacia no sabe a que va.
                                 "descripcion_visita": (
                                     (evaluacion.get("resumen") or "").strip()
                                     or _primer_mensaje_del_cliente(estado["historial"])
                                 )[:400]}
                else:
                    try:
                        veredicto = agendamiento.verificar(config, tenant, rol, estado["historial"])
                    except Exception as e:
                        registrar("agendamiento", "fallo al verificar", error=e)
                        veredicto = None

                # Sin esta linea, un veredicto que dice "no" es invisible: no
                # hay ticket, no hay error, y desde afuera se ve igual que si
                # el agendamiento no estuviera configurado.
                if veredicto:
                    # 'pregunta_faltante' la redacta el modelo sobre la
                    # conversacion: se dice SI falta algo, no que.
                    registrar("agendamiento", "veredicto", caso=caso_manual,
                              checklist_completo=veredicto.get("checklist_completo"),
                              corresponde_agendar=veredicto.get("corresponde_agendar"),
                              falta_dato=bool(veredicto.get("pregunta_faltante")))

                if (veredicto and veredicto.get("checklist_completo") and veredicto.get("corresponde_agendar")
                        and _efecto_del_turno(tenant, canal, id_sesion, estado,
                                              "agendamiento_automatico")):
                    id_ticket_auto = agendamiento.agendar(
                        config, tenant, estado["sesion"], herramienta_auto,
                        veredicto.get("descripcion_visita", ""))
                    if id_ticket_auto:
                        ticket_creado = True
                        # Queda anotado en la conversacion, no solo dentro del
                        # texto del caso: es lo que permite responder y cerrar
                        # ese ticket despues sin parsear un parrafo.
                        persistencia.guardar_ticket_operativo(
                            tenant, conversation_id, id_ticket_auto)
                        necesita_humano = False
                        nota_ticket = (f"\n\nVisita tecnica agendada "
                                       f"automaticamente (ticket #{id_ticket_auto}).")
                elif (veredicto and not veredicto.get("checklist_completo")
                      and veredicto.get("pregunta_faltante")
                      and not estado["repreguntado_agendamiento"]):
                    # Una sola oportunidad de cerrar el hueco antes de
                    # escalar de verdad -- si el cliente no puede
                    # resolverlo, el proximo intento ya no repregunta.
                    estado["repreguntado_agendamiento"] = True
                    # Lo que hace falta para retomarlo solo el turno que
                    # viene. 'repreguntado_agendamiento' ya en True garantiza
                    # que la proxima vuelta NO repregunte de nuevo: o sale
                    # ticket, o sale humano.
                    estado["agendamiento_pendiente"] = {
                        "motivo": evaluacion.get("motivo", ""),
                        "etiqueta": evaluacion.get("etiqueta", ""),
                        "resumen": evaluacion.get("resumen", ""),
                        "caso_manual": caso_manual,
                        "necesita_humano": necesita_humano,
                    }
                    estado["nota_pendiente"] = (
                        "(Nota del sistema, no del cliente) Antes de "
                        "escalar, falta confirmar un dato puntual del "
                        f"procedimiento: {veredicto['pregunta_faltante']} "
                        "Pediselo al cliente en tu proxima respuesta, de "
                        "forma natural.")
                    posponer = True

            if not posponer:
                # RESERVA DEL CONTROL HUMANO, antes de cualquier efecto de la
                # escalada (ticket operativo, caso del CRM). Escritura en
                # paralelo (B3.2): la verdad nueva queda en 'humano' aunque
                # despues fallen el ticket o el CRM, y nunca vuelve sola a la
                # IA. Todavia no decide la pausa -- eso sigue en el legado
                # hasta el corte de control --, por eso un fallo aca se anota
                # y no detiene el turno. Si ya se agendo una visita sola
                # (necesita_humano=False) no hay nada que reservar.
                reservado = False
                escalada_propia = False
                if necesita_humano:
                    try:
                        r_reserva = transiciones.escalar(
                            tenant, conversation_id, motivo=evaluacion.get("motivo", ""),
                            clave=f"escalada:{mensaje_id}" if mensaje_id else None)
                        # Reservado = la base YA dice humano, se haya aplicado
                        # ahora o por un reintento de la misma escalada.
                        reservado = r_reserva.aplicada or r_reserva.motivo in ("reintento", "sin_cambio")
                        # La version que escribio ESTE turno es la esperada al
                        # enviar (D24, punto 2). 'sin_cambio' no la mueve: si
                        # otro ya la paso a humano, el envio tiene que frenar.
                        if r_reserva.aplicada or r_reserva.motivo == "reintento":
                            escalada_propia = True
                            estado["escalada_del_turno"] = {
                                "conversation_id": str(conversation_id),
                                "version": r_reserva.version}
                            estado["autorizacion_turno"] = {
                                "conversation_id": str(conversation_id),
                                "relevo_version": r_reserva.version,
                                "escalada_version": r_reserva.version}
                    except Exception as e:
                        registrar("relevo", "no se pudo reservar el control humano", error=e)
                # El trabajo queda anotado donde la operacion lo ve, con un
                # tecnico asignado -- no solo en la bandeja interna del
                # asistente. Distinto del agendamiento automatico: eso decide
                # SI corresponde un tecnico y pasa por el verificador del
                # manual; esto no decide nada, el caso ya se escalo. Si ya se
                # agendo una visita en este mismo turno no se duplica: ese
                # ticket ya es el trabajo anotado.
                #
                # En variable PROPIA, no en 'id_ticket_auto': ese decide el
                # aviso de "tu visita ya quedo agendada" que se le suma a la
                # respuesta, y un ticket de diagnostico NO es una visita.
                # Reusarlo hacia que el cliente escuchara que iba un tecnico a
                # su casa cuando lo unico que paso fue que el caso quedo
                # anotado -- visto el 21/08/2026 en la primera prueba de este
                # mismo codigo. Con la variable separada, el turno cae en la
                # rama de escalada sin visita, que le dice la verdad: que lo
                # toma una persona.
                entrada_ticket = (
                    agendamiento.ticket_para_escalar(config, caso_manual,
                                                     estado["historial"])
                    if caso_manual and not id_ticket_auto else None)
                nombre_ticket = entrada_ticket.herramienta if entrada_ticket else None
                # D25: el ticket y el caso del CRM son de ESTA escalada si la
                # reserva la escribio este turno; si no, son un efecto autonomo
                # y piden que la IA siga controlando.
                clase_escalada = (autorizacion_relevo.SYNC_ESCALADA if escalada_propia
                                  else autorizacion_relevo.AUTONOMO_IA)
                if nombre_ticket and not _efecto_del_turno(
                        tenant, canal, id_sesion, estado, "ticket_de_escalada",
                        clase=clase_escalada):
                    nombre_ticket = None
                if nombre_ticket:
                    # La sugerencia va PRIMERO en la descripcion, no al
                    # final: un ticket con asunto generico se abre para saber
                    # de que es, y quien lo lee tiene que encontrar eso en la
                    # primera linea. Al pie se lo come el resto del texto.
                    # El ticket de la operacion SI necesita cuerpo -- a
                    # diferencia de la bandeja, que sabe caer al mensaje del
                    # cliente por su cuenta. Cuando no hay resumen se usa lo
                    # mismo que usaria ella: lo que escribio el cliente. Es
                    # de el y es cierto, y sirve mas que un ticket en blanco.
                    descripcion_ticket = (evaluacion.get("resumen", "") or "")
                    if not descripcion_ticket.strip():
                        descripcion_ticket = _primer_mensaje_del_cliente(
                            estado["historial"])

                    # LA FICHA DE TV VA DEBAJO DEL RELATO, no en su lugar.
                    #
                    # El resumen dice que paso; la ficha dice lo que se
                    # confirmo -- marca, conexion, que guia se entrego. Lo
                    # arma el codigo con lo que ya se resolvio, en vez de
                    # confiar en que el modelo lo recuerde bien al redactar
                    # (ver escalamiento.ficha_tv). Vacia si la conversacion
                    # no fue de television.
                    ficha = escalamiento.ficha_tv(
                        estado["sesion"], evaluacion,
                        evidencias=_evidencias_de(tenant, conversation_id))
                    if ficha:
                        descripcion_ticket = (
                            descripcion_ticket.strip() + chr(10) * 2 + ficha)
                    sugerido = (evaluacion.get("asunto_sugerido") or "").strip()
                    if sugerido:
                        descripcion_ticket = (
                            "[Sin clasificar] El asistente sugiere la categoria "
                            + chr(34) + sugerido + chr(34)
                            + " para casos como este." + chr(10) + chr(10)
                            + descripcion_ticket)

                    id_ticket_operativo = agendamiento.agendar(
                        config, tenant, estado["sesion"], nombre_ticket,
                        descripcion_ticket[:400],
                        area=entrada_ticket.area,
                        asunto=entrada_ticket.asunto,
                        prioridad=entrada_ticket.prioridad)
                    if id_ticket_operativo:
                        ticket_creado = True
                        registrar("escalamiento", "ticket operativo creado",
                                  ticket=id_ticket_operativo, herramienta=nombre_ticket,
                                  conversation_id=id_interno(conversation_id))
                        persistencia.guardar_ticket_operativo(
                            tenant, conversation_id, id_ticket_operativo)
                        # Que el numero quede en el caso: quien lo tome en la
                        # bandeja tiene que poder saltar al ticket sin buscarlo.
                        nota_ticket += (chr(10) + chr(10) + "Ticket operativo #"
                                       + str(id_ticket_operativo)
                                       + " (" + nombre_ticket + ").")
                    else:
                        # Que NO haya salido importa: quien lea el caso en la
                        # bandeja tiene que saber que la operacion no lo
                        # recibio, en vez de suponer que si.
                        registrar("escalamiento", "no se pudo crear el ticket operativo",
                                  herramienta=nombre_ticket,
                                  conversation_id=id_interno(conversation_id))

                # Lo que el cliente va a leer en este turno, decidido ANTES
                # de escalar y no despues. Dos motivos, y el segundo es el que
                # obliga:
                #
                # (1) El aviso de visita se decide por el TICKET REAL, no por
                # 'necesita_humano'. El evaluador puede devolver
                # necesita_humano=false por su cuenta (caso registrado para
                # seguimiento, sin urgencia) sin que se haya agendado nada:
                # atado a esa bandera, el cliente escuchaba "tu visita ya
                # quedo agendada" cuando no existia ninguna visita. Visto el
                # 15/08/2026 -- el peor error posible aca es prometerle a
                # alguien un tecnico que no va a ir. Este aviso SI se suma al
                # texto del modelo: el turno cierra con el diagnostico ("esto
                # necesita ir a la casa") y el aviso lo completa.
                #
                # (2) El traspaso a una persona REEMPLAZA la respuesta, no se
                # le suma. Pegarlo al final producia mensajes que se
                # contradicen solos: la escalada se evalua DESPUES de que el
                # modelo contesto, asi que cuando escribio su respuesta
                # todavia no sabia que el turno terminaba en traspaso. Visto
                # en produccion el 15/08/2026 -- al cliente le llego "necesito
                # verificar tu identidad: ¿me pasas tu cedula?" y debajo "Te
                # paso con un companero", y no habia forma de saber si mandar
                # la cedula o esperar. Lo que se descarta no se pierde: si el
                # caso pasa a una persona, la pregunta que el modelo iba a
                # hacer ya no corre. El texto es del tenant, asi que el tono
                # se ajusta en config.escalamiento.mensaje.
                #
                # Y se calcula aca arriba, antes de crear el caso, porque la
                # transcripcion que viaja al caso tiene que llevar ESTE texto
                # y no el borrador que el modelo escribio sin saber que el
                # turno terminaba en traspaso.
                if id_ticket_auto:
                    respuesta_al_cliente = (
                        f"{respuesta}\n\nTu visita tecnica ya quedo agendada, "
                        f"un tecnico te va a contactar para coordinar.").strip()
                else:
                    # El texto depende del MOTIVO: anunciar un pedido que
                    # salio bien no se dice igual que anunciar una queja.
                    respuesta_al_cliente = _mensaje_de_escalada(
                        config, evaluacion.get("motivo")) or respuesta

                se_intento_escalar = True
                caso_creado = _efecto_del_turno(
                    tenant, canal, id_sesion, estado, "caso_de_escalada",
                    clase=clase_escalada) and escalamiento.escalar(
                    config, tenant, id_sesion, conversation_id, estado["historial"],
                    evaluacion.get("motivo", ""), evaluacion.get("etiqueta", ""),
                    resumen=(evaluacion.get("resumen", "") + nota_ticket).strip(),
                    necesita_humano=necesita_humano,
                    no_se_pudo_comprobar=evaluacion.get("no_se_pudo_comprobar", ""),
                    siguiente_paso=evaluacion.get("siguiente_paso", ""),
                    # El mismo asunto con el que entra el ticket, para que
                    # la cola del CRM y la de la operacion se lean igual.
                    # De los DOS caminos que abren ticket, el que haya
                    # corrido: el elegido por la traza al escalar, o el fijo
                    # de la herramienta cuando la visita se agendo sola.
                    asunto=(entrada_ticket.asunto if entrada_ticket
                            else (agendamiento.asunto_fijo_de(config, herramienta_auto)
                                  if id_ticket_auto and herramienta_auto else "")),
                    nombre_cliente=getattr(estado["sesion"], "nombre", "") or "",
                    # Para que el caso muestre la conversacion como la vivio
                    # el cliente, no como la escribio el modelo.
                    respuesta_al_cliente=respuesta_al_cliente,
                    asignar_a=(agendamiento.perfil_del_area(
                        tenant,
                        config.escalamiento.area_por_caso.get(caso_manual, ""),
                        config)
                        if caso_manual else None) or "")
                # QUEDO REGISTRADO EN ALGUN LADO, SI O NO. Una sola variable.
                #
                # Antes esto se calculaba dos veces y para cosas distintas:
                # mas abajo decidia QUE se le dice al cliente, y la pausa
                # decidia por su cuenta mirando solo 'caso_id'. Prometiamos
                # con tres llaves y vigilabamos con una.
                #
                # Con ticket operativo y sin caso del CRM: al cliente se le
                # decia que un compañero lo iba a atender, 'escalada' quedaba
                # en true, 'caso_id' en None, y en el turno siguiente
                # 'caso_sigue_abierto(None)' contestaba false -- el codigo
                # concluia que el caso habia cerrado y el bot volvia a
                # atender a alguien a quien se le prometio una persona. Dos
                # interlocutores para el mismo cliente.
                quedo_registrado = bool(id_ticket_auto or caso_creado
                                        or id_ticket_operativo)

                # La pausa (arriba, "si ya se escalo, el bot NO contesta")
                # solo tiene sentido cuando de verdad hay un humano al que
                # esperar -- si se agendo solo, el bot sigue atendiendo
                # normal desde el proximo mensaje. Y si no quedo registrado
                # en ningun lado, tampoco: ver mas abajo.
                # FAIL-CLOSED (Q5): si la reserva quedo en la base, la pausa es
                # un hecho aunque el ticket y el CRM hayan fallado -- la base
                # ya dice que esta conversacion espera a una persona, y la
                # memoria no puede decir otra cosa. Solo si ni siquiera la
                # reserva se pudo guardar se vuelve a lo de antes.
                estado["escalada"] = necesita_humano and (quedo_registrado or reservado)
                reservado_turno = reservado
                # Y POR QUE se escalo. Lo lee el aviso que recibe el cliente
                # en cada mensaje mientras espera: sin esto se le contestaba
                # con el texto generico ("entiendo tu molestia") aunque
                # hubiera escalado por un tramite, porque el motivo solo
                # estaba en la base y la sesion viva no lo miraba.
                estado["motivo_escalada"] = evaluacion.get("motivo")
                # El caso queda guardado para poder consultarlo despues: es lo
                # que permite que la pausa de arriba sepa cuando el humano lo
                # cerro y el asistente pueda retomar solo.
                try:
                    estado["caso_id"] = persistencia.caso_de_conversacion(tenant, conversation_id)
                except Exception as e:
                    registrar("escalamiento", "no se pudo leer el caso de la conversacion", error=e)

                # UNA PAUSA QUE NO SE VA A DESPAUSAR SOLA: dejarla dicha.
                #
                # Con registro pero sin caso del CRM, la conversacion queda
                # pausada y nadie mira el estado de la otra cola, asi que solo
                # sale por devolucion explicita de una persona. Es el lado
                # correcto para equivocarse, pero si empieza a pasar seguido
                # hay clientes esperando a alguien que quiza no los vea.
                #
                # Hoy es raro -- 2 de 63 escalamientos historicos, los dos del
                # 11/08/2026 y con pinta de prueba-- y por eso NO se construyo
                # un 'ticket_sigue_abierto()': seria otra API que consultar y
                # otro fail-safe que mantener para un caso que no ocurre. Se
                # mide primero. Esta linea es el instrumento: la rama era muda,
                # y sin ella la unica forma de enterarse es que alguien note un
                # cliente callado.
                if necesita_humano and quedo_registrado and not estado["caso_id"]:
                    registrar("escalamiento", "traspaso registrado SIN caso del CRM -- la "
                                              "conversacion queda pausada hasta que una persona "
                                              "la devuelva. Si esto se repite, revisar por que "
                                              "el caso no se crea.",
                              conversation_id=id_interno(conversation_id))

                # Escalo y no quedo registrado en ningun lado: no se le
                # puede decir al cliente que si.
                #
                # Alcanza con que haya quedado en UNO de los tres: el caso lo
                # pone en la cola del CRM y el ticket (automatico u operativo)
                # en la de la operacion. Cualquiera de ellos es una persona
                # que lo va a ver, que es lo que el aviso promete. Si no quedo
                # en ninguna -- el 28/08/2026 el CRM rechazo un caso con un
                # 400 y al cliente se le contesto igual que su pedido habia
                # quedado registrado -- se le dice la verdad y se le pide que
                # escriba de nuevo, que es lo que dispara el reintento.
                #
                # Con la reserva hecha, el pedido de atencion humana SI quedo:
                # se le dice el anuncio normal, que promete una persona y no
                # un numero de caso. Pedirle que escriba de nuevo seria
                # mandarlo a insistirle a un bot que ya no le va a contestar.
                if quedo_registrado or reservado:
                    respuesta = respuesta_al_cliente
                else:
                    respuesta = _mensaje_si_no_quedo(config) or respuesta

                # Y SI NO QUEDO, EL ESTADO TIENE QUE ACOMPAÑAR AL MENSAJE.
                #
                # Le decimos "escribime de nuevo" justamente para que el
                # proximo mensaje reintente. Pero 'escalada' y 'ya_escalada'
                # quedaban en true igual, asi que ese reintento no podia
                # ocurrir: 'ya_escalada' lo bloquea como duplicado, y una
                # pausa fail-closed se lo tragaria. Le pedimos que insista y
                # despues no lo escuchabamos.
                #
                # Sin registro no hay nadie a quien esperar ni caso que
                # consultar: se limpia todo y la conversacion sigue viva.
                estado["ya_escalada"] = quedo_registrado or reservado
                if not quedo_registrado:
                    estado["caso_id"] = None
                # El mensaje del asistente ya se guardo (mas arriba, antes de
                # poder evaluar la escalada -- necesitaba conversation_id).
                # Sin esto el HTTP response trae el aviso pero /conversaciones
                # sigue mostrando el texto de antes.
                if mensaje_id:
                    try:
                        persistencia.actualizar_contenido_mensaje(tenant, mensaje_id, respuesta)
                    except Exception as e:
                        registrar("persistencia", "no se pudo actualizar el aviso de escalada", error=e)
        elif decision_humano == PREGUNTAR:
            # Ni lo pidio ni es una consulta normal: esta diciendo que esto no
            # se le esta resolviendo. No se decide por el --escalar aca abre
            # casos que nadie pidio, y no escalar lo deja golpeando una
            # pared--: se le PREGUNTA, y decide su respuesta.
            #
            # El texto se agrega despues de _cerrar_el_traspaso, al final del
            # turno: esa funcion revisa si la respuesta promete una persona, y
            # la pregunta nombra una. Ver mas abajo.
            preguntar_por_humano = True
            registrar("escalamiento", "se pregunta si quiere una persona",
                      conversation_id=id_interno(conversation_id))
        elif _hay_verificacion_pendiente(tenant, conversation_id):
            # CANDADO. Mientras una accion siga sin comprobarse, esta
            # conversacion no se cierra ni se pregunta si cerrarla: todavia no
            # se sabe si lo que se hizo sirvio. Cerrar aca dejaria al cliente
            # sin servicio y al caso marcado como resuelto.
            #
            # No se queda trabado para siempre: la verificacion se resuelve
            # sola --confirmada, no confirmada o no verificable-- al agotar
            # sus intentos, y una conversacion abandonada la cierra igual el
            # barrido por inactividad.
            registrar("verificacion", "no se cierra, hay una accion sin comprobar",
                      conversation_id=id_interno(conversation_id))
        elif (evaluacion and estado["cierre_propuesto"] and _pregunta_de_cierre(config)
                and not evaluacion.get("confirma_cierre")):
            # Se le pregunto y NO dijo que si: trajo otra cosa. La pregunta
            # queda sin usar y se le vuelve a hacer cuando corresponda -- si
            # no se limpiara, el proximo turno que parezca terminado cerraria
            # sin haberle preguntado por lo nuevo.
            estado["cierre_propuesto"] = False
        elif (evaluacion and evaluacion.get("resuelta")
                and _pregunta_de_cierre(config)
                and not evaluacion.get("confirma_cierre")):
            # Antes de cerrar, se PREGUNTA. Vale para el camino normal igual
            # que para el escalado: "gracias" y "ok" son despedidas, no
            # confirmaciones de que no quedo nada pendiente, y el modelo las
            # lee como lo mismo. Se suma a lo que ya contesto, que suele ser
            # su propio saludo.
            estado["cierre_propuesto"] = True
            respuesta = f"{respuesta}\n\n{_pregunta_de_cierre(config)}".strip()
            if mensaje_id:
                try:
                    persistencia.actualizar_contenido_mensaje(tenant, mensaje_id, respuesta)
                except Exception as e:
                    registrar("persistencia", "no se pudo agregar la pregunta de cierre", error=e)
        elif evaluacion and (evaluacion.get("resuelta")
                             or evaluacion.get("confirma_cierre")):
            # Ya se le pregunto (o el tenant no quiere que se pregunte) y
            # confirmo: cierra la conversacion en la bandeja (ver
            # cerrar_conversacion en persistencia). El propio saludo de
            # despedida del modelo ya cumple el rol de "mensaje de cierre" --
            # no hace falta agregar otro, sonaria repetido.
            # Si detras hay un caso --porque esta conversacion paso por una
            # persona y volvio-- se cierran los tres, no solo el chat. Dejar
            # el caso y el ticket abiertos obligaria a cerrarlos a mano
            # justo cuando el cliente ya dijo que quedo conforme.
            try:
                if not _efecto_del_turno(tenant, canal, id_sesion, estado, "cierre_por_confirmacion"):
                    raise _CierreCancelado()
                caso = estado.get("caso_id") or persistencia.caso_de_conversacion(
                    tenant, conversation_id)
                if caso:
                    hecho = operativo.cerrar_todo(
                        config, tenant,
                        {"id": conversation_id, "caso_id": caso,
                         "ticket_operativo": persistencia.ticket_operativo_de(
                             tenant, conversation_id)},
                        (config.escalamiento.texto_cierre_confirmado or "").strip()
                        or "El cliente confirmo que su caso quedo resuelto.")
                    cerrada = hecho["conversacion"]
                else:
                    # T15a/T15b: lo cierra la confirmacion del cliente. La
                    # transicion mira 'atendida_manual' para saber cual de las
                    # dos es, y deja el desenlace en NULL: que el cliente diga
                    # "ya funciona" no dice si era la ONT, el WiFi o la fibra,
                    # y esa columna existe para contar eso (B6, §3.5).
                    r_cierre = transiciones.cerrar(tenant, conversation_id,
                                                   por="cliente", config=config)
                    cerrada = r_cierre.aplicada or r_cierre.motivo == "ya_cerrada"
                if not cerrada:
                    # Quedo algo vivo (una accion propuesta, una verificacion
                    # sin resolver): no se cierra. Decirle al cliente que su
                    # caso quedo cerrado mientras el sistema sigue esperando
                    # una respuesta de afuera es la clase de mentira chica que
                    # despues nadie puede explicar.
                    registrar("conversaciones", "el cierre por confirmacion no procedio",
                              conversation_id=id_interno(conversation_id))
            except _CierreCancelado:
                pass
            except Exception as e:
                registrar("conversaciones", "no se pudo cerrar la conversacion", error=e)
            # El supervisor audita la conversacion ya cerrada y deja un
            # veredicto PENDIENTE para que una persona lo confirme desde
            # /manual -- nunca publica solo (ver nucleo/seguimiento/
            # supervisor.py). Aparte del cierre: un fallo aca no debe
            # revertir que la conversacion ya quedo cerrada.
            if cerrada:
                try:
                    supervisor.revisar(config, rol, tenant, conversation_id, estado["historial"])
                except Exception as e:
                    registrar("supervisor", "fallo al revisar la conversacion", error=e)

    # --- ¿el traspaso ocurrio de verdad? ------------------------------------
    # Tres situaciones distintas que antes se veian iguales desde afuera, y la
    # unica garantia que importa: no se afirma un traspaso que no quedo
    # registrado. Ver nucleo/seguimiento/estado_escalada.py.
    antes_del_candado = respuesta
    respuesta = _cerrar_el_traspaso(
        config, tenant, conversation_id, mensaje_id, respuesta, id_sesion,
        evaluador_fallo=evaluador_fallo, se_intento=se_intento_escalar,
        caso_creado=caso_creado, ticket_creado=ticket_creado,
        reservado=reservado_turno)

    # --- "¿quieres que te comunique con una persona?" -----------------------
    # Se agrega ACA, con el candado ya corrido: la pregunta nombra a un
    # colaborador humano, que es exactamente lo que ese candado busca en la
    # respuesta para sustituirla. Puesta antes, cualquier turno con el
    # evaluador caido la habria borrado.
    #
    # Y no se agrega si el candado sustituyo la respuesta: ese texto le pide
    # al cliente que vuelva a escribir porque su pedido NO quedo registrado.
    # Preguntarle ahi mismo si quiere una persona dice las dos cosas a la vez.
    if preguntar_por_humano and respuesta == antes_del_candado:
        pregunta = _pregunta_pide_humano(config)
        respuesta = f"{respuesta}\n\n{pregunta}".strip()
        # El historial en memoria tiene que quedar con la pregunta incluida:
        # es de ahi de donde el proximo turno saca si YA se pregunto --el
        # freno del bucle-- y si lo que el cliente acaba de contestar le
        # responde a esto o a otra cosa.
        for msg in reversed(estado["historial"]):
            if msg.get("role") == "assistant":
                msg["content"] = f"{msg.get('content') or ''}\n\n{pregunta}".strip()
                break
        if mensaje_id:
            try:
                persistencia.actualizar_contenido_mensaje(tenant, mensaje_id, respuesta)
            except Exception as e:
                registrar("persistencia", "no se pudo agregar la pregunta por una persona", error=e)

    # El turno entero, ya con lo que gastaron el evaluador de escalamiento y
    # todo lo que corre despues de componer la respuesta.
    #
    # Va aca y no en el insert porque el orden lo impide: la respuesta se
    # guarda en la linea ~1010 y el evaluador corre en la ~1120. Con solo el
    # insert, el registro por mensaje contaba media llamada de las que de
    # verdad hizo el turno -- justo el numero que hace falta para saber por
    # que un turno tardo.
    if mensaje_id_turno:
        persistencia.completar_medicion(
            tenant, mensaje_id_turno,
            tokens_entrada=ficha_consumo.tokens_entrada,
            tokens_salida=ficha_consumo.tokens_salida,
            costo_usd=ficha_consumo.costo_usd,
            llamadas_modelo=ficha_consumo.n_llamadas)

    # QUE AREA QUEDO ATENDIENDO, para quien mire la conversacion desde afuera.
    #
    # 'rol' es el parametro con el que entro el turno y se REASIGNA mas arriba
    # si el turno derivo, asi que aca vale el area que de verdad atendio -- la
    # misma que se persiste en 'rol_efectivo' y que va a recibir el proximo
    # mensaje del cliente.
    #
    # Sale en la respuesta porque sin esto no habia forma de verlo sin abrir
    # la base. Los tres bugs de derivacion del 08 y 09/09/2026 se veian todos
    # aca: uno anunciaba un pase que ya habia ocurrido, y saber que quien
    # escribia era 'ventas' -- no la puerta-- lo hacia obvio de inmediato.
    # LO QUE EL MODELO RECUERDA ES LO QUE EL CLIENTE LEYO.
    #
    # Varias guardas reescriben la respuesta DESPUES de que el motor la agrego
    # al historial (la promesa de traspaso sin registro, el aviso de escalada,
    # la pregunta de cierre) y corregian solo la fila guardada. En vivo el
    # modelo seguia recordando su texto original; tras un reinicio, el
    # reconstruido traia el corregido. Un solo punto al final, para todas.
    _sincronizar_respuesta_en_memoria(estado["historial"], inicio_turno, respuesta)

    _lanzar_autonomas(config, tenant, canal, id_sesion, estado, cerrada)

    rol_cfg_final = config.roles.get(rol)
    return {"respuesta": respuesta, "verificado": estado["sesion"].verificado,
            "cerrada": cerrada, "conversacion_id": conversation_id,
            "mensaje_id": mensaje_id, "mensaje_usuario_id": mensaje_usuario_id,
            "rol_activo": rol,
            "rol_activo_nombre": (getattr(rol_cfg_final, "area", None)
                                  or rol) if rol_cfg_final else rol,
            "pausada": False,
            # Para el punto 2 de D24 (antes del POST a Meta). No sale por /chat.
            "_autorizacion": dict(estado["autorizacion_turno"])}


@app.post("/chat")
def chat():
    """
    Un turno. El agente se puede indicar de DOS formas, y son excluyentes:

      rol         el nombre, tal cual. Lo usa el simulador de WhatsApp, que
                  necesita fijar 'cliente_final' a proposito para probar ese
                  canal, y cualquier llamador interno que ya sepa cual quiere.
      profile_id  el perfil del CRM de quien pregunta. El motor resuelve que
                  agentes tiene asignados (supabase/202608132036_agentes_por_colaborador)
                  y le arma la union: un colaborador con Soporte y Facturacion
                  puede preguntar por el ticket Y la factura en un solo turno,
                  sin elegir a cual agente le habla.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}

    # EL CANAL SE DECIDE PRIMERO, antes de leer config, crear sesion o
    # escribir nada. /chat no envia a ningun medio externo: un turno con canal
    # real que entra por aca guarda como mensaje del cliente algo que el
    # cliente no escribio, y le mueve la ventana de 24 h y el cierre por plazo
    # (SPEC/CONTRATO_RELEVO_IA_HUMANO.md, D3 y X1). El cliente real solo entra
    # por su webhook firmado. Rechazar despues de haber tocado algo no seria
    # fallar cerrado.
    #
    # Sin 'canal' sigue valiendo "api", como siempre (el asistente interno y
    # el smoke de DESPLIEGUE.md no lo mandan). Presente pero desconocido o
    # vacio NO cae en ese default: se rechaza.
    canal_pedido = cuerpo["canal"] if cuerpo.get("canal") is not None else canales.API
    try:
        canal = canales.normalizar_canal(canal_pedido)
    except canales.CanalInvalido:
        return jsonify({"error": "Canal desconocido."}), 400
    if canal in canales.REALES:
        # Sin identificador ni texto en el registro: son datos del cliente.
        registrar("chat", "rechazado un turno con canal real", canal=canal,
                  tenant=cuerpo.get("tenant"))
        return jsonify({"error": f"El canal '{canal}' no se atiende por /chat: "
                                 "sus mensajes solo entran por el webhook del "
                                 "proveedor."}), 403

    tenant = cuerpo.get("tenant")
    rol = cuerpo.get("rol")
    profile_id = cuerpo.get("profile_id")
    id_sesion = cuerpo.get("identificador_sesion")
    mensaje = cuerpo.get("mensaje")
    # Lo manda la plataforma: el motor no lee las tablas del CRM, asi que
    # quien sabe el nombre de quien inicio sesion es la pantalla.
    nombre_colaborador = (cuerpo.get("nombre_colaborador") or "").strip()

    faltantes = [nombre for nombre, valor in
                {"tenant": tenant, "identificador_sesion": id_sesion,
                 "mensaje": mensaje}.items() if not valor]
    if faltantes:
        return jsonify({"error": f"Faltan campos: {', '.join(faltantes)}"}), 400
    if not rol and not profile_id:
        return jsonify({"error": "Falta 'rol' o 'profile_id'."}), 400

    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    if profile_id:
        try:
            asignados = persistencia.agentes_de_colaborador(tenant, profile_id)
        except Exception as e:
            registrar("agentes", "fallo al resolver los del colaborador",
                      profile_id=profile_id, error=e)
            return jsonify({"error": "No se pudieron resolver los agentes."}), 500
        # Fail-closed: sin asignacion no se atiende. Caer a un agente por
        # defecto seria darle a alguien un acceso que nadie le concedio.
        if not asignados:
            return jsonify({"error": "Todavia no tienes ningun agente asignado. "
                                     "Pidele a un administrador que te asigne "
                                     "al menos uno."}), 403
        try:
            rol, rol_fusionado = fusionar_roles(config, asignados)
        except ValueError as e:
            return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
        # Copia por peticion, no se muta el config cacheado: el rol fusionado
        # existe solo para este turno. Si se registrara en el compartido,
        # apareceria como un agente mas en GET /agentes y en el editor.
        #
        # El override de modelo viaja con el: 'llm.overrides' se indexa por
        # nombre de rol, y el fusionado tiene un nombre que no figura ahi.
        # Sin esto cae en 'modelo_por_defecto', que sigue siendo el modelo
        # local -- y ese ya no corre en ningun lado.
        llm = config.llm
        modelo = modelo_fusionado(config, asignados)
        if modelo:
            llm = llm.model_copy(
                update={"overrides": {**llm.overrides, f"rol:{rol}": modelo}})
        config = config.model_copy(
            update={"roles": {**config.roles, rol: rol_fusionado}, "llm": llm})

    try:
        salida = atender_turno(config, tenant, rol, id_sesion, mensaje, canal,
                               profile_id=profile_id,
                               nombre_colaborador=nombre_colaborador)
    except motor.ErrorMotor as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400

    # 'pausada' solo viaja cuando es cierto: es la forma que ya devolvia /chat
    # antes de que existiera el webhook, y el simulador depende de ella.
    if not salida.get("pausada"):
        salida.pop("pausada", None)
    salida.pop("_autorizacion", None)
    return jsonify(salida)


@app.get("/chat/historial")
def chat_historial():
    """
    El hilo que ya tiene esta sesion, para que una pantalla pueda retomarlo.

    POR QUE HACIA FALTA, SI EL TURNO YA PERSISTIA
    ---------------------------------------------
    '/chat' guarda cada turno desde siempre --'atender_turno' llama a
    'registrar_mensaje', que hace upsert sobre 'conversations' por
    (organizacion, canal, usuario_externo)-- y el motor ademas REHIDRATA el
    hilo al atender el mensaje siguiente. O sea que la continuidad del
    CONTEXTO ya funcionaba: tras recargar la pagina, el modelo seguia sabiendo
    de que se hablaba.

    Lo que no existia era leerlo de vuelta. 'GET /conversaciones/<id>/mensajes'
    pide el UUID, y una pantalla recien cargada no lo tiene: lo unico que sabe
    es QUIEN es. El resultado era un panel vacio con un motor que recordaba
    todo -- un olvido aparente, peor que uno real, porque la respuesta
    siguiente contradice a la pantalla.

    La consulta ya estaba ('estado_de_conversacion_abierta'); faltaba la
    puerta.

    NO ATIENDE CANALES REALES, Y FALLA CERRADO
    -------------------------------------------
    Mismo criterio que '/chat': por aca no se lee el hilo de WhatsApp de un
    cliente. Esa lectura tiene su propia puerta en la bandeja, con sus
    controles de control humano y de PII; abrir un segundo camino sin ellos
    seria rodearlos. Un canal presente pero desconocido tampoco cae al
    default: se rechaza.
    """
    tenant = request.args.get("tenant")
    id_sesion = request.args.get("identificador_sesion")
    if not tenant or not id_sesion:
        return jsonify({"error": "Faltan 'tenant' e 'identificador_sesion'."}), 400

    canal_pedido = request.args.get("canal") or canales.API
    try:
        canal = canales.normalizar_canal(canal_pedido)
    except canales.CanalInvalido:
        return jsonify({"error": "Canal desconocido."}), 400
    if canal in canales.REALES:
        registrar("chat", "rechazada una lectura de historial de un canal real",
                  canal=canal, tenant=tenant)
        return jsonify({"error": f"El canal '{canal}' no se lee por aca: su "
                                 "hilo vive en la bandeja, con sus controles."}), 403

    try:
        limite = int(request.args.get("limite") or 60)
    except (TypeError, ValueError):
        return jsonify({"error": "'limite' tiene que ser un numero."}), 400
    #  Un tope duro ademas del pedido: quien llama no decide cuanto trabajo
    #  hace la base.
    limite = max(1, min(limite, 200))

    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    del config          # se pide solo para rechazar un tenant inexistente

    try:
        estado = persistencia.estado_de_conversacion_abierta(tenant, canal, id_sesion)
    except Exception as e:                                        # noqa: BLE001
        registrar("chat", "no se pudo resolver la conversacion de la sesion",
                  tenant=tenant, sesion=ref_sesion(id_sesion), error=e)
        return jsonify({"error": "No se pudo leer el historial."}), 500

    #  Sin conversacion abierta no es un error: es alguien que todavia no
    #  escribio nada. Un 404 obligaria a cada pantalla a tratar el estado
    #  normal como una excepcion.
    if not estado or not estado.get("conversation_id"):
        return jsonify({"conversacion_id": None, "mensajes": []})

    try:
        hilo = persistencia.mensajes_de(tenant, estado["conversation_id"])
    except Exception as e:                                        # noqa: BLE001
        registrar("chat", "no se pudo leer el hilo de la sesion",
                  tenant=tenant, sesion=ref_sesion(id_sesion), error=e)
        return jsonify({"error": "No se pudo leer el historial."}), 500

    #  Solo lo que una burbuja necesita pintar. El resto de lo que trae
    #  'mensajes_de' --marcas de caso, metadatos de la bandeja-- es de otra
    #  pantalla y no se filtra a esta por comodidad.
    mensajes = [{"id": str(m["id"]), "rol": m["rol"],
                 "contenido": m["contenido"],
                 "creado_en": m["creado_en"].isoformat() if m.get("creado_en") else None}
                for m in (hilo.get("mensajes") or [])][-limite:]
    return jsonify({"conversacion_id": estado["conversation_id"],
                    "mensajes": mensajes})


@app.get("/agentes")
def agentes():
    """
    Solo lectura -- para que una pantalla externa (o quien sea) pueda listar
    que agentes existen y que herramientas tiene cada uno, sin necesitar
    abrir el YAML. No expone nada de sesion ni de datos de clientes.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    salida = [_agente_json(nombre, rol, config) for nombre, rol in config.roles.items()]
    supervisor = _agente_supervisor_json(config)
    if supervisor:
        salida.append(supervisor)
    return jsonify({"tenant": tenant, "agentes": salida})


@app.get("/agentes/acciones")
def agentes_acciones():
    """
    QUE PUEDE HACER HOY CADA AGENTE -- cruzado con el estado real.

    No es la lista blanca del rol: es la lista blanca CRUZADA con el techo de
    autonomia vigente y el interruptor, que es lo unico que se puede afirmar
    sin mentir. Una herramienta permitida en la configuracion puede ser hoy
    imposible porque la empresa esta detenida o porque su techo no alcanza, y
    decir «permitida» en ese caso seria prometer lo que el backend no da.

    Solo lectura. No autoriza nada: la garantia sigue en `frontera.exigir()`.
    El estado se lee UNA vez para todos los agentes -- son dos consultas a la
    base, no dos por rol.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    estado = acciones_de_agente.estado_de_autonomia(tenant)
    salida = {}
    for nombre, rol in config.roles.items():
        salida[nombre] = [acciones_de_agente.disponibilidad(a, estado)
                          for a in acciones_de_agente.acciones_de(config, rol)]
    return jsonify({"tenant": tenant, "autonomia": estado, "acciones": salida})


@app.get("/agentes/catalogo")
def agentes_catalogo():
    """
    Que herramientas existen y que campos ya se declararon para cada una en
    algun rol -- lo que necesita el formulario de crear/editar un agente sin
    inventar nombres de campo a ciegas.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    return jsonify({
        "herramientas": editor.catalogo_herramientas(config),
        #  Por que motivos puede pasar a una persona un agente (04/11/2026),
        #  con el rotulo con que se leen en la Bandeja.
        "motivos_escalada": [
            {"clave": m, "rotulo": config.conversaciones.rotulos.get(m) or m.replace("_", " ")}
            for m in config.escalamiento.activar_si],
        "roles_existentes": sorted(config.roles),
        # Cuales de esos roles atienden a un CLIENTE FINAL. Lo usa /manual
        # para avisar antes de darle un documento a uno de ellos: el riesgo
        # real del corpus no es que el filtro por rol falle -- esta en SQL y
        # es fail-closed -- sino que alguien tilde el rol equivocado al
        # subir. Los nombres se parecen ('soporte' es el tecnico en campo,
        # 'soporte_tecnico_cliente' atiende por WhatsApp) y el sistema hace
        # exactamente lo que le dijeron, sin error.
        "roles_de_cliente": sorted(
            n for n, r in config.roles.items() if r.orientado_a == "cliente_final"),
    })


# -----------------------------------------------------------------------------
#  QUE AGENTES PUEDE USAR CADA COLABORADOR
# -----------------------------------------------------------------------------
#  Solo agentes INTERNOS: el de cliente final no se le asigna a un empleado.
#  Ese atiende a un desconocido y verifica identidad; los internos dan por
#  hecho que quien escribe ya esta autorizado y pueden consultar a CUALQUIER
#  cliente. Mezclarlos seria abrirle a una persona datos de terceros por la
#  puerta de al lado -- por eso se filtra aca y se vuelve a validar al guardar.

def _candidatos_externos(config, tenant: str) -> list[dict]:
    """
    La gente del sistema externo a la que se le puede asignar trabajo, sacada
    ejecutando la herramienta que el tenant declaro para eso.

    Se ejecuta la herramienta del catalogo en vez de llamar a una API desde
    aca por lo de siempre: el nucleo no conoce ningun proveedor. El tenant
    dice cual es la herramienta y con que campos viene cada persona.

    Devuelve lista vacia ante cualquier fallo -- la pantalla tiene que poder
    dibujarse igual, ofreciendo lo que ya estaba guardado, aunque el sistema
    externo no conteste.
    """
    cfg = config.identidad_externa
    herramienta = next((h for h in config.herramientas
                        if h.nombre == cfg.herramienta_listado), None)
    if herramienta is None:
        registrar("agentes", "la herramienta de listado no esta en el catalogo",
                  herramienta=cfg.herramienta_listado)
        return []
    try:
        crudo = motor._ejecutar_tool(herramienta, None, {}, tenant,
                                     config.variables_tenant)
    except Exception as e:
        registrar("agentes", "no se pudieron listar los candidatos externos", error=e)
        return []

    filas = crudo.get("results") if isinstance(crudo, dict) else crudo
    if not isinstance(filas, list):
        return []
    salida = []
    for f in filas:
        if not isinstance(f, dict):
            continue
        ident = f.get(cfg.campo_identificador)
        nombre = f.get(cfg.campo_nombre)
        if ident:
            salida.append({"identificador": str(ident),
                           "nombre_visible": str(nombre or ident)})
    return sorted(salida, key=lambda x: x["nombre_visible"])


def _agentes_internos(config) -> list[str]:
    return sorted(n for n, r in config.roles.items()
                  if r.orientado_a == "colaborador")


@app.get("/agentes/asignaciones")
def agentes_asignaciones():
    """
    {profile_id: [agente, ...]} de todo el tenant, mas la lista de agentes
    asignables. La pantalla cruza esto contra los usuarios del CRM, que los
    trae de la API de Django -- el motor no lee las tablas del CRM.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    try:
        asignaciones = persistencia.asignaciones_de_agentes(tenant)
    except Exception as e:
        registrar("agentes", "fallo al listar asignaciones", error=e)
        return jsonify({"error": "No se pudieron leer las asignaciones."}), 500

    # Las identidades ya guardadas y los candidatos posibles viajan con las
    # asignaciones: es una sola pantalla, y pedirlos por separado la obligaria
    # a encadenar tres llamadas para dibujar una fila.
    identidades, candidatos = {}, []
    if config.identidad_externa:
        try:
            identidades = persistencia.identidades_externas(
                tenant, config.identidad_externa.sistema)
        except Exception as e:
            registrar("agentes", "fallo al leer identidades externas", error=e)
        candidatos = _candidatos_externos(config, tenant)

    try:
        areas_por_persona = persistencia.areas_de_colaboradores(tenant)
    except Exception as e:
        registrar("agentes", "fallo al leer areas", error=e)
        areas_por_persona = {}

    return jsonify({"asignaciones": asignaciones,
                    "agentes": _agentes_internos(config),
                    # Las areas declaradas por la empresa, con que agentes
                    # precarga cada una: la pantalla no las conoce de antemano.
                    "areas": [{"nombre": a.nombre, "etiqueta": a.etiqueta,
                               "icono": a.icono, "color": a.color,
                               "agentes": list(a.agentes)} for a in config.areas],
                    "areas_por_persona": areas_por_persona,
                    "sistema_externo": (config.identidad_externa.etiqueta
                                        if config.identidad_externa else None),
                    "identidades": identidades,
                    "candidatos_externos": candidatos})


@app.get("/eventos")
def eventos_incrementales():
    """
    Los eventos posteriores a un cursor. El flujo que alimenta la oficina.

    GET /eventos?tenant=<slug>[&desde=<cursor>][&limite=<n>]

        {"eventos": [...], "siguiente": "<cursor>", "salto": false,
         "retraso_s": 0.4, "activas": [...]}

    'activas' son los turnos que estan corriendo AHORA -- lo que 'tool_calls'
    no puede decir, porque se escribe cuando la llamada termina. Viaja en la
    MISMA respuesta y no en una ruta aparte: la pantalla sondea cada 12 s y
    partirlo en dos peticiones duplicaria el trafico para juntar dos mitades
    que siempre se leen juntas.

    SIN 'desde' devuelve la frontera actual y CERO eventos. Es como arranca un
    cliente nuevo: no se traga el historico, que para eso esta la foto de
    /centro-mando.

    EL ORDEN IMPORTA AL ARRANCAR, y es al reves de lo que parece:

        1) pedir el cursor aqui (sin 'desde')
        2) pedir la foto a /centro-mando

    Asi, lo que ocurra entre las dos lecturas llega por los DOS caminos: sale
    en la foto y ademas lo entrega el cursor. Es un duplicado, y deduplicar por
    'id' es trivial. Al reves habria un HUECO, y un hueco no se recupera.
    Duplicar es seguro; perder no.

    EL TENANT NO ES UNA AUTORIZACION. Llega por query como en el resto de
    rutas del motor, y el motor no sabe quien inicio sesion: lo que lo protege
    es 'MOTOR_SERVICE_TOKEN' y que el PROXY del CRM resuelva la empresa desde
    la sesion ('tenantDeLaSesion'), nunca desde el navegador. El aislamiento
    real lo pone 'sesion(tenant)' en persistencia: fija la empresa en la
    conexion y una consulta sin ella devuelve cero filas, no todas.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    try:
        limite = int(request.args.get("limite", 100))
    except ValueError:
        return jsonify({"error": "'limite' debe ser un numero."}), 400

    #  El cursor viaja como "<tx>.<uuid>", opaco para quien lo recibe. Si viene
    #  roto se trata como ausente --se devuelve la frontera actual-- en vez de
    #  reventar: un cursor corrupto no puede dejar la pantalla sin datos.
    cursor = None
    crudo = (request.args.get("desde") or "").strip()
    if crudo:
        tx, _, ident = crudo.partition(".")
        if tx.isdigit() and len(ident) == 36:
            cursor = (tx, ident)

    try:
        datos = persistencia.eventos_desde(tenant, cursor, limite)
    except Exception as e:
        registrar("eventos", "fallo al leer el flujo incremental", error=e)
        return jsonify({"error": "No se pudo leer el flujo de eventos."}), 500

    #  Las ejecuciones en curso NO pueden tumbar el flujo. Son la mitad nueva y
    #  la menos critica: sin ellas la oficina sigue mostrando lo que paso, que
    #  es como funcionaba antes de que existieran. 'ejecuciones_activas' ya
    #  devuelve [] ante un fallo y lo registra.
    activas = persistencia.ejecuciones_activas(tenant)

    return jsonify({
        "eventos": datos["eventos"],
        "siguiente": f"{datos['siguiente'][0]}.{datos['siguiente'][1]}",
        "salto": datos["salto"],
        #  Cuanto hace que empezo la transaccion mas vieja en vuelo, que es lo
        #  que RETIENE el cursor. Viaja a proposito: la pantalla tiene que
        #  poder decir "el flujo esta retrasado N segundos" en vez de afirmar
        #  una frescura que no tiene. No hay techo garantizado --
        #  'idle_in_transaction_session_timeout' solo corta sesiones OCIOSAS,
        #  no una transaccion que sigue ejecutando o esperando un lock.
        "retraso_s": datos["retraso_s"],
        #  Quien trabaja ahora. Cada una trae 'creible': False significa que
        #  lleva abierta mas de lo que un turno puede durar, o sea que no
        #  sabemos si sigue o si el proceso murio. Las dos cosas se ven igual
        #  desde aqui, y afirmar la primera seria inventar -- por eso viaja el
        #  dato y no una conclusion.
        "activas": activas,
    })


@app.get("/agentes/areas")
def agentes_areas():
    """
    Las areas de la empresa y de quien es cada persona. Nada mas.

    Existe aparte de /agentes/asignaciones porque las pantallas de tickets
    solo necesitan esto, y aquella ademas lee identidades, agentes y sale a
    buscar candidatos al sistema externo -- una llamada HTTP afuera que esas
    pantallas nunca usan y que igual esperaban. Se hacia notar: abrir un
    ticket tardaba segundos con la pantalla quieta, como si el clic no
    hubiera pasado (28/08/2026).

    Solo lecturas locales, sin salir a ningun sistema externo.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    try:
        areas_por_persona = persistencia.areas_de_colaboradores(tenant)
    except Exception as e:
        registrar("agentes", "fallo al leer areas", error=e)
        areas_por_persona = {}

    return jsonify({"areas": [{"nombre": a.nombre, "etiqueta": a.etiqueta,
                               "icono": a.icono, "color": a.color,
                               "agentes": list(a.agentes)} for a in config.areas],
                    "areas_por_persona": areas_por_persona})


#  CREAR, RENOMBRAR Y BORRAR UN AREA  --  08/10/2026
#  --------------------------------------------------
#  Hasta hoy las areas solo se podian tocar con un script contra la base. Un
#  ISP que arma una cuadrilla nueva tenia que pedirselo a quien opera el
#  servidor, y eso es lo que la regla de este proyecto no quiere: lo que varia
#  por empresa se configura desde la interfaz, no con una sesion de codigo por
#  cliente.
#
#  Las tres escrituras pasan por 'editor._editar', que lee la config vigente,
#  aplica SOLO esta mutacion, valida el documento entero y sube la version --
#  en una transaccion con la fila bloqueada. Si la validacion falla no se
#  escribe nada.

ICONOS_DE_AREA = ("llave", "factura", "edificio", "red", "persona", "caja")


def _nombre_interno(etiqueta: str) -> str:
    """
    El identificador estable que sale de una etiqueta escrita a mano.

    Se genera UNA vez y no se vuelve a tocar: es lo que queda guardado en cada
    persona ('asistente.area_colaborador'), asi que cambiarlo dejaria
    huerfanas a las que ya lo tenian. Lo que se corrige despues es la
    etiqueta, que es la que se ve.
    """
    base = unicodedata.normalize("NFKD", etiqueta or "")
    base = "".join(c for c in base if not unicodedata.combining(c)).lower()
    base = re.sub(r"[^a-z0-9]+", "_", base).strip("_")
    return base[:40]


@app.post("/agentes/areas")
def agentes_crear_area():
    """Agrega un area de trabajo. El nombre interno se deriva de la etiqueta."""
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400

    etiqueta = str(cuerpo.get("etiqueta") or "").strip()
    if not etiqueta:
        return jsonify({"error": "Hace falta un nombre para el area."}), 400
    nombre = _nombre_interno(etiqueta)
    if not nombre:
        return jsonify({"error": (
            "Ese nombre no deja ningun caracter utilizable. Usa al menos una "
            "letra o un numero.")}), 400

    icono = str(cuerpo.get("icono") or "edificio")
    if icono not in ICONOS_DE_AREA:
        return jsonify({"error": (
            "Icono desconocido: " + icono + ". Disponibles: "
            + ", ".join(ICONOS_DE_AREA) + ".")}), 400
    color = str(cuerpo.get("color") or "#64748b")

    from nucleo.config import editor

    def mutar(doc):
        areas = list(doc.get("areas") or [])
        if any(a.get("nombre") == nombre for a in areas):
            #  El choque se informa con el nombre INTERNO: dos etiquetas
            #  distintas ("Cuadrilla Norte" y "cuadrilla norte") producen el
            #  mismo identificador, y sin decirlo el rechazo no se entiende.
            raise ValueError(
                "Ya existe un area con el identificador '" + nombre + "'.")
        #  Sin agentes: el schema lo permite a proposito -- un area sirve para
        #  organizar a la gente aunque todavia no le de capacidades.
        areas.append({"nombre": nombre, "etiqueta": etiqueta,
                      "agentes": [], "color": color, "icono": icono})
        doc["areas"] = areas

    try:
        editor._editar(tenant, mutar)
    except ValueError as e:
        #  `mensaje_publico` Y NO `str(e)`: este except atrapa una clase AMPLIA.
        #  `ErrorEdicion` es nuestra y su texto explica la regla al usuario;
        #  un `ValueError` de una biblioteca trae lo que la biblioteca quiso
        #  decir. La diferencia la decide la clase de la instancia, no el
        #  except (12/11/2026).
        return jsonify({"error": mensaje_publico(
            e, "No se pudo guardar el area.")}), 409
    except Exception as e:                                   # noqa: BLE001
        registrar("agentes", "fallo al crear un area", tenant=tenant, error=e)
        return jsonify({"error": "No se pudo crear el area: "
                                 + type(e).__name__}), 400

    #  Se devuelve el nombre interno porque NO es el que se escribio. Quien
    #  llama lo necesita para la fila nueva, y verlo una vez explica por que
    #  renombrar despues no lo cambia.
    return jsonify({"nombre": nombre, "etiqueta": etiqueta,
                    "color": color, "icono": icono}), 201


@app.put("/agentes/areas/<nombre>")
def agentes_editar_area(nombre):
    """Cambia la etiqueta, el color o el icono. NUNCA el nombre interno."""
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400

    if "icono" in cuerpo and cuerpo["icono"] not in ICONOS_DE_AREA:
        return jsonify({"error": ("Icono desconocido. Disponibles: "
                                  + ", ".join(ICONOS_DE_AREA) + ".")}), 400
    # QUE VE ESTA AREA DE LA FICHA DEL CLIENTE (12/11/2026): null = el defecto
    # seguro del motor; lista = esos campos. Aca solo se exige la FORMA; que
    # cada campo exista lo valida AreaDeTrabajo.ficha_cliente al pasar por
    # _editar, que es el mismo esquema con que carga el motor.
    ficha = cuerpo.get("ficha_cliente")
    if "ficha_cliente" in cuerpo and ficha is not None and (
            not isinstance(ficha, list) or not all(isinstance(c, str) for c in ficha)):
        return jsonify({"error": "'ficha_cliente' tiene que ser una lista de campos, o null "
                                 "para volver al defecto seguro."}), 400

    from nucleo.config import editor

    def mutar(doc):
        areas = list(doc.get("areas") or [])
        for a in areas:
            if a.get("nombre") != nombre:
                continue
            if "etiqueta" in cuerpo:
                nueva = str(cuerpo["etiqueta"] or "").strip()
                if not nueva:
                    raise ValueError("El area necesita un nombre visible.")
                a["etiqueta"] = nueva
            if "color" in cuerpo:
                a["color"] = str(cuerpo["color"] or "")
            if "icono" in cuerpo:
                a["icono"] = str(cuerpo["icono"])
            if "ficha_cliente" in cuerpo:
                if ficha is None:
                    a.pop("ficha_cliente", None)
                else:
                    a["ficha_cliente"] = [c.strip() for c in ficha if c.strip()]
            doc["areas"] = areas
            return
        raise ValueError("No existe el area '" + nombre + "'.")

    try:
        editor._editar(tenant, mutar)
    except editor.ErrorEdicion as e:
        # ANTES que ValueError, de la que hereda (12/11/2026): un campo de
        # ficha mal escrito o un color invalido es un 400 con su motivo, no
        # un "no existe el area".
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except ValueError as e:
        #  Clase amplia: ver el comentario en la ruta de crear un area.
        return jsonify({"error": mensaje_publico(
            e, "No se pudo guardar el area.")}), 404
    except Exception as e:                                   # noqa: BLE001
        registrar("agentes", "fallo al editar un area", tenant=tenant, error=e)
        return jsonify({"error": "No se pudo guardar: " + type(e).__name__}), 400
    return jsonify({"ok": True})


@app.delete("/agentes/areas/<nombre>")
def agentes_borrar_area(nombre):
    """
    Borra un area, y SOLO si no tiene gente.

    Con personas adentro quedarian apuntando a un area que no existe: sus
    tickets no caerian en ninguna columna y desapareceran de los tableros sin
    que nadie lo note. Es la misma falla que tuvo 'administracion' el
    07/10/2026 estando declarada y vacia -- ahi los tickets ni llegaban a
    crearse.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'"}), 400

    try:
        ocupantes = [p for p, a in persistencia.areas_de_colaboradores(tenant).items()
                     if a == nombre]
    except Exception as e:                                   # noqa: BLE001
        registrar("agentes", "fallo al contar ocupantes", tenant=tenant, error=e)
        return jsonify({"error": "No se pudo comprobar quien tiene esta area."}), 500
    if ocupantes:
        return jsonify({"error": (
            "Esta area todavia tiene " + str(len(ocupantes)) + " persona(s). "
            "Movelas a otra area antes de borrarla, o sus tickets dejan de "
            "aparecer en los tableros.")}), 409

    from nucleo.config import editor

    def mutar(doc):
        areas = list(doc.get("areas") or [])
        quedan = [a for a in areas if a.get("nombre") != nombre]
        if len(quedan) == len(areas):
            raise ValueError("No existe el area '" + nombre + "'.")
        doc["areas"] = quedan

    try:
        editor._editar(tenant, mutar)
    except ValueError as e:
        #  Clase amplia: ver el comentario en la ruta de crear un area.
        return jsonify({"error": mensaje_publico(
            e, "No se pudo borrar el area.")}), 404
    except Exception as e:                                   # noqa: BLE001
        registrar("agentes", "fallo al borrar un area", tenant=tenant, error=e)
        return jsonify({"error": "No se pudo borrar: " + type(e).__name__}), 400
    return jsonify({"ok": True})


@app.put("/agentes/asignaciones/<profile_id>")
def agentes_asignar(profile_id):
    """
    Deja a este colaborador con EXACTAMENTE los agentes de 'roles'. Una lista
    vacia es valida y significa quitarle el acceso: sin agentes, /chat le
    responde 403 en vez de caer a uno por defecto.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400

    roles = cuerpo.get("roles")
    if not isinstance(roles, list):
        return jsonify({"error": "'roles' tiene que ser una lista."}), 400

    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    permitidos = set(_agentes_internos(config))
    invalidos = [r for r in roles if r not in permitidos]
    if invalidos:
        # Se nombra el motivo probable en vez de solo "invalido": si alguien
        # intenta asignar el agente de cliente final, el error tiene que
        # explicar por que no se puede, no parecer un typo.
        return jsonify({"error": (
            f"No se puede asignar: {', '.join(sorted(invalidos))}. "
            f"Solo agentes internos ({', '.join(sorted(permitidos))}) -- el "
            f"agente que atiende al cliente final no se le asigna a un "
            f"colaborador.")}), 400

    try:
        guardados = persistencia.asignar_agentes(tenant, profile_id, roles)
    except Exception as e:
        registrar("agentes", "fallo al asignar", profile_id=profile_id, error=e)
        return jsonify({"error": "No se pudieron guardar las asignaciones."}), 500

    # Quien es esta persona en el sistema operativo del tenant. Va en el MISMO
    # PUT que los agentes, y no en un endpoint aparte, porque es la misma
    # decision: cuando alguien da de alta a un colaborador define que puede
    # hacer aca y a nombre de quien se le asigna el trabajo alla. Separarlo en
    # dos llamadas es como se llega a personas creadas a medias.
    #
    # Opcional: si el tenant no declaro un sistema externo, no se toca nada.
    # El area se guarda aparte de los agentes a proposito: es lo que alguien
    # DECIDIO, y los agentes son consecuencia de esa decision mas los ajustes
    # que se le hagan despues. Deducir una de la otra hace que alguien cambie
    # de area sola por haber recibido una capacidad extra.
    if "area" in cuerpo:
        try:
            persistencia.guardar_area_colaborador(
                tenant, profile_id, str(cuerpo.get("area") or ""))
        except Exception as e:
            registrar("agentes", "fallo al guardar el area", profile_id=profile_id, error=e)

    sistema = (config.identidad_externa.sistema
               if config.identidad_externa else None)
    if sistema and "identidad_externa" in cuerpo:
        ident = cuerpo.get("identidad_externa") or {}
        try:
            persistencia.guardar_identidad_externa(
                tenant, profile_id, sistema,
                str(ident.get("identificador") or ""),
                str(ident.get("nombre_visible") or ""))
        except Exception as e:
            # No invalida la asignacion de agentes, que ya se guardo: se avisa
            # y se sigue. Devolver error aca dejaria a quien lo llamo sin saber
            # que la mitad SI quedo hecha.
            registrar("agentes", "fallo al guardar la identidad externa",
                      profile_id=profile_id, error=e)
            return jsonify({"profile_id": profile_id, "roles": guardados,
                            "aviso": "Se guardaron los agentes, pero no la "
                                     "identidad en el sistema externo."})

    return jsonify({"profile_id": profile_id, "roles": guardados})


def _flujo_de(config) -> dict:
    """
    El flujo de derivacion de una config ya cargada. Funcion aparte, y no el
    cuerpo del GET, porque el PUT tambien necesita devolverlo despues de
    guardar -- y ahi el tenant viene en el cuerpo, no en la query, asi que
    llamar al handler del GET fallaba con "falta el parametro 'tenant'".
    """
    deriva = next((h for h in config.herramientas if h.deriva_rol), None)
    destinos = list(deriva.areas_destino) if deriva else []

    # Tres conceptos distintos que es facil confundir en uno solo:
    #
    #   puede_derivar  tiene la herramienta en su catalogo. La tienen TODOS
    #                  los agentes de cara al cliente, tambien los
    #                  especialistas -- para pasarse una conversacion entre
    #                  ellos cuando la primera derivacion no fue la correcta.
    #   es_destino     esta en 'areas_destino': puede RECIBIR conversaciones.
    #   es_entrada     de cara al cliente y NO es destino de nadie: es a donde
    #                  cae un mensaje nuevo. Es el unico que la pantalla no
    #                  ofrece como destino (seria un ciclo hacia la puerta).
    #
    # Confundir 'puede_derivar' con 'es_entrada' deja la pantalla sin ningun
    # candidato que ofrecer, porque los tres derivan.
    agentes = []
    for nombre, rol in config.roles.items():
        if rol.orientado_a != "cliente_final":
            continue          # el flujo de derivacion es del lado del cliente
        aprobaciones = datos["aprobaciones"].get(nombre, 0)
        estado = _estado(carga, act, aprobaciones)
        agentes.append({
            "nombre": nombre,
            "haciendo": _haciendo(estado, carga, act),
            "area": rol.area,
            "cargo": rol.cargo,
            "atiende": rol.atiende,
            "puede_derivar": deriva is not None and deriva.nombre in rol.puede_consultar,
            "es_destino": nombre in destinos,
            "es_entrada": nombre not in destinos,
            "n_herramientas": len(rol.puede_consultar),
        })

    return {
        "herramienta_derivacion": deriva.nombre if deriva else None,
        "entradas": [a["nombre"] for a in agentes if a["es_entrada"]],
        "agentes": agentes,
    }


@app.get("/agentes/flujo")
def agentes_flujo():
    """
    El flujo de derivacion tal como esta hoy: quien es la puerta de entrada,
    que agentes son destino y que atiende cada uno. Es lo que dibuja (y ahora
    edita) la pantalla /agentes/flujo.

    Devuelve TODOS los agentes de cara al cliente, no solo los conectados: la
    pantalla necesita poder ofrecer los sueltos para engancharlos.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    return jsonify(_flujo_de(config))


@app.put("/agentes/flujo")
def agentes_flujo_guardar():
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    destinos = cuerpo.get("destinos")
    if not isinstance(destinos, list):
        return jsonify({"error": "'destinos' tiene que ser una lista de nombres de agente."}), 400

    try:
        config = editor.guardar_flujo_derivacion(
            tenant, destinos, cuerpo.get("atiende") or {})
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)

    olvidar_config(tenant)
    return jsonify(_flujo_de(config))


def _extras_de_agente(cuerpo: dict) -> dict:
    """Lo que el formulario de agentes manda ademas desde el 02/11/2026: que
    temas atiende, si se conecta al router, si verifica identidad y que nunca
    revela. Solo las claves que vinieron: una ausente no borra lo que habia
    (ver editor._aplicar_extras)."""
    extras = {}
    if "atiende" in cuerpo:
        extras["atiende"] = str(cuerpo.get("atiende") or "")[:400]
    #  Para personas (13/11/2026): ver Rol.nombre_visible. Mismo tope que el
    #  esquema, para que un texto largo se recorte y no tumbe el guardado.
    if "nombre_visible" in cuerpo:
        extras["nombre_visible"] = str(cuerpo.get("nombre_visible") or "")[:60]
    if "resumen" in cuerpo:
        extras["resumen"] = str(cuerpo.get("resumen") or "")[:280]
    for clave in ("conectar_al_router", "exige_verificacion"):
        if isinstance(cuerpo.get(clave), bool):
            extras[clave] = cuerpo[clave]
    if isinstance(cuerpo.get("nunca_revelar"), list):
        extras["nunca_revelar"] = [str(t)[:300] for t in cuerpo["nunca_revelar"]][:30]
    if isinstance(cuerpo.get("motivos_escalada"), list):
        extras["motivos_escalada"] = [str(t)[:80] for t in cuerpo["motivos_escalada"]][:50]
    return extras


@app.put("/agentes/herramientas/<nombre>/critica")
def agentes_herramienta_critica(nombre):
    """
    Si una accion es critica en esta empresa (04/11/2026, PRD §2). Solo un
    ADMIN, y el motor lo vuelve a exigir (como al promover). Cuerpo: {tenant,
    critica: bool, autor, autor_usuario_id, autor_rol}. El esquema rechaza
    declarar no critica una accion sin las garantias en codigo.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    critica = cuerpo.get("critica")
    if not tenant or not isinstance(critica, bool):
        return jsonify({"error": "Faltan 'tenant' o 'critica' (si o no)."}), 400
    try:
        autor, usuario, _ = _autor_y_clave(cuerpo)
    except persistencia.AutorInvalido:
        return jsonify({"error": "FALTA_QUIEN_LO_DECIDE"}), 400
    if (cuerpo.get("autor_rol") or "").upper() != "ADMIN":
        return jsonify({"error": "SOLO_ADMIN"}), 403
    try:
        config_nueva = editor.guardar_criticidad(tenant, nombre, critica)
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)
    olvidar_config(tenant)
    registrar("agentes", "criticidad de una accion cambiada", tenant=tenant, herramienta=nombre,
              critica=critica, autor_usuario_id=usuario)
    salida = {"herramienta": nombre, "critica": critica}
    if critica:
        #  VOLVERLA CRITICA APAGA EN LA BASE lo que se dio sin evidencia
        #  (auditoria M1, 04/11/2026): queda escrito para todos los procesos,
        #  no solo para el que lea la config nueva. Si la base no contesta, la
        #  config ya dice critica y cada consulta con la herramienta la ve
        #  YA_ES_CRITICA: falla cerrado igual, y la respuesta lo dice.
        from nucleo.persistencia import autonomia_ganada as registro
        from nucleo.seguridad import autonomia_ganada

        try:
            ids = autonomia_ganada.sin_evidencia_activas(config_nueva, tenant, nombre,
                                                         leer=registro.vigente)
            salida["autonomia_apagada"] = bool(ids) and _degradar_autonomia(
                tenant, nombre, "la empresa la declaro critica: la autonomia dada sin "
                "evidencia se apaga", {"promociones": ids, "autor_usuario_id": usuario})
        except (Exception, SystemExit) as e:                    # noqa: BLE001
            registrar("autonomia_ganada", "no se pudo apagar la autonomia sin evidencia",
                      tenant=tenant, herramienta=nombre, error=e)
            salida["autonomia_apagada"] = None
    return jsonify(salida), 200


def _admin_que_edita_agentes(cuerpo: dict):
    """
    (usuario, None) si quien crea o edita el agente es un ADMIN con autor de
    sesion, o (None, (respuesta, codigo)). Auditoria B1 (04/11/2026): un
    agente decide que datos ve y si verifica identidad; el CRM ya lo restringe
    a ADMIN y el motor lo vuelve a exigir, como al promover o al cambiar la
    criticidad. El proxy arma autor y rol con la SESION, nunca el navegador.
    """
    try:
        _, usuario, _ = _autor_y_clave(cuerpo)
    except persistencia.AutorInvalido:
        return None, (jsonify({"error": "FALTA_QUIEN_LO_DECIDE"}), 400)
    if (cuerpo.get("autor_rol") or "").upper() != "ADMIN":
        return None, (jsonify({"error": "SOLO_ADMIN"}), 403)
    return usuario, None


@app.post("/agentes")
def agentes_crear():
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    nombre = cuerpo.get("nombre")
    if not tenant or not nombre:
        return jsonify({"error": "Faltan campos: tenant, nombre"}), 400
    usuario, rechazo = _admin_que_edita_agentes(cuerpo)
    if rechazo:
        return rechazo

    try:
        config = editor.crear_rol(
            tenant, nombre,
            area=cuerpo.get("area"), cargo=cuerpo.get("cargo"),
            descripcion=cuerpo.get("descripcion", ""),
            orientado_a=cuerpo.get("orientado_a", "colaborador"),
            herramientas=cuerpo.get("herramientas", []),
            extras=_extras_de_agente(cuerpo),
        )
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)

    olvidar_config(tenant)
    #  B2: quien lo creo, y si verifica identidad, quedan en el log.
    registrar("agentes", "agente creado", tenant=tenant, agente=nombre,
              exige_verificacion=config.roles[nombre].exige_verificacion, autor_usuario_id=usuario)
    return jsonify({"agente": _agente_json(nombre, config.roles[nombre], config)}), 201


@app.put("/agentes/<nombre>")
def agentes_editar(nombre):
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    usuario, rechazo = _admin_que_edita_agentes(cuerpo)
    if rechazo:
        return rechazo

    try:
        config = editor.editar_rol(
            tenant, nombre,
            area=cuerpo.get("area"), cargo=cuerpo.get("cargo"),
            descripcion=cuerpo.get("descripcion", ""),
            orientado_a=cuerpo.get("orientado_a", "colaborador"),
            herramientas=cuerpo.get("herramientas", []),
            extras=_extras_de_agente(cuerpo),
        )
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)

    olvidar_config(tenant)
    registrar("agentes", "agente editado", tenant=tenant, agente=nombre,
              exige_verificacion=config.roles[nombre].exige_verificacion, autor_usuario_id=usuario)
    return jsonify({"agente": _agente_json(nombre, config.roles[nombre], config)})


@app.delete("/agentes/<nombre>")
def agentes_borrar(nombre):
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400

    try:
        editor.borrar_rol(tenant, nombre)
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)

    olvidar_config(tenant)
    return "", 204


# =============================================================================
#  UN AGENTE EN DETALLE  --  13/11/2026
# =============================================================================
#  Lo que la pagina de cada agente (/agentes/<nombre> en el CRM) necesita y
#  /agentes no da: pausarlo, ver y restaurar sus versiones, y lo que hizo
#  (desempeno y bitacora). Las escrituras pasan por el editor, como crear o
#  editar; el permiso (solo ADMIN) lo exige el proxy del CRM, igual que en
#  POST/PUT/DELETE /agentes.

def _tenant_y_config():
    tenant = request.args.get("tenant") or (request.get_json(silent=True) or {}).get("tenant")
    if not tenant:
        return None, None, (jsonify({"error": "Falta el parametro 'tenant'."}), 400)
    try:
        return tenant, _config_de(tenant), None
    except FileNotFoundError:
        return None, None, (jsonify({"error": f"El tenant '{tenant}' no existe."}), 404)


def _dias(defecto: int = 30) -> int:
    try:
        return max(1, min(int(request.args.get("dias", defecto)), 365))
    except (TypeError, ValueError):
        return defecto


@app.put("/agentes/<nombre>/pausa")
def agentes_pausa(nombre):
    """Cuerpo: {tenant, pausado: bool}. Ver Rol.pausado y editor.pausar_rol."""
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant or not isinstance(cuerpo.get("pausado"), bool):
        return jsonify({"error": "Faltan 'tenant' o 'pausado' (true/false)."}), 400
    try:
        config = editor.pausar_rol(tenant, nombre, cuerpo["pausado"])
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)
    olvidar_config(tenant)
    if cuerpo["pausado"]:
        registrar("agentes", "agente pausado", tenant=tenant, agente=nombre)
    else:
        registrar("agentes", "agente reanudado", tenant=tenant, agente=nombre)
    return jsonify({"agente": _agente_json(nombre, config.roles[nombre], config)})


@app.get("/agentes/<nombre>/historial")
def agentes_historial(nombre):
    """Los cambios de ESTE agente, version a version. Ver config/cambios_de_rol.py."""
    from nucleo.config import cambios_de_rol
    from nucleo.persistencia import agentes as datos_agentes

    tenant, _config, error = _tenant_y_config()
    if error:
        return error
    try:
        versiones = datos_agentes.versiones_del_rol(tenant, nombre)
    except Exception as e:
        return fallo(503, "historial_de_agente", "No se pudo leer el historial.",
                     componente="agentes", e=e)
    cambios = cambios_de_rol.historial(versiones)
    vigente = versiones[0]["version"] if versiones else None
    for c in cambios:
        c["actual"] = c["version"] == vigente
    return jsonify({"cambios": cambios, "versiones_leidas": len(versiones)})


@app.post("/agentes/<nombre>/restaurar")
def agentes_restaurar(nombre):
    """Cuerpo: {tenant, version}. Guarda una version NUEVA con el rol de antes."""
    from nucleo.persistencia import agentes as datos_agentes

    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant, version = cuerpo.get("tenant"), cuerpo.get("version")
    if not tenant or not isinstance(version, int) or isinstance(version, bool):
        return jsonify({"error": "Faltan 'tenant' o 'version' (numero)."}), 400
    try:
        anterior = datos_agentes.rol_en_version(tenant, nombre, version)
    except Exception as e:
        return fallo(503, "historial_de_agente", "No se pudo leer esa version.",
                     componente="agentes", e=e)
    if anterior is None:
        return jsonify({"error": "En esa version este agente no existia."}), 404
    try:
        config = editor.restaurar_rol(tenant, nombre, anterior)
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo restaurar esa version.")}), 400
    except Exception as e:
        return _error_al_guardar(e)
    olvidar_config(tenant)
    registrar("agentes", "agente restaurado a una version anterior",
              tenant=tenant, agente=nombre, version=version)
    return jsonify({"agente": _agente_json(nombre, config.roles[nombre], config)})


@app.get("/agentes/<nombre>/bitacora")
def agentes_bitacora(nombre):
    """Lo que este agente cambio en el mundo real. Ver persistencia/agentes.py."""
    from nucleo.persistencia import agentes as datos_agentes

    tenant, _config, error = _tenant_y_config()
    if error:
        return error
    try:
        filas = datos_agentes.bitacora(tenant, nombre, _dias(30))
    except Exception as e:
        return fallo(503, "bitacora_de_agente", "No se pudo leer la bitacora.",
                     componente="agentes", e=e)
    return jsonify({"acciones": filas, "dias": _dias(30)})


@app.get("/reportes/agentes")
def reporte_agentes():
    """
    Desempeno POR AGENTE (13/11/2026): conversaciones, cuantas pasaron a una
    persona y por que, y como le fue a cada herramienta. Ademas, por agente,
    las herramientas que TIENE y no uso en el periodo -- candidatas a quitar.
    """
    from nucleo.persistencia import agentes as datos_agentes

    tenant, config, error = _tenant_y_config()
    if error:
        return error
    dias = _dias(30)
    try:
        datos = datos_agentes.desempeno(tenant, dias)
    except Exception as e:
        return fallo(503, "desempeno_de_agentes", "No se pudo calcular el desempeno.",
                     componente="agentes", e=e)
    for nombre, rol in config.roles.items():
        a = datos["agentes"].get(nombre)
        if not a:
            #  Sin conversaciones no se afirma "sin uso": no hubo con que medir.
            continue
        tiene = {h.nombre for h in motor.herramientas_del_rol(config, rol)}
        a["sin_uso"] = sorted(tiene - set(a["herramientas"]))
    return jsonify(datos)


# =============================================================================
#  CONFIGURACION  -  lo que el cliente ajusta sin tocar permisos
# =============================================================================
#  Separado de /agentes a proposito. Ahi se decide QUE PUEDE VER cada rol, que
#  es superficie de seguridad; aca se decide como habla el asistente. Mezclar
#  las dos en una pantalla haria que cambiar el tono se sintiera tan riesgoso
#  como abrirle una herramienta nueva a un area.

@app.get("/reportes/escalamiento")
def reporte_escalamiento():
    """
    Version HTTP de cli/reporte_escalamiento.py -- mismo calculo
    (persistencia.tasa_escalamiento), para que /agentes lo muestre sin pasar
    por la terminal. 'dias' default 7, tope 90 (mas alla el query barre
    demasiada tabla para una carga de pantalla interactiva).
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        dias = int(request.args.get("dias", 7))
    except ValueError:
        return jsonify({"error": "'dias' debe ser un numero."}), 400
    dias = max(1, min(dias, 90))

    try:
        r = persistencia.tasa_escalamiento(tenant, dias)
    except Exception as e:
        registrar("reportes", "fallo al calcular escalamiento", error=e)
        return jsonify({"error": "No se pudo calcular el reporte."}), 500

    return jsonify({"dias": dias, **r})


@app.get("/reportes/autonomia-ganada")
def reporte_autonomia_ganada():
    """
    Que acciones que hoy pide una persona podrian ganar autonomia en esta
    empresa, con su evidencia y lo que les falta (PRD §2, §8.17 Ola 3). Solo
    LEE: no promueve nada ni cambia ningun permiso. Conteos, nunca casos. Ver
    nucleo/seguridad/autonomia_ganada.py.
    """
    from nucleo.persistencia import autonomia_ganada as medicion
    from nucleo.seguridad import autonomia_ganada

    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        filas = autonomia_ganada.evaluar(
            _config_de(tenant), tenant, datetime.now(timezone.utc),
            medir=lambda t, h, d, hh: medicion.medir(t, h, d, hh, canales=canales.REALES),
            leer_vigente=medicion.vigente)
    except Exception as e:
        registrar("reportes", "fallo al calcular la autonomia ganada", error=e)
        return jsonify({"error": "No se pudo calcular la autonomia ganada."}), 500
    return jsonify({"acciones": filas, "piso": autonomia_ganada.PISO}), 200


@app.post("/autonomia-ganada/promover")
def autonomia_ganada_promover():
    """
    Una PERSONA le da autonomia a una accion en su empresa (PRD §2, Fase B).
    Cuerpo: {tenant, accion, autor, autor_usuario_id}. El autor lo arma el
    proxy con la sesion autenticada. La evidencia se vuelve a medir aca: si
    no alcanza AHORA, no se promueve (409 con lo que falta). Solo se escribe
    la promocion; ejecutar sola sigue pasando por la frontera entera.
    """
    from nucleo.persistencia import autonomia_ganada as medicion
    from nucleo.seguridad import autonomia_ganada

    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant, accion = cuerpo.get("tenant"), cuerpo.get("accion")
    #  El agente, si se da solo a uno (02/11/2026). Sin 'rol': todos.
    rol = str(cuerpo.get("rol") or "").strip() or None
    if not tenant or not accion:
        return jsonify({"error": "Faltan 'tenant' o 'accion'."}), 400
    try:
        autor, usuario, _ = _autor_y_clave(cuerpo)
    except persistencia.AutorInvalido:
        return jsonify({"error": "FALTA_QUIEN_PROMUEVE"}), 400
    #  Solo un ADMIN. El rol lo arma el proxy con la sesion autenticada, como
    #  'autor_rol' en el reinicio de la Bandeja; el CRM ya lo exige, y el motor
    #  lo vuelve a exigir aca: es la primera palanca de autonomia expuesta por
    #  HTTP (auditor de frontera, 31/10/2026).
    if (cuerpo.get("autor_rol") or "").upper() != "ADMIN":
        return jsonify({"error": "SOLO_ADMIN"}), 403
    try:
        fila = autonomia_ganada.promover(
            _config_de(tenant), tenant, str(accion), f"{autor} · {usuario}",
            datetime.now(timezone.utc),
            medir=lambda t, h, d, hh, rol=None: medicion.medir(t, h, d, hh, canales=canales.REALES,
                                                               rol=rol),
            escribir=medicion.promover, leer_vigente=medicion.vigente, rol=rol)
    except autonomia_ganada.NoPromovible as e:
        return jsonify({"error": e.codigo, "faltan": e.faltan}), 409
    except Exception as e:
        return fallo(503, "autonomia_no_promovida", "No se pudo promover: no quedo registrada.",
                     componente="autonomia_ganada", e=e)
    registrar("autonomia_ganada", "accion promovida", tenant=tenant, accion=str(accion),
              rol=rol or "*")
    return jsonify({"estado": fila.get("estado"), "id": str(fila.get("id"))}), 201


@app.post("/autonomia-ganada/retirar")
def autonomia_ganada_retirar():
    """Una PERSONA le quita la autonomia a una accion. Siempre se puede: bajar
    es seguro. Cuerpo: {tenant, accion, autor, autor_usuario_id, motivo}."""
    from nucleo.persistencia import autonomia_ganada as medicion

    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant, accion = cuerpo.get("tenant"), cuerpo.get("accion")
    motivo = str(cuerpo.get("motivo") or "").strip()
    if not tenant or not accion or not motivo:
        return jsonify({"error": "Faltan 'tenant', 'accion' o 'motivo'."}), 400
    #  BAJAR SIEMPRE SE PUEDE (auditoria M1): no se rechaza un agente que ya no
    #  tiene la herramienta -- su fila propia activa quedaria dormida y
    #  reviviria sola el dia que se la vuelvan a dar -- ni se consulta la config,
    #  que puede venir de una copia vieja. Solo se valida que sea un nombre.
    rol = str(cuerpo.get("rol") or "").strip() or None
    if rol and not re.fullmatch(r"[a-z0-9_]{1,64}", rol):
        return jsonify({"error": "AGENTE_INVALIDO"}), 400
    try:
        autor, usuario, _ = _autor_y_clave(cuerpo)
    except persistencia.AutorInvalido:
        return jsonify({"error": "FALTA_QUIEN_RETIRA"}), 400
    try:
        fila = medicion.retirar(tenant, str(accion), f"{autor} · {usuario}", motivo[:500],
                                rol=rol)
    except Exception as e:
        return fallo(503, "autonomia_no_retirada", "No se pudo retirar: no quedo registrado.",
                     componente="autonomia_ganada", e=e)
    registrar("autonomia_ganada", "accion retirada", tenant=tenant, accion=str(accion),
              rol=rol or "*")
    return jsonify({"estado": fila.get("estado"), "id": str(fila.get("id"))}), 201


@app.get("/reportes/capacidad")
def reporte_capacidad():
    """
    El tablero de capacidad (PRD §2, §8.17 Ola 1): cuanto trabajo le resolvio
    Dexter a la empresa en los ultimos 'dias' (default 7, tope 90), con sus
    contrapesos. Solo agregados: ningun numero, nombre ni conversacion de un
    cliente sale por aca.

    Un periodo que empieza antes de que exista 'messages.origen' se recorta a
    esa fecha y lo dice en 'aviso': antes de ahi no se sabe si una persona
    escribio, y contar esas conversaciones como "sin persona" seria inventar.
    """
    from nucleo.observabilidad import capacidad as tablero
    from nucleo.persistencia import capacidad as medicion

    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        dias = int(request.args.get("dias", 7))
    except ValueError:
        return jsonify({"error": "'dias' debe ser un numero."}), 400
    dias = max(1, min(dias, 90))

    hasta = datetime.now(timezone.utc)
    desde = hasta - timedelta(days=dias)
    aviso = None
    if desde < tablero.CORTE:
        desde = tablero.CORTE
        aviso = ("El periodo empieza antes del 16/09/2026, cuando los mensajes "
                 "empezaron a registrar quien los escribio. Se cuenta desde esa fecha.")

    try:
        cap = _config_de(tenant).capacidad
        m = medicion.medir(tenant, desde, hasta, canales=canales.REALES,
                           acciones_que_evitan_visita=cap.acciones_que_evitan_visita,
                           herramientas_de_visita=cap.herramientas_de_visita,
                           ventana_recontacto_horas=cap.ventana_recontacto_horas,
                           dias_sin_visita=cap.dias_sin_visita)
    except Exception as e:
        registrar("reportes", "fallo al calcular capacidad", error=e)
        return jsonify({"error": "No se pudo calcular el tablero."}), 500

    # LAS PERSONAS DEL EQUIPO SALEN DE /team SI NADIE LAS DECLARO (12/11/2026).
    # El CRM sabe cuantas personas activas tienen un area de atencion; pedirle
    # a alguien que lo escriba a mano era pedirle un dato que ya existe, y sin
    # el, "casos por persona" quedaba en "—". Lo cuenta la capa servidor del
    # frontend (que es quien ve el CRM) y lo manda aca; lo declarado sigue
    # mandando, como correccion manual. 'personas_origen' le dice a la
    # pantalla de donde salio el numero que uso el calculo.
    personas, personas_origen = cap.personas_del_equipo, "declarado"
    if personas is None:
        try:
            del_equipo = int(request.args.get("personas_equipo") or 0)
        except ValueError:
            del_equipo = 0
        personas, personas_origen = (del_equipo, "equipo") if del_equipo > 0 else (None, None)

    cuerpo = {"dias": dias, "desde": desde.isoformat(), "hasta": hasta.isoformat(),
              "canales": sorted(canales.REALES),
              # Lo que declaro la empresa, para que la pantalla lo muestre en el
              # formulario sin una segunda ida y vuelta.
              "declarado": {"minutos_por_conversacion": cap.minutos_por_conversacion,
                            "minutos_por_visita": cap.minutos_por_visita,
                            "personas_del_equipo": cap.personas_del_equipo},
              "personas_usadas": personas,
              "personas_origen": personas_origen,
              **tablero.componer(m, cap.minutos_por_conversacion, cap.minutos_por_visita,
                                personas)}
    if aviso:
        cuerpo["aviso"] = aviso
    return jsonify(cuerpo)


@app.put("/configuracion/capacidad")
def configuracion_capacidad_guardar():
    """
    Los tres numeros que declara la empresa para el tablero de capacidad:
    minutos por conversacion, minutos por visita y personas del equipo (§3.3:
    lo que varia por empresa se edita desde la interfaz).

    LAS TRES CLAVES TIENEN QUE VENIR, aunque sea en null. 'No vino' y 'borralo'
    no son lo mismo: un formulario que mande menos campos borraria lo
    declarado sin pedirlo (misma razon que 'sin_gestion_horas' en la Bandeja).
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    valores = {}
    for clave in editor.DECLARABLES_CAPACIDAD:
        if clave not in cuerpo:
            return jsonify({"error": f"Falta '{clave}'. Para borrarlo, mandalo en null."}), 400
        crudo = cuerpo[clave]
        if crudo in (None, ""):
            valores[clave] = None
            continue
        try:
            valores[clave] = int(crudo)
        except (TypeError, ValueError):
            return jsonify({"error": f"'{clave}' tiene que ser un numero entero."}), 400
    try:
        editor.guardar_capacidad_declarada(tenant, valores)
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)
    olvidar_config(tenant)
    return jsonify({"ok": True, "declarado": valores})


@app.get("/centro-mando")
def centro_mando():
    """
    Que esta haciendo cada agente ahora mismo, para la pantalla /centro-mando.

    La persistencia entrega hechos (cuantas conversaciones, que herramientas,
    cuanto tardaron, cuales fallaron); el ESTADO se decide aqui, que es donde
    se conocen los roles del tenant. La regla, en este orden:

      error       alguna herramienta suya fallo dentro de la ventana
      procesando  llamo alguna herramienta dentro de la ventana
      atendiendo  tiene conversaciones abiertas, sin actividad en la ventana
      disponible  no tiene conversaciones abiertas

    'esperando humano' NO es un estado: es una cifra aparte que viaja siempre
    ('esperando_humano'). Se probo como estado y tapaba lo otro -- un agente
    con una escalada de hace dos horas y tres conversaciones en curso se veia
    detenido, que es justo lo contrario de lo que pasaba. El estado dice que
    hace el agente; la cifra dice que necesita una persona, y la pantalla
    muestra las dos cosas.

    Ninguna de estas cifras es una estimacion del modelo: todas salen de
    contar filas (PRD 12.5, el codigo calcula). Y no viaja contenido de
    conversaciones -- ver panorama_centro_mando() en persistencia.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    try:
        ventana = int(request.args.get("ventana", 10))
    except ValueError:
        return jsonify({"error": "'ventana' debe ser un numero."}), 400
    # Tope de 120: mas alla deja de ser "ahora mismo" y la pantalla miente.
    ventana = max(1, min(ventana, 120))

    try:
        datos = persistencia.panorama_centro_mando(tenant, ventana)
    except Exception as e:
        registrar("centro_mando", "fallo al calcular el panorama", error=e)
        return jsonify({"error": "No se pudo calcular el panorama."}), 500

    # Los estados que cuentan como "este agente tiene algo entre manos". Se
    # declara aqui, al lado de la derivacion, y no suelto en el agregado: al
    # renombrar los estados el contador se quedo con los viejos y la franja
    # mostraba 0 agentes con trabajo mientras tres tarjetas decian TRABAJANDO.
    CON_TRABAJO = {"error", "waiting_approval", "working", "waiting_tool", "waiting_user"}

    def _haciendo(estado: str, carga: dict, act: dict) -> str:
        """
        Una frase de que trae entre manos el agente, compuesta con lo medido.

        No sale del contenido de la conversacion a proposito: ahi vive lo que
        escribio el cliente, y esta pantalla se mira de lejos y en grupo. Se
        arma con la herramienta en curso y los conteos, que es lo que se
        puede decir en voz alta sin exponer a nadie.
        """
        n = carga.get("conversaciones") or 0
        esperan = carga.get("esperando_humano") or 0
        herr = act.get("ultima_herramienta")
        if estado == "error":
            fallos = act.get("fallos") or 0
            return f"{fallos} llamada{'s' if fallos != 1 else ''} a {herr} fallaron" if herr \
                else f"{fallos} herramienta{'s' if fallos != 1 else ''} fallaron"
        if estado == "working":
            return f"Ejecutando {herr}" if herr else f"Atendiendo {n} conversacion(es)"
        if n == 0:
            return "Sin conversaciones en curso"
        if esperan:
            return f"{esperan} esperando a una persona, {n} en curso"
        return f"{n} conversacion{'es' if n != 1 else ''} en curso"

    def _estado(carga: dict, act: dict, aprobaciones: int) -> str:
        """
        El estado que se muestra, derivado de lo que se pudo contar.

        El orden importa: lo que exige a una persona gana sobre lo que el
        agente esta haciendo solo, y el trabajo en curso gana sobre la espera.

        De los ocho estados que la interfaz sabe pintar, aqui solo se emiten
        seis. Los otros dos no se emiten porque HOY NO HAY CON QUE MEDIRLOS,
        y un estado que se adivina es peor que uno que falta:

          waiting_tool  'tool_calls' se escribe cuando la llamada TERMINA, con
                        su duracion. No existe la fila "en vuelo", asi que una
                        herramienta lenta y una recien terminada se ven igual.
                        Exigiria registrar al invocar, no al responder.
          completed     no es un estado de un agente sino de una tarea. Un
                        agente que termino algo vuelve a 'idle' o sigue con lo
                        siguiente; pintarlo como 'completed' seria inventar una
                        pausa que no existe.
          offline       no hay nada que diga que un agente esta apagado. Se
                        intento derivarlo de "no tiene ninguna fila", y es
                        falso: un agente configurado que hoy no atendio a
                        nadie tampoco las tiene, y esta perfectamente vivo.
                        Confundir "sin datos" con "caido" hace que la pantalla
                        avise de una averia que no existe.
        """
        if (act.get("fallos") or 0) > 0:
            return "error"
        if aprobaciones > 0:
            return "waiting_approval"
        if (act.get("llamadas") or 0) > 0:
            return "working"
        if (carga.get("esperando_humano") or 0) > 0:
            return "waiting_user"
        if (carga.get("esperando_cliente") or 0) > 0:
            return "waiting_user"
        if (carga.get("conversaciones") or 0) > 0:
            return "working"
        return "idle"

    agentes = []
    for nombre, rol in config.roles.items():
        carga = datos["carga"].get(nombre, {})
        act = datos["actividad"].get(nombre, {})
        ultima = carga.get("ultima_actividad") or act.get("ultima_llamada")
        aprobaciones = datos["aprobaciones"].get(nombre, 0)
        estado = _estado(carga, act, aprobaciones)
        agentes.append({
            "nombre": nombre,
            "haciendo": _haciendo(estado, carga, act),
            "descripcion": rol.descripcion.strip(),
            "area": rol.area,
            "cargo": rol.cargo,
            "orientado_a": rol.orientado_a,
            "estado": estado,
            "conversaciones": carga.get("conversaciones") or 0,
            "abiertas_total": carga.get("abiertas_total") or 0,
            "esperando_humano": carga.get("esperando_humano") or 0,
            "esperando_cliente": carga.get("esperando_cliente") or 0,
            "esperando_aprobacion": aprobaciones,
            "recibidas_hoy": carga.get("recibidas_hoy") or 0,
            "llamadas_ventana": act.get("llamadas") or 0,
            # 15 cubos de 2 minutos, el ultimo es ahora
            "serie": datos["serie"].get(nombre, [0] * 15),
            "fallos_ventana": act.get("fallos") or 0,
            "duracion_media_ms": act.get("duracion_media_ms"),
            "ultima_herramienta": act.get("ultima_herramienta"),
            "ultima_actividad": ultima.isoformat() if ultima else None,
        })
    agentes.sort(key=lambda a: a["nombre"])

    # Un solo ticker ordenado: la pantalla no tiene por que saber que estos
    # eventos vienen de dos tablas distintas.
    eventos = []
    for e in datos["eventos_herramienta"]:
        ms = e.get("duracion_ms")
        eventos.append({
            "en": e["creado_en"].isoformat(),
            "agente": e["agente"],
            "tipo": "herramienta_fallida" if not e["exito"] else (
                "accion" if e["es_escritura"] else "consulta"),
            "herramienta": e["herramienta"],
            "duracion_ms": ms,
        })
    for e in datos["eventos_escalada"]:
        eventos.append({
            "en": e["creado_en"].isoformat(),
            "agente": e["agente"],
            "tipo": "escalada",
            "motivo": e.get("motivo_escalamiento"),
        })
    eventos.sort(key=lambda x: x["en"], reverse=True)

    t = datos["totales"]
    return jsonify({
        "tenant": tenant,
        "generado_en": datetime.now(timezone.utc).isoformat(),
        "ventana_min": datos["ventana_min"],
        # Quien atiende a todo el que escribe por un canal publico. Ya vive en
        # la configuracion del tenant (config/schema.py::rol_de_entrada) y
        # hasta ahora no salia de ahi, asi que la pantalla no tenia forma de
        # distinguir la PUERTA DE ENTRADA de un agente cualquiera: los ocho
        # roles de Rapilink se veian iguales.
        #
        # Viaja tal cual, y None cuando el tenant no lo declara. Esa
        # distincion importa y por eso no se rellena con un valor deducido:
        # tomar "el primer rol orientado al cliente" es exactamente el error
        # que el 07/09/2026 hizo que un suscriptor sin internet terminara
        # hablando con el agente comercial -- Rapilink tiene CUATRO roles de
        # cara al cliente y el orden lo decidia un diccionario. Quien lo
        # consuma debe poder ver que falta, no recibir una suposicion.
        "rol_de_entrada": config.rol_de_entrada,
        # LA ESTRUCTURA DE LA EMPRESA, con su procedencia.
        #
        # Viaja desde aqui y no se arma en la pantalla porque la pantalla
        # la armaba agrupando el campo "area" de los roles, y eso no es el
        # organigrama: es los GRUPOS DE LOS AGENTES. Medido el 30/10/2026,
        # dibujaba seis departamentos y borraba los que no tienen ningun
        # agente -- Recursos Humanos y Auditoria son departamentos reales
        # de un ISP y no hay un agente que los represente.
        #
        # "origen" distingue la organizacion que la empresa DECLARO de la
        # estructura por defecto del producto. Las dos se dibujan igual, y
        # sin ese campo nadie podria saber cual esta mirando.
        "organizacion": organizacion_de(config),
        "totales": {
            "conversaciones_activas": t.get("conversaciones_activas") or 0,
            "abiertas_total": t.get("abiertas_total") or 0,
            "esperando_humano": t.get("esperando_humano") or 0,
            "atendidas_hoy": t.get("atendidas_hoy") or 0,
            "herramientas_hoy": t.get("herramientas_hoy") or 0,
            "duracion_media_ms": t.get("duracion_media_ms"),
            "fallos_hoy": t.get("fallos_hoy") or 0,
            "agentes_activos": sum(1 for a in agentes if a["estado"] in CON_TRABAJO),
        },
        "agentes": agentes,
        "servicios": [
            {"herramienta": s["herramienta"], "usos": s["usos"],
             "fallos": s["fallos"], "duracion_media_ms": s["duracion_media_ms"],
             "ultimo_agente": s["ultimo_agente"],
             "ultimo_uso": s["ultimo_uso"].isoformat() if s["ultimo_uso"] else None}
            for s in datos["servicios"]
        ],
        "eventos": eventos[:20],
    })


@app.get("/configuracion")
def configuracion():
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    return jsonify({
        "persona": config.persona.model_dump(mode="json"),
        # 'descripcion' es lo unico de 'identidad' que se edita desde esta
        # pantalla (que servicios/planes ofrece la empresa, para el prompt);
        # el resto (nombre legal, slug) se define al dar de alta el tenant.
        "identidad": {"descripcion": config.identidad.descripcion,
                      "nombre_comercial": config.identidad.nombre_comercial},
        # Solo existe si la herramienta 'agendar_visita_tecnica' esta en el
        # catalogo -- None en cualquier tenant que no la tenga, para que la
        # pantalla sepa si mostrar el campo o no.
        "plazo_visita_tecnica": next(
            (h.fechas_automaticas.get("fecha_final")
             for h in config.herramientas if h.nombre == "agendar_visita_tecnica"),
            None),
        # Contexto de solo lectura para la pantalla: el modelo y cuantos
        # agentes hay se deciden en otro lado, pero quien ajusta el tono
        # merece verlos sin abrir otra pestana.
        "modelo": config.llm.modelo_por_defecto,
        "roles": sorted(config.roles),
        #  Cuantas areas hay, para que el hub de ajustes pueda avisar cuando
        #  son CERO: sin areas, todos los tickets caen juntos y los tableros
        #  por area quedan vacios. Solo los nombres -- quien quiera editarlas
        #  va a /settings/areas, que pide la lista completa.
        "areas": [a.nombre for a in config.areas],
    })


@app.put("/configuracion/persona")
def configuracion_persona():
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400

    try:
        config = editor.guardar_persona(
            tenant,
            nombre_asistente=cuerpo.get("nombre_asistente", ""),
            tono=cuerpo.get("tono", "cercano"),
            longitud_respuesta=cuerpo.get("longitud_respuesta", "breve"),
            instrucciones_adicionales=cuerpo.get("instrucciones_adicionales", ""),
        )
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)

    olvidar_config(tenant)
    return jsonify({"persona": config.persona.model_dump(mode="json")})


@app.put("/configuracion/identidad")
def configuracion_identidad():
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400

    try:
        config = editor.guardar_identidad_descripcion(
            tenant, descripcion=cuerpo.get("descripcion", ""))
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)

    olvidar_config(tenant)
    return jsonify({"descripcion": config.identidad.descripcion})


@app.put("/configuracion/plazo-visita-tecnica")
def configuracion_plazo_visita_tecnica():
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400

    try:
        dias = int(cuerpo.get("dias"))
    except (TypeError, ValueError):
        return jsonify({"error": "'dias' tiene que ser un numero entero."}), 400

    try:
        config = editor.guardar_plazo_visita_tecnica(tenant, dias)
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)

    olvidar_config(tenant)
    herramienta = next(h for h in config.herramientas if h.nombre == "agendar_visita_tecnica")
    return jsonify({"dias": herramienta.fechas_automaticas.get("fecha_final")})


@app.get("/configuracion/bandeja")
def configuracion_bandeja():
    """Los tres ajustes de la Bandeja, para la pantalla de configuracion."""
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    # Los DOS umbrales: el GUARDADO, que es lo que el formulario muestra para
    # que Guardar no cambie nada sin pedirlo, y el EFECTIVO, con el que la
    # banda se calcula. Difieren solo si el par entro por el YAML --el editor
    # lo rechaza-- y ahi la pantalla tiene que decirlo: un operador que ve 72
    # y tiene una banda que actua a las 24 no puede distinguir eso de un error
    # suyo. Ver TenantConfig.sin_gestion_horas_efectivas.
    return jsonify({
        "sla_toma_minutos": getattr(config, "sla_toma_minutos", 0) or 0,
        "umbral_rx_dbm": getattr(config, "umbral_rx_dbm", None),
        "sin_gestion_horas": getattr(config, "sin_gestion_horas", None),
        "sin_gestion_horas_efectivas": config.sin_gestion_horas_efectivas(),
    })


@app.put("/configuracion/bandeja")
def configuracion_bandeja_guardar():
    """
    Cambia los tres numeros con los que la Bandeja emite un veredicto.

    LOS TRES admiten "sin definir" -- 0 y null-- y eso no es un hueco: es la
    manera de decir que la empresa todavia no lo decidio, y entonces la
    pantalla muestra el dato crudo sin afirmar si esta bien o mal.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400

    try:
        sla = int(cuerpo.get("sla_toma_minutos") or 0)
    except (TypeError, ValueError):
        return jsonify({"error": "'sla_toma_minutos' tiene que ser un numero entero."}), 400

    crudo = cuerpo.get("umbral_rx_dbm")
    umbral = None
    if crudo not in (None, ""):
        try:
            umbral = float(crudo)
        except (TypeError, ValueError):
            return jsonify({"error": "'umbral_rx_dbm' tiene que ser un numero."}), 400

    # Guarda anti-limbo: horas sin respuesta del cliente antes de que una
    # conversacion que la IA dejo sin gestion registrada entre a la cola.
    # Vacio o null = la banda no existe (ver TenantConfig.sin_gestion_horas).
    #
    # LA CLAVE TIENE QUE VENIR, aunque venga en null. 'Ausente' y 'apagalo' no
    # son lo mismo cuando apagarlo devuelve al barrido las conversaciones que
    # la banda protege: un formulario nuevo que reutilice este endpoint con
    # dos campos apagaria la guarda sin pedirlo. Es la misma razon por la que
    # el cuarto parametro de guardar_ajustes_bandeja no tiene default, y acá
    # hace falta decirlo aparte porque JSON no tiene firma que lo exija.
    # Se rechaza solo si hay algo que perder. Entre que el motor nuevo publica
    # y el bundle del frontend se reemplaza hay una ventana con el formulario
    # VIEJO --que no manda esta clave-- contra el motor nuevo: con un 400 seco,
    # en esa ventana no se puede guardar NINGUNO de los tres ajustes. Y no
    # hace falta: si el tenant no tiene umbral guardado, omitir la clave no
    # apaga nada. Lo que no se permite es omitirla cuando SI hay una banda
    # encendida, que es el caso en que "ausente" significaria apagar la guarda
    # y devolver al barrido las conversaciones que protege.
    #
    # Y SI NO SE PUEDE COMPROBAR, NO SE ACEPTA (fail-closed, CLAUDE.md 5).
    # Hasta el 27/09/2026 un fallo al leer la config respondia "no hay nada que
    # perder" y la omision se aceptaba: la banda quedaba apagada por no poder
    # confirmar que estaba encendida. Lo encontro la cuarta auditoria. La unica
    # compuerta del endpoint decidia en un 'except', que es exactamente el
    # patron que este proyecto tiene prohibido -- el interruptor de autonomia
    # vive fuera de tenant_config por esta misma razon.
    if "sin_gestion_horas" not in cuerpo:
        try:
            cfg_actual = _config_de(tenant)
            #  Y NO ALCANZA CON QUE NO LEVANTE. La quinta auditoria midio que el
            #  camino real del fail-open no era el 'except': '_config_de' NO
            #  levanta cuando no puede comprobar la version --sirve la copia
            #  cacheada-- y 'fuente.cargar' cae al YAML de la imagen si la base
            #  no responde. Y 'sin_gestion_horas' SOLO vive en la base, asi que
            #  una config de origen 'yaml' la trae en None: la omision se
            #  aceptaba y la banda se apagaba sin pasar nunca por el except.
            #
            #  '_origen' es el mismo marcador que ya usa
            #  seguimiento/operativo.py::cerrar_inactivas_de_ia para no cerrar
            #  nada con una config degradada. Mismo criterio, misma razon.
            if getattr(cfg_actual, "_origen", "base") != "base":
                registrar("configuracion", "config degradada: no se acepta omitir "
                                           "la banda", tenant=tenant,
                          origen=getattr(cfg_actual, "_origen", "?"))
                return jsonify({"error": "La configuracion no se esta leyendo de la base, "
                                         "asi que no se puede saber si la banda «Sin "
                                         "resolucion registrada» esta encendida. Mandala "
                                         "explicita (un numero, o null para apagarla).",
                                "codigo": "no_se_pudo_comprobar"}), 409
            ya_guardado = getattr(cfg_actual, "sin_gestion_horas", None)
        except Exception as e:
            registrar("configuracion", "no se pudo comprobar la banda antes de "
                                       "aceptar una omision", error=e)
            return jsonify({"error": "No se pudo comprobar si la banda «Sin resolucion "
                                     "registrada» esta encendida, asi que no se acepta "
                                     "omitir 'sin_gestion_horas'. Mandalo explicito "
                                     "(un numero, o null para apagarla).",
                            "codigo": "no_se_pudo_comprobar"}), 409
        if ya_guardado is not None:
            return jsonify({"error": "Falta el campo 'sin_gestion_horas'. La banda «Sin "
                                     "resolución registrada» está encendida: para apagarla "
                                     "hay que mandarlo en null, no omitirlo."}), 400
    crudo_sg = cuerpo.get("sin_gestion_horas")
    horas_sg = None
    if crudo_sg not in (None, ""):
        try:
            horas_sg = int(crudo_sg)
        except (TypeError, ValueError):
            return jsonify({"error": "'sin_gestion_horas' tiene que ser un numero entero."}), 400

    try:
        config = editor.guardar_ajustes_bandeja(tenant, sla, umbral, horas_sg)
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)

    olvidar_config(tenant)
    # Los DOS umbrales: el GUARDADO, que es lo que el formulario muestra para
    # que Guardar no cambie nada sin pedirlo, y el EFECTIVO, con el que la
    # banda se calcula. Difieren solo si el par entro por el YAML --el editor
    # lo rechaza-- y ahi la pantalla tiene que decirlo: un operador que ve 72
    # y tiene una banda que actua a las 24 no puede distinguir eso de un error
    # suyo. Ver TenantConfig.sin_gestion_horas_efectivas.
    return jsonify({
        "sla_toma_minutos": getattr(config, "sla_toma_minutos", 0) or 0,
        "umbral_rx_dbm": getattr(config, "umbral_rx_dbm", None),
        "sin_gestion_horas": getattr(config, "sin_gestion_horas", None),
        "sin_gestion_horas_efectivas": config.sin_gestion_horas_efectivas(),
    })


def _rotulos_de(config) -> dict:
    """Las claves que admiten rotulo, los rotulos guardados y las que faltan."""
    return {
        "claves": editor.claves_con_rotulo(config.model_dump()),
        "rotulos": dict(config.conversaciones.rotulos),
        "sin_rotulo": editor.claves_sin_rotulo(config),
        # Viaja con los rotulos porque se edita en la misma pantalla.
        "reincidencia_dias": config.conversaciones.reincidencia_dias,
        # Las etiquetas del equipo (11/11/2026), y la paleta cerrada de la que
        # se elige el color: la pantalla ofrece lo que el esquema acepta.
        "etiquetas_del_equipo": [e.model_dump() for e in config.conversaciones.etiquetas_del_equipo],
        "colores_de_etiqueta": list(COLORES_DE_ETIQUETA),
    }


@app.put("/configuracion/bandeja/etiquetas")
def configuracion_bandeja_etiquetas_guardar():
    """
    Reemplaza el catalogo entero de etiquetas del equipo (11/11/2026): crear,
    renombrar, cambiar el color y borrar son el mismo gesto. Endpoint propio
    por lo mismo que los rotulos. Solo administradores: lo comprueba el CRM
    (la accion de /settings/bandeja), igual que con los rotulos.

    Cuerpo: {tenant, etiquetas: [{clave?, nombre, color}]}. Una sin clave es
    nueva y la clave nace del nombre (editor.clave_de_etiqueta).
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    try:
        config = editor.guardar_etiquetas_del_equipo(tenant, cuerpo.get("etiquetas"))
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)
    olvidar_config(tenant)
    return jsonify(_rotulos_de(config))


@app.put("/configuracion/bandeja/reincidencia")
def configuracion_bandeja_reincidencia_guardar():
    """Cuantos dias mira el aviso de reincidencia; 0 lo apaga (29/10/2026)."""
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    try:
        dias = int(cuerpo.get("dias"))
    except (TypeError, ValueError):
        return jsonify({"error": "'dias' tiene que ser un numero entero."}), 400
    try:
        config = editor.guardar_reincidencia(tenant, dias)
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)
    olvidar_config(tenant)
    return jsonify({"reincidencia_dias": config.conversaciones.reincidencia_dias})


@app.get("/configuracion/bandeja/rotulos")
def configuracion_bandeja_rotulos():
    """Como se lee en pantalla cada motivo, etiqueta y caso (29/10/2026)."""
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    return jsonify(_rotulos_de(config))


@app.get("/configuracion/organizacion")
def configuracion_organizacion():
    """
    La estructura de la empresa para la pantalla que la edita.

    Devuelve lo mismo que /centro-mando sirve a la oficina virtual --con su
    'origen'-- mas el CATALOGO de plantillas que la pantalla puede ofrecer.

    El catalogo viaja desde aqui y no escrito en el formulario por el mismo
    motivo que 'areas.icono': el vocabulario es del producto y la eleccion es de
    la empresa, pero quien edita tiene que ver las opciones que existen. Es la
    lista de nombres, no geometria: la escena sigue siendo la unica que sabe
    cuanto mide una sala.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    return jsonify({
        **organizacion_de(config),
        "plantillas": PLANTILLAS_DE_SALA,
        # Los roles que existen HOY, para que el formulario ofrezca a quien
        # sentar en vez de pedir que se escriba un nombre a mano. Solo el
        # nombre y el cargo: esta pantalla no necesita nada mas, y lo que no
        # llega al navegador no se puede filtrar por accidente.
        "agentes": [{"nombre": n, "cargo": r.cargo, "area": r.area}
                    for n, r in sorted(config.roles.items())],
    })


@app.put("/configuracion/organizacion")
def configuracion_organizacion_guardar():
    """
    Reemplaza la organizacion entera.

    Un organigrama no se edita campo a campo: mover un departamento de piso,
    renombrarlo y quitarle un espacio son el mismo gesto, y guardarlos de a uno
    dejaria estados intermedios invalidos.

    Las reglas de coherencia NO estan aqui: viven en el esquema, y el editor
    valida el TenantConfig completo antes de escribir. Un documento invalido
    sale por 400 con el motivo, sin tocar la base.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    try:
        config = editor.guardar_organizacion(tenant, cuerpo.get("organizacion") or {})
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)
    olvidar_config(tenant)
    return jsonify(organizacion_de(config))


@app.put("/configuracion/bandeja/rotulos")
def configuracion_bandeja_rotulos_guardar():
    """
    Reemplaza el mapa entero de rotulos. Va en un endpoint propio y no dentro
    de PUT /configuracion/bandeja: aquel tiene una guarda sobre la clave
    'sin_gestion_horas' que un formulario de texto no tiene por que conocer.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    try:
        config = editor.guardar_rotulos_bandeja(tenant, cuerpo.get("rotulos") or {})
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)
    olvidar_config(tenant)
    return jsonify(_rotulos_de(config))


def _respuestas_rapidas_de(config) -> list[dict]:
    """Las respuestas rapidas de la empresa, en el orden en que se guardaron."""
    return [{"atajo": r.atajo, "texto": r.texto}
            for r in config.conversaciones.respuestas_rapidas]


@app.get("/configuracion/bandeja/respuestas-rapidas")
def configuracion_bandeja_respuestas_rapidas():
    """Los textos que se insertan con «/atajo» en el compositor (11/11/2026)."""
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    return jsonify({"respuestas_rapidas": _respuestas_rapidas_de(config)})


@app.put("/configuracion/bandeja/respuestas-rapidas")
def configuracion_bandeja_respuestas_rapidas_guardar():
    """
    Reemplaza la lista entera de respuestas rapidas (11/11/2026). Endpoint
    propio por lo mismo que los rotulos: la pantalla edita la lista completa y
    no tiene por que conocer las guardas de PUT /configuracion/bandeja.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    respuestas = cuerpo.get("respuestas_rapidas")
    if respuestas is None:
        # AUSENTE no es «borrarlas todas»: un formulario que olvido el campo
        # dejaria a la empresa sin respuestas sin que nadie lo pidiera. Para
        # vaciar la lista se manda una lista vacia.
        return jsonify({"error": "Falta el campo 'respuestas_rapidas'. Para borrarlas "
                                 "todas hay que mandar una lista vacía."}), 400
    try:
        config = editor.guardar_respuestas_rapidas(tenant, respuestas)
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)
    olvidar_config(tenant)
    return jsonify({"respuestas_rapidas": _respuestas_rapidas_de(config)})


@app.get("/configuracion/canales")
def configuracion_canales():
    """
    Estado del canal de WhatsApp para la pantalla de ajustes: si esta activo,
    los NOMBRES de los secretos que declara (nunca sus valores -- esos se
    consultan aparte en /secretos) y que plantillas tiene mapeadas.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    w = config.canales.whatsapp
    # SmartOLT no es un 'canal' propiamente (no es un medio de contacto con el
    # cliente), pero vive en el mismo endpoint por lo mismo que ping_cliente
    # vive en el catalogo de WispHub: es la unica integracion externa nueva y
    # no amerita todavia una seccion propia en el schema.
    #
    # 'subdominio' se resuelve desde 'variables_tenant' via 'base_url_ref'
    # (no desde 'base_url' -- este software es SaaS multi-tenant, el dominio
    # varia por empresa y tiene que poder cargarse desde esta pantalla, no
    # quedar fijo en un YAML que solo un desarrollador edita. Ver
    # 'base_url_ref' en nucleo/config/schema.py y PUT /configuracion/variables).
    smartolt_tool = next((h for h in config.herramientas
                         if h.nombre == "consultar_estado_ont"), None)
    return jsonify({"whatsapp": {
        # El slug tal cual se lo paso quien llamo -- es el mismo valor con el
        # que se arma la URL del webhook (/canales/whatsapp/<tenant_slug>), y
        # la pantalla de ajustes lo necesita para armar esa URL sin adivinar.
        "tenant_slug": tenant,
        "activo": w.activo,
        "version_api": w.version_api,
        "numero_visible": w.numero_visible,
        "plantillas": w.plantillas,
        # Los NOMBRES declarados -- la pantalla cruza esto contra /secretos
        # para saber cuales de los cuatro indispensables ya tienen un valor.
        "refs": {
            "phone_number_id": w.phone_number_id_ref,
            "token": w.token_ref,
            "waba_id": w.waba_id_ref,
            "app_secret": w.app_secret_ref,
            "verify_token": w.verify_token_ref,
        },
    }, "smartolt": {
        "instalado": smartolt_tool is not None,
        "subdominio_ref": smartolt_tool.base_url_ref if smartolt_tool else None,
        "subdominio": (config.variables_tenant.get(smartolt_tool.base_url_ref)
                       if smartolt_tool and smartolt_tool.base_url_ref else None),
        "ref_clave": smartolt_tool.auth_ref if smartolt_tool else None,
    }})


@app.put("/configuracion/canales/whatsapp")
def configuracion_canal_whatsapp():
    """
    Prender/apagar el canal y el numero visible. Los valores de las
    credenciales NO pasan por aca -- ver POST /secretos.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400

    try:
        config = editor.guardar_canal_whatsapp(
            tenant, activo=bool(cuerpo.get("activo", False)),
            numero_visible=cuerpo.get("numero_visible") or None)
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)

    olvidar_config(tenant)
    w = config.canales.whatsapp
    return jsonify({"activo": w.activo, "numero_visible": w.numero_visible})


@app.get("/configuracion/variables")
def configuracion_variables_listar():
    """
    Las variables del tenant, para que una pantalla pueda MOSTRAR lo que hay
    cargado antes de dejar cambiarlo.

    Habia PUT y DELETE pero no lectura, asi que cualquier pantalla que quisiera
    mostrar el valor actual tenia que adivinarlo o dejar el campo vacio. Se
    noto el 02/09/2026 armando Ajustes -> Instalaciones: los cuatro campos
    salian en blanco aunque estuvieran configurados.

    No son secretos -- eso vive en /secretos, cifrado. Aca hay dominios, ids de
    cuenta y nombres de equipo: datos de la empresa que se editan desde la
    interfaz (ver TenantConfig.variables_tenant en schema.py).
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except Exception as e:
        return fallo(500, "config_no_cargada", "No se pudo cargar la configuracion.",
                     componente="configuracion", e=e)
    return jsonify({"variables": dict(config.variables_tenant or {}),
                    **_usos_de_variables(config)})


def _usos_de_variables(config) -> dict:
    """
    Quien usa cada variable, y cuales se piden y no estan (12/11/2026).

    Para la pantalla «Variables de la empresa»: sin esto es una lista de
    nombres sueltos, y borrar una que usa una herramienta se descubre cuando
    el motor rechaza el guardado (el esquema exige que exista). Con esto la
    pantalla lo dice antes, y muestra la variable que FALTA cargar -- que es
    lo que necesita el segundo ISP despues de conectar un sistema.

    'usos': toda cadena de la definicion de una herramienta que coincide con
    el nombre de una variable cargada (generico: base_url_ref,
    argumentos_desde_variables, entrega_variable y lo que venga despues).
    'faltan': los campos que por definicion NOMBRAN una variable y apuntan a
    una que no esta. No se adivina con 'auth_ref': esa nombra un secreto.
    """
    cargadas = set((config.variables_tenant or {}).keys())
    usos: dict[str, set[str]] = {}
    faltan: dict[str, set[str]] = {}

    def recorrer(nodo, herramienta):
        if isinstance(nodo, str):
            if nodo in cargadas:
                usos.setdefault(nodo, set()).add(herramienta)
        elif isinstance(nodo, dict):
            for v in nodo.values():
                recorrer(v, herramienta)
        elif isinstance(nodo, list):
            for v in nodo:
                recorrer(v, herramienta)

    for h in config.herramientas or []:
        recorrer(h.model_dump(mode="json", exclude={"auth_ref"}), h.nombre)
        pedidas = [h.base_url_ref, getattr(h, "entrega_variable", None),
                   *(getattr(h, "argumentos_desde_variables", None) or {}).values()]
        for nombre in pedidas:
            if nombre and nombre not in cargadas:
                faltan.setdefault(nombre, set()).add(h.nombre)
    return {"usos": {k: sorted(v) for k, v in usos.items()},
            "faltan": {k: sorted(v) for k, v in faltan.items()}}


@app.put("/configuracion/variables/<nombre>")
def configuracion_variable_guardar(nombre):
    """
    Guarda un valor NO secreto que varia por empresa (ej. el subdominio de
    SmartOLT) -- ver TenantConfig.variables_tenant en schema.py. Generico a
    proposito: cualquier 'Herramienta.base_url_ref' futuro usa este mismo
    endpoint, este archivo no necesita saber que integracion es cada una.
    Distinto de /secretos: esto se guarda en texto plano en la config del
    tenant (no cifrado) porque no es sensible -- un subdominio no es una
    credencial.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    valor = cuerpo.get("valor")
    if not valor:
        return jsonify({"error": "Falta el campo 'valor'"}), 400

    try:
        config = editor.guardar_variable_tenant(tenant, nombre, valor)
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)

    olvidar_config(tenant)
    return jsonify({"nombre": nombre, "valor": config.variables_tenant.get(nombre)})


@app.delete("/configuracion/variables/<nombre>")
def configuracion_variable_borrar(nombre):
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400

    try:
        editor.borrar_variable_tenant(tenant, nombre)
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)

    olvidar_config(tenant)
    return jsonify({"borrado": nombre})


# =============================================================================
#  TEXTOS DEL TRASPASO Y CIERRE POR INACTIVIDAD  --  12/11/2026
#  Hasta este dia solo se cambiaban por YAML (auditoria del menu, §2). Ver
#  editor.guardar_textos_escalamiento y editor.guardar_cierre_inactividad.
# =============================================================================

def _traspaso_de(config) -> dict:
    """Lo que la pantalla necesita para mostrar y volver a guardar sin cambiar
    nada que no se toco. Mismas claves que los PUT de abajo."""
    esc = config.escalamiento
    cierre = config.cierre_inactivas_ia
    return {
        "textos": {
            "mensaje": esc.mensaje or "",
            "mensajes_por_motivo": dict(esc.mensajes_por_motivo or {}),
            "mensaje_ya_escalada": esc.mensaje_ya_escalada or "",
            "mensaje_si_falla": esc.mensaje_si_falla or "",
            "frases_de_traspaso": list(esc.frases_de_traspaso or []),
        },
        # Los motivos que HOY disparan un traspaso: solo esos admiten texto
        # propio. Se listan todos, tengan texto o no, para que la pantalla
        # muestre que uno sin texto usa el general.
        "motivos": list(esc.activar_si or []),
        "cierre": {
            "habilitado": bool(cierre.habilitado),
            "horas_inactividad_cierra": config.limites.horas_inactividad_cierra,
            "rollout_cutoff": cierre.rollout_cutoff.isoformat() if cierre.rollout_cutoff else None,
            "backfill_habilitado": bool(cierre.backfill_habilitado),
            "backfill_lote": cierre.backfill_lote,
        },
        # El otro lado de la validacion cruzada: el cierre no puede actuar
        # antes de que la Bandeja muestre la conversacion. La pantalla lo
        # dice antes de que el motor tenga que rechazarlo.
        "sin_gestion_horas": getattr(config, "sin_gestion_horas", None),
    }


@app.get("/configuracion/traspaso")
def configuracion_traspaso():
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    return jsonify(_traspaso_de(config))


@app.put("/configuracion/traspaso/textos")
def configuracion_traspaso_textos():
    """
    Los cinco textos del traspaso. LAS CINCO CLAVES TIENEN QUE VENIR, aunque
    sea vacias: 'no vino' y 'borralo' no son lo mismo (mismo criterio que
    /configuracion/capacidad). Lo valida el editor.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    textos = {k: cuerpo[k] for k in editor.CLAVES_TEXTOS_TRASPASO if k in cuerpo}
    try:
        config = editor.guardar_textos_escalamiento(tenant, textos)
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)
    olvidar_config(tenant)
    return jsonify(_traspaso_de(config))


@app.put("/configuracion/traspaso/cierre")
def configuracion_traspaso_cierre():
    """
    El cierre por inactividad. 'horas_inactividad_cierra' en null = las
    conversaciones no se cierran por tiempo (y entonces el cierre no puede
    estar encendido). Las cuatro claves tienen que venir.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    claves = ("habilitado", "horas_inactividad_cierra", "backfill_habilitado", "backfill_lote")
    faltan = [c for c in claves if c not in cuerpo]
    if faltan:
        return jsonify({"error": f"Falta {', '.join(faltan)}. Para quitar el plazo, mandalo en null."}), 400
    if not all(isinstance(cuerpo[c], bool) for c in ("habilitado", "backfill_habilitado")):
        return jsonify({"error": "'habilitado' y 'backfill_habilitado' tienen que ser true o false."}), 400
    try:
        crudo = cuerpo["horas_inactividad_cierra"]
        horas = None if crudo in (None, "") else int(crudo)
        lote = int(cuerpo["backfill_lote"])
    except (TypeError, ValueError):
        return jsonify({"error": "Las horas y el lote tienen que ser numeros enteros."}), 400
    try:
        config = editor.guardar_cierre_inactividad(
            tenant, cuerpo["habilitado"], horas, cuerpo["backfill_habilitado"], lote)
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)
    olvidar_config(tenant)
    return jsonify(_traspaso_de(config))


def _aplicar_politica_de_rol(config, rol_pedido: str, nombre: str, crudo):
    """
    Aplica la politica de campos de un ROL a la salida cruda de una herramienta.

    POR QUE AQUI Y NO DEL LADO DE QUIEN LLAMA
    -----------------------------------------
    El filtro que protege de verdad es 'listas_blancas.filtrar_campos', y vive
    aqui. Copiarlo al CRM habria dejado DOS implementaciones de la misma
    garantia --con notacion con punto, tres formas de respuesta y fail-closed--
    y la segunda se desincroniza sin que nadie lo note. Filtrando de este lado,
    el campo no autorizado no sale del motor: no llega al CRM y mucho menos al
    modelo.

    FAIL-CLOSED EN LOS DOS HUECOS
    -----------------------------
      * un rol que no existe en la config  -> se levanta, NO se devuelve crudo.
      * un rol sin lista blanca para esa herramienta -> 'filtrar_campos' ya
        descarta el resultado entero.

    'nunca_revelar' SE APLICA DE VERDAD EN ESTE CAMINO
    --------------------------------------------------
    En 'schema.py' ese campo esta declarado como "documental y de defensa en
    profundidad": lo que protege es 'campos_permitidos'. Eso sigue siendo
    cierto -- la lista blanca es la garantia-- pero por esta ruta la lista NEGRA
    tambien se barre, porque es gratis y porque un campo que el tenant declaro
    que nunca se revela no deberia depender de que la lista blanca este bien
    escrita. Se aplica DESPUES de la blanca: achicar nunca amplia.
    """
    rol_cfg = (config.roles or {}).get(rol_pedido)
    if rol_cfg is None:
        raise ValueError(f"el rol '{rol_pedido}' no existe en la config")

    filtrado = listas_blancas.filtrar_campos(rol_cfg, nombre, crudo)

    prohibidos = {str(c) for c in (rol_cfg.nunca_revelar or [])}
    if not prohibidos:
        return filtrado
    return _sin_prohibidos(filtrado, prohibidos)


def _sin_prohibidos(dato, prohibidos: set[str]):
    """
    Quita las claves prohibidas, a cualquier profundidad.

    Recorre dicts y listas: la salida de una herramienta puede venir como
    objeto, como lista o como el '{total, resultados}' que arma
    'listas_blancas'. Comparar solo el primer nivel dejaria pasar un campo
    anidado, que es exactamente la forma en que se escapa uno.
    """
    if isinstance(dato, dict):
        return {k: _sin_prohibidos(v, prohibidos) for k, v in dato.items()
                if k not in prohibidos}
    if isinstance(dato, list):
        return [_sin_prohibidos(v, prohibidos) for v in dato]
    return dato


@app.post("/interno/herramienta/<nombre>")
def interno_ejecutar_herramienta(nombre: str):
    """
    Ejecuta una herramienta del catalogo a pedido de OTRO servicio del
    despliegue -- no de un modelo y no de una persona.

    Por que existe: la credencial de WispHub vive solo en el motor. El backend
    del CRM tambien necesita crear un ticket ahi cuando alguien envia una
    solicitud de contratacion, y la alternativa era copiarle la clave. Dos
    servicios con la misma credencial es lo que despues se desincroniza sin
    que nadie sepa cual es la buena.

    Tres capas, y ninguna sobra:

      1. El token de servicio, que ya exige _exigir_token_de_servicio() para
         toda ruta interna.
      2. 'invocable_por_servicio' en la herramienta. Por defecto es False, asi
         que esta ruta no expone "cualquier herramienta" sino las que alguien
         declaro una por una. Sin esto, quien tuviera el token podria
         ejecutar 'reiniciar_ont' sobre el cliente que se le ocurriera.
      3. Sin sesion. Se pasa sesion=None a proposito: ninguna herramienta que
         dependa de una identidad verificada puede funcionar por aca, porque
         del otro lado no hay nadie a quien verificar.

    Los argumentos pasan por el MISMO _resolver_argumentos que usa el modelo
    -- traduccion de filtros verificados fail-closed incluida. Un servicio
    interno no tiene mas permisos que el modelo para inventar parametros.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except Exception as e:
        return fallo(500, "config_no_cargada", "No se pudo cargar la configuracion.",
                     componente="interno", e=e)

    herramienta = next((h for h in config.herramientas if h.nombre == nombre), None)
    if herramienta is None:
        return jsonify({"error": f"No existe la herramienta '{nombre}'."}), 404
    if not herramienta.invocable_por_servicio:
        return jsonify({
            "error": f"'{nombre}' no esta declarada como invocable por un "
                     f"servicio. Se declara con 'invocable_por_servicio: true' "
                     f"en la config del tenant."}), 403

    argumentos = request.get_json(silent=True) or {}
    if not isinstance(argumentos, dict):
        return jsonify({"error": "El cuerpo tiene que ser un objeto JSON."}), 400

    # La cabecera es el unico identificador ESTABLE que puede aportar quien
    # llama: si reenvia la misma peticion con la misma clave, la mutacion no
    # sale dos veces (ver nucleo/seguridad/idempotencia.py). Se aceptan los dos
    # nombres por la misma razon que campo/services/idempotencia.py los acepta.
    # Sin cabecera se ejecuta igual, como siempre -- no se rompe a ningun
    # llamador existente -- pero un reenvio no se reconoce.
    clave_idem = (request.headers.get("Idempotency-Key")
                  or request.headers.get("X-Idempotency-Key") or "").strip()
    try:
        salida = motor.ejecutar_para_servicio(
            config, herramienta, argumentos,
            origen=f"idem:{clave_idem}" if clave_idem else None)
    except motor.AutonomiaDetenida as e:
        # 409 y no 500: la peticion estaba bien, el sistema decidio no
        # ejecutarla. Quien llama tiene que poder distinguir "fallo" de "no se
        # hizo a proposito", porque la reaccion correcta no es la misma.
        #  M06-F: el motivo va al log, no a la respuesta (regla de origin,
        #  tests/test_errores_http.py): la respuesta lleva un codigo fijo.
        registrar("interno", "accion bloqueada por el interruptor",
                  herramienta=nombre, error=e)
        return jsonify({"error": "AUTONOMIA_DETENIDA",
                        "detalle": "Las acciones automaticas de esta empresa "
                                   "estan detenidas."}), 409
    except motor.OperacionNoEjecutada as e:
        registrar("interno", "operacion externa no ejecutada",
                  herramienta=nombre, error=e)
        codigo = e.resultado.codigo           # una constante de idempotencia.py
        return jsonify({"error": codigo,
                        "detalle": "La operacion no se ejecuto: el registro de "
                                   "operaciones externas lo impidio."}), 409
    except Exception as e:
        return fallo(502, "herramienta_fallo", "La herramienta no pudo completarse.",
                     componente="interno", e=e, estado_proveedor=estado_http_de(e))

    #  LA POLITICA DE CAMPOS, SI QUIEN LLAMA PIDE UN ROL
    #  -------------------------------------------------
    #  Sin 'rol' la salida va cruda, como siempre: los llamadores que ya
    #  existian --la capa de fuentes del Supervisor-- leen topologia de red, no
    #  datos de un abonado, y cambiarles el contrato romperia lo que funciona.
    #
    #  CON 'rol', el resultado se filtra ANTES de salir del motor. Es lo que
    #  permite que el chat del Supervisor use estas herramientas sin que la
    #  ficha entera de WispHub --54 campos, cuatro contrasenas y el GPS del
    #  domicilio-- llegue a un modelo.
    rol_pedido = (request.args.get("rol") or "").strip()
    if rol_pedido:
        try:
            salida = _aplicar_politica_de_rol(config, rol_pedido, nombre, salida)
        except ValueError as e:
            #  400 y no 500: el parametro es lo que esta mal. Y NO se devuelve
            #  el dato crudo -- pedir una politica que no existe no puede
            #  resultar en no tener ninguna.
            registrar("interno", "rol desconocido en una herramienta interna",
                      herramienta=nombre, error=e)
            return jsonify({"error": "ROL_DESCONOCIDO",
                            "detalle": "El rol pedido no existe en la "
                                       "configuracion de esta empresa."}), 400

    return jsonify({"resultado": salida})


@app.post("/interno/supervisor/chat")
def interno_supervisor_chat():
    """
    Le presta el MODELO al Supervisor NOC. No sabe de que esta hablando.

    POR QUE ESTA RUTA EXISTE, Y POR QUE ES TAN FINA
    ----------------------------------------------
    El Supervisor NOC vive en Django: ahi estan las situaciones, los casos, la
    programacion, el tenant y la RLS. El modelo vive aca: la credencial del
    proveedor esta SOLO en el motor, igual que la de WispHub y la de SmartOLT, y
    copiarla al CRM seria tener dos servicios con la misma clave -- lo que
    despues se desincroniza sin que nadie sepa cual es la buena.

    Asi que el reparto es: Django arma el contexto, elige las herramientas, corre
    el bucle y persiste; el motor pone el modelo. Esta funcion no interpreta la
    conversacion, no decide que herramienta llamar y no ejecuta ninguna -- las
    del Supervisor leen tablas del CRM, y el motor NO lee las tablas del CRM
    (ver el comentario de /chat).

    POR QUE NO SE REUSA '/chat'
    ---------------------------
    '/chat' atiende un turno de un agente del PRODUCTO: resuelve rol o
    profile_id, arma el catalogo del tenant, aplica listas blancas por rol y
    escribe en 'asistente.conversations'. El Supervisor NOC no es uno de esos
    roles: CLAUDE.md §11.1 separa los agentes del producto --que viven en
    'tenant_config' y se editan en /agentes-- de los operativos. Meterlo ahi
    habria mezclado las dos capas y exigido tocar la config de produccion.

    LO QUE NO HACE, Y HAY UNA PRUEBA POR CADA UNO
    ---------------------------------------------
    No ejecuta herramientas, no escribe en la base, no toca conversaciones de
    WhatsApp, no manda nada a ningun canal y no mira el interruptor de autonomia
    -- porque no ejecuta nada que el interruptor deba frenar. Es una llamada al
    modelo y nada mas.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except Exception as e:
        return fallo(500, "config_no_cargada", "No se pudo cargar la configuracion.",
                     componente="supervisor_chat", e=e)

    cuerpo = request.get_json(silent=True) or {}
    mensajes = cuerpo.get("mensajes")
    if not isinstance(mensajes, list) or not mensajes:
        return jsonify({"error": "Falta 'mensajes' (lista no vacia)."}), 400
    #  Un tope de mensajes, no por estetica: quien llama arma el historial, y sin
    #  limite una conversacion larga llegaria aqui entera y pagaria tokens por
    #  todo. El resumen es responsabilidad de Django, pero el tope vive donde se
    #  gasta.
    if len(mensajes) > TOPE_MENSAJES_SUPERVISOR:
        return jsonify({"error": f"Demasiados mensajes: el tope es "
                                 f"{TOPE_MENSAJES_SUPERVISOR}."}), 400
    for m in mensajes:
        if not isinstance(m, dict) or "role" not in m:
            return jsonify({"error": "Cada mensaje necesita 'role'."}), 400

    herramientas = cuerpo.get("tools")
    if herramientas is not None and not isinstance(herramientas, list):
        return jsonify({"error": "'tools' tiene que ser una lista."}), 400

    #  El modelo sale de la config del TENANT, no del cuerpo de la peticion.
    #  Dejarselo elegir a quien llama permitiria pedir un modelo que la empresa
    #  no paga, y el consumo se le cobra a ella.
    referencia = (config.llm.modelo_seleccion or config.llm.modelo_por_defecto)

    try:
        respuesta = cliente.chat(
            referencia, mensajes, tools=herramientas, temperatura=0.1,
            timeout=SEGUNDOS_TIMEOUT_SUPERVISOR,
            razonamiento=getattr(config.llm, "razonamiento", None))
    except Exception as e:
        #  502 y no 500: el que fallo es el proveedor, no esta ruta. Quien llama
        #  tiene que poder distinguir "el motor esta mal" de "el modelo no
        #  contesto", porque la reaccion no es la misma.
        return fallo(502, "modelo_no_contesto",
                     "El modelo no pudo contestar.",
                     componente="supervisor_chat", e=e)

    #  Las llamadas a herramienta se devuelven TAL CUAL las pidio el modelo.
    #  Resolverlas aca seria ejecutar algo, y esta ruta no ejecuta.
    llamadas = []
    for ll in (respuesta.llamadas or []):
        #  'Llamada' solo tiene nombre y argumentos -- este cliente no expone un
        #  id de llamada, asi que no se inventa uno. Quien corre el bucle
        #  empareja por POSICION, que es lo que de verdad hay.
        llamadas.append({"nombre": ll.nombre, "argumentos": ll.argumentos})

    proveedor, modelo = cliente.resolver(referencia)
    registrar("supervisor_chat", "turno del Supervisor contestado",
              tenant=tenant, herramientas=len(llamadas))
    return jsonify({
        "contenido": respuesta.contenido or "",
        "llamadas": llamadas,
        #  Para la trazabilidad del lado de Django. El modelo y el proveedor no
        #  son secretos; la credencial nunca sale de aca.
        "modelo": modelo,
        "proveedor": proveedor,
    })


@app.post("/interno/propuesta/<propuesta_id>/cerrar-caso")
def interno_cerrar_caso_de_propuesta(propuesta_id: str):
    """
    Cierra el caso que una persona autorizo al aceptar una propuesta.

    POR QUE UNA RUTA PROPIA Y NO '/interno/herramienta/cerrar_caso_crm'
    ------------------------------------------------------------------
    Esa ruta entra por la puerta AUTONOMA -- es la correcta cuando el que llama
    es un servicio decidiendo solo, y esta bloqueada hoy por Autonomia 2. Aca el
    que decidio es una persona, sobre una propuesta concreta, asi que la puerta
    que corresponde es 'humana()', con el id de esa propuesta como evidencia.

    Abrir la puerta humana desde la ruta generica seria peor que inutil: haria
    que CUALQUIER servicio que mande un actor entre por ahi, que es exactamente
    el bypass que 'frontera.puerta' documenta como su limite. Esta ruta hace una
    sola cosa, con un solo tipo de evidencia, y el kill switch se comprueba
    adentro.

    LO QUE ESTA RUTA NO HACE, Y NO PUEDE HACER
    ------------------------------------------
    Validar si el caso debe cerrarse. No puede: 'app_backend' no tiene ningun
    privilegio sobre public."case" y la RLS de esa tabla compara contra
    'app.current_org', una variable que este proceso no fija. Quien valida es
    Django, que es el unico que lee esa tabla -- y quien llama aca ya lo hizo.

    Por eso el contrato es angosto a proposito: recibe QUE caso cerrar y de que
    propuesta viene, y nada mas. No acepta 'status' ni 'closed_on': salen de la
    declaracion de la herramienta.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400

    cuerpo = request.get_json(silent=True) or {}
    if not isinstance(cuerpo, dict):
        return jsonify({"error": "El cuerpo tiene que ser un objeto JSON."}), 400

    #  Ni un campo mas. 'status' y 'closed_on' se rechazan en vez de ignorarse:
    #  ignorarlos dejaria al llamante creyendo que eligio el estado de cierre.
    permitidos = {"id_caso"}
    sobra = sorted(set(cuerpo) - permitidos)
    if sobra:
        return jsonify({
            "error": f"esta ruta solo acepta {sorted(permitidos)}. No acepta "
                     f"{sobra}: el estado y la fecha de cierre los fija la "
                     f"herramienta."}), 400

    id_caso = str(cuerpo.get("id_caso") or "").strip()
    if not id_caso:
        return jsonify({"error": "Falta 'id_caso'."}), 400

    try:
        config = _config_de(tenant)
    except Exception as e:                                    # noqa: BLE001
        return fallo(500, "config_no_cargada", "No se pudo cargar la configuracion.",
                     componente="interno", e=e)

    resultado = cierre_por_propuesta.cerrar_caso_de_propuesta(
        config, tenant, propuesta_id=propuesta_id, id_caso=id_caso,
        actor=f"propuesta:{propuesta_id}")

    #  409 y no 500 cuando no se cerro: la peticion estaba bien y el sistema
    #  decidio no ejecutarla. Quien llama tiene que poder distinguir "fallo" de
    #  "no se hizo a proposito", porque lo que le dice a la persona no es lo
    #  mismo -- y porque de eso depende si conviene reintentar.
    codigo_http = 200 if resultado.cerrado else 409
    return jsonify(resultado.como_dict()), codigo_http


@app.post("/interno/orden/<orden_id>/guardar-ubicacion")
def interno_guardar_ubicacion_de_orden(orden_id: str):
    """
    Deja escrita, en los sistemas del ISP, la ubicacion que tomo un tecnico.

    RUTA PROPIA Y NO `/interno/herramienta/<nombre>`, por la misma razon que
    `cerrar-ticket`: esa es la puerta AUTONOMA, y una escritura externa por
    ahi esta bloqueada hoy por Autonomia 2 (`frontera.py` ->
    `autonomia2.veredicto()`). El boton habria andado en local y fallado SOLO
    en produccion, con un sintoma que no senala la causa. Aca el que decidio
    es una persona parada en la puerta de la casa, asi que la puerta que
    corresponde es `humana()`, con la orden como evidencia.

    EL CONTRATO ES ANGOSTO a proposito: la ubicacion, quien la tomo y con que
    se identifica al cliente en cada sistema. Nada mas. El nombre de cada
    campo del proveedor NO se acepta desde afuera -- sale de la configuracion
    del tenant, que es lo unico que sabe como se llama en cada sistema.

    El `origen` lo arma el motor con el id de la orden y no se acepta del
    cuerpo: es la base de la clave idempotente, y una clave que el cliente
    elige es una clave que el cliente puede repetir mal.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    cuerpo = request.get_json(silent=True) or {}
    if not isinstance(cuerpo, dict):
        return jsonify({"error": "El cuerpo tiene que ser un objeto JSON."}), 400
    permitidos = {"latitud", "longitud", "actor", "identificadores"}
    sobra = sorted(set(cuerpo) - permitidos)
    if sobra:
        return jsonify({
            "error": f"esta ruta solo acepta {sorted(permitidos)}. No acepta "
                     f"{sobra}: como se llama cada campo lo dice la "
                     f"configuracion del tenant, no quien llama."}), 400

    actor = str(cuerpo.get("actor") or "").strip()
    if not actor:
        #  SIN ACTOR NO HAY PUERTA HUMANA. `frontera.humana()` lo exige, pero
        #  se corta aca para que el motivo sea legible y no un 500.
        return jsonify({"error": "Falta 'actor': la puerta humana necesita "
                                 "saber quien decidio."}), 400

    identificadores = cuerpo.get("identificadores") or {}
    if not isinstance(identificadores, dict) or not all(
            isinstance(k, str) for k in identificadores):
        return jsonify({"error": "'identificadores' tiene que ser un objeto "
                                 "con los identificadores del cliente."}), 400

    try:
        config = _config_de(tenant)
    except Exception as e:                                    # noqa: BLE001
        return fallo(500, "config_no_cargada", "No se pudo cargar la configuracion.",
                     componente="interno", e=e)

    resultado = coordenada_del_cliente.guardar(
        config, tenant, actor=actor,
        identificadores={k: str(v) for k, v in identificadores.items()
                         if v is not None},
        latitud=cuerpo.get("latitud"), longitud=cuerpo.get("longitud"),
        origen=f"coordenada_de_orden:{orden_id}")

    #  LOS CODIGOS, Y POR QUE CADA UNO:
    #    200  quedo escrita en todos los sistemas que la saben recibir.
    #    207  PARCIAL: uno si y otro no. Es 2xx porque ALGO se escribio y no
    #         se deshace; el cuerpo dice cual falta, y volver a llamar
    #         reintenta solo ese.
    #    400  la peticion esta mal: no es una coordenada, o falta con que
    #         identificar al cliente.
    #    409  el sistema decidio no ejecutarla (interruptor, o el tenant no
    #         declara ninguna herramienta). La peticion estaba bien.
    #    502  el proveedor fallo de verdad.
    codigos = {
        coordenada_del_cliente.GUARDADA: 200,
        coordenada_del_cliente.PARCIAL: 207,
        coordenada_del_cliente.COORDENADA_INVALIDA: 400,
        coordenada_del_cliente.FALTA_IDENTIFICADOR: 400,
        coordenada_del_cliente.BLOQUEADO_POR_INTERRUPTOR: 409,
        coordenada_del_cliente.SIN_HERRAMIENTA: 409,
        coordenada_del_cliente.FALLO: 502,
    }
    cuerpo_resp = {
        "estado": resultado.estado,
        "motivo": resultado.motivo,
        "referencia": resultado.referencia,
        #  SIN LA COORDENADA EN LA RESPUESTA: quien llamo ya la tiene, y
        #  devolverla la pone en un log mas de los que hagan falta.
        "destinos": [{"herramienta": d.herramienta, "ok": d.ok,
                      "detalle": d.detalle, "repetida": d.repetida}
                     for d in resultado.destinos],
    }
    return jsonify(cuerpo_resp), codigos.get(resultado.estado, 500)


#  LOS CODIGOS DEL ALTA, Y POR QUE CADA UNO  --  25/11/2026
#    200  el cliente esta creado (ahora, o ya estaba).
#    202  NADIE SABE TODAVIA: se pidio y no aparece, o la IP quedo tomada por
#         una ficha que no se reconoce. Hay que volver a mirar, y si no se
#         resuelve lo mira una persona. NO es un fallo, y por eso es 2xx.
#    400  la peticion esta mal: lo que trae no alcanza para un cliente.
#    409  el sistema decidio NO crear y nada salio: la IP la tiene otro, no es
#         de la zona, el plan no esta, el interruptor esta bajo, no se pudo
#         comprobar. La peticion estaba bien.
#    502  el proveedor DIJO que no: rechazo el pedido o dio el trabajo por
#         fallido, y la IP sigue libre. No hay cliente.
_CODIGOS_DEL_ALTA = {
    alta_de_cliente.CREADO: 200,
    alta_de_cliente.YA_ESTABA: 200,
    alta_de_cliente.EN_CURSO: 202,
    alta_de_cliente.NO_RECONOCIDO: 202,
    alta_de_cliente.DATOS_INVALIDOS: 400,
    alta_de_cliente.FALLO: 502,
    alta_de_cliente.ACTIVADO: 200,
    alta_de_cliente.COMPLETADO: 200,
    alta_de_cliente.NADA_QUE_COMPLETAR: 200,
    alta_de_cliente.NO_ENCONTRADA: 409,
    alta_de_cliente.CEDULA_EXISTENTE: 409,
}

#: Cuantos pedidos admite un mismo contrato. Cada numero es una clave
#: idempotente distinta, y el numero lo pone quien llama: sin tope, un
#: llamador podria fabricar claves sin fin.
_PEDIDOS_POR_CONTRATO = 20
#: Cuantas veces gestion puede reiniciar los intentos del contrato del
#: proveedor (11/12/2026). Mismo motivo que el tope de pedidos.
_RONDAS_POR_CONTRATO = 10

#: Lo unico que estas dos rutas aceptan de un alta. Ni un campo mas: como se
#: llama cada dato en el proveedor, y cualquier otro campo que su API acepte
#: (cinco contrasenas, entre ellos), lo dice la configuracion, no quien llama.
_DATOS_DEL_ALTA = {"zona", "ip", "plan", "cliente", "coordenadas", "nota",
                   "costo_instalacion", "serial_onu"}
_DATOS_DEL_CLIENTE = {"nombre", "apellido", "documento", "correo", "telefono",
                      "direccion", "barrio"}


def _datos_del_alta(cuerpo: dict):
    """`(datos, None)` o `(None, respuesta de error)`."""
    datos = cuerpo.get("datos")
    if not isinstance(datos, dict):
        return None, (jsonify({"error": "Falta 'datos': los del contrato firmado."}), 400)
    sobra = sorted(set(datos) - _DATOS_DEL_ALTA)
    cliente = datos.get("cliente") if isinstance(datos.get("cliente"), dict) else {}
    sobra += sorted(f"cliente.{c}" for c in set(cliente) - _DATOS_DEL_CLIENTE)
    if sobra:
        return None, (jsonify({
            "error": f"un alta no acepta {sobra}: como se llama cada dato en el "
                     f"proveedor lo dice la configuracion del tenant."}), 400)
    return datos, None


@app.post("/interno/contrato/<contrato_id>/crear-cliente")
def interno_crear_cliente_del_contrato(contrato_id: str):
    """
    Crea en el ISP al cliente de un contrato que se firmo en su casa.

    RUTA PROPIA Y NO `/interno/herramienta/<nombre>`, por la misma razon que
    `guardar-ubicacion` y `cerrar-ticket`: esa es la puerta AUTONOMA. Aca el
    que decidio es un tecnico parado en la puerta, con un contrato firmado
    como evidencia, asi que la puerta que corresponde es `humana()`.

    EL CONTRATO ES ANGOSTO: los datos del alta, quien lo pidio y el numero
    de pedido. El nombre de cada campo del proveedor NO se acepta desde
    afuera.

    EL `origen` LO ARMA EL MOTOR con el id del contrato y el numero de
    pedido, y no se acepta del cuerpo: es la base de la clave idempotente.

    QUE GARANTIZA EL NUMERO Y QUE NO (auditoria de frontera, 25/11/2026). El
    numero lo pone quien llama, asi que la garantia «un pedido nuevo solo
    cuando una persona lo decidio» es de ese lado y no de este: el motor no
    sabe que paso con el pedido anterior. Lo que este lado SI garantiza, sea
    cual sea el numero: el mismo numero no sale dos veces, lo que fallo no se
    reejecuta (NO hay «reintentar»), y todo pedido empieza mirando quien
    tiene la IP.

    Ver nucleo/seguimiento/alta_de_cliente.py.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    cuerpo = request.get_json(silent=True) or {}
    if not isinstance(cuerpo, dict):
        return jsonify({"error": "El cuerpo tiene que ser un objeto JSON."}), 400
    #  `aceptar_cedula_repetida` (30/11/2026): una persona miro en el proveedor
    #  y dijo que el cliente con esa cedula es OTRO servicio de la misma
    #  persona. El backend solo la manda cuando es `true`.
    permitidos = {"actor", "datos", "intento", "aceptar_cedula_repetida"}
    sobra = sorted(set(cuerpo) - permitidos)
    if sobra:
        return jsonify({"error": f"esta ruta solo acepta {sorted(permitidos)}. "
                                 f"No acepta {sobra}."}), 400
    actor = str(cuerpo.get("actor") or "").strip()
    if not actor:
        return jsonify({"error": "Falta 'actor': la puerta humana necesita "
                                 "saber quien confirmo el contrato."}), 400
    aceptar = cuerpo.get("aceptar_cedula_repetida", False)
    if not isinstance(aceptar, bool):
        return jsonify({"error": "'aceptar_cedula_repetida' es true o false."}), 400
    intento = cuerpo.get("intento", 1)
    if (isinstance(intento, bool) or not isinstance(intento, int)
            or not 1 <= intento <= _PEDIDOS_POR_CONTRATO):
        return jsonify({"error": f"'intento' es un numero de 1 a "
                                 f"{_PEDIDOS_POR_CONTRATO}."}), 400
    datos, error = _datos_del_alta(cuerpo)
    if error:
        return error
    try:
        config = _config_de(tenant)
    except Exception as e:                                    # noqa: BLE001
        return fallo(500, "config_no_cargada", "No se pudo cargar la configuracion.",
                     componente="interno", e=e)

    resultado = alta_de_cliente.crear(
        config, tenant, actor=actor, datos=datos,
        origen=f"alta_de_contrato:{contrato_id}:{intento}",
        aceptar_cedula_repetida=aceptar)
    return (jsonify(resultado.como_dict()),
            _CODIGOS_DEL_ALTA.get(resultado.estado, 409))


@app.post("/interno/contrato/<contrato_id>/activar-cliente")
def interno_activar_cliente_del_contrato(contrato_id: str):
    """
    Pasa a cliente la INSTALACION de un contrato, cuando una persona la
    aprobo en Dexter (26/11/2026). Mismo contrato angosto y misma puerta
    humana que `crear-cliente`: el `actor` es quien valido, el `origen` lo
    arma el motor con el contrato y el numero de pedido. Ver
    nucleo/seguimiento/alta_de_cliente.py → `activar`.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    cuerpo = request.get_json(silent=True) or {}
    if not isinstance(cuerpo, dict):
        return jsonify({"error": "El cuerpo tiene que ser un objeto JSON."}), 400
    permitidos = {"actor", "datos", "intento", "id_servicio"}
    sobra = sorted(set(cuerpo) - permitidos)
    if sobra:
        return jsonify({"error": f"esta ruta solo acepta {sorted(permitidos)}. "
                                 f"No acepta {sobra}."}), 400
    actor = str(cuerpo.get("actor") or "").strip()
    if not actor:
        return jsonify({"error": "Falta 'actor': la puerta humana necesita "
                                 "saber quien valido la instalacion."}), 400
    intento = cuerpo.get("intento", 1)
    if (isinstance(intento, bool) or not isinstance(intento, int)
            or not 1 <= intento <= _PEDIDOS_POR_CONTRATO):
        return jsonify({"error": f"'intento' es un numero de 1 a "
                                 f"{_PEDIDOS_POR_CONTRATO}."}), 400
    datos, error = _datos_del_alta(cuerpo)
    if error:
        return error
    try:
        config = _config_de(tenant)
    except Exception as e:                                    # noqa: BLE001
        return fallo(500, "config_no_cargada", "No se pudo cargar la configuracion.",
                     componente="interno", e=e)
    resultado = alta_de_cliente.activar(
        config, tenant, actor=actor, datos=datos, id_servicio=cuerpo.get("id_servicio"),
        origen=f"activacion_de_contrato:{contrato_id}:{intento}")
    return (jsonify(resultado.como_dict()),
            _CODIGOS_DEL_ALTA.get(resultado.estado, 409))


@app.post("/interno/contrato/<contrato_id>/completar-cliente")
def interno_completar_cliente_del_contrato(contrato_id: str):
    """
    Escribe el costo de instalacion y el serial de la ONU en el cliente recien
    activado (26/11/2026). Mismo contrato angosto y misma puerta humana que
    `activar-cliente`: el `actor` es quien aprobo, el `origen` lo arma el
    motor. Solo acepta esos valores (desde el 27/11/2026 tambien el precinto y
    la caja). Ver alta_de_cliente.completar.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    cuerpo = request.get_json(silent=True) or {}
    if not isinstance(cuerpo, dict):
        return jsonify({"error": "El cuerpo tiene que ser un objeto JSON."}), 400
    permitidos = {"actor", "datos", "intento", "id_servicio", "valores"}
    sobra = sorted(set(cuerpo) - permitidos)
    if sobra:
        return jsonify({"error": f"esta ruta solo acepta {sorted(permitidos)}. "
                                 f"No acepta {sobra}."}), 400
    actor = str(cuerpo.get("actor") or "").strip()
    if not actor:
        return jsonify({"error": "Falta 'actor': quien aprobo la instalacion."}), 400
    intento = cuerpo.get("intento", 1)
    if (isinstance(intento, bool) or not isinstance(intento, int)
            or not 1 <= intento <= _PEDIDOS_POR_CONTRATO):
        return jsonify({"error": f"'intento' es un numero de 1 a "
                                 f"{_PEDIDOS_POR_CONTRATO}."}), 400
    valores = cuerpo.get("valores")
    #  Desde el 27/11/2026 tambien el precinto del cliente y la marca de la
    #  caja (texto), o `caja_sin_marca` (si o no). Lo demas, igual que antes.
    #  Y desde el 28/11/2026 el `tecnico`: el id del usuario del proveedor que
    #  la empresa eligio para el tecnico de la instalacion.
    aceptados = {"costo_instalacion", "serial_onu", "precinto_del_cliente",
                 "marca_de_la_caja", "caja_sin_marca", "tecnico"}
    if not isinstance(valores, dict) or set(valores) - aceptados:
        return jsonify({"error": f"'valores' lleva solo {sorted(aceptados)}."}), 400
    if "caja_sin_marca" in valores and not isinstance(valores["caja_sin_marca"], bool):
        return jsonify({"error": "'caja_sin_marca' es si o no."}), 400
    if "tecnico" in valores:
        t = valores["tecnico"]
        if isinstance(t, bool) or not (isinstance(t, int) and t > 0
                                       or isinstance(t, str) and t.isdigit() and len(t) <= 20):
            return jsonify({"error": "'tecnico' es el numero de un usuario del proveedor."}), 400
    for k in ("precinto_del_cliente", "marca_de_la_caja"):
        if k in valores and (not isinstance(valores[k], str) or len(valores[k]) > 200):
            return jsonify({"error": f"'{k}' es un texto corto."}), 400
    datos, error = _datos_del_alta(cuerpo)
    if error:
        return error
    try:
        config = _config_de(tenant)
    except Exception as e:                                    # noqa: BLE001
        return fallo(500, "config_no_cargada", "No se pudo cargar la configuracion.",
                     componente="interno", e=e)
    resultado = alta_de_cliente.completar(
        config, tenant, actor=actor, datos=datos, id_servicio=cuerpo.get("id_servicio"),
        valores=valores, origen=f"completar_cliente:{contrato_id}:{intento}")
    return (jsonify(resultado.como_dict()),
            _CODIGOS_DEL_ALTA.get(resultado.estado, 409))


@app.post("/interno/contrato/<contrato_id>/comprobar-activacion")
def interno_comprobar_activacion_del_contrato(contrato_id: str):
    """Si la instalacion de un contrato ya es cliente. SOLO LEE."""
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    cuerpo = request.get_json(silent=True) or {}
    if not isinstance(cuerpo, dict):
        return jsonify({"error": "El cuerpo tiene que ser un objeto JSON."}), 400
    sobra = sorted(set(cuerpo) - {"datos", "id_servicio"})
    if sobra:
        return jsonify({"error": f"esta ruta solo acepta ['datos', 'id_servicio']. "
                                 f"No acepta {sobra}."}), 400
    datos, error = _datos_del_alta(cuerpo)
    if error:
        return error
    try:
        config = _config_de(tenant)
    except Exception as e:                                    # noqa: BLE001
        return fallo(500, "config_no_cargada", "No se pudo cargar la configuracion.",
                     componente="interno", e=e)
    resultado = alta_de_cliente.comprobar_activacion(
        config, tenant, datos=datos, id_servicio=cuerpo.get("id_servicio"))
    return (jsonify(resultado.como_dict()),
            _CODIGOS_DEL_ALTA.get(resultado.estado, 409))


@app.post("/interno/contrato/<contrato_id>/sigue-en-el-proveedor")
def interno_sigue_en_el_proveedor(contrato_id: str):
    """Si el servicio de un contrato SIGUE en el proveedor (11/12/2026). SOLO
    LEE, y devuelve el veredicto, no filas: lo usa la plataforma antes de
    anular un contrato cuyo servicio alguien borro a mano en el proveedor."""
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    cuerpo = request.get_json(silent=True) or {}
    if not isinstance(cuerpo, dict):
        return jsonify({"error": "El cuerpo tiene que ser un objeto JSON."}), 400
    sobra = sorted(set(cuerpo) - {"datos", "id_servicio"})
    if sobra:
        return jsonify({"error": f"esta ruta solo acepta ['datos', 'id_servicio']. "
                                 f"No acepta {sobra}."}), 400
    datos, error = _datos_del_alta(cuerpo)
    if error:
        return error
    try:
        config = _config_de(tenant)
    except Exception as e:                                    # noqa: BLE001
        return fallo(500, "config_no_cargada", "No se pudo cargar la configuracion.",
                     componente="interno", e=e)
    resultado = alta_de_cliente.sigue_en_el_proveedor(
        config, tenant, datos=datos, id_servicio=cuerpo.get("id_servicio"))
    codigos = {alta_de_cliente.EXISTE: 200, alta_de_cliente.NO_EXISTE: 200,
               alta_de_cliente.DATOS_INVALIDOS: 400,
               alta_de_cliente.NO_SE_PUDO_COMPROBAR: 503}
    return jsonify(resultado.como_dict()), codigos.get(resultado.estado, 409)


#  EL CONTRATO DEL PROVEEDOR (26/11/2026): el cliente firma el contrato del
#  proveedor. Ver nucleo/seguimiento/contrato_del_proveedor.py.
_CODIGOS_DEL_CONTRATO = {
    contrato_del_proveedor.PREPARADO: 200, contrato_del_proveedor.LISTO: 200,
    contrato_del_proveedor.SUBIDO: 200,
    contrato_del_proveedor.NO_SE_SABE: 202, contrato_del_proveedor.EN_CURSO: 202,
    contrato_del_proveedor.DATOS_INVALIDOS: 400,
    contrato_del_proveedor.NO_SE_PUDO_COMPROBAR: 502,
}


def _cuerpo_de(permitidos: set):
    """`(tenant, cuerpo, None)` o `(None, None, respuesta de error)`."""
    tenant = request.args.get("tenant")
    if not tenant:
        return None, None, (jsonify({"error": "Falta el parametro 'tenant'."}), 400)
    cuerpo = request.get_json(silent=True) or {}
    if not isinstance(cuerpo, dict):
        return None, None, (jsonify({"error": "El cuerpo tiene que ser un objeto JSON."}), 400)
    sobra = sorted(set(cuerpo) - permitidos)
    if sobra:
        return None, None, (jsonify({"error": f"esta ruta solo acepta {sorted(permitidos)}. "
                                              f"No acepta {sobra}."}), 400)
    return tenant, cuerpo, None


@app.post("/interno/contrato/<contrato_id>/preparar-contrato-proveedor")
def interno_preparar_contrato_del_proveedor(contrato_id: str):
    """
    Guarda el contrato del proveedor de la instalacion de un contrato, sin
    firma y con los documentos. ESCRIBE: puerta HUMANA de quien confirmo el
    contrato, `origen` armado aca con el contrato y el numero de pedido (base
    de la clave idempotente), y solo si la instalacion es de ESE contrato.
    """
    tenant, cuerpo, error = _cuerpo_de({"actor", "datos", "intento", "id_servicio",
                                        "archivos", "ronda"})
    if error:
        return error
    actor = str(cuerpo.get("actor") or "").strip()
    if not actor:
        return jsonify({"error": "Falta 'actor': la puerta humana necesita saber "
                                 "quien confirmo el contrato."}), 400
    intento = cuerpo.get("intento", 1)
    if (isinstance(intento, bool) or not isinstance(intento, int)
            or not 1 <= intento <= _PEDIDOS_POR_CONTRATO):
        return jsonify({"error": f"'intento' es un numero de 1 a "
                                 f"{_PEDIDOS_POR_CONTRATO}."}), 400
    #  LA RONDA (11/12/2026): gestion reinicia los intentos despues de mirar en
    #  el proveedor, y cada ronda es otra serie de claves. Con tope: el numero
    #  lo pone quien llama, y sin tope fabricaria claves sin fin.
    ronda = cuerpo.get("ronda", 1)
    if isinstance(ronda, bool) or not isinstance(ronda, int) or not 1 <= ronda <= _RONDAS_POR_CONTRATO:
        return jsonify({"error": f"'ronda' es un numero de 1 a {_RONDAS_POR_CONTRATO}."}), 400
    serie = f"{intento}" if ronda == 1 else f"r{ronda}:{intento}"
    datos, error = _datos_del_alta(cuerpo)
    if error:
        return error
    try:
        config = _config_de(tenant)
    except Exception as e:                                    # noqa: BLE001
        return fallo(500, "config_no_cargada", "No se pudo cargar la configuracion.",
                     componente="interno", e=e)
    resultado = contrato_del_proveedor.preparar(
        config, tenant, actor=actor, datos=datos, id_servicio=cuerpo.get("id_servicio"),
        archivos=cuerpo.get("archivos"),
        origen=f"contrato_del_proveedor:{contrato_id}:{serie}")
    return (jsonify(resultado.como_dict()),
            _CODIGOS_DEL_CONTRATO.get(resultado.estado, 409))


@app.post("/interno/contrato/<contrato_id>/subir-fotos-del-trabajo")
def interno_subir_fotos_del_trabajo(contrato_id: str):
    """
    Sube las fotos del trabajo a los archivos del cliente en el proveedor, al
    finalizar (26/11/2026). ESCRIBE: puerta HUMANA de quien finalizo, `origen`
    armado aca, y solo si la instalacion es de ESE contrato y el usuario es
    el suyo. Ver contrato_del_proveedor.subir_fotos.
    """
    tenant, cuerpo, error = _cuerpo_de({"actor", "datos", "intento", "id_servicio",
                                        "usuario", "archivos"})
    if error:
        return error
    actor = str(cuerpo.get("actor") or "").strip()
    if not actor:
        return jsonify({"error": "Falta 'actor': quien finalizo el trabajo."}), 400
    intento = cuerpo.get("intento", 1)
    if (isinstance(intento, bool) or not isinstance(intento, int)
            or not 1 <= intento <= _PEDIDOS_POR_CONTRATO):
        return jsonify({"error": f"'intento' es un numero de 1 a "
                                 f"{_PEDIDOS_POR_CONTRATO}."}), 400
    datos, error = _datos_del_alta(cuerpo)
    if error:
        return error
    try:
        config = _config_de(tenant)
    except Exception as e:                                    # noqa: BLE001
        return fallo(500, "config_no_cargada", "No se pudo cargar la configuracion.",
                     componente="interno", e=e)
    resultado = contrato_del_proveedor.subir_fotos(
        config, tenant, actor=actor, datos=datos, id_servicio=cuerpo.get("id_servicio"),
        usuario=cuerpo.get("usuario"), archivos=cuerpo.get("archivos"),
        origen=f"fotos_del_trabajo:{contrato_id}:{intento}")
    return (jsonify(resultado.como_dict()),
            _CODIGOS_DEL_CONTRATO.get(resultado.estado, 409))


@app.post("/interno/contrato/<contrato_id>/enlace-de-firma")
def interno_enlace_de_firma(contrato_id: str):
    """
    El enlace para que el cliente firme el contrato del proveedor. Entra al
    portal del cliente SIN clave: esta ruta no lo guarda ni lo registra, y la
    respuesta va directo al telefono del tecnico. Solo lee.
    """
    tenant, cuerpo, error = _cuerpo_de({"usuario", "id_servicio", "datos"})
    if error:
        return error
    datos, error = _datos_del_alta(cuerpo)
    if error:
        return error
    try:
        config = _config_de(tenant)
    except Exception as e:                                    # noqa: BLE001
        return fallo(500, "config_no_cargada", "No se pudo cargar la configuracion.",
                     componente="interno", e=e)
    resultado = contrato_del_proveedor.enlace(
        config, tenant, usuario=cuerpo.get("usuario"), id_servicio=cuerpo.get("id_servicio"),
        datos=datos)
    return (jsonify(resultado.como_dict()),
            _CODIGOS_DEL_CONTRATO.get(resultado.estado, 409))


@app.post("/interno/contrato/<contrato_id>/firma-en-el-proveedor")
def interno_firma_en_el_proveedor(contrato_id: str):
    """Si el contrato del proveedor ya tiene la firma del cliente. Si/no.
    Solo lee."""
    tenant, cuerpo, error = _cuerpo_de({"contrato_id"})
    if error:
        return error
    try:
        config = _config_de(tenant)
    except Exception as e:                                    # noqa: BLE001
        return fallo(500, "config_no_cargada", "No se pudo cargar la configuracion.",
                     componente="interno", e=e)
    resultado = contrato_del_proveedor.firmado(config, tenant,
                                               contrato_id=cuerpo.get("contrato_id"))
    return (jsonify(resultado.como_dict()),
            _CODIGOS_DEL_CONTRATO.get(resultado.estado, 409))


@app.post("/interno/contrato/<contrato_id>/comprobar-cliente")
def interno_comprobar_cliente_del_contrato(contrato_id: str):
    """
    Como quedo un alta que ya se pidio. SOLO LEE: no crea ni reintenta nada.

    Es para el contrato que quedo «en curso»: el proveedor crea en segundo
    plano y lo que confirma es encontrar al cliente por su IP.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    cuerpo = request.get_json(silent=True) or {}
    if not isinstance(cuerpo, dict):
        return jsonify({"error": "El cuerpo tiene que ser un objeto JSON."}), 400
    sobra = sorted(set(cuerpo) - {"datos", "tarea"})
    if sobra:
        return jsonify({"error": f"esta ruta solo acepta ['datos', 'tarea']. "
                                 f"No acepta {sobra}."}), 400
    datos, error = _datos_del_alta(cuerpo)
    if error:
        return error
    try:
        config = _config_de(tenant)
    except Exception as e:                                    # noqa: BLE001
        return fallo(500, "config_no_cargada", "No se pudo cargar la configuracion.",
                     componente="interno", e=e)
    resultado = alta_de_cliente.comprobar(config, tenant, datos=datos,
                                          tarea=str(cuerpo.get("tarea") or ""))
    return (jsonify(resultado.como_dict()),
            _CODIGOS_DEL_ALTA.get(resultado.estado, 409))


# =============================================================================
#  AUTORIZAR LA ONU DE UNA INSTALACION  --  26/11/2026
# =============================================================================
#  Ver nucleo/seguimiento/activar_onu.py. Tres rutas: dos solo leen (buscar y
#  comprobar) y una escribe por la puerta HUMANA (la pide un tecnico en la
#  casa). Como se llama cada campo del proveedor NO se acepta desde afuera.

_CODIGOS_DE_LA_ONU = {
    activar_onu.ACTIVADA: 200,
    activar_onu.YA_ESTABA: 200,
    activar_onu.EN_CURSO: 202,
    activar_onu.DATOS_INVALIDOS: 400,
    activar_onu.FALLO: 502,
}

#: Cuantos pedidos admite una misma orden (cada numero es otra clave).
_PEDIDOS_DE_ONU_POR_ORDEN = 20

#: Lo unico que acepta un pedido de autorizacion.
_DATOS_DE_LA_ONU = {"serial", "zona", "vlan", "nombre", "direccion",
                    #  27/11/2026: el ancho de banda del plan del contrato.
                    "perfil_bajada", "perfil_subida"}


def _cuerpo_de_la_onu(permitidos: set):
    """`(tenant, cuerpo, None)` o `(None, None, respuesta de error)`."""
    tenant = request.args.get("tenant")
    if not tenant:
        return None, None, (jsonify({"error": "Falta el parametro 'tenant'."}), 400)
    cuerpo = request.get_json(silent=True) or {}
    if not isinstance(cuerpo, dict):
        return None, None, (jsonify({"error": "El cuerpo tiene que ser un objeto JSON."}), 400)
    sobra = sorted(set(cuerpo) - permitidos)
    if sobra:
        return None, None, (jsonify({"error": f"esta ruta solo acepta {sorted(permitidos)}. "
                                              f"No acepta {sobra}."}), 400)
    return tenant, cuerpo, None


@app.post("/interno/censo/precintos")
def interno_censo_de_precintos():
    """SOLO LEE: de quien es cada precinto de una caja llena, y si su puerto se
    puede ocupar (02/12/2026). Cuerpo: {caja, precintos: [...]}. Decide el
    codigo (`nucleo/seguimiento/censo_de_caja.py`); de cada cliente sale su id,
    su estado y su nombre (este solo para la oficina, 03/12/2026), nunca su
    ficha."""
    from nucleo.seguimiento import censo_de_caja

    tenant, cuerpo, error = _cuerpo_de_la_onu({"caja", "precintos"})
    if error:
        return error
    try:
        config = _config_de(tenant)
    except Exception as e:                                    # noqa: BLE001
        return fallo(500, "config_no_cargada", "No se pudo cargar la configuracion.",
                     componente="interno", e=e)
    #  CON UNA CONFIG DEGRADADA NO HAY CENSO (auditoria de frontera,
    #  02/12/2026). Si la oficina apago el censo vaciando los estados, un
    #  motor sin base caeria al YAML de la imagen --que trae [Cancelado]-- y lo
    #  reencenderia: un veredicto «libre» que manda a desconectar un cable no
    #  sale de una copia de respaldo. Mismo marcador que `api.py` ya usa para
    #  no omitir la banda.
    if getattr(config, "_origen", "base") != "base":
        registrar("censo_de_caja", "config degradada: el censo no corre", tenant=tenant,
                  origen=getattr(config, "_origen", "?"))
        return jsonify({"disponible": False, "precintos": []}), 200
    try:
        return jsonify(censo_de_caja.censar(config, tenant, cuerpo.get("caja"),
                                            cuerpo.get("precintos"))), 200
    except censo_de_caja.CensoInvalido as e:
        return jsonify({"error": str(e)}), 400


def _censo_json(config) -> dict:
    from nucleo.seguimiento import censo_de_caja

    c = config.censo_de_caja
    return {"estados_que_liberan": list(c.estados_que_liberan),
            "cajas_sin_dato": list(c.cajas_sin_dato),
            #  El PON y la direccion (03/12/2026).
            "estados_con_onu": list(c.estados_con_onu),
            "umbral_de_direccion": c.umbral_de_direccion,
            "tiene_el_pon": censo_de_caja.herramienta_de_pon(config) is not None,
            #  Si la empresa tiene como buscar un precinto: sin eso, la lista
            #  de estados no alcanza y la app no ofrece el censo.
            "tiene_la_busqueda": censo_de_caja.herramienta(config) is not None,
            "disponible": censo_de_caja.disponible(config)}


@app.route("/interno/censo/configuracion", methods=["GET", "PUT"])
def interno_censo_configuracion():
    """La configuracion del censo de caja, para la pantalla de la oficina
    (02/12/2026). La empresa la pone el backend desde la org del usuario, no
    el navegador. PUT: {estados_que_liberan?: [...], cajas_sin_dato?: [...]}."""
    from nucleo.config.editor import CENSO_DE_CAJA

    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    if request.method == "GET":
        try:
            return jsonify(_censo_json(_config_de(tenant))), 200
        except Exception as e:                                # noqa: BLE001
            return fallo(500, "config_no_cargada", "No se pudo cargar la configuracion.",
                         componente="interno", e=e)
    cuerpo = request.get_json(silent=True) or {}
    if not isinstance(cuerpo, dict):
        return jsonify({"error": "El cuerpo tiene que ser un objeto JSON."}), 400
    valores = {k: cuerpo[k] for k in CENSO_DE_CAJA if k in cuerpo}
    if not valores:
        return jsonify({"error": "No llegó nada que guardar."}), 400
    try:
        config = editor.guardar_censo_de_caja(tenant, valores)
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo guardar.")}), 400
    except Exception as e:
        return _error_al_guardar(e)
    olvidar_config(tenant)
    return jsonify(_censo_json(config)), 200


@app.post("/interno/onu/buscar")
def interno_buscar_onu():
    """SOLO LEE: si la ONU de ese serial espera autorizacion, en que puerto, y
    las zonas de la red para que el tecnico elija. No escribe nada."""
    tenant, cuerpo, error = _cuerpo_de_la_onu({"serial"})
    if error:
        return error
    try:
        config = _config_de(tenant)
    except Exception as e:                                    # noqa: BLE001
        return fallo(500, "config_no_cargada", "No se pudo cargar la configuracion.",
                     componente="interno", e=e)
    r = activar_onu.buscar(config, tenant, cuerpo.get("serial"))
    if r.get("estado") == "esperando":
        r["zonas"] = activar_onu.zonas(config, tenant)
    return jsonify(r), 200


@app.post("/interno/orden/<orden_id>/activar-onu")
def interno_activar_onu_de_orden(orden_id: str):
    """
    Autoriza la ONU de una instalacion, pedida por el tecnico en la casa.

    RUTA PROPIA y no `/interno/herramienta/<nombre>`: esa es la puerta
    AUTONOMA, y aca decidio una persona. El `origen` (base de la clave
    idempotente) lo arma el motor con la orden y el numero de pedido.
    """
    tenant, cuerpo, error = _cuerpo_de_la_onu({"actor", "datos", "intento"})
    if error:
        return error
    actor = str(cuerpo.get("actor") or "").strip()
    if not actor:
        return jsonify({"error": "Falta 'actor': la puerta humana necesita saber quien "
                                 "lo pidio."}), 400
    intento = cuerpo.get("intento", 1)
    if (isinstance(intento, bool) or not isinstance(intento, int)
            or not 1 <= intento <= _PEDIDOS_DE_ONU_POR_ORDEN):
        return jsonify({"error": f"'intento' es un numero de 1 a "
                                 f"{_PEDIDOS_DE_ONU_POR_ORDEN}."}), 400
    datos = cuerpo.get("datos")
    if not isinstance(datos, dict):
        return jsonify({"error": "Falta 'datos'."}), 400
    sobra = sorted(set(datos) - _DATOS_DE_LA_ONU)
    if sobra:
        return jsonify({"error": f"una autorizacion no acepta {sobra}: como se llama cada "
                                 f"dato en el proveedor lo dice la configuracion."}), 400
    try:
        config = _config_de(tenant)
    except Exception as e:                                    # noqa: BLE001
        return fallo(500, "config_no_cargada", "No se pudo cargar la configuracion.",
                     componente="interno", e=e)
    resultado = activar_onu.activar(config, tenant, actor=actor, datos=datos,
                                    origen=f"activar_onu:{orden_id}:{intento}")
    return jsonify(resultado.como_dict()), _CODIGOS_DE_LA_ONU.get(resultado.estado, 409)


@app.post("/interno/onu/comprobar")
def interno_comprobar_onu():
    """Como quedo una autorizacion ya pedida. SOLO LEE."""
    tenant, cuerpo, error = _cuerpo_de_la_onu({"serial"})
    if error:
        return error
    try:
        config = _config_de(tenant)
    except Exception as e:                                    # noqa: BLE001
        return fallo(500, "config_no_cargada", "No se pudo cargar la configuracion.",
                     componente="interno", e=e)
    r = activar_onu.comprobar(config, tenant, cuerpo.get("serial"))
    return jsonify(r.como_dict()), 200


@app.post("/interno/orden/<orden_id>/cerrar-ticket")
def interno_cerrar_ticket_de_orden(orden_id: str):
    """
    Cierra en el ISP el ticket de una orden de campo que una persona VALIDO.

    Ruta propia por el mismo motivo que `/interno/propuesta/<id>/cerrar-caso`:
    la puerta humana se abre con UNA evidencia concreta -- la orden validada --
    y no desde la ruta generica, donde cualquier actor inventado entraria. Ver
    nucleo/seguimiento/cierre_por_validacion.py.

    El contrato es angosto: el ticket, el texto que queda escrito y QUIEN
    valido. El estado de cierre no se acepta: lo fija la herramienta.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    cuerpo = request.get_json(silent=True) or {}
    if not isinstance(cuerpo, dict):
        return jsonify({"error": "El cuerpo tiene que ser un objeto JSON."}), 400
    permitidos = {"ticket", "texto", "actor"}
    sobra = sorted(set(cuerpo) - permitidos)
    if sobra:
        return jsonify({
            "error": f"esta ruta solo acepta {sorted(permitidos)}. No acepta "
                     f"{sobra}: el estado de cierre lo fija la herramienta."}), 400
    try:
        config = _config_de(tenant)
    except Exception as e:                                    # noqa: BLE001
        return fallo(500, "config_no_cargada", "No se pudo cargar la configuracion.",
                     componente="interno", e=e)
    resultado = cierre_por_validacion.cerrar_ticket_de_orden(
        config, tenant, orden_id=orden_id,
        ticket=str(cuerpo.get("ticket") or ""),
        texto=str(cuerpo.get("texto") or ""),
        actor=str(cuerpo.get("actor") or ""))
    #  409 y no 500 cuando no se cerro: la peticion estaba bien y el sistema
    #  decidio no ejecutarla. 502 solo si el ISP fallo de verdad.
    if resultado.cerrado:
        codigo_http = 200
    elif resultado.codigo == cierre_por_validacion.FALLO:
        codigo_http = 502
    else:
        codigo_http = 409
    return jsonify(resultado.como_dict()), codigo_http


@app.post("/interno/orden/<orden_id>/cerrar-ticket-supervisor")
def interno_cerrar_ticket_por_el_supervisor(orden_id: str):
    """
    El Supervisor cierra SOLO el ticket de una orden que su revision dio por
    buena (30/10/2026). Por la puerta AUTONOMA: interruptor, techo, Autonomia 2
    con B-7 y la autorizacion de la herramienta. Ver
    nucleo/seguimiento/cierre_por_validacion.py::cerrar_ticket_por_el_supervisor.

    No acepta `actor`: quien cierra es el Supervisor, y eso no lo elige quien
    llama. Una persona que valida usa la ruta de arriba.

    `revision` ES OBLIGATORIA  --  auditoria de frontera, 31/10/2026 (H1)
    --------------------------------------------------------------------
    La premisa de la exencion que abre esta ruta es "el Supervisor reviso esta
    orden punto por punto". Esa revision corre en el CRM, del otro lado de un
    HTTP: aca NO se puede comprobar, y hasta el 31/10 tampoco se pedia nada que
    la nombrara. El motor cerraba el ticket que le dijeran por la sola palabra
    de quien llamaba.

    Exigirla no PRUEBA la revision --nada de este lado puede-- y conviene
    decirlo con todas las letras en vez de fingir lo contrario. Lo que si hace
    es que la auditoria pueda contestar "que revision autorizo este cierre",
    que antes no podia, y que un servicio que no tenga una no entre por
    descuido. La garantia de verdad sigue siendo el token de servicio y que
    este es el unico llamador.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    cuerpo = request.get_json(silent=True) or {}
    if not isinstance(cuerpo, dict):
        return jsonify({"error": "El cuerpo tiene que ser un objeto JSON."}), 400
    permitidos = {"ticket", "texto", "revision"}
    sobra = sorted(set(cuerpo) - permitidos)
    if sobra:
        return jsonify({
            "error": f"esta ruta solo acepta {sorted(permitidos)}. No acepta "
                     f"{sobra}: quien cierra es el Supervisor y el estado lo fija "
                     f"la herramienta."}), 400
    revision = str(cuerpo.get("revision") or "").strip()
    if not revision:
        return jsonify({
            "codigo": "SIN_REVISION", "cerrado": False, "referencia": "",
            "motivo": "esta ruta cierra lo que el Supervisor reviso: hace falta "
                      "'revision' (la orden, su vuelta y el veredicto). Sin eso "
                      "no hay nada que la auditoria pueda mirar despues."}), 400
    try:
        config = _config_de(tenant)
    except Exception as e:                                    # noqa: BLE001
        return fallo(500, "config_no_cargada", "No se pudo cargar la configuracion.",
                     componente="interno", e=e)
    resultado = cierre_por_validacion.cerrar_ticket_por_el_supervisor(
        config, tenant, orden_id=orden_id,
        ticket=str(cuerpo.get("ticket") or ""),
        texto=str(cuerpo.get("texto") or ""),
        revision=revision)
    if resultado.cerrado:
        codigo_http = 200
    elif resultado.codigo == cierre_por_validacion.FALLO:
        codigo_http = 502
    else:
        codigo_http = 409
    return jsonify(resultado.como_dict()), codigo_http


@app.post("/interno/orden/<orden_id>/anotar-en-el-ticket")
def interno_anotar_en_el_ticket(orden_id: str):
    """
    Escribe en el ticket del ISP lo que paso en campo, SIN cerrarlo (06/11/2026).

    Dos momentos, los dos por la puerta AUTONOMA con la exencion
    'nota_de_campo_en_el_ticket': el reporte que manda el tecnico, y la
    devolucion cuando el Supervisor lo manda a rehacer. El cierre es la otra
    ruta, con su propia exencion.

    POR QUE 'vuelta' ES OBLIGATORIA
    -------------------------------
    Entra en la clave idempotente. Un reporte, una devolucion y el reporte
    siguiente son TRES escrituras legitimas sobre el mismo ticket; con la
    orden sola como clave, la segunda y la tercera se descartarian en silencio
    y el ticket se quedaria con el primer reporte para siempre. Ver
    nucleo/seguimiento/nota_en_el_ticket.py.

    NO ACEPTA EL ESTADO. Lo fija la herramienta ('ticket-estado: 2', En
    Progreso). Si quien llama pudiera elegirlo, esta ruta seria un cierre sin
    la exencion del cierre.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    cuerpo = request.get_json(silent=True) or {}
    if not isinstance(cuerpo, dict):
        return jsonify({"error": "El cuerpo tiene que ser un objeto JSON."}), 400
    #  "fotos" ENTRA, y sigue siendo lista blanca: lo que no esta aca se
    #  rechaza con 400 en vez de viajar. Lo que cada foto puede ser
    #  --tipo, peso, cuantas-- lo acota `nota_en_el_ticket`, que es donde
    #  vive el tope y donde se puede probar sin levantar Flask.
    permitidos = {"ticket", "texto", "momento", "vuelta", "actor",
                  "fotos"}
    sobra = sorted(set(cuerpo) - permitidos)
    if sobra:
        return jsonify({
            "error": f"esta ruta solo acepta {sorted(permitidos)}. No acepta "
                     f"{sobra}: el estado del ticket lo fija la herramienta, y "
                     f"elegirlo aca convertiria una nota en un cierre."}), 400
    try:
        config = _config_de(tenant)
    except Exception as e:                                    # noqa: BLE001
        return fallo(500, "config_no_cargada", "No se pudo cargar la configuracion.",
                     componente="interno", e=e)
    resultado = nota_en_el_ticket.anotar(
        config, tenant, orden_id=orden_id,
        ticket=str(cuerpo.get("ticket") or ""),
        texto=str(cuerpo.get("texto") or ""),
        momento=str(cuerpo.get("momento") or ""),
        vuelta=cuerpo.get("vuelta"),
        actor=str(cuerpo.get("actor") or ""),
        fotos=cuerpo.get("fotos"))
    if resultado.anotada:
        codigo_http = 200
    elif resultado.codigo == nota_en_el_ticket.FALLO:
        codigo_http = 502
    elif resultado.codigo in (nota_en_el_ticket.FALTAN_DATOS,
                              nota_en_el_ticket.MOMENTO_DESCONOCIDO,
                              nota_en_el_ticket.VUELTA_INVALIDA):
        #  400 y no 409: lo que llego esta mal formado, y quien llama lo puede
        #  corregir. Un 409 invitaria a reintentar lo mismo.
        codigo_http = 400
    else:
        codigo_http = 409
    return jsonify(resultado.como_dict()), codigo_http


@app.get("/interno/red/ip-libre")
def interno_red_ip_libre():
    """Si ningun cliente del proveedor tiene esa IP, preguntado AHORA.

        GET /interno/red/ip-libre?tenant=<slug>&ip=<a.b.c.d>
        200 {"libre": true|false}   502 si no se pudo preguntar

    La foto de ocupacion (`ips-libres`) envejece: el 26/11/2026 la primera IP
    libre segun la foto de la noche anterior se la habian dado a un cliente esa
    tarde. Quien asigna la IP de un contrato pregunta aca antes. Devuelve solo
    si/no: ni quien la tiene ni ningun dato de esa ficha.
    """
    import ipaddress

    from nucleo.seguimiento import alta_de_cliente as alta

    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    crudo = (request.args.get("ip") or "").strip()
    try:
        ip = str(ipaddress.IPv4Address(crudo))
    except ValueError:
        return jsonify({"error": "'ip' tiene que ser una direccion IPv4."}), 400
    try:
        config = _config_de(tenant)
        return jsonify({"libre": alta.ip_libre_en_el_proveedor(config, tenant, ip)})
    except Exception as e:                                    # noqa: BLE001
        registrar("red", "no se pudo preguntar si la IP esta libre", tenant=tenant, error=e)
        return jsonify({"error": "no se pudo preguntar al proveedor"}), 502


@app.get("/interno/red/ips-libres")
def interno_red_ips_libres():
    """Que direcciones IP puede ofrecerle la pantalla al tecnico, en una zona.

        GET /interno/red/ips-libres?tenant=<slug>&zona=<id>[&cuantas=20]

    LA ZONA DICE DE QUE PREFIJOS, LA OCUPACION SE CUENTA SOBRE TODOS
    ---------------------------------------------------------------
    Las dos cosas a la vez, y la segunda se aprendio midiendo (14/11/2026): en
    produccion un mismo /24 tenia 42 clientes en una zona y 211 en otra --el
    mismo servidor con distinto dia de corte de factura-- asi que contar solo
    los de la zona elegida daba 212 libres donde habia una.

    FALLA CERRADO, Y ESTO ES LO QUE MAS IMPORTA DE ESTA RUTA. Sin ocupacion
    sincronizada, con una lectura incompleta, o sin pool declarado para esa
    zona, devuelve CERO direcciones y dice por que. No saber que esta tomado NO
    es que todo este libre: ofrecer una direccion a partir de un dato que falta
    es como dos clientes terminan con la misma IP.

    LO QUE NO PUEDE PROMETER, y quien lo muestre tiene que repetirlo con estas
    palabras: una direccion libre aca es una que NINGUN CLIENTE tiene. Los
    equipos de red --antenas, switches, cajas-- no son clientes, no estan en el
    listado del proveedor y esta resta no los ve.
    """
    from nucleo.herramientas import ocupacion_ip as oip

    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    zona_cruda = (request.args.get("zona") or "").strip()
    if not zona_cruda:
        return jsonify({"error": "Falta el parametro 'zona'."}), 400
    try:
        zona = int(zona_cruda)
    except ValueError:
        return jsonify({"error": "'zona' es el id numerico del catalogo."}), 400
    try:
        cuantas = max(1, min(int(request.args.get("cuantas") or 20), 200))
    except ValueError:
        cuantas = 20

    def _nada(motivo: str, detalle: str = ""):
        #  200 y no 4xx: no es un error de quien pregunta. Es una respuesta
        #  legitima --"no hay nada que ofrecer, y por esto"-- y la pantalla
        #  tiene que poder mostrar el motivo en vez de un fallo.
        cuerpo = {"libres": [], "motivo": motivo, "zona": zona}
        if detalle:
            cuerpo["detalle"] = detalle
        return jsonify(cuerpo), 200

    try:
        config = _config_de(tenant)
    except Exception as e:                                    # noqa: BLE001
        registrar("red", "no se pudo leer la config para las ips libres",
                  tenant=tenant, error=e)
        return _nada("no se pudo leer la configuracion")

    if not getattr(config, "ocupacion_ip", None):
        return _nada("la ocupacion de IP no se ha sincronizado nunca")
    if not getattr(config, "ocupacion_ip_completa", False):
        return _nada("la ultima lectura de ocupacion quedo incompleta")

    pool = next((p for p in (config.pools_de_ip or [])
                 if int(getattr(p, "zona_id", -1)) == zona), None)
    if pool is None:
        return _nada("esta zona no tiene pool declarado")
    if not (pool.prefijos or []):
        return _nada("el pool de esta zona no tiene ningun prefijo")

    libres: list[str] = []
    #  SE RECORREN LOS PREFIJOS EN EL ORDEN DECLARADO y se corta al llegar a
    #  `cuantas`: el primero de la lista es el que la empresa quiere llenar
    #  primero, y repartir entre varios dejaria todos a medias.
    #  LAS IP MAL ESCRITAS EN EL PROVEEDOR, si la empresa lo encendio: la
    #  direccion que podria ser la de ese cliente no se ofrece
    #  (`ocupacion_ip.sombra_de_mal_escritas`).
    sombra = (oip.sombra_de_mal_escritas(config.ocupacion_ip)
              if getattr(config, "contar_ip_mal_escritas", False) else None)
    for pref in pool.prefijos:
        if len(libres) >= cuantas:
            break
        ocupados = oip.tomadas_en(pref, config.ocupacion_ip, sombra)
        libres.extend(oip.libres_de(pref, ocupados, cuantas - len(libres)))

    return jsonify({
        "libres": libres,
        "zona": zona,
        "zona_nombre": pool.zona_nombre or "",
        "prefijos": list(pool.prefijos or []),
        "actualizado_en": getattr(config, "ocupacion_ip_actualizado_en", None),
        #  Va en la respuesta y no solo en la documentacion: el aviso tiene que
        #  llegar a la pantalla que muestra la lista, no quedarse aca.
        "advertencia": ("Ninguna de estas la tiene un CLIENTE. Los equipos de "
                        "red no estan en el listado del proveedor, asi que una "
                        "direccion que tenga una antena aparece libre."),
    }), 200


@app.get("/interno/vision/evidencias-habilitada")
def interno_vision_evidencias_habilitada():
    """Si esta empresa tiene habilitado que se miren sus fotos de evidencia.

    EXISTE PARA QUE EL CONSENTIMIENTO SE PREGUNTE ANTES DE MOVER LOS BYTES
    (revisor de PII, 31/10/2026). La ruta de abajo tambien lo comprueba --ahi
    vive el control y sigue estando-- pero para cuando contesta, la foto ya
    salio del servicio que es su dueño. El interruptor ES la capa de
    consentimiento: tiene que poder consultarse sin mandar nada.

    Si la config no se puede leer contesta 'false'. No poder comprobarlo no
    es permiso, y quien llama falla cerrado del otro lado tambien.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    #  Sin 'proposito' vale el de campo: es el unico que existia cuando esta
    #  ruta nacio y hay un llamador desplegado que no lo manda.
    proposito = (request.args.get("proposito") or "evidencia_campo").strip()
    bandera = vision.bandera_de(proposito)
    if not bandera:
        #  Un proposito que el codigo no declara no habilita nada. Falla
        #  cerrado, como el resto de este camino.
        return jsonify({"habilitada": False, "motivo": "proposito desconocido"}), 200
    try:
        config = _config_de(tenant)
    except Exception as e:                                    # noqa: BLE001
        registrar("vision", "no se pudo leer la config para el interruptor",
                  tenant=tenant, error=e)
        return jsonify({"habilitada": False}), 200
    return jsonify({"habilitada": bool(getattr(config, bandera, False))}), 200


@app.post("/interno/vision/analizar-evidencia")
def interno_analizar_evidencia():
    """
    Mira la foto que un tecnico subio como evidencia de una orden de campo.

    POR QUE EL MOTOR Y NO EL CRM  --  31/10/2026
    --------------------------------------------
    Mismo reparto que '/interno/supervisor/chat': la credencial del proveedor
    esta SOLO aca, igual que la de WispHub y la de SmartOLT, y copiarla al CRM
    seria tener dos servicios con la misma clave. El CRM manda los bytes y
    recibe texto; no sabe a quien se le pregunto.

    LAS CUATRO GARANTIAS QUE REUSA, y por eso esto no es un atajo:
      - el interruptor por empresa ('vision_evidencias_campo'), que es PROPIO
        y no el de WhatsApp: no es el mismo consentimiento
      - el tope de gasto del tenant, consultado ANTES de pagarle a nadie
      - los topes de 'vision' (8 MB, JPEG/PNG, 30 s, 1200 caracteres) y la
        redaccion del texto que vuelve
      - el evento de consumo VISION, para que estas fotos aparezcan en
        /consumo junto a las del chat y no en una factura que nadie mira

    EL CUERPO: multipart con el archivo en 'imagen', y 'pie' opcional -- lo
    que esa foto TENIA que mostrar, que sale de las instrucciones del
    requisito en la plantilla del tenant. No se acepta ni el modelo ni la
    instruccion: los fija este lado.

    NUNCA 500 POR UNA FOTO: si el proveedor falla, vuelve 200 con
    estado='error' y el motivo por tipo. Quien llama tiene que poder
    distinguir "no se pudo mirar" de "la peticion estaba mal".
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    archivo = request.files.get("imagen")
    if archivo is None:
        return jsonify({"error": "Falta el archivo 'imagen' (multipart)."}), 400
    contenido = archivo.read() or b""
    pie = str(request.form.get("pie") or "")
    #  QUE SE LE PIDE AL MODELO Y QUE INTERRUPTOR MANDA salen los dos del
    #  proposito (02/11/2026, vision.PROPOSITOS). Antes estaban fijos en el
    #  caso de campo; el asistente interno es otro consentimiento y otra
    #  instruccion, y una ruta por cada uno habria sido tres copias de las
    #  mismas cuatro garantias.
    #
    #  Sin 'proposito' vale el de campo: hay un llamador desplegado que no lo
    #  manda, y cambiarle el default lo habria roto en silencio.
    proposito = str(request.form.get("proposito") or "evidencia_campo").strip()
    bandera = vision.bandera_de(proposito)
    if not bandera:
        return jsonify({"estado": "apagado", "texto": "", "error": "",
                        "motivo": f"proposito desconocido: {proposito}"}), 200

    try:
        config = _config_de(tenant)
    except Exception as e:                                    # noqa: BLE001
        return fallo(500, "config_no_cargada", "No se pudo cargar la configuracion.",
                     componente="interno", e=e)

    #  EL INTERRUPTOR DE ESTE PROPOSITO, y falla CERRADO.
    if not getattr(config, bandera, False):
        return jsonify({"estado": "apagado", "texto": "", "error": "",
                        "motivo": "esta empresa no tiene habilitado que se "
                                  "miren estas fotos"}), 200

    #  EL TOPE DE GASTO, antes de pagar. El gate del turno (mas abajo, en el
    #  webhook) no cubre esta ruta: si no se consultara aca, el tope del
    #  tenant no incluiria las fotos de campo y la factura se dispararia por
    #  un camino que nadie esta mirando (auditoria del arquitecto, 31/10/2026).
    try:
        frenar = consumo.estado_del_gasto(config, tenant)["accion"] == "frenar"
    except Exception:                                         # noqa: BLE001
        #  Si no se puede saber, se sigue: mismo criterio que el turno. No
        #  dejar sin servicio por una consulta de estadisticas.
        frenar = False
    if frenar:
        registrar("vision", "tope alcanzado: no se analiza la evidencia",
                  tenant=tenant)
        return jsonify({"estado": "apagado", "texto": "", "error": "",
                        "motivo": "la empresa alcanzo su tope de gasto"}), 200

    #  SE RECODIFICA ANTES DE MANDARLA, y no es solo para que pese menos
    #  (revisor de PII, 31/10/2026, H3). El archivo de campo llega CRUDO del
    #  disco: a diferencia de la foto de WhatsApp, que ya paso por
    #  `media.preparar`, este nunca se recodifico, asi que puede llevar EXIF
    #  --GPS de la vivienda, modelo del telefono, hora exacta-- adentro de los
    #  bytes. `redactar()` mira el texto que vuelve, no la imagen que va.
    #  `comprimir_imagen` abre con Pillow y vuelve a guardar sin `exif=`, que
    #  es lo que lo tira.
    #
    #  NO ESTA MEDIDO que las fotos de hoy traigan GPS: la app recodifica en
    #  el telefono y probablemente ya lo pierda. Se hace igual porque es una
    #  linea, cuesta menos y la unica ruta de subida escribe lo que le manden.
    #  CALIDAD ELEGIBLE, PARA PODER MEDIRLA  --  06/11/2026
    #
    #  El usuario reporto fotos marcadas "no es lo que se pidio" que SI lo
    #  eran. Hipotesis a medir: la pantalla de un medidor, recomprimida dos
    #  veces, deja de ser legible para el modelo. Sin estos dos parametros no
    #  hay forma de comparar la misma foto con y sin degradar, y la hipotesis
    #  se queda en opinion.
    #
    #  Vacios = los de siempre: esta ruta se comporta igual que antes mientras
    #  nadie los mande. Si la medicion confirma, esta es tambien la palanca
    #  del arreglo -- subir la calidad SOLO para evidencias de campo, sin
    #  tocar lo que llega por WhatsApp.
    def _entero(nombre: str) -> int:
        try:
            return max(0, int(request.form.get(nombre) or 0))
        except (TypeError, ValueError):
            return 0

    try:
        listo, _mime = media.preparar(contenido, "image", "image/jpeg",
                                      lado=_entero("lado"),
                                      calidad=_entero("calidad"))
    except Exception:                                         # noqa: BLE001
        #  Si no se pudo recodificar NO se manda el original: el EXIF es
        #  justamente lo que esto viene a sacar.
        registrar("vision", "no se pudo preparar la evidencia", tenant=tenant)
        return jsonify({"estado": vision.ERROR, "texto": "",
                        "error": "no se pudo preparar la imagen", "modelo": "",
                        "segundos": 0, "tokens": 0, "motivo": ""}), 200

    modelo = getattr(getattr(config, "llm", None), "modelo_por_defecto", "")
    r = vision.analizar(listo, modelo, pie,
                        instruccion=vision.instruccion_de(proposito),
                        rotulo_del_pie=vision.PIE_DE_LA_PLANTILLA)

    #  TEXTO FIJO y conteos. Del contenido no va NADA al log -- ni que se vio
    #  ni lo que decia-- y la orden no se nombra: esta ruta no la conoce.
    registrar("vision", "evidencia de campo procesada", tenant=tenant,
              estado=r.estado, segundos=round(r.segundos, 1), tokens=r.tokens,
              caracteres=len(r.texto), error=r.error or None)

    if r.tokens:
        proveedor_v, modelo_v = consumo.partir_referencia(modelo)
        costo_v, tarifa_v = consumo.costo_de(config, modelo, r.tokens, 0)
        eventos_consumo.anotar_evento(
            tenant, eventos_consumo.VISION, proveedor_v, modelo_v,
            entrada=r.tokens, costo_usd=costo_v, hay_tarifa=tarifa_v,
            metadatos={"segundos": round(r.segundos, 1), "estado": r.estado,
                       "origen": "evidencia_campo"})

    return jsonify({"estado": r.estado, "texto": r.texto, "error": r.error,
                    "modelo": r.modelo, "segundos": round(r.segundos, 1),
                    "tokens": r.tokens, "motivo": "",
                    #  Lo mismo, ya rotulado para entrar a un turno. Lo arma
                    #  el motor y no quien llama: el rotulo le dice al modelo
                    #  que esto lo escribio otra IA mirando pixeles, y si lo
                    #  armara cada pantalla, una se lo olvidaria y el agente
                    #  repetiria la descripcion como un hecho comprobado.
                    "para_el_turno": vision.texto_para_el_agente(
                        r, pie, proposito=proposito)}), 200


@app.post("/interno/cotejo/reporte-contra-ticket")
def interno_cotejar_reporte():
    """
    ¿Lo que el tecnico reporto explica el ticket que origino la orden?

    El usuario, el 12/11/2026: «debe haber relacion entre el asunto, la
    descripcion del ticket y la respuesta del tecnico. No puede haber una
    respuesta correcta en un asunto que ni por ahi iba al caso.»

    POR QUE EL MOTOR Y NO EL CRM. Mismo reparto que
    '/interno/vision/analizar-evidencia': la credencial del proveedor vive
    SOLO aca. El CRM manda dos textos y recibe un veredicto; no sabe a quien
    se le pregunto.

    LAS CINCO GARANTIAS QUE REUSA, y por eso no es un atajo:
      - el interruptor de ESTA empresa ('cotejo_reporte_campo'), que es
        propio y no el de las fotos: mandar el texto que escribe el personal
        no es el mismo permiso que mandar la foto de una casa
      - el tope de gasto del tenant, consultado ANTES de pagarle a nadie
      - la redaccion del texto que vuelve, que la hace `cotejo.cotejar`
      - el evento de consumo, para que esto aparezca en /consumo y no en una
        factura que nadie mira
      - NUNCA 500: si algo falla vuelve 200 con veredicto 'no_se_sabe'. Quien
        llama tiene que poder distinguir «no se pudo juzgar» de «la peticion
        estaba mal», y un 500 obligaria al CRM a decidir que hacer con una
        excepcion -- que es justo donde se cuela un fail-open.

    NUNCA DEVUELVE 'si' POR UN ERROR. Apagado, sin tenant, sin tope, sin
    config: todos 'no_se_sabe'. La asimetria esta escrita en
    `nucleo/canales/cotejo.py`: un «no cuadra» de mas cuesta que alguien mire
    una orden; un «cuadra» de mas cuesta un cliente sin servicio.

    EL CUERPO: JSON con 'se_pidio' y 'que_hizo'. No se acepta el modelo ni la
    instruccion -- los fija este lado, igual que en vision.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400

    datos = request.get_json(silent=True) or {}
    se_pidio = str(datos.get("se_pidio") or "")
    que_hizo = str(datos.get("que_hizo") or "")

    def sin_juicio(motivo: str, apagado: bool = False):
        """La unica forma de contestar que no es un juicio del modelo.

        `apagado` SEPARA «no se pregunto» DE «se pregunto y no se supo», y no
        es cosmetico (12/11/2026, encontrado antes de desplegar). El CRM
        llama a esta ruta en CADA cierre, tenga la empresa el cotejo
        encendido o no. Si no pudiera distinguir los dos casos, guardaria un
        `no_se_sabe` por cada cierre de cada empresa que NO lo encendio, el
        punto noveno lo leeria, valdria None, y **toda orden de esa empresa
        dejaria de cerrarse sola** -- por una funcion apagada.

        Un campo y no el texto del motivo: acoplar dos servicios por una
        cadena de texto se rompe el dia que alguien la reescribe.
        """
        return jsonify({"veredicto": cotejo.NO_SE_SABE, "motivo": motivo,
                        "apagado": apagado,
                        "error": "", "segundos": 0, "tokens": 0}), 200

    try:
        config = _config_de(tenant)
    except Exception as e:                                    # noqa: BLE001
        #  A DIFERENCIA DE CASI TODO EL RESTO DE ESTE ARCHIVO, esto NO es un
        #  500: una config que no carga no puede frenar el cierre de una
        #  orden. Se contesta «no se sabe» y el punto queda en None, que es
        #  exactamente lo que significa.
        registrar("cotejo", "no se pudo cargar la configuracion",
                  tenant=tenant, error=e)
        return sin_juicio("no se pudo leer la configuracion de la empresa")

    #  EL INTERRUPTOR DE ESTA EMPRESA, y falla CERRADO.
    if not getattr(config, cotejo.BANDERA, False):
        return sin_juicio("esta empresa no tiene habilitado el cotejo",
                          apagado=True)

    #  EL TOPE DE GASTO, antes de pagar. Mismo criterio que vision: si no se
    #  puede saber, se sigue -- no dejar sin servicio por una estadistica.
    try:
        frenar = consumo.estado_del_gasto(config, tenant)["accion"] == "frenar"
    except Exception:                                         # noqa: BLE001
        frenar = False
    if frenar:
        registrar("cotejo", "tope alcanzado: no se coteja", tenant=tenant)
        return sin_juicio("la empresa alcanzo su tope de gasto")

    modelo = getattr(getattr(config, "llm", None), "modelo_por_defecto", "")
    r = cotejo.cotejar(se_pidio, que_hizo, modelo)

    #  TEXTO FIJO y conteos. Del contenido no va NADA al log: ni los dos
    #  textos, ni el motivo que el modelo escribio citandolos. La orden no se
    #  nombra porque esta ruta no la conoce -- recibe dos cadenas.
    registrar("cotejo", "reporte cotejado contra el ticket", tenant=tenant,
              veredicto=r.veredicto, segundos=r.segundos, tokens=r.tokens,
              caracteres=len(r.motivo), error=r.error or None)

    if r.tokens:
        proveedor_c, modelo_c = consumo.partir_referencia(modelo)
        costo_c, tarifa_c = consumo.costo_de(config, modelo, r.tokens, 0)
        eventos_consumo.anotar_evento(
            tenant, eventos_consumo.VISION, proveedor_c, modelo_c,
            entrada=r.tokens, costo_usd=costo_c, hay_tarifa=tarifa_c,
            metadatos={"segundos": r.segundos, "veredicto": r.veredicto,
                       "origen": "cotejo_reporte_campo"})

    return jsonify({"veredicto": r.veredicto, "motivo": r.motivo,
                    "apagado": False,
                    "error": r.error, "segundos": r.segundos,
                    "tokens": r.tokens}), 200


@app.get("/autonomia")
def autonomia_estado():
    """
    El estado del interruptor de autonomia de una empresa, y su historial.

    Solo lectura, y a proposito NO carga la configuracion del tenant: el
    interruptor tiene que poder consultarse aunque la config este rota, que es
    justo uno de los momentos en que alguien querria tirarlo.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        veredicto = interruptor.veredicto(tenant)
        historial = interruptor.historial(tenant, limite=20)
    except Exception as e:
        return fallo(500, "autonomia_no_legible",
                     "No se pudo leer el interruptor de autonomia.",
                     componente="autonomia", e=e)
    return jsonify({
        "estado": veredicto.estado,
        "permitido": veredicto.permitido,
        "motivo": veredicto.motivo,
        "actor": veredicto.actor,
        "historial": [
            {"estado": h["estado"], "estado_anterior": h["estado_anterior"],
             "actor": h["actor"], "motivo": h["motivo"],
             "creado_en": h["creado_en"].isoformat() if h["creado_en"] else None}
            for h in historial],
    })


@app.post("/autonomia/detener")
def autonomia_detener():
    """
    Tira el interruptor: esta empresa deja de ejecutar acciones autonomas.

    Cuerpo: {"actor": "...", "motivo": "..."}. Los dos obligatorios -- una
    parada de emergencia sin nombre ni razon es la que despues nadie se anima a
    levantar porque no sabe que estaba pasando.

    Quien puede llamarla: esta ruta esta detras de _exigir_token_de_servicio()
    como todas las internas, y del lado de la app web el gate de ADMIN es el
    mismo que ya usan /agentes y /configuracion-guiada. NO es una ruta publica.
    """
    return _mover_autonomia(interruptor.detener)


@app.post("/autonomia/reactivar")
def autonomia_reactivar():
    """Levanta el interruptor. Mismo cuerpo y mismos requisitos que detener."""
    return _mover_autonomia(interruptor.reactivar)


def _mover_autonomia(accion):
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    cuerpo = request.get_json(silent=True) or {}
    try:
        fila = accion(tenant, (cuerpo.get("actor") or "").strip(),
                      (cuerpo.get("motivo") or "").strip())
    except ValueError as e:
        # Falta el actor o el motivo: es un pedido incompleto, no una falla.
        return jsonify({"error": mensaje_publico(
            e, "Hacen falta el actor y el motivo.")}), 400
    except Exception as e:
        return fallo(500, "autonomia_no_movida",
                     "No se pudo cambiar el interruptor de autonomia.",
                     componente="autonomia", e=e)
    return jsonify({
        "estado": fila["estado"], "estado_anterior": fila["estado_anterior"],
        "actor": fila["actor"], "motivo": fila["motivo"],
        "creado_en": fila["creado_en"].isoformat() if fila["creado_en"] else None,
    })


@app.get("/configuracion/planes-venta")
def configuracion_planes_venta_listar():
    """
    Para la pantalla que arma la lista curada de planes que 'ventas' ofrece
    a un prospecto -- ver PlanVenta/TenantConfig.planes_venta en schema.py.

    Trae DOS cosas: la lista curada que ya esta guardada (siempre), y el
    catalogo TECNICO completo de WispHub EN VIVO -- solo si se pide con
    '?catalogo=1'. Nunca cacheado (a diferencia de como usa este mismo
    endpoint el asistente en una conversacion): quien esta configurando
    necesita ver el catalogo mas actual, no uno de hasta 7 dias de
    antiguedad. El llamado a WispHub queda OPCIONAL para que el hub de
    configuracion (que solo necesita el conteo de planes ya curados, para
    mostrar "3 planes ofrecidos" sin abrir la pantalla) no pague ese
    viaje de red en cada carga de /settings.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    catalogo: list[dict] = []
    error_catalogo = None
    if request.args.get("catalogo") == "1":
        # Por la MARCA primero, por el nombre despues. El nombre
        # 'consultar_planes' estuvo fijo aca hasta el 07/10/2026, y es un dato
        # del proveedor de UN tenant metido en el motor -- justo lo que
        # CLAUDE.md 3.3 no permite. El fallback NO es cortesia: produccion
        # todavia no tiene la marca puesta, y resolver solo por marca dejaria
        # esta pantalla sin catalogo hasta que alguien la configure.
        herramienta = next((h for h in config.herramientas
                            if h.sincroniza_precio_plan == "listado"), None)
        if herramienta is None:
            herramienta = next((h for h in config.herramientas
                                if h.nombre == "consultar_planes"), None)
        if herramienta is None:
            error_catalogo = ("Ninguna herramienta esta marcada como el "
                              "listado de planes.")
        else:
            try:
                crudo = ejecutor_http.ejecutar(herramienta, {}, tenant, config.variables_tenant)
                resultados = crudo.get("results", crudo) if isinstance(crudo, dict) else crudo
                catalogo = [{"id": r.get("id"), "nombre": r.get("nombre")}
                           for r in (resultados or []) if isinstance(r, dict)]
            except Exception as e:
                error_catalogo = f"No se pudo consultar el catalogo real: {type(e).__name__}: {e}"

    return jsonify({
        "catalogo": catalogo,
        "error_catalogo": error_catalogo,
        "planes_venta": [p.model_dump(mode="json") for p in config.planes_venta],
        "localidades": [l.model_dump(mode="json") for l in config.localidades],
        "localidades_actualizado_en": config.localidades_actualizado_en,
        # La pantalla ya los leia ('precios_de_planes' en
        # lib/server/v2/planes-venta.js) y este endpoint no los devolvia:
        # mostraba "todavia no se sincronizo ninguno" incluso con el catalogo
        # de precios cargado. Encontrado el 07/10/2026.
        "precios_de_planes": [p.model_dump(mode="json")
                              for p in config.precios_de_planes],
        "precios_actualizado_en": config.precios_actualizado_en,
        # Para que la pantalla pueda OFRECER cuales son las dos herramientas
        # del precio en vez de que alguien las escriba en un YAML. Solo
        # nombre y descripcion: el resto del catalogo (urls, auth_ref,
        # whitelists) no tiene nada que hacer en una pantalla de precios.
        "herramientas": [{"nombre": h.nombre,
                          "descripcion": h.descripcion.strip()}
                         for h in config.herramientas],
        "marcas_precio": {
            "listado": next((h.nombre for h in config.herramientas
                             if h.sincroniza_precio_plan == "listado"), None),
            "detalle": next((h.nombre for h in config.herramientas
                             if h.sincroniza_precio_plan == "detalle"), None),
        },
    })


@app.get("/configuracion/oferta")
def configuracion_oferta_listar():
    """
    Que vende la empresa y que canales trae la TV -- las dos cosas que el
    agente no podia saber y terminaba improvisando (ver ServicioOfrecido en
    schema.py sobre la falla del 08/09/2026).

    Van juntas en un endpoint porque se editan en la misma pantalla y
    ninguna de las dos justifica un viaje propio: las dos salen de config
    que ya esta en memoria, sin red.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    return jsonify({
        "servicios_ofrecidos": [s.model_dump(mode="json")
                                for s in config.servicios_ofrecidos],
        "parrilla_canales": [c.nombre for c in config.parrilla_canales],
    })


@app.get("/configuracion/guias-tv")
def configuracion_guias_tv_listar():
    """
    Las guias de sintonizacion, para administrarlas.

    A DIFERENCIA de lo que ve el agente, esto SI devuelve 'observaciones':
    son notas de quien administra el catalogo ("confirmado con el tecnico",
    "solo modelos posteriores a 2019") y quien edita tiene que verlas. Lo que
    nunca las entrega es la resolucion que consume el modelo -- ver
    _ejecutar_consulta_guia_tv en motor.py.

    Se devuelven TODAS, activas y apagadas: una guia apagada es un borrador o
    una version vieja que alguien quiere poder volver a encender, y una
    pantalla que solo muestra las activas la vuelve invisible.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    return jsonify({
        "guias_tv": [g.model_dump(mode="json") for g in config.guias_tv],
        # Que la pantalla no tenga que conocer las reglas de negocio para
        # dibujar su formulario: los dos valores validos salen de aca.
        "tipos_conexion": ["directo", "tdt"],
    })


@app.post("/configuracion/guias-tv")
def configuracion_guias_tv_guardar():
    """
    Reemplaza el catalogo entero con lo que manda la pantalla.

    Las reglas -- TDT sin marca, una sola activa por marca y conexion, activa
    con instrucciones-- las hace cumplir el SCHEMA al validar, no este
    endpoint. Si alguna no se cumple, _editar hace rollback y el motivo vuelve
    tal cual para mostrarlo en el formulario.
    """
    cuerpo = request.json or {}
    tenant = cuerpo.get("tenant")
    guias = cuerpo.get("guias")
    if not tenant or not isinstance(guias, list):
        return jsonify({"error": "Falta 'tenant' o 'guias'."}), 400
    try:
        config = editor.guardar_guias_tv(tenant, guias)
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    return jsonify({"guias_tv": [g.model_dump(mode="json")
                                 for g in config.guias_tv]})


@app.post("/configuracion/servicios")
def configuracion_servicios_guardar():
    tenant = (request.json or {}).get("tenant")
    servicios = (request.json or {}).get("servicios")
    if not tenant or not isinstance(servicios, list):
        return jsonify({"error": "Falta 'tenant' o 'servicios'."}), 400
    try:
        config = editor.guardar_servicios_ofrecidos(tenant, servicios)
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    return jsonify({"servicios_ofrecidos": [s.model_dump(mode="json")
                                           for s in config.servicios_ofrecidos]})


@app.post("/configuracion/parrilla")
def configuracion_parrilla_guardar():
    """
    Sube la parrilla desde un Excel de UNA columna. Reemplaza la lista
    entera: la parrilla es lo que dice el archivo que se subio, y mezclarla
    con la anterior deja canales fantasma de una version que nadie recuerda.

    Devuelve los canales cargados Y los descartados por duplicados. Lo
    segundo no es un detalle: sin verlo, quien sube el archivo cree que
    cargo mas de lo que cargo.
    """
    tenant = request.form.get("tenant")
    archivo = request.files.get("archivo")
    if not tenant or archivo is None:
        return jsonify({"error": "Falta 'tenant' o el archivo."}), 400
    try:
        canales, descartados = editor.canales_desde_excel(archivo.read())
        editor.guardar_parrilla_canales(tenant, canales)
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    return jsonify({"parrilla_canales": canales, "descartados": descartados,
                    "total": len(canales)})


@app.post("/configuracion/localidades/sincronizar")
def configuracion_localidades_sincronizar():
    """
    Recorre el catalogo de clientes del proveedor entero (paginado, ver
    nucleo/herramientas/localidades.py) y reemplaza TenantConfig.localidades
    -- el catalogo localidad -> zona(s) real(es) que 'ventas' usa para
    resolver cobertura y planes sin pegarle a la API en cada mensaje.

    Puede tardar 60-90s en una base de miles de clientes (paginas
    secuenciales) -- es una accion de administrador bajo demanda desde
    /settings/planes-venta, nunca participa de una conversacion.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    herramienta = next((h for h in config.herramientas if h.sincroniza_localidades), None)
    if herramienta is None:
        return jsonify({"error": "Este agente no tiene ninguna herramienta "
                                 "marcada 'sincroniza_localidades'."}), 400

    try:
        localidades = sincronizador_localidades.sincronizar(
            herramienta, tenant, config.variables_tenant)
    except Exception as e:
        # D19: antes devolvia el texto del proveedor tal cual. Queda su codigo
        # HTTP, que es lo que dice si fue una clave, una ruta o una caida.
        return fallo(502, "proveedor_no_sincronizo",
                     "No se pudieron sincronizar las localidades con el proveedor.",
                     componente="localidades", e=e, estado_proveedor=estado_http_de(e))

    try:
        nuevo = editor.guardar_localidades(
            tenant, [l.model_dump(mode="json") for l in localidades])
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)

    olvidar_config(tenant)
    return jsonify({
        "localidades": [l.model_dump(mode="json") for l in nuevo.localidades],
        "localidades_actualizado_en": nuevo.localidades_actualizado_en,
    })


@app.post("/configuracion/ocupacion-ip/sincronizar")
def configuracion_ocupacion_ip_sincronizar():
    """
    Recorre el catalogo de clientes del proveedor y guarda QUE DIRECCIONES IP
    estan tomadas, por prefijo /24.

    ES EL LLAMADOR de `nucleo/herramientas/ocupacion_ip.py::sincronizar`, y
    existe por CLAUDE.md 6: un mecanismo sin llamador no corre nunca y no da
    error, log ni alerta. Lo mismo que paso con el reloj de tareas colgado de
    un `__main__` que gunicorn no ejecuta.

    Tarda lo mismo que el sync de localidades --decenas de llamadas
    secuenciales-- y por eso es una accion de administrador bajo demanda, nunca
    parte de una conversacion. Mismo criterio y mismo incidente (20/08/2026).

    GUARDA LA LECTURA INCOMPLETA TAMBIEN, con su marca. Tirarla dejaria la
    anterior --mas vieja-- pasando por buena; guardarla sin marca seria peor.
    La ruta que ofrece direcciones se niega mientras la marca diga que no esta
    completa.
    """
    from nucleo.herramientas import ocupacion_ip as sincronizador_ocupacion

    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    herramienta = next((h for h in config.herramientas
                        if getattr(h, "sincroniza_ocupacion_ip", False)), None)
    if herramienta is None:
        return jsonify({"error": "Este agente no tiene ninguna herramienta "
                                 "marcada 'sincroniza_ocupacion_ip'."}), 400

    try:
        leido = sincronizador_ocupacion.sincronizar(
            herramienta, tenant, config.variables_tenant)
    except Exception as e:
        return fallo(502, "proveedor_no_sincronizo",
                     "No se pudo leer la ocupacion de IP del proveedor.",
                     componente="ocupacion_ip", e=e,
                     estado_proveedor=estado_http_de(e))

    try:
        nuevo = editor.guardar_ocupacion_ip(
            tenant, leido["ocupacion"], leido["completo"],
            leido.get("por_zona"))
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(
            e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)

    olvidar_config(tenant)
    return jsonify({
        "prefijos": len(nuevo.ocupacion_ip or {}),
        "direcciones_tomadas": sum(len(v) for v in (nuevo.ocupacion_ip or {}).values()),
        "leidos": leido["leidos"],
        "sin_ip": leido["sin_ip"],
        "ilegibles": leido["ilegibles"],
        "completa": nuevo.ocupacion_ip_completa,
        "actualizado_en": nuevo.ocupacion_ip_actualizado_en,
    })


@app.get("/configuracion/perfiles-de-velocidad")
def configuracion_perfiles_de_velocidad():
    """
    Los perfiles de velocidad del proveedor de la red y, por cada plan que la
    empresa vende, su velocidad y el perfil sugerido (27/11/2026). Para la
    pantalla de Programacion -> El contrato de instalacion, donde la empresa
    elige con que bajada y subida se autoriza la ONU de cada plan.

    SOLO LEE: una llamada al proveedor (la lista de perfiles, sin datos de
    clientes). La velocidad del plan sale de los precios ya sincronizados.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    return jsonify(activar_onu.perfiles_para_los_planes(config, tenant))


@app.get("/configuracion/personal-del-proveedor")
def configuracion_personal_del_proveedor():
    """
    El personal del proveedor, `{id, nombre}` de cada usuario (28/11/2026).
    Para Programacion -> El contrato de instalacion, donde la empresa elige
    que usuario del proveedor es cada tecnico de campo: ese queda como tecnico
    en la ficha del cliente al completarla.

    SOLO LEE: una llamada al proveedor. El correo y el usuario de cada
    empleado NO salen (no hacen falta para elegir).
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    return jsonify(alta_de_cliente.personal_del_proveedor(config, tenant))


@app.get("/configuracion/rangos-de-ip")
def configuracion_rangos_de_ip_leer():
    """
    Los rangos de IP de cada servidor, con lo que hace falta para decidirlos
    (25/11/2026). Para la pantalla de Programacion -> El contrato de
    instalacion.

    Devuelve, y nada mas:
      * `pools`: los rangos que la empresa guardo.
      * `uso`: por cada prefijo que aparece en la pantalla (guardado o
        sugerido), cuantas direcciones estan tomadas. Conteos, nunca cuales.
      * `sugeridos`: por zona, los prefijos donde ya hay clientes de esa zona
        (`ocupacion_ip.sugeridos_por_zona`). Sale de la ultima lectura.
      * `ocupacion`: de cuando es esa lectura, si se completo, y si esta
        empresa tiene declarado de donde leerla.

    NO LE PEGA AL PROVEEDOR: lee lo guardado. Leer de nuevo es otra ruta
    (`/configuracion/ocupacion-ip/sincronizar`), porque tarda un minuto.
    """
    from nucleo.herramientas import ocupacion_ip as oip

    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    pools = [p.model_dump(mode="json") for p in (config.pools_de_ip or [])]
    sugeridos = oip.sugeridos_por_zona(getattr(config, "ocupacion_ip_por_zona", None) or {})
    a_la_vista = {pref for p in pools for pref in p.get("prefijos") or []}
    a_la_vista |= {s["prefijo"] for filas in sugeridos.values() for s in filas}
    ocupacion = config.ocupacion_ip or {}
    prudente = bool(getattr(config, "contar_ip_mal_escritas", False))
    sombra_total = oip.sombra_de_mal_escritas(ocupacion)
    sombra = sombra_total if prudente else None
    uso = {}
    for pref in sorted(a_la_vista):
        tomadas = len(ocupacion.get(pref) or [])
        #  253 son las que se pueden ofrecer: fuera la red, la puerta de
        #  enlace y el broadcast (`ocupacion_ip.libres_de`). Con la empresa
        #  prudente, tampoco las que podria tener un cliente mal escrito.
        uso[pref] = {"tomadas": tomadas,
                     "libres": len(oip.libres_de(pref, oip.tomadas_en(pref, ocupacion, sombra)))}
    import ipaddress as _ip

    mal_escritas = 0
    for pref, octetos in ocupacion.items():
        try:
            if not _ip.ip_address(f"{pref}1").is_private:
                mal_escritas += len(octetos or [])
        except ValueError:
            continue
    return jsonify({
        "pools": pools,
        "sugeridos": sugeridos,
        "uso": uso,
        #  Cuantos clientes tienen una IP fuera de red privada, y si la empresa
        #  decidio no ofrecer las direcciones que podrian ser las de ellos.
        "mal_escritas": mal_escritas,
        "contar_ip_mal_escritas": prudente,
        "ocupacion": {
            "actualizado_en": config.ocupacion_ip_actualizado_en,
            "completa": bool(config.ocupacion_ip_completa),
            "leida": bool(ocupacion),
            "se_puede_leer": any(getattr(h, "sincroniza_ocupacion_ip", False)
                                 for h in config.herramientas),
            #  Cada cuantas horas se lee sola (0 = solo con el boton). La
            #  tarea de la plataforma lo pregunta aca (27/11/2026).
            "cada_horas": int(getattr(config, "ocupacion_ip_cada_horas", 0) or 0),
        },
    })


@app.put("/configuracion/rangos-de-ip")
def configuracion_rangos_de_ip_guardar():
    """Reemplaza ENTERA la lista de rangos (ver editor.guardar_rangos_de_ip,
    que valida y normaliza: un /24 por prefijo, nada reservado, sin
    repetidos)."""
    cuerpo = request.get_json(force=True, silent=True) or {}
    if not isinstance(cuerpo, dict):
        return jsonify({"error": "El cuerpo tiene que ser un objeto JSON."}), 400
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    prudente = cuerpo.get("contar_ip_mal_escritas")
    if prudente is not None and not isinstance(prudente, bool):
        return jsonify({"error": "'contar_ip_mal_escritas' es si o no."}), 400
    try:
        config = editor.guardar_rangos_de_ip(tenant, cuerpo.get("pools"), prudente,
                                             cuerpo.get("ocupacion_cada_horas"))
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)
    olvidar_config(tenant)
    return jsonify({"pools": [p.model_dump(mode="json") for p in config.pools_de_ip],
                    "contar_ip_mal_escritas": bool(config.contar_ip_mal_escritas),
                    "ocupacion_cada_horas": int(config.ocupacion_ip_cada_horas or 0)})


@app.post("/configuracion/precios/sincronizar")
def configuracion_precios_sincronizar():
    """
    Recorre el catalogo de planes y guarda el PRECIO de cada uno.

    Son DOS llamadas por plan --el listado da los ids, el detalle da el
    precio-- porque el proveedor los separo asi: medido el 07/10/2026 contra
    la instancia real, `/api/plan-internet/` devuelve 50 planes y ningun
    precio. Con 50 planes eso son 50 consultas, asi que esto es una accion de
    administrador bajo demanda y NUNCA parte de una conversacion -- el mismo
    criterio que las localidades, y por el mismo incidente (20/08/2026,
    'contar_clientes' agregaba 1-2s por mensaje).
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    # Si la pantalla manda las dos herramientas, se GUARDAN antes de usarlas:
    # asi el primer uso configura y sincroniza en un gesto, y el segundo ya
    # no tiene que elegir nada. Sin esto la unica via para poner la marca era
    # editar el YAML y cargarlo entero (CLAUDE.md 3.3), y eso bloqueo el
    # boton en produccion el 07/10/2026.
    pedido_listado = (cuerpo.get("listado") or "").strip()
    pedido_detalle = (cuerpo.get("detalle") or "").strip()
    if pedido_listado and pedido_detalle:
        try:
            config = editor.guardar_marcas_precio(
                tenant, pedido_listado, pedido_detalle)
        except editor.ErrorEdicion as e:
            return jsonify({"error": mensaje_publico(
                e, "No se pudieron guardar las herramientas del precio.")}), 400
        except Exception as e:
            return _error_al_guardar(e)
        olvidar_config(tenant)
    elif pedido_listado or pedido_detalle:
        # Una sola marca dejaria la configuracion a medias y el proximo
        # intento fallaria por el otro paso, sin decir que falto este.
        return jsonify({
            "error": "Hacen falta las dos herramientas: la del listado de "
                     "planes y la del detalle con el precio."
        }), 400

    listado = next((h for h in config.herramientas
                    if h.sincroniza_precio_plan == "listado"), None)
    detalle = next((h for h in config.herramientas
                    if h.sincroniza_precio_plan == "detalle"), None)
    if listado is None or detalle is None:
        return jsonify({
            "error": "Todavia no se eligio de que herramienta sale el listado "
                     "de planes y de cual el detalle con el precio.",
            # Para que la pantalla pueda pedirlas en vez de solo mostrar el
            # error -- el 400 sin esto no le decia a nadie como salir de ahi.
            "falta_elegir": True,
            "herramientas": [{"nombre": h.nombre,
                              "descripcion": h.descripcion.strip()}
                             for h in config.herramientas],
        }), 400

    from nucleo.herramientas import planes_precio

    try:
        r = planes_precio.sincronizar(
            listado, detalle, tenant, config.variables_tenant)
    except Exception as e:
        return fallo(502, "proveedor_no_sincronizo",
                     "No se pudieron sincronizar los precios con el proveedor.",
                     componente="precios", e=e, estado_proveedor=estado_http_de(e))

    if r.get("error"):
        return fallo(502, "proveedor_no_sincronizo",
                     "No se pudo leer el catalogo de planes.",
                     componente="precios")

    filas = [{"plan_id": k, **v} for k, v in sorted(r["planes"].items())]
    try:
        nuevo = editor.guardar_precios(tenant, filas)
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)

    olvidar_config(tenant)
    return jsonify({
        "precios": [p.model_dump(mode="json") for p in nuevo.precios_de_planes],
        "precios_actualizado_en": nuevo.precios_actualizado_en,
        # Se dice si se corto: un tope silencioso haria creer que se recorrio
        # todo el catalogo.
        "truncado": r.get("truncado", False),
    })


@app.put("/configuracion/planes-venta")
def configuracion_planes_venta_guardar():
    """Reemplaza entera la lista curada -- ver editor.guardar_planes_venta:
    la pantalla manda el estado completo de los checkboxes en cada
    guardado, asi que no hace falta (ni conviene) un merge incremental."""
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    planes = cuerpo.get("planes")
    if planes is None or not isinstance(planes, list):
        return jsonify({"error": "Falta el campo 'planes' (lista)."}), 400

    try:
        config = editor.guardar_planes_venta(tenant, planes)
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)

    olvidar_config(tenant)
    return jsonify({"planes_venta": [p.model_dump(mode="json") for p in config.planes_venta]})


# =============================================================================
#  SECRETOS  -  credenciales por empresa (WhatsApp, WispHub...), cifradas
# =============================================================================
#  Nunca se devuelve un valor. Ver nucleo/seguridad/secretos.py: la pantalla
#  de ajustes solo necesita saber SI algo esta cargado (pista + fecha), no QUE
#  es. Distinto del resto de este archivo, que sirve datos de negocio: aca lo
#  que se sirve es metadata de una llave, nunca la llave.

@app.get("/secretos")
def secretos_listar():
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        return jsonify({"secretos": secretos.listar(tenant)})
    except secretos.ErrorSecreto as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 500
    except Exception as e:
        registrar("secretos", "fallo al listar", error=e)
        return jsonify({"error": "No se pudieron leer los secretos."}), 500


@app.get("/configuracion/credenciales")
def configuracion_credenciales():
    """
    Que credenciales necesita esta empresa, y cuales ya estan cargadas.

    La lista NO es fija: se arma leyendo los 'auth_ref' que declara el catalogo
    de herramientas del tenant. Por eso sirve para el ISP numero dos sin que
    nadie toque codigo -- si su config declara 'OTRO_PROVEEDOR_API_KEY', la
    pantalla se lo pide sola.

    Existe porque hasta ahora cargar un secreto nuevo obligaba a entrar al
    contenedor: el endpoint '/secretos' siempre fue generico, pero las unicas
    pantallas que lo llamaban estaban cableadas a WhatsApp y a SmartOLT. Dar de
    alta una empresa no puede depender de una sesion de consola.

    Nunca devuelve valores. De cada secreto cargado salen el nombre, para que
    sirve, cuando se cargo y una pista de los ultimos caracteres -- lo que
    'secretos.listar' ya expone.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    # Quien usa cada credencial. Se muestra para que quien la carga entienda
    # que se rompe si falta, en vez de ver una lista de nombres sueltos.
    usos: dict[str, list[str]] = {}
    for h in config.herramientas:
        if h.auth_ref:
            usos.setdefault(h.auth_ref, []).append(h.nombre)
    for atributo in ("token_ref", "verify_token_ref", "app_secret_ref"):
        for h in config.herramientas:
            ref = getattr(h, atributo, None)
            if ref:
                usos.setdefault(ref, []).append(h.nombre)

    try:
        cargados = {s["nombre"]: s for s in secretos.listar(tenant)}
    except Exception as e:
        registrar("credenciales", "no se pudieron leer los secretos", error=e)
        cargados = {}

    # Los declarados por el catalogo, mas los que ya estan cargados aunque
    # ninguna herramienta los pida: un secreto huerfano es informacion util
    # -- puede ser de una integracion que se saco y quedo la credencial viva.
    salida = []
    for nombre in sorted(set(usos) | set(cargados)):
        s = cargados.get(nombre) or {}
        salida.append({
            "nombre": nombre,
            "cargado": nombre in cargados,
            "declarado": nombre in usos,
            "herramientas": sorted(usos.get(nombre, []))[:12],
            "cantidad_herramientas": len(usos.get(nombre, [])),
            "descripcion": s.get("descripcion") or "",
            "pista": s.get("pista") or "",
            "actualizado_en": s.get("actualizado_en").isoformat()
            if s.get("actualizado_en") else None,
        })
    return jsonify({"credenciales": salida})


@app.post("/secretos")
def secretos_guardar():
    """
    Cifra y guarda (o actualiza) un secreto de la empresa.

    'nombre' llega libre y no contra una lista cerrada a proposito: este
    endpoint es generico (sirve para WHATSAPP_* y para cualquier otro
    auth_ref que declare una Herramienta, ej. WISPHUB_API_KEY). Lo que decide
    QUE secretos hacen falta es la configuracion del tenant, no este archivo.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    nombre = (cuerpo.get("nombre") or "").strip()
    valor = cuerpo.get("valor") or ""
    if not tenant or not nombre:
        return jsonify({"error": "Faltan campos: tenant, nombre"}), 400

    try:
        secretos.guardar(tenant, nombre, valor, cuerpo.get("descripcion"))
    except secretos.ErrorSecreto as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        registrar("secretos", "fallo al guardar", nombre=nombre, error=e)
        return jsonify({"error": "No se pudo guardar el secreto."}), 500

    return jsonify({"ok": True})


@app.delete("/secretos/<nombre>")
def secretos_borrar(nombre):
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant") or request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400

    try:
        borrado = secretos.borrar(tenant, nombre)
    except Exception as e:
        registrar("secretos", "fallo al borrar", nombre=nombre, error=e)
        return jsonify({"error": "No se pudo borrar el secreto."}), 500

    return jsonify({"borrado": borrado})


# =============================================================================
#  DIAGNOSTICO DE INTEGRACIONES  -  probar credenciales antes de guardarlas
# =============================================================================

@app.post("/diagnostico/smartolt")
def diagnostico_smartolt():
    """
    Prueba de conectividad de solo lectura contra SmartOLT, con lo que la
    persona acaba de pegar en la pantalla de ajustes -- ANTES de guardarlo
    como secreto/variable, para poder corregir un dato mal pegado sin
    round-trip.

    El endpoint (GET /api/onu/get_all_onus_details) y el header (X-Token,
    no Authorization) quedaron CONFIRMADOS en vivo contra la instancia real
    de Rapilink -- ver .claude/skills/smartolt-api/SKILL.md. No se usa
    'get_olts' para esto pese a ser mas liviano: el proveedor pide
    explicitamente no usarlo como heartbeat/chequeo de conexion (misma
    skill).
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    base_url = (cuerpo.get("base_url") or "").strip().rstrip("/")
    api_key = (cuerpo.get("api_key") or "").strip()
    if not base_url or not api_key:
        return jsonify({"error": "Faltan campos: base_url, api_key"}), 400

    import requests

    try:
        # PAGINADO, UNA FILA, SOLO EL SERIAL (10/11/2026). Pedia el export
        # entero (11,7 MB con datos de toda la base) para contestar "la clave
        # sirve": ademas de pesado, gastaba del cupo de 15 por hora del export
        # sin paginar, que comparte con las rutas que lo necesitan. Paginado no
        # toca ese cupo, y 'total_items' dice cuantas ONU ve la clave.
        r = requests.get(f"{base_url}/api/onu/get_all_onus_details",
                         headers={"X-Token": api_key}, timeout=10,
                         params={"page": 1, "page_size": 1, "fields": "sn"})
    except requests.exceptions.SSLError:
        return jsonify({"ok": False, "detalle": "El dominio no tiene HTTPS valido -- revisa la URL."})
    except requests.exceptions.ConnectionError:
        return jsonify({"ok": False, "detalle": "No se pudo conectar -- revisa el subdominio."})
    except requests.exceptions.Timeout:
        return jsonify({"ok": False, "detalle": "El servidor no respondio a tiempo."})
    except Exception as e:
        registrar("diagnostico", "fallo inesperado al probar la conexion", error=e)
        return jsonify({"ok": False, "codigo": "fallo_inesperado",
                        "detalle": "No se pudo probar la conexion por un error inesperado."})

    if r.status_code == 200:
        try:
            cuerpo_resp = r.json()
        except ValueError:
            return jsonify({"ok": False, "detalle": "Respondio 200 pero sin JSON -- "
                             "revisar si la ruta es la correcta."})
        # SIN 'muestra' con los registros crudos: get_all_onus_details trae
        # nombre y direccion del cliente por ONU (ver tabla de riesgo en la
        # skill smartolt-api) -- un chequeo de conexion no tiene que devolver
        # datos de clientes al navegador. La cantidad alcanza para confirmar
        # que la clave sirve. Salia SIEMPRE "1 ONU(s)": el cuerpo es un dict y
        # se contaba como uno. 'total_items' es el numero real.
        cantidad = cuerpo_resp.get("total_items") if isinstance(cuerpo_resp, dict) else None
        if not isinstance(cantidad, int):
            return jsonify({"ok": True, "detalle": "Conexion correcta."})
        return jsonify({"ok": True,
                        "detalle": f"Conexion correcta -- {cantidad} ONU(s) visibles con esta clave."})
    if r.status_code in (401, 403):
        return jsonify({"ok": False, "detalle": f"La API key fue rechazada (HTTP {r.status_code})."})
    if r.status_code == 404:
        return jsonify({"ok": False, "detalle": "HTTP 404 -- el subdominio responde, pero esta ruta "
                         "no existe en esta cuenta (la API real puede diferir de la hipotesis)."})
    # Solo el codigo: el cuerpo es del proveedor y puede traer cualquier cosa.
    return jsonify({"ok": False, "detalle": f"El servidor respondio HTTP {r.status_code}."})


# =============================================================================
#  CONVERSACIONES  -  solo lectura, la bandeja de chats con clientes finales
# =============================================================================

@app.get("/conversaciones")
def conversaciones():
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400

    # Ventana de las CERRADAS (opcional): la bandeja pide solo las de los ultimos
    # N dias, porque el listado cuesta por conversacion y se repite cada 8 s.
    # Las abiertas siempre entran. Sin el parametro, todas (otros llamadores).
    try:
        cerradas_dias = request.args.get("cerradas_dias")
        cerradas_dias = None if cerradas_dias in (None, "") else max(1, min(int(cerradas_dias), 3650))
    except ValueError:
        return jsonify({"error": "cerradas_dias debe ser un numero de dias."}), 400

    try:
        salida = persistencia.ultima_actividad(tenant, canal=request.args.get("canal"),
                                              cerradas_dias=cerradas_dias)
    except RuntimeError as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 404
    except Exception as e:
        registrar("conversaciones", "fallo al listar", error=e)
        return jsonify({"error": "No se pudo leer las conversaciones."}), 500

    # B3.5 (D18): la proyeccion viaja calculada. Que necesita cada
    # conversacion, en que banda de la cola cae, desde cuando espera y por que
    # -- para que la pantalla ordene y lo explique sin reimplementar la regla.
    # Lo que la proyeccion necesita de la CONFIG del tenant se lee antes del
    # bucle, una vez: el rol de entrada y el umbral de la banda 'sin_gestion'
    # (guarda anti-limbo, 26/09/2026). Si la config no se puede leer, la banda
    # no existe -- fail-closed, al reves del reloj del SLA de mas abajo, que
    # degrada a 0 -- y queda dicho en el log en vez de pasar en silencio.
    try:
        cfg_bandeja = _config_de(tenant)
        rol_entrada = getattr(cfg_bandeja, "rol_de_entrada", None)
        # El umbral EFECTIVO, no el guardado: ver
        # TenantConfig.sin_gestion_horas_efectivas. Asi la banda nunca
        # aparece despues de que el barrido empiece a exceptuar, entre el
        # numero por donde entre.
        # SIN hasattr: esa rama defensiva era, linea por linea, la conducta
        # previa al acotado, asi que un renombre del metodo devolvia la
        # ventana de 48 horas en silencio en vez de dar AttributeError.
        horas_sg = cfg_bandeja.sin_gestion_horas_efectivas()
    except Exception as e:
        registrar("conversaciones", "sin config del tenant: la banda 'sin_gestion' no se calcula",
                  tenant=tenant, error=e)
        rol_entrada, horas_sg = None, None
    # LAS ETIQUETAS DEL EQUIPO (11/11/2026): el catalogo viaja UNA vez, como
    # los rotulos, y cada fila trae solo las claves que siguen en el. Una
    # etiqueta borrada del catalogo no se borra de los chats
    # (asistente.etiquetas_de_chat): deja de mostrarse. Sin config, ninguna --
    # una clave sin nombre ni color no se puede dibujar.
    catalogo_etiquetas = _catalogo_de_etiquetas(tenant)
    vigentes = {e["clave"] for e in catalogo_etiquetas}
    for fila in salida:
        fila.update(proyeccion.proyectar(fila, rol_de_entrada=rol_entrada,
                                         sin_gestion_horas=horas_sg))
        fila["canal_operativo"] = fila.get("canal") in canales.REALES
        fila["etiquetas_del_equipo"] = [c for c in (fila.get("etiquetas_del_equipo") or [])
                                        if c in vigentes]
    # LA BANDEJA POR CHAT (21/10/2026, contrato §4.5 / C19): con 'por_numero'
    # cada fila operativa es un CHAT -- todas las conversaciones de un mismo
    # numero -- y no una conversacion. Se agrupa DESPUES de proyectar, asi la
    # banda de un chat es la de su abierta mas urgente, y ANTES de ordenar.
    # Apagado por defecto: el resto de los llamadores sigue recibiendo una
    # fila por conversacion.
    por_numero = (request.args.get("por_numero") or "").strip().lower() in ("1", "true", "si")
    if por_numero:
        # 'creado_en' ya viene en cada fila (ultima_actividad): antes se iba a
        # buscar en una segunda consulta, que era una sesion mas por vuelta.
        nacimientos = {str(f["id"]): f["creado_en"] for f in salida if f.get("creado_en")}
        salida = proyeccion.agrupar_por_numero(salida, nacimientos)
    salida.sort(key=proyeccion.orden_de_cola)

    # LA VENTANA DE 24 H TAMBIEN EN LA COLA (29/10/2026). Hasta hoy solo la
    # calculaba la vista de UNA conversacion, y en la cola no se veia cual
    # estaba por cerrarse. Mismo calculo que alla (whatsapp.estado_de_ventana)
    # y del NUMERO, no de la fila: el ultimo mensaje del cliente puede estar
    # en otra abierta del mismo chat (C19).
    for fila in salida:
        if fila.get("canal") != "whatsapp":
            continue
        entrantes = [x.get("ultimo_mensaje_cliente")
                     for x in [fila, *(fila.get("abiertas") or [])]
                     if x.get("ultimo_mensaje_cliente")]
        fila["ventana_whatsapp"] = whatsapp.estado_de_ventana(max(entrantes) if entrantes else None)

    # El plazo de toma viaja con la cola y no por conversacion: es uno solo
    # para toda la empresa, y mandarlo repetido en cada fila seria el mismo
    # numero N veces. 0 = la empresa no definio objetivo, y entonces la
    # pantalla no dibuja cuenta regresiva -- ver TenantConfig.sla_toma_minutos.
    try:
        cfg_cola = _config_de(tenant)
        sla = int(getattr(cfg_cola, "sla_toma_minutos", 0) or 0)
        # Como se lee cada motivo, etiqueta y caso: uno solo para la empresa,
        # igual que el plazo (Conversaciones.rotulos).
        rotulos = dict(cfg_cola.conversaciones.rotulos)
        areas_cola = {a.nombre: a.etiqueta for a in cfg_cola.areas}
    except Exception:
        # No poder leer la config no puede tumbar la cola entera: sin plazo,
        # la Bandeja funciona igual, sólo que sin el reloj -- y sin rótulos,
        # con las claves como venían.
        sla = 0
        rotulos = {}
        areas_cola = {}

    # La salud del canal viaja con la cola por lo mismo que el plazo: es una
    # sola para la empresa. Son los tres numeros crudos -- el veredicto lo
    # arma la pantalla, en un solo lugar y con pruebas.
    canal_whatsapp = persistencia.salud_canal_whatsapp(tenant)

    cuerpo = {"tenant": tenant, "conversaciones": salida,
              "agrupada": por_numero,
              "cerradas_dias": cerradas_dias,
              "sla_toma_minutos": sla,
              "rotulos": rotulos,
              # Las areas de la empresa, para decir «Escalada a Soporte
              # Técnico» con la etiqueta y filtrar por area (T22).
              "areas": areas_cola,
              # El catalogo de etiquetas del equipo: clave, nombre y
              # color, uno solo para la empresa (11/11/2026).
              "etiquetas_del_equipo": catalogo_etiquetas,
              "canal_whatsapp": canal_whatsapp}
    #  LA MARCA DE LA COLA (01/12/2026). La Bandeja volvia a pedir esta
    #  respuesta ENTERA --450 KB, 265 chats-- cada 8 s por cada pestaña
    #  abierta, aunque nada hubiera cambiado. Armarla cuesta 0,05 s; lo que
    #  pesaba era mandarla y volver a dibujarla. La marca es la huella de todo
    #  lo que viaja: si es la misma, la pantalla no tiene nada que recargar.
    #  Con `solo_marca=1` se contesta solo la huella (se calcula igual: no hay
    #  un atajo que pueda decir «no cambio» cuando si cambio).
    cuerpo["marca"] = _marca_de_la_cola(cuerpo)
    if (request.args.get("solo_marca") or "").strip().lower() in ("1", "true", "si"):
        return jsonify({"tenant": tenant, "marca": cuerpo["marca"]})
    return jsonify(cuerpo)


def _marca_de_la_cola(cuerpo: dict) -> str:
    """La huella de lo que la cola manda: cambia si cambia cualquier cosa que
    la pantalla dibuja (una fila, su orden, un rotulo, la salud del canal)."""
    import hashlib
    import json as _json

    texto = _json.dumps(cuerpo, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha1(texto.encode("utf-8")).hexdigest()


#: Los limites de lo que se busca. Menos de 3 letras («de», «ok») coincide con
#: media base y no ayuda a encontrar nada; mas de 100 ya no es una busqueda,
#: es un mensaje pegado.
BUSQUEDA_MINIMO, BUSQUEDA_MAXIMO = 3, 100


@app.get("/conversaciones/buscar")
def conversaciones_buscar():
    """
    BUSCAR EN LO QUE SE ESCRIBIO  --  11/11/2026

    El buscador de la Bandeja decia «Buscar conversación, cliente o mensaje…»
    y del mensaje solo miraba el ULTIMO de cada conversacion ya cargada. Un
    operador que buscaba «poste caído» para encontrar el chat de la semana
    pasada no lo encontraba, y la pantalla no decia por que.

    Devuelve los 30 mensajes mas recientes que contienen 'q', con un fragmento
    alrededor de la coincidencia y la identidad VISIBLE de la conversacion --
    la misma que ya muestra la cola, nada que la pantalla no tenga.

    PRIVACIDAD: 'q' es texto que escribio un cliente o se escribio sobre el --
    un nombre, una cedula, una direccion. NO va a ningun log: ni aca, ni en el
    registro de acceso (va en la query string, y gunicorn registra %(U)s, la
    ruta sin la query; ver docker-compose.prod.yml). Un error se registra por
    tipo, sin el termino (CLAUDE.md §5).
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    q = " ".join((request.args.get("q") or "").split())
    if not (BUSQUEDA_MINIMO <= len(q) <= BUSQUEDA_MAXIMO):
        return jsonify({"error": f"La búsqueda tiene que tener entre {BUSQUEDA_MINIMO} y "
                                 f"{BUSQUEDA_MAXIMO} caracteres.",
                        "codigo": "busqueda_fuera_de_rango"}), 400
    # La vista de canales de la cola (11/11/2026, auditoria H2): se filtra en
    # la base ANTES del tope de 30. Filtrar en la pantalla despues del tope
    # dejaba «Ningun mensaje contiene X» cuando los 30 eran de prueba. Sin el
    # parametro, 'todos' -- lo que hacia hasta hoy, para una pantalla vieja
    # durante el despliegue --; con uno desconocido, 400 y no una vista
    # adivinada.
    vista = request.args.get("vista") or "todos"
    if vista not in persistencia.VISTAS_BUSQUEDA:
        return jsonify({"error": "La vista tiene que ser operativo, pruebas o todos.",
                        "codigo": "vista_invalida"}), 400
    try:
        resultados = persistencia.buscar_en_mensajes(tenant, q, vista=vista)
    except RuntimeError as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 404
    except Exception as e:
        registrar("conversaciones", "fallo al buscar en mensajes", error=e)
        return jsonify({"error": "No se pudo buscar en los mensajes."}), 500
    for r in resultados:
        # El mismo criterio que la cola, para que la pantalla esconda las de
        # prueba con la misma vista que ya eligio arriba.
        r["canal_operativo"] = r.get("canal") in canales.REALES
    return jsonify({"resultados": resultados,
                    "tope": persistencia.BUSQUEDA_MENSAJES_TOPE})


def _catalogo_de_etiquetas(tenant: str) -> list[dict]:
    """
    Las etiquetas del equipo de la empresa (Conversaciones.etiquetas_del_equipo),
    como [{clave, nombre, color}]. Lista vacia si la config no se puede leer:
    falla hacia "no se muestra ninguna", no hacia mostrar claves sueltas.
    """
    try:
        return [e.model_dump() for e in _config_de(tenant).conversaciones.etiquetas_del_equipo]
    except Exception as e:
        registrar("conversaciones", "sin config del tenant: sin etiquetas del equipo",
                  tenant=tenant, error=e)
        return []


@app.get("/tenant-de-organizacion/<organization_id>")
def tenant_de_organizacion(organization_id):
    """
    De que empresa son los datos que puede pedir quien inicio sesion.

    Existe para la plataforma multi-ISP (PRD 8.13). Hasta ahora el frontend
    sacaba el tenant de una variable de entorno, o sea que la instalacion
    entera servia a una sola empresa: con dos, cada lectura le habria servido a
    un ISP los datos del otro.

    Por que lo resuelve el MOTOR y no Django: el frontend entra por Django como
    'crm_user', que no tiene privilegios sobre el esquema 'asistente', y esa
    tabla ademas tiene RLS por organizacion. Es el mismo principio que ya
    gobierna el contexto tecnico -- Django no habla con WispHub ni con
    SmartOLT, el motor si -- aplicado a la configuracion: abrir un segundo
    camino a esa tabla seria mantener dos formas de contestar lo mismo.

    404 cuando esa organizacion no tiene asistente configurado. **No hay
    default**, y eso es la mitad del valor de este endpoint: servir 'el tenant
    de siempre' cuando no se sabe cual corresponde es exactamente la fuga que
    el aislamiento por organizacion existe para impedir. Falla cerrado, como
    'app_backend' sin tenant fijado, que ve 0 filas en vez de todas.
    """
    try:
        slug = persistencia.tenant_de_organizacion(organization_id)
    except Exception as e:
        registrar("tenant", "fallo al resolver la organizacion", error=e)
        return jsonify({"error": "No se pudo resolver el tenant."}), 500

    if not slug:
        return jsonify({
            "error": "SIN_TENANT",
            "detalle": "Esa organizacion no tiene un asistente configurado.",
        }), 404
    return jsonify({"tenant": slug})


@app.get("/conversaciones/por-caso/<caso_id>")
def conversacion_por_caso(caso_id):
    """
    La conversacion que origino un caso del CRM.

    Solo lectura y solo metadatos -- no devuelve los mensajes: para eso ya
    esta /conversaciones/<id>/mensajes, y quien pregunta por el origen de un
    caso no necesita la transcripcion (la tiene en el propio caso).
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        datos = persistencia.conversacion_de_caso(tenant, caso_id)
    except Exception as e:
        registrar("conversaciones", "fallo al buscar por caso", error=e)
        return jsonify({"error": "No se pudo leer la conversacion."}), 500

    # Los enlaces directos a los sistemas externos, armados ACA y no en la
    # pantalla: el motor es quien conoce los identificadores y los dominios de
    # cada empresa. La pantalla solo los dibuja.
    #
    # Se arman con el IDENTIFICADOR, nunca con el nombre. Las URLs del panel
    # admiten un usuario que contiene el nombre del cliente, y armarlo a mano
    # (pasar "MARIO SABANAGRANDE" a "mario-sabanagrande") abriria la ficha de
    # cualquier homonimo. El identificador es lo unico que no se parece a otro.
    try:
        config = _config_de(tenant)
    except Exception:
        config = None

    # 'servicio' lo manda la pantalla desde 'Case.external_service_id'. El
    # motor no puede leerlo por su cuenta: corre con su propio usuario de base
    # y no ve las tablas del CRM (incidente del 18/08/2026, ver el compose).
    # Que lo mande quien ya tiene el caso en la mano es mas barato que abrir un
    # camino nuevo para volver a pedir algo que ya estaba cargado.
    identidad = identidad_del_contexto(datos, request.args.get("servicio") or "")
    contexto = contexto_tecnico(config, tenant, identidad) if config else {}

    #  SI ESTO ES UNA INSTALACION, y por que se puede afirmar.
    #
    #  Lo resuelve el MOTOR y no la plataforma por dos razones: el id del
    #  cliente de instalaciones es un dato del proveedor de CADA empresa
    #  --vive en `variables_tenant`, nunca fijo en codigo-- y Django no lee la
    #  configuracion del tenant ni habla con WispHub a proposito.
    #
    #  Medido el 08/10/2026 sobre 3.418 tickets reales: los tickets de
    #  instalacion cuelgan de ese cliente ficticio, 220 de 220. Por el ASUNTO
    #  se capturan 23 de 220 --el 10%-- porque los otros usan el nombre y el
    #  barrio del prospecto como rotulo. El texto parecia el camino obvio y es
    #  el peor discriminador disponible justo para este tipo.
    #
    #  Se manda el id, no un booleano ya resuelto: quien clasifica compara, y
    #  asi la comparacion queda escrita donde se puede leer y probar.
    if config and contexto:
        ficticio = (config.variables_tenant or {}).get(
            "WISPHUB_ID_SERVICIO_INSTALACIONES")
        if ficticio:
            contexto["id_servicio_instalaciones"] = str(ficticio).strip()

    # Dos cosas distintas en dos claves distintas. 'conversacion' es DE DONDE
    # VINO el caso -- canal, etiqueta, motivo de la escalada -- y puede ser
    # None; 'contexto' es QUE HAY DEL OTRO LADO -- cliente, equipo, enlaces --
    # y ahora existe aunque no haya habido ninguna conversacion. Estaban
    # pegadas en un solo objeto porque hasta hoy la segunda solo se podia
    # obtener a traves de la primera.
    if datos is not None:
        datos["enlaces"] = contexto          # compatibilidad
    return jsonify({"conversacion": datos, "contexto": contexto})


IDENTIDAD_CASE = "case"
IDENTIDAD_CONVERSACION = "conversacion"

# Por que puede faltar la tarjeta del equipo. Son dos motivos distintos y la
# pantalla los dice distinto: uno es "todavia no cargaron el serial en el
# sistema del ISP", el otro es "no sabemos de quien es este ticket".
SIN_ONU_VINCULADA = "onu_no_vinculada"
# La ficha del servicio en el sistema del ISP NO SE PUDO LEER (no contesto,
# fallo la credencial, no aparecio la fila). No es "no tiene serial": no se
# sabe si lo tiene. Hasta el 26/11/2026 este caso salia como
# 'onu_no_vinculada' y la pantalla afirmaba que WispHub no tenia ni serial ni
# MAC de un servicio que tenia las dos cosas cargadas (servicio 3658, visto
# por el usuario en Despacho).
FICHA_NO_LEIDA = "ficha_no_leida"
# El serial que tiene el sistema del ISP no existe en el de la OLT. Casi
# siempre significa que le cambiaron el equipo al cliente y actualizaron un
# sistema y no el otro -- confirmado el 10/09/2026 sobre los cuatro casos que
# fallaban: los cuatro clientes estaban en la OLT con OTRO serial, y a dos de
# ellos les habian cambiado la ONU ese mismo dia y el anterior.
SERIAL_DESACTUALIZADO = "serial_desactualizado"
# El serial no estaba en el sistema del ISP y se encontro por la MAC del router
# (26/11/2026, ver nucleo/herramientas/onu_por_mac.py). Viaja como dato para
# que nadie lo confunda con un serial cargado: lo dijo la OLT, no el ISP.
ORIGEN_SERIAL_MAC = "mac"

# Cuanto vale el inventario de ONU antes de volver a pedirlo. La consulta trae
# 4.909 equipos en 11,7 MB y tarda 2 s: cara para hacerla al abrir cada ticket.
# Solo se paga cuando un serial NO responde, que es el 13 % de los casos.
#
# UNA HORA Y NO CINCO MINUTOS (10/11/2026). Ese export sin paginar tiene un
# cupo propio de 15 por hora que BLOQUEA al pasarse (documentado por
# SmartOLT), y lo comparten otras rutas. Cada cinco minutos podian ser 12 de
# las 15. Para proponer el equipo de un cliente por su nombre, una foto de
# hace una hora sirve igual: un cliente no cambia de nombre en la OLT.
_onus_por_olt: dict = {}
SEGUNDOS_INVENTARIO_ONU = 3600.0
# Y un fallo tambien se recuerda: sin esto, cada ficha que se abria volvia a
# intentarlo y a gastar del mismo cupo.
SEGUNDOS_FALLO_INVENTARIO = 600.0

# Que porcentaje de las palabras del nombre tiene que coincidir para proponer
# una ONU. No es un numero elegido a ojo: medido contra los cuatro casos
# reales, 0.75 acepta "BRANDON STEVEN PATERNINA POLO" contra la ficha que en la
# OLT dice "PARERNINA" -- un apellido mal tipeado, 3 de 4 palabras -- y rechaza
# "EMERSON STEVEN POLO CARRANZA", que comparte dos palabras y es otra persona.
# Con un umbral mas bajo, la pantalla ofreceria el equipo de un tercero.
UMBRAL_NOMBRE = 0.75


def identidad_del_contexto(conv: dict | None, servicio_case: str) -> dict:
    """
    Con QUE servicio se resuelve el contexto tecnico. Deterministico, sin
    ninguna aproximacion.

    Un caso importado del sistema del ISP trae su propio identificador de
    servicio y no tiene conversacion detras; uno nacido de un chat tiene la
    conversacion y no el identificador. Los dos caminos terminan en el mismo
    numero, asi que la unica pregunta real es cual gana cuando estan los dos.

        A  el del caso    manda. Lo dijo el proveedor sobre ESE ticket.
        B  el del chat    si el caso no trae nada.
        C  los dos y no coinciden -> gana A y se INFORMA la discrepancia.
        D  ninguno        sin contexto. Es lo normal en un ticket cargado a
                          mano, no un error.

    Nunca se elige por nombre, telefono ni parecido. El comentario de
    'conversacion_de_caso' ya explica por que: armar algo con el nombre abre
    la ficha de cualquier homonimo.

    EL SERIAL DE RESPALDO SOLO VALE SI ES DEL MISMO SERVICIO. La conversacion
    guarda un 'sn_onu' que corresponde al cliente que ELLA identifico; si el
    caso apunta a otro servicio, ese serial es el equipo de otra persona.
    Arrastrarlo mostraria niveles opticos ajenos con cara de dato correcto --
    y encima justo en el caso donde ya sabemos que algo no cuadra.
    """
    del_caso = str(servicio_case or "").strip()
    conv = conv or {}
    de_conv = str(conv.get("id_cliente") or "").strip()
    sn_conv = str((conv.get("datos_sesion") or {}).get("sn_onu") or "").strip()

    if del_caso and de_conv and del_caso != de_conv:
        return {"id_servicio": del_caso, "origen": IDENTIDAD_CASE,
                "sn_onu_respaldo": "",
                "conflicto": {"case": del_caso, "conversacion": de_conv}}
    if del_caso:
        return {"id_servicio": del_caso, "origen": IDENTIDAD_CASE,
                "sn_onu_respaldo": sn_conv if del_caso == de_conv else "",
                "conflicto": None}
    if de_conv:
        return {"id_servicio": de_conv, "origen": IDENTIDAD_CONVERSACION,
                "sn_onu_respaldo": sn_conv, "conflicto": None}
    return {"id_servicio": "", "origen": "", "sn_onu_respaldo": "",
            "conflicto": None}


def contexto_tecnico(config, tenant: str, identidad: dict) -> dict:
    """
    Quien es el cliente de un servicio, que equipo tiene y como esta ese
    equipo ahora. Mas los enlaces para ir a verlo sin volver a buscarlo.

    Recibe IDENTIFICADORES, no un caso ni una conversacion. Por eso sirve
    igual al detalle del CRM, a una orden de trabajo y a la API de campo, sin
    que ninguno de los tres le hable al sistema del ISP por su cuenta -- y sin
    que el nucleo tenga que saber que existe un Case, que es la regla que
    tests/test_nucleo_sin_tenants.py hace cumplir.

    EL SERIAL SE RELEE SIEMPRE, no se guarda. Medido el 10/09/2026 sobre 600
    clientes reales: el 80,8 % tiene serial cargado. El 19 % restante casi
    nunca es un servicio sin equipo -- es un serial que todavia nadie cargo
    del otro lado. Guardarlo aca convertiria a Dexter en una segunda fuente de
    verdad de un dato ajeno, con la obligacion de mantener las dos iguales.
    Releerlo no cuesta una llamada extra (la ficha del cliente se pide igual) y
    hace que el dia que alguien lo cargue, la tarjeta aparezca sola.

    Devuelve solo lo que se puede armar de verdad. Que falte algo NO es un
    error: se escala una conversacion justamente cuando el asistente no pudo
    avanzar, y muchas veces eso incluye no haber identificado al cliente.
    Medido sobre 85 conversaciones reales: 45 con cliente identificado y 12 con
    ticket. Que la pantalla diga "no disponible" es el caso NORMAL.
    """
    v = config.variables_tenant or {}
    panel = (v.get("WISPHUB_PANEL_URL") or "").rstrip("/")
    sufijo = v.get("WISPHUB_SUFIJO_USUARIO") or ""
    olt = (v.get("SMARTOLT_SUBDOMINIO") or "").rstrip("/")

    id_cliente = identidad.get("id_servicio") or ""
    enlaces: dict = {}

    if not id_cliente:
        # Sin identificador no hay a quien preguntarle, y no se llama a nadie.
        # La discrepancia, si la hubiera, viaja igual: es lo unico que se sabe.
        if identidad.get("conflicto"):
            enlaces["identidad_en_conflicto"] = identidad["conflicto"]
        return enlaces

    # El 'usuario' del sistema externo NO viene en el detalle del cliente,
    # solo en el LISTADO -- verificado el 25/08/2026: el detalle lo devuelve
    # vacio y el listado lo trae completo. Es el mismo patron que esa API
    # ya mostro otras veces: dos endpoints del mismo proveedor dicen cosas
    # distintas del mismo registro (ver la skill del proveedor en .claude/).
    ficha = _ficha_cliente(config, id_cliente, tenant)
    usuario, ip = ficha.get("usuario"), ficha.get("ip")
    # El serial VIVO del sistema del ISP manda. El de la conversacion es solo
    # respaldo, y llega hasta aca unicamente si corresponde al mismo servicio
    # (ver identidad_del_contexto).
    sn_onu = str(ficha.get("sn_onu") or identidad.get("sn_onu_respaldo") or "").strip()

    #  SIN SERIAL, LA MAC DEL ROUTER (26/11/2026). La OLT dice detras de que
    #  ONU vio la MAC que el ISP tiene cargada: 10 de 10 correctas medido el
    #  10/11/2026. La consulta va en segundo plano por el cupo del proveedor;
    #  la primera vez sale 'pendiente' y la siguiente lectura ya trae el serial.
    #  Solo con la ficha LEIDA: sin ella no se sabe si hay MAC, y decir
    #  'sin_mac' seria afirmar algo que nadie miro.
    por_mac: dict = {}
    if olt and not sn_onu and ficha:
        por_mac = _serial_por_mac(config, tenant, ficha)
        if por_mac.get("sn"):
            sn_onu = por_mac["sn"]
            enlaces["sn_onu_origen"] = ORIGEN_SERIAL_MAC
            enlaces["equipo_por_mac"] = {
                "nombre_coincide": _nombre_de_la_onu_coincide(
                    tenant, sn_onu, ficha.get("nombre") or "")}

    if panel and usuario:
        enlaces["wisphub_perfil"] = f"{panel}/clientes/ver/{usuario}/"
        if id_cliente:
            enlaces["wisphub_trafico"] = (
                f"{panel}/trafico/semana/servicio/{usuario}/{id_cliente}/")
            enlaces["wisphub_ping"] = (
                f"{panel}/clientes/ping/{usuario}/{id_cliente}/")
    if ip:
        # El router del cliente, para que entre a su configuracion. Es una IP
        # de la red del ISP: solo llega desde adentro, no desde cualquier lado.
        enlaces["router"] = f"http://{ip}"
        enlaces["ip"] = ip
    if olt and sn_onu:
        enlaces["smartolt_ont"] = f"{olt}/onu/details/{sn_onu}"
        enlaces["sn_onu"] = sn_onu
        # El estado del equipo AHORA, para no tener que salir a mirarlo.
        # Una sola vez al abrir el ticket y sin refresco automatico: quien
        # quiera el dato fresco entra por el enlace, que siempre lo esta.
        enlaces["equipo"] = _estado_equipo(config, sn_onu, tenant)
        if not enlaces["equipo"]:
            # El serial existe en el sistema del ISP y la OLT no lo conoce.
            # Antes esto se mostraba como "no se pudo leer el estado", que
            # mandaba a buscar una falla de red donde habia un dato viejo.
            candidatos = onus_del_cliente(
                _inventario_onu(config, tenant), ficha.get("nombre") or "")
            # Si el candidato es el MISMO serial, entonces no es un serial
            # viejo: la OLT lo conoce y la consulta fallo por otra cosa.
            candidatos = [c for c in candidatos
                          if c["sn"].upper() != sn_onu.upper()]
            if candidatos:
                enlaces["equipo_no_disponible"] = SERIAL_DESACTUALIZADO
                enlaces["equipo_candidatos"] = candidatos
    elif not sn_onu and not ficha:
        # No se pudo leer la ficha: no se sabe si el ISP tiene serial. Decir
        # 'onu_no_vinculada' aca era culpar a un dato que quizas esta cargado.
        enlaces["equipo_no_disponible"] = FICHA_NO_LEIDA
    elif not sn_onu:
        # El servicio esta identificado y el sistema del ISP no tiene serial.
        # No se llama a SmartOLT -- no hay con que -- y se dice POR QUE, que no
        # es lo mismo que una tarjeta vacia. Casi siempre significa que todavia
        # nadie cargo el serial, no que el cliente no tenga equipo: por eso el
        # texto de la pantalla no culpa al asistente.
        enlaces["equipo_no_disponible"] = SIN_ONU_VINCULADA
        #  Por que la MAC tampoco lo resolvio: no es lo mismo «todavia se esta
        #  buscando» que «la OLT no la ve» (equipo apagado) o «no hay MAC».
        if por_mac.get("como"):
            enlaces["busqueda_por_mac"] = por_mac["como"]

    # La ficha del cliente va aparte de los enlaces: son datos, no destinos.
    # 'sn_onu' se saca de aca porque ya viaja arriba junto a su enlace;
    # repetirlo en la tarjeta del cliente seria el mismo dato dos veces.
    if ficha:
        enlaces["cliente"] = {k: v for k, v in ficha.items()
                              if k not in ("usuario", "sn_onu", "mac_cpe")}

    # Con que servicio se resolvio todo esto, y si los dos origenes se
    # contradecian. La discrepancia viaja como DATO y no como log: quien abre
    # el ticket tiene que verla, y un log lo lee solo alguien que ya sospecha.
    enlaces["identidad"] = {"servicio": id_cliente,
                            "origen": identidad.get("origen") or ""}
    if identidad.get("conflicto"):
        enlaces["identidad_en_conflicto"] = identidad["conflicto"]

    return enlaces


def _enlaces_externos(config, conv: dict, tenant: str) -> dict:
    """El contexto tecnico de una conversacion. Envoltura de compatibilidad."""
    return contexto_tecnico(config, tenant, identidad_del_contexto(conv, ""))


# Las herramientas que dan el estado del equipo. Se piden por NOMBRE y no por
# endpoint: son las livianas (2-3 s cada una). Existe una cuarta que trae
# ademas la causa de la ultima caida, pero tarda ~10 s y el proveedor pide no
# usarla en consultas repetidas -- diez segundos al abrir cada ticket se
# sienten, y esa causa se puede ver entrando por el enlace.
#
# 'consultar_topologia_ont' entra el 05/10/2026, y lo que resuelve es una
# llamada al NOC: "¿en que caja esta y en que puerto?". Para una averia de
# señal lo primero que hace el tecnico es ir a la NAP, y la ficha le decia
# "CAJA / CTO -- Sin caja cargada" y "PUERTO PON -- Dato no disponible".
#
# EL DATO YA LLEGABA HASTA EL ULTIMO PASO. La aplicacion lee 'odb_name',
# 'board', 'port' y 'zone_name' desde hace semanas; el backend los conserva; y
# el panel de optica ya los pedia por su cuenta. Lo unico que faltaba era que
# el contexto tecnico --el que congela la orden de trabajo-- los pidiera. Es el
# cuarto caso del mismo patron en este modulo, despues de 'localidad',
# 'direccion' y 'telefono'.
#
# Es una llamada mas por ficha. Es de las livianas (verificado el 14/08/2026
# contra la instancia de Rapilink), y se paga una vez al armar la orden, no en
# cada apertura.
#
# Si la empresa no declara la herramienta, no se pide y no se rompe nada: el
# bucle de abajo saltea las que no estan. O sea que esto se enciende por
# configuracion del tenant, no por codigo.
_HERRAMIENTAS_EQUIPO = (
    "consultar_estado_ont",
    "consultar_senal_ont",
    "consultar_topologia_ont",
)

# LO QUE PUEDE SALIR DE UNA HERRAMIENTA DE EQUIPO. Fail-closed.
#
# POR QUE ESTO NO EXISTIA Y AHORA SI
# ----------------------------------
# Hasta hoy '_estado_equipo' dejaba pasar CUALQUIER campo escalar que
# devolviera la herramienta. Con las dos livianas eso no hacia daño --devuelven
# estado y niveles opticos-- pero el detalle que trae la topologia devuelve
# tambien 'name': el NOMBRE COMPLETO del cliente en el registro de la ONU. Sin
# esta lista, agregar la topologia habria metido ese nombre en el contexto que
# se CONGELA en la orden y se sincroniza al telefono.
#
# El panel de optica ya tenia su lista por esta misma razon, escrita al lado del
# mismo riesgo. Esto la pone donde faltaba.
#
# Los nombres son el contrato del motor con la pantalla: la aplicacion de campo
# lee exactamente estas claves. Un proveedor que llame distinto a sus campos se
# resuelve en el mapeo de SU herramienta, no abriendo la lista -- abrirla seria
# dejar de tener lista.
_CAMPOS_DE_EQUIPO = frozenset({
    # Estado y niveles opticos (las dos livianas de siempre).
    "onu_status", "onu_signal", "onu_signal_1310", "onu_signal_1490",
    "onu_signal_1490_veredicto", "distance", "last_status_change",
    # Topologia: donde esta conectado. Nada de esto identifica a una persona.
    "olt_id", "olt_name", "board", "port", "onu",
    "zone_name", "odb_name", "onu_type_name",
})


# UN SERIAL QUE LA OLT NO CONOCE NO SE VUELVE A PREGUNTAR CADA VEZ (09/11/2026).
#
# Cuando WispHub tiene un serial viejo o mal cargado, SmartOLT contesta 400 a las tres
# lecturas, y cada una se repite con la "forma alternativa": seis llamadas para un
# resultado que no cambia. Medido en el log del motor: el Supervisor recorre sus 15
# casos varias veces por hora y cada pasada pagaba esas seis llamadas por cada serial
# malo. SOLO se recuerda un rechazo DEFINITIVO de la OLT (400/404) en TODAS las
# herramientas: un timeout o una caida de red nunca se guardan, porque ahi si puede
# haber un dato la proxima vez. La clave lleva el serial: al corregirlo en WispHub la
# entrada deja de aplicar sola.
SEGUNDOS_SERIAL_DESCONOCIDO = 600
_MAX_SERIALES_DESCONOCIDOS = 500
_seriales_desconocidos: dict[tuple[str, str], float] = {}
_seriales_desconocidos_lock = threading.Lock()


def _serial_ya_desconocido(tenant: str, sn_onu: str) -> bool:
    with _seriales_desconocidos_lock:
        desde = _seriales_desconocidos.get((tenant, sn_onu))
        if desde is None:
            return False
        if (time.monotonic() - desde) >= SEGUNDOS_SERIAL_DESCONOCIDO:
            del _seriales_desconocidos[(tenant, sn_onu)]
            return False
        return True


def _recordar_serial_desconocido(tenant: str, sn_onu: str) -> None:
    with _seriales_desconocidos_lock:
        if len(_seriales_desconocidos) >= _MAX_SERIALES_DESCONOCIDOS:
            _seriales_desconocidos.pop(next(iter(_seriales_desconocidos)))
        _seriales_desconocidos[(tenant, sn_onu)] = time.monotonic()


def _rechazo_definitivo(e: Exception) -> bool:
    respuesta = getattr(e, "response", None)
    return getattr(respuesta, "status_code", None) in (400, 404)


def _estado_equipo(config, sn_onu: str, tenant: str) -> dict:
    """
    Estado y niveles opticos del equipo, o {} si no se pudo leer.

    Se consulta cada herramienta por separado y se sigue aunque una falle: que
    no responda la señal no tiene por que ocultar que el equipo esta en linea.
    Y si fallan las dos, la pantalla muestra el enlace igual -- sin refresco
    automatico, una tarjeta vacia no se arregla sola.
    """
    salida = {}
    if _serial_ya_desconocido(tenant, sn_onu):
        return {}
    por_nombre = {h.nombre: h for h in config.herramientas}
    intentadas = rechazadas = 0
    for nombre in _HERRAMIENTAS_EQUIPO:
        herr = por_nombre.get(nombre)
        if herr is None:
            continue
        intentadas += 1
        try:
            datos = ejecutor_http.ejecutar(
                herr, {"sn_onu": sn_onu}, tenant,
                variables_tenant=config.variables_tenant)
            if isinstance(datos, dict):
                # FAIL-CLOSED: lo que no esta nombrado no sale, aunque el
                # proveedor lo agregue mañana. Ver _CAMPOS_DE_EQUIPO.
                salida.update({k: v for k, v in datos.items()
                               if k in _CAMPOS_DE_EQUIPO
                               and isinstance(v, (str, int, float, bool))
                               and v != ""})
        except Exception as e:
            if _rechazo_definitivo(e):
                rechazadas += 1
            registrar("enlaces", "la herramienta de equipo no respondio",
                      herramienta=nombre, error=e)
    if intentadas and rechazadas == intentadas and not salida:
        _recordar_serial_desconocido(tenant, sn_onu)
    return _con_zona_declarada(salida, config)


# ---------------------------------------------------------------------------
#  UNA HORA SIN ZONA ES UNA HORA QUE NO SE PUEDE COMPARAR
# ---------------------------------------------------------------------------
#  'last_status_change' sale de get_onu_status, que lo manda en hora LOCAL de
#  la instancia del proveedor y SIN offset ('2026-08-15 18:00:25'). Otro
#  endpoint del mismo proveedor manda el mismo instante CON offset. Son dos
#  contratos distintos del mismo dato.
#
#  Eso ya costo una conclusion equivocada el 15/08/2026: se comparo un
#  'last_status_change' de las 18:00 contra timestamps de la base --que van en
#  UTC, 23:0x-- y se dio por sentado que el reinicio habia sido horas antes.
#  Eran CINCO MINUTOS, y con eso se descarto por error la causa real de un
#  caso dorado en rojo.
#
#  QUIEN NORMALIZA ES EL MOTOR, NO LA PANTALLA. El motor es el unico que sabe
#  de que proveedor vino el dato y en que zona vive esa instancia. Si la
#  aplicacion de campo aplicara un '-05:00' por su cuenta estaria codificando
#  el pais de UNA empresa, que es justo lo que ARQUITECTURA prohibe.
#
#  POR ESO LA ZONA ES CONFIGURACION. 'SMARTOLT_ZONA_HORARIA' en las variables
#  del tenant, y si no esta se cae en 'config.zona_horaria', que toda empresa
#  declara. No se fija nada en codigo: la proxima empresa puede tener su
#  instancia en otro pais y se resuelve desde la interfaz, sin un commit.
#
#  LO QUE ESTO NO HACE: inventar una zona cuando no se puede resolver. Si la
#  zona no existe en el sistema, el valor sale TAL COMO VINO. Un instante sin
#  zona que se muestra como tal es honesto; uno al que se le adivino la zona
#  afirma un momento que puede estar cinco horas corrido, y nadie lo nota.
_CAMPOS_DE_EQUIPO_CON_HORA = ("last_status_change",)


def _con_zona_declarada(equipo: dict, config) -> dict:
    """Los instantes del proveedor, con su offset explicito."""
    if not equipo:
        return equipo

    v = config.variables_tenant or {}
    nombre_zona = (v.get("SMARTOLT_ZONA_HORARIA") or "").strip() \
        or getattr(config, "zona_horaria", "") or ""
    if not nombre_zona:
        return equipo

    try:
        from zoneinfo import ZoneInfo
        zona = ZoneInfo(nombre_zona)
    except Exception as e:
        # Una zona mal escrita no puede romper el diagnostico del equipo: el
        # dato crudo sigue sirviendo, y la pantalla ya sabe distinguirlo.
        registrar("enlaces", "no se pudo resolver la zona del proveedor",
                  error=e)
        return equipo

    for clave in _CAMPOS_DE_EQUIPO_CON_HORA:
        crudo = equipo.get(clave)
        if not isinstance(crudo, str) or not crudo.strip():
            continue
        try:
            leido = datetime.fromisoformat(crudo.strip().replace(" ", "T"))
        except ValueError:
            # Un formato que no se entiende se deja como esta. Reescribirlo a
            # medias seria peor: el valor seguiria ahi y ya no se sabria que
            # no se pudo leer.
            continue
        if leido.tzinfo is None:
            leido = leido.replace(tzinfo=zona)
        equipo[clave] = leido.isoformat()
    return equipo


# Lo que la ficha del cliente aporta a la pantalla del ticket. Se nombra aca
# y no se devuelve la fila entera a proposito: ese registro trae 54 campos,
# incluidas CUATRO contraseñas y las coordenadas del domicilio (ver la skill
# del proveedor). Una lista blanca, como en todo el resto del sistema.
# 'cedula' entra por decision explicita del usuario (25/08/2026): es dato
# personal y por eso no estaba, pero quien atiende el ticket la necesita para
# confirmar con quien habla sin salir a buscarla. Va SOLO a la pantalla de un
# colaborador -- nunca a una respuesta al cliente, que sigue gobernada por la
# lista blanca del rol.
# 'sn_onu' entra el 10/09/2026: es el serial del equipo del cliente, y es la
# UNICA forma de llegar a SmartOLT -- sus once herramientas se indexan por el.
# Hasta hoy el dato pasaba por esta funcion y se tiraba, porque el serial se
# sacaba de la sesion de la conversacion; un caso importado no tiene ninguna.
# No es dato personal: identifica un aparato, no a una persona.
#
# 'telefono', 'direccion' y 'localidad' entran el 10/09/2026, por decision
# explicita y con el mismo criterio que 'cedula': son datos personales y por
# eso no estaban, pero quien atiende un ticket de campo tiene que poder llamar
# al cliente y saber a donde ir sin salir a buscarlo en otro sistema. Ademas
# son los que va a necesitar el tecnico offline cuando la orden de trabajo se
# los lleve congelados.
#
# 'localidad' y NO 'zona', que se le parece y no sirve: medido el 10/09/2026,
# 'zona' es {'id': 20049, 'nombre': 'CORTE 30 - SERVIDOR 1'} -- una zona de
# corte de facturacion, ademas anidada-- mientras que 'localidad' trae
# 'MARTHA GISELA', que es el barrio y coincide con la zona que reporta
# SmartOLT. Pedir "la zona" y agregar el campo que se llama asi habria puesto
# en pantalla algo que a un tecnico no le dice nada.
#
# 'coordenadas' entra el 05/11/2026, con el MISMO criterio y el mismo motivo
# que 'direccion': el tecnico tiene que llegar, y la direccion escrita no
# siempre alcanza -- un barrio sin nomenclatura, un predio sin numero. El dato
# ya viajaba hasta aca y se cortaba en esta tupla.
#
# ES EL DOMICILIO DE UNA PERSONA, asi que: no entra a ninguna lista blanca de
# rol (el modelo no lo ve: sigue en 'nunca_revelar'), no entra a la ficha de
# la Bandeja ('CAMPOS_FICHA_CLIENTE', mas abajo, lo deja afuera a proposito) y
# del lado del CRM no se congela el TEXTO sino el par numerico ya parseado
# -- ver 'campo/coordenadas_del_cliente.py'. Una sola representacion, y donde
# el comando de anonimizacion ya la alcanza.
_CAMPOS_FICHA = ("usuario", "ip", "estado", "nombre", "cedula", "sn_onu",
                 "telefono", "direccion", "localidad", "coordenadas",
                 #  La MAC del router (26/11/2026): con ella se busca la ONU de
                 #  un servicio sin serial. No sale en la tarjeta del cliente.
                 "mac_cpe")


def _inventario_onu(config, tenant: str) -> list:
    """
    Todas las ONU de la OLT, para poder buscar por nombre. Cacheado por proceso.

    Es la unica forma de encontrar el equipo de un cliente cuando el serial que
    tiene el sistema del ISP ya no existe: las once herramientas de la OLT se
    indexan por serial, ninguna busca por cliente.

    Se pide UNA vez cada cinco minutos y solo cuando hace falta. Ponerlo en el
    camino de cada ticket seria 11,7 MB por apertura para una respuesta que casi
    siempre no se necesita.
    """
    ahora = time.monotonic()
    entrada = _onus_por_olt.get(tenant)
    if entrada:
        vigencia = SEGUNDOS_INVENTARIO_ONU if entrada[1] else SEGUNDOS_FALLO_INVENTARIO
        if (ahora - entrada[0]) < vigencia:
            return entrada[1]

    herr = next((h for h in config.herramientas
                 if h.nombre in _HERRAMIENTAS_EQUIPO), None)
    v = config.variables_tenant or {}
    base = (v.get("SMARTOLT_SUBDOMINIO") or "").rstrip("/")
    if herr is None or not base:
        return []
    try:
        import requests

        clave = secretos.obtener(tenant, herr.auth_ref)
        if not clave:
            return []
        r = requests.get(f"{base}/api/onu/get_all_onus_details",
                         headers={herr.auth_header: clave},
                         timeout=TIMEOUT_INVENTARIO)
        r.raise_for_status()
        onus = (r.json() or {}).get("onus") or []
    except Exception as e:                                  # noqa: BLE001
        registrar("enlaces", "no se pudo leer el inventario de ONU", error=e)
        _onus_por_olt[tenant] = (ahora, [])
        return []
    _onus_por_olt[tenant] = (ahora, onus)
    return onus


TIMEOUT_INVENTARIO = 60


def _olts_del_inventario(onus: list) -> list:
    """En que OLT preguntar, sacado del inventario y no escrito a mano: el
    script de backfill tiene '[3, 4]' fijo, que es Rapilink y no otra empresa."""
    vistas = {str(o.get("olt_id")).strip() for o in onus or []
              if isinstance(o, dict) and str(o.get("olt_id") or "").strip()}
    return sorted(vistas, key=lambda x: (len(x), x))


def _consultor_por_mac(config, tenant: str):
    """La llamada a 'search_by_mac' de ESTA empresa, o None si no hay con que.

    Con la misma credencial que el inventario. La clave se lee en cada llamada,
    no se guarda en la cola: el pedido puede esperar minutos."""
    herr = next((h for h in config.herramientas
                 if h.nombre in _HERRAMIENTAS_EQUIPO), None)
    base = ((config.variables_tenant or {}).get("SMARTOLT_SUBDOMINIO") or "").rstrip("/")
    if herr is None or not base:
        return None

    def consultar(mac: str, olt_id: str) -> dict:
        clave = secretos.obtener(tenant, herr.auth_ref)
        if not clave:
            raise RuntimeError("sin credencial de SmartOLT")
        r = requests.get(f"{base}/api/onu/search_by_mac",
                         headers={herr.auth_header: clave},
                         params={"mac_address": mac, "olt_id": olt_id},
                         timeout=60)
        r.raise_for_status()
        return r.json() or {}

    return consultar


def _serial_por_mac(config, tenant: str, ficha: dict) -> dict:
    """{'sn': serial o '', 'como': ...} para un servicio sin serial en el ISP.

    Nunca espera a la OLT: devuelve lo que ya se sabe y, si no hay nada
    vigente, deja pedida la busqueda (ver nucleo/herramientas/onu_por_mac.py).
    """
    mac = onu_por_mac.mac_normalizada((ficha or {}).get("mac_cpe"))
    if not mac:
        return {"sn": "", "como": onu_por_mac.SIN_MAC}
    try:
        buscador = onu_por_mac.buscador()
        serial, como = buscador.resultado(tenant, mac)
        if como == onu_por_mac.PENDIENTE:
            consultar = _consultor_por_mac(config, tenant)
            olts = _olts_del_inventario(_inventario_onu(config, tenant)) if consultar else []
            if not olts:
                return {"sn": "", "como": onu_por_mac.SIN_OLT}
            buscador.pedir(tenant, mac, olts, consultar)
        return {"sn": serial, "como": como}
    except Exception as e:                                  # noqa: BLE001
        registrar("enlaces", "no se pudo buscar la ONU por la MAC", error=e)
        return {"sn": "", "como": onu_por_mac.SIN_RESPUESTA}


def _nombre_de_la_onu_coincide(tenant: str, sn: str, nombre: str):
    """Si el nombre de esa ONU en la OLT es el del cliente. None si no se sabe.

    Es una SEGUNDA señal, no una condicion: medido el 18/08/2026, el nombre en
    SmartOLT no se parece al de WispHub en muchos clientes reales, asi que un
    'False' no anula lo que dijo la MAC. Se lee del inventario ya guardado; no
    se sale a pedirlo para esto."""
    entrada = _onus_por_olt.get(tenant)
    buscadas = _palabras(nombre)
    if not entrada or not entrada[1] or not buscadas or not sn:
        return None
    for o in entrada[1]:
        if sn.upper() in (str(o.get("sn") or "").upper(),
                          str(o.get("unique_external_id") or "").upper()):
            tiene = _palabras(o.get("name"))
            return bool(tiene) and len(buscadas & tiene) / len(buscadas) >= UMBRAL_NOMBRE
    return None


def _palabras(nombre: str) -> set:
    """Las palabras con peso de un nombre. Las de tres letras o menos no
    distinguen a nadie ('DE', 'LA', 'DEL')."""
    from unicodedata import category, normalize

    limpio = "".join(c for c in normalize("NFD", str(nombre or "").upper())
                     if category(c) != "Mn")
    return {p for p in limpio.replace(".", " ").split() if len(p) > 3}


def onus_del_cliente(onus: list, nombre: str) -> list:
    """
    Las ONU que podrian ser de este cliente, por parecido de nombre.

    Devuelve CANDIDATAS, nunca una respuesta. Que la pantalla las muestre y
    decida una persona no es prudencia de mas: probado el 10/09/2026, una
    coincidencia laxa propone el equipo de otro cliente que comparte dos
    palabras del nombre, y mostrar su potencia optica como si fuera la del
    titular del ticket es exactamente el error que este proyecto ya decidio no
    cometer con los enlaces armados por nombre.

    Se ordenan por fecha de alta descendente: si al cliente le cambiaron el
    equipo, el nuevo es el de arriba. Pero eso es un orden, no un veredicto.
    """
    buscadas = _palabras(nombre)
    if not buscadas:
        return []
    encontradas = []
    for o in onus:
        tiene = _palabras(o.get("name"))
        if not tiene:
            continue
        comunes = len(buscadas & tiene)
        if comunes / len(buscadas) >= UMBRAL_NOMBRE:
            encontradas.append({
                "sn": str(o.get("sn") or ""),
                "nombre": str(o.get("name") or ""),
                "zona": str(o.get("zone_name") or ""),
                "alta": str(o.get("authorization_date") or "")[:10],
                "estado": str(o.get("status") or ""),
            })
    encontradas.sort(key=lambda c: c["alta"], reverse=True)
    return encontradas[:4]


def _ficha_cliente(config, id_cliente, tenant: str) -> dict:
    """
    Lo que se sabe del cliente en el sistema del ISP: como identificarlo, su
    IP, su plan y si el servicio esta al dia. Diccionario vacio si no se pudo.

    UNA sola llamada, la misma que ya hacia falta para armar los enlaces: esa
    respuesta ya trae el plan y el estado, asi que llenar la ficha entera no
    cuesta ninguna consulta extra.

    Nunca rompe el turno: si la API no responde, la pantalla muestra el ticket
    sin la ficha en vez de no mostrar el ticket.
    """
    if not id_cliente:
        return {}
    try:
        # Se elige por lo que la herramienta SABE HACER, no por su endpoint.
        # Cuatro herramientas del catalogo apuntan a la misma ruta y solo una
        # declara el filtro por identificador de servicio; las otras filtran
        # por cedula o lo inyectan de la sesion, asi que pasarles el id lo
        # descartan y devuelven el primer cliente de la empresa -- otro
        # cliente, con aspecto de respuesta correcta. Elegir "la primera que
        # coincide por endpoint" fallaba justo asi.
        herr = next((h for h in config.herramientas
                     if h.tipo == "http" and "id_servicio" in (h.filtros_verificados or {})),
                    None)
        if herr is None:
            return {}
        datos = ejecutor_http.ejecutar(
            herr, {"id_servicio": str(id_cliente)}, tenant,
            variables_tenant=config.variables_tenant)
        filas = datos.get("results") if isinstance(datos, dict) else None
        fila = (filas or [None])[0]
        if not isinstance(fila, dict):
            return {}
        ficha = {c: fila.get(c) for c in _CAMPOS_FICHA if fila.get(c)}
        # El plan viene anidado ({"id":..., "nombre":...}): se guardan LOS DOS.
        #
        # El nombre es lo unico que le dice algo a quien lee el ticket, y por
        # eso estaba solo el. El ID entra el 07/10/2026 porque el reparto
        # necesita el PRECIO del plan, y el precio vive en
        # /api/plan-internet/queue/{id}/ -- cruzar por nombre se rompe en
        # silencio el dia que alguien renombre 'PLAN ELITE' a 'PLAN ELITE 700':
        # esas ordenes dejarian de pesar en el orden sin error ni alerta.
        #
        # No es un dato personal ni un secreto: identifica un producto del
        # catalogo, el mismo que la pantalla de planes de venta ya muestra.
        plan = fila.get("plan_internet")
        if isinstance(plan, dict):
            if plan.get("nombre"):
                ficha["plan"] = plan["nombre"]
            if plan.get("id"):
                ficha["plan_id"] = plan["id"]
        return ficha
    except Exception as e:
        registrar("enlaces", "no se pudo leer la ficha del cliente", error=e)
        return {}


@app.get("/conversaciones/<id_conversacion>/mensajes")
def conversaciones_mensajes(id_conversacion):
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400

    try:
        resultado = _cuerpo_mensajes(tenant, id_conversacion)
    except RuntimeError as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 404
    except Exception as e:
        registrar("conversaciones", "fallo al leer mensajes", error=e)
        return jsonify({"error": "No se pudo leer la conversacion."}), 500

    if resultado is None:
        return jsonify({"error": f"La conversacion '{id_conversacion}' no existe."}), 404
    return jsonify(resultado)


def _cuerpo_mensajes(tenant: str, id_conversacion: str) -> dict | None:
    """
    Lo que responde GET /conversaciones/<id>/mensajes, como dato: el
    encabezado de la conversacion con lo que la pantalla necesita ya calculado
    (ventana de WhatsApp, control efectivo, reincidencia, etiquetas vigentes,
    identificadores del equipo) mas el hilo y las respuestas rapidas. None si
    la conversacion no existe o no es de esta empresa.

    Una sola definicion (11/11/2026): la ruta de siempre y /apertura la usan
    las dos. Lo que cambie aca cambia en ambas, y no puede quedar una pantalla
    leyendo una forma vieja por el camino que nadie actualizo.
    """
    resultado = persistencia.mensajes_de(tenant, id_conversacion)
    if resultado["conversacion"] is None:
        return None

    # La ventana de 24 h SOLO para WhatsApp. El simulador, la API y cualquier
    # canal futuro no tienen esta regla, y heredarla por descuido dejaria al
    # operador sin poder escribir donde nadie se lo impide.
    conv = resultado["conversacion"]
    if conv.get("canal") == "whatsapp":
        # Del NUMERO y no de esta conversacion (21/10/2026, T21): la que abre
        # una persona al escribirle a un chat cerrado no tiene todavia ningun
        # mensaje del cliente, y medida sola daba "no se sabe" -- la pantalla
        # dejaba mandar texto libre a alguien que no escribe hace dias.
        conv["ventana_whatsapp"] = whatsapp.estado_de_ventana(
            conv.get("ultimo_mensaje_cliente_numero") or conv.get("ultimo_mensaje_cliente"))
    # Quien controla HOY, ya calculado: la pantalla no reimplementa la regla.
    conv["control_efectivo"] = control_efectivo(conv)
    # REINCIDENCIA (29/10/2026): cuantas veces escribio este numero en los
    # ultimos N dias, y por que. La cuenta es del codigo; la pantalla solo la
    # dice. No poder calcularla no puede tumbar la conversacion.
    try:
        dias = int(getattr(_config_de(tenant).conversaciones, "reincidencia_dias", 0) or 0)
        conv["reincidencia"] = persistencia.reincidencia_de(tenant, id_conversacion, dias)
    except Exception as e:
        registrar("conversaciones", "no se pudo calcular la reincidencia", error=e)
        conv["reincidencia"] = None
    # Las etiquetas del equipo del chat, solo las que siguen en el catalogo
    # (11/11/2026). Mismo criterio que la cola: una borrada no se muestra.
    vigentes = {e["clave"] for e in _catalogo_de_etiquetas(tenant)}
    conv["etiquetas_del_equipo"] = [c for c in (conv.get("etiquetas_del_equipo") or [])
                                    if c in vigentes]
    # CUANDO SE PREPARO EL RESUMEN, Y QUIEN (01/12/2026). Todo None sin la
    # migracion o sin registro; la funcion nunca lanza.
    conv.update(persistencia.cuando_se_resumio(tenant, id_conversacion))

    # Los identificadores tecnicos del equipo del cliente, FILTRADOS por la
    # misma lista que decide que se persiste al verificar. 'datos_sesion'
    # guarda ademas el estado de anti-rebote (las areas ya visitadas), que es
    # del ROUTING y no del cliente: mandarlo entero seria enviar a la pantalla
    # cosas que no le tocan. Se filtra por Sesion.CAMPOS_PERSISTIBLES y no por
    # una lista escrita aca, para que el motor siga sin conocer el vocabulario
    # del tenant: 'sn_onu' es de un ISP de fibra y el proximo puede capturar
    # otra cosa -- cuando esa lista crezca, esto crece solo.
    sesion_guardada = conv.pop("datos_sesion", None) or {}
    conv["equipo"] = {c: sesion_guardada.get(c) for c in Sesion.CAMPOS_PERSISTIBLES
                      if sesion_guardada.get(c)}

    # RESPUESTAS RAPIDAS (11/11/2026): viajan con la conversacion y no con la
    # cola. La cola se relee cada 8 s y la lista no cambia en el turno; aca
    # llega una vez por apertura, sin una llamada mas al motor, que es cuando
    # el compositor la necesita. Al lado del hilo y no dentro de 'conversacion':
    # es de la empresa, no de esta conversacion. Sin config, lista vacia -- el
    # «/» no abre nada y el hilo se lee igual.
    try:
        resultado["respuestas_rapidas"] = _respuestas_rapidas_de(_config_de(tenant))
    except Exception as e:
        registrar("conversaciones", "no se pudieron leer las respuestas rapidas", error=e)
        resultado["respuestas_rapidas"] = []

    return resultado


@app.get("/conversaciones/<id_conversacion>/hilo")
def conversaciones_hilo(id_conversacion):
    """
    LA VENTANA DEL CHAT  --  21/10/2026, contrato §4.5 (C19)

    Las conversaciones ANTERIORES del mismo numero, con sus mensajes, para que
    la bandeja muestre un solo chat "como WhatsApp". La pedida no viene: esa
    la trae /mensajes, que tiene cuatro consumidores y no cambia de forma.

    Por id de conversacion y nunca por telefono: la URL termina en los logs de
    acceso. Pagina por conversacion con 'antes' (el id de la mas vieja ya
    mostrada) y 'limite' (hasta 5).

    Solo canales reales: la vista de simulacion no agrupa (los numeros de
    bateria se reutilizan y fusionarian corridas distintas).

    El log no lleva contenido ni numero: el id interno y cuantas se leyeron.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        limite = int(request.args.get("limite") or persistencia.TRAMOS_POR_PAGINA)
    except ValueError:
        return jsonify({"error": "'limite' tiene que ser un numero."}), 400
    try:
        hilo = _cuerpo_hilo(tenant, id_conversacion,
                            antes=(request.args.get("antes") or None), limite=limite)
    except RuntimeError as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 404
    except Exception as e:
        registrar("conversaciones", "fallo al leer el chat",
                  conversation_id=id_interno(id_conversacion), error=e)
        return jsonify({"error": "No se pudo leer el chat."}), 500
    if hilo is None:
        return jsonify({"error": f"La conversacion '{id_conversacion}' no existe."}), 404
    return jsonify(hilo)


def _cuerpo_hilo(tenant: str, id_conversacion: str, *, antes: str | None = None,
                 limite: int = persistencia.TRAMOS_POR_PAGINA) -> dict | None:
    """Lo que responde GET /conversaciones/<id>/hilo, como dato. None si la
    conversacion no existe. Sin argumentos, la primera pagina: lo que pide la
    pantalla al abrir, y lo que /apertura manda."""
    hilo = persistencia.hilo_del_numero(tenant, id_conversacion, antes=antes, limite=limite)
    if hilo is None:
        return None
    # 'agrupa' le dice a la pantalla si este canal es un chat: sin eso, una
    # simulada cerrada se veia como "la ultima del chat" y ofrecia escribirle.
    hilo["agrupa"] = hilo["canal"] in canales.REALES
    if not hilo["agrupa"]:
        hilo.update({"tramos": [], "hay_anteriores": False, "antes": None,
                     "mas_reciente_id": hilo["ancla"], "abiertas": [], "posteriores": [],
                     "total_tramos": 1})
    return hilo


@app.get("/conversaciones/<id_conversacion>/apertura")
def conversaciones_apertura(id_conversacion):
    """
    UNA SOLA IDA POR APERTURA  --  11/11/2026

    Todo lo que la Bandeja necesita de la base del motor para dibujar una
    conversacion, en una respuesta: el hilo (/mensajes), el chat del numero
    (/hilo), las herramientas, el relevo, el equipo, las sincronizaciones, las
    acciones y los casos del manual. Las ocho rutas siguen existiendo y
    respondiendo igual; esta las junta.

    POR QUE. Abrir una conversacion disparaba ocho lecturas EN PARALELO desde
    la pantalla, contra un motor de un proceso y 16 hilos que ademas atiende
    los turnos de WhatsApp. Cada apertura ocupaba ocho hilos y ocho sesiones de
    base a la vez; con dos personas abriendo un chat, el resto hacia cola. El
    SQL de cada una tarda 13-20 ms: lo caro no era la consulta sino los hilos y
    los pedidos HTTP. Aca es SECUENCIAL a proposito --un hilo del motor por
    apertura-- y las sesiones salen del pool, asi que ocho seguidas son
    baratas.

    Cada clave es EL MISMO cuerpo que la ruta individual (una sola definicion,
    _cuerpo_<nombre>), con los parametros por defecto. Si un panel secundario
    falla llega en null y el resto llega igual, con una linea de log de texto
    fijo; la pantalla ya sabe dejar vacio el panel que no vino. Sin mensajes no
    hay pantalla: una conversacion que no existe es 404 con codigo, y un fallo
    al leerla es 500, como en /mensajes.

    El 'codigo' del 404 es lo que distingue, desde la pantalla, "no existe" de
    "este motor todavia no tiene esta ruta" (Flask contesta 404 sin JSON): en el
    segundo caso la pantalla vuelve a las ocho lecturas y la apertura funciona
    igual que antes mientras conviven frontend nuevo y motor viejo.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400

    try:
        mensajes = _cuerpo_mensajes(tenant, id_conversacion)
    except RuntimeError as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 404
    except Exception as e:
        registrar("conversaciones", "fallo al leer mensajes", error=e)
        return jsonify({"error": "No se pudo leer la conversacion."}), 500
    if mensajes is None:
        return jsonify({"error": f"La conversacion '{id_conversacion}' no existe.",
                        "codigo": "conversacion_inexistente"}), 404

    salida: dict = {"apertura": True, "mensajes": mensajes}
    paneles = (
        ("hilo", lambda: _cuerpo_hilo(tenant, id_conversacion)),
        ("herramientas", lambda: _cuerpo_herramientas(tenant, id_conversacion)),
        ("relevo", lambda: _cuerpo_relevo(tenant, id_conversacion)),
        ("equipo", lambda: _cuerpo_equipo(tenant, id_conversacion)),
        ("sincronizaciones", lambda: _cuerpo_sincronizaciones(tenant, id_conversacion)),
        ("acciones", lambda: _cuerpo_acciones(tenant, id_conversacion)),
        ("casos", lambda: _cuerpo_casos_del_manual(tenant)),
    )
    for nombre, leer in paneles:
        try:
            salida[nombre] = leer()
        except Exception as e:
            # Texto fijo y el panel por nombre: nunca el error ni un dato de
            # la conversacion. La pantalla deja ese panel vacio y sigue.
            registrar("conversaciones", "fallo un panel de la apertura", panel=nombre,
                      conversation_id=id_interno(id_conversacion), error=e)
            salida[nombre] = None
    return jsonify(salida)


@app.get("/canales/plantillas")
def canales_plantillas():
    """
    Las plantillas que Meta tiene aprobadas para esta empresa, con su texto.

    Se consultan EN VIVO y no se cachean: una plantilla recien aprobada tiene
    que aparecer sin esperar nada, y el caso de uso --alguien mirando una
    conversacion con la ventana cerrada-- ocurre pocas veces por dia.

    Devuelve solo las APPROVED. Ofrecer una en revision seria ofrecer un
    envio que va a fallar.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
        todas = whatsapp.plantillas_aprobadas(config, tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    except Exception as e:
        return fallo(502, "plantillas_no_leidas",
                     mensaje_publico(e, "No se pudieron leer las plantillas."),
                     componente="plantillas", e=e)

    # Las que la empresa desactivo no se ofrecen (28/10/2026).
    fuera = set(config.plantillas_desactivadas or [])
    aprobadas = [p for p in todas if (p.get("estado") or "").upper() == "APPROVED"
                 and p.get("nombre") not in fuera]
    # QUE dato va en cada {{n}} de una plantilla, segun como la armo la empresa
    # en Mensajes automaticos (28/10/2026): con eso la pantalla del ticket
    # rotula los campos ("Nombre del cliente" y no "Dato 1") y llena los que
    # conoce. Si una plantilla esta en dos momentos, vale el primero.
    from nucleo.config.mensajes_catalogo import CAMPOS
    armados: dict = {}
    for evento, m in config.mensajes_automaticos.items():
        if m.plantilla and m.datos and m.plantilla not in armados:
            armados[m.plantilla] = {"evento": evento, "datos": list(m.datos)}
    return jsonify({"plantillas": aprobadas, "total_en_meta": len(todas), "armados": armados,
                    "campos": {k: e for k, (e, _ej) in CAMPOS.items()}})


@app.get("/canales/plantillas/todas")
def canales_plantillas_todas():
    """
    TODAS las plantillas de la empresa en Meta, en cualquier estado, para
    administrarlas desde Ajustes (28/10/2026). La que se manda a un cliente
    sigue saliendo de /canales/plantillas, que solo da las aprobadas.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
        fuera = set(config.plantillas_desactivadas or [])
        return jsonify({"plantillas": [{**p, "en_uso": p.get("nombre") not in fuera}
                                       for p in whatsapp.plantillas_aprobadas(config, tenant)]})
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    except Exception as e:
        return fallo(502, "plantillas_no_leidas",
                     mensaje_publico(e, "No se pudieron leer las plantillas."),
                     componente="plantillas", e=e)


@app.post("/canales/plantillas")
def canales_plantillas_crear():
    """
    Manda una plantilla nueva a revision de Meta (28/10/2026). La valida
    antes (whatsapp.armar_plantilla_nueva): el rechazo de Meta llega con un
    codigo y nada mas. Lo pide una PERSONA desde Ajustes: el autor es
    obligatorio, como todo lo que sale de Dexter hacia afuera.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    try:
        _autor_y_clave(cuerpo)
    except persistencia.AutorInvalido as e:
        return jsonify({"error": f"Autor invalido: {mensaje_publico(e, 'datos de autor incompletos')}"}), 400
    try:
        config = _config_de(tenant)
        creada = whatsapp.crear_plantilla(config, tenant, cuerpo.get("plantilla") or {})
    except whatsapp.PlantillaInvalida as e:
        return jsonify({"error": mensaje_publico(
            e, "La plantilla no es valida."),
            "codigo": "plantilla_invalida"}), 400
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    except Exception as e:
        return fallo(502, "plantilla_no_creada",
                     mensaje_publico(e, "Meta no aceptó la plantilla."),
                     componente="plantillas", e=e)
    registrar("plantillas", "plantilla mandada a revision", tenant=tenant,
              plantilla=creada["nombre"], categoria=creada["categoria"], estado=creada["estado"])
    return jsonify(creada), 201


@app.delete("/canales/plantillas/<nombre>")
def canales_plantillas_borrar(nombre):
    """Borra una plantilla de la empresa en Meta. Autor obligatorio."""
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    try:
        _autor_y_clave(cuerpo)
    except persistencia.AutorInvalido as e:
        return jsonify({"error": f"Autor invalido: {mensaje_publico(e, 'datos de autor incompletos')}"}), 400
    try:
        config = _config_de(tenant)
        whatsapp.borrar_plantilla(config, tenant, nombre)
    except whatsapp.PlantillaInvalida as e:
        return jsonify({"error": mensaje_publico(
            e, "La plantilla no es valida."),
            "codigo": "plantilla_invalida"}), 400
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    except Exception as e:
        return fallo(502, "plantilla_no_borrada",
                     mensaje_publico(e, "Meta no borró la plantilla."),
                     componente="plantillas", e=e)
    registrar("plantillas", "plantilla borrada", tenant=tenant, plantilla=nombre)
    return jsonify({"ok": True, "borrada": nombre})


@app.get("/mensajes-automaticos")
def mensajes_automaticos_listar():
    """
    Ajustes -> WhatsApp -> Mensajes automaticos (28/10/2026): cada momento del
    catalogo con los datos que ofrece, lo que la empresa configuro, y sus
    plantillas en Meta (todas, para avisar si una en uso se pauso). Si Meta no
    contesta, igual se devuelve la configuracion: la pantalla se puede abrir.
    """
    from nucleo.config.mensajes_catalogo import CAMPOS, EVENTOS, LISTOS, RESPALDOS_POR_DEFECTO, sugerencia

    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    try:
        fuera = set(config.plantillas_desactivadas or [])
        plantillas = [{**p, "en_uso": p.get("nombre") not in fuera}
                      for p in whatsapp.plantillas_aprobadas(config, tenant)]
        error_meta = None
    except Exception as e:
        registrar("mensajes", "no se pudieron leer las plantillas para Ajustes", tenant=tenant, error=e)
        plantillas, error_meta = [], "No se pudieron leer las plantillas de Meta."
    eventos = []
    for clave, ev in EVENTOS.items():
        m = config.mensajes_automaticos.get(clave)
        eventos.append({
            "clave": clave, "grupo": ev["grupo"], "etiqueta": ev["etiqueta"],
            "descripcion": ev["descripcion"], "destinatario": ev["destinatario"],
            "disparo": ev["disparo"], "campos": ev["campos"], "listo": clave in LISTOS,
            "sugerencia": sugerencia(clave),
            "config": {"activo": bool(m and m.activo), "plantilla": m.plantilla if m else "",
                       "datos": list(m.datos) if m else [],
                       "solo_a": list(m.solo_a) if m else []}})
    return jsonify({
        "eventos": eventos,
        "encuesta": {"espera_minutos": config.encuesta_whatsapp.espera_minutos},
        "suspension": _limites_suspension_json(config),
        "campos": {k: {"etiqueta": e, "ejemplo": ej} for k, (e, ej) in CAMPOS.items()},
        "respaldos": {**RESPALDOS_POR_DEFECTO, **(config.respaldos_mensajes or {})},
        "plantillas": plantillas, "error_meta": error_meta})


@app.put("/mensajes-automaticos/<evento>")
def mensajes_automaticos_guardar(evento):
    """
    Guarda un momento: {tenant, activo, plantilla, datos}. Antes de guardar lo
    compara con Meta, porque es donde el CRM anterior dejaba pasar el error:
    ENCENDIDO exige la plantilla APROBADA y tantos datos como {{n}} pide.
    Apagado se puede guardar a medias (es un borrador).
    """
    from nucleo.config.mensajes_catalogo import EVENTOS

    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    if evento not in EVENTOS:
        return jsonify({"error": f"'{evento}' no es un momento conocido."}), 404
    activo = bool(cuerpo.get("activo"))
    plantilla = (cuerpo.get("plantilla") or "").strip()
    datos = [str(d) for d in (cuerpo.get("datos") or [])]
    # Los numeros de prueba (29/10/2026): si el pedido no los trae, se
    # conservan -- el interruptor de la pantalla no los manda.
    solo_a = ([str(n) for n in (cuerpo.get("solo_a") or [])]
              if "solo_a" in cuerpo else None)
    if activo:
        try:
            config = _config_de(tenant)
            ficha = next((p for p in whatsapp.plantillas_aprobadas(config, tenant)
                          if p.get("nombre") == plantilla), None)
        except FileNotFoundError:
            return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
        except Exception as e:
            return fallo(502, "plantillas_no_leidas",
                         "No se pudo comprobar la plantilla en Meta: no se encendió.",
                         componente="mensajes", e=e)
        if ficha is None or (ficha.get("estado") or "").upper() != "APPROVED":
            return jsonify({"error": "Para encenderlo, la plantilla tiene que estar aprobada por Meta."}), 400
        if plantilla in (config.plantillas_desactivadas or []):
            return jsonify({"error": "Esa plantilla está desactivada en Plantillas: activala primero."}), 400
        if ficha.get("variables") != len(datos):
            return jsonify({"error": f"La plantilla pide {ficha.get('variables')} dato(s) y "
                                     f"elegiste {len(datos)}."}), 400
    try:
        config = editor.guardar_mensaje_automatico(tenant, evento, activo, plantilla, datos, solo_a)
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo guardar.")}), 400
    except Exception as e:
        return _error_al_guardar(e)
    olvidar_config(tenant)
    m = config.mensajes_automaticos[evento]
    return jsonify({"evento": evento, "activo": m.activo, "plantilla": m.plantilla,
                    "datos": list(m.datos), "solo_a": list(m.solo_a)})


def _limites_suspension_json(config) -> dict:
    """Horario y frecuencia del recordatorio a suspendidos, como los edita la
    pantalla (01/12/2026). Ver nucleo/seguimiento/aviso_de_suspension.py."""
    s = config.aviso_de_suspension

    def horario(h):
        return {"desde": h.desde, "hasta": h.hasta} if h else None

    return {"horario_semana": horario(s.horario_semana),
            "horario_sabado": horario(s.horario_sabado),
            "festivos_pais": s.festivos_pais, "cada_dias": s.cada_dias,
            "maximo_avisos": s.maximo_avisos, "max_dias_en_mora": s.max_dias_en_mora,
            "maximo_por_dia": s.maximo_por_dia}


@app.put("/mensajes-automaticos/suspension/limites")
def mensajes_automaticos_limites_suspension():
    """
    Horario y frecuencia del recordatorio a suspendidos (01/12/2026). Cuerpo:
    {tenant, horario_semana: {desde, hasta}, horario_sabado: {desde, hasta} |
    null, festivos_pais, cada_dias, maximo_avisos, max_dias_en_mora,
    maximo_por_dia}. Lo que falta no se toca; los rangos los valida el
    esquema (cada_dias no baja de 7: Ley 2300) y el error vuelve legible.
    """
    from nucleo.config.editor import LIMITES_SUSPENSION

    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    valores = {k: cuerpo[k] for k in LIMITES_SUSPENSION if k in cuerpo}
    if not valores:
        return jsonify({"error": "No llegó nada que guardar."}), 400
    try:
        config = editor.guardar_limites_suspension(tenant, valores)
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo guardar.")}), 400
    except Exception as e:
        return _error_al_guardar(e)
    olvidar_config(tenant)
    return jsonify(_limites_suspension_json(config))


@app.put("/encuestas/espera")
def encuestas_espera_guardar():
    """
    Cuantos minutos despues de cerrar un caso sale la encuesta (29/10/2026):
    {tenant, espera_minutos}, de 0 a 1440. Lo valida el esquema.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    try:
        minutos = int(cuerpo.get("espera_minutos"))
    except (TypeError, ValueError):
        return jsonify({"error": "La espera tiene que ser un número de minutos."}), 400
    try:
        config = editor.guardar_espera_encuesta(tenant, minutos)
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo guardar.")}), 400
    except Exception as e:
        return _error_al_guardar(e)
    olvidar_config(tenant)
    return jsonify({"espera_minutos": config.encuesta_whatsapp.espera_minutos})


@app.put("/canales/plantillas/<nombre>/uso")
def canales_plantilla_uso(nombre):
    """
    Activa o desactiva una plantilla PARA ESTA EMPRESA (28/10/2026): en Meta
    sigue igual. Desactivada no se ofrece ni se manda. Devuelve que momentos de
    Mensajes automaticos la usan, para que la pantalla lo diga: esos dejan de
    salir mientras este apagada. Cuerpo: {tenant, en_uso}.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    try:
        config = editor.guardar_uso_de_plantilla(tenant, nombre, bool(cuerpo.get("en_uso")))
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo guardar.")}), 400
    except Exception as e:
        return _error_al_guardar(e)
    olvidar_config(tenant)
    afectados = [ev for ev, m in config.mensajes_automaticos.items()
                 if m.plantilla == nombre and m.activo]
    return jsonify({"plantilla": nombre, "en_uso": nombre not in config.plantillas_desactivadas,
                    "momentos_que_la_usan": afectados})


@app.get("/canales/whatsapp/salud")
def canales_whatsapp_salud():
    """
    Como ve Meta al numero emisor: calidad, estado, nombre visible. EN VIVO,
    sin cache: lo mira una persona en Ajustes, pocas veces, y un dato de ayer
    sobre la calidad es justo el que no sirve. Ver whatsapp.salud_del_numero.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
        return jsonify(whatsapp.salud_del_numero(config, tenant))
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    except Exception as e:
        return fallo(502, "salud_no_leida",
                     mensaje_publico(e, "No se pudo leer el estado del número en Meta."),
                     componente="whatsapp", e=e)


def _autor_y_clave(campos) -> tuple[str, str, str | None]:
    """
    (autor_nombre, autor_usuario_id, clave_idempotencia) de un cuerpo JSON o
    de un formulario multipart. Levanta persistencia.AutorInvalido si falta
    el autor: un mensaje de persona sin autor no se guarda (D2). Los arma el
    proxy del frontend con la sesion autenticada, nunca el navegador.
    """
    nombre, usuario = persistencia.validar_autor(
        campos.get("autor"), campos.get("autor_usuario_id"))
    return nombre, usuario, (campos.get("clave_idempotencia") or "").strip() or None


def _exigir_control_humano(tenant: str, id_conversacion: str):
    """
    GUARDA DEL RELEVO (B3.3, contrato X25): nada que escribe una persona le
    llega al cliente mientras la conversacion la atiende la IA. Texto, media y
    plantilla la llaman ANTES de guardar nada y antes de hablar con Meta.

    Devuelve None si se puede seguir, o (respuesta, codigo) para devolver:
      409  la controla la IA -- hay que intervenir primero
      404  no existe o no es de este tenant
      503  no se pudo leer el control: falla cerrado, no se envia a ciegas

    Decide con control_efectivo() (nucleo/relevo/control.py), la misma regla
    para todas las rutas: en una conversacion de legado escalada, que todavia
    tiene control 'ia' por default, cuenta como humana y no se bloquea a quien
    la esta atendiendo. La nota interna NO pasa por aca: no sale del equipo.
    """
    #  EL ESTADO VA ANTES QUE EL CONTROL  --  21/10/2026, contrato X26.
    #  Cerrar no le quita el control a quien lo tenia: una conversacion cerrada
    #  por T16 o T17 seguia "en manos de una persona", y esta guarda le
    #  aceptaba texto, media y plantilla. Lo unico que lo impedia era que la
    #  pantalla escondia la caja de escribir. Ahora una cerrada da 409
    #  'conversacion_cerrada'; texto y plantilla lo resuelven con T21.
    try:
        control = persistencia.control_efectivo_de(tenant, id_conversacion)
    except Exception as e:
        registrar("relevo", "no se pudo leer el control", conversation_id=id_interno(id_conversacion),
                  error=e)
        return jsonify({"error": "No se pudo comprobar quien atiende la conversacion. "
                                 "No se envio nada.", "codigo": "control_desconocido"}), 503
    if control is None:
        return jsonify({"error": f"La conversacion '{id_conversacion}' no existe."}), 404
    if control == "cerrada":
        return jsonify({"error": "Esta conversacion esta cerrada.",
                        "codigo": "conversacion_cerrada"}), 409
    if control != "humano":
        return jsonify({"error": "La IA esta atendiendo esta conversacion. Para escribirle "
                                 "al cliente hay que intervenir primero.",
                        "codigo": "control_ia", "control": control}), 409
    return None


def _cerrada_en_el_medio():
    """
    La conversacion se cerro entre la guarda y el guardado (I22): no se guardo
    ni se envio nada. Mismo codigo que la guarda, para que la pantalla lo trate
    igual -- volver a enviar ya escribe con T21, en una conversacion nueva.
    """
    return jsonify({"error": "La conversacion se cerro mientras escribias. No se guardo "
                             "ni se envio nada.", "codigo": "conversacion_cerrada"}), 409


def _es_cerrada(bloqueo) -> bool:
    """Si el bloqueo de _exigir_control_humano es el de una conversacion cerrada."""
    respuesta, codigo = bloqueo
    return codigo == 409 and (respuesta.get_json(silent=True) or {}).get("codigo") == "conversacion_cerrada"


def _escribir_en_chat_cerrado(tenant: str, id_conversacion: str, contenido: str, *,
                              autor: str, autor_id: str, clave: str | None, enviar,
                              etiqueta: str, es_plantilla: bool,
                              ticket_del_caso: str | None = None):
    """
    T21 por HTTP: escribirle a un chat cuya conversacion pedida esta cerrada
    (21/10/2026, contrato C20). La decision -- precondiciones, la conversacion
    nueva, su evento y el mensaje -- vive en transiciones.abrir_por_operador;
    aca va lo que es de HTTP: la ventana de 24 h, la baja del canal y la
    entrega.

      texto     solo dentro de la ventana de 24 h del NUMERO: afuera, 409
                'fuera_de_ventana' y no se crea nada (WhatsApp lo rechazaria).
      plantilla es un envio que inicia el equipo: un numero dado de baja no
                la recibe (409 'de_baja'), igual que /avisos.

    'enviar(numero)' manda por WhatsApp y devuelve el wamid. La sesion viva
    del numero se descarta: el turno siguiente se reconstruye desde la base,
    sobre la conversacion nueva.
    """
    if not (clave or "").strip():
        return jsonify({"error": "Escribirle a un chat cerrado requiere clave_idempotencia.",
                        "codigo": "clave_requerida"}), 400
    try:
        chat = persistencia.datos_del_chat(tenant, id_conversacion)
    except Exception as e:
        registrar("relevo", "no se pudo leer el chat", conversation_id=id_interno(id_conversacion),
                  error=e)
        return jsonify({"error": "No se pudo comprobar el chat. No se envio nada.",
                        "codigo": "control_desconocido"}), 503
    if chat is None:
        return jsonify({"error": f"La conversacion '{id_conversacion}' no existe."}), 404
    # Solo un chat de verdad se continua (auditor independiente, 21/10/2026):
    # en el simulador T21 dejaba el numero de bateria en manos de una persona,
    # y la proxima corrida con ese numero no la contestaba la IA (D9).
    if chat["canal"] not in canales.REALES:
        return jsonify({"error": "Esta conversacion esta cerrada.",
                        "codigo": "conversacion_cerrada"}), 409
    if es_plantilla and chat["canal"] != "whatsapp":
        return jsonify({"error": "Las plantillas son de WhatsApp; esta "
                                 "conversacion es de otro canal."}), 400
    if chat["canal"] == "whatsapp":
        if not es_plantilla and whatsapp.estado_de_ventana(
                chat.get("ultimo_mensaje_cliente_numero")).get("abierta") is not True:
            return jsonify({"error": "Pasaron mas de 24 horas desde el ultimo mensaje del "
                                     "cliente: WhatsApp solo deja mandarle una plantilla.",
                            "codigo": "fuera_de_ventana"}), 409
        if es_plantilla:
            # Sin poder leer la baja no se manda: fallar cerrado, con un 503
            # que se explica, igual que /avisos (auditor de frontera).
            try:
                de_baja = persistencia.esta_de_baja(tenant, chat["usuario_externo"], chat["canal"])
            except Exception as e:
                registrar("relevo", "no se pudo leer la baja del canal",
                          conversation_id=id_interno(id_conversacion), error=e)
                return jsonify({"error": "No se pudo comprobar si el numero pidio no recibir "
                                         "mensajes. No se envio nada.",
                                "codigo": "baja_desconocida"}), 503
            if de_baja:
                return jsonify({"error": "Este numero pidio no recibir mensajes. No se envio nada.",
                                "codigo": "de_baja"}), 409
    try:
        r = transiciones.abrir_por_operador(tenant, id_conversacion, contenido,
                                            operador_id=autor_id, operador_nombre=autor,
                                            clave=clave)
    except Exception as e:
        registrar("relevo", "no se pudo escribir al chat cerrado",
                  conversation_id=id_interno(id_conversacion), error=e)
        return jsonify({"error": "No se pudo guardar el mensaje."}), 500
    if r.motivo == "no_existe":
        return jsonify({"error": f"La conversacion '{id_conversacion}' no existe."}), 404
    if r.motivo == "ya_hay_abierta":
        return jsonify({"error": "Este chat ya tiene una conversacion abierta: hay que "
                                 "escribir en ella.", "codigo": "hay_conversacion_abierta",
                        "conversation_id": r.datos["conversation_id"]}), 409
    if r.motivo == "clave_usada":
        return jsonify({"error": "Ese mensaje ya estaba guardado en este chat: no se volvio a "
                                 "enviar. Para escribirle de nuevo, escribi un mensaje nuevo.",
                        "codigo": "clave_usada",
                        "conversation_id": r.datos["conversation_id"]}), 409
    if r.motivo in ("clave_ajena", "no_cerrada", "sin_numero"):
        return jsonify({"error": "No se pudo escribir en este chat.", "codigo": r.motivo}), 409
    d = r.datos
    _sesiones.pop(canales.clave_sesion_de_fila(tenant, d["canal"], d["usuario_externo"]), None)
    salida = {"ok": True, "conversation_id": d["conversation_id"],
              "continua_de": d["continua_de"], "mensaje_id": d["mensaje_id"]}
    if r.motivo == "reintento":
        salida.update({"ya_existia": True, "estado_entrega": d["estado_entrega"]})
        if d["estado_entrega"] != "fallido":
            return jsonify(salida), 200
    elif ticket_del_caso:
        # Escrito desde un caso: la copia al ticket del ISP, como cualquier
        # respuesta desde un caso. La conversacion nueva no lleva ese ticket:
        # T21 no la ata a ningun caso.
        try:
            salida["copiado_al_ticket"] = operativo.responder(
                _config_de(tenant), tenant, ticket_del_caso, contenido, autor)
        except Exception as e:
            registrar("operativo", "no se pudo copiar la respuesta al ticket", error=e)
            salida["copiado_al_ticket"] = False
    if d["canal"] != "whatsapp":
        salida.update({"aceptado_por_meta": None, "aceptacion_registrada": True,
                       "resultado": "aceptado"})
        return jsonify(salida), 201
    salida.update(_entregar_y_registrar(
        tenant, d["mensaje_id"], lambda: enviar(d["usuario_externo"]), etiqueta,
        clave_salida=f"humano:{clave}", conversation_id=d["conversation_id"]))
    return jsonify(salida), 201


def _avisar_primera_respuesta(tenant: str, id_conversacion: str,
                              caso: str | None, autor: str) -> bool:
    """
    Le avisa al caso del CRM que una persona le contesto al cliente.

    El caso sale del que se respondio (desde la pantalla del ticket) o de la
    conversacion. Una conversacion sin caso no avisa nada: nadie la escalo, y
    no hay ticket que medir. Nunca rompe la respuesta: el mensaje ya salio, y
    que el indicador no se entere es un problema menor que no contestarle a
    quien espera.
    """
    try:
        caso = caso or persistencia.caso_de_conversacion(tenant, id_conversacion)
    except Exception as e:
        registrar("operativo", "no se pudo leer el caso de la conversacion",
                  conversation_id=id_interno(id_conversacion), error=e)
        return False
    if not caso:
        return False
    try:
        return operativo.sellar_primera_respuesta(
            _config_de(tenant), tenant, caso,
            datetime.now(timezone.utc).isoformat(), autor)
    except Exception as e:
        registrar("operativo", "no se pudo avisar la primera respuesta", error=e)
        return False


def _ya_guardado(destino: dict) -> bool:
    """
    True si 'destino' es un REINTENTO de un mensaje que ya existia (misma
    clave de idempotencia) y NO hay que volver a entregarlo: solo se reenvia
    lo que fallo. Un 'pendiente' sin resultado puede estar en vuelo o haber
    salido sin que se anotara; reenviarlo arriesga un duplicado ante el
    cliente, asi que tampoco se reenvia (SPEC/CONTRATO_RELEVO_IA_HUMANO.md,
    §9.5).
    """
    return bool(destino.get("existente")) and destino.get("estado_entrega") != "fallido"


@app.post("/conversaciones/<id_conversacion>/plantilla")
def conversaciones_enviar_plantilla(id_conversacion, ticket_del_caso: str | None = None,
                                    caso_del_caso: str | None = None):
    """
    Mandar una plantilla aprobada, que es la unica forma de escribirle a
    alguien con la ventana de 24 h cerrada.

    Mismo orden que responder texto: se GUARDA y despues se entrega. Lo que
    se guarda es el texto YA ARMADO con sus variables -- no el nombre de la
    plantilla-- porque el hilo tiene que mostrar lo que el cliente leyo, y
    porque el texto de una plantilla lo puede cambiar Meta despues.

    NO abre la ventana. La ventana la abre el cliente cuando responde, y
    nada mas: esto queda con rol 'assistant' (origen 'humano'), y el calculo
    de la ventana solo cuenta los mensajes del cliente.

    El canal se valida ANTES de guardar (D16): antes la fila quedaba escrita
    y recien despues se respondia 400 porque la conversacion no era de
    WhatsApp.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    nombre = (cuerpo.get("plantilla") or "").strip()
    variables = [str(v) for v in (cuerpo.get("variables") or [])]
    if not tenant or not nombre:
        return jsonify({"error": "Faltan campos: tenant, plantilla"}), 400
    try:
        autor, autor_id, clave = _autor_y_clave(cuerpo)
    except persistencia.AutorInvalido as e:
        return jsonify({"error": f"Autor invalido: {mensaje_publico(e, 'datos de autor incompletos')}"}), 400
    bloqueo = _exigir_control_humano(tenant, id_conversacion)
    # Una cerrada sigue de largo hasta tener el texto armado: la plantilla se
    # valida igual, y despues la manda T21 en una conversacion nueva.
    chat_cerrado = bool(bloqueo) and _es_cerrada(bloqueo)
    if bloqueo and not chat_cerrado:
        return bloqueo

    try:
        config = _config_de(tenant)
        disponibles = whatsapp.plantillas_aprobadas(config, tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    except Exception as e:
        return fallo(502, "plantillas_no_leidas",
                     mensaje_publico(e, "No se pudieron leer las plantillas."),
                     componente="plantillas", e=e)

    # Se vuelve a mirar la lista en vez de confiar en lo que mando la
    # pantalla: entre que se dibujo el selector y que alguien apreto Enviar
    # puede haber pasado cualquier cosa, y el nombre viaja por la red.
    elegida = next((p for p in disponibles
                    if p["nombre"] == nombre
                    and (p.get("estado") or "").upper() == "APPROVED"), None)
    if elegida is None:
        return jsonify({"error": f"'{nombre}' no es una plantilla aprobada de "
                                 f"esta cuenta."}), 400
    if nombre in (config.plantillas_desactivadas or []):
        return jsonify({"error": f"La empresa desactivó '{nombre}': no se usa."}), 400
    # Una plantilla que mezcla {{1}} con {{nombre}} no es un formato de Meta.
    # No se adivina cual de las dos lecturas vale: se rechaza, porque
    # cualquiera de las dos pondria un valor en el lugar de otro.
    if elegida.get("formato_variables") == "mixto":
        return jsonify({"error": f"'{nombre}' mezcla variables numeradas y con "
                                 f"nombre. Hay que corregirla en Meta antes de "
                                 f"poder enviarla."}), 400
    if len(variables) != elegida["variables"]:
        return jsonify({"error": f"'{nombre}' necesita {elegida['variables']} "
                                 f"variable(s) y llegaron {len(variables)}."}), 400

    texto = _armar_plantilla(elegida, variables)
    if chat_cerrado:
        return _escribir_en_chat_cerrado(
            tenant, id_conversacion, texto, autor=autor, autor_id=autor_id, clave=clave,
            enviar=lambda numero: whatsapp.enviar_plantilla_aprobada(
                config, tenant, numero, nombre, variables,
                elegida.get("idioma") or "es", plantilla=elegida),
            etiqueta=f"plantillas '{nombre}'", es_plantilla=True,
            ticket_del_caso=ticket_del_caso)

    try:
        destino = persistencia.agregar_mensaje_humano(
            tenant, id_conversacion, texto, autor, autor_usuario_id=autor_id,
            clave_idempotencia=clave, solo_canal=canales.WHATSAPP)
    except persistencia.ConversacionCerrada:
        return _cerrada_en_el_medio()
    except persistencia.CanalNoAdmite:
        return jsonify({"error": "Las plantillas son de WhatsApp; esta "
                                 "conversacion es de otro canal."}), 400
    except RuntimeError as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 404
    except Exception as e:
        registrar("plantillas", "fallo al guardar", error=e)
        return jsonify({"error": "No se pudo guardar el mensaje."}), 500
    if destino is None:
        return jsonify({"error": f"La conversacion '{id_conversacion}' no existe."}), 404
    if _ya_guardado(destino):
        return jsonify({"ok": True, "ya_existia": True, "texto": texto,
                        "mensaje_id": destino["mensaje_id"],
                        "estado_entrega": destino["estado_entrega"]}), 200

    salida = {"ok": True, "texto": texto, "mensaje_id": destino["mensaje_id"]}
    # 28/10/2026: como la respuesta de texto, la copia va al ticket del ISP
    # (el tecnico tiene que ver que se le escribio al cliente) y, si salio, es
    # la primera respuesta del caso. Antes una plantilla no hacia ninguna de
    # las dos: el ticket figuraba sin respuesta con el cliente ya avisado.
    ticket = ticket_del_caso or destino.get("ticket_operativo")
    if ticket:
        try:
            salida["copiado_al_ticket"] = operativo.responder(
                config, tenant, ticket, texto, autor)
        except Exception as e:
            registrar("operativo", "no se pudo copiar la plantilla al ticket", error=e)
            salida["copiado_al_ticket"] = False
    salida.update(_entregar_y_registrar(
        tenant, destino["mensaje_id"],
        lambda: whatsapp.enviar_plantilla_aprobada(
            config, tenant, destino["usuario_externo"], nombre, variables,
            elegida.get("idioma") or "es", plantilla=elegida),
        f"plantillas '{nombre}'"))
    if salida.get("resultado") == "aceptado":
        salida["primera_respuesta_avisada"] = _avisar_primera_respuesta(
            tenant, id_conversacion, caso_del_caso, autor)
    return jsonify(salida), 201


def _armar_plantilla(plantilla: dict, variables: list[str]) -> str:
    """
    El texto final, con los huecos reemplazados -- lo que va a leer el cliente
    y lo que queda en el hilo. Lo arma whatsapp.texto_de_plantilla (01/12/2026:
    lo usan tambien los avisos que salen como texto con la ventana abierta, y
    tiene que ser una sola cuenta).
    """
    return whatsapp.texto_de_plantilla(plantilla, variables)


@app.post("/mantenimiento/cerrar-sin-respuesta")
def mantenimiento_cerrar_sin_respuesta():
    """
    Cierra los casos donde el cliente dejo de contestar hace mas del plazo que
    declare el tenant. Sin plazo declarado no hace nada.

    Es un endpoint y no solo un hilo interno para que se pueda correr a mano
    --y sobre todo, para poder VERLO correr-- sin esperar la proxima pasada.
    """
    tenant = request.args.get("tenant") or (
        request.get_json(force=True, silent=True) or {}).get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    return jsonify(operativo.cerrar_vencidas(config, tenant))


@app.post("/mantenimiento/cerrar-inactivas-ia")
def mantenimiento_cerrar_inactivas_ia():
    """
    Cierra las conversaciones que atendio SOLO el asistente y quedaron mudas.

    Hermano de '/mantenimiento/cerrar-sin-respuesta', que solo alcanza a las
    ESCALADAS: sin este, una conversacion que la IA resolvio sola no la cierra
    nadie nunca. Medido contra produccion el 22/09/2026: 151 asi, 145 de ellas
    sin un mensaje en mas de una semana.

    'simular=1' lista las que se cerrarian sin tocarlas. Se usa primero,
    siempre: la primera corrida sobre un backlog acumulado es la unica que no
    se puede deshacer mirando despues.
    """
    tenant = request.args.get("tenant") or (
        request.get_json(force=True, silent=True) or {}).get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    simular = request.args.get("simular") in ("1", "true", "si")
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    return jsonify(operativo.cerrar_inactivas_de_ia(config, tenant, simular=simular))


@app.get("/tickets-desde-dexter/asuntos")
def tickets_desde_dexter_asuntos():
    """
    Los asuntos con que "Nuevo ticket" puede abrir el ticket en el ISP.
    Vacio = la pantalla no ofrece crearlo alla. Ver ticket_desde_dexter.py.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except Exception as e:
        return fallo(500, "config_no_cargada", "No se pudo cargar la configuracion.",
                     componente="ticket_desde_dexter", e=e)
    return jsonify({"asuntos": ticket_desde_dexter.asuntos(config, tenant)})


@app.get("/clientes/buscar")
def clientes_buscar():
    """
    El cliente de "Nuevo ticket" por servicio, cedula o nombre: solo servicio,
    nombre y estado de cada uno. Ver nucleo/seguimiento/buscar_cliente.py.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
        return jsonify(buscar_cliente.buscar(config, tenant, request.args.get("q")))
    except buscar_cliente.BusquedaInvalida as e:
        return jsonify({"error": e.codigo}), e.http
    except Exception as e:
        return fallo(502, "isp_no_contesta", "No se pudo buscar el cliente.",
                     componente="buscar_cliente", e=e)


@app.get("/servicios/<servicio>/titular")
def servicio_titular(servicio):
    """
    Nombre y estado del titular de un servicio, para que quien abre el ticket
    confirme que es el cliente correcto. Solo eso: nada de la ficha cruda.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
        datos = ticket_desde_dexter.titular(config, tenant, servicio)
    except ticket_desde_dexter.TicketNoCreado as e:
        return jsonify({"error": e.codigo}), e.http
    except Exception as e:
        return fallo(502, "isp_no_contesta", "No se pudo consultar el servicio.",
                     componente="ticket_desde_dexter", e=e)
    if datos is None:
        return jsonify({"error": "SERVICIO_NO_EXISTE"}), 404
    return jsonify(datos)


# =============================================================================
#  LA FICHA DEL CLIENTE POR SU SERVICIO  --  12/11/2026
# =============================================================================
#  Auditoria del menu (SPEC/AUDITORIA_MENU_2026-11-12.md §4 item 5): no habia
#  un lugar donde ver a UN cliente entero. Esta ruta da lo que solo el motor
#  sabe --sus conversaciones y el estado de su servicio y su equipo--; los
#  tickets, las ordenes y las solicitudes los da el CRM, y la capa servidor del
#  frontend junta las dos mitades.
#
#  EL ESTADO DEL SERVICIO SE ARMA CON `contexto_tecnico`, la MISMA funcion del
#  detalle del ticket: no se duplica la consulta al ISP ni a la OLT.
#
#  LA FICHA DE LA PERSONA, POR AREA. El criterio de que campo ve cada quien es
#  UNO y lo decide `nucleo/seguridad/ficha_por_area.py::ficha_para` (rama de
#  privacidad). Mientras ese modulo no este en el arbol, se entrega SOLO lo que
#  no es dato personal (nombre, estado, plan, localidad): fail-closed, nunca
#  la ficha entera.

#: Lo que se entrega de la ficha cuando no hay criterio por area cargado. Ni
#: cedula, ni telefono, ni direccion, ni coordenadas, ni IP.
_FICHA_SIN_CRITERIO = ("nombre", "estado", "plan", "plan_id", "localidad")

#: Lo que nunca sale de esta ruta, haya criterio o no: la IP del cliente y el
#: enlace a su router son de la red interna del ISP y nadie los pide aca.
_FUERA_DE_LA_FICHA_DEL_CLIENTE = ("ip", "router")

_SERVICIO_VALIDO = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _ficha_para_quien_mira(config, tenant: str, rol: str | None,
                           perfil: str | None, ficha: dict) -> dict:
    """La ficha de la persona recortada para quien mira. Un solo criterio: el
    de `ficha_por_area` si esta; si no, el minimo sin datos personales."""
    try:
        from nucleo.seguridad.ficha_por_area import ficha_para
    except ImportError:
        return {k: ficha[k] for k in _FICHA_SIN_CRITERIO if k in (ficha or {})}
    return ficha_para(config, tenant, rol, perfil, ficha or {})


@app.get("/clientes/<id_servicio>/ficha")
def cliente_ficha_por_servicio(id_servicio):
    """Conversaciones y estado del servicio de un cliente, por su servicio.

    Solo lectura. El tenant es el de la sesion de quien pregunta (lo manda la
    capa servidor del frontend); `rol` y `perfil` son de esa misma sesion y
    solo sirven para recortar la ficha de la persona.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    servicio = str(id_servicio or "").strip()
    if not _SERVICIO_VALIDO.match(servicio):
        return jsonify({"error": "SERVICIO_INVALIDO"}), 400

    #  Las conversaciones no dependen del ISP: si la base falla se dice, y el
    #  resto de la ficha se entrega igual.
    try:
        conversaciones = [{
            "id": str(c["id"]),
            "canal": c.get("canal"),
            "canal_operativo": c.get("canal") in canales.REALES,
            "estado": c.get("estado"),
            "etiqueta": c.get("etiqueta"),
            "motivo_escalamiento": c.get("motivo_escalamiento"),
            "escalada_a_humano": bool(c.get("escalada_a_humano")),
            "caso_id": str(c["caso_id"]) if c.get("caso_id") else None,
            "creado_en": c["creado_en"].isoformat() if c.get("creado_en") else None,
            "actualizado_en": (c["actualizado_en"].isoformat()
                               if c.get("actualizado_en") else None),
        } for c in persistencia.conversaciones_de_cliente(tenant, servicio)]
    except Exception as e:
        registrar("ficha_cliente", "no se pudieron leer las conversaciones", error=e)
        conversaciones = None

    try:
        config = _config_de(tenant)
    except Exception as e:
        registrar("ficha_cliente", "sin config del tenant", error=e)
        config = None
    contexto = {}
    if config is not None:
        try:
            contexto = contexto_tecnico(config, tenant,
                                        identidad_del_contexto(None, servicio)) or {}
        except Exception as e:
            registrar("ficha_cliente", "no se pudo armar el contexto", error=e)
            contexto = {}
    contexto = {k: v for k, v in contexto.items()
                if k not in _FUERA_DE_LA_FICHA_DEL_CLIENTE}
    if "cliente" in contexto:
        contexto["cliente"] = _ficha_para_quien_mira(
            config, tenant, request.args.get("rol"), request.args.get("perfil"),
            contexto["cliente"])
    return jsonify({"servicio": servicio, "conversaciones": conversaciones,
                    "contexto": contexto})


@app.post("/casos/<caso_id>/ticket-operativo")
def caso_crear_ticket_operativo(caso_id):
    """
    Crea en el ISP el ticket de un caso que se acaba de abrir en "Nuevo
    ticket", y ata el caso a el. Lo pide una PERSONA: el autor es obligatorio
    (D2) y es el actor de la frontera. Una sola vez por caso. Ver
    nucleo/seguimiento/ticket_desde_dexter.py.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    try:
        autor, _, _ = _autor_y_clave(cuerpo)
    except persistencia.AutorInvalido as e:
        return jsonify({"error": f"Autor invalido: {mensaje_publico(e, 'datos de autor incompletos')}"}), 400
    try:
        config = _config_de(tenant)
    except Exception as e:
        return fallo(500, "config_no_cargada", "No se pudo cargar la configuracion.",
                     componente="ticket_desde_dexter", e=e)
    try:
        resultado = ticket_desde_dexter.crear(
            config, tenant, caso_id, cuerpo.get("servicio"), cuerpo.get("asunto"),
            cuerpo.get("descripcion"), autor, archivo=cuerpo.get("archivo"),
            prioridad=cuerpo.get("prioridad"))
    except ticket_desde_dexter.TicketNoCreado as e:
        return jsonify({"error": e.codigo}), e.http
    return jsonify(resultado), 201


@app.post("/casos/<caso_id>/mensajes")
def caso_responder_humano(caso_id):
    """
    Lo mismo que responder en la conversacion, pero entrando por el CASO.

    Existe porque quien atiende trabaja en la pantalla del ticket y ahi lo que
    se conoce es el caso, no la conversacion. La alternativa era que la
    pantalla resolviera una por la otra antes de cada respuesta, y esa consulta
    sale a los sistemas del ISP a buscar la ficha del cliente y el estado del
    equipo: cuatro segundos de espera para mandar una linea de texto.
    """
    tenant = (request.get_json(force=True, silent=True) or {}).get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    destino, ticket, error = _destino_del_caso(tenant, caso_id)
    if error is not None:
        return error
    return conversaciones_responder_humano(destino, ticket_del_caso=ticket,
                                           caso_del_caso=caso_id)


@app.post("/casos/<caso_id>/plantilla")
def caso_enviar_plantilla(caso_id):
    """
    Una plantilla aprobada desde la pantalla del TICKET (28/10/2026): lo que
    queda cuando la respuesta de texto no sale porque el cliente escribio
    hace mas de 24 h. Antes la pantalla decia "no le llego al cliente" y no
    ofrecia salida; la Bandeja si podia mandar plantillas.

    Misma conversacion que la respuesta de texto (_destino_del_caso), misma
    ruta que la de la Bandeja, y la copia va al ticket de ESTE caso.
    """
    tenant = (request.get_json(force=True, silent=True) or {}).get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    destino, ticket, error = _destino_del_caso(tenant, caso_id)
    if error is not None:
        return error
    return conversaciones_enviar_plantilla(destino, ticket_del_caso=ticket,
                                           caso_del_caso=caso_id)


@app.post("/casos/<caso_id>/encuesta")
def caso_enviar_encuesta(caso_id):
    """
    La encuesta de satisfaccion de un caso cerrado, por WhatsApp (28/10/2026).

    La pide el CRM un rato despues de cerrar el caso, por la red interna.
    Decide aca: apagada, sin chat, de baja, plantilla sin aprobar o ya
    enviada -> no sale, y se dice por que. Cuerpo: {tenant, responsable_id?,
    responsable_nombre?, area?}. Ver nucleo/seguimiento/encuesta.py.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    #  Cuando se cerro el caso (29/10/2026): con eso el motor aplica la espera
    #  de la empresa. Una fecha que no se entiende se ignora -- es lo mismo que
    #  un CRM de antes, que ya espero sus 30 minutos fijos.
    cerrado_en = None
    try:
        if cuerpo.get("cerrado_en"):
            cerrado_en = datetime.fromisoformat(str(cuerpo["cerrado_en"]).replace("Z", "+00:00"))
            if cerrado_en.tzinfo is None:
                cerrado_en = cerrado_en.replace(tzinfo=timezone.utc)
    except ValueError:
        cerrado_en = None
    try:
        config = _config_de(tenant)
        resultado = encuesta.enviar(
            config, tenant, caso_id,
            responsable_id=cuerpo.get("responsable_id"),
            responsable_nombre=cuerpo.get("responsable_nombre"),
            area=cuerpo.get("area"), ticket_numero=cuerpo.get("ticket_numero"),
            cerrado_en=cerrado_en)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    except Exception as e:
        #  La base no contesto (la baja no se pudo comprobar, o no se pudo
        #  reservar): no sale nada -- falla cerrado.
        return fallo(503, "encuesta_no_enviada", "No se pudo decidir si mandar la encuesta.",
                     componente="encuesta", e=e)
    return jsonify(resultado), 200


@app.post("/avisos/evento")
def aviso_proactivo():
    """
    Un aviso que Dexter le manda a un cliente por iniciativa propia (PRD
    §8.17, Ola 2): lo pide quien detecto el hecho -- el CRM al publicar el dia,
    o al atar un caso de "Nuevo ticket" a su ticket del ISP.

    Cuerpo: {tenant, evento, clave, caso_id?, telefono?, servicio?, contexto?}.
    'clave' identifica el HECHO (una orden en una fecha): con la misma clave el
    aviso sale una sola vez, aunque el pedido llegue dos veces. 'telefono' es
    el campo crudo del ISP; el motor lo normaliza. 'servicio' es para quien no
    tiene el telefono: el motor lee la ficha del ISP, solo si le hace falta.
    Decide nucleo/seguimiento/avisos.py; esta ruta solo valida y pasa.
    """
    from nucleo.config.mensajes_catalogo import PROACTIVOS
    from nucleo.persistencia import mensajes_automaticos as registro_avisos
    from nucleo.seguimiento import mensajes_automaticos

    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant, evento = cuerpo.get("tenant"), cuerpo.get("evento")
    if not tenant or not evento:
        return jsonify({"error": "Faltan 'tenant' o 'evento'."}), 400
    contrato = PROACTIVOS.get(evento)
    if contrato is None:
        return jsonify({"error": f"'{evento}' no se pide por esta ruta."}), 400
    #  Solo los datos que este evento acepta de quien lo pide (ver el contrato
    #  en mensajes_catalogo.PROACTIVOS).
    crudo = cuerpo.get("contexto") if isinstance(cuerpo.get("contexto"), dict) else {}
    contexto = {k: v for k, v in crudo.items() if k in contrato["contexto"]}
    caso_id, telefono, servicio, clave = cuerpo.get("caso_id"), cuerpo.get("telefono"), None, None
    if contrato["destino"] == "ticket":
        numero = cuerpo.get("ticket")
        if not re.fullmatch(r"\d{1,20}", str(numero or "")):
            return jsonify({"error": "'ticket' va solo con digitos."}), 400
        #  Ni el chat de un caso ni un telefono suelto: el destino sale del
        #  servicio del ticket, que el motor confirma en el ISP.
        caso_id, telefono = None, None
    else:
        clave = cuerpo.get("clave")
        if not clave:
            return jsonify({"error": "Falta 'clave'."}), 400
    try:
        config = _config_de(tenant)
        if contrato["destino"] == "ticket":
            #  El horario ANTES de leer el ISP: fuera de hora no se le pregunta
            #  nada a WispHub para contestar "todavia no" (auditor independiente).
            espera = avisos_proactivos._segundos_hasta_el_horario(config, datetime.now(timezone.utc))
            if espera:
                return jsonify({"enviado": False, "motivo": "todavia_no", "reintentar_en": espera}), 200
            hecho = avisos_proactivos.hecho_del_ticket(
                config, str(numero),
                leer=lambda n: importacion_io.ticket_para_aviso(config, tenant, n),
                asuntos=lambda: {a["asunto"] for a in ticket_desde_dexter.asuntos(config, tenant)})
            if "clave" not in hecho:
                return jsonify(hecho), 200
            clave, servicio, contexto = hecho["clave"], hecho["servicio"], hecho["contexto"]
        resultado = avisos_proactivos.avisar(
            config, tenant, evento, str(clave),
            servicio=servicio,
            ficha_de=lambda s: importacion_io.contacto_del_servicio(config, tenant, s),
            caso_id=caso_id, telefono_crudo=telefono,
            contexto=contexto, ahora=datetime.now(timezone.utc),
            conversacion_de=lambda caso: encuestas_db.destino_del_caso(tenant, caso),
            ya_escribio=lambda numero: registro_avisos.ya_escribio(tenant, numero),
            de_baja=lambda ident: persistencia.esta_de_baja(tenant, ident, "whatsapp"),
            enviar=mensajes_automaticos.enviar)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    except Exception as e:
        #  La base no contesto (la baja no se pudo comprobar, o no se pudo
        #  reservar): no sale nada -- falla cerrado.
        return fallo(503, "aviso_no_enviado", "No se pudo decidir si mandar el aviso.",
                     componente="avisos", e=e)
    return jsonify(resultado), 200


def _caida_no_lista(config, tenant, evento) -> str | None:
    """Por que un aviso de caida no podria salir, ANTES de aprobar o de una
    tanda: lo de mensajes_automaticos.listo, y ademas el indicativo del pais.
    La caida le escribe a moviles del ISP (nunca a un chat): sin indicativo,
    cada cliente volveria con 'sin_indicativo' y la aprobacion quedaria
    gastada (auditor independiente, 31/10/2026)."""
    from nucleo.seguimiento import mensajes_automaticos

    motivo = mensajes_automaticos.listo(config, tenant, evento)
    if motivo:
        return motivo
    if not getattr(getattr(config, "autenticacion", None), "indicativo_pais", None):
        return "sin_indicativo"
    return None


def _puerto_de(cuerpo):
    """(olt, board, port) si los tres son digitos; None si no."""
    partes = tuple(str(cuerpo.get(c) or "") for c in ("olt", "board", "port"))
    return partes if all(re.fullmatch(r"\d{1,6}", x) for x in partes) else None


@app.post("/avisos/caida/afectados")
def aviso_caida_afectados():
    """
    A quien se le avisaria una caida de un puerto (PRD §8.17, Ola 2). Solo
    LEE: es lo que la persona mira antes de aprobar. Cuerpo: {tenant, olt,
    board, port}. Conteos y servicios, nunca seriales. Ver
    nucleo/seguimiento/aviso_de_caida.py.
    """
    from nucleo.seguimiento import aviso_de_caida

    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant, puerto = cuerpo.get("tenant"), _puerto_de(cuerpo)
    if not tenant or puerto is None:
        return jsonify({"error": "Faltan 'tenant' u 'olt', 'board', 'port' (digitos)."}), 400
    try:
        config = _config_de(tenant)
        resultado = aviso_de_caida.afectados(config, tenant, *puerto)
        #  Cuando cayo cada equipo es para armar la clave del lote: no sale.
        resultado = {k: v for k, v in resultado.items() if k != "cayo"}
        if not resultado.get("cargando"):
            from nucleo.seguimiento import mensajes_automaticos

            #  Cuantos por tanda (de la empresa), y si el aviso PUEDE salir:
            #  apagado o sin plantilla aprobada se dice antes de aprobar, no
            #  consumiendo la aprobacion cliente por cliente.
            resultado = {**resultado, "lote": config.aviso_de_caida.lote,
                         "no_listo": _caida_no_lista(config, tenant, aviso_de_caida.EVENTO),
                         "modo_prueba": mensajes_automaticos.en_prueba(config, aviso_de_caida.EVENTO)}
    except aviso_de_caida.CaidaNoAvisable as e:
        return jsonify({"error": e.codigo}), e.http
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    return jsonify(resultado), (202 if resultado.get("cargando") else 200)


@app.post("/avisos/caida/lote")
def aviso_caida_lote():
    """
    Manda el aviso de caida a un lote que una PERSONA aprobo (PRD §8.17).

    Cuerpo: {tenant, olt, board, port, situacion, autor, servicios[]}. La
    lista NO se le cree a quien la manda: se cruza con los afectados que el
    motor lee en este momento (aviso_de_caida.lote_confirmado). Cada aviso
    sale por la puerta comun con una clave que arma el motor con lo que el
    mismo midio -- el servicio y la hora en que cayo su equipo --, sin
    contexto ni destino de afuera: cambiar 'situacion' no repite un aviso.
    Si el aviso ya no puede salir (se apago a mitad), 409 y no se lee nada.
    Contesta {enviados, motivos, pendientes, reintentar_en, descartados}.
    """
    from nucleo.persistencia import mensajes_automaticos as registro_avisos
    from nucleo.seguimiento import aviso_de_caida, mensajes_automaticos

    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant, puerto = cuerpo.get("tenant"), _puerto_de(cuerpo)
    situacion = str(cuerpo.get("situacion") or "")
    autor = str(cuerpo.get("autor") or "").strip()
    servicios = cuerpo.get("servicios")
    if not tenant or puerto is None or not autor or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", situacion):
        return jsonify({"error": "Faltan 'tenant', el puerto, 'situacion' o 'autor'."}), 400
    if not isinstance(servicios, list) or not servicios or not all(
            re.fullmatch(r"\d{1,20}", str(x)) for x in servicios):
        return jsonify({"error": "'servicios' es una lista de numeros."}), 400
    servicios = [str(x) for x in servicios]
    try:
        config = _config_de(tenant)
        if len(servicios) > config.aviso_de_caida.lote:
            #  La empresa bajo el lote despues de aprobar: se dice cuanto es,
            #  y quien manda achica la tanda en vez de detenerse.
            return jsonify({"error": "LOTE_GRANDE", "lote": config.aviso_de_caida.lote}), 400
        no_listo = _caida_no_lista(config, tenant, aviso_de_caida.EVENTO)
        if no_listo:
            #  Se apago (o se desaprobo la plantilla) a mitad del envio: no se
            #  lee SmartOLT ni una ficha para contestar 'apagado' 25 veces.
            return jsonify({"error": f"AVISO_{no_listo.upper()}"}), 409
        vigentes = aviso_de_caida.afectados(config, tenant, *puerto)
        if vigentes.get("cargando"):
            return jsonify({"enviados": 0, "motivos": {}, "pendientes": servicios,
                            "reintentar_en": 60, "descartados": 0}), 200
        lote, descartados = aviso_de_caida.lote_confirmado(servicios, vigentes)
        cayo = vigentes.get("cayo") or {}
        ahora = datetime.now(timezone.utc)

        def avisar_uno(servicio):
            return avisos_proactivos.avisar(
                config, tenant, aviso_de_caida.EVENTO,
                aviso_de_caida.clave(servicio, cayo.get(servicio, "")),
                servicio=servicio,
                ficha_de=lambda s: importacion_io.contacto_del_servicio(config, tenant, s),
                caso_id=None, telefono_crudo=None, contexto={}, ahora=ahora,
                conversacion_de=lambda caso: None,
                ya_escribio=lambda numero: registro_avisos.ya_escribio(tenant, numero),
                de_baja=lambda ident: persistencia.esta_de_baja(tenant, ident, "whatsapp"),
                enviar=mensajes_automaticos.enviar)

        resultado = aviso_de_caida.avisar_lote(lote, avisar_uno)
    except aviso_de_caida.CaidaNoAvisable as e:
        return jsonify({"error": e.codigo}), e.http
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    except Exception as e:
        #  La base no contesto (la baja o la reserva): no sale nada.
        return fallo(503, "aviso_no_enviado", "No se pudo decidir si mandar el aviso.",
                     componente="avisos", e=e)
    #  Quien aprobo viaja como 'profile:<id>' -- un id, no un nombre --, y
    #  queda en el log de cada tanda junto a la situacion que la origino.
    registrar("avisos", "lote de aviso de caida", tenant=tenant, situacion=situacion,
              aprobo=autor[:64], enviados=resultado["enviados"],
              descartados=descartados, pendientes=len(resultado["pendientes"]))
    return jsonify({**resultado, "descartados": descartados}), 200


@app.post("/avisos/suspension/lote")
def aviso_suspension_lote():
    """
    Un lote del recordatorio de pago a los suspendidos (01/12/2026). Lo pide
    el CRM varias veces al dia; el motor decide a quien, cuanto y cuando --
    ver nucleo/seguimiento/aviso_de_suspension.py.

    Cuerpo: {tenant}. Nada mas: quien pide no elige a quien se le escribe ni
    que monto le llega. Contesta conteos, nunca servicios ni telefonos:
    {enviados, revisados, motivos, quedan[, motivo, reintentar_en]} o
    {no_listo} si el aviso no puede salir (apagado, sin plantilla...).
    """
    from nucleo.herramientas import cuenta as estado_de_cuenta
    from nucleo.persistencia import mensajes_automaticos as registro_avisos
    from nucleo.seguimiento import aviso_de_suspension as suspension
    from nucleo.seguimiento import buscar_cliente, mensajes_automaticos
    from zoneinfo import ZoneInfo

    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta 'tenant'."}), 400
    try:
        config = _config_de(tenant)
        #  Lo barato primero: apagado, sin plantilla o fuera de hora no lee
        #  el padron ni una ficha.
        no_listo = suspension.no_listo(config, tenant, mensajes_automaticos.listo)
        if no_listo:
            return jsonify({"no_listo": no_listo}), 200
        ahora = datetime.now(timezone.utc)
        c = config.aviso_de_suspension
        espera = suspension.segundos_hasta_poder(c, config.identidad.zona_horaria, ahora)
        if espera:
            return jsonify({"enviados": 0, "quedan": True, "motivo": "todavia_no",
                            "reintentar_en": espera}), 200
        candidatos = buscar_cliente.servicios_en_estado(config, tenant, c.estados)
        if candidatos is None:
            return jsonify({"enviados": 0, "quedan": True, "motivo": "cargando",
                            "reintentar_en": 120}), 200
        zona = ZoneInfo(config.identidad.zona_horaria)
        local = ahora.astimezone(zona)
        inicio_del_dia = local.replace(hour=0, minute=0, second=0, microsecond=0)
        previos = registro_avisos.avisos_de_suspension(tenant, c.max_dias_en_mora + c.cada_dias + 1)
        enviados_hoy = registro_avisos.cuantos_desde(tenant, suspension.EVENTO, inicio_del_dia)
        herr_cuenta = suspension.herramienta_de_cuenta(config)

        def ya_escribio(numero):
            return registro_avisos.ya_escribio(tenant, numero)

        def avisar_uno(clave, numero, contexto, momento):
            #  'numero' ya es el elegido (de la ficha, en forma de WhatsApp):
            #  la puerta comun lo reconoce tal cual. Ninguna conversacion.
            return avisos_proactivos.avisar(
                config, tenant, suspension.EVENTO, clave,
                caso_id=None, telefono_crudo=numero, contexto=contexto, ahora=momento,
                conversacion_de=lambda caso: None, ya_escribio=ya_escribio,
                de_baja=lambda ident: persistencia.esta_de_baja(tenant, ident, "whatsapp"),
                enviar=mensajes_automaticos.enviar)

        resultado = suspension.lote(
            config, ahora, candidatos=candidatos, previos=previos, enviados_hoy=enviados_hoy,
            memo=suspension.memo_del_dia(tenant, local.date()),
            ficha_de=lambda s: importacion_io.contacto_del_servicio(config, tenant, s,
                                                                     con_estado=True),
            cuenta_de=lambda s: estado_de_cuenta.estado_de_cuenta(
                herr_cuenta, {"id_servicio": s}, tenant, config.variables_tenant,
                catalogo=config.herramientas, hoy=local.date()),
            ya_escribio=ya_escribio, avisar_uno=avisar_uno)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    except Exception as e:
        #  La base no contesto (los previos, la baja o la reserva): no sale nada.
        return fallo(503, "aviso_no_enviado", "No se pudo decidir si mandar los recordatorios.",
                     componente="avisos", e=e)
    registrar("avisos", "lote de recordatorio a suspendidos", tenant=tenant,
              enviados=resultado["enviados"], revisados=resultado["revisados"],
              motivos=resultado["motivos"], quedan=resultado["quedan"])
    return jsonify({**resultado,
                    "modo_prueba": mensajes_automaticos.en_prueba(config, suspension.EVENTO)}), 200


@app.post("/avisos/caida/restablecida")
def aviso_caida_restablecida():
    """
    "Ya quedo restablecido" a los clientes de una caida avisada (31/10/2026).
    Cuerpo: {tenant, olt, board, port, situacion, autor, servicios[]} -- los
    que la persona aprobo para el aviso de caida. El motor manda SOLO a los
    que recibieron ese aviso y cuyo equipo ya no esta en LOS; los que siguen
    caidos vuelven en 'siguen_caidos' para pedirlos despues.
    """
    from nucleo.persistencia import mensajes_automaticos as registro_avisos
    from nucleo.seguimiento import aviso_de_caida, mensajes_automaticos

    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant, puerto = cuerpo.get("tenant"), _puerto_de(cuerpo)
    situacion = str(cuerpo.get("situacion") or "")
    autor = str(cuerpo.get("autor") or "").strip()
    servicios = cuerpo.get("servicios")
    if not tenant or puerto is None or not autor or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", situacion):
        return jsonify({"error": "Faltan 'tenant', el puerto, 'situacion' o 'autor'."}), 400
    if not isinstance(servicios, list) or not servicios or not all(
            re.fullmatch(r"\d{1,20}", str(x)) for x in servicios):
        return jsonify({"error": "'servicios' es una lista de numeros."}), 400
    servicios = [str(x) for x in servicios]
    try:
        config = _config_de(tenant)
        if len(servicios) > config.aviso_de_caida.lote:
            return jsonify({"error": "LOTE_GRANDE", "lote": config.aviso_de_caida.lote}), 400
        no_listo = _caida_no_lista(config, tenant, aviso_de_caida.EVENTO_RESTABLECIDO)
        if no_listo:
            return jsonify({"error": f"AVISO_{no_listo.upper()}"}), 409
        r = aviso_de_caida.restablecidos(
            config, tenant, *puerto, servicios,
            avisadas=lambda s: registro_avisos.caidas_avisadas(tenant, s, dias=7))
        if r.get("cargando"):
            return jsonify({"enviados": 0, "motivos": {}, "pendientes": servicios,
                            "reintentar_en": 60, "siguen_caidos": []}), 200
        listos = r["listos"]
        ahora = datetime.now(timezone.utc)

        def avisar_uno(servicio):
            return avisos_proactivos.avisar(
                config, tenant, aviso_de_caida.EVENTO_RESTABLECIDO,
                aviso_de_caida.clave_restablecida(servicio, listos[servicio]),
                servicio=servicio,
                ficha_de=lambda s: importacion_io.contacto_del_servicio(config, tenant, s),
                caso_id=None, telefono_crudo=None, contexto={}, ahora=ahora,
                conversacion_de=lambda caso: None,
                ya_escribio=lambda numero: registro_avisos.ya_escribio(tenant, numero),
                de_baja=lambda ident: persistencia.esta_de_baja(tenant, ident, "whatsapp"),
                enviar=mensajes_automaticos.enviar)

        resultado = aviso_de_caida.avisar_lote(sorted(listos), avisar_uno)
    except aviso_de_caida.CaidaNoAvisable as e:
        return jsonify({"error": e.codigo}), e.http
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    except Exception as e:
        return fallo(503, "aviso_no_enviado", "No se pudo decidir si mandar el aviso.",
                     componente="avisos", e=e)
    registrar("avisos", "lote de aviso de caida restablecida", tenant=tenant, situacion=situacion,
              aprobo=autor[:64], enviados=resultado["enviados"],
              siguen_caidos=len(r["siguen_caidos"]), sin_aviso_previo=r["sin_aviso_previo"])
    return jsonify({**resultado, "siguen_caidos": r["siguen_caidos"],
                    "sin_aviso_previo": r["sin_aviso_previo"]}), 200


@app.get("/encuestas/resumen")
def encuestas_resumen():
    """
    "Calidad de la atencion": como calificaron los clientes, en el periodo
    (por fecha de ENVIO). ?tenant&desde=AAAA-MM-DD&hasta=AAAA-MM-DD (hasta
    incluido); sin fechas, los ultimos 30 dias. Lo calcula el codigo.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        hoy = datetime.now(timezone.utc).date()
        hasta = date.fromisoformat(request.args.get("hasta") or hoy.isoformat())
        desde = date.fromisoformat(request.args.get("desde") or (hasta - timedelta(days=29)).isoformat())
    except ValueError:
        return jsonify({"error": "Las fechas van como AAAA-MM-DD."}), 400
    if desde > hasta or (hasta - desde).days > 366:
        return jsonify({"error": "El periodo va de 1 día a un año."}), 400
    try:
        config = _config_de(tenant)
        inicio = datetime.combine(desde, datetime.min.time(), tzinfo=timezone.utc)
        fin = datetime.combine(hasta + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)
        resumen = encuestas_db.resumir(encuestas_db.filas(tenant, inicio, fin),
                                       config.encuesta_whatsapp.satisfecho_desde)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    except Exception as e:
        return fallo(500, "resumen_no_calculado", "No se pudo calcular el resumen.",
                     componente="encuesta", e=e)
    return jsonify({"desde": desde.isoformat(), "hasta": hasta.isoformat(),
                    "activa": bool((config.mensajes_automaticos.get(encuesta.EVENTO)
                                    or MensajeAutomaticoVacio).activo),
                    "satisfecho_desde": config.encuesta_whatsapp.satisfecho_desde,
                    **resumen})


def _destino_del_caso(tenant: str, caso_id: str):
    """
    (conversacion, ticket_del_isp, None) a la que escribirle desde un caso, o
    (None, None, respuesta_de_error). La comparten la respuesta de texto y la
    plantilla: las dos tienen que ir al MISMO chat.
    """
    try:
        datos = persistencia.conversacion_de_caso(tenant, caso_id)
    except Exception as e:
        registrar("conversaciones", "fallo al resolver el caso", caso_id=caso_id, error=e)
        return None, None, (jsonify({"error": "No se pudo resolver la conversacion."}), 500)
    if not datos:
        # No es un error: un ticket cargado a mano no tiene conversacion
        # detras, y quien responde ahi no le esta hablando a nadie por chat.
        return None, None, (jsonify({"error": "Este caso no vino de una conversacion.",
                                     "sin_conversacion": True}), 404)
    # EL CASO APUNTA A UNA CONVERSACION QUE PUEDE ESTAR CERRADA (auditor
    # independiente, 21/10/2026). Antes de X26 la respuesta se escribia en la
    # cerrada; con X26 la primera abria una nueva por T21 sin copiar al ticket
    # del ISP, y la segunda chocaba con esa misma nueva (409) -- y la pantalla
    # del ticket lo tragaba. Ahora, como en el chat: si el numero ya tiene una
    # abierta, se escribe en ella (con sus guardas: si la atiende la IA, 409);
    # si no, T21. Y la copia va al ticket de ESTE caso, que es donde se
    # escribio.
    #
    # El chat se lee SOLO si la del caso esta cerrada: con una abierta el
    # camino es el de siempre, sin una lectura mas. Si el control no se puede
    # leer, sigue de largo: la guarda de la ruta lo vuelve a leer y falla
    # cerrado (503) con su propio mensaje.
    destino, ticket = str(datos["id"]), None
    try:
        cerrada = persistencia.control_efectivo_de(tenant, destino) == "cerrada"
    except Exception:
        cerrada = False
    if cerrada:
        try:
            chat = persistencia.datos_del_chat(tenant, destino)
        except Exception as e:
            registrar("conversaciones", "fallo al leer el chat del caso", caso_id=caso_id, error=e)
            return None, None, (jsonify({"error": "No se pudo comprobar el chat. No se envio nada.",
                                         "codigo": "control_desconocido"}), 503)
        if chat and chat.get("abierta_id"):
            destino = str(chat["abierta_id"])
        ticket = (chat or {}).get("ticket_operativo")
    return destino, ticket, None


@app.post("/conversaciones/<id_conversacion>/mensajes")
def conversaciones_responder_humano(id_conversacion, ticket_del_caso: str | None = None,
                                    caso_del_caso: str | None = None):
    """
    Un agente humano responde directo en una conversacion ya escalada -- sin
    pasar por el modelo. Distinto de /chat: eso simula al cliente escribiendo
    y le contesta el bot; esto es la respuesta de la persona que tomo el
    caso, tal cual la tipeo.

    GUARDAR NO ES ENTREGAR
    ----------------------
    Se guarda primero y se entrega despues, y el resultado de la entrega viaja
    en la respuesta ('entregado' / 'aviso'). Una respuesta que se ve en la
    bandeja pero nunca salio es peor que un error visible: el agente cree que
    ya atendio y el cliente sigue esperando. El caso mas comun no es una caida
    sino la ventana de 24 h de WhatsApp -- ver nucleo/canales/whatsapp.py.

    El orden importa: si se enviara primero y guardara despues, un fallo al
    guardar dejaria un mensaje que el cliente recibio y que no figura en
    ningun lado.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    contenido = cuerpo.get("mensaje")
    # Si con esta respuesta la persona da por terminada su parte. Lo elige
    # ella: acaba de hacer el trabajo y sabe si le quedo algo preguntado al
    # cliente. Ver devolver_al_asistente().
    devolver = bool(cuerpo.get("devolver_al_asistente"))
    if not tenant or not contenido:
        return jsonify({"error": "Faltan campos: tenant, mensaje"}), 400
    # Quien contesta, OBLIGATORIO (D2). Lo manda el proxy porque el motor no
    # lee las tablas del CRM; firma la copia al ticket del ISP (ahi toda
    # respuesta queda a nombre de la cuenta de la API key) y el historial que
    # ve el modelo.
    try:
        autor, autor_id, clave = _autor_y_clave(cuerpo)
    except persistencia.AutorInvalido as e:
        return jsonify({"error": f"Autor invalido: {mensaje_publico(e, 'datos de autor incompletos')}"}), 400
    # T6 sin clave no se puede reintentar sin arriesgar un segundo mensaje al
    # cliente, y el reintento es justo lo que recupera una devolucion cortada a
    # la mitad. Se exige antes de escribir nada, y se dice por que.
    if devolver and not (clave or "").strip():
        return jsonify({"error": "Devolver al asistente requiere clave_idempotencia.",
                        "codigo": "clave_requerida"}), 400
    bloqueo = _exigir_control_humano(tenant, id_conversacion)
    if bloqueo and _es_cerrada(bloqueo):
        # T21: escribirle a un chat cerrado abre una conversacion nueva. Sin
        # "responder y devolver" en este paso: la nueva nace en manos de quien
        # escribe, y devolverla a la IA es T7, despues.
        if devolver:
            return jsonify({"error": "En un chat cerrado no se puede responder y devolver "
                                     "a la vez: primero se escribe, despues se devuelve.",
                            "codigo": "devolver_no_disponible"}), 400
        return _escribir_en_chat_cerrado(
            tenant, id_conversacion, contenido, autor=autor, autor_id=autor_id, clave=clave,
            enviar=lambda numero: whatsapp.enviar_texto(_config_de(tenant), tenant, numero,
                                                        contenido),
            etiqueta=f"conversaciones '{id_conversacion}'", es_plantilla=False,
            ticket_del_caso=ticket_del_caso)
    if bloqueo:
        return bloqueo

    try:
        destino = (transiciones.solicitar_devolucion(
            tenant, id_conversacion, contenido, operador_id=autor_id,
            operador_nombre=autor, clave=clave)
                   if devolver else persistencia.agregar_mensaje_humano(
                       tenant, id_conversacion, contenido, autor,
                       autor_usuario_id=autor_id, clave_idempotencia=clave))
    except persistencia.ConversacionCerrada:
        return _cerrada_en_el_medio()
    except RuntimeError as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 404
    except Exception as e:
        registrar("conversaciones", "fallo al guardar respuesta humana", error=e)
        return jsonify({"error": "No se pudo guardar la respuesta."}), 500

    if destino is None:
        return jsonify({"error": f"La conversacion '{id_conversacion}' no existe."}), 404
    if _ya_guardado(destino):
        # Reintento de un mensaje que no fallo: ni otra fila, ni otra copia al
        # ticket, ni otra entrada al historial, ni otro envio.
        #
        # El estado de la FILA no alcanza para decidir. Un 'pendiente' puede ser
        # "el proceso se cayo antes de hablar con Meta" o "Meta acepto y el
        # proceso se cayo antes de anotarlo": lo primero no ocurrio, lo segundo
        # si le llego al cliente, y la fila los escribe igual. El desempate esta
        # en whatsapp_salidas, que es lo unico que se reservo ANTES del POST.
        estado_previo = destino["estado_entrega"]
        if estado_previo in ("enviado", "entregado", "leido"):
            # La fila ya lleva el sello durable: Meta acepto y quedo anotado.
            entrega = {"resultado": "aceptado", "aceptado_por_meta": True,
                       "aceptacion_registrada": True}
        else:
            entrega = _salida_previa(tenant, f"humano:{clave}")
        aceptado = entrega["resultado"] == "aceptado" and entrega["aceptacion_registrada"]
        devuelto = False
        if devolver and aceptado:
            r = transiciones.devolver_a_ia(
                tenant, id_conversacion, operador_id=autor_id,
                operador_nombre=autor, clave=f"devolver:{clave}")
            devuelto = r.aplicada or r.motivo == "reintento"
            if devuelto:
                clave_viva = canales.clave_sesion_de_fila(
                    tenant, destino.get("canal"), destino["usuario_externo"])
                if clave_viva in _sesiones:
                    _sesiones[clave_viva]["escalada"] = False
        elif devolver:
            # B1/B2: el primer intento se corto sin dejar rastro. Sin esto la
            # conversacion queda con el control humano correcto pero SIN una
            # sola linea que diga que alguien quiso devolverla y no se pudo --
            # y el operador no tiene como saber que su accion no llego.
            transiciones.registrar_devolucion_fallida(
                tenant, id_conversacion, destino["mensaje_id"],
                operador_id=autor_id, operador_nombre=autor,
                resultado=entrega["resultado"], clave=f"fallo:{clave}")
        return jsonify({"ok": True, "ya_existia": True,
                        "mensaje_id": destino["mensaje_id"],
                        "estado_entrega": estado_previo,
                        "resultado": entrega["resultado"],
                        "aceptado_por_meta": entrega["aceptado_por_meta"],
                        "aceptacion_registrada": entrega["aceptacion_registrada"],
                        "devuelto_al_asistente": devuelto}), 200
    reintento = bool(destino.get("existente"))

    # «QUEDA EN ESPERA» -- la opcion de T5 (29/10/2026). Con texto abre o
    # renueva el pendiente interno; sin el, cierra el que habia ("sin la
    # marca: cierra el pendiente interno previo", contrato §6). No va con
    # "responder y devolver": esa deja la conversacion a la IA. Un fallo aca
    # no tumba la respuesta, que ya esta guardada: queda en el log.
    if not devolver:
        try:
            transiciones.marcar_pendiente_interno(
                tenant, id_conversacion, nota=cuerpo.get("pendiente_interno"),
                operador_id=autor_id, operador_nombre=autor,
                hasta=_hora_iso(cuerpo.get("pendiente_interno_hasta")),
                clave=f"pendiente:{clave}" if clave else None)
        except Exception as e:
            registrar("conversaciones", "no se pudo marcar el pendiente interno", error=e)

    # Lo que escribio la persona entra al HISTORIAL que ve el modelo, marcado
    # como suyo.
    #
    # Sin esto el asistente no se entera de nada: el mensaje se guarda en la
    # base, le llega al cliente, y el modelo sigue la conversacion donde la
    # dejo. Paso el 28/08/2026 -- el colaborador escribio "ya se realizo su
    # cambio de contraseña, confirmeme", el cliente contesto "listo, ya
    # quedaron conectados los celulares", y el asistente le repitio que
    # estaba esperando a un compañero para aplicarlo. Contradijo a su propio
    # equipo delante del cliente.
    #
    # Va con rol 'assistant' porque es el mismo lado del canal --el cliente ve
    # un solo interlocutor-- pero con el nombre adelante, que es lo que le
    # permite al modelo NO confundirlo con algo que dijo el. Y como la
    # transcripcion del caso sale de este mismo historial, en el ticket
    # tambien queda claro quien escribio cada cosa.
    clave_sesion = canales.clave_sesion_de_fila(
        tenant, destino.get("canal"), destino["usuario_externo"])
    if clave_sesion in _sesiones and not reintento:
        # La misma regla que la reconstruccion tras un reinicio: en vivo y
        # reconstruido el modelo ve exactamente lo mismo (D8).
        _sesiones[clave_sesion]["historial"].append(
            regla_historial.entrada("assistant", "humano", contenido, autor))

    salida = {"ok": True, "aceptado_por_meta": False,
              "aceptacion_registrada": False, "resultado": None,
              "devuelto_al_asistente": False}

    # La misma respuesta, copiada al ticket del sistema del ISP. Va aparte de
    # la entrega al cliente y no la condiciona: que la operacion no se entere
    # es un problema, pero uno menor que no contestarle a quien espera.
    # Desde un caso, al ticket de ESE caso aunque se haya escrito en otra
    # conversacion del mismo chat (ver caso_responder_humano).
    ticket = ticket_del_caso or destino.get("ticket_operativo")
    if ticket and not reintento:
        try:
            config = _config_de(tenant)
            salida["copiado_al_ticket"] = operativo.responder(
                config, tenant, ticket, contenido, autor)
        except Exception as e:
            registrar("operativo", "no se pudo copiar la respuesta al ticket", error=e)
            salida["copiado_al_ticket"] = False

    if destino["canal"] != "whatsapp":
        # El simulador y la API no tienen a donde entregar: la conversacion se
        # lee desde la misma pantalla. No es un fallo.
        salida["aceptado_por_meta"] = None
        salida["aceptacion_registrada"] = True
        salida["resultado"] = "aceptado"
        if devolver:
            r = transiciones.devolver_a_ia(
                tenant, id_conversacion, operador_id=autor_id,
                operador_nombre=autor, clave=f"devolver:{clave}")
            salida["devuelto_al_asistente"] = r.aplicada or r.motivo == "reintento"
            # La sesion viva tambien: sin esto la base dice 'ia' y la sesion en
            # memoria sigue en pausa, asi que el asistente no reanuda hasta que
            # se reconstruya. Los otros dos caminos de T6 ya lo hacen; este se
            # quedaba afuera.
            if salida["devuelto_al_asistente"] and clave_sesion in _sesiones:
                _sesiones[clave_sesion]["escalada"] = False
        salida["primera_respuesta_avisada"] = _avisar_primera_respuesta(
            tenant, id_conversacion, caso_del_caso, autor)
        return jsonify(salida), 201

    # 201 aunque la entrega falle: el mensaje SI quedo guardado, y el agente
    # tiene que verlo en el hilo. Lo que no ocurrio es la entrega, y eso se dice
    # con todas las letras (aviso + fila en 'fallido') en vez de devolver un
    # error que sugiera que se perdio todo. El wamid queda sellado en la fila:
    # es la unica clave con la que despues se casan los acuses del webhook.
    salida["mensaje_id"] = destino["mensaje_id"]
    salida.update(_entregar_y_registrar(
        tenant, destino["mensaje_id"],
        lambda: whatsapp.enviar_texto(_config_de(tenant), tenant,
                                      destino["usuario_externo"], contenido),
        f"conversaciones '{id_conversacion}'", clave_salida=f"humano:{clave}",
        conversation_id=id_conversacion))
    # LA PRIMERA RESPUESTA CUENTA CUANDO SALIO, NO CUANDO SE GUARDO. Con la
    # ventana de 24 h cerrada el mensaje queda en el hilo y al cliente no le
    # llega: contarlo como respuesta escondería justo ese problema.
    if salida["resultado"] == "aceptado":
        salida["primera_respuesta_avisada"] = _avisar_primera_respuesta(
            tenant, id_conversacion, caso_del_caso, autor)
    if devolver:
        if salida["resultado"] == "aceptado" and salida["aceptacion_registrada"]:
            # T6 paso 4: solo después del commit que guardó el wamid.
            r = transiciones.devolver_a_ia(
                tenant, id_conversacion, operador_id=autor_id,
                operador_nombre=autor, clave=f"devolver:{clave}")
            salida["devuelto_al_asistente"] = r.aplicada or r.motivo == "reintento"
            if salida["devuelto_al_asistente"] and clave_sesion in _sesiones:
                _sesiones[clave_sesion]["escalada"] = False
        else:
            transiciones.registrar_devolucion_fallida(
                tenant, id_conversacion, destino["mensaje_id"],
                operador_id=autor_id, operador_nombre=autor,
                resultado=salida["resultado"], clave=f"fallo:{clave}")
    return jsonify(salida), 201


@app.get("/conversaciones/<id_conversacion>/herramientas")
def conversaciones_herramientas(id_conversacion):
    """
    Que hizo el agente en esta conversacion -- para el panel "Ver proceso"
    de un supervisor. Solo lectura, mismo criterio de auditoria que el
    resto: nombre de la herramienta y resultado, nunca el dato consultado.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400

    try:
        return jsonify(_cuerpo_herramientas(tenant, id_conversacion))
    except RuntimeError as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 404
    except Exception as e:
        registrar("conversaciones", "fallo al leer herramientas", error=e)
        return jsonify({"error": "No se pudo leer el registro de herramientas."}), 500


def _cuerpo_herramientas(tenant: str, id_conversacion: str) -> dict:
    """Lo que responde GET /conversaciones/<id>/herramientas, como dato."""
    llamadas = persistencia.herramientas_de(tenant, id_conversacion)

    # El diagnostico se cuenta ACA y no en la pantalla: distinguir un bloqueo
    # de un fallo depende de una columna de la base, y si la pantalla lo
    # dedujera del texto del error habria que mantener esa regla en dos
    # lugares. La pantalla dibuja tres numeros; no decide cual es cual.
    #
    # Tres categorias y no cuatro. 'bloqueada' e 'intento no ejecutado' son la
    # misma cosa vista desde dos lados -- el codigo freno la accion-- y
    # separarlas obligaba a explicar una diferencia que no existe.
    return {
        "herramientas": llamadas,
        "diagnostico": {
            # Corrio y devolvio datos.
            "normales": sum(1 for l in llamadas if l["exito"]),
            # El CODIGO la freno: identidad sin verificar, precondicion sin
            # cumplir, accion que corta el servicio sin confirmar. NO es un
            # fallo -- es la proteccion funcionando-- y por eso se cuenta
            # aparte y no ensucia la tasa de error.
            "bloqueadas": sum(1 for l in llamadas if l.get("es_bloqueo")),
            # El sistema externo fallo: timeout, credencial, HTTP 400. Aca si
            # hay algo roto, y quien atiende tiene que reportarlo.
            "errores": sum(1 for l in llamadas
                           if not l["exito"] and not l.get("es_bloqueo")),
        },
    }


@app.get("/conversaciones/<id_conversacion>/sincronizaciones")
def conversaciones_sincronizaciones(id_conversacion):
    """
    Que efectos externos de esta conversacion quedaron sin hacer (B4).

    Solo lectura y SIN 'datos_intencion': lo que la pantalla necesita es que
    falto y si alguien tiene que mirarlo, no los parametros con los que se iba
    a hacer. Tampoco sale nunca el cuerpo de la respuesta del sistema externo
    -- de el solo se guarda el codigo (X19).

    Esta ruta NO reintenta nada. El reconciliador (T20) corre aparte con su
    propia cadencia, y lo que quedo 'desconocida' no vuelve a intentarse solo:
    espera a una persona, que es justo lo que este panel deja ver.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400

    try:
        return jsonify(_cuerpo_sincronizaciones(tenant, id_conversacion))
    except RuntimeError as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 404
    except Exception as e:
        registrar("reconciliador", "fallo al leer las sincronizaciones",
                  conversation_id=id_interno(id_conversacion), error=e)
        return jsonify({"error": "No se pudo leer el estado de sincronizacion."}), 500


def _cuerpo_sincronizaciones(tenant: str, id_conversacion: str) -> dict:
    """Lo que responde GET /conversaciones/<id>/sincronizaciones, como dato."""
    return {"sincronizaciones": persistencia.sincronizaciones_de(tenant, id_conversacion)}


@app.get("/conversaciones/<id_conversacion>/acciones")
def conversaciones_acciones(id_conversacion):
    """
    Las acciones que la IA propuso en esta conversacion, con su estado REAL (B5).

    Antes de B5 una accion terminaba en 'aprobada' y nada mas -- que es lo que
    alguien decidio, no lo que paso. Ahora el estado dice como termino:
    ejecutada_ok, ejecutada_fallo, vencida o desconocida. Decir 'aprobada' de
    algo que fallo es afirmar un efecto que no ocurrio.

    Solo lectura y SIN 'argumentos': ahi estan los valores reales con los que
    se iba a escribir afuera. Para decidir alcanza el resumen.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400

    try:
        return jsonify(_cuerpo_acciones(tenant, id_conversacion))
    except RuntimeError as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 404
    except Exception as e:
        registrar("acciones", "fallo al leer las acciones de la conversacion",
                  conversation_id=id_interno(id_conversacion), error=e)
        return jsonify({"error": "No se pudieron leer las acciones."}), 500


def _cuerpo_acciones(tenant: str, id_conversacion: str) -> dict:
    """Lo que responde GET /conversaciones/<id>/acciones, como dato."""
    return {"acciones": persistencia.acciones_de_conversacion(tenant, id_conversacion)}


"""
Los campos de la ficha del cliente que la Bandeja puede mostrar.

Es una lista blanca EXPLICITA y no la del rol: 'campos_permitidos' del rol
decide que ve el MODELO, y esto decide que ve una PERSONA autenticada en la
pantalla. Son dos preguntas distintas y mezclarlas haria que ampliar una
ampliara la otra sin que nadie lo decida.

Lo que NO esta, y por que: contrasenas de cualquier tipo, coordenadas y
cualquier campo de red del equipo. La ficha responde "quien es este cliente y
como esta su servicio", no "como entro a su router".
"""
#  Importado aca y no arriba (12/11/2026): todo lo de la ficha por area vive
#  en este bloque contiguo, para que el archivo compartido se fusione limpio.
from nucleo.seguridad import ficha_por_area                     # noqa: E402

CAMPOS_FICHA_CLIENTE = (
    "id_servicio", "nombre", "cedula", "estado", "telefono", "email",
    "direccion", "localidad", "ciudad", "plan_internet", "zona",
    "fecha_instalacion", "estado_facturas", "saldo", "fecha_corte",
)


@app.get("/conversaciones/<id_conversacion>/cliente")
def conversaciones_cliente(id_conversacion):
    """
    La ficha del cliente, LEIDA EN VIVO del sistema del ISP.

    POR QUE EN VIVO Y NO GUARDADA
    -----------------------------
    El plan, el estado del servicio, el saldo y la fecha de corte cambian sin
    que esta conversacion se entere. Una copia guardada envejece en silencio,
    y en esta pantalla se usa para decidir: decirle a alguien que el cliente
    esta al dia cuando lleva dos meses cortado es peor que no decirle nada.
    Ademas, el PRD prohibe persistir las respuestas crudas de la API externa
    -- traen contrasenas, GPS y documento.

    Por eso esta ruta lee y devuelve, sin escribir una sola fila.

    REUSA LA HERRAMIENTA DEL TENANT, NO UNA URL PROPIA
    --------------------------------------------------
    Llama a 'consultar_cliente' tal como esta declarada en la config de la
    empresa. Eso no es comodidad: es lo que hace que el subdominio, la
    credencial (auth_ref) y el filtro verificado salgan de la configuracion
    del tenant y no de una constante en este archivo. Una empresa nueva se
    conecta editando su config, sin tocar codigo -- que es la regla de
    arquitectura del repo.

    Si la empresa no declara la herramienta, o no tiene cargada la credencial,
    NO es un error del servidor: es que este tenant todavia no tiene conectado
    su sistema. Se contesta 200 con 'disponible: false' y el motivo, y la
    pantalla dibuja un estado vacio honesto en vez de un error rojo.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400

    try:
        identidad = persistencia.identidad_de_conversacion(tenant, id_conversacion)
    except RuntimeError as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 404
    except Exception as e:
        registrar("cliente", "fallo al leer la identidad de la conversacion",
                  conversation_id=id_interno(id_conversacion), error=e)
        return jsonify({"error": "No se pudo leer la conversacion."}), 500

    if not identidad:
        return jsonify({"error": "No existe esa conversacion."}), 404

    id_servicio = (identidad.get("id_cliente") or "").strip()
    if not id_servicio:
        # El asistente todavia no identifico al cliente. No es una falla: una
        # conversacion recien abierta por un numero desconocido esta asi.
        return jsonify({"disponible": False, "motivo": "sin_identificar", "cliente": None})

    config = _config_de(tenant)
    herramienta = next((h for h in config.herramientas if h.nombre == "consultar_cliente"), None)
    if herramienta is None:
        return jsonify({"disponible": False, "motivo": "sin_herramienta", "cliente": None})

    try:
        crudo = ejecutor_http.ejecutar(
            herramienta, {"id_servicio": id_servicio}, tenant=tenant,
            variables_tenant=getattr(config, "variables_tenant", None))
    except Exception as e:
        # Ni el mensaje ni el error llevan datos del cliente: el fallo es de
        # conexion o de credencial, y lo que se pidio fue un identificador.
        registrar("cliente", "no se pudo leer la ficha del cliente",
                  conversation_id=id_interno(id_conversacion), error=e)
        return jsonify({"disponible": False, "motivo": "sin_conexion", "cliente": None})

    # Una coleccion paginada contesta {"results": [...]} aun filtrando por un
    # id que es unico, asi que la ficha viene adentro de una lista de uno. Se
    # acepta tambien una lista desnuda: que forma tiene la respuesta depende
    # del sistema que cada empresa tenga conectado, y este archivo no conoce
    # ninguno en particular.
    # Si no vino ninguna fila, el cliente no existe alla -- que TAMBIEN es una
    # respuesta util y no un error.
    filas = crudo.get("results") if isinstance(crudo, dict) else crudo
    fila = (filas or [None])[0] if isinstance(filas, list) else None
    if not isinstance(fila, dict):
        return jsonify({"disponible": False, "motivo": "no_encontrado", "cliente": None})

    ficha = {}
    for campo in CAMPOS_FICHA_CLIENTE:
        valor = fila.get(campo)
        # Los catalogos del sistema externo suelen venir anidados
        # y lo que se muestra es el nombre; el id no le dice nada a nadie.
        if isinstance(valor, dict):
            valor = valor.get("nombre") or valor.get("id")
        if valor not in (None, ""):
            ficha[campo] = valor

    # SEGUN QUIEN MIRA (12/11/2026). La lista de arriba dice que puede salir
    # del sistema del ISP hacia una pantalla; esta, que puede ver ESTA persona
    # (nucleo/seguridad/ficha_por_area.py). Sin 'rol' ni 'perfil' -- un
    # llamador viejo -- no es "todo": es el defecto seguro. La forma de la
    # respuesta no cambia; la ficha trae ademas '_ocultos' para que la
    # pantalla diga «oculto para tu area» y no un vacio que mentiria.
    ficha = ficha_por_area.ficha_para(
        config, tenant, request.args.get("rol"), request.args.get("perfil"), ficha)

    # Sin 'registrar' de los valores: esta respuesta es la ficha personal de
    # alguien y no entra a ningun log ni a ninguna traza.
    return jsonify({"disponible": True, "motivo": None, "cliente": ficha})


@app.get("/ficha-cliente/visibilidad")
def ficha_cliente_visibilidad():
    """
    Que campos de la ficha del cliente puede ver quien mira (12/11/2026).

    Para las pantallas que reciben la ficha por OTRO camino que la ruta de
    arriba -- el detalle del ticket la recibe dentro del contexto de
    /conversaciones/por-caso, que tambien lee el despacho del backend y por
    eso no se filtra ahi -- y la filtran en su capa servidor con ESTA
    respuesta. Un solo criterio, decidido aca; la pantalla solo conserva las
    claves de 'campos'.

    ?tenant=&rol=<rol del CRM>&perfil=<Profile.id>. Sin rol ni perfil
    contesta el defecto, nunca la ficha entera.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": "No existe esa empresa."}), 404
    return jsonify(ficha_por_area.visibilidad_para(
        config, tenant, request.args.get("rol"), request.args.get("perfil")))


@app.get("/conversaciones/<id_conversacion>/cuenta")
def conversaciones_cuenta(id_conversacion):
    """
    Cuanto debe el cliente de esta conversacion, para quien la atiende (10/11/2026).

    POR QUE NO ALCANZABA LA FICHA
    -----------------------------
    La pestaña Cliente mostraba el 'saldo' de la ficha del sistema del ISP, y
    ese numero NO es lo que se debe: el 07/11/2026 un cliente con una factura
    pendiente y el servicio suspendido aparecio con saldo 0.00. El agente de
    cobro dejo de usarlo ese dia (nucleo/herramientas/cuenta.py); la pantalla
    lo seguia mostrando, asi que una persona podia leer "al dia" donde habia
    deuda.

    EL MISMO CALCULO QUE EL AGENTE, NO UNO PARECIDO
    ------------------------------------------------
    Llama a 'cuenta.estado_de_cuenta' con la herramienta que la empresa
    declara para eso (la que tiene 'calcula_estado_de_cuenta', buscada por esa
    marca y no por su nombre). Con eso hereda lo que la hace segura: el cliente
    sale de la identidad de ESTA conversacion, nunca de un parametro; la ficha
    se acepta solo si es la de ese servicio; y si el proveedor devuelve
    facturas de otro, o mas de las que una persona puede deber, no hay cifra.

    Lee y devuelve, sin escribir una fila ni registrar un monto. Las
    respuestas que no son una cuenta van con 'disponible: false' y un motivo
    con codigo, como la ficha; si el calculo se nego, el porque va en
    'detalle', que es un texto fijo del calculo y no trae datos de nadie.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400

    try:
        identidad = persistencia.identidad_de_conversacion(tenant, id_conversacion)
    except RuntimeError as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 404
    except Exception as e:
        registrar("cuenta", "fallo al leer la identidad de la conversacion",
                  conversation_id=id_interno(id_conversacion), error=e)
        return jsonify({"error": "No se pudo leer la conversacion."}), 500

    if not identidad:
        return jsonify({"error": "No existe esa conversacion."}), 404

    id_servicio = (identidad.get("id_cliente") or "").strip()
    if not id_servicio:
        return jsonify({"disponible": False, "motivo": "sin_identificar"})

    config = _config_de(tenant)
    # Una empresa puede declarar dos: la del cliente y la de un colaborador que
    # consulta la cuenta de otro ('cuenta_de_colaborador'). El calculo es el
    # mismo; se prefiere la del cliente, que es la que esta atada a una
    # conversacion como esta.
    candidatas = sorted(
        (h for h in config.herramientas
         if h.tipo == "interno" and getattr(h, "calcula_estado_de_cuenta", False)),
        key=lambda h: bool(getattr(h, "cuenta_de_colaborador", False)))
    herramienta = candidatas[0] if candidatas else None
    if herramienta is None:
        return jsonify({"disponible": False, "motivo": "sin_herramienta"})

    try:
        cuenta = ejecutor_cuenta.estado_de_cuenta(
            herramienta, {"id_servicio": id_servicio}, tenant,
            getattr(config, "variables_tenant", None),
            catalogo=config.herramientas,
            hoy=ejecutor_cuenta.hoy_de_la_empresa(config))
    except Exception as e:
        registrar("cuenta", "no se pudo calcular el estado de cuenta",
                  conversation_id=id_interno(id_conversacion), error=e)
        return jsonify({"disponible": False, "motivo": "sin_conexion"})

    if not cuenta.get("disponible"):
        return jsonify({"disponible": False, "motivo": "no_calculable",
                        "detalle": cuenta.get("motivo")})
    return jsonify(cuenta)


"""
Cuanto vale una lectura optica antes de volver a pedirla.

CINCO MINUTOS, Y EL NUMERO NO ES ARBITRARIO: la consulta profunda tarda ~10
segundos y el proveedor pide expresamente no usarla en polling ni en bulk
(skill 'smartolt-api', verificado el 14/08/2026). Sin cache, cambiar de
pestaña dos veces serian dos consultas; con cinco minutos, una conversacion
que se atiende en una sentada hace UNA.

Es el mismo TTL que ya usa la verificacion de sesion del frontend, por la
misma razon: es el tiempo que alguien tolera ver un dato de hace un rato sin
que deje de ser util.
"""
SEGUNDOS_CACHE_OPTICA = 300

# (tenant, serial) -> (momento, payload). En memoria del proceso y a
# proposito: es una lectura de un sistema externo y el PRD prohibe
# persistirla. Si el motor se reinicia, se vuelve a consultar, que es
# exactamente lo correcto.
_optica: dict[tuple[str, str], tuple[float, dict]] = {}
_optica_lock = threading.Lock()


def _serial_de(identidad: dict) -> str:
    """El serial del equipo, de la sesion de la conversacion."""
    datos = identidad.get("datos_sesion") or {}
    if isinstance(datos, str):
        try:
            datos = json.loads(datos)
        except Exception:
            datos = {}
    return str((datos or {}).get("sn_onu") or "").strip()


SERIAL_DE_LA_CONVERSACION = "conversacion"
SERIAL_DEL_ISP = "isp"


def _serial_del_equipo(config, tenant: str, identidad: dict) -> tuple:
    """(serial, origen, como_por_mac) del equipo del cliente de una conversacion.

    LA PESTANA EQUIPO BUSCA COMO LA FICHA (01/12/2026). Hasta ese dia usaba
    SOLO el serial guardado al verificar la identidad. Visto en produccion con
    el servicio 1283: conversacion del 13/08 --dos dias antes de que el serial
    empezara a guardarse-- y la pestana decia «no se identifico el equipo»
    mientras la ficha completa del mismo cliente lo leia de WispHub y mostraba
    la senal fuera de rango que explicaba el reclamo. Y no es solo lo viejo:
    1.299 de 4.163 clientes activos no tenian serial en WispHub al verificar
    (14/08/2026), y la conversacion nunca volvia a mirar.

    En orden:
      1. lo guardado en la conversacion al verificar;
      2. si falta, el serial de la ficha del ISP AHORA (alguien pudo cargarlo
         despues): una lectura, la misma que hace la ficha;
      3. si tampoco, la ONU detras de la MAC del router (`_serial_por_mac`, la
         misma busqueda en segundo plano que usa `contexto_tecnico`).

    SOLO CON EL CLIENTE IDENTIFICADO. `id_cliente` lo escribe unicamente la
    verificacion de identidad (`identificar_cliente`): sin el no se le
    pregunta nada a nadie. No se guarda lo encontrado, por lo mismo que
    `contexto_tecnico` no lo guarda: el dato es del ISP y se relee.

    `como_por_mac` es el resultado de la busqueda por MAC si se llego a ella
    ('' si no): 'pendiente' quiere decir que la proxima consulta ya lo trae.
    """
    guardado = _serial_de(identidad)
    if guardado:
        return guardado, SERIAL_DE_LA_CONVERSACION, ""
    id_cliente = str(identidad.get("id_cliente") or "").strip()
    if not id_cliente or config is None:
        return "", "", ""
    ficha = _ficha_cliente(config, id_cliente, tenant)
    vivo = str((ficha or {}).get("sn_onu") or "").strip()
    if vivo:
        return vivo, SERIAL_DEL_ISP, ""
    olt = ((getattr(config, "variables_tenant", None) or {}).get("SMARTOLT_SUBDOMINIO") or "")
    if not olt or not ficha:
        return "", "", ""
    por_mac = _serial_por_mac(config, tenant, ficha)
    if por_mac.get("sn"):
        return str(por_mac["sn"]).strip(), ORIGEN_SERIAL_MAC, por_mac.get("como") or ""
    return "", "", por_mac.get("como") or ""


# Las rutas EXACTAS de lo que puede salir de la lectura profunda.
#
# POR QUE UNA LISTA BLANCA Y NO UN FILTRO DE LO MALO: la misma respuesta trae
# 'ONU details.Description', que es el NOMBRE COMPLETO del cliente en el
# registro de la ONU. Una lista negra deja pasar lo que el proveedor agregue
# manana; esta nombra lo que sale, campo por campo, y todo lo demas se queda.
#
# Los cinco primeros son (destino, seccion, campo). La MAC y el conteo de
# equipos tienen forma propia --viven bajo indices numericos-- y se resuelven
# aparte, abajo.
CAMPOS_PROFUNDOS = (
    ("temperatura", "Optical status", "Temperature(C)"),
    ("tx", "Optical status", "Tx optical power(dBm)"),
    ("olt_rx", "Optical status", "OLT Rx ONT optical power(dBm)"),
    ("encendido", "ONU details", "ONT online duration"),
    ("perfil", "ONU details", "Line profile name"),
)


def _profundidad_de(completo: dict) -> dict | None:
    """Lo que la pantalla puede mostrar de la lectura profunda, y nada mas.

    Vive aparte del endpoint para poder probarse: las rutas son cadenas, y un
    espacio de mas en "Tx optical power(dBm)" no falla -- devuelve None en
    silencio, que es la clase de error que nadie ve hasta que un operador
    pregunta por que la temperatura siempre esta vacia.
    """
    salida: dict = {}
    for destino, seccion, campo in CAMPOS_PROFUNDOS:
        bloque = completo.get(seccion)
        if not isinstance(bloque, dict):
            continue
        valor = bloque.get(campo)
        if valor not in (None, ""):
            salida[destino] = valor

    # La MAC vive bajo un indice numerico ('1', '2', ...): se toma la de la
    # PRIMERA interfaz WAN y no se concatenan todas -- un equipo con dos WAN
    # tiene dos MAC y elegir una a ojo seria inventar.
    wan = completo.get("ONU WAN Interfaces")
    if isinstance(wan, dict):
        for clave in sorted(k for k in wan if isinstance(wan[k], dict)):
            mac = (wan[clave] or {}).get("MAC address")
            if mac:
                salida["mac"] = mac
                break

    # CUANTOS EQUIPOS SE VEN detras de la ONU. Es un conteo, no una lista: las
    # MAC de los aparatos de una casa son dato personal, y el numero contesta
    # la unica pregunta que la pantalla hace -- si hay algo del otro lado.
    macs = completo.get("MACs on OLT from this ONU")
    if isinstance(macs, dict):
        cuantos = sum(1 for v in macs.values() if isinstance(v, dict))
        if cuantos:
            salida["dispositivos"] = cuantos

    return salida or None


@app.get("/conversaciones/<id_conversacion>/optica")
def conversaciones_optica(id_conversacion):
    """
    Como esta el equipo del cliente AHORA: enlace y potencia optica.

    LAS DOS LIVIANAS, NO LA PROFUNDA. Usa 'consultar_estado_ont' y
    'consultar_senal_ont', que contestan rapido. El diagnostico profundo
    ('diagnosticar_falla_ont') tarda ~10 segundos y el proveedor pide no
    automatizarlo: ese se pide aparte y a proposito, nunca al abrir una
    pantalla.

    NO SE GUARDA. Se cachea en memoria del proceso por
    SEGUNDOS_CACHE_OPTICA y nada mas: el PRD prohibe persistir las
    respuestas crudas del sistema externo. 'forzar=1' salta el cache -- es
    lo que hace el boton "Consultar ahora" cuando alguien quiere el dato
    del segundo, no el de hace cuatro minutos.

    Devuelve SIEMPRE 'leido_en' junto al dato. Una medicion sin su hora es
    una afirmacion sobre el presente que puede tener cinco minutos, y en
    esta pantalla se usa para decidir si mandar un tecnico.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    forzar = request.args.get("forzar") in ("1", "true", "si")
    # LA LECTURA PROFUNDA VA APARTE, Y SOLO CUANDO ALGUIEN LA PIDE.
    # 'get_onu_full_status_info' tarda ~10 s y el proveedor pide no usarla en
    # bucle (skill 'smartolt-api', 14/08/2026). Las dos lecturas livianas
    # --estado y senal-- siguen respondiendo en el acto y son las que se hacen
    # solas; esta la dispara el boton. Mezclarlas haria que abrir una
    # conversacion costara diez segundos.
    profundo = request.args.get("profundo") in ("1", "true", "si")

    try:
        identidad = persistencia.identidad_de_conversacion(tenant, id_conversacion)
    except Exception as e:
        registrar("optica", "fallo al leer la conversacion",
                  conversation_id=id_interno(id_conversacion), error=e)
        return jsonify({"error": "No se pudo leer la conversacion."}), 500
    if not identidad:
        return jsonify({"error": "No existe esa conversacion."}), 404

    try:
        config_equipo = _config_de(tenant)
    except Exception:
        config_equipo = None
    serial, serial_origen, por_mac = _serial_del_equipo(config_equipo, tenant, identidad)
    if not serial:
        # No se pudo identificar el equipo. No es una falla del sistema: el
        # cliente puede no estar verificado, o el ISP no tener serial ni MAC.
        # Si la busqueda por MAC quedo pedida, se dice: la proxima consulta
        # ya trae el serial, y «no se identifico» mandaria a buscar otra cosa.
        motivo = "buscando_por_mac" if por_mac == onu_por_mac.PENDIENTE else "sin_equipo"
        return jsonify({"disponible": False, "motivo": motivo, "optica": None})

    clave = (tenant, serial)
    if not forzar:
        with _optica_lock:
            guardado = _optica.get(clave)
        if guardado and (time.monotonic() - guardado[0]) < SEGUNDOS_CACHE_OPTICA:
            return jsonify(guardado[1])

    config = config_equipo if config_equipo is not None else _config_de(tenant)
    por_nombre = {h.nombre: h for h in config.herramientas}
    estado_h = por_nombre.get("consultar_estado_ont")
    senal_h = por_nombre.get("consultar_senal_ont")
    if estado_h is None and senal_h is None:
        return jsonify({"disponible": False, "motivo": "sin_herramienta", "optica": None})

    variables = getattr(config, "variables_tenant", None)

    def _leer(herramienta):
        if herramienta is None:
            return None
        try:
            return ejecutor_http.ejecutar(herramienta, {"sn_onu": serial},
                                          tenant=tenant, variables_tenant=variables)
        except Exception as e:
            # Que una de las dos falle no invalida la otra: una ONU offline
            # no tiene lectura de senal util, y eso no es un error.
            registrar("optica", "no se pudo leer una medicion del equipo",
                      conversation_id=id_interno(id_conversacion),
                      herramienta=herramienta.nombre, error=e)
            return None

    estado = _leer(estado_h)
    senal = _leer(senal_h)
    if estado is None and senal is None:
        return jsonify({"disponible": False, "motivo": "sin_conexion", "optica": None})

    # DONDE esta conectado el equipo. Es una tercera lectura y es opcional a
    # proposito: si la empresa no declara la herramienta, o el sistema no la
    # contesta, la potencia y el estado se muestran igual. La topologia
    # explica una falla; no es lo que hace falta para verla.
    topologia = None
    detalle = _leer(por_nombre.get("consultar_topologia_ont"))
    if isinstance(detalle, dict):
        # LISTA BLANCA, y acá importa especialmente: la respuesta de detalle
        # trae 'name' -- el NOMBRE COMPLETO del cliente en el registro de la
        # ONU. Es el mismo dato personal que ya se cuida en todo lo demas, y
        # por esta puerta no sale: la pantalla ya sabe con quien habla.
        topologia = {}
        # 'onu_type_name' es el MODELO del equipo, y ya venia en esta misma
        # respuesta: medido el 22/09/2026 contra la instancia de Rapilink, 82
        # campos, y ahi estaba. Se habia dado por inexistente leyendo la lista
        # parcial de la skill -- que aclara "60+ campos totales, no todos
        # abajo". Concluir desde una lista parcial es el error que la regla
        # "la documentacion es una hipotesis" existe para evitar.
        for campo in ("olt_name", "olt_id", "board", "port", "onu",
                      "zone_name", "odb_name", "onu_type_name"):
            valor = detalle.get(campo)
            if isinstance(valor, dict):
                valor = valor.get("nombre") or valor.get("name") or valor.get("id")
            if valor not in (None, ""):
                topologia[campo] = valor
        topologia = topologia or None

    # LO QUE SOLO SABE LA LECTURA PROFUNDA: temperatura del modulo optico,
    # potencia de subida medida en la OLT, MAC de la interfaz WAN y el perfil
    # de linea. Medido el 22/09/2026 contra la instancia de Rapilink: los
    # cuatro estan en la respuesta, y ninguno estaba llegando a la pantalla.
    #
    # LISTA BLANCA POR RUTA EXACTA, y aca no es una formalidad: la misma
    # respuesta trae 'ONU details.Description', que es el NOMBRE COMPLETO del
    # cliente. Se nombran los campos que salen, uno por uno; lo que no este en
    # esta tupla no puede salir aunque el proveedor lo agregue manana.
    profundidad = None
    if profundo:
        completo = _leer(por_nombre.get("diagnosticar_falla_ont"))
        if isinstance(completo, dict):
            profundidad = _profundidad_de(completo)

    # El umbral viaja con la medicion: sin el, la pantalla puede mostrar la
    # potencia pero no decir si esta bien o mal. Y decirlo con un numero
    # inventado seria peor que no decirlo -- ver TenantConfig.umbral_rx_dbm.
    umbral = getattr(config, "umbral_rx_dbm", None)

    payload = {
        "disponible": True,
        "motivo": None,
        "leido_en": datetime.now(timezone.utc).isoformat(),
        "umbral_rx_dbm": umbral,
        "optica": {"serial": serial, "estado": estado, "senal": senal,
                   "topologia": topologia, "profundidad": profundidad},
        # De donde salio el serial: 'conversacion' (lo guardado al
        # verificar), 'isp' (la ficha del ISP, ahora) o 'mac' (la OLT vio la
        # MAC del router detras de esa ONU). Ver _serial_del_equipo.
        "serial_origen": serial_origen,
    }

    # UNA LECTURA LIVIANA NO BORRA LA PROFUNDA. Si alguien ya pago los diez
    # segundos y despues se refresca lo barato, la temperatura y la MAC tienen
    # que seguir ahi: se arrastra lo que habia, marcado con SU hora, que es lo
    # que deja ver que es mas vieja que el resto.
    if profundidad is None:
        with _optica_lock:
            previo = _optica.get(clave)
        anterior = ((previo[1].get("optica") or {}) if previo else {}).get("profundidad")
        if anterior:
            payload["optica"]["profundidad"] = anterior
            payload["profundidad_leida_en"] = (previo[1] or {}).get(
                "profundidad_leida_en") or (previo[1] or {}).get("leido_en")
    else:
        payload["profundidad_leida_en"] = payload["leido_en"]
    with _optica_lock:
        _optica[clave] = (time.monotonic(), payload)
    return jsonify(payload)


@app.post("/conversaciones/<id_conversacion>/equipo/reiniciar")
def conversaciones_reiniciar_equipo(id_conversacion):
    """
    Una PERSONA reinicia el equipo del cliente desde la Bandeja.

    POR QUE ESTO NO CONTRADICE LA COLA DE ACCIONES
    ----------------------------------------------
    La cola de acciones propuestas existe para lo que decide el MODELO: el
    asistente no puede cortarle el servicio a nadie por su cuenta, y por eso
    lo que propone espera una aprobacion. Acá el actor es otro -- una persona
    autenticada, con el caso en la mano, que es quien en cualquier NOC aprieta
    ese boton. No se salta la confirmacion del modelo: es una puerta distinta,
    para un actor distinto, y con sus propias condiciones.

    Y ESAS CONDICIONES VIVEN ACA, NO EN EL NAVEGADOR. El dialogo de
    confirmacion de la pantalla es cortesia; si alguien llama a esta ruta
    directo, el dialogo no existe. Lo que de verdad protege es esto:

      400  sin motivo (obligatorio: queda en el expediente)
      403  quien pide no es el dueño de la conversacion ni ADMIN
      404  no existe, o no se sabe cual es el equipo
      409  la lleva la IA, o esta cerrada -- reiniciar no es un gesto que
           corresponda hacer por encima del asistente sin tomarla primero

    El actor y su rol los arma el proxy DESDE LA SESION (el JWT ya verificado
    contra el backend), nunca el navegador -- mismo mecanismo que /reasignar.

    Cuerpo: {tenant, autor, autor_usuario_id, autor_rol, motivo}
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400

    motivo = (cuerpo.get("motivo") or "").strip()
    if not motivo:
        return jsonify({"error": "Hace falta un motivo: queda en el expediente."}), 400

    autor_id = (cuerpo.get("autor_usuario_id") or "").strip()
    autor_nombre = (cuerpo.get("autor") or "").strip()
    es_admin = (cuerpo.get("autor_rol") or "").upper() == "ADMIN"
    if not autor_id:
        return jsonify({"error": "No se sabe quien pide el reinicio."}), 400

    try:
        identidad = persistencia.identidad_de_conversacion(tenant, id_conversacion)
    except Exception as e:
        registrar("equipo", "fallo al leer la conversacion",
                  conversation_id=id_interno(id_conversacion), error=e)
        return jsonify({"error": "No se pudo leer la conversacion."}), 500
    if not identidad:
        return jsonify({"error": "No existe esa conversacion."}), 404

    # La lleva la IA: reiniciar por encima del asistente, sin tomarla, deja al
    # cliente con el servicio cortado y una conversacion que sigue automatica.
    if (identidad.get("control") or "ia") != "humano":
        return jsonify({"error": "Tomá la conversación antes de tocar el equipo."}), 409

    if (identidad.get("estado") or "") == "cerrada":
        return jsonify({"error": "La conversación está cerrada."}), 409

    # Dueño o ADMIN. El mismo criterio que ya usan soltar y reasignar: quien
    # solo esta mirando no actua sobre el equipo de un caso ajeno.
    #
    # EL DUEÑO LO DICE LA BASE, NO EL PEDIDO. La primera version leia
    # 'duenio_usuario_id' del cuerpo, que es exactamente el agujero que este
    # bloque existe para tapar: quien llama la ruta decidiria contra quien se
    # compara. Sale de la fila.
    duenio = str(identidad.get("asignada_a_usuario_id") or "").strip()
    if not es_admin and duenio and duenio != autor_id:
        return jsonify({"error": "La conversación la tiene otra persona."}), 403

    serial = _serial_de(identidad)
    if not serial:
        return jsonify({"error": "No se sabe cuál es el equipo de este cliente."}), 404

    config = _config_de(tenant)
    herramienta = next((h for h in config.herramientas if h.nombre == "reiniciar_ont"), None)
    if herramienta is None:
        return jsonify({"error": "Esta empresa no tiene conectado el reinicio de equipos."}), 409

    # M06-F: EL EFECTO VA POR LA MISMA CADENA QUE CUALQUIER R3.
    #
    # Hasta aca esta ruta llamaba al ejecutor directo. Es una persona la que
    # decide, y eso no cambia: pero un reinicio es irreversible (M06-A) y la
    # frontera solo lo deja salir con una aprobacion atada a la accion exacta.
    # En vez de abrir una segunda puerta, el boton hace lo que haria la cola:
    #
    #   1. deja la propuesta en asistente.acciones_propuestas, ya ligada a esta
    #      conversacion, con la huella de sus argumentos y un origen propio;
    #   2. la aprueba QUIEN APRIETA EL BOTON (su nombre queda en el sello);
    #   3. y sigue los mismos pasos que /acciones/propuestas/<id>/aprobar:
    #      kill switch, techo, etapa, autorizacion, sello, previas frescas,
    #      idempotencia, frontera, efecto, desenlace con su evento.
    #
    # Las cuatro condiciones de arriba -- motivo, control humano, dueño o
    # ADMIN, conversacion abierta -- siguen siendo las de esta ruta; la cadena
    # se suma, no las reemplaza.
    quien = autor_nombre or autor_id
    if _aprobador_reservado(quien):
        return jsonify({"error": "Ese nombre de aprobador esta reservado."}), 400
    argumentos = {"sn_onu": serial}
    sesion_min = Sesion(identificador_canal=quien)
    sesion_min.sn_onu = serial
    if identidad.get("id_cliente"):
        sesion_min.id_cliente = identidad.get("id_cliente")
    try:
        accion_id, _ = persistencia.guardar_accion_propuesta(
            tenant, herramienta.nombre, argumentos,
            _resumen_de_reinicio(herramienta, argumentos), "bandeja", quien,
            str(id_conversacion),
            herramienta.aprobacion.vigencia_minutos if herramienta.aprobacion else None,
            hash_argumentos=idempotencia.hash_de(argumentos),
            origen=f"bandeja:{id_conversacion}:{uuid.uuid4()}",
            contexto=motor._contexto_de_revalidacion(config, herramienta,
                                                     sesion_min, None))
    except Exception as e:
        registrar("equipo", "no se pudo dejar el reinicio en la cola",
                  conversation_id=id_interno(id_conversacion), error=e)
        return jsonify({"error": "No se pudo registrar el pedido de reinicio. "
                                 "No se reinicio nada."}), 500

    # El rastro de quien lo hizo y por que. El motivo es obligatorio justamente
    # para que este renglon exista: dentro de un mes, saber por que alguien
    # corto el servicio vale mas que los segundos que costo escribirlo.
    # 'autor_nombre' NO va al log -- solo al expediente.
    registrar("equipo", "reinicio pedido por una persona",
              conversation_id=id_interno(id_conversacion),
              autor_usuario_id=autor_id, con_motivo=bool(motivo),
              accion_id=accion_id)

    salida = _aprobar_y_ejecutar(config, tenant, accion_id, quien)
    respuesta, codigo_http = salida if isinstance(salida, tuple) else (salida, 200)
    cuerpo_respuesta = respuesta.get_json() or {}
    if codigo_http == 200 and cuerpo_respuesta.get("ok"):
        return jsonify({"ok": True, "reiniciado": True, "verificando": True,
                        "autor": autor_nombre, "motivo": motivo,
                        "accion_id": accion_id})
    cuerpo_respuesta.setdefault("error", "No se reinicio el equipo.")
    cuerpo_respuesta["accion_id"] = accion_id
    return jsonify(cuerpo_respuesta), codigo_http


def _resumen_de_reinicio(herramienta, argumentos: dict) -> str:
    """El resumen de la propuesta que deja el boton: el de la plantilla del
    tenant, igual que una propuesta del modelo."""
    if herramienta.plantilla_resumen:
        try:
            return herramienta.plantilla_resumen.format(**argumentos)
        except (KeyError, IndexError):
            pass
    return f"{herramienta.nombre}(sn_onu={argumentos.get('sn_onu')})"


@app.get("/conversaciones/<id_conversacion>/equipo")
def conversaciones_equipo(id_conversacion):
    """
    Que se le hizo al equipo del cliente en esta conversacion, y si funciono.

    Solo lectura y SIN las mediciones crudas: son respuestas del sistema
    externo, y por esta puerta no salen -- mismo criterio que /herramientas,
    que devuelve el resultado de cada llamada y nunca el dato consultado.

    Esta ruta NO ejecuta nada. Reiniciar una ONU corta el servicio de alguien
    y pasa por la cola de acciones propuestas (PRD 7.4, fail-closed en
    codigo); exponer un boton que la ejecute desde aca seria abrir una segunda
    puerta a la misma accion, sin la confirmacion que la primera exige.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400

    try:
        return jsonify(_cuerpo_equipo(tenant, id_conversacion))
    except RuntimeError as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 404
    except Exception as e:
        registrar("verificacion", "fallo al leer las acciones sobre el equipo",
                  conversation_id=id_interno(id_conversacion), error=e)
        return jsonify({"error": "No se pudo leer el registro de acciones."}), 500


def _cuerpo_equipo(tenant: str, id_conversacion: str) -> dict:
    """Lo que responde GET /conversaciones/<id>/equipo, como dato."""
    return {"acciones": persistencia.acciones_sobre_el_equipo(tenant, id_conversacion)}


@app.get("/conversaciones/<id_conversacion>/relevo")
def conversaciones_relevo(id_conversacion):
    """
    Como llego esta conversacion a las manos en las que esta.

    El relevo escribe un evento por transicion desde B3.3, y hasta ahora nadie
    los leia: la pantalla decia QUIEN la lleva, no COMO llego. Una reasignacion
    de supervisor y una devolucion a la IA se veian igual desde afuera -- la
    conversacion aparecia en otras manos y no habia donde mirar por que.

    Solo lectura, mismo criterio de auditoria que /herramientas: lo que sale
    son tipos de transicion, quien actuo y los datos que el propio contrato
    declara para cada tipo (ver ESQUEMAS en nucleo/relevo/transiciones.py).
    Nunca texto del cliente ni respuestas de un sistema externo.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400

    try:
        return jsonify(_cuerpo_relevo(tenant, id_conversacion))
    except RuntimeError as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 404
    except Exception as e:
        # Sin el nombre de quien actuo en el log: autor_nombre no va a
        # telemetria (D2), ni siquiera cuando algo falla leyendolo.
        registrar("relevo", "fallo al leer el registro de relevo",
                  conversation_id=id_interno(id_conversacion), error=e)
        return jsonify({"error": "No se pudo leer el registro de relevo."}), 500


def _cuerpo_relevo(tenant: str, id_conversacion: str) -> dict:
    """Lo que responde GET /conversaciones/<id>/relevo, como dato."""
    return {"eventos": persistencia.eventos_de_relevo(tenant, id_conversacion)}


@app.post("/conversaciones/<id_conversacion>/mensajes/<mensaje_id>/marcar")
def conversaciones_marcar_ejemplo(id_conversacion, mensaje_id):
    """
    Marca una respuesta puntual del agente como buen ejemplo de un caso --
    base del manual de procedimientos (ver /manual mas abajo). Solo marca
    lo BUENO: no hay contraparte de "invalida" ni correccion en el momento
    (decision del cliente, ver el plan de esta funcionalidad).
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    caso = cuerpo.get("caso")
    marcado_por = cuerpo.get("marcado_por")
    if not tenant or not caso:
        return jsonify({"error": "Faltan campos: tenant, caso"}), 400

    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    # Fail-closed, mismo criterio que cualquier enum del proyecto: un caso
    # fuera de tenant_config.manual.casos se rechaza, nunca se guarda tal cual.
    if caso not in config.manual.casos:
        return jsonify({"error": f"'{caso}' no esta en la lista de casos "
                                 f"configurada (manual.casos)."}), 400

    try:
        persistencia.marcar_ejemplo(tenant, id_conversacion, mensaje_id, caso, marcado_por)
    except Exception as e:
        registrar("manual", "fallo al marcar ejemplo", error=e)
        return jsonify({"error": "No se pudo guardar el marcado."}), 500

    return jsonify({"ok": True, "caso": caso}), 201


@app.delete("/conversaciones/<id_conversacion>/mensajes/<mensaje_id>/marcar")
def conversaciones_desmarcar_ejemplo(id_conversacion, mensaje_id):
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400

    try:
        persistencia.desmarcar_ejemplo(tenant, mensaje_id)
    except Exception as e:
        registrar("manual", "fallo al desmarcar ejemplo", error=e)
        return jsonify({"error": "No se pudo deshacer el marcado."}), 500

    return "", 204


@app.post("/sugerencias")
def sugerencias():
    """
    Copiloto documental: que dice la documentacion interna sobre este texto.

    Recupera fragmentos y NO llama al modelo -- no redacta una respuesta, le
    acerca al colaborador lo que ya esta escrito, con su procedencia, y la
    persona decide. Cuesta un embedding y una consulta; el LLM no se toca.

    POST y no GET a proposito: 'texto' suele ser el mensaje del cliente y
    puede traer datos personales. En GET viajaria en la URL y quedaria escrito
    en el log de acceso del servidor, que es justo lo que el resto del sistema
    evita (PRD RNF-01).

    El 'rol' decide que documentos se pueden ver (documents.roles_permitidos).
    Por defecto 'soporte': quien abre esta pantalla esta autenticado en el CRM
    y atiende, no es un cliente. Es un default deliberado -- si esto se
    expusiera a un canal de cliente, habria que mandar el rol siempre.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    texto = (cuerpo.get("texto") or "").strip()
    rol = cuerpo.get("rol") or "soporte"

    if not tenant or not texto:
        return jsonify({"error": "Faltan campos: tenant, texto"}), 400

    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    if rol not in config.roles:
        return jsonify({"error": f"El rol '{rol}' no existe."}), 400

    try:
        fragmentos, mejor = recuperar(config, tenant, rol, texto)
    except Exception as e:
        # Nunca rompe la pantalla del colaborador: es una ayuda lateral, no el
        # contenido principal. Mismo criterio que el RAG dentro de motor.py.
        registrar("sugerencias", "no se pudo recuperar", error=e)
        return jsonify({"error": "No se pudo consultar la documentacion."}), 502

    return jsonify({
        "sugerencias": [
            {"codigo": f.codigo, "titulo": f.titulo, "version": f.version,
             "contenido": f.contenido, "similitud": round(f.similitud, 3)}
            for f in fragmentos
        ],
        # Cuanto se acerco lo mejor que habia, aunque no pasara el umbral.
        # Distingue "no hay nada de este tema" de "hay algo casi util".
        "mejor_similitud": round(mejor, 3) if mejor is not None else None,
    })


# =============================================================================
#  MANUAL  -  ejemplos marcados, agrupados por caso/proceso
# =============================================================================

@app.get("/manual/casos")
def manual_casos():
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400

    try:
        return jsonify(_cuerpo_casos_del_manual(tenant))
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404


def _cuerpo_casos_del_manual(tenant: str) -> dict:
    """Lo que responde GET /manual/casos, como dato. FileNotFoundError si la
    empresa no existe."""
    config = _config_de(tenant)
    return {"casos": config.manual.casos,
            "rotulos": dict(config.conversaciones.rotulos)}


@app.put("/manual/casos")
def manual_casos_guardar():
    """
    Reemplaza la lista completa de tipos de caso, no un caso suelto: asi la
    interfaz manda lo que quedo en pantalla y no hay que resolver ordenes ni
    renombrados con operaciones parciales. El editor valida el conjunto
    entero (ver _mutar_casos_manual) y lo guarda versionado.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400

    casos = cuerpo.get("casos")
    if not isinstance(casos, list):
        return jsonify({"error": "'casos' tiene que ser una lista."}), 400
    # Como se lee cada caso nuevo (29/10/2026). Opcional: una pantalla vieja
    # que no lo manda guarda los casos igual que antes.
    rotulos = cuerpo.get("rotulos") or {}

    try:
        config = editor.guardar_casos_manual(tenant, casos, rotulos)
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)

    olvidar_config(tenant)
    return jsonify({"casos": config.manual.casos,
                    "rotulos": dict(config.conversaciones.rotulos)})


@app.get("/manual/ejemplos")
def manual_ejemplos():
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400

    try:
        ejemplos = persistencia.ejemplos_por_caso(tenant, request.args.get("caso"))
    except Exception as e:
        registrar("manual", "fallo al leer ejemplos", error=e)
        return jsonify({"error": "No se pudieron leer los ejemplos."}), 500

    # Real o ensayado lo decide el motor, con la misma lista que la autonomia
    # ganada y el analista (12/11/2026): la pantalla rotula, no clasifica.
    for e in ejemplos:
        e["real"] = e.get("canal") in canales.REALES
    return jsonify({"ejemplos": ejemplos})


@app.get("/manual/revisiones")
def manual_revisiones():
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400

    try:
        revisiones = persistencia.revisiones_de(tenant, request.args.get("estado"))
    except Exception as e:
        registrar("supervisor", "fallo al leer revisiones", error=e)
        return jsonify({"error": "No se pudieron leer las revisiones."}), 500

    for r in revisiones:
        r["real"] = r.get("canal") in canales.REALES
    return jsonify({"revisiones": revisiones})


def _actualizar_revision(id_revision, estado_nuevo):
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400

    try:
        existe = persistencia.actualizar_estado_revision(
            tenant, id_revision, estado_nuevo, cuerpo.get("revisado_por"))
    except Exception as e:
        registrar("supervisor", "fallo al actualizar revision", error=e)
        return jsonify({"error": "No se pudo guardar."}), 500

    if not existe:
        return jsonify({"error": f"La revision '{id_revision}' no existe."}), 404
    return jsonify({"ok": True, "estado": estado_nuevo})


@app.post("/manual/revisiones/<id_revision>/aprobar")
def manual_revisiones_aprobar(id_revision):
    """
    Aprobar una revision TIENE UN EFECTO (12/11/2026): la conversacion pasa a
    ser un caso dorado. Hasta hoy el estado 'aprobado' no lo leia nadie
    (SPEC/AUDITORIA_MENU_2026-11-12.md): el boton existia y no hacia nada.

    Ahora una revision aprobada entra en lo que trae
    cli/importar_casos_dorados.py al archivo de casos del tenant, y la
    respuesta devuelve el caso ya armado para que quien aprueba lo vea (o lo
    copie) en el momento. Ver nucleo/habilidades/casos_dorados.py.

    SOLO UNA REVISION DE BUEN EJEMPLO SE APRUEBA. Una «con problemas» no tiene
    una traza que valga como lo que deberia pasar: aprobarla no puede hacer
    nada util, y un estado que no hace nada es justo lo que se vino a quitar.
    Para esas el camino es «Corregir» (una habilidad propuesta para el agente
    que se equivoco) y despues descartar la revision. Falla cerrado: se
    rechaza aca, no solo se esconde el boton.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    try:
        with persistencia.sesion(tenant) as (cur, org):
            cur.execute(
                """select es_buen_ejemplo from asistente.revisiones_supervisor
                    where organization_id = %s and id = %s""", (org, id_revision))
            fila = cur.fetchone()
    except Exception as e:
        registrar("supervisor", "fallo al leer revision", error=e)
        return jsonify({"error": "No se pudo leer la revision."}), 500
    if not fila:
        return jsonify({"error": f"La revision '{id_revision}' no existe."}), 404
    if not fila["es_buen_ejemplo"]:
        return jsonify({"error": "Esta revision dice que la conversacion tuvo "
                                 "problemas: no se aprueba como caso dorado. "
                                 "Usa «Corregir» para escribir el procedimiento "
                                 "que falto y despues descartala."}), 409

    respuesta = _actualizar_revision(id_revision, "aprobado")
    if respuesta.status_code != 200:
        return respuesta
    # El caso se arma DESPUES de guardar: que una conversacion no tenga con que
    # armarlo (sin mensajes de texto, un canal interno) no deshace una
    # aprobacion valida. Se dice por que, en vez de callarlo.
    salida = respuesta.get_json()
    try:
        salida.update(_caso_dorado_de("revision", tenant, id_revision))
    except Exception as e:
        registrar("manual", "aprobada, pero no se pudo armar el caso dorado", error=e)
        salida["sin_caso"] = ("Aprobada. El caso dorado no se pudo armar ahora: "
                              "lo trae igual cli/importar_casos_dorados.py.")
    return jsonify(salida)


def _caso_dorado_de(tipo: str, tenant: str, id_origen: str) -> dict:
    """{'caso_dorado': yaml, 'avisos': [...]} o {'sin_caso': motivo}."""
    from nucleo.habilidades import casos_dorados
    try:
        config = _config_de(tenant)
        armar = (casos_dorados.caso_de_ejemplo if tipo == "ejemplo"
                 else casos_dorados.caso_de_revision)
        caso, avisos = armar(config, tenant, id_origen)
    except casos_dorados.SinCaso as e:
        return {"sin_caso": mensaje_publico(e, "No hay con que armar el caso.")}
    return {"caso_dorado": casos_dorados.a_yaml(caso, avisos), "avisos": avisos,
            "origen": caso["origen"]}


@app.get("/manual/<tipo>/<id_origen>/caso-dorado")
def manual_caso_dorado(tipo, id_origen):
    """
    El caso dorado de un ejemplo marcado o de una revision, como YAML listo
    para pegar al final de evaluacion/<slug>.casos.yaml (12/11/2026).

    Produccion no puede escribir el repositorio: el caso se MUESTRA, y lo
    lleva al archivo una persona (copiar/descargar desde /manual) o
    cli/importar_casos_dorados.py, que los trae todos sin duplicar.

    El texto del cliente sale redactado por patron
    (nucleo/seguridad/redaccion.py): un caso dorado va a git.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    if tipo not in ("ejemplos", "revisiones"):
        return jsonify({"error": "Origen desconocido."}), 404
    try:
        salida = _caso_dorado_de(tipo[:-1] if tipo == "ejemplos" else "revision",
                                 tenant, id_origen)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    except Exception as e:
        registrar("manual", "fallo al armar el caso dorado", error=e)
        return jsonify({"error": "No se pudo armar el caso dorado."}), 500
    if "sin_caso" in salida:
        return jsonify({"error": salida["sin_caso"]}), 422
    return jsonify(salida)


# =============================================================================
#  SIMULADOR  -  la traza de cada turno y reproducir una conversacion real
#  (12/11/2026). El simulador ya pasaba por atender_turno() -- a diferencia de
#  cli/evaluar.py-- pero solo mostraba la respuesta: lo que hizo el agente
#  (herramientas, area, errores) habia que ir a buscarlo a la base.
# =============================================================================

@app.get("/simulador/traza")
def simulador_traza():
    """
    Lo que hizo el agente en UN turno del simulador: herramientas, a que area
    derivo y que fallo.

    'desde_mensaje' es el mensaje del cliente que abrio el turno (el
    'mensaje_usuario_id' que devuelve /chat). La traza se escribe en un hilo
    DESPUES de responder (_guardar_traza), asi que puede no estar todavia
    cuando la pantalla pregunta: 'completa' dice si el cierre de la ejecucion
    de ese turno ya quedo escrito -- va en la MISMA transaccion que la traza
    (registrar_llamadas_herramienta), asi que si el cierre esta, la traza
    tambien. La pantalla reintenta mientras sea false.

    Solo conversaciones que no son de un canal real: la de un cliente se mira
    en «Ver proceso» de /conversaciones, con sus propios permisos. Y solo
    metadatos: nombre, exito, codigo de error; de los parametros, solo el
    area de una derivacion.
    """
    tenant = request.args.get("tenant")
    id_conv = request.args.get("conversacion_id")
    desde = request.args.get("desde_mensaje")
    if not tenant or not id_conv or not desde:
        return jsonify({"error": "Faltan parametros: tenant, conversacion_id, "
                                 "desde_mensaje."}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    derivadoras = {h.nombre for h in (config.herramientas or [])
                   if getattr(h, "deriva_rol", False)}
    try:
        with persistencia.sesion(tenant) as (cur, org):
            cur.execute(
                """select c.canal, m.creado_en
                     from asistente.conversations c
                     join asistente.messages m
                       on m.conversation_id = c.id and m.id = %s
                    where c.organization_id = %s and c.id = %s""",
                (desde, org, id_conv))
            base = cur.fetchone()
            if not base:
                return jsonify({"error": "Ese turno no existe."}), 404
            if base["canal"] in canales.REALES:
                return jsonify({"error": "La traza de una conversacion real se "
                                         "mira en Conversaciones."}), 403
            cur.execute(
                """select min(creado_en) as siguiente from asistente.messages
                    where organization_id = %s and conversation_id = %s
                      and rol = 'user' and creado_en > %s""",
                (org, id_conv, base["creado_en"]))
            siguiente = (cur.fetchone() or {}).get("siguiente")
            cur.execute(
                """select herramienta, parametros, exito, codigo_error,
                          es_bloqueo, es_escritura, duracion_ms
                     from asistente.tool_calls
                    where organization_id = %s and conversation_id = %s
                      and creado_en >= %s
                      and (%s::timestamptz is null or creado_en < %s)
                    order by creado_en, id""",
                (org, id_conv, base["creado_en"], siguiente, siguiente))
            llamadas = [dict(f) for f in cur.fetchall()]
            cur.execute(
                """select exists (select 1 from asistente.ejecuciones
                                   where organization_id = %s
                                     and conversation_id = %s
                                     and estado <> 'iniciada'
                                     and terminada_en >= %s) as completa""",
                (org, id_conv, base["creado_en"]))
            completa = bool((cur.fetchone() or {}).get("completa"))
    except Exception as e:
        registrar("simulador", "fallo al leer la traza", error=e)
        return jsonify({"error": "No se pudo leer la traza."}), 500

    herramientas, derivo_a = [], None
    for l in llamadas:
        area = None
        if l["herramienta"] in derivadoras and l["exito"]:
            area = (l.get("parametros") or {}).get("area")
            if isinstance(area, str) and area:
                derivo_a = area
        herramientas.append({
            "herramienta": l["herramienta"], "exito": bool(l["exito"]),
            "bloqueo": bool(l.get("es_bloqueo")),
            "escritura": bool(l.get("es_escritura")),
            "codigo_error": l.get("codigo_error"),
            "duracion_ms": l.get("duracion_ms"),
            "area": area if isinstance(area, str) else None})
    return jsonify({
        "completa": completa,
        "herramientas": herramientas,
        "derivo_a": derivo_a,
        "errores": [h for h in herramientas if not h["exito"] and not h["bloqueo"]],
    })


@app.get("/simulador/reproduccion")
def simulador_reproduccion():
    """
    Lo que escribio el cliente en una conversacion, para reenviarlo en el
    simulador (12/11/2026).

    Solo texto, en orden y REDACTADO por patron: el simulador lo reenvia a una
    conversacion NUEVA con canal simulado y un identificador que no es un
    telefono, asi que nada de esto toca al cliente ni a su conversacion. Sirve
    para ver que haria Dexter HOY con la misma conversacion -- por ejemplo,
    antes de aprobar una habilidad motivada por ella.
    """
    tenant = request.args.get("tenant")
    id_conv = request.args.get("conversacion_id")
    if not tenant or not id_conv:
        return jsonify({"error": "Faltan parametros: tenant, conversacion_id."}), 400
    from nucleo.habilidades import casos_dorados
    try:
        mensajes = casos_dorados.mensajes_para_reproducir(tenant, id_conv)
    except casos_dorados.SinCaso as e:
        return jsonify({"error": mensaje_publico(e, "No se puede reproducir.")}), 404
    except Exception as e:
        registrar("simulador", "fallo al leer la conversacion a reproducir", error=e)
        return jsonify({"error": "No se pudo leer la conversacion."}), 500
    return jsonify({"mensajes": mensajes})


@app.post("/manual/revisiones/<id_revision>/descartar")
def manual_revisiones_descartar(id_revision):
    return _actualizar_revision(id_revision, "descartado")


# =============================================================================
#  CONFIGURACION GUIADA  -  propuestas de herramienta nuevas, pendientes de
#  aprobacion humana. Ver tenants/rapilink.config.yaml, rol
#  'configuracion_guiada', y nucleo/config/editor.py::
#  aprobar_herramienta_propuesta para el porque esto no salta la regla de
#  "crear una herramienta es trabajo de codigo".
# =============================================================================

@app.get("/configuracion/propuestas")
def configuracion_propuestas():
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        propuestas = persistencia.herramientas_propuestas_de(tenant, request.args.get("estado"))
    except Exception as e:
        registrar("configuracion-guiada", "fallo al leer propuestas", error=e)
        return jsonify({"error": "No se pudieron leer las propuestas."}), 500
    return jsonify({"propuestas": propuestas})


@app.post("/configuracion/propuestas/<id_propuesta>/aprobar")
def configuracion_propuesta_aprobar(id_propuesta):
    """
    Escribe la herramienta propuesta al catalogo REAL (editor.py) y recien
    despues marca la propuesta como 'aprobada' -- en ese orden, para que un
    borrador mal armado (le falta un campo, un rol que no existe) quede
    visiblemente sin aprobar en vez de aprobado pero sin efecto.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'."}), 400

    try:
        propuesta = persistencia.herramienta_propuesta_de(tenant, id_propuesta)
    except Exception as e:
        registrar("configuracion-guiada", "fallo al leer la propuesta", error=e)
        return jsonify({"error": "No se pudo leer la propuesta."}), 500
    if not propuesta:
        return jsonify({"error": f"La propuesta '{id_propuesta}' no existe."}), 404
    if propuesta["estado"] != "pendiente":
        return jsonify({"error": f"Esta propuesta ya esta '{propuesta['estado']}', "
                                 f"no se puede volver a aprobar."}), 400

    try:
        editor.aprobar_herramienta_propuesta(tenant, propuesta["herramienta_propuesta"])
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)

    olvidar_config(tenant)
    try:
        persistencia.resolver_herramienta_propuesta(
            tenant, id_propuesta, "aprobada", cuerpo.get("revisado_por"))
    except Exception as e:
        # La herramienta YA quedo escrita en el catalogo -- esto solo afecta
        # el rotulo de la propuesta. No se revierte lo ya guardado por esto.
        registrar("configuracion-guiada", "la herramienta se agrego pero no se pudo marcar la propuesta como aprobada", error=e)

    return jsonify({"ok": True, "estado": "aprobada"})


@app.post("/configuracion/propuestas/<id_propuesta>/rechazar")
def configuracion_propuesta_rechazar(id_propuesta):
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'."}), 400

    try:
        existe = persistencia.resolver_herramienta_propuesta(
            tenant, id_propuesta, "rechazada", cuerpo.get("revisado_por"),
            motivo_rechazo=cuerpo.get("motivo"))
    except Exception as e:
        registrar("configuracion-guiada", "fallo al rechazar", error=e)
        return jsonify({"error": "No se pudo guardar."}), 500

    if not existe:
        return jsonify({"error": f"La propuesta '{id_propuesta}' no existe."}), 404
    return jsonify({"ok": True, "estado": "rechazada"})


# =============================================================================
#  CONECTORES  -  conectar un sistema conocido eligiendolo de una lista.
#  Ver nucleo/conectores/catalogo.py.
#
#  'preparar' devuelve lo que VA a pasar sin que pase: cuantas herramientas
#  entran, cuales se saltean, que campos gana cada rol. Aplicar escribe datos
#  de clientes en el catalogo de un tenant -- que se pueda mirar antes no es
#  cortesia, es la unica forma de que la decision sea de una persona.
# =============================================================================

@app.get("/conectores")
def conectores_listar():
    try:
        return jsonify({"conectores": conectores.listar()})
    except Exception as e:
        registrar("conectores", "fallo al listar", error=e)
        return jsonify({"error": "No se pudieron leer los conectores."}), 500


@app.post("/conectores/<id_conector>/preparar")
def conectores_preparar(id_conector):
    """Que pasaria al aplicarlo. NO escribe nada."""
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'."}), 400
    try:
        plan = conectores.preparar(id_conector, cuerpo.get("areas") or {},
                                   _config_de(tenant), conectores.secretos_cargados(tenant))
    except conectores.ErrorConector as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    except Exception as e:
        registrar("conectores", "fallo al preparar", error=e)
        return jsonify({"error": "No se pudo preparar el conector."}), 500
    return jsonify({
        "conector": plan["conector"],
        # Solo los nombres: quien decide no necesita 25 definiciones completas,
        # necesita saber QUE entra y a quien.
        "nuevas": [{"nombre": h["nombre"], "roles": h["roles_permitidos"],
                    "escritura": not h.get("solo_lectura", True)}
                   for h in plan["nuevas"]],
        "salteadas": plan["salteadas"],
        "campos_por_rol": {r: {n: len(c) for n, c in v.items()}
                           for r, v in plan["campos_por_rol"].items()},
        "variables": plan["variables"],
        "secretos": plan["secretos"],
        # 12/11/2026: lo que FALTA, mirando lo cargado (ver catalogo.preparar).
        "faltan_secretos": plan["faltan_secretos"],
        "faltan_variables": plan["faltan_variables"],
        "credenciales_listas": plan["credenciales_listas"],
    })


@app.post("/conectores/<id_conector>/aplicar")
def conectores_aplicar(id_conector):
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'."}), 400
    try:
        plan = conectores.aplicar(tenant, id_conector, cuerpo.get("areas") or {})
    except conectores.ErrorConector as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)
    olvidar_config(tenant)
    return jsonify({"ok": True,
                    "agregadas": [h["nombre"] for h in plan["nuevas"]],
                    "salteadas": plan["salteadas"],
                    # Lo que TODAVIA falta: sin la credencial cargada, las
                    # herramientas estan en el catalogo y fallan al primer uso.
                    # 12/11/2026: solo lo que de verdad falta. Antes salian
                    # todos los del conector, cargados o no.
                    "faltan_secretos": plan["faltan_secretos"],
                    "faltan_variables": plan["faltan_variables"],
                    "credenciales_listas": plan["credenciales_listas"]})


# =============================================================================
#  CONSUMO  -  cuanto gasta la empresa, y en que punto del tope esta.
#  Ver nucleo/observabilidad/consumo.py.
#
#  EL ESTADO SE DECIDE ACA, NO EN LA PANTALLA. La maqueta original mostraba
#  "sin tope configurado", "0% del tope" y "asistente frenado por alcanzar el
#  tope" al mismo tiempo -- tres cosas que no pueden ser ciertas juntas. Peor:
#  sin tarifa cargada el costo es SIEMPRE cero, asi que el tope no puede
#  alcanzarse nunca y 'frenado' es inalcanzable en ese estado.
#
#  Si cada tarjeta decide sola si mostrarse, tarde o temprano se contradicen.
#  El servidor devuelve UN estado y la pantalla dibuja lo que corresponde.
# =============================================================================

@app.get("/consumo")
def consumo_resumen():
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        dias = max(1, min(int(request.args.get("dias") or 30), 366))
    except ValueError:
        dias = 30

    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    modelo = config.llm.modelo_por_defecto
    tarifas = config.llm.tarifas or {}
    hay_tarifa = modelo in tarifas
    gasto = consumo.estado_del_gasto(config, tenant)

    try:
        with persistencia.sesion(tenant) as (cur, org):
            cur.execute(
                """select dia, n_mensajes, tokens_entrada, tokens_salida, costo_usd
                     from asistente.usage_daily
                    where organization_id = %s
                      and dia > current_date - make_interval(days => %s)
                    order by dia desc""", (org, dias))
            filas = [{"dia": f["dia"].isoformat(), "n_mensajes": f["n_mensajes"],
                      "tokens_entrada": f["tokens_entrada"],
                      "tokens_salida": f["tokens_salida"],
                      "costo_usd": float(f["costo_usd"] or 0)}
                     for f in cur.fetchall()]

            # De OTRAS tablas: usage_daily tiene columnas n_conversaciones y
            # n_tool_calls que nadie escribe y siempre valen 0. No se sirven
            # desde ahi -- una cifra que siempre es cero se lee como "no pasa
            # nada" en vez de "no se mide".
            cur.execute(
                """select count(*) n,
                          percentile_disc(0.95) within group (order by duracion_ms) p95
                     from asistente.tool_calls
                    where organization_id = %s
                      and creado_en > now() - make_interval(days => %s)""",
                (org, dias))
            h = cur.fetchone() or {}
            cur.execute(
                """select count(*) n from asistente.conversations
                    where organization_id = %s
                      and creado_en > now() - make_interval(days => %s)""",
                (org, dias))
            c = cur.fetchone() or {}
    except Exception as e:
        registrar("consumo", "fallo al leer", error=e)
        return jsonify({"error": "No se pudo leer el consumo."}), 500

    return jsonify({
        "dias": dias,
        # 'sin_tarifa' gana sobre todo lo demas: sin ella el costo no existe y
        # cualquier cifra de gasto es ficcion. La pantalla no debe dibujar el
        # eje de costo, el medidor del tope ni el panel de frenado en ese
        # estado -- no porque queden feos, sino porque afirmarian algo falso.
        "estado": ("sin_tarifa" if not hay_tarifa
                   else "sin_tope" if not gasto["tope"]
                   else gasto["accion"]),
        "modelo": modelo,
        "hay_tarifa": hay_tarifa,
        # .model_dump() y no el objeto: desde que 'Tarifa' dejo de ser un
        # diccionario suelto para ganar validacion propia, Flask no la sabe
        # serializar y la ruta devolvia 500. La pantalla mostraba "no se pudo
        # contactar al asistente", que apunta a la red y no al dato.
        "tarifa": tarifas[modelo].model_dump() if hay_tarifa else None,
        "tope": gasto["tope"] or None,
        "gastado": gasto["gastado"],
        "porcentaje": gasto["porcentaje"],
        "mensaje_al_alcanzar_tope": config.limites.mensaje_al_alcanzar_tope or "",
        "dias_detalle": filas,
        "totales": {
            "n_mensajes": sum(f["n_mensajes"] for f in filas),
            "tokens_entrada": sum(f["tokens_entrada"] for f in filas),
            "tokens_salida": sum(f["tokens_salida"] for f in filas),
            "costo_usd": round(sum(f["costo_usd"] for f in filas), 6),
        },
        "herramientas": {"n": h.get("n") or 0, "p95_ms": h.get("p95")},
        "conversaciones": c.get("n") or 0,
        # EL DESGLOSE QUE usage_daily NO PODIA DAR. Sale de
        # asistente.consumo_eventos y responde las cuatro preguntas que antes
        # no tenian respuesta: por origen (produccion / evaluacion / prueba),
        # por servicio (conversacion / vision / transcripcion), por modelo, y
        # que se gasto SIN saber cuanto costo.
        #
        # Va aparte de 'totales' a proposito: 'totales' sigue siendo lo de
        # usage_daily, que es lo que el panel ya dibuja. Si esto viene vacio
        # --porque la migracion todavia no corrio-- la pantalla de hoy no
        # cambia en nada.
        "desglose": eventos_consumo.resumen(tenant, dias),
        # LO QUE CALCULAMOS CONTRA LO QUE COBRO EL PROVEEDOR.
        #
        # Esta comparacion ya se calculaba desde septiembre y no se mostraba
        # en ninguna pantalla. El 05/10/2026 la auditoria la corrio a mano y
        # encontro 2.86x de diferencia sostenida durante 23 dias: el dato
        # estaba, faltaba que alguien lo viera. Por eso ahora viaja al panel.
        #
        # No bloquea nada: es una señal de auditoria. Frenar la atencion por
        # una discrepancia contable seria cambiar un problema de dinero por
        # uno de servicio.
        "conciliacion": consumo.veredicto_conciliacion(config, tenant),
    })


#: Cuanto vale lo que contesto Meta sobre el uso del mes. Las analiticas de
#: Meta no son de tiempo real, y la pantalla se abre muchas veces: sin esto,
#: cada visita a Consumo seria una llamada a Meta.
SEGUNDOS_USO_WHATSAPP = 600.0
_uso_whatsapp: dict = {}
_uso_whatsapp_lock = threading.Lock()

#: Cuantos dias mira el «cuantos mensajes lleva cada tipo de caso».
DIAS_POR_TIPO_DE_CASO = 90


@app.get("/consumo/whatsapp")
def consumo_whatsapp():
    """
    WHATSAPP EN EL MES: lo que cobra Meta, lo que mando Dexter y cuanto lleva
    resolver cada tipo de caso (01/12/2026).

    Desde el 1/10/2026 Meta cobra por mensaje tambien las respuestas dentro de
    la ventana de 24 h (con un cupo gratis por numero y por mes), y nadie veia
    cuanto se estaba usando hasta que llegara la factura. Tres bloques, de
    tres fuentes, y cada uno dice lo suyo:

      meta       lo que Meta cuenta y cobra (whatsapp.uso_del_mes): la fuente
                 de la factura. 'disponible: false' con su motivo si el canal
                 esta apagado o Meta no contesta -- NUNCA un cero inventado.
      propios    lo que salio desde Dexter este mes, por quien lo escribio
                 (IA, una persona, el sistema), los avisos automaticos y las
                 encuestas. Explica el numero de Meta; no lo reemplaza.
      por_tipo   de los ultimos DIAS_POR_TIPO_DE_CASO dias, cuantos mensajes
                 lleva una conversacion de cada tipo. Es donde se ve que
                 conviene resolver en menos idas y vueltas.

    El mes es el de la EMPRESA (su zona horaria), desde el dia 1.
    """
    from datetime import datetime as _dt
    from zoneinfo import ZoneInfo

    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    try:
        zona = ZoneInfo(config.identidad.zona_horaria)
    except Exception:                                            # noqa: BLE001
        zona = timezone.utc
    ahora = _dt.now(zona)
    inicio_mes = ahora.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    meta = _uso_de_meta(config, tenant, int(inicio_mes.timestamp()), int(ahora.timestamp()))

    try:
        with persistencia.sesion(tenant) as (cur, org):
            cur.execute(
                """select m.rol, coalesce(m.origen, 'sin_registro') as origen, count(*) as n
                     from asistente.messages m
                     join asistente.conversations c
                       on c.id = m.conversation_id and c.organization_id = m.organization_id
                    where c.organization_id = %s and c.canal = 'whatsapp'
                      and m.rol in ('assistant', 'user') and m.creado_en >= %s
                    group by 1, 2""", (org, inicio_mes))
            por_origen = {(f["rol"], f["origen"]): int(f["n"]) for f in cur.fetchall()}
            cur.execute(
                """select evento, count(*) as n from asistente.mensajes_automaticos
                    where organization_id = %s and estado = 'enviado' and enviado_en >= %s
                    group by 1 order by 2 desc""", (org, inicio_mes))
            avisos = [{"evento": f["evento"], "n": int(f["n"])} for f in cur.fetchall()]
            cur.execute(
                """select count(*) as n from asistente.encuestas_whatsapp
                    where organization_id = %s and enviada_en >= %s""", (org, inicio_mes))
            encuestas = int((cur.fetchone() or {}).get("n") or 0)
            cur.execute(
                """select coalesce(nullif(c.etiqueta, ''), 'sin_tipo') as tipo,
                          count(distinct c.id) as conversaciones,
                          count(m.id) filter (where m.rol = 'user') as del_cliente,
                          count(m.id) filter (where m.rol = 'assistant'
                                                and coalesce(m.origen, 'ia') <> 'humano') as de_la_ia,
                          count(m.id) filter (where m.rol = 'assistant' and m.origen = 'humano') as de_personas,
                          count(distinct c.id) filter (where c.escalada_a_humano) as escaladas
                     from asistente.conversations c
                     left join asistente.messages m
                       on m.conversation_id = c.id and m.organization_id = c.organization_id
                    where c.organization_id = %s and c.canal = 'whatsapp'
                      and c.creado_en >= now() - make_interval(days => %s)
                    group by 1 order by 2 desc""", (org, DIAS_POR_TIPO_DE_CASO))
            tipos = cur.fetchall()
    except Exception as e:
        registrar("consumo", "fallo al leer el uso de whatsapp", error=e)
        return jsonify({"error": "No se pudo leer el uso de WhatsApp."}), 500

    salientes = {origen: n for (rol, origen), n in por_origen.items() if rol == "assistant"}
    por_tipo = []
    for f in tipos:
        conv = int(f["conversaciones"] or 0)
        if not conv:
            continue
        salen = int(f["de_la_ia"] or 0) + int(f["de_personas"] or 0)
        por_tipo.append({
            "tipo": f["tipo"],
            "conversaciones": conv,
            # Por conversacion, con un decimal: es un promedio, y redondearlo
            # a entero esconderia justo la diferencia que se busca.
            "del_cliente": round(int(f["del_cliente"] or 0) / conv, 1),
            "respuestas": round(salen / conv, 1),
            "de_personas": round(int(f["de_personas"] or 0) / conv, 1),
            "escaladas": int(f["escaladas"] or 0),
        })

    return jsonify({
        "desde": inicio_mes.isoformat(),
        "cupo_servicio_gratis": whatsapp.CUPO_SERVICIO_GRATIS_MES,
        "meta": meta,
        "propios": {
            "respuestas_ia": salientes.get("ia", 0),
            "respuestas_personas": salientes.get("humano", 0),
            "del_sistema": salientes.get("sistema", 0),
            # Filas viejas, de antes de registrar quien escribio cada mensaje.
            "sin_registro": salientes.get("sin_registro", 0),
            "mensajes_del_cliente": sum(n for (rol, _), n in por_origen.items() if rol == "user"),
            "avisos_automaticos": sum(a["n"] for a in avisos),
            "avisos_por_evento": avisos,
            "encuestas": encuestas,
        },
        "por_tipo": {"dias": DIAS_POR_TIPO_DE_CASO, "filas": por_tipo},
    })


def _uso_de_meta(config, tenant: str, desde: int, hasta: int) -> dict:
    """El bloque 'meta' de /consumo/whatsapp, con su memoria de unos minutos.
    Nunca levanta: dice por que no hay dato."""
    if not whatsapp.activo(config):
        return {"disponible": False, "motivo": "canal_apagado"}
    clave = (tenant, desde)
    with _uso_whatsapp_lock:
        guardado = _uso_whatsapp.get(clave)
    if guardado and (time.monotonic() - guardado[0]) < SEGUNDOS_USO_WHATSAPP:
        return guardado[1]
    try:
        uso = whatsapp.uso_del_mes(config, tenant, desde, hasta)
    except Exception as e:                                       # noqa: BLE001
        registrar("consumo", "Meta no devolvio el uso de whatsapp", tenant=tenant, error=e)
        return {"disponible": False, "motivo": "meta_no_contesta"}
    salida = {"disponible": True, "leido_en": datetime.now(timezone.utc).isoformat(), **uso}
    with _uso_whatsapp_lock:
        _uso_whatsapp[clave] = (time.monotonic(), salida)
    return salida


@app.put("/consumo/tarifa")
def consumo_guardar_tarifa():
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant, modelo = cuerpo.get("tenant"), cuerpo.get("modelo")
    if not tenant or not modelo:
        return jsonify({"error": "Faltan 'tenant' y 'modelo'."}), 400
    try:
        cache = cuerpo.get("entrada_cache")
        editor.guardar_tarifa(tenant, modelo,
                              float(cuerpo.get("entrada") or 0),
                              float(cuerpo.get("salida") or 0),
                              None if cache in (None, "") else float(cache),
                              descuento_fuera_pico=cuerpo.get("descuento_fuera_pico"),
                              ventanas_pico=cuerpo.get("ventanas_pico"))
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except (TypeError, ValueError):
        return jsonify({"error": "Las tarifas tienen que ser numeros."}), 400
    except Exception as e:
        return _error_al_guardar(e)
    olvidar_config(tenant)
    return jsonify({"ok": True})


@app.put("/consumo/tope")
def consumo_guardar_tope():
    """Guarda el tope mensual. Vacio o null lo saca; cero se rechaza."""
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta 'tenant'."}), 400
    crudo = cuerpo.get("tope")
    try:
        tope = None if crudo in (None, "") else float(crudo)
    except (TypeError, ValueError):
        return jsonify({"error": "El tope tiene que ser un numero."}), 400
    try:
        editor.guardar_tope_gasto(tenant, tope, cuerpo.get("mensaje"))
    except editor.ErrorEdicion as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        return _error_al_guardar(e)
    olvidar_config(tenant)
    return jsonify({"ok": True})


# =============================================================================
#  HABILIDADES  -  procedimientos que un agente carga cuando le hacen falta.
#  Ver nucleo/habilidades/catalogo.py (que son y por que no son documentos del
#  corpus) y analista.py (como se detecta que falta una).
#
#  Ninguna entra al prompt de ningun agente sin pasar por /aprobar: una
#  habilidad aprobada es lo que el agente va a seguir "al pie de la letra".
#  Mismo criterio que las propuestas de herramienta de aca arriba.
# =============================================================================

@app.get("/habilidades")
def habilidades_listar():
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        with persistencia.sesion(tenant) as (cur, org):
            cur.execute(
                """select h.id::text, h.codigo, h.nombre, h.cuando_usarla,
                          h.pasos, h.roles_permitidos, h.estado, h.origen,
                          h.evidencia, h.motivo_rechazo, h.creada_en,
                          h.aprobada_en, h.aprobada_por,
                          (select count(*) from asistente.habilidad_usos u
                            where u.habilidad_id = h.id) as usos
                     from asistente.habilidades h
                    where h.organization_id = %s
                    order by (h.estado = 'propuesta') desc, h.codigo""",
                (org,))
            filas = [dict(f) for f in cur.fetchall()]
    except Exception as e:
        registrar("habilidades", "fallo al leer", error=e)
        return jsonify({"error": "No se pudieron leer las habilidades."}), 500
    return jsonify({"habilidades": filas})


@app.post("/habilidades")
def habilidades_crear():
    """Crea una habilidad escrita a mano. Nace 'propuesta', igual que las del
    analista -- que la haya escrito una persona no la pone a operar sola."""
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    faltan = [c for c in ("codigo", "nombre", "cuando_usarla", "pasos")
              if not str(cuerpo.get(c) or "").strip()]
    if not tenant or faltan:
        return jsonify({"error": f"Faltan campos: {['tenant'] if not tenant else []}"
                                 f"{faltan}"}), 400
    try:
        with persistencia.sesion(tenant) as (cur, org):
            cur.execute(
                """insert into asistente.habilidades
                       (organization_id, codigo, nombre, cuando_usarla, pasos,
                        roles_permitidos, estado, origen)
                   values (%s, %s, %s, %s, %s, %s, 'propuesta', 'manual')
                   returning id::text""",
                (org, str(cuerpo["codigo"]).strip()[:60],
                 str(cuerpo["nombre"])[:200], str(cuerpo["cuando_usarla"]),
                 str(cuerpo["pasos"]), cuerpo.get("roles_permitidos") or []))
            fila = cur.fetchone()
    except Exception as e:
        registrar("habilidades", "fallo al crear", error=e)
        return jsonify({"error": "No se pudo crear. ¿Ya existe ese codigo?"}), 400
    return jsonify({"ok": True, "id": fila["id"]})


@app.post("/habilidades/<id_habilidad>/aprobar")
def habilidades_aprobar(id_habilidad):
    """Pone la habilidad a operar. Exige roles: sin roles no la ve nadie, y
    aprobar algo que nadie va a cargar es la forma silenciosa de creer que se
    resolvio un hueco que sigue abierto."""
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'."}), 400
    roles = cuerpo.get("roles_permitidos")
    try:
        with persistencia.sesion(tenant) as (cur, org):
            if roles is not None:
                cur.execute("""update asistente.habilidades set roles_permitidos = %s
                                where organization_id = %s and id = %s""",
                            (list(roles), org, id_habilidad))
            cur.execute("""select roles_permitidos from asistente.habilidades
                            where organization_id = %s and id = %s""",
                        (org, id_habilidad))
            fila = cur.fetchone()
            if not fila:
                return jsonify({"error": "Esa habilidad no existe."}), 404
            if not (fila["roles_permitidos"] or []):
                return jsonify({"error": "Asignale al menos un rol antes de "
                                         "aprobarla: sin rol no la ve ningun "
                                         "agente."}), 400
            cur.execute(
                """update asistente.habilidades
                      set estado = 'vigente', aprobada_en = now(),
                          aprobada_por = %s, motivo_rechazo = null
                    where organization_id = %s and id = %s""",
                (cuerpo.get("aprobada_por"), org, id_habilidad))
    except Exception as e:
        registrar("habilidades", "fallo al aprobar", error=e)
        return jsonify({"error": "No se pudo aprobar."}), 500
    return jsonify({"ok": True, "estado": "vigente"})


@app.post("/habilidades/<id_habilidad>/retirar")
def habilidades_retirar(id_habilidad):
    """Saca la habilidad de circulacion sin borrarla: los usos ya registrados
    siguen teniendo a que apuntar, y se puede saber que estuvo vigente."""
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'."}), 400
    try:
        with persistencia.sesion(tenant) as (cur, org):
            cur.execute(
                """update asistente.habilidades
                      set estado = 'obsoleta', motivo_rechazo = %s
                    where organization_id = %s and id = %s
                    returning id""",
                (cuerpo.get("motivo"), org, id_habilidad))
            if not cur.fetchone():
                return jsonify({"error": "Esa habilidad no existe."}), 404
    except Exception as e:
        registrar("habilidades", "fallo al retirar", error=e)
        return jsonify({"error": "No se pudo retirar."}), 500
    return jsonify({"ok": True, "estado": "obsoleta"})


@app.get("/habilidades/huecos")
def habilidades_huecos():
    """Que le falta saber hacer a cada agente, segun la operacion real.

    Solo detecta -- no llama al modelo ni escribe nada. Es la respuesta barata
    a "¿que le falta a este agente?", separada a proposito de proponer(), que
    ademas redacta. Ver nucleo/habilidades/analista.py.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        dias = int(request.args.get("dias") or analista.DIAS_POR_DEFECTO)
        patrones = analista.detectar(tenant, dias=dias)
    except Exception as e:
        registrar("habilidades", "fallo al detectar huecos", error=e)
        return jsonify({"error": "No se pudieron analizar las conversaciones."}), 500
    return jsonify({"dias": dias, "huecos": [
        {"rol": p.rol, "senal": p.senal, "motivo": p.motivo,
         "n_casos": p.n_casos, "codigo_habilidad": p.codigo_habilidad,
         "conversaciones": p.conversaciones[:20]} for p in patrones]})


@app.post("/habilidades/proponer")
def habilidades_proponer():
    """Detecta huecos Y redacta un borrador por cada uno. Todo queda en
    'propuesta'. Puede tardar: es una llamada al modelo por patron."""
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'."}), 400
    try:
        config = _config_de(tenant)
        resultados = analista.proponer(
            config, tenant, dias=int(cuerpo.get("dias") or analista.DIAS_POR_DEFECTO))
    except Exception as e:
        registrar("habilidades", "fallo al proponer", error=e)
        return jsonify({"error": "No se pudieron generar propuestas."}), 500
    return jsonify({"ok": True, "resultados": resultados})


#: Cuantos usos se devuelven en el detalle. Es para leer, no para contar: los
#: totales salen aparte, calculados en SQL sobre todos.
USOS_EN_DETALLE = 50


@app.get("/habilidades/<id_habilidad>/usos")
def habilidades_usos(id_habilidad):
    """En que conversaciones se cargo una habilidad, y si escalo igual
    (12/11/2026).

    La pantalla solo decia «N usos». Quien decide si un procedimiento sirve
    --o si hay que reescribirlo-- necesita lo que el analista ya mira en su
    senal (3): las conversaciones donde se cargo y AUN ASI paso a una persona.
    El dato estaba (habilidad_usos x conversations.escalada_a_humano); faltaba
    que llegara a la pantalla, con el enlace a cada conversacion.

    Los totales los calcula el codigo, no la pantalla (PRD 12.5), y separan lo
    real de lo simulado: una habilidad probada veinte veces en el simulador no
    tiene veinte usos con clientes. Solo identificadores, canal y fechas:
    nunca texto de la conversacion.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    reales = sorted(canales.REALES)
    try:
        with persistencia.sesion(tenant) as (cur, org):
            cur.execute("""select 1 from asistente.habilidades
                            where organization_id = %s and id = %s""",
                        (org, id_habilidad))
            if not cur.fetchone():
                return jsonify({"error": "Esa habilidad no existe."}), 404
            cur.execute(
                """select count(*) as usos,
                          count(*) filter (where c.canal = any(%s)) as usos_reales,
                          count(*) filter (where c.canal = any(%s)
                                             and c.escalada_a_humano) as escalo_igual_reales
                     from asistente.habilidad_usos u
                     left join asistente.conversations c on c.id = u.conversation_id
                    where u.organization_id = %s and u.habilidad_id = %s""",
                (reales, reales, org, id_habilidad))
            totales = dict(cur.fetchone() or {})
            cur.execute(
                """select u.conversation_id::text as conversation_id, u.rol,
                          u.creado_en, c.canal,
                          coalesce(c.escalada_a_humano, false) as escalo,
                          (c.canal = any(%s)) as real
                     from asistente.habilidad_usos u
                     left join asistente.conversations c on c.id = u.conversation_id
                    where u.organization_id = %s and u.habilidad_id = %s
                    order by u.creado_en desc
                    limit %s""",
                (reales, org, id_habilidad, USOS_EN_DETALLE))
            detalle = [dict(f) for f in cur.fetchall()]
    except Exception as e:
        registrar("habilidades", "fallo al leer los usos", error=e)
        return jsonify({"error": "No se pudieron leer los usos."}), 500
    for d in detalle:
        d["real"] = bool(d.get("real"))
    return jsonify({**totales, "detalle": detalle})


# =============================================================================
#  ACCIONES PROPUESTAS  -  escrituras con aprobacion_humana=True, pendientes
#  hasta que alguien las apruebe o rechace. Ver Herramienta.aprobacion_humana
#  (schema.py) y motor.py::_ejecutar_propuesta_de_accion/
#  ejecutar_accion_aprobada. Genero, no especifico de tickets -- cualquier
#  herramienta de escritura futura que declare aprobacion_humana entra por
#  aca, no hace falta un endpoint nuevo por cada una.
# =============================================================================

@app.get("/acciones/propuestas")
def acciones_propuestas():
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        acciones = persistencia.acciones_propuestas_de(tenant, request.args.get("estado"))
    except Exception as e:
        registrar("acciones", "fallo al leer propuestas", error=e)
        return jsonify({"error": "No se pudieron leer las acciones propuestas."}), 500

    # Que sea de legado lo decide el motor, no la pantalla: es la misma regla
    # que usa la guarda de aprobar, y tenerla en dos lugares es tenerla en
    # ninguno. La lista NO trae 'argumentos' (valores reales sin enmascarar).
    for accion in acciones:
        accion["es_legado"] = persistencia.es_accion_de_legado(accion)
    return jsonify({"acciones": acciones})


#: Lo que se le dice a quien intenta aprobar una accion de legado. Explica el
#: camino, porque un 409 sin salida se lee como una falla del sistema.
MOTIVO_LEGADO = (
    "Esta accion no esta vinculada a ninguna conversacion, asi que no hay "
    "contexto actual contra el cual comprobar que todavia tiene sentido. No se "
    "puede aprobar: si el problema sigue vivo, la conversacion de hoy la vuelve "
    "a proponer; si no, se cancela.")


@app.post("/acciones/propuestas/<id_accion>/aprobar")
def acciones_propuesta_aprobar(id_accion):
    """
    Ejecuta la escritura real contra la API externa y RECIEN DESPUES marca
    la accion como 'aprobada' -- mismo orden que aprobar una herramienta
    propuesta: si la API la rechaza, el resultado (y el error) quedan
    visibles en la misma fila, no se pierde ni se finge que salio bien.

    ⚠️ SALVO QUE SEA DE LEGADO (X24, gate G3). Una accion sin conversacion no
    tiene contra que revalidarse (§3.7) y sus argumentos son los de hace
    semanas: aprobarla ejecutaria a ciegas. Se rechaza con 409 ANTES de tocar
    nada -- ni la API externa, ni el estado de la fila.

    Hoy eso alcanza a las 36 (A5), porque la columna 'conversation_id' todavia
    no existe. Cuando B5 la traiga, la misma guarda deja pasar las que la
    tengan sin que haya que tocarla.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'."}), 400

    try:
        accion = persistencia.accion_propuesta_de(tenant, id_accion)
    except Exception as e:
        registrar("acciones", "fallo al leer la accion", error=e)
        return jsonify({"error": "No se pudo leer la accion."}), 500
    if not accion:
        return jsonify({"error": f"La accion '{id_accion}' no existe."}), 404

    # ANTES del chequeo de estado y ANTES de leer la config: lo que se prohibe
    # es llegar al ejecutor, y cualquier paso previo que pueda fallar o
    # escribir es un paso de mas en un camino que no deberia existir.
    if persistencia.es_accion_de_legado(accion):
        try:
            persistencia.registrar_aprobacion_rechazada(
                tenant, id_accion, MOTIVO_LEGADO, cuerpo.get("revisado_por"))
        except Exception as e:
            # Que no se pueda dejar constancia no puede convertir un rechazo en
            # una ejecucion: se registra el fallo y se rechaza igual.
            registrar("acciones", "no se pudo registrar el intento de aprobar legado",
                      error=e)
        registrar("acciones", "se rechazo aprobar una accion de legado", tenant=tenant)
        return jsonify({"error": MOTIVO_LEGADO, "codigo": "accion_de_legado",
                        "estado": accion["estado"],
                        "puede_cancelarse": accion["estado"] == "pendiente"}), 409

    if accion["estado"] != "pendiente":
        return jsonify({"error": f"Esta accion ya esta '{accion['estado']}', "
                                 f"no se puede volver a aprobar."}), 400

    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    quien = (cuerpo.get("revisado_por") or "").strip()
    if not quien:
        # Quien aprueba da la cara. El proxy lo saca de la sesion autenticada,
        # nunca del cuerpo que arma el navegador (§3.4) -- este endpoint solo
        # comprueba que llegue.
        return jsonify({"error": "Falta 'revisado_por': una ejecucion aprobada "
                                 "sin responsable no se puede auditar."}), 400
    if _aprobador_reservado(quien):
        return jsonify({"error": "Ese nombre de aprobador esta reservado."}), 400

    try:
        negado = _no_puede_aprobar(tenant, accion, cuerpo)
    except Exception as e:
        registrar("acciones", "fallo al leer la conversacion de la accion", error=e)
        return jsonify({"error": "No se pudo leer la conversacion."}), 500
    if negado:
        return jsonify({"error": negado}), 403

    return _aprobar_y_ejecutar(config, tenant, id_accion, quien)


# Quien puede aprobar cualquier accion, sin haber tomado la conversacion: los
# mismos roles de gestion del CRM (campo/permissions.py, ROLES_GESTION).
_ROLES_QUE_APRUEBAN = frozenset({"ADMIN", "SUPERVISOR", "OPERACIONES"})


def _no_puede_aprobar(tenant: str, accion: dict, cuerpo: dict) -> str | None:
    """
    Por que esta persona NO puede aprobar esta accion, o None si puede
    (17/12/2026).

    Aprobar es EJECUTAR una escritura en los sistemas de la empresa. Hasta hoy
    lo podia hacer cualquier sesion -- bodega incluida -- porque el proxy no
    miraba el rol. La regla es la de reiniciar el equipo: un jefe, o quien
    tomo la conversacion. Quien solo esta mirando no ejecuta sobre un caso
    ajeno.

    El rol y el usuario los arma el proxy DESDE LA SESION, nunca el navegador.
    El dueño sale de la BASE, no del pedido. Y la conversacion es la de la
    accion, no la de la URL: si no, bastaria tomar una conversacion propia y
    pasar el id de una accion ajena.

    Si el pedido no trae 'autor_rol' (un llamador interno anterior a esta
    regla) no se decide nada aca: lo sigue decidiendo quien llama, como antes.
    """
    if "autor_rol" not in cuerpo:
        return None
    rol = str(cuerpo.get("autor_rol") or "").strip().upper()
    if rol in _ROLES_QUE_APRUEBAN:
        return None

    autor_id = str(cuerpo.get("autor_usuario_id") or "").strip()
    conv = str(accion.get("conversation_id") or "").strip()
    if not autor_id or not conv:
        return "Solo un jefe puede aprobar esta acción."

    identidad = persistencia.identidad_de_conversacion(tenant, conv)
    duenio = str((identidad or {}).get("asignada_a_usuario_id") or "").strip()
    if not duenio:
        return "Toma la conversación antes de aprobar: la acción escribe en los sistemas de la empresa."
    if duenio != autor_id:
        return "La conversación la tiene otra persona: la aprueba ella o un jefe."
    return None


def _aprobar_y_ejecutar(config, tenant: str, id_accion: str, quien: str):
    """La respuesta Flask de _aprobar_y_ejecutar_datos: las dos entradas
    humanas (la cola y el boton de la Bandeja) la usan tal cual."""
    datos, codigo = _aprobar_y_ejecutar_datos(config, tenant, id_accion, quien)
    return jsonify(datos), codigo


def _aprobar_y_ejecutar_datos(config, tenant: str, id_accion: str, quien: str, *,
                              al_bloquear: str = "vencer") -> tuple[dict, int]:
    """
    Los cuatro pasos de §9.3 sobre una accion ya propuesta: reservar (que es
    aprobar, y para una irreversible escribe el sello), revalidar, ejecutar,
    resolver. Devuelve (datos, codigo http).

    TAMBIEN la usa la autonomia ganada (31/10/2026, PRD §2, Fase C): la misma
    cadena, con 'autonomia_ganada:<promocion>' como quien. Para ella, una
    guarda que frena la accion la devuelve a la cola de una persona
    (al_bloquear='liberar') en vez de vencerla: al cliente se le dijo que
    quedo pedido, y alguien tiene que verla.

    M06-F: vive aparte del endpoint porque hay DOS entradas humanas a la misma
    cadena -- aprobar una propuesta de la cola, y el boton de reinicio de la
    Bandeja -- y las dos tienen que ser exactamente el mismo camino. Una
    segunda copia de estos pasos seria una segunda maquina de aprobacion.
    """
    # ---- PASO 1: reservar. Transaccion corta y condicionada (§9.3) ----------
    try:
        reserva = persistencia.reservar_accion(tenant, id_accion, quien)
    except Exception as e:
        registrar("acciones", "fallo al reservar la accion", error=e)
        return ({"error": "No se pudo tomar la accion."}), 500

    if not reserva["ok"]:
        return (_NEGATIVAS.get(reserva["motivo"], {
            "error": "No se pudo aprobar esta accion.",
            "codigo": reserva["motivo"]})), _CODIGO_HTTP.get(reserva["motivo"], 409)

    reservada = reserva["accion"]
    conv = str(reservada.get("conversation_id") or "") or None
    herramienta = next((h for h in config.herramientas
                        if h.nombre == reservada["herramienta"]), None)
    if herramienta is None or not herramienta.aprobacion_humana:
        # El catalogo cambio entre proponer y aprobar (§3.7, condicion 3). No
        # se ejecuta, y vuelve a pendiente: puede que alguien este editando el
        # catalogo justo ahora.
        persistencia.liberar_accion(tenant, id_accion, "herramienta_fuera_de_catalogo")
        return ({"error": "La herramienta de esta accion ya no esta "
                                 "disponible para aprobacion.",
                        "codigo": "herramienta_fuera_de_catalogo"}), 409

    # ---- PASO 2: revalidar. FUERA de transaccion (§3.7, X23) ----------------
    veredicto = revalidacion.revalidar(config, tenant, herramienta, reservada)

    if veredicto.desenlace == revalidacion.NO_SE_PUDO:
        # No se pudo comprobar != no se cumple. No se ejecuta nada y la accion
        # vuelve a estar disponible: el operador reintenta cuando la API
        # responda.
        persistencia.liberar_accion(tenant, id_accion, veredicto.codigo)
        return ({"error": "No se pudo comprobar que esta accion siga "
                                 "aplicando. No se ejecuto nada: se puede "
                                 "reintentar.",
                        "codigo": "revalidacion_indeterminada",
                        "detalle": veredicto.codigo, "estado": "pendiente"}), 503

    if veredicto.desenlace == revalidacion.NO_CUMPLE and al_bloquear == "liberar":
        #  La autonomia no decide que "ya no aplica": lo mira una persona.
        persistencia.liberar_accion(tenant, id_accion, veredicto.codigo)
        return ({"ok": False, "estado": "pendiente", "codigo": "revalidacion_fallida",
                 "detalle": veredicto.codigo}), 409
    if veredicto.desenlace == revalidacion.NO_CUMPLE:
        persistencia.vencer_accion(tenant, id_accion, veredicto.codigo, conv)
        return ({"error": veredicto.detalle or "Esta accion ya no aplica.",
                        "codigo": "revalidacion_fallida",
                        "detalle": veredicto.codigo, "estado": "vencida"}), 409

    # ---- PASO 3: ejecutar. FUERA de transaccion -----------------------------
    # M06-F: UNA sola cadena. Una irreversible (R3/R4 y las excepciones de
    # M06-E) sigue el mismo ciclo B5 -- reservar, revalidar, ejecutar,
    # resolver -- y lo unico que cambia es QUIEN ejecuta: la puerta critica de
    # la frontera, que exige la aprobacion atada a la accion exacta. Esa
    # aprobacion es la reserva de arriba: 'reservar_accion' escribio el sello
    # en la misma escritura que paso la fila a 'ejecutando'.
    #
    # Se ejecuta la fila RELEIDA de la base, nunca el cuerpo de este request ni
    # el 'returning' de la reserva: lo que sale es lo que quedo escrito.
    verificacion_pendiente = None
    if getattr(herramienta, "irreversible", False):
        try:
            fila = persistencia.accion_propuesta_de(tenant, id_accion)
        except Exception as e:
            registrar("acciones", "fallo al releer la accion reservada", error=e)
            fila = None
        if not fila or fila.get("estado") != "ejecutando":
            # No se ejecuto nada: vuelve a estar disponible.
            persistencia.liberar_accion(tenant, id_accion, "relectura_fallida")
            return ({"error": "No se pudo releer la accion aprobada. No "
                                     "se ejecuto nada: se puede reintentar.",
                            "codigo": "relectura_fallida", "estado": "pendiente"}), 503
        resultado, codigo_error, verificacion_pendiente =             motor.ejecutar_accion_irreversible(config, fila, tenant)
    else:
        resultado, codigo_error = motor.ejecutar_accion_aprobada(config, reservada)

    # Una guarda del CODIGO freno la accion antes del efecto (kill switch,
    # techo, aprobacion alterada, previas que ya no se cumplen, idempotencia):
    # no salio nada hacia el tercero. No es un fallo del sistema externo y no
    # queda como 'ejecutada_fallo'. Queda 'vencida' con el codigo del bloqueo:
    # la aprobacion era para ESE momento y no se reutiliza sola.
    #  Un bloqueo de la FRONTERA (interruptor, techo, autorizacion, aprobacion,
    #  autonomia que dejo de estar vigente) no es una ejecucion fallida: no
    #  salio nada. Para la autonoma se trata como cualquier guarda -- vuelve a
    #  una persona -- y nunca degrada (auditor de frontera, 31/10/2026). El
    #  camino humano queda como estaba.
    de_frontera = bool((resultado or {}).get("bloqueo_de_frontera"))
    if codigo_error in motor.CODIGOS_DE_BLOQUEO or (de_frontera and al_bloquear == "liberar"):
        if al_bloquear == "liberar":
            persistencia.liberar_accion(tenant, id_accion, codigo_error)
            return ({"ok": False, "estado": "pendiente", "codigo": codigo_error,
                     "error": "Una guarda del sistema freno la ejecucion autonoma: "
                              "queda para que una persona la apruebe."}), 409
        persistencia.vencer_accion(tenant, id_accion, codigo_error, conv)
        return ({"ok": False, "estado": "vencida", "codigo": codigo_error,
                        "error": (resultado or {}).get("error")
                                 or "Una guarda del sistema freno esta accion.",
                        "resultado": resultado}), 409
    incierto = bool(codigo_error) and _es_incierto(codigo_error)

    # ---- PASO 3b: confirmar el efecto, releyendo ----------------------------
    # Un 2xx dice que el pedido se acepto, no que el efecto ocurrio. Para las
    # herramientas cuya politica sabe como comprobarlo, se vuelve a leer.
    #
    # Y NO se reintenta el POST pase lo que pase: WispHub no permite consultar
    # promesas ni recuperarlas por referencia, asi que un segundo intento no
    # se puede reconciliar con el primero. Maximo un POST por accion aprobada
    # (misma regla que Q2 para crear_ticket).
    confirmado, detalle_confirmacion = _confirmar_efecto(
        config, tenant, herramienta, reservada, codigo_error)

    # ---- PASO 4: el desenlace, con su evento --------------------------------
    try:
        persistencia.resolver_ejecucion_de_accion(
            tenant, id_accion, resultado=resultado, codigo_error=codigo_error,
            incierto=incierto, aprobada_por=quien, conversation_id=conv)
    except Exception as e:
        # El efecto pudo haber ocurrido y no se pudo anotar. Queda
        # 'ejecutando', que es lo correcto: T20 la pasa a 'desconocida' y nadie
        # la reejecuta sola (§9.3 paso 5).
        registrar("acciones", "la accion se ejecuto y no se pudo guardar el desenlace",
                  error=e)

    if codigo_error and not de_frontera:
        #  CONDICION 4 (PRD §2, Fase D): una ejecucion que fallo o quedo
        #  incierta degrada la autonomia de esa herramienta en esta empresa,
        #  la haya ejecutado una persona o la autonomia. No-op si no la tenia.
        _degradar_autonomia(tenant, herramienta.nombre,
                            "una ejecucion fallo o quedo incierta",
                            {"accion": str(id_accion), "codigo": str(codigo_error)})
    elif confirmado is False:
        #  Se releyo y el efecto NO esta: lo mismo.
        _degradar_autonomia(tenant, herramienta.nombre, "se releyo y el efecto no estaba",
                            {"accion": str(id_accion)})

    if verificacion_pendiente and conv and not codigo_error:
        # El efecto salio EN ESTA pasada (reiniciar_ont): se comprueba despues,
        # contra la conversacion de la que salio la propuesta.
        try:
            persistencia.guardar_verificacion_pendiente(
                tenant, conv, herramienta.nombre, verificacion_pendiente)
        except Exception as e:
            registrar("acciones", "no se pudo anotar la verificacion de la accion",
                      error=e)
            #  Un efecto que nadie va a medir no puede sostener una autonomia.
            _degradar_autonomia(tenant, herramienta.nombre,
                                "no se pudo anotar la verificacion del efecto",
                                {"accion": str(id_accion)})

    if incierto:
        return ({"ok": False, "estado": "desconocida",
                        "error_ejecucion": codigo_error,
                        "mensaje": "No se sabe si la accion llegó a hacerse. NO se "
                                   "reintenta: hay que comprobarlo a mano."}), 502
    if codigo_error:
        return ({"ok": False, "estado": "ejecutada_fallo",
                        "error_ejecucion": codigo_error, "resultado": resultado}), 502

    return _salida_ejecutada_ok(resultado, confirmado, detalle_confirmacion), 200


def _degradar_autonomia(tenant: str, herramienta: str, motivo: str, evidencia: dict) -> bool:
    """Condicion 4 (PRD §2): baja la autonomia ganada de la herramienta. Nunca
    rompe a quien llama: si no se puede escribir, queda en el log (y la
    proxima ejecucion autonoma igual exige que la promocion siga vigente).
    True si quedo escrita la degradacion."""
    try:
        from nucleo.persistencia import autonomia_ganada as registro

        fila = registro.degradar(tenant, herramienta, motivo, evidencia)
        if fila:
            registrar("autonomia_ganada", "autonomia degradada por el codigo",
                      tenant=tenant, herramienta=herramienta)
        return bool(fila)
    except (Exception, SystemExit) as e:                        # noqa: BLE001
        registrar("autonomia_ganada", "no se pudo degradar la autonomia",
                  tenant=tenant, herramienta=herramienta, error=e)
        return False


def _aprobador_reservado(quien: str) -> bool:
    """Ninguna persona firma como la autonomia (aprobacion.PREFIJO_AUTONOMIA)."""
    from nucleo.seguridad import aprobacion

    return (quien or "").strip().lower().startswith(aprobacion.PREFIJO_AUTONOMIA)


#: Cuanto espera la ejecucion autonoma despues de que el turno contesto: el
#: cliente tiene que leer "quedo pedido" ANTES de que se le reinicie el equipo
#: (si usa el wifi de esa misma ONT, despues no le llega nada).
SEGUNDOS_ANTES_DE_LA_AUTONOMA = 8


def _lanzar_autonomas(config, tenant: str, canal: str, id_sesion: str, estado: dict,
                      cerrada: bool) -> None:
    """
    Las acciones autonomas que dejo el turno, en un hilo y un rato despues de
    contestar (PRD §2, Fase C). No se lanza nada si el turno escalo o cerro, ni
    fuera de un canal real (el simulador no reinicia equipos solo). Justo antes
    de cada una se vuelve a preguntar si el turno sigue al mando (D25): si una
    persona intervino en el medio, no sale.
    """
    pendientes = estado.pop("autonomas_por_ejecutar", None) or []
    if not pendientes:
        return
    if canal not in canales.REALES or cerrada or estado.get("escalada_del_turno") \
            or estado.get("escalada"):
        registrar("autonomia_ganada", "no se ejecuta sola: el turno escalo, cerro o no es un canal real",
                  tenant=tenant, acciones=len(pendientes))
        return

    def correr():
        time.sleep(SEGUNDOS_ANTES_DE_LA_AUTONOMA)
        for accion_id, herr in pendientes:
            # CON EL PROCESO SALIENDO NO SE EMPIEZA UN EFECTO. Un despliegue
            # espera a los turnos en vuelo (en_vuelo), asi que este hilo puede
            # despertar con el SIGTERM ya recibido; empezar ahi un reinicio y
            # que lo corte el tope es la peor combinacion. La propuesta queda
            # para una persona, igual que cuando no se puede medir el volumen.
            if en_vuelo.apagando():
                registrar("autonomia_ganada", "el motor se esta apagando: queda para una persona",
                          tenant=tenant)
                continue
            try:
                if not _efecto_del_turno(tenant, canal, id_sesion, estado, "autonomia_ganada"):
                    continue
                _ejecutar_si_es_autonoma(config, tenant, accion_id, herr)
            except Exception as e:                               # noqa: BLE001
                registrar("autonomia_ganada", "la ejecucion autonoma fallo", tenant=tenant, error=e)

    # Por en_vuelo: una ejecucion ya empezada termina antes de que el proceso
    # salga, en vez de quedar cortada a mitad del efecto.
    en_vuelo.lanzar(correr, nombre="autonomia-ganada")


def _ejecutar_si_es_autonoma(config, tenant: str, accion_id: str, herramienta) -> dict | None:
    """
    Si la herramienta tiene autonomia ganada vigente en esta empresa, ejecuta
    la propuesta recien ligada a su conversacion por la MISMA cadena que una
    aprobacion humana, firmada por la promocion (PRD §2, Fase C). None si no
    es autonoma. Nunca rompe el turno.

    Solo irreversibles con aprobacion humana: son las unicas que pasan por
    frontera.critica(), que es donde se vuelve a exigir -- en el instante de
    ejecutar -- que la promocion siga vigente, ademas del interruptor y el
    techo.
    """
    if herramienta is None or not getattr(herramienta, "aprobacion_humana", False) \
            or not getattr(herramienta, "irreversible", False):
        return None
    from nucleo.seguridad import aprobacion, autonomia_ganada
    from nucleo.persistencia import autonomia_ganada as registro

    #  POR AGENTE (02/11/2026): la promocion que vale es la del agente que la
    #  pidio. Si no se puede leer la propuesta, no se adivina: queda para una
    #  persona.
    try:
        propuesta = persistencia.accion_propuesta_de(tenant, accion_id)
    except (Exception, SystemExit) as e:                         # noqa: BLE001
        registrar("autonomia_ganada", "no se pudo leer la propuesta: queda para una persona",
                  tenant=tenant, herramienta=herramienta.nombre, error=e)
        return None
    if not propuesta:
        #  Sin propuesta no hay agente que mirar: no se adivina lo general.
        return None
    rol_solicitante = propuesta.get("rol_solicitante") or None
    vigente = autonomia_ganada.vigente(tenant, herramienta.nombre, leer=registro.vigente,
                                       config_herramienta=herramienta, rol=rol_solicitante)
    if vigente.get("estado") == autonomia_ganada.YA_ES_CRITICA:
        _degradar_autonomia(tenant, herramienta.nombre,
                            "se promovio sin evidencia por no critica y hoy la empresa "
                            "la declara critica", {"promocion_id": vigente.get("promocion_id")})
        return None
    if not vigente.get("autonoma"):
        return None
    try:
        sin_resolver = registro.verificaciones_sin_resolver(
            tenant, herramienta.nombre, autonomia_ganada.HORAS_SIN_RESOLVER, vigente.get("desde"))
        por_hora = registro.ejecuciones_autonomas(tenant, herramienta.nombre, horas=1)
        fila = persistencia.accion_propuesta_de(tenant, accion_id) or {}
        misma = registro.ejecuciones_autonomas(tenant, herramienta.nombre, horas=24,
                                               hash_argumentos=fila.get("hash_argumentos"))
    except (Exception, SystemExit) as e:                         # noqa: BLE001
        registrar("autonomia_ganada", "no se pudo medir el volumen: queda para una persona",
                  tenant=tenant, herramienta=herramienta.nombre, error=e)
        return None
    if sin_resolver >= autonomia_ganada.MAXIMO_SIN_RESOLVER:
        #  Reinicios que nadie midio: no son evidencia, y la autonomia baja.
        _degradar_autonomia(tenant, herramienta.nombre,
                            "verificaciones sin resolver: el efecto no se esta midiendo",
                            {"sin_resolver": sin_resolver})
        return None
    if por_hora >= autonomia_ganada.TOPE_POR_HORA or \
            misma >= autonomia_ganada.TOPE_MISMA_ACCION_POR_DIA:
        #  Tope de volumen: no degrada (no es una falla), queda para una persona.
        registrar("autonomia_ganada", "tope de volumen: queda para una persona", tenant=tenant,
                  herramienta=herramienta.nombre, por_hora=por_hora, misma_accion=misma)
        return None
    try:
        datos, codigo = _aprobar_y_ejecutar_datos(
            config, tenant, accion_id, f"{aprobacion.PREFIJO_AUTONOMIA}{vigente['promocion_id']}",
            al_bloquear="liberar")
    except Exception as e:                                       # noqa: BLE001
        registrar("autonomia_ganada", "la ejecucion autonoma fallo", tenant=tenant,
                  herramienta=herramienta.nombre, error=e)
        return {"ok": False, "estado": "desconocido"}
    registrar("autonomia_ganada", "accion ejecutada por autonomia ganada", tenant=tenant,
              herramienta=herramienta.nombre, http=codigo, ok=bool(datos.get("ok")),
              estado=datos.get("estado"))
    return datos


def _confirmar_efecto(config, tenant, herramienta, reservada, codigo_error):
    """
    Releer para comprobar que el efecto ocurrio. Devuelve (confirmado, detalle).

    Dos casos no se comprueban, y por razones opuestas:
      con codigo_error   el pedido ya fallo o quedo incierto; releer no
                         cambiaria el desenlace y puede confundirlo
      sin politica       la herramienta no declara como comprobarse

    Vive aparte del endpoint porque el 'if' es la guarda: dentro, una mutacion
    que lo apagaba entero dejaba el test verde -- el arbol de sintaxis ve la
    llamada aunque este muerta, y una prueba que mira el archivo no distingue
    codigo alcanzable de codigo presente.
    """
    if codigo_error or getattr(herramienta, "politica", None) is None:
        return None, None
    from nucleo.facturacion import politicas as politicas_facturacion

    confirmado, detalle = politicas_facturacion.confirmar(
        config, tenant, herramienta, reservada.get("argumentos") or {})
    registrar("acciones", "confirmacion del efecto", herramienta=herramienta.nombre,
              confirmado=confirmado, detalle=detalle)
    return confirmado, detalle


def _salida_ejecutada_ok(resultado, confirmado, detalle):
    """
    La respuesta cuando el sistema externo ACEPTO el pedido.

    Son TRES hechos distintos y no se colapsan en uno:

        ok: True          el pedido se acepto. Siempre, si llegamos aca.
        confirmado: True  ademas se releyo y el efecto ESTA
        confirmado: False se releyo y NO esta
        confirmado: None  no se pudo releer -- ni si ni no

    Vive aparte del endpoint para poder ejercitar las cuatro ramas sin montar
    Flask ni una base. Antes estaba dentro, y una mutacion que apagaba la
    confirmacion entera dejaba el test verde: se estaba afirmando sobre el
    TEXTO del archivo en vez de sobre lo que devuelve.
    """
    salida = {"ok": True, "estado": "ejecutada_ok", "resultado": resultado}
    if detalle is None:
        return salida
    salida["confirmado"] = confirmado
    salida["confirmacion"] = detalle
    if confirmado is False:
        salida["mensaje"] = ("El pedido se aceptó pero el efecto NO se pudo "
                             "verificar en el sistema externo. No se reintenta: "
                             "hay que revisarlo a mano.")
    elif confirmado is None:
        salida["mensaje"] = ("El pedido se aceptó y no se pudo comprobar el "
                             "efecto. NO se reintenta.")
    return salida


#: Lo que se le responde a cada negativa de la reserva. Texto propio por motivo:
#: "no se pudo" a secas obliga a adivinar si hay que reintentar, esperar o
#: avisarle a alguien.
_NEGATIVAS = {
    "no_existe": {"error": "Esta accion no existe.", "codigo": "no_existe"},
    "de_legado": {"error": MOTIVO_LEGADO, "codigo": "accion_de_legado"},
    "vencida": {"error": "Esta accion pasó su plazo de vigencia y ya no se "
                         "ejecuta. Si el problema sigue, hay que proponerla de "
                         "nuevo desde la conversación.",
                "codigo": "vencida", "estado": "vencida"},
    "conversacion_cerrada": {"error": "La conversación de esta accion está "
                                      "cerrada.",
                             "codigo": "conversacion_cerrada"},
    "ya_no_pendiente": {"error": "Alguien más ya resolvió esta accion.",
                        "codigo": "ya_no_pendiente"},
}
_CODIGO_HTTP = {"no_existe": 404}

#: Fallos donde NO se puede afirmar que el efecto no ocurrio: el pedido pudo
#: haber viajado antes de cortarse. Mismo criterio que B4 -- unknown != failed,
#: y por eso terminan en 'desconocida' en vez de 'ejecutada_fallo'.
_ERRORES_INCIERTOS = ("Timeout", "ConnectionError", "ChunkedEncoding",
                      "ReadTimeout", "ConnectTimeout", "RemoteDisconnected")


def _es_incierto(codigo_error: str) -> bool:
    return any(marca in (codigo_error or "") for marca in _ERRORES_INCIERTOS)


@app.post("/acciones/propuestas/<id_accion>/rechazar")
def acciones_propuesta_rechazar(id_accion):
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'."}), 400
    # Quien rechaza y por que, obligatorios (12/11/2026, contrato T14): un «no»
    # sin autor no se puede auditar y sin motivo no le enseña nada a la
    # evidencia de autonomia ganada. Mismo criterio que /cancelar.
    revisado_por = (cuerpo.get("revisado_por") or "").strip()
    motivo = (cuerpo.get("motivo") or "").strip()
    if not revisado_por:
        return jsonify({"error": "Falta quién rechaza ('revisado_por')."}), 400
    if not motivo:
        return jsonify({"error": "Falta el motivo del rechazo ('motivo')."}), 400

    try:
        existe = persistencia.resolver_accion_propuesta(
            tenant, id_accion, "rechazada", revisado_por[:200],
            motivo_rechazo=motivo[:500])
    except Exception as e:
        registrar("acciones", "fallo al rechazar", error=e)
        return jsonify({"error": "No se pudo guardar."}), 500

    if not existe:
        # M06-F: rechazar es un compare-and-set sobre 'pendiente'. Antes pisaba
        # cualquier estado -- una accion ya 'ejecutando' (aprobada, con su sello
        # y quiza con el efecto en viaje) podia quedar como 'rechazada' y
        # borrar el rastro de que salio. Si la fila existe, se dice en que
        # estado esta; si no, 404.
        try:
            actual = persistencia.accion_propuesta_de(tenant, id_accion)
        except Exception:
            actual = None
        if actual:
            return jsonify({"error": f"Esta accion ya esta '{actual['estado']}', "
                                     f"no se puede rechazar.",
                            "estado": actual["estado"]}), 409
        return jsonify({"error": f"La accion '{id_accion}' no existe."}), 404
    return jsonify({"ok": True, "estado": "rechazada"})


@app.post("/acciones/propuestas/<id_accion>/cancelar")
def acciones_propuesta_cancelar(id_accion):
    """
    Cancela una accion que quedo obsoleta, con su motivo y su evento (§11.4).

    NO es rechazar. Rechazada es "alguien la evaluo y dijo que no"; cancelada
    es "quedo obsoleta y nadie la va a evaluar". Ninguna de las dos ejecuta
    nada, pero en un registro que existe para auditar la diferencia es el
    registro entero -- y es la que §11.4 pide para las 36.

    El motivo es obligatorio: 36 filas canceladas sin explicacion no le dicen
    nada a quien las mire el mes que viene. Quien cancela tambien da la cara,
    igual que en cualquier otro evento de operador.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    motivo = (cuerpo.get("motivo") or "").strip()
    quien = (cuerpo.get("cancelada_por") or "").strip()
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'."}), 400
    if not motivo:
        return jsonify({"error": "Falta el campo 'motivo': una cancelacion sin "
                                 "motivo no explica nada."}), 400
    if not quien:
        return jsonify({"error": "Falta el campo 'cancelada_por'."}), 400

    try:
        estado, la_cancele = persistencia.cancelar_accion_propuesta(
            tenant, id_accion, motivo, quien)
    except Exception as e:
        registrar("acciones", "fallo al cancelar", error=e)
        return jsonify({"error": "No se pudo cancelar la accion."}), 500

    if estado is None:
        return jsonify({"error": f"La accion '{id_accion}' no existe."}), 404
    if not la_cancele:
        # Ya la habia resuelto alguien -- incluso si tambien fue cancelando.
        # Se dice cual es su estado en vez de pisarlo: dos operadores mirando
        # la misma lista es lo normal, y el segundo tiene que enterarse de que
        # llego tarde en vez de creer que hizo algo.
        return jsonify({"error": f"Esta accion ya esta '{estado}'.",
                        "estado": estado}), 409
    return jsonify({"ok": True, "estado": "cancelada"})


# =============================================================================
#  CORPUS  -  cargar documentacion sin pasar por la consola, y consultar que
#  hay publicado hoy
# =============================================================================
#  Hasta ahora, meter un documento al corpus exigia un desarrollador con el
#  repo, el .env y Ollama: dejar el .docx en corpus/<slug>/ y correr
#  cli/cargar_corpus.py. Eso contradice la regla de ARQUITECTURA.md ("dar de
#  alta un ISP nuevo = ... cargar sus documentos. Cero cambios en nucleo/"):
#  de los tres pasos, ese era el unico que la empresa no podia hacer sola.
#
#  La escritura es la MISMA que usa el CLI (nucleo/ingesta/corpus.py); lo unico
#  que cambia es de donde viene el archivo y con que rol se escribe. La lectura
#  (GET, mas abajo) es distinta de /manual/*: eso es material crudo todavia sin
#  redactar, esto es lo que ya esta publicado y el motor puede recuperar.

EXTENSIONES_SOPORTADAS = (".docx",)


@app.post("/corpus/documentos")
def corpus_ingerir():
    """
    Recibe un documento y lo deja fragmentado, vectorizado y buscable.

    Multipart (el unico endpoint del motor que recibe un archivo; los demas son
    JSON): 'tenant', 'archivo', y opcionalmente 'roles' (lista separada por
    comas), 'storage_path' y 'forzar'.

    Escribe con sesion(), que baja a 'app_backend' y aplica RLS. El CLI, en
    cambio, se conecta como 'postgres' con BYPASSRLS porque es herramienta de
    operacion -- esa diferencia es deliberada, y por eso el modulo de ingesta
    recibe el cursor en vez de abrirlo.
    """
    import hashlib
    import tempfile
    from pathlib import Path

    tenant = request.form.get("tenant")
    archivo = request.files.get("archivo")
    if not tenant or archivo is None or not archivo.filename:
        return jsonify({"error": "Faltan campos: tenant, archivo"}), 400

    nombre = Path(archivo.filename).name
    if Path(nombre).suffix.lower() not in EXTENSIONES_SOPORTADAS:
        # Explicito y no en silencio: el fragmentador es especifico de Word, y
        # un PDF aceptado "a medias" quedaria como un documento vacio dentro
        # del corpus, que es peor que un rechazo.
        return jsonify({"error": f"Solo se admite {', '.join(EXTENSIONES_SOPORTADAS)}. "
                                 f"'{nombre}' no se puede fragmentar."}), 400

    forzar = str(request.form.get("forzar", "")).lower() in ("1", "true", "si", "on")

    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    try:
        roles = ingesta.roles_validos(config, request.form.get("roles"))
    except ValueError as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400

    datos = archivo.read()
    hash_ = hashlib.sha256(datos).hexdigest()

    try:
        # El temporal CONSERVA EL NOMBRE ORIGINAL. procesar() usa 'ruta.stem'
        # como respaldo del codigo y el titulo cuando el documento no los
        # declara adentro; con un nombre aleatorio, ese documento quedaria
        # registrado con el nombre del temporal y nadie lo notaria.
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / nombre
            ruta.write_bytes(datos)

            perfil, tokens = ingesta.perfil_desde_config(config)
            doc = procesar(ruta, perfil=perfil, max_tokens=tokens)

            # Si el .docx trae su propia tabla de roles, manda esa: el valor
            # viaja con el documento. El del formulario es el respaldo para
            # los que todavia no la tienen.
            roles_doc = ingesta.roles_validos(config, getattr(doc, "roles", None))

            # VECTORIZAR SIN UNA CONEXION TOMADA (22/09/2026, auditoria previa
            # al pool). `ingerir` recibia el cursor y llamaba a OpenAI UNA VEZ
            # POR FRAGMENTO dentro del `with`: un documento largo retenia la
            # conexion minutos. Con un pool eso no agota conexiones nuevas --
            # agota las del pool, y de paso hace esperar a todos los demas.
            #
            # Ahora son tres pasos: una consulta corta para saber si hace
            # falta, los embeddings SIN conexion, y otra consulta corta para
            # escribir. La decision sigue siendo de `ingerir`; esto solo evita
            # gastar embeddings cuando el archivo no cambio.
            with persistencia.sesion(tenant) as (cur, org):
                hace_falta = ingesta.hay_que_vectorizar(
                    cur, org, doc, hash_, forzar=forzar)

            vectores = ([ingesta.vectorizar(f.contextualizar(doc))
                         for f in doc.fragmentos] if hace_falta else [])

            with persistencia.sesion(tenant) as (cur, org):
                resultado = ingesta.ingerir(
                    cur, org, doc, hash_,
                    vectores=vectores,
                    modelo_embeddings=config.rag.modelo_embeddings,
                    roles_permitidos=roles_doc or roles,
                    storage_path=request.form.get("storage_path"),
                    forzar=forzar,
                    # El archivo tal cual se subio: es la evidencia de QUE se
                    # aprueba despues. Los fragmentos son derivados; sin el
                    # original, "Fulano aprobo esto" no se puede verificar.
                    original=datos,
                    nombre_archivo=nombre,
                    mime=archivo.mimetype,
                    perfil_fragmentacion={
                        "max_tokens": tokens,
                        "exigir_multinivel_sin_estilo":
                            perfil.exigir_multinivel_sin_estilo,
                        "titulo_un_nivel_en_tabla": perfil.titulo_un_nivel_en_tabla,
                    },
                    # Lo subido desde la interfaz entra PENDIENTE: se
                    # vectoriza, pero match_chunks no lo recupera hasta que
                    # una persona lo apruebe (ver supabase/202608231328_aprobacion_documentos). Subir un
                    # archivo y publicarlo dejan de ser el mismo acto.
                    #
                    # El CLI mantiene 'vigente' a proposito: exige
                    # credenciales de base y es herramienta de operacion,
                    # como una migracion -- quien lo corre ya decidio.
                    estado="pendiente")
    except ingesta.VersionAprobadaInmutable as e:
        # 409 y no 400: la peticion esta bien formada, lo que pasa es que el
        # recurso esta en un estado que no admite esa operacion. Y no es un
        # fallo que haya que investigar en los logs -- es una regla del
        # producto contandose a quien la choco.
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 409
    except ingesta.RolesInvalidos as e:
        return jsonify({"error": f"El documento declara {mensaje_publico(e, 'roles invalidos')}"}), 400
    except Exception as e:
        return fallo(500, "documento_no_procesado", "No se pudo procesar el documento.",
                     componente="corpus", e=e)

    return jsonify(resultado), 201


@app.post("/corpus/documentos/<id_documento>/aprobar")
def corpus_aprobar(id_documento):
    """
    Habilita un documento pendiente para que el asistente pueda recuperarlo.

    Es la segunda capa que le faltaba al corpus. La primera --y la que de
    verdad garantiza-- es que asistente.match_chunks filtra por
    estado='vigente' en SQL: un documento pendiente es invisible aunque esta
    ruta no existiera. Aca solo se abre la puerta, y queda registrado quien.

    Nace de una medicion concreta (agosto 2026): la unica guia de
    diagnostico del corpus, G-GO-04, tiene 7 de sus 8 fragmentos escritos
    para un tecnico en campo -- abrir conectores de fibra, medir potencia
    optica, reemplazar el cable de acometida. Asignada por error a un rol de
    cara al cliente, eso son instrucciones peligrosas entregadas sin que
    salte ningun error.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400

    try:
        with persistencia.sesion(tenant) as (cur, org):
            ok = ingesta.aprobar(cur, org, id_documento,
                                 cuerpo.get("aprobado_por"))
    except Exception as e:
        registrar("corpus", "fallo al aprobar", id_documento=id_documento, error=e)
        return jsonify({"error": "No se pudo aprobar el documento."}), 500

    if not ok:
        # Distinto de 404 a proposito: el caso normal no es que el documento
        # no exista sino que ya este aprobado (dos personas mirando la misma
        # pantalla), y eso no es un error que haya que investigar.
        return jsonify({"error": "El documento no existe o no estaba "
                                 "pendiente de aprobacion."}), 409
    return jsonify({"aprobado": True})


@app.post("/corpus/documentos/<id_documento>/retirar")
def corpus_retirar(id_documento):
    """
    Saca un documento del corpus: pasa a 'obsoleto', que es lo que
    match_chunks() excluye. No se borra -- deshacer tiene que ser posible, y
    hay que poder reconstruir con que version se respondio algo.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400

    try:
        with persistencia.sesion(tenant) as (cur, org):
            ok = ingesta.retirar(cur, org, id_documento)
    except RuntimeError as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 404
    except Exception as e:
        registrar("corpus", "fallo el retiro", id_documento=id_documento, error=e)
        return jsonify({"error": "No se pudo retirar el documento."}), 500

    if not ok:
        return jsonify({"error": f"El documento '{id_documento}' no existe."}), 404
    return jsonify({"retirado": True})


@app.put("/corpus/documentos/<id_documento>/roles")
def corpus_actualizar_roles(id_documento):
    """
    Corrige a quien se le recupera un documento YA cargado, sin re-vectorizar.
    Antes de esto, la unica forma de arreglar un typo en los roles era editar
    el .docx o el YAML del tenant y volver a correr la ingesta completa.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400

    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    # roles_validos espera texto separado por comas -- reusa la MISMA
    # validacion que la carga (rol desconocido = 400, nunca en silencio).
    try:
        roles = ingesta.roles_validos(config, ",".join(cuerpo.get("roles") or []))
    except ValueError as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400

    try:
        with persistencia.sesion(tenant) as (cur, org):
            ok = ingesta.actualizar_roles(cur, org, id_documento, roles)
    except Exception as e:
        registrar("corpus", "fallo al actualizar roles", id_documento=id_documento, error=e)
        return jsonify({"error": "No se pudieron actualizar los roles."}), 500

    if not ok:
        return jsonify({"error": f"El documento '{id_documento}' no existe."}), 404
    return jsonify({"roles_permitidos": roles})


# =============================================================================
#  WEBHOOK DE WHATSAPP  -  la unica ruta de este servicio expuesta a internet
# =============================================================================
#  El resto del motor NO lleva dominio publico a proposito (ver DESPLIEGUE.md):
#  exponer /chat seria dejar el asistente abierto sin autenticacion. La regla
#  de Traefik tiene que restringirse al prefijo '/canales/whatsapp'.
#
#  Aca la autenticacion es la FIRMA del cuerpo, no un token de sesion: Meta
#  firma cada entrega con el App Secret y sin esa firma no se procesa nada.

def _rol_de_cliente(config) -> str | None:
    """El rol con el que se atiende a quien escribe por un canal publico.

    Lo dice la CONFIGURACION ('rol_de_entrada'), no el orden en que quedaron
    las claves de un diccionario.

    Antes se devolvia el primer rol con orientado_a='cliente_final'. Se
    buscaba por 'orientado_a' y no por nombre por una razon correcta -- el
    nucleo no puede saber como llamo cada empresa a su rol de autoservicio
    (PRD 3 / ARQUITECTURA.md)-- pero eso resuelve QUE roles son candidatos,
    no CUAL de ellos atiende. Rapilink tiene cuatro.

    El 07/09/2026 el primero era 'ventas', que existe para PROSPECTOS
    ("todavia no es cliente de Rapilink", dice su descripcion) y que no tiene
    'derivar_a_area': un suscriptor sin internet escribia y le contestaba el
    agente comercial, sin ninguna forma de pasarlo a soporte. Y el orden
    cambia solo, porque editar la configuracion desde la interfaz reserializa
    el JSON entero.

    Sin 'rol_de_entrada' se conserva el comportamiento viejo para no dejar
    mudo a un tenant ya cargado, pero se AVISA: que la eleccion la haga un
    orden que nadie decidio es exactamente lo que hay que poder ver.
    """
    if config.rol_de_entrada:
        return config.rol_de_entrada

    candidatos = [n for n, r in config.roles.items()
                  if r.orientado_a == "cliente_final"]
    if not candidatos:
        return None
    if len(candidatos) > 1:
        registrar("canal", "sin 'rol_de_entrada' definido y hay varios roles de cliente: "
                           "se atiende con el primero del diccionario, que no es una "
                           "decision de nadie. Definir 'rol_de_entrada'.",
                  candidatos=candidatos, elegido=candidatos[0])
    return candidatos[0]


# Lo que se le dice al MODELO cuando el cliente manda un archivo sin escribir
# nada. Es una descripcion del hecho, no del contenido: nadie miro la foto. Sin
# esto el turno arrancaria con un mensaje vacio y el modelo saludaria como si
# fuera el primer contacto.
_AVISO_ADJUNTO = {
    "image": "[El cliente envio una foto]",
    "audio": "[El cliente envio un audio]",
    "voice": "[El cliente envio una nota de voz]",
    "video": "[El cliente envio un video]",
    "document": "[El cliente envio un documento]",
    "sticker": "[El cliente envio un sticker]",
    "location": "[El cliente compartio su ubicacion]",
}


# Cuanto del mensaje reaccionado se cita: alcanza para saber que pregunta
# contesta el 👍 sin repetirle al modelo un parrafo que ya tiene en el hilo.
CITA_DE_REACCION_MAXIMA = 160


def _reaccion_cae_en_una_abierta(config, tenant: str, de: str) -> bool:
    """
    UN 👍 A LA DESPEDIDA NO ABRE UNA CONVERSACION  --  11/11/2026 (auditoria H6)

    Una reaccion entra al turno como respuesta, y registrar_mensaje solo
    reutiliza una conversacion ABIERTA y vigente: si el chat ya se cerro (o la
    abierta vencio por inactividad, que el turno cierra antes de guardar), el
    👍 a «¡Gracias por escribirnos!» abria una conversacion nueva y la IA la
    contestaba. Decision de producto: una reaccion sin conversacion abierta no
    abre ninguna y no se contesta. Es la MISMA consulta y el MISMO plazo que
    decide donde cae el mensaje (estado_de_conversacion_abierta,
    horas_inactividad_cierra): si aca hay una, el turno escribe en esa.

    Al log va solo el evento: ni el numero, ni el emoji, ni a que reacciono.
    Si la consulta falla se sigue como hasta hoy, al turno: perder una
    respuesta del cliente es peor que contestar un 👍 de mas.
    """
    try:
        abierta = persistencia.estado_de_conversacion_abierta(
            tenant, canales.WHATSAPP, de, config.limites.horas_inactividad_cierra or None)
    except Exception as e:
        registrar("whatsapp", "no se pudo saber si la reaccion cae en una conversacion abierta",
                  tenant=tenant, error=e)
        return True
    if abierta is None:
        registrar("whatsapp", "reaccion sin conversacion abierta: no abre ninguna ni se contesta",
                  tenant=tenant)
        return False
    return True


def _texto_de_reaccion(tenant: str, reaccion: dict, de: str) -> str:
    """
    «[El cliente reacciono con 👍 a: «...»]». Si el mensaje no se encuentra
    (es de antes de guardar wamids, o la base no contesta) se dice sin la cita:
    la reaccion sola sigue siendo algo que el cliente hizo, y no se inventa a
    que.
    """
    emoji = reaccion.get("emoji")
    try:
        # Solo del chat de quien reacciona: ver contenido_de_wamid.
        citado = persistencia.contenido_de_wamid(tenant, reaccion.get("a"), "whatsapp", de)
    except Exception as e:
        registrar("whatsapp", "no se pudo leer el mensaje reaccionado", tenant=tenant, error=e)
        citado = None
    citado = " ".join((citado or "").split())
    if len(citado) > CITA_DE_REACCION_MAXIMA:
        citado = citado[:CITA_DE_REACCION_MAXIMA].rstrip() + "…"
    if citado:
        return f"{avisos.REACCION} {emoji} a: «{citado}»]"
    return f"{avisos.REACCION} {emoji} a un mensaje]"


def _atendio_baja_o_alta(config, tenant: str, de: str, texto: str) -> bool:
    """
    Si el mensaje es una solicitud de baja o alta de avisos, la resuelve y
    devuelve True (el turno termina ahi).

    Se compara el mensaje COMPLETO, no si lo contiene: "no me llega nada, doy
    de baja el servicio?" no es una solicitud de baja del canal, y tratarla
    como tal seria dejar de avisarle justo a quien tiene un problema.
    """
    cfg = getattr(config.canales, "whatsapp", None)
    if not cfg:
        return False

    limpio = (texto or "").strip().lower().rstrip(".!")
    if not limpio:
        return False

    try:
        if limpio in [p.lower() for p in cfg.palabras_baja]:
            persistencia.dar_de_baja(tenant, de, "whatsapp", limpio)
            whatsapp.enviar_texto(config, tenant, de, cfg.respuesta_baja)
            registrar("whatsapp", "baja de avisos", tenant=tenant, remitente=ref_sesion(de))
            return True
        if limpio in [p.lower() for p in cfg.palabras_alta]:
            persistencia.dar_de_alta(tenant, de, "whatsapp")
            whatsapp.enviar_texto(config, tenant, de, cfg.respuesta_alta)
            registrar("whatsapp", "alta de avisos", tenant=tenant, remitente=ref_sesion(de))
            return True
    except Exception as e:
        # Si falla, se deja seguir al modelo: peor que no registrar la baja
        # seria dejar el mensaje sin ninguna respuesta.
        registrar("whatsapp", "fallo al procesar baja/alta de avisos",
                  tenant=tenant, remitente=ref_sesion(de), error=e)
    return False


def _transcribir_si_es_voz(config, tenant: str, entrante: dict) -> dict:
    """
    Baja el audio y lo transcribe, ANTES del turno.

    Devuelve siempre un dict con la misma forma, para que quien llame no tenga
    que distinguir "no era audio" de "no se pudo": los dos dan texto vacio y
    se comportan igual rio abajo.

    Los BYTES vuelven en el dict a proposito. El adjunto se guarda despues del
    turno --ahi recien existe el conversation_id-- y sin esto habria que bajar
    el mismo archivo dos veces: dos peticiones a Meta y el doble de espera
    para el cliente.

    Nunca levanta, por la misma razon que _guardar_adjunto: un audio que no se
    pudo transcribir no puede dejar a alguien sin respuesta.
    """
    vacio = {"texto": "", "estado": "", "error": "", "crudo": None, "mime": ""}
    tipo = entrante.get("tipo", "")
    media_id = entrante.get("media_id")
    if tipo not in transcripcion.TIPOS_DE_VOZ or not media_id:
        return vacio
    try:
        crudo, mime = whatsapp.descargar_media(config, tenant, media_id)
    except Exception as e:
        registrar("transcripcion", "no se pudo bajar el audio",
                  tenant=tenant, media=ref_proveedor(media_id), error=e)
        return dict(vacio, estado=transcripcion.ERROR,
                    error="no se pudo bajar el audio")

    r = transcripcion.transcribir(crudo, mime)
    # EL EVENTO ES FIJO Y LA VARIABLE ES UN CAMPO. Decia
    # "audio transcrito" if r.ok else "audio sin transcribir", y eso le da a
    # registrar() un evento distinto por cada resultado: no se puede agrupar
    # en el log, y --lo que la guarda protege de verdad-- cualquier variable
    # que alguien interpole ahi manana sale entera, sin pasar por la redaccion
    # de campos. Lo caza tests/test_registro_sin_pii.py, que es como aparecio.
    #
    # El TEXTO del cliente tampoco va: se dice que se transcribio, en que
    # estado quedo y cuanto tardo -- nunca que dijo.
    registrar("transcripcion", "audio procesado",
              tenant=tenant, media=ref_proveedor(media_id), estado=r.estado,
              segundos=round(r.segundos, 1), tokens=r.tokens,
              caracteres=len(r.texto), error=r.error or None)
    #  EL CONSUMO DE LA TRANSCRIPCION. El Resultado ya traia 'tokens' desde
    #  septiembre --lo que informa la API de OpenAI-- y se descartaba. Mismo
    #  motivo que en vision para escribir un evento suelto: esto corre antes
    #  del turno.
    #
    #  La referencia lleva el prefijo del proveedor para que la tarifa se
    #  busque igual que las demas. Hoy NO hay tarifa cargada para este modelo,
    #  asi que el evento queda con hay_tarifa=false y costo 0 -- que es
    #  exactamente lo que hay que poder ver: hubo gasto y no se sabe cuanto.
    if r.tokens:
        costo_t, tarifa_t = consumo.costo_de(
            config, f"openai:{transcripcion.MODELO}", r.tokens, 0)
        eventos_consumo.anotar_evento(
            tenant, eventos_consumo.TRANSCRIPCION, "openai", transcripcion.MODELO,
            entrada=r.tokens, costo_usd=costo_t, hay_tarifa=tarifa_t,
            metadatos={"segundos": round(r.segundos, 1), "estado": r.estado})

    return {"texto": r.texto, "estado": r.estado, "error": r.error,
            "crudo": crudo, "mime": mime}


def _analizar_si_es_imagen(config, tenant: str, entrante: dict) -> dict:
    """
    Mira la foto y la traduce al catalogo, ANTES del turno.

    Espejo de _transcribir_si_es_voz y con el mismo contrato: siempre un dict
    de la misma forma, para que quien llame no tenga que distinguir "no era
    una imagen" de "no se pudo" de "esta apagado". Los tres dan texto vacio y
    el turno sigue exactamente como seguia antes de que esto existiera.

    SE APAGA PRIMERO Y SE PREGUNTA DESPUES. La bandera se mira antes que nada
    --antes de consultar la base y antes de bajar el archivo-- porque con
    vision apagada no hay nada que valga la pena averiguar: la foto se va a
    guardar igual por el camino de siempre.

    LOS BYTES VUELVEN EN EL DICT, igual que en el audio: el adjunto se guarda
    despues del turno, cuando recien existe el conversation_id, y sin esto
    habria que bajar la misma foto dos veces. Vuelven los dos juegos --el
    original y el ya comprimido-- para que tampoco se comprima dos veces.

    Nunca levanta.
    """
    vacio = {"texto": "", "estado": "", "error": "", "analisis": "",
             "crudo": None, "mime": "", "listo": None, "mime_listo": ""}
    tipo = entrante.get("tipo", "")
    media_id = entrante.get("media_id")
    if tipo not in vision.TIPOS_DE_IMAGEN_ENTRANTE or not media_id:
        return vacio
    if not getattr(config, "vision_habilitada", False):
        return vacio

    #  EL PIE SE RESUELVE UNA SOLA VEZ, ACA, y de un solo campo.
    #
    #  Por el webhook de WhatsApp el pie de una foto llega SIEMPRE en
    #  'descripcion': 'texto' solo se llena cuando el mensaje es de tipo
    #  'text' (ver whatsapp.py::entrantes). Pero este mismo turno lo usa
    #  tambien el simulador, y ahi nada obliga a esa forma. Tomar el primero
    #  que tenga algo cubre los dos casos sin poder duplicarlo: es UN valor,
    #  no la suma de dos.
    pie = (entrante.get("descripcion") or "").strip() \
        or (entrante.get("texto") or "").strip()

    #  IDEMPOTENCIA POR media_id. Si esta foto ya se analizo y salio bien, se
    #  reusa: un reintento del webhook, o el mismo archivo reenviado, no se
    #  paga dos veces. Solo se reusa 'procesado' -- un 'error' guardado dice
    #  que AQUEL intento fallo, y el de ahora todavia puede salir bien.
    #
    #  La consulta va por (organization_id, media_id) dentro de sesion(tenant),
    #  asi que no hay forma de leer el analisis de otra empresa.
    try:
        previo = persistencia.analisis_visual_de(tenant, media_id)
    except Exception as e:
        #  Que no se pueda consultar lo anterior no impide analizar: el costo
        #  de mirarla de nuevo es chico y el de no contestar no lo es.
        previo = None
        registrar("vision", "no se pudo consultar el analisis previo",
                  tenant=tenant, media=ref_proveedor(media_id), error=e)

    if previo and previo.get("estado_analisis") == vision.PROCESADO:
        guardado = (previo.get("analisis_visual") or "").strip()
        if guardado:
            r = vision.Resultado(texto=guardado, estado=vision.PROCESADO)
            registrar("vision", "analisis reusado", tenant=tenant,
                      media=ref_proveedor(media_id),
                      caracteres=len(guardado))
            return dict(vacio, estado=r.estado, analisis=guardado,
                        texto=vision.texto_para_el_agente(r, pie))

    try:
        crudo, mime = whatsapp.descargar_media(config, tenant, media_id)
    except Exception as e:
        registrar("vision", "no se pudo bajar la imagen",
                  tenant=tenant, media=ref_proveedor(media_id), error=e)
        return dict(vacio, estado=vision.ERROR,
                    error="no se pudo bajar la imagen")

    #  Se analiza LO QUE SE GUARDA, no el original. Si el modelo mirara una
    #  imagen distinta de la que queda en la bandeja, nadie podria auditar
    #  despues por que dijo lo que dijo. Ademas pesa menos y cuesta menos.
    listo, mime_listo = media.preparar(crudo, tipo, mime)

    #  EL MODELO SALE DE LA CONFIG DEL TENANT, no de una constante: es un dato
    #  que varia por empresa (CLAUDE.md 3.3). Es el MISMO que conversa, asi
    #  que no hay un segundo proveedor ni una segunda clave.
    modelo = getattr(getattr(config, "llm", None), "modelo_por_defecto", "")

    r = vision.analizar(listo, modelo, pie)
    #  EL EVENTO ES FIJO Y LO QUE VARIA SON CAMPOS. Lo mismo que ya corrigio
    #  la transcripcion: un evento distinto por resultado no se puede agrupar
    #  en el log, y cualquier variable interpolada ahi se escapa de la
    #  redaccion de campos. Del contenido no va NADA -- ni que se vio ni lo
    #  que decia la foto: solo cuanto texto salio y como termino.
    registrar("vision", "imagen procesada", tenant=tenant,
              media=ref_proveedor(media_id), estado=r.estado,
              segundos=round(r.segundos, 1), tokens=r.tokens,
              caracteres=len(r.texto), error=r.error or None)

    #  EL CONSUMO DE VISION, que hasta el 05/10/2026 no se contaba en ningun
    #  lado. Eran dos fallos a la vez: no se llamaba al contador, y esto corre
    #  ANTES de atender_turno, asi que el acumulador del turno todavia no
    #  existe. Por eso se escribe un evento suelto --que no necesita turno-- en
    #  vez de mover el orden del flujo.
    #
    #  Los tokens llegan como total, sin desglose de cache: se cobran como
    #  entrada nueva, que es lo conservador. El costo sale de la MISMA funcion
    #  que usa la conversacion.
    if r.tokens:
        proveedor_v, modelo_v = consumo.partir_referencia(modelo)
        costo_v, tarifa_v = consumo.costo_de(config, modelo, r.tokens, 0)
        eventos_consumo.anotar_evento(
            tenant, eventos_consumo.VISION, proveedor_v, modelo_v,
            entrada=r.tokens, costo_usd=costo_v, hay_tarifa=tarifa_v,
            metadatos={"segundos": round(r.segundos, 1), "estado": r.estado})

    return {"texto": vision.texto_para_el_agente(r, pie),
            "estado": r.estado, "error": r.error,
            #  Lo que se guarda es la DESCRIPCION, no el texto rotulado: el
            #  rotulo y el pie se vuelven a armar al reusarla, y guardarlos
            #  dejaria el pie escrito dos veces el dia que el cliente mande
            #  la misma foto con otro comentario.
            "analisis": r.texto if r.ok else "",
            "crudo": crudo, "mime": mime,
            "listo": listo, "mime_listo": mime_listo}


def _guardar_adjunto(config, tenant: str, entrante: dict,
                     conversacion_id: str | None,
                     mensaje_id: str | None = None,
                     audio: dict | None = None,
                     imagen: dict | None = None) -> None:
    """
    Baja el archivo, lo comprime y lo guarda colgado de la conversacion.

    Nunca levanta: es informacion de apoyo. Si falla, el cliente igual recibe
    su respuesta y el agente ve el mensaje sin la foto -- que es peor que
    tenerla, pero muchisimo mejor que un turno caido.

    'audio' trae lo que ya se bajo para transcribir, si era una nota de voz.
    'imagen' lo mismo para una foto que ya se miro, y ademas trae la copia ya
    comprimida. Con los dos, el archivo se descarga UNA sola vez por mensaje
    y la imagen se comprime una sola vez.
    """
    media_id = entrante.get("media_id")
    if not media_id or not conversacion_id:
        return
    try:
        audio = audio or {}
        imagen = imagen or {}
        if audio.get("crudo") is not None:
            crudo, mime = audio["crudo"], audio.get("mime") or ""
        elif imagen.get("crudo") is not None:
            crudo, mime = imagen["crudo"], imagen.get("mime") or ""
        else:
            crudo, mime = whatsapp.descargar_media(config, tenant, media_id)

        if imagen.get("listo") is not None:
            #  Ya se comprimio para mirarla: se guarda EXACTAMENTE eso, que
            #  es lo que el modelo vio. Comprimir de nuevo daria una tercera
            #  version distinta de las dos que ya existen.
            contenido, mime = imagen["listo"], imagen.get("mime_listo") or mime
        else:
            contenido, mime = media.preparar(
                crudo, entrante.get("tipo", ""), mime)

        persistencia.guardar_media(
            tenant, conversacion_id, media_id, entrante.get("tipo", ""),
            contenido, mime, entrante.get("descripcion") or None, mensaje_id,
            transcripcion=audio.get("texto") or None,
            estado_transcripcion=audio.get("estado") or None,
            error_transcripcion=audio.get("error") or None,
            analisis_visual=imagen.get("analisis") or None,
            estado_analisis=imagen.get("estado") or None,
            error_analisis=imagen.get("error") or None)
        registrar("whatsapp", "adjunto guardado", conversation_id=id_interno(conversacion_id),
                  media=ref_proveedor(media_id), kb_recibidos=len(crudo) // 1024,
                  kb_guardados=len(contenido) // 1024)
    except Exception as e:
        registrar("whatsapp", "no se pudo guardar el adjunto",
                  conversation_id=id_interno(conversacion_id),
                  media=ref_proveedor(media_id), error=e)


def _procesar_mensaje_whatsapp(config, tenant: str, rol: str, entrante: dict) -> None:
    """
    Un mensaje entrante, de punta a punta. Corre FUERA del ciclo de respuesta
    del webhook (ver la nota de ACK abajo), asi que no puede devolver error a
    nadie: todo lo que falle se registra y se corta ahi.
    """
    # TODO LO QUE SE GASTE DE ACA EN ADELANTE ES DE PRODUCCION, y se declara en
    # la puerta y no dentro del turno: vision y la transcripcion corren ANTES
    # de atender_turno, asi que si el origen se fijara alla esas dos quedarian
    # como 'test' --el default conservador-- y no entrarian en el tope de la
    # empresa, que es justo lo que esto viene a arreglar.
    eventos_consumo.fijar_origen(eventos_consumo.PRODUCCION)

    de = entrante.get("de")
    wamid = entrante.get("wamid")

    # Que llegue un BSUID en vez de un telefono NO impide contestar: el envio
    # lo nombra por el campo 'recipient' en vez de 'to' (ver _destinatario() en
    # nucleo/canales/whatsapp.py). Lo que si queda sin poder hacerse es cruzarlo
    # con la base del ISP, porque un BSUID no es un numero: esa persona va a
    # tener que identificarse con su cedula como cualquier numero desconocido.
    if not entrante.get("telefono"):
        registrar("whatsapp", "remitente sin telefono (BSUID): se contesta igual, pero no se "
                              "puede reconocer al cliente sin que se identifique",
                  tenant=tenant, remitente=ref_sesion(de), wamid=ref_proveedor(wamid))

    try:
        if wamid:
            whatsapp.marcar_leido(config, tenant, wamid)

        # Baja/alta de avisos ANTES del modelo. No es una consulta que haya que
        # interpretar: es un derecho del titular (Ley 1581) y tiene que
        # funcionar aunque el modelo este caido. Ademas, un numero que quiere
        # dejar de recibir y no puede, bloquea -- y los bloqueos le bajan la
        # reputacion al numero de la empresa.
        if _atendio_baja_o_alta(config, tenant, de, entrante.get("texto", "")):
            return

        # LA RESPUESTA A UNA ENCUESTA, ANTES DEL MODELO (28/10/2026). El boton
        # que toco ("Excelente") no es una pregunta: se guarda la nota y se le
        # agradece. Si el boton no responde a una encuesta, sigue al turno
        # como texto. Si la base no contesta, tambien: un cliente sin
        # respuesta es peor que una nota perdida. Ver seguimiento/encuesta.py.
        try:
            respuesta_encuesta = encuesta.responder_boton(config, tenant, entrante)
        except Exception as e:
            registrar("encuesta", "no se pudo registrar la respuesta de una encuesta",
                      tenant=tenant, remitente=ref_sesion(de), error=e)
            respuesta_encuesta = None
        if respuesta_encuesta is not None:
            whatsapp.enviar_texto(config, tenant, de, config.encuesta_whatsapp.agradecimiento)
            return

        texto = entrante.get("texto", "")
        descripcion = entrante.get("descripcion", "")
        tipo = entrante.get("tipo", "")

        # UNA REACCION ES UNA RESPUESTA (11/11/2026). Hasta hoy un 👍 caia al
        # «no puedo leer ese tipo de archivo». Ahora llega al turno con el
        # mensaje al que reacciono, que es lo que le da sentido. Quitar una
        # reaccion (emoji vacio) no pide nada: no se contesta.
        if tipo == "reaction":
            reaccion = entrante.get("reaccion") or {}
            if not reaccion.get("emoji"):
                return
            if not _reaccion_cae_en_una_abierta(config, tenant, de):
                return
            texto = _texto_de_reaccion(tenant, reaccion, de)

        # LA VOZ SE TRANSCRIBE ANTES DEL TURNO, y por eso se baja aca y no en
        # _guardar_adjunto: el agente tiene que poder leer lo que el cliente
        # dijo cuando piensa, no despues. Los bytes se reutilizan mas abajo
        # para guardar el adjunto, asi que el archivo se descarga UNA vez.
        #
        # LA FOTO SE MIRA ANTES DEL TURNO, por el mismo motivo que la voz se
        # transcribe antes: el agente tiene que poder leer lo que el cliente
        # mostro cuando piensa, no despues. Lo que vuelve NO es una
        # descripcion libre de la imagen sino palabras de un catalogo cerrado
        # (ver nucleo/canales/vision.py), y eso es lo que hace que esto no
        # viole el PRD RF-07: el modelo no puede afirmar lo que no existe en
        # el catalogo.
        #
        # Apagado por tenant (vision_habilitada), que nace en false. Con la
        # bandera apagada esta llamada no baja nada ni llama a ningun
        # proveedor, y el turno se comporta igual que siempre.
        #
        # Lo demas --video, documento-- sigue igual: el modelo lee lo que el
        # cliente ESCRIBIO al mandarlo, mas el hecho de que mando algo.
        # EL TOPE, ANTES DE GASTAR EN MIRAR Y ESCUCHAR.
        #
        # atender_turno tiene su propio gate, pero corre DESPUES de estas dos
        # lineas: con el tope alcanzado se pagaba igual una llamada de vision
        # y una de transcripcion por cada mensaje, justo cuando lo que se
        # queria era dejar de gastar.
        #
        # Frenar aca NO deja a nadie sin respuesta: la foto y el audio se
        # siguen bajando, guardando y mostrando, el turno sigue su camino y es
        # atender_turno quien decide pasar la conversacion a una persona. Lo
        # unico que no pasa es que se le pague al proveedor por analizarlos.
        try:
            frenar = consumo.estado_del_gasto(config, tenant)["accion"] == "frenar"
        except Exception:
            # Si no se puede saber, se sigue. Mismo criterio que gasto_del_mes:
            # no dejar a nadie sin servicio por una consulta de estadisticas.
            frenar = False

        if frenar:
            registrar("consumo", "tope alcanzado: no se analiza multimedia en este turno",
                      tenant=tenant, remitente=ref_sesion(de))
            audio, imagen = {}, {}
        else:
            audio = _transcribir_si_es_voz(config, tenant, entrante)
            imagen = _analizar_si_es_imagen(config, tenant, entrante)

        if imagen.get("texto"):
            #  LA FOTO GANA SOBRE EL AVISO, Y NO PIERDE EL PIE. El texto que
            #  vuelve ya trae adentro lo que el cliente escribio al mandarla
            #  --rotulado aparte y antes del analisis-- porque el pie se
            #  resolvio una sola vez en _analizar_si_es_imagen. Por eso se
            #  asigna entero y no se concatena con nada: concatenar seria la
            #  unica forma de que el pie saliera dos veces.
            #
            #  Esta rama va PRIMERO y no dentro del 'if not texto.strip()':
            #  por el webhook de WhatsApp una imagen nunca trae 'texto'
            #  (whatsapp.py lo llena solo para tipo 'text'), pero el
            #  simulador no esta obligado a esa forma, y ahi el analisis se
            #  perdia entero -- se guardaba en la base y no llegaba al turno.
            texto = imagen["texto"]
        elif not texto.strip():
            if audio.get("texto"):
                texto = transcripcion.texto_para_el_agente(
                    audio["texto"], descripcion)
            else:
                # Una transcripcion o un analisis que fallaron NO inventan
                # nada: se cae al mismo aviso de siempre y el cliente recibe
                # la respuesta que ya recibia antes de que esto existiera.
                texto = descripcion.strip() or _AVISO_ADJUNTO.get(tipo, "")

        if not texto:
            whatsapp.enviar_texto(
                config, tenant, de,
                "Recibí tu mensaje, pero no puedo leer ese tipo de archivo. "
                "Cuéntame en palabras qué necesitas y te ayudo.")
            return

        salida = atender_turno(config, tenant, rol, de, texto, "whatsapp",
                               evento_id=wamid)

        # El adjunto se guarda DESPUES del turno, con la conversacion ya
        # creada: es lo que le da el conversation_id al que colgarlo. Va
        # aparte del turno y en su propio try porque una foto que no se pudo
        # bajar no puede dejar al cliente sin respuesta.
        _guardar_adjunto(config, tenant, entrante, salida.get("conversacion_id"),
                         salida.get("mensaje_usuario_id"), audio=audio,
                         imagen=imagen)

        # Una respuesta VACIA significa "no hay nada que decir", y hay que
        # respetarlo: pasa cuando una persona del equipo esta atendiendo la
        # conversacion y el bot se calla para no contradecirla. Mandarla igual
        # seria un mensaje en blanco al cliente (y un 400 de Meta).
        if (salida.get("respuesta") or "").strip():
            # D24, punto 2: lo ultimo antes del POST. Entre el punto 1 y aca
            # corren el evaluador de escalamiento, el CRM y el adjunto, y
            # tardan. Si una persona intervino en ese intervalo, no se envia.
            if (salida.get("_autorizacion") is not None
                    and not _respuesta_sigue_autorizada(tenant, "whatsapp", de, salida)):
                _descartar_respuesta_guardada(tenant, "whatsapp", de, salida)
                return
            whatsapp.enviar_texto(config, tenant, de, salida["respuesta"])
    except Exception as e:
        registrar("whatsapp", "fallo al atender un mensaje entrante",
                  tenant=tenant, remitente=ref_sesion(de), wamid=ref_proveedor(wamid), error=e)


def _respuesta_sigue_autorizada(tenant: str, canal: str, id_sesion: str, salida: dict) -> bool:
    """
    D24, punto 2. Si el turno escalo, su respuesta es el aviso de ESA escalada
    y sigue la regla SYNC_ESCALADA: que un operador la haya tomado no le quita
    al cliente el aviso de que lo atiende una persona; una devolucion o un
    cierre, si. Si no escalo, la version no puede haber cambiado.
    """
    autorizacion = salida["_autorizacion"]
    if autorizacion.get("escalada_version") is not None:
        return _escalada_sigue_vigente(tenant, {"conversation_id": autorizacion.get("conversation_id"),
                                                "version": autorizacion["escalada_version"]})
    return _turno_sigue_autorizado(tenant, canal, id_sesion, autorizacion, exigir_ia=False)


def _descartar_respuesta_guardada(tenant: str, canal: str, id_sesion: str, salida: dict) -> None:
    """La respuesta ya estaba guardada y no se va a enviar (D24, punto 2): la
    fila queda 'descartado' y sale de la memoria viva."""
    autorizacion = salida.get("_autorizacion") or {}
    _contar_relevo("respuesta_ia_descartada_por_cambio_de_control",
                   conversation_id=id_interno(autorizacion.get("conversation_id")),
                   version=autorizacion.get("relevo_version"), punto="antes_del_envio")
    if salida.get("mensaje_id"):
        try:
            persistencia.descartar_respuesta_ia(tenant, salida["mensaje_id"])
        except Exception as e:
            registrar("relevo", "no se pudo marcar la respuesta descartada", error=e)
    estado = _sesiones.get(canales.clave_sesion(tenant, canal, id_sesion))
    if estado is not None:
        _quitar_respuesta_de_memoria(estado["historial"])


@app.get("/canales/whatsapp/<tenant>")
def whatsapp_handshake(tenant):
    """
    Alta del webhook. Meta llama una sola vez con GET y espera que le devuelvan
    'hub.challenge' TAL CUAL, en texto plano, solo si el verify_token coincide.
    """
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    recibido = request.args.get("hub.verify_token")
    if not whatsapp.token_de_verificacion_valido(config, tenant, recibido):
        registrar("whatsapp", "handshake rechazado: token invalido", tenant=tenant)
        return jsonify({"error": "verify_token invalido"}), 403

    return request.args.get("hub.challenge", ""), 200, {"Content-Type": "text/plain"}


@app.post("/canales/whatsapp/<tenant>")
def whatsapp_webhook(tenant):
    """
    Mensajes entrantes.

    ACK INMEDIATO, TRABAJO APARTE
    -----------------------------
    Meta espera un 200 en pocos segundos y reintenta si no lo recibe. Un turno
    con DeepSeek tarda 4.7-12 s (PRD 7.1) y el modelo local hasta 42 s: si se
    contesta despues de atender, Meta reintenta y el cliente recibe la misma
    respuesta dos veces. Por eso se responde 200 antes de pensar, y el turno
    corre en un hilo.

    El hilo es suficiente y una cola seria de mas: el trabajo es una llamada
    HTTP con espera, no calculo, y si el proceso se cae en el medio el mensaje
    se pierde -- que es lo mismo que pasaria con una cola sin persistencia. El
    dia que el volumen lo pida, esto es lo que se reemplaza.
    """
    crudo = request.get_data()          # CRUDO: la firma es sobre estos bytes

    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    # --- la firma es la autenticacion de esta ruta, y falla cerrado ----------
    if not whatsapp.firma_valida(config, tenant, crudo,
                                 request.headers.get("X-Hub-Signature-256")):
        registrar("whatsapp", "firma invalida en el webhook", tenant=tenant)
        return jsonify({"error": "firma invalida"}), 401

    cuerpo = request.get_json(force=True, silent=True) or {}

    entrantes = whatsapp.mensajes_entrantes(cuerpo)
    estados = whatsapp.estados_entrantes(cuerpo)
    rol = _rol_de_cliente(config)
    if not rol and entrantes:
        registrar("whatsapp", "no hay ningun rol orientado a cliente_final: no hay con que "
                              "atender mensajes; los statuses se procesan igual", tenant=tenant)
        # La ausencia de rol solo cierra la puerta conversacional. Los acuses
        # ya autenticados son hechos del canal y se conservan abajo.
        entrantes = []

    # Que trajo esta entrega. Sin esto, un webhook que llega y no produce nada
    # es indistinguible de uno que no llego: los dos se ven como un 200 en el
    # registro de acceso. Costo una tarde de depuracion averiguar cual de los
    # dos estaba pasando.
    if not entrantes and not estados:
        campos = []
        for entrada in (cuerpo or {}).get("entry", []) or []:
            for cambio in entrada.get("changes", []) or []:
                campos.append(cambio.get("field"))
                valor = cambio.get("value") or {}
                campos.extend(f"value.{clave}" for clave in sorted(valor))
        # Solo NOMBRES de campos de la estructura de Meta; aun asi pasan por el
        # registro, que redacta cualquier cosa que no tenga forma de nombre.
        registrar("whatsapp", "entrega SIN mensajes ni estados", tenant=tenant,
                  claves=campos or list((cuerpo or {}).keys()))
    else:
        # Se dice de que forma llego el remitente, no solo cuantos mensajes.
        # Un identificador opaco ('CO.1360...') en vez de un telefono rompe la
        # verificacion por posesion del canal SIN dar ningun error: el cliente
        # queda como desconocido y se le pide la cedula aunque escriba desde su
        # propio numero. Es la clase de fallo que hay que poder ver de un
        # vistazo en vez de deducir.
        formas = [("telefono" if (e.get("de") or "").isdigit() else "OPACO")
                  for e in entrantes]
        registrar("whatsapp", "entrega recibida", tenant=tenant, mensajes=len(entrantes),
                  estados=len(estados), remitentes=formas)

        # Si el remitente vino opaco, hace falta saber que SI trajo la entrega
        # para encontrar donde esta el telefono. Se registran las CLAVES de
        # cada nivel, nunca los valores: el contenido es de un cliente.
        if "OPACO" in formas:
            for entrada in (cuerpo or {}).get("entry", []) or []:
                for cambio in entrada.get("changes", []) or []:
                    valor = cambio.get("value") or {}
                    contactos = valor.get("contacts") or []
                    registrar("whatsapp", "remitente opaco: claves de la entrega",
                              tenant=tenant, field=cambio.get("field"),
                              claves_value=sorted(valor), contactos=len(contactos),
                              claves_contacto=sorted(contactos[0]) if contactos else None,
                              claves_metadata=sorted(valor.get("metadata") or {}))

    atendidos = 0
    for entrante in entrantes:
        wamid = entrante.get("wamid")
        de = entrante.get("de")
        if not wamid or not de:
            # Un mensaje sin id o sin remitente no se puede atender NI
            # deduplicar. Antes se descartaba con un 'continue' mudo, y eso
            # dejaba el peor rastro posible: el registro decia "entrega con 1
            # mensaje" y despues no pasaba nada, sin ninguna linea que
            # explicara por que. Se dice que se descarto y con que forma
            # llego -- las CLAVES, nunca el contenido, que es de un cliente.
            registrar("whatsapp", "mensaje descartado: incompleto", tenant=tenant,
                      falta="wamid" if not wamid else "remitente",
                      tipo=entrante.get("tipo"),
                      claves=sorted((entrante.get("crudo") or {}).keys()))
            continue

        # Antes de gastar un turno del modelo: si este wamid ya se atendio, es
        # un reintento de Meta y contestar de nuevo seria cobrar y responder
        # dos veces. Ver supabase/202608121841_webhook_eventos.sql.
        try:
            if persistencia.evento_ya_visto(tenant, wamid):
                continue
        except Exception as e:
            # Sin poder deduplicar se prefiere NO atender: un mensaje perdido
            # se recupera cuando el cliente insiste; uno duplicado ya le llego
            # dos veces y no hay vuelta atras.
            registrar("whatsapp", "no se pudo verificar si es duplicado: se descarta por precaucion",
                      tenant=tenant, wamid=ref_proveedor(wamid), error=e)
            continue

        # POR en_vuelo Y NO CON UN HILO SUELTO: Meta ya tiene su 200 y no va a
        # reintentar, asi que si un despliegue corta este hilo el mensaje se
        # pierde sin rastro. Medido el 31/10/2026 -- ver nucleo/canales/en_vuelo.py.
        # El nombre lleva la huella del wamid: si hay que cortarlo, el log
        # dice cual fue.
        en_vuelo.lanzar(_procesar_mensaje_whatsapp, config, tenant, rol, entrante,
                        nombre="turno-whatsapp", ref=ref_proveedor(wamid))
        atendidos += 1

    # Los acuses de entrega llegan por este mismo webhook y NO son
    # conversacion: sin separarlos, el bot contestaria a su propio "entregado".
    for estado in estados:
        crudo = estado.get("estado")
        # Metadata solamente. Ni el telefono del cliente (ni siquiera sus
        # ultimos digitos) ni el texto de error de Meta ni el wamid entero van al
        # log -- un log de produccion persiste, y antes se imprimian el telefono
        # completo y el texto de Meta en CADA acuse. El wamid entero vive en la
        # base, que es donde hace falta para casar el acuse; en el log va su
        # huella (ref_proveedor, 'prv-' + 12 hex), que alcanza para ubicar la fila:
        #   select id from asistente.messages
        #    where left(encode(sha256(convert_to(wamid, 'UTF8')), 'hex'), 12) = '<huella sin prv->';
        # (convert_to y no wamid::bytea: el cast interpreta las barras invertidas
        # como escapes, y un wamid con una no se encontraria.)
        huella = ref_proveedor(estado.get("wamid"))
        if crudo == "failed":
            registrar("whatsapp", "acuse", tenant=tenant, estado="failed",
                      codigo=estado.get("codigo"), wamid=huella)
        else:
            # Los acuses buenos tambien se registran. Antes solo se imprimian
            # los fallidos, y eso obligaba a deducir del SILENCIO que un
            # mensaje habia salido bien -- que es justo lo que no se puede
            # distinguir de que el acuse nunca llego. La categoria es lo que
            # factura Meta.
            registrar("whatsapp", "acuse", tenant=tenant, estado=estado.get("estado"),
                      wamid=huella, categoria=estado.get("categoria"))

        # Y ahora, ademas de imprimirlo, se GUARDA contra el mensaje que lo
        # produjo. Hasta hoy esto se leia, se registraba y se tiraba: no habia
        # donde ponerlo, porque 'messages' no guardaba el wamid. La
        # consecuencia era que un mensaje que nunca salio se veia, al recargar
        # la pagina, exactamente igual que uno entregado.
        nuestro = ESTADOS_DE_ENTREGA.get(crudo)
        if not nuestro or not estado.get("wamid"):
            continue
        try:
            persistencia.marcar_entrega(
                tenant, estado["wamid"], nuestro,
                _motivo_de_fallo(estado) if nuestro == "fallido" else None)
        except Exception as e:
            # Un acuse perdido no puede tumbar el webhook: Meta reintenta la
            # entrega entera y volveriamos a procesar los mensajes.
            registrar("whatsapp", "no se pudo anotar el acuse", tenant=tenant,
                      estado=estado.get("estado"), wamid=huella, error=e)

    return jsonify({"recibido": True, "atendidos": atendidos}), 200


@app.get("/corpus/documentos")
def corpus_documentos():
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400

    try:
        documentos = persistencia.documentos_de(tenant)
    except Exception as e:
        registrar("corpus", "fallo al listar documentos", error=e)
        return jsonify({"error": "No se pudieron leer los documentos."}), 500

    return jsonify({"documentos": documentos})


@app.get("/corpus/documentos/<id_documento>/fragmentos")
def corpus_fragmentos(id_documento):
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400

    try:
        fragmentos = persistencia.fragmentos_de(tenant, id_documento)
    except Exception as e:
        registrar("corpus", "fallo al leer fragmentos", error=e)
        return jsonify({"error": "No se pudieron leer los fragmentos."}), 500

    return jsonify({"fragmentos": fragmentos})


@app.post("/avisos/whatsapp/<tenant>")
def whatsapp_avisar(tenant):
    """
    Un aviso PROACTIVO por plantilla: cobro, corte, mantenimiento.

    Es la unica forma de escribirle primero a alguien -- fuera de las 24 h
    desde su ultimo mensaje, WhatsApp solo acepta plantillas aprobadas.

    NO va detras del webhook publico: esto lo llama un proceso interno (una
    tarea programada del CRM cruzando facturas vencidas), por la red interna.
    Si algun dia se expone, necesita autenticacion propia -- la firma de Meta
    no aplica aca porque el que llama no es Meta.

    Cuerpo: {para, plantilla, variables?, idioma?}
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    para = cuerpo.get("para")
    plantilla = cuerpo.get("plantilla")
    if not para or not plantilla:
        return jsonify({"error": "Faltan campos: para, plantilla"}), 400

    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    # La baja se consulta ANTES de armar nada. Escribirle a quien pidio que no
    # le escribamos no es solo un problema legal: los bloqueos que genera le
    # bajan la reputacion al numero y con ella el limite de envio de TODA la
    # empresa. Falla cerrado: si no se puede comprobar, no se manda.
    try:
        if persistencia.esta_de_baja(tenant, para, "whatsapp"):
            return jsonify({"enviado": False, "motivo": "el numero pidio no recibir avisos"}), 200
    except Exception as e:
        registrar("whatsapp", "no se pudo comprobar la baja antes de un aviso",
                  tenant=tenant, destinatario=ref_sesion(para), error=e)
        return jsonify({"error": "No se pudo comprobar si el numero acepta avisos."}), 503

    try:
        wamid = whatsapp.enviar_plantilla(
            config, tenant, para, plantilla,
            cuerpo.get("variables"), cuerpo.get("idioma", "es"))
    except whatsapp.ErrorWhatsApp as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        registrar("whatsapp", "fallo el aviso", tenant=tenant, destinatario=ref_sesion(para),
                  plantilla=plantilla, error=e)
        return jsonify({"error": "No se pudo enviar el aviso."}), 502

    return jsonify({"enviado": True, "wamid": wamid}), 200


@app.get("/plantillas/whatsapp/<tenant>")
def whatsapp_plantillas(tenant):
    """
    Que plantillas tiene aprobadas la empresa en Meta, cruzadas con las que
    declara su configuracion.

    Existe porque hoy esas dos listas se mantienen a ciegas: una plantilla
    declarada en el YAML que Meta nunca aprobo falla recien al mandar el primer
    aviso, y a esa altura ya hay un cliente sin enterarse de su corte.
    """
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    try:
        en_meta = whatsapp.plantillas_aprobadas(config, tenant)
    except whatsapp.ErrorWhatsApp as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400
    except Exception as e:
        registrar("whatsapp", "fallo al leer plantillas", error=e)
        return jsonify({"error": "No se pudieron leer las plantillas."}), 502

    declaradas = config.canales.whatsapp.plantillas
    aprobadas = {p["nombre"] for p in en_meta if p["estado"] == "APPROVED"}
    return jsonify({
        "en_meta": en_meta,
        "declaradas": declaradas,
        # Lo unico que hay que mirar: lo que el codigo puede pedir y Meta no
        # va a aceptar.
        "declaradas_sin_aprobar": sorted(
            clave for clave, nombre in declaradas.items() if nombre not in aprobadas),
    })


@app.post("/conversaciones/<id_conversacion>/conservar")
def conversaciones_conservar(id_conversacion):
    """
    Marca o desmarca una conversacion para que la purga por retencion no la
    borre.

    NO es lo mismo que marcar un ejemplo (ver /mensajes/<id>/marcar): un
    ejemplo dice "esta respuesta del asistente fue buena" y alimenta el manual
    de procedimientos; esto dice "no la borres todavia" -- un reclamo, un
    incidente, algo que puede terminar en disputa, que es justo lo que NO hay
    que copiar como ejemplo.

    Cuerpo: {tenant, conservar: bool, motivo?, por?}
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400

    conservar = bool(cuerpo.get("conservar", True))
    motivo = (cuerpo.get("motivo") or "").strip() or None

    # Al conservar se exige un motivo: dentro de seis meses nadie va a saber
    # si la marca sigue teniendo sentido, y sin eso no hay forma de decidir si
    # se puede soltar. Al desmarcar no hace falta.
    if conservar and not motivo:
        return jsonify({"error": "Hay que decir por que se conserva."}), 400

    try:
        existe = persistencia.marcar_conservar(
            tenant, id_conversacion, conservar, motivo, cuerpo.get("por"))
    except Exception as e:
        registrar("conversaciones", "fallo al marcar conservar", error=e)
        return jsonify({"error": "No se pudo guardar."}), 500

    if not existe:
        return jsonify({"error": f"La conversacion '{id_conversacion}' no existe."}), 404
    return jsonify({"conservar": conservar, "motivo": motivo})


@app.post("/conversaciones/<id_conversacion>/intervenir")
def conversaciones_intervenir(id_conversacion):
    """
    Una persona toma el control de una conversacion que atendia la IA. B3.3b.

    Solo adquiere el control: NO le envia nada al cliente. Responder es otra
    llamada, despues, y pasa por la guarda de control como cualquier respuesta.
    Mezclar las dos cosas meteria el envio a Meta y su incertidumbre (D17)
    dentro de la toma de control.

    No es una escalada: no toca escalada_a_humano ni necesita_atencion_humana,
    asi que no cuenta en la tasa de escalamiento ni dispara nada de ella.

    Cuerpo: {tenant, autor, autor_usuario_id, motivo?, clave_operacion?}
      200  intervenida (o reintento de la misma operacion)
      409  ya no la controla la IA: otra persona intervino o esta escalada
      404  no existe
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    try:
        autor, autor_id, _ = _autor_y_clave(cuerpo)
    except persistencia.AutorInvalido as e:
        return jsonify({"error": f"Autor invalido: {mensaje_publico(e, 'datos de autor incompletos')}"}), 400
    try:
        r = transiciones.intervenir(
            tenant, id_conversacion, operador_id=autor_id, operador_nombre=autor,
            motivo_texto=(cuerpo.get("motivo") or "").strip(),
            clave=(cuerpo.get("clave_operacion") or "").strip() or None)
    except Exception as e:
        registrar("relevo", "fallo al intervenir", conversation_id=id_interno(id_conversacion),
                  error=e)
        return jsonify({"error": "No se pudo tomar el control."}), 500
    if r.motivo == "no_existe":
        return jsonify({"error": f"La conversacion '{id_conversacion}' no existe."}), 404
    if r.motivo == "clave_ajena":
        # La clave ya la uso otra operacion u otro operador: no se le responde
        # exito a quien no fue el que intervino.
        return jsonify({"error": "Esa clave de operacion ya pertenece a otra operacion.",
                        "codigo": "clave_de_otra_operacion"}), 409
    if r.aplicada or r.motivo == "reintento":
        return jsonify({"intervenida": True, "relevo_version": r.version,
                        "reintento": r.motivo == "reintento"}), 200
    return jsonify({"error": "Esta conversacion ya no la atiende la IA: otra persona la tomo "
                             "o esta escalada.", "codigo": "no_es_de_la_ia"}), 409


def _atender_pendiente_tras_devolver(tenant: str, pendiente: dict) -> None:
    """
    El mensaje que el cliente mando mientras la conversacion la tenia una
    persona, atendido por la IA justo despues de que se la devuelvan.

    NO VUELVE A GUARDAR EL MENSAJE: ya esta en la base desde que llego, y por
    eso el turno recibe 'conversacion_ya_guardada'. Sin eso el hilo mostraria
    la misma frase del cliente dos veces.

    Corre en su propio hilo y no puede devolverle un error a nadie: lo que
    falle se registra y se corta ahi, igual que el webhook.
    """
    try:
        config = _config_de(tenant)
        salida = atender_turno(
            config, tenant, pendiente["rol"], pendiente["usuario_externo"],
            pendiente["texto"], pendiente["canal"],
            conversacion_ya_guardada=pendiente["conversacion_id"])
        respuesta = (salida.get("respuesta") or "").strip()
        if respuesta and pendiente["canal"] == "whatsapp":
            whatsapp.enviar_texto(config, tenant, pendiente["usuario_externo"], respuesta)
    except Exception as e:
        registrar("relevo", "no se pudo atender el mensaje pendiente tras la devolucion",
                  conversation_id=id_interno(pendiente.get("conversacion_id")), error=e)


@app.post("/conversaciones/<id_conversacion>/devolver")
def conversaciones_devolver(id_conversacion):
    """
    Una persona le devuelve la conversacion a la IA. La inversa de /intervenir.

    POR QUE HACIA FALTA ESTA RUTA, Y NO ESTABA
    ------------------------------------------
    Hasta el 22/09/2026 devolver SOLO existia pegado a un envio: el modo
    "responder y devolver" de la Bandeja manda un mensaje y, si sale, devuelve.
    Quien queria devolver sin decir nada no tenia como -- y en produccion
    alguien apreto el boton esperando exactamente eso, el cliente escribio dos
    veces mas y la IA no contesto porque el control seguia en 'humano'. No
    fallo nada: no habia nada que fallara.

    Devolver sin responder es una intencion legitima y distinta: "ya esta, que
    siga el asistente". Atarla a tener algo que decir obliga a escribir un
    mensaje de relleno, que es peor que no decir nada.

    NO ENVIA NADA AL CLIENTE, por el mismo motivo que /intervenir no envia:
    mezclar el envio a Meta --y su incertidumbre, D17-- dentro de un cambio de
    control hace que un fallo de red deje el control a medias. Son dos cosas y
    se piden por separado.

    Cuerpo: {tenant, autor, autor_usuario_id, clave_operacion?}
      200  devuelta (o reintento de la misma operacion)
      409  no la lleva una persona: ya es de la IA, o esta cerrada
      404  no existe
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    try:
        autor, autor_id, _ = _autor_y_clave(cuerpo)
    except persistencia.AutorInvalido as e:
        return jsonify({"error": f"Autor invalido: {mensaje_publico(e, 'datos de autor incompletos')}"}), 400

    try:
        r = transiciones.devolver_a_ia(
            tenant, id_conversacion, operador_id=autor_id, operador_nombre=autor,
            clave=(cuerpo.get("clave_operacion") or "").strip() or None)
    except Exception as e:
        registrar("relevo", "fallo al devolver a la IA",
                  conversation_id=id_interno(id_conversacion), error=e)
        return jsonify({"error": "No se pudo devolver la conversacion."}), 500

    if r.motivo == "no_existe":
        return jsonify({"error": f"La conversacion '{id_conversacion}' no existe."}), 404
    if r.motivo == "clave_ajena":
        return jsonify({"error": "Esa clave de operacion ya pertenece a otra operacion.",
                        "codigo": "clave_de_otra_operacion"}), 409
    if not (r.aplicada or r.motivo == "reintento"):
        return jsonify({"error": "Esta conversacion no la lleva una persona: ya es de la IA "
                                 "o esta cerrada.", "codigo": "no_es_humana"}), 409

    # LA SESION VIVA TAMBIEN TIENE QUE ENTERARSE. El motor guarda en memoria si
    # la conversacion estaba escalada, y con esa bandera puesta el asistente
    # sigue en pausa aunque la base ya diga 'ia'. Es el mismo gesto que hace el
    # envio-con-devolucion; sin el, devolver "funciona" en la pantalla y no en
    # el comportamiento, que es la peor forma de funcionar.
    #
    # SE LEE CON mensajes_de Y NO CON identidad_de_conversacion, y no es un
    # detalle: identidad_de_conversacion NO devuelve 'canal' --su docstring lo
    # dice, "solo identificadores"-- asi que la clave de sesion salia armada
    # con None y no coincidia con ninguna. La bandera quedaba puesta. Ademas
    # hace falta el hilo entero para lo de abajo, asi que es una lectura y no
    # dos.
    pendiente = None
    try:
        hilo = persistencia.mensajes_de(tenant, id_conversacion)
        conv = hilo.get("conversacion") or {}
        if conv:
            clave_viva = canales.clave_sesion_de_fila(
                tenant, conv.get("canal"), conv.get("usuario_externo"))
            if clave_viva in _sesiones:
                _sesiones[clave_viva]["escalada"] = False

        # EL MENSAJE QUE QUEDO SIN CONTESTAR.
        #
        # Si el cliente escribio mientras la conversacion la tenia una persona,
        # ese mensaje no lo contesto nadie: la IA estaba en pausa. Al devolver,
        # sin esto se quedaba sin respuesta PARA SIEMPRE -- la IA solo actua
        # cuando entra un mensaje nuevo, asi que el cliente tenia que insistir
        # para que alguien le hablara. Visto en produccion el 22/09/2026.
        #
        # La condicion es estrecha a proposito: solo si el ULTIMO mensaje del
        # hilo es del cliente. Si despues de el hubo una respuesta --de la
        # persona o del asistente-- ya se le contesto, y volver a hacerlo seria
        # repetirle algo que quiza ya se resolvio por telefono.
        mensajes = hilo.get("mensajes") or []
        ultimo = mensajes[-1] if mensajes else None
        if ultimo and ultimo.get("rol") == "user" and (ultimo.get("contenido") or "").strip():
            pendiente = {"texto": ultimo["contenido"],
                         "canal": conv.get("canal"),
                         "usuario_externo": conv.get("usuario_externo"),
                         "rol": conv.get("rol_efectivo") or "cliente_final",
                         "conversacion_id": id_conversacion}
    except Exception as e:
        # La transicion ya se aplico y es la fuente de verdad. Que no se haya
        # podido limpiar la sesion en memoria --o mirar si quedaba algo sin
        # contestar-- se registra y no se oculta, pero no convierte un exito en
        # un error.
        registrar("relevo", "devuelta pero no se pudo leer el hilo",
                  conversation_id=id_interno(id_conversacion), error=e)

    # FUERA DEL CICLO DE RESPUESTA, como el webhook. Atender un turno llama al
    # modelo y puede tardar segundos: dejar esperando a quien apreto el boton
    # convertiria "devolver" en una operacion lenta, y peor, un timeout del
    # navegador haria parecer que fallo algo que ya se aplico.
    if pendiente:
        en_vuelo.lanzar(_atender_pendiente_tras_devolver, tenant, pendiente,
                        nombre="turno-devuelto", ref=id_interno(id_conversacion))

    return jsonify({"devuelta": True, "relevo_version": r.version,
                    "reintento": r.motivo == "reintento",
                    "atiende_pendiente": bool(pendiente)}), 200


@app.post("/conversaciones/<id_conversacion>/atender")
def conversaciones_atender(id_conversacion):
    """
    Alguien se hace cargo del caso. NO lo resuelve.

    ESTA RUTA CAMBIO DE SIGNIFICADO EL 07/09/2026, Y ESE ES EL PUNTO.
    Escribia 'atendida_manual', que quiere decir "resuelto por telefono, en
    persona o por otro canal". Sirve para el boton "Marcar como resuelta"
    --que sigue existiendo, en /resolver-- pero no para "Atender", que es lo
    que se pulsa al ENTRAR a un caso, no al salir.

    La diferencia no era de nombre. 'atendida_manual' habilita dos cierres
    automaticos (ver persistencia): el "ok, gracias" del cliente cierra el
    caso, y el barrido por plazo vencido lo cierra solo. Tomar un caso para
    trabajarlo lo dejaba expuesto a los dos.

    Cuerpo: {tenant, autor, autor_usuario_id, soltar?, clave_operacion?}

    Tomar asigna; soltar quita la asignacion y la conversacion SIGUE esperando
    a una persona (no vuelve a la IA). Ver nucleo/relevo/transiciones.py.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    try:
        autor, autor_id, _ = _autor_y_clave(cuerpo)
    except persistencia.AutorInvalido as e:
        return jsonify({"error": f"Autor invalido: {mensaje_publico(e, 'datos de autor incompletos')}"}), 400

    soltar = bool(cuerpo.get("soltar"))
    clave = (cuerpo.get("clave_operacion") or "").strip() or None
    try:
        hacer = transiciones.soltar if soltar else transiciones.tomar
        r = hacer(tenant, id_conversacion, operador_id=autor_id, operador_nombre=autor, clave=clave)
    except Exception as e:
        registrar("conversaciones", "fallo al tomar el caso", error=e)
        return jsonify({"error": "No se pudo guardar."}), 500

    if r.motivo == "no_existe":
        return jsonify({"error": f"La conversacion '{id_conversacion}' no existe."}), 404
    conflicto = _conflicto_de_asignacion(r)
    if conflicto:
        return conflicto
    # Exito, o nada que hacer porque ya estaba como se pidio (ya era suya, ya
    # estaba libre, el mismo clic reintentado).
    return jsonify({"tomada": not soltar, "por": None if soltar else autor,
                    "aplicada": r.aplicada, "relevo_version": r.version,
                    "reintento": r.motivo == "reintento"})


# Los 409 de la asignacion (B3.4). 'codigo' es lo que lee la pantalla para
# refrescar y decir que paso; 'asignada_a' dice quien gano, cuando lo hay.
_CONFLICTOS_DE_ASIGNACION = {
    "ya_asignada": "Esta conversacion ya la tomo otra persona.",
    "no_es_suya": "Solo quien tiene la conversacion puede soltarla.",
    "control_ia": "Esta conversacion la atiende la IA: para tomarla, usa Intervenir.",
    "no_abierta": "Esta conversacion ya esta cerrada.",
    "clave_ajena": "Esa clave de operacion ya pertenece a otra operacion.",
    "legado_sin_relevo": "Esta conversacion es anterior al relevo: no se puede reasignar hasta adoptarla.",
}


def _conflicto_de_asignacion(r):
    mensaje = _CONFLICTOS_DE_ASIGNACION.get(r.motivo)
    if not mensaje:
        return None
    codigo = "clave_de_otra_operacion" if r.motivo == "clave_ajena" else r.motivo
    return jsonify({"error": mensaje, "codigo": codigo,
                    "asignada_a": (r.datos or {}).get("asignada_a_nombre")}), 409


@app.post("/conversaciones/<id_conversacion>/reasignar")
def conversaciones_reasignar(id_conversacion):
    """
    T4 (B3.4, D4): un ADMIN pasa la conversacion a otra persona, o a si mismo.

    Cuerpo: {tenant, autor, autor_usuario_id, autor_rol, destino_usuario_id,
             destino_nombre, motivo, clave_operacion?}

    El actor, su rol y el destino los arma el proxy DESDE LA SESION (el rol del
    JWT verificado; el destino, contra las personas activas de la
    organizacion), nunca el navegador. Esta ruta queda detras del token de
    servicio (G1), y ademas exige el rol: un pedido sin 'ADMIN' es 403 aunque
    traiga todo lo demas -- no 409, el problema es de autorizacion.

      200  reasignada (o ya era del destino, o reintento de la misma operacion)
      400  sin motivo, o autor/destino invalidos
      403  el actor no es ADMIN
      404  no existe
      409  cerrada, bajo control ia, legado sin adoptar, o clave ajena
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    try:
        autor, autor_id, _ = _autor_y_clave(cuerpo)
    except persistencia.AutorInvalido as e:
        return jsonify({"error": f"Autor invalido: {mensaje_publico(e, 'datos de autor incompletos')}"}), 400
    if (cuerpo.get("autor_rol") or "").strip().upper() != "ADMIN":
        return jsonify({"error": "Solo un administrador puede reasignar una conversacion.",
                        "codigo": "no_es_admin"}), 403
    try:
        r = transiciones.reasignar(
            tenant, id_conversacion, admin_id=autor_id, admin_nombre=autor,
            destino_id=cuerpo.get("destino_usuario_id") or "",
            destino_nombre=cuerpo.get("destino_nombre") or "",
            motivo=cuerpo.get("motivo") or "",
            clave=(cuerpo.get("clave_operacion") or "").strip() or None)
    except (persistencia.AutorInvalido, ValueError) as e:
        # 'ValueError' tambien llega desde bibliotecas: mensaje_publico solo
        # deja pasar el texto si la excepcion es de Dexter (D23).
        return jsonify({"error": f"Reasignacion invalida: "
                                 f"{mensaje_publico(e, 'faltan datos de la reasignacion')}",
                        "codigo": "reasignacion_invalida"}), 400
    except Exception as e:
        registrar("conversaciones", "fallo al reasignar", error=e)
        return jsonify({"error": "No se pudo guardar."}), 500
    if r.motivo == "no_existe":
        return jsonify({"error": f"La conversacion '{id_conversacion}' no existe."}), 404
    conflicto = _conflicto_de_asignacion(r)
    if conflicto:
        return conflicto
    return jsonify({"reasignada": True, "aplicada": r.aplicada, "relevo_version": r.version,
                    "asignada_a": (r.datos or {}).get("nuevo_nombre") if r.aplicada else None,
                    "reintento": r.motivo == "reintento"})


def _id_de_conversacion(valor: str) -> str | None:
    """El id normalizado, o None si no es un uuid. Un id que no es uuid no
    existe: es un 404, no el 500 de la base al compararlo con la columna."""
    try:
        return str(uuid.UUID(str(valor)))
    except (ValueError, TypeError, AttributeError):
        return None


@app.post("/conversaciones/<id_conversacion>/leida")
def conversaciones_leida(id_conversacion):
    """
    «Leida» y «Marcar como no leida» de la Bandeja (11/11/2026), como WhatsApp
    Business. La marca es del EQUIPO y del CHAT: ver db.marcar_leida.

    Cuerpo: {tenant, leida: true|false}

    La pantalla la llama al abrir la conversacion y cuando llega un mensaje
    del cliente con la pestaña a la vista; la persona, desde «Marcar como no
    leida». No pide autor: leer no cambia nada de lo que ve el cliente ni del
    relevo, y no se registra quien. El proxy igual exige sesion.

      200  aplicada
      400  sin tenant, o 'leida' que no es true/false
      404  no existe o no es de esta empresa
      409  «no leida» sin ningun mensaje del cliente en una abierta del chat:
           no hay nada que volver a contar (codigo 'sin_mensajes_del_cliente')
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    leida = cuerpo.get("leida")
    # Estricto: un "false" en texto es verdadero en Python, y marcaria leida
    # justo lo que la persona pidio dejar sin leer.
    if not isinstance(leida, bool):
        return jsonify({"error": "'leida' tiene que ser true o false.",
                        "codigo": "leida_invalida"}), 400
    cid = _id_de_conversacion(id_conversacion)
    if not cid:
        return jsonify({"error": f"La conversacion '{id_conversacion}' no existe."}), 404
    try:
        r = persistencia.marcar_leida(tenant, cid, leida)
    except RuntimeError as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 404
    except Exception as e:
        registrar("conversaciones", "fallo al marcar leida", error=e)
        return jsonify({"error": "No se pudo guardar."}), 500
    if r is None:
        return jsonify({"error": f"La conversacion '{id_conversacion}' no existe."}), 404
    if not r["aplicada"]:
        return jsonify({"error": "Este chat no tiene mensajes del cliente para volver a marcar "
                                 "como no leídos.",
                        "codigo": r.get("motivo") or "sin_mensajes_del_cliente"}), 409
    return jsonify({"leida": r["leida"], "conversaciones": r["conversaciones"],
                    "leida_hasta": r["leida_hasta"]})


@app.put("/conversaciones/<id_conversacion>/etiquetas")
def conversaciones_etiquetas(id_conversacion):
    """
    Las etiquetas del EQUIPO del chat de esta conversacion (11/11/2026).

    Cuerpo: {tenant, etiquetas: [claves], autor, autor_usuario_id}

    Reemplaza el conjunto entero. Las claves se validan contra el catalogo de
    la empresa (Conversaciones.etiquetas_del_equipo) ANTES de escribir, y una
    que no esta rechaza todo el pedido: fail-closed. Guardar «la mitad que si
    existe» dejaria a la persona creyendo que puso algo que no se guardo.

    El autor lo arma el proxy desde la sesion (lib/server/v2/autor.js), nunca
    el navegador: es quien queda como 'cambiada_por'. Su nombre NO va al log.

      200  {etiquetas: [claves guardadas]}
      400  sin tenant, autor invalido, 'etiquetas' que no es una lista de
           textos, o una clave fuera del catalogo (codigo 'etiqueta_desconocida')
      404  no existe o no es de esta empresa
      409  la conversacion no tiene numero: no hay chat que etiquetar
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    try:
        autor, autor_id, _ = _autor_y_clave(cuerpo)
    except persistencia.AutorInvalido as e:
        return jsonify({"error": f"Autor invalido: {mensaje_publico(e, 'datos de autor incompletos')}"}), 400
    pedidas = cuerpo.get("etiquetas")
    if not isinstance(pedidas, list) or not all(isinstance(c, str) for c in pedidas):
        return jsonify({"error": "'etiquetas' tiene que ser una lista de claves.",
                        "codigo": "etiquetas_invalidas"}), 400
    cid = _id_de_conversacion(id_conversacion)
    if not cid:
        return jsonify({"error": f"La conversacion '{id_conversacion}' no existe."}), 404
    try:
        catalogo = [e.clave for e in _config_de(tenant).conversaciones.etiquetas_del_equipo]
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404
    except Exception as e:
        # Sin catalogo no se puede validar: no se escribe a ciegas.
        registrar("conversaciones", "sin config del tenant: no se guardan etiquetas",
                  tenant=tenant, error=e)
        return jsonify({"error": "No se pudo leer el catálogo de etiquetas."}), 503
    # Sin repetidas y en el ORDEN DEL CATALOGO: la fila dibuja las dos
    # primeras, y que cuales se ven dependa del orden en que alguien las
    # marco haria que el mismo chat se vea distinto segun quien lo etiqueto.
    pedidas = {c.strip() for c in pedidas if c.strip()}
    desconocidas = sorted(pedidas - set(catalogo))
    if desconocidas:
        return jsonify({"error": f"Esas etiquetas no existen en esta empresa: "
                                 f"{', '.join(desconocidas)}.",
                        "codigo": "etiqueta_desconocida"}), 400
    claves = [c for c in catalogo if c in pedidas]
    try:
        guardadas = persistencia.guardar_etiquetas_de_chat(tenant, cid, claves, autor_id, autor)
    except persistencia.SinChat:
        return jsonify({"error": "Esta conversación no tiene un número: no hay chat que etiquetar.",
                        "codigo": "sin_chat"}), 409
    except RuntimeError as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 404
    except Exception as e:
        registrar("conversaciones", "fallo al guardar etiquetas del equipo", error=e)
        return jsonify({"error": "No se pudo guardar."}), 500
    if guardadas is None:
        return jsonify({"error": f"La conversacion '{id_conversacion}' no existe."}), 404
    return jsonify({"etiquetas": guardadas})


@app.post("/conversaciones/<id_conversacion>/borrador")
def conversaciones_borrador(id_conversacion):
    """
    Un borrador de respuesta para quien atiende (30/10/2026). A PEDIDO: lo
    pide un botón, nunca sale solo. NO envía nada ni escribe en la base:
    devuelve texto que la persona edita y manda ella (nucleo/seguimiento/
    borrador.py).

    Solo con la conversación abierta y en manos de personas: con la IA
    atendiendo, la que contesta es la IA.

      200  {borrador}
      404  no existe
      409  cerrada, o la atiende la IA
      422  no hay borrador para mostrar (sin nada del cliente, fuga, vacío)
      502  el modelo no respondió
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    try:
        resultado = persistencia.mensajes_de(tenant, id_conversacion)
    except RuntimeError:
        return jsonify({"error": f"La conversacion '{id_conversacion}' no existe."}), 404
    except Exception as e:
        registrar("borrador", "no se pudo leer la conversacion", error=e)
        return jsonify({"error": "No se pudo leer la conversacion."}), 500
    conv = (resultado or {}).get("conversacion")
    if not conv:
        return jsonify({"error": f"La conversacion '{id_conversacion}' no existe."}), 404
    if conv.get("estado") != "abierta" or control_efectivo(conv) != "humano":
        return jsonify({"error": "El borrador es para quien atiende: esta conversacion esta "
                                 "cerrada o la atiende la IA.", "codigo": "no_es_de_personas"}), 409
    try:
        texto = borrador.redactar(_config_de(tenant), rol=conv.get("rol_efectivo"),
                                  mensajes=resultado.get("mensajes") or [])
    except borrador.BorradorNoDisponible as e:
        #  EL TEXTO POR EL REGISTRO Y EL CODIGO POR LA EXCEPCION  --
        #  12/11/2026. Aca habia un comentario que decia "el texto es nuestro,
        #  se puede mostrar" y un `502 if "no respondió" in str(e)`: la
        #  decision de mostrar vivia en un comentario, y la del codigo HTTP en
        #  una comparacion contra una frase en español escrita en otro archivo.
        #  Las dos pasaron a donde se pueden hacer cumplir -- `_publicas()` y
        #  `BorradorNoDisponible.http`.
        return jsonify({"error": "No hay sugerencia: " + mensaje_publico(
            e, "no se pudo preparar una.") + ".",
            "codigo": "sin_borrador"}), e.http
    return jsonify({"borrador": texto})


def _hora_iso(crudo):
    """
    Una hora ISO que manda la pantalla (la del «en espera hasta», C22), como
    datetime con zona, o None. Sin zona no se adivina: se toma como UTC, que
    es como la manda el navegador (toISOString). Lo que no se entiende es
    None -- un pendiente sin hora, como antes --, nunca un error que tumbe la
    respuesta ya guardada.
    """
    if not isinstance(crudo, str) or not crudo.strip():
        return None
    try:
        hora = datetime.fromisoformat(crudo.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return hora if hora.tzinfo else hora.replace(tzinfo=timezone.utc)


@app.post("/conversaciones/<id_conversacion>/escalar-area")
def conversaciones_escalar_a_area(id_conversacion):
    """
    T22 (contrato v3.3, C21, 30/10/2026): quien la tiene -- o nadie -- la pasa a
    un AREA de la empresa, con lo que valido y por que no la resolvio. Lo
    puede hacer cualquier operador; pasarla a una persona concreta sigue
    siendo /reasignar, de ADMIN.

    Cuerpo: {tenant, autor, autor_usuario_id, area, motivo, nota,
             clave_operacion?}

    La nota queda ademas como NOTA INTERNA del hilo: quien la recibe la lee
    en la conversacion, sin tener que buscarla en otro lado.

      200  escalada (o reintento de la misma operacion)
      400  area que no es de la empresa, o sin motivo o sin nota
      404  no existe
      409  de otra persona, bajo control de la IA, cerrada o de legado
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    try:
        autor, autor_id, _ = _autor_y_clave(cuerpo)
    except persistencia.AutorInvalido as e:
        return jsonify({"error": f"Autor invalido: {mensaje_publico(e, 'datos de autor incompletos')}"}), 400
    area = (cuerpo.get("area") or "").strip()
    motivo = " ".join((cuerpo.get("motivo") or "").split())
    nota = (cuerpo.get("nota") or "").strip()
    try:
        areas = {a.nombre: a.etiqueta for a in _config_de(tenant).areas}
    except Exception as e:
        registrar("conversaciones", "sin config al escalar a un area", error=e)
        return jsonify({"error": "No se pudo leer las areas de la empresa."}), 500
    if area not in areas:
        return jsonify({"error": "Esa area no es de esta empresa.", "codigo": "area_invalida"}), 400
    if not motivo or not nota:
        return jsonify({"error": "Para escalar hace falta el motivo y la nota de lo que se valido.",
                        "codigo": "faltan_datos"}), 400
    if len(motivo) > transiciones.MAX_MOTIVO_AREA or len(nota) > transiciones.MAX_NOTA_AREA:
        return jsonify({"error": f"El motivo va hasta {transiciones.MAX_MOTIVO_AREA} caracteres "
                                 f"y la nota hasta {transiciones.MAX_NOTA_AREA}.",
                        "codigo": "demasiado_largo"}), 400
    clave = (cuerpo.get("clave_operacion") or "").strip() or None
    try:
        r = transiciones.escalar_a_area(
            tenant, id_conversacion, area=area, motivo=motivo, nota=nota,
            areas_validas=areas, operador_id=autor_id, operador_nombre=autor, clave=clave)
    except Exception as e:
        registrar("conversaciones", "fallo al escalar a un area", error=e)
        return jsonify({"error": "No se pudo guardar."}), 500
    if r.motivo == "no_existe":
        return jsonify({"error": f"La conversacion '{id_conversacion}' no existe."}), 404
    if r.motivo == "legado":
        return jsonify({"error": "Esta conversacion es anterior al relevo: no se puede escalar "
                                 "hasta adoptarla.", "codigo": "legado_sin_relevo"}), 409
    if r.motivo == "no_es_suya":
        return jsonify({"error": "Esta conversacion la tiene otra persona: pasarla es Reasignar, "
                                 "de un administrador.", "codigo": "no_es_suya",
                        "asignada_a": (r.datos or {}).get("asignada_a_nombre")}), 409
    conflicto = _conflicto_de_asignacion(r)
    if conflicto:
        return conflicto
    # La nota en el hilo, solo la primera vez: un reintento no la repite. Si
    # falla, la escalada ya quedo y la nota esta en su columna; queda en el log.
    if r.aplicada:
        try:
            persistencia.agregar_nota_interna(
                tenant, id_conversacion,
                f"Escalada a {areas[area]} — {motivo}\n{nota}",
                autor, autor_usuario_id=autor_id)
        except Exception as e:
            registrar("conversaciones", "no se pudo dejar la nota de la escalada", error=e)
    return jsonify({"escalada": True, "aplicada": r.aplicada, "area": area,
                    "area_etiqueta": areas[area], "relevo_version": r.version,
                    "reintento": r.motivo == "reintento"})


@app.post("/conversaciones/<id_conversacion>/humano/media")
def conversaciones_enviar_media(id_conversacion):
    """
    Una persona le manda un archivo al cliente desde la bandeja: una foto de
    como queda el cableado, la factura en PDF, una nota de voz.

    MISMO CRITERIO QUE EL TEXTO: se guarda primero y se entrega despues.
    Un adjunto que se ve en el hilo pero nunca salio es peor que un error
    visible.

    LO QUE ESTA API ACEPTA, Y POR QUE NO MAS
    ---------------------------------------
    image, document y audio. Video y sticker existen en la API de Meta y NO
    estan aca a proposito: no se probaron contra esta cuenta. Declarar un tipo
    sin haberlo probado es exactamente lo que costo tiempo con la API de
    WispHub -- ver la skill 'wisphub-api'.

    Los limites (formato y tamaño) los declara el canal, no esta funcion:
    whatsapp.LIMITES_MEDIA. Se validan ANTES de subir, porque pasarse devuelve
    un error generico DESPUES de haber subido el archivo entero.

    Multipart, no JSON: mandar los bytes en base64 dentro de un JSON los
    infla un tercio y obliga a tener el archivo entero dos veces en memoria.

    Campos: archivo (file), tenant, tipo, pie?, autor?
    """
    subido = request.files.get("archivo")
    tenant = request.form.get("tenant")
    tipo = (request.form.get("tipo") or "").strip()
    pie = (request.form.get("pie") or "").strip()

    if not subido or not tenant or not tipo:
        return jsonify({"error": "Faltan campos: archivo, tenant, tipo"}), 400
    try:
        autor, autor_id, clave = _autor_y_clave(request.form)
    except persistencia.AutorInvalido as e:
        return jsonify({"error": f"Autor invalido: {mensaje_publico(e, 'datos de autor incompletos')}"}), 400
    bloqueo = _exigir_control_humano(tenant, id_conversacion)
    if bloqueo:
        return bloqueo

    contenido = subido.read()
    mime = subido.mimetype or "application/octet-stream"
    nombre = subido.filename or "archivo"

    # Validar antes de tocar la base: si WhatsApp no lo va a aceptar, no se
    # guarda un adjunto que despues no se puede entregar nunca.
    try:
        whatsapp._validar_media(tipo, mime, len(contenido))
    except Exception as e:
        return jsonify({"error": mensaje_publico(e, "No se pudo completar la operacion.")}), 400

    # Lo que ve el hilo. Un adjunto sin texto no puede quedar como una burbuja
    # vacia: se dice que se mando, y el pie va aparte si lo hay.
    etiqueta = whatsapp.LIMITES_MEDIA[tipo]["etiqueta"]
    texto = pie or f"[{etiqueta} enviado: {nombre}]"

    try:
        destino = persistencia.agregar_mensaje_humano(
            tenant, id_conversacion, texto, autor, autor_usuario_id=autor_id,
            clave_idempotencia=clave)
    except persistencia.ConversacionCerrada:
        return _cerrada_en_el_medio()
    except Exception as e:
        registrar("media", "fallo al guardar el mensaje", error=e)
        return jsonify({"error": "No se pudo guardar."}), 500
    if destino is None:
        return jsonify({"error": f"La conversacion '{id_conversacion}' no existe."}), 404
    if _ya_guardado(destino):
        return jsonify({"ok": True, "ya_existia": True,
                        "mensaje_id": destino["mensaje_id"],
                        "estado_entrega": destino["estado_entrega"]}), 200

    # Se comprime con el mismo criterio que lo que ENTRA (media.preparar):
    # una foto de 8 MB del celular de un tecnico no tiene por que viajar
    # entera, y ademas asi entra en el tope de 5 MB de WhatsApp.
    guardado, mime_guardado = media.preparar(contenido, tipo, mime)

    salida = {"ok": True, "aceptado_por_meta": False,
              "aceptacion_registrada": False, "resultado": None,
              "mensaje_id": destino["mensaje_id"]}

    if destino["canal"] != "whatsapp":
        salida["aceptado_por_meta"] = None
        salida["aceptacion_registrada"] = True
        salida["resultado"] = "aceptado"
    else:
        salida.update(_entregar_y_registrar(
            tenant, destino["mensaje_id"],
            lambda: whatsapp.enviar_media(
                _config_de(tenant), tenant, destino["usuario_externo"], tipo,
                guardado, mime_guardado, nombre, pie),
            f"media '{id_conversacion}'"))

    # Se guarda pase lo que pase con la entrega: si fallo, quien atiende tiene
    # que poder ver QUE quiso mandar para reintentarlo, no volver a buscar el
    # archivo en su disco.
    #
    # 'media_id' propio y no el de Meta: el de Meta caduca a los 30 dias y no
    # existe si la entrega fallo. Este es la clave estable de nuestro lado.
    try:
        persistencia.guardar_media(
            tenant, id_conversacion, f"salida:{destino['mensaje_id']}", tipo,
            guardado, mime_guardado, nombre, destino["mensaje_id"])
    except Exception as e:
        registrar("media", "no se pudo guardar el adjunto", error=e)

    return jsonify(salida), 201


@app.post("/conversaciones/<id_conversacion>/nota")
def conversaciones_nota(id_conversacion):
    """
    Una nota que el equipo se deja a si mismo. NO se le envia a nadie.

    Esta ruta NO tiene ninguna llamada al canal, y eso es la garantia: no es
    que se decida no enviar, es que no hay con que. La ruta que entrega
    (POST .../humano) es otra funcion, con otro nombre y otro verbo.

    Cuerpo: {tenant, mensaje, autor, autor_usuario_id} -- autor obligatorio.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    contenido = (cuerpo.get("mensaje") or "").strip()
    if not tenant or not contenido:
        return jsonify({"error": "Faltan campos: tenant, mensaje"}), 400

    try:
        autor, autor_id, _clave = _autor_y_clave(cuerpo)
    except persistencia.AutorInvalido as e:
        return jsonify({"error": f"Autor invalido: {mensaje_publico(e, 'datos de autor incompletos')}"}), 400
    try:
        nota_id = persistencia.agregar_nota_interna(
            tenant, id_conversacion, contenido, autor, autor_usuario_id=autor_id)
    except Exception as e:
        registrar("nota", "fallo al guardar", error=e)
        return jsonify({"error": "No se pudo guardar la nota."}), 500

    if nota_id is None:
        return jsonify({"error": f"La conversacion '{id_conversacion}' no existe."}), 404
    return jsonify({"ok": True, "nota_id": nota_id}), 201


@app.post("/conversaciones/<id_conversacion>/resumen")
def conversaciones_resumen(id_conversacion):
    """
    Hace o actualiza el resumen de una conversacion, a pedido de una persona
    (01/12/2026). El boton «Hacer el resumen» / «Actualizar el resumen» de la
    bandeja. Ver nucleo/seguimiento/resumen.py::redactar_para_el_equipo.

    No le escribe nada al cliente ni toca el control de la conversacion: lee
    el chat, le pide al modelo los dos campos que el evaluador escribe al
    escalar, y los guarda. Si habia un resumen, queda como nota interna.

    Cuerpo: {tenant, autor, autor_usuario_id} -- autor obligatorio: el
    resumen queda firmado, y la nota con el anterior tambien.
      200  {resumen, siguiente_paso, resumen_en, resumen_por, resumen_origen}
      404  no existe en este tenant
      409  otro resumen se guardo mientras se preparaba este
      422  todavia no hay conversacion que resumir
      502  el modelo no contesto algo usable
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    try:
        autor, autor_id, _clave = _autor_y_clave(cuerpo)
    except persistencia.AutorInvalido as e:
        return jsonify({"error": f"Autor invalido: {mensaje_publico(e, 'datos de autor incompletos')}"}), 400

    try:
        antes = persistencia.resumen_actual(tenant, id_conversacion)
    except Exception as e:
        registrar("resumen", "no se pudo leer la conversacion", error=e)
        return jsonify({"error": "No se pudo leer la conversación."}), 500
    if antes is None:
        return jsonify({"error": f"La conversacion '{id_conversacion}' no existe."}), 404

    historial = persistencia.historial_para_el_modelo(
        tenant, id_conversacion, limite=resumen.MENSAJES_PARA_RESUMIR)
    turnos = [m for m in historial
              if m.get("role") in ("user", "assistant") and (m.get("content") or "").strip()]
    if len(turnos) < 2 or not any(m["role"] == "user" for m in turnos):
        return jsonify({"error": "Todavía no hay conversación para resumir."}), 422
    try:
        herramientas = persistencia.herramientas_de(tenant, id_conversacion)
    except Exception as e:
        #  Sin la lista de herramientas el resumen sale igual, del chat.
        registrar("resumen", "no se pudieron leer las herramientas", error=e)
        herramientas = []

    config = _config_de(tenant)
    #  Este camino no pasa por un turno: abre su propio acumulador para que
    #  la llamada cuente en el gasto del dia (ver el camino de la pausa).
    with consumo.abrir(config):
        nuevo = resumen.redactar_para_el_equipo(config, historial, herramientas)
    if nuevo is None:
        return jsonify({"error": "La IA no pudo escribir el resumen. Probá de nuevo en un rato."}), 502

    try:
        guardado = persistencia.reescribir_resumen(
            tenant, id_conversacion, resumen=nuevo["resumen"],
            siguiente_paso=nuevo["siguiente_paso"], antes=antes,
            autor=autor, autor_usuario_id=autor_id)
    except persistencia.AutorInvalido as e:
        return jsonify({"error": f"Autor invalido: {mensaje_publico(e, 'datos de autor incompletos')}"}), 400
    except Exception as e:
        registrar("resumen", "no se pudo guardar el del equipo", error=e)
        return jsonify({"error": "No se pudo guardar el resumen."}), 500
    if not guardado:
        return jsonify({"error": "Mientras se preparaba, el resumen cambió. "
                                 "Recargá la conversación y volvé a intentarlo."}), 409

    registrar("resumen", "preparado por una persona",
              conversation_id=id_interno(id_conversacion),
              habia_anterior=bool(antes.get("resumen")),
              caracteres=len(nuevo["resumen"]))
    sello = persistencia.cuando_se_resumio(tenant, id_conversacion)
    actual = persistencia.resumen_actual(tenant, id_conversacion) or {}
    return jsonify({
        "resumen": actual.get("resumen", nuevo["resumen"]),
        "siguiente_paso": actual.get("siguiente_paso", nuevo["siguiente_paso"]),
        "resumen_en": sello["resumen_en"].isoformat() if sello.get("resumen_en") else None,
        "resumen_por": sello.get("resumen_por"),
        "resumen_origen": sello.get("resumen_origen"),
    })


@app.get("/canales/limites-media")
def canales_limites_media():
    """
    Que formatos y tamaños acepta el canal. La pantalla los pide para validar
    ANTES de subir un archivo -- que alguien espere una subida de 40 MB para
    que le digan que no se puede es evitable.

    Sale del canal y no de una constante en el frontend: si Meta cambia un
    tope, se cambia en un solo lugar y la pantalla se entera sola.
    """
    return jsonify({"limites": whatsapp.limites_media()})


# Los nombres de Meta, traducidos UNA vez. La base guarda el nuestro porque es
# lo que se muestra, y tener la traduccion en un solo lugar evita que la
# pantalla tenga que conocer el vocabulario de un proveedor.
ESTADOS_DE_ENTREGA = {
    "sent": "enviado",
    "delivered": "entregado",
    "read": "leido",
    "failed": "fallido",
}

# Lo que Meta manda como texto del error es el MISMO ('Message undeliverable')
# para causas opuestas: un numero que no existe, la ventana de 24 h vencida, o
# alguien que bloqueo a la empresa. Lo que las distingue es el codigo, y quien
# atiende tiene que hacer cosas distintas en cada una -- por eso se guarda ya
# traducido a algo que dice que hacer, y no el texto crudo.
MOTIVOS_DE_FALLO = {
    131047: "Pasaron más de 24 horas desde el último mensaje del cliente: "
            "WhatsApp ya no acepta texto libre, hay que usar una plantilla.",
    131026: "El número no tiene WhatsApp, o no puede recibir mensajes.",
    131049: "Meta no entregó el mensaje para cuidar la experiencia del "
            "usuario (límite de mensajes de marketing).",
    131051: "Ese tipo de mensaje no está permitido para este número.",
    470: "La ventana de servicio se cerró: hay que reabrirla con una "
         "plantilla aprobada.",
}


def _motivo_de_fallo(estado: dict) -> str:
    """El por que de un fallo, en palabras y con su codigo por si hay que
    buscarlo. Se guarda en messages.error_entrega, asi que lo escribe Dexter:
    un codigo desconocido deja solo el codigo, que es la pista que sirve para
    buscar la causa. Lo que dijo Meta no se guarda ni se imprime -- no se
    persisten respuestas de APIs externas, y un log de produccion persiste."""
    codigo = estado.get("codigo")
    return MOTIVOS_DE_FALLO.get(codigo) or f"WhatsApp no lo entregó (código {codigo})."


def _motivo_de_envio(e: Exception) -> str:
    """
    Lo que se guarda y se le muestra al operador cuando un envio falla.

    Nunca str(e) de algo que no escribio Dexter: termina en
    messages.error_entrega y en la pantalla. ErrorWhatsApp si trae un texto
    propio (ver nucleo/canales/whatsapp.py), y un codigo conocido se traduce
    con la misma tabla que los acuses del webhook.
    """
    if isinstance(e, whatsapp.ErrorWhatsApp):
        return MOTIVOS_DE_FALLO.get(e.codigo) or str(e)
    if isinstance(e, requests.RequestException):
        return "No se pudo contactar a WhatsApp. El mensaje no salió."
    return "No se pudo enviar el mensaje por WhatsApp."


def _rechazo_es_definitivo(e: Exception) -> bool:
    """Solo un rechazo inequívoco habilita el aviso de que no salió."""
    if not isinstance(e, whatsapp.ErrorWhatsApp):
        return False
    if e.http_status is None:  # configuración/validación antes del POST
        return True
    return 400 <= e.http_status < 500 and e.http_status not in (408, 429)


def _salida_previa(tenant: str, clave: str) -> dict:
    """
    Que se sabe de una salida que YA fue adquirida con esta clave.

    Es el unico desempate entre "no salio nunca" y "pudo haber salido y no
    sabemos": la fila de messages no distingue los dos casos --en los dos queda
    'pendiente'-- y whatsapp_salidas si. 'adquirido' es el estado de una salida
    que se reservo y nunca se resolvio: el proceso se cayo entre el POST y el
    registro, o esta en vuelo ahora mismo. Los dos son INCIERTO, no fallo: no se
    reenvia nada y tampoco se afirma que no salio.
    """
    previa = persistencia.salida_whatsapp(tenant, clave) or {}
    estado = previa.get("estado")
    resultado = ({"aceptado": "aceptado", "rechazado": "rechazado",
                  "sin_id": "sin_id"}.get(estado, "incierto"))
    return _contrato_entrega(resultado, previa.get("wamid"), estado == "aceptado")


def _contrato_entrega(resultado: str, wamid: str | None, registrado: bool,
                      aviso: str | None = None) -> dict:
    salida = {"resultado": resultado, "aceptado_por_meta": bool(wamid),
              "aceptacion_registrada": bool(wamid) and registrado}
    if aviso:
        salida["aviso"] = aviso
    return salida


def _entregar_y_registrar(tenant: str, mensaje_id: str | None, enviar, etiqueta: str,
                           *, clave_salida: str | None = None,
                           conversation_id: str | None = None) -> dict:
    """
    El UNICO camino por el que una respuesta humana sale por WhatsApp y deja su
    resultado en la fila. Lo usan texto, plantilla y multimedia.

    'enviar' es una funcion sin argumentos que devuelve el wamid. Se separan
    las dos mitades a proposito: antes el registro del exito estaba DENTRO del
    try del envio, y si algo fallaba despues de que Meta aceptara, el except
    marcaba 'fallido' un mensaje que si habia salido -- y la pantalla ofrecia
    reintentarlo.

    Devuelve lo que el endpoint agrega a su respuesta:
      resultado   que paso, sin ambiguedad:
                    'aceptado'               Meta dio wamid y quedo registrado
                    'rechazado'              Meta (o la red) lo rechazo: NO salio
                    'sin_id'                 Meta respondio bien pero sin wamid
                    'aceptado_sin_registro'  Meta dio wamid y la base NO lo guardo
      entregado   True solo si Meta devolvio un wamid.
      registrado  si el resultado quedo escrito en la base.
      aviso       SOLO en 'rechazado': texto saneado para el operador.

    'aceptado_sin_registro' es una ENTREGA INCIERTA, no un fallo. El cliente
    probablemente ya recibio el mensaje; lo que se perdio es la constancia. Por
    eso no lleva aviso: el aviso es lo que hace que la bandeja muestre "No le
    llego al cliente" y ofrezca Reintentar, y reintentar mandaria el mensaje dos
    veces. Tampoco se reenvia nada desde aca, ni ahora ni despues. La fila queda
    como estaba ('pendiente'), que es lo honesto: no se sabe mas que eso.

    Los logs llevan solo metadata: nunca el texto de una excepcion ajena ni lo
    que respondio Meta, porque un log de produccion tambien persiste.
    """
    clave = clave_salida or f"mensaje:{mensaje_id}"
    try:
        adquirida = persistencia.adquirir_salida_whatsapp(
            tenant, clave, proposito=etiqueta, mensaje_id=mensaje_id,
            conversation_id=conversation_id)
    except Exception as e:
        registrar("entrega", "no se pudo adquirir el derecho a enviar", operacion=etiqueta,
                  mensaje=id_interno(mensaje_id), error=e)
        return _contrato_entrega("incierto", None, False)
    if not adquirida:
        return _salida_previa(tenant, clave)

    try:
        wamid = enviar()
    except Exception as e:
        motivo = _motivo_de_envio(e)
        definitivo = _rechazo_es_definitivo(e)
        resultado = "rechazado" if definitivo else "incierto"
        if mensaje_id:
            registrado = persistencia.marcar_envio(
                tenant, mensaje_id, None, motivo if definitivo else None,
                clave_salida=clave, resultado=resultado)
        else:
            registrado = persistencia.resolver_salida_whatsapp(
                tenant, clave, resultado, error=motivo if definitivo else None)
        # error_seguro ya aporta tipo, codigo y http_status del rechazo.
        # El evento es fijo y el desenlace va como campo: un evento armado con
        # una variable no se puede buscar en el log (tests/test_registro_sin_pii).
        registrar("entrega", "el envio no fue aceptado", proveedor="meta",
                  operacion=etiqueta, resultado=resultado,
                  mensaje=id_interno(mensaje_id), registrado=registrado, error=e)
        return _contrato_entrega(resultado, None, registrado,
                                 motivo if definitivo else None)

    if mensaje_id:
        registrado = persistencia.marcar_envio(
            tenant, mensaje_id, wamid, clave_salida=clave,
            resultado="aceptado" if wamid else "sin_id")
    else:
        registrado = persistencia.resolver_salida_whatsapp(
            tenant, clave, "aceptado" if wamid else "sin_id", wamid=wamid)
    if not wamid:
        resultado = "sin_id"
    elif not registrado:
        resultado = "aceptado_sin_registro"
    else:
        resultado = "aceptado"
    if resultado == "aceptado_sin_registro":
        registrar("entrega", "ENTREGA INCIERTA: no reenviar", proveedor="meta",
                  operacion=etiqueta, resultado=resultado, mensaje=id_interno(mensaje_id),
                  registrado=registrado, wamid=ref_proveedor(wamid))
    elif resultado != "aceptado":
        registrar("entrega", "sin identificador", proveedor="meta", operacion=etiqueta,
                  resultado=resultado, mensaje=id_interno(mensaje_id), registrado=registrado)
    return _contrato_entrega(resultado, wamid, registrado)


@app.get("/conversaciones/desenlaces")
def conversaciones_desenlaces():
    """
    El catalogo de cierre de esta empresa: que puede elegir un operador (B6).

    Sale del backend y no de una lista en la pantalla por la misma razon de
    siempre: la lista de la pantalla se copia, se desincroniza y termina
    ofreciendo un codigo que el motor rechaza. Aca el que ofrece y el que
    valida leen lo mismo (nucleo/relevo/desenlaces.py).
    """
    tenant = (request.args.get("tenant") or "").strip()
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'"}), 400
    try:
        config = _config_de(tenant)
    except Exception:
        # Sin config cargada quedan los doce de plataforma, que es justo lo que
        # una empresa sin nada configurado tiene que poder usar (§3.5).
        config = None
    return jsonify({"desenlaces": desenlaces.catalogo(config)})


@app.post("/conversaciones/<id_conversacion>/desenlace")
def conversaciones_completar_desenlace(id_conversacion):
    """
    Ponerle desenlace a una conversacion que se cerro sin uno (B6, §3.5).

    Los cierres por confirmacion del cliente (T15a, T15b) y por inactividad
    (T18) dejan el codigo en NULL a proposito: ahi nadie eligio nada. Esto es
    la otra mitad de esa frase del contrato -- "se completan despues si una
    persona revisa".

    NO reabre la conversacion, NO cambia quien la cerro y NO toca el caso ni
    el ticket de afuera. Solo escribe sobre NULL: si ya tiene desenlace
    responde 409, porque pisar el que puso otra persona seria reescribir el
    pasado en silencio.

    Cuerpo: {tenant, autor, autor_usuario_id, desenlace, nota?, clave_operacion?}
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    try:
        autor, autor_id, _ = _autor_y_clave(cuerpo)
    except persistencia.AutorInvalido as e:
        return jsonify({"error": f"Autor invalido: {mensaje_publico(e, 'datos de autor incompletos')}"}), 400

    try:
        r = transiciones.completar_desenlace(
            tenant, id_conversacion,
            desenlace=(cuerpo.get("desenlace") or "").strip(),
            nota=(cuerpo.get("nota") or "").strip() or None,
            operador_id=autor_id, operador_nombre=autor,
            config=_config_de(tenant),
            clave=(cuerpo.get("clave_operacion") or "").strip() or None)
    except ValueError as e:
        return jsonify({"error": mensaje_publico(e, "desenlace invalido")}), 400
    except Exception as e:
        registrar("conversaciones", "fallo al completar el desenlace", error=e)
        return jsonify({"error": "No se pudo guardar."}), 500

    if r.motivo == "no_existe":
        return jsonify({"error": f"La conversacion '{id_conversacion}' no existe."}), 404
    if r.motivo == "no_esta_cerrada":
        return jsonify({"error": "La conversacion sigue abierta: se cierra, no se completa."}), 409
    if r.motivo == "ya_completado":
        # 409 y no 200: el segundo tiene que enterarse de que llego tarde.
        return jsonify({"error": "Esta conversacion ya tiene desenlace."}), 409
    return jsonify({"completado": True, "desenlace": r.datos.get("desenlace"),
                    "categoria": r.datos.get("categoria")})


@app.post("/conversaciones/<id_conversacion>/resolver")
def conversaciones_resolver(id_conversacion):
    """
    El caso termino: cierra la conversacion y la saca de la bandeja.

    No es lo mismo que 'atender' (arriba): esa dice "alguien esta en esto" y
    la conversacion sigue viva. Esta dice "esto ya se resolvio" y la cierra,
    para que el proximo mensaje de esa persona empiece un hilo limpio en vez
    de arrastrar el caso viejo.

    Ademas de la base, descarta la sesion VIVA en memoria. Sin eso el proceso
    seguiria recordando el historial, si ya escalo y el rol activo -- la base
    diria 'cerrada' y el asistente contestaria como si nada hubiera pasado.

    Cuerpo: {tenant, autor, autor_usuario_id, desenlace, nota?,
             clave_operacion?}

    Cerrar NO es devolver a la IA: libera la asignacion y deja la
    conversacion cerrada. Ver nucleo/relevo/transiciones.py.

    'desenlace' es OBLIGATORIO desde B6 (T17, §3.5) y sale del catalogo de
    /conversaciones/desenlaces. No hay valor por defecto a proposito: uno
    --'otro', el mas probable-- convertiria la columna en ruido, y la columna
    existe justo para poder contar en que terminan los casos.
    """
    cuerpo = request.get_json(force=True, silent=True) or {}
    tenant = cuerpo.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el campo 'tenant'"}), 400
    try:
        autor, autor_id, _ = _autor_y_clave(cuerpo)
    except persistencia.AutorInvalido as e:
        return jsonify({"error": f"Autor invalido: {mensaje_publico(e, 'datos de autor incompletos')}"}), 400

    try:
        r = transiciones.resolver(tenant, id_conversacion, operador_id=autor_id,
                                  operador_nombre=autor,
                                  desenlace=(cuerpo.get("desenlace") or "").strip(),
                                  nota=(cuerpo.get("nota") or "").strip() or None,
                                  config=_config_de(tenant),
                                  clave=(cuerpo.get("clave_operacion") or "").strip() or None)
    except ValueError as e:
        # Desenlace ausente, fuera del catalogo o nota demasiado larga. Es un
        # error del pedido, no una falla: 400 y el motivo, para que la pantalla
        # pueda decirlo en vez de mostrar "no se pudo guardar".
        return jsonify({"error": mensaje_publico(e, "desenlace invalido")}), 400
    except Exception as e:
        registrar("conversaciones", "fallo al resolver", error=e)
        return jsonify({"error": "No se pudo guardar."}), 500

    if r.motivo == "no_existe":
        return jsonify({"error": f"La conversacion '{id_conversacion}' no existe."}), 404

    # La clave de _sesiones lleva el canal: sin el, resolver un hilo del
    # simulador descartaba tambien la sesion real del mismo telefono.
    if r.datos.get("usuario_externo"):
        _sesiones.pop(canales.clave_sesion_de_fila(
            tenant, r.datos.get("canal"), r.datos["usuario_externo"]), None)
    return jsonify({"resuelta": True})


@app.delete("/conversaciones/<id_conversacion>")
def conversaciones_borrar(id_conversacion):
    """
    SOLO PARA PRUEBAS -- borra la conversacion entera (mensajes, tool_calls
    y adjuntos en cascada, ver persistencia.borrar_conversacion) y limpia
    el estado en memoria de esa sesion, para que la proxima vez que ese
    numero le escriba al bot arranque de cero: sin eso, aunque la base
    quede vacia, el proceso seguiria recordando el rol activo, si ya
    escalo, y el historial de la conversacion borrada.

    SOLO CANALES QUE NO SON REALES (12/11/2026, auditoria del menu §2).
    Nacio para el boton "Reiniciar (prueba)" del entrenamiento por WhatsApp
    real, que ya no existe (se fue en 1.4B); quedo abierto a cualquier
    conversacion de la empresa, con solo el tenant como guarda. Borrar datos
    de un cliente es CRITICO (PRD §2) y ademas se saltea 'conservar'. Ahora
    una conversacion de un canal real (canal.REALES) responde 403 y no se
    toca; las del simulador y las de la API se siguen borrando. Que el
    proxy lo limite a ADMIN no reemplaza esto: la guarda esta en el delete.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400

    try:
        borrada = persistencia.borrar_conversacion(
            tenant, id_conversacion, canales_permitidos=canales.ATENDIBLES_POR_CHAT)
    except Exception as e:
        registrar("conversaciones", "fallo al borrar", error=e)
        return jsonify({"error": "No se pudo borrar."}), 500

    if not borrada:
        return jsonify({"error": f"La conversacion '{id_conversacion}' no existe."}), 404
    if borrada.get("borrada") is not True:
        registrar("conversaciones", "se rechazo borrar una conversacion de canal real",
                  conversation_id=id_interno(id_conversacion))
        return jsonify({"error": "Solo se pueden borrar conversaciones de prueba: las de "
                                 "un canal real son datos de un cliente.",
                        "codigo": "canal_real"}), 403

    _sesiones.pop(canales.clave_sesion_de_fila(
        tenant, borrada.get("canal"), borrada["usuario_externo"]), None)
    return "", 204


@app.get("/conversaciones/<id_conversacion>/media")
def conversaciones_media(id_conversacion):
    """Que adjuntos tiene una conversacion, SIN los bytes -- la bandeja pide
    cada archivo aparte por su id."""
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        return jsonify({"media": persistencia.media_de(tenant, id_conversacion)})
    except Exception as e:
        registrar("media", "fallo al listar", error=e)
        return jsonify({"error": "No se pudieron leer los adjuntos."}), 500


@app.get("/media/<id_media>")
def media_archivo(id_media):
    """
    El archivo en si. Sale con los bytes crudos y su mime, para que la interfaz
    lo use directo en un <img> sin pasarlo por base64.

    El aislamiento por empresa lo hace la politica de la base, no un if: pedir
    el id de otra empresa devuelve 404 porque la fila sencillamente no se ve.
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        encontrado = persistencia.media_bytes(tenant, id_media)
    except Exception as e:
        registrar("media", "fallo al leer", id_media=id_interno(id_media), error=e)
        return jsonify({"error": "No se pudo leer el archivo."}), 500

    if not encontrado:
        return jsonify({"error": "No existe."}), 404

    contenido, mime = encontrado
    # Cache larga: el contenido de un id nunca cambia (se inserta una vez y se
    # borra por antiguedad), asi que revalidar seria trafico puro.
    return contenido, 200, {"Content-Type": mime,
                            "Cache-Control": "private, max-age=86400"}


@app.get("/informes/<media_id>")
def informe_archivo(media_id):
    """
    Un archivo GENERADO por el motor (nucleo/herramientas/informes.py), no
    recibido de WhatsApp -- por eso no comparte ruta con /media/<id_media>.

    Esa otra ruta busca por 'id' (la clave primaria de asistente.media,
    generada por Postgres). Esta busca por 'media_id' (el UUID que el codigo
    elige ANTES de insertar la fila, para poder mencionarlo en la respuesta
    del modelo desde motor.responder() -- que corre antes de que 'id' exista.
    Ver persistencia.media_bytes_por_media_id().
    """
    tenant = request.args.get("tenant")
    if not tenant:
        return jsonify({"error": "Falta el parametro 'tenant'."}), 400
    try:
        encontrado = persistencia.media_bytes_por_media_id(tenant, media_id)
    except Exception as e:
        registrar("informes", "fallo al leer", media_id=id_interno(media_id), error=e)
        return jsonify({"error": "No se pudo leer el archivo."}), 500

    if not encontrado:
        return jsonify({"error": "No existe."}), 404

    contenido, mime = encontrado
    return contenido, 200, {"Content-Type": mime,
                            "Cache-Control": "private, max-age=86400"}


@app.post("/mantenimiento/<tenant>/purgar")
def mantenimiento_purgar(tenant):
    """
    Aplica la retencion declarada por la empresa: borra lo vencido.

    Vive en el motor y no en el CRM por una razon concreta, y hay una leccion
    ajena que la respalda: la purga de notificaciones del CRM estuvo borrando
    CERO filas todas las noches durante meses, porque un worker de Celery no
    pasa por el middleware que fija el contexto de aislamiento, y la politica
    filtra contra un valor vacio que no coincide con nada. Nunca fallo; solo no
    hizo nada, y no lo registraba.

    Aca eso no puede pasar: db.sesion() fija la empresa en cada operacion --
    es la misma funcion que usa el resto del motor, no una ruta especial.

    NO va bajo /canales/whatsapp: ese prefijo es el que se expone a internet.
    Esto lo llama una tarea programada por la red interna.
    """
    try:
        config = _config_de(tenant)
    except FileNotFoundError:
        return jsonify({"error": f"El tenant '{tenant}' no existe."}), 404

    dias_media = config.limites.retencion_multimedia_dias
    dias_conv = config.limites.retencion_conversaciones_dias

    salida = {"retencion_multimedia_dias": dias_media,
              "retencion_conversaciones_dias": dias_conv}
    try:
        # Multimedia primero: tiene el plazo mas corto, y borrarla antes deja
        # menos trabajo en cascada al borrar conversaciones.
        salida["media_borrada"] = persistencia.purgar_media(tenant, dias_media)
        salida["conversaciones_borradas"] = persistencia.purgar_conversaciones(
            tenant, dias_conv)
    except Exception as e:
        registrar("mantenimiento", "fallo la purga", tenant=tenant, error=e)
        return jsonify({"error": "No se pudo completar la purga."}), 500

    registrar("mantenimiento", "purga", tenant=tenant,
              archivos_borrados=salida["media_borrada"], dias_media=dias_media,
              conversaciones_borradas=salida["conversaciones_borradas"], dias_conversaciones=dias_conv)
    return jsonify(salida)


@app.get("/salud")
def salud():
    """Que el motor respira, Y QUE CODIGO ES EL QUE RESPIRA.

    `codigo` es una huella del contenido de `nucleo/` tal como esta en esta
    imagen. Para saber si un arbol es el que esta corriendo:

        py -3.13 -m nucleo.observabilidad.version     <- en el arbol
        curl https://<motor>/salud                    <- en el que vive

    Iguales: es ese codigo. Distintas: no lo es. No hay tercer resultado, y
    no depende de que la plataforma de despliegue pase ninguna etiqueta --
    el motivo largo esta en `nucleo/observabilidad/version.py`.

    SIGUE SIN AUTENTICACION, y la huella no la pide: es un numero derivado de
    codigo que ya es visible para quien tiene el repositorio, no dice que
    version del software es ni que vulnerabilidades tendria, y sin ella esta
    ruta no contesta la unica pregunta por la que alguien la llama despues de
    un despliegue.
    """
    from nucleo.observabilidad import version
    return jsonify({"estado": "ok", "codigo": version.huella()})


if __name__ == "__main__":
    # Solo el servidor. El reloj de tareas periodicas se mudo a su propio
    # proceso -- 'python -m nucleo.reloj', servicio 'motor-reloj' del compose.
    #
    # Aca vivia como un hilo arrancado desde este mismo bloque, y en produccion
    # NUNCA corrio: el compose levanta el motor con gunicorn, que IMPORTA este
    # modulo en vez de ejecutarlo, asi que '__main__' no pasa nunca. Colgar un
    # trabajo periodico del arranque del servidor web lo deja atado a COMO se
    # arranque el servidor web, y eso cambio sin que nadie lo notara.
    puerto = int(os.environ.get("PUERTO_API", "5000"))
    app.run(host="0.0.0.0", port=puerto)
