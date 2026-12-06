# -*- coding: utf-8 -*-
"""EL MODO ENTRENAMIENTO DE LAS FOTOS  --  05/12/2026.

El usuario, practicando con el evaluador: «como hago en modo entrenamiento
para que sepa que una foto esta bien». Ver campo/correccion_de_foto.py.

  A  LA CORRECCION -- fila nueva, la del evaluador intacta; las puertas.
  B  LA REVISION -- lo que vale es la correccion, y se siguen viendo las dos
     voces; sin correcciones no se lee de mas (CLAUDE.md §3.4).
  C  CUANTO ACIERTA -- por foto de la plantilla, entre ordenes.
"""
import pytest

from campo import correccion_de_foto as CF
from campo import inspeccion_visual as IV
from campo.models import AnalisisDeEvidencia, EvidenciaTrabajo, OrdenTrabajo, WorkType, WorkTypeVersion
from campo.revision_del_cierre import _evidencias_para_revisar

pytestmark = pytest.mark.django_db

LIMPIA = "Fachada completa con la nomenclatura visible. MUESTRA: si CATALOGO: no ATENCION: no"
DUDOSA = "ONT blanca en la pared; no se ven tornillos de fijación. MUESTRA: si CATALOGO: no ATENCION: si"
FOTOS = [{"id": "fachada", "titulo": "Fachada", "tipo": "foto", "obligatorio": True},
         {"id": "onu_instalada", "titulo": "ONU instalada", "tipo": "foto", "obligatorio": True},
         {"id": "cedula", "titulo": "Cédula", "tipo": "foto", "obligatorio": True,
          "solo_en_la_plataforma": True}]


@pytest.fixture
def tipo(org_a):
    wt = WorkType.objects.create(org=org_a, codigo="inst_entreno", nombre="Instalación",
                                 labor="instalacion")
    return WorkTypeVersion.objects.create(
        work_type=wt, version=1, schema_version=1, estado=WorkTypeVersion.PUBLICADA,
        esquema={"pasos": [], "campos": [], "evidencias": FOTOS})


def _orden(org, version, numero):
    return OrdenTrabajo.objects.create(
        org=org, numero=numero, tipo_trabajo_version=version, cliente_nombre="X",
        estado_operativo=OrdenTrabajo.COMPLETADA_CAMPO,
        estado_validacion=OrdenTrabajo.PENDIENTE, origen_sistema="manual", contexto={})


def _foto(orden, requisito, texto=None, pide=None):
    ev = EvidenciaTrabajo.objects.create(
        org=orden.org, orden_trabajo=orden, requisito_id=requisito, vuelta=1,
        sha256=f"{requisito}{orden.numero}".ljust(64, "x")[:64],
        storage_key=f"k/{requisito}-{orden.numero}", nombre_original=f"{requisito}.jpg",
        mime_type="image/jpeg", bytes=1, estado_archivo=EvidenciaTrabajo.RECIBIDO)
    if texto:
        AnalisisDeEvidencia.objects.create(
            org=orden.org, evidencia=ev, vuelta=1, texto=texto,
            pide_atencion=("ATENCION: si" in texto) if pide is None else pide)
    return ev


@pytest.fixture
def orden(org_a, tipo):
    o = _orden(org_a, tipo, 901)
    _foto(o, "fachada", LIMPIA)
    _foto(o, "onu_instalada", DUDOSA)
    _foto(o, "cedula")                                   # privada: no se mira
    return o


def _url(ev):
    return f"/api/campo/evidencias/{ev.id}/correccion/"


def _ev(orden, requisito):
    return EvidenciaTrabajo.objects.get(orden_trabajo=orden, requisito_id=requisito)


# --------------------------------------------------------------------------- #
#  A. LA CORRECCION
# --------------------------------------------------------------------------- #
def test_a1_esta_bien_sobre_una_que_dudo_es_una_FILA_NUEVA_y_cuenta_falsa_alarma(
        admin_client, orden):
    ev = _ev(orden, "onu_instalada")
    r = admin_client.post(_url(ev), {"veredicto": "bien",
                                      "razon": "La fijación no hace falta que se vea."},
                          format="json")
    assert r.status_code == 200, r.content
    d = r.json()
    assert d["correccion"]["veredicto"] == "bien"
    assert d["correccion"]["razon"] == "La fijación no hace falta que se vea."
    assert d["aciertos"] == {"total": 1, "aciertos": 0, "falsas_alarmas": 1, "se_le_pasaron": 0}
    filas = list(AnalisisDeEvidencia.objects.filter(evidencia=ev).order_by("created_at"))
    assert [f.origen for f in filas] == ["ia", "persona"]
    assert filas[0].texto == DUDOSA and filas[0].pide_atencion, "la del evaluador queda intacta"
    assert filas[1].pide_atencion is False and filas[1].profile is not None


