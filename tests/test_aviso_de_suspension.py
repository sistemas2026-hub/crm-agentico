# -*- coding: utf-8 -*-
"""
================================================================================
 EL RECORDATORIO DE PAGO A LOS SUSPENDIDOS  --  aviso_de_suspension.py (01/12/2026)
================================================================================

Lo que se protege, porque es un mensaje que le dice a una persona cuanto debe:

  - HORARIO DE COBRANZA (Ley 2300): lunes a viernes 7-19, sabado 8-15, nunca
    domingo; afuera no se lee nada y se dice cuanto falta;
  - LA CIFRA: la de la cuenta (suma de facturas pendientes), no el 'saldo' de
    la ficha; si la cuenta no se puede afirmar, NO SALE;
  - EL ESTADO EN VIVO: el padron tiene horas; a quien ya reactivaron no se le
    dice que esta suspendido;
  - LA FRECUENCIA: una vez por semana como mucho, por servicio Y por numero;
    un tope por deuda; una mora vieja no se recuerda; una deuda nueva empieza
    la cuenta de nuevo; nunca en festivo del pais;
  - EL NUMERO: el de la ficha; uno que ya recibio la deuda de OTRO servicio
    no se usa (la oficina escrita en muchas fichas);
  - EL LOTE: un techo por pedido y por dia; lo ya revisado hoy no se relee; un
    ISP o un Meta caidos cortan el lote en vez de gastar a todos los demas;
  - LA RUTA: apagado no lee nada; la respuesta lleva conteos, nunca servicios,
    telefonos ni montos.

Sin base ni red: el padron, la ficha, la cuenta y el envio se sustituyen.

    py -3.13 tests/test_aviso_de_suspension.py
================================================================================
"""

from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from pydantic import ValidationError                          # noqa: E402

from nucleo.config import mensajes_catalogo                   # noqa: E402
from nucleo.config.schema import AvisoDeSuspension            # noqa: E402
from nucleo.seguimiento import aviso_de_suspension as susp    # noqa: E402

fallos: list[str] = []


def comprobar(condicion: bool, que: str, detalle: str = "") -> None:
    print(f"  {'[ok]  ' if condicion else '[FALLA]'} {que}" + (f" ({detalle})" if not condicion else ""))
    if not condicion:
        fallos.append(que)


BOGOTA = "America/Bogota"


def bogota(y, m, d, h, mi=0):
    """Una hora de Bogota (UTC-5, sin horario de verano) en UTC."""
    return datetime(y, m, d, h + 5, mi, tzinfo=timezone.utc) if h + 5 < 24 else \
        datetime(y, m, d, h + 5 - 24, mi, tzinfo=timezone.utc) + timedelta(days=1)


def config(**cambios):
    return SimpleNamespace(
        aviso_de_suspension=AvisoDeSuspension(estados=["Suspendido"], **cambios),
        identidad=SimpleNamespace(zona_horaria=BOGOTA),
        autenticacion=SimpleNamespace(indicativo_pais="57",
                                      patron_extraccion=r"(?<!\d)3\d{9}(?!\d)"),
        herramientas=[SimpleNamespace(nombre="estado_de_mi_cuenta", calcula_estado_de_cuenta=True)],
        variables_tenant={})


# =============================================================================
print("\nel horario de cobranza (lunes 30/11/2026 ... domingo 06/12/2026)")
C = AvisoDeSuspension(estados=["Suspendido"])
comprobar(susp.segundos_hasta_poder(C, BOGOTA, bogota(2026, 11, 30, 10)) == 0, "lunes 10:00: se puede")
comprobar(susp.segundos_hasta_poder(C, BOGOTA, bogota(2026, 11, 30, 6)) == 3600,
          "lunes 6:00: falta una hora")
comprobar(susp.segundos_hasta_poder(C, BOGOTA, bogota(2026, 11, 30, 18, 59)) == 0, "lunes 18:59: se puede")
comprobar(susp.segundos_hasta_poder(C, BOGOTA, bogota(2026, 11, 30, 19)) == 12 * 3600,
          "lunes 19:00: hasta el martes a las 7")
