# -*- coding: utf-8 -*-
"""
================================================================================
 PERSISTENCIA  --  Postgres (Supabase), esquema asistente.*
================================================================================

Por que existe
--------------
Nada se guardaba en ningun lado: nucleo/canales/api.py mantenia sesion e
historial solo en memoria del proceso, perdidos en cada reinicio. Sin
persistencia no hay forma de saber "cuando fue el ultimo contacto con este
lead", que es el prerrequisito de cualquier agente proactivo (seguimiento
de ventas, recordatorios).

De SQLite a Postgres
--------------------
La version anterior escribia en un SQLite local y lo justificaba asi: "las
credenciales de Supabase en .env no son reales... DATABASE_URL tiene el
placeholder 'your-tenant-id' sin rellenar". Ese impedimento ya no existe --
el proyecto tiene su Supabase propio, con el esquema aplicado y el CRM en la
misma base-- asi que esto pasa a escribir donde siempre debio.

Las tablas de SQLite se habian escrito replicando a proposito las columnas
de asistente.conversations/messages, asi que la migracion fue de dialecto,
no de modelo. Dos diferencias reales:

  - El tenant deja de ser texto ('rapilink') y pasa a ser organization_id,
    un uuid que referencia public.organization -la tabla del CRM-. El slug
    se resuelve contra asistente.tenant_config.
  - SQLite tenia UNIQUE(tenant, canal, usuario_externo): una sola
    conversacion por usuario, para siempre. El esquema de Postgres permite
    varias y las distingue por 'estado', que es lo que hace falta para
    cerrar una conversacion y abrir otra despues. Aqui se reusa la
    conversacion ABIERTA mas reciente, y si no hay, se crea.

POR QUE SE BAJA A app_backend  (no es opcional)
-----------------------------------------------
El usuario que conecta (DBUSER, ver nucleo/persistencia/conexion.py) es
'postgres', y en esta instalacion tiene BYPASSRLS: verificado contra la base,
rolbypassrls = true. Con ese rol
las politicas de aislamiento NO se evaluan y un olvido de filtro expondria
las conversaciones de otro ISP.

Por eso cada operacion abre transaccion, hace 'set local role app_backend'
-que si esta sujeto a RLS- y fija app.current_tenant. El 'local' de ambos es
lo que impide que una peticion herede el tenant de otra si se reutiliza la
conexion, y tambien que quede algun privilegio elevado cuando la transaccion
termina.

La UNICA excepcion al rol es 'registrar_transicion_autonomia', que baja a
'autonomia_operador': mover el interruptor de autonomia es administracion y no
runtime, y con un solo rol para las dos cosas el motor podia reactivarse solo.
Ver ROLES_PERMITIDOS mas abajo y PASO10.12.

El orden importa: el slug se resuelve ANTES de bajar de rol, porque leer
tenant_config ya requiere el tenant fijado y seria circular.

Que NO guarda
--------------
Igual que el resto del proyecto: nunca la respuesta cruda de una API de
negocio (WispHub, BottleCRM...) -- eso lo decide nucleo/seguridad/
listas_blancas.py antes de que el dato llegue aca. Lo que se guarda es la
conversacion (lo que el usuario escribio, lo que el asistente respondio),
igual que ya decidia el PRD para 'messages'.
================================================================================
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import unicodedata
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from enum import Enum

import psycopg
from psycopg.rows import dict_row

from nucleo.persistencia.conexion import dsn
from nucleo.relevo import control as regla_control
from nucleo.relevo import historial as regla_historial
from nucleo.observabilidad.registro import id_interno, registrar

# Cache de slug -> organization_id. El vinculo lo crea cli/cargar_config.py y
# no cambia en caliente: si cambiara, el proceso se reinicia igual.
_ORGS: dict[str, str] = {}


class TenantSinConfiguracion(RuntimeError):
    """El slug no tiene fila en asistente.tenant_config. Mensaje escrito por
    Dexter: se puede mostrar (ver nucleo/canales/errores.py)."""


def _organizacion(cur, tenant: str) -> str:
    """
    slug -> organization_id, contra asistente.tenant_config.

    Se ejecuta como el usuario que conecta (con BYPASSRLS), a proposito: es
    la consulta que AVERIGUA que tenant fijar, asi que no puede depender de
    que ya este fijado.
    """
    if tenant in _ORGS:
        return _ORGS[tenant]
    cur.execute("select organization_id from asistente.tenant_config where slug = %s",
                (tenant,))
    fila = cur.fetchone()
    if not fila:
        raise TenantSinConfiguracion(
            f"El tenant '{tenant}' no tiene configuracion cargada, asi que no "
            f"se sabe a que organizacion pertenece. "
            f"Cargarla con: py -3.13 cli/cargar_config.py tenants/{tenant}.config.yaml")
    org = fila[0] if not isinstance(fila, dict) else fila["organization_id"]
    _ORGS[tenant] = str(org)
    return _ORGS[tenant]


#: Cache de la INVERSA: organization_id -> slug.
#:
#: Aparte de `_ORGS` y no derivado de el: `_ORGS` se llena con los tenants que
#: alguien pidio, asi que invertirlo solo conoceria a los ya preguntados.
_SLUGS: dict[str, str] = {}


def slug_de_organizacion(cur, organization_id: str) -> str | None:
    """
    organization_id -> slug. La inversa de `_organizacion`.

    La necesita la plataforma para varios ISPs (PRD 8.13): el frontend sabe
    QUIEN inicio sesion --su organizacion viene en el JWT-- y no de que empresa
    son los datos que va a pedir. Hasta hoy eso salia de una variable de
    entorno, o sea que la instalacion entera servia a una sola empresa.

    Que la inversa EXISTA no es casualidad ni suerte: `asistente.tenant_config`
    tiene `organization_id` como clave primaria y `slug` con UNIQUE, asi que la
    relacion es una biyeccion (comprobado contra el esquema el 24/09/2026). Si
    una organizacion pudiera tener dos tenants, esta funcion no podria existir.

    Devuelve None si esa organizacion no tiene tenant configurado. **None no es
    un error y no se convierte en un default**: significa que esa empresa
    todavia no tiene asistente, y servirle el de otra seria exactamente la
    fuga que el aislamiento por organizacion existe para impedir.

    Como `_organizacion`, corre con el usuario que conecta: es la consulta que
    AVERIGUA que tenant fijar, asi que no puede depender de que ya este fijado.
    """
    clave = str(organization_id or "").strip()
    if not clave:
        return None
    if clave in _SLUGS:
        return _SLUGS[clave]
    cur.execute("select slug from asistente.tenant_config where organization_id = %s",
                (clave,))
    fila = cur.fetchone()
    if not fila:
        return None
    slug = fila[0] if not isinstance(fila, dict) else fila["slug"]
    _SLUGS[clave] = str(slug)
    return _SLUGS[clave]


def tenant_de_organizacion(organization_id: str) -> str | None:
    """
    `slug_de_organizacion` con su propia conexion, para quien no tiene una.

    No puede usar `sesion()`: esa exige un tenant fijado, y esta es justamente
    la consulta que AVERIGUA cual es. Mismo patron y mismo timeout corto que la
    lectura del interruptor, por el mismo motivo -- la atiende el frontend en
    cada peticion, y una que se cuelga deja la pantalla esperando.
    """
    if not str(organization_id or "").strip():
        return None
    con = psycopg.connect(dsn(), connect_timeout=SEGUNDOS_CONEXION_GATE,
                          row_factory=dict_row)
    try:
        with con.cursor() as cur:
            cur.execute("select set_config('statement_timeout', %s, false)",
                        (str(SEGUNDOS_CONEXION_GATE * 1000),))
            return slug_de_organizacion(cur, organization_id)
    finally:
        con.close()


def tenants_activos() -> list[str]:
    """
    Los slugs de las empresas que este despliegue atiende: las filas de
    asistente.tenant_config con 'activo' y una config cargada.

    "Cargada" es lo mismo que exige 'fuente.desde_base': la columna nace con
    '{}' y una fila asi es una empresa que nadie cargo todavia. Medido el
    01/11/2026: cuatro filas que dejaron pruebas cortadas contra produccion
    (prueba-b4-*, prueba-entrega-*) aparecian en cada vuelta del reloj, que
    intentaba leer su YAML, no lo encontraba y lo dejaba como error en el log.

    La usa el reloj para saber a quien darle trabajos (ver
    nucleo/reloj.py::tenants_conocidos). Antes salia de 'tenants/*.config.yaml'
    de la imagen, asi que dar de alta una empresa desde la plataforma no le
    daba reloj hasta un commit y un redespliegue, y darla de baja no se lo
    quitaba.

    Mismo patron que `tenant_de_organizacion`: conexion propia y el usuario que
    conecta, porque es la consulta que dice QUE tenants hay, asi que no puede
    depender de que uno ya este fijado. Si la base no contesta, LEVANTA: quien
    llama decide, y el reloj decide no atender a nadie.
    """
    con = psycopg.connect(dsn(), connect_timeout=SEGUNDOS_CONEXION,
                          row_factory=dict_row)
    try:
        with con.cursor() as cur:
            cur.execute("""select slug from asistente.tenant_config
                            where activo and config <> '{}'::jsonb
                            order by slug""")
            return [str(f["slug"]) for f in cur.fetchall()]
    finally:
        con.close()


# El timeout de conexion de casi todo: una consulta de conversacion, una
# escritura de traza, un barrido del reloj. No se toca.
SEGUNDOS_CONEXION = 30

# EL TIMEOUT DEL CAMINO DEL INTERRUPTOR  --  corto, y aparte a proposito.
#
# Lo usan SOLO estas tres: estado_autonomia, estado_autonomia_de_organizacion y
# registrar_auditoria. Son las tres que corren ANTES de dejar pasar una accion,
# con alguien esperando del otro lado.
#
# Medido el 15/09/2026 con la base caida y los 30 s de siempre: UNA lectura del
# interruptor tardaba 30,1 s contra un host que no responde y 60,2 s contra un
# puerto cerrado en 'localhost' -- porque el nombre resuelve a ::1 y a
# 127.0.0.1, y libpq gasta el timeout COMPLETO en cada direccion antes de
# rendirse. Y una accion bloqueada toca la base mas de una vez (la lectura, y
# despues la fila de auditoria del bloqueo).
#
# El efecto en produccion no es teorico: DESPLIEGUE.md ya documenta que cuando
# el motor tarda de mas, el proxy corta la conexion y el cliente ve un error
# por una respuesta que si existia. Aca el retraso ocurre ANTES de la
# respuesta, asi que el turno entero se cuelga en vez de fallar rapido.
#
# POR QUE 3 Y NO 1: el gate tiene que distinguir "la base no esta" de "la base
# tardo un poco". Contra el pooler sano la conexion se resuelve en
# milisegundos; 3 s deja margen para un pico de carga sin volver el bloqueo un
# falso positivo -- y un falso bloqueo es seguro pero interrumpe trabajo real.
#
# Y NO PROMETE UN TOPE GLOBAL: son 3 s POR DIRECCION que libpq intente. Con un
# nombre de doble pila el peor caso sigue siendo el doble. Se dice aca en vez
# de fingir que el numero es un tope total.
SEGUNDOS_CONEXION_GATE = 3

# ----------------------------------------------------------------------------
#  EL POOL DE CONEXIONES  --  11/11/2026
#
#  Hasta hoy cada sesion() abria una conexion nueva a Postgres y la cerraba al
#  salir. Medido contra un Postgres local con 600 conversaciones: abrir la
#  sesion (conectar, resolver la organizacion, bajar de rol) cuesta 32 ms y la
#  consulta de la cola de la Bandeja ejecuta en 6 ms. O sea: de cada lectura,
#  mas de dos tercios eran el apreton de manos, y la Bandeja hace tres por
#  vuelta cada 8 s, mas dos por conversacion abierta cada 5 s, mas diez al
#  abrir una. En produccion ademas se pasa por el pooler (Supavisor), que es
#  otra ida y vuelta por conexion.
#
#  Ahora las conexiones se reutilizan. Lo que NO cambia es la garantia de
#  aislamiento: 'set local role' y 'set_config(..., true)' viven y mueren con
#  la transaccion, y sesion() siempre la termina (commit o rollback) antes de
#  devolver la conexion. Una conexion que vuelve al pool esta en el rol con el
#  que se conecto y sin tenant fijado -- lo mide tests/test_pool_conexiones_base.py.
#
#  'prepare_threshold=None' no es opcional: psycopg prepara en el servidor una
#  sentencia que ve repetirse, y detras de un pooler en modo transaccion la
#  siguiente transaccion puede caer en OTRO backend que no la conoce. Con
#  conexiones de un solo uso nunca se llegaba a repetir nada; con un pool, si.
#
#  'check' hace un SELECT 1 al entregar: si el pooler reinicio y la conexion
#  guardada esta muerta, se descarta en silencio en vez de fallar la lectura.
#
#  El camino del INTERRUPTOR no usa el pool: pide un connect_timeout corto y
#  un statement_timeout acotado para fallar cerrado rapido, y esa garantia se
#  da con una conexion propia (ver SEGUNDOS_CONEXION_GATE).
#
#  Sin el paquete psycopg_pool, o con DB_POOL=0, se vuelve a una conexion por
#  sesion -- mas lento, nunca roto. Un pool por DSN: las pruebas con base
#  efimera cambian DBNAME en caliente y cada base tiene el suyo.
# ----------------------------------------------------------------------------
POOL_MAXIMO = int(os.environ.get("DB_POOL_MAXIMO", "16") or 16)
_POOLS: dict = {}
_POOLS_CANDADO = threading.Lock()
_pool_avisado = False


def _pool():
    """El pool del DSN actual, o None si no hay que usarlo (y por que, una vez al log)."""
    global _pool_avisado
    if (os.environ.get("DB_POOL") or "").strip().lower() in ("0", "no", "false"):
        return None
    clave = dsn()
    pool = _POOLS.get(clave)
    if pool is not None:
        return pool
    with _POOLS_CANDADO:
        pool = _POOLS.get(clave)
        if pool is not None:
            return pool
        try:
            from psycopg_pool import ConnectionPool
        except ImportError:
            if not _pool_avisado:
                _pool_avisado = True
                registrar("persistencia", "sin psycopg_pool: una conexion por sesion")
            return None
        # min_size=0: las conexiones se abren cuando hacen falta y se cierran
        # solas tras 'max_idle' sin uso. Con un minimo, el pool las reabre en
        # segundo plano aunque nadie las pida -- y contra una base que ya no
        # existe (las pruebas con base efimera la borran) se queda
        # reintentando y traba la salida del proceso. Medido el 11/11/2026.
        pool = ConnectionPool(
            clave, min_size=0, max_size=POOL_MAXIMO, open=True,
            kwargs={"row_factory": dict_row, "prepare_threshold": None,
                    "connect_timeout": SEGUNDOS_CONEXION},
            check=ConnectionPool.check_connection,
            max_idle=300, max_lifetime=1800, timeout=SEGUNDOS_CONEXION,
            name="dexter")
        _POOLS[clave] = pool
        return pool


def cerrar_pools() -> None:
    """Cierra los pools abiertos. Para el apagado ordenado y las pruebas."""
    with _POOLS_CANDADO:
        for pool in _POOLS.values():
            try:
                pool.close(timeout=2)
            except Exception:
                pass
        _POOLS.clear()


# Al salir del proceso los pools se cierran de forma ordenada: sin esto, el
# recolector los cierra en el desmontaje del interprete y espera 5 s por cada
# hilo del pool.
import atexit                                                      # noqa: E402
atexit.register(cerrar_pools)


# -----------------------------------------------------------------------------
#  LOS DOS ROLES A LOS QUE ESTE MODULO PUEDE BAJAR  (paso 10.12)
# -----------------------------------------------------------------------------
#  'app_backend' es el RUNTIME: todo lo que hace el motor en caliente.
#  'autonomia_operador' es el flujo ADMINISTRATIVO del interruptor, y nada mas.
#
#  Estan separados porque hasta el 17/09/2026 eran el mismo rol, y eso permitia
#  que el proceso del motor insertara 'activo' en el interruptor -- reactivar la
#  autonomia sin pasar por cli/autonomia.py ni dejar actor y motivo. Medido en
#  el paso 10.10; la segregacion se diseño y se probo en el 10.11.
#
#  La lista blanca no es decoracion: 'SET ROLE' es una sentencia de utilidad y
#  NO acepta parametros (el mismo motivo que 'statement_timeout' unas lineas mas
#  abajo), asi que el nombre del rol se interpola en el SQL. Interpolar algo que
#  no este en esta tupla seria una inyeccion.
ROL_RUNTIME = "app_backend"
ROL_OPERADOR_AUTONOMIA = "autonomia_operador"
ROLES_PERMITIDOS = (ROL_RUNTIME, ROL_OPERADOR_AUTONOMIA)


@contextmanager
def sesion(tenant: str, connect_timeout: int = SEGUNDOS_CONEXION,
           rol: str = ROL_RUNTIME):
    """
    Conexion con el tenant fijado y el rol degradado.

    Entrega (cursor, organization_id). Commit al salir sin excepcion.

    'rol' es 'app_backend' por omision -- el runtime, o sea todo el modulo menos
    una funcion. El unico que pide otro es 'registrar_transicion_autonomia', que
    baja a 'autonomia_operador' porque mover el interruptor es administracion y
    no runtime (paso 10.12). Solo se admiten los de ROLES_PERMITIDOS.

    El 'set local role' muere con la transaccion: al cerrarla no queda ningun
    privilegio elevado en la conexion, y la conexion ademas se cierra aca.

    'connect_timeout' existe solo para el camino del interruptor (ver
    SEGUNDOS_CONEXION_GATE). Quien no lo pasa -- o sea todo el resto del
    modulo -- sigue con los 30 s de siempre, sin un cambio.

    Cuando se pide el timeout corto se acota tambien 'statement_timeout' al
    mismo valor: el 'connect_timeout' solo cubre el apreton de manos, y una
    base que ACEPTA la conexion y despues no contesta dejaria el gate colgado
    igual. Va como 'set local', asi que vive y muere con esta transaccion y no
    toca a nadie mas.
    """
    # Del pool cuando es el runtime normal; propia cuando se pide el timeout
    # corto del interruptor (ver EL POOL DE CONEXIONES, mas arriba).
    pool = _pool() if connect_timeout == SEGUNDOS_CONEXION else None
    if pool is not None:
        con = pool.getconn(timeout=connect_timeout)
    else:
        con = psycopg.connect(dsn(), connect_timeout=connect_timeout,
                              row_factory=dict_row)
    try:
        with con.cursor() as cur:
            if connect_timeout != SEGUNDOS_CONEXION:
                # set_config() y NO 'set local statement_timeout = %s': SET es
                # una sentencia de utilidad y NO acepta parametros -- Postgres
                # responde 'syntax error at or near "$1"'. Costo real: la
                # primera version de esto hacia fallar TODA lectura del
                # interruptor contra una base de verdad, y como el gate falla
                # cerrado, el sintoma habria sido "ninguna accion autonoma
                # funciona en ningun tenant". No lo vio ninguna prueba sin
                # base; lo vio la verificacion contra PostgreSQL real.
                #
                # Es la misma forma que ya se usa dos lineas mas abajo para
                # app.current_tenant, que estaba ahi todo el tiempo.
                cur.execute("select set_config('statement_timeout', %s, true)",
                            (str(connect_timeout * 1000),))
            org = _organizacion(cur, tenant)         # antes de bajar de rol
            # Lista blanca ANTES de interpolar: SET ROLE no acepta parametros.
            # Ver el comentario de ROLES_PERMITIDOS.
            if rol not in ROLES_PERMITIDOS:
                raise ValueError(
                    f"rol no permitido: {rol!r}. Solo {ROLES_PERMITIDOS}")
            cur.execute(f"set local role {rol}")
            cur.execute("select set_config('app.current_tenant', %s, true)", (org,))
            yield cur, org
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        # La transaccion YA termino (commit o rollback): el rol y el tenant
        # locales murieron con ella. Al pool vuelve una conexion limpia; la
        # propia se cierra como siempre.
        if pool is not None:
            pool.putconn(con)
        else:
            con.close()


def estado_de_conversacion_abierta(tenant: str, canal: str,
                                   usuario_externo: str,
                                   horas_inactividad: int | None = None) -> dict | None:
    """
    Lo que hay que saber de la conversacion ABIERTA de este usuario antes de
    atenderlo: si ya se escalo a una persona, y a quien se verifico que era.

    Devuelve None si no hay ninguna abierta -- entonces es un contacto nuevo y
    no hay nada que recordar.

    Existe porque ese estado vivia SOLO en memoria del motor
    (nucleo/canales/api.py::_sesiones) y se perdia en cada reinicio, con dos
    consecuencias que el cliente si notaba:

      - Una conversacion escalada volvia a ser atendida por el bot. Se le
        habia dicho "te paso con un companero" y el bot seguia conversando
        como si nada. Visto en produccion el 14/08/2026: escalada a las 00:08,
        contestando de nuevo a las 00:16, 00:25, 00:41...
      - Habia que pedirle la cedula otra vez. El mismo cliente se verifico
        tres veces en una tarde.
      - Una derivacion a un area (facturacion, soporte tecnico...) se
        perdia igual que la escalada: el reinicio devolvia al cliente al
        agente general, en la mitad de una conversacion ya derivada.

    'necesita_atencion_humana' decide si la pausa (mas abajo, en
    atender_turno()) tiene sentido: una conversacion escalada pero agendada
    sola (nucleo/seguimiento/agendamiento.py) no tiene a ningun humano al
    que esperar, y pausar el bot ahi lo dejaria mudo para siempre con ese
    cliente.

    Es la MISMA fila que reusa registrar_mensaje ('abierta' mas reciente), asi
    que lo que se lee aca es lo que despues se va a escribir.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select id, escalada_a_humano, motivo_escalamiento,
                      caso_id, id_cliente, nombre_cliente,
                      rol_efectivo, necesita_atencion_humana, datos_sesion
               from asistente.conversations
               where organization_id = %s and canal = %s and usuario_externo = %s
                 and estado = 'abierta'
                 and (%s::int is null
                      or actualizado_en > now() - (%s::int * interval '1 hour'))
               order by actualizado_en desc limit 1""",
            (org, canal, usuario_externo, horas_inactividad, horas_inactividad))
        fila = cur.fetchone()
        if not fila:
            return None
        return {
            "conversation_id": str(fila["id"]),
            "escalada": bool(fila["escalada_a_humano"]),
            # POR QUE se escalo. Mientras la conversacion esta en pausa, cada
            # mensaje del cliente recibe el texto del tenant, y ese texto
            # depende del motivo: contestarle "entiendo tu molestia" a quien
            # pidio un tramite y no se quejo de nada suena a libreto y
            # desconcierta. Visto el 28/08/2026.
            "motivo_escalada": fila["motivo_escalamiento"],
            "necesita_atencion_humana": bool(fila["necesita_atencion_humana"]),
            "caso_id": str(fila["caso_id"]) if fila["caso_id"] else None,
            "id_cliente": fila["id_cliente"],
            "nombre_cliente": fila["nombre_cliente"],
            "rol_efectivo": fila["rol_efectivo"],
            # Los identificadores tecnicos capturados al verificar (ej. el
            # serial de la ONU). Sin esto, tras un reinicio del motor la
            # conversacion vuelve verificada pero sin con que consultar.
            "datos_sesion": fila["datos_sesion"] or {},
        }


# El '::int' de las dos consultas de abajo no es decoracion. Sin el, con
# 'horas_inactividad' en None -- que es su valor por defecto-- Postgres no
# puede inferir el tipo de un parametro que solo aparece dentro de un
# 'is null', y la consulta ENTERA falla con "could not determine data type of
# parameter $4".
#
# Se vio el 21/08/2026, y lo que fallaba era lo peor que podia fallar: el
# unico llamador que no pasa el valor es el turno de una conversacion
# PAUSADA. O sea que lo que el cliente escribia MIENTRAS ESPERABA a una
# persona era justo lo que no quedaba guardado, y quien tomaba el caso no lo
# veia nunca. El error se imprimia y el turno seguia, asi que desde afuera no
# se notaba nada.


def completar_medicion(tenant: str, mensaje_id: str, *, tokens_entrada: int,
                       tokens_salida: int, costo_usd: float,
                       llamadas_modelo: int) -> None:
    """
    Cierra la medicion de un turno, con lo que gasto DESPUES de componer la
    respuesta.

    El orden lo obliga: la respuesta se guarda apenas el modelo termina, y el
    evaluador de escalamiento --que es otra llamada al modelo-- corre unos
    150 renglones despues. Sin este cierre, el registro por mensaje contaba
    media llamada de las que el turno hizo de verdad, que es justo el numero
    que hace falta para saber por que un turno tardo.

    Nunca rompe: si esto falla, la respuesta ya se dio y ya se entrego. Lo
    unico que se pierde es la precision de una medida.
    """
    try:
        with sesion(tenant) as (cur, org):
            cur.execute(
                """update asistente.messages
                   set tokens_entrada = %s, tokens_salida = %s,
                       costo_usd = %s, llamadas_modelo = %s
                   where organization_id = %s and id = %s""",
                (tokens_entrada, tokens_salida, round(costo_usd, 6),
                 llamadas_modelo, org, mensaje_id))
    except Exception as e:
        registrar("medicion", "no se pudo cerrar la del turno", error=e)


def historial_para_el_modelo(tenant: str, conversation_id: str,
                             limite: int = 20) -> list[dict]:
    """
    Los ultimos mensajes de una conversacion ABIERTA, con la forma que espera
    el modelo. Para volver a poner en contexto una conversacion cuyo historial
    se perdio al reiniciar el proceso.

    POR QUE HACE FALTA
    ------------------
    El historial vive en RAM (nucleo/canales/api.py::_sesiones). Cada
    despliegue lo borra, y hasta hoy no se rehidrataba -- la decision estaba
    tomada a proposito y escrita en _sesion_nueva: "cambia el costo de cada
    llamada y merece decidirse aparte".

    Ya hay con que decidirlo. Medido el 07/09/2026 con un cliente real: el
    motor se reinicio a mitad de una conversacion sobre television, y nueve
    minutos despues el cliente escribio "ya desconecte". El asistente contesto
    "Hola, buen dia" --saludando como si empezara--, dijo que "pasaron unas
    horas" (fueron nueve minutos) y hablo de una falla de INTERNET de hacia
    seis horas, porque sin historial se agarro del resumen de la conversacion
    anterior. Y antes de contestar hizo NUEVE busquedas en la documentacion
    intentando entender de que le hablaban: 8.2 de los 13.6 segundos que
    espero el cliente.

    QUE NO ENTRA, Y ESO ES LO IMPORTANTE
    ------------------------------------
    Las NOTAS INTERNAS (rol 'nota'). Son lo que el equipo se escribe entre
    si, y meterlas aca se las estaria dando al modelo para que las use al
    contestarle al cliente -- exactamente lo que ese rol existe para impedir.
    La garantia es este filtro mas el hecho de que agregar_nota_interna las
    guarda con un rol propio.

    EL TECHO
    --------
    'limite' mensajes, los ultimos. El historial en RAM crece sin techo
    durante una sesion viva, pero eso es gradual; volcar una conversacion de
    200 mensajes de golpe al reiniciar seria pagar de una vez un prompt que
    nadie decidio. Veinte alcanza para retomar el hilo.
    """
    try:
        with sesion(tenant) as (cur, org):
            cur.execute(
                # La regla de que entra y como la decide nucleo/relevo/
                # historial.py, la MISMA que usa el camino en vivo. Antes esto
                # devolvia 'rol, contenido' a secas: lo que habia escrito una
                # persona volvia sin firma y la IA lo tomaba como propio (D8),
                # y la unica fila de legado con rol 'humano' ni siquiera entraba.
                # El filtro de rol va en el SQL para que el limite cuente solo
                # filas que el modelo va a ver: las notas no le roban lugar.
                """select rol, contenido, origen, autor_nombre, estado_entrega from (
                     select rol, contenido, origen, autor_nombre, estado_entrega, creado_en
                       from asistente.messages
                      where organization_id = %s and conversation_id = %s
                        and contenido is not null and contenido <> ''
                        and rol = any(%s)
                        and coalesce(estado_entrega, '') <> 'descartado'
                      order by creado_en desc limit %s
                   ) ultimos order by creado_en""",
                (org, conversation_id, list(regla_historial.ROLES_DEL_MODELO), limite))
            return regla_historial.construir(cur.fetchall())
    except Exception as e:
        # Igual que el resto de la rehidratacion: un fallo al leer no impide
        # atender. Se arranca sin memoria, que es lo que pasaba siempre.
        registrar("sesion", "no se pudo rehidratar el historial", error=e)
        return []


# =============================================================================
#  ORIGEN Y AUTOR DE UN MENSAJE  (supabase/202609161600_origen_de_mensajes.sql)
# =============================================================================
#  'rol' es el protocolo del modelo y del canal; 'origen' es quien produjo el
#  mensaje. La base admite origen NULL solo por el legado: TODA fila nueva lo
#  lleva, y eso se exige aca, en el unico lugar por donde se escribe
#  (SPEC/CONTRATO_RELEVO_IA_HUMANO.md, I4).
ORIGENES = frozenset({"cliente", "ia", "humano", "sistema"})

# Que origenes tienen sentido para cada rol. Un 'user' que no es del lado
# cliente, o una nota que no escribio una persona, es un error de quien llama.
_ORIGENES_POR_ROL = {
    "user": frozenset({"cliente"}),
    "assistant": frozenset({"ia", "sistema", "humano"}),
    "nota": frozenset({"humano"}),
}


class AutorInvalido(ValueError):
    """Un mensaje de una persona sin autor identificable."""


class CanalNoAdmite(ValueError):
    """La conversacion es de un canal que no puede recibir este envio."""


class ConversacionCerrada(Exception):
    """
    La conversacion se cerro entre la guarda y el guardado (contrato I22).

    Medido por el auditor de frontera el 21/10/2026: la guarda de envio lee el
    estado, pero un cierre del barrido, de otra persona o de un "listo,
    gracias" que llegaba en el medio dejaba el mensaje guardado en la cerrada
    y salia a WhatsApp. El guardado vuelve a mirar, con la fila bloqueada.
    """


def validar_origen(rol: str, origen: str) -> None:
    """Levanta ValueError si 'origen' falta, es desconocido o no corresponde
    al rol. Se llama antes de cualquier escritura."""
    if origen not in ORIGENES:
        raise ValueError(f"origen invalido o ausente: {origen!r}")
    if origen not in _ORIGENES_POR_ROL.get(rol, frozenset()):
        raise ValueError(f"origen {origen!r} no corresponde al rol {rol!r}")


def validar_autor(autor_nombre: str | None, autor_usuario_id: str | None) -> tuple[str, str]:
    """
    (nombre, usuario_id) normalizados, o AutorInvalido.

    Un mensaje humano sin autor no se guarda. Los dos datos: el id identifica
    a la persona aunque cambie de nombre; el nombre es lo que se firma y lo que
    ve el modelo. Los arma el proxy con la sesion autenticada, nunca el
    navegador.
    """
    nombre = (autor_nombre or "").strip()
    if not nombre:
        raise AutorInvalido("falta el nombre de quien escribe")
    try:
        usuario = str(uuid.UUID(str(autor_usuario_id)))
    except (ValueError, TypeError, AttributeError):
        raise AutorInvalido("falta o es invalido el id de quien escribe") from None
    return nombre, usuario


def registrar_mensaje(tenant: str, canal: str, usuario_externo: str,
                      rol_efectivo: str, rol: str, contenido: str,
                      horas_inactividad: int | None = None,
                      creado_en=None, latencia_ms: int | None = None,
                      tokens_entrada: int | None = None,
                      tokens_salida: int | None = None,
                      costo_usd: float | None = None,
                      llamadas_modelo: int | None = None,
                      modelo: str | None = None, *, origen: str) -> tuple[str, str]:
    """
    Une una fila de conversacion (crea si no existe) con una fila de
    mensaje, y actualiza 'actualizado_en' -- es la unica señal que necesita
    un scheduler para saber "hace cuanto no le escribimos a este usuario".

    Devuelve (conversation_id, message_id): lo primero lo necesita
    nucleo/seguimiento/escalamiento.py para poder marcar la conversacion
    despues; lo segundo, marcar_ejemplo (este mismo archivo) para poder
    marcar UNA respuesta puntual como buen ejemplo -- evita una consulta
    aparte para algo que esta funcion ya resolvio.

    'origen' es obligatorio y va sin valor por defecto a proposito: un
    llamador nuevo que lo olvide falla en el acto (TypeError), no guarda
    filas sin procedencia. Solo 'cliente' con 'user'; 'ia' o 'sistema' con
    'assistant'. Las personas escriben por agregar_mensaje_humano().
    """
    validar_origen(rol, origen)
    if origen == "humano":
        raise ValueError("los mensajes de personas van por agregar_mensaje_humano()")
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select id from asistente.conversations
               where organization_id = %s and canal = %s and usuario_externo = %s
                 and estado = 'abierta'
                 and (%s::int is null
                      or actualizado_en > now() - (%s::int * interval '1 hour'))
               order by actualizado_en desc limit 1""",
            (org, canal, usuario_externo, horas_inactividad, horas_inactividad))
        fila = cur.fetchone()

        if fila:
            conv = fila["id"]
            cur.execute(
                """update asistente.conversations
                   set actualizado_en = now(), rol_efectivo = %s
                   where id = %s""",
                (rol_efectivo, conv))
        else:
            cur.execute(
                """insert into asistente.conversations
                     (organization_id, canal, usuario_externo, rol_efectivo)
                   values (%s, %s, %s, %s) returning id""",
                (org, canal, usuario_externo, rol_efectivo))
            conv = cur.fetchone()["id"]

        cur.execute(
            # 'creado_en' se puede FIJAR, y hace falta.
            #
            # Los dos mensajes de un turno --lo que escribio el cliente y la
            # respuesta-- se guardan los dos DESPUES de que el modelo termino
            # (ver nucleo/canales/api.py: motor.responder va antes). Con
            # now() por defecto, el mensaje del cliente quedaba sellado a la
            # hora en que se ACABO el turno, no a la que llego.
            #
            # Consecuencia medida el 07/09/2026: en la base, todos los turnos
            # mostraban 0.1s entre la pregunta y la respuesta. No era que
            # fuera rapido: era que los dos sellos eran el mismo instante, y
            # la espera real no estaba registrada en ningun lado.
            """insert into asistente.messages
                 (organization_id, conversation_id, rol, contenido,
                  creado_en, latencia_ms, tokens_entrada, tokens_salida,
                  costo_usd, modelo, llamadas_modelo, origen)
               values (%s, %s, %s, %s, coalesce(%s, now()), %s, %s, %s, %s, %s, %s, %s)
               returning id, creado_en""",
            (org, conv, rol, contenido, creado_en, latencia_ms,
             tokens_entrada, tokens_salida, costo_usd, modelo,
             llamadas_modelo, origen))
        insertado = cur.fetchone()
        mensaje = insertado["id"]

        if rol == "user":
            # UN MENSAJE DEL CLIENTE NO NACE LEIDO (11/11/2026, auditoria H3).
            # El de arriba se guarda DESPUES del turno con 'creado_en' = cuando
            # LLEGO. Si alguien abrio el chat mientras el modelo pensaba,
            # marcar_leida dejo leida_hasta = now(), POSTERIOR a ese sello, y
            # el mensaje quedaba contado como leido sin que nadie lo hubiera
            # visto: no estaba en la pantalla cuando se abrio. Se corre la
            # marca a justo antes del mensaje, en la MISMA transaccion. Solo
            # si la marca lo tapa: una anterior ya lo cuenta. No toca
            # 'actualizado_en' ni 'relevo_version' (igual que marcar_leida:
            # leer no es una transicion del relevo).
            cur.execute(
                """update asistente.conversations
                      set leida_hasta = %s::timestamptz - interval '1 millisecond'
                    where id = %s and organization_id = %s
                      and leida_hasta >= %s::timestamptz""",
                (insertado["creado_en"], conv, org, insertado["creado_en"]))

        return str(conv), str(mensaje)


