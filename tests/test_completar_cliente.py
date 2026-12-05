# -*- coding: utf-8 -*-
"""El costo de instalacion y el serial, en el cliente recien activado (26/11/2026).

LO QUE ESTE ARCHIVO DEFIENDE

* **Una vez, por la puerta humana de quien aprobo, y solo si ya es CLIENTE con
  ese numero y de ESTE contrato.** Si no esta, no es suyo, o la lectura falla:
  CERO escrituras.
* **Lo que confirma es la lectura**: escrito y leido igual → completado; si
  no se lee, «en curso», nunca «hecho».
* **Si ya tiene esos valores, no escribe.** Sin costo ni serial, no hay nada
  que hacer.
* **El interruptor, pegado a la escritura.**
* **Solo esos dos valores**, con el nombre del proveedor que dice la
  configuracion; un costo que no es numero no viaja.
* **La ruta**: contrato angosto y origen del motor.

    python tests/test_completar_cliente.py
"""
from __future__ import annotations

import contextlib
import os
import sys
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

os.environ["MOTOR_SERVICE_TOKEN"] = ""
RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from nucleo.config import schema                                   # noqa: E402
from nucleo.herramientas import http as ejecutor_http              # noqa: E402
from nucleo.persistencia import db as persistencia                 # noqa: E402
from nucleo.seguimiento import alta_de_cliente as alta             # noqa: E402
from nucleo.seguridad import frontera, interruptor                 # noqa: E402

TENANT = "tenant-de-prueba"
ORIGEN = "completar_cliente:c-1:1"
IP = "172.16.9.37"
_fallos: list[str] = []


def afirmar(condicion: bool, que: str) -> None:
    print(("  OK   " if condicion else "  FALLA ") + que)
    if not condicion:
        _fallos.append(que)


def seccion(titulo: str) -> None:
    print("\n" + titulo)
    print("-" * len(titulo))


PARAMETROS = schema.ParametrosDeAlta(
    zona="id_zona",
    campos={"nombre_en_router": "usuario_rb", "ip": "ip", "plan": "plan_internet",
            "nombre": "nombre", "apellido": "apellidos", "documento": "cedula"})


class HerrCrear:
    nombre = "crear_cliente"
    crea_cliente = True
    parametros_de_alta = PARAMETROS


class HerrBuscar:
    nombre = "buscar_cliente"
    busca_cliente_por_ip = True
    argumentos_fijos: dict = {}
    parametros_de_busqueda_por_ip = schema.ParametrosDeBusquedaPorIp(
        ip="ip", campo_id="id_servicio", campo_nombre_en_router="servicio",
        campo_documento="cedula")


class HerrCompletar:
    nombre = "completar_cliente"
    completa_cliente_activado = True
    solo_lectura = False
    argumentos_fijos: dict = {}
    parametros_de_completar = schema.ParametrosDeCompletar(
        campo_servicio="id_servicio",
        campos={"costo_instalacion": "costo_instalacion", "serial_onu": "sn_onu"})


class Config:
    variables_tenant: dict = {}
    pools_de_ip: list = []

    def __init__(self, herramientas=None):
        self.herramientas = herramientas if herramientas is not None else [
            HerrCrear(), HerrBuscar(), HerrCompletar()]


DATOS = {"zona": 20049, "ip": IP, "plan": "PLAN FAMILIA",
         "cliente": {"nombre": "LAURA MARCELA", "apellido": "PINEDA ORTEGA",
                     "documento": "1234500001"}}
NOMBRE = alta.leer_datos(DATOS, PARAMETROS)[0]["nombre_en_router"]


class Veredicto:
    def __init__(self, permitido=True):
        self.permitido, self.estado, self.motivo = permitido, "activo" if permitido else "detenido", ""


