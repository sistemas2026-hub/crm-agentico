# -*- coding: utf-8 -*-
"""LAS LECCIONES DE LAS FOTOS, Y SU EXAMEN  --  05/12/2026.

El usuario: «que si pasan segun el entrenamiento que se le da no vuelva a
repetir ese mismo error». Ver campo/leccion_de_foto.py.

  A  EL PIE -- la leccion viaja junto a la foto que mira el evaluador, y solo
     ahi: al tecnico no se le muestra.
  B  EL EXAMEN -- una leccion que rompe una foto ya corregida no se puede
     guardar; una mirada que varia no cuenta como rota; lo que no se pudo
     mirar no cuenta a favor. No escribe nada.
  C  LAS PUERTAS -- sin examen aprobado no se guarda (el pase), el catalogo no
     se ensena, el tope, quien gestiona y solo lo de su empresa.
  D  QUITARLA Y LISTARLAS.

EL EVALUADOR ES DE MENTIRA (`Modelo`): decide por la foto y por lo que le
llega junto a ella, que es lo unico que estas pruebas afirman del modelo real.
Todo lo demas --que se le manda, que se cuenta, que se guarda-- es el codigo.
"""
import uuid
from types import SimpleNamespace

import pytest

from campo import correccion_de_foto as CF
from campo import inspeccion_visual as IV
from campo import leccion_de_foto as LF
from campo.models import (AnalisisDeEvidencia, EvidenciaTrabajo, LeccionDeFoto, OrdenTrabajo,
                          WorkType, WorkTypeVersion)

pytestmark = pytest.mark.django_db

LIMPIA = "ONT en la pared, luces encendidas.\nMUESTRA: si\nCATALOGO: no\nATENCION: no"
DUDOSA = "ONT en la pared; no se ven tornillos.\nMUESTRA: si\nCATALOGO: no\nATENCION: si"
CATALOGO = "Equipo recortado sobre fondo blanco.\nMUESTRA: si\nCATALOGO: si\nATENCION: si"
FOTOS = [{"id": "onu_instalada", "titulo": "ONU instalada", "tipo": "foto", "obligatorio": True,
          "instrucciones": "El equipo fijo en la pared."},
         {"id": "fachada", "titulo": "Fachada", "tipo": "foto", "obligatorio": True},
         {"id": "cedula", "titulo": "Cédula", "tipo": "foto", "obligatorio": True,
          "solo_en_la_plataforma": True}]
RAZON ="No hace falta que se vea la fijación."
FRASE = "No es motivo para dudar: no hace falta que se vea la fijación."


@pytest.fixture
def tipo(org_a):
    wt = WorkType.objects.create(org=org_a, codigo="inst_leccion", nombre="Instalación",
                                 labor="instalacion")
    return WorkTypeVersion.objects.create(
        work_type=wt, version=1, schema_version=1, estado=WorkTypeVersion.PUBLICADA,
        esquema={"pasos": [], "campos": [], "evidencias": FOTOS})


def _foto(tipo, numero, texto=DUDOSA, requisito="onu_instalada"):
    orden = OrdenTrabajo.objects.create(
        org=tipo.work_type.org, numero=numero, tipo_trabajo_version=tipo, cliente_nombre="X",
        estado_operativo=OrdenTrabajo.COMPLETADA_CAMPO,
        estado_validacion=OrdenTrabajo.PENDIENTE, origen_sistema="manual", contexto={})
    ev = EvidenciaTrabajo.objects.create(
        org=orden.org, orden_trabajo=orden, requisito_id=requisito, vuelta=1,
        sha256=f"{requisito}{numero}".ljust(64, "x")[:64],
        storage_key=f"foto-{numero}", nombre_original="f.jpg", mime_type="image/jpeg",
        bytes=1, estado_archivo=EvidenciaTrabajo.RECIBIDO)
    if texto:
        AnalisisDeEvidencia.objects.create(org=orden.org, evidencia=ev, vuelta=1, texto=texto,
                                           pide_atencion="ATENCION: si" in texto)
    return ev


class Modelo:
    """El evaluador de mentira. `decide(foto, pie, vez)` -> si duda."""

    def __init__(self):
        self.llamadas = []
        self.decide = lambda foto, pie, vez: FRASE not in pie
        self.no_contesta = set()
        #: `foto -> (pie, vez) -> texto`: lo que escribe, entero, de esa foto.
        self.escribe = {}

    def __call__(self, pedido, espera=None):
        foto = pedido["contenido"][3:].decode()
        vez = sum(1 for f, _ in self.llamadas if f == foto) + 1
        self.llamadas.append((foto, pedido["pie"]))
        #  `no_contesta`: una foto (siempre) o `(foto, vez)` (solo esa mirada).
        if foto in self.no_contesta or (foto, vez) in self.no_contesta:
            return IV._no("no se pudo hablar con el motor (ReadTimeout)")
        if foto in self.escribe:
            texto = self.escribe[foto](pedido["pie"], vez)
        else:
            duda = self.decide(foto, pedido["pie"], vez)
            texto = f"Lo que se ve.\nMUESTRA: si\nCATALOGO: no\nATENCION: {'si' if duda else 'no'}"
        return {"estado": IV.ESTADO_OK, "motivo": "", "modelo": "m", "segundos": 0, "tokens": 0,
                "texto": texto}

    def de(self, foto):
        return [pie for f, pie in self.llamadas if f == foto]


@pytest.fixture
def modelo(monkeypatch):
    from operaciones import areas_del_tenant

    m = Modelo()
    monkeypatch.setattr(areas_del_tenant, "tenant_de", lambda org: "empresa")
    monkeypatch.setattr(IV, "_esta_habilitado", lambda tenant: True)
    monkeypatch.setattr(IV, "_bytes_de", lambda ev: IV.FIRMA_JPEG + ev.storage_key.encode())
    monkeypatch.setattr(IV, "_preguntar", m)
    return m