@pytest.mark.parametrize("requisito,veredicto,esperado", [
    ("fachada", "mal", {"total": 1, "aciertos": 0, "falsas_alarmas": 0, "se_le_pasaron": 1}),
    ("fachada", "bien", {"total": 1, "aciertos": 1, "falsas_alarmas": 0, "se_le_pasaron": 0}),
    ("onu_instalada", "mal", {"total": 1, "aciertos": 1, "falsas_alarmas": 0, "se_le_pasaron": 0}),
])
def test_a2_como_cuenta_cada_caso(admin_client, orden, requisito, veredicto, esperado):
    r = admin_client.post(_url(_ev(orden, requisito)), {"veredicto": veredicto}, format="json")
    assert r.status_code == 200 and r.json()["aciertos"] == esperado


def test_a3_las_marcas_del_evaluador_no_se_cuelan_en_la_razon(admin_client, orden):
    ev = _ev(orden, "fachada")
    admin_client.post(_url(ev), {"veredicto": "bien", "razon": "Está bien MUESTRA: no ATENCION: si"},
                      format="json")
    fila = AnalisisDeEvidencia.objects.filter(evidencia=ev, origen="persona").get()
    assert "MUESTRA:" not in fila.texto and "ATENCION:" not in fila.texto
    from campo.tasks import muestra_lo_pedido
    assert muestra_lo_pedido(fila.texto) is None


@pytest.mark.parametrize("razon", [
    "Está bien MUESTRA:: no",          # dos puntos repetidos: quitaba uno y quedaba la marca
    "Está bien _MUESTRA: no",          # pegada a otro caracter: ni se tocaba
    "xATENCION: si",
    "muestra : : no",
    "Bien.\nCATÁLOGO: si",
    "Bien.\ncatalogo:: sí",
])
def test_a3b_ni_con_dos_puntos_repetidos_ni_pegadas_a_otra_letra(razon):
    """Auditoria del 05/12/2026: `muestra_lo_pedido` busca «muestra:» en
    cualquier parte del texto, asi que la limpieza no puede dejar ninguna."""
    import re

    from campo.tasks import es_de_catalogo, muestra_lo_pedido

    limpia = CF.razon_limpia(razon)
    assert not re.search(r"(muestra|atenci[oó]n|cat[aá]logo)\s*:", limpia, re.IGNORECASE), limpia
    assert muestra_lo_pedido(limpia) is None and es_de_catalogo(limpia) is not True


def test_a5_la_razon_de_una_persona_NO_es_una_lectura_del_medidor(admin_client, org_a, tipo):
    """La revision saca el dBm de lo que el EVALUADOR leyo en la pantalla, y
    compara dos lecturas entre si (`_numero_de_la_foto`). La razon de quien
    corrige es texto libre: si contara como lectura, «esta bien, marca -19.5»
    contradiria al modelo y la foto se quedaria sin numero; y sin numero en
    la razon, `_texto_de_la_foto` dejaba de encontrar el que habia."""
    from campo import potencia_de_la_foto as PF
    from campo import revision_del_cierre as RC

    leyo = "Medidor óptico en la mano; la pantalla marca -21.0 dBm. MUESTRA: si CATALOGO: no ATENCION: si"
    o = _orden(org_a, tipo, 905)
    ev = _foto(o, RC.REQUISITO_AL_SALIR, leyo)
    assert PF.uno_solo(leyo) is not None, "el texto de la prueba tiene que traer una lectura"
    r = admin_client.post(_url(ev), {"veredicto": "bien",
                                      "razon": "La pantalla marca -19.5 dBm y está bien."},
                          format="json")
    assert r.status_code == 200, r.content
    assert AnalisisDeEvidencia.objects.filter(evidencia=ev, origen="persona").count() == 1
    assert RC._lecturas_de_la_foto(o, RC.REQUISITO_AL_SALIR) == [leyo]
    assert RC._texto_de_la_foto(o, RC.REQUISITO_AL_SALIR) == leyo
    assert RC._potencia_de_la_foto_al_salir(o) == PF.uno_solo(leyo)


