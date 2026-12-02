# -*- coding: utf-8 -*-
"""
================================================================================
 MOTOR  -  el "coordinador": lee la config del tenant y ejecuta la conversacion
================================================================================

Por que existe
--------------
No habia ningun codigo que EJECUTARA lo que 'nucleo/config/schema.py' valida.
'soporte_wisphub.py' funciona, pero con sus propios diccionarios AREAS/
HERRAMIENTAS hardcodeados a mano -- no lee 'tenants/*.yaml'. Este modulo es
el primer motor que sí lo hace: recibe un TenantConfig ya cargado y un
nombre de rol, y arma todo lo demas (que herramientas, que prompt, que
modelo) desde ahi.

Por que no hace falta un framework multiagente aparte
-------------------------------------------------------
El prompt y el catalogo de herramientas ya varian por rol (Rol.descripcion,
Rol.puede_consultar). Eso ES la especializacion que un framework tipo CrewAI
daria con mas codigo encima: un "coordinador + subagentes" no es mas que
"un modelo, un prompt y un catalogo de tools distintos segun quien pregunta"
-- que es exactamente lo que este 'responder()' hace.

Alcance de esta version (ver plan)
-----------------------------------
- Solo el tipo de herramienta 'http' tiene ejecutor. Los demas levantan
  NotImplementedError explicito -- fallar ruidoso, no en silencio.
- Solo herramientas SIN argumentos libres del modelo (todo lo que necesitan
  viene de 'Herramienta.inyectar_sesion'). Un catalogo con argumentos que el
  modelo deba proponer necesita un campo de esquema que todavia no existe.
- La verificacion de identidad es por ROL (nivel maximo declarado), no por
  herramienta individual -- ver nucleo/seguridad/verificacion.py.
- No hay mecanismo de confirmacion humana asincrona para escrituras.
  'requiere_confirmacion' se valida en schema.py pero no se aplica aca --
  la unica escritura de 'cliente_final' hoy ('reiniciar_ont') usa en su
  lugar 'Herramienta.exige_previas' (precondiciones en codigo, fail-closed,
  ver _previas_no_cumplidas mas abajo), por decision explicita: reiniciar
  un equipo no necesita aprobacion humana si el diagnostico previo ya
  favorece hacerlo.
================================================================================
"""

from __future__ import annotations

import json
import re
import time
import uuid
from datetime import datetime, timedelta

from nucleo.config.schema import _sin_tildes
from nucleo.modelo import nota_vision
from nucleo.herramientas import agregado as ejecutor_agregado
from nucleo.herramientas import http as ejecutor_http
from nucleo.herramientas import incidentes as ejecutor_incidentes
from nucleo.herramientas import diagnostico_servicio as ejecutor_diagnostico
from nucleo.herramientas import cuenta as ejecutor_cuenta
from nucleo.herramientas import horario as ejecutor_horario
from nucleo.herramientas import flota as ejecutor_flota
from nucleo.herramientas import estabilidad as ejecutor_estabilidad
from nucleo.herramientas import wifi as ejecutor_wifi
from nucleo.herramientas import pagos as ejecutor_pagos
from nucleo.herramientas import informes
from nucleo.modelo import cliente
from nucleo.modelo import tuteo
from nucleo.seguimiento import resumen as resumen_previo
from nucleo.relevo import autorizacion as autorizacion_relevo
from nucleo.persistencia import db as persistencia
from nucleo.canales import avisos
from nucleo.habilidades import catalogo as catalogo_habilidades
from nucleo.observabilidad import consumo
from nucleo.recuperacion.prompt import construir_system
from nucleo.recuperacion.busqueda import (recuperar, bloque_de_contexto,
                                          registrar_sin_resultados)
from nucleo.seguridad import aprobacion as aprobaciones
from nucleo.seguridad import frontera
from nucleo.seguridad import idempotencia
from nucleo.seguridad import interruptor
from nucleo.seguridad import listas_blancas
from nucleo.seguridad import redaccion
from nucleo.seguridad import salida as guardia_salida
from nucleo.seguridad import techo as techos
from nucleo.seguridad.verificacion import Sesion, nivel_requerido, es_factor_de_posesion
from nucleo.observabilidad.registro import error_para_guardar, registrar


def _indice_patron(patron: str | None) -> int | None:
    """Cual patron interno se bloqueo, por su posicion: el patron mismo es un
    fragmento del prompt y no va al log."""
    try:
        return list(guardia_salida.PATRONES_INTERNOS).index(patron)
    except ValueError:
        return None


class ErrorMotor(Exception):
    pass


# Los codigos que NO vienen de ningun sistema externo: los produce un gate del
# motor frenando al modelo. Son lo contrario de un fallo -- son la proteccion
# funcionando -- y por eso viajan a la traza marcados como bloqueo y no como
# error (ver supabase/202609061400_bloqueos_en_traza.sql).
#
# La lista vive aca, junto a los 'codigo_error =' que la producen, para que
# quien agregue un gate la vea. Repetirla en la pantalla o en una consulta
# seria mantener la misma verdad en dos lugares.
CODIGOS_DE_BLOQUEO = frozenset({
    "IDENTIDAD_NO_VERIFICADA",
    "IDENTIDAD_NO_RESUELTA",
    "DATO_DEL_EQUIPO_NO_CARGADO",
    "PRECONDICION_NO_CUMPLIDA",
    # Agregado el 24/09/2026, al estrenar el corredor de pruebas. El gate
    # existia desde el 22/09 (7eee595, 'una queja de lentitud ya no puede
    # reiniciarle el equipo a un cliente') y no estaba clasificado: viajaba a
    # la traza como ERROR, inflando la tasa de fallas con el codigo
    # funcionando. Es fail-closed en codigo, hermano de PRECONDICION_NO_CUMPLIDA.
    # La guarda lo venia diciendo en rojo y nadie la corria.
    "DECLARACION_NO_ALCANZA",
    "FALTA_HABLAR_CON_EL_CLIENTE",
    "HERRAMIENTA_DESCONOCIDA",
    "LIMITE_DE_CONVERSACION",
    "CAMBIO_DE_CONTROL",
    # F1.1 y F1.2 (15/09/2026). Los cinco son el codigo frenando una
    # ESCRITURA, no un tercero fallando: el interruptor de autonomia
    # tirado, o el registro de operaciones externas negandose a repetir
    # una mutacion. Ver nucleo/seguridad/interruptor.py e idempotencia.py.
    interruptor.CODIGO_BLOQUEO,
    idempotencia.EN_CURSO,
    idempotencia.CLAVE_REUTILIZADA,
    idempotencia.FALLIDA_PREVIA,
    idempotencia.SIN_REGISTRO,
    # Agregado el 19/09/2026. El registro contesto una decision que
    # idempotencia.py no conoce: ahora la rechaza en vez de ejecutar, y sin
    # este renglon el modelo lo leeria como un error de un tercero en vez de
    # como una guarda del codigo.
    idempotencia.DECISION_DESCONOCIDA,
    # Agregado el 17/09/2026 (paso 10.10). Antes ese caso --la tabla del
    # registro no existe-- ejecutaba la llamada externa, asi que no tenia codigo
    # de bloqueo que declarar. Ahora la rechaza, y sin este renglon el modelo lo
    # leeria como un error de un tercero en vez de como una guarda del codigo.
    idempotencia.CONTROL_AUSENTE,
    # Paso 10.14A: la frontera de acciones externas. Los tres son el codigo
    # frenando una escritura -- sin tenant valido, sin permiso, o con un
    # permiso de OTRA empresa. Ver nucleo/seguridad/frontera.py.
    frontera.SIN_TENANT,
    frontera.SIN_AUTORIZAR,
    frontera.TENANT_DISTINTO,
    # M06-A (21/09/2026): la puerta de las irreversibles. Una irreversible sin
    # la aprobacion atada a la accion, un permiso critico usado para otra
    # cosa, y las previas que ya no se cumplen al momento de aprobar.
    frontera.IRREVERSIBLE_SIN_APROBACION,
    frontera.PERMISO_DE_OTRA_ACCION,
    "PREVIAS_NO_VIGENTES_AL_APROBAR",
    "CONTEXTO_DE_APROBACION_INCOHERENTE",
    # M06-B (21/09/2026): el techo de autonomia. Todos fallan cerrado y
    # ninguno es un tercero fallando: el codigo no sabe, o sabe que no alcanza.
    "TECHO_AUTONOMIA_AUSENTE",
    "TECHO_AUTONOMIA_INVALIDO",
    "TECHO_AUTONOMIA_NO_LEGIBLE",
    "TECHO_AUTONOMIA_NO_INSTALADO",
    "TECHO_AUTONOMIA_DE_OTRO_TENANT",
    "TECHO_AUTONOMIA_INSUFICIENTE",
    "NIVEL_REQUERIDO_INVALIDO",
    frontera.APROBACION_REQUERIDA,
})


class _AccionCancelada(Exception):
    """Un efecto que escribe no empieza: una persona tomo la conversacion
    mientras el turno de la IA estaba en curso (D25)."""


def _cancelada_por_cambio_de_control(nombre: str) -> dict | None:
    """
    None si el efecto 'nombre' puede empezar. Si no, la salida que ve el modelo.
    Se pregunta JUSTO antes de iniciar el efecto -- despues de cualquier
    medicion previa, que tarda --, y nunca para una lectura.
    """
    if autorizacion_relevo.efecto_autorizado(nombre):
        return None
    return {"error": "CAMBIO_DE_CONTROL",
            "instruccion_interna": "Una persona del equipo tomo esta conversacion. "
                "No ejecutes ninguna accion ni la reintentes, y no le prometas "
                "nada al cliente: la persona sigue desde aca."}


class AutonomiaDetenida(Exception):
    """
    El interruptor de autonomia de esta empresa esta tirado (o no se pudo
    leer), asi que esta accion no se ejecuta.

    Es una EXCEPCION y no un valor de retorno por el mismo motivo que
    FaltaIdentidadEnSesion: ningun camino puede ignorarla por descuido. Y
    NO hereda de ErrorMotor a proposito -- ErrorMotor se traduce a un 400 en
    nucleo/canales/api.py, y esto no es una peticion mal hecha: es una
    proteccion que se activo con una peticion perfectamente valida.

    Los cuatro llamadores de _ejecutar_tool() que no son responder()
    (nucleo/seguimiento/agendamiento.py, nucleo/canales/api.py) la atrapan con
    su 'except Exception' de siempre y caen a su camino de fallo, que en los
    dos casos es el correcto: no se agenda la visita sola, y se sigue sin el
    dato externo.
    """

    def __init__(self, herramienta: str, veredicto):
        self.herramienta = herramienta
        self.veredicto = veredicto
        super().__init__(f"autonomia detenida ({veredicto.estado}): "
                         f"{veredicto.motivo}")


class OperacionNoEjecutada(Exception):
    """
    El registro de operaciones externas se nego a ejecutar esta mutacion: ya
    esta en curso en otro proceso, la clave se reuso con otros argumentos, o
    fallo antes y el reintento no esta autorizado.

    Que NO incluye: la repeticion de una operacion ya exitosa. Esa no es un
    bloqueo -- se devuelve lo que contesto el tercero la primera vez, que es
    exactamente el punto de la idempotencia.
    """

    def __init__(self, herramienta: str, resultado):
        self.herramienta = herramienta
        self.resultado = resultado
        super().__init__(f"{resultado.decision}: {resultado.motivo}")


class FaltaIdentidadEnSesion(ErrorMotor):
    """
    La sesion no tiene un campo que la herramienta declaro imprescindible.

    Es una EXCEPCION y no un valor de retorno para que ningun camino pueda
    ignorarla por descuido: lo que esta en juego es que una consulta salga sin
    el filtro que la acota a un cliente, y eso no devuelve un error -- devuelve
    a todos los demas. Ver 'inyectados_obligatorios' en schema.py.
    """

    def __init__(self, herramienta: str, faltantes: list[str]):
        self.herramienta = herramienta
        self.faltantes = faltantes
        super().__init__(
            f"'{herramienta}' necesita {faltantes} de la sesion verificada y "
            f"no lo tiene: la llamada no sale.")


# 'formato' que el modelo puede pedir en una herramienta 'agregado'
# exportable -> (funcion generadora, mime). Un solo lugar para agregar un
# formato nuevo (ver _esquema_openai, que arma el enum desde estas mismas
# claves) sin tocar la logica de ejecucion.
_GENERADORES_INFORME = {
    "excel": (informes.generar_excel, informes.MIME_XLSX),
    "pdf": (informes.generar_pdf, informes.MIME_PDF),
}


def herramientas_del_rol(config, rol_cfg):
    catalogo = {h.nombre: h for h in config.herramientas}
    return [catalogo[n] for n in rol_cfg.puede_consultar if n in catalogo]


def _esquema_openai(herramienta):
    if herramienta.confirma_identidad:
        # Segunda excepcion a "sin argumentos libres": no es un identificador,
        # es lo que el CLIENTE respondio (si/no) a la pregunta de confirmar
        # el nombre -- ver _ejecutar_confirmacion.
        return {
            "type": "function",
            "function": {
                "name": herramienta.nombre,
                "description": herramienta.descripcion,
                "parameters": {
                    "type": "object",
                    "properties": {
                        "confirma": {
                            "type": "boolean",
                            "description": "true si el cliente confirmo que el "
                                          "nombre es el suyo, false si dijo que no.",
                        }
                    },
                    "required": ["confirma"],
                },
            },
        }
    if herramienta.deriva_rol:
        # El modelo SI propone 'area', pero acotada al enum declarado en el
        # YAML (areas_destino) -- nunca un nombre de rol libre. La
        # coherencia global (schema.py) ya garantizo que cada uno de esos
        # nombres es un rol real, orientado_a=cliente_final.
        propiedades = {
            "area": {"type": "string", "enum": herramienta.areas_destino,
                     "description": "A que area pasar el resto de la conversacion."},
            #  CUANTA CONFIANZA TIENE EN ESA ELECCION  --  20/10/2026
            #
            #  POR QUE EXISTE, Y POR QUE ACA Y NO EN LA ESCALADA. El 20/10 se
            #  le dio a la decision de ESCALAR un campo de confianza, y al
            #  medirla contra el corpus de trampas aparecio que ese corpus
            #  etiqueta otra cosa: sus doce casos ambiguos listan AREAS en
            #  'veredicto.entre' --[facturacion, soporte_tecnico], [comercial,
            #  facturacion]...--. La duda no era "¿hace falta una persona?"
            #  sino "¿a que cola va esto?", y eso se decide ACA.
            #
            #  Ejemplos del corpus que el router no puede expresar hoy:
            #     "quiero cancelar"          baja el servicio, una solicitud, o un cobro
            #     "mandame el recibo"        falta el documento, o falta que le acrediten
            #     "buenas"                   todavia no dijo nada
            #
            #  Ante los tres el router elige un area y sigue, con total
            #  seguridad. Para un agente que rutea solo de madrugada, mandar
            #  un caso a la cola equivocada SIN DUDAR es el error
            #  confiado-y-equivocado que mas cuesta: nadie lo revisa despues,
            #  porque nada dijo que hubiera algo que revisar.
            #
            #  EL VOCABULARIO NO ES NUEVO: el mismo 'alta'/'media'/'baja' que
            #  ya usan 'confianza_del_grupo' (operaciones/paso_a_despacho.py)
            #  y la decision de escalar (seguimiento/escalamiento.py). Tres
            #  escalas distintas para la misma idea serian tres cosas que
            #  comparar a mano.
            #
            #  NO DECIDE NADA TODAVIA, a proposito: se declara y queda en la
            #  traza. Que alguien la lea para cambiar una conducta --no
            #  derivar, preguntar primero, avisar al supervisor-- es otro
            #  paso, y va en sombra. Mismo patron que el paso a Despacho.
            "confianza": {
                "type": "string",
                "enum": ["alta", "media", "baja"],
                "description": (
                    "Cuanta confianza tenes en el AREA que elegiste, no en el "
                    "resto de tu respuesta. 'baja' es una respuesta valida y "
                    "util: decila cuando el mensaje encaja en dos areas, "
                    "cuando todavia no dijo que necesita, o cuando elegiste "
                    "una por descarte. Preferir 'alta' cuando dudas no te hace "
                    "quedar mejor: hace que nadie revise una derivacion "
                    "equivocada."
                ),
            },
        }
        #  OBLIGATORIA, por lo mismo que en la escalada: un campo que el
        #  modelo puede omitir es un campo que omite, y entonces la ausencia
        #  se lee como "no tuvo dudas".
        requeridos = ["area", "confianza"]
        if herramienta.servicios_reportables:
            # 'no_lo_dijo' es la razon de ser de este argumento, no un relleno:
            # es lo que frena las acciones que interrumpen el servicio (ver
            # Herramienta.exige_turno_propio). Por eso se pide SIEMPRE y con
            # la consigna de no adivinar -- un 'internet' inventado sobre un
            # "me quede sin servicio" habilita un reinicio que quizas le corta
            # el unico servicio que le andaba.
            propiedades["servicio"] = {
                "type": "string",
                "enum": list(herramienta.servicios_reportables) + ["no_lo_dijo"],
                "description": "Que servicio dijo el CLIENTE que le falla, con "
                               "SUS palabras. Usa 'no_lo_dijo' si no lo "
                               "aclaro ('me quede sin servicio', 'no me "
                               "funciona', 'no tengo señal'): no lo deduzcas "
                               "ni elijas el mas probable.",
            }
            requeridos.append("servicio")
        return {
            "type": "function",
            "function": {
                "name": herramienta.nombre,
                "description": herramienta.descripcion,
                "parameters": {
                    "type": "object",
                    "properties": propiedades,
                    "required": requeridos,
                },
            },
        }
    if herramienta.sondea_api:
        # Cuarta excepcion a "sin argumentos libres" -- ver
        # Herramienta.sondea_api (schema.py) para el porque. 'auth_ref' es
        # el NOMBRE de un secreto ya guardado, nunca la clave: el modelo no
        # tiene forma de proponer un valor de credencial aca.
        return {
            "type": "function",
            "function": {
                "name": herramienta.nombre,
                "description": herramienta.descripcion,
                "parameters": {
                    "type": "object",
                    "properties": {
                        "url": {"type": "string",
                               "description": "URL completa (https) del endpoint a sondear."},
                        "auth_ref": {"type": "string",
                                    "description": "Nombre del secreto YA GUARDADO con la "
                                        "clave de esta API (no el valor). Si la API no "
                                        "necesita auth, omitir."},
                        "auth_header": {"type": "string",
                                       "description": "Nombre del header de auth. Por "
                                           "defecto 'Authorization'."},
                        "auth_esquema": {"type": "string",
                                        "description": "Prefijo antes de la clave en el "
                                            "header, ej. 'Bearer' o 'Api-Key'. Vacio si "
                                            "la API no usa prefijo."},
                        "params": {"type": "string",
                                  "description": "Query params a probar, como texto JSON. "
                                      "Ej: '{\"estado\": \"1\"}'. Omitir para la llamada base."},
                    },
                    "required": ["url"],
                },
            },
        }
    if herramienta.propone_herramienta:
        # Quinta excepcion. El modelo arma el borrador completo -- pero
        # NUNCA se activa solo con esto: queda 'pendiente' hasta que un
        # humano lo apruebe (ver Herramienta.propone_herramienta).
        return {
            "type": "function",
            "function": {
                "name": herramienta.nombre,
                "description": herramienta.descripcion,
                "parameters": {
                    "type": "object",
                    "properties": {
                        "descripcion_pedido": {"type": "string",
                            "description": "Lo que el ADMIN pidio conectar, en sus palabras."},
                        "sondeo": {"type": "string",
                            "description": "Texto JSON con la evidencia real del sondeo: "
                                "URL(s) probadas y lo que devolvieron. Para que quien "
                                "aprueba pueda auditar que se probo de verdad."},
                        "herramienta_propuesta": {"type": "string",
                            "description": "Texto JSON con el borrador de Herramienta "
                                "(mismos campos que nucleo/config/schema.py: nombre, "
                                "tipo, endpoint, filtros_verificados, etc.) armado a "
                                "partir de lo que el sondeo confirmo -- nunca de lo que "
                                "el ADMIN supone sin probarlo."},
                    },
                    "required": ["descripcion_pedido", "sondeo", "herramienta_propuesta"],
                },
            },
        }
    if herramienta.verifica_identidad:
        # Unica excepcion a "sin argumentos libres": el dato para verificar
        # (ej. cedula) lo tiene que dar el cliente, no puede venir de sesion.
        campo = herramienta.campo_busqueda
        return {
            "type": "function",
            "function": {
                "name": herramienta.nombre,
                "description": herramienta.descripcion,
                "parameters": {
                    "type": "object",
                    "properties": {
                        campo: {"type": "string",
                               "description": f"Dato que dio el cliente para "
                                              f"verificar su identidad ({campo})."}
                    },
                    "required": [campo],
                },
            },
        }
    def _con_declaracion(propiedades: dict, requeridos: list) -> tuple[dict, list]:
        """
        Agrega el argumento de 'exige_declaracion' al esquema que ve el modelo.

        Va en LAS DOS ramas de esta funcion --la de filtros y la de
        herramientas sin argumentos-- porque una accion que necesita esta
        guarda no tiene por que tener filtros: 'reiniciar_ont' no tiene
        ninguno, y era justamente la que la necesitaba.

        La lista que se le ofrece al modelo es 'valores', NO 'aceptados': si
        solo se le ofrecen las respuestas que habilitan la accion, elige la
        mas cercana y la guarda no mide nada. Ver la docstring de Declaracion.
        """
        d = herramienta.exige_declaracion
        if d is None:
            return propiedades, requeridos
        propiedades = {**propiedades, d.param: {
            "type": "string", "enum": list(d.valores),
            "description": d.pregunta or f"Declara {d.param}."}}
        return propiedades, [*requeridos, d.param]

    es_agregado = herramienta.tipo == "agregado"
    if herramienta.filtros_verificados or (es_agregado and (
            herramienta.agrupar_por or herramienta.periodo or herramienta.exportable)):
        # Reusa 'filtros_verificados' (ya existia para herramientas tipo
        # 'agregado') tambien para 'http': cada entrada YA fue confirmada
        # contra la API real con el metodo del valor imposible -- ofrecerla
        # como argumento es seguro porque no es un filtro cualquiera, es uno
        # verificado. El modelo nunca propone un query-param crudo: propone
        # una de estas claves, y el motor traduce.
        propiedades = {}
        for clave, filtro in herramienta.filtros_verificados.items():
            if filtro.tipo == "enum" and filtro.valores:
                propiedades[clave] = {"type": "string", "enum": list(filtro.valores),
                                      "description": f"Filtro por {clave}."}
            else:
                propiedades[clave] = {"type": "string", "description": f"Filtro por {clave}."}
        if es_agregado and herramienta.agrupar_por:
            propiedades["agrupar_por"] = {
                "type": "string", "enum": herramienta.agrupar_por,
                "description": "Si se quiere el desglose por este campo en "
                               "vez de un solo total."}
        if es_agregado and herramienta.periodo:
            propiedades["periodo"] = {
                "type": "string",
                "description": "Rango de fechas: 'AAAA-MM' o "
                               "'AAAA-MM-DD a AAAA-MM-DD'. Si se omite, se "
                               "usa el periodo por defecto de la API."}
        if es_agregado and herramienta.exportable:
            propiedades["formato"] = {
                "type": "string", "enum": ["texto", *_GENERADORES_INFORME],
                "description": "'excel' o 'pdf' SOLO si el usuario pidio "
                               "explicitamente un archivo/reporte descargable "
                               "(ej. 'mandame un excel', 'quiero el reporte en "
                               "pdf'). Si no especifico el tipo de archivo, "
                               "usa 'excel' por defecto. Si solo pregunto un "
                               "numero, usa 'texto' (o no lo indiques)."}
        propiedades, requeridos = _con_declaracion(
            propiedades, list(herramienta.requeridos))
        return {
            "type": "function",
            "function": {
                "name": herramienta.nombre,
                "description": herramienta.descripcion,
                "parameters": {"type": "object", "properties": propiedades,
                               "required": requeridos},
            },
        }
    # Ver "Alcance" arriba: el resto, sin argumentos libres por ahora -- salvo
    # el de 'exige_declaracion', que no es un argumento libre: es una lista
    # cerrada que el codigo valida despues.
    props_vacias, req_vacios = _con_declaracion({}, [])
    return {
        "type": "function",
        "function": {
            "name": herramienta.nombre,
            "description": herramienta.descripcion,
            "parameters": {"type": "object", "properties": props_vacias,
                           "required": req_vacios},
        },
    }


def _recuperar_campos_de_sesion(sesion, herramienta, crudo) -> None:
    """
    Rellena un campo persistible que la sesion perdio, leyendolo de la
    respuesta cruda de una herramienta que ya se llamo igual.

    Esos campos (Sesion.CAMPOS_PERSISTIBLES: el serial de la ONU, la interfaz)
    se capturan al verificar la identidad, y esa era la UNICA oportunidad. Una
    conversacion que sigue abierta pero cuya captura se perdio quedaba ciega
    para siempre: verificada, atendida con normalidad, y con todas las
    herramientas que dependen del serial fallando en silencio detras. El
    cliente recibia el protocolo alternativo -- "desconecta el router 30
    segundos" -- en vez del diagnostico y el reinicio remoto que si estaban a
    mano. Visto en produccion el 15/08/2026, en las conversaciones que ya
    estaban abiertas cuando se agrego la persistencia (migracion 17) y que por
    eso nunca llegaron a guardar nada.

    Solo se lee de herramientas cuyo DESTINATARIO lo eligio el motor
    ('inyectar_sesion' no vacio: el id sale de la sesion verificada, nunca de
    un argumento del modelo). Si no, bastaria que el modelo consultara a otro
    cliente -- por inyeccion de prompt o por un rol interno que si puede
    hacerlo -- para que la sesion se quedara con el serial ajeno y el siguiente
    reinicio remoto cayera sobre la casa equivocada.

    Solo rellena lo que falta: nunca pisa un valor que la sesion ya tiene.
    """
    if sesion is None or not sesion.verificado or not herramienta.inyectar_sesion:
        return
    faltan = [c for c in Sesion.CAMPOS_PERSISTIBLES if not getattr(sesion, c, None)]
    if not faltan:
        return
    for campo in faltan:
        valor = _buscar_campo(crudo, campo)
        if valor:
            setattr(sesion, campo, valor)
            registrar("sesion", "campo recuperado de una herramienta (se habia perdido; la "
                                "conversacion vuelve a tener diagnostico)",
                      campo=campo, herramienta=herramienta.nombre)


def _el_numero_es_del_cliente(autenticacion, identificador_canal, fila: dict) -> bool:
    """Si el numero desde el que escribe esta entre los telefonos que el ISP
    tiene cargados para ESE cliente. Es el factor de POSESION que declara
    `Autenticacion` (98,7 % de los clientes tiene un movil cargado; solo el
    0,4 % de los numeros apunta a mas de un cliente).

    Compara en la forma de WhatsApp (indicativo + movil), con la misma
    extraccion que usan los avisos (`destino.numeros_whatsapp`): el campo del
    ISP trae varios numeros en uno en el 55 % de los casos. Sin indicativo o
    sin patron declarados no se puede comparar, y la respuesta es False: se
    sigue por el camino de siempre."""
    from types import SimpleNamespace

    from nucleo.seguimiento import destino

    propio = str(identificador_canal or "").strip().lstrip("+")
    if not autenticacion or not propio.isdigit():
        return False
    campo = getattr(autenticacion, "campo_identidad", None) or "telefono"
    del_isp = destino.numeros_whatsapp(SimpleNamespace(autenticacion=autenticacion),
                                       (fila or {}).get(campo))
    return propio in del_isp


