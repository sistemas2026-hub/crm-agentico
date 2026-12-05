# -*- coding: utf-8 -*-
"""
================================================================================
 EL TECNICO EN LA FICHA DEL PROVEEDOR  --  28/11/2026
================================================================================
El usuario, mirando la ficha de un cliente recien instalado en WispHub: «esta
parte que registre el tecnico, ¿se puede poner?». Quedaba con la cuenta de la
API, porque Dexter no sabia que usuario del proveedor es cada tecnico.

Decidido por el usuario: **la oficina elige una vez** que usuario del
proveedor es cada tecnico de campo (Programacion -> El contrato de
instalacion), y al completar la ficha del cliente activado va el de quien hizo
la instalacion (el tecnico principal de la orden).

La tabla se guarda en `ConfiguracionDeContrato.tecnicos_en_el_proveedor`, una
fila por tecnico: `{"profile": "<id de su cuenta>", "id": "1428053",
"nombre": "Mario Vasquez"}`. El `id` es el del personal del proveedor; el
`nombre` es como se llamaba alla al guardarlo, solo para mostrarlo.

Aca solo se revisa la FORMA. Que ese usuario exista lo comprueba el motor
contra la lista del proveedor justo antes de escribir: el proveedor acepta un
id que no existe con un 200 y lo descarta en silencio (medido, skill de
WispHub), asi que comprobarlo al guardar no alcanzaria -- un usuario se puede
borrar despues.
"""
from __future__ import annotations

import re
import uuid

#: Tope de filas de la tabla (una por tecnico de campo).
MAXIMO_TECNICOS = 300

_ID_DEL_PROVEEDOR = re.compile(r"^\d{1,20}$")


def tecnicos_de_campo(org) -> list[dict]:
    """Quienes pueden recibir trabajo en la app: las personas de campo activas
    con cuenta, y los lideres de las cuadrillas activas (por si alguno no esta
    cargado como persona). `[{"profile": "<uuid>", "nombre": "..."}]`, por
    nombre."""
    from campo.cuadrillas import Cuadrilla, PersonaDeCampo
    from campo.services.inventario import nombre_de

    vistos: dict[str, str] = {}
    for p in (PersonaDeCampo.objects.filter(org=org, activa=True, profile__isnull=False)
              .select_related("profile__user")):
        vistos[str(p.profile_id)] = (p.nombre or "").strip() or nombre_de(p.profile)
    for c in (Cuadrilla.objects.filter(org=org, activa=True, lider__isnull=False)
              .select_related("lider__user")):
        vistos.setdefault(str(c.lider_id), nombre_de(c.lider))
    return sorted(({"profile": k, "nombre": v} for k, v in vistos.items()),
                  key=lambda x: x["nombre"].casefold())


def tecnicos_validos(valor, org):
    """La tabla limpia, o `(None, texto del error)`. Una fila sin usuario del
    proveedor se descarta: es «este tecnico no tiene», y su ficha queda como
    hasta hoy."""
    from common.models import Profile

    if not isinstance(valor, list) or len(valor) > MAXIMO_TECNICOS:
        return None, f"Los técnicos son una lista de hasta {MAXIMO_TECNICOS}."
    limpias, vistos = [], set()
    for f in valor:
        if not isinstance(f, dict):
            return None, "Cada fila dice el técnico y su usuario en el proveedor."
        profile = str(f.get("profile") or "").strip()
        try:
            uuid.UUID(profile)
        except ValueError:
            return None, "Cada fila necesita la cuenta del técnico."
        id_ = str(f.get("id") or "").strip()
        if not id_:
            continue
        if not _ID_DEL_PROVEEDOR.match(id_):
            return None, "El usuario del proveedor es un número."
        if profile in vistos:
            return None, "Un técnico está dos veces: no se sabría cuál usar."
        vistos.add(profile)
        limpias.append({"profile": profile, "id": id_,
                        "nombre": " ".join(str(f.get("nombre") or "").split())[:120]})
    if limpias:
        de_la_empresa = {str(p) for p in Profile.objects.filter(
            org=org, id__in=[x["profile"] for x in limpias]).values_list("id", flat=True)}
        if len(de_la_empresa) != len(limpias):
            return None, "Hay una cuenta que no es de esta empresa."
    return limpias, ""


def usuario_del_tecnico(orden) -> str:
    """El id del usuario del proveedor del tecnico principal de la orden, o ""
    si la empresa no lo eligio (o la orden no tiene tecnico)."""
    from campo.contrato import ConfiguracionDeContrato

    tecnico = orden.tecnico_principal
    if tecnico is None:
        return ""
    fila = ConfiguracionDeContrato.objects.filter(org_id=orden.org_id).first()
    for t in (getattr(fila, "tecnicos_en_el_proveedor", None) or []):
        if isinstance(t, dict) and str(t.get("profile")) == str(tecnico.id):
            id_ = str(t.get("id") or "").strip()
            return id_ if _ID_DEL_PROVEEDOR.match(id_) else ""
    return ""
