# -*- coding: utf-8 -*-
"""
================================================================================
 EL PAQUETE DE LECCIONES: LO APRENDIDO VIAJA DE UN DEXTER A OTRO  --  06/12/2026
================================================================================

El usuario, despues de entrenar al evaluador en su Dexter local: «como podemos
hacer para que el entrenamiento que se esta haciendo en local suba a produccion
sin tener que repetir el proceso».

LO QUE PASABA
-------------
Las lecciones (`campo/leccion_de_foto.py`) son DATOS: viven en la base donde se
ensenaron. Un despliegue lleva el codigo y la tabla llega vacia. Medido el
06/12/2026: cuatro lecciones vigentes en la base local, cero en produccion
despues de desplegar.

QUE VIAJA, Y QUE NO
-------------------
Viaja la REGLA: de que foto de la plantilla es (codigo del tipo de trabajo +
`requisito_id`), hacia donde empuja (`bien` / `mal`) y la frase. Nada mas.

No viaja la foto con la que se enseno, ni la orden, ni quien la enseno, ni la
empresa: el paquete no lleva ningun identificador. La empresa de destino la
elige quien importa, y la foto de la plantilla se busca alla POR SU NOMBRE.

LAS PUERTAS SON LAS DE SIEMPRE, MENOS LAS QUE PIDEN UNA FOTO
-------------------------------------------------------------
Al importar, cada leccion pasa por lo mismo que `leccion_de_foto.puede_ensenarse`
le pide a una leccion nueva y que se puede preguntar sin tener la foto:

    el veredicto · la frase (limpia y no corta) · que no traiga un dato con
    forma de dato de un cliente · que la plantilla VIGENTE de esa empresa pida
    esa foto · que la foto no sea un documento privado · que no este ya ·
    que nadie la haya QUITADO alla · el tope por foto

LA QUE SE QUITO EN EL DESTINO NO VUELVE POR UN PAQUETE. Quitar una leccion es
decir «esta dejaba pasar lo que no debia»; el paquete siguiente, hecho en una
base donde sigue vigente, la reviviria sin que nadie lo decida. Si de verdad
se la quiere otra vez, se ensena desde la pantalla, con su examen.

Lo que NO se puede pedir aca, y se sabe: **no hay examen en el destino**. El
examen vuelve a mirar las fotos corregidas de ESA base, y una base que recien
recibe la funcion no tiene ninguna; ademas la foto con la que se enseno no
viajo. La leccion llega marcada como importada (`examen["importada"]`, con el
resultado del examen de origen aparte) y la pantalla lo dice. Se quita como
cualquier otra.

IMPORTAR DOS VECES NO DUPLICA: la que ya esta (la misma frase, vigente, para
esa foto) se saltea. Sin `aplicar` no escribe nada.

POR EMPRESA EN EL CODIGO: como todo `campo`. Exporta las de UNA empresa e
importa en UNA; el paquete no puede elegir a cual.
================================================================================
"""
from __future__ import annotations

import json
import re

FORMATO = "lecciones_de_foto/1"

GUARDADA = "guardada"
SE_GUARDARIA = "se_guardaria"
YA_ESTABA = "ya_estaba"
RECHAZADA = "rechazada"

_FECHA = re.compile(r"^\d{4}-\d{2}-\d{2}$")
#: Lo que una leccion del paquete tiene que traer, y como texto.
_OBLIGATORIOS = ("tipo", "requisito_id", "veredicto", "texto")


class PaqueteInvalido(Exception):
    """El paquete no se pudo leer: no es JSON, no es de este formato, o una
    leccion no trae lo que tiene que traer."""


# =============================================================================
#  EXPORTAR
# =============================================================================
def exportar(org, tipo: str = "") -> dict:
    """Las lecciones VIGENTES de `org`, sin un solo identificador.

    Solo las vigentes: una quitada es una leccion que alguien decidio que no
    servia, y llevarla seria revivirla en otro lado.
    """
    from campo.leccion_de_foto import LeccionDeFoto
    from django.utils import timezone

    filas = (LeccionDeFoto.objects.filter(org=org, activa=True)
             .select_related("work_type")
             .order_by("work_type__codigo", "requisito_id", "created_at"))
    if tipo:
        filas = filas.filter(work_type__codigo=tipo)
    lecciones = []
    for fila in filas:
        examen = fila.examen if isinstance(fila.examen, dict) else {}
        lecciones.append({
            "tipo": fila.work_type.codigo,
            "requisito_id": fila.requisito_id,
            "veredicto": fila.veredicto,
            "texto": fila.texto,
            "ensenada": fila.created_at.date().isoformat() if fila.created_at else None,
            "examen": _examen_de_origen(examen),
        })
    return {"formato": FORMATO, "exportado": timezone.now().date().isoformat(),
            "lecciones": lecciones}


