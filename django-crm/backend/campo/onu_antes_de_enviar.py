# -*- coding: utf-8 -*-
"""
================================================================================
LA ONU SE ACTIVA ANTES DE ENVIAR A VALIDACIÓN  (06/12/2026)
================================================================================
El usuario, mirando una instalación en «Por activar» con el punto «La ONU no
aparece activada desde la app: revísala en SmartOLT»: «cómo se hace si el
técnico se le olvidó activar la ONU». No había nada que se lo recordara: la app
dejaba enviar a validación sin activarla y la oficina se enteraba al revisar,
con el técnico ya en otra casa. Pidió construirlo.

QUÉ SE DECIDIÓ
--------------
* LA APP NO DEJA ENVIAR sin activar la ONU, en las órdenes cuya plantilla pone
  el botón «Activar la ONU» en algún paso y cuya empresa lo tiene encendido.
  Eso lo dice el servidor en el detalle de la orden (`la_pide`), igual que
  `valida_una_persona`: la app no adivina.
* HAY UNA SALIDA, porque a veces de verdad no se puede (sin señal en el sitio,
  la ONU no aparece en la red): el técnico toca «No pude activarla», elige el
  motivo, y con eso sí envía. El motivo viaja en los datos de la orden con la
  clave reservada `CLAVE`, por la misma cola sin señal que cualquier respuesta.
* LA OFICINA LO VE antes de aprobar: el punto de la ONU deja de decir «no
  aparece activada» y dice que el técnico avisó, con su motivo.
* SI LA ONU YA ESTABA ACTIVADA en la red cuando el técnico la buscó, la app lo
  avisa sola (motivo `YA_ESTABA`) y deja enviar: ahí no hay nada que activar.

LO QUE EL SERVIDOR NO HACE, A PROPÓSITO
---------------------------------------
* NO RECHAZA un envío a validación sin ONU. Hay teléfonos con la versión
  anterior de la app, que no conoce esta regla: rechazarles el envío dejaría la
  orden trabada en el teléfono sin que el técnico sepa por qué. La garantía del
  lado del servidor es la que ya había: una persona ve el punto de la ONU antes
  de aprobar.
* NO RECHAZA un aviso mal formado: lo limpia. El teléfono manda todas las
  respuestas pendientes de una orden JUNTAS, y un rechazo las deja a todas sin
  subir para siempre (ya pasó con otra cosa, PRD §8.65). Un aviso es un texto
  para la oficina, no una decisión: se acota y se guarda.
================================================================================
"""
from __future__ import annotations

import re

#: La clave del aviso en los datos de la orden. No puede chocar con un dato de
#: la plantilla: sus ids empiezan siempre con una letra (`plantillas._Ids`).
CLAVE = "_onu_no_activada"

#: Los motivos que ofrece la app, y cómo se le dicen a la oficina.
MOTIVOS = {
    "sin_senal": "no había señal en el sitio",
    "no_aparece": "la ONU no apareció en la red",
    "dio_error": "la activación dio error",
    "ya_estaba": "ya estaba activada en la red",
    "otro": "otro motivo",
}
OTRO = "otro"
#: NO ES «NO PUDE»: la ONU ya estaba autorizada cuando el técnico la buscó (la
#: app lo avisa sola al encontrarla así) o la activó la oficina por teléfono.
#: Buscar solo LEE y no deja ningún pedido, así que sin este aviso la app le
#: exigiría activar algo que ya no se puede activar. La oficina igual la mira:
#: que el serial esté autorizado no dice que sea la ONU de este cliente.
YA_ESTABA = "ya_estaba"
MAX_DETALLE = 200

#: Los estados de `ActivacionDeOnu` que cuentan como «activada».
ACTIVADA = ("activada", "ya_estaba")


