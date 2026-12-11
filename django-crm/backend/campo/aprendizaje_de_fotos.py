"""LO QUE APRENDIO DEXTER DE LAS FOTOS  --  11/12/2026

El usuario: «cuando uno lo corrige, ¿a donde va esa correccion y como puedo
verla?», y «haz la pantalla de lo que aprendio Dexter».

Hasta hoy las correcciones y las lecciones solo se veian orden por orden, en
la tarjeta de cada instalacion. Esto las junta, por foto de la plantilla
(empresa + tipo de trabajo + requisito), y SOLO LEE: no corrige, no ensena,
no escribe (quitar una leccion va por la ruta que ya existe).

  * CUANTO ACIERTA: `correccion_de_foto.como_va`, la misma cuenta que ve el
    entrenamiento (la ultima correccion de cada foto contra lo que dijo el
    evaluador, de las mas recientes).
  * LAS LECCIONES vigentes, como las ve el entrenamiento, y cuantas se quitaron.
  * LAS CORRECCIONES RECIENTES: que dijo Dexter, que dijo la persona, la razon,
    quien y cuando. Sin datos del cliente: la orden por su numero.
"""
from __future__ import annotations

#: Cuantas correcciones recientes se listan, y de cuantas se sacan las fotos
#: que tienen historia: el historial crece sin parar (CLAUDE.md §3.4).
CORRECCIONES_RECIENTES = 30
HISTORIA = 500


def _titulos(work_type_ids) -> dict:
    """{(tipo, requisito): titulo}, de la ultima version publicada de cada tipo."""
    from campo.models import WorkTypeVersion

    salida = {}
    vistos = set()
    for v in (WorkTypeVersion.objects.filter(work_type_id__in=list(work_type_ids),
                                             estado=WorkTypeVersion.PUBLICADA)
              .order_by("work_type_id", "-version")):
        if v.work_type_id in vistos:
            continue
        vistos.add(v.work_type_id)
        for e in (v.esquema or {}).get("evidencias", []) or []:
            if isinstance(e, dict) and e.get("id"):
                salida[(v.work_type_id, e["id"])] = e.get("titulo") or e["id"]
    return salida


def _dijo_dexter(filas) -> str | None:
    from campo.analisis_de_evidencia import la_que_vale
    from campo.correccion_de_foto import la_marco

    marco = la_marco(la_que_vale(filas))
    if marco is None:
        return None
    return "pidio_mirada" if marco else "bien"


def aprendizaje(org) -> dict:
    """Las fotos con historia y las correcciones recientes. Ver el encabezado."""
    from campo import correccion_de_foto as CF
    from campo import leccion_de_foto as LF
    from campo.analisis_de_evidencia import AnalisisDeEvidencia
    from campo.models import WorkType
    from campo.services.inventario import nombre_de

    recientes = list(
        AnalisisDeEvidencia.objects
        .filter(org=org, origen=AnalisisDeEvidencia.PERSONA)
        .select_related("evidencia__orden_trabajo__tipo_trabajo_version", "profile__user")
        .order_by("-created_at")[:HISTORIA])
    lecciones = list(LF.LeccionDeFoto.objects.filter(org=org)
                     .select_related("profile__user").order_by("created_at"))

    #  Las fotos con historia: las corregidas y las que tienen lecciones.
    por_tipo: dict = {}
    for c in recientes:
        tipo = getattr(c.evidencia.orden_trabajo.tipo_trabajo_version, "work_type_id", None)
        if tipo:
            por_tipo.setdefault(tipo, set()).add(c.evidencia.requisito_id)
    for lec in lecciones:
        por_tipo.setdefault(lec.work_type_id, set()).add(lec.requisito_id)

    titulos = _titulos(por_tipo)
    nombres = dict(WorkType.objects.filter(org=org, id__in=list(por_tipo))
                   .values_list("id", "nombre"))
    fotos = []
    for tipo, requisitos in por_tipo.items():
        cuenta = CF.como_va(org, tipo, sorted(requisitos))
        for req in requisitos:
            suyas = [lec for lec in lecciones if lec.work_type_id == tipo and lec.requisito_id == req]
            fotos.append({
                "tipo_de_trabajo": nombres.get(tipo, ""),
                "requisito_id": req,
                "titulo": titulos.get((tipo, req), req),
                "aciertos": cuenta.get(req),
                "lecciones": [LF.como_se_dice(lec) for lec in suyas if lec.activa],
                "retiradas": sum(1 for lec in suyas if not lec.activa),
            })
    fotos.sort(key=lambda f: (f["tipo_de_trabajo"], f["titulo"]))

    #  Las correcciones recientes, con lo que habia dicho el evaluador: una
    #  consulta para todas, no una por correccion.
    listar = recientes[:CORRECCIONES_RECIENTES]
    del_evaluador: dict = {}
    for a in (AnalisisDeEvidencia.objects
              .filter(org=org, evidencia_id__in=[c.evidencia_id for c in listar])
              .exclude(origen=AnalisisDeEvidencia.PERSONA).order_by("created_at")):
        del_evaluador.setdefault(a.evidencia_id, []).append(a)
    correcciones = []
    for c in listar:
        orden = c.evidencia.orden_trabajo
        tipo = getattr(orden.tipo_trabajo_version, "work_type_id", None)
        dicho = CF.como_se_dice(c) or {}
        correcciones.append({
            "orden": f"OT-{orden.numero}",
            "orden_id": str(orden.id),
            "requisito_id": c.evidencia.requisito_id,
            "titulo": titulos.get((tipo, c.evidencia.requisito_id), c.evidencia.requisito_id),
            "dexter": _dijo_dexter(del_evaluador.get(c.evidencia_id, [])),
            "persona": dicho.get("veredicto"),
            "razon": dicho.get("razon") or "",
            "quien": nombre_de(c.profile) if c.profile else "",
            "cuando": c.created_at.isoformat() if c.created_at else None,
        })
    return {"fotos": fotos, "correcciones": correcciones, "tope": LF.MAX_VIGENTES}