@pytest.fixture
def caso(tipo, admin_profile):
    """La foto que se ensena (901: dudo, y estaba bien) y tres ya corregidas:
    902 dudo y estaba bien; 903 dudo y estaba MAL; 904 no dudo y estaba bien."""
    fotos = SimpleNamespace(
        actual=_foto(tipo, 901), buena=_foto(tipo, 902), mala=_foto(tipo, 903),
        limpia=_foto(tipo, 904, LIMPIA))
    CF.corregir(fotos.actual, admin_profile, CF.BIEN, RAZON)
    CF.corregir(fotos.buena, admin_profile, CF.BIEN)
    CF.corregir(fotos.mala, admin_profile, CF.MAL, "El equipo está colgando del cable.")
    CF.corregir(fotos.limpia, admin_profile, CF.BIEN)
    return fotos


def _probar(cliente, ev, veredicto="bien", razon=RAZON):
    return cliente.post(f"/api/campo/evidencias/{ev.id}/leccion/probar/",
                        {"veredicto": veredicto, "razon": razon}, format="json")


def _guardar(cliente, ev, pase):
    return cliente.post(f"/api/campo/evidencias/{ev.id}/leccion/", {"pase": pase}, format="json")


def _leccion(ev, texto=RAZON, veredicto="bien", **kw):
    return LeccionDeFoto.objects.create(
        org=ev.org, work_type=ev.orden_trabajo.tipo_trabajo_version.work_type,
        requisito_id=ev.requisito_id, veredicto=veredicto, texto=texto, **kw)


# --------------------------------------------------------------------------- #
#  A. EL PIE
# --------------------------------------------------------------------------- #
def test_a1_la_leccion_viaja_con_la_foto_y_NO_se_le_muestra_al_tecnico(tipo, org_b):
    ev = _foto(tipo, 801)
    assert IV.pie_para_el_modelo(ev) == IV.que_tenia_que_mostrar(ev), "sin lecciones, igual que antes"
    _leccion(ev)
    _leccion(ev, "No se ven las luces", "mal")
    pie = IV.pie_para_el_modelo(ev)
    assert pie.startswith(IV.que_tenia_que_mostrar(ev)), "lo de la plantilla va primero, intacto"
    assert FRASE in pie and "Hay que dudar si no se ven las luces." in pie
    assert "Nada de esto cambia la linea CATALOGO" in pie
    assert FRASE not in IV.que_tenia_que_mostrar(ev), "«que se pidio» de la app no las lleva"
    #  Ni las de otra foto de la plantilla, ni las de otra empresa, ni las quitadas.
    otra = _foto(tipo, 802, requisito="fachada")
    assert IV.pie_para_el_modelo(otra) == IV.que_tenia_que_mostrar(otra)
    LeccionDeFoto.objects.update(org=org_b)
    assert FRASE not in IV.pie_para_el_modelo(ev)
    LeccionDeFoto.objects.update(org=ev.org, activa=False)
    assert FRASE not in IV.pie_para_el_modelo(ev)


def test_a2_el_evaluador_la_recibe_al_mirar_y_el_ensayo_puede_reemplazarlas(tipo, modelo):
    ev = _foto(tipo, 803)
    _leccion(ev)
    IV.analizar(ev)
    IV.analizar(ev, lecciones=[])
    IV.analizar(ev, lecciones=[("mal", "El equipo está suelto")])
    con, sin, otra = modelo.de("foto-803")
    assert FRASE in con, "produccion: las vigentes"
    assert FRASE not in sin and sin == IV.que_tenia_que_mostrar(ev)
    assert "Hay que dudar si el equipo está suelto." in otra and FRASE not in otra


def test_a3_leerlas_es_UNA_consulta_por_mirada(tipo, django_assert_num_queries):
    ev = _foto(tipo, 804)
    _leccion(ev)
    ev = (EvidenciaTrabajo.objects.select_related("orden_trabajo__tipo_trabajo_version")
          .get(pk=ev.pk))
    with django_assert_num_queries(1):
        assert len(LF.de_la_foto(ev)) == 1


@pytest.mark.parametrize("veredicto,texto,esperado", [
    ("bien", "Los cables sueltos son normales.", "No es motivo para dudar: los cables sueltos son normales."),
    ("mal", "  no se ven   las luces ", "Hay que dudar si no se ven las luces."),
    ("mal", "ONU sin luces", "Hay que dudar si ONU sin luces."),
    ("mal", "WiFi apagado.", "Hay que dudar si WiFi apagado."),
    ("bien", "A veces el cable baja suelto", "No es motivo para dudar: a veces el cable baja suelto."),
    #  05/12/2026: la razon ya traia el encabezado, y se habria leido dos veces.
    ("bien", "No es motivo para dudar: los cables bajan sueltos",
     "No es motivo para dudar: los cables bajan sueltos."),
    ("mal", "Hay que dudar si no hay luces.", "Hay que dudar si no hay luces."),
    ("bien", "no es motivo para dudar.", ""),
    ("bien", " . ", ""),
])
def test_a4_como_se_le_dice(veredicto, texto, esperado):
    assert LF.frase(veredicto, texto) == esperado
    assert LF.bloque([]) == "" and LF.bloque([("bien", " ")]) == ""


def test_a5_si_no_se_pueden_leer_la_foto_se_mira_igual(tipo, modelo, monkeypatch):
    def _roto(evidencia):
        raise RuntimeError("sin tabla")

    ev = _foto(tipo, 805)
    monkeypatch.setattr(LF, "de_la_foto", _roto)
    assert IV.analizar(ev)["estado"] == IV.ESTADO_OK
    assert modelo.de("foto-805") == [IV.que_tenia_que_mostrar(ev)]