def la_pide(orden, configuracion: dict | None = None) -> bool:
    """Si en esta orden la app exige activar la ONU antes de enviar.

    La empresa tiene «Activar ONU» encendido Y la plantilla de la orden pone
    ese botón en algún paso: sin el botón el técnico no tendría dónde
    activarla. Nunca levanta: ante la duda dice que no, que es no exigir."""
    try:
        if configuracion is None:
            from campo.contrato import configuracion_de

            configuracion = configuracion_de(orden.org)
        if not configuracion.get("activar_onu"):
            return False
        esquema = orden.tipo_trabajo_version.esquema or {}
        return any(isinstance(p, dict) and "onu" in (p.get("botones") or [])
                   for p in esquema.get("pasos") or [])
    except Exception:                                           # noqa: BLE001
        return False


def esta_activada(orden) -> bool:
    """Si el último pedido de activación de esta orden quedó bien. Nunca levanta."""
    try:
        from campo import activacion_onu

        u = activacion_onu.ultima(orden)
        return u is not None and u.estado in ACTIVADA
    except Exception:                                           # noqa: BLE001
        return False


def para_la_app(orden, configuracion: dict | None = None) -> dict:
    """Lo que viaja en el `tipo` del detalle: `{pide_activar_onu, onu_activada}`.

    Si no la pide no se pregunta por la activación: una consulta menos en cada
    orden que no es una instalación."""
    pide = la_pide(orden, configuracion)
    return {"pide_activar_onu": pide, "onu_activada": pide and esta_activada(orden)}


# =============================================================================
#  LO QUE MANDA EL TELÉFONO
# =============================================================================
def separar(valores: dict) -> tuple[dict, dict]:
    """(los demás datos, el aviso ya limpio bajo su clave —o vacío si no vino—)."""
    if CLAVE not in valores:
        return valores, {}
    return ({k: v for k, v in valores.items() if k != CLAVE},
            {CLAVE: limpiar(valores[CLAVE])})


def limpiar(crudo) -> dict | None:
    """El aviso, acotado: `{motivo, detalle}`, o None si el técnico lo quitó.

    NUNCA RECHAZA (ver arriba). Un motivo que no se conoce es «otro»; lo que no
    tiene forma de aviso se guarda como «otro» con ese texto."""
    if not crudo:
        return None
    if isinstance(crudo, dict):
        motivo, detalle = crudo.get("motivo"), crudo.get("detalle")
    else:
        motivo, detalle = crudo, ""
    motivo = motivo.strip().lower() if isinstance(motivo, str) else ""
    if motivo not in MOTIVOS:
        #  Lo que vino en lugar del motivo no se pierde: va al detalle.
        if not detalle and isinstance(crudo, (str, int, float)) and not isinstance(crudo, bool):
            detalle = str(crudo)
        motivo = OTRO
    detalle = detalle if isinstance(detalle, str) else ""
    detalle = re.sub(r"\s+", " ", detalle).strip()[:MAX_DETALLE].strip()
    return {"motivo": motivo, "detalle": detalle}


def declarado(orden) -> dict | None:
    """El aviso guardado en la orden, con su texto para la oficina, o None."""
    crudo = (orden.datos or {}).get(CLAVE)
    aviso = limpiar(crudo) if crudo else None
    if aviso is None:
        return None
    return {**aviso, "texto": texto_de(aviso)}


def texto_de(aviso: dict) -> str:
    """«no había señal en el sitio» / «otro motivo: la caja estaba sin luz»."""
    base = MOTIVOS.get(aviso.get("motivo"), MOTIVOS[OTRO])
    detalle = (aviso.get("detalle") or "").rstrip(". ")
    if not detalle:
        return base
    return detalle if aviso.get("motivo") == OTRO else f"{base} ({detalle})"


def punto_para_la_oficina(orden) -> str | None:
    """El texto del punto de la ONU cuando NO está activada y el técnico avisó."""
    aviso = declarado(orden)
    if aviso is None:
        return None
    if aviso["motivo"] == YA_ESTABA:
        return ("El técnico avisó que la ONU " + aviso["texto"] + ": revisa en SmartOLT que "
                "sea la de este cliente antes de aprobar.")
    return ("El técnico avisó que no pudo activar la ONU: " + aviso["texto"]
            + ". Actívala en SmartOLT antes de aprobar, o devuélvele el trabajo.")