def _ejecutar_verificacion(herramienta, sesion, argumentos_modelo: dict,
                           tenant: str | None = None, autenticacion=None) -> dict:
    """
    Ejecuta una herramienta 'verifica_identidad=True'. Nunca deja pasar el
    registro crudo del cliente hacia el modelo: solo actualiza 'sesion' y
    devuelve un resultado minimo para que el modelo redacte sobre ESO, nunca
    sobre el dato real.

    Encontrar UN cliente por el dato buscado NO alcanza para verificar --
    deja el candidato en 'pendiente' (Sesion.id_cliente_pendiente) y el
    nombre para que el modelo se lo lea al cliente y le pida confirmar.
    'verificado' sigue en False hasta que _ejecutar_confirmacion cierre el
    segundo paso; el nombre es el UNICO campo que se deja pasar a proposito,
    justamente para poder pedir esa confirmacion.
    """
    campo = herramienta.campo_busqueda
    valor = str((argumentos_modelo or {}).get(campo, "")).strip()
    if not valor:
        return {"verificado": False, "motivo": "no se recibio el dato a verificar"}

    crudo = ejecutor_http.ejecutar(herramienta, {campo: valor}, tenant)
    filas = crudo.get("results", []) if isinstance(crudo, dict) else crudo
    if not isinstance(filas, list):
        filas = []
    # Defensa: confirmar que el valor buscado de verdad aparece en el campo,
    # no confiar en que el filtro de la API hizo bien su trabajo (mismo
    # principio que el resto del proyecto: verificar, no asumir).
    filas = [f for f in filas if valor in str(f.get(campo) or "")]

    if not filas:
        if sesion is not None:
            sesion.verificado = False
            sesion.intentos_verificacion_fallidos += 1
        # Sin 'instruccion_interna' aca, el modelo improvisaba: a veces
        # insistia con el dato, a veces asumia un prospecto nuevo, a veces
        # inventaba una excusa de "problema del sistema" -- probado en vivo
        # el 19/08/2026, tres corridas, tres comportamientos distintos.
        # 'no encontrado' es genuinamente ambiguo -- puede ser un error de
        # tipeo (cliente real) o alguien que todavia no es cliente -- asi
        # que se le da UN reintento antes de asumir lo segundo.
        intentos = sesion.intentos_verificacion_fallidos if sesion else 1
        # La via de escape ("si en cualquier momento te dice que no es
        # cliente, deriva YA") aplica siempre, no solo despues de dos
        # intentos -- probado en vivo el 19/08/2026: alguien puede
        # autodeclararse "no soy cliente todavia" respondiendo al PRIMER
        # pedido de reintento, sin llegar nunca al segundo. Sin esto en el
        # intento 1, el modelo no tenia ninguna instruccion para ese caso y
        # volvia al reflejo viejo de "te paso con un colaborador humano" sin
        # llamar a ninguna herramienta.
        via_de_escape = (
            "Si en CUALQUIER momento la persona dice explicitamente que "
            "todavia no es cliente (aunque sea respondiendo a que le pediste "
            "reescribir el dato), no insistas mas con el dato -- LLAMA a "
            "derivar_a_area en ESE MISMO mensaje, hacia el area de la tabla "
            "de derivacion marcada como que NO requiere verificar identidad "
            "(si hay alguna). Nunca digas 'te paso con...' sin haber llamado "
            "la herramienta: eso deja a la persona esperando una derivacion "
            "que nunca ocurre.")
        if intentos <= 1:
            instruccion = (
                "No se encontro ningun cliente con ese dato. Puede ser un "
                "error al escribirlo -- pedile que lo confirme o lo vuelva "
                "a escribir. Todavia NO asumas que no es cliente vos mismo, "
                "esperá a que te lo diga. " + via_de_escape)
        else:
            # Version anterior (18-19/08/2026) preguntaba directo "¿ya sos
            # cliente o queres contratar?" -- tenia sentido cuando esta
            # herramienta solo la llamaba el router, sin saber de que se
            # trataba el pedido. Desde que la verificacion se movio a cada
            # especialista (19/08/2026, ver Rol.deriva_verificacion en
            # schema.py), quien llama a esta funcion YA SABE el tema (llego
            # aca porque el router entendio que era soporte, o facturacion):
            # asumir "capaz queres contratar" en ese contexto es un cambio
            # de tema que no viene a cuento -- a alguien reportando una
            # falla real de internet no se le pregunta si quiere contratar
            # solo porque escribio mal la cedula dos veces.
            instruccion = (
                "Van dos intentos sin encontrar coincidencia con lo que ya "
                "sabes que necesita. Decile que no lograste ubicar la "
                "cuenta con ese dato, y pedile un dato alternativo (otro "
                "numero de documento, o el nombre completo del titular) -- "
                "sin cambiar de tema ni asumir que dejo de ser cliente. Si "
                "con eso tampoco se resuelve, decile que vas a pasar el "
                "caso a un colaborador humano para que lo revise "
                "directamente. " + via_de_escape)
        return {"verificado": False, "motivo": "no encontrado",
               "instruccion_interna": instruccion}

    if len(filas) > 1:
        if sesion is not None:
            sesion.verificado = False
            sesion.candidatos = [str(f["id_servicio"]) for f in filas]
        return {"verificado": False, "motivo": "ambiguo",
               "instruccion_interna": "Hay mas de un cliente con ese dato. "
                   "Pidele otro dato adicional para desambiguar -- nunca "
                   "elijas vos cual es."}

    if sesion is not None:
        sesion.id_cliente_pendiente = str(filas[0]["id_servicio"])
        sesion.interfaz_lan_pendiente = filas[0].get("interfaz_lan") or None
        sesion.sn_onu_pendiente = filas[0].get("sn_onu") or None
        sesion.nombre_pendiente = filas[0].get("nombre") or None
        sesion.candidatos = []

        #  LA CEDULA Y EL NUMERO DEL CLIENTE: VERIFICADO EN UN PASO (01/12/2026).
        #  La cedula identifica pero NO autentica: es publica (factura,
        #  contrato). Hasta hoy el segundo paso era que el cliente dijera «si»
        #  al nombre que le leiamos -- una ida y vuelta mas, en 98 de cada 135
        #  conversaciones de soporte, y que solo prueba que la persona conoce
        #  el nombre del titular. Si el numero desde el que escribe es UNO DE
        #  LOS SUYOS en el ISP, ya hay posesion (Autenticacion): se cierra la
        #  verificacion sin preguntar. Si no coincide, sigue el camino de
        #  siempre -- leerle el nombre y pedirle que confirme.
        if _el_numero_es_del_cliente(autenticacion, sesion.identificador_canal, filas[0]):
            _ejecutar_confirmacion(sesion, {"confirma": True})
            registrar("identidad", "verificado con la cedula y el numero del cliente",
                      herramienta=herramienta.nombre)
            return {
                "verificado": True,
                "por_numero": True,
                # El nombre ya es de alguien verificado: es para hablarle por
                # su nombre, no para pedirle que lo confirme.
                "nombre_del_cliente": sesion.nombre,
                "instruccion_interna": "Verificacion CERRADA en este mismo paso: la "
                    "cedula corresponde a un unico cliente y el numero desde el que "
                    "escribe es uno de los suyos en el sistema. NO le leas el nombre "
                    "para confirmar ni le pidas ningun otro dato de identidad. "
                    "Saludalo por su nombre (nombre_del_cliente) en una frase breve, "
                    "y en el MISMO mensaje sigue de inmediato con el problema que te "
                    "habia contado, usando las herramientas que tengas para su rol. "
                    "Nunca digas que falta un paso ni escales a un humano por esto.",
            }
    return {
        "verificado": False,
        "nombre_a_confirmar": sesion.nombre_pendiente if sesion else None,
        "instruccion_interna": "Todavia NO esta verificado. Dile al cliente "
            "que el servicio figura a nombre de 'nombre_a_confirmar' y "
            "pidele que confirme si es el/ella. Nunca reveles ningun otro "
            "dato todavia. Cuando responda, llama a confirmar_identidad con "
            "confirma=true si dijo que si, confirma=false si dijo que no.",
    }


def _ejecutar_confirmacion(sesion, argumentos_modelo: dict) -> dict:
    """
    Cierra (o descarta) la verificacion en dos pasos que dejo pendiente
    _ejecutar_verificacion. Es el UNICO lugar que marca 'sesion.verificado
    = True' -- encontrar el candidato por cedula ya no alcanza por si solo.
    """
    if sesion is None or not sesion.id_cliente_pendiente:
        return {"error": "No hay ninguna verificacion pendiente de confirmar."}

    confirma = bool((argumentos_modelo or {}).get("confirma"))

    if not confirma:
        # Se descarta: puede ser una cedula mal tipeada que por coincidencia
        # matcheo a otra persona. Se limpia para que el cliente pueda
        # reintentar de cero, no queda a mitad de camino.
        sesion.id_cliente_pendiente = None
        sesion.nombre_pendiente = None
        sesion.interfaz_lan_pendiente = None
        sesion.sn_onu_pendiente = None
        return {"verificado": False, "motivo": "el cliente no confirmo el nombre",
               "instruccion_interna": "Pidele de nuevo el numero de cedula, "
                   "puede haber un error de tipeo."}

    sesion.verificado = True
    sesion.nivel = max(sesion.nivel, 1)
    sesion.id_cliente = sesion.id_cliente_pendiente
    sesion.nombre = sesion.nombre_pendiente
    sesion.interfaz_lan = sesion.interfaz_lan_pendiente
    sesion.sn_onu = sesion.sn_onu_pendiente
    sesion.id_cliente_pendiente = None
    sesion.nombre_pendiente = None
    sesion.interfaz_lan_pendiente = None
    sesion.sn_onu_pendiente = None
    # Reproducido en vivo (agosto 2026): sin esta instruccion, el modelo a
    # veces inventaba que "no tenia la herramienta para cerrar la
    # verificacion por este canal" y escalaba sin necesidad -- pese a que
    # 'verificado' ya es True en este mismo punto. Es la UNICA rama de este
    # archivo que dejaba al modelo sin instruccion_interna; el resto (arriba
    # y en _ejecutar_verificacion) ya la tiene. Se nombran las dos excusas
    # puntuales que aparecieron en produccion, no solo "ya estas verificado":
    # negarlas explicitamente es lo que evita que el modelo las repita.
    return {"verificado": True,
           "instruccion_interna": "Verificacion CERRADA en este mismo paso, "
               "sin nada pendiente: no existe ningun paso adicional, ni "
               "ninguna limitacion de este canal (WhatsApp u otro) que te "
               "impida seguir. Dile al cliente en una frase breve que ya "
               "quedo verificado, y en el MISMO mensaje sigue de inmediato "
               "con el problema que te habia contado antes de pedirle la "
               "cedula, usando las herramientas que tengas para su rol. "
               "Nunca digas que falta un paso, que el canal no lo permite, "
               "ni escales a un humano solo por este motivo."}


def _buscar_campo(dato, campo: str):
    """El valor de 'campo' dentro de la respuesta YA FILTRADA de una
    herramienta, sea cual sea la forma en que quedo.

    Existe porque esa forma NO es una sola. 'nucleo/seguridad/listas_blancas.py'
    normaliza una respuesta de lista a {'total': N, 'resultados': [...]}, y
    cada fila puede traer un campo distinto -- ping_cliente devuelve
    exactamente eso: [{'ping-1': {...}}, ..., {'ping-exitoso': '3 de 3'}].
    Buscar solo en el primer nivel encuentra 'total' y 'resultados', nunca
    'ping-exitoso'.

    Costo un bug real (agosto 2026): la precondicion de 'reiniciar_ont'
    nunca podia cumplirse, el modelo jamas lograba ofrecer el reinicio, y
    desde afuera se veia identico a "el modelo no quiere hacerlo" -- se
    perdio tiempo ajustando prompts antes de mirar la forma del dato.
    """
    if isinstance(dato, dict):
        if campo in dato:
            return dato[campo]
        for anidado in dato.values():
            if isinstance(anidado, (dict, list)):
                encontrado = _buscar_campo(anidado, campo)
                if encontrado is not None:
                    return encontrado
    elif isinstance(dato, list):
        for item in dato:
            encontrado = _buscar_campo(item, campo)
            if encontrado is not None:
                return encontrado
    return None


def _ejecutar_derivacion(herramienta, sesion, argumentos_modelo: dict, nombre_rol_actual: str) -> dict:
    """
    Pasa el resto de la conversacion a otro rol cliente_final (facturacion,
    soporte tecnico...). No llama a ninguna API: solo deja la decision en
    'sesion.rol_siguiente', que atender_turno() (nucleo/canales/api.py) lee
    despues de esta llamada para persistir 'rol_efectivo' con el rol nuevo.

    Verificacion de identidad: NO se repite. 'sesion' es la misma instancia
    para toda la conversacion, y el estado de verificado/id_cliente vive ahi
    independiente del rol -- el especialista la hereda automatica.

    'area' llega acotada por el enum del esquema (ver _esquema_openai), pero
    se revalida aca contra 'areas_destino' igual: el esquema es lo que el
    modelo VE, no una garantia de lo que puede llegar a mandar.
    """
    area = (argumentos_modelo or {}).get("area")
    if area not in herramienta.areas_destino:
        return {"error": f"'{area}' no es un area valida para derivar.",
               "instruccion_interna": f"Elige una de estas: "
                   f"{', '.join(herramienta.areas_destino)}."}

    if area == nombre_rol_actual:
        # Auto-derivacion: el modelo se confundio, no hace nada -- no tiene
        # sentido "derivar" a donde ya esta. Se le avisa para que no repita.
        return {"ok": True, "area": area,
               "instruccion_interna": "Ya estas atendiendo esta area, no "
                   "hace falta derivar. Sigue con la conversacion."}

    # Ida y vuelta entre dos areas. Impedir la auto-derivacion no alcanzaba:
    # soporte manda el caso a facturacion, facturacion se lo devuelve a
    # soporte, y el cliente no recibe una sola respuesta. Visto el 21/08/2026
    # con un suspendido -- derivar, mirar el servicio, derivar de vuelta, y
    # el turno agotandose hasta escalar por no tener salida.
    #
    # Fail-closed: un area que ya vio esta conversacion no la recibe otra vez.
    # Si de verdad no puede resolverla, el camino es escalar, no rebotar.
    if sesion is not None and area in getattr(sesion, "areas_visitadas", []):
        return {"error": "AREA_YA_INTERVINO",
               "instruccion_interna": f"'{area}' ya atendio esta conversacion "
                   "y te la paso a ti: devolversela la dejaria rebotando sin "
                   "que nadie le conteste al cliente. Resuelve lo que puedas "
                   "con tus herramientas y, si de verdad excede lo tuyo, "
                   "dilo y deja que el caso pase a una persona -- pero "
                   "contestale algo primero."}

    if sesion is not None:
        sesion.rol_siguiente = area
        # El area que deriva tambien queda marcada: es por donde ya paso.
        for quien in (nombre_rol_actual, area):
            if quien and quien not in sesion.areas_visitadas:
                sesion.areas_visitadas.append(quien)
        # Solo se pisa si vino algo: una segunda derivacion sin 'servicio'
        # (herramienta sin 'servicios_reportables') no puede borrar lo que
        # la primera ya habia establecido.
        if (argumentos_modelo or {}).get("servicio"):
            sesion.servicio_reportado = argumentos_modelo["servicio"]

    # El especialista atiende EN ESTE MISMO TURNO: responder() detecta
    # 'rol_siguiente' apenas termina esta tanda de llamadas, rearma el
    # catalogo con las herramientas del area nueva y sigue el bucle (ver el
    # bloque 'DERIVACION EN EL MISMO TURNO'). Por eso ya no se le pide un
    # cierre breve al modelo: el cliente no tiene que volver a escribir, y
    # avisarle del cambio de area seria contarle una plomeria interna que no
    # le sirve de nada.
    return {"ok": True, "area": area,
           "instruccion_interna": f"Listo, la atiende '{area}' -- que sigue "
               f"AHORA MISMO, en este mismo mensaje, con sus propias "
               f"herramientas. No le anuncies al cliente que lo derivaste ni "
               f"le pidas que espere: para el es la misma conversacion y la "
               f"respuesta le llega ya."}


def _con_obligatorios(texto: str, obligatorios: list[str]) -> str:
    """
    Agrega al final lo que el cliente TIENE que recibir y el modelo no escribio.

    Medido el 02/09/2026: en una de cada dos corridas el asistente registraba
    la solicitud y contestaba "listo, ya te llega el link del formulario"...
    sin el link. La herramienta habia funcionado y el link existia; el cliente
    se quedaba esperando algo que nunca iba a llegar. Es el peor final posible,
    porque todo el sistema hizo bien su trabajo y el resultado igual se perdio.

    Se agrega en vez de reescribir el mensaje: el texto del modelo ya dice lo
    que hay que decir, lo unico que falta es el dato. Pegarlo al final no
    contradice nada -- a diferencia de la escalada, donde el aviso SI puede
    contradecir la pregunta que el modelo acababa de hacer (ver api.py).
    """
    if not obligatorios:
        return texto
    faltan = [v for v in obligatorios if v and v not in (texto or "")]
    if not faltan:
        return texto
    return ((texto or "").rstrip() + "\n\n" + "\n".join(faltan)).strip()


def _nombres_parecidos(clave: str, nombres: list[str], cuantas: int = 4) -> list[str]:
    """
    Los nombres de una lista que se parecen a lo que escribio una persona.

    Se extrajo de '_localidades_parecidas' (abajo) cuando hizo falta lo mismo
    para la parrilla de canales: el problema es identico -- alguien escribe
    'discovery' y el catalogo dice 'DISCOVERY H&H', igual que escribe
    'centro' y el catalogo dice 'CENTRO DE SOLEDAD'. Una sola implementacion
    para que no se arreglen por separado.

    Dos pasadas, y la primera importa mas que la segunda: si lo que escribio
    esta CONTENIDO en un nombre del catalogo (o al reves), eso es una
    coincidencia mucho mas fuerte que un parecido de letras -- difflib
    puntua bajo esos casos por la diferencia de largo.

    Sin llamadas de red: la lista ya esta en memoria del turno.
    """
    import difflib

    # strip() ademas de _sin_tildes: esa funcion baja a minusculas y saca
    # tildes, pero NO recorta los bordes, y ' espn ' no encuentra 'ESPN'.
    clave = _sin_tildes(clave or "").strip()
    if not clave:
        return []
    contenidos = [n for n in nombres
                  if clave in _sin_tildes(n) or _sin_tildes(n) in clave]
    if len(contenidos) >= cuantas:
        return contenidos[:cuantas]
    # Se completa con parecidos de letras, sin repetir los que ya entraron.
    faltan = cuantas - len(contenidos)
    restantes = {_sin_tildes(n): n for n in nombres if n not in contenidos}
    cercanos = difflib.get_close_matches(clave, list(restantes), n=faltan, cutoff=0.72)
    return contenidos + [restantes[c] for c in cercanos]


def _localidades_parecidas(config, clave: str, cuantas: int = 4) -> list[str]:
    """
    Los nombres del catalogo que se parecen a lo que escribio el cliente.

    Existe porque cuando una localidad "no esta", casi nunca es que no haya
    cobertura: es que se escribio distinto. Ya paso con 'DOÑA MANUELA' /
    'DONA MANUELA', y con 128 localidades cargadas hay margen de sobra para
    equivocarse ('las flores' por 'LAS FLORES DEL NORTE').

    Dos pasadas, y la primera importa mas que la segunda: si lo que escribio
    esta CONTENIDO en un nombre del catalogo (o al reves), eso es una
    coincidencia mucho mas fuerte que un parecido de letras -- 'centro' contra
    'CENTRO DE SOLEDAD' es obvio para una persona y difflib lo puntua bajo por
    la diferencia de largo.

    Sin llamadas de red: el catalogo ya esta en memoria del turno.
    """
    return _nombres_parecidos(clave, [l.localidad for l in config.localidades], cuantas)


def _ejecutar_consulta_documentacion(config, nombre_rol: str,
                                     argumentos_modelo: dict) -> dict:
    """
    Los fragmentos del corpus que responden una pregunta, cuando el modelo los
    pide. Ver Herramienta.consulta_documentacion en schema.py para el porque.

    La pregunta que se vectoriza es la que ESCRIBE EL MODELO, no el mensaje
    crudo del cliente, y eso es una ventaja lateral del cambio: el modelo
    reformula "no navega" como "que hacer cuando un cliente no tiene conexion
    a internet", que es lo que se parece al texto de la guia. Los dos casos
    legitimos que hoy se pierden por umbral (0.343 y 0.349) son exactamente
    frases cortas y vagas de ese tipo.

    Devuelve los fragmentos crudos, no el bloque de texto armado: el bloque
    tiene formato de mensaje 'system' y esto entra por el canal 'tool', que ya
    trae su propia envoltura. Duplicar el encuadre le diria dos veces lo mismo
    con palabras distintas.

    Fuera del gate de identidad, igual que las otras internas: una guia de
    procedimientos no menciona a ningun cliente.
    """
    pregunta = str((argumentos_modelo or {}).get("pregunta", "")).strip()
    if not pregunta:
        return {"error": "FALTA_PREGUNTA",
                "instruccion_interna": "Indica que necesitas buscar en la "
                    "documentacion, con una frase completa."}

    try:
        fragmentos, mejor = recuperar(config, config.identidad.slug,
                                      nombre_rol, pregunta)
    except Exception as fallo:      # noqa: BLE001
        # Mismo criterio que la precarga que esto reemplaza: un fallo de
        # recuperacion no puede dejar al cliente sin turno. Antes se seguia
        # sin contexto; ahora se le dice al modelo, que es mejor -- puede
        # decidir consultar otra cosa en vez de creer que el corpus esta vacio.
        registrar("rag", "no se pudo consultar la documentacion", rol=nombre_rol, error=fallo)
        return {"error": "BUSQUEDA_NO_DISPONIBLE",
                "instruccion_interna": "No se pudo consultar la documentacion "
                    "en este momento. No inventes el contenido: segui con lo "
                    "que puedas resolver por otras vias, o decilo."}

    if not fragmentos:
        registrar_sin_resultados(config.identidad.slug, pregunta, nombre_rol, mejor)
        return {"encontrado": False,
                "instruccion_interna": "La documentacion de la empresa no "
                    "cubre eso. NO improvises un procedimiento ni completes "
                    "con lo que te parezca razonable: decilo, y ofrece pasar "
                    "el caso a un colaborador humano si hace falta."}

    citar_fuente = config.roles[nombre_rol].orientado_a != "cliente_final"
    return {"encontrado": True,
            "fragmentos": [
                {"documento": f.codigo, "titulo": f.titulo,
                 "contenido": f.contenido} if citar_fuente
                else {"contenido": f.contenido}
                for f in fragmentos],
            "instruccion_interna": "Esto es lo MAS PARECIDO que hay en la "
                "documentacion, no necesariamente la respuesta. Si no "
                "responde lo que te preguntaron, decilo en vez de forzarlo."}


def _ejecutar_carga_habilidad(config, nombre_rol: str,
                              argumentos_modelo: dict) -> dict:
    """
    Entrega los PASOS de un procedimiento de la empresa, si ese rol lo tiene.

    El indice (que existe y cuando usarlo) ya viaja en el prompt de cada
    turno; aca llega el cuerpo. Ver nucleo/habilidades/catalogo.py para el
    porque de la division.

    NO llama a ninguna API y no revela ningun dato de cliente -- un
    procedimiento no menciona a nadie. Por eso queda fuera del gate de
    identidad, igual que consultar_planes_venta: si pasara por el gate, un
    agente de cara al cliente no podria leer justamente el procedimiento que
    le explica como pedir la verificacion.

    El codigo que llega lo escribio el modelo, asi que puede no existir, o
    existir y ser de otro rol. Las dos cosas devuelven lo mismo a proposito:
    decirle "existe pero no es tuya" le contaria que hay un procedimiento que
    no puede ver. Y la instruccion de vuelta es explicita sobre que NO hacer
    -- sin eso, un modelo que pide un procedimiento y recibe un error tiende
    a inventarse los pasos, que es el problema que las habilidades vienen a
    resolver.
    """
    codigo = str((argumentos_modelo or {}).get("codigo", "")).strip()
    if not codigo:
        return {"error": "FALTA_CODIGO",
                "instruccion_interna": "Indica el codigo exacto del "
                    "procedimiento, tal como aparece en la lista."}

    habilidad = catalogo_habilidades.cargar(config.identidad.slug, nombre_rol, codigo)
    if habilidad is None:
        # Sin interpolar el codigo pedido, a proposito: asi la respuesta es
        # IDENTICA para "no existe" y para "existe pero no es de tu rol", y
        # esa igualdad se puede verificar (tests/test_habilidades.py). Con el
        # codigo adentro las dos respuestas difieren en algo -- no es una fuga,
        # porque el modelo mando ese codigo, pero vuelve la propiedad
        # imposible de comprobar, y una garantia que no se puede comprobar se
        # rompe sin que nadie se entere.
        return {"error": "HABILIDAD_DESCONOCIDA",
                "instruccion_interna": "No tienes ningun procedimiento con "
                    "ese codigo. Revisa la lista de procedimientos "
                    "disponibles y usa uno de esos codigos, o segui adelante "
                    "sin procedimiento. NO te inventes los pasos."}

    catalogo_habilidades.registrar_uso(config.identidad.slug, codigo, nombre_rol)
    return {"codigo": habilidad.codigo, "nombre": habilidad.nombre,
            "pasos": habilidad.pasos,
            "instruccion_interna": "Este es el procedimiento de la empresa "
                "para este caso. Seguilo al pie de la letra: es lo que la "
                "empresa decidio, no una sugerencia. Si un paso te pide un "
                "dato que no tienes, conseguilo con tus herramientas antes de "
                "seguir; si un paso te pide algo que no puedes hacer, decilo "
                "en vez de saltearlo."}


def _ejecutar_consulta_servicios_ofrecidos(config, argumentos_modelo=None) -> dict:
    """
    Que servicios vende la empresa. Lee TenantConfig.servicios_ofrecidos, sin
    red y sin datos de cliente.

    FAIL-CLOSED: la lista vacia NO se responde como "no vendemos nada" ni se
    deduce del resto de la config. Nace de una falla medida el 08/09/2026 --
    el rol de entrada afirmo tres veces "solo tenemos internet residencial y
    combos con television" sin tener de donde sacarlo. Acerto de casualidad
    (un ISP vende internet); el mismo prompt, en un tenant que venda VoIP,
    habria negado un servicio que si existe, con el mismo tono seguro.

    Con 'servicio' RESPONDE LA PREGUNTA, no solo devuelve la lista. Sin eso,
    alguien pedia telefonia fija y recibia "manejamos internet residencial y
    combos con television" -- todo cierto, y sin decir nunca que lo que pidio
    no existe. El cliente tiene que deducir el "no" de una lista donde su
    servicio no aparece, y a veces el modelo lo decia y a veces no (medido el
    08/09/2026, las dos formas en la misma tarde). El codigo compara, el
    modelo redacta (PRD 12.5): asi el "no" deja de depender de que el modelo
    se acuerde de mirar.
    """
    activos = [s for s in config.servicios_ofrecidos if s.activo]
    if not activos:
        return {
            "servicios": [],
            "instruccion_interna":
                "No hay servicios cargados en la configuracion de esta "
                "empresa. NO deduzcas cuales son ni los nombres a partir de "
                "otra cosa: decile al cliente que vas a confirmar esa "
                "informacion y escala. Afirmar un catalogo sin este dato ya "
                "produjo respuestas falsas.",
        }

    catalogo = [{"nombre": s.nombre, "descripcion": s.descripcion} for s in activos]
    pedido = str((argumentos_modelo or {}).get("servicio", "")).strip()
    if not pedido:
        return {"servicios": catalogo}

    clave = _sin_tildes(pedido).strip()
    coincide = [s["nombre"] for s in catalogo
                if clave in _sin_tildes(s["nombre"]) or _sin_tildes(s["nombre"]) in clave]
    if coincide:
        return {"servicios": catalogo, "consultado": pedido, "se_ofrece": True,
                "coincidencias": coincide}
    return {"servicios": catalogo, "consultado": pedido, "se_ofrece": False,
            "instruccion_interna":
                f"'{pedido}' NO esta entre los servicios de la empresa. DECISELO "
                "primero y con todas las letras -- que no lo ofrecemos-- y "
                "recien despues contale los que si hay. No alcanza con listar "
                "lo que tenemos y esperar que lo deduzca: pregunto por algo "
                "concreto y merece la respuesta a esa pregunta."}