comprobar(susp.segundos_hasta_poder(C, BOGOTA, bogota(2026, 12, 5, 14, 59)) == 0, "sabado 14:59: se puede")
comprobar(susp.segundos_hasta_poder(C, BOGOTA, bogota(2026, 12, 5, 15)) == 40 * 3600,
          "sabado 15:00: hasta el LUNES a las 7 (el domingo no se cobra)")
comprobar(susp.segundos_hasta_poder(C, BOGOTA, bogota(2026, 12, 6, 12)) == 19 * 3600,
          "domingo 12:00: hasta el lunes a las 7")
sin_sabado = AvisoDeSuspension(estados=["x"], horario_sabado=None)
comprobar(susp.segundos_hasta_poder(sin_sabado, BOGOTA, bogota(2026, 12, 5, 10)) == 45 * 3600,
          "una empresa que no cobra el sabado: hasta el lunes")

festivo = AvisoDeSuspension(estados=["x"], festivos_pais="co")
comprobar(festivo.festivos_pais == "CO", "el pais se guarda en mayusculas")
comprobar(susp.segundos_hasta_poder(festivo, BOGOTA, bogota(2026, 12, 8, 10)) == 21 * 3600,
          "martes 8 de diciembre (festivo): hasta el miercoles a las 7")
comprobar(susp.segundos_hasta_poder(C, BOGOTA, bogota(2026, 12, 8, 10)) == 0,
          "sin pais declarado, el motor no sabe del festivo (lo saltea el CRM)")
comprobar(susp.segundos_hasta_poder(festivo, BOGOTA, bogota(2027, 1, 1, 10)) == 22 * 3600,
          "1 de enero de 2027 (viernes): hasta el sabado 2 a las 8, aunque nadie cargue 2027")

print("\nlos festivos de Colombia")
from nucleo.seguimiento import festivos                       # noqa: E402

OFICIALES_2026 = {"2026-01-01", "2026-01-12", "2026-03-23", "2026-04-02", "2026-04-03",
                  "2026-05-01", "2026-05-18", "2026-06-08", "2026-06-15", "2026-06-29",
                  "2026-07-20", "2026-08-07", "2026-08-17", "2026-10-12", "2026-11-02",
                  "2026-11-16", "2026-12-08", "2026-12-25"}
comprobar({d.isoformat() for d in festivos.colombia(2026)} == OFICIALES_2026,
          "los 18 festivos de 2026, iguales al calendario oficial")
comprobar(festivos.pascua(2027) == date(2027, 3, 28) and festivos.pascua(2025) == date(2025, 4, 20),
          "la Pascua de 2025 y 2027")
comprobar(not festivos.es_festivo("", date(2026, 12, 25)) and not festivos.es_festivo("XX", date(2026, 12, 25)),
          "sin pais o con uno desconocido, ningun dia es festivo")

print("\nla configuracion")
comprobar((C.cada_dias, C.maximo_avisos, C.max_dias_en_mora) == (7, 3, 90),
          "por defecto: una vez por semana, tres por deuda, hasta 90 dias de mora")
try:
    AvisoDeSuspension(cada_dias=3)
    comprobar(False, "'cada_dias' no puede bajar de 7")
except ValidationError:
    comprobar(True, "'cada_dias' no puede bajar de 7")
comprobar(AvisoDeSuspension().estados == [], "sin estados por defecto: el vocabulario es del ISP")
try:
    AvisoDeSuspension(festivos_pais="AR")
    comprobar(False, "un pais cuyos festivos no se saben calcular se rechaza")
except ValidationError:
    comprobar(True, "un pais cuyos festivos no se saben calcular se rechaza")

