# -*- coding: utf-8 -*-
"""
================================================================================
 CANAL WHATSAPP  -  traduccion con la Cloud API de Meta
================================================================================

Que es y que NO es
------------------
Es la capa de traduccion entre el formato de Meta y lo que el motor ya
entiende. Todo lo especifico de WhatsApp vive aca: la forma del webhook, la
firma, el sobre de envio, la ventana de 24 horas. Nada de eso se filtra al
resto del nucleo.

NO tiene logica de conversacion. No decide que contestar, no verifica
identidad, no escala: eso ya esta resuelto en nucleo/modelo/motor.py y lo
orquesta nucleo/canales/api.py. Un canal traduce y entrega.

Por que no es una "herramienta"
-------------------------------
Una Herramienta (nucleo/herramientas/) es algo que el MODELO decide invocar
para responder una pregunta. El canal es por donde entra y sale la
conversacion: existe antes de que haya modelo, y sigue existiendo cuando el
que contesta es una persona desde la bandeja. Son capas distintas.

Sobre la constante del host
---------------------------
'graph.facebook.com' es el mismo para toda empresa que use WhatsApp Business
-- lo que cambia por empresa es la CUENTA (phone_number_id, token), que vive
en la configuracion y en los secretos. Por eso esta en la lista blanca de
tests/test_nucleo_sin_tenants.py junto a los proveedores de modelo, y no en el
YAML de cada tenant. 'canales.whatsapp.api_base' lo sobreescribe para quien
entre por un BSP.

LA VENTANA DE 24 HORAS  (no es un detalle de implementacion)
------------------------------------------------------------
Meta solo acepta texto libre dentro de las 24 h desde el ULTIMO mensaje del
cliente. Fuera de esa ventana solo pasan plantillas aprobadas. Es la causa mas
comun de "le escribi y no le llego": la API responde error, no silencio, y por
eso enviar() devuelve el motivo en vez de tragarselo -- un agente que cree que
su respuesta salio cuando no salio esta peor que uno que ve el error.
================================================================================
"""

from __future__ import annotations

import hashlib
import hmac
import re

import requests

from nucleo.observabilidad.registro import ref_proveedor, registrar
from nucleo.canales import avisos
from nucleo.seguridad import entorno, secretos

API_BASE_POR_DEFECTO = "https://graph.facebook.com"
TIMEOUT_SEGUNDOS = 20

# Meta devuelve este codigo cuando el texto libre cae fuera de la ventana de
# 24 h. Se distingue del resto de errores porque tiene una salida concreta
# (mandar una plantilla), no es un fallo a reintentar.
CODIGO_FUERA_DE_VENTANA = 131047

# Las horas que dura la ventana. Es la regla de Meta, no una preferencia de la
# empresa: por eso vive aca y no en la config del tenant.
VENTANA_HORAS = 24

# Cuando avisar que esta por cerrarse. No cambia ninguna decision --la ventana
# esta abierta hasta que no lo esta-- pero una hora es el margen razonable
# para que alguien decida contestar ahora en vez de descubrir manana que ya
# no puede escribir texto libre.
VENTANA_AVISO_MINUTOS = 60


def estado_de_ventana(ultimo_entrante, ahora=None) -> dict:
    """
    Si se le puede escribir texto libre a este cliente, y hasta cuando.

    'ultimo_entrante' es el ultimo mensaje QUE MANDO EL CLIENTE. Solo eso
    abre la ventana: ni una respuesta del asistente, ni una del operador, ni
    el envio de una plantilla. Meta cuenta desde que el usuario escribio.

    Esto es una AYUDA PARA LA PANTALLA, no una autorizacion. Quien decide de
    verdad es Meta cuando recibe el envio, y el reloj de este proceso puede
    estar corrido respecto del suyo. Por eso el manejo del error 131047 sigue
    existiendo y no se reemplaza: aca se evita que el operador se entere
    tarde, alla se garantiza que no se mienta sobre lo que salio.

    Devuelve 'abierta' None cuando el cliente nunca escribio -- que no es lo
    mismo que cerrada: puede ser una conversacion que abrimos nosotros, o de
    otro canal. La pantalla no deberia afirmar nada en ese caso.
    """
    from datetime import datetime, timedelta, timezone
    ahora = ahora or datetime.now(timezone.utc)
    if ultimo_entrante is None:
        return {"abierta": None, "hasta": None, "restante_seg": None,
                "ultimo_mensaje_cliente": None}
    if ultimo_entrante.tzinfo is None:
        ultimo_entrante = ultimo_entrante.replace(tzinfo=timezone.utc)
    hasta = ultimo_entrante + timedelta(hours=VENTANA_HORAS)
    restante = (hasta - ahora).total_seconds()
    return {
        "abierta": restante > 0,
        "hasta": hasta.isoformat(),
        # Se manda ademas del instante para que la pantalla no tenga que
        # confiar en el reloj del navegador para saber CUANTO falta: puede
        # estar corrido, y un contador que arranca mal se ve igual de
        # convincente que uno que arranca bien.
        "restante_seg": max(0, int(restante)),
        "por_cerrarse": 0 < restante <= VENTANA_AVISO_MINUTOS * 60,
        "ultimo_mensaje_cliente": ultimo_entrante.isoformat(),
    }

# Tipos de mensaje que traen un archivo aparte, todos con la misma forma
# {id, mime_type, caption} dentro de la clave que se llama igual que el tipo.
TIPOS_CON_ARCHIVO = ("image", "audio", "video", "document", "sticker", "voice")

# Cuantos contactos de una misma tarjeta se traducen. Meta deja mandar varios
# juntos; mas de unos pocos ya no es "el numero de mi esposa para coordinar la
# visita" sino una agenda, y no hace falta pasarsela entera al modelo.
CONTACTOS_MAXIMOS = 5


def _numero_legible(valor) -> str | None:
    """Una coordenada como texto corto: seis decimales son ~10 cm, sobra."""
    try:
        return f"{float(valor):.6f}".rstrip("0").rstrip(".")
    except (TypeError, ValueError):
        return None


def texto_de_ubicacion(ubicacion: dict) -> str:
    """
    Lo que el cliente compartio con «Ubicacion», como texto para el hilo y el
    modelo (11/11/2026).

    Hasta hoy llegaba solo el aviso «[El cliente compartio su ubicacion]» y las
    coordenadas se perdian: nadie del equipo podia verlas y el modelo no podia
    usarlas. Para un ISP es el dato que lleva al tecnico a la casa.

    Las coordenadas van escritas con la palabra 'coordenadas' delante a
    proposito: la Bandeja las reconoce en ese formato para ofrecer «Ver en el
    mapa». Sin coordenadas legibles devuelve '' y el llamador cae al aviso de
    siempre, que no inventa nada.
    """
    lat = _numero_legible((ubicacion or {}).get("latitude"))
    lng = _numero_legible((ubicacion or {}).get("longitude"))
    if lat is None or lng is None:
        return ""
    partes = [str(p).strip() for p in ((ubicacion or {}).get("name"),
                                       (ubicacion or {}).get("address")) if p and str(p).strip()]
    partes.append(f"coordenadas {lat}, {lng}")
    return f"{avisos.UBICACION}: " + " · ".join(partes) + "]"


def texto_de_contactos(contactos: list) -> str:
    """
    Una tarjeta de contacto, como texto (11/11/2026). Antes el cliente recibia
    «no puedo leer ese tipo de archivo» por mandar el numero de quien va a
    estar en la casa, y el mensaje no se guardaba.

    Solo nombre y telefonos: la tarjeta de WhatsApp puede traer correo,
    direccion, empresa y cumpleaños de un TERCERO, y nada de eso hace falta
    para coordinar una visita.
    """
    piezas = []
    for c in (contactos or [])[:CONTACTOS_MAXIMOS]:
        if not isinstance(c, dict):
            continue
        nombre = ((c.get("name") or {}).get("formatted_name") or "").strip()
        telefonos = [str(t.get("phone") or t.get("wa_id") or "").strip()
                     for t in (c.get("phones") or []) if isinstance(t, dict)]
        telefonos = [t for t in telefonos if t]
        if not nombre and not telefonos:
            continue
        piezas.append(" — ".join(p for p in (nombre, ", ".join(telefonos)) if p))
    if not piezas:
        return ""
    sobran = len(contactos or []) - CONTACTOS_MAXIMOS
    cola = f" (y {sobran} mas)" if sobran > 0 else ""
    return f"{avisos.CONTACTO}: " + "; ".join(piezas) + cola + "]"