def actualizar_contenido_mensaje(tenant: str, mensaje_id: str, contenido: str) -> None:
    """
    Corrige el contenido de un mensaje ya guardado. nucleo/canales/api.py
    necesita esto porque el aviso de escalada/agendamiento se agrega a
    'respuesta' DESPUES de llamar a registrar_mensaje() -- el bloque de
    escalamiento necesita el conversation_id que esa llamada devuelve, asi
    que persistir y decidir el aviso no pueden pasar en el mismo paso. Sin
    este ajuste posterior, el HTTP response que recibe el cliente trae el
    aviso pero lo que se lee despues en /conversaciones no.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """update asistente.messages set contenido = %s
               where id = %s and organization_id = %s""",
            (contenido, mensaje_id, org))


def ultima_actividad(tenant: str, canal: str | None = None,
                     cerradas_dias: int | None = None) -> list[dict]:
    """
    Una fila por conversacion: usuario_externo + cuando fue la ultima vez
    que se le escribio o respondio. Insumo del detector de seguimientos y de
    la bandeja.

    Trae dos datos que no estan en la tabla y que la bandeja necesita para ser
    legible de un vistazo:

      ultimo_mensaje / ultimo_rol
          Sin el texto del ultimo turno todas las filas se ven iguales y hay
          que abrir cada una para saber de que va.

      atendida
          Si algun humano ya escribio en el hilo, O si alguien la marco a
          mano como atendida sin responder por el chat (ver
          marcar_atendida() y supabase/202608131419_atendida_manual.sql -- resuelto
          por telefono, en persona, etc.). Es la diferencia entre "nadie
          tomo esto" y "alguien esta en eso", que es lo que decide a cual
          entrar primero. 'escalada_a_humano' sola no alcanza: una escalada
          hace dos horas y ya contestada no necesita a nadie.

    'actualizado_en' viene como datetime con zona horaria, no como texto:
    es timestamptz en la base y quien consume ya no tiene que parsearlo.

    'cerradas_dias': acota las CERRADAS a las que se movieron en esos dias.
    Las abiertas entran siempre, sin importar su edad. None (lo que usan el
    detector de seguimientos y el resto) = todas. Existe porque la consulta
    cuesta cuatro subconsultas por conversacion y la bandeja la repite cada
    8 s: sin tope, el costo crece con TODO el historial de la empresa y no
    con lo que hay abierto hoy.

    'id_cliente'/'nombre_cliente' (ver supabase/202608131433_identidad_conversacion.sql)
    son NULL hasta que _ejecutar_confirmacion verifica al cliente -- antes de
    eso, la unica identidad que hay es 'usuario_externo' (el numero o BSUID
    crudo del canal).
    """
    columnas = """c.id, c.canal, c.usuario_externo, c.rol_efectivo, c.estado,
                  c.escalada_a_humano, c.necesita_atencion_humana,
                  c.motivo_escalamiento, c.caso_id, c.etiqueta, c.caso_manual,
                  c.actualizado_en, c.id_cliente, c.nombre_cliente,
                  c.escalada_en, c.resumen,
                  -- Cuando nacio: la bandeja por chat ordena las
                  -- conversaciones de un numero por esto. Viaja en la misma
                  -- fila y no en una segunda consulta (11/11/2026).
                  c.creado_en,
                  -- Guarda anti-limbo (proyeccion.py, banda 'sin_gestion'):
                  -- un ticket abierto es una accion de resolucion registrada.
                  c.ticket_operativo,
                  ultimo.contenido as ultimo_mensaje,
                  ultimo.rol       as ultimo_rol,
                  -- CUANDO fue ese ultimo mensaje. Distinto de
                  -- 'actualizado_en': esa columna la mueve cualquier cosa que
                  -- toque la fila, incluido cerrar la conversacion. Medido:
                  -- una cerrada hoy por inactividad quedaba con
                  -- actualizado_en de hoy y su ultimo mensaje de hace 26
                  -- dias, asi que ordenar "por actividad" la ponia arriba de
                  -- una con conversacion de verdad ayer.
                  ultimo.creado_en as ultimo_mensaje_en,
                  coalesce(insiste.n, 0) as mensajes_tras_escalar,
                  -- Aparte de 'atendida' (que lo mezcla con "un humano
                  -- escribio"): la bandeja necesita distinguir "alguien esta
                  -- en esto" de "esto ya se cerro a mano", y son pestañas
                  -- distintas.
                  c.atendida_manual, c.tomada_por, c.tomada_en,
                  -- B3.5 (D18): lo durable que necesita la proyeccion de la
                  -- bandeja (nucleo/relevo/proyeccion.py). El orden de la cola
                  -- sale de aca, no de un puntaje en la pantalla.
                  c.relevo_version, c.control, c.control_motivo,
                  c.asignada_a_usuario_id, c.asignada_a_nombre, c.asignada_en,
                  c.pendiente_interno_desde, c.estado_escalada,
                  -- Contrato v3.3 (30/10/2026): la hora de la espera (C22) y
                  -- el area a la que se escalo (T22). Sin la nota: la cola no
                  -- la muestra.
                  c.pendiente_interno_hasta, c.area_destino, c.area_destino_en,
                  -- La ultima vez que le respondio UNA PERSONA. Con esto se
                  -- sabe si el mensaje del cliente es posterior, que es la
                  -- diferencia entre "alguien espera respuesta" y "ya le
                  -- contestaron". 'humano' es el rol de legado; desde B2 una
                  -- respuesta de persona es rol 'assistant' con origen
                  -- 'humano'.
                  humana.creado_en as ultima_atencion_humana,
                  cliente.creado_en as ultimo_mensaje_cliente,
                  coalesce(cliente.n, 0) as mensajes_cliente,
                  -- LOS NO LEIDOS (11/11/2026, como WhatsApp Business): los
                  -- mensajes del cliente que llegaron despues de que alguien
                  -- del equipo la abriera. Se CALCULAN, no se guardan (ver
                  -- supabase/202611111200_conversaciones_leida_hasta.sql).
                  -- Una cerrada cuenta 0: no hay nada que atender en ella, y
                  -- lo que el cliente escriba despues cae en otra.
                  case when c.estado = 'cerrada' then 0
                       else coalesce(cliente.no_leidos, 0) end as no_leidos,
                  c.leida_hasta,
                  -- Las etiquetas que puso el EQUIPO al chat (11/11/2026).
                  -- No es 'c.etiqueta' (la que elige el modelo al escalar).
                  -- Son del chat, no de la conversacion: un cliente que vuelve
                  -- las conserva. Claves crudas; cuales siguen existiendo lo
                  -- decide la API contra el catalogo de la empresa.
                  coalesce(et.claves, '{}'::text[]) as etiquetas_del_equipo,
                  -- T19: si la evaluacion que quedo NO_DETERMINADO ya la
                  -- reviso alguien. Sin esto, una conversacion vieja pediria
                  -- revision para siempre.
                  exists (select 1 from asistente.relevo_eventos ev
                           where ev.organization_id = c.organization_id
                             and ev.conversation_id = c.id
                             and ev.tipo = 'evaluacion_revisada') as evaluacion_revisada,
                  (c.atendida_manual or exists (
                       select 1 from asistente.messages h
                        where h.conversation_id = c.id
                          and h.rol = 'humano')) as atendida"""
    # 'mensajes_tras_escalar': cuantas veces volvio a escribir el cliente
    # DESPUES de que su caso pasara a una persona. Es la señal de que se
    # cansa de esperar, y no se puede deducir de otra forma -- se intento
    # contando mensajes del cliente sin respuesta y da cero siempre, porque
    # el asistente le acusa recibo a cada uno mientras espera.
    desde = """from asistente.conversations c
               left join lateral (
                   select contenido, rol, creado_en
                     from asistente.messages
                    where conversation_id = c.id and contenido is not null
                      -- Una nota interna no es lo ultimo que se hablo con el
                      -- cliente: mostrarla en la lista haria creer que eso se
                      -- le dijo a el.
                      and rol <> 'nota'
                    order by creado_en desc
                    limit 1
               ) ultimo on true
               left join lateral (
                   select count(*) as n
                     from asistente.messages m
                    where m.conversation_id = c.id
                      and m.rol = 'user'
                      and c.escalada_en is not null
                      and m.creado_en > c.escalada_en
               ) insiste on true
               left join lateral (
                   select max(creado_en) as creado_en
                     from asistente.messages
                    where conversation_id = c.id
                      and (rol = 'humano' or (rol = 'assistant' and origen = 'humano'))
               ) humana on true
               left join lateral (
                   -- 'n' es para la guarda anti-limbo: un 'hola' y el saludo
                   -- de vuelta no es un pedido sin resolver.
                   -- 'no_leidos' va en ESTE lateral y no en uno propio: recorre
                   -- las mismas filas (mensajes del cliente de la
                   -- conversacion), y una quinta subconsulta por conversacion
                   -- seria justo el costo que el tope de cerradas vino a
                   -- contener. NULL en leida_hasta = nunca se abrio: cuentan
                   -- todos.
                   select max(creado_en) as creado_en, count(*) as n,
                          count(*) filter (
                              where creado_en > coalesce(c.leida_hasta,
                                                         '-infinity'::timestamptz)
                          ) as no_leidos
                     from asistente.messages
                    where conversation_id = c.id and rol = 'user'
               ) cliente on true
               -- Las etiquetas del equipo: UNA fila por chat, por clave
               -- primaria. Un join y no un lateral: no agrega nada por
               -- conversacion (supabase/202611111201_etiquetas_de_chat.sql).
               left join asistente.etiquetas_de_chat et
                 on et.organization_id = c.organization_id
                and et.canal = c.canal
                and et.usuario_externo = c.usuario_externo"""

    # El filtro va en el WHERE, ANTES de las subconsultas laterales: asi
    # las cerradas viejas no pagan ni una.
    donde, params = ["c.organization_id = %s"], []
    if canal:
        donde.append("c.canal = %s")
    if cerradas_dias is not None:
        donde.append("(c.estado <> 'cerrada' or c.actualizado_en > now() - make_interval(days => %s))")
    with sesion(tenant) as (cur, org):
        params.append(org)
        if canal:
            params.append(canal)
        if cerradas_dias is not None:
            params.append(int(cerradas_dias))
        cur.execute(
            f"""select {columnas} {desde}
                where {' and '.join(donde)}
                order by c.actualizado_en desc""",
            tuple(params))
        return [dict(f) for f in cur.fetchall()]


# Los mensajes de UNA conversacion, como los ve la bandeja. Constante y no
# texto dentro de mensajes_de() desde el 21/10/2026: la ventana del chat
# (hilo_del_numero) muestra los de las conversaciones anteriores del mismo
# numero, y esta consulta lleva decisiones de privacidad -- que viaja y que no
# de cada adjunto -- que no pueden quedar en dos copias que diverjan.
_SQL_MENSAJES = """select m.id, m.rol, m.contenido, m.creado_en, e.caso as caso_marcado,
                      -- QUIEN produjo el mensaje, y su nombre si fue una
                      -- persona (D30). 'rol' es el protocolo del canal y NO
                      -- alcanza: desde B2 una respuesta humana es rol
                      -- 'assistant' con origen 'humano', igual que una de la
                      -- IA, asi que sin esta columna la pantalla no puede
                      -- distinguirlas y termina mostrando las dos como si las
                      -- hubiera escrito Dexter.
                      --
                      -- NULL es un valor con significado y se devuelve TAL
                      -- CUAL: son las filas anteriores al registro de origen.
                      -- No se rellena, ni por rol ni por nada -- afirmar quien
                      -- escribio algo que no sabemos es peor que no decirlo.
                      m.origen, m.autor_nombre,
                      -- Si le llego o no. NULL = no se sabe (otro canal, o
                      -- anterior al registro): la pantalla no dibuja nada.
                      m.estado_entrega, m.error_entrega,
                      -- La clave con la que se guardo: "Reintentar" la reusa
                      -- para no crear otra fila (D15).
                      m.clave_idempotencia,
                      -- Los adjuntos de ESA burbuja, sin los bytes: la interfaz
                      -- los pide despues por su id (/media/<id>). Devolverlos
                      -- aca serian varios MB de base64 en cada carga del hilo.
                      -- 'transcripcion' viaja y 'error_transcripcion' NO:
                      -- el motivo tecnico de por que no se pudo oir un audio
                      -- no le sirve a quien atiende y menos al cliente. El
                      -- estado si viaja, porque es lo que deja distinguir
                      -- "todavia no se intento" de "no habia nada que oir".
                      -- Mismo reparto para la imagen: 'analisis_visual' y su
                      -- estado viajan, 'error_analisis' no. Y el analisis que
                      -- viaja no trae lo que la camara leyo impreso en la
                      -- foto: eso no se guardo nunca (ver vision.a_json).
                      coalesce((
                        select json_agg(json_build_object(
                                 'id', a.id, 'tipo', a.tipo, 'mime', a.mime,
                                 'bytes', a.bytes, 'descripcion', a.descripcion,
                                 'transcripcion', a.transcripcion,
                                 'estado_transcripcion', a.estado_transcripcion,
                                 'analisis_visual', a.analisis_visual,
                                 'estado_analisis', a.estado_analisis)
                               order by a.creado_en)
                        from asistente.media a
                        where a.mensaje_id = m.id
                          and a.organization_id = m.organization_id
                      ), '[]'::json) as adjuntos
               from asistente.messages m
               left join asistente.ejemplos_validados e
                 on e.mensaje_id = m.id and e.organization_id = m.organization_id
               where m.organization_id = %s and m.conversation_id = %s
               order by m.creado_en asc"""


def reincidencia_de(tenant: str, conversation_id: str, dias: int) -> dict | None:
    """
    Cuantas conversaciones tuvo el MISMO numero en los ultimos 'dias', y por
    que caso (29/10/2026). "Escribio 3 veces en 15 dias por internet lento"
    cambia la conversacion: deja de ser reiniciar el equipo y pasa a ser una
    visita. Lo cuenta el codigo, no el modelo (CLAUDE.md §4).

    Solo metadatos: canal y numero para agrupar, y el caso. Ningun texto.
    'dias' 0 = apagado. None si la conversacion no existe.
    """
    if not dias or dias <= 0:
        return None
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select coalesce(nullif(c.caso_manual, ''), nullif(c.etiqueta, '')) as caso,
                      count(*) as n
               from asistente.conversations c
               join asistente.conversations x
                 on x.organization_id = c.organization_id
                and x.canal = c.canal and x.usuario_externo = c.usuario_externo
               where c.organization_id = %s and x.id = %s
                 and c.creado_en >= now() - make_interval(days => %s)
               group by 1""",
            (org, conversation_id, int(dias)))
        filas = cur.fetchall()
    if not filas:
        return None
    por_caso = sorted(({"caso": f["caso"], "n": int(f["n"])} for f in filas if f["caso"]),
                      key=lambda x: -x["n"])
    return {"dias": int(dias), "total": sum(int(f["n"]) for f in filas), "por_caso": por_caso}


#: Cuantos resultados devuelve la busqueda en mensajes. Es una lista que se
#: lee debajo de la cola, no un reporte: si lo buscado aparece en mas, hace
#: falta una palabra mas, no una pagina mas.
BUSQUEDA_MENSAJES_TOPE = 30
#: Cuanto texto alrededor de la coincidencia viaja a la pantalla.
FRAGMENTO_LARGO = 120
#: Que filas se buscan: lo que se ve en el hilo de la Bandeja. Lista CERRADA a
#: proposito: si algun dia se guarda un rol nuevo -- el resultado de una
#: herramienta, un prompt de sistema --, no aparece en el buscador hasta que
#: alguien decida que debe. 'humano' es el legado de antes de 'origen'.
ROLES_BUSCABLES = ("user", "assistant", "humano", "nota")


def _patron_ilike(q: str) -> str:
    """'q' como patron de ILIKE que busca el texto LITERAL.

    '%' y '_' son comodines de LIKE y '\\' es su escape: sin esto, buscar
    «50%» encontraria cualquier mensaje con un 50, y «_» cualquier caracter.
    El escape va primero, o se escaparian los escapes recien puestos."""
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _fragmento(texto: str, q: str, largo: int = FRAGMENTO_LARGO) -> str:
    """~'largo' caracteres alrededor de la primera coincidencia, con «…» donde
    se corto. La coincidencia queda en el primer tercio: lo que se lee primero
    es lo que vino antes, para entender de que se hablaba."""
    texto = " ".join((texto or "").split())
    if len(texto) <= largo:
        return texto
    pos = texto.lower().find(q.lower())
    if pos < 0:
        # ILIKE y lower() no doblan igual cada letra del mundo; si no se
        # encuentra aca, se muestra el principio en vez de inventar un corte.
        pos = 0
    desde = max(0, min(pos - largo // 3, len(texto) - largo))
    hasta = desde + largo
    return ("…" if desde > 0 else "") + texto[desde:hasta].strip() + ("…" if hasta < len(texto) else "")


#: Las vistas de canales del buscador, las mismas que la cola de la Bandeja:
#: solo los canales reales (canal.REALES), solo los de prueba, o todo.
VISTAS_BUSQUEDA = ("operativo", "pruebas", "todos")


def buscar_en_mensajes(tenant: str, q: str, limite: int = BUSQUEDA_MENSAJES_TOPE,
                       vista: str = "todos") -> list[dict]:
    """
    Los mensajes de la empresa que contienen 'q', los mas recientes primero
    (11/11/2026). Lo usa el buscador de la Bandeja, que hasta hoy solo miraba
    el ULTIMO mensaje de cada conversacion ya cargada: «Buscar ... o mensaje»
    prometia mas de lo que hacia.

    Acotada por organizacion dos veces, como todo este modulo: el
    'organization_id = %s' explicito y la RLS de 'app_backend' con el tenant
    fijado por sesion(). Con el tenant equivocado, cero filas.

    ILIKE sin indice: recorre los mensajes de la empresa. Es la decision de
    hoy -- un indice de trigramas pide una extension de Postgres, y eso es una
    decision de despliegue, no de esta funcion. Ver el tiempo medido en
    tests/test_busqueda_mensajes_base.py.

    Devuelve el FRAGMENTO, no el mensaje entero: lo que la pantalla necesita
    para decidir si abrir la conversacion. Las notas internas entran --quien
    busca es del equipo-- y viajan marcadas con su rol.

    LA VISTA SE FILTRA ANTES DEL TOPE (11/11/2026, auditoria H2). Hasta hoy
    esta funcion cortaba en 30 y la pantalla escondia DESPUES los de prueba:
    con 30 coincidencias del simulador mas recientes que la de un cliente, la
    Bandeja decia «Ningun mensaje contiene X» habiendo uno real. Ahora la vista
    ('operativo' | 'pruebas' | 'todos') entra al CTE y los 30 son de la vista
    pedida. La definicion de canal real es una sola, nucleo/canales/canal.REALES,
    la misma que marca 'canal_operativo' en la cola.
    """
    if vista not in VISTAS_BUSQUEDA:
        raise ValueError("vista de busqueda desconocida")
    from nucleo.canales.canal import REALES

    limite = max(1, min(int(limite), BUSQUEDA_MENSAJES_TOPE))
    # El canal vive en la conversacion, no en el mensaje: se filtra con
    # '= any(array(subconsulta))'. NO con 'in (subconsulta)': medido el
    # 11/11/2026, con 'in' el planificador volvio al bucle anidado -- un
    # recorrido de mensajes POR CONVERSACION real, el mismo defecto que el CTE
    # vino a quitar --. El array es un InitPlan: las conversaciones se leen una
    # vez y los mensajes se recorren una sola vez (lo afirma el plan de
    # tests/test_busqueda_mensajes_base.py). Un canal NULL no es real: cae en
    # «pruebas», igual que 'canal in REALES'.
    por_canal, params_canal = "", ()
    if vista != "todos":
        condicion = ("cv.canal = any(%s::text[])" if vista == "operativo"
                     else "coalesce(cv.canal, '') <> all(%s::text[])")
        por_canal = ("\n                   and m.conversation_id = any(array("
                     "select cv.id from asistente.conversations cv"
                     " where cv.organization_id = %s and " + condicion + "))")
    with sesion(tenant) as (cur, org):
        if por_canal:
            params_canal = (org, sorted(REALES))
        cur.execute(
            # PRIMERO LOS 30 MENSAJES, DESPUES SUS CONVERSACIONES. Escrita como
            # un join directo, el planificador -- con la RLS de por medio --
            # eligio un nested loop con las conversaciones afuera y recorrio
            # la tabla de mensajes UNA VEZ POR CONVERSACION: medido el
            # 11/11/2026 contra 200.000 mensajes, 4 recorridos de 256 ms =
            # 1.026 ms. El CTE materializado obliga a un solo recorrido y a
            # unir solo las 30 filas que quedan.
            """with hallados as materialized (
                 select m.id, m.conversation_id, m.rol, m.creado_en, m.contenido
                 from asistente.messages m
                 where m.organization_id = %s
                   and m.rol = any(%s)
                   and m.contenido ilike %s escape '\\'""" + por_canal + """
                 order by m.creado_en desc, m.id
                 limit %s
               )
               select h.id as mensaje_id, h.conversation_id, h.rol, h.creado_en,
                      h.contenido, c.nombre_cliente, c.usuario_externo, c.estado, c.canal
               from hallados h
               join asistente.conversations c
                 on c.id = h.conversation_id and c.organization_id = %s
               order by h.creado_en desc, h.id""",
            (org, list(ROLES_BUSCABLES), _patron_ilike(q), *params_canal, limite, org))
        filas = cur.fetchall()
    salida = []
    for f in filas:
        f = dict(f)
        f["fragmento"] = _fragmento(f.pop("contenido") or "", q)
        f["es_nota"] = f.get("rol") == "nota"
        salida.append(f)
    return salida


def mensajes_de(tenant: str, conversation_id: str) -> dict:
    """
    El encabezado de una conversacion puntual (para el detalle de la
    bandeja) mas su hilo de mensajes en orden. `conversacion` viene None si
    el id no existe o no es de este tenant -- el llamador decide si eso es
    un 404.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select id, canal, usuario_externo, rol_efectivo, estado,
                      escalada_a_humano, necesita_atencion_humana,
                      motivo_escalamiento, caso_id, etiqueta,
                      actualizado_en, conservar, conservar_motivo, conservar_por,
                      atendida_manual, atendida_por, tomada_por, tomada_en,
                      id_cliente, nombre_cliente, datos_sesion,
                      -- El ticket del sistema del ISP que abrio esta
                      -- conversacion (12/11/2026). La pantalla ya lo pintaba
                      -- (CasePanel, la cabecera) pero nunca llegaba: solo
                      -- viajaba en la cola. Es un identificador, no un dato
                      -- del cliente, y sale de la misma fila.
                      ticket_operativo,
                      -- El control del relevo (B3): la pantalla recibe el
                      -- control EFECTIVO ya calculado (api.py), no la regla.
                      relevo_version, control, control_motivo,
                      asignada_a_usuario_id, asignada_a_nombre, aviso_relevo,
                      -- «En espera» (29/10/2026): para que la pantalla diga
                      -- que se espera y desde cuando. La nota es de quien
                      -- atiende, no del cliente.
                      pendiente_interno_desde, pendiente_interno_nota,
                      pendiente_interno_hasta,
                      -- T22: a que area se escalo y con que nota, para quien
                      -- la recibe.
                      area_destino, area_destino_nota, area_destino_en,
                      -- Lo que el modelo ya habia escrito al escalar y hasta
                      -- ahora solo viajaba a la descripcion del ticket. Es lo
                      -- que arma el resumen de arriba en el detalle: que
                      -- queria el cliente, que no se pudo comprobar y que
                      -- falta hacer.
                      escalada_en, resumen, escalada_no_comprobado,
                      escalada_siguiente_paso,
                      -- Cuando escribio el CLIENTE por ultima vez. No es lo
                      -- mismo que 'actualizado_en' ni que el ultimo mensaje
                      -- del hilo, y la diferencia es justamente el bug facil
                      -- de esta funcionalidad: la ventana de 24 h de WhatsApp
                      -- la abre el cliente, y solo el. Si esto mirara
                      -- cualquier mensaje, cada respuesta nuestra --o del
                      -- asistente-- renovaria la ventana en la pantalla
                      -- mientras Meta la considera cerrada, y el operador
                      -- descubriria la verdad recien cuando Enviar falla, que
                      -- es exactamente lo que se viene a evitar.
                      (select max(u.creado_en) from asistente.messages u
                        where u.conversation_id = conversations.id
                          and u.organization_id = conversations.organization_id
                          and u.rol = 'user') as ultimo_mensaje_cliente,
                      -- La MISMA hora, pero del NUMERO y no de esta
                      -- conversacion (21/10/2026, T21). Escribirle a un chat
                      -- cerrado abre una conversacion nueva que todavia no
                      -- tiene ningun mensaje del cliente: medida por
                      -- conversacion, su ventana daba "no se sabe" y la
                      -- pantalla dejaba mandar texto libre a alguien que no
                      -- escribe hace dias. Meta la cuenta por numero.
                      (select max(u.creado_en) from asistente.messages u
                         join asistente.conversations o
                           on o.id = u.conversation_id
                          and o.organization_id = u.organization_id
                        where u.organization_id = conversations.organization_id
                          and u.rol = 'user'
                          and o.canal = conversations.canal
                          and o.usuario_externo = conversations.usuario_externo
                      ) as ultimo_mensaje_cliente_numero,
                      -- Las etiquetas del equipo del CHAT (11/11/2026): las
                      -- mismas que muestra la fila de la cola, para que el
                      -- selector de la conversacion arranque con lo que hay.
                      coalesce((select et.claves from asistente.etiquetas_de_chat et
                                 where et.organization_id = conversations.organization_id
                                   and et.canal = conversations.canal
                                   and et.usuario_externo = conversations.usuario_externo),
                               '{}'::text[]) as etiquetas_del_equipo,
                      leida_hasta,
                      (atendida_manual or exists (
                           select 1 from asistente.messages h
                            where h.conversation_id = conversations.id
                              and h.rol = 'humano')) as atendida
               from asistente.conversations
               where organization_id = %s and id = %s""",
            (org, conversation_id))
        conversacion = cur.fetchone()
        if not conversacion:
            return {"conversacion": None, "mensajes": []}

        cur.execute(_SQL_MENSAJES, (org, conversation_id))
        return {"conversacion": dict(conversacion), "mensajes": [dict(f) for f in cur.fetchall()]}


def creado_en_de(tenant: str, ids) -> dict:
    """
    {id: creado_en} de esas conversaciones. Lo necesita la bandeja por chat
    (proyeccion.agrupar_por_numero): el representante de un chat se elige por
    CUANDO NACIO cada conversacion, nunca por 'actualizado_en', que lo mueve el
    propio cierre. Es una consulta aparte a proposito: ultima_actividad() la
    usa tambien el detector de seguimientos y no cambia.
    """
    ids = [str(i) for i in ids or []]
    if not ids:
        return {}
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select id, creado_en from asistente.conversations
               where organization_id = %s and id = any(%s::uuid[])""",
            (org, ids))
        return {str(f["id"]): f["creado_en"] for f in cur.fetchall()}


TRAMOS_POR_PAGINA = 5


def hilo_del_numero(tenant: str, conversation_id: str, *, antes: str | None = None,
                    limite: int = TRAMOS_POR_PAGINA) -> dict | None:
    """
    La VENTANA DEL CHAT (21/10/2026, contrato §4.5): las conversaciones
    ANTERIORES del mismo numero -- mismo canal y mismo usuario_externo, dentro
    de la empresa --, con sus mensajes, de la mas vieja a la mas nueva. La
    conversacion pedida ('ancla') NO viene: esa la trae mensajes_de().

    Pagina por conversacion: 'antes' es el id de la mas vieja ya mostrada, y
    se devuelven hasta 'limite' anteriores a ella. None si el ancla no existe o
    no es de esta empresa.

    Cada tramo trae lo que dibuja la marca de cierre, y SOLO lo registrado:
    la hora del evento 'cerrada' (no 'actualizado_en': T18 lo fija cuando
    llega el mensaje de la conversacion SIGUIENTE, y otros escritores lo mueven
    despues del cierre), 'cerrada_por_tipo' y el desenlace. 'desenlace_nota'
    NO viaja: es texto libre del operador. Un cierre sin esos datos (T18,
    legado) se dibuja como "Conversacion cerrada", sin inventar el motivo.

    Un usuario_externo vacio no es un chat: solo el ancla, sin anteriores.
    """
    limite = max(1, min(int(limite or TRAMOS_POR_PAGINA), TRAMOS_POR_PAGINA))
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select canal, usuario_externo from asistente.conversations
               where organization_id = %s and id = %s""", (org, conversation_id))
        ancla = cur.fetchone()
        if not ancla:
            return None
        cur.execute(
            """select c.id, c.estado, c.creado_en, c.cerrada_por_tipo, c.desenlace_codigo,
                      c.id_cliente,
                      (select max(e.creado_en) from asistente.relevo_eventos e
                        where e.organization_id = c.organization_id
                          and e.conversation_id = c.id and e.tipo = 'cerrada') as cerrada_en,
                      exists (select 1 from asistente.sincronizaciones_externas s
                               where s.organization_id = c.organization_id
                                 and s.conversation_id = c.id
                                 and s.estado <> 'hecha') as sincronizacion_pendiente
               from asistente.conversations c
               where c.organization_id = %s
                 and (c.id = %s
                      or (%s::text is not null and %s::text <> ''
                          and c.canal = %s and c.usuario_externo = %s))
               order by c.creado_en, c.id""",
            (org, conversation_id, ancla["usuario_externo"], ancla["usuario_externo"],
             ancla["canal"], ancla["usuario_externo"]))
        todas = [dict(f) for f in cur.fetchall()]
        ids = [str(f["id"]) for f in todas]
        fin = ids.index(str(conversation_id))
        if antes:
            fin = ids.index(str(antes)) if str(antes) in ids[:fin] else 0
        ini = max(0, fin - limite)
        # UN NUMERO QUE CAMBIO DE DUENO (revisor de PII, 21/10/2026): si una
        # conversacion anterior quedo verificada como OTRO cliente que la
        # pedida, se marca -- sin decir quien: el id del cliente no viaja. Sin
        # esto, la pantalla rotulaba los mensajes de otra persona con el nombre
        # del cliente de ahora.
        cliente_ancla = todas[ids.index(str(conversation_id))].get("id_cliente")
        tramos = []
        for f in todas[ini:fin]:
            cur.execute(_SQL_MENSAJES, (org, f["id"]))
            cid = str(f["id"])
            cerrada = f["estado"] == "cerrada"
            tramos.append({
                "conversacion": {
                    "id": cid, "estado": f["estado"], "creado_en": f["creado_en"],
                    "cierre": ({"por": f["cerrada_por_tipo"], "en": f["cerrada_en"],
                                "desenlace": f["desenlace_codigo"]} if cerrada else None),
                    "sincronizacion_pendiente": bool(f["sincronizacion_pendiente"]),
                    "otro_cliente": bool(f.get("id_cliente") and cliente_ancla
                                         and str(f["id_cliente"]) != str(cliente_ancla)),
                },
                "mensajes": [{**dict(m), "conversation_id": cid} for m in cur.fetchall()],
            })
        abiertas = sorted((f for f in todas if f["estado"] == "abierta"),
                          key=lambda f: f["creado_en"], reverse=True)
        mas_reciente = abiertas[0] if abiertas else todas[-1]
        # LAS POSTERIORES AL ANCLA (auditor independiente, 21/10/2026). El
        # representante es la abierta mas reciente, que no siempre es la
        # ultima: con dos abiertas, si la nueva se cierra queda una cerrada
        # DESPUES de la abierta vieja. La fila del chat mostraba su ultimo
        # mensaje y la ventana no lo tenia en ningun lado. No se dibujan
        # dentro del hilo -- lo que se escribe va al ancla, y mezclar debajo
        # una conversacion cerrada lo haria leer como respuesta --: se dicen,
        # con su enlace.
        posteriores = [str(f["id"]) for f in todas[ids.index(str(conversation_id)) + 1:]]
        return {"ancla": str(conversation_id), "canal": ancla["canal"],
                "mas_reciente_id": str(mas_reciente["id"]),
                "abiertas": [str(f["id"]) for f in abiertas],
                "posteriores": posteriores,
                "tramos": tramos, "hay_anteriores": ini > 0,
                "antes": tramos[0]["conversacion"]["id"] if tramos else None,
                "total_tramos": len(todas)}


def datos_del_chat(tenant: str, conversation_id: str) -> dict | None:
    """
    Canal, numero y la ultima vez que el CLIENTE escribio por ese numero, en
    cualquiera de sus conversaciones. Es lo que T21 necesita para saber si
    puede mandar texto libre (la ventana de 24 h de WhatsApp es del numero).

    Y, para responder desde un CASO: el ticket del ISP de esta conversacion y
    la abierta mas reciente del chat (por creado_en, como el representante),
    o None.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select c.canal, c.usuario_externo, c.estado, c.ticket_operativo,
                      (select max(u.creado_en) from asistente.messages u
                         join asistente.conversations o
                           on o.id = u.conversation_id
                          and o.organization_id = u.organization_id
                        where u.organization_id = c.organization_id
                          and u.rol = 'user'
                          and o.canal = c.canal
                          and o.usuario_externo = c.usuario_externo
                      ) as ultimo_mensaje_cliente_numero,
                      (select a.id from asistente.conversations a
                        where a.organization_id = c.organization_id
                          and a.estado = 'abierta'
                          and coalesce(c.usuario_externo, '') <> ''
                          and a.canal = c.canal
                          and a.usuario_externo = c.usuario_externo
                        order by a.creado_en desc, a.id desc
                        limit 1) as abierta_id
               from asistente.conversations c
               where c.organization_id = %s and c.id = %s""", (org, conversation_id))
        fila = cur.fetchone()
        return dict(fila) if fila else None


