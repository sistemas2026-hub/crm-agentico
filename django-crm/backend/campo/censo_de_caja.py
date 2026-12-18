# -*- coding: utf-8 -*-
"""
================================================================================
 EL CENSO DE UNA CAJA LLENA, DEL LADO DE LA ORDEN  --  02/12/2026
================================================================================
El usuario: «en algunos casos se realiza un censo en caso de que la caja a la
que se conectara el cliente este llena; toca validar los precintos de esa caja
y confirmar que entre ellos haya un usuario cancelado, y ocupar ese puerto».

    el tecnico anota caja y precintos  ->  CensoDeCaja «consultando»
    una tarea le pregunta al motor     ->  una LineaDeCenso por precinto
    el tecnico usa un puerto libre     ->  la linea queda «por limpiar»
    la oficina limpia la ficha vieja   ->  «limpiada», con quien y cuando

QUIEN DECIDE. El veredicto de cada precinto lo calcula el MOTOR, que es donde
estan el vocabulario del proveedor y la regla de la empresa
(`nucleo/seguimiento/censo_de_caja.py`). Aca se guarda, no se recalcula.

POR QUE LA OFICINA LIMPIA Y NO DEXTER. El cliente cancelado sigue con ese
precinto y esa caja en su ficha del proveedor; el proximo censo lo volveria a
encontrar. Escribir en la ficha de OTRO cliente reemplaza la ficha entera en
el proveedor (ver la skill de WispHub), y no hay una persona que lo haya
pedido para ese cliente: lo hace la oficina, a mano, con el aviso.

LO QUE VE EL TECNICO: el veredicto y un motivo por precinto. Nunca el
cliente: ni nombre, ni servicio, ni estado.
================================================================================
"""
from __future__ import annotations

import datetime as dt
import logging

import requests
from django.db import models
from django.utils import timezone

from common.base import BaseModel
from common.models import Org, Profile

logger = logging.getLogger(__name__)

ESPERA_DEL_MOTOR = 150
#: Cuanto vale un «libre»: lo que tarda una instalacion. Despues, el estado del
#: cliente pudo cambiar y hay que volver a consultar.
VIGENCIA_DEL_CENSO = dt.timedelta(hours=4)
#: Cuantos censos admite una orden: uno mal anotado se rehace, pero un bucle no.
MAXIMO_POR_ORDEN = 10

#: LA CAJA SIN MARCA  --  03/12/2026. El usuario: «pide numero de la caja
#: obligatorio y si pongo sin marca puede buscar por caja sin marca y fallar».
#: La app tiene la casilla «La caja no tiene marca» y manda este texto. El
#: motor no cambia, y fue una decision del usuario: un precinto de cliente
#: cancelado cuya ficha dice OTRA caja sigue yendo a la oficina, porque sin
#: marca nada confirma que ese puerto sea de esta caja -- y un precinto mal
#: leido liberaria el puerto de un cliente activo. Si la ficha no tiene caja,
#: o dice que no la sabe (`cajas_sin_dato`), sale libre como siempre.
CAJA_SIN_MARCA = "Sin marca"
MOTIVO_SIN_MARCA = ("La caja no tiene marca y ese cliente cancelado figura en una caja: "
                    "lo revisa la oficina.")


#: LAS SEÑALES DEL PON Y LA DIRECCION (03/12/2026). Las calcula el motor
#: (`nucleo/seguimiento/censo_de_caja.py`); aca solo se guardan y se dicen.
COINCIDE, OTRO_PON, SIN_DATO = "coincide", "otro_pon", "sin_dato"
SE_PARECE, NO_SE_PARECE = "se_parece", "no_se_parece"
AVISO_OTRO_PON = "Este precinto figura en otro puerto de la OLT: revisa que esté bien leído."
AVISO_DIRECCION = ("La dirección de ese cliente no se parece a las de esta caja: revisa que "
                   "esté bien leído.")


def texto_del_pon(pon) -> str:
    """«OLT-X7 · tarjeta 1 · puerto 3 (CTO 56)», o vacio sin PON. La OLT por
    su nombre: es como la conoce la oficina."""
    if not isinstance(pon, dict) or not pon.get("olt"):
        return ""
    olt = pon.get("nombre_olt") or f"OLT {pon['olt']}"
    texto = f"{olt} · tarjeta {pon.get('tarjeta', '')} · puerto {pon.get('puerto', '')}"
    return f"{texto} ({pon['caja']})" if pon.get("caja") else texto