class Registro:
    def __init__(self):
        self.filas: dict = {}

    def reclamar(self, tenant, clave, herramienta, argumentos_hash, origen, segundos_vencida,
                 reintentar_fallida=False):
        fila = self.filas.get(clave)
        if fila is None:
            self.filas[clave] = {"estado": "ejecutando", "respuesta": None, "huella": argumentos_hash}
            return {"decision": "ejecutar", "fila": self.filas[clave]}
        if fila["estado"] == "exitosa":
            return {"decision": "repetida", "fila": fila}
        return {"decision": "fallida" if fila["estado"] == "fallida" else "en_curso", "fila": fila}

    def finalizar(self, tenant, clave, estado, respuesta=None, error=None):
        self.filas.setdefault(clave, {})["estado"] = estado


class Proveedor:
    def __init__(self, clientes=None, aplica=True, rompe=False):
        self.clientes = clientes if clientes is not None else [
            {"id_servicio": 8039, "ip": IP, "servicio": NOMBRE, "cedula": "1234500001",
             "costo_instalacion": "0.00", "sn_onu": ""}]
        self.aplica, self.rompe = aplica, rompe
        self.escrituras: list[tuple[dict, object]] = []

    def ejecutar(self, herramienta, argumentos, tenant, variables_tenant=None):
        if herramienta.nombre == "buscar_cliente":
            if self.rompe:
                raise RuntimeError("no contesto")
            return {"results": [dict(c) for c in self.clientes if c["ip"] == argumentos["ip"]]}
        if herramienta.nombre == "completar_cliente":
            self.escrituras.append((dict(argumentos), frontera.permiso_vigente()))
            if self.aplica:
                for c in self.clientes:
                    if str(c["id_servicio"]) == str(argumentos["id_servicio"]):
                        c.update({k: v for k, v in argumentos.items() if k != "id_servicio"})
            return {"ok": True}
        raise AssertionError(herramienta.nombre)


@contextlib.contextmanager
def escenario(registro, proveedor, permitido=True):
    viejos = (persistencia.reclamar_operacion_externa, persistencia.finalizar_operacion_externa,
              interruptor.veredicto, interruptor.anotar_bloqueo, ejecutor_http.ejecutar)
    persistencia.reclamar_operacion_externa = registro.reclamar
    persistencia.finalizar_operacion_externa = registro.finalizar
    interruptor.veredicto = lambda t: Veredicto(permitido)
    interruptor.anotar_bloqueo = lambda *a, **k: None
    ejecutor_http.ejecutar = proveedor.ejecutar
    try:
        yield
    finally:
        (persistencia.reclamar_operacion_externa, persistencia.finalizar_operacion_externa,
         interruptor.veredicto, interruptor.anotar_bloqueo, ejecutor_http.ejecutar) = viejos


def completar(valores=None, config=None, id_servicio=8039, origen=ORIGEN):
    with redirect_stdout(StringIO()):
        return alta.completar(config or Config(), TENANT, actor="Encargada Rosa", origen=origen,
                              datos=DATOS, id_servicio=id_servicio,
                              valores=valores if valores is not None else
                              {"costo_instalacion": 50000, "serial_onu": "zte-c1a2b3c4"})


# --------------------------------------------------------------------------- #
seccion("1. una vez, por la puerta humana, y se confirma leyendo")
reg, prov = Registro(), Proveedor()
with escenario(reg, prov):
    r = completar()
    afirmar(r.estado == alta.COMPLETADO, f"completado ({r.estado})")
    args, permiso = prov.escrituras[0]
    afirmar(args == {"id_servicio": "8039", "costo_instalacion": "50000.00", "sn_onu": "ZTE-C1A2B3C4"},
            f"viajan solo esos dos, con el nombre del proveedor ({args})")
    afirmar(permiso is not None and permiso.clase == "humana" and permiso.actor == "Encargada Rosa",
            "sale con el permiso HUMANO de quien aprobo")
    r2 = completar()
    afirmar(r2.estado == alta.YA_ESTABA and len(prov.escrituras) == 1,
            "otra vez: ya tiene los valores, NO vuelve a escribir")

