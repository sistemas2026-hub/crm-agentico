# -*- coding: utf-8 -*-
"""
================================================================================
 EL RESUMEN A PEDIDO: LA FUNCION QUE LO REDACTA Y LA RUTA QUE LO GUARDA
================================================================================
    py -3.13 tests/test_resumen_a_pedido.py

Corre SIN BASE y SIN RED. El modelo se sustituye por un espia; la
persistencia, por funciones de mentira. Lo que se escribe en la base de
verdad --la nota y el resumen en la misma transaccion, el sello de la hora,
el «solo si no cambio»-- lo prueba tests/test_resumen_a_pedido_base.py
contra PostgreSQL.

Nace del 01/12/2026. El usuario, con una conversacion de agosto en la
bandeja: «este no me parece un resumen que sea entendido». La franja
mostraba «Hola» como lo que quiere el cliente. Despues: que el mismo boton
sirva para actualizar uno que ya existe, y «que se guarde registro de cuando
fue la ultima que se preparo resumen».

LO QUE SE PROTEGE
-----------------
  1. redactar_para_el_equipo: le pasa al modelo el chat y las herramientas,
     con tope de tiempo; lee el JSON aunque venga envuelto; con menos de dos
     turnos o sin mensaje del cliente NO paga una llamada; si el modelo falla
     o contesta otra cosa, devuelve None y no lanza.
  2. La ruta: el texto lo escribe el modelo, nunca el cuerpo del pedido; sin
     autor no hay resumen; 404 / 422 / 502 / 409 dicen cada uno lo suyo; lo
     que se guarda es lo que el modelo escribio, firmado por quien toco.
  3. Lo que no puede pasar: que la ruta le escriba al cliente, o que
     reescribir el resumen cierre la conversacion o mueva su reloj.
================================================================================
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from nucleo.canales import api                                      # noqa: E402
from nucleo.modelo import cliente                                   # noqa: E402
from nucleo.seguimiento import resumen                              # noqa: E402

fallos: list[str] = []


def comprobar(condicion: bool, que: str, detalle: str = "") -> None:
    print(f"  {'[ok]  ' if condicion else '[FALLA]'} {que}"
          + (f"\n          {detalle}" if detalle and not condicion else ""))
    if not condicion:
        fallos.append(que)


CFG = SimpleNamespace(llm=SimpleNamespace(modelo_por_defecto="proveedor/modelo"))
CHAT = [
    {"role": "user", "content": "No tengo internet y mi corte es el 20"},
    {"role": "assistant", "content": "Ya revisé tu equipo, responde."},
    {"role": "user", "content": "Y hoy apenas es 13"},
    {"role": "assistant", "content": "Te paso con alguien del equipo."},
]
HERRAMIENTAS = [
    {"herramienta": "ping_cliente", "exito": True},
    {"herramienta": "consultar_mi_servicio", "exito": True},
    {"herramienta": "consultar_mi_servicio", "exito": False},
    {"herramienta": "registrar_pago", "exito": False, "es_bloqueo": True},
]

espia = {"llamadas": [], "respuesta": None, "lanza": None}


def chat_espia(modelo, mensajes, tools=None, temperatura=0.1, timeout=None, **kw):
    espia["llamadas"].append({"modelo": modelo, "mensajes": mensajes,
                              "tools": tools, "timeout": timeout})
    if espia["lanza"]:
        raise espia["lanza"]
    return SimpleNamespace(contenido=espia["respuesta"])


def reiniciar(respuesta=None, lanza=None):
    espia.update(llamadas=[], respuesta=respuesta, lanza=lanza)


real_chat = cliente.chat
cliente.chat = chat_espia

#  Lo que se cuenta en el gasto del dia: se espia en vez de escribir.
anotadas: list = []
real_anotar = resumen.consumo.anotar
resumen.consumo.anotar = lambda ref, resp: anotadas.append(ref)

try:
    print()
    print("=" * 78)
    print("  EL RESUMEN A PEDIDO")
    print("=" * 78)

    # ------------------------------------------------------------------ 1
    print("\n== 1. la funcion que lo redacta ==")
    BUENO = json.dumps({"resumen": "La persona no tiene internet aunque su corte es el 20.",
                        "siguiente_paso": "Revisar en el ISP por qué el servicio figura afectado."})
    reiniciar(BUENO)
    r = resumen.redactar_para_el_equipo(CFG, CHAT, HERRAMIENTAS)
    comprobar(r == json.loads(BUENO), f"devuelve los dos campos que escribio el modelo ({r})")
    ll = espia["llamadas"][0]
    comprobar(ll["timeout"] == cliente.TIMEOUT_SECUNDARIO,
              f"con tope de tiempo: el secundario ({ll['timeout']})")
    comprobar(ll["tools"] is None, "sin herramientas: el modelo solo escribe")
    comprobar(anotadas == ["proveedor/modelo"],
              f"la llamada cuenta en el gasto del dia ({anotadas})")
    entrada = ll["mensajes"][-1]["content"]
    comprobar("CLIENTE: No tengo internet" in entrada and "ASISTENTE: Te paso" in entrada,
              "le pasa el chat, con quien dijo cada cosa")
    comprobar("ping cliente (anduvo)" in entrada
              and "consultar mi servicio (fallo)" in entrada
              and "registrar pago (la freno el sistema)" in entrada,
              "y las herramientas con su resultado; lo que fallo pesa mas que lo que anduvo",
              entrada[-300:])
    comprobar("JSON" in ll["mensajes"][0]["content"],
              "la instruccion pide el formato que despues se lee")

    reiniciar("```json\n" + BUENO + "\n```")
    comprobar(resumen.redactar_para_el_equipo(CFG, CHAT) == json.loads(BUENO),
              "lee el JSON aunque venga envuelto en un bloque de codigo")

    reiniciar(json.dumps({"resumen": "x" * 2000, "siguiente_paso": "y" * 2000}))
    r = resumen.redactar_para_el_equipo(CFG, CHAT)
    comprobar(len(r["resumen"]) == resumen.MAX_RESUMEN_EQUIPO
              and len(r["siguiente_paso"]) == resumen.MAX_SIGUIENTE_PASO,
              "con topes: uno largo no desborda la pantalla")

    reiniciar(BUENO)
    comprobar(resumen.redactar_para_el_equipo(CFG, CHAT[:1]) is None and not espia["llamadas"],
              "con un solo mensaje no paga una llamada al modelo")
    solo_ia = [{"role": "assistant", "content": "Hola"}, {"role": "assistant", "content": "¿Seguís?"}]
    comprobar(resumen.redactar_para_el_equipo(CFG, solo_ia) is None and not espia["llamadas"],
              "sin ningun mensaje del cliente tampoco")

    for nombre, resp in (("texto suelto", "El cliente no tiene internet."),
                         ("JSON sin resumen", json.dumps({"siguiente_paso": "x"})),
                         ("JSON roto", "{resumen: sin comillas")):
        reiniciar(resp)
        comprobar(resumen.redactar_para_el_equipo(CFG, CHAT) is None,
                  f"si el modelo contesta otra cosa ({nombre}), None")
    reiniciar(lanza=TimeoutError("lento"))
    comprobar(resumen.redactar_para_el_equipo(CFG, CHAT) is None,
              "si el modelo se cuelga, None y no lanza")

    # ----------------------------------------------------------------- 1b
    print("\n== 1b. que poner, exacto y sin buscarlo en el chat ==")
    WIFI = [
        {"role": "user", "content": "Hola, quiero ponerle otra clave al wifi"},
        {"role": "assistant", "content": "Claro, ¿qué clave nueva querés?"},
        {"role": "user", "content": "Rapi$Casa2026"},
        {"role": "assistant", "content": "Listo, tu pedido quedó registrado."},
    ]
    comprobar("valor NUEVO entre comillas" in resumen._INSTRUCCION_EQUIPO
              and "clave ACTUAL" in resumen._INSTRUCCION_EQUIPO,
              "la instruccion pide el valor nuevo entre comillas, y nunca la clave actual")

    reiniciar(json.dumps({"resumen": "El cliente pidió cambiar la clave del WiFi.",
                          "siguiente_paso": 'Cambiar la clave del WiFi a "Rapi$Casa2026" y avisarle.'}))
    r = resumen.redactar_para_el_equipo(CFG, WIFI)
    comprobar('"Rapi$Casa2026"' in r["siguiente_paso"],
              f"copiado tal cual del chat, el valor queda ({r['siguiente_paso']})")

    #  Una letra cambiada: la clave que se aplicaria no es la que pidio.
    reiniciar(json.dumps({"resumen": "El cliente pidió cambiar la clave del WiFi.",
                          "siguiente_paso": 'Cambiar la clave del WiFi a "Rapi$casa2026" y avisarle.'}))
    r = resumen.redactar_para_el_equipo(CFG, WIFI)
    comprobar("Rapi$casa2026" not in r["siguiente_paso"]
              and resumen.SIN_COPIA_EXACTA in r["siguiente_paso"],
              f"copiado MAL (una minuscula), no queda: manda al chat ({r['siguiente_paso']})")
    for abre, cierra in (("“", "”"), ("«", "»")):
        reiniciar(json.dumps({"resumen": "Pidió otra clave.",
                              "siguiente_paso": f"Poner la clave {abre}Rapi$Kasa2026{cierra}."}))
        r = resumen.redactar_para_el_equipo(CFG, WIFI)
        comprobar("Kasa" not in r["siguiente_paso"],
                  f"tambien con comillas {abre}{cierra} ({r['siguiente_paso']})")
    reiniciar(json.dumps({"resumen": 'Pidió la clave "Rapi$Casa2O26".', "siguiente_paso": "x"}))
    comprobar("2O26" not in resumen.redactar_para_el_equipo(CFG, WIFI)["resumen"],
              "y en el resumen, no solo en el proximo paso")

    #  El tope de caracteres no deja media clave a la vista.
    paso_largo = "a" * (resumen.MAX_SIGUIENTE_PASO - 8) + ' "Rapi$Casa2026"'
    reiniciar(json.dumps({"resumen": "Pidió otra clave.", "siguiente_paso": paso_largo}))
    r = resumen.redactar_para_el_equipo(CFG, WIFI)
    comprobar('"' not in r["siguiente_paso"] and "Rapi" not in r["siguiente_paso"]
              and len(r["siguiente_paso"]) <= resumen.MAX_SIGUIENTE_PASO,
              f"cortado al tope dentro de las comillas: se corta antes, sin media clave "
              f"(termina en {r['siguiente_paso'][-12:]!r})")
    #  Un reemplazo alarga el texto: el segundo recorte tampoco deja media clave.
    corto_y_malo = 'a' * (resumen.MAX_SIGUIENTE_PASO - 30) + ' "X1" "Rapi$Casa2026"'
    reiniciar(json.dumps({"resumen": "Pidió otra clave.", "siguiente_paso": corto_y_malo}))
    r = resumen.redactar_para_el_equipo(CFG, WIFI)
    comprobar(len(r["siguiente_paso"]) <= resumen.MAX_SIGUIENTE_PASO
              and r["siguiente_paso"].count('"') % 2 == 0,
              "y si el reemplazo lo alarga, el segundo recorte tampoco parte un valor")

    #  Al escalar por un pedido tomado: el pedido exacto lo armo el codigo.
    pedido = 'Cambiar la clave a "Rapi$Casa2026"'
    comprobar(resumen.paso_con_el_pedido("Aplicar el cambio y avisarle al cliente.", pedido)
              == 'Cambiar la clave a "Rapi$Casa2026". Aplicar el cambio y avisarle al cliente.',
              "al escalar, el proximo paso EMPIEZA por el pedido exacto")
    comprobar(resumen.paso_con_el_pedido(f"{pedido} y avisar.", pedido) == f"{pedido} y avisar.",
              "si el evaluador ya lo puso, no se repite")
    comprobar(resumen.paso_con_el_pedido("", pedido) == pedido
              and resumen.paso_con_el_pedido("Llamar.", "") == "Llamar.",
              "sin paso queda el pedido solo; sin pedido, el paso como estaba")
    comprobante = "VALIDACION DE PAGO\nCliente: x\nValor: 50.000\n" + "detalle " * 50
    comprobar(resumen.paso_con_el_pedido("Validar el pago.", comprobante) == "Validar el pago.",
              "un pedido de varios renglones (el comprobante de pago) no se repite en el paso")
    comprobar(resumen.paso_con_el_pedido("Validar.", "x" * 151) == "Validar.",
              "uno de un renglon pero largo, tampoco")
    largo = resumen.paso_con_el_pedido("y" * 400, pedido)
    comprobar(largo.startswith(pedido) and len(largo) <= resumen.MAX_SIGUIENTE_PASO,
              f"con un paso largo del evaluador, el pedido queda entero y el total con tope ({len(largo)})")
    fuente = (RAIZ / "nucleo" / "canales" / "api.py").read_text(encoding="utf-8")
    bloque = fuente[fuente.index("if forzado in motivos_por_hecho(config):"):]
    bloque = bloque[:bloque.index("persistencia.marcar_caso(")]
    comprobar('evaluacion["siguiente_paso"] = resumen.paso_con_el_pedido(' in bloque,
              "y la escalada por un pedido tomado lo usa, en el mismo bloque que arma el resumen")

    # ------------------------------------------------------------------ 2
    print("\n== 2. la ruta ==")
    AUTOR = {"autor": "Ana", "autor_usuario_id": "7c9e6679-7425-40de-944b-e07fc1f90ae7"}
    estado = {"antes": {"resumen": "viejo", "siguiente_paso": "paso viejo"},
              "guardado": True, "historial": CHAT, "escrito": [], "redactar": None}
    persist = api.persistencia
    reales = {n: getattr(persist, n) for n in (
        "resumen_actual", "historial_para_el_modelo", "herramientas_de",
        "reescribir_resumen", "cuando_se_resumio")}
    reales_api = (api._config_de, api._TOKEN_SERVICIO)

    persist.resumen_actual = lambda t, c: (estado["antes"] if not estado["escrito"]
                                           else {"resumen": estado["escrito"][-1]["resumen"],
                                                 "siguiente_paso": estado["escrito"][-1]["siguiente_paso"]})
    persist.historial_para_el_modelo = lambda t, c, limite=20: estado["historial"]
    persist.herramientas_de = lambda t, c: HERRAMIENTAS

    def reescribir(t, c, **k):
        if estado["guardado"]:
            estado["escrito"].append(k)
        return estado["guardado"]

    persist.reescribir_resumen = reescribir
    persist.cuando_se_resumio = lambda t, c: {
        "resumen_en": __import__("datetime").datetime(2026, 12, 1, 15, 0,
                                                      tzinfo=__import__("datetime").timezone.utc),
        "resumen_por": "Ana", "resumen_origen": "persona"}
    api._config_de = lambda t: CFG
    api._TOKEN_SERVICIO = None
    #  El acumulador del gasto: la ruta tiene que abrirlo, porque no corre
    #  dentro de un turno. Se registra que se abrio, sin tocar la base.
    import contextlib

    abiertos: list = []
    real_abrir = api.consumo.abrir

    @contextlib.contextmanager
    def abrir_espia(config, *a, **k):
        abiertos.append(config)
        yield None

    api.consumo.abrir = abrir_espia

    def pedir(**cuerpo):
        with api.app.test_client() as c:
            r = c.post("/conversaciones/c1/resumen", json={"tenant": "t", **cuerpo})
            return r.status_code, r.get_json() or {}

    try:
        reiniciar(BUENO)
        codigo, cuerpo = pedir(**AUTOR, resumen="lo escribio el navegador")
        k = estado["escrito"][-1] if estado["escrito"] else {}
        comprobar(codigo == 200 and k.get("resumen") == json.loads(BUENO)["resumen"],
                  f"guarda lo que escribio el MODELO, no lo que mando el pedido ({codigo})")
        comprobar(abiertos == [CFG],
                  "abre el acumulador del gasto: fuera de un turno, sin esto no se cuenta")
        comprobar(k.get("autor") == "Ana" and k.get("antes") == {"resumen": "viejo",
                                                               "siguiente_paso": "paso viejo"},
                  "firmado por quien toco, y con lo que habia antes para no pisar un cambio")
        comprobar(cuerpo.get("resumen_en") == "2026-12-01T15:00:00+00:00"
                  and cuerpo.get("resumen_por") == "Ana"
                  and cuerpo.get("resumen_origen") == "persona",
                  f"devuelve cuando y quien, para que la pantalla lo diga ya ({cuerpo})")

        n = len(estado["escrito"])
        codigo, cuerpo = pedir(resumen="x")
        comprobar(codigo == 400 and len(estado["escrito"]) == n,
                  f"sin autor no hay resumen ({codigo})")

        estado["antes"], estado["escrito"] = None, []
        codigo, _ = pedir(**AUTOR)
        comprobar(codigo == 404 and not estado["escrito"], f"una que no existe: 404 ({codigo})")
        estado["antes"] = {"resumen": "", "siguiente_paso": ""}

        estado["historial"] = CHAT[:1]
        reiniciar(BUENO)
        codigo, cuerpo = pedir(**AUTOR)
        comprobar(codigo == 422 and not espia["llamadas"] and not estado["escrito"],
                  f"sin conversacion para resumir: 422 y sin llamar al modelo ({codigo})")
        estado["historial"] = CHAT

        reiniciar("no es json")
        codigo, cuerpo = pedir(**AUTOR)
        comprobar(codigo == 502 and not estado["escrito"] and "Probá de nuevo" in cuerpo.get("error", ""),
                  f"si el modelo no sirve: 502, nada guardado, y dice que se pruebe de nuevo ({codigo})")

        estado["guardado"] = False
        reiniciar(BUENO)
        codigo, cuerpo = pedir(**AUTOR)
        comprobar(codigo == 409 and "cambió" in cuerpo.get("error", ""),
                  f"si cambio mientras tanto: 409 y lo dice ({codigo})")
        estado["guardado"] = True

        #  LO QUE SE LEE ANTES DE LLAMAR AL MODELO es lo que protege la espera
        #  (auditoria 01/12/2026). Con un «solo si no cambio» de verdad: la
        #  conversacion escala MIENTRAS el modelo escribe. Si la ruta releyera
        #  despues de que contesta, pisaria el resumen de la escalada.
        tienda = {"resumen": "", "siguiente_paso": ""}
        persist.resumen_actual = lambda t, c: dict(tienda)

        def cas(t, c, **k):
            if k["antes"] != tienda:
                return False
            tienda.update(resumen=k["resumen"], siguiente_paso=k["siguiente_paso"])
            return True

        persist.reescribir_resumen = cas

        def escala_mientras_tanto(*a, **k):
            tienda.update(resumen="lo de la escalada", siguiente_paso="ir al domicilio")
            return chat_espia(*a, **k)

        cliente.chat = escala_mientras_tanto
        reiniciar(BUENO)
        try:
            codigo, cuerpo = pedir(**AUTOR)
        finally:
            cliente.chat = chat_espia
        comprobar(codigo == 409 and tienda["resumen"] == "lo de la escalada",
                  f"si escala mientras el modelo escribe, no se pisa: 409 ({codigo}, {tienda['resumen']!r})")
    finally:
        for n, f in reales.items():
            setattr(persist, n, f)
        api._config_de, api._TOKEN_SERVICIO = reales_api
        api.consumo.abrir = real_abrir

    # ------------------------------------------------------------------ 3
    print("\n== 3. lo que no puede pasar ==")
    fuente_api = (RAIZ / "nucleo" / "canales" / "api.py").read_text(encoding="utf-8")
    fuente_db = (RAIZ / "nucleo" / "persistencia" / "db.py").read_text(encoding="utf-8")

    def cuerpo_de(fuente, encabezado):
        i = fuente.index(encabezado)
        resto = fuente[i + len(encabezado):]
        corte = re.search(r"\n@app\.|\ndef |\n_[A-Z]", resto)
        return resto[: corte.start()] if corte else resto

    ruta = cuerpo_de(fuente_api, "def conversaciones_resumen(id_conversacion):")
    comprobar("whatsapp." not in ruta and "transiciones." not in ruta,
              "la ruta no le escribe al cliente ni toca el control de la conversacion")
    comprobar('cuerpo.get("resumen")' not in ruta and "cuerpo.get('resumen')" not in ruta,
              "la ruta no lee un resumen del cuerpo: lo escribe el modelo")
    fn = cuerpo_de(fuente_db, "def reescribir_resumen(")
    #  El primer bloque entre triples comillas es el comentario de la
    #  funcion, que NOMBRA estado y actualizado_en para decir que no los
    #  toca. Se mira solo el SQL.
    sql = " ".join(re.findall(r'"""(.*?)"""', fn, flags=re.S)[1:]).lower()
    comprobar("update asistente.conversations" in sql,
              "la comprobacion de abajo esta mirando el SQL de verdad")
    comprobar("estado" not in sql.replace("escalada_siguiente_paso", "")
              and "actualizado_en" not in sql,
              "reescribir el resumen no cierra la conversacion ni mueve su reloj de inactividad")
finally:
    cliente.chat = real_chat
    resumen.consumo.anotar = real_anotar

print()
if fallos:
    print(f"[FALLA] {len(fallos)} comprobacion(es) no pasaron.")
    raise SystemExit(1)
print("[OK] El resumen lo escribe el modelo, lo firma quien toco, y no cierra nada.")
