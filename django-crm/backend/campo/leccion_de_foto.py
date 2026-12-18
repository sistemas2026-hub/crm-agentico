# -*- coding: utf-8 -*-
"""
================================================================================
 LAS LECCIONES DE LAS FOTOS, Y SU EXAMEN  --  05/12/2026
================================================================================

El usuario, despues de la primera practica con el modo entrenamiento
(`campo/correccion_de_foto.py`): «quiero lograr que el supervisor lea bien las
fotos y si pasan segun el entrenamiento que se le da no vuelva a repetir ese
mismo error y las fotos le sirvan de contexto para futuros casos».

LO QUE PASABA, MEDIDO ESE DIA EN SU DEXTER LOCAL
------------------------------------------------
1. Una correccion («Esta bien» / «Esta mal») arregla ESA foto y nada mas: la
   siguiente no se entera. Lo unico que cambiaba como mira el evaluador era
   reescribir la instruccion de la plantilla, de 400 caracteres, a mano.
2. La instruccion se probaba contra UNA foto. La misma foto de «Entrada de la
   fibra» (mismo sha256) paso sin dudas en la OT #27 y con dudas en la #28: lo
   ensenado con una foto podia romper otra y nadie lo veia.

DOS PIEZAS
----------
**La leccion.** La razon que escribe la persona al corregir queda guardada,
por foto de la plantilla (`work_type` + `requisito_id`), y viaja junto a la
imagen CADA vez que el evaluador mira una foto de ese tipo
(`inspeccion_visual.pie_para_el_modelo`). No toca la plantilla ni publica una
version: vale tambien para las ordenes ya creadas, que congelan la suya.

**El examen.** Cada foto que una persona corrigio es una pregunta: se sabe que
tenia que decir el evaluador. Antes de guardar una leccion se vuelven a mirar
esas fotos CON ella, y no se guarda si rompe una que el evaluador acertaba
(`examinar`). «Que no repita el error» es esto: el error ya corregido queda de
guardia. Entran tambien las imagenes de catalogo de ese tipo, corregidas o no:
con la leccion puesta el evaluador tiene que seguir reconociendolas.

EL EXAMEN LEE MAS ESTRICTO QUE PRODUCCION (auditoria del 05/12/2026): una
respuesta sin su linea `ATENCION`, un archivo que no se pudo leer o una mirada
que no volvio a tiempo NO cuentan a favor (`_dijo`); y de una foto que el
evaluador habia señalado como de catalogo o como «no es lo que se pidio» no
alcanza con que «siga dudando»: tiene que seguir diciendo ESO.

QUE GARANTIZA EL CODIGO Y QUE NO (PRD 7.4)
------------------------------------------
- Una leccion es GUIA para el modelo, no garantia: lo que decide sigue siendo
  el texto que el modelo escribe, leido por `tasks._pide_atencion`,
  `muestra_lo_pedido` y `es_de_catalogo`. El punto de las fotos sigue sin
  poder valer `False`.
- Lo que SI es de codigo: una leccion no se guarda sin haber pasado su examen
  (el pase firmado de `firmar` / `leer_pase`); no se ensena a dejar pasar una
  imagen de catalogo; no lleva lo que tenga forma de dato de un cliente
  (`trae_un_dato_personal`) ni se ensena con un documento privado; hay tope
  de lecciones por foto; y solo quien gestiona las crea o las quita.
- Lo que NO es de codigo, y se sabe: el examen se puede repetir las veces que
  se quiera, y el modelo varia de una mirada a otra --por eso pide acertar dos
  veces, que lo hace mas dificil y no imposible--; el bloque le dice al modelo
  «si contradice lo anterior, vale esto», tambien frente a una instruccion de
  la plantilla escrita DESPUES de la leccion; y un nombre o una direccion
  escritos en prosa no se reconocen por su forma.
- El examen NO ESCRIBE analisis: usa `inspeccion_visual._preparar` y
  `_preguntar`, que no escriben. Volver a mirar una foto no puede cambiar lo
  que la revision de su orden dice de ella.

NO ES UN DATASET DE ENTRENAMIENTO (ver `analisis_de_evidencia.py`): no se
entrena ningun modelo. Las mismas fotos se vuelven a mostrar al MISMO
proveedor, con el mismo proposito --revisar la evidencia de un trabajo--, que
es lo que «Probar con esta foto» ya hacia desde el 06/11/2026. Mandar fotos de
OTRAS casas como ejemplo junto a una foto nueva es otra cosa, y no esta hecho.

POR EMPRESA EN EL CODIGO, NO EN RLS: como el resto de `campo`.
================================================================================
"""
from __future__ import annotations

import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from concurrent.futures import TimeoutError as PlazoVencido
from dataclasses import dataclass

from django.core import signing
from django.db import models

from common.base import BaseModel

logger = logging.getLogger(__name__)

BIEN = "bien"
MAL = "mal"