class ErrorWhatsApp(Exception):
    """
    Fallo al hablar con la Cloud API, o configuracion incompleta.

    El TEXTO del error lo escribe siempre Dexter, y lo que respondio Meta NO
    se conserva en ningun lado: ni en la base, ni en la pantalla, ni en el log.
    Antes se armaba con 'err.message or r.text[:200]', y cuando Meta no traia
    mensaje terminaban hasta 200 caracteres del cuerpo crudo de su respuesta en
    messages.error_entrega y en los logs de produccion. La regla es la misma
    para todo proveedor externo: no se persisten sus respuestas.

    Lo que si queda es lo que alcanza para buscar la causa sin guardar la
    respuesta: 'codigo' (el codigo de error de Meta, si lo hubo),
    'http_status' y 'operacion' (que se estaba haciendo).
    """

    def __init__(self, mensaje: str, codigo: int | None = None,
                 http_status: int | None = None, operacion: str | None = None):
        super().__init__(mensaje)
        self.codigo = codigo
        self.http_status = http_status
        self.operacion = operacion


def _rechazo(r, que: str) -> ErrorWhatsApp:
    """
    El error de una respuesta >= 400, con el texto escrito por Dexter.

    Del cuerpo de la respuesta se lee SOLO el codigo de error. El mensaje de
    Meta y el cuerpo crudo se descartan aca mismo, antes de que puedan llegar a
    un log o a la base.
    """
    try:
        err = (r.json() or {}).get("error") or {}
    except ValueError:
        err = {}
    codigo = err.get("code")
    referencia = f"código {codigo}" if codigo is not None else f"HTTP {r.status_code}"
    return ErrorWhatsApp(f"WhatsApp rechazó {que} ({referencia}).",
                         codigo=codigo, http_status=r.status_code, operacion=que)


# =============================================================================
#  CONFIGURACION Y CREDENCIALES
# =============================================================================

def _cfg(config):
    """El bloque canales.whatsapp, ya validado. Levanta si el canal no esta
    activo: es preferible a mandar mensajes desde un canal que la empresa
    todavia no habilito."""
    cfg = getattr(config.canales, "whatsapp", None)
    if cfg is None or not cfg.activo:
        raise ErrorWhatsApp(
            "El canal de WhatsApp no esta activo para esta empresa "
            "(canales.whatsapp.activo).")
    return cfg


def _secreto(tenant: str, ref: str | None, para_que: str) -> str:
    if not ref:
        raise ErrorWhatsApp(
            f"canales.whatsapp no declara el nombre del secreto {para_que}.")
    valor = secretos.obtener(tenant, ref)
    if not valor:
        raise ErrorWhatsApp(
            f"Falta la credencial '{ref}' ({para_que}). Cargala en los ajustes "
            f"de la empresa o en el entorno del motor.")
    return valor


def activo(config) -> bool:
    """Sin levantar -- para preguntar antes de intentar."""
    cfg = getattr(config.canales, "whatsapp", None)
    return bool(cfg and cfg.activo)


# =============================================================================
#  ENTRADA  -  verificar la firma y traducir el webhook
# =============================================================================

def firma_valida(config, tenant: str, cuerpo_crudo: bytes,
                 cabecera: str | None) -> bool:
    """
    HMAC-SHA256 del cuerpo CRUDO contra el App Secret, comparado con la
    cabecera 'X-Hub-Signature-256' que manda Meta.

    Falla cerrado: sin cabecera, con formato raro, o sin poder resolver el
    secreto, devuelve False. Nunca True 'por las dudas' -- el webhook es una
    URL publica, y sin esto cualquiera puede inyectar conversaciones a nombre
    de un cliente.

    Sobre el cuerpo CRUDO: se firma el byte a byte que llego, no el JSON
    reserializado. Volver a serializar cambia espacios y orden de claves, y la
    firma deja de coincidir aunque el contenido sea el mismo.
    """
    if not cabecera or not cabecera.startswith("sha256="):
        return False
    try:
        secreto = _secreto(tenant, _cfg(config).app_secret_ref,
                           "que firma los webhooks (app_secret_ref)")
    except Exception as e:
        # Se atrapa TODO, no solo ErrorWhatsApp: si la base esta caida,
        # secretos.obtener() levanta ErrorSecreto, y dejarlo propagar
        # convertiria un webhook no verificable en un 500. No verificar es no
        # procesar, y eso se dice con un 401 -- pero se registra, porque desde
        # afuera es indistinguible de un atacante y desde adentro es una caida.
        registrar("whatsapp", "no se pudo verificar la firma", tenant=tenant, error=e)
        return False
    esperado = hmac.new(secreto.encode(), cuerpo_crudo, hashlib.sha256).hexdigest()
    # compare_digest y no '==': comparar en tiempo constante evita filtrar la
    # firma correcta midiendo cuanto tarda en fallar.
    return hmac.compare_digest(esperado, cabecera.split("=", 1)[1])


def token_de_verificacion_valido(config, tenant: str, recibido: str | None) -> bool:
    """El handshake de alta: Meta llama una vez con GET y espera que le
    devuelvan 'hub.challenge' solo si 'hub.verify_token' coincide."""
    if not recibido:
        return False
    try:
        esperado = _secreto(tenant, _cfg(config).verify_token_ref,
                            "del handshake (verify_token_ref)")
    except Exception as e:
        registrar("whatsapp", "no se pudo verificar el handshake", tenant=tenant, error=e)
        return False
    return hmac.compare_digest(esperado, recibido)