def _ejecutar_consulta_guia_tv(config, argumentos_modelo: dict, sesion=None) -> dict:
    """
    Cual guia de sintonizacion corresponde. La eleccion es de CODIGO, no del
    modelo (PRD 12.5).

    POR QUE NO PUEDE DECIDIRLA EL MODELO
    Son cuatro reglas encadenadas, y equivocarse en cualquiera le entrega al
    cliente un procedimiento que no corresponde a su televisor:

      directo SIN marca                -> ninguna: PREGUNTAR la marca
      directo + marca con guia activa  -> esa guia          ('especifica')
      directo + marca sin guia propia  -> la general        ('general')
      tdt                              -> la unica de TDT   ('tdt')

    La primera no estaba, y costo un fallo en produccion el 10/09/2026: sin
    marca se devolvia la general, que existe para "esta marca no tiene guia
    propia" -- una conclusion a la que solo se llega DESPUES de preguntar.
    "Sin marca" y "marca sin guia" son estados distintos y hay que
    distinguirlos: el segundo es una respuesta, el primero es una pregunta
    sin hacer. Ver la guarda, mas abajo.

    Con TDT la marca SE IGNORA, y no es un atajo: en
    'fibra -> ONU -> CATV -> coaxial -> TDT -> HDMI', el coaxial ni siquiera
    llega al televisor. Quien sintoniza es la cajita, asi que la marca del TV
    no cambia el procedimiento -- por eso el schema no deja crear guias de TDT
    por marca (ver GuiaTV).

    LA COMPARACION ES NORMALIZADA. El cliente escribe 'samsung', 'SAMSUNG' o
    'Sansung'; la guia dice 'Samsung'. Se resuelve como ya se resuelven los
    canales y las localidades: sin tildes y en minusculas, y despues por
    parecido. Sin eso, una guia cargada quedaria invisible por una mayuscula.

    LO QUE NO DEVUELVE: 'observaciones'. Son notas para quien administra el
    catalogo ("confirmado con el tecnico", "solo modelos posteriores a 2019")
    y no tienen por que llegarle al cliente ni al modelo que redacta.
    """
    guias = [g for g in config.guias_tv if g.activa]
    pedido = argumentos_modelo or {}
    tipo = str(pedido.get("tipo_conexion", "") or "").strip().lower()
    marca = str(pedido.get("marca", "") or "").strip()

    if tipo not in ("directo", "tdt"):
        # Sin saber por donde entra la señal no hay guia que valga: la de TDT
        # y la de TV directo no se parecen en nada. Se pregunta, no se supone.
        return {
            "guia_encontrada": False,
            "instruccion_interna":
                "Todavia no sabes como esta conectado. Preguntale al cliente "
                "si el cable coaxial entra directo al televisor o si llega "
                "primero a una cajita, y volve a llamar con "
                "tipo_conexion='directo' o 'tdt'. "
                # MUCHA GENTE NO SABE CONTESTAR ESA PREGUNTA, y sin esto el
                # agente se queda repitiendola. La salida no es adivinar --
                # los dos procedimientos no se parecen en nada y el
                # equivocado lo manda a buscar opciones que su equipo no
                # tiene-- sino cambiarla por algo que se MIRA: por donde
                # entra el cable al televisor. Un HDMI viene de una cajita;
                # un coaxial enroscado va directo.
                "Si te dice que no sabe, no lo dejes ahi ni adivines: pedile "
                "que mire el cable que entra al televisor. Si termina en una "
                "ficha redonda que se enrosca, es 'directo'. Si es un HDMI "
                "plano que viene de un aparatito aparte, es 'tdt'.",
        }

    def _anotar(g, tipo_guia: str) -> None:
        """Deja constancia de lo resuelto, para la ficha del escalamiento."""
        if sesion is None:
            return
        resuelta = {
            "tipo_conexion": tipo,
            "marca": marca,
            "tipo_guia": tipo_guia,
            "url_video": g.url_video.strip(),
        }
        sesion.tv_guia = resuelta
        # Y ademas se ACUMULA. Una casa puede tener el TV nuevo con el coaxial
        # enroscado y el viejo detras de un TDT -- el manual de ventas lo da
        # por normal-- y ahi se consulta la guia dos veces. Guardando solo la
        # ultima, la ficha del escalamiento perdia la primera y quien iba a la
        # casa se encontraba con un televisor del que nadie le habia hablado.
        #
        # Se deduplica por conexion+marca: el modelo puede repetir la misma
        # consulta en un turno posterior, y esa es la MISMA conexion, no otra.
        if not any(v.get("tipo_conexion") == tipo and v.get("marca") == marca
                   for v in sesion.tv_guias):
            sesion.tv_guias.append(resuelta)

    def _sirve(g) -> dict:
        return {
            "guia_encontrada": True,
            "instrucciones": g.instrucciones,
            # Solo si esta cargado. El agente no puede inventar un enlace, y
            # una clave vacia lo invita a rellenarla.
            **({"url_video": g.url_video} if g.url_video.strip() else {}),
            "instruccion_interna":
                "Entregale las instrucciones TAL CUAL estan arriba: no las "
                "resumas, no las reescribas y no agregues pasos que no "
                "figuran. Quien las redacto sabe de que televisor habla. "
                # EL VIDEO SE MANDA, NO SE GUARDA.
                #
                # Sin esta linea el modelo lo dejaba afuera: medido el
                # 10/09/2026 apenas se cargaron los 17 videos, ninguno llego
                # al cliente en cuatro conversaciones seguidas. No es que los
                # ignorara a proposito -- el prompt le pide mensajes de una o
                # dos lineas, y al recortar, el enlace es lo primero que
                # sobra. Un video cargado que nunca se entrega es trabajo
                # tirado: para muchos clientes, ver el menu es mas facil que
                # leerlo.
                + ("Mandale tambien el enlace del video, completo y tal cual, "
                   "en su propia linea: le muestra el menu de SU marca. "
                   if g.url_video.strip() else "")
                + "Despues preguntale si aparecieron los canales.",
        }

    if tipo == "tdt":
        # La marca llega y se descarta a proposito -- ver el docstring.
        tdt = next((g for g in guias if g.tipo_conexion == "tdt"), None)
        if tdt:
            _anotar(tdt, "tdt")
            return {**_sirve(tdt), "tipo_guia": "tdt"}
        return _sin_guia("TDT")

    directas = [g for g in guias if g.tipo_conexion == "directo"]

    # CON EL COAXIAL DIRECTO, SIN MARCA NO HAY GUIA QUE ELEGIR.
    #
    # FALLO REAL DE PRODUCCION, 10/09/2026, primer dia con las guias cargadas.
    # El cliente confirmo que el coaxial entra directo al televisor; el agente
    # tenia que preguntar la marca y en vez de eso le entrego la guia general
    # con un "elige Antena, no Cable". La traza no deja lugar a dudas -- la
    # clave 'marca' ni siquiera viaja:
    #
    #     parametros: {"tipo_conexion": "...ecto"}
    #
    # La causa no era el modelo: era que ESTA funcion trataba "directo sin
    # marca" como una consulta valida. La general existe para "esta marca no
    # tiene guia propia", y a eso solo se llega DESPUES de preguntar. Sin
    # marca no hay tal conclusion: hay una pregunta sin hacer.
    #
    # Y como devolvia guia_encontrada=true, el candado daba la guia por
    # resuelta y no intervenia. Los tres sintomas reportados --no pregunto la
    # marca, entrego pasos, el candado no salto-- salian de esta sola rama.
    #
    # Es la misma forma que ya se usaba mas arriba para 'tipo_conexion'
    # ausente: no se inventa una respuesta, se dice que dato falta. 'marca'
    # llega ya recortada, asi que esto cubre ausente, vacia y solo espacios.
    if not marca:
        return {
            "guia_encontrada": False,
            "instruccion_interna":
                "Con el coaxial directo al televisor, la MARCA decide los "
                "pasos: no son iguales en un Samsung que en un LG. Todavia no "
                "la sabes. Preguntale que marca es su televisor y volve a "
                "llamar agregando 'marca'. No le des ningun paso mientras "
                "tanto -- los que tengas en la cabeza no son los de esta "
                "empresa.",
        }

    # De aca en adelante la marca EXISTE: la guarda de arriba ya devolvio.
    clave = _sin_tildes(marca).strip()
    con_marca = [g for g in directas if g.marca.strip()]
    exacta = next((g for g in con_marca
                   if _sin_tildes(g.marca).strip() == clave), None)
    if exacta is None:
        # Un parecido SI vale aca, al reves que en la parrilla de canales:
        # ahi 'wins sport +' contra 'Win Sports' son productos distintos y
        # confirmar uno por el otro le promete al cliente algo que no
        # contrato. Una marca de televisor mal escrita es la misma marca,
        # y darle la guia general por un tipeo es peor servicio sin
        # ninguna contrapartida.
        parecidas = _nombres_parecidos(marca, [g.marca for g in con_marca])
        if parecidas:
            exacta = next(g for g in con_marca if g.marca == parecidas[0])
    if exacta is not None:
        _anotar(exacta, "especifica")
        return {**_sirve(exacta), "tipo_guia": "especifica",
                "marca_resuelta": exacta.marca}

    general = next((g for g in directas if not g.marca.strip()), None)
    if general:
        if marca and sesion is not None and marca not in sesion.marcas_tv_sin_guia:
            # Queda anotada para que alguien pueda cargarle su guia. NO se
            # escribe aca: cuando esta herramienta corre todavia no existe el
            # 'conversation_id' con el que registrarla, asi que viaja en la
            # sesion y la drena nucleo/canales/api.py -- mismo motivo y mismo
            # patron que 'medios_pendientes'.
            #
            # Se guarda TAL CUAL la escribio el cliente ('Sansung', 'LG
            # smart'): quien despues cree la guia necesita ver como la nombra
            # la gente, no como deberia llamarse.
            sesion.marcas_tv_sin_guia.append(marca)
        _anotar(general, "general")
        return {**_sirve(general), "tipo_guia": "general",
                # Que la marca no tenga guia propia NO es un problema ni un
                # motivo para escalar: la general resuelve la mayoria. Se
                # avisa para dejar constancia, no para que el agente lo
                # mencione ni cambie de camino.
                **({"marca_sin_guia_propia": marca} if marca else {})}
    return _sin_guia("de TV directo")


def _sin_guia(cual: str) -> dict:
    """
    Fail-closed: sin guia cargada, el agente NO improvisa un procedimiento.

    Antes del catalogo, el paso a paso vivia en el prompt y el modelo siempre
    tenia algo que decir. Ahora la fuente es el catalogo, y si esta vacio la
    respuesta correcta es no saber -- inventar una ruta de menu que no existe
    manda al cliente a buscar una opcion que su televisor no tiene.
    """
    return {
        "guia_encontrada": False,
        "instruccion_interna":
            f"No hay guia {cual} cargada en la configuracion de esta empresa. "
            f"NO inventes pasos de sintonizacion ni rutas de menu: no tenes de "
            f"donde sacarlos. Segui con el diagnostico tecnico, y si con eso "
            f"no se resuelve, pasalo con un colaborador humano.",
    }


def _ejecutar_consulta_parrilla(config, argumentos_modelo: dict) -> dict:
    """
    Resuelve si un canal esta en la parrilla de TV. La parrilla es UNICA para
    todos los planes con television (decision de negocio, 08/09/2026), asi
    que la respuesta no depende del plan del cliente y no hace falta su
    identidad.

    EL CODIGO COMPARA, NO EL MODELO (PRD 12.5). El cliente escribe
    'discovery' y la parrilla dice 'DISCOVERY H&H': con comparacion exacta
    eso da "no lo tenemos", que es un NO falso sobre un canal que si esta.
    Se reusa '_nombres_parecidos' -- el mismo problema que ya tenian las
    localidades, resuelto una sola vez.

    Varias coincidencias no se resuelven aca: se devuelven todas para que el
    cliente elija ('discovery' puede ser tres canales distintos). Elegir por
    el seria adivinar cual quiso.

    Sin 'canal' devuelve la parrilla entera -- sirve para "que canales
    tienen".
    """
    nombres = [c.nombre for c in config.parrilla_canales]
    if not nombres:
        return {
            "parrilla_cargada": False,
            "instruccion_interna":
                "La parrilla de canales no esta cargada en la configuracion "
                "de esta empresa. NO inventes canales ni digas que un canal "
                "no esta: no tenes con que saberlo. Decile al cliente que vas "
                "a confirmar y escala.",
        }

    canal = str((argumentos_modelo or {}).get("canal", "")).strip()
    if not canal:
        return {"parrilla_cargada": True, "total": len(nombres), "canales": nombres}

    # UN PARECIDO NO ES UNA CONFIRMACION, y la diferencia entre las dos cosas
    # es un canal que el cliente va a buscar y no va a encontrar.
    #
    # Medido el 08/09/2026: alguien pregunto por "wins sport +" y la parrilla
    # solo trae "Win Sports". Son productos distintos -- el '+' es el premium--
    # y el asistente contesto "si, tenemos Win Sports". Iba a contratar
    # esperando algo que no esta incluido.
    #
    # Por eso se separan los dos tipos de coincidencia, en vez de mezclarlos
    # como hacia antes:
    #
    #   CONTENIDO  lo que escribio esta dentro del nombre real, o al reves
    #              ('discovery' -> 'DISCOVERY H&H'). Es el mismo canal escrito
    #              corto: se confirma.
    #   PARECIDO   solo se parecen las letras ('wins sport +' -> 'Win Sports').
    #              Puede ser otro producto: se PREGUNTA, nunca se confirma.
    clave = _sin_tildes(canal).strip()
    contenidos = [n for n in nombres
                  if clave in _sin_tildes(n) or _sin_tildes(n) in clave]

    if contenidos:
        return {"parrilla_cargada": True, "consultado": canal, "en_parrilla": True,
                "coincidencias": contenidos,
                "instruccion_interna":
                    "Respondele con el nombre EXACTO como figura arriba, no "
                    "como lo escribio el. Si hay mas de uno, mostraselos y que "
                    "elija cual buscaba -- no elijas vos."}

    parecidos = [n for n in _nombres_parecidos(canal, nombres) if n not in contenidos]
    if parecidos:
        return {"parrilla_cargada": True, "consultado": canal,
                # False a proposito: ESE canal no esta. Lo que hay es otro con
                # nombre parecido, y decir que si seria confirmar un producto
                # distinto del que preguntaron.
                "en_parrilla": False, "parecidos": parecidos,
                "instruccion_interna":
                    f"'{canal}' NO esta en la parrilla tal cual. Hay canales de "
                    "nombre parecido (arriba), pero pueden ser OTRO producto -- "
                    "un canal con '+', 'premium' o un numero al final suele ser "
                    "una senal aparte que se contrata distinto. NO le digas que "
                    "si. Decile que ese exacto no lo ves y preguntale si se "
                    "referia a alguno de los parecidos."}

    return {"parrilla_cargada": True, "consultado": canal, "en_parrilla": False,
            "instruccion_interna":
                "Ese canal no esta en la parrilla. Decilo tal cual, sin "
                "ofrecer otro plan: todos los planes con TV traen la misma "
                "parrilla, asi que no hay ninguno que si lo tenga."}


def _ejecutar_consulta_planes_venta(config, argumentos_modelo: dict) -> dict:
    """
    Resuelve cobertura Y planes en un solo paso, leyendo config.localidades
    (catalogo localidad -> zona(s) real(es), sincronizado bajo demanda --
    ver LocalidadZona en schema.py y nucleo/herramientas/localidades.py) y
    config.planes_venta (PlanVenta.zonas). NO llama a ninguna API: es la
    razon de ser de este cambio -- 'ventas' antes llamaba a contar_clientes
    en vivo por cada mensaje que mencionaba una localidad (1-2s de latencia
    de red por turno, ver incidente 20/08/2026, "doña manuela"). Ahora lee
    config, que ya esta en memoria del turno.

    Localidad no encontrada en el catalogo sincronizado (puede ser una zona
    nueva sin clientes todavia, o el nombre escrito distinto a como esta
    cargado) -> cobertura=False, con aviso de no negarla sin mas.

    Localidad encontrada pero ningun PlanVenta con una zona en comun (nadie
    curo un plan para esa zona todavia) -> cobertura=True, planes=[], con
    aviso de no inventar que no hay servicio.
    """
    localidad = str((argumentos_modelo or {}).get("localidad", "")).strip()
    clave = _sin_tildes(localidad)

    # UN MUNICIPIO NO ES UN BARRIO, aunque figure en el catalogo.
    #
    # 'localidad' es texto libre en WispHub y hay registros donde alguien
    # escribio el municipio ahi: 'SOLEDAD' figura como localidad con 1 cliente
    # y 'SABANAGRANDE' con 156. Consultarlos devolvia "hay cobertura", que es
    # verdad para el municipio entero y no dice NADA del barrio de quien
    # pregunta.
    #
    # Paso el 28/08/2026: el asistente le pregunto a un prospecto si su barrio
    # quedaba en Sabanagrande, el dijo "no, Soledad", y el asistente consulto
    # 'soledad' -- que respondio que si por ese unico registro. Le confirmo
    # cobertura en un barrio del que no sabemos nada.
    #
    # Los municipios salen de los datos (ZonaConteo.municipio, deducido por
    # mayoria en la sincronizacion), no de una lista fija: otro ISP opera en
    # otros.
    municipios_conocidos = {_sin_tildes(z.municipio)
                            for l in config.localidades for z in l.zonas
                            if z.municipio}
    if clave in municipios_conocidos:
        return {"cobertura": None, "planes": [], "es_un_municipio": localidad,
                "advertencia":
                    f"'{localidad}' es un MUNICIPIO, no un barrio. Que haya "
                    f"clientes ahi no dice nada del barrio de esta persona. "
                    f"Preguntale como se llama su barrio y volve a "
                    f"consultarme con ese nombre. No le confirmes cobertura "
                    f"todavia."}

    entrada = next(
        (l for l in config.localidades if _sin_tildes(l.localidad) == clave), None)

    if entrada is None:
        # Antes de mandar esto a una persona: lo mas probable NO es que no
        # haya cobertura, es que el nombre este escrito distinto. Ya paso con
        # 'DOÑA MANUELA' / 'DONA MANUELA'. Con el catalogo en memoria, buscar
        # los parecidos no cuesta ninguna llamada, y convierte un traspaso en
        # una pregunta que el cliente puede contestar.
        similares = _localidades_parecidas(config, clave)
        salida = {"cobertura": False, "planes": [], "similares": similares}
        salida["advertencia"] = (
            ("No encontre esa localidad con ese nombre exacto, pero hay "
             "parecidas: preguntale si es alguna de las de 'similares', con "
             "esos nombres. Si dice que si, volve a llamarme con el nombre "
             "que te confirme.")
            if similares else
            "No hay ningun cliente registrado en esa localidad todavia "
            "-- puede ser una zona nueva sin clientes, o que el nombre "
            "esta escrito distinto a como figura en el sistema. No "
            "digas que no hay cobertura: decile que vas a confirmar "
            "con un colaborador.")
        return salida

    zonas_localidad = {z.zona_id for z in entrada.zonas}
    coincidentes = [
        p.nombre_wisphub for p in config.planes_venta
        if not p.zonas or (zonas_localidad & set(p.zonas))
    ]
    # EN QUE MUNICIPIO, y no en que nodo. Un mismo nombre de barrio existe en
    # varios municipios ('CENTRO' esta en todos), y el catalogo se arma por
    # nombre de localidad, asi que hay que poder desambiguar.
    #
    # Se devuelve el MUNICIPIO y NO el nombre de la zona ('CORTE 30 - SERVIDOR
    # 1') porque el modelo se lo lee al cliente: el 28/08/2026 le pregunto a un
    # prospecto si su barrio quedaba en 'CORTE 30 - SERVIDOR 1'. Eso es un
    # nombre interno de un nodo de red. Lo que una persona puede contestar es
    # en que municipio vive.
    municipios = sorted({z.municipio for z in entrada.zonas if z.municipio})
    salida = {"cobertura": True, "n_clientes": entrada.n_clientes,
              "planes": coincidentes, "municipios": municipios}

    # UN SOLO CLIENTE NO ES EVIDENCIA DE COBERTURA. Medido el 28/08/2026: un
    # prospecto pregunto por "barrio centro" y el catalogo dijo que si, con un
    # unico cliente -- que resulto estar en el CENTRO de Sabanagrande, otro
    # municipio. Se le ofrecieron los planes de fibra de alla.
    #
    # No se convierte en "no hay cobertura", que seria el error caro (perder
    # una venta diciendole algo falso a quien iba a contratar). Se le pide al
    # modelo que confirme el municipio, que es lo que un vendedor haria.
    if (entrada.n_clientes or 0) <= 2:
        salida["confirmar_municipio"] = True
        donde = " o ".join(municipios) if municipios else "el municipio que tenemos registrado"
        salida["advertencia"] = (
            f"OJO: en esa localidad hay muy pocos clientes "
            f"({entrada.n_clientes}), y ese nombre de barrio existe en mas de "
            f"un municipio. Antes de darle planes o precios, preguntale si su "
            f"barrio queda en {donde}. Si te dice que NO, es otro barrio con "
            f"el mismo nombre: NO tenemos su cobertura confirmada, no le des "
            f"planes ni precios y decile que lo vas a confirmar con un "
            f"colaborador. Y NO vuelvas a consultar usando el nombre del "
            f"municipio como si fuera el barrio -- eso responde por otro "
            f"lugar distinto.")
    if not coincidentes:
        salida["advertencia"] = (
            "Hay cobertura en esa localidad pero todavia no hay ningun "
            "plan curado para su zona. No inventes que no hay servicio "
            "disponible -- decile que vas a confirmar los planes con un "
            "colaborador humano.")
    return salida


def _ejecutar_sondeo(argumentos_modelo: dict, tenant: str) -> dict:
    """
    Sondea una API EXTERNA que un ADMIN describio en el chat -- unico lugar
    del proyecto que llama a una URL no verificada de antemano. Ver
    Herramienta.sondea_api (schema.py) para el porque, y
    nucleo/herramientas/sondeo.py para el bloqueo de SSRF.

    'auth_ref' es el NOMBRE de un secreto ya guardado (nunca la clave): se
    resuelve aca, server-side, y no pasa por el modelo en ningun momento.
    """
    from nucleo.herramientas import sondeo as sondeo_seguro
    from nucleo.seguridad import secretos

    argumentos_modelo = argumentos_modelo or {}
    url = argumentos_modelo.get("url", "")
    if not url:
        return {"error": "Falta 'url'."}

    headers = {}
    auth_ref = argumentos_modelo.get("auth_ref")
    if auth_ref:
        clave = secretos.obtener(tenant, auth_ref)
        if clave is None:
            return {"error": f"No existe un secreto guardado llamado "
                             f"'{auth_ref}'. Pedile al ADMIN que lo guarde "
                             f"primero desde la pantalla de credenciales."}
        esquema = argumentos_modelo.get("auth_esquema", "")
        header_nombre = argumentos_modelo.get("auth_header") or "Authorization"
        headers[header_nombre] = f"{esquema} {clave}".strip()

    params = None
    params_texto = argumentos_modelo.get("params")
    if params_texto:
        try:
            params = json.loads(params_texto)
        except (TypeError, ValueError):
            return {"error": "'params' no es JSON valido."}

    try:
        return sondeo_seguro.sondear(url, headers, params)
    except sondeo_seguro.ErrorSondeo as e:
        return {"error": str(e)}


def _ejecutar_propuesta(argumentos_modelo: dict, tenant: str, propuesto_por: str) -> dict:
    """
    Guarda el borrador de Herramienta que el ADMIN armo junto con el
    asistente, DESPUES de sondear -- ver Herramienta.propone_herramienta.
    Nunca se activa sola: queda 'pendiente' en
    asistente.herramientas_propuestas hasta que una persona la apruebe
    (nucleo/canales/api.py::aprobar_propuesta), que recien ahi la valida
    contra el esquema completo (schema.py) y la escribe al catalogo real.
    """
    from nucleo.persistencia import db as persistencia

    argumentos_modelo = argumentos_modelo or {}
    descripcion_pedido = argumentos_modelo.get("descripcion_pedido", "")
    try:
        sondeo_dict = json.loads(argumentos_modelo.get("sondeo") or "{}")
        herramienta_dict = json.loads(argumentos_modelo.get("herramienta_propuesta") or "{}")
    except (TypeError, ValueError):
        return {"error": "'sondeo' o 'herramienta_propuesta' no son JSON valido."}

    if not herramienta_dict.get("nombre") or not herramienta_dict.get("tipo"):
        return {"error": "El borrador necesita al menos 'nombre' y 'tipo'."}
    #  Lo que arma el modelo en un chat NACE CRITICO, diga lo que diga el
    #  borrador: declarar algo no critico promueve sin evidencia, y eso lo
    #  decide la empresa en su catalogo, no una frase (auditoria, B1).
    herramienta_dict["critica"] = True

    id_propuesta = persistencia.guardar_herramienta_propuesta(
        tenant, descripcion_pedido, sondeo_dict, herramienta_dict, propuesto_por)
    return {"propuesta_id": id_propuesta, "estado": "pendiente",
           "instruccion_interna": "Decile al ADMIN que quedo guardada, "
               "pendiente de que alguien la apruebe desde la pantalla de "
               "configuracion -- no esta activa todavia, no lo prometas."}


def _resumen_de_accion(herramienta, argumentos: dict) -> str:
    """Texto legible para quien va a aprobar/rechazar una accion propuesta
    -- ver Herramienta.plantilla_resumen. Fallback generico si no hay
    plantilla o si le falta algun dato: nunca revienta el turno por esto,
    en el peor caso el resumen es menos lindo, no inexistente."""
    if herramienta.plantilla_resumen:
        try:
            return herramienta.plantilla_resumen.format(**argumentos)
        except (KeyError, IndexError):
            pass
    pares = ", ".join(f"{k}={v}" for k, v in argumentos.items())
    return f"{herramienta.nombre}({pares})"


def _resumen_para_el_modelo(herramienta, argumentos: dict) -> str:
    """
    El resumen de una accion propuesta, SIN lo que el modelo no puso.

    El resumen completo es para quien aprueba (ve el serial del equipo que se va
    a reiniciar) y se guarda tal cual. Al modelo le llega lo mismo en el resultado
    de la propuesta y lo repite al cliente: medido el 09/11/2026, dos mensajes en
    30 dias le dijeron al cliente "reinicio de tu equipo (HWTC...)". Ese resultado
    lo arma el motor, asi que no pasa por la lista blanca del rol ni por
    'nunca_revelar'.

    Se quitan los argumentos INYECTADOS desde la sesion (el serial, el id de
    servicio): el modelo nunca los vio ni los pidio, y si falta alguno la
    plantilla no se puede armar y queda el nombre de la accion, que alcanza para
    decir que se pidio.
    """
    visibles = {k: v for k, v in argumentos.items()
                if k not in (herramienta.inyectados_obligatorios or [])}
    if herramienta.plantilla_resumen:
        try:
            return herramienta.plantilla_resumen.format(**visibles)
        except (KeyError, IndexError):
            pass
    pares = ", ".join(f"{k}={v}" for k, v in visibles.items())
    nombre = herramienta.nombre.replace("_", " ")
    return f"{nombre} ({pares})" if pares else nombre


def _politica_de(config, tenant, herramienta, argumentos):
    """El veredicto de la politica declarada, o None si no declara ninguna.

    Vive aqui y no dentro de la propuesta para que se lea de un vistazo que
    una herramienta SIN politica no paga ningun costo: sin config o sin
    declaracion, no se importa nada y se sigue de largo.
    """
    if config is None or getattr(herramienta, "politica", None) is None:
        return None
    from nucleo.facturacion import politicas

    from nucleo.persistencia import db as persistencia

    return politicas.evaluar(config, tenant, herramienta, argumentos,
                             historial=getattr(persistencia,
                                               "ultima_promesa_registrada", None))


def _no_se_propone(herramienta, veredicto) -> dict:
    """Lo que recibe el modelo cuando la politica dice que no.

    Lleva el MOTIVO y el detalle: el colaborador que pregunto merece saber por
    que no procede --"tiene dos facturas pendientes"-- y no un "no se pudo".
    Y lleva la instruccion de NO reintentar: sin eso el modelo vuelve a
    proponer la misma accion en el turno siguiente y el colaborador ve el
    mismo rechazo tres veces.
    """
    from nucleo.facturacion import promesas

    codigo = ("POLITICA_NO_ELEGIBLE" if veredicto.resultado == promesas.NO_ELEGIBLE
              else "POLITICA_NO_SE_PUDO_COMPROBAR")
    return {
        "error": codigo,
        "motivo": veredicto.motivo,
        "instruccion_interna": (
            f"'{herramienta.nombre}' NO se propuso: {veredicto.detalle or veredicto.motivo}. "
            f"Decile eso a quien te lo pidio, con esas palabras, y NO vuelvas a "
            f"intentarlo en esta conversacion. Si insiste, que lo vea una "
            f"persona del area."),
    }
def _argumentos_de_ultima_llamada(historial: list[dict] | None,
                                  nombre: str) -> dict | None:
    """Con que argumentos pidio el modelo 'nombre' la ULTIMA vez en esta
    conversacion -- los mismos que decidieron la precondicion. None si nunca
    la pidio."""
    for msg in reversed(historial or []):
        if msg.get("role") != "assistant":
            continue
        for llamada in reversed(msg.get("tool_calls") or []):
            funcion = llamada.get("function") or {}
            if funcion.get("name") == nombre:
                args = funcion.get("arguments")
                if isinstance(args, str):
                    try:
                        args = json.loads(args or "{}")
                    except ValueError:
                        args = {}
                return dict(args or {})
    return None


def _contexto_de_revalidacion(config, herramienta, sesion,
                              historial: list[dict] | None) -> dict:
    """
    Lo MINIMO para volver a medir, al aprobar, lo que decidio la propuesta.

    Una accion irreversible se aprueba minutos u horas despues de proponerse,
    y sus precondiciones ('exige_previas') se cumplieron sobre el estado de
    ENTONCES. Para no ejecutar sobre una medicion vieja, la aprobacion las
    vuelve a correr -- y para eso hacen falta dos cosas que ya no estan:

      'sesion'  los identificadores tecnicos que inyectan la accion, sus
                previas y su verificacion (hoy sn_onu, id_cliente). No se
                nombran: se sacan de 'inyectar_sesion' de cada herramienta,
                asi que un tenant con otro vocabulario funciona igual.
      'previas' con que argumentos pidio el modelo cada previa la ultima vez.

    No guarda la ficha del cliente ni las respuestas: solo lo que hace falta
    para repetir la pregunta.
    """
    por_nombre = {h.nombre: h for h in (config.herramientas if config else [])}
    involucradas = [herramienta]
    for previa in herramienta.exige_previas:
        if previa.herramienta in por_nombre:
            involucradas.append(por_nombre[previa.herramienta])
    if herramienta.verificacion:
        for comprobacion in herramienta.verificacion.comprobaciones:
            if comprobacion.herramienta in por_nombre:
                involucradas.append(por_nombre[comprobacion.herramienta])
    atributos = sorted({attr for h in involucradas
                        for attr in (h.inyectar_sesion or {}).values()})
    datos_sesion = {a: getattr(sesion, a, None) for a in atributos}
    previas = {}
    for previa in herramienta.exige_previas:
        args = _argumentos_de_ultima_llamada(historial, previa.herramienta)
        if args is not None:
            previas[previa.herramienta] = args
    return {"sesion": datos_sesion, "previas": previas}