def tasa_escalamiento(tenant: str, dias: int) -> dict:
    """
    Cuantas conversaciones de los ultimos N dias terminaron escaladas, y por
    que motivo -- agregado en SQL (count()), no traido fila por fila para
    contarlo en Python (mismo principio que PRD.md 12.5: el codigo calcula).

    Nace de medir si 'escalamiento.intentar_resolver_antes' (la vuelta extra
    antes de pasar a un humano, agregada el 15/08/2026) esta funcionando en
    la poblacion real y no solo en las dos conversaciones que se revisaron a
    mano ese dia. Mismo concepto que la 'tasa de escalada' que reporta
    Intercom Fin como metrica de primera clase -- ver investigacion de
    agosto 2026 sobre el rubro.

    Cuenta TODA conversacion en el periodo (escalada o no), asi que el
    'total' de abajo incluye las que el asistente resolvio solo -- es lo que
    hace que la proporcion tenga sentido. No filtra por rol: en Rapilink hoy
    solo hay roles 'cliente_final' con posibilidad de escalar (ver
    nucleo/canales/api.py::atender_turno, que ya restringe la evaluacion a
    'orientado_a == cliente_final'), asi que toda fila que llega con
    'escalada_a_humano' es de un cliente.

    Solo canales reales (30/10/2026): hasta ese dia el 'total' sumaba el
    simulador y el asistente interno, que no son clientes, y la tasa salia
    diluida por conversaciones de prueba. Misma regla que el tablero de
    capacidad (nucleo/persistencia/capacidad.py).
    """
    from nucleo.canales.canal import REALES

    with sesion(tenant) as (cur, org):
        cur.execute(
            """select escalada_a_humano, motivo_escalamiento,
                      nullif(trim(coalesce(escalada_siguiente_paso, '')), '')
                          is not null as con_siguiente_paso,
                      count(*) as n
                 from asistente.conversations
                where organization_id = %s
                  and canal = any(%s::text[])
                  and creado_en >= now() - (%s || ' days')::interval
                group by escalada_a_humano, motivo_escalamiento,
                         con_siguiente_paso""",
            (org, sorted(REALES), dias))
        filas = [dict(f) for f in cur.fetchall()]

    total = sum(f["n"] for f in filas)
    escaladas = sum(f["n"] for f in filas if f["escalada_a_humano"])
    por_motivo: dict[str, int] = {}
    # Cuantas de las escaladas llegan con el relevo escrito. Hacer el campo
    # obligatorio en el esquema del evaluador (08/09/2026) garantiza que la
    # CLAVE exista, no que traiga contenido: con escalar=true y el campo
    # vacio el esquema queda conforme y quien toma el caso sigue sin saber
    # que le falta hacer. Esto es lo que distingue "mejoro el formato" de
    # "mejoro el contenido". Linea base para comparar: 0 de 52.
    con_paso = 0
    # Desglosado POR MOTIVO y no solo en total, porque no a todas las escaladas
    # se les exige relevo: a una forzada por una herramienta no hay de donde
    # sacarselo, y meterlas en el mismo denominador haria ver mal al evaluador
    # aunque este funcionando bien. Quien clasifica es el CLI, que si conoce
    # la config del tenant (forzado.motivos_que_no_elige_el_modelo); aca solo
    # se cuenta -- este modulo no deberia tener que saber que motivo es de
    # quien.
    relevo_por_motivo: dict[str, dict[str, int]] = {}
    for f in filas:
        if f["escalada_a_humano"]:
            motivo = f["motivo_escalamiento"] or "(sin motivo registrado)"
            por_motivo[motivo] = por_motivo.get(motivo, 0) + f["n"]
            casilla = relevo_por_motivo.setdefault(motivo, {"con": 0, "sin": 0})
            casilla["con" if f["con_siguiente_paso"] else "sin"] += f["n"]
            if f["con_siguiente_paso"]:
                con_paso += f["n"]

    return {"total": total, "escaladas": escaladas,
            "tasa": (escaladas / total) if total else 0.0,
            "con_siguiente_paso": con_paso,
            "sin_siguiente_paso": escaladas - con_paso,
            "relevo_por_motivo": relevo_por_motivo,
            "por_motivo": por_motivo}


def preguntas_sin_respuesta(tenant: str, dias: int,
                            incluir_revisadas: bool = False) -> list[dict]:
    """
    Preguntas que el asistente no pudo responder con el corpus (el RAG no
    encontro ningun fragmento por encima del umbral de similitud) en los
    ultimos N dias -- agregado en SQL, no traido fila por fila (mismo
    principio que PRD.md SS12.5).

    asistente.unanswered_queries se llena sola desde hace meses (ver
    nucleo/recuperacion/busqueda.py) pero nadie la habia leido -- es la
    primera funcion que lo hace. Cada fila es, segun su propio comentario en
    el esquema, "un hueco en la documentacion del cliente".

    Se agrupa por texto EXACTO normalizado (minusculas, sin espacios de
    mas): agarra duplicados literales, no reformulaciones del mismo tema
    ("no tengo señal en el tv" vs "se me fue la señal" quedan separadas).
    Agrupar por significado exigiria clustering semantico -- una version
    futura, no esta. Ordenado por cuantas veces se repitio la MISMA
    pregunta: la que mas se repite es la que mas vale la pena escribir en
    el manual primero.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select lower(trim(pregunta)) as pregunta_normalizada,
                      count(*) as n,
                      min(mejor_similitud) as peor_similitud,
                      max(creado_en) as ultima_vez,
                      (array_agg(pregunta order by creado_en desc))[1]
                        as pregunta_ejemplo,
                      (array_agg(rol_solicitante order by creado_en desc))[1]
                        as rol_ejemplo,
                      -- El ultimo conteo de fragmentos que ese rol podia ver.
                      -- Un 0 dice que el fallo fue de PERMISOS y no de
                      -- recuperacion: no se arregla calibrando el umbral.
                      (array_agg(chunks_elegibles order by creado_en desc))[1]
                        as elegibles
                 from asistente.unanswered_queries
                where organization_id = %s
                  and creado_en >= now() - (%s || ' days')::interval
                  and (%s or not revisada)
                group by pregunta_normalizada
                order by n desc, ultima_vez desc""",
            (org, dias, incluir_revisadas))
        return [dict(f) for f in cur.fetchall()]


def marcar_escalada(tenant: str, conversation_id: str, motivo: str,
                    caso_id: str | None, etiqueta: str | None,
                    necesita_atencion_humana: bool = True,
                    resumen: str = "", no_comprobado: str = "",
                    siguiente_paso: str = "",
                    nombre_caso: str = "", descripcion_caso: str = "") -> None:
    """
    Registra que la conversacion paso a un humano: la marca escalada, guarda
    por que (una de escalamiento.activar_si) y el caso/etiqueta que resulto
    -- ver nucleo/seguimiento/escalamiento.py, el unico llamador. Filtra
    tambien por organization_id aunque 'id' ya es unico: mismo estilo
    defensivo que el resto de este archivo.

    'necesita_atencion_humana' es independiente de 'escalada_a_humano': toda
    escalada crea ticket y pausa el bot igual, pero no toda escalada exige
    que alguien del equipo entre ya mismo (ver supabase/202608131420_necesita_atencion_humana.sql).
    Decide el filtro "Sin atender" del frontend, nada mas.

    'escalada_en' se sella una sola vez (coalesce): si la misma conversacion
    vuelve a pasar por aca --se re-evalua al retomar-- el reloj no se
    reinicia. Lo que la cola necesita saber es desde cuando espera esta
    persona, no cuando fue la ultima vez que el motor lo confirmo.

    'resumen': el modelo ya lo redacta al evaluar la escalada, y hasta hoy
    solo iba a la descripcion del ticket. Guardarlo aca no cuesta una llamada
    mas y es lo que deja que la bandeja diga de que se trata cada caso sin
    abrirlo. No cierra la conversacion -- eso lo hace guardar_resumen(), que
    es otra cosa: aquel resume una conversacion TERMINADA. Si mas tarde se
    cierra, aquel reemplaza a este, que es lo correcto: es mas completo.
    """
    with sesion(tenant) as (cur, org):
        #  Cuando y quien (01/12/2026): ver _hay_columnas_del_resumen.
        sello = _hay_columnas_del_resumen(cur)
        cur.execute(
            """update asistente.conversations
               set escalada_a_humano = true, motivo_escalamiento = %s,
                   caso_id = %s, etiqueta = %s,
                   necesita_atencion_humana = %s, actualizado_en = now(),
                   escalada_en = coalesce(escalada_en, now()),
                   resumen = coalesce(nullif(%s, ''), resumen),
                   escalada_no_comprobado = coalesce(nullif(%s, ''),
                                                     escalada_no_comprobado),
                   escalada_siguiente_paso = coalesce(nullif(%s, ''),
                                                      escalada_siguiente_paso)"""
            + (_SELLO_DEL_RESUMEN if sello else "") + """
               where organization_id = %s and id = %s""",
            (motivo, caso_id, etiqueta, necesita_atencion_humana,
             (resumen or "").strip(), (no_comprobado or "").strip(),
             (siguiente_paso or "").strip(),
             *(_valores_del_sello((resumen or "").strip(), "escalada", None)
               if sello else ()),
             org, conversation_id))

        # B4: si el CRM no devolvio caso, la intencion queda ENCOLADA en la
        # misma transaccion que la marca de escalada. Antes de esto el except
        # de escalar() la mandaba al log y se perdia: la conversacion quedaba
        # escalada, visible en la bandeja, y sin caso -- y nadie se enteraba
        # hasta que alguien lo buscaba a mano.
        #
        # La clave se deriva de (conversacion, tipo): reintentar la misma
        # escalada no encola dos veces el mismo efecto. Y 'datos_intencion'
        # lleva solo lo minimo para rehacerlo, nunca el texto del cliente.
        if not caso_id:
            encolar_sincronizacion(
                cur, org, conversation_id, tipo="crear_caso",
                clave=f"crear_caso:{conversation_id}",
                datos={"motivo": motivo, "etiqueta": etiqueta,
                       # El nombre canonico es la idempotencia: lleva el
                       # conversation_id y es unico por organizacion. Sin el,
                       # el reconciliador no puede preguntar si ya existe.
                       "nombre_caso": (nombre_caso or "").strip(),
                       "descripcion": (descripcion_caso or "").strip()})


def guardar_ticket_operativo(tenant: str, conversation_id: str,
                             ticket: str) -> None:
    """
    Deja anotado que ticket abrio esta conversacion en el sistema del ISP.

    Ese numero ya se escribia dentro de la descripcion del caso del CRM, pero
    como texto suelto: servia para leerlo y para nada mas. Guardado aca se
    puede responder y cerrar ese ticket desde el codigo cuando la persona
    responde o el caso termina (ver nucleo/seguimiento/operativo.py).

    Nunca rompe el turno: el ticket YA se creo, y no poder anotarlo no es
    motivo para tumbar la respuesta al cliente.
    """
    if not ticket:
        return
    try:
        with sesion(tenant) as (cur, org):
            cur.execute(
                """update asistente.conversations set ticket_operativo = %s
                   where organization_id = %s and id = %s""",
                (str(ticket), org, conversation_id))
    except Exception as e:
        registrar("persistencia", "no se pudo anotar el ticket operativo", ticket=ticket,
                  conversation_id=id_interno(conversation_id), error=e)


def atendida_por_humano(tenant: str, conversation_id: str) -> bool:
    """
    Si alguien del equipo ya le respondio al cliente en esta conversacion.

    Misma definicion que usa la bandeja: la marca explicita, o un mensaje
    escrito por una persona.

    Decide si un "ok" del cliente puede cerrar el caso. Sin esto, el 28/08/2026
    un cliente contesto "ok" al aviso del propio asistente --"tu pedido quedo
    registrado"-- y se cerro todo: la conversacion, el caso y el ticket, con el
    cambio de clave sin hacer y sin que ninguna persona hubiera escrito nunca.
    Un "ok" a nadie no confirma nada.
    """
    try:
        with sesion(tenant) as (cur, org):
            cur.execute(
                """select (c.atendida_manual or exists (
                             select 1 from asistente.messages h
                              where h.conversation_id = c.id
                                and h.rol = 'humano')) as atendida
                   from asistente.conversations c
                   where c.organization_id = %s and c.id = %s""",
                (org, conversation_id))
            fila = cur.fetchone()
            return bool(fila and fila["atendida"])
    except Exception as e:
        registrar("persistencia", "no se pudo saber si la atendio una persona", error=e)
        # Fail-closed: ante la duda NO se cierra. Un caso abierto de mas lo
        # cierra alguien; uno cerrado de menos deja al cliente sin el cambio.
        return False


def guardar_verificacion_pendiente(tenant: str, conversation_id: str,
                                   herramienta: str, pendiente: dict) -> None:
    """
    Anota que una accion quedo sin comprobar. Ver
    supabase/202609021130_verificacion_accion.sql.

    Nunca rompe el turno: la accion YA se ejecuto, y no poder anotarla no es
    motivo para tumbarle la respuesta al cliente. Lo que se pierde si esto
    falla es la comprobacion, y queda dicho en el log.
    """
    try:
        with sesion(tenant) as (cur, org):
            cur.execute(
                """insert into asistente.verificaciones_accion
                     (organization_id, conversation_id, herramienta,
                      espera_segundos, max_intentos, medicion_previa)
                   values (%s, %s, %s, %s, %s, %s)""",
                (org, conversation_id, herramienta,
                 int(pendiente.get("espera_segundos") or 0),
                 int(pendiente.get("max_intentos") or 1),
                 json.dumps(pendiente.get("medicion_previa"), ensure_ascii=False)))
    except Exception as e:
        registrar("verificacion", "no se pudo anotar la pendiente", herramienta=herramienta,
                  conversation_id=id_interno(conversation_id), error=e)


def verificacion_pendiente_de(tenant: str, conversation_id: str) -> dict | None:
    """
    La verificacion sin resolver de esta conversacion, si la hay.

    Devuelve tambien 'vencida': si ya paso el plazo y por lo tanto medir de
    nuevo significa algo. El candado de cierre mira la fila entera; quien va a
    medir mira 'vencida'.
    """
    try:
        with sesion(tenant) as (cur, org):
            cur.execute(
                """select id, herramienta, espera_segundos, max_intentos,
                          intentos, medicion_previa, ejecutada_en,
                          (now() >= ejecutada_en
                           + make_interval(secs => espera_segundos)) as vencida
                     from asistente.verificaciones_accion
                    where organization_id = %s and conversation_id = %s
                      and estado = 'VERIFICACION_PENDIENTE'
                    order by ejecutada_en
                    limit 1""",
                (org, conversation_id))
            fila = cur.fetchone()
            return dict(fila) if fila else None
    except Exception as e:
        registrar("verificacion", "no se pudo leer la pendiente", error=e)
        return None


def verificaciones_vencidas(tenant: str, margen_segundos: int, limite: int) -> list[dict]:
    """
    Las verificaciones pendientes cuyo plazo ya paso hace mas de
    'margen_segundos', con lo que hace falta para volver a medir sin el
    cliente: la identidad y los identificadores tecnicos que guardo la
    conversacion (10/11/2026, reloj).

    El margen deja primero a la conversacion: si el cliente escribe, su turno
    la resuelve con la nota al modelo; el reloj solo toma las que nadie va a
    resolver porque el cliente no volvio.

    Levanta si no puede leer: quien llama es el reloj, que aisla cada trabajo
    y lo dice en su informe. Una lista vacia por un error se leeria como "no
    habia nada que cerrar".
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select v.id, v.herramienta, v.conversation_id, v.intentos,
                      v.max_intentos, v.medicion_previa,
                      c.id_cliente, c.nombre_cliente, c.datos_sesion, c.estado
                 from asistente.verificaciones_accion v
                 join asistente.conversations c
                   on c.organization_id = v.organization_id
                  and c.id = v.conversation_id
                where v.organization_id = %s
                  and v.estado = 'VERIFICACION_PENDIENTE'
                  and now() >= v.ejecutada_en
                                + make_interval(secs => v.espera_segundos + %s)
                order by v.ejecutada_en
                limit %s""",
            (org, int(margen_segundos), int(limite)))
        return [dict(f) for f in cur.fetchall()]


def resolver_verificacion(tenant: str, verificacion_id: str, estado: str,
                          por_que: str, medicion_posterior: dict | None,
                          intentos: int) -> None:
    """
    Guarda el resultado de haber medido. Si el estado sigue siendo pendiente
    solo sube el contador de intentos y la ultima medicion -- el plazo se
    cuenta desde la ejecucion, no desde el ultimo intento.
    """
    from nucleo.seguimiento import verificacion_accion

    try:
        with sesion(tenant) as (cur, org):
            cur.execute(
                """update asistente.verificaciones_accion
                      set estado = %s, por_que = %s, medicion_posterior = %s,
                          intentos = %s,
                          verificada_en = case when %s then now() else null end
                    where organization_id = %s and id = %s""",
                (estado, por_que[:400],
                 json.dumps(medicion_posterior, ensure_ascii=False),
                 intentos, estado in verificacion_accion.TERMINALES,
                 org, verificacion_id))
    except Exception as e:
        registrar("verificacion", "no se pudo guardar el resultado", error=e)


def ticket_operativo_de(tenant: str, conversation_id: str) -> str | None:
    """El ticket del sistema del ISP que abrio esta conversacion, si abrio uno."""
    try:
        with sesion(tenant) as (cur, org):
            cur.execute(
                """select ticket_operativo from asistente.conversations
                   where organization_id = %s and id = %s""",
                (org, conversation_id))
            fila = cur.fetchone()
            return fila["ticket_operativo"] if fila else None
    except Exception as e:
        registrar("persistencia", "no se pudo leer el ticket operativo", error=e)
        return None


def marcar_caso(tenant: str, conversation_id: str, caso: str | None,
                etiqueta: str = "") -> None:
    """
    Guarda de QUE es esta conversacion (uno de 'manual.casos' del tenant, ver
    supabase/202608180923_caso_conversacion.sql). Se llama en CADA turno, no solo al
    escalar: la clasificacion cambia mientras la conversacion se aclara -- un
    "me quede sin servicio" empieza sin caso, pasa por 'no_internet' y
    termina en 'sin_senal_tv' cuando el cliente dice que es la television. La
    ultima gana, que es la que describe de verdad el caso.

    No pisa con NULL: si un turno no trajo clasificacion (el evaluador fallo,
    o el tenant no declaro casos), se conserva la que ya habia en vez de
    borrarla. Perder una clasificacion buena por un turno mudo seria peor que
    no tenerla.

    'etiqueta' viaja junto porque sale de la MISMA llamada al evaluador y
    tenia el mismo problema, medido el 15/09/2026: se guardaba solo dentro de
    marcar_escalada, asi que una conversacion que el asistente resolvia solo
    la calculaba y la tiraba. Resultado sobre 178 conversaciones reales -- 62
    sin etiquetar (34.8%), mientras 'caso_manual' si estaba en casi todas. Es
    exactamente el agujero que este mismo comentario describe arriba para
    'caso_manual', un campo mas tarde.

    Importa para algo concreto: un supervisor no puede priorizar lo que no
    sabe nombrar, y con dos de cada tres conversaciones sin nombre no hay
    tablero que sirva.

    Se guarda con 'coalesce' y no a secas: una escalada posterior escribe la
    suya via marcar_escalada, y un turno mudo no puede borrar la que ya habia
    -- mismo criterio que 'caso'.

    Nunca lanza: esto es una etiqueta para la bandeja, no parte de la
    respuesta al cliente -- mismo criterio que registrar_llamada_herramienta.
    """
    if not caso and not (etiqueta or "").strip():
        return
    try:
        with sesion(tenant) as (cur, org):
            cur.execute(
                """update asistente.conversations
                      set caso_manual = coalesce(nullif(%s, ''), caso_manual),
                          etiqueta = coalesce(nullif(%s, ''), etiqueta),
                          actualizado_en = now()
                    where organization_id = %s and id = %s""",
                (caso or "", (etiqueta or "").strip(), org, conversation_id))
    except Exception as e:
        registrar("persistencia", "no se pudo guardar el caso de la conversacion",
                  conversation_id=id_interno(conversation_id), error=e)


def conversaciones_ia_inactivas(tenant: str, horas: int, *, corte=None,
                                cohorte: str = "normal",
                                limite: int | None = None,
                                rol_de_entrada: str | None = None) -> list[dict]:
    """
    Las que atendio SOLO el asistente y quedaron en silencio.

    POR QUE HACIA FALTA OTRA CONSULTA
    ---------------------------------
    'conversaciones_sin_respuesta' (mas abajo) exige 'escalada_a_humano'. Las
    que nunca se escalaron no entran ahi, y NINGUN otro camino las cierra:
    quedan abiertas para siempre. Medido contra produccion el 22/09/2026 --
    151 conversaciones en ese estado, 145 de ellas sin un solo mensaje en mas
    de una semana. Y sigue pasando: de las 4 creadas en las ultimas 24 h, las
    4 estaban ahi.

    EL ULTIMO MENSAJE TIENE QUE SER DEL ASISTENTE
    ---------------------------------------------
    Es la guarda que importa. Si el ultimo lo escribio el CLIENTE, lo que hay
    es una pregunta sin contestar -- cerrarla seria enterrar trabajo sin hacer
    con cara de trabajo terminado, el mismo error que la consulta de al lado
    evita con su condicion de "ya atendida".

    NO SE LE ESCRIBE AL CLIENTE AL CERRAR
    -------------------------------------
    'cerrar_todo' usa su 'texto' solo para comentar el ticket del ISP, y estas
    no tienen ticket ni caso: nunca se escalaron. Se cierra la fila y nada mas.
    Avisarle a alguien que dejo de escribir hace una semana que "su caso se
    cerro" es un mensaje que nadie pidio.

    QUE BLOQUEA EL CIERRE
    ---------------------
    Trabajo durable todavia ligado a esta conversacion: una accion propuesta
    sin resolver, una sincronizacion externa que no se sabe si ocurrio, un
    pendiente interno, un proximo paso anotado, o una marca de conservar.
    Medido el mismo dia: hoy ninguna de las 151 tiene nada de eso, asi que
    estas guardas no filtran nada todavia -- estan por lo que puede pasar
    cuando el volumen suba, no por lo que hay.

    Un caso del CRM o un ticket abierto NO bloquean por si solos: son
    expedientes aparte y cerrar la conversacion no los cierra (ver la
    docstring de transiciones.cerrar).

    LAS DOS COHORTES
    ----------------
    'corte' es la frontera temporal (rollout_cutoff). Se compara contra la
    ULTIMA ACTIVIDAD, no contra la fecha de creacion:

      cohorte='normal'   ultima actividad >= corte. Lo que entro a la regla
                         despues de activarla. Se cierra solo.
      cohorte='backlog'  ultima actividad < corte. Lo que ya estaba. NO se
                         toca salvo que alguien habilite el backfill, y
                         entonces de a lotes, mas antiguas primero.

    Sin 'corte' devuelve vacio, en las dos cohortes. Fail-closed: desplegar
    este codigo no puede empezar a cerrar conversaciones sin que alguien haya
    elegido desde cuando.

    Una conversacion vieja que VOLVIO A HABLAR despues del corte es flujo
    normal, no backlog: entro a la regla por la puerta de adelante.

    'limite' solo tiene sentido en el backlog -- el flujo normal no se acota,
    porque son las pocas del dia y acotarlas dejaria trabajo sin hacer sin
    que nadie se entere.
    """
    if corte is None:
        return []
    if cohorte not in ("normal", "backlog"):
        raise ValueError(f"cohorte desconocida: {cohorte!r}")
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select c.id, c.caso_id, c.ticket_operativo, c.usuario_externo,
                      c.nombre_cliente
               from asistente.conversations c
               where c.organization_id = %s
                 and c.estado <> 'cerrada'
                 -- Nunca pidio una persona.
                 and not coalesce(c.escalada_a_humano, false)
                 and not coalesce(c.necesita_atencion_humana, false)
                 -- Nadie se hizo cargo.
                 and coalesce(c.tomada_por, '') = ''
                 and not coalesce(c.atendida_manual, false)
                 -- El asistente sigue teniendo el control.
                 and coalesce(c.control, 'ia') = 'ia'
                 -- SIN RASTRO EN SISTEMAS EXTERNOS, y esto no es cosmetico:
                 -- es lo que hace que este barrido SI se pueda programar.
                 -- 'cerrar_vencidas' esta fuera del reloj a proposito porque
                 -- no es idempotente bajo concurrencia -- dos pasadas
                 -- simultaneas publican el texto de cierre DOS VECES en el
                 -- ticket del proveedor (ver nucleo/reloj.py). Sin ticket ni
                 -- caso, 'cerrar_todo' no hace ninguna llamada externa y lo
                 -- unico que queda es 'transiciones.cerrar', que ya es
                 -- idempotente (una cerrada devuelve 'ya_cerrada').
                 --
                 -- Medido el 22/09/2026: de las 147 elegibles, 0 tenian
                 -- ticket y 0 tenian caso. Se exige igual en vez de confiar
                 -- en ese cero: una que aparezca con ticket pertenece a las
                 -- reglas del OTRO barrido, no a estas.
                 and c.ticket_operativo is null
                 and c.caso_id is null
                 -- Sin una accion de resolucion registrada (guarda anti-limbo,
                 -- 26/09/2026): si la banda 'sin_gestion' de la Bandeja esta
                 -- encendida, lo que nunca salio del rol de entrada con un
                 -- pedido real NO se cierra solo -- lo cierra una persona con
                 -- motivo (T17). Cerrarlo por plazo afirmaria "el cliente no
                 -- respondio" sobre una conversacion que nadie atendio, y
                 -- vaciaria la banda antes de que alguien la viera. Con la
                 -- banda apagada (rol_de_entrada = null) se barre como siempre:
                 -- exceptuar sin mostrar seria dejarlas abiertas para siempre.
                 -- El cast evita el IndeterminateDatatype de psycopg 3.
                 and (%s::text is null
                      or c.rol_efectivo is distinct from %s::text
                      or (select count(*) from asistente.messages mc
                           where mc.conversation_id = c.id and mc.rol = 'user') < 2)
                 -- Trabajo durable pendiente: cualquiera de estos la salva.
                 and c.pendiente_interno_desde is null
                 and coalesce(c.escalada_siguiente_paso, '') = ''
                 and not coalesce(c.conservar, false)
                 and not exists (
                       select 1 from asistente.acciones_propuestas a
                        where a.conversation_id = c.id
                          and a.estado in ('propuesta', 'pendiente'))
                 and not exists (
                       select 1 from asistente.sincronizaciones_externas s
                        where s.conversation_id = c.id
                          and s.estado in ('pendiente', 'desconocida'))
                 -- El ultimo mensaje VISIBLE es del asistente. Las notas
                 -- internas ('humano' sin salida al cliente) no cuentan: no
                 -- son turno de nadie en la conversacion.
                 and (select m.rol from asistente.messages m
                       where m.conversation_id = c.id
                         and m.rol in ('user', 'assistant')
                       order by m.creado_en desc limit 1) = 'assistant'
                 -- Y hace mas del plazo que nadie escribe.
                 and coalesce(
                       (select max(m.creado_en) from asistente.messages m
                         where m.conversation_id = c.id),
                       c.creado_en) < now() - make_interval(hours => %s)
                 -- LA FRONTERA. Misma expresion de "ultima actividad" que
                 -- arriba, con el signo que corresponde a cada cohorte.
                 and coalesce(
                       (select max(m.creado_en) from asistente.messages m
                         where m.conversation_id = c.id),
                       c.creado_en) {comparacion} %s
               order by c.actualizado_en
               {limite}""".format(
                comparacion=">=" if cohorte == "normal" else "<",
                # Mas antiguas primero ya lo da el 'order by'; el limite solo
                # se aplica al backlog (ver la docstring).
                limite="limit %s" if (limite and cohorte == "backlog") else ""),
            (org, rol_de_entrada, rol_de_entrada, int(horas), corte)
            + ((int(limite),) if (limite and cohorte == "backlog") else ()))
        return [dict(f) for f in cur.fetchall()]


def conversaciones_sin_respuesta(tenant: str, horas: int) -> list[dict]:
    """
    Las conversaciones escaladas donde el cliente lleva 'horas' sin escribir.

    Se cuenta desde el ULTIMO mensaje DEL CLIENTE, no desde el ultimo mensaje
    de la conversacion: si se midiera contra este, cada respuesta que manda el
    equipo estiraria el plazo, y una conversacion donde solo escribe el equipo
    no se cerraria nunca -- que es exactamente la que hay que cerrar.

    Una conversacion sin ningun mensaje del cliente (raro, pero posible si se
    creo desde otra pantalla) cuenta desde que se creo, para que tampoco quede
    colgada para siempre.
    """
    if not horas or horas <= 0:
        return []
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select c.id, c.caso_id, c.ticket_operativo, c.usuario_externo,
                      c.nombre_cliente
               from asistente.conversations c
               where c.organization_id = %s
                 and c.escalada_a_humano
                 and c.estado <> 'cerrada'
                 -- Solo las que YA atendio alguien del equipo. Una que nadie
                 -- toco todavia no esta esperando al cliente: esta esperando
                 -- al equipo, y cerrarla por tiempo enterraria trabajo sin
                 -- hacer con cara de trabajo terminado. Misma definicion de
                 -- "atendida" que usa la bandeja, unas lineas mas arriba.
                 and (c.atendida_manual or exists (
                        select 1 from asistente.messages h
                         where h.conversation_id = c.id and h.rol = 'humano'))
                 and coalesce(
                       (select max(m.creado_en) from asistente.messages m
                         where m.conversation_id = c.id and m.rol = 'user'),
                       c.creado_en) < now() - make_interval(hours => %s)
               order by c.actualizado_en""",
            (org, int(horas)))
        return [dict(f) for f in cur.fetchall()]


def cerrar_conversacion(tenant: str, conversation_id: str) -> None:
    """
    Marca la conversacion como 'cerrada' -- señal de bandeja, no un reinicio
    real: no toca la sesion en memoria del canal (historial, nivel de
    verificacion, ver nucleo/canales/api.py). El proximo mensaje del mismo
    usuario_externo abre una fila nueva (el 'where estado = 'abierta'' de
    registrar_mensaje ya no la encuentra), pero el modelo sigue teniendo el
    contexto completo -- misma logica que un ticket que se cierra y se
    reabre sin perder el historial.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """update asistente.conversations
               set estado = 'cerrada', actualizado_en = now()
               where organization_id = %s and id = %s""",
            (org, conversation_id))


def identificar_cliente(tenant: str, conversation_id: str,
                        id_cliente: str, nombre: str | None,
                        datos: dict | None = None) -> None:
    """
    Guarda a QUIEN corresponde esta conversacion, resuelto por
    nucleo.modelo.motor._ejecutar_confirmacion -- no el identificador crudo
    del canal (eso ya vive en usuario_externo), sino el cliente real.

    Se llama en CADA turno una vez verificada la sesion (nucleo/canales/
    api.py::atender_turno): es un UPDATE idempotente, no hay costo en
    repetirlo. Antes de esto, Sesion.id_cliente vivia solo en memoria del
    proceso del motor y se perdia en cada reinicio -- /conversaciones nunca
    tenia con que mostrar un nombre, solo el BSUID o telefono crudo.

    'datos_sesion' se FUSIONA (||), no se reemplaza. Antes se pisaba entero, y
    eso alcanzaba mientras esta fuera la unica funcion que lo escribia. Ya no
    lo es: guardar_estado_routing() escribe ahi las areas visitadas, y con un
    reemplazo la primera verificacion posterior a una derivacion las borraba
    -- justo el dato que existe para que el cliente no rebote entre areas.

    CONTRATO, y no es un detalle: 'datos' tiene que traer TODOS los campos de
    identidad, con None incluido, no solo los que tienen valor. Con la fusion,
    una clave omitida NO se borra: conserva el valor anterior. Si una segunda
    verificacion en la misma conversacion resuelve a otro cliente que no tiene
    'sn_onu', omitirlo dejaria el serial del cliente ANTERIOR pegado a la
    identidad del nuevo -- y las herramientas que identifican la ONU por ese
    serial diagnosticarian el equipo de otra persona, sin ningun error a la
    vista. Mandandolo como None, el '||' lo sobrescribe. Quien llama arma el
    diccionario en nucleo/canales/api.py::atender_turno.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """update asistente.conversations
               set id_cliente = %s, nombre_cliente = %s,
                   datos_sesion = datos_sesion || %s::jsonb
               where organization_id = %s and id = %s""",
            (id_cliente, nombre, json.dumps(datos or {}), org, conversation_id))


def guardar_estado_routing(tenant: str, conversation_id: str,
                           datos: dict | None = None) -> None:
    """
    El estado de routing que tiene que sobrevivir a un reinicio del motor --
    hoy solo las areas por las que ya paso la conversacion (ver
    Sesion.CAMPOS_ROUTING_PERSISTIBLES).

    Va por su propia puerta y no por identificar_cliente() porque se escribe
    en otro momento: al DERIVAR, que ocurre antes de que nadie verifique nada.
    Colgarlo de la verificacion habria dejado sin anti-rebote justo a las
    conversaciones que todavia no tienen identidad resuelta.

    Misma columna ('datos_sesion') y misma fusion con '||': las dos puertas
    escriben claves distintas del mismo JSONB y ninguna puede pisar a la otra.
    Sin columna nueva ni migracion -- ver el comentario de
    supabase/202608151253_datos_sesion.sql sobre por que esa columna es JSONB.
    """
    if not datos:
        return                      # nada que guardar: no se toca la fila
    with sesion(tenant) as (cur, org):
        cur.execute(
            """update asistente.conversations
               set datos_sesion = datos_sesion || %s::jsonb
               where organization_id = %s and id = %s""",
            (json.dumps(datos), org, conversation_id))


def caso_de_conversacion(tenant: str, conversation_id: str) -> str | None:
    """
    El caso del CRM al que se derivo esta conversacion, o None si no se
    derivo. Lo usa nucleo/canales/api.py para saber contra que caso preguntar
    si el humano ya termino, y asi poder despausar al asistente.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select caso_id from asistente.conversations
               where organization_id = %s and id = %s""",
            (org, conversation_id))
        fila = cur.fetchone()
        return str(fila["caso_id"]) if fila and fila["caso_id"] else None


def agregar_mensaje_humano(tenant: str, conversation_id: str,
                           contenido: str, autor: str, *,
                           autor_usuario_id: str,
                           clave_idempotencia: str | None = None,
                           solo_canal: str | None = None) -> dict | None:
    """
    Un agente humano responde directo en el hilo, sin pasar por el modelo --
    para una conversacion ya escalada (marcar_escalada le puso caso_id), que
    a partir de ahi la sigue una persona, no el bot. 'rol' se guarda como
    'assistant' a proposito: es el mismo lado del canal que el cliente ya
    viene viendo, humano o bot no cambia esa columna, solo quien redacto.

    Devuelve None si la conversacion no existe o no es de este tenant -- el
    llamador (nucleo/canales/api.py) decide si eso es un 404.

    Si existe, devuelve {'canal', 'usuario_externo', 'ticket_operativo'}: por
    donde hay que hacerle llegar el mensaje al cliente, y en que ticket del
    sistema del ISP hay que copiarlo. Guardarlo en la base no se lo entrega a
    nadie -- una respuesta que se ve en la bandeja pero nunca sale es peor que
    un error visible, porque el agente cree que ya atendio.

    El ticket viaja aca y no en una consulta aparte porque es la misma fila:
    pedirla dos veces para leer una columna mas es una ida a la base por cada
    respuesta que escribe una persona.

    AUTOR, ORIGEN E IDEMPOTENCIA (B2)
    ---------------------------------
    'autor' (nombre) y 'autor_usuario_id' son obligatorios: sin ellos,
    AutorInvalido y nada se escribe. La fila queda con origen = 'humano'.

    'clave_idempotencia' la genera quien compone el mensaje. Si ya existe una
    fila con esa clave en esta conversacion, NO se inserta otra: se devuelve
    la existente con 'existente': True y su 'estado_entrega', y quien llama
    decide si reintentar la entrega (solo si fallo). Antes, cada "Reintentar"
    insertaba una copia del mensaje.

    'solo_canal': si la conversacion no es de ese canal, CanalNoAdmite ANTES
    de insertar. La plantilla lo usa: guardaba la fila y recien despues
    descubria que la conversacion no era de WhatsApp (D16).
    """
    nombre, usuario = validar_autor(autor, autor_usuario_id)
    clave = (clave_idempotencia or "").strip() or None
    with sesion(tenant) as (cur, org):
        # FOR UPDATE y el estado, en la MISMA transaccion del insert (I22,
        # 21/10/2026): la guarda de la ruta ya lo miro, pero entre esa lectura
        # y este insert cabe un cierre. Con la fila bloqueada, un cierre que
        # llega despues espera a que este mensaje este guardado -- y uno que
        # llego antes se ve aca.
        cur.execute(
            """select canal, usuario_externo, ticket_operativo, estado
               from asistente.conversations
               where organization_id = %s and id = %s
               for update""",
            (org, conversation_id))
        fila = cur.fetchone()
        if not fila:
            return None
        if fila["estado"] != "abierta":
            raise ConversacionCerrada("la conversacion se cerro antes de guardar el mensaje")
        fila = {k: fila[k] for k in ("canal", "usuario_externo", "ticket_operativo")}
        if solo_canal is not None and fila["canal"] != solo_canal:
            raise CanalNoAdmite(
                f"la conversacion es del canal '{fila['canal']}', no '{solo_canal}'")

        # 'pendiente' solo si hay a donde entregarlo. En el simulador o la API
        # no hay entrega que esperar, y dejarlo en NULL es lo honesto: la
        # pantalla no dibuja un estado que nunca va a cambiar.
        cur.execute(
            """insert into asistente.messages
                 (organization_id, conversation_id, rol, contenido,
                  estado_entrega, origen, autor_usuario_id, autor_nombre,
                  clave_idempotencia)
               values (%s, %s, 'assistant', %s, %s, 'humano', %s, %s, %s)
               on conflict (organization_id, conversation_id, clave_idempotencia)
                 where clave_idempotencia is not null
               do nothing
               returning id""",
            (org, conversation_id, contenido,
             "pendiente" if fila["canal"] == "whatsapp" else None,
             usuario, nombre, clave))
        insertada = cur.fetchone()
        if insertada is None:
            # La clave ya estaba: es un reintento del MISMO mensaje.
            cur.execute(
                """select id, estado_entrega from asistente.messages
                   where organization_id = %s and conversation_id = %s
                     and clave_idempotencia = %s""",
                (org, conversation_id, clave))
            previa = cur.fetchone()
            return {**dict(fila), "mensaje_id": previa["id"], "existente": True,
                    "estado_entrega": previa["estado_entrega"]}
        mensaje_id = insertada["id"]
        autor = nombre
        # Y queda marcada como atendida por una persona. No es cosmetico:
        # dos reglas dependen de saberlo -- el cierre por confirmacion del
        # cliente (que no vale si nadie le contesto todavia) y el barrido por
        # plazo vencido (que solo cierra lo que alguien ya atendio).
        #
        # El mensaje se guarda con rol 'assistant' a proposito, asi que la
        # marca tiene que ir aparte: sin esto, responder desde el ticket no
        # dejaba ninguna huella de que hubo una persona atras.
        cur.execute(
            """update asistente.conversations
               set actualizado_en = now(), atendida_manual = true,
                   atendida_por = coalesce(nullif(%s, ''), atendida_por)
               where id = %s""",
            (autor or "", conversation_id))
        # La fila entera, no dos campos elegidos a mano: agregarle una columna
        # al select y olvidarse de este return deja al llamador sin el dato y
        # sin ningun error -- paso el 28/08/2026 con 'ticket_operativo', y la
        # copia al ticket del ISP no se hacia sin que nada lo dijera.
        #
        # 'mensaje_id' se suma aparte: quien llama tiene que poder sellar el
        # wamid en ESTA fila cuando WhatsApp le responda, y sin el id habria
        # que adivinar cual de los mensajes de la conversacion es.
        return {**dict(fila), "mensaje_id": mensaje_id, "existente": False,
                "estado_entrega": "pendiente" if fila["canal"] == "whatsapp" else None}