#: Cuantas lecciones VIGENTES puede tener una foto de la plantilla. Cada una
#: viaja con cada foto de ese tipo: muchas se pisan entre si y encarecen cada
#: mirada. Con el tope lleno hay que quitar una para ensenar otra.
MAX_VIGENTES = 8
#: Cuantas fotos corregidas vuelve a mirar el examen (las mas recientes). Cada
#: una es una llamada al modelo, que se cobra; medido el 05/12/2026: 3,5 s y
#: ~3.300 tokens por mirada.
MAX_EXAMEN = 10
#: Cuantas miradas van a la vez. Solo la espera del motor: ver `_en_paralelo`.
EN_PARALELO = 4
#: Cuanto espera el examen, de reloj, CON SUS DOS PASADAS JUNTAS (la primera
#: mirada de cada foto y la segunda de las que cambiaron). Lo que no volvio
#: queda «sin mirar». Con la mirada de la foto que se ensena (hasta
#: `ESPERA_DE_ESTA_FOTO`) da 150 s como mucho: menos que los 170 s que espera
#: la pantalla (`PLAZO_DEL_EXAMEN_MS`). Medido el 05/12/2026 con el modelo
#: real: una sola mirada tardo 5, 20 y 38 s.
PLAZO_DEL_EXAMEN = 90
#: Cuanto se espera la mirada de la foto que se ensena. MAS QUE UNA MIRADA DE
#: PRODUCCION (`inspeccion_visual.TIMEOUT_SEGUNDOS`, 45 s), y las del examen
#: esperan hasta su plazo. Medido el 05/12/2026 en el log del motor: con una
#: imagen de catalogo el modelo tardo 52,6 y 55,8 s, y contesto bien. Cortada
#: a los 45, la foto salia «no se pudo mirar» y habia que repetir --y pagar--
#: el examen entero; paso dos veces seguidas con las fotos de guardia.
ESPERA_DE_ESTA_FOTO = 60
#: Con menos que esto por delante no se manda una mirada: no alcanzaria a
#: volver, y se cobraria igual.
MINIMO_PARA_MIRAR = 5
#: Cuantas imagenes de catalogo de este tipo hacen de guardia en cada examen:
#: ver `preguntas_del_examen`.
MAX_GUARDIAS = 3
#: Una leccion es una frase, no una palabra suelta.
MIN_LECCION = 8

#: El pase que deja guardar: lo firma `firmar` cuando el examen sale bien.
SAL = "campo.leccion_de_foto"
VIDA_DEL_PASE = 20 * 60


class LeccionDeFoto(BaseModel):
    """Algo que la empresa aclaro sobre una foto de la plantilla, corrigiendo
    al evaluador. No se edita: se quita (`activa = False`) y se ensena otra."""

    VEREDICTOS = ((BIEN, "No es motivo para dudar"), (MAL, "Hay que dudar"))

    org = models.ForeignKey("common.Org", on_delete=models.CASCADE,
                            related_name="lecciones_de_foto")
    #: LA FOTO DE LA PLANTILLA: el tipo de trabajo y el requisito. Del TIPO y
    #: no de una version: las ordenes congelan su version, y lo aprendido
    #: tiene que valer para todas.
    work_type = models.ForeignKey("campo.WorkType", on_delete=models.CASCADE,
                                  related_name="lecciones_de_foto")
    requisito_id = models.CharField(max_length=64)

    #: Hacia donde empuja: `bien` = «no es motivo para dudar», `mal` = «hay
    #: que dudar si». Es el veredicto de la correccion que la origino.
    veredicto = models.CharField(max_length=8, choices=VEREDICTOS)
    #: La razon, como la escribio la persona, ya limpia (`razon_limpia`).
    texto = models.CharField(max_length=300)

    #: La foto con la que se enseno, y quien.
    evidencia = models.ForeignKey("campo.EvidenciaTrabajo", null=True, blank=True,
                                  on_delete=models.SET_NULL,
                                  related_name="lecciones")
    profile = models.ForeignKey("common.Profile", null=True, blank=True,
                                on_delete=models.SET_NULL,
                                related_name="lecciones_de_foto")
    #: Como le fue en el examen al guardarla: `{"total", "aciertos", "antes"}`.
    examen = models.JSONField(default=dict, blank=True)

    activa = models.BooleanField(default=True)
    retirada_por = models.ForeignKey("common.Profile", null=True, blank=True,
                                     on_delete=models.SET_NULL,
                                     related_name="lecciones_de_foto_retiradas")
    retirada_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "campo_leccion_de_foto"
        ordering = ["created_at"]
        indexes = [
            #  La lectura de cada mirada: las vigentes de UNA foto de la
            #  plantilla.
            models.Index(fields=["org", "work_type", "requisito_id", "activa"],
                         name="idx_leccion_foto_vigentes"),
        ]

    def __str__(self) -> str:
        #  Sin el texto: es texto libre de una persona, y esto termina en
        #  logs y trazas.
        return f"Lección de {self.requisito_id} ({self.veredicto})"


# =============================================================================
#  COMO SE LE DICE AL EVALUADOR
# =============================================================================
#: Como empieza cada frase. Si la persona ya lo escribio asi, no se repite.
_ENCABEZADO = {BIEN: "no es motivo para dudar", MAL: "hay que dudar si"}