def _ejecutar_propuesta_de_accion(herramienta, sesion, argumentos_modelo: dict,
                                  tenant: str, rol: str, propuesto_por: str,
                                  *, config=None, historial: list[dict] | None = None,
                                  origen: str | None = None) -> dict:
    """
    Para una Herramienta con aprobacion_humana=True (nucleo/config/
    schema.py): resuelve los argumentos reales -- igual que _ejecutar_tool,
    mismo _resolver_argumentos() -- pero NUNCA llama a la API. Los deja
    'pendiente' en asistente.acciones_propuestas. La unica funcion que de
    verdad escribe es ejecutar_accion_aprobada(), llamada desde
    nucleo/canales/api.py solo despues de que una persona aprueba.

    Retomado el 18/08/2026 con un caso concreto (tickets de WispHub) --
    'requiere_confirmacion' sigue significando lo mismo que siempre
    (declarado, no aplicado): este es un mecanismo NUEVO y separado, no una
    reactivacion de ese campo. Ver el comentario de aprobacion_humana en
    schema.py.
    """
    from nucleo.persistencia import db as persistencia

    argumentos = _resolver_argumentos(herramienta, sesion, argumentos_modelo)

    # La politica, si la herramienta declara una. Corre ANTES de crear la
    # propuesta: el comentario de mas arriba en este archivo ya lo dice --no
    # tiene sentido proponer una accion que de entrada no se podria ejecutar--
    # y aqui hay una razon extra. Una propuesta que llega a la pantalla ya
    # viene con forma de algo aprobable, y quien la ve no tiene como saber que
    # las comprobaciones no corrieron. Proponer sin verificar es trasladarle a
    # una persona una decision que se le presenta como verificada.
    #
    # Aditivo e INERTE: sin 'politica' declarada devuelve None y todo sigue
    # igual, que es el caso de todas las herramientas de hoy menos las que lo
    # pidan explicitamente.
    veredicto = _politica_de(config, tenant, herramienta, argumentos)
    if veredicto is not None and not veredicto.elegible:
        return _no_se_propone(herramienta, veredicto)

    resumen = _resumen_de_accion(herramienta, argumentos)
    # Lo que ve el MODELO no lleva lo que se inyecto de la sesion (el serial del equipo).
    resumen_modelo = _resumen_para_el_modelo(herramienta, argumentos)
    extra = {}
    if herramienta.irreversible:
        #  M06-A: la aprobacion de una irreversible se ata a la accion EXACTA.
        #  La huella se calcula aca, sobre los argumentos resueltos -- los
        #  mismos que se guardan y los mismos que saldran --, y el origen es
        #  la solicitud que la pidio. Sin origen no se propone: una
        #  aprobacion que no dice de donde salio no se puede auditar.
        #
        #  M06-F: va DENTRO de la propuesta de B5 (misma fila, misma
        #  deduplicacion T12, mismo vinculo con la conversacion), no en una
        #  cola aparte. Lo unico que agrega son las tres columnas que el sello
        #  necesita al aprobar.
        extra = {
            "hash_argumentos": idempotencia.hash_de(argumentos),
            "origen": (origen or "").strip() or f"propuesta:{uuid.uuid4()}",
            "contexto": _contexto_de_revalidacion(config, herramienta, sesion,
                                                  historial),
        }
    accion_id, ya_existia = persistencia.guardar_accion_propuesta(
        tenant, herramienta.nombre, argumentos, resumen, rol, propuesto_por,
        **extra)
    if sesion is not None and not ya_existia:
        # Queda anotada para que api.py le ponga su conversation_id en cuanto
        # exista -- mismo patron que 'medios_pendientes' y las marcas de TV.
        sesion.acciones_por_vincular.append(
            {"accion_id": accion_id, "herramienta": herramienta.nombre})
    if ya_existia:
        # Habia una equivalente viva: el modelo recibe ESA y no una copia
        # (T12). Si recibiera una nueva, le hablaria al cliente de una accion
        # que nadie va a aprobar, mientras la que espera sigue sin resolverse.
        return {"accion_id": accion_id, "estado": "pendiente", "resumen": resumen_modelo,
                "ya_propuesta": True,
                "instruccion_interna": f"Esto YA estaba propuesto y sigue "
                    f"esperando aprobacion ({resumen_modelo}). No lo propongas otra "
                    f"vez ni digas que se hizo: decile a quien pregunta que ya "
                    f"quedo pedido y que todavia falta que alguien lo apruebe."}
    if _tiene_autonomia_ganada(tenant, herramienta, rol):
        #  PRD §2, Fase C: esta empresa le dio autonomia a la herramienta. Se
        #  ejecuta apenas termina el turno, por la misma cadena que una
        #  aprobacion, y si una guarda la frena vuelve a la cola de una
        #  persona. Por eso se dice "quedo pedido", nunca "ya se hizo".
        return {"accion_id": accion_id, "estado": "en_curso", "resumen": resumen_modelo,
                "instruccion_interna": f"Esta accion se ejecuta automaticamente "
                    f"apenas termines de responder, si las comprobaciones de "
                    f"seguridad lo permiten ({resumen_modelo}). Decile que ya quedo "
                    f"pedido y que en unos minutos se comprueba el resultado. NO "
                    f"digas que ya se hizo ni que funciono: eso lo confirma la "
                    f"verificacion."}
    return {"accion_id": accion_id, "estado": "pendiente", "resumen": resumen_modelo,
           "instruccion_interna": f"Decile a quien te pidio esto que la accion "
               f"quedo pendiente de aprobacion ({resumen_modelo}) -- todavia NO se "
               f"ejecuto, no confirmes que ya se hizo. Alguien tiene que "
               f"aprobarla desde la pantalla correspondiente."}


def _tiene_autonomia_ganada(tenant: str, herramienta, rol: str | None = None) -> bool:
    """Si la herramienta es autonoma en esta empresa AHORA (falla cerrado).
    Solo para decir la verdad en la respuesta: quien decide si se ejecuta es
    api._ejecutar_si_es_autonoma, y quien lo autoriza, frontera.critica."""
    if not (getattr(herramienta, "irreversible", False) and getattr(herramienta, "aprobacion_humana", False)):
        return False
    from nucleo.persistencia import autonomia_ganada as registro
    from nucleo.seguridad import autonomia_ganada

    return bool(autonomia_ganada.vigente(tenant, herramienta.nombre,
                                         leer=registro.vigente,
                                         config_herramienta=herramienta,
                                         rol=rol).get("autonoma"))


def ejecutar_accion_aprobada(config, accion: dict) -> tuple[dict, str | None]:
    """
    La UNICA funcion que ejecuta de verdad una escritura que paso por
    aprobacion_humana -- llamada desde nucleo/canales/api.py despues de que
    alguien aprueba. 'accion' es la fila de asistente.acciones_propuestas
    (ya con 'herramienta' y 'argumentos' resueltos de antes, guardados tal
    cual se iban a mandar).

    Devuelve (resultado, codigo_error) -- mismo patron que el resto del
    motor: codigo_error es None si salio bien. No reintenta ni interpreta
    el error, solo lo deja explicito para que quien aprobo sepa que paso.
    """
    herramienta = next((h for h in config.herramientas
                        if h.nombre == accion["herramienta"]), None)
    if herramienta is None:
        return {"error": f"La herramienta '{accion['herramienta']}' ya no "
                         f"existe en el catalogo."}, "HERRAMIENTA_DESCONOCIDA"
    # El interruptor de autonomia NO frena esto: un humano ya aprobo esta
    # accion concreta, asi que no es autonoma (ver interruptor.es_accion_autonoma).
    # La idempotencia SI aplica -- aprobar dos veces la misma propuesta, o
    # reintentar tras un timeout, no puede cobrar dos veces. El origen es el id
    # de la propuesta, que es estable por construccion: es la fila que el humano
    # aprobo.
    try:
        if herramienta.tipo == "http":
            def _llamar():
                return (ejecutor_http.ejecutar_asincrono(
                            herramienta, accion["argumentos"],
                            tenant=config.identidad.slug)
                        if herramienta.asincrona else
                        ejecutor_http.ejecutar(herramienta, accion["argumentos"],
                                               config.identidad.slug,
                                               config.variables_tenant))

            # LA PUERTA HUMANA de la frontera (paso 10.14A). No consulta el
            # interruptor --una persona decidio esta accion concreta-- pero
            # exige las dos cosas que la vuelven auditable: quien aprobo y
            # contra que fila se comprueba. El id de la propuesta es evidencia
            # estable por construccion: es la fila que el humano aprobo.
            propuesta = str(accion.get("id") or accion.get("accion_id") or "")
            with frontera.humana(
                    config.identidad.slug, herramienta.nombre,
                    actor=str(accion.get("aprobada_por")
                              or accion.get("revisado_por")
                              or accion.get("actor") or "").strip()
                          or "aprobacion_humana",
                    evidencia=propuesta or "(propuesta sin id)",
                    origen=f"accion_aprobada:{propuesta}"):
                r = idempotencia.ejecutar(
                    config.identidad.slug, herramienta.nombre,
                    accion["argumentos"],
                    f"accion_aprobada:{propuesta}", _llamar)
            if r.hubo_respuesta:
                return r.respuesta, None
            return ({"error": "Esta accion no se ejecuto: " + r.motivo},
                    r.codigo)
        return {"error": f"Tipo '{herramienta.tipo}' no soportado para "
                         f"ejecucion aprobada."}, "TIPO_NO_SOPORTADO"
    except frontera.AccionExternaNoAutorizada as e:
        #  La frontera freno la escritura (M06-A: por ejemplo, una
        #  irreversible que llego por este camino en vez de por
        #  ejecutar_accion_irreversible). Es un BLOQUEO del codigo, no un
        #  error de la API: se devuelve su codigo, que esta en
        #  CODIGOS_DE_BLOQUEO, y no el texto de la excepcion.
        return {"error": f"Esta accion no se ejecuto: {e.motivo}"}, e.codigo
    except Exception as e:
        #  EL CODIGO, NO EL TEXTO DEL PROVEEDOR: esto se guarda en
        #  `tool_calls.codigo_error`, que es auditoria (12/11/2026).
        return {"error": "La API no acepto la accion."}, error_para_guardar(e)


PREVIAS_NO_VIGENTES = "PREVIAS_NO_VIGENTES_AL_APROBAR"
CONTEXTO_INCOHERENTE = "CONTEXTO_DE_APROBACION_INCOHERENTE"


def _sesion_de_contexto(contexto: dict | None) -> Sesion:
    """
    La sesion MINIMA para repetir, al aprobar, las lecturas que decidieron la
    propuesta. Solo trae los identificadores tecnicos que se guardaron en
    '_contexto_de_revalidacion' -- nada de la ficha del cliente.

    'verificado=True' porque esos identificadores salieron de una sesion que
    YA estaba verificada al proponer; sin eso, _resolver_argumentos los
    descartaria y las previas preguntarian por nadie.
    """
    sesion = Sesion(identificador_canal="aprobacion")
    sesion.verificado = True
    for atributo, valor in ((contexto or {}).get("sesion") or {}).items():
        if hasattr(sesion, atributo):
            setattr(sesion, atributo, valor)
    return sesion


def _previas_frescas_no_cumplidas(config, herramienta, sesion,
                                  contexto: dict | None,
                                  tenant: str) -> list[str]:
    """
    Vuelve a MEDIR cada precondicion de 'herramienta' ahora, no la lee del
    historial. Vacio = todas se cumplen hoy.

    Falla cerrado: una previa que no se pudo medir (la API no contesta, falta
    el identificador, la herramienta ya no existe) cuenta como NO cumplida. El
    criterio es el de siempre -- Precondicion.acepta sobre el campo declarado
    --, solo cambia de donde sale el dato: de una lectura fresca en vez de lo
    que el modelo vio hace un rato.
    """
    por_nombre = {h.nombre: h for h in config.herramientas}
    argumentos_previas = (contexto or {}).get("previas") or {}
    faltantes = []
    for previa in herramienta.exige_previas:
        herr = por_nombre.get(previa.herramienta)
        if herr is None:
            faltantes.append(previa.herramienta)
            continue
        try:
            dato = _ejecutar_tool(herr, sesion,
                                  dict(argumentos_previas.get(previa.herramienta) or {}),
                                  tenant, config.variables_tenant)
        except Exception as e:                                   # noqa: BLE001
            registrar("aprobacion", "no se pudo volver a medir una previa",
                      previa=previa.herramienta, herramienta=herramienta.nombre, error=e)
            faltantes.append(previa.herramienta)
            continue
        if not previa.acepta(_buscar_campo(dato, previa.campo)):
            faltantes.append(previa.herramienta)
    return faltantes


def ejecutar_accion_irreversible(config, accion: dict, tenant: str
                                 ) -> tuple[dict, str | None, dict | None]:
    """
    La UNICA funcion que ejecuta una herramienta IRREVERSIBLE (R3/R4) aprobada.

    'accion' es la fila de asistente.acciones_propuestas RELEIDA de la base
    despues de persistir la aprobacion -- nunca el cuerpo del request.

    El orden, y por que cada paso esta donde esta:

      1. frontera.critica: tenant -> kill switch -> etapa -> autorizacion
         granular -> aprobacion vinculante -> bitacora -> permiso. Si algo
         dice no, no se lee ni se mide nada mas.
      2. coherencia: los identificadores que la accion inyecto de la sesion
         son los mismos con los que se van a repetir las previas. Si no, las
         previas medirian un equipo y la accion actuaria sobre otro.
      3. previas FRESCAS: el estado que justifico la accion se vuelve a medir
         ahora. Una senal que era 'aceptable' cuando se propuso puede no serlo
         cuando alguien aprueba.
      4. medicion previa de la verificacion, pegada al efecto.
      5. idempotencia + ejecutor HTTP, que vuelve a pedir el permiso en el
         ultimo metro y compara la huella contra lo que sale.

    Devuelve (resultado, codigo_error, verificacion_pendiente). La tercera la
    anota el llamador contra la conversacion de origen: sin ella, un reinicio
    aprobado quedaria sin la comprobacion que el mismo reinicio tiene cuando
    corre en la conversacion.
    """
    herramienta = next((h for h in config.herramientas
                        if h.nombre == accion.get("herramienta")), None)
    if herramienta is None:
        return ({"error": f"La herramienta '{accion.get('herramienta')}' ya no "
                          f"existe en el catalogo."}, "HERRAMIENTA_DESCONOCIDA", None)
    if not herramienta.irreversible:
        return ({"error": f"'{herramienta.nombre}' no es irreversible: se "
                          f"ejecuta por ejecutar_accion_aprobada."},
                "TIPO_NO_SOPORTADO", None)
    if herramienta.tipo != "http":
        return ({"error": f"Tipo '{herramienta.tipo}' no soportado para "
                          f"ejecucion aprobada."}, "TIPO_NO_SOPORTADO", None)

    aprobacion = aprobaciones.desde_fila(accion, tenant)
    argumentos = accion.get("argumentos") if isinstance(accion.get("argumentos"), dict) else {}
    propuesta = str(accion.get("id") or "")
    origen = f"accion_aprobada:{propuesta}"
    contexto = accion.get("contexto") if isinstance(accion.get("contexto"), dict) else {}

    def _llamar():
        return (ejecutor_http.ejecutar_asincrono(herramienta, argumentos,
                                                 tenant=tenant,
                                                 variables_tenant=config.variables_tenant)
                if herramienta.asincrona else
                ejecutor_http.ejecutar(herramienta, argumentos, tenant,
                                       config.variables_tenant))

    try:
        #  'critica()' NO recibe 'efecto_externo', y es deliberado: una
        #  herramienta irreversible no tiene exencion posible. El schema
        #  ademas rechaza declarar 'efecto_externo: false' junto a
        #  'irreversible' o 'aprobacion_humana'.
        with frontera.critica(tenant, herramienta.nombre, argumentos=argumentos,
                              aprobacion=aprobacion, origen=origen,
                              nivel_requerido=techos.nivel_requerido_de(herramienta)):
            sesion = _sesion_de_contexto(contexto)
            for arg, atributo in (herramienta.inyectar_sesion or {}).items():
                if str(argumentos.get(arg) or "") != str(getattr(sesion, atributo, None) or ""):
                    return ({"error": "Lo aprobado no corresponde al equipo o "
                                      "cliente con que se validaron las "
                                      "condiciones. No se ejecuto."},
                            CONTEXTO_INCOHERENTE, None)

            if herramienta.exige_previas:
                faltan = _previas_frescas_no_cumplidas(config, herramienta,
                                                       sesion, contexto, tenant)
                if faltan:
                    return ({"error": "Las condiciones que justificaban esta "
                                      "accion ya no se cumplen al momento de "
                                      "aprobarla. No se ejecuto.",
                             "faltantes": faltan},
                            PREVIAS_NO_VIGENTES, None)

            medicion_previa = None
            if herramienta.verificacion:
                medicion_previa = medir_para_verificar(
                    config, herramienta.verificacion, sesion, tenant,
                    config.variables_tenant)

            #  EL ULTIMO METRO DE LA AUTONOMIA (31/10/2026): las previas y la
            #  medicion tardan segundos, y una degradacion en ese rato tiene
            #  que frenar el efecto. Se vuelve a leer, sin cache.
            if aprobacion is not None and str(getattr(aprobacion, "aprobador", "")).startswith(
                    aprobaciones.PREFIJO_AUTONOMIA):
                promocion = aprobacion.aprobador[len(aprobaciones.PREFIJO_AUTONOMIA):]
                vigente = aprobaciones._autonomia_vigente(
                    tenant, herramienta.nombre, getattr(aprobacion, "rol", "") or None,
                    config_herramienta=herramienta)
                if not vigente.get("autonoma") or vigente.get("promocion_id") != promocion:
                    return ({"error": "La autonomia dejo de estar vigente antes del efecto. "
                                      "No se ejecuto.", "bloqueo_de_frontera": True},
                            aprobaciones.AUTONOMIA_NO_VIGENTE, None)

            r = idempotencia.ejecutar(tenant, herramienta.nombre, argumentos,
                                      origen, _llamar)
    except frontera.AccionExternaNoAutorizada as e:
        #  'bloqueo_de_frontera': no salio nada. Quien llama lo distingue de una
        #  ejecucion fallida (la autonomia la devuelve a una persona y no
        #  degrada por esto).
        return ({"error": f"Esta accion no se ejecuto: {e.motivo}", "bloqueo_de_frontera": True},
                e.codigo, None)
    except Exception as e:                                       # noqa: BLE001
        #  Idem: va a `tool_calls.codigo_error` (12/11/2026).
        return ({"error": "La API no acepto la accion."},
                error_para_guardar(e), None)

    if not r.hubo_respuesta:
        return ({"error": "Esta accion no se ejecuto: " + r.motivo}, r.codigo, None)

    #  Solo si el efecto salio EN ESTA PASADA hay algo que comprobar. Una
    #  repeticion devuelve la respuesta de la primera vez y no reinicia nada:
    #  anotarle una verificacion mediria un efecto que no causo.
    pendiente = None
    if herramienta.verificacion and r.ejecutada:
        pendiente = {"espera_segundos": herramienta.verificacion.espera_segundos,
                     "max_intentos": herramienta.verificacion.max_intentos,
                     "medicion_previa": medicion_previa}
    return r.respuesta, None, pendiente


def ejecutar_para_servicio(config, herramienta, argumentos_modelo: dict,
                           origen: str | None = None) -> dict:
    """
    Ejecuta una herramienta a pedido de OTRO servicio del despliegue, no de un
    modelo ni de una persona. La llama POST /interno/herramienta/<nombre>.

    Existe porque la credencial de WispHub vive solo en el motor y el backend
    del CRM tambien necesita crear un ticket ahi. Ver el docstring de esa ruta
    en nucleo/canales/api.py, y 'invocable_por_servicio' en schema.py -- ESE
    es el permiso, y AQUI SE COMPRUEBA.

    Hasta el 19/09/2026 este docstring decia "aca ya se da por concedido", y
    era literal: la comprobacion vivia solo en la ruta. Medido en el precierre
    -- llamar a esta funcion directamente con una herramienta NO invocable la
    ejecutaba (1 llamada externa real contada). No era un bypass de la
    autorizacion granular (la frontera la seguia gobernando: sin autorizacion,
    0 llamadas; una R3 con techo 4, 0 llamadas), pero era una propiedad de la
    herramienta comprobada en el llamador y no donde ocurre el efecto -- el
    mismo error que nucleo/seguridad/frontera.py existe para corregir.

    La comprobacion de la ruta NO se quita: sigue ahi para contestar un 400 con
    un mensaje util antes de llegar hasta aca. Lo que cambia es quien la HACE
    CUMPLIR. No es logica duplicada: es un mensaje en el borde y una guarda en
    el efecto, que es el patron que este modulo ya usa para todo lo demas.

    Se pasa sesion=None a proposito, y no es un descuido: del otro lado no hay
    ninguna persona a la que verificar. Una herramienta que dependa de
    'inyectar_sesion' va a llegar a la API sin ese campo y fallar de forma
    controlada, en vez de ejecutarse sobre el cliente equivocado -- que es
    exactamente lo que tiene que pasar.

    Los argumentos pasan por el MISMO _resolver_argumentos que usa el modelo:
    un servicio interno no tiene mas permisos para inventar parametros que el
    modelo, y los filtros no verificados se descartan igual.
    """
    #  EL PERMISO DE SERVICIO, COMPROBADO DONDE OCURRE EL EFECTO
    #  ---------------------------------------------------------
    #  Va PRIMERO, antes de resolver argumentos y antes de cualquier gate: si
    #  esta herramienta no esta declarada invocable por un servicio, no hay
    #  nada que resolver. Misma forma que el ValueError del final de esta
    #  funcion -- no se agrega una excepcion nueva al contrato por esto.
    if not getattr(herramienta, "invocable_por_servicio", False):
        raise ValueError(
            f"'{herramienta.nombre}' no esta declarada 'invocable_por_servicio' "
            f"y no se ejecuta desde un servicio. Se declara en el catalogo del "
            f"tenant (nucleo/config/schema.py), no se concede aqui.")

    # LO QUE MANDA OTRO SERVICIO VA POR 'sobrescribir', NO POR LOS FILTROS.
    #
    # 'filtros_verificados' es el camino de lo que el MODELO propone, y esta
    # cerrado a proposito. Un servicio interno manda otra clase de cosa: el id
    # del ticket que acaba de crear, el texto de una respuesta, un archivo --
    # datos que no salen de una conversacion y que por eso no estan ahi.
    #
    # Hasta el 09/09/2026 esto no existia y el efecto era invisible: los
    # argumentos se descartaban en silencio y la llamada moria armando la URL
    # ("endpoint sin resolver"). Asi es como la cancelacion de una solicitud
    # NUNCA cerro su ticket de WispHub -- se veia como un fallo de red en
    # 'fallo_integracion', y el ticket quedaba vivo con el equipo saliendo a
    # instalar algo ya cancelado.
    #
    # 'argumentos_sobrescribibles' sigue siendo la lista blanca: un llamador
    # no puede cambiar algo que el tenant quiso fijo sin haberlo declarado.
    entrantes = dict(argumentos_modelo or {})
    del_codigo = {c: entrantes.pop(c)
                  for c in herramienta.argumentos_sobrescribibles
                  if c in entrantes}
    argumentos = _resolver_argumentos(herramienta, None, entrantes,
                                      sobrescribir=del_codigo or None,
                                      variables_tenant=config.variables_tenant)

    # EL INTERRUPTOR TAMBIEN APLICA ACA, y no es obvio: del otro lado hay un
    # servicio, no un modelo, asi que se podria argumentar que no es "autonomo".
    # Pero el requisito de la fase 1 no habla del autor de la intencion sino del
    # efecto: detenida la autonomia, el motor NO inicia operaciones externas. Un
    # servicio que crea un ticket en WispHub es una operacion externa iniciada
    # por el motor.
    #
    # Lo que NO se frena: las herramientas de lectura por esta misma ruta -- el
    # formulario de contratacion sigue pudiendo listar planes con el
    # interruptor tirado.
    tenant_slug = config.identidad.slug
    if interruptor.es_accion_autonoma(herramienta):
        veredicto = interruptor.veredicto(tenant_slug)
        if not veredicto.permitido:
            interruptor.anotar_bloqueo(
                tenant_slug, actor=(origen or "servicio"),
                recurso=f"herramienta:{herramienta.nombre}",
                motivo=f"{veredicto.estado}: {veredicto.motivo}")
            raise AutonomiaDetenida(herramienta.nombre, veredicto)

    # Consultas internas que NO dependen de una sesion ni tocan datos de un
    # cliente puntual. La que trajo esto: el formulario de contratacion
    # necesita mostrarle al prospecto los planes de SU zona, y esa lista sale
    # del catalogo curado del tenant -- no de lo que el modelo haya dicho en
    # la conversacion, que es justo lo que no hay que reenviar de un sistema
    # a otro (PRD 12.5: el modelo compone, el codigo calcula).
    if herramienta.tipo == "interno" and herramienta.consulta_planes_venta:
        return _ejecutar_consulta_planes_venta(config, argumentos)
    if herramienta.tipo == "interno" and herramienta.consulta_servicios_ofrecidos:
        return _ejecutar_consulta_servicios_ofrecidos(config, argumentos)
    if herramienta.tipo == "interno" and herramienta.consulta_parrilla:
        return _ejecutar_consulta_parrilla(config, argumentos)
    if herramienta.tipo == "interno" and herramienta.consulta_guias_tv:
        return _ejecutar_consulta_guia_tv(config, argumentos)

    #  EL DIAGNOSTICO OPTICO, QUE ES POR DONDE ENTRA EL SUPERVISOR
    #  -----------------------------------------------------------
    #  Esta rama falto el 07/10/2026 y el sintoma no señalaba la causa: la
    #  herramienta estaba completa, autorizada por rol, con
    #  'invocable_por_servicio: true' en la base, y el chat del Supervisor
    #  recibia HTTP 502. El 502 lo emitia el 'except Exception' de la ruta
    #  interna al atrapar el ValueError del final de ESTA funcion -- "solo
    #  'http'" -- porque aqui no habia rama para una 'interno' de diagnostico.
    #
    #  La leccion es que HAY DOS DESPACHOS, no uno: este, y
    #  '_despacho_de_herramienta', que es el del modelo. Cablear una
    #  herramienta nueva en uno la deja funcionando por un camino y muda por
    #  el otro, sin error en el que se cableo. Al agregar una 'interno' que un
    #  servicio deba poder pedir, se cablean LOS DOS -- y lo que lo comprueba
    #  es tests/test_diagnostico_servicio.py, que llama por esta funcion y
    #  afirma que llego al ejecutor, no que la rama este escrita.
    if herramienta.tipo == "interno" and herramienta.diagnostica_servicio:
        return ejecutor_diagnostico.diagnosticar(
            herramienta, argumentos, tenant_slug, config.variables_tenant)

    #  LA FLOTA, que tenia el MISMO hueco y lo encontro la medicion de arriba.
    #  Estaba declarada 'invocable_por_servicio: true' en el catalogo y moria
    #  con el ValueError del final igual que el diagnostico. No se habia visto
    #  porque hoy nadie la pide: la variable que la activa del lado del CRM
    #  ('SUPERVISOR_HERRAMIENTAS_CAIDAS_PON', en fuentes_adaptadores.py) esta
    #  vacia. O sea, estaba cableada para fallar el dia que se active -- y el
    #  sintoma habria sido un 502 que no señala a esto.
    if herramienta.tipo == "interno" and herramienta.detecta_caidas_flota:
        return ejecutor_flota.caidas_por_pon(herramienta, argumentos,
                                            tenant_slug,
                                            config.variables_tenant)

    if herramienta.tipo == "http":
        def _llamar():
            return (ejecutor_http.ejecutar_asincrono(herramienta, argumentos,
                                                     tenant=tenant_slug)
                    if herramienta.asincrona else
                    ejecutor_http.ejecutar(herramienta, argumentos,
                                           tenant_slug, config.variables_tenant))

        if not interruptor.es_accion_autonoma(herramienta):
            return _llamar()
        # 'origen' es la cabecera Idempotency-Key que haya mandado el servicio
        # (ver la ruta /interno/herramienta/<nombre> en nucleo/canales/api.py).
        # Sin ella, cada peticion es una operacion distinta: queda registrada,
        # pero un reenvio no se reconoce. Es una limitacion del llamador, no de
        # este mecanismo, y por eso se dice aca en vez de fingir cobertura.
        with frontera.autonoma(tenant_slug, herramienta.nombre,
                               origen=origen or "",
                               actor=origen or "servicio",
                               nivel_requerido=techos.nivel_requerido_de(herramienta),
                               efecto_externo=frontera.efecto_externo(herramienta)):
            resultado = idempotencia.ejecutar(
                tenant_slug, herramienta.nombre, argumentos,
                origen or f"servicio:{uuid.uuid4()}", _llamar)
        if resultado.hubo_respuesta:
            return resultado.respuesta
        raise OperacionNoEjecutada(herramienta.nombre, resultado)
    raise ValueError(f"Tipo '{herramienta.tipo}' no se puede ejecutar desde un "
                     f"servicio -- solo 'http'.")


def _declaracion_no_alcanza(herramienta, argumentos: dict) -> str | None:
    """
    El valor que el modelo declaro, si NO alcanza para ejecutar. None = pasa.

    Fail-closed en los dos sentidos que importan:
      - ausente  -> no ejecuta. Un argumento requerido que no vino no se
                    asume; asumirlo seria el prompt otra vez.
      - fuera de la lista aceptada -> no ejecuta, y el motivo dice cual fue.

    Devuelve el VALOR declarado (o '' si no vino) para que quien arma el error
    pueda nombrarlo. Se nombra a proposito: sin eso, el modelo recibe un "no"
    sin saber que parte de lo que dijo lo produjo, y reintenta igual.
    """
    d = herramienta.exige_declaracion
    if d is None:
        return None
    valor = (argumentos or {}).get(d.param)
    valor = "" if valor is None else str(valor).strip()
    if valor in d.aceptados:
        return None
    return valor


def _previas_no_cumplidas(herramienta, historial: list[dict]) -> list[str]:
    """Nombres de las herramientas de 'exige_previas' (schema.py) que
    TODAVIA no dieron el resultado favorable declarado, en esta conversacion.
    Vacio = todo cumplido. Mira la llamada MAS RECIENTE de cada herramienta
    requerida en 'historial' -- una que cumplio hace varios mensajes pero ya
    no representa el estado actual no cuenta (ej. la senal pudo haber
    empeorado despues)."""
    faltantes = []
    for previa in herramienta.exige_previas:
        cumplida = False
        for msg in historial:
            if msg.get("role") != "tool" or msg.get("name") != previa.herramienta:
                continue
            try:
                dato = json.loads(msg.get("content") or "null")
            except (TypeError, ValueError):
                continue
            # No se corta al primer match: la ULTIMA ocurrencia en el
            # historial (mas reciente) es la que decide.
            cumplida = previa.acepta(_buscar_campo(dato, previa.campo))
        if not cumplida:
            faltantes.append(previa.herramienta)
    return faltantes