def mensajes_entrantes(cuerpo: dict) -> list[dict]:
    """
    Aplana el sobre de Meta a una lista de mensajes simples.

    El sobre viene anidado y en plural en los tres niveles
    (entry[] -> changes[] -> value.messages[]) porque Meta puede agrupar varios
    eventos en una sola entrega. En la practica casi siempre trae uno, pero
    asumirlo perderia mensajes en silencio bajo carga.

    Devuelve, por mensaje:
        wamid    id unico de Meta -- la clave para no contestar dos veces
        de       telefono del cliente, en formato internacional sin '+'
        nombre   como se llama en su perfil de WhatsApp, si vino
        tipo     text | image | audio | ...
        texto    el contenido si es texto, o lo que dice el boton tocado
                 ('button' / 'interactive'); '' en los demas tipos
        contexto el wamid del mensaje al que responde, si responde a uno
        crudo    el mensaje entero, para lo que todavia no se traduce

    DE DONDE SALE EL TELEFONO  (no es una sola clave)
    -------------------------------------------------
    La referencia de Meta dice que el remitente viene en 'messages[].from', y
    que 'contacts[].wa_id' trae el mismo numero. En la practica llego una
    tercera forma: 'from_user_id' con un valor OPACO ('CO.13603999...'), que
    no es un telefono y no sirve para cruzar contra la base del ISP.

    Por eso se prefiere 'wa_id' de 'contacts': es el unico que la
    documentacion define como el numero, y es el que necesita la verificacion
    por posesion del canal (nucleo/seguridad/verificacion.py). Las otras dos
    quedan como respaldo, en orden de confiabilidad -- sin ninguna de las
    tres no hay a quien contestarle.
    """
    salida = []
    for entrada in (cuerpo or {}).get("entry", []) or []:
        for cambio in entrada.get("changes", []) or []:
            valor = cambio.get("value") or {}

            # Los contactos vienen al lado de los mensajes, en la misma
            # entrega. Casi siempre es uno; se indexa por si Meta agrupa
            # varios remitentes en un mismo envio.
            contactos = valor.get("contacts") or []
            wa_id = None
            bsuid = None
            nombre = None
            if contactos:
                # 'wa_id' es el telefono, y es lo que hace falta para
                # reconocer al cliente contra la base del ISP.
                #
                # 'user_id' es un BSUID (Business-Scoped User ID): identifica
                # al usuario FRENTE A ESTE NEGOCIO y no es un telefono. El
                # 'CO.' que lo precede NO es un prefijo de pais que haya que
                # quitar -- es parte del identificador. Verificado en vivo
                # (agosto 2026): el endpoint de envio no acepta un BSUID como
                # destinatario en ninguna de las formas probadas; extrae los
                # digitos, los trata como telefono y el acuse vuelve con
                # 131026 ("no es un numero de WhatsApp").
                #
                # Se guarda igual porque es el unico identificador estable que
                # llega, pero mientras venga solo el BSUID no hay forma de
                # responderle a esa persona ni de cruzarla con WispHub.
                wa_id = contactos[0].get("wa_id")
                bsuid = contactos[0].get("user_id")
                nombre = ((contactos[0].get("profile") or {}).get("name"))

            for m in valor.get("messages", []) or []:
                tipo = m.get("type", "")
                # Los tipos con archivo comparten la forma {id, mime_type,
                # caption}: se lee igual para todos en vez de una rama por tipo.
                adjunto = m.get(tipo) or {} if tipo in TIPOS_CON_ARCHIVO else {}
                # UN BOTON TOCADO ES TEXTO (28/10/2026). Llega como 'button'
                # (respuesta rapida de una plantilla) o 'interactive' (boton o
                # lista), con lo que dice el boton. Antes se leia como vacio y
                # el cliente recibia "no puedo leer ese tipo de archivo" por
                # tocar "Excelente". 'contexto' es el mensaje al que responde:
                # con eso se sabe si es la respuesta a una encuesta.
                # UBICACION, CONTACTO Y REACCION (11/11/2026): igual que el
                # boton, se leian como vacio. La ubicacion llegaba sin sus
                # coordenadas, y el contacto y la reaccion le devolvian al
                # cliente «no puedo leer ese tipo de archivo» -- por un 👍.
                reaccion = None
                if tipo == "button":
                    texto = (m.get("button") or {}).get("text") or ""
                elif tipo == "interactive":
                    inter = m.get("interactive") or {}
                    texto = ((inter.get("button_reply") or inter.get("list_reply") or {})
                             .get("title") or "")
                elif tipo == "location":
                    texto = texto_de_ubicacion(m.get("location") or {})
                elif tipo == "contacts":
                    texto = texto_de_contactos(m.get("contacts") or [])
                elif tipo == "reaction":
                    # El texto lo arma api.py, que puede buscar a QUE mensaje
                    # reacciono: un 👍 a «¿Te registro la solicitud?» es un si,
                    # y sin el mensaje el modelo no lo sabe. Emoji vacio = el
                    # cliente QUITO su reaccion.
                    r = m.get("reaction") or {}
                    reaccion = {"emoji": (r.get("emoji") or "").strip(),
                                "a": r.get("message_id")}
                    texto = ""
                else:
                    texto = (m.get("text") or {}).get("body", "") if tipo == "text" else ""
                salida.append({
                    "wamid": m.get("id"),
                    # DOS IDENTIDADES, NO UNA  -- se guardan por separado a
                    # proposito, porque no son intercambiables:
                    #
                    #   telefono  sirve para responder Y para reconocer al
                    #             cliente contra la base del ISP. Puede faltar.
                    #   bsuid     identifica a la persona frente a este negocio.
                    #             Es estable, pero NO se puede usar para
                    #             responder (ver arriba) ni para cruzar datos.
                    #
                    # Colapsarlas en un solo campo fue el error que hizo que
                    # se le respondiera a un BSUID como si fuera un telefono.
                    "telefono": wa_id or m.get("from"),
                    "bsuid": bsuid or m.get("from_user_id"),
                    # Con que identificar la conversacion: el telefono si esta,
                    # y si no el BSUID -- sin ninguno de los dos no hay a quien
                    # atribuirle el mensaje.
                    "de": wa_id or m.get("from") or bsuid or m.get("from_user_id"),
                    "nombre": nombre,
                    "tipo": tipo,
                    "texto": texto,
                    "contexto": (m.get("context") or {}).get("id"),
                    "reaccion": reaccion,
                    # El pie de foto es texto del cliente: "mira como quedo"
                    # dice tanto como la foto misma.
                    "descripcion": adjunto.get("caption", ""),
                    "media_id": adjunto.get("id"),
                    "mime": adjunto.get("mime_type"),
                    "crudo": m,
                })
    return salida


def estados_entrantes(cuerpo: dict) -> list[dict]:
    """
    Acuses de entrega (sent/delivered/read/failed), que llegan por el mismo
    webhook que los mensajes pero en 'value.statuses'.

    Se separan a proposito: un webhook de estado NO es una conversacion y no
    debe despertar al modelo. Confundirlos hace que el bot conteste a su propio
    acuse de recibo.
    """
    salida = []
    for entrada in (cuerpo or {}).get("entry", []) or []:
        for cambio in entrada.get("changes", []) or []:
            for s in (cambio.get("value") or {}).get("statuses", []) or []:
                # El CODIGO es lo que identifica el motivo; el texto de Meta
                # es el mismo ('Message undeliverable') para causas muy
                # distintas -- destinatario que no existe, fuera de la ventana
                # de 24 h, numero bloqueado. Sin el codigo hay que adivinar
                # cual de las tres es.
                err = (s.get("errors") or [{}])[0]
                # Meta NO cobra por mensaje sino por CONVERSACION: una ventana
                # de 24 h con esta persona, con su propio id y su categoria
                # (service / utility / marketing / authentication), cada una
                # con tarifa distinta. Sin esto, la unica forma de saber cuanto
                # cuesta el canal es entrar al panel de Meta -- y
                # limites.max_costo_usd_mes no tiene con que contar.
                conv = s.get("conversation") or {}
                salida.append({
                    "wamid": s.get("id"),
                    "estado": s.get("status"),
                    # 'recipient_id' es el telefono. Un envio por BSUID (ver
                    # _destinatario) trae el identificador en
                    # 'recipient_user_id' -- mismo patron de identidad dual
                    # que mensajes_entrantes(), y sin este respaldo el acuse
                    # de un BSUID queda con 'de: None' en el log.
                    "de": s.get("recipient_id") or s.get("recipient_user_id"),
                    # Solo el codigo. El texto ('message') y el detalle
                    # ('error_data.details') de Meta se leian y terminaban en
                    # el log de cada acuse fallido; no se extraen, asi nadie
                    # los puede volver a imprimir ni guardar. El motivo legible
                    # lo arma Dexter desde el codigo (api._motivo_de_fallo).
                    "codigo": err.get("code"),
                    "conversacion": conv.get("id"),
                    "categoria": ((conv.get("origin") or {}).get("type")
                                  or conv.get("category")),
                })
    return salida


# =============================================================================
#  SALIDA  -  enviar
# =============================================================================

def _url(config, recurso: str) -> str:
    cfg = _cfg(config)
    base = (cfg.api_base or API_BASE_POR_DEFECTO).rstrip("/")
    return f"{base}/{cfg.version_api}/{recurso}"


def _post(config, tenant: str, recurso: str, payload: dict) -> dict:
    #  Un entorno de pruebas no le escribe a nadie (nucleo/seguridad/entorno.py).
    if entorno.activo():
        raise ErrorWhatsApp(entorno.motivo("El mensaje de WhatsApp"),
                            operacion="el envío")
    token = _secreto(tenant, _cfg(config).token_ref,
                     "de envio (token_ref)")
    r = requests.post(
        _url(config, recurso),
        headers={"Authorization": f"Bearer {token}"},
        json=payload, timeout=TIMEOUT_SEGUNDOS)

    if r.status_code >= 400:
        error = _rechazo(r, "el envío")
        if error.codigo == CODIGO_FUERA_DE_VENTANA:
            raise ErrorWhatsApp(
                "Pasaron mas de 24 horas desde el ultimo mensaje del cliente, "
                "asi que WhatsApp ya no acepta texto libre: hay que usar una "
                "plantilla aprobada.",
                codigo=error.codigo, http_status=error.http_status,
                operacion=error.operacion)
        raise error

    return r.json()


def _destinatario(para: str) -> dict:
    """
    El campo con el que se nombra a quien recibe. NO es siempre el mismo, y
    confundirlos es un error mudo.

    'to' es para un TELEFONO. 'recipient' es para un BSUID (Business-Scoped
    User ID, ej. 'CO.1360399936298471'), que es lo que Meta entrega desde abril
    de 2026 cuando la persona escondio su numero detras de un nombre de
    usuario. Los envios a BSUID se habilitaron en julio de 2026.

    Mandar un BSUID por 'to' NO da un error claro: Meta acepta la peticion, le
    extrae los digitos, los trata como telefono, y el fallo llega despues y por
    otro lado -- un 131026 ("no es un numero de WhatsApp") en el webhook de
    estados. Costo dias de buscar la causa donde no estaba.

    El 'CO.' es parte del identificador, no un prefijo de pais: la
    documentacion avisa que quitarle el punto o los caracteres alfanumericos
    hace fallar la peticion.
    """
    para = (para or "").strip()
    if not para:
        raise ErrorWhatsApp("No hay a quien enviarle el mensaje.")
    # Solo digitos = telefono. Cualquier otra cosa se trata como BSUID: es mas
    # seguro que buscar el 'CO.', que es el prefijo de UN pais y no una regla.
    return {"to": para} if para.isdigit() else {"recipient": para}