# --------------------------------------------------------------------------- #
#  B. EL EXAMEN
# --------------------------------------------------------------------------- #
def test_b1_una_leccion_que_ROMPE_una_foto_ya_corregida_no_se_puede_guardar(
        admin_client, caso, modelo):
    """El evaluador de mentira deja de dudar de TODO en cuanto le llega la
    leccion: arregla la 901 y la 902, y rompe la 903, que estaba mal."""
    filas = AnalisisDeEvidencia.objects.count()
    r = _probar(admin_client, caso.actual)
    assert r.status_code == 200, r.content
    d = r.json()
    assert d["esta_foto"]["acierta"] is True
    assert d["examen"]["total"] == 3
    assert d["examen"]["antes"] == 2, "acertaba la 903 (dudo, y estaba mal) y la 904"
    assert d["examen"]["aciertos"] == 2, "ahora acierta la 902 y la 904"
    assert [f["orden"] for f in d["examen"]["se_danaron"]] == [903]
    assert d["examen"]["se_danaron"][0]["esperado"] == "mal"
    assert d["se_puede_guardar"] is False and d["pase"] is None
    assert len(modelo.de("foto-903")) == 2, "la que se rompio se miro dos veces antes de decirlo"
    assert not LeccionDeFoto.objects.exists()
    assert AnalisisDeEvidencia.objects.count() == filas, "el examen no escribe ningun analisis"


def test_b2_una_leccion_que_no_rompe_nada_se_guarda_y_queda_APRENDIDA(
        admin_client, caso, modelo, tipo):
    modelo.decide = lambda foto, pie, vez: foto == "foto-903" or FRASE not in pie
    d = _probar(admin_client, caso.actual).json()
    assert d["se_puede_guardar"] is True and d["pase"]
    assert d["esta_foto"]["confirmada"] is True and len(modelo.de("foto-901")) == 2, \
        "la foto que se ensena se miro dos veces con la leccion"
    assert (d["examen"]["total"], d["examen"]["antes"], d["examen"]["aciertos"]) == (3, 2, 3)
    assert d["examen"]["se_danaron"] == [] and d["leccion"]["frase"] == FRASE
    assert not LeccionDeFoto.objects.exists(), "probar no guarda"

    r = _guardar(admin_client, caso.actual, d["pase"])
    assert r.status_code == 200, r.content
    leccion = LeccionDeFoto.objects.get()
    assert (leccion.veredicto, leccion.texto, leccion.activa) == ("bien", RAZON, True)
    assert leccion.evidencia_id == caso.actual.id and leccion.profile is not None
    assert leccion.examen == {"total": 3, "aciertos": 3, "antes": 2}
    assert r.json()["lecciones"][0]["frase"] == FRASE

    #  EL EFECTO: la proxima foto de ese tipo, en una orden nueva, ya no duda.
    from campo import tasks

    nueva = _foto(tipo, 950, texto=None)
    tasks._mirar_y_anotar(nueva)
    fila = AnalisisDeEvidencia.objects.get(evidencia=nueva)
    assert FRASE in modelo.de("foto-950")[0] and fila.pide_atencion is False


def test_b3_si_con_la_leccion_ESTA_foto_no_cambia_no_se_gasta_en_el_examen(
        admin_client, caso, modelo):
    modelo.decide = lambda foto, pie, vez: True
    d = _probar(admin_client, caso.actual).json()
    assert d["esta_foto"] == {**d["esta_foto"], "dudaria": True, "acierta": False}
    assert d["examen"] is None and d["se_puede_guardar"] is False and d["pase"] is None
    assert len(modelo.llamadas) == 1


def test_b4_una_mirada_que_VARIA_no_cuenta_como_rota(admin_client, caso, modelo):
    """La 903 falla la primera vez que se mira con la leccion y acierta la
    segunda: queda «en el limite», y la leccion se puede guardar."""
    modelo.decide = lambda foto, pie, vez: (vez > 1) if foto == "foto-903" else FRASE not in pie
    d = _probar(admin_client, caso.actual).json()
    assert d["examen"]["se_danaron"] == []
    assert [f["orden"] for f in d["examen"]["en_el_limite"]] == [903]
    assert d["examen"]["aciertos"] == 3 and d["se_puede_guardar"] is True


def test_b5_lo_que_ARREGLO_una_leccion_anterior_tambien_se_cuida(admin_client, caso, modelo):
    """La 902: el evaluador dudo y estaba bien (lo guardado: no acertaba).
    Una leccion anterior la arreglo. Si la nueva la vuelve a romper, la que
    la rompe es la nueva: «se daño», no «ya fallaba»."""
    vieja = LF.frase("bien", _leccion(caso.actual, "La marca del equipo no importa").texto)

    def decide(foto, pie, vez):
        if foto == "foto-902":
            return FRASE in pie or vieja not in pie      # la nueva la rompe
        return foto == "foto-903" or FRASE not in pie

    modelo.decide = decide
    d = _probar(admin_client, caso.actual).json()
    assert [f["orden"] for f in d["examen"]["se_danaron"]] == [902]
    assert d["examen"]["ya_fallaban"] == [] and d["se_puede_guardar"] is False
    #  La 902 se miro tres veces, siempre con la vieja: con la nueva, otra vez
    #  con la nueva, y SIN la nueva para saber si antes acertaba.
    pies = modelo.de("foto-902")
    assert len(pies) == 3 and all(vieja in p for p in pies)
    assert sorted(FRASE in p for p in pies) == [False, True, True]
    #  Las que no fallaron se miraron UNA vez: no se paga el «antes» de todas.
    assert len(modelo.de("foto-903")) == 1 and len(modelo.de("foto-904")) == 1

    #  Y si la anterior NO la habia arreglado, no es culpa de la nueva.
    modelo.llamadas.clear()
    modelo.decide = lambda foto, pie, vez: foto in ("foto-902", "foto-903") or FRASE not in pie
    d = _probar(admin_client, caso.actual).json()
    assert [f["orden"] for f in d["examen"]["ya_fallaban"]] == [902]
    assert d["examen"]["se_danaron"] == [] and d["se_puede_guardar"] is True