def _veces_ejecutada(herramienta, historial: list[dict]) -> int:
    """Cuantas veces CORRIO DE VERDAD 'herramienta' en esta conversacion --
    para Herramienta.limite_por_conversacion.

    Un intento que el motor freno (precondicion, turno propio, el limite
    mismo) no cuenta: no le paso nada al cliente, asi que no puede gastarle
    la unica oportunidad que tiene. Visto el 21/08/2026 con reiniciar_ont --
    el modelo lo intento en el turno de la derivacion, la guarda lo bloqueo
    con razon, y cuando el reinicio SI correspondia un turno despues salio
    'LIMITE_DE_CONVERSACION'. El cliente quedaba sin el reinicio y la
    conversacion sin salida, asi que terminaba escalando.

    Mismo error que tenia el arnes de casos dorados con 'no_usa': contar
    intentos donde habia que contar ejecuciones."""
    n = 0
    for msg in historial:
        if msg.get("role") != "tool" or msg.get("name") != herramienta.nombre:
            continue
        try:
            dato = json.loads(msg.get("content") or "null")
        except (TypeError, ValueError):
            dato = None
        # Las salidas de error del motor son siempre {"error": ..., ...}
        if isinstance(dato, dict) and dato.get("error"):
            continue
        n += 1
    return n


def _codigo_error_de_pedido_wifi(herramienta, crudo) -> str | None:
    """
    'PEDIDO_INVALIDO' si 'herramienta' es 'registrar_pedido_wifi'
    (Herramienta.valida_pedido_wifi, ver nucleo/herramientas/wifi.py) y el
    pedido que trae 'crudo' no cumple las reglas -- None en cualquier otro
    caso, incluida esta MISMA herramienta con un pedido valido.

    Separada en su propia funcion, en vez de resolverlo inline en el bucle
    de despacho, para poder probarla sin levantar el motor entero -- mismo
    criterio que _previas_no_cumplidas/_veces_ejecutada, arriba.

    Por que existe: 'registrar_pedido_wifi' nunca lanza una excepcion (no
    hay red en wifi.py::procesar()), asi que sin esto 'codigo_error' quedaba
    en None sea o no valido el pedido -- y 'escalar_al_completar' (schema.py)
    solo mira eso. Un SSID o una clave que wifi.py ya rechazo igual
    disparaba la escalada, con el cliente escuchando "tu pedido quedo
    registrado" sobre algo que nadie puede aplicar. Encontrado y
    reproducido en la auditoria de Fase #6/#6.1 (03/09/2026).

    El codigo que devuelve es una CONDICION DE NEGOCIO, no un fallo real de
    la herramienta -- va en CODIGOS_CONDICION_DE_NEGOCIO
    (nucleo/seguimiento/forzado.py), no en CODIGOS_MOTOR_GUARD: la llamada
    corrio perfecto, es el DATO que el cliente mando el que no sirve.
    """
    if not (herramienta.valida_pedido_wifi and isinstance(crudo, dict)):
        return None
    if crudo.get("pedido_valido") is False:
        return "PEDIDO_INVALIDO"
    return None


def _codigo_error_de_reporte_pago(herramienta, crudo) -> str | None:
    """
    'COMPROBANTE_NO_LISTO' si 'herramienta' es 'reportar_comprobante_pago'
    (Herramienta.reporta_comprobante_pago, ver nucleo/herramientas/pagos.py)
    y el reporte NO quedo en estado COMPROBANTE_RECIBIDO -- None en
    cualquier otro caso, incluido un reporte que si esta completo.

    Mismo motivo y misma forma que _codigo_error_de_pedido_wifi: esta
    herramienta tampoco lanza nunca una excepcion (no llama a ninguna API),
    asi que sin este codigo un comprobante incompleto, ilegible o que ni
    siquiera parece un pago hubiera disparado 'escalar_al_completar' igual
    que uno completo -- exactamente el defecto que la Fase #6.1 encontro y
    corrigio para WiFi, aca evitado desde el diseño en vez de encontrado
    despues (Fase #7, 03/09/2026).

    El codigo es una CONDICION DE NEGOCIO (CODIGOS_CONDICION_DE_NEGOCIO en
    forzado.py), no un fallo real: la herramienta funciono perfecto, es el
    reporte del cliente el que todavia no alcanza.

    Solo actua ante uno de los TRES estados explicitamente "no listos" de
    pagos.py -- no ante "cualquier cosa que no sea COMPROBANTE_RECIBIDO".
    Mismo criterio defensivo que _codigo_error_de_pedido_wifi (que usa
    'is False', no '!= True'): una forma inesperada de 'crudo' (sin
    'estado', de otra herramienta) no se interpreta como "no listo" -- se
    deja pasar sin inventar una conclusion sobre datos que no se conocen.
    """
    _NO_LISTOS = ("COMPROBANTE_INCOMPLETO", "COMPROBANTE_ILEGIBLE",
                  "NO_PARECE_COMPROBANTE")
    if not (herramienta.reporta_comprobante_pago and isinstance(crudo, dict)):
        return None
    if crudo.get("estado") in _NO_LISTOS:
        return "COMPROBANTE_NO_LISTO"
    return None


def _resolver_argumentos(herramienta, sesion, argumentos_modelo: dict,
                         sobrescribir: dict | None = None,
                         variables_tenant: dict | None = None) -> dict:
    """
    Los argumentos REALES que se le mandan a una API, a partir de lo que el
    modelo propuso -- filtros traducidos (fail-closed: solo lo declarado en
    filtros_verificados), constantes del tenant, fechas calculadas, y la
    sesion verificada pisando lo que el modelo haya dicho. Separado de
    _ejecutar_tool() para que _ejecutar_propuesta_de_accion() pueda armar
    los mismos argumentos SIN llamar a la API todavia -- son los que se
    guardan en asistente.acciones_propuestas, listos para ejecutar cuando
    alguien apruebe.
    """
    argumentos_modelo = argumentos_modelo or {}
    argumentos = {}

    # Solo se traducen los filtros DECLARADOS (fail-closed): si el modelo
    # propone una clave que no esta en 'filtros_verificados', se ignora --
    # no se manda tal cual al query string. Cada filtro ya fue confirmado
    # contra la API real (metodo del valor imposible) antes de entrar aca.
    for clave, filtro in herramienta.filtros_verificados.items():
        valor = argumentos_modelo.get(clave)
        if valor is None:
            continue
        if filtro.tipo == "enum" and filtro.valores:
            if valor not in filtro.valores:
                continue  # el modelo inventa un valor fuera del enum -- se descarta
            argumentos[filtro.param] = filtro.valores[valor]
        else:
            argumentos[filtro.param] = valor

    # Constantes del tenant, nunca decididas por el modelo (ver el comentario
    # de 'argumentos_fijos' en schema.py).
    argumentos.update(herramienta.argumentos_fijos)

    # Los fijos que viven en la config del tenant y no en el YAML -- ver
    # 'argumentos_desde_variables' en schema.py. Van junto a los otros fijos:
    # para la llamada son lo mismo, la unica diferencia es de donde salio el
    # valor y quien lo puede editar.
    for arg_llamada, nombre_variable in herramienta.argumentos_desde_variables.items():
        valor = (variables_tenant or {}).get(nombre_variable)
        if valor not in (None, ""):
            argumentos[arg_llamada] = valor

    # Los que se CALCULAN en el momento de la llamada -- hoy solo fechas
    # relativas a ahora. Ver 'argumentos_calculados' en schema.py: la
    # gramatica es cerrada y ya se valido al cargar la config, asi que aca
    # solo se ejecuta.
    #
    # ISO 8601 y no otro formato: verificado en vivo contra WispHub el
    # 09/09/2026 -- ISO da 200 y 'DD/MM/AAAA HH:MM:SS' da 400. Se manda sin
    # zona horaria a proposito, igual que lo que devuelve la API al leer.
    for arg_llamada, expresion in herramienta.argumentos_calculados.items():
        momento = datetime.now()
        if expresion != "ahora":
            nombre_variable = expresion[len("ahora+"):].strip()
            crudo = (variables_tenant or {}).get(nombre_variable)
            try:
                dias = float(str(crudo).strip())
            except (TypeError, ValueError):
                # Sin la variable no se inventa un plazo: se omite el
                # argumento. Prometerle al cliente una fecha que salio de un
                # default escondido es peor que no dar ninguna -- y quien mire
                # el ticket vacio va a preguntar, que es lo que corresponde.
                registrar("herramienta", "falta la variable del tenant para calcular una "
                                         "fecha (o no es un numero): se omite",
                          herramienta=herramienta.nombre, argumento=arg_llamada,
                          variable=nombre_variable)
                continue
            momento = momento + timedelta(days=dias)
        argumentos[arg_llamada] = momento.isoformat(timespec="seconds")

    # Y despues, lo que el CODIGO decidio para esta llamada puntual -- solo
    # sobre las claves que la herramienta declaro sobrescribibles. Va DESPUES
    # de los fijos a proposito: el valor de la config pasa a ser el respaldo,
    # no la ultima palabra.
    #
    # 'sobrescribir' no llega por ningun camino del modelo: lo arma quien
    # llama, en codigo. La lista blanca de claves esta igual, para que un
    # llamador nuevo no pueda cambiar algo que el tenant quiso fijo sin
    # haberlo declarado.
    for clave, valor in (sobrescribir or {}).items():
        if clave in herramienta.argumentos_sobrescribibles and valor:
            argumentos[clave] = valor

    # La firma, al final del texto y una sola vez. Se pega aca -- donde se
    # arman los argumentos REALES -- para que valga tanto en una escritura
    # directa como en una que pasa por aprobacion: en los dos casos el texto
    # que sale lleva el nombre de quien lo mando.
    firma = getattr(sesion, "nombre_colaborador", "") if sesion else ""
    campo = herramienta.firmar_campo
    if campo and firma and argumentos.get(campo):
        texto = str(argumentos[campo])
        marca = "-- " + firma
        if not texto.rstrip().endswith(marca):
            argumentos[campo] = texto.rstrip() + chr(10) + chr(10) + marca

    # Fechas calculadas en el momento (ver 'fechas_automaticas' en
    # schema.py). Formato DD/MM/AAAA HH:MM: es lo que exige WispHub hoy, el
    # unico proveedor con esta necesidad -- si aparece otro con un formato
    # distinto, esto pasa a ser un campo de config en vez de una constante.
    for arg_llamada, dias in herramienta.fechas_automaticas.items():
        fecha = datetime.now() + timedelta(days=dias)
        argumentos[arg_llamada] = fecha.strftime(herramienta.formato_fechas_automaticas)

    # El modelo puede proponer estas claves; se sobrescriben siempre con la
    # sesion verificada -- ver el comentario de 'inyectar_sesion' en schema.py.
    #
    # Un valor VACIO en la sesion se OMITE, no se manda como null. Un campo
    # opcional que la API acepta ausente no siempre acepta un nulo explicito,
    # y ahi la diferencia deja de ser cosmetica: verificado contra WispHub
    # (agosto 2026), 'interfaz' ausente o '' responde 202, pero
    # {"interfaz": null} devuelve 400 "Este campo no puede ser nulo". El
    # sintoma era un cliente al que no se le podia diagnosticar la conexion --
    # y 'interfaz_lan' vacio es NORMAL, no un dato faltante (ver skill
    # wisphub-api), asi que le pasaba a muchos.
    #
    # Se descarta el vacio y no solo el None: el propio motor ya convierte ''
    # en None al verificar la identidad, y quien escriba el YAML no deberia
    # tener que saber cual de las dos formas llega.
    for arg_llamada, atributo_sesion in herramienta.inyectar_sesion.items():
        valor = getattr(sesion, atributo_sesion, None)
        if valor is None or valor == "":
            # Se borra lo que haya propuesto el MODELO, no lo que el CODIGO
            # decidio por 'sobrescribir'.
            #
            # La diferencia aparecio el 24/09/2026 y dejaba inutilizable la
            # ruta interna de servicio para cualquier herramienta con
            # 'inyectar_sesion': ahi la sesion es None a proposito, asi que
            # este pop borraba el valor explicito y dos lineas mas abajo
            # 'inyectados_obligatorios' frenaba la llamada. Sintoma: el ping
            # del tecnico no salia nunca, con un mensaje que hablaba de una
            # sesion verificada que del otro lado no existe.
            #
            # Sigue sin abrir nada: 'sobrescribir' no llega por ningun camino
            # del modelo -- lo arma quien llama, en codigo-- y solo sobre las
            # claves que el tenant declaro en 'argumentos_sobrescribibles'.
            # Y una sesion CON valor sigue ganando, que es la precedencia que
            # protege al cliente equivocado.
            if arg_llamada not in (sobrescribir or {}):
                argumentos.pop(arg_llamada, None)
        else:
            argumentos[arg_llamada] = valor

    # Y si lo que falta es un campo de IDENTIDAD, la llamada no sale.
    #
    # Omitir un campo vacio es correcto para uno opcional y es un agujero para
    # uno de identidad: sin 'id_servicio', la consulta no pregunta por nadie --
    # pregunta SIN FILTRO, y devuelve a todo el mundo con cara de exito. Ver
    # 'inyectados_obligatorios' en schema.py y el caso medido que lo motivo.
    #
    # Va aca y no en el despacho a proposito: por esta funcion pasan los TRES
    # caminos que arman argumentos -- el modelo, una accion aprobada por una
    # persona, y la ruta interna de servicio. Ponerlo en uno solo dejaria los
    # otros dos abiertos.
    faltan = [c for c in herramienta.inyectados_obligatorios if not argumentos.get(c)]
    if faltan:
        raise FaltaIdentidadEnSesion(herramienta.nombre, faltan)

    # Ver Herramienta.espejar_campos en schema.py -- despues de todo lo
    # demas, para copiar el valor YA resuelto (traducido, no lo que dijo
    # el modelo en crudo).
    for origen, destino in herramienta.espejar_campos.items():
        if origen in argumentos:
            argumentos[destino] = argumentos[origen]

    return argumentos


def medir_para_verificar(config, verificacion, sesion, tenant: str | None,
                         variables_tenant: dict | None = None) -> dict:
    """
    Toma una medicion con cada herramienta que la verificacion declara.

    {nombre: respuesta cruda} -- y None en la que no se pudo medir, que es lo
    que despues se traduce en NO_VERIFICABLE en vez de en un fallo inventado.

    TRES COSAS QUE HACE A PROPOSITO:

    - Devuelve la respuesta CRUDA, sin pasar por la lista blanca del rol. El
      campo que prueba un reinicio ('last_status_change') no es algo que el
      modelo tenga que ver ni decidir: lo compara el codigo. La lista blanca
      sigue gobernando lo que se le muestra al modelo, que es para lo que
      existe.

    - No toca el cache del turno. Ese cache vive dentro de responder() y sirve
      para no repetir una lectura que el modelo pidio dos veces en el mismo
      turno; una medicion de verificacion tiene que ser FRESCA por definicion
      -- reusar el ping de antes del reinicio daria por confirmado lo que
      justamente hay que comprobar.

    - Nunca levanta: una medicion que falla es un dato ('no se pudo medir'),
      no un error que tumbe el turno.
    """
    por_nombre = {h.nombre: h for h in config.herramientas}
    medicion: dict = {}
    for comprobacion in verificacion.comprobaciones:
        herr = por_nombre.get(comprobacion.herramienta)
        if herr is None:
            medicion[comprobacion.herramienta] = None
            continue
        try:
            medicion[comprobacion.herramienta] = _ejecutar_tool(
                herr, sesion, {}, tenant, variables_tenant)
        except Exception as e:
            registrar("verificacion", "no se pudo medir", herramienta=comprobacion.herramienta,
                      error=e)
            medicion[comprobacion.herramienta] = None
    return medicion


def _ejecutar_tool(herramienta, sesion, argumentos_modelo: dict,
                   tenant: str | None = None,
                   variables_tenant: dict | None = None,
                   sobrescribir: dict | None = None,
                   origen: str | None = None,
                   aprobada_por_humano: bool = False) -> dict | list:
    """
    El unico camino por el que una herramienta del catalogo se ejecuta de
    verdad. Por eso los dos controles de la fase 1 viven aca y no en cada
    llamador: el gate de autonomia y el registro de operaciones externas.

    'origen' identifica la SOLICITUD, no la herramienta -- es lo que permite
    distinguir "la misma peticion otra vez" de "otra peticion parecida". Ver el
    encabezado de nucleo/seguridad/idempotencia.py, que explica por que sin un
    origen estable la garantia vale menos. None = quien llama no tenia uno; se
    arma uno propio de esta invocacion y se dice en el registro.

    'aprobada_por_humano' lo pasa el camino de aprobacion_humana: ahi la
    decision la tomo una persona y el interruptor no la revoca.
    """
    argumentos_modelo = argumentos_modelo or {}

    # -------------------------------------------------- F1.1: el interruptor
    # ANTES de cualquier despacho, y antes de resolver argumentos: si la
    # autonomia de esta empresa esta detenida, no se prepara ni se manda nada.
    # Solo aplica a escrituras sin humano detras (ver es_accion_autonoma): una
    # consulta de lectura sigue andando, que es lo que hace usable al
    # interruptor.
    autonoma = interruptor.es_accion_autonoma(herramienta, aprobada_por_humano)
    if autonoma and tenant:
        veredicto = interruptor.veredicto(tenant)
        if not veredicto.permitido:
            interruptor.anotar_bloqueo(
                tenant, actor=(origen or "motor"),
                recurso=f"herramienta:{herramienta.nombre}",
                motivo=f"{veredicto.estado}: {veredicto.motivo}")
            raise AutonomiaDetenida(herramienta.nombre, veredicto)

    if herramienta.tipo == "agregado":
        # No pasa por la traduccion de mas abajo: agregado necesita los
        # valores CRUDOS del modelo (incluido 'agrupar_por'/'periodo', que no
        # son filtros) para decidir agrupamiento y rango -- hace su propia
        # traduccion de filtros adentro.
        return ejecutor_agregado.ejecutar(herramienta, argumentos_modelo, tenant)

    argumentos = _resolver_argumentos(herramienta, sesion, argumentos_modelo,
                                      sobrescribir, variables_tenant)

    # -------------------------------------------------- F1.2: la idempotencia
    # El despacho de siempre, sin un cambio, envuelto para poder ejecutarlo una
    # sola vez. Se arma DESPUES de _resolver_argumentos a proposito: la huella
    # de la operacion tiene que salir de lo que de verdad va a viajar al
    # tercero (filtros verificados + argumentos fijos + inyectar_sesion), no de
    # lo que el modelo propuso. Dos clientes distintos pueden producir los
    # mismos argumentos de modelo y terminar en llamadas distintas.
    def _despachar():
        return _despacho_de_herramienta(herramienta, argumentos, tenant,
                                        variables_tenant)

    #  LECTURA: pasa sin preguntar nada. Detener la autonomia no puede dejar
    #  ciego al que atiende.
    if not frontera.escribe(herramienta):
        return _despachar()

    #  ESCRITURA SIN TENANT VALIDO: BLOQUEA  --  corregido el 17/09/2026 (10.14A)
    #  ------------------------------------------------------------------------
    #  Antes decia 'if not (autonoma and tenant): return _despachar()', y ese
    #  'and tenant' era un fail-open: con tenant=None o '' la escritura salia
    #  sin consultar el interruptor y sin registro de repeticion. Medido en el
    #  paso 10.14 -- 1 llamada externa en cada caso. Ningun llamador de hoy lo
    #  alcanzaba, pero la garantia la daba la convencion, no el codigo.
    if autonoma:
        #  El nivel sale de la HERRAMIENTA (catalogo), nunca de
        #  'argumentos_modelo': el modelo no puede bajarse la exigencia (M06-B).
        with frontera.autonoma(tenant, herramienta.nombre,
                               origen=origen or "", actor=origen or "motor",
                               nivel_requerido=techos.nivel_requerido_de(herramienta),
                               efecto_externo=frontera.efecto_externo(herramienta)):
            resultado = idempotencia.ejecutar(
                tenant, herramienta.nombre, argumentos,
                origen or f"invocacion:{uuid.uuid4()}", _despachar)
    else:
        #  Escritura NO autonoma: la aprobo una persona, y quien aprobo ya
        #  abrio el permiso con frontera.humana(). Si no lo abrio, el ejecutor
        #  la frena igual -- por eso esto no necesita confiar en el llamador.
        resultado = idempotencia.ejecutar(
            tenant, herramienta.nombre, argumentos,
            origen or f"invocacion:{uuid.uuid4()}", _despachar)
    if resultado.hubo_respuesta:
        return resultado.respuesta
    raise OperacionNoEjecutada(herramienta.nombre, resultado)


def _despacho_de_herramienta(herramienta, argumentos: dict,
                             tenant: str | None,
                             variables_tenant: dict | None) -> dict | list:
    """
    A que ejecutor le toca. Se separo de _ejecutar_tool el 15/09/2026 sin
    cambiarle una linea: era el cuerpo de esa funcion y ahora es lo que se
    envuelve con el control de repeticion.
    """
    if herramienta.tipo == "interno" and herramienta.detecta_incidente:
        return ejecutor_incidentes.detectar(herramienta, argumentos, tenant, variables_tenant)

    #  EL DIAGNOSTICO POR SERVICIO. Va junto a la anterior porque las dos
    #  hablan con SmartOLT, y separada porque entra por otra puerta: aquella
    #  exige el serial inyectado de la sesion, esta recibe un 'id_servicio' y
    #  resuelve el equipo adentro -- que es lo que la vuelve alcanzable desde
    #  un llamador SIN sesion, como el Supervisor NOC.
    #
    #  Necesita el CATALOGO para correr otra herramienta y resolver el equipo
    #  --el nombre esta en 'resolver_equipo_con'-- y esta funcion no lo tiene.
    #  Lo carga el modulo por su cuenta en vez de agregarle un parametro a este
    #  despacho y a todos sus llamadores: lo necesita UN ejecutor de nueve.
    if herramienta.tipo == "interno" and herramienta.diagnostica_servicio:
        return ejecutor_diagnostico.diagnosticar(
            herramienta, argumentos, tenant, variables_tenant)

    #  EL ESTADO DE CUENTA: solo por este despacho, el del modelo, y a proposito NO
    #  por 'ejecutar_para_servicio'. Es la cuenta de quien esta verificado en la
    #  conversacion; un servicio no tiene sesion, y esa ruta la rechaza porque la
    #  herramienta no es 'invocable_por_servicio'.
    if herramienta.tipo == "interno" and herramienta.calcula_estado_de_cuenta:
        return ejecutor_cuenta.estado_de_cuenta(
            herramienta, argumentos, tenant, variables_tenant)

    #  LOS MEDIOS DE PAGO: con que puede pagar un cliente verificado. Solo por este
    #  despacho (el del modelo): el esquema la declara no invocable por un servicio.
    if herramienta.tipo == "interno" and herramienta.entrega_medios_de_pago:
        return ejecutor_cuenta.medios_de_pago_de_la_empresa(
            herramienta, argumentos, tenant, variables_tenant)

    #  EL HORARIO DE ATENCION: lee el calendario laboral de la empresa y devuelve el horario
    #  con 'abierto_ahora' ya calculado. Informacion publica: no exige sesion verificada.
    if herramienta.tipo == "interno" and herramienta.entrega_horario_de_atencion:
        return ejecutor_horario.horario_de_atencion(
            herramienta, argumentos, tenant, variables_tenant)

    #  La lectura de FLOTA. Va junto a la anterior porque las dos hablan con
    #  SmartOLT, y separadas porque contestan preguntas distintas: aquella
    #  parte de un cliente, esta no parte de nadie.
    if herramienta.tipo == "interno" and herramienta.detecta_caidas_flota:
        return ejecutor_flota.caidas_por_pon(herramienta, argumentos, tenant,
                                            variables_tenant)

    if herramienta.tipo == "interno" and herramienta.resume_estabilidad:
        return ejecutor_estabilidad.resumir(herramienta, argumentos, tenant, variables_tenant)

    if herramienta.tipo == "interno" and herramienta.valida_pedido_wifi:
        return ejecutor_wifi.procesar(herramienta, argumentos, tenant, variables_tenant)

    if herramienta.tipo == "interno" and herramienta.reporta_comprobante_pago:
        return ejecutor_pagos.procesar_reporte(herramienta, argumentos)

    if herramienta.tipo == "http":
        if herramienta.cache and tenant:
            # 'argumentos' ya tiene TODO resuelto en este punto (filtros del
            # modelo + inyectar_sesion) -- la clave sale de ahi, ordenada
            # para que el mismo pedido siempre arme la misma clave. El
            # validador de Herramienta ya garantiza que una herramienta con
            # cache=true nunca tiene inyectar_sesion (ver schema.py), asi
            # que aca nunca hay un dato de cliente puntual.
            clave = "&".join(f"{k}={argumentos[k]}" for k in sorted(argumentos))
            cacheado = persistencia.leer_cache(
                tenant, herramienta.nombre, clave, herramienta.cache_vigencia_dias)
            if cacheado is not None:
                return cacheado
            resultado = (ejecutor_http.ejecutar_asincrono(herramienta, argumentos, tenant=tenant,
                                                          variables_tenant=variables_tenant)
                        if herramienta.asincrona else
                        ejecutor_http.ejecutar(herramienta, argumentos, tenant, variables_tenant))
            persistencia.guardar_cache(tenant, herramienta.nombre, clave, resultado)
            return resultado
        if herramienta.asincrona:
            return ejecutor_http.ejecutar_asincrono(herramienta, argumentos,
                                                    tenant=tenant,
                                                    variables_tenant=variables_tenant)
        return ejecutor_http.ejecutar(herramienta, argumentos, tenant, variables_tenant)
    raise NotImplementedError(
        f"Tipo de herramienta '{herramienta.tipo}' aun no tiene ejecutor en nucleo/.")


def _valores_cerrados(herramienta) -> set:
    """Las claves cuyo valor sale de un enum declarado por el tenant.

    Un enum es un conjunto CERRADO que escribio la empresa en su catalogo:
    nombres de area, niveles de confianza, tipos de servicio. No puede
    contener una cedula ni un id de cliente, porque no sale de la
    conversacion -- sale del archivo de configuracion.
    """
    if herramienta is None:
        return set()
    try:
        props = (_esquema_openai(herramienta)["function"]["parameters"]
                 ["properties"])
    except Exception:                                            # noqa: BLE001
        #  FAIL-CLOSED: si no se puede leer el esquema, no se exime a nadie y
        #  se enmascara todo, como antes. Un error aca nunca puede terminar en
        #  un dato de cliente guardado entero.
        return set()
    return {c for c, d in (props or {}).items() if isinstance(d, dict) and d.get("enum")}


def _enmascarar(argumentos: dict, herramienta=None) -> dict:
    """
    Para asistente.tool_calls.parametros -- deja ver QUE se consulto (nombre
    de la clave) sin guardar el dato completo (cedula, id_servicio...). Los
    ultimos 4 caracteres alcanzan para que un supervisor reconozca "es el
    mismo cliente de siempre" sin que la auditoria termine siendo una copia
    de los datos del cliente.

    LO QUE SALE DE UN ENUM NO SE ENMASCARA  --  20/10/2026
    ------------------------------------------------------
    Enmascarar un valor de enum no protege nada y cuesta la unica cosa que la
    traza existe para contar: QUE decidio el modelo. Se encontro midiendo la
    confianza del router, donde 'media' llegaba a la auditoria como '...edia'
    y 'alta' pasaba entera por tener cuatro letras -- o sea que la mascara ni
    siquiera era consistente, dependia del largo de la palabra.

    Un enum es un conjunto cerrado que la empresa escribio en su catalogo
    (areas, niveles de confianza, tipos de servicio). No sale de la
    conversacion, asi que no puede traer una cedula.

    Sin 'herramienta' se enmascara todo, como siempre: ningun llamador queda
    peor que antes por no pasarla.
    """
    exentas = _valores_cerrados(herramienta)
    out = {}
    for clave, valor in (argumentos or {}).items():
        texto = str(valor)
        if clave in exentas:
            out[clave] = texto
            continue
        out[clave] = f"...{texto[-4:]}" if len(texto) > 4 else texto
    return out


def _tool_call_a_dict(nombre: str, argumentos: dict, id_llamada: str) -> dict:
    return {"id": id_llamada, "type": "function",
            "function": {"name": nombre, "arguments": argumentos}}


# Visto en vivo (agosto 2026): el modelo, sin ninguna herramienta real para
# lo que queria hacer (un cliente pregunto por un servicio que la empresa no
# ofrece -- TV, este ISP no la tiene), fabrico una llamada a herramienta
# INEXISTENTE como texto plano en vez de usar el tool-calling real de la API
# -- con tokens de control de su propio vocabulario (<｜｜DSML｜｜tool_calls>,
# barra vertical ancha U+FF5C) que se filtraron directo al cliente. El
# prompt ya le pide no inventar (ver construir_system), pero esto es
# fail-closed en codigo: nunca se le muestra al cliente un intento de
# llamada a herramienta que no paso por el tool-calling real.
_RE_FUGA_TOOL_CALL = re.compile(r"<\s*/?\s*｜+[^>]*>")

# Visto en vivo con DeepSeek (agosto 2026): despues de que una herramienta de
# verificacion devuelve {"verificado": true}, la redaccion final a veces
# repite el valor crudo del campo -- la burbuja del cliente decia
# literalmente "true", sin ninguna frase. RF-07 prohibe mostrar el dato
# crudo; esto es el mismo fail-closed en codigo que _RE_FUGA_TOOL_CALL, para
# un tipo de fuga distinto (no un token de control, sino el propio valor de
# un resultado de herramienta sin redactar).
_RE_RESPUESTA_CRUDA = re.compile(r"^(true|false|null|\d+(\.\d+)?|[\{\[].*[\}\]])$",
                                 re.IGNORECASE)

