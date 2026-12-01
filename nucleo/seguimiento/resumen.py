# -*- coding: utf-8 -*-
"""
================================================================================
 RESUMEN DE CONVERSACION  -  lo que el asistente recuerda cuando el cliente vuelve
================================================================================

Por que existe
--------------
Una conversacion se cerraba solo si el evaluador la marcaba resuelta o si la
cerraba una persona. Si el cliente volvia dias despues con OTRO problema, se
pegaba al mismo hilo. Medido el 18/08/2026 sobre una conversacion real: 67
mensajes a lo largo de 180 horas -- internet lento, un caso escalado y despues
television, todo junto.

Con ese contexto el modelo se pierde de dos formas, y las dos se vieron en esa
misma conversacion:

  - Volvio a preguntar cuantos equipos tenia el cliente, DOS TURNOS despues de
    que se lo contestara.
  - Dijo "ya mire el estado de tu servicio: la fibra llega bien y el equipo
    esta en linea" sin haber ejecutado NINGUNA herramienta en ese tramo: los
    datos eran de cuatro horas antes, de otro problema. Eso es peor que la
    pregunta repetida -- es decirle a alguien que su equipo esta sano sin
    haberlo mirado.

La conversacion ahora se cierra sola por inactividad. Pero cerrar a secas
perderia lo que ya se sabe, y el cliente tendria que contar todo otra vez.

Que hace este modulo
--------------------
Al cerrar, guarda en pocas frases que paso. Cuando el mismo usuario_externo
vuelve a escribir, ese texto se le entrega al modelo ANTES del primer turno:
sabe con quien habla y que quedo pendiente, sin arrastrar el historial entero.

Por que el resumen NO reemplaza a las herramientas
--------------------------------------------------
Dice que se hizo y como quedo, no el estado ACTUAL de nada. Un resumen que
dijera "su equipo estaba en linea" invita al modelo a repetirlo como si
siguiera siendo cierto, que es exactamente el error que este modulo existe
para evitar. Por eso el prompt de abajo pide hechos de la conversacion
(que reporto, que se probo, en que quedo) y no lecturas de sistemas.
================================================================================
"""
from __future__ import annotations

import re

from nucleo.modelo import cliente
from nucleo.observabilidad import consumo
from nucleo.observabilidad.registro import registrar

# Corto a proposito: viaja delante de cada primer turno, y un resumen largo
# compite por atencion con el problema que el cliente esta contando AHORA.
MAX_CARACTERES = 600

_INSTRUCCION = (
    "Resumi en 3 frases como maximo que paso en esta conversacion, para que "
    "quien la retome sepa en que quedo. Incluye: que reporto el cliente, que "
    "se probo o se hizo, y que quedo pendiente.\n\n"
    "NO incluyas lecturas de sistemas como si fueran actuales (que el equipo "
    "estaba en linea, que la señal llegaba bien, saldos): eso cambia y quien "
    "retome tiene que volver a medirlo. Escribe hechos de la conversacion, no "
    "el estado de la red.\n\n"
    "Sin saludos, sin adornos, sin opinar sobre el cliente."
)


def redactar(config, historial: list[dict]) -> str | None:
    """
    Devuelve el resumen, o None si no hay nada que resumir o si fallo.

    Nunca lanza: esto corre al cerrar una conversacion, y que falle un resumen
    no puede impedir el cierre ni romper el turno de nadie.
    """
    turnos = [m for m in historial
             if m.get("role") in ("user", "assistant") and (m.get("content") or "").strip()]
    # Menos de dos turnos no es una conversacion: es un saludo suelto o un
    # mensaje sin respuesta. Resumir eso cuesta una llamada al modelo para
    # producir una frase que no le sirve a nadie.
    if len(turnos) < 4:
        return None
    try:
        conversacion = "\n".join(
            f"{'CLIENTE' if m['role'] == 'user' else 'ASISTENTE'}: {m['content']}"
            for m in turnos[-40:])
        resp = cliente.chat(
            config.llm.modelo_por_defecto,
            [{"role": "system", "content": _INSTRUCCION},
             {"role": "user", "content": conversacion}],
            tools=None, temperatura=0.0)
        texto = (resp.contenido or "").strip()
        return texto[:MAX_CARACTERES] or None
    except Exception as e:
        registrar("resumen", "no se pudo redactar", error=e)
        return None