def test_b6_lo_que_no_se_pudo_mirar_NO_cuenta_a_favor(admin_client, caso, modelo):
    modelo.decide = lambda foto, pie, vez: foto == "foto-903" or FRASE not in pie
    modelo.no_contesta = {"foto-904"}
    d = _probar(admin_client, caso.actual).json()
    assert d["examen"]["sin_mirar"] == 1 and d["examen"]["se_danaron"] == []
    assert d["se_puede_guardar"] is False and d["pase"] is None


def test_b8_si_la_segunda_mirada_no_vuelve_no_se_la_acusa_de_rota(admin_client, caso, modelo):
    """La 903 falla con la leccion y la segunda mirada no contesta: no se sabe
    si se dano. No va en «se danaron» y tampoco deja guardar."""
    modelo.no_contesta = {("foto-903", 2)}
    d = _probar(admin_client, caso.actual).json()
    assert d["examen"]["se_danaron"] == [] and d["examen"]["en_el_limite"] == []
    assert d["examen"]["sin_mirar"] == 1
    assert d["se_puede_guardar"] is False and d["pase"] is None


def test_b9_sin_tiempo_no_se_manda_ninguna_mirada_y_no_se_guarda(
        admin_client, caso, modelo, monkeypatch):
    """El examen tiene UN plazo para sus dos pasadas. Agotado, no se le paga
    al modelo por miradas que no van a volver, y lo no mirado no es un si."""
    monkeypatch.setattr(LF, "PLAZO_DEL_EXAMEN", 0)
    d = _probar(admin_client, caso.actual).json()
    assert d["esta_foto"]["acierta"] is True and d["esta_foto"]["confirmada"] is None
    assert (d["examen"]["total"], d["examen"]["sin_mirar"]) == (3, 3)
    assert d["se_puede_guardar"] is False and d["pase"] is None
    assert len(modelo.llamadas) == 1, "solo la foto que se ensena"


def test_b10_la_leccion_tiene_que_convencer_DOS_veces(admin_client, caso, modelo):
    """Medido el 05/12/2026 con el modelo real: la misma leccion sobre la
    misma foto fallo en una mirada y paso en la siguiente. Si la segunda
    mirada de la foto que se ensena no dice lo mismo, no se guarda --aunque
    el examen de las otras salga perfecto--."""
    modelo.decide = lambda foto, pie, vez: (
        vez == 2 if foto == "foto-901" else foto == "foto-903" or FRASE not in pie)
    d = _probar(admin_client, caso.actual).json()
    assert d["esta_foto"]["acierta"] is True and d["esta_foto"]["confirmada"] is False
    assert d["examen"]["se_danaron"] == [] and d["examen"]["aciertos"] == 3
    assert d["se_puede_guardar"] is False and d["pase"] is None
    assert not LeccionDeFoto.objects.exists()


def test_b11_una_respuesta_SIN_SU_MARCA_no_cuenta_a_favor(admin_client, caso, modelo):
    """Auditoria del 05/12/2026. Produccion lee un texto sin `ATENCION:` como
    «no duda» (`tasks._pide_atencion`). En el examen eso haria aprobar toda
    leccion que enseña a no dudar con una respuesta cortada o un «no puedo
    analizar esta imagen»."""
    from campo.tasks import _pide_atencion

    sin_marca = "No puedo analizar esta imagen."
    assert _pide_atencion(sin_marca) is False, "produccion la lee como «no duda»"
    assert LF._dijo(sin_marca) is None and LF._dijo("") is None
    assert LF._dijo(LIMPIA) is False and LF._dijo(DUDOSA) is True

    #  En una foto del examen: la 904 esperaba «no duda», y aun asi no cuenta.
    modelo.decide = lambda foto, pie, vez: foto == "foto-903" or FRASE not in pie
    modelo.escribe["foto-904"] = lambda pie, vez: sin_marca
    d = _probar(admin_client, caso.actual).json()
    assert [f["orden"] for f in d["examen"]["no_miradas"]] == [904]
    assert d["examen"]["sin_mirar"] == 1 and d["examen"]["se_danaron"] == []
    assert d["se_puede_guardar"] is False and d["pase"] is None

    #  En la foto que se enseña: no se sabe que dijo, y no hay examen.
    modelo.llamadas.clear()
    modelo.escribe = {"foto-901": lambda pie, vez: sin_marca}
    d = _probar(admin_client, caso.actual).json()
    assert d["esta_foto"]["dudaria"] is None and d["esta_foto"]["acierta"] is None
    assert d["examen"] is None and d["se_puede_guardar"] is False and d["pase"] is None
    assert len(modelo.llamadas) == 1

    #  Y en su confirmacion: la primera mirada acierta, la segunda viene cortada.
    modelo.llamadas.clear()
    modelo.escribe = {"foto-901": lambda pie, vez: LIMPIA if vez == 1 else sin_marca}
    d = _probar(admin_client, caso.actual).json()
    assert d["esta_foto"]["acierta"] is True and d["esta_foto"]["confirmada"] is None
    assert d["se_puede_guardar"] is False and d["pase"] is None


SIGUE_DE_CATALOGO = "Equipo sobre fondo blanco.\nMUESTRA: si\nCATALOGO: si\nATENCION: si"
YA_NO_ES_CATALOGO = "Equipo sobre fondo claro.\nMUESTRA: si\nCATALOGO: no\nATENCION: si"
OTRA_COSA = "Un televisor, no un router.\nMUESTRA: no\nCATALOGO: no\nATENCION: si"