# UN PASE QUE YA OCURRIO NO SE ANUNCIA, Y UNA PROMESA NO ES UNA RESPUESTA.
#
# Cuando el modelo deriva, el area destino contesta EN ESE MISMO TURNO. Si esa
# respuesta dice "te paso con ventas", el cliente se queda esperando a alguien
# que ya hablo -- y como el turno termina ahi, para el es identico a que la
# derivacion nunca hubiera pasado. Tiene que escribir de nuevo.
#
# Medido tres veces el 08/09/2026, con la derivacion funcionando y confirmada
# en la traza:
#     "Dejame revisar que servicios ofrecemos para contarte bien."
#     "...pero te paso con el equipo de ventas que te asesora."
#     "...pero dejame pasarte con el area de ventas que te confirma."
#
# La instruccion de no hacerlo YA existe, en dos lugares (el resultado de
# derivar_a_area y persona), y se desobedecio igual. PRD 7.4: el prompt guia,
# el codigo garantiza.
#
# NO se detecta por las palabras solas. Escalar a una PERSONA tambien dice "te
# paso con un compañero", y ahi es correcto y obligatorio -- bloquearlo romperia
# un flujo legitimo. La señal que separa los dos casos esta en la TRAZA: si este
# turno ya llamo la herramienta de derivacion, cualquier anuncio de pase a un
# AREA es falso. Eso es un hecho, no una interpretacion.
_RE_ANUNCIA_PASE = re.compile(
    r"\b(te\s+(paso|comunico|conecto|transfiero|derivo)|"
    r"(dejame|permiteme|permitime|voy\s+a)\s+(pasarte|comunicarte|conectarte|derivarte)|"
    r"paso\s+tu\s+caso)\b")
_RE_SOLO_PROMESA = re.compile(
    r"\b((dejame|permiteme|permitime|voy\s+a|deja\s+que)\s+"
    r"(revisar|revise|consultar|consulte|verificar|verifique|confirmar|confirme)|"
    r"dame\s+un\s+momento|ya\s+te\s+(confirmo|aviso|digo))\b")


def _promete_en_vez_de_responder(texto: str, nombres_area: set[str]) -> str | None:
    """
    Por que esta respuesta deja la conversacion muerta, o None si esta bien.

    Solo se llama cuando la traza confirma que este turno YA derivo -- ver el
    comentario de los patrones arriba. Sin ese hecho no se evalua nada, que es
    lo que mantiene fuera del alcance a la escalada hacia una persona.
    """
    plano = _sin_tildes(texto or "")
    if _RE_ANUNCIA_PASE.search(plano) and any(a in plano for a in nombres_area):
        return "anuncia un pase que ya ocurrio"
    if _RE_SOLO_PROMESA.search(plano):
        return "promete revisar algo que ya consulto"
    return None


# LOS PASOS DE SINTONIZACION SALEN DEL CATALOGO O NO SALEN.
#
# Desde el 10/09/2026 las instrucciones de sintonizacion viven en
# 'TenantConfig.guias_tv' y la unica forma de leerlas es la herramienta marcada
# 'consulta_guias_tv'. La instruccion de no escribirlas de memoria esta cuatro
# veces: tres en el prompt del rol y una en la descripcion de la herramienta,
# en mayusculas.
#
# No alcanza. Medido el 10/09/2026 con "no me aparecen los canales en el tv, es
# un Samsung y el cable coaxial entra directo al televisor" -- tres corridas
# del MISMO mensaje: consulto la guia UNA vez, y las otras dos escribio los
# pasos de memoria ("entra al menu, busca la opcion de Canales o Emisoras y
# elige Sintonizacion automatica"). Con 'Kalley' y con TDT consulto siempre.
# La diferencia no es el flujo: es que una marca famosa lo convence de que ya
# sabe, y solo va a buscar la herramienta cuando se siente ignorante.
#
# Lo que entrega de memoria SUENA BIEN, y por eso no se detecta leyendo la
# respuesta -- solo se ve en la traza. PRD 7.4 otra vez: el prompt guia, el
# codigo garantiza.
#
# LA SEÑAL SON DOS COSAS A LA VEZ, NO UNA
#
#   1. que hable de sintonizar, del decodificador o de la cajita
#   2. que ademas DE UN PASO -- una ruta de menu, un boton, una entrada
#
# Con la primera sola, "¿el cable coaxial entra directo al televisor o pasa
# por una cajita?" quedaria marcada como invencion. Y esa pregunta no es un
# desliz: es OBLIGATORIA antes de poder consultar, porque sin saber como esta
# conectado no hay guia que elegir (ver _ejecutar_consulta_guia_tv). Frenarla
# haria girar el turno justo cuando el agente hace lo correcto.
#
# Pedir las dos deja pasar la pregunta y frena el paso a paso, que es lo unico
# que hay que frenar.
_RE_TEMA_SINTONIA = re.compile(
    r"\b(sintoniz\w*|resintoniz\w*|decodificador\w*|tdt|cajita)\b")
_RE_DA_UN_PASO = re.compile(
    r"\b(menu|ajustes|configuracion|opciones|antena|hdmi|"
    r"busqueda\s+automatica|sintonizacion\s+automatica|escane\w+)\b")


# Los codigos de bloqueo que hablan de identidad, y no de otra cosa. Son un
# subconjunto de CODIGOS_DE_BLOQUEO: PRECONDICION_NO_CUMPLIDA o
# LIMITE_DE_CONVERSACION frenan igual, pero no por quien es el cliente.
CODIGOS_DE_IDENTIDAD = frozenset({
    "IDENTIDAD_NO_VERIFICADA", "IDENTIDAD_NO_RESUELTA", "DATO_DEL_EQUIPO_NO_CARGADO"})


def evento_identidad(herramienta, salida, codigo_error: str | None, sesion) -> dict | None:
    """
    Que paso con la identidad en esta llamada, clasificado para el embudo
    (asistente.identidad_eventos). None si la llamada no tiene que ver.

    FASE 1 DE "COMPLETAR EL CICLO DE IDENTIDAD" (23/09/2026). El motor ya frena
    en codigo lo que necesita saber quien es el cliente; lo que pasa despues lo
    decide el modelo, y ahi se pierde un tercio de las conversaciones (16 de
    49 en 45 dias). Para arreglarlo primero hay que verlo, y la traza no
    alcanza: la fila de la herramienta que verifica dice exito=true tanto si
    encontro al cliente como si no --el resultado negativo es un dato, no un
    error-- y ningun lado dice que esperaba el sistema tras un bloqueo.

    Funcion pura y sin PII a proposito: entra el resultado ya calculado y la
    sesion, sale vocabulario fijo. Ni la cedula ni el nombre pasan por aqui.
    Por eso se puede afirmar sin base ni modelo (tests/test_embudo_identidad.py).
    """
    intentos = getattr(sesion, "intentos_verificacion_fallidos", None) if sesion else None
    candidato = bool(sesion is not None and getattr(sesion, "id_cliente_pendiente", None))

    if codigo_error in CODIGOS_DE_IDENTIDAD:
        if codigo_error == "DATO_DEL_EQUIPO_NO_CARGADO":
            # Ya sabemos quien es; lo que falta no lo tiene el cliente.
            paso = "ninguno"
        else:
            paso = "espera_nombre" if candidato else "espera_cedula"
        return {"etapa": "bloqueo", "motivo": codigo_error,
                "siguiente_paso": paso, "intentos": intentos}

    if herramienta is None or not isinstance(salida, dict):
        return None

    if getattr(herramienta, "verifica_identidad", False):
        #  Cerrada en un paso, con la cedula y el numero del cliente
        #  (01/12/2026): es una confirmacion, aunque no la haya dicho el.
        if salida.get("verificado") and salida.get("por_numero"):
            return {"etapa": "confirmacion_ok", "motivo": "numero_del_cliente",
                    "siguiente_paso": "ninguno", "intentos": intentos}
        if salida.get("nombre_a_confirmar") or (candidato and not salida.get("motivo")):
            return {"etapa": "verificacion_ok", "motivo": None,
                    "siguiente_paso": "espera_nombre", "intentos": intentos}
        motivo = salida.get("motivo") or salida.get("error") or "sin resultado"
        etapa = "verificacion_ambigua" if motivo == "ambiguo" else "verificacion_fallo"
        return {"etapa": etapa, "motivo": str(motivo)[:80],
                "siguiente_paso": "espera_cedula", "intentos": intentos}

    if getattr(herramienta, "confirma_identidad", False):
        if salida.get("verificado"):
            return {"etapa": "confirmacion_ok", "motivo": None,
                    "siguiente_paso": "ninguno", "intentos": intentos}
        motivo = salida.get("motivo") or salida.get("error") or "sin resultado"
        return {"etapa": "confirmacion_fallo", "motivo": str(motivo)[:80],
                "siguiente_paso": "espera_cedula", "intentos": intentos}

    return None


def falta_un_dato_de_la_sesion(herramienta: str, faltantes: list[str],
                               sesion) -> tuple[dict, str]:
    """
    (salida, codigo) cuando 'inyectados_obligatorios' no se pudo completar.

    SON DOS CAUSAS DISTINTAS Y LA RESPUESTA NO ES LA MISMA. "Pedile la cedula"
    solo sirve si el problema es que no sabemos QUIEN es. Cuando la sesion ya
    lo sabe --verificada y con id_cliente-- lo que falta es un dato del EQUIPO
    que el ISP nunca cargo, y que el cliente no puede darte por mas cedulas
    que escriba.

    Medido el 15/09/2026 con un cliente sin 'sn_onu': reporta que no tiene
    internet, las herramientas de equipo se bloquean, y se le contesta "para
    revisar tu conexion necesito confirmar tu identidad, ¿me pasas tu cedula?"
    -- a alguien ya verificado. Da la cedula, y vuelve a lo mismo. Nunca se lo
    diagnostica ni se lo guia. No es un borde: 1.299 de 4.163 clientes activos
    no tienen el identificador cargado.

    El nucleo no sabe que 'sn_onu' es un equipo ni tiene por que saberlo. Lo
    que si puede distinguir, sin conocer a ningun tenant, es si la identidad
    ya esta resuelta -- y con eso alcanza para no mandar a pedir un dato que
    no arregla nada.

    Funcion aparte para poder afirmarla sin llamar al modelo: lo que importa
    no es que exista un mensaje, es que diga COSAS DISTINTAS segun el estado.
    """
    identidad_resuelta = bool(sesion is not None
                              and getattr(sesion, "verificado", False)
                              and getattr(sesion, "id_cliente", None))
    if identidad_resuelta:
        return ({"error": "DATO_DEL_EQUIPO_NO_CARGADO",
                 "instruccion_interna":
                     f"'{herramienta}' necesita {', '.join(faltantes)}, y esta "
                     f"cuenta no lo tiene cargado en el sistema. NO le pidas la "
                     f"cedula: ya sabes quien es, y el dato que falta no lo "
                     f"tiene el cliente. Tampoco se lo menciones ni le digas "
                     f"que hubo un problema tecnico. Esa via de revision no "
                     f"esta disponible para el: segui con lo que SI puedas "
                     f"hacer, y si no queda nada, pasa el caso a un colaborador "
                     f"humano."},
                "DATO_DEL_EQUIPO_NO_CARGADO")
    return ({"error": "IDENTIDAD_NO_RESUELTA",
             "instruccion_interna":
                 f"'{herramienta}' consulta datos de UN cliente y la sesion "
                 f"todavia no sabe cual. No la reintentes ni le digas al "
                 f"cliente que hubo un problema tecnico: pedile su numero de "
                 f"cedula y verifica la identidad primero."},
            "IDENTIDAD_NO_RESUELTA")


def nota_de_identidad_al_derivar(sesion) -> str:
    """
    Que se le dice al area que RECIBE una conversacion derivada sobre la
    identidad del cliente. Pura: depende solo del estado de la sesion.

    Existe como funcion aparte para poder afirmarlo sin llamar al modelo --
    el texto va dentro de un mensaje 'system' del handoff, y lo que importa
    no es que el mensaje exista sino que DIGA COSAS DISTINTAS segun el
    estado. Antes era una constante que afirmaba "ya esta verificado"
    pasara lo que pasara.

    Fail-closed: sin sesion se asume NO verificado. Afirmar de mas una
    identidad es el error caro; afirmar de menos solo cuesta una pregunta.
    """
    if sesion is not None and getattr(sesion, "verificado", False):
        return "ya esta verificado, no le pidas la identidad de nuevo"
    return ("NO esta verificado todavia: no sabes quien es y no tienes su "
            "cuenta ubicada, asi que no le digas que si. Si tu rol necesita "
            "la identidad para lo que pidio, pedisela vos en tu propio "
            "contexto")


def _da_pasos_de_sintonizacion(texto: str) -> bool:
    """
    Si esta respuesta le esta dictando al cliente COMO sintonizar.

    No mide si el tema es la television -- mide si ya le esta diciendo que
    apretar. Ver el comentario de arriba para por que hacen falta las dos
    señales y no una.
    """
    plano = _sin_tildes(texto or "")
    return bool(_RE_TEMA_SINTONIA.search(plano) and _RE_DA_UN_PASO.search(plano))


class _LlamadaRecuperada:
    """Una llamada que el modelo pidio en texto en vez de por la API, con la
    misma forma que las de verdad para que el bucle no tenga que distinguirlas."""

    def __init__(self, nombre: str):
        self.nombre = nombre
        self.argumentos = {}


def _llamadas_fugadas(contenido: str, herramientas) -> list:
    """
    Rescata las herramientas que el modelo pidio ESCRIBIENDOLAS en vez de
    usar el tool-calling de la API. DeepSeek lo hace de forma reproducible
    (medido el 15/08/2026: tres veces seguidas sobre el mismo turno), y
    reintentar no lo corrige -- pero el texto dice exactamente que queria:

        <｜｜DSML｜｜invoke name="consultar_estado_ont">

    Descartarlo dejaba al cliente con "No pude terminar de redactar la
    respuesta"; ejecutarlo es hacer lo que el modelo pidio, solo que leyendolo
    de donde lo escribio.

    SOLO se recuperan herramientas SIN argumentos del modelo. Una que los
    necesite (un filtro, la cedula, el area a la que derivar) se ignora a
    proposito: el texto fugado no los trae de forma confiable, y ejecutarla
    con los argumentos vacios seria inventar la consulta. Y solo las que ESE
    rol tiene en su catalogo -- el permiso no lo afloja este rescate.
    """
    nombres = re.findall(r'name="([a-z0-9_]+)"', contenido or "", re.I)
    if not nombres:
        return []
    por_nombre = {h.nombre: h for h in herramientas}
    recuperadas, vistas = [], set()
    for nombre in nombres:
        herr = por_nombre.get(nombre)
        if herr is None or nombre in vistas:
            continue
        if (herr.filtros_verificados or herr.verifica_identidad
                or herr.confirma_identidad or herr.deriva_rol):
            continue
        vistas.add(nombre)
        recuperadas.append(_LlamadaRecuperada(nombre))
    return recuperadas


def _sanitizar(texto: str, nombres_rol=(), tratamiento: str | None = None) -> str:
    limpio = _RE_FUGA_TOOL_CALL.sub("", texto)
    # Tratamiento (tuteo/voseo/usted). Va aca y no en el prompt porque el
    # prompt es guia y esto es garantia -- ver la explicacion larga en
    # nucleo/modelo/tuteo.py. Cual se aplica lo decide el tenant; nucleo/
    # no sabe cual usa ninguna empresa.
    normalizador = tuteo.NORMALIZADORES.get(tratamiento or "")
    if normalizador:
        limpio = normalizador(limpio)
    # Nombres de rol sueltos. Visto en vivo (15/08/2026): al derivar, el
    # modelo escupio 'soporte_tecnico_cliente' como una linea propia en medio
    # del mensaje, y el cliente lo vio. Es el identificador INTERNO del
    # agente, no algo que signifique nada para quien escribe por WhatsApp.
    #
    # Se borra solo cuando ocupa la linea entera: si aparece dentro de una
    # frase, sacarlo dejaria una oracion rota, y eso se lee peor que el
    # nombre. Los nombres salen de la config del tenant, asi que nucleo/
    # sigue sin conocer ninguno.
    for nombre in nombres_rol:
        limpio = re.sub(rf"^\s*{re.escape(nombre)}\s*$", "", limpio, flags=re.M)
    # Y cualquier OTRO identificador interno suelto, aunque no sea un rol de
    # este tenant. Visto el 18/08/2026: el modelo cerro un mensaje con
    # 'colaborador_humano' en su propia linea -- no es un rol declarado, asi
    # que el barrido de arriba no lo tocaba, y el cliente lo leyo.
    #
    # La regla pide guion bajo a proposito: una linea con UNA sola palabra en
    # minusculas y sin espacios puede ser una respuesta legitima ("listo"),
    # pero una con guion bajo es siempre un identificador de codigo. Nadie le
    # escribe 'colaborador_humano' a un cliente por WhatsApp.
    limpio = re.sub(r"^\s*[a-z][a-z0-9]*(?:_[a-z0-9]+)+\s*$", "", limpio, flags=re.M)
    limpio = re.sub(r"\n{3,}", "\n\n", limpio).strip()
    return limpio


def _redactar(referencia_modelo: str, historial: list[dict], temperatura: float,
              razonamiento: str | None = None,
              intentos: int = 3, nombres_rol=(), tratamiento: str | None = None,
              paso_a_otra_area: bool = False, nombres_area: set[str] | None = None) -> str:
    """
    Redaccion final despues de que el modelo ya uso las herramientas que
    necesitaba. Reintenta si viene vacia -- visto en vivo con DeepSeek dos
    veces (agosto 2026): el primer intento post-tool-call a veces devuelve
    contenido en blanco. El primer caso (blanco en el intento INICIAL, sin
    tool calls todavia) ya se reintentaba en responder(); a este, que pasa
    DESPUES de una herramienta real (ej. verificar_identidad_por_cedula), le
    faltaba la misma proteccion -- el cliente se quedaba con una burbuja
    vacia y tenia que escribir de nuevo para obtener respuesta.

    Tambien reintenta si la redaccion es un valor crudo sin frase (ver
    _RE_RESPUESTA_CRUDA) -- mismo motivo que la burbuja vacia: es una
    respuesta que no le sirve al cliente, asi que se trata igual, no como un
    resultado valido que solo hay que sanitizar.
    """
    # El historial del reintento, que NO es el mismo que el del primer intento
    # -- ver el bloque de correccion mas abajo.
    historial_intento = historial
    candidato = ""            # el mejor texto que se llego a redactar

    for intento in range(intentos):
        resp = cliente.chat(referencia_modelo, historial_intento, tools=None,
                            temperatura=temperatura, razonamiento=razonamiento)
        # Cuenta TAMBIEN los intentos fallidos: un turno que gasta tres
        # redacciones en blanco costo tres llamadas, y contar solo la que
        # sirvio escondria justo el caso caro.
        consumo.anotar(referencia_modelo, resp)
        limpio = _sanitizar(resp.contenido, nombres_rol, tratamiento)
        # Tercer motivo para rehacer la redaccion, junto a "vino vacia" y "es
        # un valor crudo": deja la conversacion muerta. Solo se evalua si la
        # traza confirma que este turno YA derivo -- ver _RE_ANUNCIA_PASE.
        muerta = (_promete_en_vez_de_responder(limpio, nombres_area or set())
                  if limpio and paso_a_otra_area else None)
        # Se conserva el ultimo texto que al menos ERA una respuesta, para
        # entregarlo si se agotan los intentos (ver el final de la funcion).
        #
        # UNA PROMESA NO CUENTA COMO CANDIDATO, y esto es una correccion de
        # algo que rompi el 09/09/2026 por la mañana. Al agregar el respaldo
        # escribi la condicion sin excluir 'muerta', asi que el texto que esta
        # misma guarda acababa de rechazar volvia por la puerta de atras y se
        # entregaba igual: la guarda quedo anulada por su propio respaldo.
        #
        # El razonamiento con el que lo escribi era que "una respuesta que
        # anuncia un pase al menos dice algo". Es falso. Las dos dejan al
        # cliente teniendo que escribir de nuevo, y la promesa es PEOR: parece
        # que algo avanzo y no avanzo nada -- le anuncia a alguien que no va a
        # escribir. Medido en el simulador el mismo dia, con el numero
        # 312 000 000, y reportado como "vuelve a ocurrir lo mismo".
        #
        # El respaldo sigue existiendo para lo que si vino a resolver: una
        # redaccion vacia o un valor crudo tras varios intentos.
        if limpio and not _RE_RESPUESTA_CRUDA.match(limpio) and not muerta:
            candidato = limpio
        if not limpio or _RE_RESPUESTA_CRUDA.match(limpio) or muerta:
            # Por que no sirvio. Sin esto, cuando el cliente ve "no pude
            # terminar de redactar" no queda NADA en el log: ni cuantas veces
            # se reintento, ni si el modelo devolvio vacio o un valor suelto,
            # ni --lo mas util-- si en vez de redactar quiso llamar otra
            # herramienta, que es lo que explica un contenido en blanco
            # cuando se pidio sin herramientas. Paso en produccion el
            # 28/08/2026 y no se pudo saber por que.
            # Del texto del modelo se dice su FORMA, no su contenido: puede
            # repetir lo que escribio el cliente.
            registrar("modelo", "redaccion descartada",
                      motivo=muerta or "en_blanco", intento=intento + 1, de=intentos,
                      caracteres=len(resp.contenido or ""),
                      valor_crudo=bool(limpio and _RE_RESPUESTA_CRUDA.match(limpio)),
                      llamadas=[l.nombre for l in (resp.llamadas or [])])

            # EL REINTENTO CAMBIA LA PETICION, no la repite.
            #
            # Hasta ahora se mandaba el historial IDENTICO tres veces y se
            # esperaba un resultado distinto. Con temperatura baja eso casi
            # siempre devuelve lo mismo: medido el 03/09/2026, un turno gasto
            # los tres intentos produciendo exactamente la misma salida, y al
            # cliente le salio el aviso de reintentar.
            #
            # Y el contenido decia POR QUE: el modelo emitia el marcado de una
            # llamada a herramienta como TEXTO. No estaba fallando al redactar
            # -- estaba pidiendo otra herramienta, en una llamada que a
            # proposito va sin herramientas (ya uso las que necesitaba). El
            # comentario de arriba ya lo anticipaba; faltaba actuar sobre eso.
            #
            # Asi que el reintento le dice lo que le falta saber. Se agrega una
            # sola vez y sobre una copia: el historial real no se ensucia con
            # instrucciones de recuperacion que despues viajarian a los turnos
            # siguientes.
            if intento == 0:
                # La correccion es distinta segun POR QUE no sirvio: a una
                # redaccion vacia hay que decirle que escriba; a una que
                # anuncia un pase, que el pase ya lo hizo ella.
                correccion = ("No puedes llamar mas herramientas en este "
                    "paso: ya tienes todo lo que se pudo consultar. "
                    "Escribi AHORA la respuesta para la persona, en "
                    "lenguaje natural y solo con lo que ya sabes. Si algo "
                    "quedo sin resolver, decilo con palabras en vez de "
                    "intentar consultarlo otra vez.")
                if muerta:
                    correccion = ("La derivacion YA se hizo y el area que "
                        "atiende ahora sos VOS: no anuncies que vas a pasar "
                        "la conversacion ni que vas a revisar algo, porque "
                        "eso ya paso y el cliente se queda esperando a "
                        "alguien que no va a escribir. Este mensaje es el "
                        "ultimo del turno. Contesta AHORA con lo que las "
                        "herramientas ya te devolvieron.")
                historial_intento = historial + [{"role": "system",
                                                  "content": correccion}]
        if limpio and not _RE_RESPUESTA_CRUDA.match(limpio) and not muerta:
            limpio, fuga = guardia_salida.verificar(limpio)
            if fuga:
                registrar("salida", "fuga bloqueada en redaccion final",
                          patron=_indice_patron(fuga))
            historial.append({"role": "assistant", "content": limpio})
            return limpio
    # SI HAY ALGO ESCRITO, SE ENTREGA -- aunque no haya pasado la guarda.
    #
    # Esa guarda existe para que el cliente no reciba una promesa vacia. Si
    # ademas lo deja sin NINGUNA respuesta, cambia un mal por uno peor: una
    # respuesta que anuncia un pase al menos dice algo y deja seguir la
    # conversacion; el aviso de "no pude redactar" no dice nada y ademas le
    # pide al cliente que escriba de nuevo.
    #
    # Medido el 09/09/2026: "buenas para una instalacion de telefonia" derivo
    # bien y despues se agotaron los tres intentos -- el cliente se quedo con
    # el aviso generico. La guarda se habia comido la respuesta que existia.
    if candidato:
        registrar("modelo", "se agotaron los intentos, pero habia una redaccion utilizable: "
                            "se entrega esa en vez del aviso", intentos=intentos)
        candidato, fuga = guardia_salida.verificar(candidato)
        if fuga:
            registrar("salida", "fuga bloqueada en la redaccion de respaldo",
                      patron=_indice_patron(fuga))
        historial.append({"role": "assistant", "content": candidato})
        return candidato

    registrar("modelo", "se agotaron los intentos de redaccion -- al cliente le sale el "
                        "aviso de reintentar", intentos=intentos)
    historial.append({"role": "assistant", "content": ""})
    # Sin conjugacion de segunda persona ('podes'/'puedes'/'puede') a
    # proposito: este texto sale de nucleo/, que no sabe -- ni tiene por que
    # saber -- que trato usa cada empresa. El dialecto es dato del tenant
    # (persona.instrucciones_adicionales), y una empresa colombiana que
    # configuro tuteo no puede recibir un voseo rioplatense por un mensaje
    # de error. La primera persona del plural sirve en cualquiera de los tres.
    return "No pude terminar de redactar la respuesta. ¿Lo intentamos de nuevo?"


