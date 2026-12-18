# -*- coding: utf-8 -*-
"""
Un dato escrito en campo tiene que coincidir con el dato con el que se despachó.

PARA QUÉ EXISTE
---------------
La foto del contrato prueba que el contrato existe. No prueba que diga lo que
tiene que decir. Hasta acá el checklist comprobaba que la evidencia ESTUVIERA
--`verificar_checklist_completo` cuenta evidencias-- y nada comparaba su
contenido contra el cliente al que se despachó la orden.

Leer la foto y entenderla es OCR, o sea un tercero nuevo, y eso está cerrado
por CLAUDE.md §5 hasta que se resuelva la autorización de tratamiento. Así que
el dato NO se lee de la imagen: se captura como dato. El técnico escribe la
cédula y el nombre del firmante, el código los compara contra lo que la orden
ya traía, y la foto queda como respaldo de lo que él escribió.

Es «el modelo compone, el código calcula» (§4) aplicado acá: nadie interpreta
nada, se comparan dos cadenas con una normalización declarada.

CONTRA QUÉ SE COMPARA, Y POR QUÉ NO CONTRA EL DATO VIVO
-------------------------------------------------------
Contra los campos de la propia orden (`cliente_nombre`, `cliente_direccion`,
`cliente_telefono`) y contra su `contexto`, que es la fotografía congelada al
despachar. Nunca contra el sistema del ISP en vivo, por dos razones:

  - El técnico trabaja sin red. La app tiene que poder decirle que algo no
    coincide EN LA CASA, que es el único momento en que puede corregirlo.
  - El contrato se firmó contra lo que se despachó. Si el dato del ISP cambió
    entre el despacho y la firma, comparar contra el valor nuevo rechazaría un
    contrato correcto.

FALLA CERRADA, EN LOS TRES PUNTOS
---------------------------------
  - Una ruta de referencia desconocida se rechaza AL PUBLICAR la plantilla.
    Es la única oportunidad: una versión publicada es inmutable.
  - Un modo de comparación desconocido, igual.
  - Si al comparar la referencia está vacía o no existe, NO pasa: devuelve
    `NO_SE_PUEDE_COMPARAR` y la orden queda trabada para que la mire una
    persona. Una referencia ausente que aprobara sola sería exactamente el
    agujero que esto viene a tapar.

LAS RUTAS SON UNA LISTA BLANCA, NO UNA TRAVESÍA DE ATRIBUTOS
------------------------------------------------------------
`REFERENCIAS_DIRECTAS` mapea rutas a campos concretos. No se resuelve
`getattr` sobre una ruta arbitraria: `coincide_con: "org.api_key"` en una
plantilla leería un secreto. `contexto.<clave>` se resuelve solo dentro del
JSON de `contexto`, que el motor ya filtró con sus listas blancas.

LO QUE NO HACE
--------------
No compara direcciones. «Cra 7 # 12-34» y «Carrera 7 No 12 - 34» son la misma
casa y ninguna normalización determinista las iguala sin reglas por país; una
comparación exacta rechazaría contratos correctos todo el día. `cliente.direccion`
se puede referenciar con modo `exacta` si alguien lo quiere, pero no hay un modo
`direccion` y es a propósito.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

# Modos de comparación. Cada uno declara CÓMO se normalizan las dos puntas
# antes de compararlas; sin modo declarado se usa 'exacta'.
MODOS_PERMITIDOS = {"exacta", "documento", "nombre", "telefono"}

MODO_POR_OMISION = "exacta"

# Rutas que una plantilla puede nombrar en `coincide_con`, y el campo de la
# orden que cada una lee. Lista blanca cerrada: lo que no está acá se rechaza
# al publicar.
REFERENCIAS_DIRECTAS = {
    "cliente.nombre": "cliente_nombre",
    "cliente.telefono": "cliente_telefono",
    "cliente.direccion": "cliente_direccion",
}

# Prefijo de las rutas que se resuelven dentro del JSON `contexto` de la orden.
# Se permite cualquier clave porque `contexto` ya viene filtrado por las listas
# blancas del motor (ver el comentario del campo en `models.py`): nunca trae la
# respuesta cruda del proveedor.
PREFIJO_CONTEXTO = "contexto."


def ruta_valida(ruta: Any) -> bool:
    """Si una plantilla puede nombrar esta ruta en `coincide_con`."""
    if not isinstance(ruta, str) or not ruta.strip():
        return False
    if ruta in REFERENCIAS_DIRECTAS:
        return True
    if ruta.startswith(PREFIJO_CONTEXTO):
        # `contexto.` solo no nombra nada.
        return len(ruta) > len(PREFIJO_CONTEXTO)
    return False


def normalizar(valor: Any, modo: str = MODO_POR_OMISION) -> str:
    """
    Lleva un valor a la forma en que se compara, según el modo.

    Devuelve cadena vacía para lo que no tiene contenido comparable. Quien
    llama decide qué hacer con eso -- acá una cadena vacía NO es un match.
    """
    if valor is None:
        return ""
    texto = str(valor)

    if modo == "documento":
        # «1.098.765-432» y «1098765432» son la misma cédula.
        return re.sub(r"[^0-9a-zA-Z]", "", texto).casefold()

    if modo == "telefono":
        return _normalizar_telefono(texto)

    if modo == "nombre":
        # Tildes, mayúsculas y puntuación no distinguen a una persona de sí
        # misma. El orden de las palabras SÍ: «Pérez José» no se iguala a
        # «José Pérez», y está bien que no, porque un nombre invertido en un
        # contrato es algo que una persona tiene que mirar.
        sin_tildes = _plegar_tildes(texto)
        solo_palabras = re.sub(r"[^0-9a-zA-Z]+", " ", sin_tildes)
        return " ".join(solo_palabras.split()).casefold()

    # 'exacta': se perdona el espaciado y la caja, nada más.
    return " ".join(texto.split()).casefold()


def _plegar_tildes(texto: str) -> str:
    descompuesto = unicodedata.normalize("NFD", texto)
    return "".join(c for c in descompuesto if not unicodedata.combining(c))


def _normalizar_telefono(texto: str) -> str:
    """
    Solo dígitos, y se comparan los últimos diez.

    «+57 310 555 1234», «57 3105551234» y «3105551234» son el mismo teléfono.
    Diez es el largo de un móvil colombiano; recortar a los últimos diez
    absorbe el indicativo de país venga o no venga. Por debajo de diez dígitos
    se compara lo que haya: recortar un fijo de siete lo volvería irreconocible.
    """
    digitos = re.sub(r"[^0-9]", "", texto)
    if len(digitos) > 10:
        return digitos[-10:]
    return digitos


def coinciden(escrito: Any, referencia: Any, modo: str = MODO_POR_OMISION) -> bool:
    """
    Si lo que se escribió en campo es el mismo dato que trae la orden.

    Dos vacíos NO coinciden. Si coincidieran, un campo sin llenar contra una
    referencia ausente daría «cumple», que es la afirmación más fuerte salida
    de la menor información. Quien llama distingue el caso y lo manda a una
    persona.
    """
    a = normalizar(escrito, modo)
    b = normalizar(referencia, modo)
    if not a or not b:
        return False
    return a == b


def resolver_referencia(orden, ruta: str) -> tuple[Any, bool]:
    """
    El valor con el que hay que comparar. Devuelve (valor, se_pudo_resolver).

    `se_pudo_resolver` es False cuando la ruta no existe o está vacía, y eso
    NO es un pase: el llamador tiene que trabar.
    """
    if ruta in REFERENCIAS_DIRECTAS:
        valor = getattr(orden, REFERENCIAS_DIRECTAS[ruta], None)
    elif ruta.startswith(PREFIJO_CONTEXTO):
        clave = ruta[len(PREFIJO_CONTEXTO):]
        contexto = getattr(orden, "contexto", None) or {}
        valor = contexto.get(clave) if isinstance(contexto, dict) else None
    else:
        # No debería llegar acá: `validar_esquema_plantilla` rechaza la ruta al
        # publicar. Si llega, trabamos igual en vez de confiar en la otra capa.
        return None, False

    if valor is None:
        return None, False
    if isinstance(valor, str) and not valor.strip():
        return None, False
    return valor, True


def verificar_coincidencias(esquema: dict, datos: dict, orden) -> list[dict]:
    """
    Los campos con `coincide_con` que no cuadran con el dato de la orden.

    Devuelve una lista de errores con la misma forma que usa
    `verificar_checklist_completo`, para que el checklist los sume sin
    traducir nada.

    EL MENSAJE NO LLEVA EL DATO DEL CLIENTE, Y ES A PROPÓSITO
    ---------------------------------------------------------
    `mensaje` dice qué campo falló y nada más, porque un mensaje termina en
    logs y en trazas. El valor esperado viaja aparte, en `valor_esperado`,
    para que la app se lo muestre al técnico asignado --que necesita verlo
    para corregir, y que ya fue despachado con ese dato-- sin que el texto
    que se registra lo arrastre.
    """
    errores = []
    datos = datos or {}

    for campo in esquema.get("campos", []):
        if not isinstance(campo, dict):
            continue
        reglas = campo.get("reglas") or {}
        ruta = reglas.get("coincide_con")
        if not ruta:
            continue

        cid = campo.get("id")
        titulo = campo.get("titulo", cid)
        modo = reglas.get("comparacion", MODO_POR_OMISION)

        referencia, se_pudo = resolver_referencia(orden, ruta)
        if not se_pudo:
            errores.append({
                "codigo": "NO_SE_PUEDE_COMPARAR",
                "campo_id": cid,
                "ruta": ruta,
                "mensaje": (
                    f"'{titulo}' tiene que coincidir con un dato que esta orden "
                    f"no trae ({ruta}). No se puede verificar solo: lo revisa "
                    f"una persona."),
            })
            continue

        escrito = datos.get(cid)
        if escrito is None or (isinstance(escrito, str) and not escrito.strip()):
            # Un campo vacío ya lo reporta el checklist si es obligatorio. Acá
            # no se repite el error, pero tampoco se declara que coincide.
            continue

        if not coinciden(escrito, referencia, modo):
            errores.append({
                "codigo": "NO_COINCIDE",
                "campo_id": cid,
                "ruta": ruta,
                "comparacion": modo,
                "valor_escrito": escrito,
                "valor_esperado": referencia,
                "mensaje": (
                    f"'{titulo}' no coincide con el dato con el que se despachó "
                    f"esta orden. Revisá el documento del cliente."),
            })

    return errores