def enviar_texto(config, tenant: str, para: str, texto: str) -> str | None:
    """
    Un mensaje de texto al cliente. Devuelve el wamid del mensaje enviado, que
    es con lo que despues se casan los acuses de entrega.

    Levanta ErrorWhatsApp con el motivo legible -- ver la nota sobre la ventana
    de 24 h en el encabezado. Quien llama decide si eso se le muestra a un
    agente (si, en la bandeja) o solo se registra (en el turno del bot, donde
    no hay nadie mirando).
    """
    if not texto or not texto.strip():
        raise ErrorWhatsApp("No se envia un mensaje vacio.")

    cfg = _cfg(config)
    emisor = _secreto(tenant, cfg.phone_number_id_ref,
                      "del numero emisor (phone_number_id_ref)")
    respuesta = _post(config, tenant, f"{emisor}/messages", {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        **_destinatario(para),
        "type": "text",
        # preview_url en False a proposito: una vista previa de enlace la
        # genera Meta trayendo la pagina, y no hace falta para lo que responde
        # el asistente.
        "text": {"preview_url": False, "body": texto},
    })
    mensajes = respuesta.get("messages") or []
    return mensajes[0].get("id") if mensajes else None


# =============================================================================
#  SALIDA DE MULTIMEDIA
# =============================================================================
#  Enviar un archivo son DOS peticiones, no una: primero se sube y Meta
#  devuelve un id, despues se manda un mensaje que referencia ese id. No hay
#  forma de mandar los bytes en el mismo POST del mensaje.
#
#  Los limites de abajo son los que publica Meta y NO se pueden descubrir
#  probando: pasarse devuelve un error generico despues de haber subido el
#  archivo entero. Se validan ANTES de subir para no gastar la subida ni
#  hacerle esperar a nadie por un rechazo evitable.
#
#  El 'caption' NO es universal, y es la trampa mas facil de este bloque:
#  imagen y documento lo aceptan, AUDIO NO. Mandar un caption con un audio
#  no da error -- Meta lo ignora en silencio-- y el texto que alguien escribio
#  junto a su nota de voz no le llega nunca al cliente. Por eso 'acepta_pie'
#  es un dato del tipo y no una suposicion de quien llama.

LIMITES_MEDIA = {
    "image": {
        "mime": ("image/jpeg", "image/png"),
        "max_bytes": 5 * 1024 * 1024,
        "acepta_pie": True,
        "etiqueta": "Imagen",
    },
    "document": {
        # Meta acepta practicamente cualquier tipo aca; la lista abierta es
        # deliberada. Lo que si es fijo es el tope.
        "mime": (),
        "max_bytes": 100 * 1024 * 1024,
        "acepta_pie": True,
        "etiqueta": "Documento",
    },
    "audio": {
        # 'audio/ogg' SOLO con codec opus, que es justo lo que graba
        # MediaRecorder en un navegador. Otros ogg los rechaza.
        "mime": ("audio/aac", "audio/mp4", "audio/mpeg", "audio/amr",
                 "audio/ogg"),
        "max_bytes": 16 * 1024 * 1024,
        "acepta_pie": False,
        "etiqueta": "Audio",
    },
}


def limites_media() -> dict:
    """Lo que el canal acepta, para que la interfaz valide antes de subir."""
    return {t: dict(v) for t, v in LIMITES_MEDIA.items()}


def _validar_media(tipo: str, mime: str, tamano: int) -> None:
    limite = LIMITES_MEDIA.get(tipo)
    if not limite:
        raise ErrorWhatsApp(f"WhatsApp no acepta envios de tipo '{tipo}'.")
    if limite["mime"] and mime not in limite["mime"]:
        raise ErrorWhatsApp(
            f"WhatsApp no acepta '{mime}' como {limite['etiqueta'].lower()}. "
            f"Acepta: {', '.join(limite['mime'])}.")
    if tamano > limite["max_bytes"]:
        tope = limite["max_bytes"] // (1024 * 1024)
        raise ErrorWhatsApp(
            f"El archivo pesa {tamano / (1024 * 1024):.1f} MB y el tope de "
            f"WhatsApp para {limite['etiqueta'].lower()} es {tope} MB.")


def subir_media(config, tenant: str, contenido: bytes, mime: str,
                nombre: str = "archivo") -> str:
    """
    Sube el archivo y devuelve el id que Meta le asigna.

    Ese id CADUCA (Meta documenta 30 dias) y sirve una sola vez por
    conversacion: no se guarda como si fuera una URL permanente. Lo que se
    guarda de nuestro lado son los bytes, en asistente.media, igual que con lo
    que entra.
    """
    if entorno.activo():
        raise ErrorWhatsApp(entorno.motivo("El archivo para WhatsApp"),
                            operacion="la subida")
    cfg = _cfg(config)
    token = _secreto(tenant, cfg.token_ref, "de envio (token_ref)")
    emisor = _secreto(tenant, cfg.phone_number_id_ref,
                      "del numero emisor (phone_number_id_ref)")

    # multipart, NO json: este es el unico endpoint del canal que no manda un
    # cuerpo JSON, y 'messaging_product' viaja como campo del formulario.
    r = requests.post(
        _url(config, f"{emisor}/media"),
        headers={"Authorization": f"Bearer {token}"},
        data={"messaging_product": "whatsapp", "type": mime},
        files={"file": (nombre, contenido, mime)},
        timeout=TIMEOUT_SEGUNDOS * 3)  # una subida no es una peticion de texto

    if r.status_code >= 400:
        raise _rechazo(r, "la subida del archivo")

    media_id = (r.json() or {}).get("id")
    if not media_id:
        raise ErrorWhatsApp("WhatsApp acepto la subida pero no devolvio un id.")
    return media_id


def enviar_media(config, tenant: str, para: str, tipo: str,
                 contenido: bytes, mime: str, nombre: str = "archivo",
                 pie: str = "") -> str | None:
    """
    Un archivo al cliente: valida, sube y envia. Devuelve el wamid.

    'tipo' es image | document | audio -- las tres que esta integracion
    soporta hoy. Video y sticker existen en la API de Meta y NO estan aca a
    proposito: no se probaron contra esta cuenta, y declararlos sin haberlos
    probado es exactamente lo que la regla de la API de WispHub prohibe.
    """
    _validar_media(tipo, mime, len(contenido or b""))
    media_id = subir_media(config, tenant, contenido, mime, nombre)

    cuerpo = {"id": media_id}
    if tipo == "document":
        # Sin esto el cliente recibe el documento con un nombre generado por
        # Meta y no sabe que le mandaron.
        cuerpo["filename"] = nombre
    if pie.strip() and LIMITES_MEDIA[tipo]["acepta_pie"]:
        cuerpo["caption"] = pie.strip()

    cfg = _cfg(config)
    emisor = _secreto(tenant, cfg.phone_number_id_ref,
                      "del numero emisor (phone_number_id_ref)")
    respuesta = _post(config, tenant, f"{emisor}/messages", {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        **_destinatario(para),
        "type": tipo,
        tipo: cuerpo,
    })
    mensajes = respuesta.get("messages") or []
    return mensajes[0].get("id") if mensajes else None