def agregar_nota_interna(tenant: str, conversation_id: str, contenido: str,
                         autor: str, *, autor_usuario_id: str) -> str | None:
    """
    Una nota que el equipo se deja a si mismo. NO se le envia a nadie.

    POR QUE ES UN ROL PROPIO Y NO UN MENSAJE MARCADO
    ------------------------------------------------
    La garantia de que una nota no salga al cliente tiene que ser
    ESTRUCTURAL, no una bandera que alguien puede olvidar mirar. Con rol
    'nota' no existe ningun camino que la entregue: las dos rutas de envio
    (texto y multimedia) llaman a agregar_mensaje_humano(), que escribe rol
    'assistant' y despues entrega. Esta funcion no entrega nada porque no
    tiene con que.

    Tampoco entra al historial que ve el modelo: ese historial vive en
    memoria (nucleo/canales/api.py::_sesiones) y se arma con lo que pasa por
    el turno, no leyendo esta tabla. Una nota no pasa por ningun turno.

    Y NO marca la conversacion como atendida: escribir una nota no es
    haberle contestado a quien espera. Es la diferencia entre dejar
    anotado algo y hacerse cargo del caso.

    Devuelve el id de la nota, o None si la conversacion no existe.

    Autor obligatorio, como en agregar_mensaje_humano (AutorInvalido). El
    contenido conserva el prefijo "(autor)" que la pantalla ya muestra; el
    autor ademas queda en sus columnas (origen = 'humano').
    """
    nombre, usuario = validar_autor(autor, autor_usuario_id)
    with sesion(tenant) as (cur, org):
        cur.execute(
            """insert into asistente.messages
                 (organization_id, conversation_id, rol, contenido,
                  origen, autor_usuario_id, autor_nombre)
               select %s, %s, 'nota', %s, 'humano', %s, %s
                where exists (select 1 from asistente.conversations
                               where organization_id = %s and id = %s)
               returning id""",
            (org, conversation_id, f"({nombre}) {contenido}",
             usuario, nombre, org, conversation_id))
        fila = cur.fetchone()
        return fila["id"] if fila else None


# Lo que se guarda cuando WhatsApp respondio bien pero sin decir con que id:
# no se puede confirmar la entrega ni casar un acuse, y tampoco es un fallo.
SIN_IDENTIFICADOR = ("WhatsApp aceptó la petición pero no devolvió el id del "
                     "mensaje: no se puede confirmar la entrega.")


class ResultadoEntrega(str, Enum):
    ACTUALIZADO = "actualizado"
    YA_APLICADO = "ya_aplicado"
    REGRESIVO = "regresivo"
    NO_ENCONTRADO = "no_encontrado"


def adquirir_salida_whatsapp(tenant: str, clave: str, *, proposito: str,
                              mensaje_id: str | None = None,
                              conversation_id: str | None = None) -> bool:
    """Adquiere una sola vez el derecho durable a hacer el POST a Meta."""
    if not (clave or "").strip():
        raise ValueError("la salida de WhatsApp necesita clave de idempotencia")
    with sesion(tenant) as (cur, org):
        cur.execute(
            """insert into asistente.whatsapp_salidas
                 (organization_id, clave_idempotencia, mensaje_id,
                  conversation_id, proposito)
               values (%s, %s, %s, %s, %s)
               on conflict (organization_id, clave_idempotencia) do nothing
               returning clave_idempotencia""",
            (org, clave, mensaje_id, conversation_id, proposito))
        return cur.fetchone() is not None


def salida_whatsapp(tenant: str, clave: str) -> dict | None:
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select estado, wamid, error from asistente.whatsapp_salidas
               where organization_id = %s and clave_idempotencia = %s""", (org, clave))
        fila = cur.fetchone()
        return dict(fila) if fila else None


def resolver_salida_whatsapp(tenant: str, clave: str, resultado: str,
                              wamid: str | None = None,
                              error: str | None = None) -> bool:
    """Sella una salida sin message asociado (avisos automaticos/proactivos)."""
    with sesion(tenant) as (cur, org):
        cur.execute(
            """update asistente.whatsapp_salidas
               set estado = %s, wamid = %s, error = %s,
                   estado_entrega = case when %s::text is not null then 'enviado' end,
                   resuelto_en = clock_timestamp()
               where organization_id = %s and clave_idempotencia = %s
                 and estado = 'adquirido'""",
            (resultado, wamid, error, wamid, org, clave))
        escrita = cur.rowcount == 1
        if escrita and wamid:
            cur.execute(
                """select estado, error from asistente.whatsapp_acuses_pendientes
                   where organization_id = %s and wamid = %s for update""", (org, wamid))
            acuse = cur.fetchone()
            if acuse:
                cur.execute(
                    """update asistente.whatsapp_salidas
                       set estado_entrega = %s,
                           error_entrega = coalesce(%s, error_entrega)
                       where organization_id = %s and clave_idempotencia = %s""",
                    (acuse["estado"], acuse["error"], org, clave))
                cur.execute(
                    """delete from asistente.whatsapp_acuses_pendientes
                       where organization_id = %s and wamid = %s""", (org, wamid))
        return escrita


def _aplicar_acuse_pendiente(cur, org: str, mensaje_id: str, wamid: str) -> None:
    cur.execute(
        """select estado, error from asistente.whatsapp_acuses_pendientes
           where organization_id = %s and wamid = %s for update""", (org, wamid))
    acuse = cur.fetchone()
    if not acuse:
        return
    cur.execute(
        """update asistente.messages
           set estado_entrega = %s, error_entrega = coalesce(%s, error_entrega)
           where organization_id = %s and id = %s""",
        (acuse["estado"], acuse["error"], org, mensaje_id))
    cur.execute(
        """delete from asistente.whatsapp_acuses_pendientes
           where organization_id = %s and wamid = %s""", (org, wamid))


def marcar_envio(tenant: str, mensaje_id: str, wamid: str | None,
                 error: str | None = None, *, clave_salida: str | None = None,
                 resultado: str | None = None) -> bool:
    """
    Cierra el circuito del envio: o salio (y quedo su wamid, con el que
    despues se casan los acuses), o no salio y se guarda por que.

    Se separa del insert a proposito. Guardar y entregar son dos cosas, y el
    orden --guardar primero-- existe para que un fallo de entrega nunca borre
    lo que la persona escribio. Este es el segundo paso de ese mismo criterio.

    Devuelve True solo si la fila quedo escrita. Nunca lanza, pero TAMPOCO
    oculta: quien llama recibe False y decide. Medido el 16/09/2026 en
    produccion: esta funcion fallaba en TODAS las llamadas desde que existe
    (el 'case when %s is null' no tiene tipo para psycopg 3 y PostgreSQL lo
    rechaza con IndeterminateDatatype), se tragaba el error, y ningun mensaje
    humano paso nunca de 'pendiente'. Un exito que no quedo guardado no es un
    exito: la devolucion a la IA (T6 del contrato del relevo) depende de este
    valor.

    El estado lo decide Python y no el SQL, para no depender de que el servidor
    infiera el tipo de un parametro suelto:
      - con error ............. 'fallido'  (la pantalla ofrece reintentar)
      - con wamid ............. 'enviado'  (los acuses lo pueden alcanzar)
      - sin error y sin wamid . 'pendiente' con SIN_IDENTIFICADOR. NO 'fallido':
        Meta no lo rechazo y pudo haberlo entregado, y 'fallido' ofreceria
        reintentar -- el cliente recibiria el mensaje dos veces.

    'error' tiene que venir ya saneado por quien llama: se guarda y se muestra
    tal cual, y nunca puede ser la respuesta cruda de una API externa.
    """
    if resultado == "incierto":
        estado = "desconocido"
    elif error is not None:
        estado = "fallido"
    elif wamid:
        estado = "enviado"
    else:
        estado, error = "pendiente", SIN_IDENTIFICADOR
    try:
        with sesion(tenant) as (cur, org):
            cur.execute(
                """update asistente.messages
                   set wamid = coalesce(%s::text, wamid),
                       estado_entrega = %s::text,
                       error_entrega = %s::text
                   where organization_id = %s and id = %s""",
                (wamid, estado, error, org, mensaje_id))
            escrita = cur.rowcount == 1
            if escrita and wamid:
                _aplicar_acuse_pendiente(cur, org, mensaje_id, wamid)
            if clave_salida:
                cur.execute(
                    """update asistente.whatsapp_salidas
                       set estado = %s, wamid = %s, error = %s,
                           resuelto_en = clock_timestamp()
                       where organization_id = %s and clave_idempotencia = %s
                         and estado = 'adquirido'""",
                    (resultado or ("aceptado" if wamid else "rechazado"),
                     wamid, error, org, clave_salida))
    except Exception as e:
        registrar("entrega", "NO se pudo anotar el envio", mensaje=id_interno(mensaje_id),
                  estado=estado, error=e)
        return False
    if not escrita:
        registrar("entrega", "NO se anoto el envio: la fila no existe o no es de esta empresa",
                  mensaje=id_interno(mensaje_id), estado=estado)
    return escrita


# El orden en que puede avanzar un mensaje. Los acuses de Meta NO llegan
# ordenados -- un 'delivered' puede entrar despues de un 'read'-- y sin esto
# un mensaje ya leido volveria a decir "entregado".
_RANGO_ENTREGA = {"pendiente": 0, "enviado": 1, "entregado": 2, "leido": 3,
                  "fallido": 4}


def contenido_de_wamid(tenant: str, wamid: str, canal: str,
                       usuario_externo: str) -> str | None:
    """
    El texto del mensaje que lleva ese wamid, o None -- SOLO si es del mismo
    chat (canal + numero) de quien reacciona.

    Existe para las reacciones (11/11/2026): Meta dice A QUE mensaje reacciono
    el cliente solo por su wamid, y un 👍 se entiende distinto segun lo que se
    le habia preguntado. Lo que sale de aca va al modelo como contexto del
    turno. Acotado al chat y no solo a la empresa (revisor de PII, H2): un
    wamid de la conversacion de OTRO cliente metido en este turno le podria
    repetir a uno lo que se le dijo al otro. WhatsApp hoy no deja reaccionar
    fuera del propio chat; la base no depende de eso.
    """
    if not wamid or not usuario_externo:
        return None
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select m.contenido from asistente.messages m
               join asistente.conversations c
                 on c.id = m.conversation_id and c.organization_id = m.organization_id
               where m.organization_id = %s and m.wamid = %s and m.contenido is not null
                 and c.canal = %s and c.usuario_externo = %s
               limit 1""", (org, wamid, canal, usuario_externo))
        fila = cur.fetchone()
    return fila["contenido"] if fila else None


def marcar_entrega(tenant: str, wamid: str, estado: str,
                   error: str | None = None) -> ResultadoEntrega:
    """
    Un acuse de WhatsApp, aplicado al mensaje que lo produjo.

    'fallido' es el rango mas alto y por eso pisa a cualquier otro: si Meta
    dice que no se pudo entregar, eso es lo ultimo que se sabe del mensaje
    aunque antes hubiera dicho 'enviado'.

    Si la salida aun no existe, conserva el mejor acuse tenant-scoped para que
    marcar_envio lo reconcilie atomicamente, y devuelve no_encontrado: no
    afirma haber actualizado una salida que todavia no pudo correlacionar.
    """
    rango = _RANGO_ENTREGA.get(estado)
    if rango is None:
        return ResultadoEntrega.NO_ENCONTRADO
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select estado_entrega from asistente.messages
               where organization_id = %s and wamid = %s for update""", (org, wamid))
        fila = cur.fetchone()
        tabla = "messages"
        if not fila:
            cur.execute(
                """select estado_entrega from asistente.whatsapp_salidas
                   where organization_id = %s and wamid = %s for update""", (org, wamid))
            fila = cur.fetchone()
            tabla = "whatsapp_salidas"
        if fila:
            actual = _RANGO_ENTREGA.get(fila["estado_entrega"], 0)
            if rango == actual:
                return ResultadoEntrega.YA_APLICADO
            if rango < actual:
                return ResultadoEntrega.REGRESIVO
            cur.execute(
                f"""update asistente.{tabla}
                    set estado_entrega = %s,
                        error_entrega = coalesce(%s, error_entrega)
                    where organization_id = %s and wamid = %s""",
                (estado, error, org, wamid))
            return ResultadoEntrega.ACTUALIZADO

        cur.execute(
            """insert into asistente.whatsapp_acuses_pendientes
                 (organization_id, wamid, estado, precedencia, error)
               values (%s, %s, %s, %s, %s)
               on conflict (organization_id, wamid) do update
                 set estado = excluded.estado,
                     precedencia = excluded.precedencia,
                     error = coalesce(excluded.error,
                                      asistente.whatsapp_acuses_pendientes.error),
                     actualizado_en = clock_timestamp()
               where excluded.precedencia >
                     asistente.whatsapp_acuses_pendientes.precedencia""",
            (org, wamid, estado, rango, error))
        return ResultadoEntrega.NO_ENCONTRADO


def agentes_de_colaborador(tenant: str, profile_id: str) -> list[str]:
    """
    Que agentes tiene asignados este empleado del CRM (ver
    supabase/202608132036_agentes_por_colaborador.sql). Lista vacia = ninguno, y quien
    llama debe tratarlo como "no accede", nunca como "accede a todos":
    fail-closed, igual que roles_permitidos en el corpus.

    'profile_id' es el perfil del CRM (public.profile), no un cliente final
    -- las filas de clientes lo tienen en NULL y no aparecen aca.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select rol from asistente.tenant_users
               where organization_id = %s and profile_id = %s and activo
               order by rol""",
            (org, profile_id))
        return [f["rol"] for f in cur.fetchall()]


def asignaciones_de_agentes(tenant: str) -> dict[str, list[str]]:
    """
    Todas las asignaciones del tenant: {profile_id: [agente, ...]}.

    Para la pantalla de asignacion, que cruza esto contra la lista de usuarios
    del CRM (esa la trae el frontend de la API de Django, no de aca: el motor
    no lee las tablas del CRM).
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select profile_id, rol from asistente.tenant_users
               where organization_id = %s and profile_id is not null and activo
               order by profile_id, rol""",
            (org,))
        salida: dict[str, list[str]] = {}
        for f in cur.fetchall():
            salida.setdefault(str(f["profile_id"]), []).append(f["rol"])
        return salida


def areas_de_colaboradores(tenant: str) -> dict[str, str]:
    """{profile_id: nombre de area} de todo el tenant."""
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select profile_id, area from asistente.area_colaborador
               where organization_id = %s""",
            (org,))
        return {str(f["profile_id"]): f["area"] for f in cur.fetchall()}


def guardar_area_colaborador(tenant: str, profile_id: str, area: str) -> None:
    """Un area vacia borra la fila: no todo el mundo pertenece a un area
    operativa (un administrador del sistema, por ejemplo), y guardar la cadena
    vacia haria que la pantalla mostrara un area en blanco como si fuera una."""
    with sesion(tenant) as (cur, org):
        if not (area or "").strip():
            cur.execute(
                """delete from asistente.area_colaborador
                   where organization_id = %s and profile_id = %s""",
                (org, profile_id))
            return
        cur.execute(
            """insert into asistente.area_colaborador
                   (organization_id, profile_id, area)
               values (%s, %s, %s)
               on conflict (organization_id, profile_id) do update
                   set area = excluded.area, actualizado_en = now()""",
            (org, profile_id, area.strip()))


def identidades_externas(tenant: str, sistema: str) -> dict[str, dict]:
    """
    Quien es cada colaborador dentro de un sistema externo:
    {profile_id: {"identificador": ..., "nombre_visible": ...}}.

    Se devuelve el nombre junto al identificador porque una pantalla que solo
    tiene el id no puede mostrar nada util, y volver a preguntarle a la API
    externa seria una llamada por persona.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select profile_id, identificador, nombre_visible
               from asistente.identidades_externas
               where organization_id = %s and sistema = %s""",
            (org, sistema))
        return {str(f["profile_id"]): {"identificador": f["identificador"],
                                       "nombre_visible": f["nombre_visible"] or ""}
                for f in cur.fetchall()}


def guardar_identidad_externa(tenant: str, profile_id: str, sistema: str,
                              identificador: str, nombre_visible: str = "") -> None:
    """
    Deja a este colaborador con ESTA identidad en ese sistema. Un identificador
    vacio la borra: es como se dice "esta persona ya no tiene cuenta alla", y
    sin eso la unica forma de deshacer una asignacion equivocada seria por SQL.
    """
    with sesion(tenant) as (cur, org):
        if not (identificador or "").strip():
            cur.execute(
                """delete from asistente.identidades_externas
                   where organization_id = %s and profile_id = %s and sistema = %s""",
                (org, profile_id, sistema))
            return
        cur.execute(
            """insert into asistente.identidades_externas
                   (organization_id, profile_id, sistema, identificador, nombre_visible)
               values (%s, %s, %s, %s, %s)
               on conflict (organization_id, profile_id, sistema) do update
                   set identificador = excluded.identificador,
                       nombre_visible = excluded.nombre_visible,
                       actualizado_en = now()""",
            (org, profile_id, sistema, identificador.strip(), (nombre_visible or "").strip()))


def asignar_agentes(tenant: str, profile_id: str, roles: list[str]) -> list[str]:
    """
    Deja a este colaborador con EXACTAMENTE los agentes de 'roles'.

    Borra y reinserta en una sola transaccion en vez de calcular el delta: la
    pantalla manda el estado completo de los checkboxes, asi que el delta seria
    reconstruir lo que el llamador ya sabe. Y borrar de verdad (no 'activo =
    false') mantiene la tabla legible -- una asignacion quitada no es historia
    que haga falta conservar, a diferencia de una conversacion.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """delete from asistente.tenant_users
               where organization_id = %s and profile_id = %s""",
            (org, profile_id))
        for rol in roles:
            cur.execute(
                """insert into asistente.tenant_users
                     (organization_id, profile_id, rol)
                   values (%s, %s, %s)""",
                (org, profile_id, rol))
        return list(roles)


def dar_de_baja(tenant: str, usuario_externo: str, canal: str = "whatsapp",
                motivo: str | None = None) -> None:
    """Registra que este numero no quiere mensajes proactivos. Idempotente:
    pedir baja dos veces no es un error."""
    with sesion(tenant) as (cur, org):
        cur.execute(
            """insert into asistente.canal_bajas
                 (organization_id, canal, usuario_externo, motivo)
               values (%s,%s,%s,%s)
               on conflict (organization_id, canal, usuario_externo)
                 do update set creado_en = now(), motivo = excluded.motivo""",
            (org, canal, usuario_externo, motivo))


def dar_de_alta(tenant: str, usuario_externo: str, canal: str = "whatsapp") -> bool:
    """Revierte la baja. Devuelve si habia una."""
    with sesion(tenant) as (cur, org):
        cur.execute(
            """delete from asistente.canal_bajas
               where organization_id = %s and canal = %s and usuario_externo = %s""",
            (org, canal, usuario_externo))
        return cur.rowcount > 0


def esta_de_baja(tenant: str, usuario_externo: str, canal: str = "whatsapp") -> bool:
    """Si este numero pidio no recibir mensajes proactivos.

    Se consulta ANTES de cualquier envio que inicie el sistema. Nunca antes de
    responderle a alguien que escribio: la baja bloquea la interrupcion, no la
    atencion -- ver supabase/202608121843_bajas_canal.sql."""
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select 1 from asistente.canal_bajas
               where organization_id = %s and canal = %s and usuario_externo = %s""",
            (org, canal, usuario_externo))
        return cur.fetchone() is not None


def leer_cache(tenant: str, herramienta: str, clave: str,
               vigencia_dias: int | None) -> dict | list | None:
    """Respuesta cacheada de una herramienta 'http' con cache=true (ver
    nucleo/config/schema.py:Herramienta y nucleo/modelo/motor.py), o None si
    no hay entrada o vencio. 'vigencia_dias' None = no vence nunca."""
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select respuesta, actualizado_en from asistente.herramientas_cache
               where organization_id = %s and herramienta = %s and clave = %s""",
            (org, herramienta, clave))
        fila = cur.fetchone()
        if not fila:
            return None
        if vigencia_dias is not None:
            vencio = fila["actualizado_en"] < datetime.now(timezone.utc) - timedelta(days=vigencia_dias)
            if vencio:
                return None
        return fila["respuesta"]


def guardar_cache(tenant: str, herramienta: str, clave: str, respuesta) -> None:
    """Guarda (o refresca) una entrada de cache. Nunca rompe el turno: un
    fallo aca no puede tumbar la respuesta que ya se le va a dar al
    cliente -- mismo criterio que registrar_llamada_herramienta."""
    try:
        with sesion(tenant) as (cur, org):
            cur.execute(
                """insert into asistente.herramientas_cache
                     (organization_id, herramienta, clave, respuesta, actualizado_en)
                   values (%s, %s, %s, %s, now())
                   on conflict (organization_id, herramienta, clave)
                   do update set respuesta = excluded.respuesta, actualizado_en = now()""",
                (org, herramienta, clave, json.dumps(respuesta, ensure_ascii=False)))
    except Exception as e:
        registrar("persistencia", "no se pudo guardar la cache", herramienta=herramienta, error=e)


# =============================================================================
#  INTERRUPTOR DE AUTONOMIA  --  ver nucleo/seguridad/interruptor.py
# =============================================================================
#  Estas funciones son lo unico que toca asistente.interruptor_autonomia. La
#  tabla SOLO SE AGREGA (a app_backend se le dieron 'select, insert' y nada
#  mas, ver supabase/202609151710_interruptor_autonomia.sql), asi que aca no
#  hay --ni puede haber-- un UPDATE.


def estado_autonomia(tenant: str) -> dict | None:
    """
    La transicion mas reciente del interruptor de esta empresa, o None si no
    hay ninguna fila.

    NO atrapa excepciones a proposito, al reves que casi todo lo demas de este
    modulo. Perder una fila de auditoria no puede tumbar un turno; no poder
    leer el interruptor SI tiene que frenar la accion. Quien llama
    (nucleo/seguridad/interruptor.py) convierte el fallo en bloqueo -- si el
    error se tragara aca, el bloqueo se volveria un permiso.

    Va con el timeout corto (SEGUNDOS_CONEXION_GATE): alguien esta esperando
    del otro lado de esta decision.
    """
    with sesion(tenant, connect_timeout=SEGUNDOS_CONEXION_GATE) as (cur, org):
        cur.execute(
            """select estado, estado_anterior, actor, motivo, creado_en
                 from asistente.interruptor_autonomia
                where organization_id = %s
                order by creado_en desc, id desc
                limit 1""", (org,))
        return cur.fetchone()


def estado_autonomia_de_organizacion(organization_id: str) -> dict | None:
    """
    Lo mismo, pero por organizacion en vez de por slug.

    Existe por el scheduler persistente: 'puerta.vencidos' devuelve
    'organization_id', no el slug, y traducirlo primero costaria una consulta
    de mas por cada candidato de cada tick.

    Se conecta SIN bajar de rol, igual que _organizacion(): la consulta nombra
    una sola organizacion explicitamente en el WHERE, y el proceso del
    coordinador no tiene un tenant fijado al que pertenecer.

    Mismo timeout corto que la lectura por slug: el coordinador la consulta por
    cada candidato de cada tick, y un tick que se cuelga en la primera empresa
    deja sin atender a todas las demas.
    """
    con = psycopg.connect(dsn(), connect_timeout=SEGUNDOS_CONEXION_GATE,
                          row_factory=dict_row)
    try:
        with con.cursor() as cur:
            # Ver la nota en sesion(): SET no acepta parametros, set_config si.
            # 'false' porque esta conexion no abre transaccion propia.
            cur.execute("select set_config('statement_timeout', %s, false)",
                        (str(SEGUNDOS_CONEXION_GATE * 1000),))
            cur.execute(
                """select estado, estado_anterior, actor, motivo, creado_en
                     from asistente.interruptor_autonomia
                    where organization_id = %s
                    order by creado_en desc, id desc
                    limit 1""", (organization_id,))
            return cur.fetchone()
    finally:
        con.close()


def registrar_transicion_autonomia(tenant: str, estado: str,
                                   estado_anterior: str | None,
                                   actor: str, motivo: str | None) -> dict:
    """
    Agrega una fila al interruptor. Devuelve la fila escrita.

    'estado_anterior' lo calcula quien llama, leyendo el estado vigente antes.
    Se guarda aunque sea deducible del historial: una consulta de auditoria no
    tiene por que reconstruir la transicion ordenando filas para saber que
    cambio.

    Tampoco atrapa: si esto falla, el operador tiene que enterarse de que su
    orden NO quedo registrada, en vez de creer que el interruptor esta tirado.

    BAJA A 'autonomia_operador', NO A 'app_backend'  (paso 10.12)
    -------------------------------------------------------------
    Es la UNICA funcion de este modulo que pide otro rol, y en eso consiste la
    segregacion: mover el interruptor es administracion, no runtime. Con
    'app_backend' el proceso del motor podia insertar 'activo' y reactivar la
    autonomia por su cuenta, sin pasar por cli/autonomia.py ni dejar actor y
    motivo. Medido en el paso 10.10, diseñado y probado en el 10.11.

    Al runtime le quedan DOS cosas y ninguna mas: LEER el estado, y la parada de
    emergencia 'asistente.autonomia_detener()', cuyo cuerpo tiene el estado
    escrito y no admite 'activo' por ninguna via.
    """
    with sesion(tenant, rol=ROL_OPERADOR_AUTONOMIA) as (cur, org):
        cur.execute(
            """insert into asistente.interruptor_autonomia
                 (organization_id, estado, estado_anterior, actor, motivo)
               values (%s, %s, %s, %s, %s)
               returning estado, estado_anterior, actor, motivo, creado_en""",
            (org, estado, estado_anterior, actor, motivo))
        return cur.fetchone()


def historial_autonomia(tenant: str, limite: int = 50) -> list[dict]:
    """El historial del interruptor, lo mas reciente primero."""
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select estado, estado_anterior, actor, motivo, creado_en
                 from asistente.interruptor_autonomia
                where organization_id = %s
                order by creado_en desc, id desc
                limit %s""", (org, limite))
        return cur.fetchall()


# =============================================================================
#  AUDITORIA DE AUTORIZACION  --  asistente.audit_log
# =============================================================================


def registrar_auditoria(tenant: str, actor: str, accion: str,
                        recurso: str | None, resultado: str,
                        motivo_denegacion: str | None = None) -> None:
    """
    Una fila en asistente.audit_log: quien pidio que, y si se le permitio.

    POR QUE ACA Y NO EN asistente.tool_calls
    ----------------------------------------
    'tool_calls' es la traza de UNA CONVERSACION -- es lo que muestra "ver
    proceso" en la bandeja, y se lee por conversation_id. Una accion autonoma
    del scheduler no tiene conversacion, asi que esa traza no puede ser su
    registro. 'audit_log' existe para esto exacto desde el esquema inicial del
    04/08/2026 (actor / accion / recurso / resultado permitido|denegado /
    motivo_denegacion) y estaba SIN USAR: cero filas, medidas el 15/09/2026.
    Este es su primer escritor -- no hay un tercer sistema de auditoria, hay
    uno que por fin se usa.

    Nunca rompe el turno, mismo criterio que registrar_llamada_herramienta:
    perder la fila no puede impedir que el bloqueo se aplique, porque el
    bloqueo ya se decidio antes de llegar aca.

    Y va con el timeout corto (SEGUNDOS_CONEXION_GATE) por la misma razon que
    la lectura: esta escritura ocurre mientras alguien espera el resultado del
    gate. Perder la fila ya se acepta como mal menor -- lo que no se puede
    aceptar es que ANOTAR el bloqueo cueste mas que decidirlo.
    """
    try:
        with sesion(tenant, connect_timeout=SEGUNDOS_CONEXION_GATE) as (cur, org):
            cur.execute(
                """insert into asistente.audit_log
                     (organization_id, actor, accion, recurso, resultado,
                      motivo_denegacion)
                   values (%s, %s, %s, %s, %s, %s)""",
                (org, actor, accion, recurso, resultado,
                 motivo_denegacion or None))
    except (Exception, SystemExit) as e:
        # SystemExit se atrapa a proposito, y NO es paranoia: dsn() lo levanta
        # cuando faltan los datos de conexion (ver nucleo/persistencia/
        # conexion.py, y la misma nota en nucleo/reloj.py). Sin esto, un motor
        # sin base configurada no se quedaba sin auditoria: se le moria el
        # turno entero al cliente por no poder ESCRIBIR una fila de registro.
        # Lo encontro la bateria existente, no una revision.
        registrar("auditoria", "no se pudo anotar la decision", accion=accion, error=e)


def auditoria_reciente(tenant: str, limite: int = 50) -> list[dict]:
    """Las ultimas decisiones de autorizacion -- para inspeccion y pruebas."""
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select actor, accion, recurso, resultado, motivo_denegacion,
                      creado_en
                 from asistente.audit_log
                where organization_id = %s
                order by creado_en desc
                limit %s""", (org, limite))
        return cur.fetchall()


# =============================================================================
#  OPERACIONES EXTERNAS  --  ver nucleo/seguridad/idempotencia.py
# =============================================================================


def reclamar_operacion_externa(tenant: str, clave: str, herramienta: str,
                               argumentos_hash: str, origen: str,
                               segundos_vencida: int,
                               reintentar_fallida: bool = False) -> dict:
    """
    Intenta quedarse con el derecho a ejecutar esta operacion. Devuelve
    {'decision': ..., 'fila': ...} y NO ejecuta nada.

    'decision' es una de:
      ejecutar    la operacion es tuya. Nadie mas la va a correr.
      repetida    ya se ejecuto con exito; en 'fila.respuesta' esta lo que
                  contesto el tercero la primera vez.
      en_curso    otro proceso la tiene tomada y todavia no vencio.
      rechazada   la misma clave llego con OTROS argumentos.
      fallida     termino en error antes, y no se autorizo el reintento.

    COMO SE GARANTIZA QUE SOLO UNO EJECUTE
    --------------------------------------
    Por la clave primaria (organization_id, clave), no por un lock en memoria
    ni por un chequeo previo. El INSERT con 'on conflict do nothing' es
    atomico: o devuelve fila --y entonces fue esta sesion la que la creo-- o no
    devuelve nada. Dos procesos simultaneos con la misma clave: el segundo
    espera en el indice unico hasta que el primero confirme, y despues ve la
    fila que el primero dejo. No hay ventana entre 'mirar' y 'crear' porque no
    se mira antes de crear.

    La transaccion termina al salir de sesion(), ANTES de que quien llama haga
    la llamada externa. Es a proposito: sostener la transaccion durante una
    llamada HTTP de hasta 15 s dejaria a cualquier otro proceso esperando en el
    indice todo ese rato.

    EL RESCATE POR VENCIMIENTO
    --------------------------
    Si el proceso muere entre la llamada y el registro del resultado, la fila
    queda en 'ejecutando' y la operacion no se podria reintentar nunca. Pasado
    'segundos_vencida' sin novedades, otra pasada se la queda y suma un
    intento. Lo que eso NO resuelve esta escrito en la migracion: si la llamada
    original llego al tercero, el reintento la repite. Desde este lado nadie
    puede saberlo.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """insert into asistente.operaciones_externas
                 (organization_id, clave, herramienta, argumentos_hash,
                  estado, origen, intentos)
               values (%s, %s, %s, %s, 'ejecutando', %s, 1)
               on conflict (organization_id, clave) do nothing
               returning clave, herramienta, estado, origen, intentos,
                         respuesta, error, creado_en""",
            (org, clave, herramienta, argumentos_hash, origen))
        fila = cur.fetchone()
        if fila is not None:
            return {"decision": "ejecutar", "fila": fila}

        # No la creamos nosotros: ya existia. 'for update' la fija mientras se
        # decide, para que dos rescates simultaneos no se la lleven los dos.
        cur.execute(
            """select clave, herramienta, argumentos_hash, estado, origen,
                      intentos, respuesta, error, creado_en, actualizado_en
                 from asistente.operaciones_externas
                where organization_id = %s and clave = %s
                for update""", (org, clave))
        previa = cur.fetchone()
        if previa is None:
            # Solo si alguien la borro entre el insert y el select. No deberia
            # poder pasar: app_backend no tiene DELETE sobre esta tabla.
            return {"decision": "rechazada", "fila": None,
                    "motivo": "la operacion desaparecio entre el alta y la lectura"}

        if previa["argumentos_hash"] != argumentos_hash:
            # NO se toca la fila existente. La legitima es la primera; la que
            # llega despues con otros argumentos es la que se rechaza.
            return {"decision": "rechazada", "fila": previa,
                    "motivo": "la misma clave ya se uso con otros argumentos"}

        if previa["estado"] == "exitosa":
            return {"decision": "repetida", "fila": previa}

        if previa["estado"] in ("ejecutando", "pendiente"):
            vencida = previa["actualizado_en"] < (
                datetime.now(timezone.utc) - timedelta(seconds=segundos_vencida))
            if not vencida:
                return {"decision": "en_curso", "fila": previa}
            cur.execute(
                """update asistente.operaciones_externas
                      set estado = 'ejecutando', intentos = intentos + 1,
                          actualizado_en = now()
                    where organization_id = %s and clave = %s
                    returning clave, herramienta, estado, origen, intentos,
                              respuesta, error, creado_en""", (org, clave))
            return {"decision": "ejecutar", "fila": cur.fetchone(),
                    "rescatada": True}

        # 'fallida': el reintento es una decision explicita de quien llama, no
        # algo que pase solo. Un reintento automatico sobre una mutacion que no
        # es idempotente es justo lo que esta tabla existe para evitar.
        if not reintentar_fallida:
            return {"decision": "fallida", "fila": previa}
        cur.execute(
            """update asistente.operaciones_externas
                  set estado = 'ejecutando', intentos = intentos + 1,
                      error = null, actualizado_en = now()
                where organization_id = %s and clave = %s
                returning clave, herramienta, estado, origen, intentos,
                          respuesta, error, creado_en""", (org, clave))
        return {"decision": "ejecutar", "fila": cur.fetchone(), "reintento": True}