# ---------------------------------------------------------------------------
#  EL RESUMEN PARA QUIEN TOMA EL CASO, A PEDIDO  --  01/12/2026
# ---------------------------------------------------------------------------
#  El usuario, mirando una conversacion de agosto en la bandeja: «este no me
#  parece un resumen que sea entendido». No lo era: esa conversacion no tenia
#  resumen y la franja mostraba piezas sueltas -- «Hola» como lo que quiere
#  el cliente, nombres internos de herramientas, el ultimo mensaje entero.
#  El evaluador de escalamiento escribe `resumen` y `siguiente_paso` recien
#  desde el 06/09/2026; lo anterior quedo sin ellos.
#
#  Esto los escribe A PEDIDO de una persona (un boton en la bandeja), con
#  los MISMOS dos campos y el mismo criterio que el evaluador, para que una
#  conversacion vieja quede igual que una nueva. Y sirve para ACTUALIZAR uno
#  que ya existe: lo reescribe con todo el chat, incluido lo que llego
#  despues de la escalada.
#
#  El `resumen` no es solo para la pantalla: cuando la conversacion se cierra
#  es lo que el modelo recibe si el cliente vuelve (`como_contexto`). Por eso
#  la instruccion repite la regla de arriba -- hechos de la conversacion, no
#  lecturas de sistemas como si siguieran siendo ciertas.

#: Los mismos topes que la pantalla puede mostrar sin desbordarse.
MAX_RESUMEN_EQUIPO = 600
MAX_SIGUIENTE_PASO = 300
#: Un pedido mas largo que esto no se repite en el proximo paso: ya esta en
#: el resumen. La mitad del renglon deja lugar a lo que escribio el evaluador.
MAX_PEDIDO_EN_EL_PASO = 150

#: Cuantos mensajes se le dan al modelo. Los ULTIMOS: en un chat largo, lo
#: que importa para quien lo toma es en que quedo.
MENSAJES_PARA_RESUMIR = 60

_INSTRUCCION_EQUIPO = (
    "Vas a leer una conversacion entre un cliente de un proveedor de internet "
    "y el asistente (a veces tambien escribe alguien del equipo; esos "
    "mensajes empiezan con su nombre). Escribe para la PERSONA del equipo que "
    "va a tomar el caso, que no leyo nada.\n\n"
    "Contesta SOLO con un objeto JSON, sin texto alrededor:\n"
    '{"resumen": "...", "siguiente_paso": "..."}\n\n'
    "resumen: 2 o 3 frases en espanol llano. Que le pasa al cliente o que "
    "pide; que se hizo o se probo; y en que quedo. Tiene que entenderse "
    "solo, sin leer el chat.\n\n"
    "NO incluyas lecturas de sistemas (que el equipo estaba en linea, que la "
    "senal llegaba bien, saldos o facturas): cambian, y este texto tambien lo "
    "lee el asistente si el cliente vuelve, que lo repetiria como si "
    "siguiera siendo cierto. Di que se hizo (se le hizo ping al equipo, se "
    "consulto el servicio), no que marcaba.\n\n"
    "siguiente_paso: UNA frase concreta con lo que le queda por hacer a esa "
    "persona. No repitas lo que ya se hizo. Si el cliente pidio CAMBIAR un "
    "dato (la clave o el nombre del WiFi, por ejemplo), escribe el valor "
    "NUEVO entre comillas dobles, copiado letra por letra del chat, para que "
    "no tenga que buscarlo: Cambiar la clave del WiFi a \"MiCasa2026$\" y "
    "avisarle al cliente. Si el caso quedo resuelto, escribe exactamente: "
    "Nada pendiente: el caso quedo resuelto.\n\n"
    "Sin saludos, sin adornos, sin opinar sobre el cliente. No inventes "
    "nada que no este en la conversacion. No copies numeros de documento, "
    "direcciones ni la clave ACTUAL; el unico dato que se copia es el valor "
    "nuevo que pidio el cliente, y solo en siguiente_paso."
)

#  QUE PONER, SIN TENER QUE BUSCARLO EN EL CHAT  --  01/12/2026
#  El usuario, con el resumen de un cambio de clave delante: «el resumen debe
#  indicar que poner, por ejemplo si es cambio de contrasena indicar cual es
#  el cambio para que no tenga que buscar entre el chat». Por eso la
#  instruccion pide el valor nuevo entre comillas.
#
#  Pero el valor lo COPIA el modelo, y una letra cambiada en una clave es una
#  clave que no anda: quien la aplica confia en el resumen justamente para no
#  ir al chat. Lo que va entre comillas se comprueba aca, en codigo, contra
#  el chat mismo: si no esta tal cual, se reemplaza por SIN_COPIA_EXACTA. Un
#  hueco que manda al chat es mejor que un valor que parece exacto y no lo es.
_ENTRE_COMILLAS = re.compile(r'"([^"\n]{1,120})"|“([^”\n]{1,120})”|«([^»\n]{1,120})»')
SIN_COPIA_EXACTA = "(ver el chat: no se pudo copiar exacto)"