def es_caja_sin_marca(caja) -> bool:
    """La anotada con la casilla, o escrita a mano igual (la app 1.0.38 no
    tiene la casilla, y el tecnico la escribia)."""
    return " ".join(str(caja or "").split()).lower() == CAJA_SIN_MARCA.lower()


class CensoDeCaja(BaseModel):
    CONSULTANDO = "consultando"
    LISTO = "listo"
    NO_SE_PUDO = "no_se_pudo"
    NO_DISPONIBLE = "no_disponible"
    ESTADOS = ((CONSULTANDO, "Consultando"), (LISTO, "Listo"),
               (NO_SE_PUDO, "No se pudo consultar"),
               (NO_DISPONIBLE, "La empresa no tiene el censo encendido"))

    org = models.ForeignKey(Org, on_delete=models.CASCADE, related_name="censos_de_caja")
    orden = models.ForeignKey("campo.OrdenTrabajo", on_delete=models.CASCADE,
                              related_name="censos_de_caja")
    caja = models.CharField(max_length=120)
    estado = models.CharField(max_length=20, choices=ESTADOS, default=CONSULTANDO)
    #  EL PON DE LA CAJA (03/12/2026): `{olt, nombre_olt, tarjeta, puerto, caja}`
    #  que el motor saco de los clientes activos y suspendidos. Topologia de la
    #  red, no de una persona. Nulo = no se pudo definir.
    pon_de_la_caja = models.JSONField(null=True, blank=True)
    hecho_por = models.ForeignKey(Profile, null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="censos_de_caja")

    class Meta:
        db_table = "campo_censo_de_caja"
        ordering = ("-created_at",)

    def para_el_tecnico(self) -> dict:
        pon = texto_del_pon(self.pon_de_la_caja)
        return {"id": str(self.id), "caja": self.caja, "estado": self.estado,
                "estado_etiqueta": self.get_estado_display(),
                "hecho_en": self.created_at.isoformat() if self.created_at else None,
                "pon_de_la_caja": f"Puerto PON de la caja: {pon}" if pon else "",
                "precintos": [l.para_el_tecnico() for l in self.lineas.all()]}

    def para_la_oficina(self) -> dict:
        from campo.services.inventario import nombre_de

        return {**self.para_el_tecnico(),
                "orden_id": str(self.orden_id), "orden_numero": self.orden.numero,
                "tecnico": nombre_de(self.hecho_por) if self.hecho_por else "",
                "precintos": [l.para_la_oficina() for l in self.lineas.all()]}


