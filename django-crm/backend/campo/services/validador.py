# -*- coding: utf-8 -*-
"""Validador determinista de esquemas JSON y datos técnicos de campo."""

from __future__ import annotations

import re
from typing import Any
from django.core.exceptions import ValidationError

from campo.services.coincidencia import (
    MODO_POR_OMISION,
    MODOS_PERMITIDOS,
    REFERENCIAS_DIRECTAS,
    ruta_valida,
    verificar_coincidencias,
)

#: Qué se puede pedir como evidencia de un trabajo.
TIPOS_DE_EVIDENCIA = {"foto", "documento", "firma"}

TIPOS_PERMITIDOS = {
    "texto",
    "entero",
    "decimal",
    "booleano",
    "seleccion",
    "fecha",
    "foto",
    "documento",
}

REGLAS_PERMITIDAS = {
    "required",
    "min",
    "max",
    "regex",
    "options",
    # El dato escrito en campo tiene que ser el mismo con el que se despachó la
    # orden. `coincide_con` nombra contra qué se compara y `comparacion` cómo se
    # normalizan las dos puntas. Ver `services/coincidencia.py`: existen para que
    # la foto de un contrato deje de ser la única prueba de lo que el contrato
    # dice, sin leer la imagen -- que sería un tercero nuevo, cerrado por §5.
    "coincide_con",
    "comparacion",
}