# --------------------------------------------------------------------------- #
seccion("2. sin cliente suyo, o sin poder leer: CERO escrituras")
for que, prov, kw, esperado in (
        ("otro numero", Proveedor(), dict(id_servicio=9999), alta.NO_ENCONTRADA),
        ("otro cliente en esa IP", Proveedor(clientes=[
            {"id_servicio": 8039, "ip": IP, "servicio": "OTRA PERSONA", "cedula": "999"}]), {},
         alta.NO_ENCONTRADA),
        ("la lectura falla", Proveedor(rompe=True), {}, alta.NO_SE_PUDO_COMPROBAR)):
    with escenario(Registro(), prov):
        r = completar(**kw)
    afirmar(r.estado == esperado and prov.escrituras == [], f"{que}: {esperado}, sin escribir")

# --------------------------------------------------------------------------- #
seccion("3. lo que confirma es la lectura; el interruptor; los datos")
prov = Proveedor(aplica=False)
with escenario(Registro(), prov):
    r = completar()
afirmar(r.estado == alta.EN_CURSO and len(prov.escrituras) == 1,
        "escribio y no se lee: en curso, nunca «completado»")
prov = Proveedor()
with escenario(Registro(), prov, permitido=False):
    r = completar()
afirmar(r.estado == alta.BLOQUEADO and prov.escrituras == [], "interruptor detenido: no sale")
prov = Proveedor()
with escenario(Registro(), prov):
    r = completar(valores={})
afirmar(r.estado == alta.NADA_QUE_COMPLETAR and prov.escrituras == [], "sin costo ni serial: nada")
with escenario(Registro(), prov):
    r = completar(valores={"costo_instalacion": "cincuenta"})
afirmar(r.estado == alta.DATOS_INVALIDOS and prov.escrituras == [], "un costo que no es numero no viaja")
prov = Proveedor()
with escenario(Registro(), prov):
    r = completar(valores={"serial_onu": "zte-c1a2b3c4"})
afirmar(r.estado == alta.COMPLETADO and "costo_instalacion" not in prov.escrituras[0][0],
        "solo el serial: el costo no viaja")
with escenario(Registro(), Proveedor()):
    r = completar(config=Config([HerrCrear(), HerrBuscar()]))
afirmar(r.estado == alta.SIN_HERRAMIENTA, "sin la herramienta: sin_herramienta")

# --------------------------------------------------------------------------- #
seccion("4. el esquema y la ruta")
try:
    schema.ParametrosDeCompletar(campo_servicio="id_servicio", campos={"plan": "plan_internet"})
    afirmar(False, "no carga: completar otro campo que costo y serial")
except Exception:                                        # noqa: BLE001
    afirmar(True, "no carga: completar otro campo que costo y serial")

from nucleo.canales import api                                       # noqa: E402

cliente = api.app.test_client()
vistos: list = []
viejos = (api._config_de, alta.completar)
api._config_de = lambda t: object()
alta.completar = lambda config, tenant, **kw: vistos.append(kw) or alta.ResultadoAlta(alta.COMPLETADO)
try:
    base = "/interno/contrato/c-9/completar-cliente?tenant=t"
    cuerpo = {"actor": "Encargada Rosa", "datos": DATOS, "intento": 1, "id_servicio": 8039,
              "valores": {"costo_instalacion": 50000, "serial_onu": "X1"}}
    r = cliente.post(base, json=cuerpo)
    afirmar(r.status_code == 200 and vistos[-1]["origen"] == "completar_cliente:c-9:1",
            "200, y el origen lo arma el motor")
    r = cliente.post(base, json={**cuerpo, "valores": {"plan": "OTRO"}})
    afirmar(r.status_code == 400, "otro valor que costo y serial: 400")
    r = cliente.post(base, json={**cuerpo, "actor": ""})
    afirmar(r.status_code == 400, "sin actor: 400")
finally:
    api._config_de, alta.completar = viejos

# --------------------------------------------------------------------------- #
seccion("5. el precinto del cliente y la marca de la caja (27/11/2026)")


class HerrCompletarCaja(HerrCompletar):
    parametros_de_completar = schema.ParametrosDeCompletar(
        campo_servicio="id_servicio",
        campos={"serial_onu": "sn_onu", "precinto_del_cliente": "usuario_cpe",
                "marca_de_la_caja": "password_cpe"},
        texto_caja_sin_marca="CAJA NO MARCADA")