def finalizar_operacion_externa(tenant: str, clave: str, estado: str,
                                respuesta=None, error: str | None = None) -> None:
    """
    Cierra la operacion con lo que contesto el tercero.

    Solo mueve filas que estan en 'ejecutando': si otro proceso la rescato por
    vencimiento, el dueño viejo ya no manda sobre ella y su resultado tardio no
    puede pisar el del dueño nuevo.

    Esta SI atrapa, y la asimetria con el reclamo es deliberada: fallar al
    RECLAMAR tiene que impedir la ejecucion, pero fallar al ANOTAR ocurre
    cuando la llamada externa ya salio -- ahi tumbar el turno no deshace nada,
    solo le suma un error al cliente. La fila queda en 'ejecutando' y vence
    sola.
    """
    try:
        with sesion(tenant) as (cur, org):
            cur.execute(
                """update asistente.operaciones_externas
                      set estado = %s, respuesta = %s, error = %s,
                          ejecutado_en = now(), actualizado_en = now()
                    where organization_id = %s and clave = %s
                      and estado = 'ejecutando'""",
                (estado,
                 json.dumps(respuesta, ensure_ascii=False, default=str)
                 if respuesta is not None else None,
                 error[:2000] if error else None,
                 org, clave))
    except (Exception, SystemExit) as e:
        # Igual que en registrar_auditoria: dsn() levanta SystemExit, que no es
        # una Exception. Y aca importa todavia mas -- si esto revienta, la
        # llamada externa YA SALIO, y tumbar el turno no la deshace.
        registrar("idempotencia", "no se pudo cerrar la operacion", error=e)


def operacion_externa(tenant: str, clave: str) -> dict | None:
    """Una operacion por su clave -- para inspeccion y para las pruebas."""
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select clave, herramienta, argumentos_hash, estado, origen,
                      intentos, respuesta, error, creado_en, ejecutado_en,
                      actualizado_en
                 from asistente.operaciones_externas
                where organization_id = %s and clave = %s""", (org, clave))
        return cur.fetchone()

def registrar_marca_tv_desconocida(tenant: str, conversation_id: str,
                                   marca: str) -> None:
    """
    Anota una marca de televisor que el cliente nombro y no tiene guia propia.

    La marca se guarda TAL CUAL la escribio: 'Sansung', 'LG smart', 'kalley'.
    Quien despues cree la guia necesita ver como la nombra la gente, no como
    deberia llamarse -- si diez clientes escriben 'Sansung', eso es un dato
    sobre el mundo, no un error que haya que tapar. La version normalizada va
    en una columna APARTE, solo para agrupar.

    Una fila por marca y conversacion, no una por mencion: dentro de una misma
    conversacion la marca puede repetirse varias veces (el agente vuelve a
    preguntar, se reintenta la sintonizacion) y sin eso una sola conversacion
    llena la cola de trabajo con la misma marca. Las menciones repetidas suben
    'veces', que es lo que permite priorizar cual guia escribir primero.

    Nunca rompe el turno: si falla, el cliente ya recibio su guia general y
    perder la anotacion es mucho menos grave que perder la respuesta.
    """
    limpia = (marca or "").strip()
    if not limpia or not conversation_id:
        return
    normalizada = " ".join(
        unicodedata.normalize("NFKD", limpia.lower())
        .encode("ascii", "ignore").decode().split())
    try:
        with sesion(tenant) as (cur, org):
            cur.execute(
                """insert into asistente.marcas_tv_desconocidas
                     (organization_id, marca, marca_normalizada, conversation_id)
                   values (%s, %s, %s, %s)
                   on conflict (organization_id, marca_normalizada, conversation_id)
                     where conversation_id is not null
                   do update set veces = asistente.marcas_tv_desconocidas.veces + 1,
                                 visto_por_ultima_vez = now()""",
                (org, limpia, normalizada, conversation_id))
    except Exception as e:                            # noqa: BLE001
        registrar("guias-tv", "no se pudo anotar la marca desconocida",
                  conversation_id=id_interno(conversation_id), error=e)


def guardar_media(tenant: str, conversation_id: str, media_id: str, tipo: str,
                  contenido: bytes, mime: str | None = None,
                  descripcion: str | None = None,
                  mensaje_id: str | None = None,
                  transcripcion: str | None = None,
                  estado_transcripcion: str | None = None,
                  error_transcripcion: str | None = None,
                  analisis_visual: str | None = None,
                  estado_analisis: str | None = None,
                  error_analisis: str | None = None) -> str | None:
    """
    Una foto o audio del cliente, ya comprimido (ver nucleo/canales/media.py).

    Devuelve el id de la fila, o None si ese 'media_id' ya estaba guardado --
    un reintento del webhook no duplica el archivo. Ver
    supabase/202608121842_multimedia.sql para por que vive en Postgres y no en un almacen
    de objetos.
    """
    with sesion(tenant) as (cur, org):
        #  LA TRANSCRIPCION VA EN SU PROPIA COLUMNA, no en 'descripcion'.
        #  'descripcion' es el pie que ESCRIBIO el cliente al mandar el
        #  archivo; pisarlo con lo que dijo hablando borraria uno de los dos y
        #  nadie podria saber cual fue cual.
        #
        #  El ANALISIS VISUAL va en las suyas, y no en las de transcripcion,
        #  por el mismo motivo una vuelta mas: una fila con 'transcripcion'
        #  llena no diria si alguien hablo o si una camara miro, y las dos
        #  cosas tienen reglas distintas de privacidad y de reintento.
        cur.execute(
            """insert into asistente.media
                 (organization_id, conversation_id, mensaje_id, media_id, tipo,
                  mime, contenido, bytes, descripcion,
                  transcripcion, estado_transcripcion, error_transcripcion,
                  analisis_visual, estado_analisis, error_analisis)
               values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               on conflict (organization_id, media_id) do nothing
               returning id""",
            (org, conversation_id, mensaje_id, media_id, tipo, mime,
             contenido, len(contenido), descripcion,
             transcripcion, estado_transcripcion, error_transcripcion,
             analisis_visual, estado_analisis, error_analisis))
        fila = cur.fetchone()
        return str(fila["id"]) if fila else None


def analisis_visual_de(tenant: str, media_id: str) -> dict | None:
    """
    El analisis ya hecho de esa imagen, si lo hay. Para no pagarlo dos veces.

    Devuelve None cuando no hay fila. Quien llama decide que hacer con el
    estado: solo un 'procesado' se reusa -- un 'error' guardado significa que
    AQUEL intento fallo, y un reintento todavia puede salir bien.

    La consulta va por (organization_id, media_id), que es la clave unica de
    la tabla, asi que un tenant no puede leer el analisis de otro ni aunque
    los dos recibieran una imagen con el mismo id de Meta.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select analisis_visual, estado_analisis
               from asistente.media
               where organization_id = %s and media_id = %s""",
            (org, media_id))
        fila = cur.fetchone()
        return dict(fila) if fila else None


def media_de(tenant: str, conversation_id: str) -> list[dict]:
    """
    Los adjuntos de una conversacion, SIN los bytes.

    El contenido se pide aparte (media_bytes) porque una lista de diez fotos
    en la respuesta de la bandeja serian varios MB de JSON en base64 que nadie
    pidio: la interfaz muestra las miniaturas por su id.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select id, media_id, tipo, mime, bytes, descripcion, mensaje_id,
                      creado_en, transcripcion, estado_transcripcion,
                      analisis_visual, estado_analisis
               from asistente.media
               where organization_id = %s and conversation_id = %s
               order by creado_en""",
            (org, conversation_id))
        return [dict(f) for f in cur.fetchall()]


def conversacion_de_caso(tenant: str, caso_id: str) -> dict | None:
    """
    De donde salio un caso del CRM: por que canal entro, con que etiqueta y
    por que se paso a una persona.

    El CRM no guarda nada de esto -- para el, un caso escalado es un caso mas,
    sin origen. Quien lo abre ve una conversacion transcrita y no puede saber
    si entro por el canal de mensajeria o por la API, ni cual fue el motivo
    que disparo la escalada. Aca si esta, porque es la misma fila que se marco
    al escalar (ver marcar_escalada).

    Devuelve None cuando el caso no lo creo el asistente: un ticket cargado a
    mano no tiene conversacion detras, y eso no es un error.

    SI devuelve 'id_cliente' y el serial del equipo. Este comentario decia lo
    contrario -- que eran identificadores tecnicos y que una pantalla no los
    necesitaba -- y era cierto mientras la pantalla solo mostraba el caso.
    Dejo de serlo cuando el ticket tiene que ofrecerle al colaborador un
    enlace directo al cliente en los sistemas externos.
    Y son JUSTO estos los que hay que usar, no el nombre ni la cedula: armar
    un enlace a partir del nombre abre el perfil de cualquier homonimo. El
    identificador es lo unico que no se parece a otro.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select id, canal, etiqueta, motivo_escalamiento, nombre_cliente,
                      escalada_a_humano, necesita_atencion_humana, creado_en,
                      id_cliente, datos_sesion
               from asistente.conversations
               where organization_id = %s and caso_id = %s
               limit 1""",
            (org, caso_id))
        fila = cur.fetchone()
        return dict(fila) if fila else None


#: Cuantas conversaciones de un cliente se devuelven. La ficha lista, no
#: archiva: las mas nuevas primero, y quien busca una vieja usa la Bandeja.
CONVERSACIONES_DE_CLIENTE_TOPE = 50


def conversaciones_de_cliente(tenant: str, id_cliente: str,
                              limite: int = CONVERSACIONES_DE_CLIENTE_TOPE) -> list[dict]:
    """
    Las conversaciones de UN cliente del ISP, por su identificador de servicio
    (12/11/2026, ficha del cliente: auditoria del menu §4 item 5).

    Solo por `id_cliente`, que es lo que el asistente escribe cuando VERIFICA
    al cliente (`_ejecutar_confirmacion`). Nunca por nombre ni por telefono: un
    numero cambia de dueño y un nombre se repite, y la ficha mostraria los
    chats de otra persona con cara de dato correcto.

    Solo metadatos --canal, estado, cuando, por que se paso a una persona, a
    que caso quedo atada--: ni mensajes, ni el numero del canal, ni el nombre.
    Para el hilo ya esta /conversaciones/<id>/mensajes.
    """
    limite = max(1, min(int(limite), CONVERSACIONES_DE_CLIENTE_TOPE))
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select id, canal, estado, etiqueta, motivo_escalamiento,
                      escalada_a_humano, caso_id, creado_en, actualizado_en
               from asistente.conversations
               where organization_id = %s and id_cliente = %s
               order by creado_en desc
               limit %s""",
            (org, str(id_cliente), limite))
        return [dict(f) for f in cur.fetchall()]


def identidad_de_conversacion(tenant: str, conversation_id: str) -> dict | None:
    """
    A QUE cliente del sistema externo apunta esta conversacion. Nada mas.

    Existe para no leer el hilo entero cuando lo unico que hace falta es el
    identificador: 'mensajes_de()' trae todos los mensajes y sus adjuntos, y
    quien necesita saber a que cliente consultarle la ficha no necesita nada
    de eso.

    Devuelve solo identificadores -- ninguno de los datos personales que la
    ficha traera despues. Esos se leen en vivo del sistema del ISP y no se
    guardan aca (PRD: las respuestas crudas de la API externa no se
    persisten), asi que esta fila no puede tenerlos aunque se quisiera.

    None si la conversacion no existe o es de otra empresa -- el filtro por
    organizacion lo hace la politica de aislamiento, no un if.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select id, id_cliente, nombre_cliente, usuario_externo,
                      datos_sesion, escalada_a_humano, control, estado,
                      asignada_a_usuario_id
               from asistente.conversations
               where organization_id = %s and id = %s
               limit 1""",
            (org, conversation_id))
        fila = cur.fetchone()
        return dict(fila) if fila else None


def salud_canal_whatsapp(tenant: str, minutos: int = 60) -> dict:
    """
    Si el canal de WhatsApp esta funcionando, medido sobre lo que YA paso.

    QUE MIDE, Y POR QUE ESTO Y NO OTRA COSA
    ---------------------------------------
    Cuenta los envios de la ultima ventana y CUANTOS DE ELLOS TIENEN ACUSE de
    Meta. Un envio que falla se ve solo: la burbuja queda marcada en el hilo y
    con su boton de reintento, asi que quien atiende se entera. Lo que NO se
    ve es que los envios salgan bien y los acuses dejen de volver -- el
    servicio parece sano y nadie sabe si al cliente le llego nada.

    Esa falla exacta ocurrio: el seguimiento de entregas estuvo roto DIEZ DIAS
    (D17) sin que ninguna pantalla lo dijera. Este contador existe por eso.

    No hace ninguna llamada a Meta: no hay endpoint de salud que preguntarle,
    y un "99.99%" inventado seria peor que no decir nada. Se mide lo que pasó.

    Devuelve los tres numeros crudos y NINGUN veredicto: que significa cada
    combinacion lo decide quien los muestra, en un solo lugar y con pruebas
    (ver lib/conversaciones/canal.js).
    """
    try:
        with sesion(tenant) as (cur, org):
            cur.execute(
                """select
                     count(*) as enviados,
                     count(*) filter (where estado_entrega is not null) as con_acuse,
                     count(*) filter (where error is not null
                                         or estado in ('rechazado', 'incierto')) as fallidos
                   from asistente.whatsapp_salidas
                   where organization_id = %s
                     and adquirido_en > now() - make_interval(mins => %s)""",
                (org, int(minutos)))
            fila = cur.fetchone() or {}
            return {"ventana_minutos": int(minutos),
                    "enviados": int(fila.get("enviados") or 0),
                    "con_acuse": int(fila.get("con_acuse") or 0),
                    "fallidos": int(fila.get("fallidos") or 0)}
    except Exception as e:
        # No poder medir la salud del canal no puede tumbar la cola. Se
        # devuelve None en 'enviados' para que la pantalla diga "no se pudo
        # medir" en vez de "todo bien", que es lo que diria un cero.
        registrar("canal", "no se pudo medir la salud de whatsapp", error=e)
        return {"ventana_minutos": int(minutos), "enviados": None,
                "con_acuse": None, "fallidos": None}


def media_bytes(tenant: str, media_uuid: str) -> tuple[bytes, str] | None:
    """(contenido, mime) de un adjunto, para servirlo. None si no existe o no
    es de este tenant -- el filtro por organizacion lo hace la politica de
    aislamiento, no un if."""
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select contenido, mime from asistente.media
               where organization_id = %s and id = %s""",
            (org, media_uuid))
        fila = cur.fetchone()
        if not fila:
            return None
        return bytes(fila["contenido"]), fila["mime"] or "application/octet-stream"


def media_bytes_por_media_id(tenant: str, media_id: str) -> tuple[bytes, str] | None:
    """
    Igual que media_bytes(), pero busca por la columna 'media_id' (texto, la
    unica que unique(organization_id, media_id) garantiza), no por 'id' (la
    clave primaria, generada por Postgres con gen_random_uuid()).

    Existe porque son dos identificadores DISTINTOS con la misma forma de
    UUID -- 'id' no se conoce hasta despues del INSERT, y un archivo que el
    motor genera (nucleo/herramientas/informes.py) necesita poder referenciar
    su propio identificador ANTES de que la fila exista (se genera durante
    motor.responder(), se inserta recien en nucleo/canales/api.py, una vez
    resuelto conversation_id -- ver el docstring de responder()). Para eso el
    UUID lo elige el codigo, no Postgres, y viaja en 'media_id'.

    Para una foto recibida de WhatsApp, en cambio, 'media_id' es el id de
    Meta y el que arma la URL de descarga sigue siendo 'id' (ver
    media_bytes() y GET /media/<id_media>) -- no se toca ese camino.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select contenido, mime from asistente.media
               where organization_id = %s and media_id = %s""",
            (org, media_id))
        fila = cur.fetchone()
        if not fila:
            return None
        return bytes(fila["contenido"]), fila["mime"] or "application/octet-stream"


def purgar_media(tenant: str, dias: int) -> int:
    """
    Borra los adjuntos mas viejos que 'dias'. Devuelve cuantos.

    Existe porque la retencion de multimedia es MAS CORTA que la de las
    conversaciones a proposito (ver supabase/202608121842_multimedia.sql): el texto es
    barato y util para depurar, una foto pesa y puede mostrar la casa, la
    cedula o una cara. Se llama desde una tarea programada, no desde el turno.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """delete from asistente.media
               where organization_id = %s
                 and creado_en < now() - make_interval(days => %s)""",
            (org, dias))
        return cur.rowcount


def marcar_conservar(tenant: str, conversation_id: str, conservar: bool,
                     motivo: str | None = None,
                     por: str | None = None) -> bool:
    """
    Saca (o vuelve a meter) una conversacion en la purga por retencion.

    Distinto de marcar un ejemplo: eso dice "esta respuesta fue buena" y
    alimenta el manual; esto dice "no la borres todavia" y no aparece en
    ningun lado mas. Ver supabase/202608121844_conservar_conversacion.sql.

    Devuelve False si la conversacion no existe o no es de este tenant.

    Al desmarcar se limpian motivo y autor: dejarlos colgados haria creer que
    la conversacion sigue protegida cuando ya no lo esta.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """update asistente.conversations
               set conservar = %s,
                   conservar_motivo = case when %s then %s else null end,
                   conservar_por    = case when %s then %s else null end
               where organization_id = %s and id = %s""",
            (conservar, conservar, motivo, conservar, por, org, conversation_id))
        return cur.rowcount > 0


def registrar_estado_escalada(tenant: str, conversation_id: str, estado: str,
                             detalle: str, necesita_atencion: bool = False) -> None:
    """
    Deja escrito como termino el traspaso, y --si hace falta-- marca que la
    conversacion necesita a una persona.

    'necesita_atencion' se usa cuando el evaluador fallo (NO_DETERMINADO): no
    se sabe si correspondia escalar, asi que NO se toca 'escalada_a_humano'
    --eso pausaria al bot y afirmaria un traspaso que no ocurrio-- pero la
    conversacion queda marcada para que alguien la mire. Es el registro real
    mas barato que existe: una escritura, sin CRM ni sistema externo de por
    medio, y la bandeja la muestra igual.

    Nunca rompe el turno: la respuesta al cliente ya se decidio, y no poder
    anotar esto no es motivo para tumbarla.
    """
    try:
        with sesion(tenant) as (cur, org):
            if necesita_atencion:
                cur.execute(
                    """update asistente.conversations
                       set estado_escalada = %s, escalada_detalle = %s,
                           necesita_atencion_humana = true, actualizado_en = now()
                       where organization_id = %s and id = %s""",
                    (estado, detalle[:400], org, conversation_id))
            else:
                cur.execute(
                    """update asistente.conversations
                       set estado_escalada = %s, escalada_detalle = %s
                       where organization_id = %s and id = %s""",
                    (estado, detalle[:400], org, conversation_id))
    except Exception as e:
        registrar("escalamiento", "no se pudo anotar el estado", estado=estado,
                  conversation_id=id_interno(conversation_id), error=e)


def control_de_conversacion_abierta(tenant: str, canal: str,
                                    usuario_externo: str) -> dict | None:
    """
    Quien controla la conversacion ABIERTA de este usuario, leido de la base en
    cada turno. None si no hay ninguna abierta (un contacto nuevo: no hay nada
    que controlar). LEVANTA si la base no responde: quien llama falla cerrado y
    no corre el modelo -- la memoria del proceso nunca decide el control.

    Devuelve {'conversation_id', 'control_efectivo', 'control_motivo',
    'relevo_version'}.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select id, relevo_version, control, control_motivo,
                      escalada_a_humano, necesita_atencion_humana
               from asistente.conversations
               where organization_id = %s and canal = %s and usuario_externo = %s
                 and estado = 'abierta'
               order by actualizado_en desc limit 1""",
            (org, canal, usuario_externo))
        fila = cur.fetchone()
    if not fila:
        return None
    return {"conversation_id": str(fila["id"]),
            "control_efectivo": regla_control.control_efectivo(fila),
            "control_motivo": fila["control_motivo"],
            "relevo_version": fila["relevo_version"]}


def descartar_respuesta_ia(tenant: str, mensaje_id: str) -> bool:
    """
    Marca una respuesta de la IA que quedo guardada y NO se le envio al cliente
    porque el control cambio antes del envio (D24). La fila se conserva --es
    auditoria: la IA la calculo y se pago-- pero con estado_entrega
    'descartado' no entra al historial del modelo ni al resumen.

    Solo toca filas 'assistant' de origen 'ia' que todavia no tienen wamid: una
    respuesta que Meta ya acepto no se puede descartar.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """update asistente.messages
               set estado_entrega = 'descartado', error_entrega = 'cambio_de_control'
               where organization_id = %s and id = %s
                 and rol = 'assistant' and origen = 'ia' and wamid is null""",
            (org, mensaje_id))
        return cur.rowcount > 0


def vigencia_de_escalada(tenant: str, conversation_id: str, version: int,
                         invalidan: tuple[str, ...]) -> dict | None:
    """
    Si la escalada que dejo la conversacion en relevo_version 'version' sigue
    vigente (nucleo/relevo/autorizacion.py, SYNC_ESCALADA). None si la
    conversacion no existe. LEVANTA si la base no responde: quien llama falla
    cerrado.

    'invalidada' mira los eventos POSTERIORES a esa escalada, por la version
    que cada evento guarda en 'datos': una toma o una reasignacion suben la
    version y no invalidan; una devolucion o un cierre, si.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select c.estado, c.relevo_version, c.control, c.control_motivo,
                      c.escalada_a_humano, c.necesita_atencion_humana,
                      exists(select 1 from asistente.relevo_eventos e
                              where e.organization_id = c.organization_id
                                and e.conversation_id = c.id and e.tipo = 'escalada'
                                and (e.datos->>'version')::int = %s) as originada,
                      exists(select 1 from asistente.relevo_eventos e
                              where e.organization_id = c.organization_id
                                and e.conversation_id = c.id and e.tipo = any(%s)
                                and (e.datos->>'version')::int > %s) as invalidada
               from asistente.conversations c
               where c.organization_id = %s and c.id = %s""",
            (int(version), list(invalidan), int(version), org, conversation_id))
        fila = cur.fetchone()
    if not fila:
        return None
    return {"estado": fila["estado"], "control_efectivo": regla_control.control_efectivo(fila),
            "relevo_version": fila["relevo_version"], "originada": bool(fila["originada"]),
            "invalidada": bool(fila["invalidada"])}


def control_efectivo_de(tenant: str, conversation_id: str) -> str | None:
    """
    Quien controla la conversacion hoy ('ia' | 'humano'), por la regla unica de
    nucleo/relevo/control.py. None si no existe o no es de este tenant. La usan
    las guardas del backend; ninguna ruta deriva el control por su cuenta.

    'cerrada' si la conversacion no esta abierta (21/10/2026, contrato X26):
    nadie la controla. Cerrar no le quita el control a quien lo tenia, asi que
    una cerrada por T16 o T17 seguia diciendo 'humano', y la guarda de envio le
    aceptaba texto, media y plantilla; solo lo impedia la pantalla, escondiendo
    la caja de escribir. El ESTADO se mira antes que el control.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select estado, relevo_version, control, escalada_a_humano,
                      necesita_atencion_humana
               from asistente.conversations
               where organization_id = %s and id = %s""",
            (org, conversation_id))
        fila = cur.fetchone()
    if not fila:
        return None
    if fila["estado"] != "abierta":
        return "cerrada"
    return regla_control.control_efectivo(fila)


def marcar_atendida(tenant: str, conversation_id: str, por: str | None) -> bool:
    """
    Marca una conversacion escalada como atendida SIN pasar por el chat --
    el colaborador la resolvio por telefono, en persona, o por otro canal.
    No es lo mismo que responder de verdad (eso ya marca 'atendida' solo,
    via el exists de ultima_actividad()): esto es el camino manual para
    cuando responder por el chat no corresponde. Ver
    supabase/202608131419_atendida_manual.sql.

    Solo prende la marca -- no hay 'desmarcar' a proposito: si alguien la
    marco por error, la forma de corregirlo es responder de verdad (que ya
    la deja atendida por el otro camino) o escalar de nuevo, no un boton que
    vuelva a poner "sin atender" un caso que ya se resolvio.

    Devuelve False si la conversacion no existe o no es de este tenant.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """update asistente.conversations
               set atendida_manual = true, atendida_por = %s
               where organization_id = %s and id = %s""",
            (por, org, conversation_id))
        return cur.rowcount > 0


# Las abiertas del MISMO chat que la conversacion pedida (o la pedida misma).
# Un usuario_externo vacio no es un chat: solo la pedida. Mismo criterio que
# proyeccion.agrupar_por_numero y que hilo_del_numero.
_DEL_CHAT = """c.organization_id = %(org)s
               and (c.id = %(id)s
                    or (c.estado <> 'cerrada'
                        and %(numero)s::text <> ''
                        and c.canal = %(canal)s
                        and c.usuario_externo = %(numero)s))"""


def marcar_leida(tenant: str, conversation_id: str, leida: bool) -> dict | None:
    """
    «Leida» y «no leida» de la Bandeja, como WhatsApp Business (11/11/2026).
    Ver supabase/202611111200_conversaciones_leida_hasta.sql.

    La marca es del EQUIPO, no de cada persona, y es del CHAT: la fila de la
    cola suma los no leidos de todas las abiertas del numero
    (proyeccion.agrupar_por_numero), y la pantalla de la conversacion muestra
    el hilo entero. Asi que:

      leida=True   leida_hasta = now() en la pedida y en las otras ABIERTAS del
                   mismo chat. Si marcara solo la pedida, un chat con dos
                   abiertas seguiria en negrita con el hilo entero a la vista.
                   Las cerradas no se tocan: cuentan 0 igual.

      leida=False  vuelve a contar el ULTIMO mensaje del cliente del chat:
                   leida_hasta = ese mensaje - 1 ms, en la abierta donde cayo.
                   Las demas no se tocan: con que una cuente, la fila vuelve a
                   negrita, que es lo que se pidio. Si el chat no tiene ningun
                   mensaje del cliente en una abierta -- una conversacion que
                   abrio una persona (T21) y que el cliente todavia no
                   contesto, o una cerrada --, NO se inventa uno: devuelve
                   'aplicada': False con 'motivo': 'sin_mensajes_del_cliente'.
                   Poner "no leida" algo que no tiene nada para leer seria una
                   negrita sin contador, que no dice que mirar.

    Ninguna de las dos toca 'actualizado_en' (la cola ordena por esa columna)
    ni 'relevo_version': leer no es una transicion del relevo.

    None si la conversacion no existe o no es de esta empresa.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select canal, coalesce(usuario_externo, '') as numero
               from asistente.conversations
               where organization_id = %s and id = %s""",
            (org, conversation_id))
        ancla = cur.fetchone()
        if not ancla:
            return None
        p = {"org": org, "id": conversation_id, "canal": ancla["canal"],
             "numero": ancla["numero"]}

        if leida:
            cur.execute(
                f"""update asistente.conversations c
                       set leida_hasta = now()
                     where {_DEL_CHAT}
                 returning c.id, c.leida_hasta""", p)
            filas = cur.fetchall()
            return {"aplicada": True, "leida": True,
                    "conversaciones": [str(f["id"]) for f in filas],
                    "leida_hasta": filas[0]["leida_hasta"] if filas else None}

        cur.execute(
            f"""select m.conversation_id, max(m.creado_en) as ultimo
                  from asistente.messages m
                  join asistente.conversations c
                    on c.id = m.conversation_id
                   and c.organization_id = m.organization_id
                 where {_DEL_CHAT}
                   and c.estado <> 'cerrada'
                   and m.rol = 'user'
              group by m.conversation_id
              order by ultimo desc
                 limit 1""", p)
        ultima = cur.fetchone()
        if not ultima:
            return {"aplicada": False, "leida": False, "motivo": "sin_mensajes_del_cliente"}
        cur.execute(
            """update asistente.conversations
                  set leida_hasta = %s::timestamptz - interval '1 millisecond'
                where organization_id = %s and id = %s
            returning id, leida_hasta""",
            (ultima["ultimo"], org, ultima["conversation_id"]))
        fila = cur.fetchone()
        return {"aplicada": True, "leida": False,
                "conversaciones": [str(fila["id"])], "leida_hasta": fila["leida_hasta"]}


class SinChat(ValueError):
    """La conversacion no tiene usuario_externo: no hay chat que etiquetar."""


def guardar_etiquetas_de_chat(tenant: str, conversation_id: str, claves: list[str],
                              autor_usuario_id: str, autor_nombre: str) -> list[str] | None:
    """
    Reemplaza las etiquetas del EQUIPO del chat de esa conversacion
    (11/11/2026, supabase/202611111201_etiquetas_de_chat.sql).

    Reemplaza el conjunto entero: lo que no viene, se saca. Una lista vacia
    deja la fila con '{}' -- y con quien las saco y cuando --, no la borra.

    NO VALIDA LAS CLAVES contra el catalogo: eso lo hace la API con la config
    de la empresa ANTES de llamar (fail-closed). Aca solo se guarda.

    None si la conversacion no existe o no es de esta empresa; SinChat si no
    tiene usuario_externo (una conversacion sin numero no es un chat, y una
    etiqueta guardada con clave vacia se le pegaria a todas las que tampoco lo
    tienen).
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select canal, coalesce(usuario_externo, '') as numero
               from asistente.conversations
               where organization_id = %s and id = %s""",
            (org, conversation_id))
        ancla = cur.fetchone()
        if not ancla:
            return None
        if not ancla["numero"].strip():
            raise SinChat("la conversacion no tiene numero: no hay chat que etiquetar")
        cur.execute(
            """insert into asistente.etiquetas_de_chat
                   (organization_id, canal, usuario_externo, claves,
                    cambiada_por_usuario_id, cambiada_por_nombre, cambiada_en)
               values (%s, %s, %s, %s::text[], %s, %s, now())
               on conflict (organization_id, canal, usuario_externo) do update
                  set claves = excluded.claves,
                      cambiada_por_usuario_id = excluded.cambiada_por_usuario_id,
                      cambiada_por_nombre = excluded.cambiada_por_nombre,
                      cambiada_en = now()
               returning claves""",
            (org, ancla["canal"], ancla["numero"], list(claves),
             autor_usuario_id, autor_nombre))
        return list(cur.fetchone()["claves"] or [])


def borrar_conversacion(tenant: str, conversation_id: str, *,
                        canales_permitidos) -> dict | None:
    """
    SOLO PARA PRUEBAS: borra una conversacion de un tiro -- mensajes,
    llamadas a herramientas y adjuntos se van en cascada (on delete
    cascade, igual que purgar_conversaciones). A diferencia de la purga
    automatica, esto NO respeta 'conservar' ni ejemplos marcados: es una
    accion manual y deliberada, para reescribirle al bot sin arrastrar el
    contexto de la prueba anterior.

    SOLO EN LOS CANALES QUE SE LE PASAN (12/11/2026). Borrar datos de un
    cliente es una accion CRITICA (PRD §2), y hasta hoy esto borraba cualquier
    conversacion de la empresa -- tambien las de WhatsApp real, que pueden
    estar en 'conservar' por un reclamo. 'canales_permitidos' es obligatorio
    y sin valor por defecto: el llamador dice explicitamente donde se puede
    borrar (la ruta pasa canal.ATENDIBLES_POR_CHAT, los que no son reales).
    La condicion va DENTRO del delete y no en un select previo: no hay
    ventana entre mirar el canal y borrar, y un canal nulo o desconocido no
    coincide con ninguno, asi que no se borra (falla cerrado).

    Devuelve:
      None                                   no existe (o es de otra empresa)
      {'borrada': False, 'canal'}            existe y su canal no se puede borrar
      {'borrada': True, 'usuario_externo', 'canal'}  borrada; el llamador limpia
                                             el estado en memoria (api._sesiones)
    """
    permitidos = sorted(canales_permitidos)
    with sesion(tenant) as (cur, org):
        cur.execute(
            """delete from asistente.conversations
               where organization_id = %s and id = %s
                 and canal = any(%s::text[])
               returning usuario_externo, canal""",
            (org, conversation_id, permitidos))
        fila = cur.fetchone()
        if fila:
            return {"borrada": True, **dict(fila)}
        cur.execute(
            """select canal from asistente.conversations
               where organization_id = %s and id = %s""",
            (org, conversation_id))
        existe = cur.fetchone()
        return {"borrada": False, "canal": existe["canal"]} if existe else None


def purgar_conversaciones(tenant: str, dias: int) -> int:
    """
    Borra las conversaciones mas viejas que 'dias'. Devuelve cuantas.

    Los mensajes, las llamadas a herramientas y los adjuntos se van en cascada
    con ellas -- estan declarados 'on delete cascade'.

    DOS EXCEPCIONES, por dos razones distintas:

    1. 'conservar' -- alguien dijo explicitamente "no borres esto todavia": un
       reclamo, un incidente, algo que puede terminar en disputa. Ver
       supabase/202608121844_conservar_conversacion.sql.

    2. Tener alguna respuesta marcada como ejemplo valido. Esas alimentan el
       manual de procedimientos (supabase/202608121018_ejemplos_validados.sql) y cuelgan
       en cascada, asi que sin la excepcion la purga nocturna destruiria en
       silencio el material que alguien marco a mano.

    No son lo mismo y por eso son dos condiciones: un ejemplo dice "esta
    respuesta fue buena", conservar dice "no la borres". Una conversacion
    puede necesitar lo segundo siendo justo lo que NO hay que imitar.

    Se limpia el evento de webhook por separado (no cuelga de la conversacion)
    y con un plazo mucho mas corto: los reintentos de la plataforma ocurren en
    minutos, guardar identificadores un ano no sirve para nada.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """delete from asistente.conversations c
               where c.organization_id = %s
                 and c.actualizado_en < now() - make_interval(days => %s)
                 and not c.conservar
                 and not exists (
                   select 1 from asistente.ejemplos_validados e
                   where e.conversation_id = c.id)""",
            (org, dias))
        borradas = cur.rowcount

        # Los identificadores de webhook no cuelgan de ninguna conversacion:
        # se limpian aparte, a 7 dias, que es margen de sobra sobre los
        # reintentos de la plataforma.
        cur.execute(
            """delete from asistente.webhook_eventos
               where organization_id = %s
                 and visto_en < now() - interval '7 days'""",
            (org,))
        return borradas