def responder(config, nombre_rol: str, mensaje: str, historial: list[dict],
              sesion, nota_continuidad: str | None = None,
              origen: str | None = None
              ) -> tuple[str, list[dict], list[dict]]:
    """
    'sesion' es una nucleo.seguridad.verificacion.Sesion (o None si el rol no
    exige verificacion). 'historial' se muta in-place -- el llamador lo
    conserva entre turnos.

    'nota_continuidad': solo la usa nucleo/canales/api.py::atender_turno()
    cuando esta conversacion ya estaba derivada a este rol (via
    derivar_a_area) pero el historial en memoria se perdio -- un reinicio
    del motor, ver _sesion_nueva(). Sin esto, el especialista arranca con
    CERO contexto de por que esta atendiendo, y se vio en vivo (agosto
    2026) que sin esa aclaracion podia derivar de nuevo a otra area sin
    ningun motivo real, solo por no saber que ya estaba en la correcta.

    Devuelve (respuesta, registro_herramientas, medios_pendientes).

    'registro_herramientas': una fila por herramienta invocada este turno --
    nombre, parametros enmascarados, exito, duracion -- para que
    nucleo/canales/api.py lo guarde en asistente.tool_calls despues de
    resolver el conversation_id (que todavia no existe en este punto: la
    conversacion se crea/reusa recien al persistir el turno). Es la base de
    "ver proceso" en /conversaciones: que hizo el agente, en que orden, sin
    que el motor sepa que existe esa pantalla.

    'medios_pendientes': igual problema, mismo motivo -- un archivo generado
    por una herramienta 'agregado' con 'exportable' (ver
    nucleo/herramientas/informes.py) no se puede guardar en asistente.media
    aca porque esa tabla exige conversation_id, que todavia no existe. Casi
    siempre vacia: solo trae algo cuando el turno de verdad genero un
    archivo.
    """
    rol_cfg = config.roles.get(nombre_rol)
    if rol_cfg is None:
        raise ErrorMotor(f"Rol '{nombre_rol}' no existe en la configuracion del tenant.")

    registro: list[dict] = []
    medios_pendientes: list[dict] = []
    # Datos que una herramienta produjo y el cliente TIENE que recibir en este
    # turno (ej. el link del formulario). Se llenan al ejecutar y se comprueban
    # justo antes de contestar -- ver 'campo_obligatorio_en_respuesta'.
    obligatorios: list[str] = []

    # EL CONTEXTO QUE LLEGA ANTES NO REEMPLAZA AL PROMPT DEL AGENTE. atender_turno mete en el
    # historial el resumen de la conversacion anterior (o los ultimos mensajes, tras un
    # reinicio) ANTES de llamar aca; con 'if not historial' a secas, un cliente que vuelve
    # dejaba el historial "no vacio" y el modelo recibia SOLO ese resumen: sin identidad, sin
    # reglas, sin la franja del dia (medido el 09/11/2026: ['system','user','system'] y el
    # unico system era el resumen; contesto "Buenas noches" a las 11:58). Si no hay un system
    # que no sea un resumen, se aparta lo que hay, se arma el preambulo de siempre y se
    # vuelve a poner despues, en el orden en que ocurrio.
    previo: list[dict] = []
    if historial and not any(
            m.get("role") == "system"
            and not str(m.get("content") or "").startswith(resumen_previo.PREFIJO_CONTEXTO)
            for m in historial):
        previo = list(historial)
        historial.clear()

    if not historial:
        historial.append({"role": "system", "content": construir_system(config, nombre_rol)})
        if nota_continuidad:
            historial.append({"role": "system", "content": nota_continuidad})
        # Si la sesion YA venia verificada (lo normal en WhatsApp a partir
        # del segundo mensaje) hay que DECIRLO. El modelo lo deducia solo
        # cuando una herramienta le devolvia datos reales -- señal que
        # desaparece en un rol sin herramientas de datos, como el router:
        # ahi volvia a pedir la cedula de alguien ya verificado, en cada
        # conversacion. Verificado en vivo (agosto 2026).
        if sesion is not None and sesion.verificado:
            # El NOMBRE va en el mensaje a proposito. Sin el, ante "¿vos sabes
            # quien soy?" el modelo no tiene con que contestar y se inventa
            # una explicacion -- visto en vivo (15/08/2026): dijo "tu chat
            # esta asociado a tu cuenta porque escribis desde el WhatsApp que
            # tenes registrado" y "el sistema me confirma que sos el
            # titular", las dos frases fabricadas. Con el nombre a mano puede
            # contestar con la verdad, que ademas es el dato que el cliente
            # esta pidiendo. No es una fuga: es SU propio nombre, y ya se lo
            # dijimos al verificarlo ("el servicio figura a nombre de X").
            # Son DOS preguntas distintas y se contestan distinto. Mezclarlas
            # en una sola regla salio mal (15/08/2026): ante "¿sabes quien te
            # habla?" contestaba "tu identidad quedo verificada antes en esta
            # conversacion" -- cierto, pero le respondia sobre el TRAMITE a
            # alguien que preguntaba por su NOMBRE, teniendolo a mano. Suena a
            # evasiva justo donde el cliente esta midiendo si le hablan a el o
            # a un numero de expediente.
            quien = (f" QUIEN es: el servicio figura a nombre de {sesion.nombre}"
                     " -- si te pregunta si sabes quien te habla, o como se"
                     " llama, dile el nombre, es el dato que esta pidiendo y"
                     " es suyo." if sesion.nombre else "")
            historial.append({"role": "system", "content":
                "Este cliente YA esta verificado: no le pidas la cedula ni "
                f"ningun dato de identidad, sigue directo con lo que necesita.{quien}"
                " COMO se supo es otra cosa: si te pregunta como lo sabes, o "
                "por que no le pediste datos, contestale solo que su identidad "
                "quedo verificada antes en esta misma conversacion. NUNCA "
                "expliques el mecanismo ni inventes uno (no digas que lo "
                "reconociste por su numero, por su chat, ni que 'el sistema lo "
                "confirma') -- si no sabes como se verifico, decilo asi de "
                "simple y ofrecele confirmarlo de nuevo con su cedula."})
        else:
            # EL AGUJERO SIMETRICO DEL DE ARRIBA, y se abrio por el mismo
            # motivo. Arriba se decidio DECIRLE que ya esta verificado porque
            # el modelo solo lo deducia cuando una herramienta le devolvia
            # datos reales. Abajo no se dijo nada -- y sin senal, "no
            # verificado" hay que inferirlo de una AUSENCIA, que es
            # justamente lo que un modelo no hace bien.
            #
            # Lo que produjo (12/09/2026, simulador, conversacion sin
            # verificar): el cliente escribio su cedula y se le contesto "no
            # necesito ese numero, ya tengo tu cuenta ubicada". Las dos
            # mitades falsas: ni la tenia ubicada ni podia. Misma familia que
            # "el sistema me confirma que sos el titular" del 15/08/2026, que
            # es el caso que motivo el mensaje de arriba.
            #
            # Se dice QUE no sabe, nunca QUE HACER: que siga es decision del
            # rol. Un router no verifica (deriva_verificacion) y un rol de
            # venta atiende prospectos que ni siquiera son clientes -- si
            # este mensaje les ordenara pedir la cedula, romperia a los dos.
            historial.append({"role": "system", "content":
                "Este cliente TODAVIA NO esta verificado: no sabes quien es, "
                "no tienes su cuenta ubicada y no conoces su servicio. No "
                "afirmes ninguna de esas tres cosas y no le digas que no "
                "necesitas su documento. Que corresponde hacer ahora lo "
                "decide tu rol; lo que no puedes es dar por sabido lo que no "
                "sabes."})
    historial.extend(previo)

    # LO QUE VIO UNA CAMARA ES CONTEXTO, NO UN MENSAJE PARA REENVIAR.
    #
    # Va JUSTO ANTES del mensaje del usuario, y no arriba con el resto del
    # system, por dos motivos: queda pegada al texto del que habla --asi el
    # modelo no tiene que recordar a que turno se referia-- y solo existe en
    # los turnos que de verdad traen una foto mirada. Un mensaje de texto, una
    # nota de voz o una foto que no se pudo analizar no la ven nunca, y su
    # historial queda byte por byte como estaba.
    #
    # NO QUITA NADA: el analisis sigue entero en el mensaje. Esto agrega una
    # instruccion sobre que hacer con el. Medido en produccion el 05/10/2026,
    # sin esto el modelo le devolvia al cliente varios parrafos
    # describiendole su propio equipo. Ver nucleo/modelo/nota_vision.py para
    # por que vive en el motor y no en la config del tenant.
    nota_foto = nota_vision.nota_para(mensaje)
    if nota_foto:
        historial.append({"role": "system", "content": nota_foto})

    historial.append({"role": "user", "content": mensaje})

    herramientas = herramientas_del_rol(config, rol_cfg)
    catalogo_openai = [_esquema_openai(h) for h in herramientas]

    # --- Habilidades: que procedimientos puede cargar este rol -----------------
    # Solo el INDICE (codigo + cuando usar cada uno), no los pasos. Es barato y
    # va en todos los turnos porque el modelo no puede elegir lo que no sabe que
    # existe; el cuerpo se paga solo cuando llama a cargar_habilidad. Ver
    # nucleo/habilidades/catalogo.py.
    #
    # A diferencia del RAG, esto NO depende del parecido con el mensaje: una
    # habilidad hace falta en situaciones que el mensaje no nombra. Por eso el
    # indice entra siempre y es el modelo, leyendo el disparador, quien decide.
    #
    # Nunca rompe el turno: sin habilidades el agente trabaja como venia
    # trabajando hasta hoy.
    try:
        indice_habilidades = catalogo_habilidades.indice_de(
            config.identidad.slug, nombre_rol)
    except Exception as e:
        registrar("habilidades", "no se pudo leer el indice", error=e)
        indice_habilidades = []

    if indice_habilidades:
        historial.append({"role": "system",
                          "content": catalogo_habilidades.bloque_de_indice(
                              indice_habilidades)})

    # --- RAG: que dice la documentacion interna sobre esto ---------------------
    # Va DESPUES del catalogo de herramientas porque la decision de que hacer
    # cuando el corpus no responde depende de si el rol tiene con que buscar el
    # dato en otro lado.
    #
    # Nunca rompe el turno: si Ollama no responde o la base falla, se sigue sin
    # contexto documental. Peor es no atender.
    #
    # SALVO que el rol tenga una herramienta de documentacion declarada. En ese
    # caso NO se precarga: el modelo la pide cuando la necesita, igual que
    # cualquier otro dato. Ver Herramienta.consulta_documentacion (schema.py)
    # para la medicion que motivo el cambio.
    #
    # La condicion existe para poder migrar rol por rol y volver atras sin
    # tocar codigo: un rol que no declara la herramienta sigue funcionando
    # exactamente como funcionaba.
    #
    # Y TAMPOCO con un aviso del canal (11/11/2026): una ubicacion, un
    # contacto o una reaccion no son una pregunta para la documentacion, y
    # llevan coordenadas o el telefono de un tercero que no tienen por que ir
    # al proveedor de embeddings ni quedar en 'unanswered_queries'. Se trata
    # como si no se hubiera buscado: sin registro y sin el corte de RF-07.
    if (any(getattr(h, "consulta_documentacion", False) for h in herramientas)
            or avisos.es_aviso_con_datos(mensaje)):
        fragmentos, mejor = [], None
        _corpus_es_herramienta = True
    else:
        _corpus_es_herramienta = False
        try:
            fragmentos, mejor = recuperar(config, config.identidad.slug,
                                          nombre_rol, mensaje)
        except Exception as e:
            registrar("rag", "no se pudo recuperar contexto", error=e)
            fragmentos, mejor = [], None

    if fragmentos:
        citar_fuente = rol_cfg.orientado_a != "cliente_final"
        historial.append({"role": "system",
                          "content": bloque_de_contexto(fragmentos, citar_fuente)})
    elif not _corpus_es_herramienta:
        # Con el corpus como herramienta esta rama no corresponde: no se
        # busco nada todavia. El registro de "el corpus no cubre esto" lo hace
        # la herramienta cuando de verdad busca y no encuentra -- si no,
        # quedaria una fila por CADA turno, incluidos los que nunca iban a
        # necesitar documentacion, y ese registro es justamente el que se usa
        # para saber que documentacion falta escribir.
        registrar_sin_resultados(config.identidad.slug, mensaje, nombre_rol, mejor)
        # Solo se corta el turno si NO hay herramientas: ahi no queda nada con
        # que responder y llamar al modelo es pedirle que invente (RF-07).
        #
        # Con herramientas se sigue: "cuanto debe el cliente 1234" no esta en
        # ninguna guia y se responde consultando WispHub. Aplicar el corte a
        # todo dejaria al asistente mudo para la mayoria de las preguntas
        # reales, que es lo contrario de lo que busca la regla. El mensaje
        # configurado lo confirma: habla de "la documentacion disponible".
        if not herramientas:
            respuesta = config.rag.mensaje_sin_resultados.strip()
            historial.append({"role": "assistant", "content": respuesta})
            return respuesta, registro, medios_pendientes

    referencia_decision = config.llm.overrides.get(f"rol:{nombre_rol}",
                                                    config.llm.modelo_por_defecto)
    referencia_redaccion = config.llm.modelo_redaccion or referencia_decision

    # 'exige_verificacion=False' (ver schema.py) es la salida: un cliente_final
    # que TODAVIA NO ES CLIENTE (ej. 'ventas') no tiene nada que verificar
    # contra WispHub, asi que el gate completo queda en 0 para ese rol. Sin
    # este chequeo el codigo bloqueaba la herramienta igual aunque el prompt
    # ya le hubiera dicho al modelo que no hacia falta verificar -- el
    # modelo terminaba recibiendo IDENTIDAD_NO_VERIFICADA sin entender por
    # que, y esa entrada se excluye del registro (ver mas abajo), asi que
    # parecia que no habia intentado nada. Bug real, visto en vivo el
    # 19/08/2026 con el rol 'ventas' recien creado.
    _cliente_final_verificable = (rol_cfg.orientado_a == "cliente_final"
                                  and rol_cfg.exige_verificacion)
    nivel_exigido = nivel_requerido(rol_cfg, config.seguridad) if _cliente_final_verificable else 0
    # Sin un telefono real de por medio, el identificador del canal (ej. un
    # BSUID de WhatsApp) no es un factor de posesion -- cualquiera que
    # escriba desde esa cuenta pasaria la barra igual. Se exige nivel 1 ANTES
    # de cualquier herramienta, no solo de las marcadas sensibles: es la
    # unica forma de saber quien es, y sin esto la conversacion queda para
    # siempre como "sin identificar" en /conversaciones si nunca toca un
    # recurso protegido.
    #
    # Y EL TELEFONO SOLO CUENTA SI RESOLVIO A UN CLIENTE (27/08/2026). Poseer
    # el numero prueba que controlas ESE numero, no que seas un cliente
    # concreto: si no esta vinculado a ninguno, no hay contra que contrastar
    # la posesion y el descuento no se gana. Antes bastaba con que el
    # identificador fuera de digitos, asi que un numero cualquiera --que no es
    # cliente de nadie-- entraba a un rol que exige verificacion con
    # 'nivel_exigido' en 0. Medido: con eso, al primer mensaje se llamo a
    # WispHub y volvieron 300 filas de 7.356 clientes.
    #
    # 'inyectados_obligatorios' ya impide que se filtre un dato de cliente por
    # ahi, pero esto es la otra mitad: las herramientas que NO inyectan
    # identidad seguian abiertas -- entre ellas 'registrar_pedido_wifi', que
    # crea un ticket. Dos capas, como el resto del proyecto (PRD 7.4).
    #
    # No estorba a nadie que ya se identifico: si hay 'id_cliente', la sesion
    # esta verificada y su nivel ya es 1. Y no toca a 'ventas' ni al agente
    # general, que declaran exige_verificacion=False -- un prospecto se sigue
    # atendiendo igual, que es justamente quien nunca va a poder verificarse.
    _posesion_util = (es_factor_de_posesion(sesion.identificador_canal)
                      and bool(getattr(sesion, "id_cliente", None))) if sesion else False
    if _cliente_final_verificable and sesion is not None and not _posesion_util:
        nivel_exigido = max(nivel_exigido, 1)

    # Cache DENTRO DE ESTE TURNO: {(nombre, argumentos_del_modelo) -> (salida,
    # codigo_error)}. Visto en vivo (agosto 2026, diagnostico de SmartOLT): el
    # modelo a veces pide la MISMA consulta de solo lectura dos veces en el
    # mismo turno (dos iteraciones del bucle de abajo), sin que haya pasado
    # nada nuevo que justifique repetirla -- duplica la latencia y el consumo
    # de la API externa sin agregar dato alguno. Solo aplica a solo_lectura:
    # una escritura nunca se sirve de una copia vieja.
    cache_turno: dict[tuple[str, str], tuple[object, str | None]] = {}
    # Que herramientas ya recibieron el empujon de 'sugerir_cuando_disponible'
    # en este turno -- ver el bloque despues del for de abajo.
    ya_sugeridas_este_turno: set[str] = set()

    hubo_llamadas = False
    # Se enciende si la conversacion cambia de rol A MITAD de este turno
    # (ver el bloque de derivacion, mas abajo) y ya no se apaga: de ahi en
    # mas, todo lo que haga el especialista sale del mensaje de entrada que
    # recibio la puerta, no de algo que el cliente le haya dicho a EL.
    # Lo usa 'Herramienta.exige_turno_propio'.
    derivado_en_este_turno = False
    # Cuantas herramientas se habian llamado cuando la conversacion cambio de
    # area, para poder saber si el area NUEVA consulto algo o contesto sin
    # mirar nada. Ver el reintento de 'el area que entro no consulto nada'.
    registro_al_derivar = 0
    # Dos vueltas y no una: medido el 09/09/2026 sobre el caso real, con una
    # sola el area consulto en 2 de 3 corridas y en la tercera volvio a
    # contestar sin mirar nada. Cada vuelta cuesta una llamada al modelo
    # (~2s) y solo se paga cuando ya se sabe que la respuesta iba a ser
    # inservible, asi que es barata comparada con lo que evita.
    reintentos_area_sin_consultar = 0
    # LA GUIA DE SINTONIZACION, SI ESTE ROL LA TIENE.
    #
    # Se busca una sola vez y no dentro del bucle: el catalogo del rol no
    # cambia a mitad de turno, y calcularlo en cada vuelta invita a que las dos
    # copias se separen. 'None' quiere decir que este rol no atiende
    # television -- y entonces la guarda entera no le aplica.
    herramienta_guia_tv = next(
        (h for h in herramientas if getattr(h, "consulta_guias_tv", False)), None)
    # Se enciende cuando la herramienta devolvio UNA GUIA DE VERDAD, no con
    # que figure en la traza: una llamada sin 'tipo_conexion' responde
    # "preguntale como esta conectado" y no trae ni un paso. Ver _pedir_la_guia.
    guia_tv_resuelta = False
    reintentos_sin_guia_tv = 0
    # Los nombres de area, para detectar un anuncio de pase. Se arman una sola
    # vez y no en la llamada a _redactar (donde estaban): el bucle tambien los
    # necesita ahora, y calcularlos dos veces invita a que se separen.
    _areas_conf = {_sin_tildes(n) for n in config.roles} | {
        _sin_tildes(getattr(r, "area", "") or "") for r in config.roles.values()}
    nombres_area_conf = {a for a in _areas_conf if a}
    iteraciones = 0

    def _otra_vuelta(motivo: str, intento: int, instruccion: str) -> None:
        """
        El mecanismo, sin la condicion: una vuelta mas del bucle CON el
        catalogo todavia disponible, mas la instruccion de que le falta.

        Es la unica capa donde puede entrar informacion nueva. La redaccion
        final corre sin herramientas, asi que pedirle ahi que reescriba
        devuelve la misma frase -- medido byte a byte el 09/09/2026.

        Quien llama pone la CONDICION y su propio contador; esto pone la
        vuelta. Son dos guardas con disparadores que no se parecen (un area
        que entro sin consultar, una respuesta que dicta pasos que no leyo)
        y un solo remedio.
        """
        nonlocal iteraciones
        iteraciones -= 1              # no se le cobra al presupuesto del turno
        registrar("modelo", "se le da otra vuelta con su catalogo",
                  rol=nombre_rol, motivo=motivo, intento=intento, de=2)
        historial.append({"role": "system", "content": instruccion})

    def _pedir_que_consulte(motivo: str) -> bool:
        """
        Otra vuelta del bucle para el area que acaba de entrar por derivacion
        y no consulto nada. Devuelve si se concedio.

        Vive en una funcion y no repetido en los dos sitios donde hace falta
        porque son DOS caminos distintos al mismo problema -- el area contesta
        una promesa, o no contesta nada-- y el 09/09/2026 arregle solo el
        primero. El humo cazo el segundo esa misma tarde: sin la linea de
        '[modelo] entro por derivacion...' en el log, se ve que el reintento
        ni siquiera se evaluo.
        """
        nonlocal reintentos_area_sin_consultar
        if not (derivado_en_este_turno
                and len(registro) == registro_al_derivar
                and reintentos_area_sin_consultar < 2):
            return False
        reintentos_area_sin_consultar += 1
        _otra_vuelta(
            motivo, reintentos_area_sin_consultar,
            f"El area que atiende sos VOS y ya es tu turno: el cliente no va a "
            f"escribir de nuevo, asi que no anuncies que lo vas a pasar con "
            f"nadie. Todavia no consultaste nada. USA AHORA tus herramientas "
            f"para buscar lo que te falta y despues contesta. Disponibles: "
            f"{', '.join(h.nombre for h in herramientas)}.")
        return True

    def _pedir_la_guia() -> bool:
        """
        La respuesta dicta pasos de sintonizacion y la guia no se leyo.
        Devuelve si se concedio otra vuelta.

        LAS TRES CONDICIONES, y ninguna sobra:

          - el rol TIENE la herramienta. Sin esto, un rol que no atiende
            television pagaria vueltas por una guarda que no le toca.
          - la guia NO se resolvio en este turno. No alcanza con que la
            herramienta figure en la traza: cuenta haber obtenido una guia
            de verdad ('guia_encontrada'). Una llamada sin 'tipo_conexion'
            devuelve "preguntale como esta conectado" y no trae ni un paso,
            asi que seguir de largo despues de esa seria inventar igual.
          - la respuesta ya esta dictando pasos (_da_pasos_de_sintonizacion).

        DOS VUELTAS, igual que el otro. La segunda existe porque la primera
        puede perderse sola: DeepSeek a veces escribe la llamada como texto
        con sus tokens de control en vez de usar el tool-calling, y esta en
        particular no se puede rescatar -- '_llamadas_fugadas' solo recupera
        herramientas SIN argumentos, y esta necesita 'tipo_conexion'. Visto
        el 10/09/2026: 'crudo=<...invoke name="consultar_guia_sinto'. La
        intencion existia y se perdio en el camino.

        Y SI DESPUES DE LAS DOS SIGUE SIN CONSULTAR, no se le abre la puerta:
        la instruccion le dice que sin la guia no hay pasos que dar y que
        pregunte como esta conectado. Preguntar es una respuesta util; una
        ruta de menu inventada manda al cliente a buscar una opcion que su
        televisor no tiene.
        """
        nonlocal reintentos_sin_guia_tv
        if not (herramienta_guia_tv is not None
                and not guia_tv_resuelta
                and reintentos_sin_guia_tv < 2):
            return False
        reintentos_sin_guia_tv += 1
        _otra_vuelta(
            "pasos_de_sintonizacion_sin_guia", reintentos_sin_guia_tv,
            f"NO escribas pasos de sintonizacion todavia: los que tenes en la "
            f"cabeza no son los de esta empresa y pueden mandar al cliente a "
            f"una opcion que su televisor no tiene. La UNICA fuente es "
            f"'{herramienta_guia_tv.nombre}'. Si ya sabes como esta conectado, "
            f"llamala AHORA con tipo_conexion='directo' (mas 'marca' si el "
            f"cliente la dijo) o tipo_conexion='tdt'. Si todavia no lo sabes, "
            f"no adivines: preguntale si el cable coaxial entra directo al "
            f"televisor o si pasa antes por una cajita, y no le des ningun "
            f"paso en este mensaje.")
        return True

    # Los reintentos por una llamada mal escrita se cuentan APARTE (ver mas
    # abajo): son un error de formato del modelo, no trabajo hecho, y
    # cobrarselos al presupuesto de iteraciones deja al turno sin margen para
    # terminar lo que estaba haciendo. Con tope propio para que no giren solos.
    reintentos_fuga = 0
    while iteraciones < config.llm.limite_iteraciones_agente:
        iteraciones += 1
        resp = cliente.chat(referencia_decision, historial,
                            tools=catalogo_openai or None,
                            temperatura=config.llm.temperatura,
                            razonamiento=config.llm.razonamiento)
        consumo.anotar(referencia_decision, resp)

        if not resp.llamadas:
            # Antes de decidir nada: si el modelo pidio herramientas
            # escribiendolas en vez de usar la API, se ejecutan igual. Ver
            # _llamadas_fugadas -- es reproducible con DeepSeek y reintentar
            # no lo corrige, pero el texto dice exactamente que queria.
            rescatadas = _llamadas_fugadas(resp.contenido, herramientas)
            if rescatadas:
                registrar("motor", "el modelo escribio llamadas en vez de invocarlas; se "
                                   "ejecutan igual", llamadas=[l.nombre for l in rescatadas])
                resp.llamadas = rescatadas
                resp.contenido = ""

        if not resp.llamadas:
            # La decision se toma sobre el texto YA LIMPIO, no sobre el crudo.
            # DeepSeek a veces no usa el tool-calling de la API y escribe la
            # llamada como texto con sus tokens de control
            # ('<｜｜DSML｜｜invoke name="consultar_estado_ont">'). Eso llega
            # aca con 'llamadas' vacio y 'contenido' lleno, y medido sobre el
            # crudo parecia "ya no pide mas herramientas" -- el motor pasaba a
            # redactar cuando el modelo todavia queria medir. En la redaccion
            # las herramientas ya estan apagadas, asi que lo repetia, se
            # limpiaba a vacio, y el cliente terminaba viendo "No pude
            # terminar de redactar la respuesta". Reproducido en vivo el
            # 15/08/2026 con una falla de TV, tres veces seguidas.
            limpio = _sanitizar(resp.contenido, config.roles,
                                config.persona.normalizar_tratamiento)
            if limpio:
                # VA PRIMERO, y antes de la bifurcacion por 'hubo_llamadas'.
                #
                # Los dos caminos de abajo terminan el turno: uno devuelve el
                # texto tal cual y el otro pasa a la redaccion final, que corre
                # SIN catalogo. Cualquiera de los dos entrega los pasos
                # inventados, asi que la unica forma de que el chequeo sirva es
                # que este arriba de los dos.
                #
                # Y no depende de que haya consultado otras cosas: el caso
                # medido llamo cinco herramientas antes de improvisar la
                # sintonizacion, y uno donde ya sepa por el historial como esta
                # conectado puede improvisarla sin llamar ninguna.
                if _da_pasos_de_sintonizacion(limpio) and _pedir_la_guia():
                    continue
                if not hubo_llamadas:
                    limpio, fuga = guardia_salida.verificar(limpio)
                    if fuga:
                        registrar("salida", "fuga bloqueada", rol=nombre_rol,
                                  patron=_indice_patron(fuga))
                    limpio = _con_obligatorios(limpio, obligatorios)
                    historial.append({"role": "assistant", "content": limpio})
                    return limpio, registro, medios_pendientes
                # EL AREA QUE ACABA DE ENTRAR CONTESTO SIN MIRAR NADA
                #
                # Medido el 09/09/2026 con "hola buenas para instalar un
                # servicio de telefonia" (numero 312 000 000, y reproducido 3
                # de 3 contra produccion): la puerta derivo bien a ventas,
                # ventas contesto "Dejame pasarte con el area de ventas" -- un
                # pase a si misma-- y NO llamo consultar_servicios_ofrecidos,
                # que tiene en su catalogo y es la que sabe si hay telefonia.
                #
                # Hasta aca eso caia directo en la redaccion final, y ahi la
                # guarda de "no anuncies un pase que ya ocurrio" rechazaba las
                # tres redacciones seguidas. Pero rechazar texto no crea el
                # dato que nadie fue a buscar: los tres intentos devolvieron
                # EXACTAMENTE la misma frase. El reintento estaba en la capa
                # equivocada -- se le pedia reescribir cuando lo que le
                # faltaba era consultar.
                #
                # Aca se le da una vuelta mas del bucle CON el catalogo
                # todavia disponible, que es la unica capa donde puede entrar
                # informacion nueva. Una sola vez, y solo si contesto una
                # promesa sin haber consultado nada: un area que contesta bien
                # de una, o que de verdad no necesita consultar, no paga nada.
                if (_promete_en_vez_de_responder(limpio, nombres_area_conf)
                        and _pedir_que_consulte("derivado_promete_sin_consultar")):
                    continue
                break  # ya no pide mas herramientas: pasa a redaccion final
            if _RE_FUGA_TOOL_CALL.search(resp.contenido or "") and reintentos_fuga < 2:
                # Queria seguir usando herramientas y lo escribio mal: se le
                # da otra vuelta del bucle, con el catalogo todavia
                # disponible, en vez de mandarlo a redactar sin los datos.
                reintentos_fuga += 1
                iteraciones -= 1
                continue
            if hubo_llamadas:
                # EL OTRO CAMINO AL MISMO PROBLEMA, y el que se me escapo.
                #
                # El area entro por derivacion, no consulto nada y ademas no
                # escribio nada. Se iba directo a la redaccion final -- que
                # corre sin catalogo-- y ahi el modelo solo podia inventar una
                # promesa: los tres intentos la produjeron identica y el
                # cliente termino con el aviso de reintentar.
                #
                # Medido el 09/09/2026 contra la config v132. El sintoma en el
                # log es la AUSENCIA de la linea de reintento: no es que
                # fallara, es que no se evaluaba.
                if _pedir_que_consulte("derivado_sin_respuesta_ni_consulta"):
                    continue
                break  # sin texto pero ya hubo tools: igual pasa a redaccion final
            # Sin texto y sin tool call en el primer intento: visto en vivo con
            # DeepSeek en el primer turno de una conversacion nueva (respuesta
            # en blanco, el cliente tenia que reescribir el mismo mensaje para
            # obtener contestacion). Se reintenta en vez de devolverle al
            # cliente una burbuja vacia -- acotado por 'limite_iteraciones_agente'.
            continue

        hubo_llamadas = True
        tool_calls = [_tool_call_a_dict(l.nombre, l.argumentos, f"call_{i}")
                     for i, l in enumerate(resp.llamadas)]
        historial.append({"role": "assistant", "content": resp.contenido,
                          "tool_calls": tool_calls})

        for i, llamada in enumerate(resp.llamadas):
            herramienta = next((h for h in herramientas if h.nombre == llamada.nombre), None)
            t0 = time.monotonic()
            codigo_error = None
            # Se inicializa para TODA llamada, no solo para la rama que mide:
            # la traza se arma mas abajo para cualquiera de los caminos de
            # despacho, y una accion que salio por otra rama tiene que llegar
            # ahi con la medicion en None, no sin definir.
            medicion_previa = None
            # True solo si esta llamada quedo PROPUESTA (aprobacion_humana):
            # no hubo efecto, asi que no hay nada que verificar despues.
            quedo_propuesta = False

            if herramienta is None:
                # El catalogo que vio el modelo ya estaba acotado al rol, pero
                # puede inventar un nombre -- el permiso lo decide el codigo.
                salida = {"error": f"El rol '{nombre_rol}' no tiene la "
                                   f"herramienta '{llamada.nombre}'."}
                codigo_error = "HERRAMIENTA_DESCONOCIDA"
            elif herramienta.verifica_identidad:
                # Se ofrece SIEMPRE, este o no verificada la sesion todavia --
                # es justamente como se verifica. Nunca pasa por el gate.
                salida = _ejecutar_verificacion(herramienta, sesion, llamada.argumentos,
                                                config.identidad.slug,
                                                getattr(config, "autenticacion", None))
            elif herramienta.confirma_identidad:
                # Idem: tiene que poder llamarse ANTES de que la sesion este
                # verificada -- es lo que la termina de verificar.
                salida = _ejecutar_confirmacion(sesion, llamada.argumentos)
            elif herramienta.consulta_planes_venta:
                # tipo 'interno', igual que las de arriba: no llama a ninguna
                # API, solo lee TenantConfig.planes_venta. Nunca pasa por el
                # gate de identidad -- no revela ningun dato de cliente, solo
                # el catalogo de planes que un humano ya decidio publicar.
                salida = _ejecutar_consulta_planes_venta(config, llamada.argumentos)
            elif herramienta.consulta_servicios_ofrecidos:
                # Misma familia: lee config, sin red y sin datos de cliente.
                # Que vende la empresa es igual para todo el mundo, asi que
                # tampoco pasa por el gate de identidad.
                salida = _ejecutar_consulta_servicios_ofrecidos(config, llamada.argumentos)
            elif herramienta.consulta_parrilla:
                # Idem. La parrilla es unica para todos los planes con TV, asi
                # que la respuesta no depende de quien pregunta ni de su plan.
                salida = _ejecutar_consulta_parrilla(config, llamada.argumentos)
            elif herramienta.consulta_guias_tv:
                # Fuera del gate por el mismo motivo: como se sintoniza un
                # televisor Samsung es igual para todo el mundo. No menciona a
                # ningun cliente ni depende de su plan.
                salida = _ejecutar_consulta_guia_tv(
                    config, llamada.argumentos, sesion)
                # Solo cuenta si TRAJO una guia. Sin 'tipo_conexion' la
                # herramienta contesta "preguntale como esta conectado", que
                # es correcto pero no es un procedimiento: dar por consultada
                # esa llamada dejaria la puerta abierta a inventar los pasos
                # justo despues. Y con el catalogo vacio devuelve el
                # fail-closed de _sin_guia, que tampoco es una guia.
                if isinstance(salida, dict) and salida.get("guia_encontrada"):
                    guia_tv_resuelta = True
            elif herramienta.consulta_documentacion:
                # Fuera del gate: una guia de procedimientos no menciona a
                # ningun cliente. Ver el porque del cambio entero en
                # Herramienta.consulta_documentacion (schema.py).
                salida = _ejecutar_consulta_documentacion(
                    config, nombre_rol, llamada.argumentos)
            elif herramienta.carga_habilidad:
                # Fuera del gate por el mismo motivo que las de arriba: un
                # procedimiento no menciona a ningun cliente. Y hace falta
                # justo antes de verificar -- el procedimiento puede ser el
                # que explica COMO pedir la verificacion.
                salida = _ejecutar_carga_habilidad(config, nombre_rol, llamada.argumentos)
            elif herramienta.tipo == "interno" and herramienta.entrega_horario_de_atencion:
                # Fuera del gate: el horario de atencion es igual para todos y no menciona a
                # ningun cliente. Un prospecto, o alguien que todavia no verifico, tiene
                # derecho a saber hasta que hora lo atienden (09/11/2026: un cliente
                # pregunto "hasta que hora laboran?" y no habia de donde contestarlo).
                salida = ejecutor_horario.horario_de_atencion(
                    herramienta, llamada.argumentos, config.identidad.slug,
                    config.variables_tenant, catalogo=config.herramientas)
            elif (rol_cfg.orientado_a == "cliente_final" and (sesion is None or sesion.nivel < nivel_exigido)
                  # Excepcion: 'derivar_a_area' hacia un area que declara
                  # exige_verificacion=False (ej. 'ventas') tiene que poder
                  # llamarse SIN estar verificado -- es justamente la salida
                  # para alguien que nunca va a poder verificarse porque
                  # todavia no es cliente. Sin esto, el gate bloqueaba la
                  # derivacion misma antes de que pudiera llegar al area que
                  # no la necesita: bug real, visto en vivo el 19/08/2026 --
                  # el modelo intentaba derivar, recibia IDENTIDAD_NO_VERIFICADA
                  # (que se excluye del registro, ver mas abajo, asi que
                  # parecia que no habia intentado nada) y terminaba
                  # inventando una excusa en vez de la derivacion real.
                  and not (herramienta.deriva_rol
                          and not config.roles.get(
                              (llamada.argumentos or {}).get("area"), rol_cfg
                          ).exige_verificacion)):
                salida = {"error": "IDENTIDAD_NO_VERIFICADA",
                         "instruccion_interna": "No muestres ningun dato. "
                             "Pidele al cliente el dato que falta para "
                             "verificar su identidad antes de continuar."}
                codigo_error = "IDENTIDAD_NO_VERIFICADA"
            elif herramienta.deriva_rol:
                # Despues del gate a proposito, pero el gate en si mismo ya
                # sabe dejar pasar esta llamada sin identidad verificada
                # cuando el area de destino no la exige (ver la excepcion
                # en el gate mas arriba, y Rol.exige_verificacion/
                # deriva_verificacion en schema.py) -- 19/08/2026: la
                # verificacion se movio del router a cada especialista, asi
                # que 'derivar_a_area' tiene que poder ejecutarse ANTES de
                # que nadie este verificado.
                salida = _ejecutar_derivacion(herramienta, sesion, llamada.argumentos, nombre_rol)
            elif herramienta.exige_turno_propio and derivado_en_este_turno:
                # Fail-closed: la conversacion llego a esta area en este
                # mismo turno y la puerta declaro que el cliente NO dijo que
                # servicio se le cayo. Una accion que le interrumpe el
                # servicio no puede salir de un reporte ambiguo -- podria
                # estar cortandole justo el que si le andaba (ver
                # 'exige_turno_propio' en schema.py).
                salida = {"error": "FALTA_HABLAR_CON_EL_CLIENTE",
                         "instruccion_interna": "Esta conversacion acaba de "
                             "llegar a tu area y el cliente todavia no te "
                             f"escribio a vos: '{herramienta.nombre}' le "
                             "interrumpe el servicio, asi que no la puedes "
                             "usar en este turno. Primero MIDE lo que puedas "
                             "(estado del equipo, señal, ping) y preguntale "
                             "lo que ningun sistema te dice -- en cuantos "
                             "aparatos le falla, si tiene alguno por cable. "
                             "Con lo que responda decides si esto sigue "
                             "haciendo falta."}
                codigo_error = "FALTA_HABLAR_CON_EL_CLIENTE"
            elif herramienta.sondea_api:
                # Colaborador (ADMIN, gateado en la capa web -- ver
                # nucleo/canales/api.py), nunca cliente_final: el gate de
                # identidad de arriba no aplica a este rol para empezar.
                salida = _ejecutar_sondeo(llamada.argumentos, config.identidad.slug)
            elif herramienta.propone_herramienta:
                quien = sesion.identificador_canal if sesion else "desconocido"
                salida = _cancelada_por_cambio_de_control(herramienta.nombre)
                if salida is not None:
                    codigo_error = "CAMBIO_DE_CONTROL"
                else:
                    salida = _ejecutar_propuesta(llamada.argumentos, config.identidad.slug, quien)
            elif (herramienta.exige_declaracion is not None
                  and (declarado := _declaracion_no_alcanza(herramienta, llamada.argumentos)) is not None):
                # Fail-closed en codigo -- ver Declaracion en schema.py. Va
                # ANTES de 'exige_previas' a proposito: si el sintoma que el
                # cliente reporto no corresponde a esta accion, mandarlo a
                # correr diagnosticos primero lo empuja justo a lo contrario
                # de lo que se quiere (los diagnosticos VAN a salir bien, y
                # eso lo convence de insistir).
                d = herramienta.exige_declaracion
                salida = {"error": "DECLARACION_NO_ALCANZA",
                          "instruccion_interna":
                              (f"Declaraste {d.param}="
                               f"{declarado or '(nada)'} y '{herramienta.nombre}' "
                               f"solo corresponde para {', '.join(d.aceptados)}. "
                               + (d.si_no_alcanza or
                                  "No la reintentes con otro valor: segui el "
                                  "camino que corresponde a lo que el cliente "
                                  "dijo de verdad."))}
                codigo_error = "DECLARACION_NO_ALCANZA"
            elif (faltantes := _previas_no_cumplidas(herramienta, historial)):
                # Fail-closed en codigo, no aprobacion humana -- ver
                # Precondicion en schema.py. Ninguna herramienta actual la
                # necesita salvo 'reiniciar_ont'; generico por si aparece
                # otra accion con el mismo requisito.
                salida = {"error": "PRECONDICION_NO_CUMPLIDA",
                         "instruccion_interna": "Todavia no ejecutaste (o no "
                             "dio un resultado favorable) esto antes de "
                             f"intentar '{herramienta.nombre}': "
                             f"{', '.join(faltantes)}. Llamalas primero -- "
                             "si el resultado no es favorable, esta "
                             "herramienta no es el siguiente paso, sigue el "
                             "protocolo alternativo en vez de insistir."}
                codigo_error = "PRECONDICION_NO_CUMPLIDA"
            elif herramienta.limite_por_conversacion is not None and _veces_ejecutada(
                    herramienta, historial) >= herramienta.limite_por_conversacion:
                salida = {"error": "LIMITE_DE_CONVERSACION",
                         "instruccion_interna": f"'{herramienta.nombre}' ya se "
                             "uso el maximo de veces permitidas en esta "
                             "conversacion. No la repitas -- si el cliente "
                             "insiste, dile que un colaborador humano va a "
                             "seguir el caso."}
                codigo_error = "LIMITE_DE_CONVERSACION"
            elif herramienta.aprobacion_humana:
                # Mecanismo NUEVO (18/08/2026), separado de
                # 'requiere_confirmacion' -- ver el comentario de
                # aprobacion_humana en schema.py sobre por que no se reuso
                # ese campo. Despues del gate de identidad y de
                # precondiciones/limite: no tiene sentido proponer una
                # accion que de entrada no se podria ejecutar.
                quien = sesion.identificador_canal if sesion else "desconocido"
                salida = _cancelada_por_cambio_de_control(herramienta.nombre)
                if salida is not None:
                    codigo_error = "CAMBIO_DE_CONTROL"
                else:
                    salida = _ejecutar_propuesta_de_accion(
                        herramienta, sesion, llamada.argumentos,
                        config.identidad.slug, nombre_rol, quien,
                        config=config, historial=historial, origen=origen)
                    quedo_propuesta = True
            else:
                clave_cache = (herramienta.nombre,
                              json.dumps(llamada.argumentos or {}, sort_keys=True))
                if herramienta.solo_lectura and clave_cache in cache_turno:
                    salida, codigo_error = cache_turno[clave_cache]
                else:
                    # La medicion de ANTES se toma aca, pegada a la accion, y
                    # no de lo que el modelo haya consultado antes: asi el
                    # punto de partida es siempre el mismo instante y no
                    # depende de que herramientas se le ocurrio pedir.
                    if herramienta.verificacion and not herramienta.solo_lectura:
                        medicion_previa = medir_para_verificar(
                            config, herramienta.verificacion, sesion,
                            config.identidad.slug, config.variables_tenant)
                    try:
                        # D25: lo ultimo antes de un efecto que escribe. Una
                        # lectura no pregunta.
                        if not herramienta.solo_lectura:
                            cancelada = _cancelada_por_cambio_de_control(herramienta.nombre)
                            if cancelada is not None:
                                raise _AccionCancelada(cancelada)
                        crudo = _ejecutar_tool(herramienta, sesion, llamada.argumentos,
                                              config.identidad.slug, config.variables_tenant,
                                              origen=origen)
                        _recuperar_campos_de_sesion(sesion, herramienta, crudo)
                        formato_pedido = (llamada.argumentos or {}).get("formato")
                        if (herramienta.tipo == "agregado" and herramienta.exportable
                                and isinstance(crudo, dict) and "error" not in crudo
                                and formato_pedido in _GENERADORES_INFORME):
                            # El archivo lo arma el codigo a partir del MISMO
                            # 'crudo' que ya se iba a redactar en texto -- el
                            # modelo no aporta ni ve un solo dato nuevo, solo
                            # el identificador para poder mencionarlo. Un
                            # fallo aca (ej. falta la libreria) no tumba el
                            # turno: 'error_archivo' queda en 'crudo' y el
                            # modelo puede avisar que el archivo no se pudo
                            # generar, en vez de fingir que si (RF-07).
                            generar, mime = _GENERADORES_INFORME[formato_pedido]
                            try:
                                archivo = generar(crudo.get("interpretacion", ""), crudo)
                                media_id = str(uuid.uuid4())
                                medios_pendientes.append({
                                    "media_id": media_id,
                                    "tipo": "document",
                                    "mime": mime,
                                    "contenido": archivo,
                                    "descripcion": crudo.get("interpretacion", ""),
                                })
                                crudo["archivo_id"] = media_id
                            except informes.ErrorInforme as e:
                                crudo["error_archivo"] = str(e)
                        salida = listas_blancas.filtrar_campos(rol_cfg, herramienta.nombre, crudo)
                        if herramienta.campos_texto_libre:
                            salida = redaccion.redactar_campos(
                                salida, herramienta.campos_texto_libre)
                        # Ver _codigo_error_de_pedido_wifi/_codigo_error_de_
                        # reporte_pago: la llamada salio bien (no hubo
                        # excepcion), pero un pedido de WiFi invalido o un
                        # comprobante de pago incompleto no pueden quedar
                        # como un 'exito' comun -- 'escalar_al_completar' lo
                        # tomaria como listo para ejecutar. Codigo propio y
                        # no un 'error' en 'salida': el modelo SIGUE viendo
                        # los campos tal cual los devolvio la herramienta,
                        # esto solo cambia como lo lee escalada_forzada().
                        codigo_error = (_codigo_error_de_pedido_wifi(herramienta, crudo)
                                        or _codigo_error_de_reporte_pago(herramienta, crudo))
                    except _AccionCancelada as e:
                        salida, codigo_error = e.args[0], "CAMBIO_DE_CONTROL"
                    except FaltaIdentidadEnSesion as e:
                        # No es un fallo del sistema: es la proteccion haciendo
                        # su trabajo. Se le dice al modelo QUE hacer en vez de
                        # dejarlo anunciar una averia que no existe. Codigo
                        # propio para poder contarlo aparte en la auditoria:
                        # esto tiene que poder verse.
                        #
                        # PERO SON DOS CAUSAS DISTINTAS Y LA RESPUESTA NO ES LA
                        # MISMA. "Pedile la cedula" solo sirve si el problema es
                        # que no sabemos QUIEN es. Cuando la sesion YA lo sabe
                        # --verificada y con id_cliente-- lo que falta es un
                        # dato del EQUIPO que el ISP nunca cargo, y que el
                        # cliente no puede darte por mas cedulas que escriba.
                        #
                        # Medido el 15/09/2026 con un cliente sin 'sn_onu':
                        # reporta que no tiene internet, las herramientas de
                        # equipo se bloquean, y se le contesta "para revisar tu
                        # conexion necesito confirmar tu identidad, ¿me pasas tu
                        # cedula?" -- a alguien ya verificado. Da la cedula, y
                        # vuelve a lo mismo. Nunca se lo diagnostica ni se lo
                        # guia. No es un borde: 1.299 de 4.163 clientes activos
                        # no tienen el identificador cargado.
                        #
                        # El nucleo no sabe que 'sn_onu' es un equipo ni tiene
                        # por que saberlo. Lo que si puede distinguir, sin
                        # conocer a ningun tenant, es si la identidad ya esta
                        # resuelta -- y con eso alcanza para no mandar a pedir
                        # un dato que no arregla nada.
                        salida, codigo_error = falta_un_dato_de_la_sesion(
                            e.herramienta, e.faltantes, sesion)
                    except AutonomiaDetenida as e:
                        # El interruptor de esta empresa esta tirado. Al modelo
                        # se le dice que NO lo intente de nuevo y que no invente
                        # una averia: lo que pasa es que alguien apago la
                        # autonomia a proposito, y el camino que queda es una
                        # persona.
                        salida = {"error": interruptor.CODIGO_BLOQUEO,
                                  "instruccion_interna":
                                      "Las acciones automaticas de esta empresa "
                                      "estan detenidas por una decision de "
                                      "operacion. NO reintentes esta herramienta "
                                      "ni ninguna otra que ejecute algo. No le "
                                      "digas al cliente que hay una falla del "
                                      "sistema: deci que esto lo va a seguir un "
                                      "colaborador y segui atendiendo lo que si "
                                      "puedas consultar."}
                        codigo_error = interruptor.CODIGO_BLOQUEO
                    except OperacionNoEjecutada as e:
                        # La operacion no salio porque el registro de
                        # operaciones externas se nego: ya esta en curso, la
                        # clave se reuso, o fallo antes. Es lo contrario de un
                        # fallo del tercero -- que se repita es lo que habria
                        # que evitar.
                        salida = {"error": e.resultado.codigo,
                                  "instruccion_interna":
                                      f"Esta accion no se ejecuto: "
                                      f"{e.resultado.motivo}. NO la repitas. Si "
                                      f"ya estaba en curso, esperala; si no, "
                                      f"deci que un colaborador lo va a revisar."}
                        codigo_error = e.resultado.codigo
                    except ejecutor_http.LimiteDelProveedor:
                        # El proveedor pidio esperar (429, 10/11/2026). Con un
                        # cupo por HORA, reintentar en este turno no trae
                        # informacion nueva (CLAUDE.md §4): lo que corresponde
                        # es decirlo y seguir con lo que se pueda preguntar.
                        salida = {"error": "LIMITE_DEL_PROVEEDOR",
                                  "instruccion_interna":
                                      "El sistema externo pidio esperar antes de "
                                      "consultar de nuevo. NO vuelvas a llamar esta "
                                      "herramienta en esta conversacion ahora. Segui "
                                      "con lo que el cliente te pueda contar, y si "
                                      "el dato hace falta, deci que lo revisa un "
                                      "colaborador."}
                        codigo_error = "LIMITE_DEL_PROVEEDOR"
                    except Exception as e:
                        # No tumba el turno: el modelo recibe un error legible y
                        # puede decirle al cliente que hubo un problema, en vez de
                        # que /chat completo se caiga con un 500.
                        salida = {"error": "No se pudo completar la consulta en este momento."}
                        #  Idem: va a `tool_calls.codigo_error` (12/11/2026).
                        codigo_error = error_para_guardar(e)
                    if herramienta.solo_lectura:
                        cache_turno[clave_cache] = (salida, codigo_error)

            # Un dato que el modelo NO tiene hasta que esta herramienta salio
            # bien -- ver 'entrega_variable' en schema.py. Va aca, despues de
            # toda la cadena de despacho, para que valga sea cual sea la rama
            # que atendio la llamada: si manana la herramienta que entrega el
            # dato pasa a ser 'interno' o queda detras del gate de identidad,
            # esto sigue funcionando igual.
            #
            # Las tres condiciones son el punto entero: si la herramienta no
            # existe, si fallo, o si devolvio un error, el dato NO se entrega.
            # Asi el modelo no puede dar el link de un formulario cuando la
            # solicitud no quedo registrada -- no lo tiene.
            # Se mira el VALOR de 'error', no si la clave existe: BottleCRM
            # responde {"error": false, "message": "..."} cuando todo salio
            # bien, asi que preguntar por la clave habria dado siempre "fallo"
            # y el link no se hubiera entregado nunca.
            if (herramienta is not None and herramienta.entrega_variable
                    and codigo_error is None
                    and not (isinstance(salida, dict) and salida.get("error"))):
                valor = (config.variables_tenant or {}).get(herramienta.entrega_variable)
                if valor and isinstance(salida, dict):
                    salida[herramienta.entrega_variable] = valor

            # Un dato que el cliente TIENE que recibir si esto salio bien --
            # ver 'campo_obligatorio_en_respuesta' en schema.py. Se anota
            # ahora, y antes de contestar se comprueba que este en el texto.
            if (herramienta is not None and herramienta.campo_obligatorio_en_respuesta
                    and codigo_error is None and isinstance(salida, dict)
                    and not salida.get("error")):
                imprescindible = salida.get(herramienta.campo_obligatorio_en_respuesta)
                if imprescindible:
                    obligatorios.append(str(imprescindible))

            # asistente.tool_calls: fila por invocacion, para la auditoria en
            # /conversaciones (nucleo/canales/api.py la persiste despues, una
            # vez resuelto el conversation_id). n_registros solo tiene
            # sentido para una lista (results de una consulta); para
            # cualquier otra forma queda None a proposito, no un 0 enganoso.
            #
            # IDENTIDAD_NO_VERIFICADA se EXCLUIA a proposito, con este
            # razonamiento: no es un fallo, es el gate frenando antes de
            # llamar a nada, y mostrarlo como una X en "Ver proceso" parece un
            # error cuando la proteccion funciono como debia.
            #
            # Era cierto mientras la traza fuera una lista de exitos y fallos.
            # Deja de serlo desde que la pantalla CUENTA los bloqueos: un panel
            # que dice "acciones bloqueadas: 0" en una conversacion donde el
            # sistema bloqueo tres cosas es peor que no mostrar nada.
            #
            # Ahora se registra, pero marcado. Sigue sin ser un fallo -- se
            # cuenta aparte y no ensucia la tasa de error -- y ademas se ve.
            # Ojo al alcance del cambio: esto es SOLO la traza de auditoria.
            # 'historial' --lo que el modelo ve en el proximo paso-- se
            # arma mas abajo y nunca dependio de esta condicion, asi que
            # registrar los bloqueos no altera lo que el asistente decide.
            #
            # Lo que la herramienta declaro como resumen del caso, si
            # declaro alguno (Herramienta.resumen_desde). Viaja SOLO ese
            # campo y no la respuesta entera: la traza no es lugar para un
            # registro de cliente completo, y quien la escribe a la base
            # ademas la ignora -- esto existe para el turno, no para
            # guardarse.
            resumen_pedido = ""
            if (herramienta and herramienta.resumen_desde
                    and codigo_error is None and isinstance(salida, dict)):
                resumen_pedido = str(salida.get(herramienta.resumen_desde) or "")
            # La verificacion pendiente viaja con la traza porque aca
            # todavia no existe conversation_id -- lo resuelve api.py al
            # persistir el turno, igual que con los archivos generados.
            pendiente = None
            #
            # Una accion que quedo PROPUESTA no produjo ningun efecto: anotar
            # una verificacion aca haria medir, en el turno siguiente, un
            # reinicio que nunca ocurrio -- y concluir NO_CONFIRMADA y escalar
            # por una accion "sin efecto". Visto al activar el gate de R3
            # (M06-A, 21/09/2026): 'codigo_error is None' era cierto tambien
            # para una propuesta. La verificacion de una accion aprobada la
            # anota quien la ejecuta (api.py, al aprobar).
            if (herramienta and herramienta.verificacion
                    and not herramienta.solo_lectura and codigo_error is None
                    and not quedo_propuesta):
                pendiente = {
                    "espera_segundos": herramienta.verificacion.espera_segundos,
                    "max_intentos": herramienta.verificacion.max_intentos,
                    "medicion_previa": medicion_previa,
                }
            registro.append({
                "herramienta": llamada.nombre,
                "parametros": _enmascarar(llamada.argumentos, herramienta),
                "resumen": resumen_pedido,
                "verificacion_pendiente": pendiente,
                # La propuesta que dejo esta llamada, si quedo en la cola:
                # api.py la ata a la conversacion (ahi todavia no existe el
                # id), que es donde se anota la verificacion al aprobarla.
                "accion_id": (salida.get("accion_id")
                              if quedo_propuesta and isinstance(salida, dict)
                              else None),
                "exito": codigo_error is None,
                "n_registros": len(salida) if isinstance(salida, list) else None,
                "codigo_error": codigo_error,
                "duracion_ms": int((time.monotonic() - t0) * 1000),
                "es_escritura": bool(herramienta and not herramienta.solo_lectura),
                # Lo que separa "el codigo lo freno" de "el tercero fallo".
                "es_bloqueo": codigo_error in CODIGOS_DE_BLOQUEO,
                # Solo tiene valor en las llamadas que hablan de identidad; el
                # resto va None y la persistencia lo ignora.
                "identidad": evento_identidad(herramienta, salida, codigo_error, sesion),
            })

            historial.append({"role": "tool", "name": llamada.nombre,
                              "tool_call_id": f"call_{i}",
                              "content": json.dumps(salida, ensure_ascii=False)})

        # Segunda oportunidad de decision: el modelo que arma esta tanda de
        # llamadas lo hace ANTES de tener los resultados, asi que no puede
        # haber decidido llamar 'reiniciar_ont' (ni cualquier otra con
        # 'exige_previas') en el mismo lote que recien la habilita. Sin este
        # empujon, el modelo tipicamente pasa derecho a redactar con lo que
        # ya tiene -- la respuesta final ('_redactar') ni siquiera puede
        # llamar herramientas (tools=None), asi que esta es la UNICA
        # ventana. Una vez por herramienta por turno (no reinsistir si el
        # modelo ya lo vio y opto por otra cosa) y solo si todavia no se
        # intento ejecutar en esta conversacion.
        for h in herramientas:
            if (h.exige_previas and h.sugerir_cuando_disponible
                    and h.nombre not in ya_sugeridas_este_turno
                    and _veces_ejecutada(h, historial) == 0
                    and not _previas_no_cumplidas(h, historial)):
                historial.append({"role": "system", "content": h.sugerir_cuando_disponible})
                ya_sugeridas_este_turno.add(h.nombre)

        # DERIVACION EN EL MISMO TURNO. Si el modelo acaba de derivar a otra
        # area, el especialista atiende ACA, no en el proximo mensaje del
        # cliente: se rearma el catalogo con SUS herramientas y se le da su
        # prompt, y el bucle sigue.
        #
        # Sin esto, derivar le cuesta al cliente un intercambio entero: el
        # router contesta "dale, te ayudo con eso", el cliente tiene que
        # volver a escribir, y recien ahi lo atienden -- sobre turnos que ya
        # tardan 20-40s. Con el rearme, el cliente ve UNA respuesta, ya
        # resuelta por quien corresponde.
        #
        # El prompt del area nueva entra como 'system' al final del
        # historial, no reemplazando al de arriba: el modelo necesita el
        # contexto de lo que ya paso en la conversacion (que se pidio, que
        # devolvieron las herramientas), no empezar de cero.
        if sesion is not None and getattr(sesion, "rol_siguiente", None):
            rol_nuevo = sesion.rol_siguiente
            rol_cfg_nuevo = config.roles.get(rol_nuevo)
            if rol_cfg_nuevo is not None and rol_nuevo != nombre_rol:
                nombre_rol = rol_nuevo
                rol_cfg = rol_cfg_nuevo
                herramientas = herramientas_del_rol(config, rol_cfg)
                catalogo_openai = [_esquema_openai(h) for h in herramientas]
                # Mismo criterio que al entrar al turno -- ver el comentario
                # de '_cliente_final_verificable' mas arriba. Aca importa
                # todavia mas: es el momento en que derivar_a_area cambia el
                # rol activo a mitad de turno (ej. a 'ventas'), y sin esto el
                # gate seguia calculado para el rol VIEJO.
                _cliente_final_verificable_nuevo = (rol_cfg.orientado_a == "cliente_final"
                                                    and rol_cfg.exige_verificacion)
                nivel_exigido = (nivel_requerido(rol_cfg, config.seguridad)
                                if _cliente_final_verificable_nuevo else 0)
                # Mismo criterio que al entrar al turno: el telefono solo
                # cuenta como posesion si resolvio a un cliente. Este es
                # justamente el camino del caso del WiFi -- derivar_a_area
                # cambia el rol a uno que exige verificacion a mitad de turno,
                # y sin esto el descuento del telefono se aplicaba igual.
                _posesion_util_nuevo = (
                    es_factor_de_posesion(sesion.identificador_canal)
                    and bool(getattr(sesion, "id_cliente", None))) if sesion else False
                if (_cliente_final_verificable_nuevo and sesion is not None
                        and not _posesion_util_nuevo):
                    nivel_exigido = max(nivel_exigido, 1)
                # El empujon de 'sugerir_cuando_disponible' se evalua contra
                # el catalogo nuevo: lo ya sugerido para el rol viejo no
                # aplica a herramientas que recien ahora existen.
                ya_sugeridas_este_turno.clear()
                derivado_en_este_turno = True
                # Desde aca se mide si el area nueva consulta algo por su
                # cuenta o contesta sin mirar nada -- ver el reintento en el
                # bloque de 'contesto sin consultar' mas arriba.
                registro_al_derivar = len(registro)
                historial.append({"role": "system",
                                  "content": construir_system(config, nombre_rol)})
                # El parentesis sobre la identidad era FIJO y afirmaba "ya
                # esta verificado" pasara lo que pasara. En una derivacion
                # de una conversacion SIN verificar, eso le mentia al
                # especialista que la recibe -- y el mensaje le gana a
                # cualquier instruccion del prompt, porque es posterior y
                # mas especifico.
                #
                # Lo que produjo (12/09/2026, simulador): un cliente sin
                # verificar pidio dar de baja, el router derivo, el cliente
                # escribio su cedula y facturacion le contesto "no necesito
                # ese numero, ya tengo tu cuenta ubicada". Las dos mitades
                # falsas. El dato no se filtro -- la guarda de identidad
                # sigue frenando las herramientas-- pero el especialista se
                # saltea la verificacion y el cliente escucha una mentira.
                #
                # El router no verifica a nadie a proposito
                # (Rol.deriva_verificacion), asi que la derivacion sin
                # verificar no es un borde raro: es el camino normal.
                nota_identidad = nota_de_identidad_al_derivar(sesion)
                historial.append({"role": "system", "content":
                    f"Tu atiendes ahora esta conversacion, en el mismo mensaje "
                    f"-- el cliente NO tiene que volver a escribir. Sigue "
                    f"desde donde quedo ({nota_identidad}) y resolvele lo que "
                    f"pidio con TUS herramientas. No le digas que lo estas "
                    f"derivando ni que lo pasas con otra area: para el es la "
                    f"misma conversacion."})
                # 'sesion.rol_siguiente' NO se limpia aca a proposito:
                # nucleo/canales/api.py lo lee DESPUES de que responder()
                # vuelve, para persistir 'rol_efectivo' y que el proximo
                # mensaje del cliente entre directo al area correcta. Si se
                # limpiara, el handoff funcionaria en este turno y se
                # perderia en el siguiente. Tampoco hace falta para detectar
                # una segunda derivacion: 'nombre_rol' ya quedo igual a
                # 'rol_siguiente', asi que este bloque no vuelve a disparar
                # salvo que el especialista derive de nuevo (y ahi cambia el
                # valor). El ping-pong queda acotado por
                # 'limite_iteraciones_agente'.

    if hubo_llamadas:
        # Igual que en el retorno directo de mas arriba: la redaccion final es
        # otra llamada al modelo, asi que tambien puede quedarse sin el dato.
        # Si este turno derivo, quien redacta es el area destino -- y entonces
        # anunciar el pase es falso. Sale de la TRAZA (que herramientas se
        # llamaron de verdad), no de adivinar por el texto: ver
        # _promete_en_vez_de_responder.
        deriva = {h.nombre for h in config.herramientas if h.deriva_rol}
        paso = any(r.get("herramienta") in deriva for r in registro)
        return (_con_obligatorios(
                    _redactar(referencia_redaccion, historial, config.llm.temperatura,
                              razonamiento=config.llm.razonamiento,
                              nombres_rol=config.roles,
                              tratamiento=config.persona.normalizar_tratamiento,
                              paso_a_otra_area=paso,
                              nombres_area=nombres_area_conf),
                    obligatorios),
                registro, medios_pendientes)
    return ("No pude completar la consulta en el numero de pasos permitido.",
            registro, medios_pendientes)