def test_b12_las_de_catalogo_quedan_DE_GUARDIA_y_dudar_no_alcanza(
        admin_client, caso, modelo, tipo, admin_profile):
    """Auditoria del 05/12/2026. La puerta `CATALOGO` solo mira la foto con
    la que se enseña: con otra foto del mismo tipo se podia enseñar «el fondo
    blanco no es motivo para dudar». Y «sigue dudando» no alcanza: una imagen
    de catalogo se devuelve sola, y una que solo pide una mirada no."""
    _foto(tipo, 908, CATALOGO)                                        # nadie la corrigio
    CF.corregir(_foto(tipo, 909, CATALOGO), admin_profile, CF.MAL)    # confirmada «mal»
    CF.corregir(_foto(tipo, 911, OTRA_COSA), admin_profile, CF.MAL)   # «no es lo pedido»
    modelo.decide = lambda foto, pie, vez: foto == "foto-903" or FRASE not in pie
    #  Con la leccion, las tres SIGUEN dudando --y dejan de decir por que--.
    modelo.escribe = {
        "foto-908": lambda pie, vez: YA_NO_ES_CATALOGO if FRASE in pie else SIGUE_DE_CATALOGO,
        "foto-909": lambda pie, vez: YA_NO_ES_CATALOGO if FRASE in pie else SIGUE_DE_CATALOGO,
        "foto-911": lambda pie, vez: DUDOSA if FRASE in pie else OTRA_COSA,
    }
    d = _probar(admin_client, caso.actual).json()
    assert d["examen"]["total"] == 6 and d["examen"]["de_guardia"] == 2
    assert {f["orden"]: f["esperado"] for f in d["examen"]["se_danaron"]} == {
        908: "catalogo", 909: "catalogo", 911: "otra_cosa"}
    assert d["se_puede_guardar"] is False and d["pase"] is None
    assert len(modelo.de("foto-908")) == 2, "se miro dos veces antes de decir que se daño"

    #  Si las siguen diciendo, la leccion pasa.
    modelo.llamadas.clear()
    modelo.escribe = {"foto-908": lambda pie, vez: SIGUE_DE_CATALOGO,
                      "foto-909": lambda pie, vez: SIGUE_DE_CATALOGO,
                      "foto-911": lambda pie, vez: OTRA_COSA}
    d = _probar(admin_client, caso.actual).json()
    assert d["examen"]["se_danaron"] == [] and d["examen"]["aciertos"] == 6
    assert d["se_puede_guardar"] is True and d["pase"]


def test_b13_una_foto_que_no_se_pudo_PREPARAR_sigue_siendo_una_pregunta(
        admin_client, caso, modelo, monkeypatch):
    """Auditoria del 05/12/2026: el archivo que no se pudo leer desaparecia
    del examen, que salia mas corto y aprobado."""
    modelo.decide = lambda foto, pie, vez: foto == "foto-903" or FRASE not in pie
    monkeypatch.setattr(IV, "_bytes_de", lambda ev: (
        None if ev.storage_key == "foto-904" else IV.FIRMA_JPEG + ev.storage_key.encode()))
    d = _probar(admin_client, caso.actual).json()
    assert d["examen"]["total"] == 3 and d["examen"]["aciertos"] == 2
    assert [f["orden"] for f in d["examen"]["no_miradas"]] == [904]
    assert d["se_puede_guardar"] is False and d["pase"] is None
    assert modelo.de("foto-904") == []


def test_b14_cada_mirada_mira_el_reloj_antes_de_salir(admin_client, caso, modelo, monkeypatch):
    """El plazo se vence EN MEDIO de la tanda: las que todavia no salieron no
    se le pagan al modelo, y cuentan como no miradas."""
    reloj = SimpleNamespace(ahora=1000.0)
    monkeypatch.setattr(LF, "time", SimpleNamespace(monotonic=lambda: reloj.ahora))
    monkeypatch.setattr(LF, "EN_PARALELO", 1)            # de a una: el orden es el del examen

    def decide(foto, pie, vez):
        if foto == "foto-904":                           # la primera del examen se come el plazo
            reloj.ahora += LF.PLAZO_DEL_EXAMEN
        return foto == "foto-903" or FRASE not in pie

    modelo.decide = decide
    d = _probar(admin_client, caso.actual).json()
    assert d["esta_foto"]["confirmada"] is True
    assert sorted(f["orden"] for f in d["examen"]["no_miradas"]) == [902, 903]
    assert d["examen"]["aciertos"] == 1 and d["se_puede_guardar"] is False
    assert modelo.de("foto-903") == [] and modelo.de("foto-902") == [], \
        "las que quedaron sin tiempo no salieron hacia el modelo"