class HerrCompletarSinTexto(HerrCompletar):
    parametros_de_completar = schema.ParametrosDeCompletar(
        campo_servicio="id_servicio",
        campos={"precinto_del_cliente": "usuario_cpe", "marca_de_la_caja": "password_cpe"})


class ProveedorMayusculas(Proveedor):
    """Devuelve la clave de la contrasena en MAYUSCULAS al leer (como la
    respuesta del PUT de WispHub)."""
    def ejecutar(self, herramienta, argumentos, tenant, variables_tenant=None):
        r = super().ejecutar(herramienta, argumentos, tenant, variables_tenant)
        if herramienta.nombre == "buscar_cliente":
            for f in r["results"]:
                if "password_cpe" in f:
                    f["PASSWORD_CPE"] = f.pop("password_cpe")
        return r


def _cliente_8039():
    return [{"id_servicio": 8039, "ip": IP, "servicio": NOMBRE, "cedula": "1234500001",
             "sn_onu": "", "usuario_cpe": "", "password_cpe": ""}]


reg, prov = Registro(), Proveedor(clientes=_cliente_8039())
with escenario(reg, prov):
    r = completar(config=Config([HerrCrear(), HerrBuscar(), HerrCompletarCaja()]),
                  valores={"serial_onu": "zte-c1a2b3c4", "precinto_del_cliente": " 9308 ",
                           "marca_de_la_caja": "  CTO 3   VILLA  VALENTINA "})
afirmar(r.estado == alta.COMPLETADO, f"precinto y caja: completado ({r.estado} {r.motivo})")
args = prov.escrituras[-1][0] if prov.escrituras else {}
afirmar(args.get("usuario_cpe") == "9308" and args.get("password_cpe") == "CTO 3 VILLA VALENTINA",
        f"el precinto va a su campo y la marca a la suya, sin espacios de mas: {args}")

reg, prov = Registro(), Proveedor(clientes=_cliente_8039())
with escenario(reg, prov):
    r = completar(config=Config([HerrCrear(), HerrBuscar(), HerrCompletarCaja()]),
                  valores={"precinto_del_cliente": "9308", "marca_de_la_caja": "CTO 3",
                           "caja_sin_marca": True})
args = prov.escrituras[-1][0] if prov.escrituras else {}
afirmar(r.estado == alta.COMPLETADO and args.get("password_cpe") == "CAJA NO MARCADA",
        f"caja SIN marca: va el texto de la empresa, aunque haya marca escrita: {args}")

reg, prov = Registro(), Proveedor(clientes=_cliente_8039())
with escenario(reg, prov):
    r = completar(config=Config([HerrCrear(), HerrBuscar(), HerrCompletarSinTexto()]),
                  valores={"caja_sin_marca": True})
afirmar(r.estado == alta.NADA_QUE_COMPLETAR and not prov.escrituras,
        f"sin texto declarado para la caja sin marca: no se escribe nada ({r.estado})")

reg, prov = Registro(), ProveedorMayusculas(clientes=_cliente_8039())
with escenario(reg, prov):
    r = completar(config=Config([HerrCrear(), HerrBuscar(), HerrCompletarCaja()]),
                  valores={"marca_de_la_caja": "CTO 3 VILLA VALENTINA"})
afirmar(r.estado == alta.COMPLETADO,
        f"la lectura con la clave en MAYUSCULAS igual confirma ({r.estado} {r.motivo})")

for malo in ({"campos": {"precinto_del_cliente": "usuario_cpe"}, "texto_caja_sin_marca": "X"},
             {"campos": {"color": "x"}}):
    try:
        schema.ParametrosDeCompletar(campo_servicio="id_servicio", **malo)
        afirmar(False, f"no carga: {malo}")
    except Exception:                                    # noqa: BLE001
        afirmar(True, f"no carga: {malo}")