print("\nel monto")
comprobar(susp.monto_en_texto("85000.00") == "$ 85.000", "85000.00 -> $ 85.000")
comprobar(susp.monto_en_texto("1234567.5") == "$ 1.234.567,50", "con centavos")
comprobar(susp.monto_en_texto("0.00") is None, "cero no es un monto que recordar")
comprobar(susp.monto_en_texto("abc") is None and susp.monto_en_texto(None) is None, "ilegible: None")

print("\nel catalogo")
ev = mensajes_catalogo.EVENTOS["suspension"]
comprobar("suspension" in mensajes_catalogo.LISTOS, "el momento ya tiene disparador")
comprobar({"total", "servicio", "enlace_pago"} <= set(ev["campos"]) and "fecha_corte" not in ev["campos"],
          "ofrece el total y el enlace; no un dato que el disparador no llena", str(ev["campos"]))
sug = mensajes_catalogo.SUGERENCIAS["suspension"]
comprobar(sug["cuerpo"].count("{{") == len(sug["datos"]) and "BAJA" in sug["cuerpo"],
          "la plantilla sugerida pide tantos valores como datos y dice como darse de baja")
comprobar(all(d in ev["campos"] for d in sug["datos"]), "la sugerencia solo usa datos del momento")

# =============================================================================
print("\nrevisar un servicio")
HOY = date(2026, 12, 1)
FICHA = {"nombre": "BEATRIZ PINZON", "telefono": "3124558901", "estado": "Suspendido"}
CUENTA = {"disponible": True, "facturas_pendientes": 2, "monto_pendiente": "170000.00",
          "vencimiento_mas_antiguo": "2026-11-05", "link_de_pago": "https://pagos.ejemplo/x"}


AHORA = bogota(2026, 12, 1, 10)
NUMERO = "573124558901"
H = susp.resumen_del_numero(NUMERO)


def rev(ficha=FICHA, cuenta=CUENTA, previos=None, cfg=None, servicio="5832", numeros=None,
        ya_escribio=lambda n: False):
    def ficha_de(s):
        if isinstance(ficha, Exception):
            raise ficha
        return ficha

    def cuenta_de(s):
        if isinstance(cuenta, Exception):
            raise cuenta
        return cuenta
    return susp.revisar(cfg or config(), servicio, HOY, AHORA, ficha_de=ficha_de,
                        cuenta_de=cuenta_de, ya_escribio=ya_escribio, previos=previos,
                        numeros=numeros or {})


r = rev()
comprobar(r.get("clave") == f"suspension:5832:2026-11-05:1:{H}",
          "la clave: servicio, deuda, numero de recordatorio y RESUMEN del movil", str(r))
comprobar(NUMERO not in r["clave"] and "3124558901" not in r["clave"], "el movil no va en la clave")
comprobar(r.get("contexto", {}).get("total") == "$ 170.000",
          "el monto es la SUMA de la cuenta, en pesos", str(r.get("contexto")))
comprobar(r.get("contexto", {}).get("cliente_nombre") == "Beatriz", "el nombre como lo lee un cliente")
comprobar(r.get("contexto", {}).get("enlace_pago") == "https://pagos.ejemplo/x", "con el enlace de pago")
comprobar(r.get("numero") == NUMERO, "al movil de la FICHA del ISP, en forma de WhatsApp")
dos = rev(ficha={**FICHA, "telefono": "3124558901 / 3157654321"},
          ya_escribio=lambda n: n == "573157654321")
comprobar(dos.get("numero") == "573157654321", "con dos moviles, el que ya le escribio a la empresa")
comprobar(rev(ficha={**FICHA, "telefono": "6051234567"}) == {"motivo": "sin_movil"},
          "un fijo no es un destino de WhatsApp")
comprobar(rev(numeros={H: [{"servicio": "9999", "creado_en": AHORA - timedelta(days=40)}]}) ==
          {"motivo": "numero_de_otro_servicio"},
          "un movil que ya recibio la deuda de OTRO servicio no se usa")
comprobar(rev(numeros={H: [{"servicio": "5832", "creado_en": AHORA - timedelta(days=3)}]}) ==
          {"motivo": "numero_reciente"}, "al mismo movil, no dos veces en la semana")