def cuerpo(veredicto: str, texto: str) -> str:
    """La razon, limpia y SIN el encabezado de la frase si la persona lo
    escribio ella misma. Paso en la primera practica (05/12/2026): la razon
    guardada empezaba con «no es motivo para dudar:» y el evaluador habria
    leido «No es motivo para dudar: no es motivo para dudar: ...»."""
    r = " ".join(str(texto or "").split()).rstrip(". ")
    cabeza = _ENCABEZADO[MAL if veredicto == MAL else BIEN]
    while r.lower().startswith(cabeza):
        r = r[len(cabeza):].lstrip(" :,").rstrip(". ")
    return r


def frase(veredicto: str, texto: str) -> str:
    """La leccion como la lee el evaluador (y como se ve en la pantalla)."""
    r = cuerpo(veredicto, texto)
    if not r:
        return ""
    #  Minuscula al empezar, salvo que la primera palabra sea una sigla o una
    #  marca («ONU sin luces», «WiFi apagado»): ahi el resto no va en
    #  minuscula. La misma regla que `fraseDeLaLeccion` de la pantalla.
    resto = r.split(" ", 1)[0][1:]
    if resto == resto.lower():
        r = r[0].lower() + r[1:]
    return (f"Hay que dudar si {r}." if veredicto == MAL
            else f"No es motivo para dudar: {r}.")


def _pares(lecciones) -> list[tuple[str, str]]:
    """`(veredicto, texto)` de filas o de tuplas: el examen prueba lecciones
    que todavia no existen."""
    salida = []
    for leccion in lecciones or []:
        if isinstance(leccion, (tuple, list)):
            salida.append((str(leccion[0]), str(leccion[1])))
        else:
            salida.append((leccion.veredicto, leccion.texto))
    return salida


def bloque(lecciones) -> str:
    """Lo que se le suma al pie de la foto, o "" sin lecciones.

    «VALE ESTO» SI SE CONTRADICEN: una leccion nace de corregir como se
    aplico la instruccion de la plantilla, asi que es posterior a ella.

    LA LINEA CATALOGO NO SE TOCA, y se le dice: detectar una imagen de
    producto es lo que frena una foto bajada de internet (05/12/2026, la
    medicion de potencia de la primera practica). `puede_ensenarse` tampoco
    deja guardar una leccion para dejarla pasar.
    """
    frases = [f for f in (frase(v, t) for v, t in _pares(lecciones)) if f]
    if not frases:
        return ""
    lista = " ".join(f"({n}) {f}" for n, f in enumerate(frases, 1))
    return (" La empresa ya reviso otras fotos como esta y aclaro lo que "
            "sigue; si algo de esto contradice lo anterior, vale esto: "
            f"{lista} Tenelo en cuenta al decidir las lineas ATENCION y "
            "MUESTRA. Nada de esto cambia la linea CATALOGO: una imagen de "
            "producto se sigue marcando.")


# =============================================================================
#  LEERLAS
# =============================================================================
def vigentes(org_id, work_type_id, requisito_id) -> list:
    """Las lecciones vigentes de UNA foto de la plantilla. Una consulta."""
    if not (org_id and work_type_id and requisito_id):
        return []
    return list(LeccionDeFoto.objects
                .filter(org_id=org_id, work_type_id=work_type_id,
                        requisito_id=requisito_id, activa=True)
                .select_related("profile__user")
                .order_by("created_at"))


def _tipo_de(evidencia):
    version = getattr(evidencia.orden_trabajo, "tipo_trabajo_version", None)
    return getattr(version, "work_type_id", None)


def de_la_foto(evidencia) -> list:
    """Las que le tocan a esta evidencia."""
    return vigentes(evidencia.org_id, _tipo_de(evidencia), evidencia.requisito_id)


def como_se_dice(leccion) -> dict:
    """La leccion como la ve la pantalla."""
    from campo.services.inventario import nombre_de

    examen = leccion.examen if isinstance(leccion.examen, dict) else {}
    #  LA QUE LLEGO EN UN PAQUETE (`campo/paquete_de_lecciones.py`) NO TIENE
    #  QUIEN NI FOTO, y en esta base no paso ningun examen: la pantalla lo dice
    #  en el lugar del nombre, en vez de mostrarla como una mas.
    quien = (nombre_de(leccion.profile) if leccion.profile
             else "importada, sin examen aquí" if examen.get("importada") else "")
    return {"id": str(leccion.id), "veredicto": leccion.veredicto,
            "texto": leccion.texto, "frase": frase(leccion.veredicto, leccion.texto),
            "quien": quien,
            "cuando": leccion.created_at.isoformat() if leccion.created_at else None,
            "examen": ({"total": int(examen.get("total") or 0),
                        "aciertos": int(examen.get("aciertos") or 0)}
                       if examen.get("total") else None)}


def de_la_orden(orden) -> dict:
    """Las vigentes de todas las fotos de la plantilla de una orden, por
    requisito. UNA consulta, y solo cuando alguien abre el entrenamiento: la
    revision de cada orden no las lee (CLAUDE.md §3.4)."""
    tipo = getattr(orden.tipo_trabajo_version, "work_type_id", None)
    if not tipo:
        return {}
    salida: dict = {}
    for leccion in (LeccionDeFoto.objects
                    .filter(org_id=orden.org_id, work_type_id=tipo, activa=True)
                    .select_related("profile__user").order_by("created_at")):
        salida.setdefault(leccion.requisito_id, []).append(como_se_dice(leccion))
    return salida