def enviar_plantilla(config, tenant: str, para: str, plantilla: str,
                     variables: list[str] | None = None,
                     idioma: str = "es") -> str | None:
    """
    Un mensaje de PLANTILLA, que es la unica forma de escribirle primero a
    alguien o de contestar pasadas las 24 h.

    'plantilla' es la clave declarada en canales.whatsapp.plantillas del
    tenant, no el nombre que tiene en Meta: asi el codigo que avisa de una mora
    dice 'aviso_mora' y cada empresa mapea eso al nombre que registro.

    'variables' llena los {{1}}, {{2}}... del cuerpo, EN ORDEN. Meta rechaza el
    envio si la cantidad no coincide con la plantilla aprobada, y ese error
    llega como un rechazo generico -- por eso se valida antes lo que se puede.

    ⚠️ RIESGO LATENTE (20/09/2026). Este camino manda todo al CUERPO y en orden
    posicional, porque NO lee la plantilla de Meta: hacerlo pondria una llamada
    HTTP en el camino de un aviso. Asi que una plantilla declarada que tuviera
    variables en el ENCABEZADO, o parametros NOMBRADOS, se enviaria mal -- es
    el mismo defecto que se corrigio para el camino de la pantalla, donde la
    ficha si se lee (enviar_plantilla_aprobada).

    Hoy no es un defecto activo: el unico tenant declara 'plantillas: {}', asi
    que este camino no puede mandar nada. Se vuelve activo en cuanto alguien
    declare una plantilla con encabezado variable o nombrada. Medido sobre el
    repo; la fuente de verdad es 'asistente.tenant_config', que no se consulto.

    ⚠️ El texto de una plantilla lo aprueba Meta, no nosotros. Cambiarlo exige
    volver a pasar por su revision (dias). Lo que se puede cambiar sin tramite
    son las variables.
    """
    cfg = _cfg(config)
    nombre_real = cfg.plantillas.get(plantilla)
    if not nombre_real:
        raise ErrorWhatsApp(
            f"La plantilla '{plantilla}' no esta declarada en "
            f"canales.whatsapp.plantillas. Declaradas: "
            f"{', '.join(sorted(cfg.plantillas)) or 'ninguna'}.")

    return enviar_plantilla_aprobada(config, tenant, para, nombre_real,
                                     variables, idioma)


def enviar_plantilla_aprobada(config, tenant: str, para: str, nombre_real: str,
                              variables: list[str] | None = None,
                              idioma: str = "es",
                              plantilla: dict | None = None) -> str | None:
    """
    Manda una plantilla por su nombre REAL en Meta, sin pasar por el mapeo de
    'canales.whatsapp.plantillas'.

    POR QUE EXISTE, sabiendo que enviar_plantilla() ya hace casi lo mismo:
    ese mapeo esta para que el CODIGO diga 'aviso_mora' y cada empresa lo ate
    al nombre que registro -- indirection util cuando quien elige es un
    programa. Cuando quien elige es una persona, mirando la lista de lo que
    Meta ya aprobo para esta cuenta, la indirection no agrega nada y ademas
    obliga a escribir tenant_config para poder mandar algo que ya estaba
    aprobado.

    No debilita ninguna garantia: lo que se puede mandar sigue acotado a lo
    que Meta aprobo (la pantalla arma la lista con plantillas_aprobadas), y
    hay una persona apretando el boton. Lo que NO debe hacer es llamarse
    desde el motor durante un turno -- para eso esta enviar_plantilla(), que
    exige la declaracion explicita.

    'plantilla' es la ficha ya leida de Meta (_desarmar_plantilla). Con ella,
    los valores se reparten entre encabezado y cuerpo y los nombrados viajan
    con su nombre. SIN ella se cae al camino viejo -- todo al cuerpo, en orden
    posicional-- que es lo que puede hacer quien no leyo la plantilla: sirve
    para una plantilla declarada en el YAML del tenant, cuyo texto se conoce,
    y NO para una elegida de la lista de aprobadas.
    """
    if plantilla is not None:
        componentes = componentes_de_plantilla(plantilla, list(variables or []))
    elif variables:
        componentes = [{
            "type": "body",
            "parameters": [{"type": "text", "text": str(v)} for v in variables],
        }]
    else:
        componentes = []

    emisor = _secreto(tenant, _cfg(config).phone_number_id_ref,
                      "del numero emisor (phone_number_id_ref)")
    respuesta = _post(config, tenant, f"{emisor}/messages", {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        **_destinatario(para),
        "type": "template",
        "template": {
            "name": nombre_real,
            "language": {"code": idioma},
            **({"components": componentes} if componentes else {}),
        },
    })
    mensajes = respuesta.get("messages") or []
    return mensajes[0].get("id") if mensajes else None


def plantillas_aprobadas(config, tenant: str) -> list[dict]:
    """
    Que plantillas tiene aprobadas la empresa en Meta, con su estado.

    Sirve para dos cosas que hoy se hacen a ciegas: ver si lo declarado en el
    YAML existe de verdad del otro lado, y saber si una que se mando a aprobar
    ya paso. Necesita el waba_id (el phone_number_id NO sirve aca).
    """
    cfg = _cfg(config)
    waba = _secreto(tenant, cfg.waba_id_ref, "de la cuenta (waba_id_ref)")
    token = _secreto(tenant, cfg.token_ref, "de envio (token_ref)")

    r = requests.get(_url(config, f"{waba}/message_templates"),
                     headers={"Authorization": f"Bearer {token}"},
                     params={"limit": 100}, timeout=TIMEOUT_SEGUNDOS)
    if r.status_code >= 400:
        raise _rechazo(r, "la lectura de plantillas")

    return [_desarmar_plantilla(p) for p in (r.json().get("data") or [])]


#: Lo que se le pide a Meta del numero emisor. Medido el 28/10/2026 contra el
#: numero real (v23.0): todos estos campos se aceptan y un campo inventado da 400
#: con codigo 100, asi que un campo mal escrito no pasaria callado.
#: 'messaging_limit_tier' se acepta pero NO VIENE en la respuesta de esta
#: version: el limite diario de envios no se puede mostrar desde aca.
CAMPOS_SALUD = ("display_phone_number,verified_name,quality_rating,status,"
                "name_status,platform_type,throughput,account_mode,"
                "is_official_business_account,messaging_limit_tier")


def salud_del_numero(config, tenant: str) -> dict:
    """
    Como ve Meta al numero emisor: calidad, estado, nombre visible y modo.

    La CALIDAD es la que importa: la bajan los bloqueos y los reportes de los
    clientes, y en amarillo o rojo Meta empieza a limitar los envios de TODA
    la empresa. Nadie la veia sin entrar al panel de Meta.

    Del numero sale solo el final: es el de la empresa, no el de un cliente,
    pero la pantalla no necesita mas para reconocerlo. Lo que Meta no mande
    queda en None -- no se inventa un valor.
    """
    cfg = _cfg(config)
    telefono = _secreto(tenant, cfg.phone_number_id_ref, "del numero (phone_number_id_ref)")
    token = _secreto(tenant, cfg.token_ref, "de envio (token_ref)")

    r = requests.get(_url(config, telefono),
                     headers={"Authorization": f"Bearer {token}"},
                     params={"fields": CAMPOS_SALUD}, timeout=TIMEOUT_SEGUNDOS)
    if r.status_code >= 400:
        raise _rechazo(r, "la lectura del numero")

    d = r.json()
    numero = str(d.get("display_phone_number") or "")
    return {
        "numero_final": numero[-4:] if numero else None,
        "nombre_visible": d.get("verified_name"),
        "estado_nombre": d.get("name_status"),
        "calidad": d.get("quality_rating"),
        "estado": d.get("status"),
        "modo": d.get("account_mode"),
        "plataforma": d.get("platform_type"),
        "nivel_envio": (d.get("throughput") or {}).get("level"),
        "limite_diario": d.get("messaging_limit_tier"),
        "cuenta_oficial": d.get("is_official_business_account"),
    }


#: Un hueco de plantilla. Meta acepta DOS formatos y no los mezcla en una
#: misma plantilla: posicional ({{1}}) y nombrado ({{customer_name}}, desde
#: 2024). Sin espacios a proposito: el reemplazo del texto es literal, y un
#: regex mas permisivo que el reemplazo deja huecos contados pero sin llenar.
_HUECO = re.compile(r"\{\{([A-Za-z0-9_]+)\}\}")


def huecos_de(texto: str) -> tuple[str, list[str]]:
    """
    Que variables pide un texto de plantilla, y en que formato.

    Devuelve ('posicional'|'nombrado'|'mixto'|'', los huecos EN ORDEN).

    Posicional: la lista va COMPLETA hasta el mayor numero, aunque el texto
    repita {{1}} o se saltee el {{2}}. Meta espera un parametro por posicion,
    no uno por hueco distinto.

    Nombrado: en orden de primera aparicion y sin repetir -- Meta identifica
    cada parametro por su nombre, asi que un nombre que aparece dos veces es
    un solo valor.

    'mixto' no es un formato de Meta: es una plantilla que no deberia existir.
    Se devuelve como tal en vez de adivinar, porque cualquiera de las dos
    lecturas manda un valor en el lugar equivocado.
    """
    encontrados = _HUECO.findall(texto or "")
    if not encontrados:
        return "", []
    numeros = [n for n in encontrados if n.isdigit()]
    nombres = [n for n in encontrados if not n.isdigit()]
    if numeros and nombres:
        return "mixto", []
    if numeros:
        return "posicional", [str(i) for i in range(1, max(int(n) for n in numeros) + 1)]
    return "nombrado", list(dict.fromkeys(nombres))