comprobar(rev(numeros={H: [{"servicio": "5832", "creado_en": AHORA - timedelta(days=9)}]}).get("clave"),
          "el mismo movil y el mismo servicio, pasada la semana: si")
comprobar(rev(ficha={**FICHA, "estado": "Activo"}) == {"motivo": "ya_no_suspendido"},
          "si en vivo ya no esta suspendido, no se le escribe")
comprobar(rev(ficha={**FICHA, "estado": "  suspendido "}).get("clave") is not None,
          "el estado se compara sin mayusculas ni espacios")
comprobar(rev(ficha=None) == {"motivo": "no_existe"}, "un servicio que no existe")
comprobar(rev(ficha=RuntimeError("caido")) == {"motivo": "isp_no_contesta"}, "el ISP no contesta")
comprobar(rev(cuenta=RuntimeError("caido")) == {"motivo": "isp_no_contesta"},
          "la cuenta que levanta tambien es el ISP")
comprobar(rev(cuenta={"disponible": False, "motivo": "no se pudieron consultar las facturas"}) ==
          {"motivo": "isp_no_contesta"},
          "las facturas que no contestan NO son 'cuenta no disponible': cortan el lote")
comprobar(rev(cuenta={"disponible": False, "motivo": "hay saldo anterior"}) ==
          {"motivo": "cuenta_no_disponible"}, "una cuenta que no se puede afirmar NO SALE")
comprobar(rev(cuenta={**CUENTA, "facturas_pendientes": 0}) == {"motivo": "sin_deuda"},
          "suspendido sin deuda: no se le cobra nada")
comprobar(rev(cuenta={**CUENTA, "completo": False}) == {"motivo": "cuenta_incompleta"},
          "una cuenta de la primera pagina nada mas no se afirma")
comprobar(rev(cuenta={**CUENTA, "vencimiento_mas_antiguo": None}) == {"motivo": "sin_vencimiento"},
          "sin vencimiento no hay deuda que identificar")
comprobar(rev(cuenta={**CUENTA, "vencimiento_mas_antiguo": "2026-08-01"}) == {"motivo": "mora_vieja"},
          "mas de 90 dias de mora: no se recuerda")
uno = [{"deuda": "2026-11-05", "creado_en": datetime(2026, 11, 20, tzinfo=timezone.utc)}]
comprobar(rev(previos=uno).get("clave") == f"suspension:5832:2026-11-05:2:{H}",
          "el segundo recordatorio por la misma deuda lleva el numero 2")
tres = uno * 3
comprobar(rev(previos=tres) == {"motivo": "tope_de_avisos"}, "tres por la misma deuda: no mas")
otra = [{"deuda": "2026-09-05", "creado_en": datetime(2026, 9, 20, tzinfo=timezone.utc)}] * 3
comprobar(rev(previos=otra).get("clave", "").split(":")[3] == "1",
          "una deuda NUEVA vuelve a empezar la cuenta")
sin_titular = config()
sin_titular.variables_tenant = {"WISPHUB_ID_SERVICIO_INSTALACIONES": "5832"}
comprobar(rev(cfg=sin_titular) == {"motivo": "servicio_sin_titular"},
          "el cliente ficticio de las instalaciones no recibe recordatorios")
sin_link = rev(cuenta={k: v for k, v in CUENTA.items() if k != "link_de_pago"})
comprobar("enlace_pago" not in sin_link["contexto"], "sin enlace cargado, no se inventa uno")

print("\nla frecuencia")
comprobar(susp.reciente([{"deuda": "x", "creado_en": AHORA - timedelta(days=6)}], AHORA, 7),
          "hace 6 dias: todavia no")
comprobar(not susp.reciente([{"deuda": "x", "creado_en": AHORA - timedelta(days=8)}], AHORA, 7),
          "hace 8 dias: ya puede")

# =============================================================================
print("\nel lote")
lecturas: list[str] = []
envios: list[tuple] = []