# =============================================================================
#  SI SE PUEDE ENSENAR
# =============================================================================
#: UNA LECCION ES UNA REGLA GENERAL, NO EL DATO DE UN CLIENTE (05/12/2026,
#: revision de privacidad). Nace mirando la foto de UNA casa y despues viaja
#: con las fotos de TODAS, y aparece en el entrenamiento de cualquier orden de
#: ese tipo. Lo que se puede reconocer por su forma se rechaza al probar y al
#: guardar. Se RECHAZA y no se tapa: lo que la persona ve tiene que ser lo que
#: Dexter lee. Un nombre o una direccion en prosa no se reconocen asi: eso lo
#: avisa la pantalla, y no es garantia de codigo.
_PARECE_DATO = (
    re.compile(r"\d(?:[ .\-]?\d){6,}"),                       # telefono, cedula, cuenta
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),                  # correo
    re.compile(r"(?:https?://|www\.)\S+", re.I),              # enlace
    re.compile(r"#\s*\d+\s*[-–]\s*\d+"),                      # «# 12-34»: direccion
    re.compile(r"-?\d{1,3}[.,]\d{4,}\s*[,;]\s*-?\d{1,3}[.,]\d{4,}"),  # coordenadas
)


def trae_un_dato_personal(texto) -> bool:
    """Si el texto trae algo con forma de telefono, documento, correo, enlace,
    direccion con numeral o coordenadas."""
    return any(patron.search(str(texto or "")) for patron in _PARECE_DATO)


class NoSePuedeEnsenar(Exception):
    """Por que esta leccion no se puede probar ni guardar."""

    def __init__(self, codigo: str, detalle: str, estado: int = 409):
        super().__init__(detalle)
        self.codigo, self.detalle, self.estado = codigo, detalle, estado


def puede_ensenarse(evidencia, veredicto: str, texto: str) -> list:
    """Las puertas de una leccion, las MISMAS al probar y al guardar. Devuelve
    las vigentes de esa foto; `NoSePuedeEnsenar` si no pasa."""
    from campo import correccion_de_foto as CF
    from campo.models import AnalisisDeEvidencia

    if veredicto not in (BIEN, MAL):
        raise NoSePuedeEnsenar("VEREDICTO", "El veredicto es «bien» o «mal».", 400)
    if len(cuerpo(veredicto, texto)) < MIN_LECCION:
        raise NoSePuedeEnsenar(
            "LECCION_CORTA", "Escribe la razón en una frase: es lo que Dexter va a leer.", 400)
    if trae_un_dato_personal(texto):
        raise NoSePuedeEnsenar(
            "DATO_PERSONAL",
            "Una lección vale para las fotos de todos los clientes: no pongas teléfonos, "
            "cédulas, correos, enlaces ni direcciones. Escribe la regla en general.", 400)
    #  UN DOCUMENTO PRIVADO (cedula, recibo) NO SE MIRA, asi que tampoco se
    #  ensena con el. `_preparar` ya lo frena antes de leer la imagen; aca es
    #  para decirlo con su nombre, y antes que nada.
    from campo.inspeccion_visual import es_documento_privado
    if es_documento_privado(evidencia):
        raise NoSePuedeEnsenar(
            "PRIVADA", "Esta foto es un documento privado: Dexter no la mira.")
    if not _tipo_de(evidencia):
        raise NoSePuedeEnsenar(
            "SIN_TIPO", "Esta orden no tiene un tipo de trabajo: no hay a qué foto de "
                        "la plantilla enseñarle.")

    filas = list(AnalisisDeEvidencia.objects.filter(evidencia=evidencia)
                 .order_by("created_at"))
    del_evaluador, correccion = CF.separar(filas)
    if CF.la_marco(del_evaluador) is None:
        raise NoSePuedeEnsenar("SIN_MIRAR", "Dexter todavía no miró esta foto.")
    #  LA FOTO TIENE QUE ESTAR CORREGIDA, Y ASI: es la primera pregunta del
    #  examen, y sin la marca de una persona no hay respuesta contra que medir.
    marcado = None if correccion is None else (MAL if correccion.pide_atencion else BIEN)
    if marcado != veredicto:
        raise NoSePuedeEnsenar(
            "SIN_CORRECCION", "Primero marca la foto «Está bien» o «Está mal».")
    #  UNA IMAGEN DE CATALOGO NO SE ENSENA A DEJAR PASAR (05/12/2026).
    if veredicto == BIEN and CF.por_que_dudo(del_evaluador) == CF.CATALOGO:
        raise NoSePuedeEnsenar(
            "CATALOGO", "Esto no se le enseña: Dexter dudó porque parece una imagen de "
                        "internet o de catálogo, y detectar eso es lo que frena las fotos "
                        "descargadas.")

    actuales = de_la_foto(evidencia)
    if frase(veredicto, texto) in {frase(l.veredicto, l.texto) for l in actuales}:
        raise NoSePuedeEnsenar("YA_ESTA", "Dexter ya tiene esa lección para esta foto.")
    if len(actuales) >= MAX_VIGENTES:
        raise NoSePuedeEnsenar(
            "TOPE", f"Esta foto ya tiene {MAX_VIGENTES} lecciones. Quita una antes de "
                    "enseñarle otra: muchas juntas se pisan entre sí.")
    return actuales