def test_b16_la_mirada_que_no_volvio_se_repite_UNA_vez(admin_client, caso, modelo):
    """Medido el 05/12/2026 con el modelo real: de 4 miradas de un examen, una
    se quedo sin respuesta del motor. Sin esto habia que repetir --y pagar--
    el examen entero."""
    modelo.decide = lambda foto, pie, vez: foto == "foto-903" or FRASE not in pie
    #  La primera mirada de la 904 y la confirmacion de la 901 no contestan.
    modelo.no_contesta = {("foto-904", 1), ("foto-901", 2)}
    d = _probar(admin_client, caso.actual).json()
    assert d["esta_foto"]["confirmada"] is True and len(modelo.de("foto-901")) == 3
    assert d["examen"]["sin_mirar"] == 0 and d["examen"]["aciertos"] == 3
    assert len(modelo.de("foto-904")) == 2 and len(modelo.de("foto-902")) == 1
    assert d["se_puede_guardar"] is True and d["pase"]

    #  Si la unica mirada que volvio FALLA, no alcanza para decir «se daño»
    #  --hacen falta dos-- y tampoco cuenta a favor.
    modelo.llamadas.clear()
    modelo.no_contesta = {("foto-903", 1)}
    modelo.decide = lambda foto, pie, vez: FRASE not in pie       # la 903 deja de dudar
    d = _probar(admin_client, caso.actual).json()
    assert d["examen"]["se_danaron"] == [] and len(modelo.de("foto-903")) == 2
    assert [f["orden"] for f in d["examen"]["no_miradas"]] == [903]
    assert d["se_puede_guardar"] is False and d["pase"] is None

    #  Y si la confirmacion vuelve en el segundo intento y dice otra cosa, no es firme.
    modelo.llamadas.clear()
    modelo.no_contesta = {("foto-901", 2)}
    modelo.decide = lambda foto, pie, vez: (
        vez == 3 if foto == "foto-901" else foto == "foto-903" or FRASE not in pie)
    d = _probar(admin_client, caso.actual).json()
    assert d["esta_foto"]["confirmada"] is False and d["se_puede_guardar"] is False


def test_b15_lo_que_SALE_hacia_el_motor_lleva_la_leccion(admin_client, caso, tipo, monkeypatch):
    """Sin evaluador de mentira: corre el `_preguntar` real, y lo unico falso
    es la red. Lo que se afirma es el cuerpo de cada `POST` al motor."""
    from operaciones import areas_del_tenant

    salieron = []

    class Respuesta:
        status_code, content = 200, b"{}"

        def __init__(self, texto):
            self._texto = texto

        def json(self):
            return {"estado": IV.ESTADO_OK, "texto": self._texto, "modelo": "m"}

    def post(url, params=None, files=None, data=None, headers=None, timeout=None):
        foto = files["imagen"][1][3:].decode()
        salieron.append(SimpleNamespace(url=url, tenant=params["tenant"], foto=foto,
                                        pie=data["pie"], timeout=timeout))
        duda = foto == "foto-903" or FRASE not in data["pie"]
        return Respuesta(f"Lo que se ve.\nMUESTRA: si\nCATALOGO: no\nATENCION: {'si' if duda else 'no'}")

    monkeypatch.setattr(areas_del_tenant, "tenant_de", lambda org: "empresa")
    monkeypatch.setattr(IV, "_esta_habilitado", lambda tenant: True)
    monkeypatch.setattr(IV, "_bytes_de", lambda ev: IV.FIRMA_JPEG + ev.storage_key.encode())
    monkeypatch.setattr("requests.post", post)

    d = _probar(admin_client, caso.actual).json()
    assert d["se_puede_guardar"] is True, d
    assert sorted(s.foto for s in salieron) == ["foto-901", "foto-901", "foto-902",
                                                "foto-903", "foto-904"]
    assert all(FRASE in s.pie for s in salieron), "todas las miradas del examen la llevan"
    assert all(s.url.endswith("/interno/vision/analizar-evidencia") and s.tenant == "empresa"
               for s in salieron)
    #  CUANTO ESPERA CADA UNA. Medido el 05/12/2026: el modelo tardo 52,6 y
    #  55,8 s con una imagen de catalogo, y cortada a los 45 de produccion
    #  habia que repetir el examen entero. La foto que se enseña espera lo
    #  suyo, y las del examen hasta su plazo.
    assert salieron[0].timeout == LF.ESPERA_DE_ESTA_FOTO > IV.TIMEOUT_SEGUNDOS
    assert all(IV.TIMEOUT_SEGUNDOS < s.timeout <= LF.PLAZO_DEL_EXAMEN for s in salieron[1:])
    #  Y TODO JUNTO ENTRA EN LO QUE ESPERA LA PANTALLA (`PLAZO_DEL_EXAMEN_MS`, 170 s).
    assert LF.ESPERA_DE_ESTA_FOTO + LF.PLAZO_DEL_EXAMEN <= 150

    #  Guardada, viaja con la proxima foto de ese tipo por el camino de produccion.
    assert _guardar(admin_client, caso.actual, d["pase"]).status_code == 200
    salieron.clear()
    nueva = _foto(tipo, 951, texto=None)
    assert IV.analizar(nueva)["estado"] == IV.ESTADO_OK
    assert [s.foto for s in salieron] == ["foto-951"] and FRASE in salieron[0].pie
    assert salieron[0].pie.startswith(IV.que_tenia_que_mostrar(nueva))
    assert salieron[0].timeout == IV.TIMEOUT_SEGUNDOS, "produccion espera lo de siempre"


def test_b7_que_entra_al_examen(tipo, admin_profile, caso, org_b):
    """Ni la foto que se ensena, ni otra foto de la plantilla, ni la que nadie
    corrigio (salvo que sea de catalogo), ni la de otra empresa; vale la
    ULTIMA correccion; y las de catalogo entran DE GUARDIA."""
    CF.corregir(_foto(tipo, 905, CATALOGO), admin_profile, CF.BIEN)   # guardia, corregida
    CF.corregir(_foto(tipo, 906, requisito="fachada"), admin_profile, CF.BIEN)
    _foto(tipo, 907)
    _foto(tipo, 908, CATALOGO)                                        # guardia, sin corregir
    CF.corregir(_foto(tipo, 909, CATALOGO), admin_profile, CF.MAL)    # corregida: sigue de catalogo
    ajena = _foto(tipo, 910, CATALOGO)
    EvidenciaTrabajo.objects.filter(pk=ajena.pk).update(org=org_b)
    AnalisisDeEvidencia.objects.filter(evidencia=ajena).update(org=org_b)
    CF.corregir(caso.buena, admin_profile, CF.MAL)       # se arrepintio
    preguntas = {p.evidencia.orden_trabajo.numero: p
                 for p in LF.preguntas_del_examen(caso.actual)}
    assert sorted(preguntas) == [902, 903, 904, 905, 908, 909]
    assert preguntas[902].espera_duda is True and preguntas[902].antes is True
    assert preguntas[904].espera_duda is False and preguntas[904].antes is True
    assert [preguntas[n].debe_seguir for n in (905, 908, 909)] == ["catalogo"] * 3
    assert preguntas[903].debe_seguir is None