def movil(s):
    return f"3{int(s):09d}"


def ficha_de(s):
    lecturas.append(s)
    if s == "300":
        return {**FICHA, "estado": "Activo", "telefono": movil(s)}
    return {**FICHA, "telefono": movil(s)}


def avisar_ok(clave, numero, contexto, momento):
    envios.append((clave, numero, contexto["total"]))
    return {"enviado": True, "motivo": None}


def correr(candidatos, previos=None, enviados_hoy=0, memo=None, avisar=avisar_ok, ahora=AHORA,
           cfg=None, ficha=ficha_de, cuenta=lambda s: CUENTA, reloj=None):
    lecturas.clear()
    envios.clear()
    return susp.lote(cfg or config(lote=2), ahora, candidatos=candidatos, previos=previos or {},
                     enviados_hoy=enviados_hoy, memo={} if memo is None else memo,
                     ficha_de=ficha, cuenta_de=cuenta, ya_escribio=lambda n: False,
                     avisar_uno=avisar, reloj=reloj or (lambda: ahora))


r = correr(["100", "200"], ahora=bogota(2026, 12, 6, 10))
comprobar(r.get("motivo") == "todavia_no" and not lecturas,
          "domingo: no lee ni una ficha y dice cuanto falta", str(r))
r = correr(["100", "200"], enviados_hoy=200)
comprobar(r.get("motivo") == "techo_del_dia" and not lecturas, "llego al techo del dia: nada mas", str(r))
r = correr(["100", "200", "300", "400"])
comprobar(r["enviados"] == 2 and r["quedan"], "manda hasta el lote y dice que quedan", str(r))
comprobar([e[0].split(":")[1] for e in envios] == ["100", "200"], "en orden", str(envios))
memo: dict = {}
correr(["100", "200", "300", "400"], memo=memo)
r = correr(["100", "200", "300", "400"], memo=memo)
comprobar(lecturas == ["300", "400"] and r["enviados"] == 1,
          "el lote siguiente NO relee lo ya revisado hoy y sigue con los demas", str(lecturas))
comprobar(memo.get("300") == "ya_no_suspendido", "lo que no corresponde queda anotado con su motivo")
previos = {"100": [{"deuda": "2026-11-05", "creado_en": AHORA - timedelta(days=2)}]}
r = correr(["100", "200"], previos=previos)
comprobar(lecturas == ["200"], "al que se le escribio hace 2 dias ni se le lee la ficha", str(lecturas))
memo = {}
r = correr(["100", "200"], memo=memo, ficha=lambda s: (_ for _ in ()).throw(RuntimeError("caido")))
comprobar(r.get("motivo") == "isp_no_contesta" and r.get("reintentar_en") and r["revisados"] == 1,
          "el ISP caido corta el lote en el primero", str(r))
r = correr(["100", "200"], memo=memo)
comprobar(lecturas == ["200"] and r["enviados"] == 1,
          "el que hizo fallar al ISP queda anotado: no traba la cola del lote siguiente", str(lecturas))
r = correr(["100", "200"], ficha=lambda s: {**FICHA, "telefono": "3124558901"})
comprobar(r["enviados"] == 1 and r["motivos"] == {"numero_de_otro_servicio": 1},
          "dos servicios con el MISMO movil en un lote: sale uno solo", str(r))
pasos = iter([AHORA, AHORA, AHORA + timedelta(seconds=susp.SEGUNDOS_MAXIMOS_DEL_LOTE + 1)] * 3)
r = correr(["100", "200", "400"], cfg=config(lote=5), reloj=lambda: next(pasos))
comprobar(r.get("motivo") == "tiempo_del_lote" and r["enviados"] == 1,
          "un lote lento se corta solo: el motor corre con hilos y gunicorn no lo corta", str(r))