# =============================================================================
#  EL EXAMEN
# =============================================================================
@dataclass
class Pregunta:
    """Una foto de la que se sabe que tiene que decir el evaluador."""
    evidencia: object
    #: True = el evaluador tiene que dudar de ella.
    espera_duda: bool
    #: Si el evaluador acerto cuando la miro (lo que esta guardado).
    antes: bool
    #: Lo que ademas tiene que SEGUIR diciendo: `catalogo` o
    #: `no_es_lo_pedido`. «Dudar» no alcanza: una imagen de catalogo se
    #: devuelve sola, y una que solo «pide una mirada» no (auditoria del
    #: 05/12/2026: con la leccion el evaluador podia pasar de `CATALOGO: si`
    #: a `ATENCION: si`, y el examen lo contaba como acierto).
    debe_seguir: str | None = None


#: La linea con que el evaluador dice si duda. Sin ella no se sabe que
#: decidio: ver `_dijo`.
_LINEA_ATENCION = re.compile(r"atencion\s*:\s*(?:si|sí|no)\b", re.IGNORECASE)
#: Como reconocer en la base un analisis que marco una imagen de catalogo.
_ES_CATALOGO = r"cat[aá]logo:\s*s[ií]"


def _dijo(texto) -> bool | None:
    """Si el evaluador duda, PARA EL EXAMEN. `None` si no escribio su linea
    `ATENCION`.

    MAS ESTRICTO QUE PRODUCCION, A PROPOSITO (auditoria del 05/12/2026). Al
    guardar un analisis, un texto sin la marca cae a unas palabras de
    respaldo y casi siempre da «no duda» (`tasks._pide_atencion`). Eso sirve
    para no frenar un trabajo; en un examen haria que una respuesta cortada,
    o un «no puedo analizar esta imagen», contara A FAVOR de toda leccion que
    enseña a no dudar. Lo que no trae la marca no se sabe, y lo que no se sabe
    no cuenta a favor.
    """
    from campo.correccion_de_foto import dudaria

    if not _LINEA_ATENCION.search(str(texto or "")):
        return None
    return dudaria(texto)


def preguntas_del_examen(evidencia) -> list[Pregunta]:
    """Las otras fotos de ESTE tipo (misma plantilla, mismo requisito) de las
    que se sabe la respuesta. Dos clases:

    1. LAS QUE UNA PERSONA CORRIGIO, de la mas reciente a la mas vieja, hasta
       `MAX_EXAMEN`. Vale la ULTIMA correccion de cada foto, como en
       `correccion_de_foto.como_va`. Si la persona dijo «esta mal» y el
       evaluador la habia señalado como imagen de catalogo o como «no es lo
       que se pidio», tiene que seguir diciendo ESO (`debe_seguir`).
    2. LAS DE GUARDIA: imagenes de catalogo de este tipo, hasta
       `MAX_GUARDIAS`, las haya corregido alguien o no. Con la leccion puesta
       el evaluador tiene que seguir viendo que son de catalogo.

    POR QUE LAS DE GUARDIA (auditoria del 05/12/2026). La puerta de
    `puede_ensenarse` solo mira la foto con la que se enseña: con OTRA foto
    del mismo tipo se podia enseñar «que tenga fondo blanco no es motivo para
    dudar», y nada lo frenaba mas que una frase en el pie. Detectar una imagen
    de producto es lo que para una foto bajada de internet, y eso se comprueba
    en codigo (PRD 7.4), contra las que el evaluador ya habia detectado.

    Quedan fuera la foto que se esta enseñando (se mira aparte, y primero) y
    las que el evaluador no miro.
    """
    from django.db.models import Q

    from campo import correccion_de_foto as CF
    from campo.analisis_de_evidencia import AnalisisDeEvidencia, la_que_vale
    from campo.models import EvidenciaTrabajo

    tipo = _tipo_de(evidencia)
    if not tipo:
        return []
    de_este_tipo = Q(
        evidencia__requisito_id=evidencia.requisito_id,
        evidencia__estado_archivo=EvidenciaTrabajo.RECIBIDO,
        evidencia__orden_trabajo__tipo_trabajo_version__work_type_id=tipo)
    ultima = {}
    for c in (AnalisisDeEvidencia.objects
              .filter(de_este_tipo, org_id=evidencia.org_id,
                      origen=AnalisisDeEvidencia.PERSONA)
              .exclude(evidencia_id=evidencia.id)
              .select_related("evidencia__org",
                              "evidencia__orden_trabajo__tipo_trabajo_version")
              .order_by("created_at")):
        ultima[c.evidencia_id] = c

    #  CANDIDATAS A GUARDIA que nadie corrigio: las ultimas que el evaluador
    #  marco como de catalogo. Se confirma abajo con la lectura que vale.
    sin_corregir = []
    for evidencia_id in (AnalisisDeEvidencia.objects
                         .filter(de_este_tipo, org_id=evidencia.org_id,
                                 texto__iregex=_ES_CATALOGO)
                         .exclude(origen=AnalisisDeEvidencia.PERSONA)
                         .exclude(evidencia_id=evidencia.id)
                         .order_by("-created_at")
                         .values_list("evidencia_id", flat=True)[:40]):
        if evidencia_id not in ultima and evidencia_id not in sin_corregir:
            sin_corregir.append(evidencia_id)
    sin_corregir = sin_corregir[:MAX_GUARDIAS * 3]
    if not ultima and not sin_corregir:
        return []

    del_evaluador: dict = {}
    for a in (AnalisisDeEvidencia.objects
              .filter(org_id=evidencia.org_id,
                      evidencia_id__in=list(ultima) + sin_corregir)
              .exclude(origen=AnalisisDeEvidencia.PERSONA).order_by("created_at")):
        del_evaluador.setdefault(a.evidencia_id, []).append(a)

    preguntas, guardias = [], []
    for evidencia_id, c in sorted(ultima.items(), key=lambda par: par[1].created_at,
                                  reverse=True):
        ia = la_que_vale(del_evaluador.get(evidencia_id, []))
        dijo = CF.la_marco(ia)
        if dijo is None:
            continue
        espera = bool(c.pide_atencion)
        por_que = CF.por_que_dudo(ia)
        if por_que == CF.CATALOGO and not espera:
            #  «Esta bien» sobre una imagen de catalogo vale para ESA foto
            #  (PRD 8.68): no es algo que el evaluador tenga que aprender. Lo
            #  que tiene que seguir haciendo es detectarla.
            guardias.append(Pregunta(c.evidencia, True, True, CF.CATALOGO))
            continue
        if len(preguntas) < MAX_EXAMEN:
            fuerte = por_que if espera and por_que in (CF.CATALOGO,
                                                       CF.NO_ES_LO_PEDIDO) else None
            preguntas.append(Pregunta(c.evidencia, espera, dijo == espera, fuerte))

    if sin_corregir and len(guardias) < MAX_GUARDIAS:
        fotos = {e.id: e for e in (
            EvidenciaTrabajo.objects
            .filter(org_id=evidencia.org_id, id__in=sin_corregir)
            .select_related("org", "orden_trabajo__tipo_trabajo_version"))}
        for evidencia_id in sin_corregir:
            if len(guardias) >= MAX_GUARDIAS:
                break
            foto = fotos.get(evidencia_id)
            ia = la_que_vale(del_evaluador.get(evidencia_id, []))
            if foto is not None and CF.por_que_dudo(ia) == CF.CATALOGO:
                guardias.append(Pregunta(foto, True, True, CF.CATALOGO))
    return preguntas + guardias[:MAX_GUARDIAS]


