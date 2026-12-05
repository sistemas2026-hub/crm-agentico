# -*- coding: utf-8 -*-
"""
================================================================================
 EL RESUMEN A PEDIDO, EN LA BASE  --  contra PostgreSQL de verdad
================================================================================
    DBHOST=localhost DBPORT=55435 DBUSER=motor DBPASSWORD=motor \\
        py -3.13 tests/test_resumen_a_pedido_base.py

Construye una base efimera con cli/base_desde_cero.py (la cadena entera por
el ledger, incluida 202612011200_cuando_se_resumio.sql), carga dos empresas y
ejerce los escritores reales de nucleo/persistencia/db.py con RLS, como en
produccion. La ruta y el modelo los prueba tests/test_resumen_a_pedido.py.

Nace del 01/12/2026: el boton que hace o actualiza el resumen, y el pedido
del usuario de «que se guarde registro de cuando fue la ultima que se preparo
resumen».

LO QUE SE PROTEGE
-----------------
  1. reescribir_resumen: el resumen nuevo y la NOTA con el anterior quedan
     juntos o no queda ninguno; si alguien lo cambio mientras tanto no se
     pisa; no cierra la conversacion ni mueve su reloj; un proximo paso vacio
     deja el que habia; sin resumen anterior no hay nota; otra empresa no
     puede tocarlo.
  2. El sello: quien y cuando en los tres escritores -- el boton (persona),
     la escalada y el cierre por inactividad --, y que estos dos no sellan
     cuando el texto no cambio.
  3. La nota con el resumen anterior NO llega al modelo.
  4. Sin la migracion, todo se escribe igual, sin hora: el codigo puede
     llegar antes que las columnas.

Se salta si faltan DBHOST/DBPORT/DBUSER/DBPASSWORD o Docker. Borra su base
al terminar, pase lo que pase.
================================================================================
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))
if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

faltan = [v for v in ("DBHOST", "DBPORT", "DBUSER", "DBPASSWORD") if not os.environ.get(v)]
if faltan:
    print(f"  [saltado] faltan {faltan}")
    raise SystemExit(0)
if not shutil.which("docker"):
    print("  [saltado] hace falta Docker")
    raise SystemExit(0)

import psycopg                                                      # noqa: E402

from base_local import exigir_base_local                           # noqa: E402

exigir_base_local(__file__)

HOST, PUERTO = os.environ["DBHOST"], os.environ["DBPORT"]
USUARIO, CLAVE = os.environ["DBUSER"], os.environ["DBPASSWORD"]
BASE = "resumen_" + uuid.uuid4().hex[:6]
TENANT, OTRA = "resprueba", "resotra"
ANA = "7c9e6679-7425-40de-944b-e07fc1f90ae7"
MIGRACION = RAIZ / "supabase" / "202612011200_cuando_se_resumio.sql"

fallos: list[str] = []


def comprobar(condicion: bool, que: str, detalle: str = "") -> None:
    print(f"  {'[ok]  ' if condicion else '[FALLA]'} {que}"
          + (f"\n          {detalle}" if detalle and not condicion else ""))
    if not condicion:
        fallos.append(que)


def dsn(base: str) -> str:
    return (f"host={HOST} port={PUERTO} dbname={base} user={USUARIO} password={CLAVE} "
            f"sslmode=disable connect_timeout=15")


def q(sentencia, params=None):
    with psycopg.connect(dsn(BASE), autocommit=True) as con:
        cur = con.execute(sentencia, params)
        return cur.fetchall() if cur.description else []


def borrar_base():
    with psycopg.connect(dsn("postgres"), autocommit=True) as con:
        con.execute("select pg_terminate_backend(pid) from pg_stat_activity "
                    "where datname = %s and pid <> pg_backend_pid()", (BASE,))
        con.execute(f'drop database if exists "{BASE}"')


def fila_minima(tabla: str, fijos: dict) -> None:
    """Una fila en una tabla de Django llenando las NOT NULL sin default."""
    cols = q("""select column_name, data_type, character_maximum_length from information_schema.columns
                where table_schema = 'public' and table_name = %s
                  and is_nullable = 'NO' and column_default is null""", (tabla,))
    valores = dict(fijos)
    por_tipo = {"uuid": lambda: str(uuid.uuid4()), "boolean": lambda: False,
                "integer": lambda: 0, "bigint": lambda: 0, "smallint": lambda: 0,
                "jsonb": lambda: "{}", "json": lambda: "{}",
                "timestamp with time zone": lambda: "now", "date": lambda: "2026-01-01"}
    for nombre, tipo, largo in cols:
        if nombre not in valores:
            valor = por_tipo.get(tipo, lambda: "x" + uuid.uuid4().hex[:8])()
            valores[nombre] = valor[:largo] if largo and isinstance(valor, str) else valor
    nombres = list(valores)
    q(f"insert into public.{tabla} ({', '.join(nombres)}) values ({', '.join(['%s'] * len(nombres))})",
      [valores[n] for n in nombres])


print("=" * 74)
print(" EL RESUMEN A PEDIDO, EN LA BASE")
print("=" * 74)

try:
    print(f"\n       -> construyendo {BASE} con cli/base_desde_cero.py", flush=True)
    r = subprocess.run([sys.executable, str(RAIZ / "cli" / "base_desde_cero.py"), "--base", BASE,
                        "--host", HOST, "--puerto", PUERTO, "--usuario", USUARIO],
                       capture_output=True, text=True, timeout=1800,
                       env={**os.environ, "DBHOST": HOST, "DBPORT": PUERTO,
                            "DBUSER": USUARIO, "DBPASSWORD": CLAVE})
    if r.returncode != 0:
        comprobar(False, "base desde cero", (r.stdout + r.stderr)[-1500:])
        raise SystemExit(1)
    comprobar(bool(q("select 1 from asistente.migraciones_aplicadas "
                     "where archivo = %s", (MIGRACION.name,))),
              "la migracion del sello quedo aplicada por el ledger")

    orgs = {}
    for slug in (TENANT, OTRA):
        orgs[slug] = str(uuid.uuid4())
        fila_minima("organization", {"id": orgs[slug], "name": f"Org {slug}"})
        q("insert into asistente.tenant_config (organization_id, slug) values (%s, %s)",
          (orgs[slug], slug))
    org = orgs[TENANT]

    def _ids_inactivas():
        """Lo que ve el barrido de inactividad de la IA, con un plazo corto."""
        from datetime import datetime, timezone

        from nucleo.persistencia import db as _db
        #  Todo lo de esta prueba es de hace tres dias: entra en la cohorte de
        #  lo que ya estaba antes de un corte puesto en este momento.
        return [str(r.get("id")) if isinstance(r, dict) else str(r)
                for r in _db.conversaciones_ia_inactivas(
                    TENANT, 1, corte=datetime.now(timezone.utc), cohorte="backlog",
                    limite=500)]

    os.environ["DBNAME"] = BASE
    from nucleo.persistencia import db                              # noqa: E402

    def conversacion(usuario: str, *, resumen: str = "", paso: str = "",
                     escalada: bool = True) -> str:
        cid = q("""insert into asistente.conversations
                     (organization_id, canal, usuario_externo, resumen,
                      escalada_siguiente_paso, escalada_a_humano, actualizado_en)
                   values (%s, 'whatsapp', %s, nullif(%s, ''), nullif(%s, ''), %s,
                           now() - interval '3 days')
                   returning id::text""", (org, usuario, resumen, paso, escalada))[0][0]
        for i, (rol, texto) in enumerate((("user", "no tengo internet"),
                                          ("assistant", "ya reviso"))):
            q("""insert into asistente.messages (organization_id, conversation_id, rol, contenido,
                                                 origen, creado_en)
                 values (%s, %s, %s, %s, %s, now() - interval '3 days' + make_interval(secs => %s))""",
              (org, cid, rol, texto, "cliente" if rol == "user" else "ia", i))
        return cid

    def fila(cid: str):
        return q("""select coalesce(resumen, ''), coalesce(escalada_siguiente_paso, ''),
                           resumen_en, resumen_por, resumen_origen, estado, actualizado_en
                      from asistente.conversations where id = %s""", (cid,))[0]

    def notas(cid: str):
        return q("""select contenido, autor_nombre, autor_usuario_id::text from asistente.messages
                     where conversation_id = %s and rol = 'nota' order by creado_en""", (cid,))

    # ---------------------------------------------------------------- 1
    print("\n== 1. reescribir el resumen ==")
    c1 = conversacion("573000000001", resumen="viejo", paso="paso viejo")
    antes_fila = fila(c1)
    ok = db.reescribir_resumen(TENANT, c1, resumen="nuevo", siguiente_paso="paso nuevo",
                               antes={"resumen": "viejo", "siguiente_paso": "paso viejo"},
                               autor="Ana", autor_usuario_id=ANA)
    f = fila(c1)
    comprobar(ok and f[0] == "nuevo" and f[1] == "paso nuevo",
              f"queda el resumen nuevo y el paso nuevo ({f[:2]})")
    n = notas(c1)
    comprobar(len(n) == 1 and "«viejo»" in n[0][0] and "«paso viejo»" in n[0][0]
              and n[0][0].startswith("(Ana) Actualizó el resumen")
              and n[0][1] == "Ana" and n[0][2] == ANA,
              f"el anterior quedo como nota firmada por quien toco ({n})")
    comprobar(f[5] == antes_fila[5] and f[6] == antes_fila[6],
              "no cambia el estado ni el reloj de inactividad (actualizado_en)")

    comprobar(f[2] is not None and f[3] == "Ana" and f[4] == "persona",
              f"sella cuando, quien y que fue una persona ({f[2:5]})")

    #  Lo que se leyo al empezar ya no es lo que hay: no se pisa.
    ok = db.reescribir_resumen(TENANT, c1, resumen="otro", siguiente_paso="",
                               antes={"resumen": "viejo", "siguiente_paso": "paso viejo"},
                               autor="Ana", autor_usuario_id=ANA)
    comprobar(not ok and fila(c1)[0] == "nuevo" and len(notas(c1)) == 1,
              "si cambio mientras tanto: False, nada escrito y NINGUNA nota")

    ok = db.reescribir_resumen(TENANT, c1, resumen="tercero", siguiente_paso="",
                               antes={"resumen": "nuevo", "siguiente_paso": "paso nuevo"},
                               autor="Ana", autor_usuario_id=ANA)
    comprobar(ok and fila(c1)[1] == "paso nuevo",
              "un proximo paso vacio deja el que habia")

    c2 = conversacion("573000000002")
    ok = db.reescribir_resumen(TENANT, c2, resumen="primero", siguiente_paso="hacer algo",
                               antes={"resumen": "", "siguiente_paso": ""},
                               autor="Ana", autor_usuario_id=ANA)
    comprobar(ok and fila(c2)[0] == "primero" and notas(c2) == [],
              "sin resumen anterior no hay nota que dejar")

    ok = db.reescribir_resumen(OTRA, c2, resumen="ajeno", siguiente_paso="",
                               antes={"resumen": "primero", "siguiente_paso": "hacer algo"},
                               autor="Ana", autor_usuario_id=ANA)
    comprobar(not ok and fila(c2)[0] == "primero" and notas(c2) == [],
              "otra empresa no puede tocarlo, ni dejarle una nota")

    ok = db.reescribir_resumen(TENANT, c2, resumen="primero", siguiente_paso="",
                               antes={"resumen": "primero", "siguiente_paso": "hacer algo"},
                               autor="Ana", autor_usuario_id=ANA)
    comprobar(ok and notas(c2) == [],
              "si sale el MISMO texto, no deja una nota que diga lo mismo que el actual")

    #  Auditoria 01/12/2026: el proximo paso hace que el barrido de
    #  inactividad la saltee para siempre. En una que no escalo, no va.
    c6 = conversacion("573000000006", escalada=False)
    #  El control: una igual que nadie toco. Si el barrido no la ve a ELLA,
    #  la comprobacion de abajo no mide nada.
    control = conversacion("573000000016", escalada=False)
    ok = db.reescribir_resumen(TENANT, c6, resumen="sin escalar",
                               siguiente_paso="Nada pendiente: el caso quedo resuelto.",
                               antes={"resumen": "", "siguiente_paso": ""},
                               autor="Ana", autor_usuario_id=ANA)
    comprobar(ok and fila(c6)[0] == "sin escalar" and fila(c6)[1] == "",
              "en una conversacion que NO escalo guarda el resumen pero no el proximo paso")
    vistas = _ids_inactivas()
    comprobar(control in vistas, "control: el barrido ve una igual que nadie toco",
              f"vistas={vistas}")
    comprobar(c6 in vistas, "y el barrido de inactividad de la IA la sigue viendo")

    try:
        db.reescribir_resumen(TENANT, c2, resumen="sin autor", siguiente_paso="",
                              antes={"resumen": "primero", "siguiente_paso": "hacer algo"},
                              autor="", autor_usuario_id="")
        comprobar(False, "sin autor no se escribe")
    except db.AutorInvalido:
        comprobar(fila(c2)[0] == "primero", "sin autor no se escribe (AutorInvalido, nada cambio)")

    # ---------------------------------------------------------------- 2
    print("\n== 2. el sello en la escalada y en el cierre ==")
    c3 = conversacion("573000000003")
    db.marcar_escalada(TENANT, c3, "falla_servicio", None, None, resumen="lo de la escalada",
                       siguiente_paso="ir al domicilio")
    f = fila(c3)
    comprobar(f[0] == "lo de la escalada" and f[2] is not None and f[3] is None
              and f[4] == "escalada",
              f"la escalada sella hora y origen, sin persona ({f[2:5]})")
    primera = f[2]
    db.marcar_escalada(TENANT, c3, "falla_servicio", None, None, resumen="lo de la escalada")
    comprobar(fila(c3)[2] == primera,
              "re-escalar con el MISMO texto no lo hace pasar por nuevo")
    db.marcar_escalada(TENANT, c3, "falla_servicio", None, None, resumen="")
    comprobar(fila(c3)[2] == primera and fila(c3)[0] == "lo de la escalada",
              "una escalada sin resumen no borra ni sella nada")

    db.guardar_resumen(TENANT, c3, "lo de la escalada")
    f = fila(c3)
    comprobar(f[4] == "escalada" and f[2] == primera and f[5] == "cerrada",
              "cerrar reusando el mismo texto cierra, pero no lo sella como nuevo")
    c4 = conversacion("573000000004", resumen="de antes")
    db.guardar_resumen(TENANT, c4, "lo del cierre")
    f = fila(c4)
    comprobar(f[0] == "lo del cierre" and f[4] == "inactividad" and f[2] is not None,
              f"cerrar con un resumen nuevo lo sella como del cierre ({f[2:5]})")

    #  Auditoria 01/12/2026: al cerrar se reusaba el resumen aunque el
    #  cliente hubiera seguido escribiendo, y es lo que el modelo recibe si
    #  vuelve. Con la hora se sabe si cuenta todo.
    c7 = conversacion("573000000007")
    q("update asistente.conversations set resumen = 'de las 10', estado = 'abierta', "
      #  Los mensajes son de hace 3 dias: el resumen, de ANTES (4 dias).
      "resumen_en = now() - interval '4 days', resumen_origen = 'persona', "
      "actualizado_en = now() - interval '3 days' where id = %s", (c7,))
    v = db.conversacion_vencida(TENANT, "whatsapp", "573000000007", 24)
    comprobar(v and v["resumen_previo"] == "de las 10" and v["resumen_vigente"] is False,
              f"con mensajes despues del resumen, no esta vigente ({v and v.get('resumen_vigente')})")
    q("update asistente.conversations set resumen_en = now() where id = %s", (c7,))
    v = db.conversacion_vencida(TENANT, "whatsapp", "573000000007", 24)
    comprobar(v and v["resumen_vigente"] is True,
              "escrito despues del ultimo mensaje, si esta vigente")
    q("update asistente.conversations set resumen_en = null where id = %s", (c7,))
    v = db.conversacion_vencida(TENANT, "whatsapp", "573000000007", 24)
    comprobar(v and v["resumen_vigente"] is True,
              "sin hora (anterior a la migracion) se sigue reusando, como antes")

    s = db.cuando_se_resumio(TENANT, c1)
    comprobar(s["resumen_por"] == "Ana" and s["resumen_origen"] == "persona"
              and s["resumen_en"] is not None, f"cuando_se_resumio lo devuelve ({s})")
    s = db.cuando_se_resumio(TENANT, str(uuid.uuid4()))
    comprobar(s == {"resumen_en": None, "resumen_por": None, "resumen_origen": None},
              "de una que no existe, todo None")
    s = db.cuando_se_resumio(OTRA, c1)
    comprobar(s["resumen_en"] is None, "otra empresa no ve cuando se resumio")

    # ---------------------------------------------------------------- 3
    print("\n== 3. la nota con el resumen anterior no llega al modelo ==")
    historial = db.historial_para_el_modelo(TENANT, c1, 60)
    comprobar(historial and not any("Actualizó el resumen" in (m.get("content") or "")
                                    for m in historial),
              "historial_para_el_modelo no trae la nota")

    # ---------------------------------------------------------------- 4
    print("\n== 4. sin la migracion, se escribe igual sin hora ==")
    q("""alter table asistente.conversations
           drop constraint if exists conversations_resumen_origen_check,
           drop column resumen_en, drop column resumen_por, drop column resumen_origen""")
    db._COLUMNAS_DEL_RESUMEN.clear()
    db._SIN_COLUMNAS_DESDE.clear()
    c5 = q("""insert into asistente.conversations (organization_id, canal, usuario_externo)
              values (%s, 'whatsapp', '573000000005') returning id::text""", (org,))[0][0]
    db.marcar_escalada(TENANT, c5, "falla_servicio", None, None, resumen="sin columnas")
    ok = db.reescribir_resumen(TENANT, c5, resumen="otra vez", siguiente_paso="x",
                               antes={"resumen": "sin columnas", "siguiente_paso": ""},
                               autor="Ana", autor_usuario_id=ANA)
    db.guardar_resumen(TENANT, c5, "al cerrar")
    comprobar(ok and q("select resumen from asistente.conversations where id = %s", (c5,))[0][0]
              == "al cerrar",
              "los tres escritores andan sin las columnas")
    comprobar(db.cuando_se_resumio(TENANT, c5)
              == {"resumen_en": None, "resumen_por": None, "resumen_origen": None},
              "y cuando_se_resumio dice que no sabe, sin lanzar")
    q(MIGRACION.read_text(encoding="utf-8"))
    #  El «no» se recuerda un minuto para no preguntar en cada sondeo; la
    #  prueba no espera el minuto.
    db._SIN_COLUMNAS_DESDE.clear()
    comprobar(db.cuando_se_resumio(TENANT, c1)["resumen_en"] is None,
              "aplicada despues, las filas viejas quedan sin hora: no se inventa")
    db.marcar_escalada(TENANT, c5, "falla_servicio", None, None, resumen="ya con columnas")
    comprobar(db.cuando_se_resumio(TENANT, c5)["resumen_origen"] == "escalada",
              "y el motor la nota sin reiniciarse")
finally:
    try:
        borrar_base()
        print(f"\n       -> {BASE} borrada")
    except Exception as e:
        print(f"\n  [aviso] no se pudo borrar {BASE}: {type(e).__name__}: {e}")

if fallos:
    print(f"\n[FALLA] {len(fallos)} caso(s):")
    for f in fallos:
        print(f"  - {f}")
    sys.exit(1)
print("\n[OK] El resumen a pedido se sostiene contra PostgreSQL.")