tarde = bogota(2026, 11, 30, 18, 59) + timedelta(seconds=30)
pasos = iter([tarde, tarde, tarde + timedelta(minutes=1)] * 3)
r = correr(["100", "200", "400"], cfg=config(lote=5), ahora=tarde, reloj=lambda: next(pasos))
comprobar(r.get("motivo") == "todavia_no" and r["enviados"] == 1,
          "el lote que empezo a las 18:59:30 no cobra a las 19:00:30: el horario se mira en cada envio",
          str(r))
r = correr(["100", "200"], avisar=lambda *a: {"enviado": False, "motivo": "meta_no_contesta"})
comprobar(r.get("motivo") == "meta_no_contesta" and r["revisados"] == 1, "Meta caido corta el lote")
memo = {}
r = correr(["100", "200"], memo=memo, avisar=lambda *a: {"enviado": False, "motivo": "de_baja"})
comprobar(r["motivos"] == {"de_baja": 2} and memo == {"100": "de_baja", "200": "de_baja"},
          "de baja: no sale, y no se vuelve a mirar hoy", str(r))
r = correr(["100", "200"], avisar=lambda *a: {"enviado": False, "motivo": "todavia_no",
                                              "reintentar_en": 600})
comprobar(r.get("motivo") == "todavia_no" and r.get("reintentar_en") == 600,
          "el horario general de avisos, si es mas corto, tambien espera")
muchos = [str(n) for n in range(100, 140)]
r = correr(muchos, cuenta=lambda s: {**CUENTA, "facturas_pendientes": 0})
comprobar(r["revisados"] == 2 * susp.REVISION_POR_ENVIO and r["quedan"] and r["enviados"] == 0,
          "un lote revisa un maximo de clientes aunque ninguno corresponda", str(r))
comprobar(not any("5832" in json.dumps(v) or "312" in json.dumps(v) for v in r.values()),
          "lo que devuelve son conteos: ni servicios ni telefonos")

# =============================================================================
print("\nno_listo")
comprobar(susp.no_listo(config(), "t", lambda *a: "apagado") == "apagado", "apagado manda primero")
comprobar(susp.no_listo(config(), "t", lambda *a: None) is None, "todo en orden: None")
c = config()
c.aviso_de_suspension = AvisoDeSuspension()
comprobar(susp.no_listo(c, "t", lambda *a: None) == "sin_estados", "sin estados declarados")
c = config()
c.herramientas = []
comprobar(susp.no_listo(c, "t", lambda *a: None) == "sin_estado_de_cuenta", "sin la cuenta no hay monto")
c = config()
c.autenticacion = SimpleNamespace(indicativo_pais="")
comprobar(susp.no_listo(c, "t", lambda *a: None) == "sin_indicativo", "sin indicativo no hay destino")

print("\nel padron y la ficha")
from nucleo.seguimiento import buscar_cliente, importacion_io  # noqa: E402

buscar_cliente._PADRONES["t"] = {"cuando": 1e18, "filas": [
    {"servicio": "20", "estado": "Suspendido"}, {"servicio": "3", "estado": "suspendido"},
    {"servicio": "4", "estado": "Activo"}, {"servicio": "100", "estado": "Suspendido"}]}
cfg_padron = SimpleNamespace(tickets_desde_dexter=SimpleNamespace(padron_vigencia_horas=1e9))
comprobar(buscar_cliente.servicios_en_estado(cfg_padron, "t", ["Suspendido"]) == ["3", "20", "100"],
          "los suspendidos del padron, en orden de servicio")
comprobar(buscar_cliente.servicios_en_estado(cfg_padron, "t", []) == [], "sin estados, nadie")

FILA = {"id_servicio": 5832, "nombre": "BEATRIZ PINZON", "movil_principal": "3124558901",
        "estado": "Suspendido", "cedula": "1"}
importacion_io.ejecutor_http.ejecutar = lambda herr, args, tenant, variables_tenant=None: {"results": [FILA]}
HERR = SimpleNamespace(nombre="consultar_cliente", tipo="http", metodo="GET", solo_lectura=True,
                       filtros_verificados={"id_servicio": "2026-09-10"})