class LineaDeCenso(BaseModel):
    LIBRE, OCUPADO, REVISAR, NO_SE_PUDO = "libre", "ocupado", "revisar", "no_se_pudo"
    VEREDICTOS = ((LIBRE, "Libre"), (OCUPADO, "Ocupado"), (REVISAR, "Lo revisa la oficina"),
                  (NO_SE_PUDO, "No se pudo consultar"))
    #: Lo que el tecnico lee al lado de cada precinto. Texto fijo: el motivo
    #: que manda el motor es una clave, nunca un texto del proveedor.
    MOTIVOS = {
        "cancelado": "Es de un cliente cancelado: puedes usar este puerto.",
        "en_uso": "Es de un cliente con servicio: no lo toques.",
        "sin_cliente": "Ningún cliente tiene ese precinto: lo revisa la oficina.",
        "otra_caja": "Es de un cliente cancelado, pero registrado en otra caja: lo revisa la oficina.",
        "varios": "Ese precinto lo tienen varios clientes, y no todos están cancelados: "
                  "lo revisa la oficina.",
        "no_se_pudo_leer": "No se pudo consultar. Vuelve a intentar.",
    }
    POR_LIMPIAR, LIMPIADA = "por_limpiar", "limpiada"

    censo = models.ForeignKey(CensoDeCaja, on_delete=models.CASCADE, related_name="lineas")
    orden_en_el_censo = models.PositiveSmallIntegerField(default=0)
    precinto = models.CharField(max_length=32)
    veredicto = models.CharField(max_length=12, choices=VEREDICTOS)
    motivo = models.CharField(max_length=24, blank=True, default="")
    #  Para la OFICINA: el id del cliente en el proveedor y su estado. Nunca
    #  viajan al telefono.
    servicios = models.JSONField(default=list, blank=True)
    estados = models.JSONField(default=list, blank=True)
    #  El NOMBRE de cada cliente (03/12/2026, el usuario: una columna con el
    #  nombre en la pantalla de censos). Solo oficina, como el id.
    nombres = models.JSONField(default=list, blank=True)
    #  El tecnico uso ESTE puerto para la instalacion.
    usada = models.BooleanField(default=False)
    usada_en = models.DateTimeField(null=True, blank=True)
    limpieza = models.CharField(max_length=12, blank=True, default="")
    limpiada_por = models.ForeignKey(Profile, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="lineas_de_censo_limpiadas")
    limpiada_en = models.DateTimeField(null=True, blank=True)
    #  LAS SEÑALES (03/12/2026). No cambian el veredicto: avisan. Una que el
    #  motor no mando, o que no se reconoce, se guarda «sin_dato»; vacio queda
    #  solo en las lineas anteriores a esto. La similitud es un numero sin PII, para elegir el
    #  umbral midiendo (`medir_direcciones_del_censo`); no va al telefono.
    pon = models.CharField(max_length=12, blank=True, default="")
    direccion = models.CharField(max_length=12, blank=True, default="")
    similitud_de_direccion = models.FloatField(null=True, blank=True)
    #  EN CUAL PUERTO FIGURA el de «otro PON» (03/12/2026): `{olt, nombre_olt,
    #  tarjeta, puerto, caja}`, topologia como el PON de la caja. Solo para la
    #  oficina: la oficina veia «otro puerto» sin saber cual.
    pon_donde_figura = models.JSONField(null=True, blank=True)

    class Meta:
        db_table = "campo_linea_de_censo"
        ordering = ("orden_en_el_censo",)

    def para_el_tecnico(self) -> dict:
        motivo = self.MOTIVOS.get(self.motivo, "")
        #  En una caja SIN MARCA, «registrado en otra caja» no se puede
        #  comprobar en la calle: el tecnico no tiene con que comparar. Se le
        #  dice por que va a la oficina, en vez de un «otra caja» que suena a
        #  error suyo (el usuario, 03/12/2026, con la caja sin marca).
        if self.motivo == "otra_caja" and es_caja_sin_marca(self.censo.caja):
            motivo = MOTIVO_SIN_MARCA
        #  Un aviso, el del PON primero: es el que mas pesa (la red no miente
        #  sobre en que puerto esta una ONU).
        aviso = (AVISO_OTRO_PON if self.pon == OTRO_PON
                 else AVISO_DIRECCION if self.direccion == NO_SE_PARECE else "")
        return {"id": str(self.id), "precinto": self.precinto, "veredicto": self.veredicto,
                "veredicto_etiqueta": self.get_veredicto_display(),
                "motivo": motivo, "aviso": aviso, "usada": self.usada}

    def para_la_oficina(self) -> dict:
        from campo.services.inventario import nombre_de

        #  Sin la caja, armado desde el dato y no cortando el texto: un nombre
        #  de OLT con « (» perdia tarjeta y puerto (auditoria independiente).
        pon_de_la_caja = self.censo.pon_de_la_caja
        pon = texto_del_pon({**pon_de_la_caja, "caja": ""}
                            if isinstance(pon_de_la_caja, dict) else None)
        donde = (f"Búscalo en {pon}: es el cliente de ese puerto que no "
                 "tiene precinto cargado." if pon and self.motivo == "sin_cliente" else "")
        figura = texto_del_pon(self.pon_donde_figura) if self.pon == OTRO_PON else ""
        return {**self.para_el_tecnico(), "motivo_clave": self.motivo, "donde_buscar": donde,
                "donde_figura": f"Figura en {figura}." if figura else "",
                "servicios": list(self.servicios or []), "estados": list(self.estados or []),
                "nombres": list(self.nombres or []),
                "limpieza": self.limpieza,
                "limpiada_por": nombre_de(self.limpiada_por) if self.limpiada_por else "",
                "limpiada_en": self.limpiada_en.isoformat() if self.limpiada_en else None}