def evento_ya_visto(tenant: str, wamid: str, canal: str = "whatsapp") -> bool:
    """
    True si este webhook ya se proceso. False la primera vez -- y en esa misma
    llamada lo deja registrado.

    La deteccion y el registro van en UNA sentencia ('on conflict do nothing')
    a proposito: consultar primero y escribir despues deja una ventana en la
    que dos reintentos simultaneos leen "no visto" los dos y contestan los dos.
    Con el insert atomico, solo uno gana la clave primaria.

    Ver supabase/202608121841_webhook_eventos.sql para por que esto vive en la base y no
    en memoria del proceso.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """insert into asistente.webhook_eventos (organization_id, wamid, canal)
               values (%s, %s, %s)
               on conflict (organization_id, wamid) do nothing""",
            (org, wamid, canal))
        return cur.rowcount == 0


def registrar_llamada_herramienta(tenant: str, conversation_id: str, rol: str,
                                  llamada: dict, profile_id: str | None = None) -> None:
    """
    Una fila de asistente.tool_calls por herramienta que el agente invoco
    este turno -- ver nucleo/modelo/motor.py:responder(), que arma 'llamada'
    (ya con los parametros enmascarados, nunca el dato crudo del cliente).
    Es la base de "ver proceso" en /conversaciones: que hizo el agente, en
    que orden, si fallo.

    'profile_id' es quien ejecuto -- el perfil del CRM, cuando el turno vino
    de la app web con profile_id (ver POST /chat). None en canales de
    cliente final (WhatsApp): ahi no hay un colaborador que identificar.

    Nunca rompe el turno: mismo criterio que registrar_mensaje. Perder una
    fila de auditoria no puede tumbar la atencion al cliente.
    """
    registrar_llamadas_herramienta(tenant, conversation_id, rol, [llamada],
                                   profile_id=profile_id)


def registrar_llamadas_herramienta(tenant: str, conversation_id: str, rol: str,
                                   llamadas: list[dict],
                                   profile_id: str | None = None,
                                   ejecucion: dict | None = None) -> None:
    """
    TODA la traza del turno en UNA ida a la base.

    Antes era una insercion por herramienta, y cada una es una ida y vuelta a
    Postgres. Medido el 07/09/2026 contra la base de produccion: 1.054 ms de
    mediana por viaje. Un turno de diagnostico llama a cinco herramientas, asi
    que la traza costaba casi SEIS SEGUNDOS -- y se pagaban ANTES de mandarle
    la respuesta al cliente, que ya estaba escrita.

    Visto en una conversacion real:

        22:25:24.4  el cliente escribe
        22:25:26.7  la respuesta esta lista      (2.3s de modelo y APIs)
        22:25:27.7  se guarda derivar_a_area
        ...
        22:25:33.5  se guarda consultar_senal_ont
                    -> recien aca sale el mensaje

    Con executemany son 5 filas en un viaje. Sigue sin romper el turno si
    falla: perder auditoria no puede tumbar la atencion.

    'ejecucion' CIERRA el turno en ESTE MISMO VIAJE (30/10/2026). Se pliega aca
    en vez de abrir su propia conexion por la razon de siempre: cada ida a la
    base cuesta ~1 segundo, y el ciclo de vida de las ejecuciones no vale un
    viaje extra por turno cuando ya hay uno pasando por el mismo sitio. Sin
    llamadas que guardar tambien entra: un turno que no llamo a ninguna
    herramienta igual empezo y termino.
    """
    if not llamadas and not ejecucion:
        return
    try:
        with sesion(tenant) as (cur, org):
            if ejecucion:
                choque = cerrar_ejecucion(
                    cur, org, ejecucion["id"], ejecucion["agente"],
                    ejecucion.get("conversation_id"), ejecucion["estado"],
                    ejecucion.get("n_llamadas", 0),
                    bool(ejecucion.get("hubo_fallo")))
                if choque:
                    #  Dos estados terminales distintos para la misma
                    #  ejecucion. Gano el primero; esto deja constancia de que
                    #  hubo contradiccion, que es lo que nadie podria deducir
                    #  mirando la fila.
                    registrar("ejecuciones", "cierre contradictorio")
            if not llamadas:
                return
            cur.executemany(
                """insert into asistente.tool_calls
                     (organization_id, conversation_id, herramienta, parametros,
                      rol_solicitante, exito, n_registros, codigo_error,
                      duracion_ms, es_escritura, profile_id, es_bloqueo)
                   values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                [(org, conversation_id, l["herramienta"],
                  json.dumps(l["parametros"], ensure_ascii=False),
                  rol, l["exito"], l["n_registros"], l["codigo_error"],
                  l["duracion_ms"], l["es_escritura"], profile_id,
                  bool(l.get("es_bloqueo"))) for l in llamadas])
    except Exception as e:
        registrar("persistencia", "no se pudo guardar la traza", error=e)


def registrar_eventos_identidad(tenant: str, conversation_id: str | None,
                                rol: str, eventos: list[dict]) -> None:
    """
    El embudo de identidad del turno, en UNA ida a la base (Fase 1, 23/09/2026).

    Cada evento viene ya clasificado por nucleo/modelo/motor.py::evento_identidad
    (etapa, motivo de vocabulario fijo, siguiente_paso, intentos) mas la
    herramienta que lo produjo. Aqui no se mira nada del cliente: no llega.

    Misma regla que la traza: perder auditoria no puede tumbar la atencion.
    Corre en el mismo hilo que registrar_llamadas_herramienta, despues de
    responder.
    """
    if not eventos:
        return
    try:
        with sesion(tenant) as (cur, org):
            cur.executemany(
                """insert into asistente.identidad_eventos
                     (organization_id, conversation_id, rol, herramienta,
                      etapa, motivo, siguiente_paso, intentos)
                   values (%s, %s, %s, %s, %s, %s, %s, %s)""",
                [(org, conversation_id, rol, e.get("herramienta"),
                  e["etapa"], e.get("motivo"), e.get("siguiente_paso"),
                  e.get("intentos")) for e in eventos])
    except Exception as e:
        registrar("persistencia", "no se pudo guardar el embudo de identidad", error=e)


def herramientas_de(tenant: str, conversation_id: str) -> list[dict]:
    """
    El registro de herramientas que uso el agente en una conversacion, en
    orden -- lo que muestra el panel "Ver proceso" en el detalle de
    /conversaciones.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select herramienta, parametros, exito, n_registros, codigo_error,
                      duracion_ms, es_escritura, es_bloqueo, creado_en
               from asistente.tool_calls
               where organization_id = %s and conversation_id = %s
               order by creado_en asc""",
            (org, conversation_id))
        return [dict(f) for f in cur.fetchall()]


def eventos_de_relevo(tenant: str, conversation_id: str) -> list[dict]:
    """
    Quien tuvo esta conversacion, en orden -- el registro del relevo.

    Los eventos se escriben en cada transicion desde que existe el relevo
    (B3.3) y hasta ahora NADIE los leia: la pantalla mostraba el estado
    ACTUAL --quien la lleva-- pero no como se llego ahi. Una reasignacion y
    una devolucion a la IA se veian igual desde afuera: la conversacion
    simplemente aparecia en otras manos.

    Solo lectura y tenant-scoped, mismo criterio que herramientas_de. 'datos'
    sale tal cual: lo que hay ahi son versiones del relevo, nombres de quienes
    actuaron y motivos que escribio el equipo -- nunca texto del cliente ni
    respuestas de un sistema externo. El esquema de cada tipo esta declarado
    en nucleo/relevo/transiciones.py (ESQUEMAS) y la base lo valida.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select tipo, actor_tipo, actor_usuario_id, actor_nombre,
                      datos, creado_en
               from asistente.relevo_eventos
               where organization_id = %s and conversation_id = %s
               order by creado_en asc, id asc""",
            (org, conversation_id))
        return [dict(f) for f in cur.fetchall()]


# =============================================================================
#  B4 -- la cola de efectos externos (contrato §3.6)
# =============================================================================

#: Cuanto espera cada reintento, en segundos. Creciente, y con tope: pasados
#: estos, el trabajo es 'fallida_definitiva' y lo mira una persona. No es
#: exponencial puro -- lo que se gana pasada la media hora es despreciable
#: frente a que alguien lo vea.
ESPERAS_REINTENTO = (30, 120, 600, 1800)
MAX_INTENTOS_SINCRONIZACION = len(ESPERAS_REINTENTO)


def encolar_sincronizacion(cur, org: str, conversation_id: str, *, tipo: str,
                           clave: str, datos: dict, datos_version: int = 1) -> str | None:
    """
    Anota que un efecto externo HAY QUE hacerlo. Recibe el cursor: va en la
    MISMA transaccion que la transicion que lo necesita, para que no exista un
    estado donde la conversacion quedo escalada y la intencion se perdio.

    'datos' es la intencion, no el resultado: exactamente lo que habia que
    hacer cuando se decidio. El reconciliador no lo reconstruye con la config
    actual, que pudo cambiar entre el intento y el reintento.

    Devuelve el id, o None si esa clave ya estaba encolada -- la misma
    transicion reintentada no encola dos veces el mismo efecto.
    """
    cur.execute(
        """insert into asistente.sincronizaciones_externas
             (organization_id, conversation_id, tipo, estado, datos_version,
              datos_intencion, proximo_intento_en, clave_idempotencia)
           values (%s, %s, %s, 'pendiente', %s, %s::jsonb, now(), %s)
           on conflict (organization_id, clave_idempotencia) do nothing
           returning id""",
        (org, conversation_id, tipo, datos_version,
         json.dumps(datos or {}, ensure_ascii=False), clave))
    fila = cur.fetchone()
    return str(fila["id"]) if fila else None


def sincronizaciones_elegibles(tenant: str, limite: int = 50) -> list[dict]:
    """
    Lo que el reconciliador puede tomar AHORA: pendientes cuya hora llego.

    'desconocida' y 'fallida_definitiva' no salen nunca de aca -- son
    terminales y esperan a una persona, no a un reloj. Es la diferencia entre
    una cola de reintentos y una de revision, y mezclarlas es justo lo que el
    gate Q2 prohibe para crear_ticket.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select id, conversation_id, tipo, estado, datos_version,
                      datos_intencion, intentos, referencia_externa,
                      clave_idempotencia
               from asistente.sincronizaciones_externas
               where organization_id = %s
                 and estado = 'pendiente'
                 and proximo_intento_en <= now()
               order by proximo_intento_en asc
               limit %s
               for update skip locked""",
            (org, limite))
        return [dict(f) for f in cur.fetchall()]


def tomar_sincronizacion(tenant: str, sincronizacion_id: str) -> bool:
    """
    Reserva un trabajo antes de salir a la red. Devuelve False si otro proceso
    llego primero: el 'and estado = pendiente' es el candado, y sin el dos
    reconciliadores podrian crear dos casos para la misma conversacion.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """update asistente.sincronizaciones_externas
               set estado = 'en_curso', intentos = intentos + 1,
                   actualizado_en = now()
               where organization_id = %s and id = %s and estado = 'pendiente'""",
            (org, sincronizacion_id))
        return cur.rowcount == 1


def resolver_sincronizacion(tenant: str, sincronizacion_id: str, *, estado: str,
                            referencia: str | None = None,
                            error_clase: str | None = None,
                            error_codigo: str | None = None) -> bool:
    """
    Sella el desenlace de un intento.

    'pendiente' vuelve a la cola con su espera calculada por el numero de
    intentos; el resto es terminal. La espera se calcula en SQL contra la
    columna de intentos y no con un valor de Python para que dos procesos que
    resuelvan el mismo trabajo no se pisen la hora.
    """
    esperas = ", ".join(str(s) for s in ESPERAS_REINTENTO)
    with sesion(tenant) as (cur, org):
        cur.execute(
            f"""update asistente.sincronizaciones_externas
                set estado = %s,
                    referencia_externa = coalesce(%s, referencia_externa),
                    ultimo_error_clase = %s,
                    ultimo_error_codigo = %s,
                    proximo_intento_en = case
                      when %s = 'pendiente' then
                        now() + make_interval(secs =>
                          (array[{esperas}])[least(greatest(intentos, 1), {len(ESPERAS_REINTENTO)})])
                      else null end,
                    actualizado_en = now()
                where organization_id = %s and id = %s""",
            (estado, referencia, error_clase, error_codigo, estado,
             org, sincronizacion_id))
        return cur.rowcount == 1


def sincronizaciones_de(tenant: str, conversation_id: str) -> list[dict]:
    """
    Que le falta a ESTA conversacion, para el panel de la bandeja.

    Sin 'datos_intencion': lo que la pantalla necesita es que quedo sin hacer y
    si alguien tiene que mirarlo, no los parametros con los que se iba a hacer.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select id, tipo, estado, intentos, ultimo_error_clase,
                      ultimo_error_codigo, referencia_externa,
                      proximo_intento_en, creado_en, actualizado_en
               from asistente.sincronizaciones_externas
               where organization_id = %s and conversation_id = %s
               order by creado_en asc""",
            (org, conversation_id))
        return [dict(f) for f in cur.fetchall()]


def acciones_sobre_el_equipo(tenant: str, conversation_id: str) -> list[dict]:
    """
    Que se le hizo al equipo del cliente en esta conversacion, y si funciono.

    SIN las mediciones. 'medicion_previa' y 'medicion_posterior' se guardan
    crudas a proposito --para poder rehacer la conclusion a mano si alguna vez
    el estado no se entiende-- y son respuestas del sistema externo: no salen
    de la base por esta puerta, igual que herramientas_de no devuelve el dato
    consultado. Lo que la pantalla necesita es el veredicto y su motivo, que
    los escribe Dexter.

    Ojo con 'ACCION_CONFIRMADA': significa que la accion produjo el efecto
    tecnico que el sistema PUEDE medir --en reiniciar_ont, que el equipo
    reinicio y volvio-- y no que el cliente tenga internet. Eso no lo dice
    ningun endpoint; lo sabe el cliente y hay que preguntarselo.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select id, herramienta, ejecutada_en, estado, por_que,
                      intentos, max_intentos, verificada_en
               from asistente.verificaciones_accion
               where organization_id = %s and conversation_id = %s
               order by ejecutada_en desc""",
            (org, conversation_id))
        return [dict(f) for f in cur.fetchall()]


def marcar_ejemplo(tenant: str, conversation_id: str, mensaje_id: str,
                   caso: str, marcado_por: str | None) -> None:
    """
    Marca una respuesta del agente como buen ejemplo del caso/proceso
    indicado -- base del manual de procedimientos (ver /manual). 'caso' ya
    llega validado contra tenant_config.manual.casos (nucleo/canales/api.py,
    el unico llamador): esta funcion no vuelve a chequear la lista.

    Upsert por 'mensaje_id' (unique en la tabla): volver a marcar la misma
    burbuja actualiza el caso en vez de duplicar fila -- una burbuja
    solo pertenece a un caso a la vez.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """insert into asistente.ejemplos_validados
                 (organization_id, conversation_id, mensaje_id, caso, marcado_por)
               values (%s, %s, %s, %s, %s)
               on conflict (mensaje_id) do update
                 set caso = excluded.caso, marcado_por = excluded.marcado_por,
                     creado_en = now()""",
            (org, conversation_id, mensaje_id, caso, marcado_por))


def desmarcar_ejemplo(tenant: str, mensaje_id: str) -> None:
    """Deshace un marcado -- ej. si se eligio el caso equivocado por error."""
    with sesion(tenant) as (cur, org):
        cur.execute(
            """delete from asistente.ejemplos_validados
               where organization_id = %s and mensaje_id = %s""",
            (org, mensaje_id))


def ejemplos_por_caso(tenant: str, caso: str | None = None) -> list[dict]:
    """
    Los ejemplos marcados, con el mensaje del cliente que los disparo (el
    'user' inmediato anterior en la misma conversacion) -- lo que necesita
    /manual para mostrar pregunta y respuesta juntas, agrupadas por caso.

    'caso=None' trae todos los casos juntos (el frontend los agrupa); pasar
    un caso puntual filtra en la consulta en vez de traer de mas.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select e.id, e.caso, e.marcado_por, e.creado_en,
                      e.conversation_id, e.mensaje_id,
                      -- El canal, para que /manual distinga lo ensayado en el
                      -- simulador de lo que paso con un cliente (12/11/2026).
                      (select c.canal from asistente.conversations c
                        where c.id = e.conversation_id) as canal,
                      m.contenido as respuesta,
                      (select contenido from asistente.messages mu
                        where mu.conversation_id = m.conversation_id
                          and mu.rol = 'user' and mu.creado_en <= m.creado_en
                        order by mu.creado_en desc limit 1) as pregunta
               from asistente.ejemplos_validados e
               join asistente.messages m on m.id = e.mensaje_id
               where e.organization_id = %s
                 and (%s::text is null or e.caso = %s)
               order by e.caso, e.creado_en desc""",
            (org, caso, caso))
        return [dict(f) for f in cur.fetchall()]


def documentos_de(tenant: str) -> list[dict]:
    """
    Los documentos del corpus de este tenant -- para la pantalla que muestra
    que hay publicado (distinto de /manual/ejemplos, que muestra material
    CRUDO todavia sin redactar). 'n_fragmentos' cuenta solo los vigentes: un
    documento 'obsoleto' no tiene ninguno (ver cli/cargar_corpus.py,
    _cargar_obsoleto -- solo guarda la fila de metadatos, nunca fragmenta ni
    vectoriza).

    'roles_permitidos' viaja para que esa misma pantalla pueda mostrar y
    editar a quien se le recupera cada documento (PUT
    /corpus/documentos/<id>/roles) sin una consulta aparte.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select d.id, d.codigo, d.titulo, d.version, d.estado,
                      d.fecha_vigencia, d.creado_en, d.roles_permitidos,
                      d.aprobado_por, d.aprobado_en,
                      (select count(*) from asistente.document_chunks c
                        where c.document_id = d.id and c.vigente) as n_fragmentos
               from asistente.documents d
               where d.organization_id = %s
               -- Los pendientes PRIMERO: son los que piden una decision, y
               -- una lista que los mezcla alfabeticamente los esconde entre
               -- los veinte que ya estan resueltos.
               order by (d.estado = 'pendiente') desc, d.codigo, d.version desc""",
            (org,))
        return [dict(f) for f in cur.fetchall()]


def fragmentos_de(tenant: str, document_id: str) -> list[dict]:
    """
    El texto vigente de un documento, en orden -- lo que de verdad puede
    recuperar match_chunks() hoy. 'metadata' trae al menos 'seccion' (el
    numero, ej. '5.8'; ver nucleo/ingesta/docx.py) para que la pantalla
    agrupe fragmentos consecutivos del mismo numeral sin una consulta
    aparte.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select orden, contenido, metadata
               from asistente.document_chunks
               where organization_id = %s and document_id = %s and vigente
               order by orden""",
            (org, document_id))
        return [dict(f) for f in cur.fetchall()]


def guardar_herramienta_propuesta(tenant: str, descripcion_pedido: str,
                                  sondeo: dict, herramienta_propuesta: dict,
                                  propuesto_por: str) -> str:
    """
    Un borrador de Herramienta que el rol 'configuracion_guiada' arma
    despues de sondear una API real (nucleo/herramientas/sondeo.py). Nunca
    se activa sola -- ver aprobar_herramienta_propuesta(). Devuelve el id
    para que el turno pueda mencionarselo al ADMIN.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """insert into asistente.herramientas_propuestas
                 (organization_id, descripcion_pedido, sondeo,
                  herramienta_propuesta, propuesto_por)
               values (%s, %s, %s, %s, %s)
               returning id""",
            (org, descripcion_pedido, json.dumps(sondeo, ensure_ascii=False),
             json.dumps(herramienta_propuesta, ensure_ascii=False), propuesto_por))
        return str(cur.fetchone()["id"])


def herramientas_propuestas_de(tenant: str, estado: str | None = None) -> list[dict]:
    """'estado=None' trae todas (pendiente/aprobada/rechazada); pasar un
    estado puntual filtra en la consulta -- mismo patron que revisiones_de()."""
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select id, descripcion_pedido, sondeo, herramienta_propuesta,
                      propuesto_por, estado, motivo_rechazo, revisado_por,
                      creado_en, revisado_en
               from asistente.herramientas_propuestas
               where organization_id = %s
                 and (%s::text is null or estado = %s)
               order by creado_en desc""",
            (org, estado, estado))
        return [dict(f) for f in cur.fetchall()]


def herramienta_propuesta_de(tenant: str, propuesta_id: str) -> dict | None:
    """Una propuesta puntual -- para aprobar_herramienta_propuesta(), que
    necesita el 'herramienta_propuesta' completo antes de escribirlo al
    catalogo real."""
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select id, descripcion_pedido, sondeo, herramienta_propuesta,
                      propuesto_por, estado, motivo_rechazo, revisado_por,
                      creado_en, revisado_en
               from asistente.herramientas_propuestas
               where organization_id = %s and id = %s""",
            (org, propuesta_id))
        fila = cur.fetchone()
        return dict(fila) if fila else None


def resolver_herramienta_propuesta(tenant: str, propuesta_id: str, estado: str,
                                   revisado_por: str, motivo_rechazo: str | None = None) -> bool:
    """Aprobar o rechazar una propuesta -- la unica forma en que una de
    estas pasa de 'pendiente' a algo que una persona confirmo. Devuelve
    False si el id no existe o no es de este tenant."""
    with sesion(tenant) as (cur, org):
        cur.execute(
            """update asistente.herramientas_propuestas
               set estado = %s, revisado_por = %s, revisado_en = now(),
                   motivo_rechazo = %s
               where organization_id = %s and id = %s""",
            (estado, revisado_por, motivo_rechazo, org, propuesta_id))
        return cur.rowcount > 0


def clave_de_equivalencia(conversation_id: str | None, herramienta: str,
                          argumentos: dict) -> str | None:
    """
    Hash de (conversacion, herramienta, argumentos en forma canonica) (§3.4).

    Sirve para una sola cosa: que la IA no proponga dos veces lo mismo mientras
    la primera sigue viva. Canonica = claves ordenadas y separadores fijos, o
    el mismo pedido escrito en otro orden daria otro hash y pasaria como
    distinto.

    Sin conversacion no hay clave: una accion de legado no se compara con nada,
    y darle una la haria colisionar con las demas de legado.
    """
    if not conversation_id:
        return None
    canonico = json.dumps(argumentos or {}, sort_keys=True, ensure_ascii=False,
                          separators=(",", ":"))
    crudo = f"{conversation_id}|{herramienta}|{canonico}"
    return hashlib.sha256(crudo.encode("utf-8")).hexdigest()


def guardar_accion_propuesta(tenant: str, herramienta: str, argumentos: dict,
                             resumen: str, rol_solicitante: str,
                             propuesto_por: str,
                             conversation_id: str | None = None,
                             vigencia_minutos: int | None = None, *,
                             hash_argumentos: str | None = None,
                             origen: str | None = None,
                             contexto: dict | None = None
                             ) -> tuple[str, bool]:
    """
    Una escritura real (crear/editar algo en un sistema externo) que quedo
    pendiente porque su Herramienta declara requiere_confirmacion -- ver
    nucleo/modelo/motor.py, el punto donde se intercepta antes de llegar a
    _ejecutar_tool(). 'argumentos' guarda los valores REALES (no
    enmascarados, a diferencia de tool_calls): sin ellos no se podria
    ejecutar la accion al aprobar.

    Devuelve (id, ya_existia). 'ya_existia' es True cuando habia una propuesta
    EQUIVALENTE viva y se devuelve esa en vez de crear otra (T12): misma
    conversacion, misma herramienta, mismos argumentos. Sin eso, un cliente que
    insiste tres veces deja tres tickets para el mismo problema, y quien
    aprueba no tiene como saber que son el mismo.

    La deduplicacion la sostiene el INDICE, no una consulta previa: comprobar
    antes y escribir despues deja una ventana entre las dos, y ocho hilos
    concurrentes la encuentran.

    'vigencia_minutos' sale de la herramienta (§3.7). Si no la declara, la fila
    nace sin 'vence_en' -- fabricar un plazo seria inventar una decision que
    nadie tomo. Sin vence_en no vence; con el, aprobar despues es imposible.

    'hash_argumentos', 'origen' y 'contexto' (M06-A) solo los manda una
    herramienta IRREVERSIBLE: atan la aprobacion a la accion exacta, y el sello
    que se escribe al reservarla (reservar_accion) se calcula sobre ellos. Se
    escriben SOLO cuando vienen, asi una propuesta comun no depende de que la
    migracion de aprobacion vinculante este aplicada -- y una irreversible SI:
    sin esas columnas el insert falla y la accion no queda propuesta, que es
    fallar cerrado.
    """
    clave = clave_de_equivalencia(conversation_id, herramienta, argumentos)
    vinculante = hash_argumentos is not None
    cols_extra = (", hash_argumentos, origen, contexto" if vinculante else "")
    vals_extra = (", %s, %s, %s" if vinculante else "")
    params_extra = ((hash_argumentos, origen,
                     json.dumps(contexto or {}, ensure_ascii=False))
                    if vinculante else ())
    with sesion(tenant) as (cur, org):
        cur.execute(
            """insert into asistente.acciones_propuestas
                 (organization_id, herramienta, argumentos, resumen,
                  rol_solicitante, propuesto_por, conversation_id, vence_en,
                  clave_equivalencia""" + cols_extra + """)
               values (%s, %s, %s, %s, %s, %s, %s,
                       case when %s::int is null then null
                            else now() + make_interval(mins => %s::int) end,
                       %s""" + vals_extra + """)
               on conflict (organization_id, clave_equivalencia)
                 where estado in ('pendiente', 'ejecutando')
                 do nothing
               returning id""",
            (org, herramienta, json.dumps(argumentos, ensure_ascii=False),
             resumen, rol_solicitante, propuesto_por, conversation_id,
             vigencia_minutos, vigencia_minutos, clave) + params_extra)
        fila = cur.fetchone()
        if fila is not None:
            return str(fila["id"]), False

        # La equivalente viva gano la carrera (o ya estaba). No se crea otra y
        # se devuelve la que existe: el modelo tiene que recibir ESA, no una
        # copia -- si recibiera una nueva, hablaria de una accion que nadie va
        # a aprobar (T12).
        cur.execute(
            """select id from asistente.acciones_propuestas
               where organization_id = %s and clave_equivalencia = %s
                 and estado in ('pendiente', 'ejecutando')""",
            (org, clave))
        existente = cur.fetchone()
        if existente is None:
            # Carrera perdida contra algo que ya no esta vivo: el conflicto
            # existio y para cuando se fue a leer, la otra ya se resolvio.
            # Reintentar aca seria abrir un bucle; el turno lo informa.
            raise RuntimeError("no se pudo guardar la accion propuesta")
        if conversation_id:
            registrar_evento_de_accion(
                cur, org, str(existente["id"]), "accion_propuesta_duplicada",
                motivo="ya habia una propuesta equivalente viva",
                actor_tipo="sistema", conversation_id=conversation_id)
        return str(existente["id"]), True


def acciones_propuestas_de(tenant: str, estado: str | None = None) -> list[dict]:
    """
    'estado=None' trae todas -- mismo patron que herramientas_propuestas_de().

    SIN 'argumentos'. A diferencia de tool_calls, ahi estan los valores REALES
    y sin enmascarar (ver guardar_accion_propuesta): el telefono, la cedula, la
    direccion con los que se iba a escribir afuera. Para revisar una accion
    alcanza el resumen --que existe justamente para eso-- y quien la necesita
    completa para ejecutarla usa accion_propuesta_de(), que es otro camino y
    otra decision.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select id, herramienta, resumen, rol_solicitante,
                      propuesto_por, estado, motivo_rechazo, revisado_por,
                      resultado_ejecucion, codigo_error, creado_en, revisado_en
               from asistente.acciones_propuestas
               where organization_id = %s
                 and (%s::text is null or estado = %s)
               order by creado_en desc""",
            (org, estado, estado))
        return [dict(f) for f in cur.fetchall()]


def accion_propuesta_de(tenant: str, accion_id: str) -> dict | None:
    """Una propuesta puntual -- para ejecutarla al aprobar, que necesita
    'herramienta'+'argumentos' completos.

    'select *' a proposito (M06-A): trae 'hash_argumentos', 'origen',
    'contexto' y 'conversation_id' cuando la migracion ya esta aplicada, y
    sigue funcionando cuando todavia no -- en ese caso una irreversible llega
    sin huella y aprobacion.veredicto la bloquea (APROBACION_SIN_HUELLA)."""
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select *
               from asistente.acciones_propuestas
               where organization_id = %s and id = %s""",
            (org, accion_id))
        fila = cur.fetchone()
        return dict(fila) if fila else None


def resolver_accion_propuesta(tenant: str, accion_id: str, estado: str,
                              revisado_por: str, motivo_rechazo: str | None = None,
                              resultado_ejecucion: dict | None = None,
                              codigo_error: str | None = None) -> bool:
    """Aprobar o rechazar una accion. Si se aprueba y se ejecuta, el
    llamador pasa 'resultado_ejecucion' (lo que devolvio la API real) en la
    MISMA actualizacion -- para que 'aprobada' y 'ya se sabe que paso'
    queden juntos, nunca una fila 'aprobada' que en realidad todavia no se
    intento ejecutar. M06-F: solo actua sobre una fila 'pendiente' (hoy la
    usa unicamente /rechazar); una reservada o ya resuelta no se pisa.
    Devuelve False si el id no existe, no es de este tenant o ya no estaba
    pendiente -- el llamador distingue releyendo.

    Un rechazo deja su evento `accion_rechazada` {motivo} en la MISMA
    transaccion (contrato del relevo, T14 e I12). Hasta el 12/11/2026 no lo
    dejaba: el expediente de la accion decia 'rechazada' sin quien ni por que.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """update asistente.acciones_propuestas
               set estado = %s, revisado_por = %s, revisado_en = now(),
                   motivo_rechazo = %s, resultado_ejecucion = %s, codigo_error = %s
               where organization_id = %s and id = %s and estado = 'pendiente'
               returning conversation_id""",
            (estado, revisado_por, motivo_rechazo,
             json.dumps(resultado_ejecucion, ensure_ascii=False) if resultado_ejecucion is not None else None,
             codigo_error, org, accion_id))
        fila = cur.fetchone()
        if not fila:
            return False
        if estado == "rechazada":
            registrar_evento_de_accion(
                cur, org, accion_id, "accion_rechazada",
                motivo=(motivo_rechazo or None) and motivo_rechazo[:500],
                actor_tipo="operador", actor_nombre=revisado_por,
                conversation_id=fila["conversation_id"])
        return True


# =============================================================================
#  G3 -- el legado de acciones propuestas (contrato §11.4, X24, I6, I12)
# =============================================================================

def es_accion_de_legado(accion: dict) -> bool:
    """
    Si esta accion NO tiene con que revalidarse.

    El criterio es UNO SOLO y sale del contrato: sin `conversation_id` no hay
    contexto actual contra el cual comprobar que lo que se iba a hacer todavia
    tiene sentido (§3.7), asi que aprobarla es ejecutar a ciegas argumentos
    congelados -- lo que X24 prohibe.

    NO se mira la edad ni el tipo. Una accion de hace un minuto sin
    conversacion es igual de inejecutable que una de hace un mes: el problema
    nunca fue el tiempo, fue que no hay nada contra que revalidar. Y una regla
    por edad ademas se vuelve falsa sola, en silencio, el dia que alguien
    cambie el plazo.

    Hoy la columna no existe --llega en B5-- asi que esto es True para todas.
    Cuando exista, la misma funcion deja pasar las que la tengan, sin tocarla.
    """
    return not (accion or {}).get("conversation_id")


def registrar_evento_de_accion(cur, org, accion_id: str, tipo: str, *,
                               motivo: str | None = None,
                               actor_tipo: str = "operador",
                               actor_nombre: str | None = None,
                               conversation_id: str | None = None,
                               datos: dict | None = None) -> None:
    """
    Un evento en el expediente de una accion.

    Recibe el cursor en vez de abrir su propia sesion: I12 exige que el evento
    y el cambio de estado entren en la MISMA transaccion. Con una sesion propia
    existiria el estado intermedio donde la accion ya esta cancelada y nadie
    registro quien ni por que.
    """
    cur.execute(
        """insert into asistente.acciones_eventos
             (organization_id, accion_id, conversation_id, tipo, motivo,
              actor_tipo, actor_nombre, datos)
           values (%s, %s, %s, %s, %s, %s, %s, %s)""",
        (org, accion_id, conversation_id, tipo, motivo, actor_tipo,
         actor_nombre, json.dumps(datos or {}, ensure_ascii=False)))


def ultima_promesa_registrada(tenant: str, id_factura: str):
    """
    Cuando fue la ultima promesa que DEXTER dejo registrada sobre esta factura,
    o None si no hay ninguna.

    Devuelve None cuando consulto y no hay. LEVANTA si no pudo consultar -- y
    esa diferencia es el punto: quien llama distingue "no hay promesa" de "no
    pude averiguarlo", y lo segundo impide proponer. Tragarse el error aqui
    haria que una base caida pareciera un cliente sin historial.

    SOLO VE LO DE DEXTER. Una promesa que un agente cargo a mano en el panel
    de facturacion es invisible: esa API no permite consultarlas. Es una
    cobertura parcial, dicha y no disimulada.

    'aprobada' entra ademas de 'ejecutada_ok': entre que alguien aprueba y que
    el efecto se resuelve hay una ventana, y en esa ventana la promesa ya se
    decidio. Contarla como inexistente dejaria proponer una segunda.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select max(coalesce(revisado_en, creado_en)) as cuando
                 from asistente.acciones_propuestas
                where organization_id = %s
                  and estado in ('aprobada', 'ejecutando', 'ejecutada_ok', 'desconocida')
                  and argumentos ->> 'id_factura' = %s""",
            (org, str(id_factura)))
        fila = cur.fetchone()
        return fila["cuando"] if fila else None


def cancelar_accion_propuesta(tenant: str, accion_id: str, motivo: str,
                              cancelada_por: str) -> tuple[str | None, bool]:
    """
    Cancela una accion pendiente y deja su evento, en una sola transaccion.

    Devuelve (estado, la_cancelo_esta_llamada):

        (None, False)         no existe, o es de otro tenant
        ('cancelada', True)   la cancelo esta llamada
        ('cancelada', False)  ya estaba cancelada por alguien mas
        (<otro>, False)       ya estaba resuelta de otra forma

    Los dos booleanos importan y por eso el estado solo no alcanza: devolver
    'cancelada' a secas hacia indistinguible "la cancele" de "ya lo estaba", y
    el endpoint respondia 200 a la segunda. Dos operadores sobre la misma lista
    es lo normal, y el segundo tiene que enterarse de que llego tarde.

    'cancelada' NO es 'rechazada'. Rechazada es "alguien la evaluo y dijo que
    no"; cancelada es "quedo obsoleta y nadie la va a evaluar". Las dos evitan
    la ejecucion, pero en un registro que existe para auditar decir cual fue es
    el registro entero.
    """
    with sesion(tenant) as (cur, org):
        # El 'and estado' del UPDATE es el candado: dos operadores cancelando a
        # la vez, o un doble clic, escriben una sola vez y el segundo se entera.
        cur.execute(
            """update asistente.acciones_propuestas
               set estado = 'cancelada', motivo_rechazo = %s,
                   revisado_por = %s, revisado_en = now()
               where organization_id = %s and id = %s and estado = 'pendiente'
               returning id""",
            (motivo, cancelada_por, org, accion_id))
        if cur.fetchone() is None:
            cur.execute(
                """select estado from asistente.acciones_propuestas
                   where organization_id = %s and id = %s""", (org, accion_id))
            fila = cur.fetchone()
            return (fila["estado"], False) if fila else (None, False)

        registrar_evento_de_accion(
            cur, org, accion_id, "accion_cancelada", motivo=motivo,
            actor_nombre=cancelada_por)
        return "cancelada", True


def registrar_aprobacion_rechazada(tenant: str, accion_id: str, motivo: str,
                                   intentada_por: str | None) -> None:
    """
    Deja constancia de que alguien intento aprobar una accion de legado.

    Un 409 se responde y se pierde. Un intento repetido contra el legado es
    algo que deberia poder verse -- si pasa seguido, lo que falta es explicar
    mejor por que esas acciones no se aprueban, no repetir el rechazo.
    """
    with sesion(tenant) as (cur, org):
        registrar_evento_de_accion(
            cur, org, accion_id, "accion_aprobacion_rechazada", motivo=motivo,
            actor_tipo="operador" if intentada_por else "sistema",
            actor_nombre=intentada_por)


# =============================================================================
#  B5 -- aprobar una accion, en los cuatro pasos de §9.3
# =============================================================================
#  1. reservar   transaccion corta y CONDICIONADA. Quien obtiene la fila sigue.
#  2. revalidar  fuera de transaccion (§3.7). Lo hace el llamador.
#  3. ejecutar   fuera de transaccion. Lo hace el llamador.
#  4. resolver   transaccion corta con el desenlace.
#
#  Los pasos 2 y 3 NO estan aca a proposito: mantener una transaccion abierta
#  mientras se espera una API deja sesiones 'idle in transaction' detras del
#  pooler, y eso ya se midio una vez (X23). El estado 'ejecutando' existe
#  justamente para cubrir ese hueco sin lock: dice "alguien la tomo" sin que
#  nadie tenga una transaccion abierta.

def reservar_accion(tenant: str, accion_id: str, reservada_por: str) -> dict:
    """
    Paso 1: toma la accion para ejecutarla, o explica por que no se puede.

    Devuelve {'ok': True, 'accion': fila} o {'ok': False, 'motivo': <codigo>}.

    Las tres condiciones viajan DENTRO del UPDATE y no antes: comprobarlas en
    una consulta aparte deja una ventana entre la comprobacion y la escritura,
    y dos operadores que aprueban a la vez la encuentran. Solo el que obtiene
    la fila sigue; el otro recibe 'ya_no_pendiente' y no ejecuta nada.

    Motivos posibles:
        no_existe          otro tenant, o nunca existio
        de_legado          sin conversation_id (X24). No se reserva jamas.
        vencida            paso su vence_en -- se marca 'vencida' al pasar
        conversacion_cerrada
        ya_no_pendiente    alguien llego primero
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select id, estado, conversation_id, vence_en, herramienta,
                      argumentos,
                      to_jsonb(a) ->> 'hash_argumentos' as hash_argumentos,
                      to_jsonb(a) ->> 'origen' as origen,
                      (vence_en is not null and vence_en <= now()) as expirada,
                      (select estado from asistente.conversations c
                        where c.id = a.conversation_id) as estado_conversacion
               from asistente.acciones_propuestas a
               where organization_id = %s and id = %s""",
            (org, accion_id))
        previa = cur.fetchone()
        if previa is None:
            return {"ok": False, "motivo": "no_existe"}
        if not previa["conversation_id"]:
            return {"ok": False, "motivo": "de_legado", "estado": previa["estado"]}

        # Vencida: se marca al pasar por aca. No hay proceso que venza acciones
        # solo --§11.4 lo prohibe para el legado y no hace falta para el resto--
        # asi que el momento de descubrirlo es cuando alguien la toca.
        if previa["expirada"] and previa["estado"] == "pendiente":
            cur.execute(
                """update asistente.acciones_propuestas
                   set estado = 'vencida', revisado_en = now()
                   where organization_id = %s and id = %s and estado = 'pendiente'""",
                (org, accion_id))
            if cur.rowcount:
                registrar_evento_de_accion(
                    cur, org, accion_id, "accion_vencida",
                    motivo="paso su plazo de vigencia antes de que alguien la aprobara",
                    actor_tipo="sistema",
                    conversation_id=str(previa["conversation_id"]))
            return {"ok": False, "motivo": "vencida"}

        # M06-F: RESERVAR ES APROBAR, y para una accion con aprobacion
        # vinculante (la que guardo hash y origen al proponerse: las
        # irreversibles) el SELLO se escribe en esta MISMA escritura. No hay una
        # segunda maquina de aprobacion: es el compare-and-set de B5 con una
        # columna mas. El sello ata empresa, organizacion, herramienta, origen,
        # huella y aprobador; las tres primeras condiciones del WHERE aseguran
        # que se calcula sobre lo mismo que la fila tiene al escribirlo, y el
        # trigger de la tabla impide cambiarlo despues.
        #
        # 'to_jsonb(a)' arriba y no las columnas por nombre: asi, con la
        # migracion todavia sin aplicar, una propuesta comun sigue reservandose
        # igual que en B5 (hash NULL -> sin sello), y una vinculante no puede
        # existir porque no pudo guardarse.
        vinculante = bool(previa["hash_argumentos"])
        extra_set, extra_where = "", ""
        if vinculante:
            from nucleo.seguridad.aprobacion import sello_de
            sello = sello_de(tenant=tenant, organization_id=str(org),
                             herramienta=previa["herramienta"],
                             origen=previa["origen"] or "",
                             huella=previa["hash_argumentos"],
                             aprobador=reservada_por)
            extra_set = ", sello_aprobacion = %s"
            extra_where = (" and a.herramienta = %s and a.hash_argumentos = %s"
                           " and a.origen is not distinct from %s")
        cur.execute(
            """update asistente.acciones_propuestas a
               set estado = 'ejecutando', revisado_por = %s, revisado_en = now()"""
            + extra_set + """
               where a.organization_id = %s and a.id = %s
                 and a.estado = 'pendiente'
                 and (a.vence_en is null or a.vence_en > now())
                 and a.conversation_id is not null
                 and exists (select 1 from asistente.conversations c
                              where c.id = a.conversation_id
                                and c.organization_id = a.organization_id
                                and c.estado = 'abierta')""" + extra_where + """
               returning a.*""",
            (reservada_por,) + ((sello,) if vinculante else ()) + (org, accion_id)
            + ((previa["herramienta"], previa["hash_argumentos"], previa["origen"])
               if vinculante else ()))
        fila = cur.fetchone()
        if fila is None:
            if (previa["estado_conversacion"] or "") != "abierta":
                return {"ok": False, "motivo": "conversacion_cerrada"}
            return {"ok": False, "motivo": "ya_no_pendiente",
                    "estado": previa["estado"]}
        return {"ok": True, "accion": dict(fila)}


def liberar_accion(tenant: str, accion_id: str, motivo: str) -> bool:
    """
    Devuelve una accion reservada a 'pendiente' (§9.3 paso 2).

    Es para UN solo caso: la revalidacion no se pudo correr --API caida,
    timeout-- asi que no se sabe si la condicion se cumple. Como no se ejecuto
    nada, la accion vuelve a estar disponible y el operador ve "no se pudo
    comprobar, reintentar".

    NO se usa cuando la revalidacion corre y falla: eso es 'vencida', porque la
    condicion se comprobo y no se cumple. La diferencia es la misma de siempre:
    no saber no es lo mismo que saber que no.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """update asistente.acciones_propuestas
               set estado = 'pendiente', revisado_por = null, revisado_en = null,
                   codigo_error = %s
               where organization_id = %s and id = %s and estado = 'ejecutando'""",
            (motivo[:200], org, accion_id))
        return cur.rowcount > 0