CONF_ISP = SimpleNamespace(herramientas=[HERR], variables_tenant={},
                           autenticacion=SimpleNamespace(campo_identidad="movil_principal"))
comprobar(importacion_io.contacto_del_servicio(CONF_ISP, "t", "5832") ==
          {"nombre": "BEATRIZ PINZON", "telefono": "3124558901"}, "sin pedirlo, no trae el estado")
comprobar(importacion_io.contacto_del_servicio(CONF_ISP, "t", "5832", con_estado=True) ==
          {"nombre": "BEATRIZ PINZON", "telefono": "3124558901", "estado": "Suspendido"},
          "con_estado=True: el estado en vivo, y nada mas")

# =============================================================================
print("\nla ruta /avisos/suspension/lote")
from nucleo.canales import api                                # noqa: E402
from nucleo.herramientas import cuenta as modulo_cuenta       # noqa: E402
from nucleo.persistencia import mensajes_automaticos as registro  # noqa: E402
from nucleo.seguimiento import avisos, mensajes_automaticos   # noqa: E402

CFG_RUTA = config(lote=5)
api._config_de = lambda tenant: CFG_RUTA
api._TOKEN_SERVICIO = None
estado = {"listo": "apagado", "padron": ["100", "200"]}
llamadas: list[str] = []
mensajes_automaticos.listo = lambda config, tenant, evento: estado["listo"]
mensajes_automaticos.en_prueba = lambda config, evento: False
buscar_cliente.servicios_en_estado = lambda config, tenant, estados: (llamadas.append("padron")
                                                                      or estado["padron"])
registro.avisos_de_suspension = lambda tenant, dias: {}
registro.cuantos_desde = lambda tenant, evento, desde: 0
registro.ya_escribio = lambda tenant, numero: False
importacion_io.contacto_del_servicio = lambda config, tenant, s, con_estado=False: (
    llamadas.append(f"ficha:{s}:{con_estado}") or {**FICHA, "telefono": movil(s)})
modulo_cuenta.estado_de_cuenta = lambda herr, args, tenant, variables, catalogo=None, hoy=None: (
    llamadas.append(f"cuenta:{args['id_servicio']}") or CUENTA)
pedidos: list[dict] = []
avisos.avisar = lambda config, tenant, evento, clave, **kw: (
    pedidos.append({"evento": evento, "clave": clave, **kw}) or {"enviado": True, "motivo": None})
susp.segundos_hasta_poder = lambda cfg, zona, ahora: 0
susp._MEMO.clear()
http = api.app.test_client()

r = http.post("/avisos/suspension/lote", json={"tenant": "rapilink"})
comprobar(r.status_code == 200 and r.get_json() == {"no_listo": "apagado"} and not llamadas,
          "apagado: contesta sin leer el padron ni una ficha", str(r.get_json()))
comprobar(http.post("/avisos/suspension/lote", json={}).status_code == 400, "sin tenant: 400")
estado["listo"] = None
r = http.post("/avisos/suspension/lote", json={"tenant": "rapilink"})
d = r.get_json() or {}
comprobar(r.status_code == 200 and d.get("enviados") == 2 and d.get("quedan") is False,
          "encendido: manda a los dos suspendidos", str(d))
comprobar("ficha:100:True" in llamadas, "lee la ficha CON el estado en vivo", str(llamadas))
comprobar([p["clave"].rsplit(":", 1)[0] for p in pedidos] ==
          ["suspension:100:2026-11-05:1", "suspension:200:2026-11-05:1"],
          "cada uno con su clave", str([p["clave"] for p in pedidos]))
p = pedidos[0]
comprobar(p["evento"] == "suspension" and p["caso_id"] is None and p["telefono_crudo"] == "57" + movil("100")
          and p["conversacion_de"]("x") is None,
          "por la puerta comun, al movil de la ficha y NUNCA al de una conversacion", str(p))