def validar_esquema_plantilla(esquema: dict) -> None:
    """Valida que una plantilla de trabajo respete el vocabulario estricto de schema_version=1."""
    if not isinstance(esquema, dict):
        raise ValidationError("El esquema debe ser un objeto JSON.")

    campos = esquema.get("campos", [])
    if not isinstance(campos, list):
        raise ValidationError("El atributo 'campos' debe ser una lista.")

    evidencias = esquema.get("evidencias", [])
    if not isinstance(evidencias, list):
        raise ValidationError("El atributo 'evidencias' debe ser una lista.")

    ids_vistos = set()
    for campo in campos:
        cid = campo.get("id")
        if not cid or not isinstance(cid, str):
            raise ValidationError("Todo campo debe tener un 'id' de tipo string.")
        if cid in ids_vistos:
            raise ValidationError(f"El campo con id '{cid}' está duplicado.")
        ids_vistos.add(cid)

        tipo = campo.get("tipo")
        if tipo not in TIPOS_PERMITIDOS:
            raise ValidationError(
                f"Campo '{cid}' usa tipo no soportado '{tipo}'. Permitidos: {list(TIPOS_PERMITIDOS)}"
            )

        reglas = campo.get("reglas", {})
        if not isinstance(reglas, dict):
            raise ValidationError(f"Las reglas de '{cid}' deben ser un objeto JSON.")
        for r in reglas:
            if r not in REGLAS_PERMITIDAS:
                raise ValidationError(
                    f"Regla '{r}' en campo '{cid}' no reconocida. Permitidas: {list(REGLAS_PERMITIDAS)}"
                )

        # La referencia y el modo se validan ACÁ y no al comparar, porque una
        # versión publicada es inmutable: publicar es la última oportunidad de
        # rechazarlos. Una ruta inventada que llegara a producción dejaría la
        # orden trabada en 'NO_SE_PUEDE_COMPARAR' para siempre, y nadie podría
        # arreglar la plantilla sin crear una vN+1.
        if "coincide_con" in reglas:
            ruta = reglas["coincide_con"]
            if not ruta_valida(ruta):
                raise ValidationError(
                    f"Campo '{cid}': 'coincide_con' nombra '{ruta}', que no es una "
                    f"referencia resoluble. Válidas: "
                    f"{sorted(REFERENCIAS_DIRECTAS)} o 'contexto.<clave>'."
                )
            modo = reglas.get("comparacion", MODO_POR_OMISION)
            if modo not in MODOS_PERMITIDOS:
                raise ValidationError(
                    f"Campo '{cid}': 'comparacion' pide '{modo}', que no existe. "
                    f"Permitidas: {sorted(MODOS_PERMITIDOS)}."
                )
        elif "comparacion" in reglas:
            # Un modo sin referencia no compara nada. Callarlo dejaría una
            # plantilla que parece verificar y no verifica.
            raise ValidationError(
                f"Campo '{cid}': declara 'comparacion' sin 'coincide_con'. "
                f"Un modo de comparación sin referencia no compara nada."
            )

    # Los pasos del protocolo, para poder atar una evidencia a uno de ellos.
    #
    # POR QUE UNA EVIDENCIA PUEDE DECLARAR SU PASO (05/10/2026)
    # ---------------------------------------------------------
    # El tecnico trabaja siguiendo el protocolo. Hasta hoy el protocolo decia
    # «3. Medicion optica con power meter» y la foto se llamaba «Fotografia de
    # la medicion» -- son lo mismo, y vivian en dos pantallas distintas, sin
    # nada que las relacionara. Habia que acordarse de cual foto correspondia a
    # cual paso.
    #
    # Es OPCIONAL y compatible hacia atras: una plantilla que no lo declare
    # sigue siendo valida y la aplicacion la dibuja como siempre, en una lista
    # plana. Lo decide cada empresa en SU esquema, no el codigo.
    pasos = esquema.get("pasos", [])
    if not isinstance(pasos, list):
        raise ValidationError("El atributo 'pasos' debe ser una lista.")
    ids_de_paso = {
        p.get("id") for p in pasos if isinstance(p, dict) and p.get("id")
    }
    #  Los botones de un paso (26/11/2026): solo los que la app sabe dibujar.
    #
    #  LA LISTA ES `plantillas.BOTONES_DE_PASO`, NO UNA COPIA (02/12/2026).
    #  Aca habia una escrita a mano; al sumar «censo» alla, esta quedo atras
    #  y el editor rechazaba guardar la plantilla con el boton nuevo --en
    #  produccion, con el usuario delante--. Importada perezosa: plantillas
    #  importa este modulo.
    from campo.plantillas import BOTONES_DE_PASO

    for p in pasos:
        botones = p.get("botones") if isinstance(p, dict) else None
        if botones is None:
            continue
        if not isinstance(botones, list) or any(b not in BOTONES_DE_PASO for b in botones):
            raise ValidationError(
                f"El paso '{p.get('id')}' tiene botones que la aplicacion no conoce.")

    #  «MOSTRAR SOLO SI…» (02/12/2026, ver `plantillas._poner_condiciones`).
    #  La segunda puerta dice lo mismo que la primera: un boton marcado en el
    #  paso, un dato de seleccion que existe y una respuesta que ese dato
    #  ofrece. Si no, el boton quedaria escondido para siempre.
    opciones_de = {
        c.get("id"): list((c.get("reglas") or {}).get("options") or [])
        for c in campos
        if isinstance(c, dict) and c.get("tipo") == "seleccion"
    }
    for p in pasos:
        condiciones = p.get("botones_si") if isinstance(p, dict) else None
        if condiciones is None:
            continue
        if not isinstance(condiciones, dict):
            raise ValidationError(f"El paso '{p.get('id')}' tiene condiciones que no se entienden.")
        for boton, cond in condiciones.items():
            if boton not in (p.get("botones") or []):
                raise ValidationError(
                    f"El paso '{p.get('id')}' condiciona '{boton}', que no lleva.")
            if (not isinstance(cond, dict)
                    or not isinstance(cond.get("campo"), str)
                    or cond.get("campo") not in opciones_de
                    or cond.get("valor") not in opciones_de[cond.get("campo")]):
                raise ValidationError(
                    f"El paso '{p.get('id')}' muestra '{boton}' segun un dato o una "
                    f"respuesta que la plantilla no tiene.")

    ids_evidencias = set()
    for ev in evidencias:
        eid = ev.get("id")
        if not eid or not isinstance(eid, str):
            raise ValidationError("Toda evidencia debe tener un 'id' de tipo string.")
        if eid in ids_evidencias:
            raise ValidationError(f"La evidencia con id '{eid}' está duplicada.")
        ids_evidencias.add(eid)

        # `firma` se suma en la fase de cierre de orden: la conformidad del
        # cliente ES una evidencia --se captura, se guarda como imagen, se sube
        # por la misma cola y se protege igual al cerrar sesion-- y declararla
        # aparte habria significado repetir ese camino entero para el documento
        # que prueba que el cliente acepto el trabajo.
        #
        # Una empresa que no pida firma simplemente no la declara: la
        # aplicacion no inventa un requisito que nadie puso.
        tipo = ev.get("tipo", "foto")
        if tipo not in TIPOS_DE_EVIDENCIA:
            raise ValidationError(
                f"Evidencia '{eid}' tiene tipo no permitido '{tipo}'. "
                f"Permitidos: {sorted(TIPOS_DE_EVIDENCIA)}"
            )

        # Un paso que no existe es peor que ninguno: la aplicacion agruparia esa
        # foto bajo un titulo vacio, o la escondería. El tecnico no veria que le
        # falta hasta que el boton de cerrar no lo deje, y no sabria por que.
        paso = ev.get("paso")
        if paso is not None:
            if not isinstance(paso, str) or paso not in ids_de_paso:
                raise ValidationError(
                    f"La evidencia '{eid}' dice pertenecer al paso '{paso}', "
                    f"que no existe en esta plantilla. Pasos declarados: "
                    f"{sorted(ids_de_paso) or 'ninguno'}."
                )