def vencer_accion(tenant: str, accion_id: str, codigo: str,
                  conversation_id: str | None = None) -> bool:
    """
    La revalidacion corrio y su condicion NO se cumple (§3.7): la accion ya no
    aplica y no se va a ejecutar. 'codigo' dice cual condicion fallo.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """update asistente.acciones_propuestas
               set estado = 'vencida', revisado_en = now(), codigo_error = %s
               where organization_id = %s and id = %s
                 and estado in ('ejecutando', 'pendiente')""",
            (codigo[:200], org, accion_id))
        if not cur.rowcount:
            return False
        registrar_evento_de_accion(
            cur, org, accion_id, "accion_vencida", motivo=codigo[:500],
            actor_tipo="sistema", conversation_id=conversation_id)
        return True


def resolver_ejecucion_de_accion(tenant: str, accion_id: str, *,
                                 resultado: dict | None, codigo_error: str | None,
                                 incierto: bool = False,
                                 aprobada_por: str | None = None,
                                 conversation_id: str | None = None) -> bool:
    """
    Paso 4: el desenlace de la ejecucion, con su evento (I12).

        codigo_error None      -> ejecutada_ok
        incierto               -> desconocida       (unknown != failed)
        resto                  -> ejecutada_fallo

    'desconocida' es terminal y NO se reintenta sola (§9.3 paso 5): el pedido
    pudo haber llegado al sistema externo. Reintentar a ciegas un ticket que
    quiza ya existe manda dos visitas tecnicas al mismo cliente.

    La condicion 'estado = ejecutando' es lo que hace que una doble aprobacion
    no pueda escribir dos veces: la segunda no reservo, asi que nunca llega
    aca, y si llegara no encontraria fila.
    """
    if incierto:
        estado, tipo = "desconocida", "accion_desconocida"
    elif codigo_error:
        estado, tipo = "ejecutada_fallo", "accion_aprobada"
    else:
        estado, tipo = "ejecutada_ok", "accion_aprobada"

    with sesion(tenant) as (cur, org):
        cur.execute(
            """update asistente.acciones_propuestas
               set estado = %s, revisado_en = now(),
                   resultado_ejecucion = %s, codigo_error = %s
               where organization_id = %s and id = %s and estado = 'ejecutando'""",
            (estado, json.dumps(resultado, ensure_ascii=False) if resultado is not None else None,
             (codigo_error or None) and codigo_error[:200], org, accion_id))
        if not cur.rowcount:
            return False
        registrar_evento_de_accion(
            cur, org, accion_id, tipo,
            motivo=(codigo_error or None) and codigo_error[:500],
            actor_tipo="operador" if aprobada_por else "sistema",
            actor_nombre=aprobada_por, conversation_id=conversation_id,
            datos={"desenlace": estado})
        return True


def vincular_accion_a_conversacion(tenant: str, accion_id: str,
                                   conversation_id: str,
                                   vigencia_minutos: int | None = None) -> str:
    """
    Le pone conversacion, vigencia y clave de equivalencia a una accion recien
    propuesta.

    POR QUE EN DOS PASOS Y NO AL INSERTAR: durante el turno todavia NO existe
    el conversation_id -- la conversacion se crea o se reusa recien al
    persistir el turno, en api.py. Es el mismo problema que ya tenian
    'tool_calls' y los archivos generados, y se resuelve igual: el motor
    escribe lo que sabe, y api.py completa cuando el id existe.

    La ventana entre los dos pasos es segura y NO hay que taparla: mientras la
    accion no tiene conversacion se la trata como de legado, asi que NO SE
    PUEDE APROBAR (X24). Falla cerrado, que es el lado correcto -- y nadie
    puede aprobar en ese lapso porque el operador todavia no la vio.

    Devuelve 'vinculada', 'duplicada' (ya habia una equivalente viva: esta se
    cancela en vez de quedar como segunda propuesta del mismo pedido) o
    'no_encontrada'.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select herramienta, argumentos, estado
               from asistente.acciones_propuestas
               where organization_id = %s and id = %s""",
            (org, accion_id))
        fila = cur.fetchone()
        if fila is None:
            return "no_encontrada"

        clave = clave_de_equivalencia(conversation_id, fila["herramienta"],
                                      fila["argumentos"] or {})
        try:
            cur.execute(
                """update asistente.acciones_propuestas
                   set conversation_id = %s, clave_equivalencia = %s,
                       vence_en = case when %s::int is null then null
                                       else creado_en + make_interval(mins => %s::int) end
                   where organization_id = %s and id = %s
                     and conversation_id is null""",
                (conversation_id, clave, vigencia_minutos, vigencia_minutos,
                 org, accion_id))
        except psycopg.errors.UniqueViolation:
            # Ya hay una equivalente viva en esta conversacion: el cliente
            # pidio dos veces lo mismo. La segunda se cancela --con su motivo,
            # como cualquier cancelacion-- en vez de quedar viva sin
            # conversacion, que la volveria indistinguible del legado.
            cur.execute(
                """update asistente.acciones_propuestas
                   set estado = 'cancelada',
                       motivo_rechazo = 'duplicada: ya habia una propuesta '
                                        'equivalente viva en esta conversacion',
                       revisado_en = now()
                   where organization_id = %s and id = %s and estado = 'pendiente'""",
                (org, accion_id))
            if cur.rowcount:
                registrar_evento_de_accion(
                    cur, org, accion_id, "accion_propuesta_duplicada",
                    motivo="ya habia una propuesta equivalente viva",
                    actor_tipo="sistema", conversation_id=conversation_id)
            return "duplicada"
        return "vinculada" if cur.rowcount else "no_encontrada"


def barrer_acciones_ejecutando(tenant: str, minutos: int, limite: int = 50) -> list[dict]:
    """
    T20 (c): las `ejecutando` que quedaron colgadas pasan a `desconocida`.

    Se llega a este estado de una sola forma: el proceso murio entre la reserva
    (§9.3 paso 1) y el desenlace (paso 4). Y eso significa que el pedido PUDO
    haber salido -- la unica respuesta honesta es que no se sabe.

    POR QUE 'desconocida' Y NO 'pendiente': devolverla a la cola seria
    invitarla a ejecutarse otra vez, y nadie puede demostrar que la primera no
    llego. Un ticket duplicado son dos visitas tecnicas al mismo cliente, y eso
    no se deshace. X21 lo prohibe expresamente: el reconciliador nunca
    reejecuta una accion por su cuenta.

    El UPDATE es la transicion completa --seleccionar y escribir en un solo
    paso, condicionado a que siga 'ejecutando'-- asi que dos reconciliadores
    corriendo a la vez no pueden resolver la misma fila dos veces: el segundo
    no la encuentra.

    'minutos' NO se elige aca: viene de §14.1 Q4, que lo fijo como default de
    plataforma y no como configuracion por tenant.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """update asistente.acciones_propuestas
               set estado = 'desconocida', revisado_en = now(),
                   codigo_error = 'ejecutando_huerfana'
               where id in (
                 select id from asistente.acciones_propuestas
                  where organization_id = %s and estado = 'ejecutando'
                    and revisado_en < now() - make_interval(mins => %s::int)
                  order by revisado_en
                  limit %s
                  for update skip locked)
               returning id, conversation_id, herramienta""",
            (org, minutos, limite))
        barridas = [dict(f) for f in cur.fetchall()]
        for fila in barridas:
            registrar_evento_de_accion(
                cur, org, str(fila["id"]), "accion_desconocida",
                motivo=f"quedo 'ejecutando' mas de {minutos} min: el proceso murio "
                       f"entre la reserva y el desenlace, y no se sabe si el "
                       f"efecto llego a ocurrir",
                actor_tipo="sistema",
                conversation_id=str(fila["conversation_id"]) if fila["conversation_id"] else None)
    #  CONDICION 4 de la autonomia ganada (PRD §2): no se sabe si el efecto
    #  ocurrio. La herramienta pierde la autonomia, si la tenia. Despues del
    #  commit de arriba, y sin romper el barrido si no se puede escribir.
    for herramienta in sorted({str(f.get("herramienta") or "") for f in barridas} - {""}):
        try:
            from nucleo.persistencia import autonomia_ganada as registro_autonomia

            registro_autonomia.degradar(tenant, herramienta,
                                        "una ejecucion quedo huerfana: no se sabe si ocurrio",
                                        {"barridas": len(barridas)})
        except (Exception, SystemExit) as e:                     # noqa: BLE001
            registrar("autonomia_ganada", "no se pudo degradar la autonomia",
                      tenant=tenant, herramienta=herramienta, error=e)
    return barridas


def barrer_acciones_vencidas(tenant: str, limite: int = 50) -> list[dict]:
    """
    T20 (d): las `pendiente` que pasaron su plazo -> `vencida`, con evento.

    Es lo mismo que hace reservar_accion() al tropezarse con una, pero sin
    esperar a que alguien la toque: una propuesta vencida que sigue figurando
    como 'pendiente' invita a aprobarla, y quien lo intente recibe un 409 que
    parece una falla del sistema.

    NO alcanza a las de legado: no tienen vence_en, asi que el filtro las deja
    fuera solo. Es lo que §11.4 pide --nada de vencerlas para que
    desaparezcan-- y conviene que sea por construccion y no por una condicion
    aparte que alguien pueda borrar.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """update asistente.acciones_propuestas
               set estado = 'vencida', revisado_en = now(),
                   codigo_error = coalesce(codigo_error, 'plazo_cumplido')
               where id in (
                 select id from asistente.acciones_propuestas
                  where organization_id = %s and estado = 'pendiente'
                    and vence_en is not null and vence_en <= now()
                  order by vence_en
                  limit %s
                  for update skip locked)
               returning id, conversation_id""",
            (org, limite))
        vencidas = [dict(f) for f in cur.fetchall()]
        for fila in vencidas:
            registrar_evento_de_accion(
                cur, org, str(fila["id"]), "accion_vencida",
                motivo="paso su plazo de vigencia sin que nadie la aprobara",
                actor_tipo="sistema",
                conversation_id=str(fila["conversation_id"]) if fila["conversation_id"] else None)
        return vencidas


def acciones_de_conversacion(tenant: str, conversation_id: str) -> list[dict]:
    """
    Las acciones de una conversacion, para la pantalla del hilo.

    SIN 'argumentos', igual que la lista general: son los valores reales sin
    enmascarar. El resumen existe para que quien aprueba lea "Crear ticket 'No
    tiene internet' para el servicio 1234" en vez del JSON crudo.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select id, herramienta, resumen, estado, motivo_rechazo,
                      revisado_por, codigo_error, creado_en, revisado_en,
                      vence_en,
                      (vence_en is not null and vence_en <= now()) as expirada
               from asistente.acciones_propuestas
               where organization_id = %s and conversation_id = %s
               order by creado_en desc""",
            (org, conversation_id))
        return [dict(f) for f in cur.fetchall()]


def eventos_de_accion(tenant: str, accion_id: str) -> list[dict]:
    """El expediente de una accion, en orden. Solo lectura y tenant-scoped."""
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select tipo, motivo, actor_tipo, actor_nombre, datos, creado_en
               from asistente.acciones_eventos
               where organization_id = %s and accion_id = %s
               order by creado_en asc, id asc""",
            (org, accion_id))
        return [dict(f) for f in cur.fetchall()]


def guardar_revision_supervisor(tenant: str, conversation_id: str,
                                es_buen_ejemplo: bool, caso: str | None,
                                justificacion: str,
                                aporte_sugerido: str | None) -> None:
    """
    El veredicto del supervisor sobre una conversacion ya cerrada (ver
    nucleo/seguimiento/supervisor.py, el unico llamador). 'on conflict do
    nothing': el disparador (conversacion marcada 'resuelta') solo pasa una
    vez por conversacion real, asi que una segunda fila para el mismo id
    seria un reintento, no una revision nueva -- se descarta en silencio en
    vez de pisar el veredicto original.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """insert into asistente.revisiones_supervisor
                 (organization_id, conversation_id, es_buen_ejemplo, caso,
                  justificacion, aporte_sugerido)
               values (%s, %s, %s, %s, %s, %s)
               on conflict (conversation_id) do nothing""",
            (org, conversation_id, es_buen_ejemplo, caso, justificacion,
             aporte_sugerido))


def revisiones_de(tenant: str, estado: str | None = None) -> list[dict]:
    """
    Las revisiones del supervisor, con el mensaje del cliente que abrio la
    conversacion como referencia rapida -- lo que necesita /manual para
    mostrar de que se trataba sin abrir la conversacion completa.

    'estado=None' trae todas (pendiente/aprobado/descartado); pasar un
    estado puntual filtra en la consulta.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select r.id, r.conversation_id, r.es_buen_ejemplo, r.caso,
                      r.justificacion, r.aporte_sugerido, r.estado,
                      r.revisado_por, r.creado_en, r.revisado_en,
                      c.usuario_externo, c.canal, c.rol_efectivo,
                      (select contenido from asistente.messages m
                        where m.conversation_id = r.conversation_id
                          and m.rol = 'user'
                        order by m.creado_en asc limit 1) as primer_mensaje
               from asistente.revisiones_supervisor r
               join asistente.conversations c on c.id = r.conversation_id
               where r.organization_id = %s
                 and (%s::text is null or r.estado = %s)
               order by r.creado_en desc""",
            (org, estado, estado))
        return [dict(f) for f in cur.fetchall()]


def actualizar_estado_revision(tenant: str, revision_id: str, estado: str,
                               revisado_por: str | None) -> bool:
    """Aprobar o descartar una revision del supervisor -- la unica forma en
    que una de estas pasa de 'pendiente' a algo que una persona confirmo.
    Devuelve False si el id no existe o no es de este tenant."""
    with sesion(tenant) as (cur, org):
        cur.execute(
            """update asistente.revisiones_supervisor
               set estado = %s, revisado_por = %s, revisado_en = now()
               where organization_id = %s and id = %s""",
            (estado, revisado_por, org, revision_id))
        return cur.rowcount > 0


_COLUMNAS_DEL_RESUMEN: list[bool] = []
#: Cuando se pregunto por ultima vez y la respuesta fue NO. Sin esto, hasta
#: que se aplique la migracion cada sondeo del detalle (cada pocos segundos
#: por pantalla abierta) haria una consulta mas a information_schema.
_SIN_COLUMNAS_DESDE: list[float] = []
_VOLVER_A_PREGUNTAR_SEGUNDOS = 60.0


def _hay_columnas_del_resumen(cur) -> bool:
    """Si la base ya tiene resumen_en / resumen_por / resumen_origen
    (supabase/202612011200_cuando_se_resumio.sql). Las migraciones se aplican
    aparte del deploy: un UPDATE que las nombre sin que existan fallaria y se
    llevaria puesto el resumen entero. Se pregunta en vez de suponer.

    Solo se recuerda el SI: una columna que aparece no desaparece, y asi la
    migracion aplicada con el motor andando se nota sin reiniciarlo."""
    if _COLUMNAS_DEL_RESUMEN:
        return True
    import time

    if (_SIN_COLUMNAS_DESDE
            and time.monotonic() - _SIN_COLUMNAS_DESDE[0] < _VOLVER_A_PREGUNTAR_SEGUNDOS):
        return False
    cur.execute("""select count(*) as n from information_schema.columns
                    where table_schema = 'asistente'
                      and table_name = 'conversations'
                      and column_name in ('resumen_en', 'resumen_por',
                                          'resumen_origen')""")
    fila = cur.fetchone()
    if fila and int(fila["n"]) == 3:
        _COLUMNAS_DEL_RESUMEN.append(True)
        _SIN_COLUMNAS_DESDE.clear()
        return True
    _SIN_COLUMNAS_DESDE[:] = [time.monotonic()]
    return False


#: El sello, cuando el texto del resumen CAMBIA. Va dentro del mismo UPDATE:
#: en Postgres el lado derecho de un SET ve la fila de ANTES, asi que
#: `resumen` aca es el viejo. Los valores los arma `_valores_del_sello`.
_SELLO_DEL_RESUMEN = """,
                   resumen_origen = case when nullif(%s, '') is not null
                                          and %s <> coalesce(resumen, '')
                                         then %s else resumen_origen end,
                   resumen_por = case when nullif(%s, '') is not null
                                       and %s <> coalesce(resumen, '')
                                      then %s else resumen_por end,
                   resumen_en = case when nullif(%s, '') is not null
                                      and %s <> coalesce(resumen, '')
                                     then now() else resumen_en end"""


def _valores_del_sello(nuevo: str, origen: str, por: str | None) -> tuple:
    return (nuevo, nuevo, origen, nuevo, nuevo, por, nuevo, nuevo)


def guardar_resumen(tenant: str, conversation_id: str, resumen: str) -> None:
    """Deja el resumen en la conversacion y la marca cerrada, en un solo paso.

    Nunca rompe el turno si falla: perder un resumen es feo, no poder
    contestarle a un cliente es peor.
    """
    try:
        with sesion(tenant) as (cur, org):
            #  Se sella solo si el texto cambia: casi siempre se reusa el de
            #  la escalada, y eso no es un resumen nuevo.
            sello = _hay_columnas_del_resumen(cur)
            cur.execute(
                """update asistente.conversations
                   set resumen = %s, estado = 'cerrada', actualizado_en = now()"""
                + (_SELLO_DEL_RESUMEN if sello else "") + """
                   where organization_id = %s and id = %s""",
                (resumen,
                 *(_valores_del_sello(resumen or "", "inactividad", None)
                   if sello else ()),
                 org, conversation_id))
    except Exception as e:
        registrar("resumen", "no se pudo guardar", conversation_id=id_interno(conversation_id),
                  error=e)


def resumen_actual(tenant: str, conversation_id: str) -> dict | None:
    """{"resumen", "siguiente_paso"} de la conversacion, o None si no existe
    en este tenant. Vacios como "" y no como None: quien compara no tiene que
    distinguir entre los dos."""
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select coalesce(resumen, '') as resumen,
                      coalesce(escalada_siguiente_paso, '') as siguiente_paso
                 from asistente.conversations
                where organization_id = %s and id = %s""",
            (org, conversation_id))
        fila = cur.fetchone()
        return dict(fila) if fila else None


def reescribir_resumen(tenant: str, conversation_id: str, *, resumen: str,
                       siguiente_paso: str, antes: dict, autor: str,
                       autor_usuario_id: str) -> bool:
    """Reemplaza el resumen y el proximo paso con lo que preparo una persona
    con el boton de la bandeja (01/12/2026). Ver `nucleo/seguimiento/resumen.py`.

    SOLO SI NADIE LO CAMBIO MIENTRAS TANTO. `antes` es lo que se leyo al
    empezar: entre esa lectura y esta escritura pasa la llamada al modelo, y
    en ese rato puede escalar la conversacion (el evaluador escribe los mismos
    campos) o alguien mas tocar el boton. Si cambio, no se pisa: devuelve
    False y quien llamo lo dice.

    EL ANTERIOR NO SE PIERDE: si habia uno, queda como NOTA INTERNA firmada
    por quien lo actualizo, EN LA MISMA TRANSACCION. O quedan el resumen nuevo
    y la nota con el viejo, o no queda ninguno: una nota que dice «actualizo
    el resumen» sin que se haya actualizado seria tan falsa como perder el
    viejo. La nota es rol 'nota': nunca le llega al cliente ni al modelo
    (ver agregar_nota_interna).

    NO toca `estado` ni `actualizado_en`. Al reves que `guardar_resumen`, esto
    no cierra nada; y `actualizado_en` es el reloj de la inactividad y el
    orden de la bandeja: resumir no es que el cliente haya escrito.

    Un `siguiente_paso` vacio deja el que habia: que el modelo no lo escriba
    no es lo mismo que «no falta nada».

    LA HORA SE SELLA AUNQUE EL TEXTO SALGA IGUAL: alguien pidio uno nuevo y
    se preparo. Lo que se quiere saber es cuando se miro el chat por ultima
    vez, no cuando cambio una palabra.
    """
    nombre, usuario = validar_autor(autor, autor_usuario_id)
    viejo = (antes.get("resumen") or "").strip()
    paso_viejo = (antes.get("siguiente_paso") or "").strip()
    with sesion(tenant) as (cur, org):
        sello = _hay_columnas_del_resumen(cur)
        cur.execute(
            #  EL PROXIMO PASO, SOLO EN UNA ESCALADA (auditoria 01/12/2026).
            #  `escalada_siguiente_paso` no es solo texto: el barrido de
            #  conversaciones inactivas de la IA (conversaciones_ia_inactivas)
            #  saltea las que lo tienen, porque lo lee como «alguien anoto que
            #  sigue». Escribirlo en una que nunca escalo la dejaba abierta
            #  para siempre.
            """update asistente.conversations
                  set resumen = %s,
                      escalada_siguiente_paso = case
                        when escalada_a_humano
                          then coalesce(nullif(%s, ''), escalada_siguiente_paso)
                        else escalada_siguiente_paso end"""
            + (""",
                      resumen_en = now(), resumen_por = %s,
                      resumen_origen = 'persona'""" if sello else "") + """
                where organization_id = %s and id = %s
                  and coalesce(resumen, '') = %s
                  and coalesce(escalada_siguiente_paso, '') = %s""",
            (resumen, siguiente_paso, *((nombre,) if sello else ()),
             org, conversation_id,
             antes.get("resumen") or "", antes.get("siguiente_paso") or ""))
        if cur.rowcount == 0:
            return False
        #  Si salio el mismo texto no hay nada que conservar: una nota que
        #  dice que el anterior decia lo mismo que el actual es ruido.
        if viejo and viejo != (resumen or "").strip():
            texto = f"Actualizó el resumen. El anterior decía: «{viejo}»"
            if paso_viejo:
                texto += f" Qué faltaba: «{paso_viejo}»"
            cur.execute(
                """insert into asistente.messages
                     (organization_id, conversation_id, rol, contenido,
                      origen, autor_usuario_id, autor_nombre)
                   values (%s, %s, 'nota', %s, 'humano', %s, %s)""",
                (org, conversation_id, f"({nombre}) {texto}", usuario, nombre))
        return True


def cuando_se_resumio(tenant: str, conversation_id: str) -> dict:
    """{"resumen_en", "resumen_por", "resumen_origen"} de la conversacion,
    todos None si la migracion no esta o no hay registro. Va aparte de
    `mensajes_de` para no meter columnas opcionales en esa consulta."""
    vacio = {"resumen_en": None, "resumen_por": None, "resumen_origen": None}
    try:
        with sesion(tenant) as (cur, org):
            if not _hay_columnas_del_resumen(cur):
                return vacio
            cur.execute(
                """select resumen_en, resumen_por, resumen_origen
                     from asistente.conversations
                    where organization_id = %s and id = %s""",
                (org, conversation_id))
            fila = cur.fetchone()
            return dict(fila) if fila else vacio
    except Exception as e:
        #  Que no se pueda decir CUANDO no puede tumbar el detalle entero.
        registrar("resumen", "no se pudo leer cuando se resumio",
                  conversation_id=id_interno(conversation_id), error=e)
        return vacio


def conversacion_vencida(tenant: str, canal: str, usuario_externo: str,
                         horas_inactividad: int | None):
    """
    La conversacion de este usuario que quedo ABIERTA pero ya paso el plazo de
    inactividad, con sus mensajes -- para resumirla y cerrarla.

    Devuelve None si no hay ninguna, o si el tenant no configuro el plazo.
    """
    if not horas_inactividad:
        return None
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select id, resumen from asistente.conversations
               where organization_id = %s and canal = %s and usuario_externo = %s
                 and estado = 'abierta'
                 and actualizado_en <= now() - (%s * interval '1 hour')
               order by actualizado_en desc limit 1""",
            (org, canal, usuario_externo, horas_inactividad))
        fila = cur.fetchone()
        if not fila:
            return None
        # EL RESUMEN QUE YA HABIA, ¿CUENTA TODO? (auditoria 01/12/2026). Al
        # cerrar se reusa el de la escalada o el del boton de la bandeja, y es
        # lo que el modelo recibe si el cliente vuelve. Si despues de
        # escribirlo hubo mensajes, ya no cuenta todo: el cliente pudo cambiar
        # de tema. Con la hora del resumen se sabe; sin ella (anterior al
        # 01/12/2026, o sin la migracion) se sigue reusando, como antes.
        vigente = True
        if fila["resumen"] and _hay_columnas_del_resumen(cur):
            cur.execute(
                """select exists (
                     select 1 from asistente.messages m
                      where m.organization_id = c.organization_id
                        and m.conversation_id = c.id
                        and m.rol = any(%s)
                        and m.creado_en > c.resumen_en) as hay
                     from asistente.conversations c
                    where c.organization_id = %s and c.id = %s
                      and c.resumen_en is not null""",
                (list(regla_historial.ROLES_DEL_MODELO), org, fila["id"]))
            despues = cur.fetchone()
            vigente = not (despues and despues["hay"])
        # El insumo del resumen pasa por la MISMA regla que el historial del
        # modelo (nucleo/relevo/historial.py). Antes eran todas las filas, y
        # todo lo que no era 'user' se volvia 'assistant': una nota interna
        # entraba al resumen como si el asistente se la hubiera dicho al
        # cliente, y ese resumen es contexto del modelo en la conversacion
        # siguiente (D12). Las notas se excluyen en el SQL y otra vez en la
        # regla.
        cur.execute(
            """select rol, contenido, origen, autor_nombre, estado_entrega from asistente.messages
               where organization_id = %s and conversation_id = %s
                 and rol = any(%s)
               order by creado_en""",
            (org, fila["id"], list(regla_historial.ROLES_DEL_MODELO)))
        mensajes = regla_historial.construir(cur.fetchall())
    return {"conversation_id": str(fila["id"]),
            "resumen_previo": fila["resumen"],
            #  False si hubo mensajes despues de escribirlo: hay que
            #  redactarlo de nuevo, y el previo queda solo de respaldo.
            "resumen_vigente": vigente,
            "historial": mensajes}


def resumen_anterior(tenant: str, canal: str,
                     usuario_externo: str) -> tuple[str, float] | None:
    """
    El resumen de la ultima conversacion CERRADA de este usuario, Y CUANTAS
    HORAS HACE que se cerro.

    Las horas no son un adorno. Este resumen entra al contexto del turno
    nuevo (nucleo/canales/api.py), y sin fecha una conversacion de hace dos
    horas y una de hace un mes le llegan al modelo EXACTAMENTE IGUAL. Medido
    en produccion el 07/09/2026: ante un "Hola", el asistente contesto "veo
    que estuvimos hablando HACE UN MOMENTO sobre un problema de internet" --
    la conversacion era del 12/08, veintiseis dias antes. El resumen era
    correcto; lo unico falso era el cuando, que es lo unico que no se le
    habia dicho.
    """
    try:
        with sesion(tenant) as (cur, org):
            cur.execute(
                """select resumen,
                          extract(epoch from (now() - actualizado_en)) / 3600
                            as horas
                     from asistente.conversations
                   where organization_id = %s and canal = %s and usuario_externo = %s
                     and estado = 'cerrada' and resumen is not null
                   order by actualizado_en desc limit 1""",
                (org, canal, usuario_externo))
            fila = cur.fetchone()
            return (fila["resumen"], float(fila["horas"] or 0)) if fila else None
    except Exception as e:
        registrar("resumen", "no se pudo leer el anterior", error=e)
        return None


# ============================================================================
#  AUTONOMIA 2  --  AUTORIZACION GRANULAR
# ============================================================================
#  Las tres van con el timeout corto (SEGUNDOS_CONEXION_GATE) y NO atrapan
#  excepciones, por el mismo motivo que 'estado_autonomia': quien llama
#  (nucleo/seguridad/autorizacion.py) convierte el fallo en bloqueo. Si el
#  error se tragara aca, el bloqueo se volveria un permiso.


def nivel_autonomia(tenant: str) -> dict | None:
    """
    El techo de autonomia vigente de la empresa, o None si nunca se fijo.

    Devuelve tambien 'organization_id' (de la fila) y 'org_consultada' (la que
    se resolvio para este tenant): nucleo/seguridad/techo.py exige que sean la
    misma antes de creerle al nivel (M06-B). No selecciona 'origen' a
    proposito: la lectura del gate no lo necesita, y asi funciona antes y
    despues de la migracion 202609221010_techo_autonomia.sql.
    """
    with sesion(tenant, connect_timeout=SEGUNDOS_CONEXION_GATE) as (cur, org):
        cur.execute(
            """select organization_id::text as organization_id,
                      %s::text as org_consultada,
                      nivel, nivel_anterior, actor, motivo, creado_en
                 from asistente.nivel_autonomia
                where organization_id = %s
                order by creado_en desc, id desc
                limit 1""", (org, org))
        return cur.fetchone()


def registrar_cambio_techo(tenant: str, nivel_nuevo: int,
                           anterior_esperado: int | None, actor: str,
                           motivo: str, origen: str) -> dict:
    """
    Mueve el techo de autonomia (M06-B). Como 'autonomia_operador', igual que
    el interruptor: el runtime no tiene INSERT sobre asistente.nivel_autonomia.

    Todo en UNA transaccion, con un lock por empresa:
      - si la ultima fila ya es este mismo pedido (mismo origen, mismo nivel)
        -> 'repetido', no escribe otra: el mismo pedido reenviado no deja dos
        transiciones;
      - si el techo vigente no es el que el operador vio -> 'conflicto', no
        escribe el techo;
      - si no -> escribe el techo y 'aplicado'.
    En los tres casos deja el intento en techo_autonomia_intentos.

    No atrapa: si esto falla, el operador tiene que saber que su orden NO
    quedo registrada.
    """
    with sesion(tenant, rol=ROL_OPERADOR_AUTONOMIA) as (cur, org):
        cur.execute("select pg_advisory_xact_lock(hashtext(%s))",
                    (f"techo_autonomia:{org}",))
        cur.execute(
            """select nivel, origen from asistente.nivel_autonomia
                where organization_id = %s
                order by creado_en desc, id desc limit 1""", (org,))
        vigente = cur.fetchone()
        actual = vigente["nivel"] if vigente else None

        if vigente and vigente.get("origen") == origen and actual == nivel_nuevo:
            resultado = "repetido"
        elif actual != anterior_esperado:
            resultado = "conflicto"
        else:
            resultado = "aplicado"
            cur.execute(
                """insert into asistente.nivel_autonomia
                     (organization_id, nivel, nivel_anterior, actor, motivo, origen)
                   values (%s, %s, %s, %s, %s, %s)""",
                (org, nivel_nuevo, actual, actor, motivo, origen))

        cur.execute(
            """insert into asistente.techo_autonomia_intentos
                 (organization_id, nivel_anterior, nivel_solicitado, actor,
                  motivo, origen, resultado, codigo)
               values (%s, %s, %s, %s, %s, %s, %s, %s)
               returning organization_id::text as organization_id,
                         nivel_anterior, nivel_solicitado, actor, motivo,
                         origen, resultado, codigo, creado_en""",
            (org, actual, nivel_nuevo, actor, motivo, origen, resultado,
             None if resultado != "conflicto" else "CAMBIO_DE_TECHO_CONFLICTO"))
        return dict(cur.fetchone())


def registrar_intento_techo(tenant: str, *, nivel_solicitado: int | None,
                            nivel_anterior: int | None, actor: str,
                            motivo: str, origen: str, resultado: str,
                            codigo: str) -> None:
    """
    Un intento de mover el techo que el CODIGO rechazo antes de llegar a la
    base (M06-B). Va como 'app_backend': la politica de la tabla solo le deja
    escribir filas 'rechazado', asi que el runtime puede dejar constancia de
    que alguien lo intento pero no puede fabricar un 'aplicado'.
    """
    with sesion(tenant, connect_timeout=SEGUNDOS_CONEXION_GATE) as (cur, org):
        cur.execute(
            """insert into asistente.techo_autonomia_intentos
                 (organization_id, nivel_anterior, nivel_solicitado, actor,
                  motivo, origen, resultado, codigo)
               values (%s, %s, %s, %s, %s, %s, %s, %s)""",
            (org, nivel_anterior, nivel_solicitado, actor, motivo, origen,
             resultado, codigo))


def historial_techo(tenant: str, limite: int = 50) -> list[dict]:
    """Los intentos de mover el techo, aplicados o no, lo mas reciente primero."""
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select nivel_anterior, nivel_solicitado, actor, motivo, origen,
                      resultado, codigo, creado_en
                 from asistente.techo_autonomia_intentos
                where organization_id = %s
                order by creado_en desc, id desc
                limit %s""", (org, limite))
        return cur.fetchall()