def solo_valores_del_chat(texto: str, chat: str) -> str:
    """El texto, con cada valor entre comillas que NO este tal cual en el
    chat reemplazado por SIN_COPIA_EXACTA."""
    def revisar(m):
        valor = next(g for g in m.groups() if g is not None)
        return m.group(0) if valor in chat else SIN_COPIA_EXACTA
    return _ENTRE_COMILLAS.sub(revisar, texto or "")


def _recortar(texto: str, maximo: int) -> str:
    """Al tope de caracteres, sin dejar un valor entre comillas por la mitad:
    media clave a la vista es peor que ninguna. Se corta ANTES de la comilla
    que quedo abierta."""
    if len(texto) <= maximo:
        return texto
    corto = texto[:maximo]
    for abre, cierra in (('"', '"'), ("“", "”"), ("«", "»")):
        abiertas = (corto.count(abre) % 2 == 1) if abre == cierra \
            else corto.rfind(abre) > corto.rfind(cierra)
        if abiertas:
            corto = corto[:corto.rfind(abre)]
    return corto.rstrip(" ,;:")


def _limpio(valor, maximo: int, chat: str) -> str:
    """Recortado, con los valores comprobados contra el chat, y recortado de
    nuevo: el reemplazo puede alargar el texto, y el segundo recorte tambien
    respeta las comillas."""
    texto = solo_valores_del_chat(_recortar(str(valor or "").strip(), maximo), chat)
    return _recortar(texto, maximo)


def paso_con_el_pedido(paso: str, pedido: str) -> str:
    """El proximo paso, empezando por el pedido exacto que armo el CODIGO de
    la herramienta (ej. 'Cambiar la clave a "MiCasa2026$"'). Al escalar por un
    pedido tomado, ese texto existe y no hace falta pedirselo al modelo."""
    paso, pedido = (paso or "").strip(), (pedido or "").strip()
    #  Solo un pedido de UN renglon corto. Lo armaba el WiFi, pero el codigo
    #  es generico: la validacion de un comprobante de pago arma un pedido
    #  de varios renglones y 472 caracteres (revisor de PII, 01/12/2026), que
    #  ya va entero al resumen y al ticket. Repetido en el proximo paso
    #  desbordaria la franja y la orden del tecnico.
    if (not pedido or pedido in paso or "\n" in pedido
            or len(pedido) > MAX_PEDIDO_EN_EL_PASO):
        return paso
    if not paso:
        return pedido
    return _recortar(f"{pedido.rstrip('.')}. {paso}", MAX_SIGUIENTE_PASO)


def _como_transcripcion(historial: list[dict]) -> str:
    lineas = []
    for m in historial[-MENSAJES_PARA_RESUMIR:]:
        texto = (m.get("content") or "").strip()
        if not texto or m.get("role") not in ("user", "assistant"):
            continue
        lineas.append(f"{'CLIENTE' if m['role'] == 'user' else 'ASISTENTE'}: {texto}")
    return "\n".join(lineas)


def _sistemas_consultados(herramientas: list[dict]) -> str:
    """Que herramientas se usaron y si anduvieron. Solo nombre y resultado:
    lo que devolvieron no se guarda (CLAUDE.md §5), asi que no hay mas."""
    vistas = {}
    for h in herramientas or []:
        nombre = str(h.get("herramienta") or "").strip()
        if not nombre:
            continue
        estado = ("la freno el sistema" if h.get("es_bloqueo")
                  else "anduvo" if h.get("exito") else "fallo")
        #  Lo que salio mal pesa mas que lo que anduvo, como en la pantalla.
        if nombre not in vistas or vistas[nombre] == "anduvo":
            vistas[nombre] = estado
    return "; ".join(f"{n.replace('_', ' ')} ({e})" for n, e in vistas.items())


def _leer_json(texto: str) -> dict | None:
    import json

    texto = (texto or "").strip()
    ini, fin = texto.find("{"), texto.rfind("}")
    if ini < 0 or fin <= ini:
        return None
    try:
        datos = json.loads(texto[ini:fin + 1])
    except ValueError:
        return None
    return datos if isinstance(datos, dict) else None


