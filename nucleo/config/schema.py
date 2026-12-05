# -*- coding: utf-8 -*-
"""
================================================================================
 VALIDACION DE tenant.config.yaml
 Entregable 2 de 9. Agosto 2026.
================================================================================

Por que existe este archivo
---------------------------
La restriccion arquitectonica dice que dar de alta un ISP nuevo es escribir un
YAML, sin tocar codigo. Eso convierte al YAML en la superficie donde ocurren
los errores: un rol mal escrito, un filtro que la API no soporta, una clave
pegada por descuido. Sin validacion, esos errores se descubren en produccion
con un cliente adelante.

Este modulo los caza al cargar, no al ejecutar.

Las tres validaciones que no son de tipos
-----------------------------------------
1. NINGUN SECRETO. Los campos '*_ref' deben ser NOMBRES de variable de entorno
   o de Vault, no valores. Ademas se barre el archivo entero buscando cosas con
   pinta de credencial.

2. FILTROS VERIFICADOS vs IGNORADOS. La API de WispHub ignora filtros en
   SILENCIO: pides ?zona=3 y te devuelve los 7.272 clientes como si fuera la
   respuesta filtrada. No da error. Por eso el catalogo separa los que pasaron
   la prueba del valor imposible de los que se sabe que la API ignora, y este
   modulo verifica que un filtro no este en las dos listas y que no se pueda
   agrupar por algo que no esta verificado.

   Un filtro ignorado no se "intenta igual": se rechaza con el motivo. Un total
   preciso que responde otra pregunta es peor que un error.

3. COHERENCIA DE ROLES. Una herramienta no puede permitir un rol que no existe,
   y un rol no puede declarar campos de una herramienta que no puede usar.

Uso
---
    from nucleo.config import cargar_config
    cfg = cargar_config("tenants/<slug>.config.yaml")

    # o por linea de comandos, para validar todos los tenants:
    py -3.13 nucleo/config/schema.py
================================================================================
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Any, ClassVar, Literal

import yaml
from pydantic import (BaseModel, ConfigDict, Field, PrivateAttr, ValidationError,
                      field_validator, model_validator)


# =============================================================================
#  DETECCION DE SECRETOS
# =============================================================================
# Un '*_ref' es el NOMBRE de donde vive el secreto, nunca el secreto.
RE_NOMBRE_REF = re.compile(r"^[A-Z][A-Z0-9_]{2,}$")

# Heuristicas de credencial pegada por error. No pretenden ser exhaustivas:
# atrapan el descuido tipico, que es copiar la clave en vez de su nombre.
PATRONES_SECRETO = [
    (re.compile(r"^sk-[A-Za-z0-9_\-]{16,}$"), "clave estilo OpenAI"),
    (re.compile(r"^ey[A-Za-z0-9_\-]{20,}\."), "JSON Web Token"),
    (re.compile(r"^[A-Za-z0-9+/]{40,}={0,2}$"), "cadena base64 larga"),
    (re.compile(r"^[a-f0-9]{32,}$", re.I), "hash o clave hexadecimal"),
]


def _sin_tildes(texto: str) -> str:
    """Minusculas y sin tildes, para comparar texto que escribio una persona.
    'Television' y 'TELEVISIÓN' tienen que dar lo mismo -- ver
    Precondicion.contiene."""
    normal = unicodedata.normalize("NFD", texto.lower())
    return "".join(c for c in normal if unicodedata.category(c) != "Mn")


def _parece_secreto(valor: str) -> str | None:
    for patron, descripcion in PATRONES_SECRETO:
        if patron.match(valor):
            return descripcion
    return None


class Base(BaseModel):
    # Campo desconocido = error. Si alguien escribe 'tono_respuesta' en vez de
    # 'tono', tiene que enterarse al cargar y no cuando el asistente conteste
    # con el tono por defecto sin avisar a nadie.
    model_config = ConfigDict(extra="forbid")


# =============================================================================
#  IDENTIDAD Y PRESENTACION
# =============================================================================

class Identidad(Base):
    slug: Annotated[str, Field(pattern=r"^[a-z][a-z0-9\-]{1,30}$")]
    nombre_legal: str
    nombre_comercial: str | None = None
    sector: str = "isp"
    zona_horaria: str = "America/Bogota"
    idioma: str = "es"
    # Que servicios ofrece la empresa y sus planes en general (ej. "internet
    # solo, o combo internet+TV") -- se inyecta SIEMPRE en el prompt de
    # cualquier rol (nucleo/recuperacion/prompt.py), a diferencia del corpus
    # (RAG, se recupera solo si la pregunta matchea). Existe porque un
    # cliente pregunto por TV y el agente, sin saber que la empresa SI la
    # vende en combo, no supo si inventar o negar el servicio -- esto le da
    # el contexto de base que necesita para no adivinar ninguna de las dos.
    descripcion: str = Field(default="", max_length=2000)


class Marca(Base):
    logo_url: str | None = None
    color_primario: str | None = None
    firma_mensajes: str | None = None


class Persona(Base):
    """
    Como se presenta y como escribe el asistente. Es lo unico de la
    configuracion que el cliente edita sin que cambie QUE puede ver nadie:
    'instrucciones_adicionales' entra al prompt, y el prompt es guia, no
    garantia -- el filtro de campos y la confirmacion de acciones sensibles
    viven en codigo y no se pueden aflojar desde aca (PRD 7.4).
    """
    nombre_asistente: str = Field(min_length=1, max_length=60)
    tono: Literal["formal", "cercano", "tecnico"] = "cercano"
    longitud_respuesta: Literal["breve", "media", "extensa"] = "breve"
    # El tope existe porque este texto viaja en CADA turno, delante de la
    # pregunta. Sin limite, un pegado largo desde una pantalla de edicion se
    # come el contexto del modelo y degrada las respuestas sin dar ningun
    # error: se nota como "el asistente empeoro", que es lo que nadie sabe
    # diagnosticar. 2.000 caracteres son ~10x lo que usa un tenant real.
    instrucciones_adicionales: str = Field(default="", max_length=2000)
    # Tratamiento al que se NORMALIZA el texto que sale hacia el cliente, ya
    # redactado (nucleo/modelo/tuteo.py). Vacio = no se toca nada.
    #
    # No es lo mismo que pedirselo al modelo por 'instrucciones_adicionales':
    # eso es guia y se desobedece. Esto corre despues, sobre el texto final.
    # Se agrego el 15/08/2026 despues de cuatro intentos de resolverlo por
    # prompt, con todas las fuentes de contexto ya medidas en cero formas de
    # voseo y el modelo produciendolo igual, de forma intermitente.
    #
    # Es configuracion y no una constante del motor porque el tratamiento
    # varia por empresa: un ISP rioplatense va a querer justo lo contrario.
    normalizar_tratamiento: str | None = None

    @field_validator("normalizar_tratamiento")
    @classmethod
    def _tratamiento_implementado(cls, v):
        # Rechaza cualquier valor sin normalizador real detras: un tenant que
        # declara 'usted' y no obtiene nada es peor que un error al cargar,
        # porque se descubre en produccion leyendo una conversacion.
        from nucleo.modelo.tuteo import NORMALIZADORES
        if v not in (None, "") and v not in NORMALIZADORES:
            raise ValueError(
                f"'{v}' no tiene normalizador implementado. Disponibles: "
                f"{', '.join(sorted(NORMALIZADORES))} (ver nucleo/modelo/tuteo.py)")
        return v or None


class TerminoGlosario(Base):
    """
    Normaliza el vocabulario del sector para la expansion de consulta.

    Sirve para que "no le llega internet" recupere fragmentos que hablan de
    "perdida de senal optica". Sin esto, el usuario y el manual usan idiomas
    distintos y la busqueda no cruza.
    """
    termino_canonico: str
    sinonimos: list[str] = Field(min_length=1)


# =============================================================================
#  ROLES  -  lista blanca, nunca lista negra
# =============================================================================

class Rol(Base):
    """
    Que puede hacer y VER un rol.

    'campos_permitidos' es lista BLANCA por herramienta: un campo sin entrada
    explicita no se entrega. Es deliberado y no es lo mismo que enumerar los
    prohibidos: el registro de cliente de WispHub trae 54 campos, entre ellos
    cuatro de contrasena y las coordenadas GPS del domicilio. Con lista negra,
    un campo nuevo que agregue el proveedor queda expuesto por defecto; con
    lista blanca, queda bloqueado por defecto.
    """
    descripcion: str = ""
    puede_consultar: list[str] = Field(default_factory=list)
    campos_permitidos: dict[str, list[str]] = Field(default_factory=dict)
    # Documental y de defensa en profundidad. NO sustituye a la lista blanca:
    # lo que protege de verdad es 'campos_permitidos'.
    nunca_revelar: list[str] = Field(default_factory=list)
    # A quien le habla este rol. Cambia el prompt de raiz: un colaborador
    # habla de "el cliente" en tercera persona y no requiere verificar
    # identidad (ya esta autorizado por trabajar ahi); un cliente_final habla
    # en segunda persona de SU PROPIO servicio y es un desconocido hasta que
    # se verifique (nucleo/seguridad/verificacion.py). No es un 'if' por rol
    # en el motor: es este campo el que decide.
    orientado_a: Literal["colaborador", "cliente_final"] = "colaborador"
    # Solo tiene efecto con orientado_a='cliente_final'. Por defecto True:
    # preserva el comportamiento de siempre (todo cliente_final es un
    # desconocido hasta que se verifica). False es para un cliente_final
    # que TODAVIA NO ES CLIENTE -- ej. un prospecto pidiendo contratar un
    # servicio nuevo -- donde no hay nada que verificar contra WispHub: no
    # esta en esa base de datos y nunca lo va a estar hasta que se de de
    # alta. Agregado 19/08/2026 porque el bloque "VERIFICACION PRIMERO,
    # SIEMPRE" (nucleo/recuperacion/prompt.py) era incondicional para
    # cualquier cliente_final -- un rol de ventas para prospectos quedaba
    # atrapado pidiendo una cedula que no tiene sentido pedir.
    exige_verificacion: bool = True
    # Los motivos de escalada que tienen sentido PARA ESTE ROL. Vacio = todos
    # los del tenant, que es como venia funcionando.
    #
    # El evaluador ve el mismo menu de motivos en cada turno, sin importar
    # quien esta hablando, y elige uno en cuanto la conversacion se le parece.
    # En un rol de ventas eso significa que puede escalar por "no tengo datos
    # para diagnosticar" -- un motivo de soporte tecnico que ahi no significa
    # nada. Y como la escalada REEMPLAZA la respuesta (ver api.py), el cliente
    # pierde lo que el asistente ya habia resuelto.
    #
    # Paso el 28/08/2026: un prospecto escribio "hola / quiero instalar /
    # barrio centro", la consulta de planes corrio bien y encontro cobertura,
    # y el cliente termino leyendo "entiendo tu molestia" en vez de sus planes.
    #
    # Mismo criterio que 'forzado.motivos_por_hecho', un eje distinto: los
    # motivos siguen siendo vocabulario del tenant, lo que cambia es quien los
    # puede elegir.
    motivos_escalada: list[str] = Field(default_factory=list)
    # Solo tiene efecto con exige_verificacion=False. Distingue POR QUE este
    # rol no verifica, algo que 'exige_verificacion' por si solo no alcanza
    # a decir: 'ventas' no verifica porque su interlocutor tipicamente NO ES
    # cliente todavia; un ROUTER puro (agregado 19/08/2026) no verifica
    # porque esa responsabilidad se movio al especialista al que deriva --
    # el suyo SI suele ser cliente, solo que la identidad se confirma
    # rio abajo, no aca. Cambia unicamente el texto del prompt (que le
    # explica al modelo POR QUE no le pide cedula); el gate de ejecucion
    # ya funciona igual con solo 'exige_verificacion=False' en los dos
    # casos.
    deriva_verificacion: bool = False
    # Solo organizativas -- para mostrar el agente ordenado en un diagrama
    # (que area, que cargo). NO cambian que puede hacer o ver el rol; eso lo
    # sigue decidiendo unicamente 'puede_consultar'/'campos_permitidos'.
    area: str | None = None
    cargo: str | None = None
    # QUE TEMAS ATIENDE, en palabras del cliente ("saldo, facturas, fechas de
    # corte"). Lo lee el ROUTER para decidir a quien derivar: se arma su tabla
    # de enrutamiento juntando el 'atiende' de cada destino
    # (nucleo/recuperacion/prompt.py), en vez de tenerlo escrito a mano en su
    # prompt. Asi, conectar un agente nuevo al router es completar este campo
    # desde la pantalla -- no editar el texto de otro agente.
    #
    # Vacio = el router no sabe cuando mandarle nada, aunque este declarado
    # como destino. Es lo que hace que la pantalla pueda avisar "este agente
    # esta conectado pero nunca le va a llegar una conversacion".
    atiende: str = Field(default="", max_length=400)
    # COMO SE LLAMA Y QUE HACE, PARA UNA PERSONA  --  13/11/2026.
    # La clave del rol ('soporte_tecnico_cliente') es un identificador: la
    # pantalla de Agentes la mostraba capitalizada ("Soporte_tecnico_cliente")
    # y la descripcion que tenia a mano era el primer parrafo del PROMPT, que
    # le habla al modelo ("TODAVIA NO es cliente -- ...") y no a quien revisa.
    # Solo de presentacion: no entran al prompt ni cambian que puede hacer o
    # ver el rol. Vacios = la pantalla cae a la clave y al cargo, como antes.
    nombre_visible: str = Field(default="", max_length=60)
    resumen: str = Field(default="", max_length=280)
    # EN PAUSA  --  13/11/2026. Un agente en pausa NO llama al modelo: el turno
    # que le toca contesta un aviso fijo y deja la conversacion marcada para
    # una persona (nucleo/canales/api.py, mismo camino que el tope de gasto).
    # Existe para frenar a UN agente que se esta portando mal sin borrarlo
    # --borrar no tiene vuelta atras y se lleva su prompt y sus permisos-- y
    # sin detener la autonomia de toda la empresa. Por defecto False: ninguna
    # config existente cambia de comportamiento.
    pausado: bool = False

    @model_validator(mode="after")
    def _coherencia(self) -> "Rol":
        if self.exige_verificacion and self.deriva_verificacion:
            raise ValueError(
                f"rol '{self.area or self.cargo or ''}': 'deriva_verificacion' "
                f"solo tiene sentido junto con exige_verificacion=False -- "
                f"con exige_verificacion=True el rol verifica el mismo, no "
                f"tiene a quien delegarselo.")
        return self


# =============================================================================
#  SEGURIDAD
# =============================================================================

class Seguridad(Base):
    """
    Reglas duras. Se inyectan en el prompt Y se validan en codigo (§8).

    El sistema queda expuesto a usuarios finales por WhatsApp, asi que hay que
    asumir intentos de inyeccion de prompt. La seguridad real esta en la
    validacion de permisos en codigo y en el alcance limitado de cada
    herramienta; las reglas del prompt son una capa adicional, nunca la unica.
    """
    reglas_absolutas: list[str] = Field(default_factory=list)
    # Nivel de verificacion exigido por recurso (ver 'autenticacion').
    #   0 = ninguno   1 = posesion del canal   2 = reto adicional   3 = humano
    requiere_verificacion: dict[str, Literal[0, 1, 2, 3]] = Field(default_factory=dict)


class Autenticacion(Base):
    """
    Como se identifica a quien escribe.

    Medido en la base de Rapilink (600 clientes): 98.7% tienen al menos un
    movil registrado, 50% tienen dos, y solo el 0.4% de los numeros apunta a
    mas de un cliente. Por eso el numero del canal sirve como factor de
    POSESION.

    La cedula NO sirve para autenticar: identifica pero no autentica, porque es
    publica — esta en la factura, el contrato y el documento. Cualquiera que
    conozca la cedula de un vecino podria pedir su saldo.
    """
    campo_identidad: str = "telefono"
    # El campo 'telefono' de WispHub guarda varios numeros en uno solo en el
    # 55% de los casos ("3001234567, 3109876543"). Hay que extraerlos todos:
    # leerlo como valor unico baja la cobertura de 98.7% a 43%.
    patron_extraccion: str = r"(?<!\d)3\d{9}(?!\d)"
    # Lo que se le antepone a cada movil extraido para llegar a la forma de
    # WhatsApp (30/10/2026): los avisos proactivos le escriben a quien no esta
    # chateando, y su numero sale del ISP sin indicativo. SIN DEFAULT: es del
    # pais de la empresa, y sin el no se adivina -- el aviso no sale. Ver
    # nucleo/seguimiento/destino.py.
    indicativo_pais: Annotated[str, Field(pattern=r"^\d{1,4}$")] | None = None
    # Cuando el numero no coincide (celular nuevo). Ninguno debe ser publico.
    retos_nivel_2: list[str] = Field(default_factory=list)
    # Un numero que apunta a varios clientes no es fallo de autenticacion:
    # es que hay que preguntar cual servicio.
    desambiguar_si_multiple: bool = True
    ofrecer_actualizar_numero: bool = True


# =============================================================================
#  CORPUS  (ingesta y RAG)
# =============================================================================

class TipoDocumento(Base):
    tipo: str
    estrategia_chunking: Literal["por_seccion", "por_parrafo", "fijo"] = "por_seccion"
    # Una tabla partida a la mitad pierde todo su sentido: una que mapea
    # servidores a VLAN y segmentos IP es inutil si se corta.
    preservar_tablas: bool = True
    tamano_objetivo_tokens: int = Field(default=500, ge=100, le=2000)
    metadatos_dominio: list[str] = Field(default_factory=list)


class PerfilDocumento(Base):
    """
    Como esta ARMADA la documentacion de esta empresa. No de que trata.

    Cada organizacion maqueta distinto, y no es un detalle cosmetico: define
    donde empieza una seccion y que bloque es contenido. Solo en el corpus de
    referencia conviven tres plantillas — una marca las secciones con estilos
    de Word, otra las mete dentro de tablas de una celda, y una tercera usa
    estilo de titulo para los items de una lista.

    Sin este perfil, el criterio de la primera empresa se aplicaria a los
    documentos de la segunda, y sus procesos se mezclarian en el corpus.
    """
    marcas_callout: list[str] = Field(default_factory=lambda: [
        "⚠", "📝", "❗", "ℹ", "✅", "🔴", "atencion", "nota", "importante",
        "advertencia", "precaucion", "recuerde", "ojo"])
    encabezados_pie: list[str] = Field(default_factory=lambda: [
        "registro de cambio", "aprobacion", "elaborado", "revisado por",
        "aprobado por", "control de cambios"])
    campos_metadatos: list[str] = Field(
        default_factory=lambda: ["codigo", "version", "fecha"])
    # Una tabla de una celda con '1 OBJETIVO' abre seccion.
    titulo_un_nivel_en_tabla: bool = True
    # Sin estilo de titulo, solo cuenta la numeracion multinivel ('1.1'). Es lo
    # que separa un titulo de un paso de lista numerada.
    exigir_multinivel_sin_estilo: bool = True
    max_largo_titulo: int = Field(default=120, ge=20, le=400)
    # 'seccion_vacia' no viene por defecto: en el corpus de referencia dio 26
    # falsos positivos y 0 aciertos. Un detector que grita en falso deja de
    # leerse, y entonces tampoco sirve para los casos en que acierta.
    defectos_a_reportar: list[Literal[
        "numeracion_duplicada", "referencia_rota", "seccion_vacia"]] = Field(
        default_factory=lambda: ["numeracion_duplicada", "referencia_rota"])
    # Deja constancia de las imagenes en el fragmento. No las lee: evita que su
    # contenido desaparezca EN SILENCIO.
    anotar_imagenes: bool = True


class Corpus(Base):
    tipos_documento: list[TipoDocumento] = Field(default_factory=list)
    reportar_defectos: bool = True
    perfil_documento: PerfilDocumento = Field(default_factory=PerfilDocumento)
    # Documentos que NO deben vectorizarse. Patrones tipo glob sobre el nombre
    # del archivo. El caso tipico es un documento con credenciales: si entra al
    # corpus, el asistente puede recuperarlo y mostrarselo a quien pregunte.
    excluir: list[str] = Field(default_factory=list)
    # Versiones superadas. Se cargan igual pero marcadas 'obsoleto', asi que no
    # se recuperan en las busquedas y a la vez queda registro de que existieron.
    # Sin esto, el asistente recupera la version vieja tanto como la vigente y
    # no tiene forma de saber cual manda.
    obsoletos: list[str] = Field(default_factory=list)
    # RESPALDO de 'roles' para los documentos que todavia no declaran la
    # columna en su tabla de metadatos. Patron glob -> lista de roles.
    #
    # Lo que manda siempre es el documento: si el .docx trae 'roles', ese gana
    # y esto ni se mira. La razon de que exista es operativa -- de los 19
    # documentos de Rapilink, 12 tienen tabla de metadatos sin columna de
    # roles y 7 no tienen tabla, asi que hoy una recarga los dejaria a todos
    # sin roles, o sea invisibles para el asistente, hasta rellenarlos a mano
    # en la base.
    #
    # Agregarles la columna a los 19 no es solo un dato: a los 7 sin tabla les
    # cambiaria el codigo y la version (procesar() los deduce del nombre de
    # archivo cuando no hay tabla), y con eso su identidad en el corpus.
    # Cuando la empresa actualice sus plantillas, este respaldo deja de
    # usarse solo, sin tocar codigo.
    roles_por_defecto: dict[str, list[str]] = Field(default_factory=dict)


class RAG(Base):
    modelo_embeddings: str
    # 1024 = bge-m3, y coincide con vector(1024) del esquema SQL.
    # Cambiar esto obliga a re-vectorizar TODO el corpus y a migrar la columna.
    dimensiones: Literal[384, 768, 1024, 1536] = 1024
    top_k: int = Field(default=8, ge=1, le=50)
    umbral_similitud: float = Field(default=0.35, ge=0.0, le=1.0)
    busqueda_hibrida: bool = True
    rrf_k: int = 60
    reranking_activo: bool = False
    expandir_con_glosario: bool = True
    # Si nada supera el umbral NO se llama al modelo: se responde esto y se
    # registra en unanswered_queries. Llamar al modelo sin contexto es pedirle
    # que invente.
    mensaje_sin_resultados: str


# =============================================================================
#  MODELOS
# =============================================================================

class VentanaPico(Base):
    """Un tramo horario en que el proveedor cobra la tarifa alta.

    En UTC y en horas enteras, que es como los publican. Los dias son ISO:
    1 = lunes ... 7 = domingo.

    'desde' puede ser MAYOR que 'hasta' -- una ventana que cruza la medianoche
    (22 a 2). Se contempla porque un proveedor puede definirla asi, no porque
    hoy alguno lo haga.
    """
    dias: list[int] = Field(default_factory=lambda: [1, 2, 3, 4, 5])
    desde_utc: int = Field(default=0, ge=0, le=23)
    hasta_utc: int = Field(default=24, ge=0, le=24)

    def contiene(self, momento) -> bool:
        if momento.isoweekday() not in self.dias:
            return False
        h = momento.hour
        if self.desde_utc <= self.hasta_utc:
            return self.desde_utc <= h < self.hasta_utc
        return h >= self.desde_utc or h < self.hasta_utc     # cruza medianoche


class Tarifa(Base):
    """Cuanto cuesta un modelo, en USD por MILLON de tokens.

    Por millon porque asi lo publican los proveedores: guardar el numero como
    viene evita el error mas aburrido y mas caro de este dominio, que es un
    factor de mil metido al cargarlo.

    'entrada_cache' aparte de 'entrada' porque un token de entrada YA CACHEADO
    cuesta ~30 veces menos que uno nuevo ($0.014 contra $0.44 en
    deepseek-v4-flash) y en este sistema casi todo es cache -- el prompt de
    sistema, el catalogo de herramientas y el historial se repiten turno a
    turno. Medido sobre 30 dias reales: 141.8 millones de tokens costaron
    $7.48; cobrandolos todos como nuevos habrian dado entre $30 y $60.

    Ausente = se cobra todo como entrada nueva. Es el lado conservador:
    sobreestimar avisa antes de tiempo, subestimar deja pasar el tope sin
    frenar.

    HORARIO PICO. Varios proveedores cobran menos fuera de ciertas franjas --
    DeepSeek cobra la mitad, y cambio sus reglas el 23/08/2026. Por eso las
    ventanas son DATO y no codigo: cuando el proveedor las mueva, se corrigen
    desde la interfaz y no con un despliegue.

    SIN VENTANAS DECLARADAS SE COBRA TODO COMO PICO, aunque haya descuento
    cargado. Nunca al reves: suponer que todo cae fuera de pico partiria la
    factura estimada a la mitad y el tope dejaria de frenar cuando debia.
    """
    entrada: float = Field(default=0.0, ge=0)
    entrada_cache: float | None = Field(default=None, ge=0)
    salida: float = Field(default=0.0, ge=0)
    # Cuanto se descuenta FUERA de las ventanas de pico. 0.5 = mitad de precio.
    descuento_fuera_pico: float = Field(default=0.0, ge=0, le=1)
    ventanas_pico: list[VentanaPico] = Field(default_factory=list)

    @model_validator(mode="after")
    def _cache_no_puede_ser_mas_caro(self):
        if self.entrada_cache is not None and self.entrada_cache > self.entrada:
            raise ValueError(
                "el precio de entrada cacheada no puede ser mayor que el de "
                "entrada nueva: el cache existe porque sale mas barato, y al "
                "reves el costo calculado seria mayor que el real")
        return self

    def por_millon(self, momento) -> tuple[float, float, float]:
        """(entrada nueva, entrada cacheada, salida) para ESE momento."""
        cache = self.entrada_cache if self.entrada_cache is not None else self.entrada
        en_pico = any(v.contiene(momento) for v in self.ventanas_pico)
        factor = 1.0 if (en_pico or not self.ventanas_pico) else (1 - self.descuento_fuera_pico)
        return self.entrada * factor, cache * factor, self.salida * factor


class SaldoProveedor(Base):
    """Donde preguntarle al proveedor del modelo cuanto saldo queda.

    Existe para AUDITAR nuestro propio calculo de gasto, no para reemplazarlo.
    Contamos por tokens porque es lo unico que da detalle por dia y permite
    frenar a tiempo; el saldo confirma que ese conteo no se desvio.

    Es configuracion y no codigo por la regla de siempre: cada proveedor tiene
    su URL, su forma de autenticar y su forma de responder, y 'nucleo/' no
    conoce proveedores concretos. Un proveedor sin endpoint de saldo
    simplemente no lo declara y la comparacion no corre.

    'campo' es la ruta al numero dentro de la respuesta, con puntos, y admite
    indices de lista. En DeepSeek el saldo llega en
    balance_infos[0].total_balance, asi que la ruta es
    'balance_infos.0.total_balance'.
    """
    url: str = ""
    # El NOMBRE del secreto, nunca su valor -- mismo criterio que auth_ref en
    # el catalogo de herramientas.
    auth_ref: str = ""
    auth_header: str = "Authorization"
    auth_esquema: str = "Bearer"
    campo: str = ""
    # Cuanto puede separarse el calculo del saldo real antes de que se avise.
    # 0.15 = 15%. No se avisa por diferencias chicas: el saldo se lee una vez
    # al dia y los turnos siguen ocurriendo, asi que un desfase pequeño es
    # normal y no significa nada.
    tolerancia: float = Field(default=0.15, ge=0, le=1)


class LLM(Base):
    """
    Un modelo por defecto, con sustituciones por canal o por rol.

    Las sustituciones existen por una tension medida: el modelo elegido tarda
    42.6 s por turno, y un tecnico en campo esperando 40 s por WhatsApp
    probablemente abandone. Que la estructura lo contemple desde el diseno
    cuesta cero; agregarlo despues obliga a tocar el motor.
    """
    # NO SE USA. Se conserva para que las configuraciones ya guardadas en la
    # base sigan cargando (Base tiene extra='forbid': quitarlo haria fallar la
    # validacion de cualquier config que todavia lo traiga). Quien decide el
    # proveedor es el PREFIJO de cada referencia de modelo --
    # 'deepseek:deepseek-v4-flash' -> deepseek, ver cliente.py::resolver-- y
    # esta lista ni siquiera incluye a deepseek, asi que nunca pudo expresar
    # lo que de verdad se estaba usando. No lo pongas en un tenant nuevo.
    proveedor: Literal["ollama", "openai", "anthropic"] = "ollama"
    modelo_por_defecto: str
    # El modelo que ELIGE herramienta y el que REDACTA pueden ser distintos.
    # Medido: phi4-mini acierta 100% repitiendo un dato y 12.5% eligiendo
    # herramienta. Son habilidades distintas y conviene medirlas por separado.
    modelo_seleccion: str | None = None
    modelo_redaccion: str | None = None
    modelo_informes: str | None = None
    overrides: dict[str, str] = Field(default_factory=dict)  # 'canal:whatsapp' -> modelo
    temperatura: float = Field(default=0.1, ge=0.0, le=2.0)
    max_tokens: int = Field(default=1024, ge=64)
    # Un bucle de agente puede multiplicar la factura de la noche a la manana,
    # y aqui cada iteracion cuesta un turno completo, no milisegundos.
    limite_iteraciones_agente: int = Field(default=4, ge=1, le=10)
    # El modo de razonamiento del proveedor. None = no se manda nada y decide
    # el proveedor; "disabled" = se le pide que NO razone antes de contestar.
    #
    # NO es un detalle de afinado. Medido el 07/09/2026 contra DeepSeek
    # v4-flash con el prompt real de soporte tecnico:
    #
    #     por defecto        4.26s   1.071 tokens de razonamiento
    #     thinking disabled  1.77s       0 tokens
    #
    # 58% menos por llamada, y un turno hace entre 2 y 6. El razonamiento
    # ademas se cobra como tokens de SALIDA, que son los caros.
    #
    # Va en la config y no en el codigo porque es un equilibrio entre rapidez
    # y profundidad que cada empresa decide: un ISP que atiende fallas quiere
    # respuesta rapida; otro caso de uso puede querer que el modelo piense.
    # 'null' deja el default del proveedor, que hoy es razonar.
    razonamiento: Literal["disabled"] | None = None
    descartar_thinking: bool = True
    # Cuanto cuesta cada modelo, en USD por MILLON de tokens, por referencia
    # ('deepseek:deepseek-v4-flash' -> {entrada: 0.28, salida: 0.42}).
    #
    # Va en la config del tenant y no en codigo por dos motivos. El primero es
    # la regla de siempre: un precio cambia cuando el proveedor lo cambia, y
    # eso no puede exigir un despliegue. El segundo es menos obvio -- dos
    # empresas pueden pagar distinto por el MISMO modelo (contrato propio,
    # volumen, region), asi que la tarifa es tan dato de empresa como el
    # subdominio de su API.
    #
    # Tres claves y no dos: 'entrada', 'entrada_cache' y 'salida'. Un token de
    # entrada YA CACHEADO cuesta ~30 veces menos que uno nuevo ($0.014 contra
    # $0.44 por millon en deepseek-v4-flash), y en este sistema casi todo es
    # cache -- el prompt de sistema, el catalogo de herramientas y el historial
    # se repiten turno a turno.
    #
    # Medido sobre 30 dias reales: 141.8 millones de tokens costaron $7.48
    # ($0.053 por millon). Con una sola tarifa de entrada, cobrando todo como
    # nuevo, el mismo consumo daria entre $30 y $60. Un panel que se equivoca
    # ocho veces sobre el gasto no sirve para decidir nada.
    #
    # 'entrada_cache' ausente = se cobra todo como no cacheado, que es el lado
    # conservador y el comportamiento anterior.
    #
    # Un modelo SIN tarifa cargada no se estima ni se aproxima: su consumo se
    # cuenta en tokens y su costo queda en cero, marcado como sin tarifa. Un
    # numero inventado seria peor que ninguno -- se veria igual de real en el
    # panel y nadie sabria que es ficcion.
    tarifas: dict[str, Tarifa] = Field(default_factory=dict)
    # Ver SaldoProveedor: audita el calculo contra la cifra del proveedor.
    saldo: SaldoProveedor = Field(default_factory=SaldoProveedor)


# =============================================================================
#  HERRAMIENTAS
# =============================================================================

class FiltroVerificado(Base):
    """
    Un filtro que PASO la prueba del valor imposible.

    Metodo: se consulta con un valor que no puede existir y se compara el total
    contra la consulta sin filtro. Si son iguales, la API esta ignorando el
    parametro y NO puede entrar aqui.
    """
    param: str
    tipo: Literal["enum", "id", "texto"] = "enum"
    # int para APIs con codigo numerico (WispHub: estado=1/2/3); str para
    # APIs que ya reciben el valor en texto (BottleCRM: status=Assigned).
    valores: dict[str, int | str] | None = None
    verificado_el: date | None = None

    @model_validator(mode="after")
    def _enum_necesita_valores(self):
        if self.tipo == "enum" and not self.valores:
            raise ValueError(f"el filtro '{self.param}' es enum y no declara 'valores'")
        return self


class Periodo(Base):
    campos: dict[str, str]
    por_defecto: str
    sufijos: tuple[str, str] = ("_0", "_1")
    max_meses: int = Field(ge=1, le=12)
    nota_defecto: str = ""
    advertencia_defecto: str = ""

    @model_validator(mode="after")
    def _defecto_existe(self):
        if self.por_defecto not in self.campos:
            raise ValueError(
                f"periodo.por_defecto '{self.por_defecto}' no esta en campos "
                f"({', '.join(self.campos)})")
        return self


class RangoVeredicto(Base):
    """
    Un tramo de un umbral: [desde, hasta] (ambos inclusive; None = sin tope
    de ese lado) -> la etiqueta que le corresponde. El PRIMER rango que
    matchea gana, en el orden declarado -- no se valida que los rangos no se
    superpongan, el orden es la desambiguacion.
    """
    desde: float | None = None
    hasta: float | None = None
    etiqueta: str

    @model_validator(mode="after")
    def _algun_limite(self):
        if self.desde is None and self.hasta is None:
            raise ValueError(
                "un RangoVeredicto necesita al menos 'desde' o 'hasta' -- "
                "sin ninguno de los dos matchea cualquier valor y no sirve "
                "como umbral")
        return self


class Declaracion(Base):
    """
    Un dato que SOLO existe en lo que dijo el cliente, que el modelo tiene que
    declarar explicitamente, y que el codigo valida contra una lista cerrada
    antes de dejar ejecutar la herramienta.

    POR QUE HIZO FALTA ALGO DISTINTO DE 'Precondicion'
    --------------------------------------------------
    'Precondicion' mira RESULTADOS de herramientas anteriores, y eso alcanza
    mientras lo que decide la accion sea medible. El 22/09/2026 se midio un
    caso donde no lo es: 'reiniciar_ont' exige senal aceptable y ping
    respondiendo, y una queja de LENTITUD cumple las dos -- el equipo esta
    sano, que es justamente lo que significa "lento". Lo unico que separa
    "no tengo internet" de "esta lento" es lo que dijo el cliente, y eso no
    sale de ninguna medicion de la red.

    Estaba resuelto en la DESCRIPCION de la herramienta, o sea en el prompt.
    Medido cuatro veces contra el motor real: tres respetaron la regla y una
    reinicio igual el equipo de un cliente real. El PRD (§7.4) ya lo dice --
    el prompt es guia, nunca la garantia-- y aca esta el numero.

    POR QUE LA LISTA QUE VE EL MODELO ES MAS LARGA QUE LA ACEPTADA
    --------------------------------------------------------------
    'valores' es todo lo que el modelo PUEDE contestar; 'aceptados' es el
    subconjunto que deja pasar la herramienta. La diferencia no es un
    descuido: si al modelo solo se le ofrecen las respuestas que habilitan la
    accion, elige la mas cercana y se vuelve al problema anterior. Dandole la
    opcion honesta --'lento'-- el rechazo significa algo, y queda escrito en
    la traza que la herramienta se pidio para un sintoma que no le
    corresponde.

    Esto NO garantiza que el modelo diga la verdad. Garantiza que tenga que
    decir ALGO, que ese algo este en una lista cerrada, y que el codigo --no
    el prompt-- decida si alcanza. Un valor ausente o fuera de lista no
    ejecuta.
    """
    # El nombre del argumento, tal como lo ve el modelo y como viaja al ISP.
    param: str
    # Todo lo que el modelo puede contestar. Incluye a proposito las opciones
    # que NO habilitan la accion.
    valores: list[str]
    # El subconjunto que deja ejecutar. Tiene que estar contenido en 'valores'.
    aceptados: list[str]
    # Que se le pregunta al modelo. Va en la descripcion del argumento, asi
    # que se lee como una instruccion, no como el nombre de un campo.
    pregunta: str = ""
    # Que hacer cuando el valor no alcanza. Es lo que el modelo recibe en vez
    # de la ejecucion, asi que tiene que decirle el camino, no solo que no.
    si_no_alcanza: str = ""

    @model_validator(mode="after")
    def _coherente(self):
        if not self.valores:
            raise ValueError("Declaracion.valores no puede estar vacia.")
        if not self.aceptados:
            raise ValueError("Declaracion.aceptados no puede estar vacia: una "
                             "declaracion que no acepta nada bloquea la "
                             "herramienta siempre.")
        fuera = [v for v in self.aceptados if v not in self.valores]
        if fuera:
            raise ValueError(f"Declaracion.aceptados tiene valores que no estan "
                             f"en 'valores': {fuera}. El modelo no podria "
                             f"contestarlos nunca.")
        if set(self.aceptados) == set(self.valores):
            raise ValueError("Declaracion.aceptados es igual a 'valores': "
                             "entonces no rechaza nada y la guarda es un "
                             "adorno. Si de verdad todo vale, no declares una "
                             "Declaracion.")
        return self


class Precondicion(Base):
    """
    Una condicion que otra herramienta ya tiene que haber cumplido, EN ESTA
    CONVERSACION, antes de que el motor deje ejecutar la que la declara.

    Nace de un pedido puntual del cliente sobre el reinicio de la ONT: no un
    paso de aprobacion humana, sino una precondicion en codigo -- "reiniciar
    solo si ya se diagnostico que la senal esta bien y el ping responde".
    Fail-closed: sin una llamada previa que matchee, no se ejecuta. Generico
    a proposito -- 'campo'/'valor' son el nombre y valor que ESA herramienta
    devuelve (ej. 'onu_signal_1490_veredicto'/'aceptable'), nucleo/ no sabe
    que significan.
    """
    herramienta: str
    campo: str
    valor: Any = None
    # Varios valores aceptables, cuando el dato REAL no es un unico valor
    # estable. Medido el 15/08/2026: 'ping-exitoso' de WispHub devolvio
    # '1 de 3', '2 de 3' y '3 de 3' en tres corridas seguidas contra el MISMO
    # equipo sano. Con 'valor: "3 de 3"' la precondicion solo se cumplia
    # cuando el ping salia perfecto -- una de cada tres veces-- y el cliente
    # con la conexion inestable (justo el que se queja) casi nunca llegaba al
    # reinicio remoto. Lo que hay que exigir es que el equipo CONTESTE, no
    # que conteste perfecto.
    valores: list[Any] | None = None
    # Un texto que tiene que ESTAR CONTENIDO en el valor leido, cuando lo que
    # hay que exigir no es un valor cerrado sino un rasgo de un texto libre.
    # Medido el 15/08/2026: la unica forma de saber si un plan incluye
    # television es que su descripcion lo diga, y esas descripciones son
    # libres ("PLAN HOGAR FO (100MB + TV)", "SERVICIO DE INTERNET + TV"...).
    # Enumerarlas con 'valores' seria una lista que se desactualiza con el
    # primer plan nuevo, y quedarse sin el guard significa encenderle un
    # servicio pago a quien no lo paga: de 8 clientes con CATV apagada, 4 la
    # tenian apagada CON RAZON.
    #
    # Sin distinguir mayusculas ni tildes -- lo escribe una persona en el
    # panel del proveedor, no un sistema.
    contiene: str | None = None

    @model_validator(mode="after")
    def _uno_solo(self):
        declarados = sum(x is not None for x in (self.valor, self.valores, self.contiene))
        if declarados != 1:
            raise ValueError(
                f"la precondicion sobre '{self.herramienta}.{self.campo}' tiene "
                f"que declarar EXACTAMENTE uno de 'valor' (uno solo), "
                f"'valores' (varios aceptables) o 'contiene' (un texto dentro "
                f"del valor leido) -- declaro {declarados}")
        return self

    def acepta(self, leido) -> bool:
        """Si el valor leido de la respuesta cumple esta condicion."""
        if self.contiene is not None:
            # Fail-closed ante un dato que no es texto: un numero o un None no
            # 'contiene' nada, y darlo por bueno seria saltearse el guard.
            if not isinstance(leido, str):
                return False
            return _sin_tildes(self.contiene) in _sin_tildes(leido)
        if self.valores is not None:
            return leido in self.valores
        return leido == self.valor


class Comprobacion(Base):
    """
    Una medicion que tiene que dar bien para dar la accion por confirmada.

    Misma forma que 'Precondicion' -- herramienta y campo -- porque es la
    misma idea mirada al reves: aquella dice que hace falta ANTES de actuar,
    esta que tiene que pasar DESPUES.
    """
    herramienta: str
    campo: str
    # 'cambio'  = el valor de despues tiene que ser distinto al de antes.
    # 'valores' = el valor de despues tiene que estar en 'valores'.
    regla: Literal["cambio", "valores"] = "cambio"
    valores: list[str] = Field(default_factory=list)


class ParametrosDeCoordenada(Base):
    """Como se llaman, en ESTE proveedor, los parametros de una ubicacion GPS.

    POR QUE ESTA DECLARADO Y NO DEDUCIDO (10/11/2026). Dos sistemas del mismo
    ISP guardan la ubicacion de forma distinta, medido: uno pide `latitude` y
    `longitude` como dos strings separados, y el otro UN solo campo de texto
    con la forma `"lat,lon"`. El motor no puede adivinar cual, y deducirlo del
    nombre de la herramienta seria conocer al cliente desde el nucleo
    (CLAUDE.md 3.1).

    Tampoco alcanza con el ORDEN de `requeridos`: una lista reordenada por
    quien edita la configuracion desde la interfaz mandaria la latitud al
    campo del identificador, y el proveedor responderia 200 igual. Los nombres
    van por nombre.
    """

    #: Como se llama el parametro que identifica al cliente o a su equipo
    #: (`sn_onu`, `id_servicio`, el que sea).
    identificador: str

    #: Para la forma de DOS campos. Los dos juntos, o ninguno.
    latitud: str | None = None
    longitud: str | None = None

    #: Para la forma de UN campo combinado, `"lat,lon"`.
    combinada: str | None = None

    @model_validator(mode="after")
    def _una_forma_u_otra(self):
        dos = bool(self.latitud) and bool(self.longitud)
        media = bool(self.latitud) != bool(self.longitud)
        if media:
            raise ValueError(
                "latitud y longitud van juntas o no van: con una sola, la "
                "mitad de la ubicacion se escribe y la otra queda como estaba, "
                "y eso deja un punto en el lugar equivocado sin que nadie lo "
                "note")
        if dos and self.combinada:
            raise ValueError(
                "o dos campos separados o uno combinado, no los dos: con los "
                "dos declarados nadie sabe cual gana y el proveedor acepta "
                "cualquiera de los dos sin quejarse")
        if not dos and not self.combinada:
            raise ValueError(
                "falta decir como se escribe la ubicacion: 'latitud'+'longitud' "
                "o 'combinada'")
        return self


#: LOS DATOS DE UN ALTA QUE LA PLATAFORMA SABE DAR. Lista CERRADA, a proposito:
#: lo que no esta aca no se le manda al proveedor aunque su API lo acepte. Con
#: lista negra, el campo que el proveedor agrega manana queda expuesto por
#: defecto (asi aparecio una quinta contrasena el 14/11/2026).
DATOS_DEL_ALTA = ("nombre_en_router", "ip", "plan", "nombre", "apellido",
                  "documento", "correo", "telefono", "direccion", "barrio",
                  "coordenadas", "nota",
                  #  26/11/2026: el alta como INSTALACION lleva lo que cobro el
                  #  tecnico y el serial de la ONU que instalo.
                  "costo_instalacion", "serial_onu")

#: Sin estos tres no hay cliente que crear.
DATOS_OBLIGATORIOS_DEL_ALTA = ("nombre_en_router", "ip", "plan")

#: Con que datos del cliente se puede armar el nombre que lleva en el router.
DATOS_PARA_EL_NOMBRE_EN_ROUTER = ("nombre", "apellido", "documento")

#: AUTORIZAR UNA ONU DESDE LA APP DE CAMPO  --  26/11/2026. Lo que el motor
#: sabe de una autorizacion: en que equipo central y en que puerto espera la
#: ONU, de que tipo es, y con que zona, VLAN y nombre queda. Como le dice el
#: proveedor a cada cosa lo declara la empresa (`ParametrosDeOnu`).
DATOS_DE_LA_ONU = ("olt", "tipo_pon", "serial", "placa", "puerto", "tipo",
                   "zona", "vlan", "nombre", "direccion",
                   #  27/11/2026: el ancho de banda del plan, como lo nombra el
                   #  proveedor (el usuario: «en SmartOLT tambien hay que
                   #  ponerle el ancho de banda de descarga y carga»).
                   "perfil_bajada", "perfil_subida")
#: Los datos de la autorizacion que son un PERFIL DE VELOCIDAD del proveedor.
DATOS_DE_PERFIL = ("perfil_bajada", "perfil_subida")
DATOS_OBLIGATORIOS_DE_LA_ONU = ("olt", "tipo_pon", "serial")
#: Lo que el motor lee de una ONU que espera autorizacion.
DATOS_DE_LA_FILA_ONU = ("olt", "tipo_pon", "serial", "placa", "puerto", "tipo")


class PerfilesDeVelocidad(Base):
    """Como lista ESTE proveedor sus perfiles de velocidad  --  27/11/2026.

    Medido en la primera empresa (SmartOLT, `get_speed_profiles`, solo
    lectura): 39 perfiles `{name, direction, speed, type}`, con `speed` en
    kbps, `direction` «download»/«upload» y `type` «internet»/«iptv». Hay
    perfiles que existen en un solo sentido (uno de 500 solo de bajada, uno de
    250 solo de subida), asi que bajada y subida se eligen por separado.
    """

    campo_nombre: str = "name"
    campo_sentido: str = "direction"
    sentido_bajada: str = "download"
    sentido_subida: str = "upload"
    #: La velocidad del perfil, en kbps. Un 0 es «sin limite».
    campo_velocidad: str = "speed"
    #: Solo los perfiles de esta clase (la de internet, no la de TV). Vacio en
    #: los dos = todos.
    campo_clase: str = ""
    clase: str = ""

    @model_validator(mode="after")
    def _coherente(self):
        if not (self.campo_nombre.strip() and self.campo_sentido.strip()
                and self.sentido_bajada.strip() and self.sentido_subida.strip()):
            raise ValueError("los perfiles de velocidad necesitan el campo del nombre, el del "
                             "sentido y como se llama cada sentido")
        if bool(self.campo_clase.strip()) != bool(self.clase.strip()):
            raise ValueError("'campo_clase' y 'clase' van juntos")
        return self


class ParametrosDeOnu(Base):
    """Como se autoriza una ONU en ESTE proveedor  --  26/11/2026.

    El motor sabe QUE es autorizar una ONU: tomar la que espera en un puerto
    y darla de alta con una zona, una VLAN y el nombre del cliente. No sabe
    como se llama cada campo en cada proveedor: se declara aca.
    """

    #: dato de la plataforma -> campo del PEDIDO de autorizacion. Las claves
    #: son de `DATOS_DE_LA_ONU`. Un dato que no se nombra aca no se manda.
    campos: dict[str, str]
    #: dato -> campo en la FILA de una ONU que espera autorizacion.
    fila: dict[str, str]
    #: El parametro de la herramienta que LEE una ONU donde va su serial
    #: (en la ruta o en la consulta).
    serial_en_la_lectura: str
    #: En la lectura de una ONU ya autorizada, el campo con su serial.
    campo_serial_autorizada: str = "sn"
    #: En el listado de zonas, el campo con el nombre.
    campo_nombre_de_zona: str = "name"
    #: Como lista el proveedor sus perfiles de velocidad (27/11/2026). Sin
    #: esto no se manda ningun perfil: el motor comprueba que el perfil
    #: EXISTA en el proveedor antes de escribir, y sin la lista no puede.
    perfiles: PerfilesDeVelocidad | None = None

    @model_validator(mode="after")
    def _coherente(self):
        con_perfil = sorted(d for d in DATOS_DE_PERFIL if self.campos.get(d))
        if con_perfil and self.perfiles is None:
            raise ValueError(f"'campos' manda {con_perfil} pero falta 'perfiles': sin la lista "
                             f"del proveedor no se puede comprobar que el perfil exista.")
        ajenos = sorted(set(self.campos) - set(DATOS_DE_LA_ONU))
        if ajenos:
            raise ValueError(f"'campos' nombra datos que la plataforma no conoce: {ajenos}. "
                             f"Los que hay son {list(DATOS_DE_LA_ONU)}")
        faltan = [d for d in DATOS_OBLIGATORIOS_DE_LA_ONU if not self.campos.get(d)]
        if faltan:
            raise ValueError(f"'campos' no dice como se llaman {faltan} en el pedido: "
                             f"sin eso no hay ONU que autorizar.")
        ajenos = sorted(set(self.fila) - set(DATOS_DE_LA_FILA_ONU))
        if ajenos:
            raise ValueError(f"'fila' nombra datos que la plataforma no conoce: {ajenos}. "
                             f"Los que hay son {list(DATOS_DE_LA_FILA_ONU)}")
        faltan = [d for d in ("olt", "tipo_pon", "serial", "placa", "puerto")
                  if not self.fila.get(d)]
        if faltan:
            raise ValueError(f"'fila' no dice donde vienen {faltan}: sin eso no se sabe "
                             f"en que puerto espera la ONU.")
        return self


class ParametrosDeActivacion(Base):
    """Como se pasa a cliente una instalacion en ESTE proveedor -- 26/11/2026.

    En la primera empresa el alta crea una INSTALACION y una persona la
    activa despues de validar los documentos. El motor sabe QUE es activar
    (un numero de servicio que deja de ser instalacion); como se le dice en
    cada proveedor va aca.
    """

    #: El campo del pedido que lleva la LISTA de numeros de servicio.
    campo_servicios: str
    #: Donde trae la RESPUESTA el id de la tarea en segundo plano (27/11/2026).
    #: Con el, mientras se espera, se lee la tarea: si el proveedor dice que
    #: fallo, se sabe enseguida y no a los minutos. Vacio = no se lee.
    campo_tarea: str = ""

    @model_validator(mode="after")
    def _con_nombre(self):
        if not self.campo_servicios.strip():
            raise ValueError("falta 'campo_servicios': donde va la lista de servicios")
        return self


#  EL PANEL WEB DE UN PROVEEDOR, CUANDO SU API NO ALCANZA  --  26/11/2026
#
#  El error que lo origino: la API del primer proveedor no tiene contratos,
#  firmas ni archivos de un cliente (58 rutas medidas), y el usuario decidio
#  que el cliente firme el contrato DEL PROVEEDOR, el que vive en su panel.
#  Medido ese dia en vivo, solo leyendo: el panel entra con un formulario
#  (usuario, clave y un campo oculto de seguridad), el formulario del contrato
#  ya trae el texto lleno y la firma vacia, y el enlace para firmar sale en un
#  atributo de una pagina. Nada de eso es de un proveedor en particular: es
#  como funciona un panel web. El motor sabe QUE es entrar, abrir, reenviar un
#  formulario y leer un dato; las rutas, los nombres de los campos y los
#  secretos son de cada empresa y van aca (CLAUDE.md 3.1 y 3.3).

PATRON_DE_HUECO = r"\{(\w+)\}"


class SesionWeb(Base):
    """Como se entra al panel web del proveedor."""

    #: Ruta de la pagina con el formulario de entrada.
    entrada: str
    #: NOMBRES de los secretos de la empresa con el usuario y la clave del
    #: panel (Configuracion -> Credenciales). Nunca el valor.
    usuario_ref: str
    clave_ref: str
    #: Como se llaman, en ESE formulario, los campos del usuario y la clave.
    campo_usuario: str
    campo_clave: str
    #: El campo oculto de seguridad que el formulario trae y hay que devolver.
    #: Vacio si el panel no usa uno.
    campo_csrf: str = ""
    #: Otros campos que el formulario de entrada manda siempre igual.
    campos_fijos: dict[str, str] = Field(default_factory=dict)
    #  Sin ruta de salida A PROPOSITO: la sesion se reusa entre llamadas,
    #  porque el panel medido frena la entrada a la quinta en una hora (ver
    #  nucleo/herramientas/web.py, «se entra una vez»).

    @model_validator(mode="after")
    def _completa(self):
        for campo in ("entrada", "usuario_ref", "clave_ref", "campo_usuario", "campo_clave"):
            if not str(getattr(self, campo) or "").strip():
                raise ValueError(f"sesion_web: falta '{campo}'")
        for ref in (self.usuario_ref, self.clave_ref):
            if not re.fullmatch(r"[A-Z][A-Z0-9_]*", ref):
                raise ValueError(
                    f"sesion_web: '{ref}' tiene que ser el NOMBRE de un secreto, en "
                    f"MAYUSCULAS (ej. PANEL_WEB_USUARIO). El valor se carga en "
                    f"Configuracion -> Credenciales, nunca en este archivo.")
        if not self.entrada.startswith("/"):
            raise ValueError(f"sesion_web: la ruta '{self.entrada}' tiene que empezar con /")
        return self


class CapturaWeb(Base):
    """Un dato que se lee de la pagina a la que llego un paso."""

    #: De donde: de la direccion final (tras las redirecciones), del valor de
    #: un campo de formulario, o de un atributo de un elemento con id.
    de: Literal["url", "campo", "atributo"]
    #: url: expresion regular; se toma el grupo 1 (o todo, si no tiene grupos).
    patron: str = ""
    #: campo: el 'name' del input o textarea.
    nombre: str = ""
    #: atributo: el 'id' del elemento y cual de sus atributos.
    id: str = ""
    atributo: str = ""
    #: Devuelve SOLO si el dato tiene algo (si/no), nunca el valor. Para lo que
    #: no hace falta conocer -- p. ej. que una firma este puesta.
    solo_si_tiene: bool = False
    #: Si falta, el paso falla. Con False, vuelve como None.
    obligatoria: bool = True

    @model_validator(mode="after")
    def _completa(self):
        if self.de == "url":
            if not self.patron:
                raise ValueError("captura de 'url' sin 'patron'")
            try:
                re.compile(self.patron)
            except re.error as e:
                raise ValueError(f"captura de 'url': el patron no compila ({e})") from None
        if self.de == "campo" and not self.nombre:
            raise ValueError("captura de 'campo' sin 'nombre'")
        if self.de == "atributo" and not (self.id and self.atributo):
            raise ValueError("captura de 'atributo' sin 'id' o sin 'atributo'")
        return self


class BloqueDeArchivos(Base):
    """Un formulario que recibe los archivos DE A UNO POR FILA, en filas que se
    repiten (un 'formset': `<prefijo>-TOTAL_FORMS` y `<prefijo>-<n>-<campo>`).

    Medido el 26/11/2026 en el primer panel: de los dos campos de archivo del
    formulario del contrato, solo el de la fila repetible deja el archivo donde
    la oficina lo ve (la pestaña «Subir Archivos» del cliente, con su titulo);
    el campo multiple no dejo nada visible. Para subir varios en un guardado se
    agrega una fila por archivo, cada una con su titulo.
    """

    #: El argumento con la LISTA de archivos ({"nombre", "base64", "tipo",
    #: "titulo"}); el titulo, si falta, es el nombre.
    argumento: str
    #: El prefijo de las filas ('form' -> form-TOTAL_FORMS, form-0-archivo).
    prefijo: str
    #: Dentro de cada fila: el campo del archivo y, si hay, el del titulo.
    campo_archivo: str
    campo_titulo: str = ""
    #: Campos de cada fila que NUNCA se mandan, venga como venga la pagina. Una
    #: casilla que no se manda queda SIN MARCAR. Revision de privacidad,
    #: 27/11/2026: que un documento del cliente (su cedula) no quede a la vista
    #: en el portal del cliente no puede depender de como venga marcada la fila
    #: vacia del panel, que nadie midio. Se declara aqui: la casilla tiene otro
    #: nombre en cada proveedor.
    campos_que_no_van: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _completo(self):
        for campo in ("argumento", "prefijo", "campo_archivo"):
            if not str(getattr(self, campo) or "").strip():
                raise ValueError(f"bloque_de_archivos: falta '{campo}'")
        fijos = {self.campo_archivo, self.campo_titulo}
        if any((not str(c).strip()) or c in fijos for c in self.campos_que_no_van):
            raise ValueError("bloque_de_archivos: 'campos_que_no_van' no puede estar vacio "
                             "ni nombrar el campo del archivo o del titulo")
        return self


class PasoWeb(Base):
    """Un paso dentro del panel: ABRIR una pagina, o REENVIAR un formulario."""

    #: Abrir esta ruta (GET). Puede llevar {huecos}.
    abrir: str = ""
    #: Abrir esta ruta, tomar el formulario 'id_formulario' TAL COMO VIENE
    #: --todos sus campos con su valor--, cambiar solo 'valores', agregar
    #: 'archivos' y enviarlo con el boton 'boton'. Lo que el formulario ya
    #: traia vuelve igual: no se vacia nada que no se nombre.
    formulario: str = ""
    id_formulario: str = ""
    #: Campo del formulario -> texto que lleva. "" lo vacia. Puede llevar {huecos}.
    valores: dict[str, str] = Field(default_factory=dict)
    #: Campo de archivo del formulario -> argumento con la LISTA de archivos
    #: ({"nombre", "base64", "tipo"}). Varios archivos, el mismo campo.
    archivos: dict[str, str] = Field(default_factory=dict)
    #: Archivos de a uno por fila repetible, cada uno con su titulo. Ver
    #: BloqueDeArchivos.
    bloque_de_archivos: BloqueDeArchivos | None = None
    #: Lo minimo que el panel acepta por archivo, en bytes (el primero medido
    #: rechaza menos de 1 KB, y lo dice dentro de la pagina). Se frena antes.
    archivo_minimo_bytes: int = Field(default=0, ge=0)
    #: El 'name' del boton con que se envia (algunos paneles distinguen por el).
    boton: str = ""
    #: Como se sabe que el envio quedo: el proveedor respondio sin error
    #: ('estado') o, ademas, redirigio a otra pagina ('redirige').
    exito: Literal["estado", "redirige"] = "estado"
    #: Datos que se leen de la pagina a la que se llego.
    capturar: dict[str, CapturaWeb] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _uno_solo(self):
        if bool(self.abrir) == bool(self.formulario):
            raise ValueError("cada paso web abre UNA pagina ('abrir') o reenvia UN "
                             "formulario ('formulario'), no las dos ni ninguna")
        if self.formulario and not self.id_formulario:
            raise ValueError("un paso con 'formulario' exige 'id_formulario'")
        if self.abrir and (self.valores or self.archivos or self.boton
                           or self.bloque_de_archivos):
            raise ValueError("'valores', 'archivos', 'bloque_de_archivos' y 'boton' son de "
                             "un paso con 'formulario', no de uno que solo abre")
        ruta = self.abrir or self.formulario
        if not ruta.startswith("/"):
            raise ValueError(f"la ruta '{ruta}' tiene que empezar con /")
        return self

    def huecos(self) -> set[str]:
        """Los {huecos} que este paso necesita llenos."""
        textos = [self.abrir, self.formulario, *self.valores.values()]
        return {h for t in textos for h in re.findall(PATRON_DE_HUECO, t or "")}


class ParametrosDeCompletar(Base):
    """Como se completa en ESTE proveedor la ficha de un cliente recien
    activado (26/11/2026): el costo de instalacion que cobro el tecnico y el
    serial de la ONU, que se conocen al finalizar y que el proveedor no deja
    escribir en una instalacion. El motor sabe QUE son; como se llaman alla,
    y en que hueco de la ruta va el numero, va aca."""

    #: Lo que el motor sabe completar. EL PRECINTO DEL CLIENTE Y LA MARCA DE
    #: LA CAJA (27/11/2026): el usuario los escribe a mano en la ficha del
    #: cliente al instalar; ahora salen de lo que el tecnico anoto en la app.
    #: EL TECNICO (28/11/2026): quien hizo la instalacion, como usuario del
    #: proveedor. El usuario: «esta parte que registre el tecnico, ¿se puede
    #: poner?» (la ficha quedaba con la cuenta de la API). La empresa elige
    #: una vez que usuario del proveedor es cada tecnico de campo.
    COMPLETABLES: ClassVar[frozenset[str]] = frozenset(
        {"costo_instalacion", "serial_onu", "precinto_del_cliente", "marca_de_la_caja",
         "tecnico"})

    #: El hueco de la ruta con el numero de servicio (p. ej. 'id_servicio').
    campo_servicio: str
    #: Nombre del motor -> campo del proveedor (de `COMPLETABLES`).
    campos: dict[str, str]
    #: Lo que se escribe en el campo de la marca de la caja cuando el tecnico
    #: dijo que la caja NO esta marcada (la costumbre de cada empresa: en la
    #: primera, «CAJA NO MARCADA»). Vacio: en ese caso no se escribe nada.
    texto_caja_sin_marca: str = ""
    #: Los datos (de `campos`) que el proveedor recibe como REFERENCIA,
    #: `{"id": N}`, y devuelve como objeto con su `id` (28/11/2026). Medido en
    #: la primera empresa: el tecnico de la ficha se lee `{"id", "nombre"}` y
    #: se escribe `{"id": N}`; mandado como numero suelto no es lo que pide.
    por_referencia: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _con_nombres(self):
        if not self.campo_servicio.strip():
            raise ValueError("falta 'campo_servicio': el hueco de la ruta con el numero")
        sobra = sorted(set(self.campos) - self.COMPLETABLES)
        if sobra or not self.campos:
            raise ValueError(f"'campos' completa solo {sorted(self.COMPLETABLES)}; sobra {sobra}")
        if self.texto_caja_sin_marca.strip() and "marca_de_la_caja" not in self.campos:
            raise ValueError("'texto_caja_sin_marca' sin 'marca_de_la_caja' en 'campos': "
                             "no hay donde escribirlo")
        ajenos = sorted(set(self.por_referencia) - set(self.campos))
        if ajenos:
            raise ValueError(f"'por_referencia' nombra {ajenos}, que no estan en 'campos'")
        return self


class PersonalDelProveedor(Base):
    """Como lista ESTE proveedor a su personal  --  28/11/2026.

    Medido en la primera empresa (WispHub, `GET /api/staff/`, solo lectura):
    34 usuarios `{id, nombre, username, email}`. El motor usa solo el id y el
    nombre: el correo y el usuario de cada empleado no hacen falta para elegir
    al tecnico, y no salen de aca.
    """

    campo_id: str = "id"
    campo_nombre: str = "nombre"

    @model_validator(mode="after")
    def _con_nombres(self):
        if not (self.campo_id.strip() and self.campo_nombre.strip()):
            raise ValueError("el personal necesita el campo del id y el del nombre")
        return self


class ParametrosDeAlta(Base):
    """Como se crea un cliente en ESTE proveedor  --  25/11/2026.

    El motor sabe QUE es un alta (una zona, una direccion IP, un plan, una
    persona). No sabe como le dice cada proveedor a cada cosa, ni con que
    costumbre nombra esta empresa al cliente en su router: eso se declara aca
    (CLAUDE.md 3.1 y 3.3).
    """

    #: El parametro de la URL donde va la zona.
    zona: str
    #: dato de la plataforma -> campo del proveedor. Las claves son de
    #: `DATOS_DEL_ALTA`. Un dato que no se nombra aca no se manda.
    campos: dict[str, str]
    #: Como se arma el nombre del cliente en el router. Es una COSTUMBRE de la
    #: empresa (medido el 25/11/2026 en la primera: el nombre completo en 297
    #: de 300 clientes), no una regla del proveedor, que solo exige que no
    #: vaya vacio. Admite `{nombre}`, `{apellido}` y `{documento}`.
    nombre_en_router: str = "{nombre} {apellido}"
    #: En que campo de la respuesta viene el id de la tarea, cuando el
    #: proveedor crea en segundo plano. Vacio = contesta con el cliente creado.
    campo_tarea: str = ""
    #: En el listado de planes del proveedor, donde vienen su id y su nombre.
    campo_id_del_plan: str = "id"
    campo_nombre_del_plan: str = "nombre"
    #: campo del proveedor -> NOMBRE de un secreto de la empresa. El valor se
    #: lee de sus credenciales cifradas en el momento de crear y no pasa por
    #: la configuracion, ni por un log, ni por la clave de idempotencia. Si el
    #: secreto no esta cargado, el campo NO se manda y el resultado lo dice.
    secretos: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _coherente(self):
        if not self.zona.strip():
            raise ValueError("falta 'zona': el parametro donde va la zona del alta")
        ajenos = sorted(set(self.campos) - set(DATOS_DEL_ALTA))
        if ajenos:
            raise ValueError(
                f"'campos' nombra datos que la plataforma no conoce: {ajenos}. "
                f"Los que hay son {list(DATOS_DEL_ALTA)}")
        faltan = [d for d in DATOS_OBLIGATORIOS_DEL_ALTA
                  if not str(self.campos.get(d) or "").strip()]
        if faltan:
            raise ValueError(
                f"'campos' no dice como se llaman {faltan}: sin eso no hay "
                f"cliente que crear")
        destinos = [v for v in self.campos.values() if str(v or "").strip()]
        if len(destinos) != len(set(destinos)):
            raise ValueError(
                "dos datos van al MISMO campo del proveedor: el segundo "
                "pisaria al primero sin que nadie lo note")
        pisados = sorted(set(self.secretos) & set(destinos))
        if pisados:
            raise ValueError(
                f"{pisados} esta en 'campos' y en 'secretos': o es un dato del "
                f"contrato o es un secreto de la empresa, no los dos")
        if any(not str(n or "").strip() for n in self.secretos.values()):
            raise ValueError("un secreto se declara por su NOMBRE, y hay uno vacio")
        import string
        usados = [nombre for _, nombre, _, _ in
                  string.Formatter().parse(self.nombre_en_router) if nombre]
        raros = sorted(set(usados) - set(DATOS_PARA_EL_NOMBRE_EN_ROUTER))
        if raros or not usados:
            raise ValueError(
                "'nombre_en_router' se arma con "
                f"{['{' + d + '}' for d in DATOS_PARA_EL_NOMBRE_EN_ROUTER]}"
                + (f", y usa {raros}" if raros else ", y no usa ninguno"))
        return self


class ParametrosDeBusquedaPorIp(Base):
    """Como se le pregunta a ESTE proveedor que cliente tiene una IP.

    Es lo que deja comprobar, justo antes de crear, que la direccion sigue
    libre, y confirmar despues que el cliente quedo creado LEYENDOLO, en vez
    de creerle a una respuesta que puede decir que si sin haberlo hecho.
    """

    #: El nombre del filtro.
    ip: str
    #: En cada fila de la respuesta, donde viene el id del cliente.
    campo_id: str
    #: Donde se LEE lo que se escribio como nombre en el router. No siempre es
    #: el mismo nombre con que se escribe: en la primera empresa se escribe en
    #: un campo y se lee en otro. Vacio = no se puede comparar.
    campo_nombre_en_router: str = ""
    #: Donde se lee el documento del cliente. Vacio = no se puede comparar.
    campo_documento: str = ""
    #: ESTA LISTA ES DE INSTALACIONES, no de clientes (26/11/2026). En la
    #: primera empresa las instalaciones son otra lista del proveedor: una IP
    #: puede estar tomada por una instalacion que la de clientes no muestra, y
    #: la instalacion recien creada se confirma aca. Que una ya es CLIENTE lo
    #: dice solo la lista que no lleva esta marca.
    son_instalaciones: bool = False
    #: Donde se lee el USUARIO del cliente en el proveedor (26/11/2026): el que
    #: pide el enlace para que firme su contrato. Vacio = no se lee.
    campo_usuario: str = ""
    #: EL FILTRO POR DOCUMENTO de esta misma lista (30/11/2026). Con el, antes
    #: de crear se pregunta si ya hay un cliente con esa cedula: un alta que
    #: el proveedor rechaza por cedula repetida termina como «no se pudo
    #: confirmar» y nadie sabe por que. Vacio = no se pregunta. Solo un filtro
    #: VERIFICADO con un valor imposible: uno que el proveedor ignore devuelve
    #: la lista entera (las filas igual se comparan contra `campo_documento`).
    documento: str = ""

    @model_validator(mode="after")
    def _con_nombre(self):
        if not self.ip.strip() or not self.campo_id.strip():
            raise ValueError("faltan 'ip' (el filtro) o 'campo_id' (el id del cliente)")
        return self


class ParametrosDeBusquedaPorPrecinto(Base):
    """Como se le pregunta a ESTE proveedor de quien es un precinto (02/12/2026).

    El censo de una caja llena (`nucleo/seguimiento/censo_de_caja.py`): el
    tecnico anota los precintos de los puertos y se busca el cliente de cada
    uno, con su estado y su caja, para ver si alguno esta cancelado y su
    puerto se puede ocupar.

    Los nombres son del proveedor, no del motor: en la primera empresa el
    precinto se guarda en el campo que el proveedor llama de la antena, y el
    filtro que lo busca compara EXACTO (medido el 02/12/2026: «94» no trae
    «9429»). Un filtro que compare «contiene» no sirve para esto.
    """

    #: El nombre del filtro (coincidencia exacta).
    filtro: str
    #: En cada fila de la respuesta, donde viene el id del cliente.
    campo_id: str
    #: Donde viene el estado del cliente, como texto.
    campo_estado: str
    #: Donde viene la caja a la que esta conectado. Vacio = no se compara.
    #: Su VALOR no sale del motor, pero SI sale un bit: si coincidio con la
    #: caja que escribio el tecnico (`otra_caja` contra `cancelado`, y solo de
    #: clientes que ya estan en un estado que libera). En la primera empresa
    #: es la caja; en otro proveedor ese campo puede ser una contraseña, y
    #: entonces esta comparacion es un oraculo de igualdad: dejalo vacio
    #: (revisor de PII, 02/12/2026).
    campo_caja: str = ""
    #: EL CENSO CON SMARTOLT Y DIRECCIONES (03/12/2026). Donde vienen el
    #: serial de la ONU y la direccion del cliente en cada fila. Vacio = esa
    #: señal no se calcula. Los dos se usan en memoria dentro del motor y no
    #: salen: ni el serial ni la direccion (ver censo_de_caja.censar).
    campo_sn_onu: str = ""
    campo_direccion: str = ""
    #: EL NOMBRE DEL CLIENTE, PARA LA OFICINA (03/12/2026, pedido del usuario:
    #: una columna con el nombre en la pantalla de censos). SI sale del motor,
    #: en `nombres` de cada precinto, hacia la plataforma; la app del tecnico
    #: no lo recibe y el log no lo lleva. Vacio = no sale.
    campo_nombre: str = ""

    #: Lo que `campo_nombre` NO puede ser (revisor de PII, 03/12/2026): lo que
    #: apunte ahi se muestra en la columna «Cliente», y una credencial o un
    #: documento no salen por ninguna lista. Partes de nombre, sin mayusculas.
    _NO_ES_UN_NOMBRE = ("password", "clave", "contrasen", "contraseñ", "cedula", "cédula",
                        "documento", "token", "secret")

    @model_validator(mode="after")
    def _con_nombres(self):
        if not self.filtro.strip() or not self.campo_id.strip() or not self.campo_estado.strip():
            raise ValueError("faltan 'filtro', 'campo_id' o 'campo_estado'")
        nombre = self.campo_nombre.lower()
        if any(parte in nombre for parte in self._NO_ES_UN_NOMBRE):
            raise ValueError(f"'campo_nombre' no puede apuntar a una credencial ni a un "
                             f"documento ('{self.campo_nombre}'): se muestra en pantalla")
        return self


class ParametrosDePon(Base):
    """Como se lee en ESTE proveedor en que puerto PON esta una ONU (03/12/2026).

    El censo de una caja llena busca el PON de los clientes activos y
    suspendidos de la caja: el que comparten casi todos es el de la caja, y un
    precinto en otro PON probablemente esta mal leido. Los nombres son del
    proveedor: en la primera empresa, SmartOLT `get_onu_details`.
    """

    #: El argumento de la herramienta que lleva el serial de la ONU.
    argumento_serial: str
    #: En la respuesta: la OLT (id estable), su nombre para mostrar, la
    #: tarjeta, el puerto, y el nombre de la caja si el proveedor lo tiene.
    campo_olt: str
    campo_nombre_olt: str = ""
    campo_tarjeta: str
    campo_puerto: str
    campo_caja: str = ""

    @model_validator(mode="after")
    def _con_nombres(self):
        if not all(x.strip() for x in (self.argumento_serial, self.campo_olt,
                                         self.campo_tarjeta, self.campo_puerto)):
            raise ValueError("faltan 'argumento_serial', 'campo_olt', 'campo_tarjeta' "
                             "o 'campo_puerto'")
        return self


class ParametrosDeTarea(Base):
    """Como se lee el estado de un trabajo que ESTE proveedor hace en segundo
    plano. Sirve para saber por que NO se creo algo; que SI se creo lo dice la
    lectura del propio recurso, nunca esto."""

    #: El parametro (de la URL) donde va el id de la tarea.
    identificador: str
    #: En la respuesta, donde viene el estado.
    campo_estado: str
    #: Los estados que significan «termino». OJO: terminar no es haber servido
    #: (medido: una tarea dice que termino bien con un error adentro).
    estados_terminada: list[str] = Field(default_factory=list)
    #: Los estados que significan «fallo, y no va a cambiar».
    estados_fallida: list[str] = Field(default_factory=list)
    #: Donde viene el MENSAJE de la tarea (27/11/2026), para decir por que
    #: fallo. Vacio = no se lee. `campo_estado` y este aceptan UN nivel
    #: ("Padre.Hijo"): medido ese dia, el primer proveedor anida todo en
    #: `task` ({"task": {"status": ..., "result": ...}}).
    campo_resultado: str = ""

    @model_validator(mode="after")
    def _con_nombre(self):
        if not self.identificador.strip() or not self.campo_estado.strip():
            raise ValueError("faltan 'identificador' o 'campo_estado'")
        if not self.estados_terminada and not self.estados_fallida:
            raise ValueError(
                "sin 'estados_terminada' ni 'estados_fallida' esta lectura "
                "nunca podria decir nada")
        return self


class Verificacion(Base):
    """
    Que medir despues de una accion, cuando, y que cuenta como confirmado.

    El tiempo NO se espera dentro del turno: la accion termina, el turno
    cierra, y la medicion se toma en el turno siguiente cuando ya paso
    'espera_segundos'. Bloquear al cliente minuto y medio mirando "escribiendo"
    para averiguar algo que el propio equipo tarda en resolver es peor
    atencion, no mejor.
    """
    comprobaciones: list[Comprobacion] = Field(default_factory=list)
    # Cuanto tiene que pasar antes de que la medicion signifique algo. Medirlo
    # antes solo produce un 'todavia no' caro.
    espera_segundos: int = 120
    # Cuantas veces se vuelve a medir antes de darla por no confirmada. Son
    # intentos de MEDICION, no de la accion: la accion se ejecuta una sola vez
    # (ver 'limite_por_conversacion').
    max_intentos: int = 3
    # Motivo con el que se escala si la verificacion no confirma. Vacio deja
    # la decision en manos del modelo, que es justo lo que esto viene a
    # evitar; el validador exige que el motivo exista en 'activar_si'.
    escalar_si_no_confirma: str = ""


class CondicionRevalidacion(Base):
    """
    Una condicion sobre lo que devuelve la lectura de revalidacion (§3.7).

    'campo' se busca en el resultado; 'operador' dice como se compara. El valor
    de comparacion viene de UNO de dos lados y nunca de los dos:

        valor                 un literal declarado aca
        valor_de_propuesta    el nombre de un argumento de la propuesta, para
                              "el estado actual es el MISMO que se vio al
                              proponer" -- comparar y cambiar. Sin esto, dos
                              operadores que aprueban a la vez pisan el cambio
                              del otro sin enterarse.
    """
    campo: str
    operador: Literal["igual_a", "distinto_de", "en", "no_en",
                      "menor_que", "mayor_que"] = "igual_a"
    valor: Any = None
    valor_de_propuesta: str | None = None

    @model_validator(mode="after")
    def _un_solo_origen(self):
        if (self.valor is None) == (self.valor_de_propuesta is None):
            raise ValueError(
                f"condicion sobre '{self.campo}': declara 'valor' O "
                f"'valor_de_propuesta', exactamente uno de los dos.")
        return self


class Revalidacion(Base):
    """
    La comprobacion que corre AL APROBAR, antes de ejecutar (§3.7).

    Es una lectura del MISMO catalogo -- no una URL suelta-- porque asi hereda
    credenciales, timeouts y el resto de las guardas que ya tiene una
    herramienta declarada. 'argumentos' toma sus valores de la propuesta con
    marcadores '{clave}'.
    """
    herramienta: str
    argumentos: dict[str, str] = Field(default_factory=dict)
    condiciones: list[CondicionRevalidacion] = Field(default_factory=list)


class Aprobacion(Base):
    """
    Lo que una herramienta aprobable tiene que declarar (§3.7).

    Los dos campos son obligatorios en el contrato. El validador que lo EXIGE
    todavia no se puede encender: activarlo hoy romperia la config vigente de
    Rapilink, que no los declara, y escribir esa config parte la medicion de
    razonamiento ON vs OFF (Q3). Asi que la regla se despliega en modo
    ADVERTENCIA -- ver Herramienta.advertencias_de_aprobacion().

    El paso a error va en el mismo cambio que activa la config nueva. Mientras
    tanto, una herramienta aprobable sin esto sigue el flujo de aprobacion
    actual MAS las guardas que no dependen de config: transicion condicionada,
    conversacion abierta y operador autenticado.
    """
    vigencia_minutos: int = Field(gt=0)
    revalidar: Revalidacion


class PoliticaDeclarada(Base):
    """
    Una politica de plataforma, atada a las lecturas de ESTE tenant.

    El motor no puede saber que 'consultar_cliente' se llama asi: eso es
    catalogo del tenant. Y el tenant no deberia reimplementar la regla: eso es
    plataforma. Asi que la regla vive en codigo, se elige por 'nombre', y aqui
    se dice con que herramientas de LECTURA alimentarla.

    Es la misma forma que 'aprobacion.revalidar' (§3.7): la herramienta declara
    que leer, el nucleo lo busca en el catalogo, y si no esta, no ejecuta.
    """
    #: Que politica de nucleo/facturacion/politicas.py aplicar.
    nombre: str
    #: rol logico -> nombre de una herramienta de SOLO LECTURA del catalogo.
    #: Cada politica declara que roles necesita; si falta uno, no se propone.
    lecturas: dict[str, str] = Field(default_factory=dict)


class Herramienta(Base):
    nombre: str
    # 'interno': no llama a ninguna API -- el motor la resuelve el mismo
    # (hoy, solo confirma_identidad). Sin endpoint/base_url a proposito, ver
    # el validador mas abajo.
    # 'web': entra al panel web del proveedor cuando su API no alcanza
    # (26/11/2026). Ver SesionWeb y PasoWeb, y nucleo/herramientas/web.py.
    tipo: Literal["http", "agregado", "sql", "webhook", "batch", "interno", "web"]
    descripcion: str = ""
    # QUE HACE, PARA UNA PERSONA  --  13/11/2026. 'descripcion' le habla al
    # MODELO ("LLAMA A ESTA HERRAMIENTA apenas consultar_senal_ont...") y la
    # pantalla de Agentes no tenia otra cosa que mostrar. Solo de
    # presentacion: no viaja al modelo. Vacio = la pantalla no inventa una.
    resumen: str = Field(default="", max_length=200)
    solo_lectura: bool = True
    roles_permitidos: list[str] = Field(min_length=1)
    requiere_confirmacion: bool = False
    # NO es lo mismo que 'requiere_confirmacion' -- ese campo lo exige el
    # validador de TODA escritura (mas abajo), asi que hoy lo declaran
    # herramientas deliberadamente autonomas (registrar_pago, activar_catv...)
    # solo para pasar la validacion, sin que nada las frene en tiempo de
    # ejecucion -- ver el comentario "no reactivar el gate sin discutirlo"
    # en tenants/rapilink.config.yaml. Reusar ese campo para un gate real
    # las hubiera roto a todas de un dia para el otro.
    #
    # 'aprobacion_humana' es el gate real, opt-in, agregado el 18/08/2026
    # con un caso concreto (crear/responder/actualizar tickets de WispHub):
    # el motor NO ejecuta la escritura, la guarda en
    # asistente.acciones_propuestas y le dice al modelo que quedo
    # pendiente. Solo se ejecuta de verdad cuando alguien la aprueba desde
    # /configuracion (ver nucleo/canales/api.py). Empieza en False para
    # todo lo existente -- no cambia el comportamiento de ninguna
    # herramienta que no la declare explicitamente.
    aprobacion_humana: bool = False
    #  LOS CAMINOS AUTONOMOS QUE SI PUEDEN EJECUTARLA  --  31/10/2026
    #  -------------------------------------------------------------
    #  Nombres de 'nucleo.seguridad.frontera.EXENCIONES'. Cada uno identifica
    #  UN camino de codigo que revisa la accion antes de pedirla, y que por eso
    #  no necesita que una persona la apruebe en el momento.
    #
    #  Hoy hay uno: 'cierre_de_orden_revisada' -- el Supervisor cierra el
    #  ticket de una orden de campo cuya revision (checklist, reporte,
    #  servicio, medicion y material) dio por buena en codigo.
    #
    #  Lo declara el TENANT y no el codigo porque es una decision de cada
    #  empresa hasta donde deja llegar a su Supervisor (CLAUDE.md §3.3). Sin la
    #  linea nada cambia: la herramienta sigue frenada para todo camino
    #  autonomo. Y no alcanza con ponerla -- el nombre tiene que existir
    #  tambien en el codigo, o la config no carga (validacion mas abajo).
    aprobacion_humana_salvo: list[str] = Field(default_factory=list)
    #  SI ESTA ACCION ES CRITICA  --  PRD §2 y §8.18, 02/11/2026
    #  ---------------------------------------------------------
    #  Critica = un error suyo puede danar a la empresa: mueve dinero, deja a un
    #  cliente sin servicio de forma que no vuelve sola o le da uno que no paga,
    #  afecta a muchos clientes, borra o expone datos, o compromete a la empresa
    #  con un tercero. Solo lo critico necesita a una persona.
    #
    #  Una accion con 'aprobacion_humana' que la empresa declara NO critica se
    #  promueve a autonoma sin esperar evidencia de aprobaciones -- si cumple
    #  las garantias en codigo (efecto verificable, previas), que siguen
    #  exigidas (nucleo/seguridad/autonomia_ganada.py::promover). La cadena de
    #  ejecucion no cambia: interruptor, techo, etapa, autorizacion,
    #  idempotencia, verificacion y degradacion sola.
    #
    #  True por omision: lo que no se declara se trata como critico (falla
    #  cerrado). Es de cada empresa porque cada una decide que le duele.
    critica: bool = True
    # =========================================================================
    #  CAPACIDADES QUE EL RECONCILIADOR BUSCA POR BANDERA
    # =========================================================================
    #  El reconciliador (T20) no puede pedir herramientas por nombre: cada
    #  empresa las llama como quiere. Las busca por estas banderas, y sin la
    #  bandera NO intenta el efecto -- falla cerrado y visible.
    #
    #  ⚠️ LAS CUATRO SON NUEVAS AQUI Y ANTES NO SE PODIAN DECLARAR. El modelo
    #  usa extra="forbid", asi que un YAML con 'busca_caso: true' fallaba la
    #  carga entera -- y el codigo de B4 ya lo leia con getattr(..., False),
    #  que devuelve False en silencio. O sea: la capacidad se consultaba, no
    #  se podia declarar, y nadie se enteraba. Encontrado al construir D28.
    #
    #  Que cada una sea una BANDERA y no un nombre fijo es lo que deja que el
    #  tenant elija el suyo sin tocar codigo -- mismo criterio que
    #  'invocable_por_servicio'.

    #: Busca un caso del CRM por su nombre exacto. La usa la reconciliacion de
    #: 'crear_caso' para adoptar el que ya existe en vez de crear un segundo.
    busca_caso: bool = False
    #: Agrega UNA persona al caso sin reemplazar a las demas (D28). Tiene que
    #: apuntar a un endpoint aditivo: uno que mande el conjunto entero borraria
    #: a los colaboradores que alguien sumo a mano.
    asigna_caso: bool = False
    #: Lee quienes figuran en el caso AHORA. Sin esto no se puede confirmar una
    #: asignacion, y una asignacion sin confirmar no se declara hecha.
    lee_asignados: bool = False
    #: Lista los perfiles de la organizacion en el CRM, para traducir el
    #: usuario durable de Dexter al perfil de alla POR ID.
    lee_perfiles: bool = False
    #: Lee UN caso del CRM y devuelve su 'status'. Es lo que permite cerrar sin
    #: escribir a ciegas (B6): medido contra el CRM real, un PATCH sobre un
    #: caso ya cerrado responde 200 y le reescribe la fecha de cierre. Sin esta
    #: capacidad, 'cerrar_caso' no se intenta -- queda visible y sin reintentos.
    lee_caso: bool = False
    #: Lee UN ticket del ISP por su id y devuelve su 'estado'. Sin esto,
    #: 'cerrar_ticket' no se intenta: un PUT sobre uno ya cerrado le corre
    #: 'fecha_fin' (medido, 21/09/2026).
    lee_ticket: bool = False
    #: Cambia el ESTADO de un ticket por PUT, mandando solo ese campo. NUNCA
    #: la que responde el ticket: esa publica un comentario en cada intento.
    cierra_ticket_estado: bool = False
    #: Lista tickets por ventana de fechas, para recuperar uno por su
    #: DEXTER_REF cuando el id se perdio (Q2.1). Tiene que aceptar
    #: 'fecha_creacion_0/_1', 'limit' y 'offset'.
    lista_tickets: bool = False
    # Vigencia y revalidacion (§3.7). El contrato las exige para toda
    # herramienta aprobable, pero el validador NO puede fallar todavia: la
    # config vigente de Rapilink no las declara, y escribirla parte la medicion
    # ON vs OFF (Q3). Hasta entonces esto es opcional y su ausencia se reporta
    # como advertencia -- ver advertencias_de_aprobacion().
    aprobacion: Aprobacion | None = None
    # Politica de plataforma que decide si esta accion se puede siquiera
    # PROPONER. Corre antes de crear la propuesta: no tiene sentido dejarle a
    # una persona una accion que de entrada no procede, y menos una que
    # aprobaria sin saber que no procedia.
    #
    # Es distinto de 'aprobacion.revalidar', y los dos hacen falta: la politica
    # mira si corresponde AHORA, la revalidacion vuelve a mirar cuando alguien
    # aprueba --porque entre las dos cosas pasa tiempo y el mundo se mueve.
    #
    # Ausente = sin politica, comportamiento de siempre. Ninguna herramienta la
    # declara hoy salvo las que lo digan explicitamente.
    politica: PoliticaDeclarada | None = None
    # 'irreversible' (M06-A, 21/09/2026): el efecto de esta herramienta no lo
    # puede deshacer el mismo sistema que lo produjo -- un reinicio no se
    # des-reinicia, un pago no se des-registra con otra llamada. Es el criterio
    # R3/R4 de tests/test_m10a_gobierno_frontera.py, y vive aca porque ahora
    # hay CODIGO que lo aplica: la frontera (nucleo/seguridad/frontera.py) no
    # deja salir una herramienta irreversible con otro permiso que el de la
    # puerta 'critica', que exige la cadena entera MAS una aprobacion humana
    # atada a la accion exacta (herramienta + argumentos + origen). Ver
    # nucleo/seguridad/aprobacion.py.
    #
    # Es un dato del tenant y no del nucleo porque que herramienta es
    # irreversible depende del catalogo de cada empresa -- el nucleo no conoce
    # 'reiniciar_ont'. El validador de abajo impide declararla sin
    # aprobacion_humana, o invocable por un servicio.
    irreversible: bool = False
    # 'nivel_autonomia' (M06-B, 21/09/2026): el nivel de autonomia que exige
    # esta herramienta para correr sin una persona. El techo de la empresa
    # (nucleo/seguridad/techo.py) tiene que alcanzarlo. Vacio = el de siempre:
    # 0 para una lectura, 2 para una escritura -- asi ninguna herramienta del
    # catalogo cambio de nivel al construirse el mecanismo.
    #
    # Es del CATALOGO, no de la llamada: el modelo no puede bajarlo pasando un
    # argumento, y ninguna herramienta puede cambiar el suyo (la config solo la
    # edita un administrador). 0..3 porque 3 es el tope de politica global; una
    # escritura no puede exigir 0, que es "observar".
    nivel_autonomia: int | None = Field(default=None, ge=0, le=3)
    # 'efecto_externo' (06/10/2026): si ejecutar esto cambia algo FUERA de
    # Dexter.
    #
    # NO ES LO MISMO QUE 'solo_lectura', Y CONFUNDIRLAS COSTO 15 DIAS
    # ---------------------------------------------------------------
    # 'solo_lectura' dice si la herramienta ESCRIBE. Esta dice DONDE. Son dos
    # preguntas distintas y hasta hoy habia una sola respuesta para las dos.
    #
    # La sincronizacion de tickets de WispHub escribe --crea el caso en el
    # CRM-- pero escribe en NUESTRA propia base, por nuestro propio backend
    # ('http://backend:8000/api' con IMPORTACION_API_TOKEN). Nada sale del
    # sistema: ningun cliente recibe un mensaje, ningun estado de un tercero
    # cambia. Es el espejo de una lectura -- guardar lo que ya se leyo.
    #
    # Aun asi caia en la compuerta de etapa de autonomia, que existe para
    # efectos sobre terceros, y el reloj no importo un solo ticket entre el
    # 21/09 y el 06/10: 49 candidatos esperando, cero avisos. Comparar con
    # 'responder_ticket_operativo', que va a '/api/tickets/{id}/respuesta/'
    # con WISPHUB_API_KEY -- ESA si le escribe a un tercero.
    #
    # EL DEFAULT ES True, Y ES FAIL-CLOSED. Una herramienta que no lo declara
    # se trata como externa, o sea exactamente como se trataba antes. La
    # exencion se pide; no se hereda.
    #
    # Lo lee 'nucleo/seguridad/frontera.py'. Acota UNA sola compuerta --la de
    # autonomia 2-- y ninguna otra: tenant, kill switch, techo, autorizacion
    # granular, auditoria e idempotencia siguen aplicando igual.
    efecto_externo: bool = True
    # Solo tiene efecto con aprobacion_humana=True. Texto con marcadores
    # '{clave}' que se rellenan con los argumentos YA resueltos (los mismos
    # que se le mandarian a la API) -- para que quien aprueba lea "Crear
    # ticket 'No Tiene Internet' para el servicio 1234" en vez del JSON
    # crudo. Si no se declara, o si falta algun marcador en los argumentos
    # resueltos, se usa un resumen generico -- nunca falla el turno por
    # esto.
    plantilla_resumen: str | None = None
    # {origen: destino} -- despues de resolver los argumentos, copia el
    # valor de 'origen' a 'destino'. Existe por un patron real de WispHub:
    # crear/editar un ticket exige mandar 'asunto' Y 'asuntos_default' (o
    # 'asunto_default' al editar) con el MISMO valor -- pedirle al modelo
    # que mande el mismo dato dos veces es pedirle que se equivoque dos
    # veces. El codigo lo duplica, el modelo elige una sola vez.
    espejar_campos: dict[str, str] = Field(default_factory=dict)
    # Claves de 'filtros_verificados' que el modelo tiene que completar SI o
    # SI -- van al 'required' del schema de function-calling que recibe el
    # modelo (antes, hardcodeado a [] para toda herramienta, sin excepcion:
    # ver motor.py). Nace de un hallazgo en vivo (19/08/2026): la
    # documentacion oficial de 'POST /api/tickets/' no marcaba 'tecnico' como
    # obligatorio, y WispHub lo rechazo con 400 ("Este campo es requerido")
    # recien al intentar crear un ticket real -- el mismo patron de "la doc
    # es una hipotesis" que ya costo tiempo con los filtros de lectura. Un
    # campo con valor fijo conocido (ej. 'estado' de un ticket nuevo) va en
    # 'argumentos_fijos' en vez de aca -- 'requeridos' es solo para lo que
    # el modelo tiene que decidir.
    requeridos: list[str] = Field(default_factory=list)
    # Argumento_de_la_llamada -> atributo de la sesion verificada. El modelo
    # NUNCA propone estos valores (aunque los pida en el mensaje): el motor
    # los sobrescribe siempre con lo que haya en la sesion. Existe para que
    # un cliente_final no pueda pedir, via inyeccion de prompt, el servicio
    # de otro id_cliente -- la identidad la resuelve la verificacion, no el
    # modelo. Ej.: {'id_servicio': 'id_cliente'}.
    inyectar_sesion: dict[str, str] = Field(default_factory=dict)
    # Claves de 'inyectar_sesion' SIN LAS CUALES la llamada no puede salir.
    #
    # La inyeccion OMITE un valor vacio en vez de mandarlo nulo, por una razon
    # buena y verificada: WispHub responde 400 a {"interfaz": null} pero acepta
    # que el campo no venga. Para un campo opcional como 'interfaz_lan' eso es
    # exactamente lo correcto.
    #
    # Para un campo de IDENTIDAD es lo contrario, y ahi la misma regla abre un
    # agujero: omitir 'id_servicio' no consulta "el servicio de nadie", consulta
    # SIN FILTRO -- y una consulta sin filtro devuelve el universo entero con
    # cara de respuesta exitosa. Medido el 27/08/2026 en produccion: un numero
    # de WhatsApp que no es cliente de nadie disparo 'consultar_mi_servicio' con
    # la sesion sin verificar y trajo 300 filas de 7.356 clientes, con
    # 'exito: True' en la traza y sin una sola senal de que algo anduviera mal.
    #
    # Las herramientas cuyo campo va en la RUTA ('/clientes/{id_servicio}/ping/')
    # ya fallaban cerradas por la guarda de 'endpoint sin resolver' de
    # nucleo/herramientas/http.py. Pero eso es un accidente afortunado de como
    # quedo escrito el endpoint, no una decision: la misma herramienta con el
    # id como parametro de consulta no tenia ninguna proteccion. Esto lo vuelve
    # explicito, y deja de depender de donde caiga el dato en la URL.
    inyectados_obligatorios: list[str] = Field(default_factory=list)
    # Lo que devuelve no es de ningun cliente (un catalogo de planes, una
    # cobertura): un agente de clientes que NO verifica identidad la puede
    # tener. Sin esta marca, el editor no deja darsela a uno de esos agentes
    # (nucleo/config/editor.py::_comprobar_sin_verificar): sin verificacion el
    # motor baja el nivel exigido a 0, y una consulta de datos queda abierta a
    # cualquier numero. Agregado 04/11/2026, cuando el formulario empezo a
    # poder apagar la verificacion. Lo decide quien conoce la herramienta, en
    # el archivo -- no la pantalla.
    apta_sin_verificar: bool = False
    # La escribio el modelo en un chat (herramientas propuestas) y entro al
    # catalogo cuando un ADMIN aprobo el pedido. Sus comprobaciones y previas
    # tambien las escribio el modelo, y nadie las reviso: con esta marca la
    # pantalla no la puede declarar no critica (editor._mutar_criticidad).
    # La saca, en el archivo, quien revisa la herramienta. Auditoria M2,
    # 04/11/2026.
    nacio_de_propuesta: bool = False
    # Marca esta herramienta como un METODO DE VERIFICACION DE IDENTIDAD, no
    # una consulta de datos. Cambia el comportamiento del motor:
    #   - se ofrece SIEMPRE, aunque la sesion no este verificada todavia (es
    #     justamente como se verifica) -- nunca pasa por el filtro de nivel.
    #   - el modelo SI propone el argumento en 'campo_busqueda' (viene del
    #     cliente, ej. su cedula) -- es la unica excepcion a que el modelo
    #     nunca proponga identificadores.
    #   - la respuesta NO se filtra ni se muestra como dato: el motor la usa
    #     para decidir verificado/ambiguo/no-encontrado y arma el mensaje el
    #     mismo, nunca deja pasar el registro crudo hacia el modelo.
    verifica_identidad: bool = False
    # Campo de la API por el que se busca (ej. 'cedula'). Requerido si
    # verifica_identidad=True.
    campo_busqueda: str | None = None
    # Segunda etapa de verificacion: cierra (o descarta) lo que
    # verifica_identidad dejo pendiente -- ver Sesion.id_cliente_pendiente.
    # No llama a ninguna API (tipo 'interno'): el motor solo lee el
    # 'confirma' (bool) que propone el modelo -- la unica otra excepcion,
    # junto con campo_busqueda, a que el modelo nunca proponga datos de
    # identidad, porque este SI es un booleano sobre lo que el CLIENTE
    # respondio, no un identificador.
    confirma_identidad: bool = False
    # Tipo 'interno', igual que confirma_identidad: no llama a ninguna API,
    # el motor solo cambia que ROL atiende el resto de la conversacion. El
    # modelo SI propone 'area' -- es la unica info que aporta, y esta
    # acotada por el enum de 'areas_destino', nunca libre. Ver
    # nucleo/modelo/motor.py::_ejecutar_derivacion.
    deriva_rol: bool = False
    # Nombres de rol (del mismo tenant, orientado_a=cliente_final) a los que
    # esta herramienta puede derivar. Requerido si deriva_rol=True -- sin
    # esto no hay que ofrecerle al modelo, no hay forma de armar el enum del
    # esquema ni de validar la derivacion en codigo.
    areas_destino: list[str] = Field(default_factory=list)
    # Tipo 'interno', igual que confirma_identidad: no llama a ninguna API,
    # el motor filtra TenantConfig.planes_venta por la localidad que
    # propone el modelo (via 'filtros_verificados', igual que cualquier
    # filtro comun -- no hace falta una excepcion nueva a "sin argumentos
    # libres", solo lee un valor ya acotado por esa lista). Ver
    # nucleo/modelo/motor.py::_ejecutar_consulta_planes_venta.
    consulta_planes_venta: bool = False
    # Tipo 'interno', misma familia que el anterior: leen config que ya esta
    # en memoria del turno, sin red y sin datos de cliente, asi que tampoco
    # pasan por el gate de identidad -- que servicios vende la empresa y que
    # canales trae la TV es igual para todo el mundo, lo pregunte un
    # prospecto o un suscriptor.
    #
    #   consulta_servicios_ofrecidos -> TenantConfig.servicios_ofrecidos
    #   consulta_parrilla            -> TenantConfig.parrilla_canales, y
    #                                   ademas RESUELVE el nombre que escribio
    #                                   el cliente contra la parrilla (ver
    #                                   nucleo/modelo/motor.py)
    consulta_servicios_ofrecidos: bool = False
    consulta_parrilla: bool = False
    #   consulta_guias_tv            -> TenantConfig.guias_tv, y ademas
    #                                   RESUELVE cual guia corresponde: la de
    #                                   la marca, la general, o la unica de
    #                                   TDT. Esa eleccion es de CODIGO y no
    #                                   del modelo -- ver GuiaTV.
    consulta_guias_tv: bool = False
    # Tipo 'interno': entrega los PASOS de un procedimiento de la empresa
    # (asistente.habilidades) cuando el agente lo pide por su codigo.
    #
    # El indice -- que habilidades existen y CUANDO usar cada una -- ya viaja
    # en el prompt de cada turno; esta herramienta trae el cuerpo. Es
    # divulgacion progresiva: el indice es barato y va siempre, los pasos se
    # pagan solo cuando de verdad hacen falta.
    #
    # No revela ningun dato de cliente: un procedimiento no menciona a nadie.
    # Por eso, igual que consulta_planes_venta, no pasa por el gate de
    # identidad -- si pasara, un agente de cara al cliente no podria leer el
    # procedimiento que le dice COMO pedir la verificacion.
    #
    # El permiso por rol NO se resuelve aca sino en el catalogo, contra
    # habilidades.roles_permitidos: quien puede cargar cada procedimiento es
    # dato del tenant, no del catalogo de herramientas.
    # Ver nucleo/habilidades/catalogo.py y motor.py::_ejecutar_carga_habilidad.
    carga_habilidad: bool = False
    # Tipo 'interno': entrega fragmentos del corpus. Convierte la
    # documentacion en una HERRAMIENTA en vez de una precarga del prompt.
    #
    # POR QUE. Hasta ahora el corpus se inyectaba en el historial ANTES de la
    # primera llamada al modelo, asi que el modelo nunca decidia si lo queria:
    # ya lo tenia puesto cuando llegaba a decidir. El corpus no le ganaba a
    # las herramientas en una eleccion -- llegaba antes de que la eleccion
    # existiera.
    #
    # Medido (03/09/2026) sobre el set etiquetado: tres de los cuatro
    # fragmentos de mayor similitud entre los que NO deberian entrar eran
    # preguntas con respuesta exacta disponible en una herramienta.
    #
    #   0.488  "cuanto cuesta el plan mas caro"      -> consultar_planes_venta
    #   0.411  "cual es el saldo de la cedula X"     -> consultar_facturas
    #   0.367  "cuantos clientes activos tenemos"    -> contar_clientes
    #
    # Ningun umbral los separa: la similitud legitima mas baja (0.343) esta
    # por debajo del ruido mas alto. No es un problema de calibracion, es que
    # una fuente se salteaba la decision.
    #
    # Como herramienta, la documentacion compite en igualdad con el resto: la
    # misma eleccion, el mismo momento, el mismo criterio -- y esa eleccion es
    # justamente la operacion que el modelo hace bien (100% en banco de
    # pruebas, cero errores de seleccion en 60 dias de produccion).
    #
    # MIENTRAS UN ROL NO DECLARE ESTA HERRAMIENTA, el corpus se le sigue
    # precargando como siempre. Es a proposito: deja migrar tenant por tenant
    # y rol por rol, y volver atras sin tocar codigo.
    # Ver nucleo/modelo/motor.py::_ejecutar_consulta_documentacion.
    consulta_documentacion: bool = False
    # Marca esta herramienta (tipicamente 'agregado' sobre 'clientes', ej.
    # contar_clientes) como la FUENTE del sync de localidades -> zona real
    # (ver LocalidadZona mas abajo). El motor nunca la corre durante una
    # conversacion -- solo nucleo/herramientas/localidades.py::sincronizar(),
    # bajo demanda desde /configuracion/localidades/sincronizar. Reusa
    # base_url/endpoint/auth_ref que la herramienta ya declara, sin duplicar
    # esa config para un job aparte.
    sincroniza_localidades: bool = False
    # Marca esta herramienta como la FUENTE de la ocupacion de direcciones IP
    # (que /24 tiene tomado que ultimo octeto). Mismo listado que el sync de
    # localidades y misma forma de job: no corre en una conversacion, solo
    # `nucleo/herramientas/ocupacion_ip.py::sincronizar()`.
    #
    # BANDERA PROPIA Y NO REUSAR 'sincroniza_localidades': son dos jobs con
    # dos destinos distintos, y si uno se apaga el otro tiene que seguir. El
    # valor de fabrica es False: desplegar este codigo no empieza a recorrer
    # 7.000 clientes de nadie.
    sincroniza_ocupacion_ip: bool = False
    #: Marca las DOS herramientas del precio de un plan: el listado que da los
    #: ids y el detalle que da el precio. Son dos porque el proveedor las
    #: separo asi --medido el 07/10/2026: el listado no trae precio-- y una
    #: sola no alcanza.
    #:
    #: 'listado' | 'detalle' | '' (no participa). Es texto y no un bool por eso
    #: mismo: con dos banderas habria que recordar que nunca esten las dos.
    sincroniza_precio_plan: str = ""
    # Las dos que mantienen al dia el ticket del sistema operativo del ISP: una
    # copia ahi lo que se le respondio al cliente, la otra lo cierra. Ver
    # nucleo/seguimiento/operativo.py.
    #
    # Son DOS herramientas y no una con un parametro, porque el codigo de
    # estado ('en progreso', 'cerrado') es del proveedor y va en
    # 'argumentos_fijos' de cada una -- el motor no puede conocer esos numeros.
    # Como se comprueba que esta accion produjo su efecto. Ver
    # nucleo/seguimiento/verificacion_accion.py.
    #
    # Existe porque una herramienta de escritura confirma que el COMANDO SE
    # MANDO, no que sirvio: 'Device reboot command sent' llega en medio
    # segundo y el equipo tarda minutos en volver. Sin esto, lo unico que
    # separaba "se mando" de "funciono" era que el modelo leyera bien esa
    # palabra.
    verificacion: Verificacion | None = None
    responde_ticket_operativo: bool = False
    cierra_ticket_operativo: bool = False
    #: Escribe la ubicacion GPS del EQUIPO del cliente, con la latitud y la
    #: longitud en campos SEPARADOS.
    #:
    #: Dos marcas y no una, porque los dos sistemas de un mismo ISP pueden
    #: guardar la ubicacion de forma distinta y el motor no puede adivinar
    #: cual: medido el 10/11/2026, uno pide `latitude`/`longitude` como dos
    #: strings y el otro UN solo campo de texto `"lat,lon"`. Quien escribe en
    #: los dos convierte, y eso tiene que estar declarado en la configuracion
    #: --no deducido de un nombre de herramienta, que seria conocer al cliente
    #: desde el nucleo--.
    escribe_coordenada_equipo: bool = False
    #: Escribe la ubicacion GPS del SERVICIO del cliente, en UN solo campo de
    #: texto con la forma `"lat,lon"`. Ver la marca de arriba.
    escribe_coordenada_servicio: bool = False
    #: Como se llaman los parametros de la ubicacion en este proveedor.
    #: Obligatorio cuando la herramienta declara una de las dos marcas de
    #: arriba: sin esto el motor tendria que adivinar los nombres.
    parametros_de_coordenada: ParametrosDeCoordenada | None = None
    #: EL ALTA DE UN CLIENTE DESDE LA APP DE CAMPO  --  25/11/2026
    #: Tres marcas, una por cada cosa que el motor necesita del proveedor para
    #: crear un cliente sin conocerlo: crearlo, preguntar que cliente tiene
    #: una IP, y leer el estado de un trabajo en segundo plano. Las tres se
    #: buscan POR SU MARCA (`nucleo/seguimiento/alta_de_cliente.py`).
    #:
    #: NINGUNA es una herramienta del modelo: los datos de un alta son los de
    #: una persona (documento, domicilio) y los pone el contrato que firmo,
    #: no una conversacion. La llama el backend, por una ruta propia y por la
    #: puerta humana.
    crea_cliente: bool = False
    parametros_de_alta: ParametrosDeAlta | None = None
    busca_cliente_por_ip: bool = False
    parametros_de_busqueda_por_ip: ParametrosDeBusquedaPorIp | None = None
    #: EL CENSO DE UNA CAJA LLENA (02/12/2026): de quien es un precinto. La
    #: dispara el backend cuando el tecnico manda el censo; no el modelo.
    busca_cliente_por_precinto: bool = False
    parametros_de_busqueda_por_precinto: ParametrosDeBusquedaPorPrecinto | None = None
    #: Y EN QUE PUERTO PON ESTA LA ONU de un cliente (03/12/2026), para el
    #: mismo censo. Solo lee; no es de ningun agente.
    lee_pon_de_onu: bool = False
    parametros_de_pon: ParametrosDePon | None = None
    lee_tarea: bool = False
    parametros_de_tarea: ParametrosDeTarea | None = None
    #: Pasa a cliente una instalacion (26/11/2026). La escritura que da
    #: servicio: solo por la puerta humana, la de quien valido.
    activa_servicio: bool = False
    parametros_de_activacion: ParametrosDeActivacion | None = None
    #: Completa al cliente recien activado con el costo y el serial
    #: (26/11/2026). Escribe: solo por la puerta humana de quien aprobo.
    completa_cliente_activado: bool = False
    parametros_de_completar: ParametrosDeCompletar | None = None
    #: EL PANEL WEB (26/11/2026), solo con tipo 'web': como se entra, que pasos
    #: se dan y que argumentos llegan desde el codigo (los {huecos} de las
    #: rutas y los archivos). Ver SesionWeb.
    sesion_web: SesionWeb | None = None
    pasos_web: list[PasoWeb] = Field(default_factory=list)
    argumentos_web: list[str] = Field(default_factory=list)
    #: EL CONTRATO DEL PROVEEDOR (26/11/2026): el cliente firma el contrato del
    #: proveedor, no uno de Dexter. Tres herramientas 'web', cada una con su
    #: marca; el motor las encuentra por la marca (nucleo/seguimiento/
    #: contrato_del_proveedor.py). Los NOMBRES de sus argumentos y de lo que
    #: leen son el vocabulario del motor -- como se llama cada cosa en el panel
    #: va en sus pasos:
    #:   prepara_contrato_del_proveedor: argumentos id_servicio y archivos,
    #:     lee contrato_id. Escribe.
    #:   da_enlace_de_firma: argumentos usuario e id_servicio, lee enlace.
    #:   lee_firma_del_contrato: argumento contrato_id, lee firmado (si/no).
    prepara_contrato_del_proveedor: bool = False
    da_enlace_de_firma: bool = False
    lee_firma_del_contrato: bool = False
    #:   sube_documentos_del_cliente: argumentos usuario y archivos. Escribe:
    #:     las fotos del trabajo en los archivos del cliente (26/11/2026).
    sube_documentos_del_cliente: bool = False
    #: Crea el ticket del ISP que respalda una escalada. La usa la cola de
    #: efectos externos (B4), que le embebe un DEXTER_REF en la descripcion
    #: para poder recuperarlo si el id se pierde (Q2.1).
    crea_ticket_operativo: bool = False
    # La que cierra el caso en el CRM. Misma idea: el motor no sabe con que
    # palabra cierra un caso cada CRM ('Closed' aqui), eso va en la config.
    cierra_caso: bool = False
    # La que le avisa al caso del CRM que una persona le contesto al cliente
    # desde la Bandeja: es su primera respuesta si no habia otra anterior. La
    # ejecuta el codigo (operativo.sellar_primera_respuesta) cuando la
    # respuesta fue ACEPTADA para entrega, nunca el modelo.
    sella_primera_respuesta: bool = False
    # La que ata un caso de Dexter al ticket que se le acaba de crear en el
    # sistema del ISP (ver nucleo/seguimiento/ticket_desde_dexter.py). Sin
    # ella no se crea el ticket: uno sin atar lo importaria como caso nuevo.
    vincula_caso_externo: bool = False
    # La herramienta que le adjunta un archivo a un ticket YA creado en el
    # sistema del ISP -- el documento de "Nuevo ticket" (27/10/2026). Sin ella
    # el ticket se crea igual y el archivo queda solo en el CRM.
    adjunta_archivo_ticket: bool = False
    #: AUTORIZAR UNA ONU DESDE LA APP DE CAMPO  --  26/11/2026. Cuatro marcas:
    #: buscar la ONU que espera (por su serial), autorizarla, leerla para
    #: confirmar, y listar las zonas de la red. Se buscan POR SU MARCA
    #: (`nucleo/seguimiento/activar_onu.py`). Ninguna es del modelo: la
    #: dispara un tecnico, por la ruta propia y la puerta humana.
    busca_onu_sin_autorizar: bool = False
    autoriza_onu: bool = False
    parametros_de_onu: ParametrosDeOnu | None = None
    lee_onu: bool = False
    lista_zonas_de_red: bool = False
    #: La que lista los perfiles de velocidad del proveedor (27/11/2026). Solo
    #: lee; con ella se comprueba el perfil antes de autorizar y la empresa
    #: elige el de cada plan en Programacion.
    lista_perfiles_de_velocidad: bool = False
    #: La que lista el PERSONAL del proveedor (28/11/2026). Solo lee; con ella
    #: la empresa elige que usuario del proveedor es cada tecnico, y el motor
    #: comprueba ese usuario antes de escribirlo en la ficha: el proveedor
    #: acepta un id que no existe con un 200 y lo descarta en silencio
    #: (medido, skill de WispHub).
    lista_personal: bool = False
    #: Como se llaman alla el id y el nombre (por defecto, `id` y `nombre`).
    personal: PersonalDelProveedor | None = None
    #: El pedido va como formulario (`application/x-www-form-urlencoded`) y
    #: no como JSON: lo exige, por ejemplo, la autorizacion de una ONU en
    #: SmartOLT (su OpenAPI, 26/11/2026). Excluye `multipart`.
    form_urlencoded: bool = False
    #: Cuanto esperar la respuesta, si no alcanza el tope general (15 s).
    #: Autorizar una ONU «tarda decenas de segundos», segun el proveedor.
    timeout_segundos: int | None = Field(default=None, ge=1, le=180)
    # La que lee el catalogo COMPLETO de asuntos de ticket del ISP, para que
    # "Nuevo ticket" ofrezca todos y no solo los de 'tickets_desde_dexter'
    # (28/10/2026). Se recorre la respuesta y vale toda cadena que venga en
    # una lista: el motor no sabe como llama cada proveedor a ese campo.
    lista_asuntos_ticket: bool = False
    # Nombres de campo en la respuesta cruda del proveedor -- configurables
    # por tenant para no hardcodear el vocabulario de un proveedor puntual
    # (WispHub llama 'localidad' y 'zona') en nucleo/. 'campo_zona_sync'
    # espera un objeto anidado {id, nombre}, igual forma que 'zona'/'router'
    # de WispHub.
    campo_localidad_sync: str = "localidad"
    campo_zona_sync: str = "zona"
    # Que columna del listado trae la direccion IP del cliente. Como las dos
    # de arriba: el nombre vive en la config porque es del proveedor, y
    # `nucleo/` no conoce ninguno.
    campo_ip_sync: str = "ip"
    # Excepcion CUARTA a "el modelo nunca propone argumentos libres" (las
    # otras tres: campo_busqueda de verifica_identidad, 'confirma' de
    # confirma_identidad, 'area' acotada de deriva_rol). Esta SI necesita ser
    # libre: el asistente de configuracion guiada (CLAUDE.md, "la proxima
    # empresa que se conecte no deberia necesitar una sesion de codigo")
    # existe justamente para que un ADMIN describa una API que nucleo/ no
    # conoce todavia. La seguridad no viene de restringir el argumento sino
    # de tres capas alrededor: nucleo/herramientas/sondeo.py bloquea SSRF
    # (nunca una IP privada/interna), la clave de auth se referencia por
    # NOMBRE (auth_ref) y se resuelve server-side -- nunca pasa por el
    # modelo -- y nada de lo sondeado se activa sin aprobacion humana (ver
    # propone_herramienta).
    sondea_api: bool = False
    # Quinta excepcion: guarda el borrador de Herramienta que arma el ADMIN
    # despues de sondear, en asistente.herramientas_propuestas -- 'pendiente'
    # hasta que alguien lo apruebe desde /configuracion-guiada. El modelo
    # nunca escribe directo al catalogo real, aunque sea el mismo ADMIN
    # quien esta charlando -- ver nucleo/canales/api.py, aprobar_propuesta().
    propone_herramienta: bool = False
    # NO es una excepcion a "el modelo nunca propone argumentos libres" --
    # toma CERO argumentos del modelo, solo 'sn_onu' via inyectar_sesion,
    # igual que consultar_senal_ont. Encadena dos llamadas a SmartOLT
    # (resolver OLT/board/port de la ONU, despues consultar incidentes
    # activos de esa OLT) y calcula el veredicto en codigo -- PRD SS12.5, el
    # modelo nunca compara board/port a mano. Ver
    # nucleo/herramientas/incidentes.py y la skill smartolt-api (seccion
    # get_outage_pons) para el porque y la verificacion en vivo.
    detecta_incidente: bool = False

    # EL DIAGNOSTICO POR SERVICIO, que existe por una razon de SEGURIDAD y no
    # de comodidad.
    #
    # Las herramientas de ONU exigen 'sn_onu' INYECTADO desde la sesion
    # verificada: el modelo no puede elegir de que equipo pregunta. Esa garantia
    # es correcta y no se toca. Pero deja fuera a todo llamador SIN sesion -- el
    # Supervisor NOC entra por '/interno/herramienta/' con 'sesion=None' a
    # proposito, asi que no puede diagnosticar ningun equipo.
    #
    # La salida facil habria sido dejar que el modelo pase el serial y
    # mostrarselo en la ficha del cliente. Los dos cambios JUNTOS reconstruyen
    # el ataque que la inyeccion evita: ver seriales + poder pasarlos =
    # consultar el equipo de cualquiera.
    #
    # Esta herramienta recibe 'id_servicio' --que SI es un argumento legitimo y
    # verificado del modelo-- y resuelve el equipo adentro, sin devolver nunca
    # el serial. Ver nucleo/herramientas/diagnostico_servicio.py.
    diagnostica_servicio: bool = False

    # Con QUE herramienta del MISMO catalogo se resuelve el equipo de un
    # servicio. Se nombra una herramienta en vez de escribir aqui el segundo
    # proveedor: resolver el serial es WispHub y diagnosticar es SmartOLT, dos
    # URLs y dos credenciales, y 'nucleo/' no conoce a ninguno (CLAUDE.md
    # §3.1). Si el ISP cambia de proveedor de clientes, cambia este nombre en
    # la configuracion y el codigo no se toca.
    resolver_equipo_con: str = ""

    # LA LECTURA DE FLOTA, que es OTRA COSA que 'detecta_incidente'.
    #
    # 'detecta_incidente' PARTE DE UN CLIENTE: exige 'sn_onu' y contesta si
    # la falla de esa persona es aislada o compartida. Esta no parte de
    # nadie: descubre las OLTs con 'get_olts' y pregunta por los PON
    # anormales de cada una. Es lo que necesita el Supervisor NOC para ver
    # la red ANTES de que alguien abra un ticket.
    #
    # Las OLTs se DESCUBREN. No hay lista fija en la configuracion: se
    # intento una vez y se revirtio, porque una lista fija se queda vieja
    # sin que nadie lo note y el dia que la empresa agrega una OLT el
    # Supervisor dejaria de verla y no lo diria.
    #
    # Ver nucleo/herramientas/flota.py.
    detecta_caidas_flota: bool = False
    # Tipo 'interno' tambien: resume el historial de caidas del enlace en un
    # veredicto ya calculado en vez de entregar la lista cruda de eventos.
    # Ver nucleo/herramientas/estabilidad.py.
    resume_estabilidad: bool = False
    # Tipo 'interno' tambien: valida un pedido de cambio de red inalambrica
    # (nombre y/o clave) ANTES de que salga hacia una persona, y deja en la
    # traza que se pidio -- de ahi sale el asunto con el que entra el ticket.
    # No cambia nada en ningun equipo. Ver nucleo/herramientas/wifi.py.
    valida_pedido_wifi: bool = False
    # Tipo 'interno' tambien: junta lo que el cliente reporto sobre un
    # comprobante de pago (valor, fecha, referencia, medio) y fuerza que un
    # colaborador humano lo revise -- NUNCA registra el pago ni reconecta
    # nada. El modelo no tiene vision (ver DESPLIEGUE.md): esta herramienta
    # nunca recibe "lo que dice la imagen", solo lo que el cliente escribio.
    # Ver nucleo/herramientas/pagos.py. Agregado en Fase #7 (03/09/2026).
    reporta_comprobante_pago: bool = False

    # Tipo 'interno': el ESTADO DE CUENTA de quien esta en la sesion -- cuantas
    # facturas debe y cuanto suman -- calculado en CODIGO. Existe porque la ficha
    # del cliente trae un 'saldo' que no es lo que debe (medido el 07/11/2026: un
    # cliente con una factura pendiente aparecia con saldo 0.00) y el agente de
    # cobro repetia ese numero. Ver nucleo/herramientas/cuenta.py.
    #
    # Nombra DOS herramientas del mismo catalogo en vez de escribir aqui un
    # proveedor: la que lee la ficha ('resolver_cliente_con') y la que lista
    # las facturas ('facturas_con'). 'cuenta' dice como se llaman, en ESE
    # proveedor, los cuatro datos que hacen falta: el campo de la ficha que
    # identifica al cliente en las facturas ('usuario'), el filtro de facturas
    # que lo recibe ('filtro'), y los campos 'total', 'saldo' y 'vencimiento'.
    # El modelo no pasa ningun identificador: sale de 'inyectar_sesion'.
    calcula_estado_de_cuenta: bool = False
    resolver_cliente_con: str = ""
    facturas_con: str = ""
    cuenta: dict[str, str] = Field(default_factory=dict)
    # El estado de cuenta para un COLABORADOR: el mismo calculo, pero el
    # 'id_servicio' lo pasa el modelo (el colaborador atiende a un cliente y dice cual)
    # en vez de salir de una sesion verificada. Es la misma regla que protege a la
    # version de clientes puesta al reves, asi que el esquema la ata a tres cosas:
    # solo roles orientados a colaborador (un cliente que pudiera pasar un id
    # pediria la cuenta de otro), el id declarado como argumento verificado y
    # requerido, y NO invocable por un servicio. Ver nucleo/herramientas/cuenta.py.
    cuenta_de_colaborador: bool = False
    # Tipo 'interno': con QUE puede pagar un cliente -- el link y los otros medios de
    # pago (un punto fisico con su convenio, una cuenta) --, tal como la empresa los
    # cargo en Configuracion -> Pagos. No llama a ningun proveedor: lee dos variables
    # de la empresa ('cuenta.link_de_pago' y 'cuenta.medios_de_pago' dicen CUALES).
    # Existe aparte del estado de cuenta porque un cliente verificado que pregunta
    # DONDE pagar tiene derecho a la respuesta aunque no deba nada, y porque asi
    # funciona aunque el proveedor de facturas este caido. Sigue exigiendo la sesion
    # verificada ('id_servicio' inyectado): lo que se protege es quien pregunta, no el
    # dato, que es igual para todos. Ver nucleo/herramientas/cuenta.py.
    entrega_medios_de_pago: bool = False
    # Tipo 'interno': el horario de atencion de la empresa, ya calculado ('abierto_ahora' y
    # 'proxima_apertura' los decide el codigo). Lee el calendario laboral que la empresa carga
    # en Configuracion -> Horario laboral por la herramienta http que nombra 'calendario_con'
    # (solo lectura): no es una segunda fuente de horarios. Es informacion publica, igual para
    # todos, asi que NO exige sesion verificada ni inyecta nada. Ver nucleo/herramientas/horario.py.
    entrega_horario_de_atencion: bool = False
    calendario_con: str = ""

    # --- http / agregado ---
    # No es secreto (no dispara el barrido de _barrer_secretos): es dato de
    # tenant igual que 'endpoint', solo que compartido por varias
    # herramientas del mismo proveedor. Literal en el YAML -- sirve para una
    # API cuyo dominio es el MISMO para cualquier empresa (WispHub, BottleCRM
    # self-hosted). Para una API donde el dominio VARIA por empresa (ej.
    # SmartOLT: '{subdominio}.smartolt.com', uno distinto por ISP), usar
    # 'base_url_ref' en su lugar -- este software es SaaS multi-tenant, y un
    # dato asi no puede quedar fijo en un archivo que solo un desarrollador
    # edita: la proxima empresa que se conecte tiene que poder cargarlo desde
    # la pantalla de ajustes, no pedir una sesion de codigo.
    base_url: str | None = None
    # El NOMBRE de una variable en TenantConfig.variables_tenant -- mismo
    # patron que 'auth_ref' apunta a un secreto, pero esto NO es secreto
    # (dominio, subdominio, ID de cuenta): se guarda en texto plano en la
    # config del tenant, editable desde /configuracion/variables. Si se
    # declara, el ejecutor resuelve el 'base_url' real desde ahi en el
    # momento de la llamada -- 'base_url' arriba queda sin usar.
    base_url_ref: str | None = None
    # El NOMBRE de una variable de 'variables_tenant' cuyo valor se le entrega
    # al modelo SOLO si esta herramienta se ejecuto y no fallo.
    #
    # Existe para un caso concreto: hay datos que el asistente puede dar, pero
    # NO antes de haber dejado registro de algo. El primero fue el link del
    # formulario de contratacion -- estaba en el prompt del rol de ventas, asi
    # que el modelo lo repartia a quien quisiera y la solicitud no quedaba
    # anotada en ningun lado. Un prospecto que no llenaba el formulario no
    # habia existido nunca, y nadie podia llamarlo.
    #
    # Pedirselo al prompt ("registra antes de dar el link") no alcanza: el
    # prompt es guia, nunca la garantia (PRD 7.4). Sacando el dato del prompt
    # y devolviendolo aca, el modelo NO PUEDE entregarlo sin haber ejecutado la
    # herramienta, porque no lo tiene. Es la misma idea que 'auth_ref': el
    # valor no vive donde el modelo lo ve.
    #
    # Generico a proposito -- guarda el NOMBRE de la variable, no el dato. El
    # nucleo no sabe que existe un formulario ni una empresa que lo use.
    entrega_variable: str | None = None
    # El nombre de un campo de la RESPUESTA de esta herramienta que TIENE que
    # aparecer en lo que el asistente le escribe al cliente. Si la herramienta
    # salio bien y ese valor no esta en el texto, el motor lo agrega.
    #
    # No es cosmetico. Medido el 02/09/2026: en una de cada dos corridas, el
    # modelo registraba la solicitud y contestaba "listo, ya te llega el link
    # del formulario"... sin el link. La herramienta habia funcionado, el link
    # existia, y el cliente se quedaba esperando algo que nunca llegaba -- el
    # peor final posible, porque todo el sistema hizo bien su trabajo.
    #
    # Se resuelve en codigo y no pidiendoselo al prompt porque "pegalo en el
    # mensaje" ya estaba dicho y aun asi fallaba la mitad de las veces. El
    # prompt es guia, nunca la garantia (PRD 7.4).
    campo_obligatorio_en_respuesta: str | None = None
    # Si OTRO servicio del despliegue puede pedirle al motor que ejecute esta
    # herramienta, via POST /interno/herramienta/<nombre>.
    #
    # Existe porque la credencial de WispHub vive SOLO en el motor, y el
    # backend del CRM tambien necesita crear un ticket ahi (al enviarse una
    # solicitud de contratacion). La alternativa era copiar la clave al
    # backend: dos servicios con la misma credencial es lo que despues se
    # desincroniza sin que nadie sepa cual es la buena.
    #
    # Por defecto FALSO, y esa es la parte importante: la ruta interna no
    # expone "cualquier herramienta", expone las que alguien declaro una por
    # una. Sin esto, quien tuviera el token de servicio podria ejecutar
    # 'reiniciar_ont' o 'registrar_pago' sobre el cliente que quisiera.
    invocable_por_servicio: bool = False
    endpoint: str | None = None
    metodo: Literal["GET", "POST", "PUT", "PATCH"] = "GET"
    auth_ref: str | None = None
    # El esquema del header Authorization varia por proveedor (WispHub usa
    # 'Api-Key', no el 'Bearer' habitual) -- es dato del tenant, no del motor.
    auth_esquema: str = "Bearer"
    # El NOMBRE del header tambien varia -- SmartOLT no usa 'Authorization' en
    # absoluto, exige 'X-Token' sin esquema (auth_esquema: "" en ese caso).
    # Verificado en vivo agosto 2026, ver .claude/skills/smartolt-api.
    auth_header: str = "Authorization"
    # Algunas APIs envuelven la respuesta en una clave en vez de devolver el
    # dato directo (ej. {"cases_obj": {...}} o {"cases": [...], "cases_count": N}
    # en vez de {"results": [...], "count": N}). Si se declara, el ejecutor
    # extrae esa clave antes de pasar el dato al filtro de campos -- generico,
    # no sabe que proveedor la necesita.
    extraer_de: str | None = None
    # Campos de la respuesta que son TEXTO LIBRE, no un valor estructurado --
    # un operador humano pudo haber escrito cualquier cosa ahi, incluida PII
    # (PRD.md 7.4, "Limite conocido: los campos de texto libre"). La lista
    # blanca decide que campos pasan, no que contienen; estos nombres pasan
    # ademas por nucleo/seguridad/redaccion.py antes de llegar al modelo,
    # sin importar que rol pregunte -- es una propiedad del CAMPO, no del rol.
    campos_texto_libre: list[str] = Field(default_factory=list)
    # La API responde 202 + {"task_id": ...} y hay que consultar el resultado
    # aparte (ej. WispHub en ping_cliente, verificado en vivo agosto 2026) --
    # ver nucleo/herramientas/http.py:ejecutar_asincrono().
    asincrona: bool = False
    # PRD 12.5 "el modelo compone, el codigo calcula": para una herramienta
    # que devuelve un numero contra el que hay un umbral normado (ej. dBm de
    # senal optica contra G-GO-04), el ejecutor computa la etiqueta en
    # Python y la agrega como '{campo}_veredicto' -- el modelo nunca
    # interpreta el numero crudo. Los rangos (y sus valores) son dato de
    # tenant, no del motor: nucleo/ no sabe que es un dBm ni cuales son los
    # limites de Rapilink.
    veredictos: dict[str, list[RangoVeredicto]] = Field(default_factory=dict)
    # Como 'veredictos', pero para un valor de TEXTO exacto en vez de un
    # rango numerico (ej. SmartOLT 'Last down cause': "dying-gasp" -> "sin
    # energia en el domicilio"). El campo puede usar notacion con punto de
    # UN nivel ("ONU details.Last down cause") para leer y escribir dentro
    # de un objeto anidado -- mismo formato que Rol.campos_permitidos
    # (nucleo/seguridad/listas_blancas.py), asi la etiqueta calculada queda
    # en el mismo lugar que la lista blanca ya sabe filtrar. Un valor sin
    # entrada en el mapeo se deja sin interpretar -- no inventa una
    # etiqueta para una causa que no se documento todavia.
    mapeos: dict[str, dict[str, str]] = Field(default_factory=dict)
    # Ver Precondicion. TODAS tienen que cumplirse (AND), con la llamada MAS
    # RECIENTE de cada herramienta requerida -- una que cumplio hace varios
    # mensajes pero ya no representa el estado actual no cuenta.
    exige_previas: list[Precondicion] = Field(default_factory=list)
    # Un dato que el modelo tiene que DECLARAR y el codigo valida contra una
    # lista cerrada. Complementa 'exige_previas', no la reemplaza: aquella
    # mira mediciones, esta mira lo que dijo el cliente, que es lo unico que
    # existe cuando la accion no se puede decidir desde la red. Ver la
    # docstring de Declaracion -- nace de un reinicio real disparado por una
    # queja de lentitud, medido el 22/09/2026.
    exige_declaracion: Declaracion | None = None
    # Texto que el motor inyecta como mensaje 'system' apenas 'exige_previas'
    # queda satisfecha (y esta herramienta todavia no se llamo en la
    # conversacion) -- SOLO si 'exige_previas' esta declarado, no tiene
    # sentido sin precondicion que "recien se cumpla".
    #
    # Existe porque un texto en el prompt del rol o en la propia descripcion
    # de la herramienta NO alcanza (probado en vivo, agosto 2026, con
    # reiniciar_ont): el modelo que decide que herramienta llamar solo ve esas
    # instrucciones ANTES de pedir los datos que activan la precondicion, y
    # el modelo que redacta la respuesta final no puede llamar herramientas
    # (tools=None). Sin este mensaje, nadie le da al modelo una SEGUNDA
    # oportunidad de decision justo cuando el dato que la habilita ya esta
    # disponible -- se queda con el plan que armo antes de tener el dato.
    sugerir_cuando_disponible: str | None = None
    # Tope de veces que esta herramienta puede ejecutarse en UNA conversacion
    # (None = sin tope). Pensado para 'reiniciar_ont': un cliente que insiste
    # ("reiniciá otra vez") no puede hacer que el modelo corte el servicio
    # repetidamente en el mismo intercambio. No es un cooldown por tiempo
    # (el historial de la conversacion no guarda timestamps por mensaje) --
    # es un tope duro por conversacion, mas simple y igual de efectivo para
    # el caso que motiva esto.
    limite_por_conversacion: int | None = Field(default=None, ge=1)
    # Algunas APIs exigen multipart/form-data en vez de JSON -- verificado en
    # vivo con WispHub POST /tickets/ (agosto 2026): JSON da 500 (opaco,
    # sin motivo), form-urlencoded da 415, y solo multipart funciona. No es
    # negociable por el cliente HTTP: hay que armar el body distinto.
    multipart: bool = False
    # Valores constantes que el motor manda SIEMPRE con la llamada, nunca
    # visibles para el modelo (a diferencia de filtros_verificados, que el
    # modelo si propone). Ej.: ping_cliente necesita 'pings'/'arp_ping' fijos
    # -- no son un dato de negocio que el modelo deba decidir cada vez.
    argumentos_fijos: dict[str, Any] = Field(default_factory=dict)
    # Igual que 'argumentos_fijos', pero el valor sale de 'variables_tenant':
    # {argumento_de_la_llamada: NOMBRE_DE_LA_VARIABLE}.
    #
    # Existe por la regla que este proyecto ya aprendio a golpes: un dato que
    # VARIA POR EMPRESA no puede quedar fijo en el YAML. El caso que lo trajo
    # es el id del cliente ficticio "INSTALACIONES NUEVAS" de WispHub (3545 en
    # Rapilink), del que cuelgan los tickets de instalacion -- WispHub exige un
    # cliente para crear un ticket y un prospecto todavia no lo es. Cada ISP va
    # a tener el suyo, con otro numero, y el dia que lo cambien no deberian
    # necesitar a un desarrollador: se edita en /configuracion/variables.
    #
    # Mismo espiritu que 'auth_ref' (secretos) y 'base_url_ref' (dominios):
    # la config guarda el NOMBRE, nunca el dato.
    argumentos_desde_variables: dict[str, str] = Field(default_factory=dict)
    # Argumentos que no son constantes sino que se CALCULAN en el instante de
    # la llamada. {argumento_de_la_llamada: expresion}, y la expresion solo
    # puede ser una de estas dos:
    #
    #   'ahora'              el momento de la llamada, en ISO 8601
    #   'ahora+VARIABLE'     ese momento mas los DIAS que diga esa variable
    #                        de 'variables_tenant'
    #
    # Nace de las fechas estimadas del ticket de instalacion (09/09/2026): al
    # crearlo hay que decir cuando se estima empezar y cuando terminar. La de
    # inicio es el momento de creacion; la de fin depende de cuanto tarda esa
    # empresa en instalar, que es un dato de operacion distinto en cada ISP --
    # y por la regla de siempre no puede quedar fijo en el YAML, va en
    # 'variables_tenant' y se edita en /configuracion/variables.
    #
    # Por que una gramatica cerrada y no una expresion libre: 'argumentos_
    # fijos' y esto viajan a una API de terceros con la credencial del tenant.
    # Un campo que aceptara codigo arbitrario convertiria la pantalla de
    # configuracion en una via de ejecucion. Dos formas, validadas en carga.
    #
    # El formato es ISO 8601 y no es una preferencia: verificado en vivo el
    # 09/09/2026 contra WispHub -- ISO da 200, 'DD/MM/AAAA HH:MM:SS' da 400 con
    # el mensaje "Use uno de los siguientes formatos: YYYY-MM-DDThh:mm".
    # (Ojo al LEER esos mismos campos: vuelven como MM/DD/AAAA. Escribe en un
    # formato y lee en otro, ver la skill wisphub-api.)
    argumentos_calculados: dict[str, str] = Field(default_factory=dict)
    # Argumentos que viajan como ARCHIVO de verdad y no como campo de texto.
    # Solo tiene sentido con 'multipart: true'.
    #
    # El valor de ese argumento llega como {"nombre": "orden.pdf",
    # "base64": "..."} -- base64 porque el puente entre servicios es JSON
    # (/interno/herramienta/<nombre>) y ahi no cabe un binario. El motor lo
    # decodifica y lo manda como parte de archivo.
    #
    # NUNCA lo propone el modelo: no esta en 'filtros_verificados', asi que
    # solo puede llegar por 'sobrescribir' -- es decir, desde codigo. Un
    # modelo que pudiera adjuntar un archivo arbitrario a un sistema de
    # terceros seria otra cosa completamente.
    #
    # Nace del adjunto al ticket de instalacion (09/09/2026): el tecnico
    # necesita la orden en el celular, y el token de WispHub vive en el motor,
    # no en el backend que genera el PDF.
    argumentos_archivo: list[str] = Field(default_factory=list)
    # Cuales de esos fijos puede decidir el CODIGO en el momento (nunca el
    # modelo: esto no viaja por tool-calling).
    #
    # Existe por un caso concreto: el tecnico al que se le asigna un ticket
    # estaba fijo, asi que TODOS los tickets de todos los casos caian sobre la
    # misma persona. El valor de la config pasa a ser el respaldo -- lo que se
    # usa si el codigo no pudo resolver a nadie -- en vez de la unica opcion.
    #
    # Sin esto, la unica salida era declarar una herramienta casi identica por
    # cada variante, que es como ya terminamos con cuatro que solo se
    # diferencian en el asunto.
    argumentos_sobrescribibles: list[str] = Field(default_factory=list)
    # A que argumento se le pega, al final, el nombre de quien lo escribio.
    #
    # Va en CODIGO y no en el texto que redacta el modelo por lo de siempre
    # (PRD 7.4): si el modelo escribe la firma, puede poner otro nombre o
    # saltearla, y una atribucion equivocada en algo que queda registrado es
    # peor que no firmar. Aca se pega siempre, con el nombre real de quien
    # tenia la sesion.
    #
    # Solo se firma si hay un colaborador identificado: un cliente final no
    # firma nada.
    firmar_campo: str = ""
    # Como argumentos_fijos, pero calculados en el momento de la llamada en
    # vez de un valor congelado en el YAML -- ej. 'fecha_inicio' tiene que
    # ser AHORA, no la fecha en que se escribio la config. Clave: nombre del
    # argumento. Valor: dias desde hoy (0 = ahora mismo, N = ahora + N dias).
    # El modelo nunca decide una fecha (son notoriamente malos calculando
    # fechas): el codigo hace la cuenta, el modelo ni la ve.
    fechas_automaticas: dict[str, int] = Field(default_factory=dict)
    # 'fechas_automaticas' calcula la fecha, esto decide como se escribe.
    # Default = el formato que ya exigia WispHub en tickets (DD\MM\AAAA
    # HH:MM). Un mismo proveedor puede pedir OTRO formato en otro endpoint
    # -- confirmado 19/08/2026: 'registrar-pago' exige 'fecha_pago' en
    # 'YYYY-MM-DD HH:mm', no el formato de tickets. Un campo por
    # HERRAMIENTA alcanza (no por fecha individual): cada endpoint tiene
    # una sola convención para todas las fechas que calcula.
    formato_fechas_automaticas: str = "%d/%m/%Y %H:%M"
    # Cachea la respuesta en asistente.herramientas_cache -- evita pegarle a
    # la API en cada consulta. Pensado para catalogos estables (un plan, una
    # zona), NUNCA para datos que cambian por cliente (saldo, estado): la
    # clave de cache no distingue "hace 2 segundos" de "hace 2 meses" salvo
    # que se declare cache_vigencia_dias. Ver nucleo/modelo/motor.py.
    # Argumento -> nombre de una transformacion conocida por el ejecutor
    # (nucleo/herramientas/http.py:_TRANSFORMACIONES). Si la llamada FALLA, se
    # reintenta UNA vez con ese argumento convertido. Existe porque una misma
    # cosa puede tener dos escrituras equivalentes y la API aceptar solo una,
    # distinta segun el registro -- verificado en vivo (agosto 2026): de 4.966
    # ONUs de Rapilink, 68 solo responden con el serial en su forma
    # hexadecimal, y para las otras 4.898 la valida es la corta. No se puede
    # elegir una sola de antemano, y adivinar mal deja al cliente sin
    # diagnostico con un error que no dice nada.
    #
    # El nucleo aporta el mecanismo y las transformaciones con nombre; QUE
    # herramienta lo necesita lo declara el tenant.
    reintentar_identificador_como: dict[str, str] = Field(default_factory=dict)
    # Prohibe ejecutar esta herramienta en el MISMO turno en que el rol la
    # recibio por derivacion, SI la puerta declaro que el cliente no dijo
    # que servicio se le cayo ('servicio: no_lo_dijo').
    #
    # Para que sirve: la derivacion pasa el caso con el mensaje de entrada
    # tal como llego a la puerta, que suele ser ambiguo ("me quede sin
    # servicio" no dice si es internet o television). El especialista mide,
    # se convence, y ACTUA sobre el equipo en ese mismo turno. Si el
    # servicio que fallaba era el otro, ya le interrumpio el que si le
    # andaba. Visto en vivo el 15/08/2026: "ME QUEDE SIN SERVICIO" ->
    # reinicio remoto de la ONT -> "PERO ES CON LA TELEVISION".
    #
    # La primera version bloqueaba SIEMPRE en el turno de la derivacion, sin
    # mirar el reporte. Funcionaba, pero le hacia preguntar "¿me confirmas
    # que es el internet?" a alguien que acababa de escribir "no tengo
    # internet" -- se lee como que no leyo. Por eso la condicion mira lo que
    # la puerta declaro y no cuantos turnos pasaron.
    #
    # Solo para acciones que INTERRUMPEN el servicio. No se pone en
    # 'activar_catv', que habilita algo apagado y no le quita nada a nadie.
    # Tampoco hace falta en las de solo lectura: medir es gratis y sirve
    # para cualquiera de los dos caminos.
    # SOLO para herramientas 'deriva_rol'. Servicios que la puerta puede
    # declarar como "esto es lo que reporto el cliente" al derivar. El motor
    # le suma siempre 'no_lo_dijo' como opcion, que es la que importa: es la
    # que frena las acciones marcadas con 'exige_turno_propio'.
    #
    # Es config del tenant y no una lista fija porque los servicios varian
    # por empresa -- un ISP que solo vende internet no tiene nada que
    # desambiguar, y otro puede vender telefonia ademas.
    # Si esta herramienta FALLA, la conversacion escala con este motivo, en
    # codigo y sin preguntarle a nadie. El motivo tiene que estar declarado
    # en 'escalamiento.activar_si'.
    #
    # Existe porque el escalamiento normal lo decide un segundo modelo
    # ('escalamiento.evaluar') y en los casos limite es INTERMITENTE: medido
    # el 18/08/2026, el mismo historial con la misma config devolvio
    # escalar=true y escalar=false en llamadas seguidas. Mientras tanto el
    # agente ya le habia dicho al cliente que un colaborador iba a seguir su
    # caso -- asi que la mitad de las veces se le prometia una persona que
    # nunca llegaba.
    #
    # Que una herramienta fallo no es un juicio, es un hecho que el motor ya
    # tiene. Cuando de ese hecho se sigue "aca el asistente no puede seguir
    # solo", conviene que lo decida el codigo y no un modelo. Mismo criterio
    # que 'exige_turno_propio' y que el normalizador de tratamiento.
    escalar_si_falla: str | None = None
    # El espejo del anterior: escala cuando la herramienta SALE BIEN.
    #
    # Suena al reves hasta que existe una herramienta cuyo exito ES el pedido
    # de una persona: 'registrar un pedido que el asistente no puede ejecutar'
    # termina bien y JUSTO POR ESO tiene que llegarle a alguien. Sin esto, el
    # asistente le dice al cliente que un colaborador lo va a aplicar y no hay
    # ningun colaborador enterado -- medido el 25/08/2026 sobre 12
    # conversaciones reales: las 12 con escalada=False y sin ticket.
    #
    # Va aca y no en 'escalamiento.activar_si' a secas por dos motivos. Uno:
    # que la herramienta corrio bien es un HECHO, no una interpretacion, y no
    # hay por que pedirle al modelo que lo juzgue (PRD 7.4). Dos: 'activar_si'
    # gobierna TODAS las conversaciones, y un motivo suelto ahi se puede
    # elegir en cualquiera -- declarado por herramienta, solo alcanza a quien
    # lo pide.
    escalar_al_completar: str | None = None
    # De QUE campo de la respuesta sale el resumen del caso cuando esta
    # herramienta fuerza la escalada.
    #
    # Sin esto, el caso llegaba a la bandeja con una frase sobre la mecanica
    # ("escalo porque tal herramienta se completo") y el pedido de verdad
    # quedaba mas abajo, adentro de la traza. Quien abre el caso tiene que
    # leer QUE HAY QUE HACER en el primer renglon.
    #
    # Se declara por empresa y no se cablea el nombre del campo en el codigo:
    # la herramienta que toma un pedido la define cada ISP, y el campo donde
    # deja el texto tambien.
    resumen_desde: str = ""
    servicios_reportables: list[str] = Field(default_factory=list)
    exige_turno_propio: bool = False
    cache: bool = False
    # Dias antes de refrescar una entrada. None = no vence (se asume estable
    # hasta que alguien fuerce un refresco borrando la fila en la base).
    cache_vigencia_dias: int | None = None

    # --- agregado ---
    entidad: str | None = None
    etiqueta: str | None = None
    filtros_verificados: dict[str, FiltroVerificado] = Field(default_factory=dict)
    # Filtros que la API ANUNCIA pero IGNORA. No se intentan: se rechazan con
    # este texto como motivo. Intentarlos devolveria el universo entero
    # disfrazado de respuesta exacta.
    filtros_ignorados_por_api: dict[str, str] = Field(default_factory=dict)
    agrupar_por: list[str] = Field(default_factory=list)
    periodo: Periodo | None = None
    tope_grupos: int = Field(default=12, ge=1, le=50)
    # Solo para tipo 'agregado'. Si es True, el modelo recibe un argumento
    # extra ('formato': texto|excel) y puede pedir el resultado como archivo
    # descargable en vez de solo redactarlo. El archivo lo arma
    # nucleo/herramientas/informes.py -- una hoja con 'interpretacion' y el
    # desglose, nunca datos que el agregado no calculo ya. El modelo nunca ve
    # el archivo en si, solo su identificador (ver motor.py, medios_pendientes).
    exportable: bool = False

    @field_validator("auth_ref", "base_url_ref")
    @classmethod
    def _ref_es_nombre_no_valor(cls, v: str | None) -> str | None:
        if v is None:
            return v
        if not RE_NOMBRE_REF.match(v):
            raise ValueError(
                f"'{v}' parece un VALOR. Debe ser el NOMBRE de la variable de "
                f"entorno, del secreto, o de la variable de tenant, en "
                f"MAYUSCULAS (ej. WISPHUB_API_KEY, SMARTOLT_SUBDOMINIO). "
                f"Ningun valor real vive en este archivo.")
        return v

    @model_validator(mode="after")
    def _coherencia(self):
        if self.tipo in ("http", "agregado") and not self.endpoint:
            raise ValueError(f"'{self.nombre}': tipo {self.tipo} exige 'endpoint'")

        # Un archivo viaja por 'sobrescribir', y ese camino tiene lista blanca
        # ('argumentos_sobrescribibles', ver _resolver_argumentos). Declarar
        # uno sin el otro no da error en ningun lado: el adjunto simplemente
        # no se manda, el ticket sale sin archivo y nadie se entera hasta
        # abrirlo en el ISP. Se convierte en un fallo al cargar la config.
        faltan = [a for a in self.argumentos_archivo
                  if a not in self.argumentos_sobrescribibles]
        if faltan:
            raise ValueError(
                f"'{self.nombre}': {faltan} esta en 'argumentos_archivo' pero "
                f"no en 'argumentos_sobrescribibles'. Sin eso el archivo se "
                f"descarta en silencio y la llamada sale sin adjunto.")

        if self.argumentos_archivo and not self.multipart:
            raise ValueError(
                f"'{self.nombre}': declara 'argumentos_archivo' sin "
                f"'multipart: true'. Un archivo solo puede viajar en un cuerpo "
                f"multipart -- sin eso se mandaria el diccionario como texto.")

        # La gramatica cerrada de 'argumentos_calculados'. Se valida al cargar
        # y no al llamar: una expresion mal escrita tiene que reventar cuando
        # alguien guarda la config, no en medio de una instalacion real.
        for arg, expr in self.argumentos_calculados.items():
            if expr == "ahora":
                continue
            if expr.startswith("ahora+") and expr[6:].strip():
                continue
            raise ValueError(
                f"'{self.nombre}': argumentos_calculados['{arg}'] = '{expr}' "
                f"no es una expresion valida. Solo hay dos: 'ahora', o "
                f"'ahora+NOMBRE_DE_VARIABLE' (los dias salen de esa variable "
                f"de 'variables_tenant')")
            # Sin 'else' que acepte cualquier cosa: lo que no esta en la lista
            # se rechaza. Esto viaja a una API de terceros con la credencial
            # del tenant -- una expresion libre aca seria una via de ejecucion
            # desde la pantalla de configuracion.

        if self.tipo in ("http", "agregado") and not (self.base_url or self.base_url_ref):
            raise ValueError(
                f"'{self.nombre}': tipo {self.tipo} exige 'base_url' (fijo, "
                f"igual para cualquier empresa) o 'base_url_ref' (varia por "
                f"empresa, ej. un subdominio -- ver el comentario del campo "
                f"en schema.py)")

        #  EL PANEL WEB (26/11/2026). Todo se comprueba al cargar: un hueco que
        #  nadie llena o un archivo que no llega fallan aca, no con un tecnico
        #  en la casa de un cliente.
        es_web = self.tipo == "web"
        if es_web != (self.sesion_web is not None) or es_web != bool(self.pasos_web):
            raise ValueError(
                f"'{self.nombre}': el tipo 'web' va con 'sesion_web' y al menos un "
                f"paso en 'pasos_web', y esos dos solo con el tipo 'web'.")
        if self.argumentos_web and not es_web:
            raise ValueError(f"'{self.nombre}': 'argumentos_web' es solo del tipo 'web'")
        if es_web:
            if not (self.base_url or self.base_url_ref):
                raise ValueError(f"'{self.nombre}': el tipo 'web' exige 'base_url' o "
                                 f"'base_url_ref': la direccion del panel")
            if self.invocable_por_servicio:
                raise ValueError(
                    f"'{self.nombre}': una herramienta 'web' entra al panel con el "
                    f"usuario de la empresa; no puede ser 'invocable_por_servicio'.")
            #  Auditoria de frontera, 27/11/2026: la frontera solo se exige a lo
            #  que escribe. Un formulario es un POST: si la herramienta dice ser
            #  de solo lectura, saldria sin control.
            if self.solo_lectura and any(p.formulario for p in self.pasos_web):
                raise ValueError(
                    f"'{self.nombre}': reenvia un formulario y se declara de solo "
                    f"lectura: asi saldria sin pasar por la frontera.")
            conocidos = set(self.argumentos_web)
            for n, paso in enumerate(self.pasos_web, 1):
                faltan = sorted(paso.huecos() - conocidos)
                if faltan:
                    raise ValueError(
                        f"'{self.nombre}', paso {n}: {faltan} no es un argumento "
                        f"('argumentos_web') ni un dato que lea un paso anterior.")
                llegan = set(paso.archivos.values())
                if paso.bloque_de_archivos:
                    llegan.add(paso.bloque_de_archivos.argumento)
                sin_llegar = sorted(llegan - set(self.argumentos_web))
                if sin_llegar:
                    raise ValueError(
                        f"'{self.nombre}', paso {n}: los archivos de {sin_llegar} no "
                        f"llegan: declaralo en 'argumentos_web'.")
                repetidas = sorted(set(paso.capturar) & conocidos)
                if repetidas:
                    raise ValueError(
                        f"'{self.nombre}', paso {n}: {repetidas} ya es un argumento o "
                        f"un dato leido antes; ponele otro nombre.")
                conocidos |= set(paso.capturar)

        #  LAS MARCAS DEL CONTRATO DEL PROVEEDOR: cada una con su vocabulario.
        for marca, escribe, args, lee in (
                ("prepara_contrato_del_proveedor", True, {"id_servicio", "archivos"},
                 "contrato_id"),
                ("da_enlace_de_firma", False, {"usuario", "id_servicio"}, "enlace"),
                ("lee_firma_del_contrato", False, {"contrato_id"}, "firmado"),
                ("sube_documentos_del_cliente", True, {"usuario", "archivos"}, None)):
            if not getattr(self, marca):
                continue
            if not es_web:
                raise ValueError(f"'{self.nombre}': '{marca}' es de una herramienta 'web'")
            if escribe == self.solo_lectura:
                raise ValueError(
                    f"'{self.nombre}': '{marca}' " + ("escribe en el proveedor y no puede "
                                                      "ser de solo lectura" if escribe else
                                                      "solo lee y tiene que ser de solo lectura"))
            faltan = sorted(args - set(self.argumentos_web))
            if faltan:
                raise ValueError(f"'{self.nombre}': '{marca}' recibe {sorted(args)}; "
                                 f"faltan en 'argumentos_web': {faltan}")
            capturas = {n: c for p in self.pasos_web for n, c in p.capturar.items()}
            if lee is None:
                continue
            if lee not in capturas:
                raise ValueError(f"'{self.nombre}': '{marca}' tiene que leer '{lee}' "
                                 f"en algun paso")
            if lee == "firmado" and not capturas[lee].solo_si_tiene:
                raise ValueError(f"'{self.nombre}': 'firmado' se lee con 'solo_si_tiene': "
                                 f"si/no, nunca la firma")
        if sum(bool(getattr(self, m)) for m in ("prepara_contrato_del_proveedor",
                                                "da_enlace_de_firma",
                                                "lee_firma_del_contrato",
                                                "sube_documentos_del_cliente")) > 1:
            raise ValueError(f"'{self.nombre}': una herramienta, una marca del contrato")

        if self.base_url and self.base_url_ref:
            raise ValueError(
                f"'{self.nombre}': declara 'base_url' Y 'base_url_ref' -- "
                f"decidi cual, el segundo pisaria al primero en tiempo de "
                f"ejecucion y dejaria el otro como codigo muerto que confunde.")

        if self.verifica_identidad and not self.campo_busqueda:
            raise ValueError(
                f"'{self.nombre}': verifica_identidad exige 'campo_busqueda'")

        if self.deriva_rol and not self.areas_destino:
            raise ValueError(
                f"'{self.nombre}': deriva_rol exige 'areas_destino' (al menos un rol)")

        if self.cache and self.tipo != "http":
            raise ValueError(
                f"'{self.nombre}': cache=true solo tiene sentido para tipo "
                f"'http' -- 'agregado' agrega sobre todo el universo cada "
                f"vez, cachear un conteo mentiria apenas cambia un registro")

        if self.cache and self.inyectar_sesion:
            raise ValueError(
                f"'{self.nombre}': cache=true no puede combinarse con "
                f"inyectar_sesion. 'inyectar_sesion' es la marca de que la "
                f"respuesta depende de QUE cliente pregunta (su propio "
                f"servicio, su propio saldo) -- guardar eso en la cache "
                f"persistiria datos de cliente crudos, algo que este "
                f"proyecto nunca hace (ver el docstring de nucleo/"
                f"persistencia/db.py). 'cache' es solo para catalogos "
                f"iguales para cualquiera que pregunte (un plan, una zona).")

        if not self.solo_lectura and not self.requiere_confirmacion:
            raise ValueError(
                f"'{self.nombre}' escribe y no exige confirmacion. Toda accion "
                f"de escritura requiere confirmacion humana explicita.")

        if self.aprobacion_humana and self.solo_lectura:
            raise ValueError(
                f"'{self.nombre}': aprobacion_humana solo tiene sentido en una "
                f"escritura -- una consulta de solo lectura no necesita cola de "
                f"aprobacion.")

        #  'critica: false' SOLO DONDE LA CADENA LA SOSTIENE  --  02/11/2026
        #  (auditoria de frontera, B1). Declararla no critica promueve sin
        #  evidencia; eso solo es seguro en una accion que pasa por la cadena
        #  de aprobacion (aprobacion_humana + irreversible: frontera.critica,
        #  firma de la promocion leida en el ultimo metro) y cuyo efecto el
        #  codigo mide antes y despues. Fuera de eso, la marca no haria nada
        #  o haria algo que nadie verifica: se rechaza al CARGAR.
        if not self.critica:
            faltan = [n for n, ok in (
                ("aprobacion_humana", self.aprobacion_humana),
                ("irreversible", self.irreversible),
                ("verificacion con comprobaciones",
                 bool(self.verificacion and self.verificacion.comprobaciones)),
                ("exige_previas", bool(self.exige_previas))) if not ok]
            if faltan:
                raise ValueError(
                    f"'{self.nombre}': 'critica: false' exige {faltan}. Una "
                    f"accion no critica se hace sola sin evidencia previa, y "
                    f"eso solo es seguro si el codigo comprueba sus previas, "
                    f"mide su efecto y la ejecuta por la cadena de aprobacion.")

        #  UNA EXENCION QUE EL CODIGO NO CONOCE NO EXIME NADA, Y CALLARLO
        #  SERIA LO PEOR: el YAML diria que el Supervisor puede cerrar, la
        #  frontera lo seguiria frenando, y el sintoma
        #  --'APROBACION_HUMANA_REQUERIDA'-- no apuntaria al typo. Se rechaza
        #  al CARGAR, como la contradiccion de 'efecto_externo' de mas abajo.
        if self.aprobacion_humana_salvo:
            from nucleo.seguridad.frontera import EXENCIONES

            desconocidas = sorted(set(self.aprobacion_humana_salvo) - set(EXENCIONES))
            if desconocidas:
                raise ValueError(
                    f"'{self.nombre}': 'aprobacion_humana_salvo' nombra "
                    f"{desconocidas}, que no existen en "
                    f"frontera.EXENCIONES ({sorted(EXENCIONES)}). Una exencion "
                    f"que el codigo no declara no exime nada: el nombre tiene "
                    f"que existir en los dos lados.")
            if not self.aprobacion_humana:
                raise ValueError(
                    f"'{self.nombre}': declara 'aprobacion_humana_salvo' sin "
                    f"'aprobacion_humana: true'. Eximir de una marca que no "
                    f"esta puesta no hace nada, y deja escrito que si.")

        if self.aprobacion and not self.aprobacion_humana:
            raise ValueError(
                f"'{self.nombre}': declara 'aprobacion' (vigencia y "
                f"revalidacion) sin 'aprobacion_humana: true'. Esos campos solo "
                f"corren al aprobar, asi que declararlos sin la cola promete "
                f"una comprobacion que nunca se hace.")
        #  Una irreversible sin aprobacion no seria ejecutable nunca (la
        #  frontera exige la aprobacion atada a la accion), y un catalogo que
        #  lo declare igual esta diciendo otra cosa de la que cree: se rechaza
        #  al cargar, no se descubre en produccion.
        if self.irreversible and self.solo_lectura:
            raise ValueError(
                f"'{self.nombre}': 'irreversible' solo tiene sentido en una "
                f"escritura.")
        if self.irreversible and not self.aprobacion_humana:
            raise ValueError(
                f"'{self.nombre}' es irreversible y no declara "
                f"aprobacion_humana: su efecto no se deshace, asi que exige "
                f"que una persona apruebe cada operacion.")
        #  LA EXENCION DE AUTONOMIA 2 NO SE PUEDE PEDIR PARA CUALQUIER COSA.
        #
        #  'efecto_externo: false' saca a la herramienta de la compuerta de
        #  etapa de autonomia. Eso es correcto para una escritura interna --la
        #  sincronizacion de tickets-- y seria un agujero para una accion que
        #  toca a un tercero. Una irreversible, o una que exige que una
        #  persona apruebe, es por definicion de las segundas: declararla
        #  interna es una contradiccion, y se rechaza al CARGAR la config, no
        #  en produccion con la accion ya saliendo.
        #
        #  Va en el schema y no en una prueba a proposito: una prueba hay que
        #  acordarse de correrla; esto tumba el archivo entero.
        if not self.efecto_externo and (self.irreversible or self.aprobacion_humana):
            cual = "irreversible" if self.irreversible else "aprobacion_humana"
            raise ValueError(
                f"'{self.nombre}' declara 'efecto_externo: false' y tambien "
                f"'{cual}': son incompatibles. La exencion de autonomia 2 es "
                f"para escrituras que no salen de Dexter, y una accion que "
                f"necesita aprobacion humana no es una de esas.")
        if (self.nivel_autonomia is not None and not self.solo_lectura
                and self.nivel_autonomia < 1):
            raise ValueError(
                f"'{self.nombre}' escribe y declara nivel_autonomia 0: el nivel 0 "
                f"es observar, y una escritura siempre tiene efecto.")
        if self.irreversible and self.invocable_por_servicio:
            raise ValueError(
                f"'{self.nombre}' es irreversible y no puede ser invocable por "
                f"un servicio: esa ruta no tiene a quien pedirle la aprobacion.")

        #  UNA MARCA DE COORDENADA SIN SUS PARAMETROS NO SIRVE, Y FALLA TARDE.
        #  Sin esto el motor encontraria la herramienta por la marca y no
        #  sabria como llamar a los campos: mandaria un cuerpo que el
        #  proveedor acepta con 200 sin escribir nada --medido en los dos
        #  sistemas el 10/11/2026-- y el tecnico veria el boton en verde con
        #  la casa sin ubicar. Se rechaza al cargar la configuracion.
        marcada = self.escribe_coordenada_equipo or self.escribe_coordenada_servicio
        if marcada and self.parametros_de_coordenada is None:
            raise ValueError(
                f"'{self.nombre}' dice que escribe una ubicacion pero no "
                f"declara 'parametros_de_coordenada': el motor no puede "
                f"adivinar como se llaman los campos, y el proveedor responde "
                f"200 igual sin escribir nada.")
        if self.parametros_de_coordenada is not None:
            pc = self.parametros_de_coordenada
            if self.escribe_coordenada_equipo and not pc.latitud:
                raise ValueError(
                    f"'{self.nombre}' escribe la ubicacion del equipo, que va "
                    f"en dos campos separados, pero declara la forma combinada.")
            if self.escribe_coordenada_servicio and not pc.combinada:
                raise ValueError(
                    f"'{self.nombre}' escribe la ubicacion del servicio, que va "
                    f"en un solo campo, pero declara la forma de dos campos.")
            if not marcada:
                raise ValueError(
                    f"'{self.nombre}' declara 'parametros_de_coordenada' sin "
                    f"ninguna marca que diga que escribe una ubicacion.")

        #  LAS TRES MARCAS DEL ALTA, CADA UNA CON SUS PARAMETROS (25/11/2026).
        #  Mismo motivo que arriba: una marca sin sus parametros se encuentra
        #  y no se sabe usar, y eso falla tarde --con un tecnico en la casa de
        #  un cliente--. Se rechaza al cargar la configuracion.
        for marca, parametros, que in (
                ("crea_cliente", "parametros_de_alta", "crea un cliente"),
                ("busca_cliente_por_ip", "parametros_de_busqueda_por_ip",
                 "busca un cliente por su IP"),
                ("busca_cliente_por_precinto", "parametros_de_busqueda_por_precinto",
                 "busca el cliente de un precinto"),
                ("lee_pon_de_onu", "parametros_de_pon", "lee el PON de una ONU"),
                ("lee_tarea", "parametros_de_tarea", "lee una tarea"),
                ("activa_servicio", "parametros_de_activacion",
                 "pasa una instalacion a cliente"),
                ("completa_cliente_activado", "parametros_de_completar",
                 "completa al cliente activado")):
            if getattr(self, marca) != (getattr(self, parametros) is not None):
                raise ValueError(
                    f"'{self.nombre}': '{marca}' y '{parametros}' van juntos. "
                    f"Una herramienta que {que} sin decir como se llaman sus "
                    f"campos no se puede usar, y los parametros sin la marca no "
                    f"los lee nadie.")
        if (self.crea_cliente or self.activa_servicio
                or self.completa_cliente_activado) and self.solo_lectura:
            raise ValueError(
                f"'{self.nombre}' crea o activa un cliente y se declara de solo "
                f"lectura: asi saldria sin pasar por la frontera.")
        #  NINGUNA DE LAS TRES ES INVOCABLE POR UN SERVICIO  --  auditoria de
        #  frontera y revision de PII, 25/11/2026. Con esa bandera, la ruta
        #  generica de herramientas las admite: la que crea, por la puerta
        #  AUTONOMA --sin la persona que este flujo exige--, y la que busca
        #  por IP devolveria la ficha cruda de un cliente a cualquier
        #  servicio. El alta no la necesita: llama al ejecutor directo, desde
        #  su propia ruta.
        #  Y LA DEL CENSO (02/12/2026), por lo mismo que la de IP: por la ruta
        #  generica devolveria la ficha cruda --contraseñas, cedula, GPS-- del
        #  dueño de cualquier precinto a quien tenga el token.
        if ((self.crea_cliente or self.busca_cliente_por_ip or self.lee_tarea
             or self.activa_servicio or self.completa_cliente_activado
             or self.busca_cliente_por_precinto or self.lee_pon_de_onu)
                and self.invocable_por_servicio):
            raise ValueError(
                f"'{self.nombre}' es una herramienta del alta y no puede ser "
                f"'invocable_por_servicio': por la ruta generica saldria sin "
                f"la persona que el alta exige.")
        #  Y LA DEL CENSO, POR GET (auditoria de frontera, 02/12/2026): la
        #  frontera la trata como lectura por `solo_lectura`, y nada impedia
        #  declararla con otro metodo.
        if ((self.busca_cliente_por_precinto or self.lee_pon_de_onu)
                and (self.metodo or "GET").upper() != "GET"):
            raise ValueError(f"'{self.nombre}' es una lectura del censo y no es GET: solo lee.")
        if (self.busca_cliente_por_ip or self.lee_tarea
                or self.busca_cliente_por_precinto or self.lee_pon_de_onu) and not self.solo_lectura:
            raise ValueError(
                f"'{self.nombre}' es una lectura del alta y no se declara de "
                f"solo lectura.")

        #  AUTORIZAR UNA ONU (26/11/2026): las mismas reglas que el alta. La
        #  que escribe, con sus parametros y nunca de solo lectura; las que
        #  leen, de solo lectura; y ninguna invocable por un servicio, que
        #  la sacaria por la puerta autonoma sin la persona que la pidio.
        if self.autoriza_onu != (self.parametros_de_onu is not None):
            raise ValueError(
                f"'{self.nombre}': 'autoriza_onu' y 'parametros_de_onu' van juntos.")
        if self.autoriza_onu and self.solo_lectura:
            raise ValueError(
                f"'{self.nombre}' autoriza una ONU y se declara de solo lectura: "
                f"asi saldria sin pasar por la frontera.")
        de_la_onu = (self.busca_onu_sin_autorizar or self.autoriza_onu or self.lee_onu
                     or self.lista_zonas_de_red or self.lista_perfiles_de_velocidad)
        if de_la_onu and self.invocable_por_servicio:
            raise ValueError(
                f"'{self.nombre}' es una herramienta de la autorizacion de ONU y no "
                f"puede ser 'invocable_por_servicio'.")
        if ((self.busca_onu_sin_autorizar or self.lee_onu or self.lista_zonas_de_red
                or self.lista_perfiles_de_velocidad) and not self.solo_lectura):
            raise ValueError(
                f"'{self.nombre}' es una lectura de la autorizacion de ONU y no se "
                f"declara de solo lectura.")
        #  EL PERSONAL DEL PROVEEDOR (28/11/2026): una lectura que no es de
        #  ningun agente (nombres de empleados) y que no sale por un servicio.
        if self.personal is not None and not self.lista_personal:
            raise ValueError(
                f"'{self.nombre}': 'personal' dice como se lee el personal, y la "
                f"herramienta no lo lista ('lista_personal').")
        if self.lista_personal and (not self.solo_lectura or self.invocable_por_servicio):
            raise ValueError(
                f"'{self.nombre}' lista el personal del proveedor: es de solo lectura "
                f"y no puede ser 'invocable_por_servicio'.")
        if self.form_urlencoded and self.multipart:
            raise ValueError(
                f"'{self.nombre}': el cuerpo va como formulario o como multipart, "
                f"no los dos.")

        if self.entrega_medios_de_pago:
            nombres = [k for k in ("link_de_pago", "medios_de_pago") if (self.cuenta or {}).get(k)]
            if (self.tipo != "interno" or self.calcula_estado_de_cuenta or not nombres
                    or "id_servicio" not in self.inyectados_obligatorios
                    or self.invocable_por_servicio):
                raise ValueError(
                    f"'{self.nombre}': los medios de pago son 'interno', no son un estado de "
                    f"cuenta, nombran en 'cuenta' al menos 'link_de_pago' o 'medios_de_pago', "
                    f"exigen 'id_servicio' inyectado de la sesion (solo un cliente verificado) "
                    f"y no son invocables por un servicio.")
        if self.entrega_horario_de_atencion:
            if (self.tipo != "interno" or not self.calendario_con or self.calcula_estado_de_cuenta
                    or self.entrega_medios_de_pago or self.inyectados_obligatorios
                    or self.invocable_por_servicio or not self.solo_lectura):
                raise ValueError(
                    f"'{self.nombre}': el horario de atencion es 'interno', de solo lectura, "
                    f"nombra en 'calendario_con' la herramienta que lee el calendario laboral, "
                    f"no inyecta nada de la sesion (es informacion publica) y no es invocable "
                    f"por un servicio.")
        if self.cuenta_de_colaborador and not self.calcula_estado_de_cuenta:
            raise ValueError(
                f"'{self.nombre}': 'cuenta_de_colaborador' solo tiene sentido en el "
                f"estado de cuenta ('calcula_estado_de_cuenta').")

        if self.calcula_estado_de_cuenta:
            falta = [k for k in ("usuario", "filtro", "total", "saldo", "vencimiento")
                     if not (self.cuenta or {}).get(k)]
            if (self.tipo != "interno" or not self.resolver_cliente_con
                    or not self.facturas_con or falta):
                raise ValueError(
                    f"'{self.nombre}': el estado de cuenta es 'interno', nombra "
                    f"'resolver_cliente_con' y 'facturas_con' y declara en 'cuenta' "
                    f"{falta or 'usuario/filtro/total/saldo/vencimiento'}.")
            if self.cuenta_de_colaborador:
                # El id lo pone el modelo: tiene que ser un argumento declarado y
                # exigido, nunca de la sesion (seria la version de clientes), y la
                # ruta sin persona no puede llegar aca.
                if ("id_servicio" in self.inyectar_sesion
                        or "id_servicio" not in self.filtros_verificados
                        or "id_servicio" not in self.requeridos
                        or self.invocable_por_servicio):
                    raise ValueError(
                        f"'{self.nombre}': la cuenta de colaborador recibe 'id_servicio' "
                        f"como argumento verificado y requerido ('filtros_verificados' + "
                        f"'requeridos'), sin 'inyectar_sesion' y sin 'invocable_por_servicio'.")
            elif "id_servicio" not in self.inyectados_obligatorios:
                raise ValueError(
                    f"'{self.nombre}': el estado de cuenta de un cliente exige "
                    f"'id_servicio' inyectado de la sesion: sin eso el modelo "
                    f"podria pedir la cuenta de otro cliente.")

        sobrantes_inyectados = set(self.inyectados_obligatorios) - set(self.inyectar_sesion)
        if sobrantes_inyectados:
            raise ValueError(
                f"'{self.nombre}': 'inyectados_obligatorios' nombra "
                f"{sorted(sobrantes_inyectados)}, que no esta en "
                f"'inyectar_sesion' -- solo se puede exigir un campo que el "
                f"motor inyecte desde la sesion.")

        sobrantes_requeridos = set(self.requeridos) - set(self.filtros_verificados)
        if sobrantes_requeridos:
            raise ValueError(
                f"'{self.nombre}': 'requeridos' nombra {sorted(sobrantes_requeridos)}, "
                f"que no esta en 'filtros_verificados' -- el modelo no tiene "
                f"forma de completar un campo que no existe como argumento.")

        if self.tipo == "agregado":
            if not self.entidad:
                raise ValueError(f"'{self.nombre}': tipo agregado exige 'entidad'")

            # Un filtro no puede estar verificado E ignorado a la vez.
            choque = set(self.filtros_verificados) & set(self.filtros_ignorados_por_api)
            if choque:
                raise ValueError(
                    f"'{self.nombre}': {sorted(choque)} aparece(n) como "
                    f"verificado Y como ignorado por la API. Decide cual.")

            # Agrupar por un campo cuesta UNA llamada por valor. Si el campo no
            # esta verificado, cada llamada devolveria el universo entero y el
            # desglose seria basura con aspecto de dato.
            especiales = {"zona"}      # se resuelven contra un catalogo aparte
            for campo in self.agrupar_por:
                if campo not in self.filtros_verificados and campo not in especiales:
                    raise ValueError(
                        f"'{self.nombre}': agrupar_por '{campo}' no esta en "
                        f"filtros_verificados. Agrupar por un filtro que la API "
                        f"ignora produce un desglose sin sentido.")
        return self


# =============================================================================
#  CANALES, ESCALAMIENTO, LIMITES
# =============================================================================

class CanalWhatsApp(Base):
    """
    Canal de WhatsApp Business (Cloud API de Meta).

    Los campos '*_ref' guardan el NOMBRE de la credencial, nunca su valor --
    misma regla que 'auth_ref' en Herramienta. Se resuelven contra los secretos
    de la empresa y despues contra el entorno (nucleo/seguridad/secretos.py),
    que es lo que permite que cada ISP cargue los suyos desde la plataforma.

    Cual es cual, porque los nombres de Meta se confunden:
      phone_number_id   el ID del numero EMISOR. No es el telefono.
      waba_id           la cuenta de WhatsApp Business. Hace falta para
                        plantillas, no para conversar.
      token             token permanente de un System User. El de prueba de la
                        consola dura 24 h y deja de servir sin aviso.
      app_secret        firma cada webhook entrante (X-Hub-Signature-256). Sin
                        el no hay forma de saber si quien golpea es Meta.
      verify_token      cadena que elige la empresa; Meta la devuelve una sola
                        vez, en el handshake de alta del webhook.
    """
    activo: bool = False
    phone_number_id_ref: str | None = None
    token_ref: str | None = None
    waba_id_ref: str | None = None
    app_secret_ref: str | None = None
    verify_token_ref: str | None = None

    # Se fija a proposito: que Meta publique una version nueva no puede cambiar
    # el comportamiento del canal sin que alguien lo decida.
    version_api: str = "v23.0"

    # Solo para mostrarlo en los ajustes ("estas atendiendo desde el 300...").
    # No participa de ninguna llamada: el emisor lo determina phone_number_id.
    numero_visible: str | None = None

    # Por defecto vacio, y entonces manda la constante del modulo del canal.
    # Existe para el dia que un tenant entre por un BSP (Twilio, 360dialog) en
    # vez de por Meta directo: ahi cambia el host, no el resto.
    api_base: str | None = None

    # clave interna -> nombre aprobado en Meta. La indireccion existe para que
    # el codigo diga 'aviso_mora' y cada empresa lo mapee al nombre que
    # registro; el texto lo aprueba Meta y cambiarlo exige volver a su revision.
    plantillas: dict[str, str] = Field(default_factory=dict)

    # Lo que un cliente escribe para dejar de recibir avisos. Se compara contra
    # el mensaje completo en minusculas y sin espacios -- no "contiene", porque
    # "no me llega nada, doy de baja el servicio?" no es una solicitud de baja
    # del canal.
    palabras_baja: list[str] = Field(
        default_factory=lambda: ["baja", "stop", "no molestar", "cancelar avisos"])
    palabras_alta: list[str] = Field(
        default_factory=lambda: ["alta", "start", "reactivar avisos"])
    respuesta_baja: str = (
        "Listo, no te vamos a escribir mas por este medio. "
        "Si necesitas algo, escribinos cuando quieras y te atendemos.")
    respuesta_alta: str = "Listo, vas a volver a recibir nuestros avisos."

    @field_validator("phone_number_id_ref", "token_ref", "waba_id_ref",
                     "app_secret_ref", "verify_token_ref")
    @classmethod
    def _ref_es_nombre(cls, v: str | None) -> str | None:
        if v is not None and not RE_NOMBRE_REF.match(v):
            raise ValueError(f"'{v}' debe ser el NOMBRE del secreto, no su valor")
        return v

    @model_validator(mode="after")
    def _activo_exige_lo_indispensable(self):
        """
        Un canal marcado activo sin sus referencias no falla al arrancar: falla
        en el primer mensaje de un cliente real, que es el peor momento
        posible. Se rechaza al validar la configuracion.

        'waba_id_ref' NO entra: solo hace falta para plantillas, y se puede
        conversar sin ellas. Los otros tres son indispensables -- sin
        app_secret no hay forma de verificar que quien golpea el webhook es
        Meta, y aceptar sin verificar seria confiar en el prompt de la red.
        """
        if not self.activo:
            return self
        faltan = [nombre for nombre, valor in {
            "phone_number_id_ref": self.phone_number_id_ref,
            "token_ref": self.token_ref,
            "app_secret_ref": self.app_secret_ref,
            "verify_token_ref": self.verify_token_ref,
        }.items() if not valor]
        if faltan:
            raise ValueError(
                f"canales.whatsapp esta 'activo' pero no declara: "
                f"{', '.join(faltan)}. Son los nombres de los secretos, no sus "
                f"valores; los valores se cargan aparte.")
        return self


class Canales(Base):
    whatsapp: CanalWhatsApp = Field(default_factory=CanalWhatsApp)
    web: dict[str, Any] = Field(default_factory=lambda: {"activo": True})


class AreaDeTrabajo(Base):
    """
    Donde trabaja una persona del equipo, y que agentes le corresponden por
    defecto.

    Es un PUNTO DE PARTIDA, no una restriccion: al dar de alta a alguien se
    eligen sus agentes a partir del area y despues se editan. Alguien de
    soporte que ademas atiende facturas termina con los dos, y eso tiene que
    poder expresarse.

    Se declara por empresa y no en la pantalla: las areas de un ISP no son las
    del siguiente, y hacerlas fijas en el frontend obliga a una sesion de
    codigo por cada alta de tenant.
    """
    # Nombre interno, estable. Es lo que se guarda por persona, asi que
    # cambiarlo deja huerfanas a las que ya lo tenian.
    nombre: str
    # Como se lee en pantalla.
    etiqueta: str
    # Agentes que precarga. Puede ser mas de uno, y puede estar vacio: un area
    # que todavia no tiene agente propio se puede declarar igual para poder
    # organizar a la gente, aunque no le de capacidades.
    agentes: list[str] = Field(default_factory=list)
    # Como se distingue el area de un vistazo en una pantalla.
    #
    # Van aca y no en el frontend por el mismo motivo que 'etiqueta': las
    # areas de un ISP no son las del siguiente. Una tabla de colores escrita
    # en la pantalla obligaria a tocar codigo para cada empresa nueva --
    # justo lo que 'nombre'/'etiqueta' ya existen para evitar.
    #
    # Los DOS son opcionales, y a proposito: sin ellos la pantalla deriva un
    # color estable del nombre y dibuja las iniciales. Un area recien
    # declarada se ve distinta de las demas sin que nadie elija nada; quien
    # quiera elegir, elige.
    #
    # 'icono' nombra un dibujo de un catalogo generico que conoce la pantalla
    # (llave, factura, edificio, red...), NUNCA un dibujo "de soporte de
    # Rapilink": el vocabulario es del producto, la eleccion es de la empresa.
    icono: str = ""
    color: str = ""
    # QUE VE ESTA AREA DE LA FICHA DEL CLIENTE (12/11/2026). Los campos de
    # CAMPOS_FICHA_DEL_CLIENTE (abajo) que una persona de esta area puede leer
    # en la Bandeja, en el detalle de un ticket y en la ficha por servicio.
    #
    # None -- no declararlo -- NO es "todo": es el defecto seguro del motor
    # (nucleo/seguridad/ficha_por_area.py), que deja afuera la cedula, el
    # correo y las coordenadas. Una lista vacia es valida y significa "nada de
    # la ficha": el area existe para organizar gente que no atiende clientes.
    #
    # Va en el AREA y no en el agente por el mismo motivo que la columna
    # 'asistente.area_colaborador': el area es lo que alguien decidio sobre la
    # persona; los agentes son capacidades que se le suman despues. Que
    # alguien de soporte reciba ademas el agente de facturacion no le tiene
    # que abrir la cedula de nadie.
    #
    # Los roles de gestion del CRM (ADMIN, SUPERVISOR, OPERACIONES) ven la
    # ficha entera sin mirar esto: deciden sobre el caso completo.
    ficha_cliente: list[str] | None = None

    @field_validator("color")
    @classmethod
    def _color_hex(cls, v: str) -> str:
        """
        Se acepta solo '#rrggbb'. No es purismo: el valor entra directo a un
        'style' de la pantalla, y aceptar cualquier texto seria dejar que la
        config escriba CSS arbitrario en la interfaz de todos.
        """
        if v and not re.fullmatch(r"#[0-9a-fA-F]{6}", v):
            raise ValueError(
                f"areas: color '{v}' invalido -- se espera '#rrggbb' (ej. '#2f6fed')")
        return v

    @field_validator("ficha_cliente")
    @classmethod
    def _campos_de_ficha(cls, v: list[str] | None) -> list[str] | None:
        """
        Solo campos del catalogo, sin repetir. Un nombre mal escrito
        ('cédula', 'telefono_1') no falla al usarse: deja el dato oculto y la
        pantalla dice «oculto para tu area» sin que nadie entienda por que.
        Se cae al cargar, que es donde se nota.
        """
        if v is None:
            return None
        desconocidos = sorted({c for c in v if c not in CAMPOS_FICHA_DEL_CLIENTE})
        if desconocidos:
            raise ValueError(
                f"areas: ficha_cliente nombra campos que no existen "
                f"({', '.join(desconocidos)}). Disponibles: "
                f"{', '.join(CAMPOS_FICHA_DEL_CLIENTE)}")
        return list(dict.fromkeys(v))


#  EL CATALOGO DE LA FICHA DEL CLIENTE (12/11/2026)
#  ------------------------------------------------
#  Lo que una persona del equipo puede llegar a ver del titular de un
#  servicio, con el nombre con que lo trae la ficha. Es vocabulario del
#  PRODUCTO, no de una empresa: cada empresa elige en su configuracion cuales
#  ve cada area ('AreaDeTrabajo.ficha_cliente'); cual es el criterio y como se
#  filtra vive en nucleo/seguridad/ficha_por_area.py.
#
#  Un campo que no esta aca no se entrega a ninguna persona, ni a gestion:
#  agregar uno a la lectura de la ficha sin agregarlo aca lo deja oculto para
#  todos, que es el lado seguro de equivocarse.
CAMPOS_FICHA_DEL_CLIENTE: tuple[str, ...] = (
    "id_servicio", "nombre", "cedula", "estado", "telefono", "email",
    "direccion", "localidad", "ciudad", "zona", "coordenadas",
    "plan_internet", "fecha_instalacion", "estado_facturas", "saldo",
    "fecha_corte",
)


# =============================================================================
#  LA ORGANIZACION DE LA EMPRESA
# =============================================================================
#
#  POR QUE ESTO ES CONFIGURACION Y NO CODIGO
#  ------------------------------------------
#  La oficina virtual dibujaba SEIS departamentos, y los seis estaban escritos
#  en el frontend. Se midio el 30/10/2026 de donde salian: de agrupar el campo
#  'area' de los roles configurados. O sea que la pantalla no mostraba la
#  organizacion de la empresa -- mostraba los GRUPOS DE SUS AGENTES, que es
#  otra cosa.
#
#  La diferencia no es terminologica y por eso esto existe:
#
#    * Un departamento puede no tener NINGUN agente. Recursos Humanos y
#      Auditoria son departamentos reales de un ISP y hoy no hay un agente que
#      los represente. Deducidos de los agentes, no existen; y una empresa que
#      mira su propia oficina y no ve a Recursos Humanos no esta viendo su
#      empresa.
#    * Dos areas distintas pueden ser UN departamento. 'Soporte Tecnico' y
#      'Atencion al Cliente' son dos etiquetas de rol y una sola puerta de
#      servicio.
#    * El organigrama cambia sin que cambien los agentes, y al reves.
#
#  Y hay un motivo de producto que manda sobre los tres: este software conecta
#  MUCHAS empresas. El ISP chico tiene cuatro departamentos en una planta; el
#  grande, quince en cinco niveles. Deducir la estructura de los agentes obliga
#  a una sesion de codigo por empresa nueva, que es exactamente lo que
#  CLAUDE.md 3.3 prohibe.
#
#  QUE DECLARA LA EMPRESA Y QUE SABE EL PRODUCTO
#  ----------------------------------------------
#  La empresa declara su ORGANIZACION: que departamentos tiene, como se llaman,
#  en que piso estan, que etiquetas de area les corresponden, que agente ocupa
#  cada puesto.
#
#  El producto sabe dibujar SALAS: cuanto mide cada una, donde van los muebles,
#  donde estan los escritorios. Eso es una biblioteca de plantillas genericas y
#  vive en la pantalla, igual que 'AreaDeTrabajo.icono' nombra un dibujo de un
#  catalogo que el motor no conoce. La empresa ELIGE una plantilla; no describe
#  geometria, que no es una decision que nadie quiera tomar en un formulario.
#
#  Por eso aqui no se valida que la plantilla exista: el motor no tiene el
#  catalogo. Lo que si se valida es todo lo que, mal escrito, haria que la
#  pantalla afirmara algo falso -- un agente sentado en dos sitios, un area
#  reclamada por dos departamentos, un piso que no existe.


def _validar_id_de_sala(v: str) -> str:
    """
    Un identificador estable, en minusculas y sin espacios.

    Es lo que se guarda y lo que se referencia, asi que cambiarlo rompe lo que
    ya apuntaba al valor viejo -- mismo criterio que 'AreaDeTrabajo.nombre'.
    Y se exige el formato porque este valor termina en una URL y en una clave
    de diccionario: aceptar 'NOC y Redes' como id daria dos identificadores
    distintos para la misma sala segun quien la escriba.
    """
    if not re.fullmatch(r"[a-z][a-z0-9_]*", v):
        raise ValueError(
            f"organizacion: identificador '{v}' invalido -- se espera minusculas, "
            f"numeros y '_', empezando por letra (ej. 'recursos_humanos')")
    return v


def _validar_acento(v: str) -> str:
    """
    El color de la sala, '#rrggbb' y nada mas.

    Mismo motivo que 'AreaDeTrabajo.color': el valor acaba en la interfaz de
    todos, y aceptar texto libre seria dejar que la configuracion de una
    empresa escriba lo que quiera ahi. Vacio es valido: la pantalla tiene un
    acento por defecto para la plantilla.
    """
    if v and not re.fullmatch(r"#[0-9a-fA-F]{6}", v):
        raise ValueError(
            f"organizacion: acento '{v}' invalido -- se espera '#rrggbb' "
            f"(ej. '#4f46e5')")
    return v


class Ocupacion(Base):
    """
    Quien ocupa un puesto de una sala. Se DECLARA, nunca se deduce.

    El 30/10/2026 la oficina sentaba a todos los agentes del area en orden
    hasta llenar los puestos, y dibujaba nueve empleados donde hay seis: tres
    de esos nueve roles no son empleados virtuales, son CAPACIDADES que se le
    asignan a una persona real del CRM. Se busco un campo que los distinguiera
    y no lo hay: 'orientado_a' separa 4 de 5 porque su valor por defecto es
    'colaborador'. Deducirlo de ahi habria cambiado una invencion por otra.

    Asi que la ocupacion es una declaracion. Un puesto que nadie declara queda
    vacio, y eso es informacion verdadera.
    """
    # El identificador del puesto DENTRO de la plantilla ('principal', 'p1').
    # No es global: dos salas de la misma plantilla tienen los mismos.
    puesto: str = Field(min_length=1, max_length=40)
    # El nombre del agente del catalogo de roles. Vacio = el puesto existe y
    # esta libre, que no es lo mismo que no existir.
    agente: str = ""
    # Como se rotula el puesto, si la empresa quiere otro nombre que el de la
    # plantilla. Vacio = el de la plantilla.
    nombre: str = ""
    # UNA PERSONA DEL EQUIPO (31/10/2026). El puesto lo ocupa alguien de carne
    # y hueso, no un agente.
    #
    # Hace falta porque sin esto la oficina virtual solo sabia dibujar tres
    # cosas --un agente, un agente declarado que el inventario no trae, y un
    # puesto vacio-- y una empresa de internet no esta hecha solo de agentes.
    # Un escritorio donde trabaja una persona se veia EXACTAMENTE IGUAL que uno
    # libre, asi que mirar la oficina decia que media empresa no existe.
    #
    # Es texto libre y a proposito: el motor no conoce las cuentas del CRM --no
    # puede, son dos sistemas-- y atarlo a un `user_id` obligaria a que toda
    # persona del organigrama tuviera cuenta. Ya se midio que no la tienen: los
    # auxiliares de campo no tienen celular asignado (08/10/2026). El nombre lo
    # escribe la empresa en su propio organigrama.
    #
    # NO es un permiso ni una identidad: no autoriza nada, no se usa como clave
    # y no entra en ninguna decision. Es un rotulo.
    persona: str = Field(default="", max_length=80)

    @model_validator(mode="after")
    def _un_solo_ocupante(self):
        """
        Un asiento, un ocupante. Las dos cosas a la vez no es un caso raro que
        haya que resolver: es un documento que no se puede dibujar, y la
        pantalla tendria que elegir una callando la otra.
        """
        if self.agente.strip() and self.persona.strip():
            raise ValueError(
                f"organizacion: el puesto '{self.puesto}' declara a la vez el "
                f"agente '{self.agente}' y la persona '{self.persona}': un "
                f"puesto lo ocupa uno de los dos")
        return self

    @field_validator("persona")
    @classmethod
    def _persona(cls, v: str) -> str:
        return v.strip()

    @field_validator("puesto")
    @classmethod
    def _identificador(cls, v: str) -> str:
        if not re.fullmatch(r"[a-z0-9][a-z0-9_\-]*", v):
            raise ValueError(
                f"organizacion: puesto '{v}' invalido -- se esperan minusculas, "
                f"numeros, '_' o '-'")
        return v


class EspacioDeTrabajo(Base):
    """
    Una sala que NO es un departamento: recepcion, direccion, una sala de
    reuniones.

    Existe como tipo aparte y no como un departamento mas porque no tiene lo
    que define a un departamento -- no agrupa areas de trabajo ni agentes -- y
    meterlo en la misma lista obligaria a que todos los campos de un
    departamento fueran opcionales. Entonces un departamento mal cargado, sin
    areas y sin puestos, pasaria la validacion haciendose pasar por un espacio.
    """
    id: str
    rotulo: str = Field(min_length=1, max_length=60)
    # En que nivel del edificio esta. Tiene que ser uno de los declarados.
    piso: int = Field(default=1, ge=-5, le=200)
    # Que sala del catalogo de la pantalla se usa para dibujarlo.
    plantilla: str = Field(min_length=1, max_length=40)
    acento: str = ""

    @field_validator("id")
    @classmethod
    def _identificador(cls, v: str) -> str:
        return _validar_id_de_sala(v)

    @field_validator("plantilla")
    @classmethod
    def _plantilla(cls, v: str) -> str:
        return _validar_id_de_sala(v)

    @field_validator("acento")
    @classmethod
    def _color_hex(cls, v: str) -> str:
        return _validar_acento(v)


class Departamento(Base):
    """
    Un departamento de la empresa. Puede no tener a nadie, y eso es valido.

    'areas' es la lista de etiquetas de area que caen en este departamento, y
    es un DATO por una razon medida: hay dos vocabularios de area que no
    coinciden. La configuracion declara identificadores ('operativo') y el
    campo 'area' de cada rol es texto libre ('Operaciones'). Con solo el
    identificador, el departamento del NOC salia vacio en produccion -- medido
    contra el YAML del tenant el 30/10/2026, no deducido. Aceptar parecidos
    seria peor: el dia que una empresa tenga las dos cosas sentaria al agente
    equivocado sin un error que lo explique.
    """
    id: str
    rotulo: str = Field(min_length=1, max_length=60)
    # La direccion de la que depende. Informativo, para la ficha.
    direccion: str = Field(default="", max_length=80)
    piso: int = Field(default=1, ge=-5, le=200)
    plantilla: str = Field(min_length=1, max_length=40)
    # Las etiquetas de area que este departamento reclama.
    areas: list[str] = Field(default_factory=list)
    # Roles que pertenecen al departamento y NO tienen puesto propio: son
    # capacidades asignadas a personas reales. Se muestran en la ficha, sin
    # escritorio. Ocultarlas seria otra forma de mentir.
    capacidades: list[str] = Field(default_factory=list)
    ocupaciones: list[Ocupacion] = Field(default_factory=list)
    acento: str = ""

    @field_validator("id")
    @classmethod
    def _identificador(cls, v: str) -> str:
        return _validar_id_de_sala(v)

    @field_validator("plantilla")
    @classmethod
    def _plantilla(cls, v: str) -> str:
        return _validar_id_de_sala(v)

    @field_validator("acento")
    @classmethod
    def _color_hex(cls, v: str) -> str:
        return _validar_acento(v)

    @model_validator(mode="after")
    def _un_puesto_una_vez(self) -> "Departamento":
        vistos: set[str] = set()
        for o in self.ocupaciones:
            if o.puesto in vistos:
                raise ValueError(
                    f"organizacion: el departamento '{self.id}' declara dos veces "
                    f"el puesto '{o.puesto}'")
            vistos.add(o.puesto)
        return self


class Piso(Base):
    """
    Un nivel del edificio.

    Los pisos son DATOS y no una constante igual a tres: tres es la
    configuracion de la empresa piloto. Un ISP de cuatro departamentos en una
    planta y uno de quince en cinco niveles tienen que poder expresarse sin
    tocar codigo, y por eso la cantidad no esta acotada aqui mas que por lo que
    un edificio puede ser.
    """
    nivel: int = Field(ge=-5, le=200)
    rotulo: str = Field(default="", max_length=60)


class Organizacion(Base):
    """
    La estructura de la empresa: sus pisos, sus departamentos y sus espacios.

    VACIA SIGNIFICA 'NO DECLARADA', y no 'una empresa sin departamentos'. Quien
    la sirva decide que hacer con eso; lo que no puede hacer es deducirla de
    los agentes, que es el error que este modelo vino a corregir.
    """
    pisos: list[Piso] = Field(default_factory=list)
    departamentos: list[Departamento] = Field(default_factory=list)
    espacios: list[EspacioDeTrabajo] = Field(default_factory=list)

    def declarada(self) -> bool:
        return bool(self.departamentos)

    @model_validator(mode="after")
    def _coherente(self) -> "Organizacion":
        #  1. Un identificador, una sala. Dos salas con el mismo id hacen que
        #     seleccionar una seleccione la otra, y que los puestos de las dos
        #     se llamen igual.
        ids: dict[str, str] = {}
        for d in self.departamentos:
            ids[d.id] = "departamento"
        for e in self.espacios:
            if e.id in ids:
                raise ValueError(
                    f"organizacion: '{e.id}' esta declarado como {ids[e.id]} y "
                    f"como espacio")
            ids[e.id] = "espacio"
        if len({d.id for d in self.departamentos}) != len(self.departamentos):
            raise ValueError("organizacion: hay departamentos con el mismo id")
        if len({e.id for e in self.espacios}) != len(self.espacios):
            raise ValueError("organizacion: hay espacios con el mismo id")

        #  2. Un piso que no existe no se puede dibujar. Si la empresa declara
        #     niveles, todo tiene que caer en uno; si no declara ninguno, no se
        #     exige nada -- una organizacion de una sola planta es legitima y
        #     no tiene por que escribir la planta.
        if self.pisos:
            niveles = {p.nivel for p in self.pisos}
            if len(niveles) != len(self.pisos):
                raise ValueError("organizacion: hay dos pisos con el mismo nivel")
            for sala in [*self.departamentos, *self.espacios]:
                if sala.piso not in niveles:
                    raise ValueError(
                        f"organizacion: '{sala.id}' esta en el piso {sala.piso} y "
                        f"ese piso no esta declarado")

        #  3. Un area, un departamento. Reclamada por dos, el mismo agente se
        #     dibujaria en dos salas y su trabajo se contaria dos veces. Se
        #     compara sin tildes ni mayusculas porque los dos vocabularios de
        #     area se escriben distinto: 'Atención al Cliente' y
        #     'atencion_cliente' son la misma etiqueta.
        duenio: dict[str, str] = {}
        for d in self.departamentos:
            for a in d.areas:
                clave = re.sub(r"[^a-z0-9]+", "_", _sin_tildes(a)).strip("_")
                if not clave:
                    continue
                if clave in duenio and duenio[clave] != d.id:
                    raise ValueError(
                        f"organizacion: el area '{a}' la reclaman "
                        f"'{duenio[clave]}' y '{d.id}'")
                duenio[clave] = d.id

        #  4. Un agente, un asiento. Sentado en dos sitios, la misma actividad
        #     animaria dos personajes y la empresa se veria con mas trabajo del
        #     que tiene. Tambien cubre el caso de sentarlo en dos
        #     departamentos, que es el que de verdad pasa al reorganizar.
        asiento: dict[str, str] = {}
        for d in self.departamentos:
            for o in d.ocupaciones:
                if not o.agente:
                    continue
                if o.agente in asiento:
                    raise ValueError(
                        f"organizacion: el agente '{o.agente}' esta sentado en "
                        f"'{asiento[o.agente]}' y en '{d.id}:{o.puesto}'")
                asiento[o.agente] = f"{d.id}:{o.puesto}"

        #  5. Sentado Y declarado como capacidad es una contradiccion: una cosa
        #     dice que tiene escritorio y la otra que no lo tiene.
        for d in self.departamentos:
            for cap in d.capacidades:
                if cap in asiento:
                    raise ValueError(
                        f"organizacion: '{cap}' es capacidad de '{d.id}' y a la vez "
                        f"ocupa el puesto '{asiento[cap]}'")
        return self


class IdentidadExterna(Base):
    """
    Como se identifica a un colaborador en el sistema donde de verdad se
    trabaja la orden -- para poder asignarle el trabajo a nombre suyo y no de
    un usuario fijo escrito en la config.

    Todo lo especifico del proveedor vive ACA, en el tenant: que herramienta
    lista a la gente y en que campos viene su id y su nombre. El nucleo
    ejecuta lo que se le declare y no sabe de quien se trata.
    """
    # Nombre interno del sistema. Es la llave con la que se guarda cada
    # identidad, asi que cambiarlo despues deja huerfanas las ya guardadas.
    sistema: str
    # Como se llama en pantalla ("Usuario en WispHub").
    etiqueta: str
    # Herramienta del catalogo que devuelve la gente asignable.
    herramienta_listado: str
    # En que campos de esa respuesta viene el id y el nombre de cada persona.
    campo_identificador: str = "id"
    campo_nombre: str = "nombre"


class TicketEscalado(Base):
    """
    Que ticket operativo se crea cuando un caso se pasa a una persona.

    Distinto del agendamiento automatico, y la diferencia es el proposito:
    'agendamiento_automatico' decide SI corresponde despachar un tecnico, y
    por eso pasa por un verificador contra el manual. Esto no decide nada --
    el caso YA se escalo-- solo deja el trabajo anotado donde la operacion
    lo ve, con un tecnico asignado, en vez de que viva solo en la bandeja
    interna del asistente.

    'condiciones' elige el ticket segun lo que la traza ya probo, porque el
    ASUNTO es lo que le dice al tecnico de que se trata antes de abrir nada:
    una lentitud sin causa identificada y una con la optica fuera de rango
    son dos trabajos distintos y en el catalogo del ISP suelen ser dos
    asuntos distintos. Sin condiciones, es el caso por defecto -- va ultimo.
    """
    herramienta: str
    condiciones: list[Precondicion] = Field(default_factory=list)
    # A que area del equipo le corresponde este trabajo. Con eso el codigo
    # resuelve a nombre de QUIEN se abre el ticket, en vez de dejarlo en el
    # tecnico fijo de la herramienta -- que hacia que todos los tickets de
    # todos los casos cayeran sobre la misma persona.
    #
    # Vacio = se usa el fijo. Es el respaldo, no un error: un caso que no
    # corresponde a ningun area declarada tiene que poder abrir ticket igual.
    area: str = ""
    # Con que asunto y prioridad entra. Vacios = los de la herramienta.
    #
    # Estan ACA y no en una herramienta por variante porque la variante la
    # decide la traza: dos entradas del mismo caso, con condiciones distintas,
    # abren tickets distintos. Declarar una herramienta casi identica por cada
    # combinacion es como se llega a nueve que solo se diferencian en dos
    # cadenas.
    #
    # El asunto tiene que existir en el catalogo del proveedor: verificado el
    # 22/08/2026, WispHub RECHAZA con 400 uno que no este en su lista.
    asunto: str = ""
    prioridad: str = ""


class AsuntoDesdeDexter(Base):
    """
    Un asunto con el que una persona puede abrir, desde "Nuevo ticket", el
    ticket en el sistema del ISP.

    'asunto' va LITERAL al proveedor: tiene que existir en su catalogo. 'area'
    decide a nombre de quien se abre alla (el responsable del area, igual que
    al escalar) y es el area que queda escrita en el caso. 'prioridad' es el
    codigo del proveedor; vacia = la de la herramienta.
    """
    asunto: str
    area: str = ""
    prioridad: str = ""


class MensajeAutomatico(Base):
    """
    Un momento en que Dexter le escribe a alguien por plantilla (28/10/2026).

    'plantilla' es el nombre en Meta; 'datos' dice QUE va en cada {{n}}, en
    orden -- claves de nucleo/config/mensajes_catalogo.py::CAMPOS, y solo las
    que ese momento ofrece. APAGADO POR DEFECTO. Que la plantilla exista y
    pida tantos valores como datos hay se comprueba contra Meta al guardar
    desde la pantalla (no aca: el esquema no habla con Meta).
    """
    activo: bool = False
    plantilla: str = ""
    datos: list[str] = Field(default_factory=list)
    # MODO PRUEBA (29/10/2026): mientras tenga algun numero, el aviso sale SOLO
    # a esos numeros y a nadie mas -- encendido y todo. Vacio = a todos. Asi
    # una empresa prueba un aviso nuevo con su propio telefono antes de
    # abrirlo a sus clientes. Numero completo, con indicativo de pais
    # (573001234567): es como llega el remitente de WhatsApp, y el motor no
    # supone de que pais es una empresa.
    solo_a: list[str] = Field(default_factory=list)

    @field_validator("solo_a")
    @classmethod
    def _numeros_de_prueba(cls, v: list[str]) -> list[str]:
        out: list[str] = []
        for crudo in v or []:
            n = re.sub(r"[\s\-().+]", "", str(crudo))
            if not n:
                continue
            if not n.isdigit() or not 8 <= len(n) <= 15:
                raise ValueError(
                    f"'{crudo}' no es un numero de WhatsApp: escribilo completo, con el "
                    f"indicativo del pais y sin letras (ej. 573001234567).")
            if n not in out:
                out.append(n)
        return out


class EncuestaWhatsApp(Base):
    """
    Lo propio de la encuesta de satisfaccion (28/10/2026). La plantilla, sus
    datos y si esta encendida son los de cualquier mensaje automatico:
    mensajes_automaticos['encuesta_cierre'].

    'opciones' es el texto EXACTO de cada boton de la plantilla y el puntaje
    (1 a 5) que vale: un boton que no este aca no se cuenta como nota. Ver
    nucleo/seguimiento/encuesta.py.
    """
    opciones: dict[str, int] = Field(default_factory=lambda: {
        "Excelente": 5, "Buena": 4, "Regular": 3, "Mala": 1})
    agradecimiento: str = "¡Gracias por tu respuesta! Nos ayuda a mejorar."
    vigencia_horas: int = Field(default=72, ge=1, le=720)
    #: Desde que puntaje cuenta como "satisfecho" en "Calidad de la atencion".
    satisfecho_desde: int = Field(default=4, ge=1, le=5)
    #: Cuantos minutos despues de CERRAR el caso sale la encuesta (29/10/2026).
    #: La espera existe para que un caso cerrado por error y reabierto al rato
    #: no la reciba: justo antes de mandarla se vuelve a mirar que siga
    #: cerrado. Era fija en el CRM (30, la misma que la de correo); ahora la
    #: elige la empresa. 0 = en cuanto se cierra (sin esa proteccion).
    espera_minutos: int = Field(default=30, ge=0, le=1440)

    @field_validator("opciones")
    @classmethod
    def _puntajes_validos(cls, v):
        malos = [k for k, p in v.items() if not 1 <= int(p) <= 5]
        if malos:
            raise ValueError(f"encuesta_whatsapp.opciones: el puntaje va de 1 a 5 ({malos})")
        return v


class TicketsDesdeDexter(Base):
    """
    Que se puede abrir en el sistema del ISP desde "Nuevo ticket" (26/10/2026).

    VACIO = APAGADO: sin asuntos declarados (y sin el catalogo del proveedor)
    el formulario no ofrece crear el ticket alla. Un asunto que no este en la
    lista se rechaza antes de llamar al proveedor.

    'asuntos' son los FRECUENTES, con su area y su prioridad. Con
    'catalogo_del_proveedor' la pantalla ofrece ademas TODOS los del ISP
    (28/10/2026: el usuario pidio "todos los que estan en WispHub"); esos van
    con 'area_por_defecto' y 'prioridad_por_defecto'. Leerlo exige una
    herramienta con 'lista_asuntos_ticket'.

    'buscar_por_nombre' arma en memoria un padron de servicio, nombre y estado
    de TODOS los clientes, para buscar por nombre: el filtro por nombre del
    proveedor puede no servir (el de WispHub compara exacto contra los nombres
    de pila, sin apellidos -- medido el 28/10/2026). Se renueva cada
    'padron_vigencia_horas' y nunca se escribe a disco ni a la base.
    """
    asuntos: list[AsuntoDesdeDexter] = Field(default_factory=list)
    catalogo_del_proveedor: bool = False
    area_por_defecto: str = ""
    prioridad_por_defecto: str = ""
    buscar_por_nombre: bool = False
    padron_vigencia_horas: int = Field(default=6, ge=1, le=48)
    # Prioridad del CRM -> codigo del proveedor (28/10/2026). Con esto la
    # prioridad que elige la persona en el formulario es la que llega alla;
    # sin esto llegaba la del asunto y el formulario mentia. Un valor que no
    # este aca cae a la del asunto.
    prioridades: dict[str, str] = Field(default_factory=dict)


class Escalamiento(Base):
    activar_si: list[str] = Field(default_factory=list)
    destino_rol: str | None = None
    mensaje: str = ""
    # El mensaje CAMBIA segun por que se escala, porque no todos los motivos
    # son una queja. El generico esta escrito para alguien molesto ("entiendo
    # tu molestia") y suena mal cuando el cliente pidio un tramite y todo
    # salio bien: se lo vio en produccion el 28/08/2026 con un cambio de clave
    # de WiFi, donde el cliente no se habia quejado de nada.
    #
    # Clave = motivo de 'activar_si'. Un motivo sin entrada usa el generico,
    # asi que agregar uno nuevo nunca deja al cliente sin respuesta.
    mensajes_por_motivo: dict[str, str] = Field(default_factory=dict)
    # Lo que se le dice al cliente que ESCRIBE DE NUEVO despues de haber sido
    # escalado, mientras ninguna persona tomo el caso todavia. NO es el mismo
    # texto del anuncio: ese dice "te paso con un compañero" y repetirlo suena
    # a que el pase nunca ocurrio.
    #
    # Medido el 08/09/2026: escalada a las 19:56:30, el cliente contesta "ok"
    # a las 19:56:57 y recibe palabra por palabra "Perdon, no estoy logrando
    # resolverlo por aca. Te paso con un compañero..." -- el mismo anuncio,
    # como si empezara de nuevo.
    #
    # Vacio cae a un texto interno para que ningun tenant se quede sin
    # respuesta en ese turno.
    mensaje_ya_escalada: str = ""
    # Y que decirle cuando el traspaso NO se pudo registrar en ningun lado.
    # Los de arriba anuncian algo que ya paso; este anuncia que no paso, y por
    # eso no puede ser el mismo texto con otro tono: los otros cierran el
    # tema, este tiene que pedirle al cliente que vuelva a escribir, porque
    # el reintento necesita un mensaje suyo.
    mensaje_si_falla: str = ""
    # Frases con las que ESTE tenant promete que una persona va a atender.
    #
    # Se usan para un candado y no para redactar: cuando el traspaso NO quedo
    # confirmado, si la respuesta del modelo contiene una de estas, se
    # sustituye por 'mensaje_si_falla'. Nace del 02/09/2026 -- el evaluador se
    # cayo por timeout, nadie decidio escalar, y el modelo le dijo al cliente
    # que su caso ya estaba con un colaborador humano.
    #
    # Van aca y no en el motor porque son las palabras de cada empresa. Vacio
    # = no se revisa nada, asi que nadie estrena la sustitucion sin pedirla.
    frases_de_traspaso: list[str] = Field(default_factory=list)
    # Cual de los motivos de 'activar_si' significa "el cliente PIDIO hablar
    # con una persona", y con que palabras lo pide en esta empresa.
    #
    # El evaluador elige el motivo de una lista de nombres pelados, y en
    # español "solicitud explicita" se lee como "pidio algo explicitamente" --
    # que es lo que hace cualquiera al escribir. El 02/09/2026 clasifico asi
    # un "hola, cual es mi plan?" y abrio un caso que nadie pidio.
    #
    # Declarando los dos, el codigo exige EVIDENCIA en un mensaje del cliente
    # antes de aceptar ese motivo. Faltando cualquiera de los dos no se
    # revisa nada: ninguna empresa estrena la exigencia sin pedirla.
    motivo_pide_humano: str = ""
    frases_pide_humano: list[str] = Field(default_factory=list)
    # Entre pedirlo y no pedirlo hay una franja enorme: "esto no me lo estas
    # solucionando", "ya estoy cansado". No es un pedido --escalar ahi abre
    # casos que nadie pidio-- pero tampoco es una consulta cualquiera.
    #
    # Ahi no se decide: se PREGUNTA, y decide la respuesta del cliente. Vacio
    # = no se pregunta nunca, que es el comportamiento de siempre: ninguna
    # empresa estrena esto sin escribir la pregunta que quiere hacer.
    pregunta_pide_humano: str = ""
    # Cuantas veces se puede hacer esa pregunta en una conversacion. Es el
    # freno del bucle, y va en codigo y no en el prompt: un cliente molesto
    # que contesta "bueno..." recibiria la misma pregunta en cada turno.
    maximo_preguntas_pide_humano: int = 1
    # Vocabulario propio de la empresa para las tres listas. La ESTRUCTURA del
    # idioma (un "si" al principio, una negacion, una queja de que esto no se
    # soluciona) la reconoce el motor; lo que cambia entre empresas y entre
    # regiones son las palabras -- "de una", "listo pues", "asi estoy bien".
    frases_intencion_ambigua: list[str] = Field(default_factory=list)
    frases_afirmativas: list[str] = Field(default_factory=list)
    frases_negativas: list[str] = Field(default_factory=list)
    # Horas sin que el cliente conteste antes de cerrar el caso solo. 0 = nunca
    # se cierra por tiempo, que es el valor por defecto: un caso que se cierra
    # sin que nadie lo decida es peor que uno viejo abierto, y ninguna empresa
    # deberia estrenar ese comportamiento sin pedirlo.
    #
    # Se cuenta desde el ULTIMO mensaje del cliente. Si escribe despues de que
    # se cerro, el asistente lo atiende normal y abre lo que haga falta -- no
    # se pierde nada, se cierra lo que quedo esperando.
    cerrar_sin_respuesta_horas: int = 0
    # Que se deja escrito en el ticket del sistema del ISP al cerrarlo asi. Sin
    # una linea que diga por que, quien lo audite tiene que reconstruirlo desde
    # el chat -- justo lo que ese registro existe para evitar.
    texto_cierre_sin_respuesta: str = ""
    # Y lo que se deja escrito cuando el que cierra es el propio cliente
    # diciendo que ya quedo resuelto.
    texto_cierre_confirmado: str = ""
    # Y lo que se le dice AL CLIENTE en ese ultimo mensaje. Distinto del de
    # arriba: aquel lo lee quien audita el ticket, este lo lee el cliente.
    mensaje_cierre_cliente: str = ""
    # Un escape a humano SIEMPRE disponible, no solo por deteccion automatica.
    siempre_disponible: bool = True
    # Caso de 'manual.casos' -> nombre de Herramienta a ejecutar en CODIGO
    # (nunca via tool-calling del modelo) cuando el verificador de
    # nucleo/seguimiento/agendamiento.py confirma que el checklist de ese
    # caso quedo completo. Vacio por defecto: ningun tenant ni ningun caso
    # agenda solo sin declararlo a proposito aca.
    agendamiento_automatico: dict[str, str] = Field(default_factory=dict)
    # Caso de 'manual.casos' -> que ticket operativo se crea al escalar. Se
    # evalua en orden y gana el PRIMERO cuyas condiciones cumpla la traza;
    # una entrada sin condiciones es el caso por defecto. Ver TicketEscalado.
    ticket_al_escalar: dict[str, list[TicketEscalado]] = Field(default_factory=dict)
    # Caso de 'manual.casos' -> area del equipo que ATIENDE la conversacion.
    #
    # Distinto del area del ticket, aunque casi siempre coincidan: una cosa es
    # quien sigue hablando con el cliente y otra quien hace el trabajo. Pueden
    # ser areas distintas y el modelo tiene que poder decirlo.
    #
    # Sin esto el caso se crea SIN asignar, y ahi no queda "visible para
    # todos": el CRM muestra a quien no es administrador solo lo suyo, asi que
    # un caso sin dueño es un caso que el equipo NO VE. Medido el 23/08/2026
    # sobre la instancia real: 54 casos escalados, y las dos personas del
    # equipo veian cero.
    area_por_caso: dict[str, str] = Field(default_factory=dict)
    # Estados en los que un caso ya NO ocupa a nadie. Todo lo demas cuenta
    # como carga: lo que la persona ya empezo y lo que tiene esperando.
    #
    # Contar solo lo empezado dejaba invisible la cola de alguien: quien tiene
    # ocho casos sin abrir figuraba tan libre como quien no tiene ninguno, y
    # se le seguian dando mas.
    #
    # Se declara por empresa porque son las palabras del CRM de cada una, no
    # del motor.
    estados_cerrados: list[str] = Field(default_factory=list)
    # Caso de 'manual.casos' -> condiciones sobre la TRAZA que, si se
    # cumplen, bastan para agendar SIN pasar por el verificador del manual.
    #
    # Existe porque el verificador contrasta contra el procedimiento que el
    # RAG recupere, y ese procedimiento esta escrito para una persona que
    # atiende, no para un agente que ya midio la OLT. Visto el 21/08/2026:
    # una falla sin señal optica quedaba sin agendar porque el checklist
    # recuperado (el de WiFi, traido por parecido) exigia "¿que mensaje
    # aparece en el dispositivo?" -- una pregunta imposible de contestar
    # cuando no hay ninguna conexion de la cual leer un mensaje.
    #
    # Solo para ramas donde la evidencia YA es dura y viene de la red, no
    # del relato del cliente. Cada condicion usa la misma forma que
    # 'Herramienta.exige_previas' y se evalua contra el historial: si
    # CUALQUIERA se cumple, se agenda. Vacio = todo pasa por el verificador,
    # que es el comportamiento de siempre.
    evidencia_suficiente: dict[str, list[Precondicion]] = Field(default_factory=dict)
    # El reverso: condiciones de la traza con las que agendar seria un ERROR,
    # aunque el checklist este completo. Existe por la caida compartida --
    # desde la ONU de un cliente se ve IGUAL que su propia fibra cortada, que
    # es justo la evidencia que agenda sola. Sin esto, treinta reportes de la
    # misma caida despachan treinta tecnicos. Ver
    # nucleo/seguimiento/agendamiento.py:veto_de_agendamiento.
    no_agendar_si: dict[str, list[Precondicion]] = Field(default_factory=dict)
    # Motivos de 'activar_si' que NO escalan la primera vez que aparecen: el
    # asistente se queda una vuelta mas e intenta resolver. Si el motivo
    # vuelve a aparecer, escala sin discutir.
    #
    # Nace de un caso real (15/08/2026): un cliente escribio "el internet no
    # sirve para una verga" en su primer reclamo, el modelo lo leyo como
    # 'frustracion_detectada' y la conversacion se fue a un humano antes de
    # que se intentara ningun diagnostico. En un ISP eso es casi todo el que
    # se queda sin servicio -- el asistente pasaba de atender a filtrar
    # llamadas.
    #
    # Que quede por tenant y por motivo, y no fijo en el codigo, es
    # deliberado: otro ISP puede querer que un insulto pase a una persona de
    # inmediato, y esa es una decision suya. Un motivo que no este aca escala
    # como siempre, a la primera -- entre ellos 'solicitud_explicita', que es
    # el cliente PIDIENDO un humano y nunca debe hacerse esperar.
    #
    # La vuelta se concede a CUALQUIER rol, pero la nota que la acompaña
    # depende de lo que ese rol puede hacer (nucleo/seguimiento/forzado.py,
    # por_que_posponer): a un rol con herramientas se le pide que las use; a
    # un rol que solo puede derivar --el de entrada-- se le pide que derive,
    # porque pedirle "usa tus herramientas" era pedirle lo imposible y su
    # escalada se posponia para siempre (25/09/2026). Y una escalada forzada
    # por un hecho (escalar_si_falla, escalar_al_completar, pedido explicito)
    # nunca se pospone, este o no su motivo en esta lista: el schema no lo
    # valida todavia, el codigo si lo corta.
    intentar_resolver_antes: list[str] = Field(default_factory=list)


class CierreInactivasIA(Base):
    """
    El cierre automatico de lo que atendio SOLO el asistente.

    POR QUE DOS COHORTES Y NO UN TOPE
    ---------------------------------
    La primera version de esta guarda era un tope por pasada, ordenando por
    mas antigua primero. Estaba mal de dos formas, las dos medidas:

      - Ordenar por antiguedad cierra EL BACKLOG PRIMERO, que es exactamente
        lo que el tope pretendia evitar.
      - El reloj corre cada 60 minutos. Con tope 10 eso son 240 cierres por
        dia: las 147 historicas se iban en 0,6 dias, no en dos semanas.

    Lo que hace falta no es ir mas despacio: es una FRONTERA TEMPORAL. Las
    conversaciones que entran a la regla despues del corte son flujo normal y
    se cierran solas; las anteriores son backlog y no se tocan hasta que
    alguien lo habilite a proposito.

    'rollout_cutoff' es la marca. Sin ella no se cierra NADA -- ni flujo ni
    backlog. Es fail-closed a proposito: desplegar este codigo no puede
    empezar a cerrar conversaciones sin que alguien haya elegido desde cuando.

    UNA CONVERSACION VIEJA QUE VUELVE A HABLAR ES FLUJO NORMAL
    ----------------------------------------------------------
    El corte se compara contra la ULTIMA ACTIVIDAD, no contra la fecha de
    creacion. Una de 2026-08 que recibio un mensaje despues del corte ya no es
    backlog: entro a la regla nueva por la puerta de adelante.
    """
    # Apagado por defecto. El interruptor propio de ESTE trabajo: apagar el
    # reloj entero para frenarlo se llevaria puestos los otros dos, que son
    # legitimos.
    habilitado: bool = False

    # Desde cuando cuenta la regla. Sin esto no se cierra nada.
    rollout_cutoff: datetime | None = None

    # El backlog anterior al corte. Aparte, y apagado hasta que se mire.
    backfill_habilitado: bool = False
    # Cuantas del backlog por pasada. Con el reloj cada hora, 10 son 240 al
    # dia -- el numero importa y por eso se configura, no se fija en codigo.
    backfill_lote: int = Field(default=10, ge=1, le=500)


class Limites(Base):
    # CUANTOS TURNOS DE ESTA EMPRESA PUEDEN CORRER A LA VEZ.
    #
    # Los datos de cada empresa ya estan aislados; la CAPACIDAD no lo estaba.
    # Una con un corte masivo --quinientos clientes escribiendo a la vez--
    # llena los hilos del motor y las demas esperan detras, aunque no compartan
    # una sola fila. Este tope convierte la avalancha de una en una fila de esa
    # una.
    #
    # None = sin tope, que es como funciono siempre. Nace apagado porque
    # encenderlo INTRODUCE ESPERA: con el tope puesto, el turno 11 aguarda a
    # que termine alguno de los 10 en curso. Cual es el numero bueno depende
    # del volumen real de cada empresa y del tiempo que tarde su modelo, y eso
    # se mide antes de elegirlo -- no se adivina desde el esquema.
    max_turnos_simultaneos: int | None = Field(default=None, ge=1)
    max_conversaciones_dia: int | None = None
    max_costo_usd_mes: float | None = None
    # Que se le dice al cliente cuando la empresa alcanzo su tope de gasto.
    #
    # Es dato de empresa y no texto del nucleo por el motivo de siempre: el
    # dialecto. Una empresa colombiana que configuro tuteo no puede recibir un
    # voseo rioplatense porque el limite salto un martes.
    #
    # Y NO dice que se alcanzo un tope: eso es asunto interno entre la
    # plataforma y la empresa, no algo que un cliente que se quedo sin internet
    # tenga que leer. Se le dice lo unico que le sirve -- que lo va a atender
    # una persona.
    mensaje_al_alcanzar_tope: str = ""
    alerta_al_porcentaje: int = Field(default=80, ge=1, le=100)
    retencion_conversaciones_dias: int = Field(default=365, ge=1)
    # Horas sin un solo mensaje despues de las cuales la conversacion se cierra
    # sola y el proximo mensaje abre una nueva. None = no se cierra por tiempo
    # (el comportamiento viejo).
    #
    # Existe porque sin esto una conversacion no se cierra nunca salvo que el
    # evaluador la marque resuelta o la cierre una persona: medido el
    # 18/08/2026, una acumulo 67 mensajes a lo largo de 180 horas, mezclando
    # tres problemas distintos. Con ese contexto el modelo vuelve a preguntar
    # lo ya contestado y, peor, repite mediciones viejas como si fueran de
    # ahora.
    #
    # Lo que se sabia del cliente NO se pierde al cerrar: se guarda un resumen
    # (ver nucleo/seguimiento/resumen.py) que se le entrega al modelo cuando
    # esa persona vuelve a escribir.
    horas_inactividad_cierra: int | None = Field(default=None, ge=1)
    # Separada de la de arriba y mucho mas corta, a proposito: una conversacion
    # escrita es barata de guardar y util para depurar; una foto pesa y puede
    # mostrar la casa, la cedula o una cara. La foto sirve para resolver el
    # caso, y un caso vive dias. Ver supabase/202608121842_multimedia.sql.
    retencion_multimedia_dias: int = Field(default=30, ge=1)


class PromesasPago(Base):
    """
    La politica de promesas de pago de ESTA empresa.

    Los valores son decisiones COMERCIALES y no tiene sentido que los fije la
    plataforma: cuantos dias de gracia da un ISP, hasta que monto, y cada
    cuanto le acepta una promesa al mismo cliente. Van vacios a proposito --
    ver 'faltan_valores()': sin ellos la accion no se ofrece, en vez de
    ofrecerse con numeros que nadie decidio.

    Las REGLAS, en cambio, son de plataforma y viven en codigo
    (nucleo/facturacion/promesas.py). Esto es solo donde se aprietan.
    """
    #: Cuantos dias hacia adelante puede pedir el cliente. Sin tope, "prometo
    #: pagar en seis meses" es servicio gratis por seis meses.
    dias_maximos_promesa: int | None = Field(default=None, ge=1)
    #: Tope del monto de la factura. 0 = sin tope (y es distinto de None:
    #: None es "nadie lo decidio", 0 es "se decidio que no hay tope").
    monto_maximo_promesa: float | None = Field(default=None, ge=0)
    #: Minimo entre dos promesas al mismo cliente. Es la unica defensa contra
    #: el que promete todos los meses -- y es PARCIAL: solo ve las promesas
    #: que registro Dexter, no las que un agente cargo en el panel de WispHub,
    #: porque esa API no permite consultarlas.
    dias_entre_promesas: int | None = Field(default=None, ge=0)
    #: Se deja en true y no se toca hasta que exista una lectura independiente
    #: de promesas vigentes. Mientras no exista, la persona que aprueba es lo
    #: unico que cubre el punto ciego de arriba.
    requiere_aprobacion_humana: bool = True

    def faltan_valores(self) -> list[str]:
        """Lo que la empresa todavia no decidio. Vacio = politica completa."""
        return [c for c in ("dias_maximos_promesa", "monto_maximo_promesa",
                            "dias_entre_promesas")
                if getattr(self, c) is None]


class DesenlacePropio(Base):
    """
    Un codigo de desenlace de ESTA empresa (contrato §3.5, B6).

    'categoria_base' es obligatoria y tiene que ser uno de los doce codigos de
    plataforma (I16). No es burocracia: es lo unico que permite que las
    metricas sumen entre empresas que le ponen nombres distintos a la misma
    falla. Sin ella, 'fibra_poste_17' seria un dato que solo entiende quien lo
    escribio.

    El catalogo base vive en codigo (nucleo/relevo/desenlaces.py) y funciona
    sin que nadie configure nada. Esto es la extension, no el reemplazo: un
    codigo base no se puede redefinir aca.
    """
    codigo: str
    nombre: str
    categoria_base: str


class Desenlaces(Base):
    """
    Que puede elegir un operador al cerrar a mano (T17).

    'ocultos' saca codigos base de la LISTA, no del significado: lo ya cerrado
    con ellos conserva su categoria, y la plataforma sigue escribiendo
    'sin_respuesta_cliente' en el cierre por plazo aunque este oculto -- ahi no
    hay ninguna eleccion que ocultar.
    """
    propios: list[DesenlacePropio] = Field(default_factory=list)
    ocultos: list[str] = Field(default_factory=list)


# El atajo se escribe despues de una barra en el compositor («/saludo»), asi
# que es lo que entra en una palabra: minusculas, digitos, guion y guion bajo.
# Sin espacios ni tildes a proposito -- el filtro de la lista compara lo que
# va despues de la barra con el atajo, y una tilde que el teclado escribe de
# una forma y la configuracion guarda de otra haria que «/atencion» no
# encuentre «atención».
ATAJO_RESPUESTA = re.compile(r"[a-z0-9][a-z0-9_-]{0,29}")
#: Cuanto puede medir el texto de una respuesta rapida. Un mensaje de WhatsApp
#: admite 4096, pero esto es un texto que se reutiliza: uno de mil caracteres
#: ya es un instructivo, y un instructivo va como documento o plantilla.
RESPUESTA_RAPIDA_MAXIMO = 1000
#: Cuantas puede tener una empresa. La lista viaja con cada apertura de una
#: conversacion: el tope es lo que la mantiene en kilobytes.
RESPUESTAS_RAPIDAS_MAXIMO = 100


class RespuestaRapida(Base):
    """
    Un texto guardado que se inserta escribiendo «/atajo» en el compositor de
    la Bandeja (11/11/2026), como las respuestas rapidas de WhatsApp Business.

    Es de cada empresa porque es texto que lee SU cliente, con SU tono: el
    saludo, el horario, como se reinicia un equipo. '{nombre}' en el texto se
    reemplaza por el primer nombre del cliente cuando se conoce; lo resuelve
    la pantalla, que es la que tiene la conversacion abierta.
    """
    atajo: str
    texto: str

    @field_validator("atajo")
    @classmethod
    def _atajo_valido(cls, v: str) -> str:
        v = (v or "").strip()
        if not ATAJO_RESPUESTA.fullmatch(v):
            raise ValueError(
                f"el atajo '{v}' no sirve: hasta 30 caracteres, en minúsculas, "
                "sin espacios ni tildes (letras, números, '-' y '_').")
        return v

    @field_validator("texto")
    @classmethod
    def _texto_valido(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("una respuesta rápida sin texto no inserta nada.")
        if len(v) > RESPUESTA_RAPIDA_MAXIMO:
            raise ValueError(
                f"el texto tiene {len(v)} caracteres; el máximo es {RESPUESTA_RAPIDA_MAXIMO}.")
        return v


# La paleta de las etiquetas del equipo (11/11/2026). CERRADA y por NOMBRE, no
# un hexadecimal libre: el color lo pinta la pantalla con sus tokens, en claro
# y en oscuro, y con un contraste medido contra el texto. Un "#ff00aa" de un
# formulario no tiene version oscura ni garantia de leerse, y un nombre que la
# pantalla no conoce no se dibuja. Agregar un color es decision del producto:
# va aca y en lib/conversaciones/etiquetas.js, juntos.
COLORES_DE_ETIQUETA = ("gris", "rojo", "naranja", "amarillo", "verde", "azul", "violeta", "rosa")
ColorDeEtiqueta = Literal["gris", "rojo", "naranja", "amarillo", "verde", "azul", "violeta", "rosa"]
# La clave es un identificador: minusculas, digitos y guion bajo, y empieza con
# letra. Es lo que se guarda en asistente.etiquetas_de_chat; el nombre se
# puede cambiar sin tocar los chats que la tienen.
CLAVE_DE_ETIQUETA = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
ETIQUETAS_DEL_EQUIPO_MAXIMO = 30
NOMBRE_DE_ETIQUETA_MAXIMO = 30


class EtiquetaDelEquipo(Base):
    """
    Una etiqueta que una PERSONA le pone a un chat (11/11/2026): «Cliente VIP»,
    «Moroso». Varias por chat, con color, como en WhatsApp Business.

    NO es 'Conversaciones.etiquetas': esa es la taxonomia que el MODELO elige
    al escalar y alimenta metricas. Esta no la lee el modelo ni decide nada en
    el motor: ordena el trabajo del equipo y se filtra en la cola. La
    asignacion a cada chat vive en asistente.etiquetas_de_chat; aca solo el
    catalogo de la empresa.
    """
    clave: str
    nombre: str
    color: ColorDeEtiqueta = "gris"

    @field_validator("clave")
    @classmethod
    def _clave_es_identificador(cls, v: str) -> str:
        if not CLAVE_DE_ETIQUETA.match(v or ""):
            raise ValueError(
                f"'{v}' no sirve como clave de etiqueta: minusculas, digitos y guion bajo, "
                "empezando con una letra, hasta 40 caracteres.")
        return v

    @field_validator("nombre")
    @classmethod
    def _nombre_corto(cls, v: str) -> str:
        v = " ".join((v or "").split())
        if not v:
            raise ValueError("una etiqueta necesita un nombre.")
        if len(v) > NOMBRE_DE_ETIQUETA_MAXIMO:
            raise ValueError(
                f"el nombre '{v}' tiene {len(v)} caracteres; el maximo es "
                f"{NOMBRE_DE_ETIQUETA_MAXIMO}: se dibuja como un chip en la fila de la cola.")
        return v


class Conversaciones(Base):
    """
    Configuracion de la bandeja de conversaciones con clientes finales.

    'etiquetas' es la taxonomia fija que el modelo puede elegir al escalar
    una conversacion a un humano (nucleo/seguimiento/escalamiento.py) -- vía
    tool-calling forzado, igual que cualquier otra herramienta, así que
    nunca inventa una categoria fuera de esta lista.
    """
    etiquetas: list[str] = Field(default_factory=list)
    # Como se LEE en pantalla cada clave de motivo ('escalamiento.activar_si'),
    # de etiqueta (arriba) o de caso ('manual.casos'). Las claves son
    # identificadores y la Bandeja las mostraba con el guion bajo cambiado por
    # un espacio: «frustracion detectada», «informacion a confirmar»,
    # «facturacion» -- sin tildes, porque un identificador no las lleva
    # (29/10/2026). Son palabras de cada empresa, igual que las listas.
    #
    # Una clave sin rotulo se sigue mostrando como antes, asi que agregar un
    # motivo nunca deja una fila sin texto. Un rotulo cuya clave ya no existe
    # NO se rechaza aca: haria fallar el guardado de quien borro el caso, con
    # un error sobre otra cosa. El editor las descarta al guardar
    # (editor.guardar_rotulos_bandeja).
    rotulos: dict[str, str] = Field(default_factory=dict)
    # Cuantos dias mira el aviso de reincidencia (29/10/2026): "este numero
    # tuvo N conversaciones en los ultimos X dias". Es un HECHO, no un
    # veredicto, y por eso tiene un valor de partida. 0 = no se muestra.
    reincidencia_dias: int = Field(default=30, ge=0, le=365)
    # Lo que se le pregunta al cliente ANTES de cerrar su conversacion.
    #
    # Ninguna conversacion se cierra por lo que el modelo interprete de un
    # "ok" o un "gracias": se le pregunta, y se cierra con lo que conteste. El
    # 28/08/2026 se cerro un caso --chat, ticket y todo-- porque el cliente
    # contesto "ok" a un aviso del asistente, con el trabajo sin hacer.
    #
    # Vacio = se cierra sin preguntar (comportamiento viejo). Se declara por
    # empresa porque es texto que lee un cliente, y el tono es de cada una.
    pregunta_antes_de_cerrar: str = ""
    # RESPUESTAS RAPIDAS (11/11/2026): textos guardados que una persona inserta
    # escribiendo «/atajo» en el compositor. Quien atiende escribe veinte veces
    # por turno el mismo saludo y el mismo «reinicie el equipo»; tipearlo cada
    # vez es tiempo y es la puerta de la falta de ortografia frente al cliente.
    # Son de la empresa y se editan en Ajustes → Bandeja. Vacia = el «/» no
    # abre nada. El atajo es unico: dos con el mismo nombre harian que elegir
    # uno dependa del orden de la lista.
    respuestas_rapidas: list[RespuestaRapida] = Field(default_factory=list)

    @field_validator("respuestas_rapidas")
    @classmethod
    def _respuestas_unicas(cls, v: list[RespuestaRapida]) -> list[RespuestaRapida]:
        if len(v) > RESPUESTAS_RAPIDAS_MAXIMO:
            raise ValueError(
                f"hay {len(v)} respuestas rápidas; el máximo es {RESPUESTAS_RAPIDAS_MAXIMO}.")
        vistos: set[str] = set()
        for r in v:
            if r.atajo in vistos:
                raise ValueError(f"el atajo '/{r.atajo}' está repetido.")
            vistos.add(r.atajo)
        return v

    # Las etiquetas que el EQUIPO le pone a cada chat (11/11/2026), con su
    # color. NO es 'etiquetas' (arriba), que elige el modelo. Se editan desde
    # /settings/bandeja (editor.guardar_etiquetas_del_equipo); la asignacion a
    # cada chat vive en asistente.etiquetas_de_chat. Vacio = la Bandeja no
    # ofrece etiquetar.
    etiquetas_del_equipo: list[EtiquetaDelEquipo] = Field(default_factory=list)

    @model_validator(mode="after")
    def _etiquetas_del_equipo_unicas(self) -> "Conversaciones":
        """
        Dos etiquetas con la misma clave se guardarian bien y se leerian mal:
        un chat marcado con esa clave no sabria cual de las dos es. Y dos con
        el mismo nombre son dos chips iguales que filtran distinto.
        """
        etiquetas = self.etiquetas_del_equipo
        if len(etiquetas) > ETIQUETAS_DEL_EQUIPO_MAXIMO:
            raise ValueError(
                f"hay {len(etiquetas)} etiquetas del equipo; el maximo es "
                f"{ETIQUETAS_DEL_EQUIPO_MAXIMO}: es un filtro de la cola, no una taxonomia.")
        claves = [e.clave for e in etiquetas]
        repetidas = sorted({c for c in claves if claves.count(c) > 1})
        if repetidas:
            raise ValueError(f"etiquetas del equipo con la clave repetida: {', '.join(repetidas)}")
        nombres = [e.nombre.casefold() for e in etiquetas]
        repetidos = sorted({e.nombre for e in etiquetas if nombres.count(e.nombre.casefold()) > 1})
        if repetidos:
            raise ValueError(f"etiquetas del equipo con el nombre repetido: {', '.join(repetidos)}")
        return self


class Manual(Base):
    """
    Casos/procesos fijos para clasificar ejemplos marcados como buenos
    (ver asistente.ejemplos_validados). Fuente de verdad de la taxonomia que
    arma el manual de procedimientos a partir de conversaciones reales, en
    vez de escribirlo a ciegas -- via tool-calling forzado en el frontend,
    igual que 'conversaciones.etiquetas' para escalamiento: nunca se marca
    con un caso fuera de esta lista.
    """
    casos: list[str] = Field(default_factory=list)


class Evaluacion(Base):
    """
    Criterio de aceptacion para produccion.

    Dos umbrales, no uno. Medido en este proyecto: gemma3:4b "respondia bien"
    pero ignoraba el dato de la herramienta e inventaba cliente, plan y factura.
    Un sistema con 92% de acierto que inventa el 3% restante es peligroso; uno
    con 88% que dice "no se" el 12% es utilizable. El promedio no distingue,
    por eso la invencion se mide aparte y su tope es CERO.
    """
    minimo_acierto_pct: float = Field(default=90.0, ge=0, le=100)
    maximo_invenciones: int = Field(default=0, ge=0, le=0)
    minimo_casos: int = Field(default=50, ge=1)


class ZonaConteo(Base):
    """Una zona real del proveedor (nodo de red -- router/servidor) con
    cuantos clientes tiene DENTRO de una localidad puntual. Ver
    LocalidadZona: una misma localidad puede repartirse en mas de una
    zona, asi que esto vive en una lista, no en un campo suelto."""
    zona_id: int
    zona_nombre: str
    n_clientes: int
    # El municipio de esa zona, deducido de sus clientes por mayoria.
    #
    # El nombre de la zona es interno ('CORTE 30 - SERVIDOR 1') y no significa
    # nada para un cliente. Se lo llego a leer en voz alta: el asistente le
    # pregunto a un prospecto si su barrio quedaba en 'CORTE 30 - SERVIDOR 1'
    # (28/08/2026). Lo que si puede contestar es el municipio.
    #
    # Se deduce y no se configura porque el campo 'ciudad' de WispHub es texto
    # libre con typos (SOELDAD, SOLEDAF, SOLEDED...), pero la MAYORIA de cada
    # zona es contundente: 2.328 'SOLEDAD' contra un puñado de variantes. La
    # moda acierta; un valor fijo por ISP habria que cargarlo a mano.
    municipio: str = ""


class LocalidadZona(Base):
    """
    Una localidad observada en el proveedor, con la(s) zona(s) real(es)
    donde tiene clientes -- nunca la escribe una persona, solo la llena
    nucleo/herramientas/localidades.py::sincronizar() recorriendo el
    catalogo completo de clientes. Reemplaza el chequeo de cobertura en
    vivo que 'ventas' hacia con contar_clientes en cada turno (agregaba
    1-2s de latencia por mensaje -- ver incidente 20/08/2026, "doña
    manuela") y le da a PlanVenta.zonas algo real contra que comparar en
    vez de texto libre por localidad.

    Una misma localidad puede caer en mas de una zona real (verificado:
    "DOÑA MANUELA" tiene clientes en dos routers distintos) -- por eso
    'zonas' es una lista, nunca una zona dominante unica.
    """
    localidad: str                     # nombre a mostrar (variante mas comun)
    zonas: list[ZonaConteo] = Field(default_factory=list)
    n_clientes: int = 0                # total, suma de zonas[].n_clientes


class PrecioDePlan(Base):
    """
    Lo que cuesta un plan, sincronizado del proveedor -- nunca escrito a mano.

    POR QUE NO ALCANZA EL LISTADO DE PLANES
    Medido el 07/10/2026 contra la instancia real: `/api/plan-internet/`
    devuelve 50 planes con tres campos --id, nombre, tipo-- y NINGUN precio.
    El precio vive en el detalle, uno por uno
    (`/api/plan-internet/queue/{id}/`), asi que saberlos todos son 50
    llamadas. Por eso se sincroniza y se guarda, igual que LocalidadZona:
    preguntarlo cuando se usa repetiria el incidente del 20/08/2026, cuando
    `contar_clientes` en el camino caliente de 'ventas' agregaba 1-2s por
    mensaje.

    EL PRECIO ES TEXTO A PROPOSITO. Llega asi del proveedor ("199900.00") y
    se guarda asi para no perder decimales en el JSON. Quien ordena lo
    convierte -- comparado como texto, "99900" queda POR ENCIMA de "199900"
    porque '9' es mayor que '1'.

    `precio: None` NO es cero: es un plan cuyo precio no se pudo leer, y
    tratarlo como gratis lo mandaria al fondo de cualquier orden.
    """
    plan_id: str                       # el id del proveedor, como texto
    nombre: str = ""
    precio: str | None = None          # "199900.00", o None si no se pudo leer
    bajada: str = ""                   # "700M"
    #: 27/11/2026: la subida, para sugerir el perfil de velocidad de la ONU.
    subida: str = ""                   # "350M"
    descripcion: str = ""


class PlanVenta(Base):
    """
    Un plan que se OFRECE a un prospecto nuevo -- lista curada por el
    tenant, separada a proposito del catalogo tecnico del proveedor (ej.
    WispHub trae 55 entradas para Rapilink, con variantes duplicadas y
    nombres legacy pensados para facturar clientes existentes, no para
    vender). Agregado 19/08/2026: un prospecto pregunto por "300 megas" y
    el catalogo crudo devolvio TRES resultados distintos con ese numero --
    cual de esos es el que de verdad se vende hoy es una decision humana,
    no algo que el modelo deba adivinar ni algo que deba vivir hardcodeado
    en un YAML que un desarrollador edita.
    """
    nombre_wisphub: str
    # Tiene que coincidir EXACTO con un nombre real del catalogo del
    # proveedor (verificar contra consultar_planes antes de cargar uno
    # nuevo aca -- mismo principio de todo el proyecto: la documentacion,
    # y en este caso el nombre que alguien recuerda, es una hipotesis).
    # IDs de zona real (LocalidadZona.zonas[].zona_id -- el catalogo del
    # proveedor, ej. /api/zonas/ de WispHub). Vacio = se ofrece en
    # CUALQUIER zona con cobertura. Reemplaza 'localidades: list[str]'
    # (texto libre) -- ver incidente 20/08/2026: un barrio real (Doña
    # Manuela) puede caer en mas de una zona, y el texto libre no lo podia
    # representar ni mantenerse sincronizado solo con la realidad.
    zonas: list[int] = Field(default_factory=list)


class ServicioOfrecido(Base):
    """
    Un servicio que la empresa VENDE. Existe porque el agente no tenia forma
    de saberlo y lo improvisaba: medido el 08/09/2026, tres corridas del
    simulador donde un prospecto pidio telefonia fija y el rol de entrada
    contesto "solo tenemos internet residencial y combos con television" --
    correcto para Rapilink, y sin ninguna fuente detras. Acerto porque un ISP
    obviamente vende internet; el proximo tenant que si venda VoIP habria
    recibido la misma negacion segura y falsa.

    No se reusa 'Herramienta.servicios_reportables' aunque hoy coincidan:
    eso es lo que un cliente puede REPORTAR como falla, esto es lo que la
    empresa OFRECE. Atarlos obligaria a que toda empresa venda exactamente
    aquello de lo que acepta reclamos.
    """
    nombre: str
    # Apagar en vez de borrar: un servicio que se deja de vender vuelve, y
    # borrarlo pierde la descripcion que alguien redacto.
    activo: bool = True
    # Opcional, para matizar ("solo en algunas zonas"). El agente la repite;
    # no la interpreta.
    descripcion: str = ""


class Canal(Base):
    """
    Un canal de la parrilla de television. UNICA para todos los planes con
    TV (decision de negocio, 08/09/2026): no cuelga de PlanVenta porque
    cargarla una vez por plan es invitar a que se desincronicen.

    Un solo campo a proposito. La lista se carga desde un Excel de una
    columna, y el reconocimiento de lo que escribe el cliente ('discovery'
    contra 'DISCOVERY H&H') lo resuelve el CODIGO normalizando, no una
    columna de alias que alguien tendria que mantener a mano.
    """
    nombre: str


class GuiaTV(Base):
    """
    Como se sintoniza un televisor. La FUENTE OFICIAL de esas instrucciones
    (decision de negocio, 10/09/2026).

    POR QUE UN CATALOGO Y NO EL PROMPT
    Hasta hoy el paso a paso vivia escrito en el prompt del rol ("elige
    ANTENA") y ademas en la descripcion de 'activar_catv', duplicado en
    tenants/ y en conectores/. Tres copias de una instruccion que cambia por
    marca de televisor y que nadie puede corregir sin un desarrollador. El
    corpus de RAG llego a documentar la decision CONTRARIA -- "escribirlo
    tambien en un documento seria una segunda fuente de verdad"-- y esa es
    justamente la que se revierte: la segunda fuente ya existia, era el
    prompt.

    LAS DOS CONEXIONES REALES DE RAPILINK, que es lo que decide la guia:

      directo  fibra -> ONU -> salida CATV -> coaxial -> entrada del TV.
               La señal es digital y la sintonia depende de la MARCA.

      tdt      fibra -> ONU -> salida CATV -> coaxial -> TDT -> HDMI o AV.
               El coaxial NO llega al televisor. Quien sintoniza es el TDT,
               asi que la marca del TV NO cambia nada.

    De ahi la regla que el validador hace cumplir mas abajo: con 'tdt' la
    marca tiene que ir vacia. Una guia "Samsung + TDT" no es un dato
    incompleto, es un dato IMPOSIBLE -- y si se pudiera cargar, el catalogo se
    multiplicaria por marca sin agregar una sola instruccion distinta.
    """
    # Vacia = la guia GENERAL. Con 'directo' es el respaldo para una marca sin
    # guia propia; con 'tdt' es la unica que puede existir.
    #
    # Texto libre y no un enum: las marcas de televisor no son un catalogo
    # cerrado ni conocido de antemano, y el flujo entero esta pensado para que
    # una marca nueva se agregue desde la pantalla.
    marca: str = ""
    tipo_conexion: Literal["directo", "tdt"] = "directo"
    # El paso a paso que se le lee al cliente, TAL CUAL. El agente no lo
    # reescribe ni lo resume: quien lo redacto sabe de que televisor habla.
    instrucciones: str = ""
    # Opcional. Un video se manda solo si esta cargado -- el agente no puede
    # inventar un enlace.
    url_video: str = ""
    # Apagar en vez de borrar, igual que ServicioOfrecido: una guia que se
    # retira porque quedo vieja vuelve corregida, y borrarla pierde el texto
    # que alguien redacto.
    activa: bool = True
    # INTERNAS. Notas para quien administra el catalogo ("solo modelos
    # posteriores a 2019", "confirmado con el tecnico"). NO se le entregan al
    # cliente: ver la resolucion en motor.py, que las deja fuera de lo que
    # devuelve la herramienta.
    observaciones: str = ""

    @model_validator(mode="after")
    def _coherencia(self) -> "GuiaTV":
        if self.tipo_conexion == "tdt" and self.marca.strip():
            raise ValueError(
                f"guia de TDT con marca '{self.marca}': con TDT quien sintoniza "
                f"es la cajita, no el televisor, asi que la marca no cambia el "
                f"procedimiento. Tiene que haber UNA sola guia de TDT, con "
                f"'marca' vacia -- si no, el catalogo se llena de 'Samsung + "
                f"TDT', 'LG + TDT' que dicen todos lo mismo.")

        # Una guia ACTIVA sin instrucciones es peor que no tenerla: la
        # resolucion la elige por ser la mas especifica y el agente se queda
        # sin nada que decir, justo donde antes habia un texto en el prompt.
        # Apagada puede estar vacia -- es un borrador.
        if self.activa and not self.instrucciones.strip():
            raise ValueError(
                f"guia activa sin instrucciones (marca='{self.marca or '(general)'}', "
                f"{self.tipo_conexion}): una guia vacia gana la resolucion y "
                f"deja al agente sin que entregar. Cargala con su texto o "
                f"dejala en 'activa: false' mientras se redacta.")

        # EL VIDEO SE LE MANDA AL CLIENTE TAL CUAL, ASI QUE TIENE QUE SER UN
        # ENLACE.
        #
        # 'url_video' viaja sin tocar desde el catalogo hasta el mensaje (ver
        # _sirve en motor.py: si esta cargado, se entrega). No habia nada que
        # comprobara que fuera una direccion: "pendiente", "ver drive de
        # calidad" o una ruta de red interna se guardaban igual y llegaban al
        # cliente como si fueran un video. Un enlace roto en medio de una
        # instruccion tecnica hace dudar del resto del mensaje, que es
        # justamente el que si es correcto.
        #
        # Se normaliza el espacio de sobra antes de mirar: un
        # "  https://... " pegado desde el navegador es un enlace bueno con un
        # descuido de copiado, no un error que valga la pena rechazarle a
        # alguien que esta cargando el catalogo.
        self.url_video = self.url_video.strip()
        if self.url_video:
            if not self.url_video.lower().startswith(("http://", "https://")):
                raise ValueError(
                    f"url_video de la guia '{self.marca or '(general)'}' "
                    f"({self.tipo_conexion}) no es un enlace: "
                    f"'{self.url_video}'. Tiene que empezar por https:// (o "
                    f"http://), porque se le manda al cliente tal cual. Si "
                    f"todavia no hay video, dejalo vacio: el agente no lo "
                    f"menciona si no esta cargado.")
            if any(c.isspace() for c in self.url_video):
                raise ValueError(
                    f"url_video de la guia '{self.marca or '(general)'}' "
                    f"({self.tipo_conexion}) tiene espacios en el medio: "
                    f"'{self.url_video}'. Suele ser una direccion cortada al "
                    f"copiarla, y asi no le va a abrir a nadie.")
        return self


# =============================================================================
#  IMPORTACION DE TICKETS DEL SISTEMA OPERATIVO
# =============================================================================

class DestinoTicket(Base):
    """
    A que area de la empresa le toca un ticket importado.

    Se declara el AREA y no una persona a proposito. Una persona se va de
    vacaciones, entra otra, cambia de equipo -- y con el profile_id escrito en
    la config, cada uno de esos dias normales obligaria a editar la
    integracion. El area es una regla de negocio y cambia cuando cambia la
    empresa, que es mucho menos seguido.

    Quien recibe el ticket se resuelve en el momento del import:

        area -> areas_de_colaboradores() -> candidatos -> reparto -> assigned_to

    Y el area que la pantalla muestra sale de vuelta de esa persona, porque
    'Case' no tiene columna de area (ver tickets/+page.server.js). O sea que
    el area viaja de la config a la pantalla dando la vuelta por el
    responsable, y en ningun punto queda escrita en la fila.
    """
    # Tiene que coincidir con 'AreaDeTrabajo.nombre', que el propio schema
    # documenta como "nombre interno, estable". No hace falta un identificador
    # aparte: ese ya lo es.
    area: str
    # La prioridad del CRM, no la de WispHub. Las dos escalas existen y no
    # coinciden ('Muy Alta' alla, 'Urgent' aca), y traducir automaticamente
    # una en la otra seria inventar una equivalencia que nadie decidio.
    prioridad: str = "Normal"


class ImportacionTickets(Base):
    """
    Que tickets del sistema del ISP entran a la bandeja de Dexter, y a quien.

    TODO APAGADO POR DEFECTO, y no como precaucion generica: medido el
    08/09/2026, WispHub crea 83 tickets por dia -- 2.400 al mes contra los 66
    casos que la bandeja tiene en total. La mayoria son campañas
    administrativas (encuestas de satisfaccion, avisos de cartera) que nadie
    va a trabajar desde aca. Importar sin filtro no es "traer de mas": es
    enterrar la bandeja.

    Por eso una lista vacia significa NADA, nunca "todo". Es la unica lectura
    segura: si alguien despliega el codigo sin configurar, no pasa nada. La
    lectura contraria convertiria un olvido en 2.400 casos.

    NOMBRES Y NO IDENTIFICADORES
    ----------------------------
    'GET /api/tickets/' devuelve 'departamento' y 'asunto' como texto y no
    trae ningun id para ellos (verificado sobre 1.162 tickets reales, ninguna
    clave anidada). Asi que el filtro compara nombres NORMALIZADOS -- minusculas,
    sin acentos, espacios colapsados-- y eso es deuda conocida, no una
    eleccion: el dia que la API exponga ids, esto pasa a ids y la normalizacion
    se vuelve innecesaria.
    """
    # Como se llama el sistema del que se importa. Va en 'Case.provider' y es
    # la mitad de la llave de unicidad, asi que sin esto no se puede importar
    # nada -- vacio significa apagado, igual que el resto.
    #
    # No esta fijo en el codigo porque el proximo ISP puede usar otro sistema,
    # y porque el nucleo no conoce a ningun cliente: es la regla de
    # ARQUITECTURA.md, y la guarda 'tests/test_nucleo_sin_tenants.py' la hace
    # cumplir.
    proveedor: str = ""

    # Con que nombre firma el proveedor lo que entra por su API.
    #
    # Hace falta para la clasificacion de autoria, y NO identifica a Dexter:
    # identifica "por API". Todo lo automatico sale con esa cuenta -- Dexter,
    # cualquier otra integracion que comparta la clave, y una persona que
    # inicie sesion con ella. Cada empresa tiene la suya.
    cuenta_api: str = ""

    # Cada cuantas horas corre el barrido. 0 = apagado, y es el valor por
    # defecto: desplegar este codigo no puede empezar a importar solo.
    cada_horas: int = 0

    # --- que entra (fail-closed en los dos niveles) ----------------------
    # Filtro grueso. Vacio = no entra nada.
    departamentos: list[str] = Field(default_factory=list)
    # Filtro fino, en la forma 'departamento|asunto'. La clave lleva el
    # departamento adentro porque el mismo asunto existe en dos: 'Cambio De
    # Contraseña En Router Wifi' aparece 100 veces en Administrativo y 28 en
    # Soporte Tecnico, y son trabajos distintos con destinos distintos.
    #
    # 'departamento|*' acepta todos los asuntos de ese departamento -- que es
    # como se expresa "toda la cola de Soporte" sin listar 41 asuntos que
    # cambian solos. Vacio = no entra nada.
    asuntos: list[str] = Field(default_factory=list)
    # En que estado tiene que estar un ticket ALLA para que se cree un caso
    # aca. Vacio = ninguno, igual que los dos de arriba.
    #
    # Existe porque el 84,9 % de lo que la lista blanca del piloto acepta ya
    # esta cerrado (medido: 118 de 139 en catorce dias). Importar eso seria
    # llenar la bandeja de problemas que se resolvieron antes de que Dexter
    # los administrara. El objetivo es gestionar el trabajo VIVO del ISP, no
    # tener una copia de WispHub.
    #
    # Un ticket que se cierra DESPUES de importado no desaparece ni se
    # reimporta: lo sigue la reconciliacion, que no mira esta lista.
    #
    # Los valores son las etiquetas crudas del proveedor ('Nuevo',
    # 'En Progreso', 'Cerrado') porque es lo que devuelve la lectura. El
    # filtro se aplica ademas en el servidor cuando se puede -- ver
    # 'estados_para_el_proveedor'.
    estados_descubrimiento: list[str] = Field(default_factory=list)
    # Opcional: 'dexter', 'humano_verificado', 'externo_desconocido'. Vacio
    # aca SI significa "cualquiera" -- a diferencia de los dos de arriba,
    # porque este no es el filtro que contiene el volumen, y exigirlo obligaria
    # a escribir los tres valores para no filtrar por creador.
    tipos_de_creador: list[str] = Field(default_factory=list)

    # --- a quien le toca -------------------------------------------------
    # Misma clave que 'asuntos', con la misma caida a 'departamento|*'. Un
    # ticket que pasa el filtro y no encuentra destino NO se importa: se
    # reporta como SIN_DESTINO_CONFIGURADO. Crear el caso igual lo dejaria sin
    # responsable, y sin responsable no tiene area -- terminaria invisible para
    # todo el equipo salvo quien administra, que es peor que no crearlo.
    destinos: dict[str, DestinoTicket] = Field(default_factory=dict)

    # --- ventana de descubrimiento ---------------------------------------
    # Cuantos dias hacia atras mira cada pasada. La ventana no es opcional: sin
    # filtro de fecha el proveedor devuelve un recorte propio que no es el
    # historico (2.635 sin filtro contra 2.637 de un solo mes -- un
    # subconjunto mayor que el conjunto).
    #
    # 30 y no 7 porque el costo esta medido y es ridiculo: en 30 dias hay 1.047
    # tickets, de los cuales el filtro de estado en servidor transporta 198, y
    # la lista blanca del piloto deja 21 candidatos. A cambio, la ventana ES la
    # red de recuperacion -- sin watermark, lo que se pierde en una caida se
    # recupera solo mientras la caida dure menos que la ventana.
    #
    # El tope duro son 55 dias: el proveedor responde HTTP 400 a cualquier
    # ventana mayor a dos meses. Se valida aca y no solo al pedir, para que un
    # valor imposible se vea al guardar la config y no en el primer barrido.
    ventana_dias: int = 30

    @field_validator("ventana_dias")
    @classmethod
    def _ventana_dentro_del_limite(cls, v: int) -> int:
        if not 1 <= v <= 55:
            raise ValueError(
                f"ventana_dias={v}: tiene que estar entre 1 y 55. El proveedor "
                f"rechaza con HTTP 400 las ventanas de mas de dos meses.")
        return v
    # NO HAY MARCA DE AGUA, y es una decision, no un olvido.
    #
    # La ventana movil ya es el checkpoint. Cada pasada mira los ultimos
    # 'ventana_dias' completos, asi que un ticket creado en ese lapso se vuelve
    # a ver hasta 168 veces con el barrido horario -- y 167 de esas se cortan
    # en seco contra los casos ya conocidos, antes de resolver ninguna
    # identidad. La unicidad la garantiza UNIQUE(org, provider,
    # external_ticket_id); volver a mirar no cuesta nada.
    #
    # Guardar el checkpoint aca habria sido peor que innecesario: 'tenant_config'
    # es configuracion EDITABLE, el editor la reescribe entera, sube
    # 'config_version' en cada cambio real y ademas guarda una copia completa en
    # 'tenant_config_historial' -- cuya razon de existir es poder responder que
    # configuracion estaba sirviendo en un momento dado. Un watermark horario
    # meteria 24 versiones diarias de ruido de maquina en el registro de
    # cambios humanos, y competiria con la pantalla de ajustes por la misma
    # fila.
    #
    # Y el efecto practico es mejor: una ventana de 7 dias es una red de
    # recuperacion de 7 dias. Un ciclo que falla entero no deja nada
    # desincronizado, porque no habia nada que avanzar.
    solapamiento_horas: int = 6

    # --- reconciliacion ---------------------------------------------------
    # Que casos se vuelven a consultar. Solo los que todavia se estan
    # trabajando: releer para siempre miles de casos cerrados es trafico
    # permanente para enterarse de nada.
    reconciliar_estados: list[str] = Field(
        default_factory=lambda: ["New", "Assigned", "Pending"])
    # Y una gracia despues de cerrar, porque el cierre en Dexter y el del
    # proveedor no son el mismo momento: un caso cerrado aca puede seguir
    # moviendose alla unos dias, y esa divergencia es justo la que se quiere
    # poder mostrar.
    gracia_cierre_dias: int = 7
    # CUANTOS CASOS SE RELEEN POR VUELTA  --  19/10/2026
    # Hasta hoy se releian TODOS en cada vuelta: ~800 consultas sueltas al
    # proveedor, mas de 50 minutos medidos. Un deploy reinicia el reloj y
    # cortaba la vuelta a la mitad, y lo que no se releia envejecia hasta pasar
    # las 72 h que exige un cierre. Con tope, se releen primero los de lectura
    # MAS VIEJA: la vuelta dura minutos, y la que sigue retoma donde quedo sin
    # guardar nada aparte -- el avance es la fecha de lectura de cada caso.
    # Varia por empresa (cuantos casos abiertos tiene, cuanto aguanta su API):
    # por eso es configuracion. Con 800 abiertos y 200 por vuelta, cada caso se
    # relee cada ~4 h.
    reconciliar_por_vuelta: int = Field(200, ge=1)
    # LA CONCILIACION  --  20/10/2026
    # Cuantos meses hacia atras se le pide al proveedor, en cada vuelta, la
    # lista de tickets ABIERTOS, en tramos de dos meses (su tope). Con ella el
    # descubrimiento ve todos los abiertos y no solo los de la ventana, y la
    # reconciliacion relee PRIMERO los casos abiertos en Dexter que ya no
    # estan abiertos alla: un cierre se ve en la vuelta siguiente y no en ~4 h.
    # Medido ese dia en Rapilink: 788 abiertos, ninguno de hace mas de 20
    # meses, unas 30 consultas por vuelta. 0 = apagada: la ventana de siempre.
    # Varia por empresa (cuanta historia abierta tiene): es configuracion.
    conciliar_meses: int = Field(0, ge=0, le=60)


# =============================================================================
#  RAIZ
# =============================================================================

class HorarioAvisos(Base):
    """
    Entre que horas Dexter le escribe a un cliente por iniciativa propia
    (30/10/2026). Un aviso que nace afuera --el dia se publica de madrugada--
    espera a la apertura. Hora local de la empresa; 'hasta' no incluido.
    """
    desde: int = Field(default=7, ge=0, le=23)
    hasta: int = Field(default=20, ge=1, le=24)

    @model_validator(mode="after")
    def _orden(self):
        if self.desde >= self.hasta:
            raise ValueError("horario_avisos: 'desde' tiene que ser antes que 'hasta'")
        return self


class AvisoDeCaida(Base):
    """
    A quien se le avisa una caida de red (30/10/2026, PRD §8.17, Ola 2). Ver
    nucleo/seguimiento/aviso_de_caida.py. Lo aprueba una persona antes de mandar.
    """
    # El estado del cliente en el sistema del ISP, tal cual lo devuelve
    # ('Activo' en WispHub). Un suspendido no tiene servicio que restablecer.
    # SIN DEFAULT: el vocabulario es del ISP, y sin el no se arma ninguna lista.
    estados_que_se_avisan: list[str] = Field(default_factory=list)
    # Cuanto pueden separarse dos caidas para ser la MISMA falla. Mismo numero
    # medido que incidentes.VENTANA_MISMA_FALLA_MINUTOS (21/08/2026: siete ONU
    # en el mismo instante).
    ventana_misma_falla_minutos: int = Field(default=20, ge=1, le=240)
    # Desde cuantos equipos caidos juntos es una caida y no un cliente suelto.
    minimo_equipos: int = Field(default=2, ge=2, le=1000)
    # Cuantos avisos por tanda: la calidad del numero de la empresa en Meta
    # baja si salen cientos de golpe.
    lote: int = Field(default=25, ge=1, le=100)


class AvisoDeSuspension(Base):
    """
    El recordatorio de pago a quien tiene el servicio SUSPENDIDO (01/12/2026).
    Ver nucleo/seguimiento/aviso_de_suspension.py. Reemplaza al CRM anterior,
    que lo mandaba desde el sistema del ISP y se va a apagar.

    Lo que sale y a quien lo decide el motor; esto son los limites de la
    empresa. El encendido y la plantilla viven en
    'mensajes_automaticos.suspension', como todo aviso.

    HORARIO Y FRECUENCIA DE COBRANZA, NO LOS DE CUALQUIER AVISO. En Colombia la
    Ley 2300 de 2023 limita el contacto de cobranza: lunes a viernes de 7 a 19,
    sabados de 8 a 15, nunca domingos ni festivos, y como mucho una vez por
    semana por el mismo canal. Los valores por defecto son esos; una empresa
    de otro pais los ajusta, pero 'cada_dias' no baja de 7: escribirle mas
    seguido a quien debe es lo que hace que bloquee el numero, y los bloqueos
    le bajan el limite de envio a la empresa entera. Los festivos los pone el
    calendario laboral de la empresa (lo mira el CRM antes de pedir).
    """
    # El estado del cliente en el ISP, tal cual lo devuelve ('Suspendido' en
    # WispHub). SIN DEFAULT, como 'aviso_de_caida': el vocabulario es del ISP,
    # y sin el no se arma ninguna lista.
    estados: list[str] = Field(default_factory=list)
    # Dias desde el vencimiento de la factura pendiente mas antigua. Mas alla,
    # lo mas probable es que el cliente ya se fue: escribirle "pague" a quien
    # se dio de baja solo trae bloqueos.
    max_dias_en_mora: int = Field(default=90, ge=1, le=365)
    # Dias minimos entre dos recordatorios al mismo servicio.
    cada_dias: int = Field(default=7, ge=7, le=90)
    # Cuantos recordatorios, como mucho, por la misma deuda (la misma factura
    # pendiente mas antigua). Una deuda nueva vuelve a empezar la cuenta.
    maximo_avisos: int = Field(default=3, ge=1, le=10)
    # Cuantos por pedido del CRM, y un techo por dia: el limite de Meta es de
    # personas nuevas por dia para TODA la empresa, y lo comparten los demas
    # avisos.
    lote: int = Field(default=25, ge=1, le=100)
    maximo_por_dia: int = Field(default=200, ge=1, le=5000)
    # Lunes a viernes y sabado; el domingo no se cobra. 'hasta' no incluido.
    horario_semana: HorarioAvisos = Field(default_factory=lambda: HorarioAvisos(desde=7, hasta=19))
    horario_sabado: HorarioAvisos | None = Field(
        default_factory=lambda: HorarioAvisos(desde=8, hasta=15))
    # Los festivos del pais los calcula el motor (nucleo/seguimiento/festivos.py):
    # el calendario del CRM son fechas que alguien carga a mano, y un año sin
    # cargar cobraria el 1 de enero. Vacio = solo los del calendario del CRM.
    festivos_pais: str = ""

    @field_validator("festivos_pais")
    @classmethod
    def _pais_conocido(cls, v):
        from nucleo.seguimiento.festivos import PAISES
        v = str(v or "").strip().upper()
        if v and v not in PAISES:
            raise ValueError(f"aviso_de_suspension.festivos_pais: '{v}' no se sabe calcular "
                             f"(se saben: {', '.join(sorted(PAISES))})")
        return v


class UmbralesAutonomia(Base):
    """
    Cuanta evidencia pide ESTA empresa para que una accion gane autonomia
    (31/10/2026, PRD §2). Nunca por debajo del piso del nucleo
    (nucleo/seguridad/autonomia_ganada.PISO): ninguna empresa puede ganarla con
    cinco casos revisados. Cero no confirmadas y cero fallidas no se eligen.
    """
    minimo_revisadas: int = Field(default=30, ge=20, le=10000)
    ventana_dias: int = Field(default=30, ge=14, le=90)
    tasa_minima_aprobacion: float = Field(default=0.95, ge=0.90, le=1.0)
    # Aprobar no prueba el efecto: verificaciones CONFIRMADAS, y su tasa sobre
    # las que se pudieron medir (31/10/2026, auditor de frontera).
    minimo_confirmadas: int = Field(default=20, ge=10, le=10000)
    tasa_minima_confirmacion: float = Field(default=0.95, ge=0.90, le=1.0)


class AutonomiaGanada(Base):
    """Los umbrales por accion. Una accion sin entrada usa los por defecto."""
    acciones: dict[str, UmbralesAutonomia] = Field(default_factory=dict)


class Capacidad(Base):
    """
    Lo que el tablero de capacidad necesita saber de ESTA empresa (30/10/2026,
    PRD §2 y §8.17). El tablero cuenta en la base; esto le dice que contar y
    como traducirlo a minutos.

    Los minutos los declara la empresa porque solo ella sabe cuanto le cuesta
    atender una conversacion o mandar una visita. Sin declararlos, el tablero
    devuelve los minutos en null con el motivo: un default haria pasar una
    suposicion por una medicion, y es el numero que se le muestra a quien compra.
    """
    minutos_por_conversacion: int | None = Field(default=None, ge=1, le=600)
    minutos_por_visita: int | None = Field(default=None, ge=1, le=1440)
    #: Cuantas personas atienden a los clientes (el divisor de la metrica
    #: norte, PRD §2). Lo declara la empresa por la misma razon que los
    #: minutos: contar a quien toco la bandeja deja afuera a quien no la toca.
    personas_del_equipo: int | None = Field(default=None, ge=1, le=10000)
    #: Acciones remotas que, confirmadas, pueden ahorrar una visita (p. ej. un
    #: reinicio). Tienen que declarar 'verificacion': sin ella no hay
    #: ACCION_CONFIRMADA que contar.
    acciones_que_evitan_visita: list[str] = Field(default_factory=list)
    #: Las herramientas que agendan una visita. Una accion confirmada seguida de
    #: una de estas para el mismo cliente no evito nada.
    herramientas_de_visita: list[str] = Field(default_factory=list)
    ventana_recontacto_horas: int = Field(default=72, ge=1, le=720)
    dias_sin_visita: int = Field(default=7, ge=1, le=60)


class PoolDeIp(Base):
    """De que prefijos se puede sacar una IP para una zona del proveedor.

    POR QUE ES UNA DECISION Y NO SE INFIERE  --  14/11/2026
    ------------------------------------------------------
    Se intento inferirlo de los clientes que ya existen y NO SE PUEDE. En
    produccion aparecieron mas de 100 prefijos por zona: unos con 250 de 254
    ocupadas --los pools de verdad-- y decenas con UNO solo, entre ellos trece
    `169.254.x`, que es link-local de RFC 3927 (la direccion que un equipo se
    da a si mismo cuando no hay DHCP) y cuatro `192.168.x`, que es LAN privada
    metida en el campo de la IP.

    Los tres se ven IGUAL en un listado: «252 libres». Ofrecer eso manda al
    tecnico a una direccion que no enruta. Asi que la empresa declara cuales
    son sus pools, y el catalogo medido sirve para SEMBRAR esa lista, no para
    reemplazarla.

    `zona_id` es el id del catalogo del proveedor, el mismo que la URL del alta
    pide. La zona dice de que prefijos se puede sacar; lo OCUPADO se cuenta
    sobre todos los clientes, sin importar su zona (ver
    `nucleo/herramientas/ocupacion_ip.py`).
    """

    zona_id: int
    #: Para que una pantalla pueda nombrarla sin pedir el catalogo otra vez.
    zona_nombre: str = ""
    #: Prefijos /24 como texto terminado en punto: '172.16.9.'. Vacio = esta
    #: zona no puede ofrecer ninguna, y eso NO es un error: es una zona que
    #: todavia nadie configuro, y la pantalla lo tiene que decir asi.
    prefijos: list[str] = Field(default_factory=list)


class CensoDeCaja(Base):
    """EL CENSO DE UNA CAJA LLENA (02/12/2026). El usuario: «en algunos casos
    se realiza un censo en caso de que la caja este llena; toca validar los
    precintos de esa caja y confirmar que entre ellos haya un usuario
    cancelado, y ocupar ese puerto». Ver `nucleo/seguimiento/censo_de_caja.py`.

    QUE ESTADOS LIBERAN UN PUERTO es vocabulario y regla de cada empresa, y
    no tiene valor por defecto, como `AvisoDeSuspension.estados`: vacio =
    NINGUN puerto se libera (falla cerrado). Un «suspendido» sigue siendo
    cliente, y la primera empresa decidio que solo «Cancelado» libera.
    """

    estados_que_liberan: list[str] = Field(default_factory=list)
    #: Los textos de caja que dicen que NO se sabe la caja --en la primera
    #: empresa, «CAJA NO MARCADA»--: cuentan como caja vacia, no como otra.
    cajas_sin_dato: list[str] = Field(default_factory=list)
    #: EL PON Y LA DIRECCION (03/12/2026). Que estados tienen ONU en el
    #: proveedor de la red: de esos clientes se lee el PON. El usuario: «solo
    #: los activos y suspendidos, porque cancelado no va a salir». Sin valor
    #: por defecto: vacia = no se consulta (falla cerrado).
    estados_con_onu: list[str] = Field(default_factory=list)
    #: Debajo de esta similitud (0 a 1) la direccion de un cliente «no se
    #: parece» a las de la caja. SIN VALOR POR DEFECTO a proposito: vacio = no
    #: hay aviso de direccion. Se elige midiendo censos reales
    #: (`medir_direcciones_del_censo`), no adivinando.
    umbral_de_direccion: float | None = Field(default=None, ge=0, le=1)

    @field_validator("estados_que_liberan", "cajas_sin_dato", "estados_con_onu")
    @classmethod
    def _sin_vacios(cls, v):
        import re
        import unicodedata

        def llano(t: str) -> str:
            #  La MISMA normalizacion con que se compara (alta_de_cliente._llano).
            t = unicodedata.normalize("NFKD", t)
            t = "".join(ch for ch in t if not unicodedata.combining(ch))
            return " ".join(re.sub(r"[^a-z0-9]+", " ", t.lower()).split())

        limpios = [str(x).strip() for x in (v or []) if str(x).strip()]
        #  UN VALOR QUE AL COMPARAR QUEDA VACIO NO SE ACEPTA (auditoria de
        #  frontera, 02/12/2026): «-», «?» o un texto sin letras latinas se
        #  comparan como «», y entonces toda fila SIN estado contaba como
        #  liberada. Un renglon suelto en el formulario liberaba puertos.
        raros = [x for x in limpios if not llano(x)]
        if raros:
            raise ValueError(f"censo_de_caja: {raros} no tiene letras ni numeros")
        if len({llano(x) for x in limpios}) != len(limpios):
            raise ValueError("censo_de_caja: hay valores repetidos")
        return limpios


class TenantConfig(Base):
    # Campos que NO son configuracion sino la SALIDA de un proceso: los
    # produce el sistema, no los escribe una persona, y se reemplazan enteros
    # cada vez que ese proceso corre.
    #
    # cli/cargar_config.py los excluye al exportar a YAML. Sin eso, un
    # 'git diff' del archivo mostraria cientos de lineas generadas por
    # maquina cambiando en cada sincronizacion -- hoy 'localidades' son 128
    # localidades con sus zonas y conteos-- y el cambio real quedaria
    # enterrado ahi. Viven solo en la base, que es donde el motor los lee.
    #
    # Vive aca y no en el exportador a proposito: quien agrega un campo
    # sincronizado nuevo lo declara junto al campo, no en un archivo de cli/
    # que no va a recordar tocar.
    #
    # 'parrilla_canales' entra por el mismo motivo, el 09/09/2026: son 100
    # canales que alguien subio en un Excel desde la pantalla, y el YAML los
    # trae vacios A PROPOSITO. Hasta hoy estaban protegidos solo por un AVISO
    # de cli/cargar_config.py ("se BORRARIA entero"), que es una guarda que
    # depende de que alguien lea la salida y no siga adelante. Declararlos
    # sincronizados lo vuelve mecanico: el exportador no los baja al archivo,
    # asi que el archivo nunca tiene con que pisarlos.
    #
    # Lo que NO entra, y la distincion es la que importa: 'planes_venta' (6) y
    # 'servicios_ofrecidos' (2) tambien se editan desde la interfaz, pero son
    # decisiones que una persona toma y que tiene sentido leer en un diff.
    # El criterio no es "se edita desde la pantalla" sino "lo produjo un
    # proceso y se reemplaza entero".
    SINCRONIZADOS: ClassVar[tuple[str, ...]] = (
        "localidades", "localidades_actualizado_en", "parrilla_canales",
        "precios_de_planes", "precios_actualizado_en",
        #  La OCUPACION la produce un job y se reemplaza entera. Los
        #  POOLS no estan aca a proposito: son una decision de la empresa
        #  y tiene sentido leerlos en un diff.
        "ocupacion_ip", "ocupacion_ip_actualizado_en",
        "ocupacion_ip_completa", "ocupacion_ip_por_zona")

    version: int = 1
    identidad: Identidad
    marca: Marca = Field(default_factory=Marca)
    persona: Persona
    glosario: list[TerminoGlosario] = Field(default_factory=list)
    roles: dict[str, Rol]
    # Quien atiende a quien escribe por un canal PUBLICO (WhatsApp, web).
    #
    # POR QUE ES CONFIGURACION Y NO SE DEDUCE
    # Antes se tomaba el PRIMER rol con orientado_a='cliente_final'
    # (nucleo/canales/api.py::_rol_de_cliente). Rapilink tiene CUATRO, asi que
    # quien saluda a todos los clientes dependia del orden de las claves de un
    # diccionario -- y ese orden cambia cuando alguien edita la configuracion
    # desde la interfaz, porque se reserializa el JSON entero.
    #
    # El 07/09/2026 el primero era 'ventas', que existe para PROSPECTOS ("todavia
    # no es cliente de Rapilink", dice su propia descripcion) y no tiene
    # 'derivar_a_area'. Un suscriptor sin internet escribia y le contestaba el
    # agente comercial, sin ninguna forma de pasarlo a soporte.
    #
    # Vacio = se sigue tomando el primero, con un aviso por consola. No se hace
    # obligatorio para no romper a un tenant ya cargado, pero el aviso deja
    # dicho que se esta eligiendo por un orden que nadie decidio.
    # DE DONDE SALIO ESTA CONFIG, y por que un trabajo que BORRA lo necesita.
    #
    # 'base' es lo normal. 'yaml' significa que fuente.cargar cayo a la
    # semilla de la imagen porque la base no la pudo servir, y entonces los
    # campos que solo viven en la base --como 'sin_gestion_horas', que el
    # YAML no declara-- llegan vacios sin que eso sea la decision de nadie.
    # "el campo esta apagado" y "no pude leer el campo" no son lo mismo
    # cuando lo que sigue es cerrar una conversacion:
    # ver nucleo/seguimiento/operativo.py::cerrar_inactivas_de_ia.
    _origen: str = PrivateAttr(default="base")

    def sin_gestion_horas_efectivas(self) -> int | None:
        """
        El umbral con el que la banda 'sin gestion' se calcula de verdad.

        NUNCA MAS TARDE QUE EL CIERRE POR INACTIVIDAD. El barrido exceptua la
        fila desde 'limites.horas_inactividad_cierra'; si la banda apareciera
        despues, quedaria una ventana en la que la conversacion ya no se
        cierra y todavia no se ve -- 72 contra 24 daban 48 horas, y el maximo
        del formulario, 29 dias. El editor rechaza ese par, pero el editor es
        UNA puerta: cli/cargar_config.py valida contra este esquema y nada
        mas, asi que el par entraba por el YAML. Acotarlo aca hace que el
        invariante valga por cualquier puerta, y sin que una config ya
        guardada pueda volverse incargable: rechazarla en un validador
        cruzado dejaria al motor sirviendo el YAML de la imagen, que es peor
        que mostrar la banda antes de lo pedido.
        """
        horas = self.sin_gestion_horas
        if horas is None:
            return None
        cierre = getattr(self, "cierre_inactivas_ia", None)
        tope = getattr(getattr(self, "limites", None), "horas_inactividad_cierra", None)
        if cierre is not None and getattr(cierre, "habilitado", False) and tope:
            return min(int(horas), int(tope))
        return int(horas)

    rol_de_entrada: str | None = None
    seguridad: Seguridad = Field(default_factory=Seguridad)
    autenticacion: Autenticacion = Field(default_factory=Autenticacion)
    corpus: Corpus = Field(default_factory=Corpus)
    rag: RAG
    llm: LLM
    herramientas: list[Herramienta] = Field(default_factory=list)
    # Valores por empresa que NO son secretos pero SI varian por tenant (un
    # subdominio, un ID de cuenta) -- referenciados por 'Herramienta.
    # base_url_ref'. Se guardan en texto plano ACA (a diferencia de los
    # secretos, que van cifrados en asistente.tenant_secrets) porque no hace
    # falta cifrarlos, y separarlos de 'base_url' (fijo) es lo que permite que
    # una empresa nueva cargue el suyo desde /configuracion/variables sin que
    # nadie edite el YAML a mano -- este software conecta muchas empresas, no
    # una sola, y esa es la diferencia entre un dato de PLATAFORMA (nucleo/,
    # igual para todas) y uno de EMPRESA (aca, distinto por tenant).
    variables_tenant: dict[str, str] = Field(default_factory=dict)
    # Cuantos minutos puede esperar una conversacion ESCALADA Y SIN DUEÑO
    # antes de que se considere vencida. Es el unico plazo que hay, y es a
    # proposito: mide lo que de verdad duele --que alguien escribio, el
    # asistente lo paso a una persona, y ninguna persona lo tomo todavia--.
    # No mide cuanto tarda en resolverse: eso depende del caso y convertirlo
    # en un numero obliga a inventar categorias que nadie midio.
    #
    # VA ACA Y NO EN CODIGO porque cada empresa lo decide: un ISP con guardia
    # 24h y uno que atiende de 8 a 18 no toleran lo mismo. 0 = sin objetivo
    # definido, y entonces la pantalla NO muestra cuenta regresiva -- no se
    # inventa un plazo por defecto para tener algo que dibujar.
    sla_toma_minutos: int = Field(default=0, ge=0)
    # Desde cuantas horas sin respuesta del cliente una conversacion que la IA
    # dejo SIN UNA ACCION DE RESOLUCION REGISTRADA --nunca salio del rol de
    # entrada, sin escalada, sin caso ni ticket, y con un pedido real (2+
    # mensajes)-- entra a la cola de la Bandeja para que una persona la mire
    # (nucleo/relevo/proyeccion.py, banda 'sin_gestion'). Es la guarda
    # anti-limbo: medido en produccion el 25/09/2026, 5 de 39 conversaciones
    # reales en seis semanas, tres todavia abiertas sin dueño
    # (SPEC/objetivos/guarda-anti-limbo.md).
    #
    # None = la banda NO existe, y eso es deliberado: significa que la empresa
    # todavia no lo decidio, y entonces esas conversaciones se ven como
    # cualquier otra que la IA atiende. Va por tenant porque el umbral es el
    # precio que cada empresa elige entre "limbo mas largo" y "banda con
    # ruido" -- y porque con la banda encendida esas conversaciones dejan de
    # cerrarse solas por inactividad: las cierra una persona con motivo.
    sin_gestion_horas: int | None = Field(default=None, ge=1, le=720)
    # Desde que potencia optica de recepcion (dBm) se considera que el enlace
    # esta atenuado. Es un numero NEGATIVO y cuanto mas negativo, peor: -20
    # es una señal sana y -30 es un enlace al borde de caerse.
    #
    # VA EN LA CONFIG DEL TENANT porque depende de la planta de cada empresa
    # --el largo de los tramos, los splitters, el tipo de ONU-- y no de este
    # software. Sin umbral definido (None) la pantalla muestra la potencia
    # pero NO dice si esta bien o mal: preferible un dato sin veredicto que
    # un veredicto con un umbral inventado.
    umbral_rx_dbm: float | None = Field(default=None)
    # Lista curada de planes para OFRECER a un prospecto nuevo -- ver
    # PlanVenta arriba sobre por que es distinta del catalogo tecnico del
    # proveedor. Vacio = ningun plan configurado todavia: el rol de ventas
    # tiene que decirlo asi, nunca caer de vuelta al catalogo crudo (eso
    # es exactamente el problema que este campo resuelve).
    planes_venta: list[PlanVenta] = Field(default_factory=list)
    # Que vende la empresa, y que canales trae la TV. Vacio NO significa
    # "no vende nada": significa que nadie lo cargo todavia, y el agente
    # tiene que decir que no tiene el dato en vez de deducirlo -- ver
    # ServicioOfrecido arriba sobre por que deducirlo salio mal una vez.
    # La parrilla es una sola para todos los planes con TV.
    servicios_ofrecidos: list[ServicioOfrecido] = Field(default_factory=list)
    parrilla_canales: list[Canal] = Field(default_factory=list)
    # Las guias de sintonizacion, administradas desde la pantalla. Fuente
    # OFICIAL de esas instrucciones desde el 10/09/2026 -- ver GuiaTV.
    guias_tv: list[GuiaTV] = Field(default_factory=list)
    # Catalogo localidad -> zona(s) real(es), sincronizado bajo demanda --
    # ver LocalidadZona arriba y nucleo/herramientas/localidades.py. Nunca
    # se edita a mano: se reemplaza entero cada vez que corre el sync.
    localidades: list[LocalidadZona] = Field(default_factory=list)
    localidades_actualizado_en: str | None = None  # ISO, ultima sincronizacion
    # DE QUE PREFIJOS SACA IP CADA ZONA  --  14/11/2026. Una DECISION de la
    # empresa (ver PoolDeIp), no un dato sincronizado: por eso NO esta en
    # SINCRONIZADOS y si baja al archivo.
    pools_de_ip: list[PoolDeIp] = Field(default_factory=list)
    # LAS IP MAL ESCRITAS EN EL PROVEEDOR CUENTAN COMO TOMADAS  --  25/11/2026.
    # Una DECISION de la empresa, como los rangos: baja al archivo. Ver
    # `ocupacion_ip.sombra_de_mal_escritas`. Apagado de fabrica. La primera
    # empresa la tiene APAGADA: sus IP fuera de red privada no son errores, son
    # las que les pone a los clientes al cancelarlos.
    contar_ip_mal_escritas: bool = False
    # CADA CUANTAS HORAS SE LEE SOLA LA OCUPACION  --  27/11/2026. Una DECISION
    # de la empresa, como los rangos: se elige en la pantalla junto al boton
    # «Leer ocupacion». 0 = solo con el boton (de fabrica). La lectura recorre
    # el catalogo entero del proveedor y cada una guarda una version de esta
    # config: por eso horas y no minutos (medido: 241 KB por version). La lee
    # la tarea `campo.tasks.leer_ocupacion_de_ip` de la plataforma, cada hora.
    ocupacion_ip_cada_horas: int = Field(default=0, ge=0, le=168)
    # QUE DIRECCIONES ESTAN TOMADAS: prefijo ('172.16.9.') -> ultimos octetos.
    # Lo PRODUCE un job (`ocupacion_ip.sincronizar`), se reemplaza entero y no
    # baja al archivo. Vacio = no se sincronizo nunca, y entonces no se puede
    # ofrecer ninguna direccion: no saber que esta tomado NO es que todo este
    # libre.
    ocupacion_ip: dict[str, list[int]] = Field(default_factory=dict)
    ocupacion_ip_actualizado_en: str | None = None  # ISO
    # Si la ultima lectura se completo. Una parcial no sirve para ofrecer:
    # lo que falto leer es justo lo que haria que una direccion pareciera
    # libre.
    ocupacion_ip_completa: bool = False
    # CUANTOS CLIENTES DE CADA ZONA HAY EN CADA PREFIJO  --  25/11/2026.
    # zona ('20049') -> prefijo ('172.16.9.') -> clientes. Sale de la misma
    # lectura que `ocupacion_ip` y sirve para UNA cosa: SUGERIR los rangos de
    # cada servidor en la pantalla, para que la empresa no los escriba de
    # memoria. NO decide nada: lo que vale es `pools_de_ip`, que guarda una
    # persona. Mismo criterio que la ocupacion: lo produce un job.
    ocupacion_ip_por_zona: dict[str, dict[str, int]] = Field(default_factory=dict)
    # Que cuesta cada plan. Mismo criterio que 'localidades': lo produce un
    # job entero, nunca una persona, y se reemplaza completo en cada corrida.
    precios_de_planes: list[PrecioDePlan] = Field(default_factory=list)
    precios_actualizado_en: str | None = None
    canales: Canales = Field(default_factory=Canales)
    escalamiento: Escalamiento = Field(default_factory=Escalamiento)
    # Opcional: sin esto, el asistente no intenta identificar a nadie en
    # ningun sistema externo y la pantalla no ofrece el campo.
    identidad_externa: IdentidadExterna | None = None
    # Las areas de trabajo del equipo. Vacio = la pantalla no ofrece area.
    areas: list[AreaDeTrabajo] = Field(default_factory=list)
    # La estructura de la empresa: sus pisos, sus departamentos y sus espacios.
    #
    # VACIA SIGNIFICA "NO DECLARADA", y quien la sirve lo dice. No se
    # rellena con los grupos de los agentes: ese era el error que este
    # campo vino a corregir, y un valor por defecto silencioso lo
    # reintroduciria por la puerta de atras -- la pantalla no podria
    # distinguir "la empresa decidio esto" de "nadie lo decidio".
    #
    # No se confunde con "areas": un area es donde trabaja una PERSONA y
    # que agentes le precarga; un departamento es una parte de la EMPRESA,
    # existe sin nadie dentro, y agrupa varias areas. Los dos conviven y
    # "Departamento.areas" es el puente entre ambos vocabularios.
    organizacion: Organizacion = Field(default_factory=Organizacion)
    conversaciones: Conversaciones = Field(default_factory=Conversaciones)
    # Los codigos de cierre propios de esta empresa (B6, §3.5). Vacio es el
    # caso normal y funciona: el catalogo base de plataforma alcanza para
    # cerrar, asi que activar B6 no obliga a escribir 'tenant_config' -- y
    # escribirla hoy partiria la medicion ON vs OFF (Q3).
    desenlaces: Desenlaces = Field(default_factory=Desenlaces)
    # La politica de promesas de pago. Vacia por defecto: sin valores, la
    # accion de reactivar no se ofrece. Es deliberado -- los numeros son
    # decisiones comerciales de cada empresa, no de la plataforma.
    promesas_pago: PromesasPago = Field(default_factory=PromesasPago)
    limites: Limites = Field(default_factory=Limites)
    # SI LAS FOTOS DE ESTA EMPRESA SE MIRAN.
    #
    # Apagado por defecto, y no es prudencia de formulario: encenderlo manda
    # imagenes de clientes a un tercero (ver nucleo/canales/vision.py), y eso
    # depende de la autorizacion de tratamiento que firma cada empresa --
    # Ley 1581 art. 26, PRD RNF-01--, no de que el codigo este desplegado.
    # Una empresa puede tener transcripcion de audio y no querer vision.
    #
    # Es un campo de configuracion y no una bandera de entorno porque varia
    # POR EMPRESA: la regla de CLAUDE.md 3.3. Lo contrario seria un 'if' por
    # slug, que es exactamente lo que test_nucleo_sin_tenants.py caza.
    #
    # Apagado, el turno se comporta igual que antes de que esto existiera: la
    # foto se guarda, se muestra en la bandeja, y al modelo le llega el aviso
    # de siempre. No se descarga nada de mas ni se llama a ningun proveedor.
    vision_habilitada: bool = False
    # SI LAS FOTOS QUE EL TECNICO SUBE COMO EVIDENCIA SE MIRAN  --  31/10/2026
    #
    # PERILLA PROPIA, Y NO LA DE ARRIBA. Las dos mandan una imagen al mismo
    # proveedor, pero no las respalda el mismo consentimiento: una es la foto
    # que un cliente DECIDE mandar por WhatsApp, y esta es la que un tecnico
    # toma DENTRO de la casa de ese cliente. Una empresa puede autorizar la
    # primera y no la segunda, o al reves, y con un solo campo no podria
    # decirlo. Decidido asi el 31/10/2026, con la recomendacion escrita.
    #
    # Apagado por defecto, por el mismo motivo que el de arriba. Apagado, la
    # evidencia se sube, se guarda y se ve igual que siempre: no se llama a
    # ningun proveedor y la revision del cierre no gana ningun punto.
    #
    # NO gobierna si la tarea de analisis esta corriendo: eso es una decision
    # de operacion, como RELOJ_HABILITADO (CLAUDE.md §8).
    vision_evidencias_campo: bool = False
    # SI EL REPORTE DEL TECNICO SE COTEJA CONTRA EL TICKET  --  12/11/2026
    #
    # TERCERA PERILLA, Y TAMPOCO ES LA DE ARRIBA. Las otras dos mandan una
    # IMAGEN; esta manda TEXTO: lo que el analista escribio del caso y lo que
    # el tecnico reporto al terminar. Una empresa puede aceptar que se miren
    # fotos de equipos y no que se mande al proveedor lo que su personal
    # escribe, o al reves. Juntarlas haria que encender una encienda la otra
    # sin que nadie lo decida, que es el mismo argumento del 31/10.
    #
    # Nace del pedido del usuario: «debe haber relacion entre el asunto, la
    # descripcion del ticket y la respuesta del tecnico. No puede haber una
    # respuesta correcta en un asunto que ni por ahi iba al caso.»
    #
    # Apagada, la revision del cierre se comporta igual que antes: los dos
    # textos se muestran juntos en la pantalla --eso no llama a nadie-- y el
    # punto del cotejo no aparece. Lo que se pierde es el juicio, no la
    # informacion.
    #
    # Encendida, el punto que agrega vale True o None, NUNCA False: la IA
    # pide atencion y no niega el cierre del trabajo de un tecnico
    # (`campo/inspeccion_visual.py`, 31/10/2026).
    cotejo_reporte_campo: bool = False
    # SI SE MIRAN LAS FOTOS QUE UN COLABORADOR ADJUNTA EN EL ASISTENTE
    # INTERNO  --  02/11/2026
    #
    # La TERCERA, y por el mismo motivo que la segunda: no es el mismo
    # consentimiento la foto que un cliente DECIDE mandar por WhatsApp,
    # la que un tecnico toma DENTRO de la casa de ese cliente, y la que
    # alguien de la oficina adjunta en el chat interno. Una empresa puede
    # autorizar unas y no otras, y con un campo solo no podria decirlo.
    #
    # Las tres nacen apagadas. Apagada, el asistente sigue funcionando
    # igual: se puede escribir, no se puede adjuntar foto.
    vision_asistente_interno: bool = False
    # El cierre de lo que atendio solo el asistente. Seccion propia y no un
    # campo mas de 'limites' porque tiene cuatro perillas que se mueven
    # juntas, y porque su interruptor tiene que poder apagarse sin tocar nada
    # mas. Ver CierreInactivasIA.
    cierre_inactivas_ia: CierreInactivasIA = Field(default_factory=CierreInactivasIA)
    evaluacion: Evaluacion = Field(default_factory=Evaluacion)
    manual: Manual = Field(default_factory=Manual)
    importacion_tickets: ImportacionTickets = Field(
        default_factory=ImportacionTickets)
    tickets_desde_dexter: TicketsDesdeDexter = Field(
        default_factory=TicketsDesdeDexter)
    encuesta_whatsapp: EncuestaWhatsApp = Field(default_factory=EncuestaWhatsApp)
    #: Los avisos por plantilla, por momento (ver MensajeAutomatico). Vacio = ninguno.
    mensajes_automaticos: dict[str, MensajeAutomatico] = Field(default_factory=dict)
    #: Si un dato llega vacio, que se manda en su lugar: Meta rechaza un valor
    #: vacio. Se suma a RESPALDOS_POR_DEFECTO del catalogo.
    respaldos_mensajes: dict[str, str] = Field(default_factory=dict)
    #: Plantillas de Meta que la empresa decidio NO usar (28/10/2026): no se
    #: ofrecen en el ticket, la Bandeja ni Mensajes automaticos, y el motor no
    #: las manda aunque se las pidan. Meta no tiene un "apagado" propio.
    plantillas_desactivadas: list[str] = Field(default_factory=list)
    #: Que mide el tablero de capacidad y como lo traduce a minutos (PRD §2).
    capacidad: Capacidad = Field(default_factory=Capacidad)
    #: Entre que horas salen los avisos proactivos (nucleo/seguimiento/avisos.py).
    horario_avisos: HorarioAvisos = Field(default_factory=HorarioAvisos)
    aviso_de_caida: AvisoDeCaida = Field(default_factory=AvisoDeCaida)
    #: El recordatorio de pago a los suspendidos (01/12/2026).
    aviso_de_suspension: AvisoDeSuspension = Field(default_factory=AvisoDeSuspension)
    #: El censo de una caja llena (02/12/2026).
    censo_de_caja: CensoDeCaja = Field(default_factory=lambda: CensoDeCaja())
    autonomia_ganada: AutonomiaGanada = Field(default_factory=AutonomiaGanada)

    @field_validator("mensajes_automaticos")
    @classmethod
    def _mensajes_del_catalogo(cls, v):
        from nucleo.config.mensajes_catalogo import EVENTOS
        for evento, m in v.items():
            if evento not in EVENTOS:
                raise ValueError(f"mensajes_automaticos: '{evento}' no es un momento conocido "
                                 f"(los hay: {', '.join(EVENTOS)})")
            fuera = [d for d in m.datos if d not in EVENTOS[evento]["campos"]]
            if fuera:
                raise ValueError(f"mensajes_automaticos.{evento}: {fuera} no existe(n) en ese momento")
            if m.activo and not m.plantilla.strip():
                raise ValueError(f"mensajes_automaticos.{evento}: encendido sin plantilla")
        return v

    @field_validator("respaldos_mensajes")
    @classmethod
    def _respaldos_del_catalogo(cls, v):
        from nucleo.config.mensajes_catalogo import CAMPOS
        fuera = [k for k in v if k not in CAMPOS]
        if fuera:
            raise ValueError(f"respaldos_mensajes: {fuera} no es un dato conocido")
        return v

    def advertencias_de_aprobacion(self) -> list[str]:
        """
        Lo que §3.7 exigiria y todavia no se puede exigir (Q3).

        Devuelve texto en vez de levantar: activar la regla hoy romperia la
        config vigente de Rapilink --que no declara vigencia ni revalidacion--
        y escribir esa config parte la medicion ON vs OFF. El paso a error va
        en el mismo cambio que active la config nueva; entonces esto se vuelve
        un ValueError y este metodo desaparece.

        Lo que SI falla cerrado hoy es lo que no depende de config: una accion
        sin revalidacion declarada no se ejecuta con menos guardas, se ejecuta
        con las que no necesitan catalogo (§9.3) -- y una revalidacion
        declarada que no se puede correr NUNCA ejecuta (X17).
        """
        avisos: list[str] = []
        por_nombre = {h.nombre: h for h in self.herramientas}
        for h in self.herramientas:
            if not h.aprobacion_humana:
                continue
            if h.aprobacion is None:
                avisos.append(
                    f"'{h.nombre}' es aprobable y no declara 'aprobacion' "
                    f"(vigencia_minutos + revalidar). Sin vigencia, una "
                    f"propuesta se puede aprobar semanas despues con los "
                    f"argumentos de entonces (§3.7).")
                continue
            lectura = por_nombre.get(h.aprobacion.revalidar.herramienta)
            if lectura is None:
                avisos.append(
                    f"'{h.nombre}' revalida con "
                    f"'{h.aprobacion.revalidar.herramienta}', que no esta en el "
                    f"catalogo: la revalidacion no va a poder correr, y una que "
                    f"no corre impide ejecutar (X17).")
            elif not lectura.solo_lectura:
                avisos.append(
                    f"'{h.nombre}' revalida con "
                    f"'{lectura.nombre}', que NO es de solo lectura. Revalidar "
                    f"no puede escribir: correria un efecto antes de decidir si "
                    f"se ejecuta el efecto.")
        return avisos

    @model_validator(mode="after")
    def _desenlaces_validos(self):
        """
        I16: todo codigo propio tiene una categoria base valida.

        Esta regla SI falla cerrado, a diferencia de la de aprobacion (Q3), y
        la diferencia es que aca no hay config vigente que romper: hoy ningun
        tenant declara desenlaces, asi que exigirlo desde el primero no deja a
        nadie afuera. Una regla que nace en modo advertencia rara vez pasa a
        error; esta nace en error porque puede.
        """
        from nucleo.relevo import desenlaces as catalogo_desenlaces

        fallos = catalogo_desenlaces.problemas(
            self.desenlaces.propios, self.desenlaces.ocultos)
        if fallos:
            raise ValueError("desenlaces: " + "; ".join(fallos))
        return self

    @model_validator(mode="after")
    def _capacidad_coherente(self):
        """Lo que el tablero cuenta tiene que existir en el catalogo: un nombre
        mal escrito contaria cero en silencio, y cero es un numero creible."""
        por_nombre = {h.nombre: h for h in self.herramientas}
        for nombre in self.capacidad.acciones_que_evitan_visita:
            h = por_nombre.get(nombre)
            if h is None:
                raise ValueError(f"capacidad.acciones_que_evitan_visita: '{nombre}' "
                                 f"no es una herramienta del catalogo")
            if h.verificacion is None:
                raise ValueError(f"capacidad.acciones_que_evitan_visita: '{nombre}' "
                                 f"no declara 'verificacion', asi que nunca queda "
                                 f"confirmada y el tablero contaria cero")
        for nombre in self.capacidad.herramientas_de_visita:
            if nombre not in por_nombre:
                raise ValueError(f"capacidad.herramientas_de_visita: '{nombre}' "
                                 f"no es una herramienta del catalogo")
        return self

    @model_validator(mode="after")
    def _coherencia_global(self):
        nombres_rol = set(self.roles)
        nombres_herr = {h.nombre for h in self.herramientas}

        # UNA SOLA GUIA ACTIVA POR (marca, conexion).
        #
        # La resolucion es de codigo y tiene que ser DETERMINISTA: con dos
        # guias activas para Samsung, cual gana depende del orden en que
        # quedaron guardadas, y el cliente recibe una u otra sin que nadie lo
        # haya decidido. Se compara normalizado porque 'Samsung', 'SAMSUNG' y
        # 'samsung' son la misma marca para quien pregunta -- y la resolucion
        # las trata igual, asi que aca tienen que colisionar igual.
        #
        # Las inactivas no cuentan: tener el borrador de la guia nueva junto a
        # la vigente es exactamente para lo que sirve 'activa'.
        vistas: dict[tuple[str, str], str] = {}
        for g in self.guias_tv:
            if not g.activa:
                continue
            clave = (_sin_tildes(g.marca.strip().lower()), g.tipo_conexion)
            if clave in vistas:
                donde = g.marca.strip() or "(general)"
                raise ValueError(
                    f"hay dos guias de TV activas para '{donde}' / "
                    f"{g.tipo_conexion}. Cual gana dependeria del orden en que "
                    f"quedaron guardadas: deja una activa y la otra en "
                    f"'activa: false'.")
            vistas[clave] = g.marca

        # Mismo patron para un rol creado por la UI de edicion o a mano en el
        # YAML: el nombre es una clave que despues viaja como slug (URL de la
        # API, identificador_sesion, 'rol:<nombre>' en llm.overrides).
        for nombre_rol in nombres_rol:
            if not re.match(r"^[a-z][a-z0-9_]{1,29}$", nombre_rol):
                raise ValueError(
                    f"rol '{nombre_rol}': el nombre debe ser minuscula, "
                    f"empezar con letra y usar solo letras/numeros/guion bajo "
                    f"(2-30 caracteres)")

        # Un motivo de rol que el tenant no declaro no se puede elegir nunca:
        # el enum del evaluador es la interseccion, asi que un nombre mal
        # escrito ahi no da error -- deja al rol con menos motivos de los que
        # se creia, en silencio. Con un solo motivo mal escrito, un rol podria
        # quedarse sin ninguno.
        for nombre_rol, rol in self.roles.items():
            sobrantes = set(rol.motivos_escalada) - set(self.escalamiento.activar_si)
            if sobrantes:
                raise ValueError(
                    f"rol '{nombre_rol}': 'motivos_escalada' nombra "
                    f"{sorted(sobrantes)}, que no esta en "
                    f"'escalamiento.activar_si'.")

        # Una 'entrega_variable' que apunte a una variable inexistente falla
        # SIN error visible: la herramienta se ejecuta, el registro queda, y
        # el modelo se queda sin el dato que tenia que entregar -- y como el
        # dato ya no esta en el prompt, no tiene de donde sacarlo. El cliente
        # ve una respuesta a medias y nadie sabe por que.
        # Mismo motivo, y el mismo fallo silencioso: la llamada sale sin ese
        # argumento y la API la rechaza -- o peor, la acepta con un dato de
        # menos.
        for h in self.herramientas:
            faltan_vars = [v for v in h.argumentos_desde_variables.values()
                           if v not in self.variables_tenant]
            if faltan_vars:
                raise ValueError(
                    f"'{h.nombre}': 'argumentos_desde_variables' nombra "
                    f"{sorted(faltan_vars)}, que no esta en 'variables_tenant'. "
                    f"Declararla ahi (se edita en /configuracion/variables).")

        for h in self.herramientas:
            if h.entrega_variable and h.entrega_variable not in self.variables_tenant:
                raise ValueError(
                    f"'{h.nombre}': 'entrega_variable' nombra "
                    f"'{h.entrega_variable}', que no esta en 'variables_tenant'. "
                    f"Declararla ahi (se edita en /configuracion/variables) o "
                    f"quitar la referencia.")

        # Un 'escalar_si_falla' que apunte a un motivo no declarado no daria
        # ningun error al ejecutarse: escalaria con una razon que el resto
        # del sistema no reconoce y que nadie puede filtrar en la bandeja.
        if (self.escalamiento.motivo_pide_humano
                and self.escalamiento.motivo_pide_humano not in self.escalamiento.activar_si):
            raise ValueError(
                f"escalamiento.motivo_pide_humano dice "
                f"'{self.escalamiento.motivo_pide_humano}', que no esta en "
                f"activar_si -- se estaria exigiendo evidencia para un motivo "
                f"que el evaluador no puede elegir")
        # La pregunta sin el motivo seria una promesa vacia: se le pregunta al
        # cliente si quiere una persona, dice que si, y no hay con que motivo
        # escalarlo. Peor que no preguntar.
        if (self.escalamiento.pregunta_pide_humano
                and not self.escalamiento.motivo_pide_humano):
            raise ValueError(
                "escalamiento.pregunta_pide_humano necesita "
                "'motivo_pide_humano': sin el, un cliente que conteste que si "
                "queda sin escalar -- se le habria preguntado para nada")
        if self.escalamiento.maximo_preguntas_pide_humano < 0:
            raise ValueError(
                "escalamiento.maximo_preguntas_pide_humano no puede ser "
                "negativo. 0 = no se pregunta nunca")
        for motivo in self.escalamiento.mensajes_por_motivo:
            if motivo not in self.escalamiento.activar_si:
                raise ValueError(
                    f"escalamiento.mensajes_por_motivo tiene '{motivo}', que no "
                    f"esta en activar_si -- seria un mensaje que no se muestra "
                    f"nunca, y nadie lo notaria")
        nombres_herramientas = {h.nombre for h in self.herramientas}
        for h in self.herramientas:
            if h.verificacion:
                v = h.verificacion
                if h.solo_lectura:
                    raise ValueError(
                        f"herramientas['{h.nombre}'] declara 'verificacion' y es "
                        f"de solo lectura -- no hay ningun efecto que comprobar")
                if not v.comprobaciones:
                    raise ValueError(
                        f"herramientas['{h.nombre}'].verificacion no declara "
                        f"ninguna comprobacion: quedaria siempre en "
                        f"NO_VERIFICABLE, que es peor que no declararla")
                for c in v.comprobaciones:
                    if c.herramienta not in nombres_herramientas:
                        raise ValueError(
                            f"herramientas['{h.nombre}'].verificacion mide con "
                            f"'{c.herramienta}', que no existe en el catalogo")
                    if c.regla == "valores" and not c.valores:
                        raise ValueError(
                            f"herramientas['{h.nombre}'].verificacion: la "
                            f"comprobacion sobre '{c.campo}' usa la regla "
                            f"'valores' y no declara ninguno")
                if (v.escalar_si_no_confirma
                        and v.escalar_si_no_confirma not in self.escalamiento.activar_si):
                    raise ValueError(
                        f"herramientas['{h.nombre}'].verificacion."
                        f"escalar_si_no_confirma dice "
                        f"'{v.escalar_si_no_confirma}', que no esta en "
                        f"escalamiento.activar_si -- la escalada quedaria sin "
                        f"motivo declarado")
            if h.resumen_desde and not (h.escalar_al_completar or h.escalar_si_falla):
                raise ValueError(
                    f"herramientas['{h.nombre}'].resumen_desde dice "
                    f"'{h.resumen_desde}', pero esa herramienta no escala: sin "
                    f"'escalar_al_completar' ni 'escalar_si_falla' ese resumen "
                    f"no lo lee nadie nunca")
            if h.escalar_al_completar and h.escalar_al_completar not in self.escalamiento.activar_si:
                raise ValueError(
                    f"herramientas['{h.nombre}'].escalar_al_completar dice "
                    f"'{h.escalar_al_completar}', que no esta en "
                    f"escalamiento.activar_si -- el motivo tiene que existir "
                    f"o la escalada quedaria sin razon declarada")
            if h.escalar_si_falla and h.escalar_si_falla not in self.escalamiento.activar_si:
                raise ValueError(
                    f"herramienta '{h.nombre}': 'escalar_si_falla' declara el "
                    f"motivo '{h.escalar_si_falla}', que no esta en "
                    f"escalamiento.activar_si "
                    f"({', '.join(self.escalamiento.activar_si) or 'vacio'})")

        # Una herramienta no puede permitir un rol inexistente.
        # UN ROL QUE ATIENDE CLIENTES NO PUEDE SER UN CALLEJON SIN SALIDA.
        #
        # Si un rol orientado a cliente no tiene con que derivar, una
        # conversacion que cae ahi queda encerrada: cuando el cliente pide
        # algo que ese rol no puede resolver, el modelo no tiene ninguna
        # herramienta para pasarlo a quien si puede, y lo unico que le queda
        # es disculparse.
        #
        # Visto en produccion el 07/09/2026, con un cliente real. Su
        # conversacion quedo en 'ventas' --que no tiene ni herramientas de
        # diagnostico ni derivacion-- y ante una falla de television el
        # asistente contesto: "la documentacion que tengo disponible es para
        # venta de nuevos servicios... no tengo una herramienta para revisar
        # el estado de tu señal". Era CIERTO. Razono bien sobre un catalogo
        # equivocado, y no tenia salida.
        #
        # Se valida aca y no en tiempo de ejecucion porque en ejecucion ya es
        # tarde: el cliente ya esta esperando. Una config asi no se carga.
        # Tener la herramienta no alcanza: tiene que llevar A ALGUN LADO.
        #
        # Una config puede ser formalmente correcta y aun asi dejar el rol
        # encerrado -- figura en 'roles_permitidos', declara la herramienta en
        # 'puede_consultar', y 'areas_destino' no tiene ningun destino que no
        # sea el mismo. Se ve bien en las tres listas y no deriva a nadie.
        #
        # Por eso se mira el destino EFECTIVO por rol: los destinos de sus
        # herramientas de derivacion, menos el propio rol.
        def _tiene_salida(nombre: str, rol) -> bool:
            for h in self.herramientas:
                if not h.deriva_rol or h.nombre not in rol.puede_consultar:
                    continue
                if set(h.areas_destino) - {nombre}:
                    return True
            return False

        deriva = {h.nombre for h in self.herramientas if h.deriva_rol}

        # Si NINGUNA herramienta del catalogo deriva, no hay nada que sea
        # inconsistente: es un catalogo vacio, no una configuracion mal hecha.
        #
        # Lo que esta regla persigue es una ASIMETRIA -- hay derivacion, unos
        # roles la tienen y otro no, y en un YAML largo eso no se ve. Una
        # empresa recien dada de alta tiene sus roles y todavia ninguna
        # herramienta: el conector se aplica DESPUES (ver tests/
        # test_conectores.py). Exigirle salida a esa config volvia imposible
        # el paso intermedio, o sea impedia dar de alta un tenant nuevo para
        # protegerlo de un problema que no puede tener todavia.
        #
        # Lo delataba el propio mensaje de error, que en ese caso mandaba a
        # agregar el rol a "(ninguna herramienta declara deriva_rol)".
        sin_salida = [
            n for n, r in self.roles.items()
            if deriva and r.orientado_a == "cliente_final"
            and not _tiene_salida(n, r)
        ]
        if sin_salida:
            # El mensaje dice DONDE arreglarlo, y distingue las DOS causas.
            # Son distintas y se arreglan en campos distintos:
            #
            #   no declara la herramienta -> falta en 'puede_consultar' y en
            #                                'roles_permitidos'
            #   la declara pero no lleva
            #   a nadie                   -> falta un destino en 'areas_destino'
            #
            # Un mensaje que diga siempre lo primero manda a arreglar donde no
            # es cuando el problema es lo segundo, y quien lo lea va a mirar
            # dos listas que ya estan bien.
            candidatas = sorted(deriva) or ["(ninguna herramienta declara deriva_rol)"]
            partes = []
            for n in sorted(sin_salida):
                rol = self.roles[n]
                if not (set(rol.puede_consultar) & deriva):
                    partes.append(
                        f"'{n}' atiende clientes pero no puede derivar: "
                        f"agregalo a 'roles_permitidos' de {candidatas[0]}, y "
                        f"'{candidatas[0]}' a su 'puede_consultar'")
                else:
                    suyas = sorted(set(rol.puede_consultar) & deriva)
                    partes.append(
                        f"'{n}' declara {suyas} pero no lleva a ningun lado: "
                        f"'areas_destino' no tiene ningun rol distinto de "
                        f"'{n}'. Agrega ahi el area a la que deberia pasar "
                        f"los casos que no resuelve")
            raise ValueError(
                "; ".join(partes) + ". Una conversacion que caiga en ese rol "
                "queda encerrada: cuando el cliente pida algo que no resuelve, "
                "no habra forma de pasarlo a quien si puede, y lo unico que le "
                "queda al modelo es disculparse. Si ese rol NO atiende "
                "clientes, marcalo orientado_a='colaborador'.")

        # El rol que atiende los canales publicos. Un nombre mal escrito no
        # puede caer en silencio al comportamiento viejo --tomar el primero--
        # porque ese es justo el que se quiso dejar de usar: se veria igual
        # que si funcionara.
        if self.rol_de_entrada is not None:
            if self.rol_de_entrada not in nombres_rol:
                raise ValueError(
                    f"rol_de_entrada '{self.rol_de_entrada}' no existe. "
                    f"Roles definidos: {sorted(nombres_rol)}")
            if self.roles[self.rol_de_entrada].orientado_a != "cliente_final":
                raise ValueError(
                    f"rol_de_entrada '{self.rol_de_entrada}' esta orientado a "
                    f"colaborador. Quien atiende un canal publico tiene que "
                    f"ser un rol de cliente: un rol interno no verifica "
                    f"identidad y puede consultar a cualquier cliente.")

        for h in self.herramientas:
            desconocidos = set(h.roles_permitidos) - nombres_rol
            if desconocidos:
                raise ValueError(
                    f"herramienta '{h.nombre}' permite rol(es) inexistente(s): "
                    f"{sorted(desconocidos)}. Roles definidos: {sorted(nombres_rol)}")

            # Derivar a un rol inexistente, o a uno orientado a colaborador,
            # es el agujero de seguridad que este mecanismo existe para
            # evitar: un rol interno no verifica identidad y puede consultar
            # a cualquier cliente (ver nucleo/modelo/motor.py, nivel_exigido
            # se salta por completo si orientado_a != 'cliente_final'). Se
            # verifica aca, no solo en tiempo de ejecucion, para que un YAML
            # mal escrito no se cargue nunca.
            if h.deriva_rol:
                desconocidos = set(h.areas_destino) - nombres_rol
                if desconocidos:
                    raise ValueError(
                        f"herramienta '{h.nombre}' deriva a rol(es) "
                        f"inexistente(s): {sorted(desconocidos)}")
                internos = [n for n in h.areas_destino
                           if self.roles[n].orientado_a != "cliente_final"]
                if internos:
                    raise ValueError(
                        f"herramienta '{h.nombre}' deriva a rol(es) orientados "
                        f"a colaborador: {sorted(internos)}. Un rol interno no "
                        f"verifica identidad -- derivar ahi expondria datos de "
                        f"cualquier cliente a un desconocido.")

        for nombre_rol, rol in self.roles.items():
            # La cuenta de colaborador recibe el id del modelo: un rol de CLIENTE no
            # la puede tener, ni por 'puede_consultar' ni nombrada en la herramienta.
            if rol.orientado_a != "colaborador":
                prohibidas = sorted(
                    h.nombre for h in self.herramientas if h.cuenta_de_colaborador
                    and (h.nombre in rol.puede_consultar or nombre_rol in h.roles_permitidos))
                if prohibidas:
                    raise ValueError(
                        f"rol '{nombre_rol}' esta orientado a un cliente y no puede usar "
                        f"{prohibidas}: la cuenta de colaborador recibe el id del modelo, "
                        f"y con eso un cliente pediria la cuenta de otro.")
            # EL PANEL WEB NO ES DEL MODELO (26/11/2026): entra con el usuario
            # de la empresa a un panel donde se ve todo. La llama el backend,
            # por su ruta propia.
            web = sorted(h.nombre for h in self.herramientas
                         if h.tipo == "web" and h.nombre in rol.puede_consultar)
            if web:
                raise ValueError(
                    f"rol '{nombre_rol}' no puede usar {web}: una herramienta del "
                    f"panel web no es de ningun agente.")
            # CREAR UN CLIENTE NO ES DEL MODELO (25/11/2026). Los datos de un alta
            # son los de una persona --documento, domicilio-- y los pone un
            # contrato que esa persona firmo. En el catalogo de un rol, un
            # agente podria proponer crear un cliente desde una conversacion,
            # con los datos que alguien le dicto. La llama el backend, por su
            # ruta propia y por la puerta humana.
            #
            # Y LAS DOS LECTURAS TAMPOCO (revision de PII, 25/11/2026): la que
            # busca por IP devuelve la ficha de un cliente cualquiera, sin
            # identidad verificada, a quien elija la IP.
            del_alta = sorted(h.nombre for h in self.herramientas
                              if (h.crea_cliente or h.busca_cliente_por_ip or h.lee_tarea
                                  or h.busca_cliente_por_precinto or h.lee_pon_de_onu
                                  or h.activa_servicio or h.completa_cliente_activado
                                  or h.busca_onu_sin_autorizar or h.autoriza_onu
                                  or h.lee_onu or h.lista_zonas_de_red
                                  or h.lista_perfiles_de_velocidad or h.lista_personal)
                              and h.nombre in rol.puede_consultar)
            if del_alta:
                raise ValueError(
                    f"rol '{nombre_rol}' no puede usar {del_alta}: las "
                    f"herramientas del alta no son de ningun agente.")
            # Un rol no puede usar una herramienta que no existe.
            faltantes = set(rol.puede_consultar) - nombres_herr
            if faltantes:
                raise ValueError(
                    f"rol '{nombre_rol}' declara herramienta(s) inexistente(s): "
                    f"{sorted(faltantes)}")

            # FAIL-CLOSED: una herramienta permitida sin lista blanca de campos
            # no devolveria nada. Mejor avisarlo al cargar que descubrirlo con
            # un asesor esperando una respuesta vacia.
            for herr in rol.puede_consultar:
                obj = next((h for h in self.herramientas if h.nombre == herr), None)
                # Una herramienta de verificacion nunca deja pasar su
                # respuesta cruda hacia el modelo (el motor la interpreta el
                # mismo) -- no necesita lista blanca de campos.
                if obj and obj.tipo in ("http", "agregado", "sql") and not obj.verifica_identidad:
                    if herr not in rol.campos_permitidos:
                        raise ValueError(
                            f"rol '{nombre_rol}' puede usar '{herr}' pero no "
                            f"declara 'campos_permitidos[{herr}]'. Sin lista "
                            f"blanca la herramienta no devuelve nada "
                            f"(fail-closed): declarala aunque sea completa.")

            # Los campos declarados deben ser de herramientas que el rol tiene.
            sobrantes = set(rol.campos_permitidos) - set(rol.puede_consultar)
            if sobrantes:
                raise ValueError(
                    f"rol '{nombre_rol}' declara campos de {sorted(sobrantes)}, "
                    f"herramienta(s) que no puede consultar")

        # El destino del escalamiento tiene que existir.
        destino = self.escalamiento.destino_rol
        if destino and destino not in nombres_rol:
            raise ValueError(
                f"escalamiento.destino_rol '{destino}' no es un rol definido")

        # Cada caso de agendamiento automatico tiene que ser un caso real del
        # manual, y la herramienta que ejecuta tiene que existir -- fail
        # closed al cargar, no en el primer turno que lo dispare de verdad.
        casos_manual = set(self.manual.casos)
        for caso, nombre_herr in self.escalamiento.agendamiento_automatico.items():
            if caso not in casos_manual:
                raise ValueError(
                    f"escalamiento.agendamiento_automatico['{caso}'] no es un "
                    f"caso de 'manual.casos' ({sorted(casos_manual)})")
            if nombre_herr not in nombres_herr:
                raise ValueError(
                    f"escalamiento.agendamiento_automatico['{caso}'] apunta a "
                    f"la herramienta inexistente '{nombre_herr}'")

        # Misma exigencia para el atajo por evidencia: un caso mal escrito o
        # una herramienta que ya no existe NO rompe nada en vivo -- cae al
        # verificador del manual, que es el camino de siempre -- y por eso
        # mismo es peligroso: desde afuera se ve identico a "la evidencia no
        # alcanzaba", y nadie se entera de que la condicion nunca se evaluo.
        # Se cae al cargar, no en el turno que la necesitaba.
        for caso, condiciones in self.escalamiento.evidencia_suficiente.items():
            if caso not in casos_manual:
                raise ValueError(
                    f"escalamiento.evidencia_suficiente['{caso}'] no es un "
                    f"caso de 'manual.casos' ({sorted(casos_manual)})")
            if caso not in self.escalamiento.agendamiento_automatico:
                raise ValueError(
                    f"escalamiento.evidencia_suficiente['{caso}'] no sirve de "
                    "nada: ese caso no tiene agendamiento automatico, asi que "
                    "la evidencia nunca se consulta")
            for c in condiciones:
                if c.herramienta not in nombres_herr:
                    raise ValueError(
                        f"escalamiento.evidencia_suficiente['{caso}'] espera la "
                        f"herramienta inexistente '{c.herramienta}'")

        # Los agentes que precarga un area tienen que existir Y ser internos.
        # Un area que apunta a un agente inexistente no falla al usarla: deja
        # a la persona sin capacidades y se ve igual que "todavia no le
        # asignaron nada". Se cae al cargar, que es donde se nota.
        internos = {n for n, r in self.roles.items()
                    if r.orientado_a == "colaborador"}
        vistos = set()
        for area in self.areas:
            if area.nombre in vistos:
                raise ValueError(f"areas: '{area.nombre}' esta declarada dos veces")
            vistos.add(area.nombre)
            for agente in area.agentes:
                if agente not in self.roles:
                    raise ValueError(
                        f"areas['{area.nombre}'] precarga el agente inexistente "
                        f"'{agente}'")
                if agente not in internos:
                    raise ValueError(
                        f"areas['{area.nombre}'] precarga '{agente}', que atiende "
                        f"al cliente final -- a un colaborador solo se le asignan "
                        f"agentes internos ({', '.join(sorted(internos))})")

        # El ticket que se crea al escalar: mismo criterio fail-closed. Un
        # caso mal escrito aca no rompe nada en vivo -- la escalada ocurre
        # igual, solo que sin ticket-- y por eso hay que atajarlo al cargar:
        # desde afuera se ve identico a "todavia no le toca ticket a este
        # caso", y nadie se entera de que la operacion dejo de recibir el
        # trabajo anotado.
        for caso, entradas in self.escalamiento.ticket_al_escalar.items():
            if caso not in casos_manual:
                raise ValueError(
                    f"escalamiento.ticket_al_escalar['{caso}'] no es un caso "
                    f"de 'manual.casos' ({sorted(casos_manual)})")
            for entrada in entradas:
                if entrada.herramienta not in nombres_herr:
                    raise ValueError(
                        f"escalamiento.ticket_al_escalar['{caso}'] apunta a la "
                        f"herramienta inexistente '{entrada.herramienta}'")
                for c in entrada.condiciones:
                    if c.herramienta not in nombres_herr:
                        raise ValueError(
                            f"escalamiento.ticket_al_escalar['{caso}'] espera "
                            f"la herramienta inexistente '{c.herramienta}'")
            # Una entrada CON condiciones despues de una sin ellas no se
            # alcanza nunca: la de por defecto matchea todo. Es un error de
            # orden y se ve solo leyendo el YAML con atencion, que es
            # justamente cuando no se ve.
            for i, entrada in enumerate(entradas[:-1]):
                if not entrada.condiciones:
                    raise ValueError(
                        f"escalamiento.ticket_al_escalar['{caso}']: la entrada "
                        f"{i} no tiene condiciones, asi que gana siempre y las "
                        f"que siguen no se evaluan nunca. El caso por defecto "
                        f"va ultimo.")

        # Los asuntos de "Nuevo ticket": sin repetidos (la pantalla los lista y
        # el motor los busca por nombre) y con un area que exista. Un area mal
        # escrita no romperia nada en vivo -- el ticket saldria a nombre del
        # tecnico fijo -- y por eso se ataja al cargar.
        vistos_asunto = set()
        nombres_area = {a.nombre for a in self.areas}
        for a in self.tickets_desde_dexter.asuntos:
            if not a.asunto.strip():
                raise ValueError("tickets_desde_dexter.asuntos: un asunto vacio")
            if a.asunto in vistos_asunto:
                raise ValueError(
                    f"tickets_desde_dexter.asuntos: '{a.asunto}' esta repetido")
            vistos_asunto.add(a.asunto)
            if a.area and nombres_area and a.area not in nombres_area:
                raise ValueError(
                    f"tickets_desde_dexter.asuntos['{a.asunto}'] apunta al area "
                    f"inexistente '{a.area}' ({sorted(nombres_area)})")

        # Mismo control para el veto: si la herramienta que tendria que
        # frenar el agendamiento no existe, el veto no frena nada y no lo
        # dice nadie.
        for caso, condiciones in self.escalamiento.no_agendar_si.items():
            if caso not in casos_manual:
                raise ValueError(
                    f"escalamiento.no_agendar_si['{caso}'] no es un caso de "
                    f"'manual.casos' ({sorted(casos_manual)})")
            if caso not in self.escalamiento.agendamiento_automatico:
                raise ValueError(
                    f"escalamiento.no_agendar_si['{caso}'] no sirve de nada: "
                    "ese caso no agenda solo, asi que no hay nada que vetar")
            for c in condiciones:
                if c.herramienta not in nombres_herr:
                    raise ValueError(
                        f"escalamiento.no_agendar_si['{caso}'] espera la "
                        f"herramienta inexistente '{c.herramienta}'")

        # Las sustituciones de modelo deben apuntar a canales o roles reales --
        # con una excepcion: 'rol:supervisor' es una clave VIRTUAL que usa
        # nucleo/seguimiento/supervisor.py para poder redirigir la revision
        # automatica de conversaciones a un modelo distinto (uno mas
        # deliberado, ya que no tiene la urgencia de latencia de responderle
        # a un cliente en vivo) sin que "supervisor" tenga que existir como
        # rol conversacional de verdad en 'roles'.
        for clave in self.llm.overrides:
            if ":" not in clave:
                raise ValueError(
                    f"llm.overrides['{clave}'] debe tener la forma "
                    f"'canal:whatsapp' o 'rol:tecnico'")
            ambito, valor = clave.split(":", 1)
            if ambito == "rol" and valor not in nombres_rol and valor != "supervisor":
                raise ValueError(f"llm.overrides: rol '{valor}' no existe")
            if ambito not in ("rol", "canal"):
                raise ValueError(
                    f"llm.overrides['{clave}']: ambito debe ser 'rol' o 'canal'")
        return self


# =============================================================================
#  CARGA
# =============================================================================

def _barrer_secretos(nodo: Any, ruta: str = "") -> list[str]:
    """Recorre el arbol buscando valores con pinta de credencial."""
    hallazgos: list[str] = []
    if isinstance(nodo, dict):
        for k, v in nodo.items():
            hallazgos += _barrer_secretos(v, f"{ruta}.{k}" if ruta else str(k))
    elif isinstance(nodo, list):
        for i, v in enumerate(nodo):
            hallazgos += _barrer_secretos(v, f"{ruta}[{i}]")
    elif isinstance(nodo, str):
        que = _parece_secreto(nodo)
        if que:
            hallazgos.append(f"{ruta}: {que}")
    return hallazgos


def cargar_config(ruta: str | Path) -> TenantConfig:
    """
    Lee y valida un tenant.config.yaml. Lanza ValueError con TODOS los
    problemas juntos, no solo el primero: corregirlos de a uno es tedioso.
    """
    ruta = Path(ruta)
    crudo = yaml.safe_load(ruta.read_text(encoding="utf-8")) or {}

    secretos = _barrer_secretos(crudo)
    if secretos:
        raise ValueError(
            f"{ruta.name}: hay valores con pinta de credencial. Ningun secreto "
            f"vive en este archivo, solo referencias por nombre:\n  - "
            + "\n  - ".join(secretos))

    try:
        config = TenantConfig(**crudo)
        # ESTO SALIO DE UN ARCHIVO, y el default del atributo dice 'base'. Se
        # marca aca --en el unico lugar que lee el YAML-- y no en el llamador:
        # asi vale por los usos de cli/ y no solo por fuente.cargar. Un
        # trabajo que borra lo consulta antes de tocar nada; ver
        # nucleo/seguimiento/operativo.py::cerrar_inactivas_de_ia.
        config._origen = "yaml"
        return config
    except ValidationError as e:
        lineas = [f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}"
                  for err in e.errors()]
        raise ValueError(
            f"{ruta.name}: {len(lineas)} problema(s) de configuracion:\n  - "
            + "\n  - ".join(lineas)) from None


if __name__ == "__main__":
    import sys
    # Corriendo como script, la raiz del repo no esta en sys.path y los
    # validadores que importan otros modulos del nucleo (ej. el de
    # 'normalizar_tratamiento', que consulta nucleo/modelo/tuteo.py) fallan
    # con ModuleNotFoundError -- un error que no se parece en nada a "falta
    # una ruta". Se agrega antes de validar nada.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    # Sin argumentos, valida TODOS los tenants. No se nombra ninguno: el nucleo
    # no conoce clientes (ver nucleo/__init__.py y la guarda en tests/).
    objetivos = sys.argv[1:] or sorted(
        str(p) for p in Path(__file__).resolve().parents[2].glob("tenants/*.yaml"))
    if not objetivos:
        raise SystemExit("No hay ningun tenants/*.yaml que validar.")
    for archivo in objetivos:
        try:
            cfg = cargar_config(archivo)
        except ValueError as e:
            print(f"[FALLA] {e}\n")
            continue
        print(f"[OK] {archivo}")
        print(f"      tenant      : {cfg.identidad.slug} ({cfg.identidad.nombre_legal})")
        print(f"      roles       : {', '.join(cfg.roles)}")
        print(f"      herramientas: {len(cfg.herramientas)}")
        print(f"      modelo      : {cfg.llm.modelo_por_defecto}")
        print(f"      embeddings  : {cfg.rag.modelo_embeddings} "
              f"({cfg.rag.dimensiones} dim)\n")