# --------------------------------------------------------------------------- #
#  C. LAS PUERTAS
# --------------------------------------------------------------------------- #
def test_c1_que_no_se_puede_ensenar(admin_client, user_client, org_b_client, caso, tipo,
                                    admin_profile, modelo):
    sin_marcar = _foto(tipo, 910)
    assert _probar(admin_client, sin_marcar).json()["error"] == "SIN_CORRECCION"
    assert _probar(admin_client, caso.actual, "mal").json()["error"] == "SIN_CORRECCION", \
        "la foto se marco «bien»: no se ensena lo contrario"
    assert _probar(admin_client, _foto(tipo, 911, texto=None)).json()["error"] == "SIN_MIRAR"
    de_catalogo = _foto(tipo, 912, CATALOGO)
    CF.corregir(de_catalogo, admin_profile, CF.BIEN, "La tomó el técnico.")
    r = _probar(admin_client, de_catalogo, razon="La tomó el técnico en la casa.")
    assert r.status_code == 409 and r.json()["error"] == "CATALOGO"
    assert _probar(admin_client, caso.actual, razon="ok").status_code == 400
    r = _probar(admin_client, caso.actual, razon="No es motivo para dudar: ok.")
    assert r.status_code == 400 and r.json()["error"] == "LECCION_CORTA", \
        "el encabezado solo no es una leccion"
    assert _probar(admin_client, caso.actual, "regular").status_code == 400
    assert _probar(user_client, caso.actual).status_code == 403
    assert _probar(org_b_client, caso.actual).status_code == 404
    assert modelo.llamadas == [], "ninguna de estas le pago al modelo"


def test_c2_sin_examen_aprobado_NO_se_guarda(admin_client, user_client, org_b_client, caso,
                                             modelo, admin_profile, monkeypatch):
    modelo.decide = lambda foto, pie, vez: foto == "foto-903" or FRASE not in pie
    pase = _probar(admin_client, caso.actual).json()["pase"]

    assert _guardar(admin_client, caso.actual, "").status_code == 400
    assert _guardar(admin_client, caso.actual, pase + "x").status_code == 400, "firma rota"
    assert _guardar(admin_client, caso.buena, pase).status_code == 400, "es de otra foto"
    de_otro = LF.firmar(caso.actual, SimpleNamespace(id=uuid.uuid4()), "bien", RAZON, [], {})
    assert _guardar(admin_client, caso.actual, de_otro).status_code == 400, "es de otra persona"
    assert _guardar(user_client, caso.actual, pase).status_code == 403
    assert _guardar(org_b_client, caso.actual, pase).status_code == 404

    #  Alguien enseno otra mientras tanto: el examen ya no vale.
    intrusa = _leccion(caso.actual, "La marca del equipo no importa")
    r = _guardar(admin_client, caso.actual, pase)
    assert r.status_code == 409 and r.json()["error"] == "CAMBIARON"
    intrusa.delete()

    monkeypatch.setattr(LF, "VIDA_DEL_PASE", -1)
    r = _guardar(admin_client, caso.actual, pase)
    assert r.status_code == 409 and r.json()["error"] == "PASE_VENCIDO"
    monkeypatch.undo()
    assert not LeccionDeFoto.objects.exists()

    assert _guardar(admin_client, caso.actual, pase).status_code == 200
    r = _guardar(admin_client, caso.actual, pase)
    assert r.status_code == 409 and r.json()["error"] == "YA_ESTA", "el mismo pase no guarda dos"
    assert LeccionDeFoto.objects.count() == 1


@pytest.mark.parametrize("texto,es_dato", [
    ("Llamar al 3001234567 si no abre", True),
    ("El celular es 300 123 45 67", True),
    ("La cédula 1.023.456.789 aparece en la foto", True),
    ("Avisar a juan.perez@correo.com", True),
    ("Ver https://maps.app.goo.gl/abc", True),
    ("Es la casa de la Cra 5 # 12-34", True),
    ("Queda en 4.60971, -74.08175", True),
    #  Lo que una leccion SI dice: medidas, puertos, modelos de equipo.
    ("Una potencia entre -8 y -27.5 dBm es normal", False),
    ("Los puertos de 1310/1490/1550 nm se ven iguales", False),
    ("El F670L tiene 4 puertos y dos bandas, 2.4 y 5 GHz", False),
    ("Alcanza con 2 tornillos y 10 cm de reserva", False),
    (RAZON, False),
])
def test_c4_una_leccion_no_lleva_datos_de_un_cliente(texto, es_dato):
    assert LF.trae_un_dato_personal(texto) is es_dato


def test_c5_con_un_dato_de_un_cliente_NO_se_prueba_ni_se_guarda(admin_client, caso, modelo,
                                                               admin_profile):
    """Una leccion nace mirando la foto de UNA casa y despues viaja con las
    de todas (revision de privacidad, 05/12/2026)."""
    r = _probar(admin_client, caso.actual, razon="Es la casa del cliente, cel 300 123 4567.")
    assert r.status_code == 400 and r.json()["error"] == "DATO_PERSONAL"
    assert modelo.llamadas == [], "ni una mirada"
    #  Y por la puerta de atras: un pase bien firmado con ese texto tampoco guarda.
    pase = LF.firmar(caso.actual, admin_profile, "bien", "Avisar a juan@correo.com cuando pase", [], {})
    r = _guardar(admin_client, caso.actual, pase)
    assert r.status_code == 400 and r.json()["error"] == "DATO_PERSONAL"
    assert not LeccionDeFoto.objects.exists()
    assert "fijación" not in str(_leccion(caso.actual)), "el nombre de la fila no lleva el texto"


