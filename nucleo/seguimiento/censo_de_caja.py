# -*- coding: utf-8 -*-
"""
================================================================================
 EL CENSO DE UNA CAJA LLENA  --  02/12/2026
================================================================================
El usuario: «en el proceso de instalacion, en algunos casos se realiza un censo
en caso de que la caja a la que se conectara el cliente este llena; toca
validar los precintos de esa caja y confirmar que entre ellos haya un usuario
cancelado, y ocupar ese puerto para la instalacion».

El tecnico anota la caja y el precinto de cada puerto ocupado. Aca se busca,
por cada precinto, el cliente del proveedor que lo tiene, y el CODIGO decide
--no el modelo-- si ese puerto se puede ocupar:

    ningun cliente con ese precinto          -> revisar  (sin_cliente)
    todos en un estado que libera            -> libre    (cancelado)
        ... pero alguno con OTRA caja cargada  -> revisar  (otra_caja)
    ninguno en un estado que libera          -> ocupado  (en_uso)
    unos si y otros no                       -> revisar  (varios)
    no se pudo leer                          -> no_se_pudo

LO QUE SE MIDIO ANTES DE ESCRIBIR ESTO (02/12/2026, 7.750 clientes de la
primera empresa, solo lecturas; ver la skill de WispHub):
  - El filtro del precinto compara EXACTO: «94» no trae «9429». Por eso basta
    preguntar, sin traer listas enteras.
  - 194 precintos estan en mas de un cliente, 59 de ellos entre clientes que
    NO estan cancelados: un precinto repetido no libera por si solo.
  - El 44 % de los clientes no tiene la caja cargada. Exigir que coincida
    mandaria casi todo a la oficina; por eso una caja VACIA no contradice, y
    solo una caja cargada y DISTINTA manda a revisar.

FALLA CERRADO. Sin la herramienta declarada, o sin `estados_que_liberan`, no
hay censo (`disponible` = False): ningun puerto sale libre por omision. Un
estado que no esta en la lista no libera, aunque se parezca a «cancelado».

LO QUE SALE DE ACA, Y LO QUE NO. La ficha del proveedor trae contraseñas,
documento y GPS. De cada fila se usan tres cosas --id, estado y caja-- y la
caja ni siquiera sale: solo si coincidio. En otro proveedor ese campo puede
ser una contraseña de verdad.
================================================================================
"""
from __future__ import annotations

LIBRE, OCUPADO, REVISAR, NO_SE_PUDO = "libre", "ocupado", "revisar", "no_se_pudo"

#: Cuantos precintos por censo. Una caja tiene 8, 16 o 32 puertos; mas que esto
#: no es una caja, y cada precinto es una consulta al proveedor.
MAXIMO_DE_PRECINTOS = 48
#: Hasta cuantos clientes por precinto se esperan (medido: 4 el que mas). Una
#: respuesta con mas filas que estas no es un precinto: es un filtro ignorado.
MAXIMO_POR_PRECINTO = 10
LARGO_DEL_PRECINTO = 32


class CensoInvalido(ValueError):
    """Lo que llego no se puede censar. El texto va tal cual."""


def herramienta(config):
    """La que busca por precinto, POR SU MARCA (CLAUDE.md 3.1)."""
    return next((h for h in (config.herramientas or [])
                 if getattr(h, "busca_cliente_por_precinto", False)), None)


def herramienta_de_pon(config):
    """La que lee en que puerto PON esta una ONU, POR SU MARCA (03/12/2026)."""
    return next((h for h in (config.herramientas or [])
                 if getattr(h, "lee_pon_de_onu", False)), None)


def disponible(config) -> bool:
    """Si esta empresa puede censar: la herramienta Y los estados que liberan."""
    censo = getattr(config, "censo_de_caja", None)
    return herramienta(config) is not None and bool(getattr(censo, "estados_que_liberan", None))


def _precintos(crudos) -> list[str]:
    """Los precintos tal como se anotaron, sin repetir. NO se les quitan los
    ceros: el filtro compara texto, y «0123» y «123» son dos precintos
    distintos (249 de la primera empresa empiezan con cero)."""
    if not isinstance(crudos, list) or not crudos:
        raise CensoInvalido("Anota al menos un precinto.")
    salida, vistos = [], set()
    for p in crudos:
        if not isinstance(p, (str, int)) or isinstance(p, bool):
            raise CensoInvalido("Cada precinto va como texto.")
        t = str(p).strip()
        if not t:
            continue
        if len(t) > LARGO_DEL_PRECINTO:
            raise CensoInvalido(f"Un precinto va hasta {LARGO_DEL_PRECINTO} caracteres.")
        if t not in vistos:
            vistos.add(t)
            salida.append(t)
    if not salida:
        raise CensoInvalido("Anota al menos un precinto.")
    if len(salida) > MAXIMO_DE_PRECINTOS:
        raise CensoInvalido(f"Un censo va hasta {MAXIMO_DE_PRECINTOS} precintos.")
    return salida