comprobar(p["contexto"]["total"] == "$ 170.000", "con el monto de la cuenta")
texto = json.dumps(d)
comprobar(movil("100") not in texto and "170" not in texto and "100" not in texto.replace('"revisados"', ""),
          "la respuesta no lleva telefonos, montos ni servicios", texto)
llamadas.clear()
pedidos.clear()
r = http.post("/avisos/suspension/lote", json={"tenant": "rapilink"})
comprobar(not pedidos and not [x for x in llamadas if x.startswith("ficha")],
          "el segundo pedido del dia no relee a los que ya reviso", str(llamadas))
estado["padron"] = None
susp._MEMO.clear()
r = http.post("/avisos/suspension/lote", json={"tenant": "rapilink"})
comprobar((r.get_json() or {}).get("motivo") == "cargando", "padron armandose: 'cargando' y vuelve")

# =============================================================================
print("\nla pantalla: horario y frecuencia (editor y ruta)")
import copy                                                   # noqa: E402

import yaml                                                   # noqa: E402

from nucleo.config import editor                              # noqa: E402

DOC = yaml.safe_load((RAIZ / "tenants" / "rapilink.config.yaml").read_text(encoding="utf-8"))


def editado(valores):
    doc = copy.deepcopy(DOC)
    editor._mutar_limites_suspension(doc, valores)
    return doc


doc = editado({"cada_dias": 14, "horario_sabado": None, "festivos_pais": ""})
cfg = editor._validar("rapilink", doc)
s = cfg.aviso_de_suspension
comprobar((s.cada_dias, s.horario_sabado, s.festivos_pais) == (14, None, ""),
          "cambia lo pedido: cada 14 dias, sin sabado, sin festivos del pais")
comprobar(s.estados == ["Suspendido"] and s.maximo_avisos == 3 and s.lote == 25,
          "y deja como estaba lo que no se pidio (los estados, el lote)")
for malo, que in (({"cada_dias": 3}, "menos de 7 dias"),
                  ({"horario_semana": {"desde": 19, "hasta": 7}}, "un horario al reves"),
                  ({"festivos_pais": "AR"}, "un pais que no se sabe calcular")):
    try:
        editor._validar("rapilink", editado(malo))
        comprobar(False, f"el esquema rechaza {que}")
    except editor.ErrorEdicion:
        comprobar(True, f"el esquema rechaza {que}")
try:
    editado({"estados": ["Activo"]})
    comprobar(False, "los estados no se cambian desde la pantalla")
except editor.ErrorEdicion:
    comprobar(True, "los estados no se cambian desde la pantalla")

guardados: list[dict] = []
editor.guardar_limites_suspension = lambda tenant, valores: (guardados.append(valores) or cfg)
api.olvidar_config = lambda tenant: None
r = http.put("/mensajes-automaticos/suspension/limites",
             json={"tenant": "rapilink", "cada_dias": 14, "lote": 99, "estados": ["x"]})
comprobar(r.status_code == 200 and guardados == [{"cada_dias": 14}],
          "la ruta solo pasa lo que la pantalla puede cambiar", str(guardados))
comprobar((r.get_json() or {}).get("cada_dias") == 14 and (r.get_json() or {}).get("horario_sabado") is None,
          "y devuelve lo que quedo guardado", str(r.get_json()))
comprobar(http.put("/mensajes-automaticos/suspension/limites", json={"tenant": "rapilink"}).status_code == 400,
          "sin nada que guardar: 400")
comprobar(api._limites_suspension_json(config()) ==
          {"horario_semana": {"desde": 7, "hasta": 19}, "horario_sabado": {"desde": 8, "hasta": 15},
           "festivos_pais": "", "cada_dias": 7, "maximo_avisos": 3, "max_dias_en_mora": 90,
           "maximo_por_dia": 200}, "lo que lee la pantalla al abrir")


print()
if fallos:
    print(f"FALLARON {len(fallos)}:")
    for f in fallos:
        print(f"  - {f}")
    sys.exit(1)
print("todo en orden")