viejos = (api._config_de, alta.completar)
api._config_de = lambda t: object()
alta.completar = lambda config, tenant, **kw: vistos.append(kw) or alta.ResultadoAlta(alta.COMPLETADO)
try:
    base = "/interno/contrato/c-9/completar-cliente?tenant=t"
    cuerpo = {"actor": "Encargada Rosa", "datos": DATOS, "intento": 1, "id_servicio": 8039,
              "valores": {"serial_onu": "X1", "precinto_del_cliente": "9308",
                          "marca_de_la_caja": "CTO 3", "caja_sin_marca": False}}
    r = cliente.post(base, json=cuerpo)
    afirmar(r.status_code == 200 and vistos[-1]["valores"]["precinto_del_cliente"] == "9308",
            "la ruta acepta el precinto, la marca y si la caja no tiene marca")
    r = cliente.post(base, json={**cuerpo, "valores": {"caja_sin_marca": "si"}})
    afirmar(r.status_code == 400, "un si que no es si: 400")
    r = cliente.post(base, json={**cuerpo, "valores": {"marca_de_la_caja": "x" * 300}})
    afirmar(r.status_code == 400, "un texto largo: 400")
finally:
    api._config_de, alta.completar = viejos

# --------------------------------------------------------------------------- #
seccion("6. el tecnico de la ficha (28/11/2026)")
#  Medido ese dia en WispHub (servicio de prueba): se escribe {"id": N}, se lee
#  {"id", "nombre"}, y un id que NO existe da 200 y se descarta en silencio.
#  El proveedor falso hace eso mismo.

PERSONAL = [{"id": 1428053, "nombre": "Mario Vasquez", "username": "mario", "email": "m@x.co"},
            {"id": 1425058, "nombre": "TOMAS ENRIQUE MORENO", "username": "t", "email": "t@x.co"}]


class HerrPersonal:
    nombre = "listar_personal"
    lista_personal = True
    solo_lectura = True
    argumentos_fijos = {"limit": 300}
    personal = None


class HerrCompletarTecnico(HerrCompletar):
    parametros_de_completar = schema.ParametrosDeCompletar(
        campo_servicio="id_servicio",
        campos={"serial_onu": "sn_onu", "tecnico": "tecnico"}, por_referencia=["tecnico"])


class ProveedorConPersonal(Proveedor):
    def __init__(self, *a, personal_roto=False, **k):
        super().__init__(*a, **k)
        self.personal_roto, self.lecturas_de_personal = personal_roto, []

    def ejecutar(self, herramienta, argumentos, tenant, variables_tenant=None):
        if herramienta.nombre == "listar_personal":
            self.lecturas_de_personal.append(dict(argumentos))
            if self.personal_roto:
                raise RuntimeError("no contesto")
            return {"count": len(PERSONAL), "results": [dict(p) for p in PERSONAL]}
        if herramienta.nombre == "completar_cliente" and "tecnico" in argumentos:
            self.escrituras.append((dict(argumentos), frontera.permiso_vigente()))
            pedido = argumentos["tecnico"]
            existe = next((p for p in PERSONAL if p["id"] == (pedido or {}).get("id")), None)
            for c in self.clientes:
                if str(c["id_servicio"]) == str(argumentos["id_servicio"]):
                    c.update({k: v for k, v in argumentos.items()
                              if k not in ("id_servicio", "tecnico")})
                    if existe:                     # el que no existe: 200 y nada
                        c["tecnico"] = {"id": existe["id"], "nombre": existe["nombre"]}
            return {"ok": True}
        return super().ejecutar(herramienta, argumentos, tenant, variables_tenant)


def _cliente_con_tecnico(tecnico_id=1425058):
    return [{"id_servicio": 8039, "ip": IP, "servicio": NOMBRE, "cedula": "1234500001",
             "sn_onu": "", "tecnico": {"id": tecnico_id, "nombre": "ALGUIEN"}}]


CON_PERSONAL = [HerrCrear(), HerrBuscar(), HerrCompletarTecnico(), HerrPersonal()]

prov = ProveedorConPersonal(clientes=_cliente_con_tecnico())
with escenario(Registro(), prov):
    r = completar(config=Config(CON_PERSONAL),
                  valores={"serial_onu": "zte-c1a2b3c4", "tecnico": 1428053})