#: La opción que deja escribir lo que la lista no tiene (18/10/2026).
OTRO = "Otro"
#: Sufijo del texto que acompaña a «Otro»: `que_encontro` -> `que_encontro_otro`.
SUFIJO_OTRO = "_otro"
MAX_TEXTO_OTRO = 400


def campos_con_otro(campos: list) -> list[dict]:
    """Los campos de opciones que permiten «Otro» con texto."""
    return [c for c in campos or []
            if isinstance(c, dict) and c.get("permite_otro") and c.get("id")]


def faltan_textos_de_otro(campos: list, valores: dict) -> dict:
    """«Otro» elegido sin decir qué: {id_del_campo: mensaje}.

    Elegir «Otro» y no escribir nada deja a la oficina con una respuesta que
    no dice nada. La misma regla vive en la app (`CampoDelFormulario`): si una
    de las dos la ignorara, la orden quedaría cerrada en el teléfono y trabada
    acá.
    """
    errores = {}
    for c in campos_con_otro(campos):
        if valores.get(c["id"]) != OTRO:
            continue
        texto = valores.get(c["id"] + SUFIJO_OTRO)
        if not isinstance(texto, str) or not texto.strip():
            errores[c["id"]] = (f"Elegiste «{OTRO}» en «{c.get('titulo', c['id'])}»: "
                                "contá qué fue.")
    return errores


def versiones_anteriores(version):
    """Las versiones ANTERIORES publicadas del mismo tipo, de la más nueva a la
    más vieja. Ver `rescatar_de_versiones_anteriores`."""
    from campo.models import WorkTypeVersion

    return (WorkTypeVersion.objects
            .filter(work_type_id=version.work_type_id, version__lt=version.version)
            .order_by("-version"))