def _examen_de_origen(examen) -> dict:
    """Solo las dos cuentas, como enteros. El examen de una leccion ya
    importada es el de SU origen: no se pierde al pasar por un tercero."""
    if not isinstance(examen, dict):
        return {"total": 0, "aciertos": 0}
    de_antes = (examen.get("importada") or {}).get("examen_de_origen")
    if isinstance(de_antes, dict) and not examen.get("total"):
        examen = de_antes
    return {"total": _entero(examen.get("total")), "aciertos": _entero(examen.get("aciertos"))}


def _entero(valor) -> int:
    try:
        return max(0, int(valor or 0))
    except (TypeError, ValueError):
        return 0


# =============================================================================
#  LEER EL PAQUETE
# =============================================================================
def leer(crudo) -> list[dict]:
    """Las lecciones de un paquete, ya revisada su forma. `PaqueteInvalido` si
    no se puede.

    ACEPTA BYTES O TEXTO, CON O SIN MARCA DE ORDEN: el archivo lo escribe una
    consola, y la de Windows le pone la marca al principio.
    """
    if isinstance(crudo, (bytes, bytearray)):
        try:
            crudo = bytes(crudo).decode("utf-8-sig")
        except UnicodeDecodeError as e:
            raise PaqueteInvalido("El paquete no está en UTF-8.") from e
    try:
        paquete = json.loads(str(crudo or "").lstrip("﻿"))
    except ValueError as e:
        raise PaqueteInvalido("El paquete no es un JSON válido.") from e
    if not isinstance(paquete, dict) or paquete.get("formato") != FORMATO:
        raise PaqueteInvalido(f"No es un paquete de lecciones (se esperaba «{FORMATO}»).")
    lecciones = paquete.get("lecciones")
    if not isinstance(lecciones, list):
        raise PaqueteInvalido("El paquete no trae la lista de lecciones.")
    for n, leccion in enumerate(lecciones, 1):
        if not isinstance(leccion, dict):
            raise PaqueteInvalido(f"La lección {n} no tiene la forma esperada.")
        for clave in _OBLIGATORIOS:
            if not isinstance(leccion.get(clave), str) or not leccion[clave].strip():
                raise PaqueteInvalido(f"A la lección {n} le falta «{clave}».")
    return lecciones


# =============================================================================
#  IMPORTAR
# =============================================================================
def _fotos_de(esquema) -> dict:
    """`{id: definicion}` de TODAS las fotos que pide una plantilla: las del
    cierre y las de los reportes (las mismas listas que recorre
    `fotos_al_ticket.requisitos_que_no_salen`)."""
    if not isinstance(esquema, dict):
        return {}
    listas = [esquema.get("evidencias") or []]
    seguimiento = esquema.get("seguimiento") or {}
    if isinstance(seguimiento, dict):
        for momento in seguimiento.values():
            if isinstance(momento, dict):
                listas.append(momento.get("evidencias") or [])
    fotos = {}
    for lista in listas:
        for foto in lista if isinstance(lista, list) else []:
            if isinstance(foto, dict) and foto.get("id"):
                fotos.setdefault(foto["id"], foto)
    return fotos


def _no(leccion, motivo: str, detalle: str) -> dict:
    return {**_de(leccion), "resultado": RECHAZADA, "motivo": motivo, "detalle": detalle}


def _de(leccion) -> dict:
    return {"tipo": str(leccion.get("tipo") or "").strip(),
            "requisito_id": str(leccion.get("requisito_id") or "").strip(),
            "veredicto": str(leccion.get("veredicto") or "").strip().lower()}


