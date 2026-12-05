# -*- coding: utf-8 -*-
"""
================================================================================
 CON LA VENTANA ABIERTA, UN AVISO SALE COMO TEXTO  --  01/12/2026
================================================================================
    py -3.13 tests/test_avisos_como_texto.py

Corre sin base y sin red. Desde el 1/10/2026 Meta cobra por mensaje las
plantillas de utilidad aunque la ventana de 24 h este abierta, y el texto libre
tiene un cupo gratis por numero y por mes. Un aviso automatico (ticket creado,
pago confirmado...) con la ventana abierta sale como TEXTO, letra por letra lo
que diria la plantilla.

Lo que se afirma es el EFECTO: que sale hacia Meta, y que queda registrado.
  * ventana abierta + plantilla de utilidad simple  -> texto, con el pie;
  * ventana cerrada, o sin conversacion             -> plantilla, como siempre;
  * marketing, botones o encabezado de imagen      -> plantilla siempre;
  * Meta dice «fuera de la ventana» (131047)        -> cae a la plantilla;
  * Meta rechaza por otra cosa                      -> fallido, sin plantilla;
  * Meta no contesta                                -> incierto, sin plantilla
                                                       (dos avisos es peor que uno);
  * no se puede leer la ventana                     -> plantilla.
================================================================================
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from nucleo.canales import whatsapp                                 # noqa: E402
from nucleo.config.schema import MensajeAutomatico                  # noqa: E402
from nucleo.seguimiento import mensajes_automaticos as mens         # noqa: E402

fallos: list[str] = []


def comprobar(condicion: bool, que: str, detalle="") -> None:
    print(f"  {'[ok]  ' if condicion else '[FALLA]'} {que}")
    if not condicion:
        fallos.append(f"{que} {detalle}")


def titulo(t: str) -> None:
    print("\n" + "=" * 78 + f"\n  {t}\n" + "=" * 78)


TENANT = "prueba"
AHORA = datetime.now(timezone.utc)

CONFIG = SimpleNamespace(
    identidad=SimpleNamespace(zona_horaria="America/Bogota", nombre_comercial="Rapi", nombre_legal="Rapi"),
    mensajes_automaticos={"ticket_creado_cliente": MensajeAutomatico(
        activo=True, plantilla="ticket_creado", datos=["cliente_nombre", "ticket_numero"])},
    plantillas_desactivadas=[],
    respaldos_mensajes={},
)


def ficha(**cambio) -> dict:
    base = {"nombre": "ticket_creado", "estado": "APPROVED", "idioma": "es", "categoria": "UTILITY",
            "encabezado": "", "encabezado_formato": "",
            "cuerpo": "Hola {{1}}, abrimos el ticket {{2}}.", "pie": "Rapi Internet",
            "variables_encabezado": [], "variables_cuerpo": ["1", "2"], "variables": 2,
            "formato_variables": "posicional", "botones": []}
    base.update(cambio)
    return base


class Escena:
    def __init__(self, *, ultimo=AHORA - timedelta(hours=2), plantilla=None, texto="ok",
                 lee_ventana="ok"):
        self.ultimo, self.plantilla, self.texto, self.lee_ventana = ultimo, plantilla or ficha(), texto, lee_ventana
        self.textos: list = []
        self.plantillas: list = []
        self.marcas: list = []

    def correr(self):
        originales = [(mens.persistencia, "esta_de_baja"), (mens.whatsapp, "plantillas_aprobadas"),
                      (mens.whatsapp, "activo"), (mens.whatsapp, "enviar_plantilla_aprobada"),
                      (mens.whatsapp, "enviar_texto"), (mens.registro_envios, "reservar"),
                      (mens.registro_envios, "marcar"), (mens.registro_envios, "ultimo_mensaje_del_cliente")]
        guardados = [(o, n, getattr(o, n)) for o, n in originales]
        mens.persistencia.esta_de_baja = lambda t, n, c: False
        mens.whatsapp.plantillas_aprobadas = lambda c, t: [self.plantilla]
        mens.whatsapp.activo = lambda c: True

        def plantilla(c, t, numero, nombre, valores, idioma, plantilla=None):
            self.plantillas.append((numero, nombre, valores))
            return "wamid.P"

        def texto(c, t, numero, cuerpo):
            self.textos.append((numero, cuerpo))
            if self.texto == "fuera_de_ventana":
                raise whatsapp.ErrorWhatsApp("x", codigo=whatsapp.CODIGO_FUERA_DE_VENTANA)
            if self.texto == "rechaza":
                raise whatsapp.ErrorWhatsApp("x", codigo=131026)
            if self.texto == "corta":
                raise TimeoutError()
            return "wamid.T"

        def ultimo(t, numero):
            if self.lee_ventana == "rompe":
                raise RuntimeError("sin base")
            return self.ultimo

        mens.whatsapp.enviar_plantilla_aprobada = plantilla
        mens.whatsapp.enviar_texto = texto
        mens.registro_envios.reservar = lambda t, ev, cl, pl: "res-1"
        mens.registro_envios.marcar = lambda t, i, est, w=None: self.marcas.append((est, w))
        mens.registro_envios.ultimo_mensaje_del_cliente = ultimo
        try:
            return mens.enviar(CONFIG, TENANT, "ticket_creado_cliente", "573001112233",
                               {"cliente_nombre": "Juana", "ticket_numero": "95001"}, "caso:c1")
        finally:
            for o, n, v in reversed(guardados):
                setattr(o, n, v)


titulo("1. Con la ventana abierta sale como texto, igual a la plantilla")
e = Escena()
r = e.correr()
comprobar(r == {"enviado": True, "motivo": None}, "sale", str(r))
comprobar(e.textos == [("573001112233", "Hola Juana, abrimos el ticket 95001.\n\nRapi Internet")],
          "como TEXTO, con los valores y el pie de la plantilla", str(e.textos))
comprobar(e.plantillas == [], "y NO como plantilla", str(e.plantillas))
comprobar(e.marcas == [("enviado", "wamid.T")], "queda enviado, con el wamid del texto", str(e.marcas))

titulo("2. Sin ventana abierta, plantilla como siempre")
for ultimo, que in ((AHORA - timedelta(hours=25), "el cliente escribio hace 25 h"),
                    (None, "el cliente nunca escribio por WhatsApp")):
    e = Escena(ultimo=ultimo)
    r = e.correr()
    comprobar(r["enviado"] and e.plantillas and not e.textos, f"{que}: plantilla", f"{e.textos} {e.plantillas}")
e = Escena(lee_ventana="rompe")
r = e.correr()
comprobar(r["enviado"] and e.plantillas and not e.textos, "no se pudo leer la ventana: plantilla")

titulo("3. Lo que no se puede decir igual como texto, siempre plantilla")
for cambio, que in (({"categoria": "MARKETING"}, "una de marketing (no se usa la ventana para publicidad)"),
                    ({"botones": ["Ver factura"]}, "una con botones (se perderian)"),
                    ({"encabezado_formato": "IMAGE"}, "una con encabezado de imagen (no hay texto que la reemplace)"),
                    ({"encabezado_formato": "DOCUMENT"}, "una con un documento adjunto")):
    e = Escena(plantilla=ficha(**cambio))
    r = e.correr()
    comprobar(r["enviado"] and e.plantillas and not e.textos, que, f"{e.textos} {e.plantillas}")

titulo("4. Lo que dice Meta al recibir el texto")
e = Escena(texto="fuera_de_ventana")
r = e.correr()
comprobar(r["enviado"] and len(e.textos) == 1 and len(e.plantillas) == 1
          and e.marcas == [("enviado", "wamid.P")],
          "«fuera de la ventana» (los relojes no coinciden): sale la plantilla", f"{e.marcas}")
e = Escena(texto="rechaza")
r = e.correr()
comprobar(r == {"enviado": False, "motivo": "rechazado"} and not e.plantillas
          and e.marcas == [("fallido", None)], "otro rechazo: fallido, sin mandar la plantilla", f"{r} {e.marcas}")
e = Escena(texto="corta")
r = e.correr()
comprobar(r == {"enviado": False, "motivo": "incierto"} and not e.plantillas and e.marcas == [],
          "sin respuesta: incierto, y NO se manda la plantilla (podria haber salido)", f"{r} {e.marcas}")

titulo("5. Las piezas")
comprobar(whatsapp.texto_de_plantilla(ficha(encabezado="Ticket {{1}}", encabezado_formato="TEXT",
                                            variables_encabezado=["1"]), ["T-1", "Ana", "9"])
          == "Ticket T-1\n\nHola Ana, abrimos el ticket 9.",
          "encabezado y cuerpo numeran cada uno desde 1 (sin pie si no se pide)")
comprobar(whatsapp.texto_de_plantilla(ficha(), ["Ana", "9"], con_pie=True).endswith("\n\nRapi Internet"),
          "con_pie agrega el pie al final")
comprobar(whatsapp.se_puede_como_texto(ficha()) and not whatsapp.se_puede_como_texto(None)
          and not whatsapp.se_puede_como_texto(ficha(cuerpo="")),
          "se_puede_como_texto: utilidad simple si; nada o sin cuerpo, no")
desarmada = whatsapp._desarmar_plantilla({"name": "x", "status": "APPROVED", "language": "es",
                                          "category": "UTILITY", "components": [
                                              {"type": "HEADER", "format": "IMAGE"},
                                              {"type": "BODY", "text": "Hola {{1}}"}]})
comprobar(desarmada["encabezado_formato"] == "IMAGE" and desarmada["encabezado"] == ""
          and not whatsapp.se_puede_como_texto(desarmada),
          "un encabezado de imagen queda marcado y no sale como texto", str(desarmada))
sin_encabezado = whatsapp._desarmar_plantilla({"name": "x", "components": [{"type": "BODY", "text": "Hola"}]})
comprobar(sin_encabezado["encabezado_formato"] == "", "sin encabezado, formato vacio")

print()
if fallos:
    print(f"FALLAN {len(fallos)}:")
    for f in fallos:
        print("  -", f)
    sys.exit(1)
print("TODO OK")