def _filas(herr, config, tenant: str, precinto: str) -> list[dict]:
    """Los clientes con ese precinto, o `_NoSePudoLeer`."""
    from nucleo.herramientas import http as ejecutor_http
    from nucleo.seguimiento.alta_de_cliente import _filas as filas_de, _NoSePudoLeer

    pb = herr.parametros_de_busqueda_por_precinto
    args = dict(getattr(herr, "argumentos_fijos", None) or {})
    args[pb.filtro] = precinto
    try:
        crudo = ejecutor_http.ejecutar(herr, args, tenant, variables_tenant=config.variables_tenant)
    except Exception as e:                                       # noqa: BLE001
        raise _NoSePudoLeer(type(e).__name__) from None
    filas = filas_de(crudo)
    total = crudo.get("count") if isinstance(crudo, dict) else None
    #  Mas filas de las que puede tener un precinto, o un total mayor que lo
    #  que vino: o el filtro se ignoro, o falta una pagina. Ninguna de las dos
    #  es una respuesta sobre ESE precinto.
    if len(filas) > MAXIMO_POR_PRECINTO or (isinstance(total, int) and total != len(filas)):
        raise _NoSePudoLeer("respuesta_que_no_es_de_un_precinto")
    return filas


def clasificar(filas: list[dict], caja_anotada: str, pb, censo) -> tuple[str, str]:
    """`(veredicto, motivo)` de UN precinto. Sin red: es la regla sola."""
    from nucleo.seguimiento.alta_de_cliente import _del_proveedor, _llano

    if not filas:
        return REVISAR, "sin_cliente"
    #  Un estado que al compararse queda VACIO nunca libera, ni aunque la
    #  lista traiga uno asi: una fila sin estado no es una fila cancelada
    #  (auditoria de frontera, 02/12/2026; el esquema ademas lo rechaza).
    liberan = {_llano(e) for e in censo.estados_que_liberan} - {""}
    sin_dato = {_llano(c) for c in censo.cajas_sin_dato}

    def libera_esta(f) -> bool:
        estado = _llano(_del_proveedor(f, pb.campo_estado))
        return bool(estado) and estado in liberan

    libera = [libera_esta(f) for f in filas]
    if not any(libera):
        return OCUPADO, "en_uso"
    if not all(libera):
        return REVISAR, "varios"
    if pb.campo_caja:
        anotada = _llano(caja_anotada)
        for f in filas:
            #  QUE EL CAMPO NO VENGA no es lo mismo que que venga vacio: una
            #  caja vacia no contradice (44 % de los clientes, medido); un
            #  campo ausente es un nombre mal escrito o un proveedor que lo
            #  renombro, y entonces la comparacion no se hizo.
            if not _tiene(f, pb.campo_caja):
                return NO_SE_PUDO, "no_se_pudo_leer"
            valor = _del_proveedor(f, pb.campo_caja)
            caja = _llano("" if valor is None else valor)
            if caja and caja not in sin_dato and caja != anotada:
                return REVISAR, "otra_caja"
    return LIBRE, "cancelado"


def _tiene(fila: dict, campo: str) -> bool:
    """Si la fila trae ese campo, sin importar mayusculas (como `_del_proveedor`)."""
    buscado = campo.lower()
    return any(str(k).lower() == buscado for k in fila)


def censar(config, tenant: str, caja, precintos) -> dict:
    """El veredicto de cada precinto anotado en esa caja. Nunca levanta por el
    proveedor: un precinto que no se pudo leer sale `no_se_pudo`, y los demas
    se siguen leyendo."""
    from nucleo.seguimiento.alta_de_cliente import _del_proveedor, _NoSePudoLeer

    if not disponible(config):
        return {"disponible": False, "precintos": []}
    caja_t = " ".join(str(caja or "").split())
    if not caja_t:
        raise CensoInvalido("Anota la caja.")
    lista = _precintos(precintos)
    herr = herramienta(config)
    pb = herr.parametros_de_busqueda_por_precinto
    salida = []
    for p in lista:
        try:
            filas = _filas(herr, config, tenant, p)
        except _NoSePudoLeer:
            salida.append({"precinto": p, "veredicto": NO_SE_PUDO, "motivo": "no_se_pudo_leer",
                           "servicios": []})
            continue
        veredicto, motivo = clasificar(filas, caja_t, pb, config.censo_de_caja)
        salida.append({
            "precinto": p, "veredicto": veredicto, "motivo": motivo,
            #  Para la OFICINA (abre la ficha si tiene que limpiarla); la app
            #  del tecnico no lo muestra. El estado es vocabulario, no PII.
            "servicios": [str(_del_proveedor(f, pb.campo_id) or "") for f in filas],
            "estados": [str(_del_proveedor(f, pb.campo_estado) or "") for f in filas],
        })
    return {"disponible": True, "precintos": salida}