def importar(org, lecciones: list[dict], aplicar: bool = False) -> list[dict]:
    """Carga en `org` las lecciones de un paquete ya leido (`leer`). Devuelve
    que paso con cada una, en el orden en que venian:

        guardada · se_guardaria (sin `aplicar`) · ya_estaba · rechazada

    UNA RECHAZADA NO FRENA A LAS DEMAS: cada leccion es de una foto distinta
    de la plantilla y vale por si sola.

    TODO O NADA EN LA BASE: las que se guardan van en una sola transaccion,
    con la fila de cada tipo de trabajo tomada, igual que al guardar desde la
    pantalla (`GuardarLeccionView`): dos personas a la vez no pueden pasarse
    del tope.
    """
    from django.db import transaction
    from django.utils import timezone

    from campo import correccion_de_foto as CF
    from campo import leccion_de_foto as LF
    from campo import plantillas as P
    from campo.models import WorkType

    informe = []
    #  Por tipo: `(tipo, fotos de la plantilla vigente)` o el motivo del no.
    tipos: dict = {}
    #  Las frases que ya estan y las que esta misma corrida va sumando.
    frases: dict = {}
    #  Las que alguien quito en esta empresa: no vuelven por un paquete.
    quitadas: dict = {}

    with transaction.atomic():
        for leccion in lecciones:
            esta = _de(leccion)
            codigo, requisito, veredicto = esta["tipo"], esta["requisito_id"], esta["veredicto"]

            if veredicto not in (LF.BIEN, LF.MAL):
                informe.append(_no(leccion, "VEREDICTO", "El veredicto es «bien» o «mal»."))
                continue
            texto = CF.razon_limpia(leccion.get("texto"))
            if len(LF.cuerpo(veredicto, texto)) < LF.MIN_LECCION:
                informe.append(_no(leccion, "LECCION_CORTA", "La razón no llega a una frase."))
                continue
            if LF.trae_un_dato_personal(texto):
                informe.append(_no(
                    leccion, "DATO_PERSONAL",
                    "Trae algo con forma de teléfono, cédula, correo, enlace o dirección."))
                continue

            if codigo not in tipos:
                consulta = WorkType.objects.filter(org=org, codigo=codigo, activo=True)
                if aplicar:
                    consulta = consulta.select_for_update()
                tipo = consulta.first()
                vigente = P.ultima_publicada(tipo) if tipo else None
                tipos[codigo] = (tipo, _fotos_de(vigente.esquema) if vigente else None)
            tipo, fotos = tipos[codigo]
            if tipo is None:
                informe.append(_no(leccion, "SIN_TIPO",
                                   f"Esta empresa no tiene el tipo de trabajo «{codigo}»."))
                continue
            if fotos is None:
                informe.append(_no(leccion, "SIN_PLANTILLA",
                                   f"«{codigo}» no tiene una plantilla publicada."))
                continue
            foto = fotos.get(requisito)
            if foto is None:
                informe.append(_no(leccion, "SIN_FOTO",
                                   f"La plantilla vigente de «{codigo}» no pide «{requisito}»."))
                continue
            if foto.get("solo_en_la_plataforma"):
                informe.append(_no(leccion, "PRIVADA",
                                   "Esa foto es un documento privado: Dexter no la mira."))
                continue

            clave = (tipo.id, requisito)
            if clave not in frases:
                frases[clave] = [LF.frase(l.veredicto, l.texto)
                                 for l in LF.vigentes(org.id, tipo.id, requisito)]
                quitadas[clave] = {
                    LF.frase(l.veredicto, l.texto)
                    for l in LF.LeccionDeFoto.objects.filter(
                        org=org, work_type=tipo, requisito_id=requisito, activa=False)}
            dicha = LF.frase(veredicto, texto)
            if dicha in frases[clave]:
                informe.append({**esta, "resultado": YA_ESTABA, "motivo": "", "detalle": ""})
                continue
            if dicha in quitadas[clave]:
                informe.append(_no(
                    leccion, "QUITADA",
                    "Esa lección se quitó en esta empresa. Si se quiere otra vez, se enseña "
                    "desde la pantalla, con su examen."))
                continue
            if len(frases[clave]) >= LF.MAX_VIGENTES:
                informe.append(_no(
                    leccion, "TOPE",
                    f"Esa foto ya tiene {LF.MAX_VIGENTES} lecciones: hay que quitar una antes."))
                continue

            frases[clave].append(dicha)
            if aplicar:
                ensenada = leccion.get("ensenada")
                LF.LeccionDeFoto.objects.create(
                    org=org, work_type=tipo, requisito_id=requisito, veredicto=veredicto,
                    texto=texto, evidencia=None, profile=None,
                    #  SIN `total` NI `aciertos` ARRIBA: en ESTA base no hubo
                    #  examen. Lo que paso en el origen va aparte, con su nombre.
                    examen={"importada": {
                        "cuando": timezone.now().isoformat(),
                        "ensenada": ensenada if isinstance(ensenada, str)
                        and _FECHA.match(ensenada) else None,
                        "examen_de_origen": _examen_de_origen(leccion.get("examen")),
                    }})
            informe.append({**esta, "resultado": GUARDADA if aplicar else SE_GUARDARIA,
                            "motivo": "", "detalle": ""})
    return informe