args, permiso = prov.escrituras[-1] if prov.escrituras else ({}, None)
afirmar(r.estado == alta.COMPLETADO and not r.avisos,
        f"con un tecnico del personal: completado ({r.estado} {r.motivo} {r.avisos})")
afirmar(args.get("tecnico") == {"id": 1428053} and args.get("sn_onu") == "ZTE-C1A2B3C4",
        f"el tecnico viaja POR REFERENCIA, junto con el serial: {args}")
afirmar(permiso is not None and permiso.clase == "humana", "sale por la puerta humana")
afirmar(prov.lecturas_de_personal == [{"limit": 300}],
        f"antes de escribir lee el personal, con sus argumentos fijos ({prov.lecturas_de_personal})")

prov = ProveedorConPersonal(clientes=_cliente_con_tecnico(1428053))
with escenario(Registro(), prov):
    r = completar(config=Config(CON_PERSONAL), valores={"tecnico": "1428053"})
afirmar(r.estado == alta.YA_ESTABA and not prov.escrituras,
        f"la ficha ya tiene ese tecnico: no escribe ({r.estado})")

prov = ProveedorConPersonal(clientes=_cliente_con_tecnico())
with escenario(Registro(), prov):
    r = completar(config=Config(CON_PERSONAL),
                  valores={"serial_onu": "zte-c1a2b3c4", "tecnico": 999999999})
args = prov.escrituras[-1][0] if prov.escrituras else {}
afirmar(r.estado == alta.COMPLETADO and "tecnico" not in args and args.get("sn_onu"),
        f"un tecnico que ya no esta en el personal NO viaja; el serial si ({r.estado} {args})")
afirmar(any("Sin el técnico" in a for a in r.avisos), f"y lo avisa: {r.avisos}")

prov = ProveedorConPersonal(clientes=_cliente_con_tecnico())
with escenario(Registro(), prov):
    r = completar(config=Config(CON_PERSONAL), valores={"tecnico": 999999999})
afirmar(r.estado == alta.NADA_QUE_COMPLETAR and not prov.escrituras and r.avisos,
        f"si era lo unico: nada que completar, sin escribir y con el aviso ({r.estado})")

prov = ProveedorConPersonal(clientes=_cliente_con_tecnico(), personal_roto=True)
with escenario(Registro(), prov):
    r = completar(config=Config(CON_PERSONAL),
                  valores={"serial_onu": "zte-c1a2b3c4", "tecnico": 1428053})
afirmar(r.estado == alta.NO_SE_PUDO_COMPROBAR and not prov.escrituras,
        f"sin poder leer el personal: no se pudo comprobar, CERO escrituras ({r.estado})")

prov = ProveedorConPersonal(clientes=_cliente_con_tecnico())
with escenario(Registro(), prov):
    r = completar(config=Config([HerrCrear(), HerrBuscar(), HerrCompletarTecnico()]),
                  valores={"serial_onu": "zte-c1a2b3c4", "tecnico": 1428053})
args = prov.escrituras[-1][0] if prov.escrituras else {}
afirmar(r.estado == alta.COMPLETADO and "tecnico" not in args
        and any("no tiene conectada" in a for a in r.avisos),
        f"sin la lista del personal: el tecnico no viaja y se avisa ({r.estado} {r.avisos})")

with escenario(Registro(), ProveedorConPersonal(clientes=_cliente_con_tecnico())):
    r = completar(config=Config(CON_PERSONAL), valores={"tecnico": "mario"})
afirmar(r.estado == alta.DATOS_INVALIDOS, f"un tecnico que no es un numero: datos invalidos ({r.estado})")

prov = ProveedorConPersonal()
with escenario(Registro(), prov), redirect_stdout(StringIO()):
    lista = alta.personal_del_proveedor(Config(CON_PERSONAL), TENANT)