def _formato_comun(*formatos: str) -> str:
    """El formato de la plantilla entera. Dos componentes que no coinciden son
    tan inservibles como un componente mixto."""
    presentes = {f for f in formatos if f}
    if "mixto" in presentes or len(presentes) > 1:
        return "mixto"
    return presentes.pop() if presentes else ""


def _desarmar_plantilla(p: dict) -> dict:
    """
    De la forma de Meta a lo que hace falta para mostrarla y completarla.

    Los huecos se DEDUCEN del texto en vez de confiar en un campo aparte: Meta
    rechaza el envio si lo que se manda no coincide con la plantilla aprobada,
    y ese rechazo llega como un error generico que no dice cual fue el
    problema. Leyendo el texto que la propia API devuelve, la pantalla pide
    exactamente los que hay.

    SE MIRAN LOS DOS COMPONENTES, no solo el cuerpo: un encabezado de texto
    tambien puede tener variables, y Meta las cuenta aparte. Una plantilla asi
    se enviaba con un valor de menos y el rechazo no decia por que.
    """
    encabezado = cuerpo = pie = ""
    encabezado_formato = ""
    botones: list[str] = []
    for c in p.get("components") or []:
        tipo = (c.get("type") or "").upper()
        if tipo == "HEADER":
            encabezado_formato = (c.get("format") or "TEXT").upper()
        if tipo == "HEADER" and (c.get("format") or "TEXT").upper() == "TEXT":
            encabezado = c.get("text") or ""
        elif tipo == "BODY":
            cuerpo = c.get("text") or ""
        elif tipo == "FOOTER":
            pie = c.get("text") or ""
        elif tipo == "BUTTONS":
            botones = [b.get("text") or "" for b in (c.get("buttons") or [])]

    formato_e, del_encabezado = huecos_de(encabezado)
    formato_c, del_cuerpo = huecos_de(cuerpo)
    formato = _formato_comun(formato_e, formato_c)
    return {
        "nombre": p.get("name"), "estado": p.get("status"),
        "idioma": p.get("language"), "categoria": p.get("category"),
        "encabezado": encabezado, "cuerpo": cuerpo,
        "formato_variables": formato,
        # Los huecos de cada componente, por separado y en orden. Separados
        # porque en posicional CADA COMPONENTE numera desde 1: el {{1}} del
        # encabezado y el {{1}} del cuerpo son dos valores distintos.
        "variables_encabezado": del_encabezado,
        "variables_cuerpo": del_cuerpo,
        # Cuantos valores hay que pedir en total. Sigue siendo un numero
        # porque es lo que la pantalla pregunta y lo que el endpoint valida.
        "variables": len(del_encabezado) + len(del_cuerpo),
        # Para mostrarla entera en Ajustes (28/10/2026). El pie y los botones
        # no llevan variables en las que arma Dexter, asi que no cambian que
        # valores se piden.
        "pie": pie,
        "botones": botones,
        # '' sin encabezado; 'TEXT', o 'IMAGE'/'DOCUMENT'/'VIDEO'/'LOCATION'
        # (01/12/2026). Un encabezado de imagen no tiene texto que mostrar, y
        # sin este campo no se distinguia de no tener encabezado: un aviso asi
        # mandado como texto libre perderia la imagen sin que nadie lo notara.
        "encabezado_formato": encabezado_formato,
        "motivo_rechazo": p.get("rejected_reason") if p.get("rejected_reason") not in (None, "NONE") else None,
    }


def _rellenar(texto: str, huecos: list[str], valores: list[str]) -> str:
    """Cada hueco con su valor, por posicion en la lista de huecos."""
    for hueco, valor in zip(huecos, valores):
        texto = texto.replace("{{" + hueco + "}}", valor)
    return texto


def texto_de_plantilla(plantilla: dict, variables: list[str], *, con_pie: bool = False) -> str:
    """
    El texto final de una plantilla, con los huecos reemplazados: lo que va a
    leer el cliente.

    Reparte la lista plana igual que componentes_de_plantilla: primero el
    encabezado, despues el cuerpo. Y rellena CADA componente con los suyos,
    porque en posicional los dos numeran desde 1 -- el {{1}} del cuerpo no es
    el mismo valor que el {{1}} del encabezado. Si este reparto dejara de
    coincidir con el del envio, el cliente leeria una cosa y el hilo otra.

    Vive aca desde el 01/12/2026 (antes era api._armar_plantilla, que ahora la
    llama): un aviso automatico con la ventana abierta sale como TEXTO armado
    con esto, y tiene que ser letra por letra lo que diria la plantilla.
    'con_pie' agrega el pie, que la plantilla muestra y el hilo no guarda.
    """
    variables = list(variables or [])
    del_encabezado = list(plantilla.get("variables_encabezado") or [])
    del_cuerpo = list(plantilla.get("variables_cuerpo") or [])
    corte = len(del_encabezado)
    encabezado = _rellenar(plantilla.get("encabezado") or "",
                           del_encabezado, variables[:corte]).strip()
    cuerpo = _rellenar(plantilla.get("cuerpo") or "", del_cuerpo,
                       variables[corte:corte + len(del_cuerpo)])
    texto = f"{encabezado}\n\n{cuerpo}".strip() if encabezado else cuerpo
    pie = (plantilla.get("pie") or "").strip()
    if con_pie and pie:
        texto = f"{texto}\n\n{pie}"
    return texto


def se_puede_como_texto(plantilla: dict | None) -> bool:
    """
    Si un aviso de esta plantilla puede salir como TEXTO LIBRE cuando la
    ventana de 24 h esta abierta, sin que el cliente note la diferencia.

    POR QUE (01/12/2026): desde el 1/10/2026 Meta cobra por mensaje las
    plantillas de utilidad aunque la ventana este abierta, y los mensajes de
    texto libre tienen un cupo gratis por numero y por mes (CUPO_SERVICIO_
    GRATIS_MES). El mismo aviso, mandado como texto con la ventana abierta,
    entra en ese cupo.

    SOLO si el texto armado es TODO lo que la plantilla muestra:
      - de UTILIDAD (un aviso transaccional). Marketing sigue como plantilla:
        no se usa la ventana para mandar publicidad;
      - sin botones (se perderian) y sin encabezado de imagen, documento o
        video (no hay texto que lo reemplace);
      - con las variables en un formato que se sabe rellenar.
    Ante la duda, plantilla: es lo que se hacia siempre.
    """
    if not plantilla:
        return False
    return ((plantilla.get("categoria") or "").upper() == "UTILITY"
            and not plantilla.get("botones")
            and (plantilla.get("encabezado_formato") or "") in ("", "TEXT")
            and plantilla.get("formato_variables") in ("", "posicional", "nombrado")
            and bool((plantilla.get("cuerpo") or "").strip()))


#: Los mensajes de texto libre (de SERVICIO) que Meta no cobra por numero y por
#: mes, desde el 1/10/2026 (pagina de precios de Meta, leida el 02/12/2026; no
#: se acumulan de un mes al otro). Es la regla de Meta, no una preferencia de la
#: empresa: vive aca, como VENTANA_HORAS. La pantalla la usa SOLO para dibujar
#: el medidor: lo que se cobra de verdad lo dice `uso_del_mes`, que es lo que
#: Meta factura.
CUPO_SERVICIO_GRATIS_MES = 1000