def redactar_para_el_equipo(config, historial: list[dict],
                            herramientas: list[dict] | None = None) -> dict | None:
    """{"resumen", "siguiente_paso"} para quien toma el caso, o None.

    None si no hay conversacion que resumir o si el modelo no contesto algo
    usable. Nunca lanza: quien lo llama decide que decirle a la persona.
    """
    turnos = [m for m in historial
              if m.get("role") in ("user", "assistant")
              and (m.get("content") or "").strip()]
    #  Con un solo mensaje no hay caso que resumir: el resumen seria el
    #  mensaje mismo, y eso la pantalla ya lo muestra como cita.
    if len(turnos) < 2 or not any(m["role"] == "user" for m in turnos):
        return None
    entrada = _como_transcripcion(historial)
    sistemas = _sistemas_consultados(herramientas or [])
    if sistemas:
        entrada += f"\n\nSISTEMAS QUE CONSULTO EL ASISTENTE: {sistemas}"
    try:
        resp = cliente.chat(
            config.llm.modelo_por_defecto,
            [{"role": "system", "content": _INSTRUCCION_EQUIPO},
             {"role": "user", "content": entrada}],
            tools=None, temperatura=0.0,
            #  Una persona espera con el boton apretado, pero no es la
            #  respuesta a un cliente: si el proveedor se cuelga, mejor
            #  decirle que pruebe de nuevo que dejarla mirando un reloj.
            timeout=cliente.TIMEOUT_SECUNDARIO)
        #  Cuenta en el gasto del dia y en el tope, como el borrador y el
        #  evaluador: cada toque del boton es una llamada que se paga. Sin un
        #  acumulador abierto (consumo.abrir) no hace nada.
        consumo.anotar(config.llm.modelo_por_defecto, resp)
    except Exception as e:
        registrar("resumen", "no se pudo redactar para el equipo", error=e)
        return None
    datos = _leer_json(getattr(resp, "contenido", "") or "")
    if datos is None:
        registrar("resumen", "el modelo no devolvio el formato pedido")
        return None
    chat = _como_transcripcion(historial)
    texto = _limpio(datos.get("resumen"), MAX_RESUMEN_EQUIPO, chat)
    paso = _limpio(datos.get("siguiente_paso"), MAX_SIGUIENTE_PASO, chat)
    if not texto:
        return None
    return {"resumen": texto, "siguiente_paso": paso}


def hace_cuanto(horas: float) -> str:
    """
    'hace 20 minutos', 'ayer', 'hace 26 dias'. En palabras y no en una fecha
    porque es lo que el modelo va a REPETIR: "el 12 de agosto" lo obliga a
    calcular cuanto hace de eso; "hace 26 dias" ya es la respuesta.

    Los tramos son gruesos a proposito. La diferencia que importa no es entre
    18 y 22 horas, es entre "recien" y "hace semanas" -- que es lo que decide
    si corresponde retomar el tema o preguntar de cero.
    """
    if horas < 1:
        minutos = max(1, int(horas * 60))
        return f"hace {minutos} minuto{'s' if minutos != 1 else ''}"
    if horas < 24:
        h = int(horas)
        return f"hace {h} hora{'s' if h != 1 else ''}"
    dias = int(horas / 24)
    if dias == 1:
        return "ayer"
    if dias < 31:
        return f"hace {dias} dias"
    meses = int(dias / 30)
    return f"hace {meses} {'mes' if meses == 1 else 'meses'}"


# Con lo que empieza el mensaje de system que trae un resumen anterior. El motor lo usa para
# distinguirlo del system PROPIO del agente (ver motor.responder).
PREFIJO_CONTEXTO = "Contexto de una conversacion ANTERIOR"


def como_contexto(resumen: str, horas: float | None = None) -> dict:
    """
    El resumen, con la forma en que entra al historial del turno nuevo.

    'horas' es cuanto hace que esa conversacion se cerro, y no sobra: sin
    ella, una de hace dos horas y una de hace un mes le llegan al modelo
    IDENTICAS. Paso en produccion el 07/09/2026 -- ante un "Hola", el
    asistente contesto "veo que estuvimos hablando HACE UN MOMENTO sobre un
    problema de internet", y esa conversacion era de veintiseis dias antes.
    El resumen que se le dio era correcto; lo unico falso fue el cuando, que
    era justo lo unico que no se le habia dicho.

    Queda con valor por defecto para no romper a quien la llame sin el dato,
    pero ahi se dice que no consta en vez de callarlo: un modelo sin fecha
    rellena el hueco, y rellena con "recien".
    """
    cuando = hace_cuanto(horas) if horas is not None else "en una fecha que no consta"
    return {"role": "system", "content":
            f"{PREFIJO_CONTEXTO} con este mismo cliente, "
            f"cerrada por inactividad {cuando.upper()}. Sirve para que no le "
            "hagas repetir lo que ya conto:\n\n"
            f"{resumen}\n\n"
            "OJO CON DOS COSAS.\n"
            f"1) Esa conversacion fue {cuando}. Si mencionas que ya habian "
            "hablado, di cuando fue DE VERDAD -- nunca 'hace un momento' ni "
            "'recien' si no lo fue. Y si paso mucho tiempo, no des por hecho "
            "que escribe por lo mismo: preguntaselo.\n"
            "2) Esto es lo que PASO, no el estado actual de nada. Si "
            "necesitas saber como esta su servicio ahora, vuelve a medirlo con "
            "tus herramientas -- nunca repitas una lectura de aca como si "
            "siguiera vigente."}