def autorizacion_herramienta(tenant: str, herramienta: str) -> dict | None:
    """
    La autorizacion vigente de UNA herramienta, o None si nunca se autorizo.

    'vigente' = la fila mas reciente de esa herramienta en esa empresa. Una
    revocacion es una fila nueva con estado='revocada', asi que sale de aca y
    quien llama la lee como bloqueo -- no hay borrado que auditar despues.
    """
    with sesion(tenant, connect_timeout=SEGUNDOS_CONEXION_GATE) as (cur, org):
        cur.execute(
            """select id, herramienta, estado, estado_anterior, nivel_maximo,
                      vigente_desde, vigente_hasta, autorizado_por, motivo,
                      limites, creado_en
                 from asistente.autorizacion_herramienta
                where organization_id = %s and herramienta = %s
                order by creado_en desc, id desc
                limit 1""", (org, herramienta))
        return cur.fetchone()


def registrar_autorizacion_herramienta(tenant: str, herramienta: str,
                                       estado: str, nivel_maximo: int,
                                       autorizado_por: str,
                                       motivo: str | None = None,
                                       vigente_hasta=None,
                                       limites: dict | None = None) -> dict:
    """
    Autoriza o revoca UNA herramienta en UNA empresa. Devuelve la fila escrita.

    POR QUE ESTA FUNCION NO EXISTIA, Y QUE COSTO
    ---------------------------------------------
    La tabla se creo el 22/09/2026, el lector existe
    ('autorizacion_herramienta') y la frontera la exige en cada accion
    autonoma. Lo que nunca se escribio fue la forma de CONCEDER: ninguna linea
    del repositorio insertaba una fila, y las pruebas sustituian el lector.

    Resultado, medido en produccion el 06/10/2026: con la tabla en 0 filas,
    toda accion autonoma moria con HERRAMIENTA_SIN_AUTORIZACION. El reloj
    intento 2 importaciones, 177 reconciliaciones y 146 sincronizaciones de
    hilo, y las 325 se bloquearon ahi. No era un permiso mal puesto: era una
    puerta sin picaporte.

    SOLO SE AGREGA
    --------------
    Revocar es escribir una fila con estado='revocada', nunca borrar la
    anterior. 'estado_anterior' lo calcula quien llama leyendo lo vigente, por
    el mismo motivo que en el interruptor: una auditoria no deberia tener que
    reconstruir la transicion ordenando el historial.

    BAJA A 'autonomia_operador', NO A 'app_backend'
    -----------------------------------------------
    Misma segregacion que 'registrar_transicion_autonomia', y aqui importa
    todavia mas: si el runtime pudiera insertar, el motor podria autorizarse a
    si mismo la herramienta que la frontera acaba de negarle. La base ya lo
    impide --'app_backend' tiene SELECT y nada mas-- y esta funcion pide el rol
    correcto para que el codigo diga lo mismo que los privilegios.

    No atrapa excepciones: quien autoriza tiene que enterarse de que su orden
    NO quedo registrada, en vez de creer que la herramienta quedo habilitada.
    """
    if estado not in ("autorizada", "revocada"):
        raise ValueError(f"estado invalido: {estado!r}. Solo 'autorizada' o "
                         f"'revocada'.")
    if not isinstance(nivel_maximo, int) or isinstance(nivel_maximo, bool)             or not 0 <= nivel_maximo <= 4:
        raise ValueError(f"nivel_maximo invalido: {nivel_maximo!r}. Entero 0..4.")
    if not (autorizado_por or "").strip():
        raise ValueError("una autorizacion sin autor no se registra: quien la "
                         "encuentre tiene que poder saber quien la concedio.")

    previo = autorizacion_herramienta(tenant, herramienta)
    anterior = previo["estado"] if previo else None

    with sesion(tenant, rol=ROL_OPERADOR_AUTONOMIA) as (cur, org):
        cur.execute(
            """insert into asistente.autorizacion_herramienta
                 (organization_id, herramienta, estado, estado_anterior,
                  nivel_maximo, vigente_hasta, autorizado_por, motivo, limites)
               values (%s,%s,%s,%s,%s,%s,%s,%s,%s)
               returning id, herramienta, estado, estado_anterior, nivel_maximo,
                         vigente_desde, vigente_hasta, autorizado_por, motivo,
                         limites, creado_en""",
            (org, herramienta, estado, anterior, nivel_maximo, vigente_hasta,
             autorizado_por.strip(), (motivo or "").strip() or None,
             json.dumps(limites or {}, ensure_ascii=False)))
        return cur.fetchone()


def autorizaciones_vigentes(tenant: str) -> list[dict]:
    """
    La autorizacion vigente de CADA herramienta que alguna vez se toco.

    Una por herramienta -- la mas reciente-- incluidas las revocadas, que es
    justo lo que hay que poder ver al revisar: "esta no esta autorizada" y
    "esta se revoco el martes" no son lo mismo.
    """
    with sesion(tenant) as (cur, org):
        cur.execute(
            """select distinct on (herramienta)
                      herramienta, estado, nivel_maximo, vigente_desde,
                      vigente_hasta, autorizado_por, motivo, creado_en
                 from asistente.autorizacion_herramienta
                where organization_id = %s
                order by herramienta, creado_en desc, id desc""", (org,))
        return [dict(f) for f in cur.fetchall()]


def secreto_jwt_en_base() -> str:
    """
    Si el GUC con el secreto de firma de JWT sigue puesto en esta base.

    Devuelve la CADENA VACIA cuando no esta -- nunca el valor, que no hace
    falta para decidir y que no debe viajar a ningun log. Lo unico que se mira
    es si hay algo.

    Va sin bajar de rol y con el timeout corto: es una pregunta de
    configuracion del servidor, no de datos de una empresa.
    """
    con = psycopg.connect(dsn(), connect_timeout=SEGUNDOS_CONEXION_GATE,
                          row_factory=dict_row)
    try:
        with con.cursor() as cur:
            cur.execute(
                "select current_setting('app.settings.jwt_secret', true) as v")
            fila = cur.fetchone()
        #  Se devuelve solo la presencia, no el contenido.
        return "presente" if (fila and (fila.get("v") or "").strip()) else ""
    finally:
        con.close()


def registrar_ejecucion_autonoma(tenant: str, *, herramienta: str,
                                 decision: str, codigo: str = "",
                                 motivo: str = "", propuesta_id: str = "",
                                 clave_idempotencia: str = "",
                                 autorizacion_id: str = "",
                                 nivel_efectivo: int | None = None,
                                 actor: str = "", evidencia: str = "",
                                 resultado: str = "", error: str = "") -> None:
    """
    Deja la decision en la bitacora. NUNCA tumba la accion por no poder anotar.

    Al reves que las lecturas de arriba, esta SI se traga la excepcion: perder
    una fila de auditoria es malo, pero convertir eso en un bloqueo haria que
    una base lenta apagara la autonomia entera. La lectura decide, la escritura
    registra -- no son lo mismo y no fallan igual.
    """
    try:
        with sesion(tenant, connect_timeout=SEGUNDOS_CONEXION_GATE) as (cur, org):
            cur.execute(
                """insert into asistente.ejecucion_autonoma
                     (organization_id, propuesta_id, herramienta,
                      clave_idempotencia, autorizacion_id, nivel_efectivo,
                      decision, codigo, motivo, actor, evidencia, resultado,
                      error)
                   values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (org, propuesta_id or None, herramienta,
                 clave_idempotencia or None, autorizacion_id or None,
                 nivel_efectivo, decision, codigo or None, motivo or None,
                 actor or None, evidencia or None, resultado or None,
                 error or None))
    except BaseException as e:                                   # noqa: BLE001
        # La decision NO cambia por esto.
        registrar("autonomia2", "no se pudo registrar la decision en la bitacora",
                  herramienta=herramienta, error=e)
def panorama_centro_mando(tenant: str, ventana_min: int = 10) -> dict:
    """
    Lo que esta pasando AHORA, agregado en SQL: cuantas conversaciones tiene
    cada agente, que herramientas viene usando, cuanto tardan y que fallo.

    Es el insumo de la pantalla /centro-mando. Devuelve HECHOS MEDIDOS, no
    veredictos: aqui no se decide si un agente "esta trabajando" ni si algo
    es una alerta. Esa lectura la hace quien conoce la configuracion del
    tenant (nucleo/canales/api.py), porque depende de que roles existen y de
    cuales atienden a un cliente final -- este modulo no tiene por que
    saberlo, igual que tasa_escalamiento() no sabe que motivo es de quien.

    Tampoco viaja nada del cliente. El ticker de eventos se arma con
    metadatos de tool_calls (herramienta, rol, exito, duracion) y con el
    motivo de escalamiento, nunca con el contenido de un mensaje ni con el
    numero de quien escribe: la pantalla necesita ver ACTIVIDAD, y el
    contenido ya tiene su lugar en la bandeja, que exige entrar a la
    conversacion (mismo criterio que PRD RNF-01 sobre tool_calls, que guarda
    un resumen y nunca el payload).

    'Activa' es abierta Y con movimiento en las ultimas 24 horas, no solo
    abierta. Medido en produccion el 23/09/2026: 231 conversaciones en estado
    'abierta' contra 1 sola con actividad ese dia -- una conversacion que
    nadie cierra se queda abierta para siempre, asi que contar el estado a
    secas convierte el tablero en un acumulado historico con nombre de
    "ahora". El total sin acotar viaja igual, como 'abiertas_total', porque
    sirve para otra pregunta: cuanta cola vieja hay sin cerrar.

    'ventana_min' es lo que se considera actividad reciente para decir que un
    agente esta en algo ahora mismo. 10 minutos por defecto: mas corto deja
    en blanco a un agente que espera la respuesta de una herramienta lenta;
    mas largo muestra como activo a quien ya termino.

    El dia se corta en America/Bogota, no en UTC: la base guarda timestamptz
    y a las 19:00 de Bogota ya es el dia siguiente en UTC, asi que un corte
    ingenuo le sumaria a "hoy" la tarde de ayer -- y quien mira la pantalla
    cuenta los dias como los cuenta su reloj.
    """
    dia_bogota = ("(date_trunc('day', now() at time zone 'America/Bogota')"
                  " at time zone 'America/Bogota')")

    with sesion(tenant) as (cur, org):
        # 1) Carga por agente. 'rol_efectivo' es con que permisos se atendio
        #    la conversacion, que es justamente el agente que la tiene.
        # 'esperando_cliente' sale del rol del ultimo mensaje: si el ultimo
        # turno lo puso el asistente, el agente ya contesto y la pelota esta
        # del lado del cliente. Es la diferencia entre un agente detenido y
        # uno que hizo lo suyo y espera -- y sin esto los dos se ven igual.
        cur.execute(
            f"""select coalesce(c.rol_efectivo, '(sin rol)') as agente,
                       count(*) filter (where c.estado = 'abierta'
                                          and c.actualizado_en >= now() - interval '24 hours')
                           as conversaciones,
                       count(*) filter (where c.estado = 'abierta') as abiertas_total,
                       count(*) filter (where c.estado = 'abierta'
                                          and c.necesita_atencion_humana)
                           as esperando_humano,
                       count(*) filter (where c.estado = 'abierta'
                                          and c.actualizado_en >= now() - interval '24 hours'
                                          and ultimo.rol = 'assistant')
                           as esperando_cliente,
                       count(*) filter (where c.creado_en >= {dia_bogota})
                           as recibidas_hoy,
                       max(c.actualizado_en) as ultima_actividad
                  from asistente.conversations c
                  left join lateral (
                      select rol from asistente.messages
                       where conversation_id = c.id and contenido is not null
                         and rol <> 'nota'
                       order by creado_en desc limit 1
                  ) ultimo on true
                 where c.organization_id = %s
                   and (c.estado = 'abierta' or c.actualizado_en >= {dia_bogota})
                 group by 1""",
            (org,))
        carga = {f["agente"]: dict(f) for f in cur.fetchall()}

        # 2) Herramientas por agente dentro de la ventana. 'ultima_herramienta'
        #    sale con array_agg ordenado y no con un subquery por fila: son
        #    pocas filas, pero el patron de subquery correlacionado por agente
        #    escala mal cuando el tenant tiene muchos roles.
        cur.execute(
            """select coalesce(rol_solicitante, '(sin rol)') as agente,
                      count(*) as llamadas,
                      count(*) filter (where not exito) as fallos,
                      avg(duracion_ms)::int as duracion_media_ms,
                      max(creado_en) as ultima_llamada,
                      (array_agg(herramienta order by creado_en desc))[1]
                          as ultima_herramienta
                 from asistente.tool_calls
                where organization_id = %s
                  and creado_en >= now() - (%s || ' minutes')::interval
                group by 1""",
            (org, ventana_min))
        actividad = {f["agente"]: dict(f) for f in cur.fetchall()}

        # 3) Cifras del dia, de una sola vuelta.
        cur.execute(
            f"""select
                  (select count(*) from asistente.conversations
                    where organization_id = %s and estado = 'abierta'
                      and actualizado_en >= now() - interval '24 hours')
                    as conversaciones_activas,
                  (select count(*) from asistente.conversations
                    where organization_id = %s and estado = 'abierta')
                    as abiertas_total,
                  (select count(*) from asistente.conversations
                    where organization_id = %s and estado = 'abierta'
                      and necesita_atencion_humana) as esperando_humano,
                  (select count(distinct c.id)
                     from asistente.conversations c
                     join asistente.messages m on m.conversation_id = c.id
                    where c.organization_id = %s
                      and m.creado_en >= {dia_bogota}) as atendidas_hoy,
                  (select count(*) from asistente.tool_calls
                    where organization_id = %s and creado_en >= {dia_bogota})
                    as herramientas_hoy,
                  (select avg(duracion_ms)::int from asistente.tool_calls
                    where organization_id = %s and creado_en >= {dia_bogota}
                      and exito) as duracion_media_ms,
                  (select count(*) from asistente.tool_calls
                    where organization_id = %s and not exito
                      and creado_en >= {dia_bogota}) as fallos_hoy""",
            (org, org, org, org, org, org, org))
        totales = dict(cur.fetchone())

        # 2b) La misma actividad, pero repartida en cubos de tiempo. Son los
        #     ultimos 30 minutos en 15 cubos de 2: suficiente para ver una
        #     rafaga o una caida, y barato -- una fila por agente y cubo con
        #     actividad, no una por llamada.
        cur.execute(
            """select coalesce(rol_solicitante, '(sin rol)') as agente,
                      floor(extract(epoch from (now() - creado_en)) / 120)::int as cubo,
                      count(*) as n
                 from asistente.tool_calls
                where organization_id = %s
                  and creado_en >= now() - interval '30 minutes'
                group by 1, 2""",
            (org,))
        serie = {}
        for f in cur.fetchall():
            # El cubo 0 es el minuto que corre; se guarda al final de la serie
            # para que el tiempo avance de izquierda a derecha, como se lee.
            fila = serie.setdefault(f["agente"], [0] * 15)
            if 0 <= f["cubo"] < 15:
                fila[14 - f["cubo"]] = f["n"]

        # 3a) Acciones ejecutadas que todavia nadie comprobo. Es lo unico que
        #     el sistema sabe de una espera de aprobacion: la verificacion de
        #     'reiniciar_ont' abierta significa que el agente hizo algo cuyo
        #     efecto aun no se confirmo (ver verificacion_accion.py).
        cur.execute(
            """select coalesce(c.rol_efectivo, '(sin rol)') as agente,
                      count(*) as pendientes
                 from asistente.verificaciones_accion v
                 join asistente.conversations c on c.id = v.conversation_id
                where v.organization_id = %s
                  and v.estado = 'VERIFICACION_PENDIENTE'
                group by 1""",
            (org,))
        aprobaciones = {f["agente"]: f["pendientes"] for f in cur.fetchall()}

        # 3b) Que servicios externos se usaron hoy y cuanto. Es lo que la
        #     pantalla dibuja como capsulas en el borde de la sala: sin esto,
        #     un agente "consultando" no dice contra QUE sistema.
        cur.execute(
            f"""select herramienta,
                       count(*) as usos,
                       count(*) filter (where not exito) as fallos,
                       avg(duracion_ms)::int as duracion_media_ms,
                       max(creado_en) as ultimo_uso,
                       (array_agg(coalesce(rol_solicitante, '(sin rol)')
                                  order by creado_en desc))[1] as ultimo_agente
                  from asistente.tool_calls
                 where organization_id = %s
                   and creado_en >= {dia_bogota}
                 group by herramienta
                 order by count(*) desc
                 limit 6""",
            (org,))
        servicios = [dict(f) for f in cur.fetchall()]

        # 4) Ticker: ultimas herramientas ejecutadas. Sin parametros -- ahi
        #    viaja el identificador de lo consultado (enmascarado, pero
        #    identificador al fin) y esta pantalla no lo necesita para nada.
        cur.execute(
            """select creado_en,
                      coalesce(rol_solicitante, '(sin rol)') as agente,
                      herramienta, exito, duracion_ms, es_escritura
                 from asistente.tool_calls
                where organization_id = %s
                  and creado_en >= now() - interval '6 hours'
                order by creado_en desc
                limit 15""",
            (org,))
        eventos_herramienta = [dict(f) for f in cur.fetchall()]

        # 5) Ticker: escalamientos recientes. El motivo es de catalogo
        #    (lo elige el evaluador entre opciones de la config), no texto
        #    libre del cliente, asi que no arrastra PII.
        cur.execute(
            """select escalada_en as creado_en,
                      coalesce(rol_efectivo, '(sin rol)') as agente,
                      motivo_escalamiento
                 from asistente.conversations
                where organization_id = %s
                  and escalada_en is not null
                  and escalada_en >= now() - interval '6 hours'
                order by escalada_en desc
                limit 10""",
            (org,))
        eventos_escalada = [dict(f) for f in cur.fetchall()]

    return {
        "ventana_min": ventana_min,
        "carga": carga,
        "aprobaciones": aprobaciones,
        "actividad": actividad,
        "serie": serie,
        "totales": totales,
        "servicios": servicios,
        "eventos_herramienta": eventos_herramienta,
        "eventos_escalada": eventos_escalada,
    }


#  CURSOR DE EVENTOS  ---------------------------------------------------------
#
#  La frontera: la transaccion mas antigua TODAVIA ACTIVA. Nada por encima de
#  ella se entrega, porque cualquiera de esas puede commitear despues y quedar
#  detras de un cursor que ya avanzo. Es el defecto que se midio el 29/10/2026
#  con el cursor por (creado_en, id): de 2 eventos se entregaba 1.
_FRONTERA = "pg_snapshot_xmin(pg_current_snapshot())"

#  Lo unico de 'parametros' que puede salir: las claves cuyo valor viene de un
#  ENUM del catalogo del tenant. El resto queda enmascarado por el motor antes
#  de guardarse ('_enmascarar' en modelo/motor.py), pero eso no basta como
#  garantia: '...6789' sigue siendo el final de una cedula. Aqui se devuelve
#  una LISTA BLANCA, no el jsonb entero, asi que una herramienta nueva no
#  puede filtrar un campo nuevo sin que alguien lo agregue a mano.
CLAVES_PUBLICAS = ("area", "servicio", "confianza")


def eventos_desde(tenant: str, cursor: tuple[str, str] | None = None,
                  limite: int = 100) -> dict:
    """
    Los eventos posteriores a `cursor`, en orden de COMMIT y sin perder ninguno.

    `cursor` es (tx, id) de la ultima fila entregada, o None para empezar. Lo
    que devuelve:

        eventos     la lista, ya acotada a lo que puede salir
        siguiente   el cursor para la proxima llamada
        salto       True cuando el cursor quedo fuera de lo que hay
        retraso_s   cuanto hace que empezo la transaccion mas vieja en vuelo

    POR QUE 'retraso_s' VIAJA CON LOS EVENTOS
    Una transaccion abierta RETIENE a todas las posteriores: mientras siga en
    vuelo, el cursor no avanza. Medido: con una transaccion abierta, 4 eventos
    insertados y 0 entregados hasta que cerro.

    No se promete un techo. 'idle_in_transaction_session_timeout = 60s' en
    produccion solo mata sesiones OCIOSAS dentro de una transaccion -- una que
    sigue ejecutando una consulta, o esperando un lock, no la corta. Asi que el
    retraso se MIDE y se devuelve, para que la pantalla pueda decir "el flujo
    esta retrasado N segundos" en vez de afirmar una frescura que no tiene.
    """
    limite = max(1, min(int(limite or 100), 500))
    with sesion(tenant) as (cur, org):
        if cursor is None:
            #  Arranque: se devuelve la frontera ACTUAL sin eventos. El cliente
            #  pide la foto DESPUES de esto, asi que cualquier evento entre
            #  ambas lecturas llega por los dos caminos -- duplicado, no
            #  perdido. Deduplicar por id es trivial; recuperar un hueco, no.
            #  Por NOMBRE y no por indice: `sesion()` abre la conexion con
            #  `row_factory=dict_row`, asi que una fila es un dict y `[0]`
            #  levanta KeyError. Esta funcion entera estaba escrita por indice
            #  y NUNCA se habia ejecutado -- la prueba de E1 copia la consulta
            #  en vez de llamar aqui, asi que verificaba la garantia del SQL y
            #  no el codigo que la usa. Se descubrio el 31/10/2026, la primera
            #  vez que el motor sirvio /eventos de verdad.
            cur.execute(f"select {_FRONTERA}::text as frontera")
            return {"eventos": [], "siguiente": [cur.fetchone()["frontera"], _UUID_CERO],
                    "salto": False, "retraso_s": _retraso_del_flujo(cur)}

        tx, ident = cursor
        cur.execute(
            f"""select tx::text, id::text, herramienta, rol_solicitante, exito,
                       es_escritura, codigo_error, duracion_ms, creado_en,
                       parametros
                  from asistente.tool_calls
                 where organization_id = %s
                   and tx is not null
                   and tx < {_FRONTERA}
                   and (tx, id) > (%s::xid8, %s::uuid)
                 order by tx, id
                 limit %s""",
            (org, tx, ident, limite))
        filas = cur.fetchall()

        eventos = []
        for f in filas:
            params = f["parametros"]
            eventos.append({
                "id": f["id"],
                "en": f["creado_en"].isoformat(),
                "agente": f["rol_solicitante"],
                "tipo": ("herramienta_fallida" if not f["exito"]
                         else "accion" if f["es_escritura"] else "consulta"),
                "herramienta": f["herramienta"],
                "duracion_ms": f["duracion_ms"],
                "codigo_error": f["codigo_error"],
                #  Solo la lista blanca. 'area' es el destino de una derivacion
                #  y sobrevive al enmascarado por ser un enum del catalogo; el
                #  motivo y la cedula no salen de aqui.
                "datos": {c: params[c] for c in CLAVES_PUBLICAS
                          if isinstance(params, dict) and c in params},
            })

        siguiente = ([filas[-1]["tx"], filas[-1]["id"]] if filas
                     else [tx, ident])
        return {"eventos": eventos, "siguiente": siguiente,
                "salto": False, "retraso_s": _retraso_del_flujo(cur)}


_UUID_CERO = "00000000-0000-0000-0000-000000000000"


def _retraso_del_flujo(cur) -> float | None:
    """
    Hace cuantos segundos empezo la transaccion mas vieja que sigue en vuelo.

    Es lo que RETIENE el cursor: mientras esa transaccion no cierre, nada
    posterior se entrega. Devuelve None si no hay ninguna (el caso normal).

    Se mira 'backend_xid', no 'xact_start' a secas: una transaccion que todavia
    no escribio no tiene xid asignado y no retiene a nadie.
    """
    try:
        cur.execute("""select extract(epoch from (now() - min(xact_start)))
                            as retraso
                         from pg_stat_activity
                        where backend_xid is not null
                          and pid <> pg_backend_pid()""")
        fila = cur.fetchone()
        #  Por NOMBRE: con `dict_row`, `fila[0]` levanta KeyError -- y el
        #  `except` de abajo se lo tragaba, asi que esto devolvia None SIEMPRE
        #  y la pantalla leia "no se pudo medir el retraso" sin que nada
        #  fallara. Un fallo silencioso que se escondia detras de un fallo
        #  silencioso previsto.
        return (round(float(fila["retraso"]), 1)
                if fila and fila["retraso"] is not None else None)
    except Exception as e:                                       # noqa: BLE001
        #  Sin permiso sobre pg_stat_activity la consulta falla. No es motivo
        #  para tumbar la entrega de eventos: se devuelve None, que la pantalla
        #  ya sabe leer como "no se pudo medir".
        #
        #  Pero se REGISTRA. Tragarse la excepcion sin decir nada fue lo que
        #  dejo escondido un KeyError durante toda la fase E1.
        registrar("eventos", "no se pudo medir el retraso del flujo", error=e)
        return None


# =============================================================================
#  EJECUCIONES  -  "este agente esta trabajando AHORA"
# =============================================================================
#
#  'tool_calls' se escribe cuando la llamada TERMINA. No hay fila en vuelo, y
#  por eso el motor se niega a emitir 'waiting_tool': una herramienta lenta y
#  una recien terminada se ven igual. Esto es lo que faltaba.
#
#  LAS DOS ESCRITURAS PUEDEN LLEGAR EN CUALQUIER ORDEN, Y ESO ESTA RESUELTO
#  ------------------------------------------------------------------------
#  La apertura va en un hilo (fuera del camino critico: un viaje a la base
#  cuesta 1.054 ms de mediana, y cobrarselo al cliente para animar una pantalla
#  es exactamente lo que ya se decidio no hacer). El cierre se pliega dentro del
#  viaje que la traza del turno ya hace.
#
#  O sea que son dos escrituras concurrentes sobre la misma fila, sin orden
#  garantizado. Si el cierre llegara primero, un UPDATE no encontraria nada y la
#  ejecucion no existiria nunca; y despues la apertura tardia dejaria una fila
#  'iniciada' para siempre, que la pantalla leeria como "trabajando desde hace
#  horas".
#
#  Por eso las DOS son idempotentes y sobre la misma clave primaria:
#
#      abrir    insert ... on conflict (id) DO NOTHING
#      cerrar   insert ... on conflict (id) DO UPDATE  (al estado terminal)
#
#  Asi una apertura tardia no puede revivir una ejecucion cerrada, y un cierre
#  temprano crea la fila ya cerrada. El orden deja de importar, que es la unica
#  forma de que esto sea correcto sin coordinar dos hilos.
#
#  POR QUE EL IDENTIFICADOR SE GENERA EN PYTHON
#  --------------------------------------------
#  Quien abre necesita el id INMEDIATAMENTE para poder cerrar despues, y la
#  apertura es asincrona: esperar a que la base devuelva el id volveria a poner
#  el viaje en el camino critico, que es justo lo que esto evita.

#  Pasado este tiempo sin cerrar, una ejecucion deja de ser creible.
#
#  Un turno normal dura segundos; uno con cinco herramientas y reintentos puede
#  llegar al minuto. 10 minutos es holgado a proposito: el umbral no esta para
#  cortar trabajo lento, esta para que un proceso que murio a mitad no deje a un
#  personaje tecleando para siempre.
SEGUNDOS_EJECUCION_CREIBLE = 600


def abrir_ejecucion(tenant: str, agente: str, ejecucion_id: str,
                    conversation_id: str | None = None) -> None:
    """
    Deja constancia de que un turno EMPEZO.

    Nunca rompe el turno, mismo criterio que la traza: perder la observabilidad
    de un turno no puede tumbar la atencion al cliente. Quien la llama lo hace
    en un hilo.
    """
    try:
        with sesion(tenant) as (cur, org):
            cur.execute(
                """insert into asistente.ejecuciones
                     (id, organization_id, agente, conversation_id, estado)
                   values (%s, %s, %s, %s, 'iniciada')
                   on conflict (id) do nothing""",
                (ejecucion_id, org, agente, conversation_id))
    except Exception as e:                                       # noqa: BLE001
        registrar("ejecuciones", "no se pudo abrir", error=e)


def cerrar_ejecucion(cur, org, ejecucion_id: str, agente: str,
                     conversation_id: str | None, estado: str,
                     n_llamadas: int, hubo_fallo: bool) -> bool:
    """
    Cierra una ejecucion DENTRO de una transaccion ya abierta.

    Recibe el cursor en vez de abrir el suyo para plegarse al viaje que la traza
    del turno ya hace: el costo total queda en UN viaje mas por turno, no dos.

    'iniciada_en' NO se toca en el conflicto. Si el cierre llega primero, la
    fila nace con el 'now()' de este momento --lo unico que se sabe--; si llega
    despues, conserva el instante real de apertura. Pisarlo haria que toda
    ejecucion durara cero.

    EL PRIMER ESTADO TERMINAL MANDA (30/10/2026)
    --------------------------------------------
    Hoy hay un solo cerrador por turno y siempre escribe 'terminada', asi que
    un terminal contradictorio NO es alcanzable -- decir que esta roto seria
    fabricarlo. Pero el esquema admite 'fallida' y 'cancelada', y el dia que
    exista un segundo escritor dos terminales distintos podrian llegar en
    cualquier orden; sin guarda ganaria el ultimo, que es lo contrario de lo
    que vale: el primero es el que vio terminar la ejecucion.

    El 'case' de abajo conserva el primero y levanta 'cierre_en_conflicto'. No
    se descarta en silencio: una contradiccion es un hecho que alguien tiene
    que poder ver, y quien llama lo registra.

    @returns True si este cierre contradijo a uno anterior.
    """
    if estado not in ("terminada", "fallida", "cancelada"):
        raise ValueError(f"estado terminal invalido: {estado}")
    cur.execute(
        """insert into asistente.ejecuciones
             (id, organization_id, agente, conversation_id, estado,
              n_llamadas, hubo_fallo, terminada_en)
           values (%s, %s, %s, %s, %s, %s, %s, now())
           on conflict (id) do update
             set estado = case
                            when asistente.ejecuciones.estado = 'iniciada'
                              then excluded.estado
                            else asistente.ejecuciones.estado
                          end,
                 cierre_en_conflicto = asistente.ejecuciones.cierre_en_conflicto
                   or (asistente.ejecuciones.estado <> 'iniciada'
                       and asistente.ejecuciones.estado <> excluded.estado),
                 n_llamadas   = greatest(asistente.ejecuciones.n_llamadas,
                                         excluded.n_llamadas),
                 -- Un fallo visto una vez no se borra con un cierre posterior
                 -- que no lo vio.
                 hubo_fallo   = asistente.ejecuciones.hubo_fallo or excluded.hubo_fallo,
                 terminada_en = coalesce(asistente.ejecuciones.terminada_en,
                                         excluded.terminada_en),
                 -- La apertura no conoce todavia la conversacion: se crea mas
                 -- abajo en el turno. El cierre si, asi que la completa. El
                 -- coalesce evita el caso simetrico -- un cierre sin
                 -- conversacion no puede borrar la que la apertura ya puso.
                 conversation_id = coalesce(excluded.conversation_id,
                                            asistente.ejecuciones.conversation_id)
           returning cierre_en_conflicto""",
        (ejecucion_id, org, agente, conversation_id, estado,
         n_llamadas, hubo_fallo))
    fila = cur.fetchone()
    return bool(fila and fila.get("cierre_en_conflicto"))


def ejecuciones_activas(tenant: str, umbral_s: int = SEGUNDOS_EJECUCION_CREIBLE) -> list[dict]:
    """
    Quien esta trabajando ahora, y quien lleva demasiado como para creerlo.

    'desconocida' NO se guarda: se calcula aca. El diseño original la listaba
    como un quinto estado que escribiria un barrido, y se descarto por dos
    razones, las dos con cicatriz en este repositorio:

      · un veredicto guardado miente mientras el reloj corre (es la misma razon
        por la que la salud del seguimiento de campo se calcula y no se guarda);

      · un barrido es un proceso que TIENE que estar corriendo, y aca ya paso
        que el reloj de tareas colgara de un bloque __main__ que gunicorn nunca
        ejecuta. Si el barrido no corre, las filas se quedan 'iniciada' para
        siempre y la pantalla afirma que alguien trabaja desde hace tres dias.

    Derivado en la lectura no puede fallar asi: una ejecucion vieja ES
    desconocida, la calcule quien la calcule, sin que nadie haya corrido nada.

    No devuelve 'conversation_id' ni nada del cliente: la oficina solo necesita
    saber QUE PUESTO animar y desde cuando.
    """
    try:
        with sesion(tenant) as (cur, org):
            cur.execute(
                """select id::text as id, agente, iniciada_en,
                          extract(epoch from (now() - iniciada_en))::float as edad_s
                     from asistente.ejecuciones
                    where organization_id = %s
                      and estado = 'iniciada'
                    order by iniciada_en desc
                    limit 200""",
                (org,))
            filas = cur.fetchall()
    except Exception as e:                                       # noqa: BLE001
        registrar("ejecuciones", "no se pudieron leer las activas", error=e)
        return []

    salida = []
    for f in filas:
        edad = float(f["edad_s"] or 0)
        salida.append({
            "id": f["id"],
            "agente": f["agente"],
            "desde": f["iniciada_en"].isoformat() if f["iniciada_en"] else None,
            "edad_s": round(edad, 1),
            #  Lo unico que esta funcion AFIRMA: si lleva mas que el umbral, no
            #  sabemos si sigue trabajando o si el proceso murio. Las dos cosas
            #  se ven igual desde aca, y decir la primera seria inventar.
            "creible": edad <= umbral_s,
        })
    return salida