def _en_paralelo(trabajos: dict, hasta: float) -> dict:
    """`{clave: pedido}` -> `{clave: lo que dijo el motor}`. Lo que no volvio
    antes de `hasta` (reloj monotono) no esta en la salida; y si ya no queda
    tiempo, no se manda nada.

    SOLO LA ESPERA DEL MOTOR VA EN OTRO HILO. `_preguntar` no toca la base ni
    el disco, y eso es lo que lo hace seguro: un hilo nuevo abre su propia
    conexion, sin el contexto de la peticion. Todo lo que lee se hizo antes,
    en `_preparar`.
    """
    from campo import inspeccion_visual as IV

    salida: dict = {}
    if not trabajos:
        return salida
    if hasta - time.monotonic() < MINIMO_PARA_MIRAR:
        logger.warning("examen de fotos: sin tiempo para %s miradas", len(trabajos))
        return salida

    def _una(pedido):
        #  CADA MIRADA mira el reloj antes de salir, no solo la tanda: van de
        #  a `EN_PARALELO`, y la que le toca a 2 s del plazo se cobraria y se
        #  descartaria.
        queda = hasta - time.monotonic()
        if queda < MINIMO_PARA_MIRAR:
            return None
        #  Y ESPERA HASTA EL PLAZO DEL EXAMEN, no los 45 s de una mirada de
        #  produccion: ver `ESPERA_DE_ESTA_FOTO`.
        return IV._preguntar(pedido, espera=queda)

    hilos = ThreadPoolExecutor(max_workers=EN_PARALELO)
    futuros = {hilos.submit(_una, pedido): clave
               for clave, pedido in trabajos.items()}
    try:
        for futuro in as_completed(futuros, timeout=max(0.0, hasta - time.monotonic())):
            try:
                resultado = futuro.result()
                if resultado is not None:
                    salida[futuros[futuro]] = resultado
            except Exception as e:                               # noqa: BLE001
                logger.warning("examen de fotos: una mirada fallo (%s)",
                               type(e).__name__)
    except PlazoVencido:
        logger.warning("examen de fotos: se vencio el plazo con %s de %s miradas",
                       len(salida), len(trabajos))
    finally:
        hilos.shutdown(wait=False, cancel_futures=True)
    return salida


def _ficha(pregunta: Pregunta) -> dict:
    """Una foto del examen, para nombrarla en la pantalla. `esperado`: lo que
    el evaluador tenia que decir de ella."""
    from campo import correccion_de_foto as CF

    esperado = {CF.CATALOGO: "catalogo", CF.NO_ES_LO_PEDIDO: "otra_cosa"}.get(
        pregunta.debe_seguir or "", MAL if pregunta.espera_duda else BIEN)
    return {"evidencia_id": str(pregunta.evidencia.id),
            "orden": pregunta.evidencia.orden_trabajo.numero,
            "esperado": esperado}