def rescatar_de_versiones_anteriores(version, valores: dict) -> dict:
    """De `valores` (los que la versión de la orden rechazó), los que eran
    válidos en una versión ANTERIOR del mismo tipo, ya limpios. Lo que no se
    rescata conserva el error con que lo rechazó la versión de la orden.

    POR QUÉ (04/12/2026, revisión independiente). Desde que una orden abierta
    pasa sola a la versión nueva al publicar (PRD §8.65), el teléfono puede
    tener sin subir una respuesta del formulario viejo: un «No aplica» que ya
    no está, un dato que se quitó. Rechazarla rechazaba el LOTE entero, el
    teléfono lo reintentaba para siempre y la orden no se podía completar. Lo
    que no fue válido en NINGUNA versión se sigue rechazando.
    """
    pendientes = dict(valores)
    aceptados: dict = {}
    for anterior in versiones_anteriores(version):
        if not pendientes:
            break
        limpios, errores = validar_campos_tecnicos(anterior.esquema or {}, pendientes)
        aceptados.update(limpios)
        pendientes = {k: pendientes[k] for k in errores}
    return aceptados


def validar_campos_tecnicos(esquema: dict, nuevos_valores: dict) -> tuple[dict, dict]:
    """
    Valida un conjunto de valores parciales o totales contra los campos del esquema.
    Retorna (valores_validados, errores_por_campo).

    El texto de «Otro» (`<id>_otro`) se acepta solo para los campos que lo
    permiten, como texto corto. Que no falte cuando se eligió «Otro» NO se
    exige acá: la app guarda cada campo apenas se toca, y exigirlo en el mismo
    envío rechazaría el «Otro» en el instante de elegirlo. Se exige al cerrar
    y al mandar un reporte (`faltan_textos_de_otro`).
    """
    campos_map = {c["id"]: c for c in esquema.get("campos", [])}
    for c in campos_con_otro(esquema.get("campos", [])):
        campos_map.setdefault(c["id"] + SUFIJO_OTRO, {
            "id": c["id"] + SUFIJO_OTRO, "tipo": "texto",
            "reglas": {"max": MAX_TEXTO_OTRO},
        })
    valores_limpios = {}
    errores = {}

    for clave, valor in nuevos_valores.items():
        if clave not in campos_map:
            errores[clave] = f"El campo '{clave}' no existe en la plantilla de este trabajo."
            continue

        definicion = campos_map[clave]
        tipo = definicion.get("tipo")
        reglas = definicion.get("reglas", {})

        # Validación de tipo
        try:
            val_limpio = _castear_tipo(valor, tipo)
        except (ValueError, TypeError) as e:
            errores[clave] = f"Valor no corresponde al tipo {tipo}: {e}"
            continue

        # Validación de reglas
        error_regla = _validar_reglas(val_limpio, tipo, reglas)
        if error_regla:
            errores[clave] = error_regla
            continue

        valores_limpios[clave] = val_limpio

    return valores_limpios, errores


def verificar_checklist_de_la_orden(orden) -> list[dict]:
    """El checklist contra la versión de la orden, o contra una versión por la
    que la orden PASÓ (04/12/2026).

    TERMINADA SIN SEÑAL CON EL FORMULARIO VIEJO. Al publicar, una orden abierta
    pasa a la versión nueva (PRD §8.65); el servidor no sabe que el técnico ya
    la había terminado sin señal. Si la nueva agrega un dato obligatorio, el
    «completar» que llega después se rechazaba con el técnico ya fuera de la
    casa (revisión independiente; el usuario: «arreglalo»).

    La app no deja finalizar si falta algo DEL FORMULARIO QUE TIENE. Entonces,
    si lo guardado cumple una versión por la que la orden pasó (la bitácora
    guarda cada `plantilla_actualizada` con su `de`), se terminó con esa: se
    acepta. Si no cumple ninguna, se devuelve lo que falta en la vigente.
    """
    errores = verificar_checklist_completo(orden)
    if not errores:
        return []
    from campo.models import EventoTrabajo, WorkTypeVersion

    recorridas = {(e.datos or {}).get("de") for e in
                  EventoTrabajo.objects.filter(orden=orden, tipo="plantilla_actualizada")}
    recorridas.discard(None)
    if not recorridas:
        return errores
    for v in (WorkTypeVersion.objects
              .filter(work_type_id=orden.tipo_trabajo_version.work_type_id, version__in=recorridas)
              .order_by("-version")):
        if not verificar_checklist_completo(orden, esquema=v.esquema or {}):
            return []
    return errores