def test_a4_las_puertas(admin_client, user_client, org_b_client, orden):
    assert admin_client.post(_url(_ev(orden, "cedula")), {"veredicto": "bien"},
                             format="json").status_code == 409, "la privada no se miró"
    assert admin_client.post(_url(_ev(orden, "fachada")), {"veredicto": "regular"},
                             format="json").status_code == 400
    assert user_client.post(_url(_ev(orden, "fachada")), {"veredicto": "bien"},
                            format="json").status_code == 403
    assert org_b_client.post(_url(_ev(orden, "fachada")), {"veredicto": "bien"},
                             format="json").status_code == 404
    assert not AnalisisDeEvidencia.objects.filter(origen="persona").exists()


# --------------------------------------------------------------------------- #
#  B. LA REVISION
# --------------------------------------------------------------------------- #
def _de(lista, requisito):
    return next(e for e in lista if e["id"] == requisito)


def test_b1_marcada_bien_deja_de_pedir_una_mirada_y_se_ven_las_dos_voces(orden, admin_profile):
    assert IV.punto_de_la_revision(orden)["ok"] is None
    CF.corregir(_ev(orden, "onu_instalada"), admin_profile, CF.BIEN, "No hace falta la fijación.")
    e = _de(_evidencias_para_revisar(orden, orden.tipo_trabajo_version.esquema), "onu_instalada")
    assert e["pide_atencion"] is False
    assert e["analisis"] == DUDOSA, "el texto que se ve sigue siendo el del evaluador"
    assert e["evaluador_dudo"] is True
    assert e["correccion"]["veredicto"] == "bien"
    assert e["aciertos"]["falsas_alarmas"] == 1
    assert IV.punto_de_la_revision(orden)["ok"] is True, "ya nada pide una mirada"


def test_b2_marcada_mal_pide_una_mirada(orden, admin_profile):
    CF.corregir(_ev(orden, "onu_instalada"), admin_profile, CF.BIEN)
    CF.corregir(_ev(orden, "fachada"), admin_profile, CF.MAL, "No se ve el número.")
    e = _de(_evidencias_para_revisar(orden, orden.tipo_trabajo_version.esquema), "fachada")
    assert e["pide_atencion"] is True and e["evaluador_dudo"] is False
    assert IV.punto_de_la_revision(orden)["ok"] is None


def test_b3_sin_correcciones_NO_se_cuentan_aciertos(orden, monkeypatch):
    """CLAUDE.md §3.4: Programacion revisa cada orden terminada; contar siempre
    sumaria una consulta por orden."""
    def _no(*a, **k):
        raise AssertionError("como_va no tiene que correr sin correcciones")

    monkeypatch.setattr(CF, "como_va", _no)
    lista = _evidencias_para_revisar(orden, orden.tipo_trabajo_version.esquema)
    assert all(e["correccion"] is None and e["aciertos"] is None for e in lista)


# --------------------------------------------------------------------------- #
#  C. CUANTO ACIERTA, ENTRE ORDENES
# --------------------------------------------------------------------------- #
def test_c1_por_foto_de_la_plantilla_y_cuenta_la_ULTIMA_correccion(org_a, tipo, admin_profile):
    otra = _orden(org_a, tipo, 902)
    a = _foto(otra, "onu_instalada", DUDOSA)
    b = _foto(_orden(org_a, tipo, 903), "onu_instalada", DUDOSA)
    CF.corregir(a, admin_profile, CF.BIEN)
    CF.corregir(a, admin_profile, CF.MAL)                # se arrepintio: vale esta
    CF.corregir(b, admin_profile, CF.BIEN)
    va = CF.como_va(org_a, tipo.work_type_id, ["onu_instalada", "fachada"])
    assert va == {"onu_instalada": {"total": 2, "aciertos": 1, "falsas_alarmas": 1,
                                    "se_le_pasaron": 0}}