def uso_del_mes(config, tenant: str, desde: int, hasta: int) -> dict:
    """
    Lo que Meta cuenta y cobra de los mensajes de la empresa entre 'desde' y
    'hasta' (UNIX segundos): por categoria (SERVICE, UTILITY, MARKETING, ...) y
    por tipo de precio (FREE_CUSTOMER_SERVICE, FREE_ENTRY_POINT, REGULAR).

    ES LA FUENTE DE LA FACTURA (01/12/2026). Contar en la base de Dexter diria
    cuantos mensajes salieron, no cuales cobra Meta: el cupo gratis, la entrada
    por anuncio y la categoria los decide Meta. 'pricing_analytics' de la API
    de administracion (formato verificado en su documentacion el 02/12/2026):
    GET /{waba}?fields=pricing_analytics.start().end().granularity(DAILY)
    .dimensions(PRICING_CATEGORY,PRICING_TYPE). El costo viene en la moneda de
    la cuenta y Meta lo da como aproximado; no viene si la cuenta usa la linea
    de credito de un proveedor.

    Devuelve {'filas': [{categoria, tipo, volumen, costo}], 'volumen', 'costo',
    'servicio_gratis', 'servicio_cobrado'}. Levanta ErrorWhatsApp si Meta no
    contesta: quien llama decide como decirlo.
    """
    cfg = _cfg(config)
    waba = _secreto(tenant, cfg.waba_id_ref, "de la cuenta (waba_id_ref)")
    token = _secreto(tenant, cfg.token_ref, "de envio (token_ref)")
    campo = (f"pricing_analytics.start({int(desde)}).end({int(hasta)})"
             ".granularity(DAILY).dimensions(PRICING_CATEGORY,PRICING_TYPE)")
    r = requests.get(_url(config, waba), headers={"Authorization": f"Bearer {token}"},
                     params={"fields": campo}, timeout=TIMEOUT_SEGUNDOS)
    if r.status_code >= 400:
        raise _rechazo(r, "la lectura del uso de WhatsApp")

    juntos: dict = {}
    for bloque in ((r.json() or {}).get("pricing_analytics") or {}).get("data") or []:
        for punto in bloque.get("data_points") or []:
            clave = (str(punto.get("pricing_category") or "?"), str(punto.get("pricing_type") or "?"))
            fila = juntos.setdefault(clave, {"volumen": 0, "costo": 0.0, "con_costo": False})
            fila["volumen"] += int(punto.get("volume") or 0)
            if punto.get("cost") is not None:
                fila["costo"] += float(punto.get("cost") or 0)
                fila["con_costo"] = True
    filas = [{"categoria": c, "tipo": t, "volumen": f["volumen"],
              # None, y no 0, cuando Meta no mando costo: «no se sabe» no es
              # «gratis» (cuentas con linea de credito de un proveedor).
              "costo": round(f["costo"], 6) if f["con_costo"] else None}
             for (c, t), f in sorted(juntos.items())]
    hay_costo = any(f["costo"] is not None for f in filas)
    return {
        "filas": filas,
        "volumen": sum(f["volumen"] for f in filas),
        "costo": round(sum(f["costo"] or 0 for f in filas), 6) if hay_costo else None,
        "servicio_gratis": sum(f["volumen"] for f in filas
                               if f["categoria"] == "SERVICE" and f["tipo"] == "FREE_CUSTOMER_SERVICE"),
        "servicio_cobrado": sum(f["volumen"] for f in filas
                                if f["categoria"] == "SERVICE" and f["tipo"] == "REGULAR"),
    }


# =============================================================================
#  ALTA Y BAJA DE PLANTILLAS  --  28/10/2026
# =============================================================================
#  Las reglas de Meta para una plantilla nueva. Se validan ANTES de mandarla:
#  un rechazo de Meta llega con un codigo y nada mas (su texto no se conserva,
#  ver ErrorWhatsApp), asi que quien la escribe no sabria que corregir.
#  Medido el 28/10/2026 con un nombre invalido: 400, codigo 100, subcodigo
#  2388046 ("solo letras en minuscula y guiones bajos") -- el permiso para
#  crear esta. Las demas reglas son las documentadas por Meta; las confirma el
#  primer alta real.
NOMBRE_PLANTILLA = re.compile(r"^[a-z0-9_]{1,512}$")
IDIOMA_PLANTILLA = re.compile(r"^[a-z]{2,3}(_[A-Z]{2})?$")
CATEGORIAS_PLANTILLA = ("UTILITY", "MARKETING")
MAX_CUERPO, MAX_ENCABEZADO, MAX_PIE = 1024, 60, 60
MAX_BOTONES, MAX_TEXTO_BOTON = 10, 25
#: Los subcodigos de Meta que ya se midieron, dichos para quien la escribe.
RECHAZOS_CONOCIDOS = {
    2388046: "El nombre solo puede tener letras minúsculas, números y guiones bajos.",
}


class PlantillaInvalida(ValueError):
    """Una plantilla que Meta rechazaria. El texto lo escribe Dexter y es para
    quien la esta armando."""


def armar_plantilla_nueva(datos: dict) -> dict:
    """
    El pedido de alta para Meta, o PlantillaInvalida con el motivo.

    Solo variables NUMERADAS ({{1}}, {{2}}...) y solo en el cuerpo: es lo que
    el resto de Dexter ya sabe completar y mostrar, y cada variable lleva un
    EJEMPLO, que Meta exige para revisarla.
    """
    datos = datos or {}
    nombre = str(datos.get("nombre") or "").strip()
    if not NOMBRE_PLANTILLA.match(nombre):
        raise PlantillaInvalida(RECHAZOS_CONOCIDOS[2388046])
    categoria = str(datos.get("categoria") or "").strip().upper()
    if categoria not in CATEGORIAS_PLANTILLA:
        raise PlantillaInvalida("La categoría tiene que ser Servicio (UTILITY) o Marketing (MARKETING).")
    idioma = str(datos.get("idioma") or "es").strip()
    if not IDIOMA_PLANTILLA.match(idioma):
        raise PlantillaInvalida("El idioma no es válido (por ejemplo: es, es_CO).")

    cuerpo = str(datos.get("cuerpo") or "").strip()
    if not cuerpo:
        raise PlantillaInvalida("Falta el texto del mensaje.")
    if len(cuerpo) > MAX_CUERPO:
        raise PlantillaInvalida(f"El texto del mensaje tiene más de {MAX_CUERPO} caracteres.")
    # Las variables TAL COMO APARECEN, no huecos_de(): ese devuelve 1..maximo
    # (sirve para completar una que ya existe), y con {{1}} y {{3}} diria que
    # hay tres sin saltos.
    huecos = _HUECO.findall(cuerpo)
    if huecos and not all(h.isdigit() for h in huecos):
        raise PlantillaInvalida("Usá variables numeradas: {{1}}, {{2}}, en ese orden.")
    if [int(h) for h in huecos] != list(range(1, len(huecos) + 1)):
        raise PlantillaInvalida("Las variables van numeradas desde {{1}}, sin saltos ni repetidas, en orden.")
    if huecos and (cuerpo.startswith("{{") or cuerpo.endswith("}}")):
        raise PlantillaInvalida("El mensaje no puede empezar ni terminar con una variable: agregá texto antes y después.")
    ejemplos = [str(e).strip() for e in (datos.get("ejemplos") or [])]
    if len(ejemplos) != len(huecos) or not all(ejemplos):
        raise PlantillaInvalida("Cada variable necesita un ejemplo: Meta lo usa para revisarla.")

    componentes: list[dict] = []
    encabezado = str(datos.get("encabezado") or "").strip()
    if encabezado:
        if len(encabezado) > MAX_ENCABEZADO or "{{" in encabezado:
            raise PlantillaInvalida(f"El título va sin variables y hasta {MAX_ENCABEZADO} caracteres.")
        componentes.append({"type": "HEADER", "format": "TEXT", "text": encabezado})
    cuerpo_c: dict = {"type": "BODY", "text": cuerpo}
    if ejemplos:
        cuerpo_c["example"] = {"body_text": [ejemplos]}
    componentes.append(cuerpo_c)
    pie = str(datos.get("pie") or "").strip()
    if pie:
        if len(pie) > MAX_PIE or "{{" in pie:
            raise PlantillaInvalida(f"El pie va sin variables y hasta {MAX_PIE} caracteres.")
        componentes.append({"type": "FOOTER", "text": pie})
    botones = [str(b).strip() for b in (datos.get("botones") or []) if str(b).strip()]
    if len(botones) > MAX_BOTONES:
        raise PlantillaInvalida(f"Hasta {MAX_BOTONES} botones de respuesta.")
    if any(len(b) > MAX_TEXTO_BOTON for b in botones):
        raise PlantillaInvalida(f"Cada botón va hasta {MAX_TEXTO_BOTON} caracteres.")
    if len(set(b.casefold() for b in botones)) != len(botones):
        raise PlantillaInvalida("Hay dos botones con el mismo texto.")
    if botones:
        componentes.append({"type": "BUTTONS",
                            "buttons": [{"type": "QUICK_REPLY", "text": b} for b in botones]})
    return {"name": nombre, "language": idioma, "category": categoria, "components": componentes}