def verificar_checklist_completo(orden, esquema: dict | None = None) -> list[dict]:
    """
    Comprueba que todos los campos requeridos y todas las evidencias obligatorias
    estén presentes y válidas antes de permitir completar_campo.

    `esquema` (04/12/2026): para mirar contra otra versión que la de la orden.
    Ver `verificar_checklist_de_la_orden`.
    """
    if esquema is None:
        esquema = orden.tipo_trabajo_version.esquema
    errores = []

    # 1. Verificar campos requeridos
    datos_actuales = orden.datos or {}
    for campo in esquema.get("campos", []):
        cid = campo["id"]
        es_obligatorio = campo.get("obligatorio", False) or campo.get("reglas", {}).get("required", False)
        if es_obligatorio:
            val = datos_actuales.get(cid)
            if val is None or (isinstance(val, str) and not val.strip()):
                errores.append({
                    "codigo": "CAMPO_FALTANTE",
                    "campo_id": cid,
                    "mensaje": f"El campo técnico '{campo.get('titulo', cid)}' es obligatorio.",
                })

    # 1b. «Otro» sin decir qué (18/10/2026).
    for cid, mensaje in faltan_textos_de_otro(esquema.get("campos", []),
                                              datos_actuales).items():
        errores.append({"codigo": "CAMPO_FALTANTE", "campo_id": cid,
                        "mensaje": mensaje})

    # 1c. Lo escrito tiene que ser el dato con el que se despachó.
    #
    # Va en el checklist --y no solo en la escritura de cada campo-- porque la
    # app guarda campo por campo y la orden puede completarse por otro camino:
    # una regla que solo corriera al escribir se saltearía con un PATCH que
    # nunca toque ese campo. Acá es donde '/completar/' pasa o no pasa.
    errores.extend(verificar_coincidencias(esquema, datos_actuales, orden))

    # 2. Verificar evidencias requeridas
    #
    # Dos listas, no una, y esa es toda la diferencia entre una devolucion con
    # dientes y una decorativa.
    #
    # Antes esto miraba si EXISTIA evidencia recibida del requisito, sobre toda
    # la orden. En una segunda vuelta la evidencia de la primera sigue ahi y
    # sigue en 'recibido', asi que '/completar/' habria pasado de inmediato sin
    # que el tecnico subiera nada: el supervisor devolvia el trabajo y el
    # sistema lo daba por corregido solo.
    #
    # Ahora los requisitos que el supervisor devolvio exigen evidencia DE LA
    # VUELTA ACTUAL. Los que no devolvio conservan como valida la que ya tenian
    # -- que es la razon de haber elegido vuelta dirigida y no vuelta completa:
    # nadie repite ocho fotos porque una estaba mal.
    recibidas = orden.evidencias.filter(
        estado_archivo__in=["recibido", "verificado"])
    de_cualquier_vuelta = set(recibidas.values_list("requisito_id", flat=True))
    de_esta_vuelta = set(
        recibidas.filter(vuelta__gte=orden.vuelta).values_list("requisito_id", flat=True))

    a_corregir = requisitos_a_corregir(orden)

    for ev in esquema.get("evidencias", []):
        eid = ev["id"]
        if not ev.get("obligatorio", False) and eid not in a_corregir:
            continue

        if eid in a_corregir:
            if eid not in de_esta_vuelta:
                errores.append({
                    "codigo": "CORRECCION_PENDIENTE",
                    "requisito_id": eid,
                    "mensaje": (
                        f"'{ev.get('titulo', eid)}' fue devuelto para corregir: "
                        f"hace falta evidencia nueva, de esta vuelta. La "
                        f"anterior queda en el historial pero no alcanza."),
                })
            continue

        if eid not in de_cualquier_vuelta:
            errores.append({
                "codigo": "EVIDENCIA_FALTANTE",
                "requisito_id": eid,
                "mensaje": f"Falta la evidencia requerida: '{ev.get('titulo', eid)}'.",
            })

    return errores