def examinar(evidencia, veredicto: str, texto: str, actuales: list) -> dict:
    """Prueba una leccion ANTES de guardarla. No escribe nada.

    1. ESTA FOTO, sola y primero: con la leccion, el evaluador tiene que
       decir lo que dijo la persona. Si no, no hay nada mas que mirar --ni
       que pagar--.
       Y TIENE QUE DECIRLO DOS VECES (`confirmada`). Medido el 05/12/2026 con
       el modelo real: la misma leccion sobre la misma foto no lo convencio
       en una mirada y si en la siguiente. Una leccion que pasa por suerte
       queda «aprendida» y el error vuelve --lo que el usuario ya habia
       vivido: «ya lo probe y guarde y nada, sigue dudando»--. La segunda
       mirada sale junto con el examen: no suma espera.
    2. EL EXAMEN: las fotos de `preguntas_del_examen`, con las lecciones
       vigentes mas la nueva. Primera pasada: una mirada de cada una.
    3. LA SEGUNDA PASADA, solo para las que fallaron:
       · si el evaluador la acertaba (lo guardado), se vuelve a mirar. UNA
         FOTO «SE DAÑO» SOLO SI FALLA DOS VECES: el modelo varia de una mirada
         a otra con la misma foto, y si la segunda acierta queda «en el
         limite». Si la segunda no vuelve, no se sabe.
       · si NO la acertaba pero ya hay lecciones guardadas, pudo haberla
         arreglado una de ellas: se mira tambien SIN la nueva. Si asi acierta,
         la que la rompe es la nueva.
       · si no la acertaba y no hay lecciones, «ya fallaba»: no es culpa de
         esta.
       Antes (hasta la auditoria del 05/12/2026) el «sin la nueva» se miraba
       para TODAS: el doble de llamadas, y una sola mirada con ruido decidia
       si un daño real era «ya fallaba».
       Y LA QUE NO VOLVIO SE MIRA UNA VEZ MAS, si queda tiempo. Medido ese
       dia con el modelo real: de 4 miradas de un examen, una se quedo sin
       respuesta del motor (45 s), y sin esto habia que repetir --y pagar--
       el examen entero. Vale para una foto del examen y para la confirmacion
       de la foto que se enseña.

    `se_puede_guardar`: esta foto acierta las dos veces, ninguna se daño y
    todas se pudieron mirar. LO QUE NO SE PUDO MIRAR NO CUENTA A FAVOR --una
    respuesta sin su marca (`_dijo`), un archivo que no se pudo leer, una
    mirada que no volvio a tiempo--: no se sabe.
    """
    from campo import correccion_de_foto as CF
    from campo import inspeccion_visual as IV

    de_antes = _pares(actuales)
    candidatas = de_antes + [(veredicto, texto)]
    espera = veredicto == MAL

    #  Lo mismo que `IV.analizar`, guardando el pedido para la confirmacion.
    de_esta, no = IV._preparar(evidencia, lecciones=candidatas)
    r = no if de_esta is None else IV._preguntar(de_esta, espera=ESPERA_DE_ESTA_FOTO)
    dijo = _dijo(r.get("texto") or "")
    esta = {"dudaria": dijo, "acierta": None if dijo is None else dijo == espera,
            "confirmada": None,
            "texto": r.get("texto") or "", "motivo": r.get("motivo") or ""}
    if esta["acierta"] is not True:
        return {"esta_foto": esta, "examen": None, "se_puede_guardar": False}

    def _acierta(resultado, pregunta):
        visto = (resultado or {}).get("texto") or ""
        d = _dijo(visto)
        if d is None:
            return None
        if pregunta.debe_seguir:
            return CF.por_que_del_texto(visto) == pregunta.debe_seguir
        return d == pregunta.espera_duda

    ESTA_OTRA_VEZ = ("esta", "otra")
    preguntas, pedidos, trabajos = [], {}, {ESTA_OTRA_VEZ: de_esta}
    for p in preguntas_del_examen(evidencia):
        #  `habilitado=True`: lo acaba de contestar el motor para esta empresa.
        pedido, por_que_no = IV._preparar(p.evidencia, lecciones=candidatas,
                                          habilitado=True)
        if pedido is None and (por_que_no or {}).get("motivo") == IV.MOTIVO_DOCUMENTO:
            #  UN DOCUMENTO PRIVADO no se le muestra al evaluador: no es una
            #  pregunta. (La marca es de la version de la plantilla de SU
            #  orden.) Es lo unico que se saltea sin contar.
            continue
        #  CUALQUIER OTRA que no se pudo preparar --el archivo no se leyo--
        #  SIGUE SIENDO UNA PREGUNTA, sin respuesta: se cuenta como no mirada
        #  (auditoria del 05/12/2026: desaparecia, y el examen salia mas corto
        #  y aprobado).
        preguntas.append(p)
        if pedido is not None:
            clave = str(p.evidencia.id)
            pedidos[clave] = pedido
            trabajos[("ahora", clave)] = pedido
    hasta = time.monotonic() + PLAZO_DEL_EXAMEN
    vistos = _en_paralelo(trabajos, hasta)

    otra = _dijo((vistos.get(ESTA_OTRA_VEZ) or {}).get("texto") or "")
    esta["confirmada"] = None if otra is None else otra == espera

    ahora = {}
    for p in preguntas:
        clave = str(p.evidencia.id)
        ahora[clave] = _acierta(vistos.get(("ahora", clave)), p)

    segundas = {}
    if esta["confirmada"] is None:
        segundas[ESTA_OTRA_VEZ] = de_esta                # no volvio: una vez mas
    for p in preguntas:
        clave = str(p.evidencia.id)
        if ahora[clave] is None and clave in pedidos:
            segundas[("otra", clave)] = pedidos[clave]   # no volvio: una vez mas
            continue
        if ahora[clave] is not False:
            continue
        if p.antes or de_antes:
            segundas[("otra", clave)] = pedidos[clave]
        if not p.antes and de_antes:
            segundas[("antes", clave)] = dict(
                pedidos[clave], pie=IV.pie_para_el_modelo(p.evidencia, lecciones=de_antes))
    de_nuevo = _en_paralelo(segundas, hasta)

    if esta["confirmada"] is None:
        otra = _dijo((de_nuevo.get(ESTA_OTRA_VEZ) or {}).get("texto") or "")
        esta["confirmada"] = None if otra is None else otra == espera

    se_danaron, ya_fallaban, en_el_limite, no_miradas = [], [], [], []
    aciertos = acertaba = 0
    for p in preguntas:
        clave = str(p.evidencia.id)
        resultado, era_buena = ahora[clave], p.antes
        if resultado is None and _acierta(de_nuevo.get(("otra", clave)), p) is True:
            #  LA PRIMERA MIRADA NO VOLVIO Y LA SEGUNDA SI, Y ACIERTA: cuenta.
            #  Si la segunda falla, sigue sin saberse: para decir «se daño»
            #  hacen falta dos miradas que fallen, y solo hubo una.
            resultado = True
        if resultado is False and not era_buena and de_antes:
            sin_la_nueva = _acierta(de_nuevo.get(("antes", clave)), p)
            if sin_la_nueva is None:
                resultado = None
            else:
                era_buena = sin_la_nueva
        if resultado is False and era_buena:
            otra_vez = _acierta(de_nuevo.get(("otra", clave)), p)
            if otra_vez is True:
                resultado = True
                en_el_limite.append(_ficha(p))
            elif otra_vez is None:
                #  No se pudo mirar la segunda vez: no se sabe si se daño. No
                #  se la acusa de rota, y tampoco cuenta a favor.
                resultado = None
        acertaba += 1 if era_buena else 0
        if resultado is True:
            aciertos += 1
        elif resultado is None:
            no_miradas.append(_ficha(p))
        elif era_buena:
            se_danaron.append(_ficha(p))
        else:
            ya_fallaban.append(_ficha(p))
    examen = {"total": len(preguntas), "aciertos": aciertos, "antes": acertaba,
              "sin_mirar": len(no_miradas), "no_miradas": no_miradas,
              "se_danaron": se_danaron, "ya_fallaban": ya_fallaban,
              "en_el_limite": en_el_limite,
              "de_guardia": sum(1 for p in preguntas if p.debe_seguir == CF.CATALOGO)}
    return {"esta_foto": esta, "examen": examen,
            "se_puede_guardar": (esta["confirmada"] is True and not se_danaron
                                 and not no_miradas)}