afirmar(lista == {"disponible": True, "error": "", "personal": [
    {"id": "1428053", "nombre": "Mario Vasquez"}, {"id": "1425058", "nombre": "TOMAS ENRIQUE MORENO"}]},
    f"el personal: solo id y nombre, por nombre, SIN correo ni usuario ({lista})")
with escenario(Registro(), ProveedorConPersonal(personal_roto=True)), redirect_stdout(StringIO()):
    lista = alta.personal_del_proveedor(Config(CON_PERSONAL), TENANT)
afirmar(lista["disponible"] and lista["error"] and lista["personal"] == [],
        f"la lectura falla: lo dice, sin lista ({lista})")
lista = alta.personal_del_proveedor(Config([HerrCrear(), HerrBuscar()]), TENANT)
afirmar(lista == {"disponible": False, "personal": [], "error": ""}, "sin la herramienta: no disponible")

for que, kw in (("por_referencia de un dato que no esta en campos",
                 dict(campos={"serial_onu": "sn_onu"}, por_referencia=["tecnico"])),):
    try:
        schema.ParametrosDeCompletar(campo_servicio="id_servicio", **kw)
        afirmar(False, f"no carga: {que}")
    except Exception:                                    # noqa: BLE001
        afirmar(True, f"no carga: {que}")
_base_herr = dict(nombre="listar_personal", tipo="http", descripcion="x",
                  roles_permitidos=["administracion"], base_url="https://x.test",
                  endpoint="/api/staff/", metodo="GET", lista_personal=True)
for que, kw in (("lista el personal y no es de solo lectura", dict(solo_lectura=False)),
                ("lista el personal y es invocable por un servicio",
                 dict(solo_lectura=True, invocable_por_servicio=True)),
                ("dice como leer el personal sin listarlo",
                 dict(solo_lectura=True, lista_personal=False,
                      personal={"campo_id": "id", "campo_nombre": "nombre"}))):
    try:
        schema.Herramienta(**{**_base_herr, **kw})
        afirmar(False, f"no carga: {que}")
    except Exception:                                    # noqa: BLE001
        afirmar(True, f"no carga: {que}")
try:
    schema.Herramienta(**{**_base_herr, "solo_lectura": True})
    afirmar(True, "carga: la lectura del personal bien declarada")
except Exception as e:                                   # noqa: BLE001
    afirmar(False, f"carga: la lectura del personal bien declarada ({type(e).__name__}: {e})")

viejos = (api._config_de, alta.completar, alta.personal_del_proveedor)
api._config_de = lambda t: object()
alta.completar = lambda config, tenant, **kw: vistos.append(kw) or alta.ResultadoAlta(alta.COMPLETADO)
alta.personal_del_proveedor = lambda config, tenant: {"disponible": True, "error": "",
                                                       "personal": [{"id": "1", "nombre": "A"}]}
try:
    base = "/interno/contrato/c-9/completar-cliente?tenant=t"
    cuerpo = {"actor": "Encargada Rosa", "datos": DATOS, "intento": 1, "id_servicio": 8039,
              "valores": {"serial_onu": "X1", "tecnico": 1428053}}
    r = cliente.post(base, json=cuerpo)
    afirmar(r.status_code == 200 and vistos[-1]["valores"]["tecnico"] == 1428053,
            "la ruta acepta el tecnico")
    for malo in ("mario", True, -3, "1" * 30):
        r = cliente.post(base, json={**cuerpo, "valores": {"tecnico": malo}})
        afirmar(r.status_code == 400, f"un tecnico {malo!r}: 400")
    r = cliente.get("/configuracion/personal-del-proveedor?tenant=t")
    afirmar(r.status_code == 200 and r.get_json()["personal"] == [{"id": "1", "nombre": "A"}],
            "la ruta del personal devuelve la lista")
    r = cliente.get("/configuracion/personal-del-proveedor")
    afirmar(r.status_code == 400, "sin tenant: 400")
finally:
    api._config_de, alta.completar, alta.personal_del_proveedor = viejos

print()
if _fallos:
    print(f"FALLARON {len(_fallos)}:")
    for f in _fallos:
        print("  -", f)
    sys.exit(1)
print("TODO OK")