def _rechazo_de_alta(r, que: str) -> ErrorWhatsApp:
    """Como _rechazo, pero un subcodigo ya medido se dice en palabras."""
    error = _rechazo(r, que)
    try:
        sub = ((r.json() or {}).get("error") or {}).get("error_subcode")
    except ValueError:
        sub = None
    if sub in RECHAZOS_CONOCIDOS:
        return ErrorWhatsApp(f"WhatsApp rechazó {que}: {RECHAZOS_CONOCIDOS[sub]}",
                             codigo=error.codigo, http_status=error.http_status,
                             operacion=error.operacion)
    return error


def crear_plantilla(config, tenant: str, datos: dict) -> dict:
    """
    Manda una plantilla nueva a revision de Meta. Devuelve {nombre, estado,
    categoria}: casi siempre 'PENDING', y Meta puede CAMBIAR la categoria
    (una de servicio que suena a promocion pasa a marketing).
    """
    #  Las plantillas se crean en la cuenta REAL de Meta: desde un entorno de
    #  pruebas no. Esta escritura y el borrado de abajo son posteriores al
    #  parche del 20/10/2026, que solo cubria el envio y la subida.
    if entorno.activo():
        raise ErrorWhatsApp(entorno.motivo("La plantilla de WhatsApp"),
                            operacion="el alta de la plantilla")
    pedido = armar_plantilla_nueva(datos)
    cfg = _cfg(config)
    waba = _secreto(tenant, cfg.waba_id_ref, "de la cuenta (waba_id_ref)")
    token = _secreto(tenant, cfg.token_ref, "de envio (token_ref)")
    r = requests.post(_url(config, f"{waba}/message_templates"),
                      headers={"Authorization": f"Bearer {token}"},
                      json=pedido, timeout=TIMEOUT_SEGUNDOS)
    if r.status_code >= 400:
        raise _rechazo_de_alta(r, "la plantilla")
    d = r.json() or {}
    return {"nombre": pedido["name"], "estado": d.get("status"),
            "categoria": d.get("category") or pedido["category"]}


def borrar_plantilla(config, tenant: str, nombre: str) -> None:
    """Borra la plantilla (en todos sus idiomas). Meta no deja reusar el
    nombre de una aprobada por un tiempo: la pantalla lo avisa."""
    if entorno.activo():
        raise ErrorWhatsApp(entorno.motivo("El borrado de la plantilla de WhatsApp"),
                            operacion="el borrado de la plantilla")
    nombre = str(nombre or "").strip()
    if not NOMBRE_PLANTILLA.match(nombre):
        raise PlantillaInvalida(RECHAZOS_CONOCIDOS[2388046])
    cfg = _cfg(config)
    waba = _secreto(tenant, cfg.waba_id_ref, "de la cuenta (waba_id_ref)")
    token = _secreto(tenant, cfg.token_ref, "de envio (token_ref)")
    r = requests.delete(_url(config, f"{waba}/message_templates"),
                        headers={"Authorization": f"Bearer {token}"},
                        params={"name": nombre}, timeout=TIMEOUT_SEGUNDOS)
    if r.status_code >= 400:
        raise _rechazo(r, "el borrado de la plantilla")


def componentes_de_plantilla(plantilla: dict, variables: list) -> list[dict]:
    """
    Los 'components' que Meta espera, repartiendo la lista plana de valores
    entre encabezado y cuerpo.

    EL ORDEN ES CONTRACTUAL: primero los del ENCABEZADO, despues los del
    CUERPO -- el mismo en el que se leen en la pantalla y el mismo que usa
    _armar_plantilla para el texto que queda en el hilo. Cambiarlo en un solo
    lado manda un valor y guarda otro, y nadie lo nota hasta que un cliente
    recibe el nombre de otro.
    """
    del_encabezado = list(plantilla.get("variables_encabezado") or [])
    del_cuerpo = list(plantilla.get("variables_cuerpo") or [])
    nombrado = plantilla.get("formato_variables") == "nombrado"
    corte = len(del_encabezado)

    componentes = []
    for tipo, huecos, valores in (
            ("header", del_encabezado, variables[:corte]),
            ("body", del_cuerpo, variables[corte:corte + len(del_cuerpo)])):
        if not huecos:
            continue
        parametros = []
        for hueco, valor in zip(huecos, valores):
            parametro = {"type": "text", "text": str(valor)}
            if nombrado:
                # Con parametros nombrados Meta ata cada valor por su nombre,
                # no por su posicion. Sin este campo el envio se rechaza.
                parametro["parameter_name"] = hueco
            parametros.append(parametro)
        componentes.append({"type": tipo, "parameters": parametros})
    return componentes


# =============================================================================
#  MULTIMEDIA  -  bajar lo que mando el cliente
# =============================================================================
#  Para un ISP la foto de las luces del router es EL caso de soporte: dice en un
#  segundo lo que al cliente le cuesta tres mensajes explicar.
#
#  Son DOS pasos, no uno: Meta no entrega el archivo en el webhook, solo un id.
#  Con ese id se pide la ficha (que trae una URL firmada y temporal) y recien
#  ahi se descarga -- y esa segunda descarga TAMBIEN necesita el token, aunque
#  la URL ya venga firmada. Es el error mas facil de cometer aca.

# Un telefono moderno manda fotos de varios MB. Se rechaza antes de bajar lo que
# no vamos a poder guardar, en vez de descargarlo para descartarlo despues.
MAX_BYTES_DESCARGA = 16 * 1024 * 1024


def descargar_media(config, tenant: str, media_id: str) -> tuple[bytes, str]:
    """
    Devuelve (bytes, mime) del archivo que mando el cliente.

    Levanta ErrorWhatsApp si no se puede: quien llama decide si eso corta el
    turno (no, nunca) o solo deja al mensaje sin adjunto.
    """
    token = _secreto(tenant, _cfg(config).token_ref, "de envio (token_ref)")
    cabeceras = {"Authorization": f"Bearer {token}"}

    ficha = requests.get(_url(config, media_id), headers=cabeceras,
                         timeout=TIMEOUT_SEGUNDOS)
    if ficha.status_code >= 400:
        raise ErrorWhatsApp(
            f"No se pudo consultar el archivo {media_id}: {ficha.status_code}")
    datos = ficha.json()
    url = datos.get("url")
    if not url:
        raise ErrorWhatsApp(f"La ficha del archivo {media_id} no trae 'url'.")

    tamano = int(datos.get("file_size") or 0)
    if tamano > MAX_BYTES_DESCARGA:
        raise ErrorWhatsApp(
            f"El archivo pesa {tamano // 1024} KB, mas del maximo aceptado.")

    # La URL viene firmada y aun asi exige el token. Sin esta cabecera Meta
    # devuelve 401 y parece que la URL estuviera vencida.
    archivo = requests.get(url, headers=cabeceras, timeout=TIMEOUT_SEGUNDOS,
                           stream=True)
    if archivo.status_code >= 400:
        raise ErrorWhatsApp(
            f"No se pudo descargar el archivo {media_id}: {archivo.status_code}")

    contenido = archivo.content
    if len(contenido) > MAX_BYTES_DESCARGA:
        raise ErrorWhatsApp("El archivo descargado supera el maximo aceptado.")

    return contenido, datos.get("mime_type") or archivo.headers.get("Content-Type", "")


def marcar_leido(config, tenant: str, wamid: str) -> None:
    """
    El doble tilde azul. Es cosmetico pero no gratuito en percepcion: sin esto
    el cliente no tiene ninguna señal de que su mensaje llego mientras el
    modelo piensa.

    Nunca levanta: que falle el acuse no puede impedir que se conteste.
    """
    try:
        cfg = _cfg(config)
        emisor = _secreto(tenant, cfg.phone_number_id_ref,
                          "del numero emisor (phone_number_id_ref)")
        _post(config, tenant, f"{emisor}/messages", {
            "messaging_product": "whatsapp",
            "status": "read",
            "message_id": wamid,
        })
    except Exception as e:
        registrar("whatsapp", "no se pudo marcar leido", tenant=tenant,
                  wamid=ref_proveedor(wamid), error=e)