def devolucion_vigente(orden) -> dict | None:
    """
    Que devolvio el supervisor en la vuelta que corre, entero.

    Sale de la bitacora, no de una columna. 'EventoTrabajo' es append-only y
    esta ordenado por fecha, asi que el ultimo evento de devolucion es una
    fuente determinista -- y ademas conserva lo que se pidio en CADA vuelta,
    que una columna habria ido sobrescribiendo. Con el historial completo se
    puede responder despues cual requisito se devuelve mas seguido.

    Devuelve None en la vuelta 1: todavia no hubo devolucion.

    Esto es lo que el tecnico necesita ver en el telefono. Hasta el 22/09/2026
    la lista vivia solo aca dentro y la aplicacion no la recibia: una orden
    devuelta llegaba sin decir que habia que rehacer, y se averiguaba por
    telefono.
    """
    if orden.vuelta <= 1:
        return None
    evento = (
        orden.eventos.filter(tipo="correccion_requerida",
                             datos__vuelta_nueva=orden.vuelta)
        .order_by("-created_at")
        .first()
    )
    if evento is None:
        return None
    datos = evento.datos or {}
    return {
        "vuelta": orden.vuelta,
        "requisitos": [str(r) for r in datos.get("requisitos_a_corregir", [])],
        "observacion": datos.get("observacion", ""),
        "devuelta_en": evento.created_at,
    }


def requisitos_a_corregir(orden) -> set[str]:
    """
    Que requisitos pidio rehacer el supervisor para la vuelta que corre.

    En la vuelta 1 no hay devolucion todavia: devuelve vacio y el checklist se
    comporta como siempre.
    """
    devolucion = devolucion_vigente(orden)
    if devolucion is None:
        return set()
    return set(devolucion["requisitos"])


def _castear_tipo(valor: Any, tipo: str) -> Any:
    if valor is None:
        return None
    if tipo == "texto":
        return str(valor).strip()
    if tipo == "entero":
        return int(valor)
    if tipo == "decimal":
        return float(valor)
    if tipo == "booleano":
        if isinstance(valor, bool):
            return valor
        if str(valor).lower() in ("true", "1", "si", "yes"):
            return True
        if str(valor).lower() in ("false", "0", "no"):
            return False
        raise ValueError("No es un valor booleano válido.")
    return valor


def _validar_reglas(valor: Any, tipo: str, reglas: dict) -> str | None:
    if valor is None:
        if reglas.get("required"):
            return "Este campo es requerido."
        return None

    if "min" in reglas:
        limite_min = reglas["min"]
        if tipo in ("entero", "decimal") and valor < limite_min:
            return f"El valor no puede ser menor a {limite_min}."
        if tipo == "texto" and len(str(valor)) < limite_min:
            return f"Debe tener al menos {limite_min} caracteres."

    if "max" in reglas:
        limite_max = reglas["max"]
        if tipo in ("entero", "decimal") and valor > limite_max:
            return f"El valor no puede ser mayor a {limite_max}."
        if tipo == "texto" and len(str(valor)) > limite_max:
            return f"No puede superar {limite_max} caracteres."

    if "regex" in reglas and tipo == "texto":
        patron = reglas["regex"]
        if not re.search(patron, str(valor)):
            return f"El valor no cumple el patrón requerido ({patron})."

    if "options" in reglas:
        opciones = reglas["options"]
        if valor not in opciones:
            return f"Opción inválida. Opciones permitidas: {opciones}."

    return None