# =============================================================================
#  EL PASE: SIN EXAMEN APROBADO NO SE GUARDA
# =============================================================================
def firmar(evidencia, profile, veredicto: str, texto: str, actuales: list,
           examen: dict) -> str:
    """El pase que deja guardar ESTA leccion: a esta foto, por esta persona,
    sobre estas lecciones vigentes, y por `VIDA_DEL_PASE`.

    La pantalla no decide si el examen paso: el navegador solo devuelve lo
    que el servidor firmo. Va firmado, no cifrado; no lleva nada que quien lo
    recibe no haya visto ya.
    """
    return signing.dumps(
        {"e": str(evidencia.id), "p": str(profile.id), "v": veredicto, "t": texto,
         "l": sorted(str(l.id) for l in actuales),
         "x": {"total": int(examen.get("total") or 0),
               "aciertos": int(examen.get("aciertos") or 0),
               "antes": int(examen.get("antes") or 0)}},
        salt=SAL, compress=True)


def leer_pase(pase: str) -> dict:
    """Lo que dice un pase valido. `NoSePuedeEnsenar` si esta vencido o no es
    uno que haya firmado este servidor."""
    try:
        datos = signing.loads(str(pase or ""), salt=SAL, max_age=VIDA_DEL_PASE)
    except signing.SignatureExpired:
        raise NoSePuedeEnsenar(
            "PASE_VENCIDO", "Pasó mucho tiempo desde la prueba: vuelve a probar la lección.")
    except signing.BadSignature:
        raise NoSePuedeEnsenar("PASE_INVALIDO", "Primero prueba la lección.", 400)
    if not isinstance(datos, dict) or not all(k in datos for k in ("e", "p", "v", "t", "l")):
        raise NoSePuedeEnsenar("PASE_INVALIDO", "Primero prueba la lección.", 400)
    return datos