class CensoInvalido(ValueError):
    """El censo no se hace. El texto es para quien lo pidio."""


# =============================================================================
#  EL MOTOR
# =============================================================================
def _llamar(org_id, ruta: str, *, metodo: str = "POST", cuerpo: dict | None = None,
            espera: int = ESPERA_DEL_MOTOR) -> tuple[int, dict] | None:
    """`(codigo, cuerpo)` de lo que contesto el motor, o None si no contesto."""
    from campo.activacion_onu import _motor
    from operaciones import areas_del_tenant

    tenant = areas_del_tenant.tenant_de(org_id)
    if not tenant:
        return None
    base, cabeceras = _motor()
    try:
        r = requests.request(metodo, f"{base}{ruta}", params={"tenant": tenant}, json=cuerpo,
                             headers=cabeceras, timeout=espera)
        datos = r.json() if r.content else {}
    except Exception as e:                                       # noqa: BLE001
        #  POR TIPO Y SIN `str(e)`: el mensaje de un cliente HTTP trae la URL.
        logger.warning("censo_de_caja: el motor no contesto (%s)", type(e).__name__)
        return None
    if not isinstance(datos, dict):
        return None
    return r.status_code, datos


def configuracion(org) -> dict | None:
    """Lo que la empresa tiene configurado, o None si el motor no contesto."""
    r = _llamar(org.id, "/interno/censo/configuracion", metodo="GET", espera=20)
    return r[1] if r and r[0] == 200 else None


def guardar_configuracion(org, valores: dict, autor: str = "") -> dict:
    #  QUIEN, para el historial de la config (auditoria de frontera,
    #  02/12/2026): sin esto la version quedaba sin autor.
    cuerpo = {**valores, **({"autor": autor[:120]} if autor else {})}
    r = _llamar(org.id, "/interno/censo/configuracion", metodo="PUT", cuerpo=cuerpo, espera=30)
    if r is None:
        raise CensoInvalido("No se pudo hablar con el motor. Intenta de nuevo.")
    codigo, datos = r
    if codigo != 200:
        raise CensoInvalido(str(datos.get("error") or "No se pudo guardar."))
    return datos


# =============================================================================
#  EL CENSO
# =============================================================================
def pedir(orden, profile, *, caja, precintos) -> CensoDeCaja:
    """Guarda lo anotado y deja la consulta encolada. Lo que se puede validar
    sin red se valida aca; lo demas, el motor."""
    caja_t = " ".join(str(caja or "").split())[:120]
    if not caja_t:
        raise CensoInvalido("Anota la caja.")
    if not isinstance(precintos, list) or not any(str(p or "").strip() for p in precintos):
        raise CensoInvalido("Anota al menos un precinto.")
    if CensoDeCaja.objects.filter(orden=orden).count() >= MAXIMO_POR_ORDEN:
        raise CensoInvalido("Esta orden ya hizo demasiados censos. Que la oficina la mire.")
    c = CensoDeCaja.objects.create(org=orden.org, orden=orden, caja=caja_t, hecho_por=profile)
    #  Lo anotado viaja tal cual a la tarea: no se guarda aparte de las
    #  lineas, que nacen con el veredicto.
    from campo.tasks import consultar_censo_de_caja

    try:
        consultar_censo_de_caja.delay(str(orden.org_id), str(c.id),
                                      [str(p) for p in precintos if p is not None][:64])
    except Exception as e:                                       # noqa: BLE001
        logger.warning("censo_de_caja: no se pudo encolar (%s)", type(e).__name__)
        c.estado = CensoDeCaja.NO_SE_PUDO
        c.save(update_fields=["estado", "updated_at"])
    return c