def test_c6_un_documento_PRIVADO_ni_se_ensena_ni_entra_al_examen(admin_client, caso, tipo,
                                                                admin_profile, modelo):
    """La cedula y el recibo no se le muestran al evaluador
    (`es_documento_privado`), tampoco para examinar una leccion. La marca
    es de la version de la plantilla con que se trabajo CADA orden."""
    #  La cedula, con un analisis de antes de marcarla privada y una correccion.
    cedula = _foto(tipo, 960, requisito="cedula")
    CF.corregir(cedula, admin_profile, CF.BIEN, "Se lee bien el documento.")
    r = _probar(admin_client, cedula, razon="El documento no tiene que verse completo.")
    assert r.status_code == 409 and r.json()["error"] == "PRIVADA"
    assert modelo.llamadas == []

    #  Otra version de la plantilla marca privada la MISMA foto que se ensena:
    #  su foto corregida es candidata al examen, y no se manda.
    v2 = WorkTypeVersion.objects.create(
        work_type=tipo.work_type, version=2, schema_version=1, estado=WorkTypeVersion.PUBLICADA,
        esquema={"pasos": [], "campos": [], "evidencias": [
            {**FOTOS[0], "solo_en_la_plataforma": True}]})
    privada = _foto(v2, 961)
    CF.corregir(privada, admin_profile, CF.BIEN)
    assert 961 in {p.evidencia.orden_trabajo.numero for p in LF.preguntas_del_examen(caso.actual)}
    modelo.decide = lambda foto, pie, vez: foto == "foto-903" or FRASE not in pie
    d = _probar(admin_client, caso.actual).json()
    assert d["examen"]["total"] == 3 and d["se_puede_guardar"] is True
    assert modelo.de("foto-961") == [], "la privada no salio hacia el modelo"


def test_c7_sin_tipo_de_trabajo_no_hay_a_que_ensenarle(admin_client, caso, modelo, monkeypatch,
                                                      admin_profile):
    monkeypatch.setattr(LF, "_tipo_de", lambda evidencia: None)
    r = _probar(admin_client, caso.actual)
    assert r.status_code == 409 and r.json()["error"] == "SIN_TIPO"
    pase = LF.firmar(caso.actual, admin_profile, "bien", RAZON, [], {})
    r = _guardar(admin_client, caso.actual, pase)
    assert r.status_code == 409 and r.json()["error"] == "SIN_TIPO"
    assert modelo.llamadas == [] and not LeccionDeFoto.objects.exists()


def test_c3_el_tope_de_lecciones_por_foto(admin_client, caso, modelo):
    for n in range(LF.MAX_VIGENTES):
        _leccion(caso.actual, f"Aclaración número {n}")
    r = _probar(admin_client, caso.actual)
    assert r.status_code == 409 and r.json()["error"] == "TOPE"
    assert modelo.llamadas == []


# --------------------------------------------------------------------------- #
#  D. QUITARLA Y LISTARLAS
# --------------------------------------------------------------------------- #
def test_d1_quitarla_y_el_evaluador_deja_de_recibirla(admin_client, user_client, org_b_client,
                                                     tipo, admin_profile):
    ev = _foto(tipo, 920)
    leccion = _leccion(ev)
    url = f"/api/campo/lecciones-de-foto/{leccion.id}/retirar/"
    assert user_client.post(url).status_code == 403
    assert org_b_client.post(url).status_code == 404
    assert FRASE in IV.pie_para_el_modelo(ev)

    r = admin_client.post(url)
    assert r.status_code == 200 and r.json()["lecciones"] == []
    leccion.refresh_from_db()
    assert leccion.activa is False and leccion.retirada_por is not None and leccion.retirada_en
    assert FRASE not in IV.pie_para_el_modelo(ev)
    assert admin_client.post(url).status_code == 200, "quitarla dos veces no rompe"


def test_d2_las_de_una_orden_por_foto_y_sin_una_consulta_por_leccion(
        admin_client, user_client, org_b_client, tipo, admin_profile, django_assert_num_queries):
    ev = _foto(tipo, 930)
    for n in range(3):
        _leccion(ev, f"Aclaración número {n}", profile=admin_profile)
    _leccion(ev, "Quitada hace rato", activa=False)
    orden = OrdenTrabajo.objects.select_related("tipo_trabajo_version").get(pk=ev.orden_trabajo_id)
    with django_assert_num_queries(1):
        por_foto = LF.de_la_orden(orden)
    assert list(por_foto) == ["onu_instalada"] and len(por_foto["onu_instalada"]) == 3
    assert por_foto["onu_instalada"][0]["quien"]

    url = f"/api/campo/trabajos/{orden.id}/lecciones-de-foto/"
    d = admin_client.get(url).json()
    assert len(d["por_foto"]["onu_instalada"]) == 3 and d["tope"] == LF.MAX_VIGENTES
    assert user_client.get(url).status_code == 403
    assert org_b_client.get(url).status_code == 404


def test_d3_la_prueba_de_una_instruccion_muestra_lo_que_de_verdad_viajo(admin_client, tipo, modelo):
    ev = _foto(tipo, 940)
    _leccion(ev)
    r = admin_client.post(f"/api/campo/evidencias/{ev.id}/probar-instruccion/",
                          {"instrucciones": "El equipo completo."}, format="json")
    assert r.status_code == 200
    assert FRASE in r.json()["se_le_pidio"] and FRASE in modelo.de("foto-940")[0]