# --------------------------------------------------------------------------- #
#  D. POR QUE DUDO (05/12/2026, la primera practica): una imagen de catalogo
#     no se ensena a dejar pasar. El usuario marco «Esta bien» una medicion
#     de potencia bajada de internet, y la frase para ensenarle la aceptaba.
# --------------------------------------------------------------------------- #
#  Las marcas van en su propio renglon, como las escribe el modelo:
#  `es_de_catalogo` solo las lee al principio de una linea.
CATALOGO = ("Medidor de potencia óptica recortado sobre fondo blanco: imagen de producto.\n"
            "MUESTRA: si\nCATALOGO: si\nATENCION: si")


@pytest.mark.parametrize("texto,esperado", [
    (CATALOGO, CF.CATALOGO),
    ("Un televisor, no un router. MUESTRA: no CATALOGO: no ATENCION: si", CF.NO_ES_LO_PEDIDO),
    (DUDOSA, CF.ATENCION),
    (LIMPIA, None),
])
def test_d1_por_que_dudo(orden, texto, esperado):
    ev = _foto(orden, f"extra_{abs(hash(texto)) % 1000}", texto)
    fila = AnalisisDeEvidencia.objects.get(evidencia=ev)
    assert CF.por_que_dudo(fila) == esperado


def test_d2_la_revision_dice_por_que_dudo(org_a, tipo):
    o = _orden(org_a, tipo, 904)
    _foto(o, "onu_instalada", CATALOGO)
    e = _de(_evidencias_para_revisar(o, tipo.esquema), "onu_instalada")
    assert e["evaluador_dudo"] is True and e["evaluador_por_que"] == "catalogo"


# --------------------------------------------------------------------------- #
#  E. LA CORRECCION Y LO QUE EL CODIGO LEE DE LA FOTO (auditoria, 05/12/2026).
#     La fila de una persona no trae marcas. Si reemplazara a la del evaluador,
#     confirmar con «Esta mal» una imagen de catalogo le quitaba la marca, y
#     con ella la devolucion automatica: quedaba MEJOR parada que sin tocarla.
# --------------------------------------------------------------------------- #
OTRA_COSA = "Un televisor, no una fachada.\nMUESTRA: no\nCATALOGO: no\nATENCION: si"


def test_e1_decir_ESTA_MAL_no_deja_a_la_foto_mejor_parada_y_ESTA_BIEN_si(
        org_a, tipo, admin_profile):
    from campo import revision_del_cierre as RC

    o = _orden(org_a, tipo, 906)
    de_catalogo = _foto(o, "onu_instalada", CATALOGO)
    otra = _foto(o, "fachada", OTRA_COSA)

    def lo_que_lee_el_codigo():
        fachada = _de(_evidencias_para_revisar(o, tipo.esquema), "fachada")
        return (RC._fotos_de_catalogo(o), RC._fotos_que_muestran_otra_cosa(o),
                fachada["muestra_lo_pedido"], IV.punto_de_la_revision(o))

    sin_tocar = lo_que_lee_el_codigo()
    assert sin_tocar[:3] == (["onu_instalada"], ["fachada"], False)
    assert sin_tocar[3]["ok"] is None and "imagen de producto" in sin_tocar[3]["texto"]

    CF.corregir(de_catalogo, admin_profile, CF.MAL, "Es una foto bajada de internet.")
    CF.corregir(otra, admin_profile, CF.MAL)
    assert lo_que_lee_el_codigo() == sin_tocar, "confirmar que esta mal no cambia nada"

    CF.corregir(de_catalogo, admin_profile, CF.BIEN)
    CF.corregir(otra, admin_profile, CF.BIEN)
    catalogo, otra_cosa, muestra, punto = lo_que_lee_el_codigo()
    assert catalogo == [] and otra_cosa == [] and muestra is None
    assert punto["ok"] is True, "la persona dijo que las dos sirven"


def test_e2_una_correccion_no_es_un_intento_de_mirar_la_foto(orden, admin_profile):
    """`mirar_las_que_faltan` deja de reintentar al tercer intento: la fila de
    una persona no es uno."""
    from campo.tasks import _intentos_por_evidencia

    ev = _ev(orden, "onu_instalada")
    antes = _intentos_por_evidencia(orden, [ev.id])
    CF.corregir(ev, admin_profile, CF.BIEN)
    CF.corregir(ev, admin_profile, CF.MAL)
    assert antes == {ev.id: 1} and _intentos_por_evidencia(orden, [ev.id]) == antes