def consultar(c: CensoDeCaja, precintos: list) -> None:
    """Le pregunta al motor y guarda una linea por precinto. Nunca levanta."""
    r = _llamar(c.org_id, "/interno/censo/precintos", cuerpo={"caja": c.caja, "precintos": precintos})
    if r is None or r[0] != 200:
        c.estado = CensoDeCaja.NO_SE_PUDO
        c.save(update_fields=["estado", "updated_at"])
        return
    datos = r[1]
    if not datos.get("disponible"):
        c.estado = CensoDeCaja.NO_DISPONIBLE
        c.save(update_fields=["estado", "updated_at"])
        return
    validos = dict(LineaDeCenso.VEREDICTOS)
    lineas = []
    for i, p in enumerate(datos.get("precintos") or []):
        if not isinstance(p, dict):
            continue
        veredicto = p.get("veredicto")
        #  UN VEREDICTO QUE NO RECONOZCO NO ES UN «LIBRE»: el motor y esto se
        #  despliegan por separado.
        if veredicto not in validos:
            veredicto, p = LineaDeCenso.NO_SE_PUDO, {**p, "motivo": "no_se_pudo_leer"}
        lineas.append(LineaDeCenso(
            censo=c, orden_en_el_censo=i, precinto=str(p.get("precinto") or "")[:32],
            veredicto=veredicto, motivo=str(p.get("motivo") or "")[:24],
            servicios=[str(s)[:32] for s in (p.get("servicios") or [])][:10],
            estados=[str(s)[:40] for s in (p.get("estados") or [])][:10],
            nombres=([" ".join(str(s).split())[:120] for s in p["nombres"]][:10]
                     if isinstance(p.get("nombres"), list) else []),
            #  Una señal que no reconozco es «sin dato», como un veredicto
            #  raro no es «libre»: el motor y esto se despliegan por separado.
            pon=_señal(p.get("pon"), (COINCIDE, OTRO_PON)),
            direccion=_señal(p.get("direccion"), (SE_PARECE, NO_SE_PARECE)),
            similitud_de_direccion=_numero_de_0_a_1(p.get("similitud_de_direccion")),
            pon_donde_figura=_pon_limpio(p.get("pon_donde_figura"))))
    LineaDeCenso.objects.filter(censo=c).delete()
    LineaDeCenso.objects.bulk_create(lineas)
    c.estado = CensoDeCaja.LISTO
    c.pon_de_la_caja = _pon_limpio(datos.get("pon_de_la_caja"))
    c.save(update_fields=["estado", "pon_de_la_caja", "updated_at"])


def _pon_limpio(pon) -> dict | None:
    """Solo las cinco claves de topologia, cortas; sin OLT no es un PON."""
    if not isinstance(pon, dict) or not pon.get("olt"):
        return None
    #  `None` es vacio; el cero no: la tarjeta 0 existe (medido el 03/12/2026).
    return {k: ("" if pon.get(k) is None else str(pon.get(k)))[:60]
            for k in ("olt", "nombre_olt", "tarjeta", "puerto", "caja")}


def _señal(valor, validas: tuple[str, ...]) -> str:
    return valor if valor in validas else SIN_DATO


def _numero_de_0_a_1(valor) -> float | None:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    return float(valor) if 0 <= valor <= 1 else None


def ultimo(orden) -> CensoDeCaja | None:
    return CensoDeCaja.objects.filter(orden=orden).prefetch_related("lineas").first()


def usar(orden, profile, linea_id) -> LineaDeCenso:
    """El tecnico ocupa ESE puerto. Solo uno libre, y uno por orden: el cliente
    nuevo va en un puerto. Queda por limpiar y se avisa a la oficina."""
    import uuid

    from django.db import transaction

    from campo.models import OrdenTrabajo

    try:
        uuid.UUID(str(linea_id))
    except ValueError:
        raise CensoInvalido("Ese precinto no es de un censo de esta orden.") from None
    with transaction.atomic():
        #  LA ORDEN BLOQUEADA ANTES DE MIRAR (auditoria de frontera, 02/12/2026):
        #  dos tecnicos de la misma orden, cada uno en su telefono, pasaban
        #  los dos el «ya usaste otro» y salian dos cables para una casa.
        OrdenTrabajo.objects.select_for_update().filter(pk=orden.pk).first()
        linea = (LineaDeCenso.objects.select_related("censo")
                 .filter(pk=linea_id, censo__orden=orden).first())
        if linea is None:
            raise CensoInvalido("Ese precinto no es de un censo de esta orden.")
        if linea.usada:
            return linea
        if linea.veredicto != LineaDeCenso.LIBRE:
            raise CensoInvalido("Solo se puede usar un puerto que salió libre.")
        #  SOLO EL ULTIMO CENSO, Y RECIENTE (misma auditoria): el «libre» de
        #  ayer no dice nada de hoy -- el cancelado pudo pagar y volver.
        ultimo_listo = (CensoDeCaja.objects.filter(orden=orden, estado=CensoDeCaja.LISTO)
                        .order_by("-created_at").first())
        if ultimo_listo is None or ultimo_listo.pk != linea.censo_id:
            raise CensoInvalido("Ese censo ya no es el último de esta orden. Usa el más reciente.")
        if timezone.now() - linea.censo.created_at > VIGENCIA_DEL_CENSO:
            raise CensoInvalido("Ese censo tiene más de "
                                f"{int(VIGENCIA_DEL_CENSO.total_seconds() // 3600)} horas: "
                                "vuelve a consultar los precintos.")
        if LineaDeCenso.objects.filter(censo__orden=orden, usada=True).exists():
            raise CensoInvalido("Ya usaste otro puerto en esta orden.")
        linea.usada, linea.usada_en, linea.limpieza = True, timezone.now(), LineaDeCenso.POR_LIMPIAR
        linea.save(update_fields=["usada", "usada_en", "limpieza", "updated_at"])
    _avisar_a_la_oficina(linea, profile)
    return linea


