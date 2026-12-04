# -*- coding: utf-8 -*-
"""
================================================================================
 LAS PLANTILLAS DE TRABAJO, SIN ESCRIBIR JSON
================================================================================

Una plantilla dice QUE hace el tecnico y COMO lo registra: los datos que anota,
las fotos que tiene que sacar y en que pasos. Hasta el 13/10/2026 solo se podian
crear de dos formas, y las dos son de desarrollador: el admin de Django, con el
esquema escrito a mano en JSON, o un comando semilla. Cada empresa trabaja
distinto, asi que eso dejaba a cada ISP nuevo esperando una sesion de codigo
para algo que es suyo (CLAUDE.md §3.3).

QUE RESUELVE ESTE MODULO
------------------------
    CATALOGO_BASE      plantillas de partida que trae la plataforma
    componer()         definicion guiada -> esquema del contrato 1
    leer_definicion()  esquema -> definicion guiada, o por que no se puede
    crear() / publicar()

Quien edita nunca ve el JSON: elige de una lista CERRADA de tipos y el esquema
lo arma `componer()`.

POR QUE LA LISTA DE TIPOS ES CERRADA, Y POR QUE ES ESTA
-------------------------------------------------------
NO es porque el backend interprete los campos: medido el 13/10/2026, no
interpreta NINGUN id concreto del esquema -- `serial_ont` o `potencia_rx` no
significan nada fuera de la plantilla, el serial que vuelve al ISP sale del
inventario y la señal sale del contexto de la orden.

Es por el CONTRATO CON LA APLICACION. Ese mismo dia se midio que la app y el
backend entienden distinto varias cosas que el validador acepta, y en todas el
sintoma es el peor posible: la orden queda CERRADA en el telefono y trabada en
el servidor, sin que nadie lo vea.

    booleano obligatorio   la app lo da por completo sin tocarlo; el backend
                           dice CAMPO_FALTANTE
    min/max en texto       la app compara el numero; el backend, el largo
    entero                 la app pone teclado de texto y no valida
    regex                  la app lo ignora
    fecha/foto/documento   como CAMPO, la app los dibuja como texto libre
    firma                  la app guarda dos datos que ninguna plantilla
                           declara y el backend rechaza el envio entero

Por eso aca solo entra lo que los dos lados hacen IGUAL: texto, numero con
rango, seleccion y fotos. El checklist se arma como seleccion «Hecho / No
aplica», no como booleano, justamente por la primera linea. Cuando la app se
alinee, la lista se amplia aca y en ningun otro lado.

LO QUE NO HACE
--------------
No toca versiones existentes. Cada cambio publica una version NUEVA y las
ordenes ya creadas conservan la suya (`OrdenTrabajo.tipo_trabajo_version` es
PROTECT). Una plantilla armada a mano con algo de la lista de arriba se puede
seguir usando, pero el editor no la abre: decir por que es mejor que
reescribirla perdiendo lo que tenia.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import unicodedata

from django.core.exceptions import ValidationError
from django.db import transaction

from campo.models import WorkType, WorkTypeVersion
from campo.services.validador import validar_esquema_plantilla


class ErrorPlantilla(ValueError):
    """La definicion no se puede publicar. El mensaje es para quien edita."""

    def __init__(self, codigo: str, mensaje: str):
        super().__init__(mensaje)
        self.codigo = codigo
        self.mensaje = mensaje


# ---------------------------------------------------------------------------
#  Lo que el editor ofrece
# ---------------------------------------------------------------------------

TEXTO = "texto"
NUMERO = "numero"
SELECCION = "seleccion"
CHECKLIST = "checklist"

TIPOS = (
    (TEXTO, "Texto", "Una nota corta: un serial, una observacion."),
    (NUMERO, "Numero", "Una medida, con unidad y rango opcional."),
    (SELECCION, "Opciones", "Elegir una de varias respuestas."),
    (CHECKLIST, "Verificacion", "Algo que el tecnico confirma: Hecho o No aplica."),
)
TIPOS_VALIDOS = {t[0] for t in TIPOS}

#: El checklist viaja como seleccion: es lo unico que la app y el backend
#: validan igual (ver la cabecera). Estas son sus dos respuestas.
OPCIONES_CHECKLIST = ["Hecho", "No aplica"]

#: LAS VERIFICACIONES MÁS CLARAS  --  04/12/2026. El usuario, con la orden de
#: instalación en la mano: quitar el «No aplica», «un solo botón de informado»,
#: el equipo configurado como checklist que se marca solo al terminar, y el
#: contrato que se marca solo. Ver SPEC/objetivos/pasos-de-instalacion-mas-claros.md.
#: Con qué se puede marcar sola una verificación.
SE_MARCA_CON = ("contrato",)
#: Cuántos sub-ítems puede tener una lista para marcar.
MIN_LISTA, MAX_LISTA = 2, 8

#: Topes para que una plantilla siga siendo algo que se llena en una casa.
MAX_CAMPOS = 40
MAX_EVIDENCIAS = 20
MAX_OPCIONES = 20
MAX_TITULO = 120
MAX_TEXTO_LARGO = 400

CLAVES_RAIZ_CONOCIDAS = {"pasos", "campos", "evidencias", "seguimiento",
                         "duracion_estimada_minutos"}

#: Fotos por reporte (inicio, avance, bloqueo, cierre). Pocas: se sacan con
#: el trabajo andando, no son el checklist.
MAX_FOTOS_POR_REPORTE = 5

#: LOS BOTONES QUE UN PASO PUEDE LLEVAR (26/11/2026). El usuario, probando
#: una instalacion: «en cada paso al ultimo siempre sale ver contrato y
#: reportar», y eligio el contrato en «Contrato y documentos» y reportar en
#: «Puerto y acceso». Que paso es cual lo dice cada empresa en SU plantilla,
#: no el codigo: otra empresa los llamara distinto. Un paso sin botones no
#: los muestra; una plantilla donde NINGUN paso los declara, los muestra al
#: final de todos, como hasta hoy.
#: `conexion` (04/12/2026): «Comprobar conexión». El usuario, en la
#: instalación: «lo de probar conexión quitarlo». Si la plantilla reparte
#: bloques por paso y no le da uno, no sale; si no reparte, sale donde siempre.
BOTONES_DE_PASO = ("contrato", "reportar", "ip", "onu", "censo", "conexion")
#  `censo` (02/12/2026): «La caja está llena», el censo de los precintos de la
#  caja para ocupar el puerto de un cliente cancelado (campo/censo_de_caja.py).
#  `onu` (26/11/2026): «Activar ONU» en la red, con el serial del paso.
#  `ip` (26/11/2026): el usuario, «en el paso 4 debe salir la IP que asigno el
#  sistema, y que deje copiar pero no modificar». No es un boton sino un
#  recuadro, pero va por el mismo camino: lo pone la plantilla en su paso.


# ---------------------------------------------------------------------------
#  El catalogo de partida
# ---------------------------------------------------------------------------

def _c(titulo, tipo=TEXTO, *, obligatorio=True, paso="", **extra):
    return {"titulo": titulo, "tipo": tipo, "obligatorio": obligatorio,
            "paso": paso, **extra}


def _f(titulo, *, obligatorio=True, paso="", instrucciones="",
       es_captura=False):
    """Una evidencia de la plantilla.

    `es_captura` (06/11/2026): esta imagen NO se toma con la camara, se elige
    de la galeria. Lo pidio el uso real -- la evidencia de un test de
    velocidad ES una captura de pantalla, y la app solo abria la camara, asi
    que el tecnico tenia que fotografiar la pantalla de otro telefono o no
    podia cumplir el requisito.

    POR QUE NO SE PERMITE EN TODAS. Una foto sacada en el momento es evidencia
    de que alguien estuvo ahi; una de la galeria puede ser de otro dia o de
    otra casa, y la orden la guardaria igual. Que lo decida la PLANTILLA deja
    la eleccion donde se sabe que se esta pidiendo: quien la arma sabe si ese
    requisito es una captura o es el dano en la pared.
    """
    return {"titulo": titulo, "obligatorio": obligatorio, "paso": paso,
            "instrucciones": instrucciones, "es_captura": es_captura}


_POTENCIA = dict(unidad="dBm", min=-28.0, max=-8.0,
                 ayuda="Rango esperado entre -28 y -8 dBm.")

#: Plantillas de PARTIDA. No son las de ninguna empresa: cada una se adopta,
#: se le cambia lo que haga falta y se publica como propia. Por eso viven en
#: codigo -- son de la plataforma, como el validador -- y lo que la empresa
#: decide queda en SU WorkType.
#:
#: Que tipos hay salio de MEDIR 5.298 tickets reales de un ISP de fibra
#: (14/08-13/10/2026, detalle en SPEC/objetivos/plantillas-de-trabajo.md). Las
#: dos plantillas semilla que existian -- instalacion y correctivo -- no
#: cubrian el SEGUNDO trabajo mas frecuente en una casa: retirar equipos.
#:
#: `visitas_medidas` es el numero que justifica que cada una este aca. Es de
#: UNA empresa y no decide nada para las demas: ordena el catalogo, no lo
#: recorta (CLAUDE.md §3.3).
CATALOGO_BASE: list[dict] = [
    {
        "codigo": "correctivo_fibra",
        "nombre": "Correctivo de fibra",
        "labor": "correctivo",
        "descripcion": "Sin servicio, intermitente, lento, fibra partida o "
                       "cable caido. Mide antes y despues.",
        "visitas_medidas": "~690 tickets en dos meses",
        "definicion": {
            "duracion_estimada_minutos": 60,
            "campos": [
                _c("Potencia al llegar", NUMERO, obligatorio=False,
                   paso="Diagnostico", unidad="dBm",
                   ayuda="Vacio si no hay señal."),
                _c("Que encontro", SELECCION, paso="Diagnostico", opciones=[
                    "Fibra partida o cortada", "Conector o empalme dañado",
                    "Equipo dañado", "Configuracion del equipo",
                    "Falla en la red o el sector", "Problema dentro de la casa",
                    "No se encontro falla"]),
                _c("Que hizo", paso="Solucion"),
                _c("Potencia al salir", NUMERO, paso="Solucion", **_POTENCIA),
                _c("Servicio probado con el cliente", CHECKLIST, paso="Solucion"),
            ],
            "evidencias": [
                _f("Medicion al llegar", paso="Diagnostico",
                   instrucciones="Pantalla del medidor con la lectura legible."),
                _f("Daño encontrado", obligatorio=False, paso="Diagnostico"),
                _f("Medicion al salir", paso="Solucion",
                   instrucciones="Pantalla del medidor con la lectura legible."),
            ],
        },
    },
    {
        "codigo": "retiro_equipos",
        "nombre": "Retiro de equipos",
        "labor": "trabajos",
        "descripcion": "Recoger equipos por retiro o cancelacion del servicio.",
        "visitas_medidas": "~380 tickets en dos meses",
        "definicion": {
            "duracion_estimada_minutos": 30,
            "campos": [
                _c("Que equipos recogio",
                   ayuda="Por ejemplo: ONU, router, decodificador, fuente."),
                _c("Serial de la ONU recogida", obligatorio=False),
                _c("Estado de lo recogido", SELECCION, opciones=[
                    "Completo y en buen estado", "Completo con daños",
                    "Incompleto", "El cliente no lo entrego"]),
                _c("Retiro la acometida", SELECCION, obligatorio=False,
                   opciones=["Si", "No", "No aplica"]),
            ],
            "evidencias": [
                _f("Equipos recogidos",
                   instrucciones="Todos juntos, con el serial visible si se puede."),
                _f("Constancia de entrega", obligatorio=False),
            ],
        },
    },
    {
        "codigo": "instalacion_fibra",
        "nombre": "Instalacion de fibra",
        "labor": "instalacion",
        "descripcion": "Servicio nuevo: equipo, señal y entrega al cliente.",
        "visitas_medidas": "~220 tickets en dos meses",
        "definicion": {
            "duracion_estimada_minutos": 120,
            "campos": [
                _c("Serial de la ONU", paso="Equipo",
                   ayuda="El de la etiqueta del equipo instalado."),
                _c("Metros de fibra usados", NUMERO, obligatorio=False,
                   paso="Equipo", unidad="m", min=0, max=2000),
                _c("Potencia en la roseta", NUMERO, paso="Señal", **_POTENCIA),
                _c("Red WiFi configurada y probada", CHECKLIST, paso="Entrega"),
                _c("Cliente informado de como pedir soporte", CHECKLIST,
                   paso="Entrega"),
            ],
            "evidencias": [
                _f("ONU instalada", paso="Equipo",
                   instrucciones="Que se vea la fijacion, la roseta y el latiguillo."),
                _f("Medicion de potencia", paso="Señal",
                   instrucciones="Pantalla del medidor con la lectura legible."),
                _f("Caja o punto de conexion", obligatorio=False, paso="Señal"),
                _f("Fachada", obligatorio=False, paso="Entrega",
                   instrucciones="Con la nomenclatura visible."),
            ],
        },
    },
    {
        "codigo": "servicio_tv",
        "nombre": "Television",
        "labor": "correctivo",
        "descripcion": "Falla de señal de TV, punto adicional o TDT.",
        "visitas_medidas": "~76 tickets en dos meses",
        "definicion": {
            "duracion_estimada_minutos": 60,
            "campos": [
                _c("Que se hizo", SELECCION, opciones=[
                    "Reparacion de señal", "Punto adicional",
                    "Instalacion TDT o antena", "Cambio de decodificador"]),
                _c("Nivel de señal", NUMERO, obligatorio=False, unidad="dBmV"),
                _c("Puntos de TV funcionando", NUMERO, min=0, max=20),
                _c("Canales verificados con el cliente", CHECKLIST),
            ],
            "evidencias": [
                _f("Trabajo terminado"),
                _f("Medicion de señal", obligatorio=False),
            ],
        },
    },
    {
        "codigo": "traslado_servicio",
        "nombre": "Traslado de servicio",
        "labor": "instalacion",
        "descripcion": "El cliente se muda: el servicio se instala en la nueva "
                       "direccion.",
        "visitas_medidas": "~76 tickets en dos meses",
        "definicion": {
            "duracion_estimada_minutos": 120,
            "campos": [
                _c("Nueva direccion confirmada con el cliente", CHECKLIST,
                   paso="Nueva direccion"),
                _c("Serial de la ONU", paso="Nueva direccion"),
                _c("Metros de fibra usados", NUMERO, obligatorio=False,
                   paso="Nueva direccion", unidad="m", min=0, max=2000),
                _c("Potencia en la roseta", NUMERO, paso="Nueva direccion",
                   **_POTENCIA),
                _c("Servicio probado con el cliente", CHECKLIST,
                   paso="Nueva direccion"),
            ],
            "evidencias": [
                _f("ONU instalada en la nueva direccion", paso="Nueva direccion"),
                _f("Medicion de potencia", paso="Nueva direccion",
                   instrucciones="Pantalla del medidor con la lectura legible."),
                _f("Fachada nueva", obligatorio=False, paso="Nueva direccion"),
            ],
        },
    },
    {
        "codigo": "cambio_equipo",
        "nombre": "Cambio o reubicacion de equipo",
        "labor": "correctivo",
        "descripcion": "Cambiar o mover el router o la ONU.",
        "visitas_medidas": "~30 tickets en dos meses",
        "definicion": {
            "duracion_estimada_minutos": 45,
            "campos": [
                _c("Que se cambio", SELECCION, opciones=[
                    "Router WiFi", "ONU", "ONU y router",
                    "Reubicacion de la ONU", "Reubicacion del router"]),
                _c("Motivo", SELECCION, opciones=[
                    "Dañado", "Lento u obsoleto", "Pedido del cliente",
                    "Mejorar la cobertura"]),
                _c("Serial del equipo nuevo", obligatorio=False),
                _c("Serial del equipo retirado", obligatorio=False),
                _c("Potencia final", NUMERO, obligatorio=False, **_POTENCIA),
                _c("Servicio probado con el cliente", CHECKLIST),
            ],
            "evidencias": [
                _f("Equipo instalado"),
                _f("Equipo retirado", obligatorio=False),
            ],
        },
    },
    {
        "codigo": "trabajo_general",
        "nombre": "Trabajo general",
        "labor": "trabajos",
        "descripcion": "Para lo que no encaja en las demas: una camara, un "
                       "cableado interno, una revision.",
        "visitas_medidas": "asuntos sueltos",
        "definicion": {
            "duracion_estimada_minutos": 60,
            "campos": [
                _c("Que se hizo"),
                _c("Resultado", SELECCION, opciones=[
                    "Resuelto", "Resuelto en parte", "No se pudo resolver"]),
                _c("Observaciones", obligatorio=False),
            ],
            "evidencias": [_f("Trabajo terminado")],
        },
    },
]


def base_por_codigo(codigo: str) -> dict | None:
    return next((b for b in CATALOGO_BASE if b["codigo"] == codigo), None)


# ---------------------------------------------------------------------------
#  Definicion guiada <-> esquema
# ---------------------------------------------------------------------------

def _slug(texto: str) -> str:
    t = unicodedata.normalize("NFKD", str(texto or "")).encode(
        "ascii", "ignore").decode().lower()
    t = re.sub(r"[^a-z0-9]+", "_", t).strip("_")
    return (t or "campo")[:48]


_ID_VALIDO = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


def _texto(valor, campo: str, *, obligatorio=True, largo=MAX_TITULO) -> str:
    t = " ".join(str(valor or "").split())
    if obligatorio and not t:
        raise ErrorPlantilla("FALTA_TITULO", f"Falta {campo}.")
    if len(t) > largo:
        raise ErrorPlantilla("TEXTO_LARGO",
                             f"{campo.capitalize()} pasa de {largo} letras.")
    return t


def _numero(valor, campo: str):
    if valor in (None, ""):
        return None
    if isinstance(valor, bool):
        raise ErrorPlantilla("NUMERO_INVALIDO", f"{campo} no es un numero.")
    try:
        return float(str(valor).replace(",", "."))
    except (TypeError, ValueError):
        raise ErrorPlantilla("NUMERO_INVALIDO", f"{campo} no es un numero.")


class _Ids:
    """Ids estables y unicos.

    Un id que ya existia se CONSERVA aunque cambie el titulo: los datos que la
    app guarda van indexados por id, y renombrar «Potencia» a «Potencia RX» no
    puede convertir lo anotado ayer en un dato huerfano.
    """

    def __init__(self):
        self.usados: set[str] = set()

    def dar(self, propuesto, titulo) -> str:
        base = propuesto if (isinstance(propuesto, str)
                             and _ID_VALIDO.match(propuesto)) else _slug(titulo)
        if not base[0].isalpha():
            base = f"c_{base}"
        candidato, n = base, 2
        while candidato in self.usados:
            candidato, n = f"{base}_{n}", n + 1
        self.usados.add(candidato)
        return candidato


#: LO QUE UN DATO DE LA PLANTILLA LE DICE AL PROVEEDOR  --  27/11/2026.
#: El usuario: el precinto que el tecnico le pone al cliente va en «Usuario
#: Antena» del cliente en WispHub, y la marca de la caja en «Password Antena»
#: («CAJA NO MARCADA» si no tiene). Cada empresa marca CUAL de sus datos es
#: cada cosa; a que campo del proveedor va lo dice la config del motor
#: (`ParametrosDeCompletar`). Marca -> el tipo de dato que la puede llevar.
AL_PROVEEDOR = {"precinto_del_cliente": "texto", "marca_de_la_caja": "texto",
                "caja_marcada": "seleccion"}


#: CON QUE DATO SE COMPARA UNA FOTO  --  04/12/2026. El usuario: «que al
#: montar la foto corrija o rectifique que esten bien escritos los datos» de
#: la cedula, el recibo publico y el precinto. La app lee el texto de la foto
#: en el telefono y avisa; aca solo se marca cual foto es cual. Por marca y no
#: por titulo, como `solo_en_la_plataforma`. Ver SPEC/objetivos/cotejo-foto-datos.md.
COTEJAR = ("documento", "direccion", "precinto")
#: Las que van en UNA foto: la cedula tiene dos caras, el recibo y el precinto no.
COTEJAR_UNA_VEZ = ("direccion", "precinto")


def _verificacion(c: dict, salida: dict, reglas: dict, titulo: str) -> None:
    """Las cuatro claves de una verificación (04/12/2026). Cada una se escribe
    solo si se declara: sin ellas, la verificación es «Hecho / No aplica» como
    siempre. El VALOR sigue siendo «Hecho»: `texto_del_boton` lo cambia la app."""
    if bool(c.get("sin_no_aplica")):
        salida["sin_no_aplica"] = True
        reglas["options"] = ["Hecho"]
    texto = _texto(c.get("texto_del_boton"), "el texto del botón", obligatorio=False, largo=40)
    if texto:
        salida["texto_del_boton"] = texto
    lista_in = c.get("lista")
    if lista_in:
        if not isinstance(lista_in, list):
            raise ErrorPlantilla("LISTA_INVALIDA", f"«{titulo}»: la lista no se entiende.")
        lista = []
        for x in lista_in:
            x = _texto(x, "un ítem de la lista", obligatorio=False, largo=80)
            if x and x not in lista:
                lista.append(x)
        if not MIN_LISTA <= len(lista) <= MAX_LISTA:
            raise ErrorPlantilla("LISTA_INVALIDA",
                                 f"«{titulo}»: la lista para marcar lleva de {MIN_LISTA} "
                                 f"a {MAX_LISTA} ítems.")
        salida["lista"] = lista
    se_marca = str(c.get("se_marca_con") or "").strip()
    if se_marca:
        if se_marca not in SE_MARCA_CON:
            raise ErrorPlantilla("VERIFICACION_INVALIDA",
                                 f"«{titulo}»: no se sabe marcarla sola con «{se_marca}».")
        if salida.get("lista"):
            raise ErrorPlantilla("VERIFICACION_INVALIDA",
                                 f"«{titulo}»: o se marca con una lista, o sola con el "
                                 f"{se_marca}; las dos no.")
        salida["se_marca_con"] = se_marca


def _es_no(opcion) -> bool:
    """«No», sin importar mayusculas ni espacios: la respuesta que dice que la
    caja NO esta marcada."""
    return str(opcion or "").strip().lower() == "no"


def _marca_al_proveedor(c: dict, salida: dict, tipo: str, titulo: str, vistos: set) -> None:
    """Valida y copia la marca `al_proveedor` de un dato: una de
    `AL_PROVEEDOR`, en el tipo de dato que le corresponde, y una sola vez por
    plantilla (dos «precinto del cliente» no dirian cual va al proveedor)."""
    marca = str(c.get("al_proveedor") or "").strip()
    if not marca:
        return
    if AL_PROVEEDOR.get(marca) != tipo:
        raise ErrorPlantilla("AL_PROVEEDOR_INVALIDO",
                             f"«{titulo}»: «{marca}» no es algo que este dato pueda mandar "
                             f"al proveedor.")
    if marca in vistos:
        raise ErrorPlantilla("AL_PROVEEDOR_REPETIDO",
                             f"«{titulo}»: otro dato ya es «{marca}».")
    vistos.add(marca)
    salida["al_proveedor"] = marca


def componer(definicion: dict) -> dict:
    """La definicion que manda el editor, convertida al esquema del contrato 1.

    Todo lo que entra se valida aca, con mensajes para quien edita; y lo que
    sale se valida OTRA VEZ con el validador de siempre, el mismo que protege
    al admin. Son dos guardas que no confian una en la otra.
    """
    if not isinstance(definicion, dict):
        raise ErrorPlantilla("DEFINICION_INVALIDA", "La plantilla llego vacia.")

    campos_in = definicion.get("campos") or []
    evid_in = definicion.get("evidencias") or []
    if not isinstance(campos_in, list) or not isinstance(evid_in, list):
        raise ErrorPlantilla("DEFINICION_INVALIDA",
                             "Los datos y las fotos tienen que ser listas.")
    if len(campos_in) > MAX_CAMPOS:
        raise ErrorPlantilla("DEMASIADOS", f"Mas de {MAX_CAMPOS} datos.")
    if len(evid_in) > MAX_EVIDENCIAS:
        raise ErrorPlantilla("DEMASIADOS", f"Mas de {MAX_EVIDENCIAS} fotos.")
    if not campos_in and not evid_in:
        #  Una orden sin nada que registrar se cierra con un toque, y eso es
        #  justo lo que la plantilla existe para evitar.
        raise ErrorPlantilla("PLANTILLA_VACIA",
                             "La plantilla no pide ningun dato ni foto.")

    pasos: list[dict] = []
    ids_paso: dict[str, str] = {}

    def paso_de(titulo) -> str:
        t = _texto(titulo, "el nombre del paso", obligatorio=False)
        if not t:
            return ""
        clave = t.lower()
        if clave not in ids_paso:
            ids_paso[clave] = f"paso_{len(pasos) + 1}"
            pasos.append({"id": ids_paso[clave], "titulo": t})
        return ids_paso[clave]

    ids = _Ids()
    campos = []
    al_proveedor_vistos: set[str] = set()
    for i, c in enumerate(campos_in, 1):
        if not isinstance(c, dict):
            raise ErrorPlantilla("DEFINICION_INVALIDA", f"El dato {i} no se entiende.")
        titulo = _texto(c.get("titulo"), f"el nombre del dato {i}")
        tipo = c.get("tipo") or TEXTO
        if tipo not in TIPOS_VALIDOS:
            raise ErrorPlantilla("TIPO_NO_PERMITIDO",
                                 f"«{titulo}»: el tipo '{tipo}' no esta disponible.")
        obligatorio = bool(c.get("obligatorio", True))
        salida = {"id": ids.dar(c.get("id"), titulo), "titulo": titulo}
        reglas = {"required": obligatorio}

        if tipo == TEXTO:
            salida["tipo"] = "texto"
            #  SE PUEDE LEER CON LA CÁMARA  --  12/11/2026
            #
            #  El usuario, sobre las instalaciones: «al momento de digitar los
            #  datos hay muchos errores, mala escritura del nombre,
            #  direcciones mal digitalizadas». Y el lector de códigos de la app
            #  ya explica en su propio comentario por qué eso no se arregla
            #  validando: «un dígito mal no da error: queda un equipo
            #  registrado con un serial que no existe, y el problema aparece
            #  semanas después cuando alguien busca ese equipo y no está».
            #
            #  LO DECIDE LA PLANTILLA, NO LA APP, y ahí está el punto. Un
            #  serial de ONU se lee de una etiqueta; «contá qué pasó» no se lee
            #  de ninguna parte. Un botón de cámara en TODOS los campos de
            #  texto llenaría de cámaras los que no tienen nada que escanear;
            #  y elegir en el código cuál la lleva obligaría a que la app
            #  conozca los campos de cada empresa — justo lo que el formulario
            #  dirigido por esquema existe para evitar.
            #
            #  No valida lo leído, a propósito: el lector devuelve el texto
            #  crudo y quien lo recibe decide. Un plan de seriales no es igual
            #  en dos marcas de ONT, y rechazar el que no encaja le quitaría al
            #  técnico la única forma rápida que tiene.
            if bool(c.get("escaneable")):
                salida["escaneable"] = True
            _marca_al_proveedor(c, salida, "texto", titulo, al_proveedor_vistos)
        elif tipo == NUMERO:
            salida["tipo"] = "decimal"
            mn = _numero(c.get("min"), f"El minimo de «{titulo}»")
            mx = _numero(c.get("max"), f"El maximo de «{titulo}»")
            if mn is not None and mx is not None and mn > mx:
                raise ErrorPlantilla("RANGO_INVERTIDO",
                                     f"«{titulo}»: el minimo es mayor que el maximo.")
            if mn is not None:
                reglas["min"] = mn
            if mx is not None:
                reglas["max"] = mx
            unidad = _texto(c.get("unidad"), "la unidad", obligatorio=False, largo=16)
            if unidad:
                salida["unidad"] = unidad
            #  DINERO QUE RECIBE EL TECNICO  --  26/11/2026
            #
            #  El usuario: «falta registrar el dinero que recibe el tecnico».
            #  Que se cobra (la instalacion, los equipos o el material extra)
            #  lo dice cada empresa en SU formato, como todo lo demas: es un
            #  numero con esta marca. La oficina lo suma por tecnico y lo
            #  recibe (`campo/dinero.py`). Nunca negativo.
            if bool(c.get("dinero")):
                salida["dinero"] = True
                if reglas.get("min") is None or reglas["min"] < 0:
                    reglas["min"] = 0
                #  Y ESTE DINERO ES EL COSTO DE LA INSTALACION (26/11/2026): el
                #  que viaja al proveedor cuando el alta es una instalacion.
                if bool(c.get("costo_de_instalacion")):
                    salida["costo_de_instalacion"] = True

            #  EL RANGO QUE SE CONSIDERA BUENO  --  07/11/2026
            #
            #  El usuario: «hay que establecer que para que pueda diagnosticar
            #  si una medida esta buena es entre este rango y cuando el note
            #  un rango fuera de lo indicado ya diagnostica como malo».
            #
            #  NO ES `min`/`max`, Y LA DIFERENCIA ES EL PUNTO ENTERO. Aquellos
            #  dicen que PUEDE ESCRIBIR el tecnico: el formulario rechaza lo
            #  que cae afuera. Si el rango bueno se expresara ahi, el tecnico
            #  no podria reportar la senal mala que justamente vino a
            #  arreglar. Estos dicen que se considera SANO, y lo de afuera se
            #  registra igual: se marca, no se bloquea.
            #
            #  Y VIVE EN LA PLANTILLA, no en el codigo: el rango de una red
            #  varia por empresa (CLAUDE.md §3.3), y la plantilla ya es
            #  configuracion versionada y editable sin desplegar.
            bmn = _numero(c.get("bueno_min"), f"El minimo bueno de «{titulo}»")
            bmx = _numero(c.get("bueno_max"), f"El maximo bueno de «{titulo}»")
            if bmn is not None and bmx is not None and bmn > bmx:
                raise ErrorPlantilla(
                    "RANGO_BUENO_INVERTIDO",
                    f"«{titulo}»: el minimo bueno es mayor que el maximo.")
            #  LOS DOS O NINGUNO: con un solo extremo no hay rango que
            #  juzgar, y guardarlo a medias deja una plantilla que parece
            #  configurada y no diagnostica nada.
            if bmn is not None and bmx is not None:
                salida["bueno"] = {"min": bmn, "max": bmx}
        elif tipo == SELECCION:
            salida["tipo"] = "seleccion"
            opciones = []
            for o in c.get("opciones") or []:
                o = _texto(o, "una opcion", obligatorio=False)
                if o and o not in opciones:
                    opciones.append(o)
            # «OTRO» CON TEXTO (18/10/2026): la opción la agrega la plataforma,
            # siempre al final y con este nombre exacto, porque la app y el
            # servidor la reconocen por él. Si quien edita la escribió a mano
            # en la lista, no queda dos veces.
            # Sin la casilla, un «Otro» escrito a mano queda como una opción
            # más: hay empresas que lo usan así, sin texto.
            permite_otro = bool(c.get("permite_otro"))
            if permite_otro:
                opciones = [o for o in opciones if o != "Otro"] + ["Otro"]
                salida["permite_otro"] = True
            if len(opciones) < 2:
                raise ErrorPlantilla("FALTAN_OPCIONES",
                                     f"«{titulo}» necesita al menos dos opciones.")
            if len(opciones) > MAX_OPCIONES:
                raise ErrorPlantilla("DEMASIADOS",
                                     f"«{titulo}» tiene mas de {MAX_OPCIONES} opciones.")
            reglas["options"] = opciones
            _marca_al_proveedor(c, salida, "seleccion", titulo, al_proveedor_vistos)
            if (salida.get("al_proveedor") == "caja_marcada"
                    and not any(_es_no(o) for o in opciones)):
                raise ErrorPlantilla(
                    "CAJA_MARCADA_SIN_NO",
                    f"«{titulo}» dice si la caja esta marcada: necesita la opcion «No».")
        else:  # CHECKLIST
            salida["tipo"] = "seleccion"
            salida["presentacion"] = CHECKLIST
            reglas["options"] = list(OPCIONES_CHECKLIST)
            _verificacion(c, salida, reglas, titulo)

        salida["reglas"] = reglas
        ayuda = _texto(c.get("ayuda"), "la ayuda", obligatorio=False,
                       largo=MAX_TEXTO_LARGO)
        if ayuda:
            salida["ayuda"] = ayuda
        paso = paso_de(c.get("paso"))
        if paso:
            salida["paso"] = paso
        campos.append(salida)

    evidencias = []
    for i, e in enumerate(evid_in, 1):
        if not isinstance(e, dict):
            raise ErrorPlantilla("DEFINICION_INVALIDA", f"La foto {i} no se entiende.")
        titulo = _texto(e.get("titulo"), f"el nombre de la foto {i}")
        salida = {"id": ids.dar(e.get("id"), titulo), "titulo": titulo,
                  "tipo": "foto", "obligatorio": bool(e.get("obligatorio", True))}
        instrucciones = _texto(e.get("instrucciones"), "las instrucciones",
                               obligatorio=False, largo=MAX_TEXTO_LARGO)
        if instrucciones:
            salida["instrucciones"] = instrucciones
        paso = paso_de(e.get("paso"))
        if paso:
            salida["paso"] = paso
        #  LA CAPTURA SOBREVIVE AL GUARDADO  --  07/11/2026
        #
        #  El usuario: «en plantilla cuando marco captura de pantalla despues
        #  de guardar se pone en blanco otra vez». Y era literal: esta linea
        #  no existia, asi que el editor mandaba la marca, `componer` la
        #  tiraba, y la foto volvia a pedir camara. El flag solo vivia en las
        #  plantillas que nacen en codigo (`_f(..., es_captura=True)`), y
        #  cualquier guardado desde la interfaz lo borraba.
        #
        #  Es el mismo agujero que D7 describe y que el rango bueno esquivo
        #  el mismo dia: lo que `componer` no nombra, no existe.
        if bool(e.get("es_captura")):
            salida["es_captura"] = True
        #  SOLO EN LA PLATAFORMA (25/11/2026): la foto queda en la orden y no
        #  viaja a ningun ticket. Para los documentos del cliente. Ver
        #  `fotos_al_ticket.requisitos_que_no_salen`. Se escribe solo si esta
        #  marcada: sin la clave, la foto viaja como siempre.
        if bool(e.get("solo_en_la_plataforma")):
            salida["solo_en_la_plataforma"] = True
        #  CON QUE SE COMPARA (04/12/2026). Se escribe solo si esta marcada.
        cotejar = str(e.get("cotejar") or "").strip()
        if cotejar:
            if cotejar not in COTEJAR:
                raise ErrorPlantilla("COTEJAR_INVALIDO",
                                     f"«{titulo}»: no se sabe comparar esta foto con «{cotejar}».")
            if cotejar in COTEJAR_UNA_VEZ and any(x.get("cotejar") == cotejar
                                                  for x in evidencias):
                raise ErrorPlantilla("COTEJAR_REPETIDO",
                                     f"«{titulo}»: otra foto ya se compara con ese dato.")
            salida["cotejar"] = cotejar
        evidencias.append(salida)
    #  El precinto se compara contra SU dato: sin el, no hay con que.
    if (any(x.get("cotejar") == "precinto" for x in evidencias)
            and "precinto_del_cliente" not in al_proveedor_vistos):
        raise ErrorPlantilla("COTEJAR_SIN_PRECINTO",
                             "Una foto se compara con el precinto, pero ningún dato es "
                             "«precinto del cliente».")

    _poner_botones(definicion.get("botones_por_paso"), pasos)
    _poner_condiciones(definicion.get("condiciones_de_botones"), pasos, campos)
    esquema = {"pasos": pasos, "campos": campos, "evidencias": evidencias}

    #  LAS FOTOS DE CADA REPORTE (15/10/2026). Van en `seguimiento.<momento>.
    #  evidencias`, que es donde las lee `seguimiento_campo.formulario_de`.
    #  Se escriben las de los cuatro momentos, AUNQUE ESTEN VACIAS: una lista
    #  vacia es «este reporte no pide foto», y sin escribirla volveria a valer
    #  la foto por defecto -- lo que el editor mostro no seria lo que la app
    #  pide. Sin la clave en la definicion, no se toca nada.
    fotos_rep = definicion.get("fotos_de_reportes")
    if fotos_rep is not None:
        from campo.services.seguimiento_campo import MOMENTOS
        if not isinstance(fotos_rep, dict):
            raise ErrorPlantilla("DEFINICION_INVALIDA",
                                 "Las fotos de los reportes no se entienden.")
        raros = set(fotos_rep) - set(MOMENTOS)
        if raros:
            raise ErrorPlantilla("DEFINICION_INVALIDA",
                                 f"No existe el reporte '{sorted(raros)[0]}'.")
        seguimiento = {}
        for momento in MOMENTOS:
            lista = fotos_rep.get(momento) or []
            if not isinstance(lista, list):
                raise ErrorPlantilla("DEFINICION_INVALIDA",
                                     "Las fotos de un reporte tienen que ser una lista.")
            if len(lista) > MAX_FOTOS_POR_REPORTE:
                raise ErrorPlantilla(
                    "DEMASIADOS",
                    f"Mas de {MAX_FOTOS_POR_REPORTE} fotos en el reporte de {momento}.")
            salida_m = []
            for i, e in enumerate(lista, 1):
                if not isinstance(e, dict):
                    raise ErrorPlantilla("DEFINICION_INVALIDA",
                                         f"La foto {i} del reporte de {momento} no se entiende.")
                titulo = _texto(e.get("titulo"),
                                f"el nombre de la foto {i} del reporte de {momento}")
                #  Siempre opcional: una foto que falta no retiene un reporte
                #  (la app lo guarda igual), asi que «obligatoria» prometeria
                #  algo que nadie hace cumplir.
                salida_m.append({"id": ids.dar(e.get("id"), titulo),
                                 "titulo": titulo, "tipo": "foto",
                                 "obligatorio": False})
            seguimiento[momento] = {"evidencias": salida_m}
        esquema["seguimiento"] = seguimiento

    duracion = definicion.get("duracion_estimada_minutos")
    if duracion not in (None, ""):
        if isinstance(duracion, bool):
            raise ErrorPlantilla("DURACION_INVALIDA", "La duracion no es un numero.")
        try:
            duracion = int(duracion)
        except (TypeError, ValueError):
            raise ErrorPlantilla("DURACION_INVALIDA", "La duracion no es un numero.")
        if not 1 <= duracion <= 24 * 60:
            raise ErrorPlantilla("DURACION_INVALIDA",
                                 "La duracion va de 1 minuto a 24 horas.")
        esquema["duracion_estimada_minutos"] = duracion

    #  La segunda guarda: la misma que protege al admin.
    try:
        validar_esquema_plantilla(esquema)
    except ValidationError as e:
        raise ErrorPlantilla("ESQUEMA_INVALIDO", "; ".join(e.messages))
    return esquema


def _poner_botones(botones_por_paso, pasos: list[dict]) -> None:
    """`{"<nombre del paso>": ["contrato", "reportar"]}` -> `pasos[i].botones`.

    Un paso que no existe o un boton que no se conoce se RECHAZAN: guardar
    en silencio una marca que la app no va a mostrar es dejar a quien edita
    creyendo que el boton esta donde no esta.
    """
    if not botones_por_paso:
        return
    if not isinstance(botones_por_paso, dict):
        raise ErrorPlantilla("DEFINICION_INVALIDA",
                             "Los botones de cada paso no se entienden.")
    por_titulo = {p["titulo"].lower(): p for p in pasos}
    for titulo, botones in botones_por_paso.items():
        paso = por_titulo.get(str(titulo or "").strip().lower())
        if paso is None:
            raise ErrorPlantilla("PASO_INEXISTENTE",
                                 f"El paso «{titulo}» no existe en esta plantilla.")
        if not isinstance(botones, list):
            raise ErrorPlantilla("DEFINICION_INVALIDA",
                                 f"Los botones del paso «{titulo}» no se entienden.")
        limpios = []
        for b in botones:
            if b not in BOTONES_DE_PASO:
                raise ErrorPlantilla(
                    "BOTON_DESCONOCIDO",
                    f"«{b}» no es un botón que un paso pueda llevar "
                    f"({', '.join(BOTONES_DE_PASO)}).")
            if b not in limpios:
                limpios.append(b)
        if limpios:
            paso["botones"] = limpios


#  «MOSTRAR SOLO SI…»  --  02/12/2026
#
#  El usuario, probando el censo de caja llena: «deberia salir apenas se
#  presiona no en hay puerto disponible en la caja». Un boton de un paso puede
#  depender de la respuesta a una seleccion: el censo solo tiene sentido
#  cuando la caja NO tiene puerto. Que pregunta y que respuesta lo dice cada
#  empresa en SU plantilla (CLAUDE.md §3.3), no el codigo.
#
#  Es SOLO PRESENTACION: esconde la tarjeta en la app, no autoriza ni prohibe
#  nada en el servidor. El censo sigue validando lo suyo por su cuenta.
#
#  En la definicion el dato va por su TITULO --lo que quien edita ve--; en el
#  esquema, por su ID, que es como la app guarda las respuestas y lo que
#  sobrevive a un cambio de nombre.
def _llano_opcion(texto) -> str:
    return str(texto or "").strip().lower()


def _poner_condiciones(condiciones, pasos: list[dict], campos: list[dict]) -> None:
    """`{"<paso>": {"<boton>": {"campo": "<titulo>", "valor": "<opcion>"}}}`
    -> `pasos[i].botones_si = {"<boton>": {"campo": "<id>", "valor": "<opcion>"}}`.

    Todo lo que la app no podria cumplir se RECHAZA, con el mismo criterio
    que `_poner_botones`: una condicion sobre un dato que no existe, o sobre
    una respuesta que el dato no ofrece, esconderia el boton PARA SIEMPRE, y
    quien edita creeria que aparece «cuando dicen No».
    """
    if not condiciones:
        return
    if not isinstance(condiciones, dict):
        raise ErrorPlantilla("DEFINICION_INVALIDA",
                             "Las condiciones de los botones no se entienden.")
    por_titulo = {p["titulo"].lower(): p for p in pasos}
    for titulo_paso, del_paso in condiciones.items():
        paso = por_titulo.get(str(titulo_paso or "").strip().lower())
        if paso is None:
            raise ErrorPlantilla("PASO_INEXISTENTE",
                                 f"El paso «{titulo_paso}» no existe en esta plantilla.")
        if not isinstance(del_paso, dict):
            raise ErrorPlantilla("DEFINICION_INVALIDA",
                                 f"Las condiciones del paso «{titulo_paso}» no se entienden.")
        salida = {}
        for boton, cond in del_paso.items():
            if boton not in (paso.get("botones") or []):
                raise ErrorPlantilla(
                    "CONDICION_SIN_BOTON",
                    f"«{boton}» no esta marcado en el paso «{paso['titulo']}»: "
                    f"no hay boton que mostrar u ocultar.")
            if not isinstance(cond, dict):
                raise ErrorPlantilla("DEFINICION_INVALIDA",
                                     f"La condicion de «{boton}» no se entiende.")
            titulo_campo = _llano_opcion(cond.get("campo"))
            valor = _llano_opcion(cond.get("valor"))
            if not titulo_campo or not valor:
                raise ErrorPlantilla(
                    "CONDICION_INCOMPLETA",
                    f"La condicion de «{boton}» en «{paso['titulo']}» necesita "
                    f"la pregunta y la respuesta.")
            candidatos = [c for c in campos
                          if _llano_opcion(c.get("titulo")) == titulo_campo]
            if not candidatos:
                raise ErrorPlantilla(
                    "CONDICION_DATO_INEXISTENTE",
                    f"La condicion de «{boton}» habla de «{cond.get('campo')}», "
                    f"que no es un dato de esta plantilla.")
            if len(candidatos) > 1:
                raise ErrorPlantilla(
                    "CONDICION_DATO_AMBIGUO",
                    f"Hay dos datos que se llaman «{cond.get('campo')}»: "
                    f"no se sabe cual mirar.")
            campo = candidatos[0]
            opciones = (campo.get("reglas") or {}).get("options") or []
            if campo.get("tipo") != "seleccion" or not opciones:
                raise ErrorPlantilla(
                    "CONDICION_DATO_SIN_OPCIONES",
                    f"«{campo['titulo']}» no es una pregunta con opciones: "
                    f"un boton solo puede depender de una seleccion.")
            exacta = next((o for o in opciones if _llano_opcion(o) == valor), None)
            if exacta is None:
                raise ErrorPlantilla(
                    "CONDICION_VALOR_INEXISTENTE",
                    f"«{campo['titulo']}» no tiene la respuesta «{cond.get('valor')}» "
                    f"({', '.join(opciones)}).")
            salida[boton] = {"campo": campo["id"], "valor": exacta}
        if salida:
            paso["botones_si"] = salida


def leer_definicion(esquema: dict) -> tuple[dict | None, list[str]]:
    """El esquema de una version, como lo edita la pantalla.

    Devuelve `(definicion, [])` si el editor lo puede abrir, o
    `(None, motivos)` si tiene algo que el editor no maneja. No se adapta en
    silencio: convertir un booleano en checklist, o tirar un regex, cambiaria
    lo que la plantilla pide sin que nadie lo decida.
    """
    esquema = esquema if isinstance(esquema, dict) else {}
    motivos: list[str] = []

    sobrantes = set(esquema) - CLAVES_RAIZ_CONOCIDAS
    if sobrantes:
        motivos.append("tiene secciones que el editor no maneja: "
                       + ", ".join(sorted(sobrantes)))

    titulos_paso = {p.get("id"): p.get("titulo", "")
                    for p in esquema.get("pasos") or [] if isinstance(p, dict)}

    campos = []
    for c in esquema.get("campos") or []:
        if not isinstance(c, dict):
            motivos.append("tiene un dato que no se entiende")
            continue
        titulo = c.get("titulo") or c.get("etiqueta") or c.get("id") or ""
        reglas = c.get("reglas") or {}
        tipo = c.get("tipo")
        obligatorio = bool(reglas.get("required", c.get("obligatorio", False)))
        fila = {"id": c.get("id"), "titulo": titulo, "obligatorio": obligatorio,
                "ayuda": c.get("ayuda", ""),
                "paso": titulos_paso.get(c.get("paso"), "")}
        if "regex" in reglas:
            motivos.append(f"«{titulo}» valida con un patron (regex) que la app ignora")
        if tipo == "texto":
            if "min" in reglas or "max" in reglas:
                motivos.append(f"«{titulo}» tiene minimo o maximo en un texto, "
                               "y la app y el servidor lo entienden distinto")
            fila["tipo"] = TEXTO
            #  LA CAMARA VUELVE A SALIR POR DONDE ENTRO  --  12/11/2026.
            #
            #  Mismo motivo que el rango bueno, abajo: esta funcion reconstruye
            #  la definicion EDITABLE desde el esquema publicado, y lo que no
            #  vuelva acá se pierde en el proximo «Publicar» desde la pantalla.
            #  Sin esta linea, abrir la plantilla y guardarla --sin tocar
            #  nada-- borraba la marca de la camara, y nadie se enteraba:
            #  publica bien, no da error, y el boton deja de aparecer en el
            #  telefono.
            #
            #  Se descubrio ANTES de que pasara, revisando que pasos darle al
            #  usuario en la pantalla de plantillas. Habria sido invisible
            #  hasta que alguien editara esa plantilla por cualquier otro
            #  motivo, semanas despues.
            if c.get("escaneable"):
                fila["escaneable"] = True
            #  Y la marca de lo que va al proveedor (27/11/2026), por lo mismo.
            if c.get("al_proveedor"):
                fila["al_proveedor"] = c["al_proveedor"]
        elif tipo == "decimal":
            #  EL RANGO BUENO VUELVE A SALIR POR DONDE ENTRO. Sin estas dos
            #  lineas, cualquier republicacion --y "Guardar en la plantilla"
            #  de la pantalla del supervisor republica-- lo borraria sin que
            #  nadie lo notara: el diagnostico dejaria de aparecer y el
            #  esquema no mostraria por que. Es el mismo defecto que CLAUDE.md
            #  anota como D7 sobre `editor._editar`.
            bueno = c.get("bueno") if isinstance(c.get("bueno"), dict) else {}
            fila.update(tipo=NUMERO, min=reglas.get("min"), max=reglas.get("max"),
                        unidad=c.get("unidad", ""),
                        bueno_min=bueno.get("min"), bueno_max=bueno.get("max"))
            #  La marca de dinero vuelve por donde entro: sin esto, abrir la
            #  plantilla y publicarla la borraria (el mismo cuidado que la
            #  camara, arriba).
            if c.get("dinero"):
                fila["dinero"] = True
            if c.get("costo_de_instalacion"):
                fila["costo_de_instalacion"] = True
        elif tipo == "seleccion":
            opciones = list(reglas.get("options") or c.get("opciones") or [])
            if c.get("presentacion") == CHECKLIST:
                fila["tipo"] = CHECKLIST
                #  Las claves de la verificación (04/12/2026): sin leerlas,
                #  guardar desde el editor las borraría.
                for k in ("sin_no_aplica", "texto_del_boton", "lista", "se_marca_con"):
                    if c.get(k):
                        fila[k] = c[k]
            else:
                permite_otro = bool(c.get("permite_otro"))
                fila.update(tipo=SELECCION, permite_otro=permite_otro,
                            opciones=[o for o in opciones
                                      if not (permite_otro and o == "Otro")])
                if c.get("al_proveedor"):
                    fila["al_proveedor"] = c["al_proveedor"]
        else:
            motivos.append(f"«{titulo}» es de tipo '{tipo}', que el editor no ofrece")
        campos.append(fila)

    evidencias = []
    for e in esquema.get("evidencias") or []:
        if not isinstance(e, dict):
            motivos.append("tiene una foto que no se entiende")
            continue
        titulo = e.get("titulo") or e.get("descripcion") or e.get("id") or ""
        if (e.get("tipo") or "foto") != "foto":
            motivos.append(f"«{titulo}» pide un(a) {e.get('tipo')}, que el editor no ofrece")
        evidencias.append({"id": e.get("id"), "titulo": titulo,
                           "obligatorio": bool(e.get("obligatorio", False)),
                           "instrucciones": e.get("instrucciones", ""),
                           #  SIN ESTA LINEA la casilla abre destildada aunque
                           #  la plantilla la tenga, y el primer guardado la
                           #  borra de verdad. Las dos puntas o ninguna.
                           "es_captura": bool(e.get("es_captura", False)),
                           #  Igual que la de arriba: sin leerla, el primer
                           #  guardado desde el editor la borraria, y la
                           #  cedula volveria a viajar al ticket.
                           "solo_en_la_plataforma": bool(e.get("solo_en_la_plataforma", False)),
                           #  Igual: sin leerla, guardar desde el editor la borraria.
                           "cotejar": str(e.get("cotejar") or ""),
                           "paso": titulos_paso.get(e.get("paso"), "")})

    #  Las fotos de cada reporte. Un momento sin declarar se muestra con la
    #  foto por defecto, que es la que la app ofrece: el editor ensena lo que
    #  pasa, no lo que esta escrito.
    from campo.services.seguimiento_campo import MINIMO_EVIDENCIAS, MOMENTOS
    seguimiento = esquema.get("seguimiento") or {}
    fotos_de_reportes = {}
    if not isinstance(seguimiento, dict):
        motivos.append("tiene un seguimiento que no se entiende")
        seguimiento = {}
    for raro in sorted(set(seguimiento) - set(MOMENTOS)):
        motivos.append(f"declara un reporte '{raro}' que no existe")
    datos_de_reportes = {}
    for momento in MOMENTOS:
        declarado = seguimiento.get(momento) or {}
        if not isinstance(declarado, dict):
            motivos.append(f"el reporte de {momento} no se entiende")
            continue
        #  LOS DATOS PROPIOS DE UN REPORTE YA NO TRABAN EL EDITOR (03/12/2026).
        #  Antes eran motivo de «no se edita acá», y eso dejo a la plantilla de
        #  instalacion de Rapilink sin poder recibir el «Mostrar solo si…»: su
        #  bloqueo tiene «Por que no se puede seguir» en botones, que puso
        #  `motivos_del_bloqueo`. El editor no los edita: los CONSERVA, y no
        #  porque el navegador los devuelva sino porque `publicar` los copia
        #  de la version vigente (`_conservar_datos_de_reportes`). Aca solo se
        #  listan, para que quien edita sepa que estan.
        campos_propios = declarado.get("campos")
        if campos_propios:
            if not isinstance(campos_propios, list):
                motivos.append(f"los datos del reporte de {momento} no se entienden")
            else:
                datos_de_reportes[momento] = [
                    str(c.get("titulo") or c.get("id") or "")
                    for c in campos_propios if isinstance(c, dict)]
        lista = declarado.get("evidencias")
        if not isinstance(lista, list):
            lista = MINIMO_EVIDENCIAS.get(momento, [])
        fotos_de_reportes[momento] = [
            {"id": e.get("id"),
             "titulo": e.get("titulo") or e.get("id") or ""}
            for e in lista if isinstance(e, dict)]

    if motivos:
        return None, motivos
    definicion = {"campos": campos, "evidencias": evidencias,
                  "fotos_de_reportes": fotos_de_reportes}
    botones = {p.get("titulo", ""): list(p["botones"])
               for p in esquema.get("pasos") or []
               if isinstance(p, dict) and p.get("botones")}
    if botones:
        definicion["botones_por_paso"] = botones
    #  «Mostrar solo si…» vuelve por donde entro, con el TITULO del dato: sin
    #  esto, abrir la plantilla y guardarla la borraria (el mismo cuidado que
    #  la camara y el rango bueno, arriba).
    titulo_de_campo = {c.get("id"): (c.get("titulo") or c.get("etiqueta") or "")
                       for c in esquema.get("campos") or [] if isinstance(c, dict)}
    condiciones = {}
    for p in esquema.get("pasos") or []:
        if not isinstance(p, dict) or not isinstance(p.get("botones_si"), dict):
            continue
        del_paso = {b: {"campo": titulo_de_campo.get(c.get("campo"), ""),
                        "valor": c.get("valor", "")}
                    for b, c in p["botones_si"].items() if isinstance(c, dict)}
        if del_paso:
            condiciones[p.get("titulo", "")] = del_paso
    if condiciones:
        definicion["condiciones_de_botones"] = condiciones
    if esquema.get("duracion_estimada_minutos"):
        definicion["duracion_estimada_minutos"] = esquema["duracion_estimada_minutos"]
    if datos_de_reportes:
        definicion["datos_de_reportes"] = datos_de_reportes

    #  ABRIR Y GUARDAR SIN TOCAR NADA NO PUEDE CAMBIAR NADA  --  03/12/2026.
    #
    #  Las razones de arriba son las que ALGUIEN ANOTO. Lo que nadie anoto
    #  --una clave de mas en un paso, un paso sin datos, un orden distinto--
    #  se perdia al publicar sin aviso: es D7 (CLAUDE.md §13). Este control no
    #  depende de haberlo previsto: rearma la plantilla con el editor y la
    #  compara con la publicada, leida como la leen la app y el validador. Si
    #  difieren, no se ofrece editar, y se dice DONDE.
    #
    #  Una plantilla vacia no se compara: es la que usa `definicion_de_base`
    #  para sacar las fotos por defecto, y `componer` la rechaza por vacia.
    if esquema.get("campos") or esquema.get("evidencias"):
        try:
            rearmada = _conservar_datos_de_reportes(componer(definicion), esquema)
        except ErrorPlantilla as e:
            return None, [f"el editor no la puede volver a armar: {e.mensaje}"]
        diferencias = _diferencias(_para_comparar(esquema), _para_comparar(rearmada))
        if diferencias:
            return None, ["abrir y guardar sin tocar nada cambiaria: "
                          + "; ".join(diferencias)]
    return definicion, []


def _conservar_datos_de_reportes(nuevo: dict, previo: dict | None) -> dict:
    """Copia a `nuevo` los datos propios de cada reporte que tenia `previo`.

    El editor no los maneja ni los recibe: viajan de version en version por
    aca, del lado del servidor. Asi el navegador no puede escribir el
    formulario de un reporte, que hasta hoy solo cambiaba un comando.
    """
    seguimiento_previo = (previo or {}).get("seguimiento")
    if not isinstance(seguimiento_previo, dict):
        return nuevo
    for momento, declarado in seguimiento_previo.items():
        if not isinstance(declarado, dict):
            continue
        campos = declarado.get("campos")
        if not campos:
            continue
        seguimiento = nuevo.setdefault("seguimiento", {})
        seguimiento.setdefault(momento, {})["campos"] = copy.deepcopy(campos)
    return nuevo


def _para_comparar(esquema: dict) -> dict:
    """El esquema como lo LEEN la app y el validador, sin lo que da igual.

    Da igual: el id de un paso (cada dato lo nombra por titulo al leerlo),
    `obligatorio` repetido en `reglas.required` (el validador toma
    cualquiera de los dos), las `opciones` repetidas en `reglas.options`
    (`permitir_otro` escribe las dos), el tipo «foto» sin escribir, y las
    fotos de un reporte sin declarar, que valen las de por defecto.
    """
    from campo.services.seguimiento_campo import MINIMO_EVIDENCIAS, MOMENTOS
    e = copy.deepcopy(esquema if isinstance(esquema, dict) else {})
    titulo_de = {p.get("id"): str(p.get("titulo") or "").strip().lower()
                 for p in e.get("pasos") or [] if isinstance(p, dict)}
    pasos = []
    for p in e.get("pasos") or []:
        if isinstance(p, dict):
            p = dict(p)
            p.pop("id", None)
            #  `botones_si` nombra al dato por id, y el id de un dato SI se
            #  conserva; queda tal cual.
        pasos.append(p)
    e["pasos"] = pasos
    #  Sin la clave es lo mismo que la lista vacia: nadie distingue.
    e["campos"] = e.get("campos") or []
    e["evidencias"] = e.get("evidencias") or []
    for c in e.get("campos") or []:
        if not isinstance(c, dict):
            continue
        if "paso" in c:
            c["paso"] = titulo_de.get(c["paso"], c["paso"])
        reglas = c.setdefault("reglas", {}) if isinstance(c.get("reglas", {}), dict) else {}
        obligatorio = bool(c.pop("obligatorio", False))
        reglas["required"] = bool(reglas.get("required")) or obligatorio
        if "opciones" in c and "options" in reglas and c["opciones"] == reglas["options"]:
            c.pop("opciones")
    for ev in e.get("evidencias") or []:
        if not isinstance(ev, dict):
            continue
        if "paso" in ev:
            ev["paso"] = titulo_de.get(ev["paso"], ev["paso"])
        ev.setdefault("tipo", "foto")
        ev["obligatorio"] = bool(ev.get("obligatorio", False))
    seguimiento = e.get("seguimiento") if isinstance(e.get("seguimiento"), dict) else {}
    normal = {}
    for momento in MOMENTOS:
        declarado = dict(seguimiento.get(momento) or {})
        if not isinstance(declarado.get("evidencias"), list):
            declarado["evidencias"] = list(MINIMO_EVIDENCIAS.get(momento, []))
        if not declarado.get("campos"):
            declarado.pop("campos", None)
        normal[momento] = declarado
    for raro in set(seguimiento) - set(MOMENTOS):
        normal[raro] = seguimiento[raro]
    e["seguimiento"] = normal
    return e


def _diferencias(antes, despues, ruta: str = "", tope: int = 3) -> list[str]:
    """Donde difieren dos esquemas, en palabras: «campos › «Serial» › escaneable».

    Hasta `tope`: alcanza para saber que arreglar, y la lista entra en el
    cuadro de la pantalla.
    """
    salida: list[str] = []

    def nombre(x, i):
        if isinstance(x, dict) and (x.get("titulo") or x.get("id")):
            return f"«{x.get('titulo') or x.get('id')}»"
        return str(i + 1)

    def recorrer(a, b, r):
        if len(salida) >= tope or a == b:
            return
        if isinstance(a, dict) and isinstance(b, dict):
            for k in sorted(set(a) | set(b), key=str):
                if k not in b:
                    salida.append(f"{r}{k} (se perderia)")
                elif k not in a:
                    salida.append(f"{r}{k} (aparece)")
                else:
                    recorrer(a[k], b[k], f"{r}{k} › ")
                if len(salida) >= tope:
                    return
        elif isinstance(a, list) and isinstance(b, list):
            if len(a) != len(b):
                salida.append(f"{r.rstrip(' ›')} (eran {len(a)}, quedarian {len(b)})")
                return
            for i, (x, y) in enumerate(zip(a, b)):
                recorrer(x, y, f"{r}{nombre(x, i)} › ")
        else:
            salida.append(r.rstrip(" ›") or "la plantilla")

    recorrer(antes, despues, ruta)
    return salida


def definicion_de_base(base: dict) -> dict:
    """Copia de la definicion de una plantilla del catalogo, lista para editar."""
    d = json.loads(json.dumps(base["definicion"]))
    #  Con las fotos de los reportes ya puestas, las mismas que tendria sin
    #  declararlas: quien adopta ve lo que la app va a pedir.
    if "fotos_de_reportes" not in d:
        d["fotos_de_reportes"] = leer_definicion({})[0]["fotos_de_reportes"]
    return d


# ---------------------------------------------------------------------------
#  Escribir
# ---------------------------------------------------------------------------

def _hash(esquema: dict) -> str:
    #  El mismo que sella `WorkTypeVersion.save()`, para comparar sin escribir.
    return hashlib.sha256(json.dumps(esquema, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def ultima_publicada(tipo: WorkType) -> WorkTypeVersion | None:
    return (tipo.versions.filter(estado=WorkTypeVersion.PUBLICADA)
            .order_by("-version").first())


def _labor(labor, org) -> str:
    from campo.labores import labor_valida
    labor = (labor or "").strip()
    if labor and not labor_valida(org, labor):
        raise ErrorPlantilla("LABOR_INVALIDA", f"'{labor}' no es una labor.")
    return labor


# =============================================================================
#  ASUNTOS Y PLAZO  --  19/10/2026
# =============================================================================
#  Lo que Despacho necesita para llenar el formulario solo. Ver el comentario
#  de los campos en 'campo/models.py::WorkType'.

#: Cuantos asuntos puede atender una plantilla. Mas que esto no es una lista de
#: asuntos, es haber pegado otra cosa.
MAX_ASUNTOS = 40
#: El plazo mas largo que se acepta. Un trabajo a mas de dos meses no se
#: despacha: se agenda aparte.
MAX_PLAZO_DIAS = 60


def normalizar_asunto(texto) -> str:
    """El asunto sin mayusculas, tildes ni espacios de mas: «Cambio De
    Domicilio» y «cambio de  domicilio» son el mismo."""
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFKD", str(texto or ""))
        if not unicodedata.combining(c))
    return " ".join(sin_tildes.lower().split())


def _asuntos(valor, tipo: WorkType) -> list[str]:
    """La lista de asuntos, limpia. Acepta una lista o un texto, uno por linea.

    Dos plantillas de la misma empresa NO comparten asunto: Despacho no podria
    saber cual proponer, y elegir una por un orden que nadie ve es adivinar.
    """
    if isinstance(valor, str):
        valor = valor.splitlines()
    if not isinstance(valor, (list, tuple)):
        raise ErrorPlantilla("ASUNTOS_INVALIDOS",
                             "Los asuntos van uno por linea.")
    limpios, vistos = [], set()
    for a in valor:
        t = _texto(a, "un asunto", obligatorio=False)
        clave = normalizar_asunto(t)
        if not clave or clave in vistos:
            continue
        vistos.add(clave)
        limpios.append(t)
    if len(limpios) > MAX_ASUNTOS:
        raise ErrorPlantilla("ASUNTOS_DEMASIADOS",
                             f"Pasan de {MAX_ASUNTOS} asuntos.")
    otros = (WorkType.objects.filter(org_id=tipo.org_id)
             .exclude(pk=tipo.pk).only("nombre", "asuntos"))
    for otro in otros:
        repetidos = vistos & {normalizar_asunto(x) for x in (otro.asuntos or [])}
        if repetidos:
            raise ErrorPlantilla(
                "ASUNTO_REPETIDO",
                f"«{sorted(repetidos)[0]}» ya lo atiende la plantilla "
                f"«{otro.nombre}». Un asunto va en una sola.")
    return limpios


def _plazo(valor) -> int | None:
    if valor in (None, ""):
        return None
    try:
        n = int(valor)
    except (TypeError, ValueError):
        raise ErrorPlantilla("PLAZO_INVALIDO", "El plazo va en dias, un numero.")
    if n < 0 or n > MAX_PLAZO_DIAS:
        raise ErrorPlantilla("PLAZO_INVALIDO",
                             f"El plazo va de 0 a {MAX_PLAZO_DIAS} dias.")
    return n


def plantilla_para_asunto(versiones, asunto):
    """De las plantillas que Despacho ofrece, la que atiende este asunto.
    None si ninguna lo declara. Se usa SOLO desde `plantilla_del_caso`.

    EL ASUNTO SE CORTA COMO LO GUARDA WISPHUB, «Asunto - Cliente»
    (26/10/2026): con el nombre entero, un caso que trae al cliente no
    coincidia con ninguna plantilla (lo anoto la sesion de H-21). Se corta con
    `campo.niveles.asunto_del_ticket`, la regla con la que H-21 cuenta los
    asuntos. La misma regla, no la misma lista: H-21 corta contra las
    plantillas activas y esto contra las que Despacho ofrece (publicadas).
    """
    from campo.niveles import asunto_del_ticket

    por_asunto: dict = {}
    for v in versiones:
        for x in (v.work_type.asuntos or []):
            clave = normalizar_asunto(x)
            if clave:
                por_asunto.setdefault(clave, v)
    clave, _ = asunto_del_ticket(asunto, {c: c for c in por_asunto})
    return por_asunto.get(clave) if clave else None


def plantillas_que_se_ofrecen(org) -> list:
    """Las plantillas que Despacho ofrece: publicadas, de tipos activos, y UNA
    por tipo -- la version publicada mas alta.

    Ofrecer todas las versiones publicadas de un mismo tipo obligaria a quien
    despacha a elegir entre dos cosas que para el son la misma, y la vieja solo
    sirve para auditar lo ya despachado. Vive aca y no en la vista desde el
    21/10/2026: la usa tambien el Supervisor, que no importa vistas.
    """
    qs = (
        WorkTypeVersion.objects
        .filter(work_type__org=org, work_type__activo=True,
                estado=WorkTypeVersion.PUBLICADA)
        .select_related("work_type")
        .order_by("work_type__codigo", "-version")
    )
    vistas, salida = set(), []
    for v in qs:
        if v.work_type_id in vistas:
            continue
        vistas.add(v.work_type_id)
        salida.append(v)
    return salida


# =============================================================================
#  LA PLANTILLA DE UN CASO  --  21/10/2026
# =============================================================================
#  UNA sola regla, en codigo, para Despacho y para el Supervisor cuando cree la
#  orden solo (ficha labores-propias-por-empresa, D9-D10; ficha
#  supervisor-arma-la-jornada, Fase 2). Hasta hoy Despacho decidia en dos
#  lugares: el backend por el asunto y la pantalla por la labor. Dos reglas que
#  pueden contestar distinto no son una regla.
#
#  EL ORDEN ES EL DE D3 (medido > asunto > grupo):
#
#    1  el asunto del ticket lo atiende una plantilla  -> esa, salvo que la
#       labor del caso este MEDIDA (cliente nuevo, corte de red) y sea otra:
#       lo medido no lo pisa un texto
#    2  si no, la labor del caso tiene UNA sola plantilla -> esa
#    3  si no hay una sola respuesta -> ninguna, con el motivo. Elegir una por
#       un orden que nadie ve es adivinar, y el Supervisor no despacha a
#       adivinanzas
#
#  Los motivos son codigos cerrados para el log (sin texto del ticket) y una
#  frase para la pantalla.

SIN_LABOR = "SIN_LABOR"
LABOR_SIN_PLANTILLA = "LABOR_SIN_PLANTILLA"
VARIAS_SIN_ASUNTO = "VARIAS_SIN_ASUNTO"


def plantilla_del_caso(org, *, labor: str = "", asunto: str = "",
                       labor_medida: bool = False, ofrecidas=None) -> dict:
    """Con que plantilla sale un caso.

    Devuelve {"version", "por", "motivo", "detalle"}: `version` es la
    WorkTypeVersion o None; `por` es "asunto" o "labor" (como se eligio);
    `motivo` el codigo de por que no hay ninguna; `detalle` la frase.

    `ofrecidas` deja pasar la lista ya leida: el Supervisor decide muchos casos
    por vuelta y no tiene por que leerla una vez por caso.
    """
    from campo.labores import nombres_de_labor

    ofrecidas = plantillas_que_se_ofrecen(org) if ofrecidas is None else ofrecidas
    labor = (labor or "").strip()

    por_asunto = plantilla_para_asunto(ofrecidas, asunto)
    if por_asunto is not None and not (
            labor_medida and labor and por_asunto.work_type.labor != labor):
        return {"version": por_asunto, "por": "asunto", "motivo": "",
                "detalle": ""}

    if not labor:
        return {"version": None, "por": "", "motivo": SIN_LABOR,
                "detalle": "El Supervisor no sabe la labor de este caso y "
                           "ninguna plantilla tiene su asunto."}

    de_la_labor = [v for v in ofrecidas if v.work_type.labor == labor]
    nombre = nombres_de_labor(org).get(labor, labor)
    if len(de_la_labor) == 1:
        return {"version": de_la_labor[0], "por": "labor", "motivo": "",
                "detalle": ""}
    if not de_la_labor:
        return {"version": None, "por": "", "motivo": LABOR_SIN_PLANTILLA,
                "detalle": f"La labor «{nombre}» no tiene ninguna plantilla "
                           "activa."}
    return {"version": None, "por": "", "motivo": VARIAS_SIN_ASUNTO,
            "detalle": f"La labor «{nombre}» tiene {len(de_la_labor)} "
                       "plantillas y ninguna tiene este asunto: cargalo en la "
                       "que corresponda, en Plantillas."}


def _sin_labor_sin_asuntos(labor: str, asuntos: list) -> None:
    """D7 de labores propias (20/10/2026): una plantilla sin labor no tiene
    asuntos. Sin labor la orden no le llega a ninguna cuadrilla, y un asunto
    que la elige mandaria trabajo a un lugar que no reparte."""
    if asuntos and not labor:
        raise ErrorPlantilla(
            "ASUNTOS_SIN_LABOR",
            "Elegi la labor antes de ponerle asuntos: sin labor, la orden no "
            "le llega a ninguna cuadrilla.")


def crear(org, *, base: str = "", nombre: str = "", labor: str = "",
          definicion: dict | None = None, asuntos=None,
          plazo_dias=None) -> tuple[WorkType, WorkTypeVersion]:
    """Una plantilla nueva para la empresa, desde el catalogo o desde cero.

    Desde el catalogo toma su codigo: dos empresas pueden adoptar la misma
    base sin pisarse, porque el codigo es unico POR EMPRESA.

    CON SUS ASUNTOS Y SU PLAZO DESDE EL ALTA (21/10/2026), pedido del usuario:
    «un boton que permita crear y editar las plantillas y agregar los asuntos
    de esa plantilla». Hasta hoy se creaba sin asuntos y habia que abrirla y
    publicarla para cargarlos. Se validan DENTRO de la transaccion: un asunto
    que ya es de otra plantilla no deja una plantilla creada a medias.
    """
    if base:
        b = base_por_codigo(base)
        if b is None:
            raise ErrorPlantilla("BASE_INEXISTENTE", "Esa plantilla de partida no existe.")
        codigo = b["codigo"]
        nombre = _texto(nombre or b["nombre"], "el nombre")
        labor = _labor(labor or b["labor"], org)
        definicion = definicion or definicion_de_base(b)
    else:
        nombre = _texto(nombre, "el nombre")
        codigo = _slug(nombre)
        labor = _labor(labor, org)
        if definicion is None:
            raise ErrorPlantilla("PLANTILLA_VACIA",
                                 "La plantilla no pide ningun dato ni foto.")

    esquema = componer(definicion)
    with transaction.atomic():
        if WorkType.objects.filter(org=org, codigo=codigo).exists():
            raise ErrorPlantilla(
                "YA_EXISTE",
                f"La empresa ya tiene una plantilla con el codigo '{codigo}'. "
                "Editala en vez de crear otra.")
        tipo = WorkType.objects.create(org=org, codigo=codigo, nombre=nombre,
                                       labor=labor, activo=True)
        if asuntos is not None or plazo_dias not in (None, ""):
            tipo.asuntos = _asuntos(asuntos or [], tipo)
            _sin_labor_sin_asuntos(tipo.labor, tipo.asuntos)
            tipo.plazo_dias = _plazo(plazo_dias)
            tipo.save(update_fields=["asuntos", "plazo_dias"])
        version = WorkTypeVersion.objects.create(
            work_type=tipo, version=1, schema_version=1,
            estado=WorkTypeVersion.PUBLICADA, esquema=esquema)
    return tipo, version


def publicar(tipo: WorkType, definicion: dict, *, nombre: str | None = None,
             labor: str | None = None, asuntos=None,
             plazo_dias=None, con_plazo: bool = False
             ) -> tuple[WorkTypeVersion, bool]:
    """Publica una version NUEVA. Devuelve `(version, cambio)`.

    Si el esquema no cambio no se crea otra version: «v7» igual a «v6» solo
    ensuciaria la historia y haria creer que algo cambio. El nombre y la labor
    son del TIPO, no de la version, asi que se guardan aunque el formulario sea
    el mismo.
    """
    esquema = componer(definicion)
    with transaction.atomic():
        #  Dos personas publicando a la vez se pelearian el mismo numero de
        #  version; el unique lo frenaria con un 500. El bloqueo las ordena.
        tipo = WorkType.objects.select_for_update().get(pk=tipo.pk)
        campos = []
        if nombre is not None:
            tipo.nombre = _texto(nombre, "el nombre")
            campos.append("nombre")
        if labor is not None:
            tipo.labor = _labor(labor, tipo.org_id)
            campos.append("labor")
        #  Asuntos y plazo, del TIPO como la labor (19/10/2026). Viajan solo si
        #  vienen: 'con_plazo' distingue "no lo mande" de "lo borro" (None).
        if asuntos is not None:
            tipo.asuntos = _asuntos(asuntos, tipo)
            campos.append("asuntos")
        if con_plazo:
            tipo.plazo_dias = _plazo(plazo_dias)
            campos.append("plazo_dias")
        if "asuntos" in campos or "labor" in campos:
            _sin_labor_sin_asuntos(tipo.labor, tipo.asuntos)
        if campos:
            tipo.save(update_fields=campos)

        actual = ultima_publicada(tipo)
        #  Los datos propios de cada reporte pasan de la version vigente a la
        #  nueva: el editor no los recibe, asi que no los puede borrar.
        esquema = _conservar_datos_de_reportes(esquema, actual.esquema if actual else None)
        #  «Igual» tambien cuando solo cambia lo que da igual (el id de un
        #  paso de una plantilla armada a mano): abrirla y guardarla sin tocar
        #  nada no saca una version nueva.
        if actual is not None and (
                actual.schema_hash == _hash(esquema)
                or _para_comparar(actual.esquema) == _para_comparar(esquema)):
            return actual, False

        siguiente = (tipo.versions.order_by("-version")
                     .values_list("version", flat=True).first() or 0) + 1
        #  Sin `publicada_en`: `save()` sella la fecha Y el hash solo cuando
        #  viene vacia. Pasarla dejaria la version sin hash, y la comparacion
        #  de arriba no volveria a reconocer un «sin cambios».
        version = WorkTypeVersion.objects.create(
            work_type=tipo, version=siguiente, schema_version=1,
            estado=WorkTypeVersion.PUBLICADA, esquema=esquema)
    return version, True