def _avisar_a_la_oficina(linea, profile) -> None:
    """La campanita de quienes gestionan. Nunca rompe lo del tecnico."""
    from campo.permissions import ROLES_GESTION
    from common import notifications

    try:
        orden = linea.censo.orden
        for p in Profile.objects.filter(org=orden.org, is_active=True, role__in=ROLES_GESTION):
            notifications.create(
                p, "censo_de_caja_puerto_usado", actor=profile, entity=linea.censo,
                entity_name=f"OT-{orden.numero} · {linea.censo.caja}"[:255],
                link="/supervisor-noc/censos",
                data={"orden_numero": orden.numero})
    except Exception as e:                                       # noqa: BLE001
        logger.warning("censo_de_caja: no se pudo avisar a la oficina (%s)", type(e).__name__)


def limpiada(org, profile, linea_id) -> LineaDeCenso:
    linea = (LineaDeCenso.objects.select_related("censo")
             .filter(pk=linea_id, censo__org=org).first())
    if linea is None:
        raise CensoInvalido("Esa línea no es de tu empresa.")
    if linea.limpieza != LineaDeCenso.POR_LIMPIAR:
        raise CensoInvalido("Esa línea no está por limpiar.")
    linea.limpieza, linea.limpiada_por, linea.limpiada_en = (
        LineaDeCenso.LIMPIADA, profile, timezone.now())
    linea.save(update_fields=["limpieza", "limpiada_por", "limpiada_en", "updated_at"])
    return linea


def para_la_oficina(org, limite: int = 50) -> dict:
    censos = (CensoDeCaja.objects.filter(org=org).select_related("orden", "hecho_por__user")
              .prefetch_related("lineas")[:limite])
    #  LO POR LIMPIAR SE BUSCA APARTE, en todos: uno de hace dos meses que
    #  nadie limpio no puede desaparecer porque ya no esta entre los ultimos.
    pendientes = (LineaDeCenso.objects.filter(censo__org=org, limpieza=LineaDeCenso.POR_LIMPIAR)
                  .select_related("censo__orden").order_by("usada_en"))
    #  LOS DE UNA ORDEN VAN JUNTOS (03/12/2026): seis «Consultar» de la
    #  OT-575 eran seis filas iguales. Arriba el ultimo; los anteriores
    #  adentro, enteros, porque una ficha por limpiar puede ser de uno de ellos.
    cabezas: list[dict] = []
    por_orden: dict = {}
    for c in censos:
        d = c.para_la_oficina()
        if c.orden_id in por_orden:
            por_orden[c.orden_id]["anteriores"].append(d)
        else:
            por_orden[c.orden_id] = {**d, "anteriores": []}
            cabezas.append(por_orden[c.orden_id])
    return {"censos": cabezas,
            "por_limpiar": [{**l.para_la_oficina(), "caja": l.censo.caja,
                             "orden_numero": l.censo.orden.numero,
                             "usada_en": l.usada_en.isoformat() if l.usada_en else None}
                            for l in pendientes]}
