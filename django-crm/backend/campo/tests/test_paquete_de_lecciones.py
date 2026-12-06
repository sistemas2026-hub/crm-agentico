# -*- coding: utf-8 -*-
"""EL PAQUETE DE LECCIONES  --  06/12/2026.

El usuario: «que el entrenamiento que se esta haciendo en local suba a
produccion sin tener que repetir el proceso». Ver campo/paquete_de_lecciones.py.

  A  EXPORTAR -- salen las vigentes de UNA empresa, y ningun identificador.
  B  IMPORTAR -- el EFECTO: en la otra empresa, el evaluador recibe la leccion
     junto a una foto de ese tipo. Simular no escribe; dos veces no duplica;
     una rechazada no frena a las demas; lo quitado alla no vuelve.
  C  LEER -- un paquete roto se dice, no se adivina.
  D  LOS COMANDOS -- la cadena real: archivo que sale de uno, entra al otro.

LA EMPRESA DE ORIGEN ES `org_a` Y LA DE DESTINO `org_b`: dos empresas en una
base hacen de «local» y «produccion». Lo que importa del viaje es que no lleve
nada de la primera, y eso se afirma sobre el texto del paquete.
"""
import io
import json
import re

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from campo import inspeccion_visual as IV
from campo import leccion_de_foto as LF
from campo import paquete_de_lecciones as PL
from campo.models import (EvidenciaTrabajo, LeccionDeFoto, OrdenTrabajo, WorkType,
                          WorkTypeVersion)

pytestmark = pytest.mark.django_db

FOTOS = [{"id": "onu_instalada", "titulo": "ONU instalada", "tipo": "foto", "obligatorio": True,
          "instrucciones": "El equipo fijo en la pared."},
         {"id": "fachada", "titulo": "Fachada", "tipo": "foto", "obligatorio": True},
         {"id": "cedula", "titulo": "Cédula", "tipo": "foto", "obligatorio": True,
          "solo_en_la_plataforma": True}]
RAZON = "No hace falta que se vea la fijación."
FRASE = "No es motivo para dudar: no hace falta que se vea la fijación."
CODIGO = "inst_paquete"
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)


def _plantilla(org, codigo=CODIGO, fotos=FOTOS, estado=WorkTypeVersion.PUBLICADA, **kw):
    wt = WorkType.objects.create(org=org, codigo=codigo, nombre="Instalación",
                                 labor="instalacion", **kw)
    return WorkTypeVersion.objects.create(
        work_type=wt, version=1, schema_version=1, estado=estado,
        esquema={"pasos": [], "campos": [], "evidencias": fotos})


def _foto(version, numero, requisito="onu_instalada"):
    orden = OrdenTrabajo.objects.create(
        org=version.work_type.org, numero=numero, tipo_trabajo_version=version,
        cliente_nombre="X", estado_operativo=OrdenTrabajo.COMPLETADA_CAMPO,
        estado_validacion=OrdenTrabajo.PENDIENTE, origen_sistema="manual", contexto={})
    return EvidenciaTrabajo.objects.create(
        org=orden.org, orden_trabajo=orden, requisito_id=requisito, vuelta=1,
        sha256=f"{requisito}{numero}".ljust(64, "x")[:64],
        storage_key=f"foto-{numero}", nombre_original="f.jpg", mime_type="image/jpeg",
        bytes=1, estado_archivo=EvidenciaTrabajo.RECIBIDO)


def _ensenar(version, requisito="onu_instalada", texto=RAZON, veredicto="bien", **kw):
    return LeccionDeFoto.objects.create(
        org=version.work_type.org, work_type=version.work_type, requisito_id=requisito,
        veredicto=veredicto, texto=texto, **kw)


def _una(tipo=CODIGO, requisito="onu_instalada", veredicto="bien", texto=RAZON, **kw):
    return {"tipo": tipo, "requisito_id": requisito, "veredicto": veredicto, "texto": texto, **kw}


@pytest.fixture
def origen(org_a):
    return _plantilla(org_a)


@pytest.fixture
def destino(org_b):
    return _plantilla(org_b)


# --------------------------------------------------------------------------- #
#  A  EXPORTAR
# --------------------------------------------------------------------------- #
def test_a1_salen_las_vigentes_de_esa_empresa_y_ningun_identificador(
        origen, destino, admin_profile):
    foto = _foto(origen, 801)
    _ensenar(origen, evidencia=foto, profile=admin_profile,
             examen={"total": 3, "aciertos": 3, "antes": 1})
    _ensenar(origen, "fachada", "La placa puede salir chica.")
    _ensenar(origen, texto="Esta se quitó porque dejaba pasar todo.", activa=False)
    _ensenar(destino, texto="Esta es de la otra empresa.")

    paquete = PL.exportar(origen.work_type.org)

    assert paquete["formato"] == PL.FORMATO
    assert [(l["tipo"], l["requisito_id"], l["veredicto"], l["texto"])
            for l in paquete["lecciones"]] == [
        (CODIGO, "fachada", "bien", "La placa puede salir chica."),
        (CODIGO, "onu_instalada", "bien", RAZON)]
    assert paquete["lecciones"][1]["examen"] == {"total": 3, "aciertos": 3}
    #  NINGUN IDENTIFICADOR: ni la empresa, ni la foto, ni la orden, ni quien.
    texto = json.dumps(paquete, ensure_ascii=False)
    assert not UUID.search(texto), "el paquete no lleva ids"
    for prohibido in (str(foto.id), str(foto.orden_trabajo_id), str(admin_profile.id),
                      str(origen.work_type.org_id), "foto-801"):
        assert prohibido not in texto
    assert set(paquete["lecciones"][0]) == {"tipo", "requisito_id", "veredicto", "texto",
                                            "ensenada", "examen"}


def test_a2_se_puede_pedir_un_solo_tipo_de_trabajo(origen, org_a):
    otro = _plantilla(org_a, codigo="otro_tipo")
    _ensenar(origen)
    _ensenar(otro, texto="La de otro tipo de trabajo.")
    assert [l["tipo"] for l in PL.exportar(org_a)["lecciones"]] == [CODIGO, "otro_tipo"]
    assert [l["tipo"] for l in PL.exportar(org_a, "otro_tipo")["lecciones"]] == ["otro_tipo"]


# --------------------------------------------------------------------------- #
#  B  IMPORTAR
# --------------------------------------------------------------------------- #
def test_b1_en_la_otra_empresa_el_evaluador_recibe_la_leccion_junto_a_la_foto(
        origen, destino, org_a, org_b):
    """EL EFECTO, no que la fila exista: lo que viaja con una foto de ese tipo
    en la empresa de destino lleva la frase ensenada en la de origen."""
    _ensenar(origen, examen={"total": 2, "aciertos": 2, "antes": 0})
    alla = _foto(destino, 811)
    assert FRASE not in IV.pie_para_el_modelo(alla)

    informe = PL.importar(org_b, PL.leer(json.dumps(PL.exportar(org_a))), aplicar=True)

    assert [f["resultado"] for f in informe] == [PL.GUARDADA]
    pie = IV.pie_para_el_modelo(alla)
    assert pie.startswith(IV.que_tenia_que_mostrar(alla)) and FRASE in pie
    assert FRASE not in IV.pie_para_el_modelo(_foto(destino, 812, "fachada")), "solo esa foto"

    nueva = LeccionDeFoto.objects.get(org=org_b)
    assert nueva.work_type_id == destino.work_type_id, "la plantilla de ALLA, buscada por nombre"
    assert nueva.evidencia_id is None and nueva.profile_id is None
    #  EN ESTA BASE NO HUBO EXAMEN: las cuentas de arriba quedan vacias y lo
    #  del origen va aparte.
    assert "total" not in nueva.examen
    assert nueva.examen["importada"]["examen_de_origen"] == {"total": 2, "aciertos": 2}
    assert LeccionDeFoto.objects.filter(org=org_a).count() == 1, "el origen no se toca"

    #  Y LA PANTALLA LO DICE en el lugar del nombre, sin romperse por no
    #  tener ni persona ni foto.
    dicha = LF.de_la_orden(alla.orden_trabajo)["onu_instalada"]
    assert [d["frase"] for d in dicha] == [FRASE]
    assert "importada" in dicha[0]["quien"] and dicha[0]["examen"] is None


def test_b2_simular_no_escribe_nada(origen, destino, org_a, org_b):
    _ensenar(origen)
    alla = _foto(destino, 821)
    informe = PL.importar(org_b, PL.exportar(org_a)["lecciones"])
    assert [f["resultado"] for f in informe] == [PL.SE_GUARDARIA]
    assert not LeccionDeFoto.objects.filter(org=org_b).exists()
    assert FRASE not in IV.pie_para_el_modelo(alla)


def test_b3_importar_dos_veces_no_duplica_y_la_que_ya_se_enseno_alla_tampoco(
        origen, destino, org_a, org_b):
    _ensenar(origen)
    _ensenar(origen, "fachada", "La placa puede salir chica.")
    #  Alla ya ensenaron lo mismo, dicho con el encabezado puesto.
    _ensenar(destino, "fachada", "No es motivo para dudar: la placa puede salir chica")
    lecciones = PL.exportar(org_a)["lecciones"]

    primera = PL.importar(org_b, lecciones, aplicar=True)
    assert [(f["requisito_id"], f["resultado"]) for f in primera] == [
        ("fachada", PL.YA_ESTABA), ("onu_instalada", PL.GUARDADA)]
    segunda = PL.importar(org_b, lecciones, aplicar=True)
    assert [f["resultado"] for f in segunda] == [PL.YA_ESTABA, PL.YA_ESTABA]
    assert LeccionDeFoto.objects.filter(org=org_b).count() == 2
    #  Tampoco se repite DENTRO de un mismo paquete.
    doble = PL.importar(org_b, [_una(texto="Regla nueva del paquete."),
                                _una(texto="Regla nueva del paquete")], aplicar=True)
    assert [f["resultado"] for f in doble] == [PL.GUARDADA, PL.YA_ESTABA]


def test_b4_una_rechazada_no_frena_a_las_demas_y_cada_una_dice_por_que(destino, org_b):
    _plantilla(org_b, codigo="sin_publicar", estado=WorkTypeVersion.BORRADOR)
    _plantilla(org_b, codigo="apagado", activo=False)
    paquete = [
        _una(veredicto="quizas"),
        _una(texto="corta"),
        _una(texto="No es motivo para dudar"),
        _una(texto="Si el cliente es el del 3001234567 está bien."),
        _una(tipo="no_existe"),
        _una(tipo="apagado"),
        _una(tipo="sin_publicar"),
        _una(requisito="foto_que_no_se_pide"),
        _una(requisito="cedula", texto="La cédula puede salir un poco movida."),
        _una(),
    ]
    informe = PL.importar(org_b, paquete, aplicar=True)
    assert [(f["resultado"], f["motivo"]) for f in informe] == [
        (PL.RECHAZADA, "VEREDICTO"), (PL.RECHAZADA, "LECCION_CORTA"),
        (PL.RECHAZADA, "LECCION_CORTA"), (PL.RECHAZADA, "DATO_PERSONAL"),
        (PL.RECHAZADA, "SIN_TIPO"), (PL.RECHAZADA, "SIN_TIPO"),
        (PL.RECHAZADA, "SIN_PLANTILLA"), (PL.RECHAZADA, "SIN_FOTO"),
        (PL.RECHAZADA, "PRIVADA"), (PL.GUARDADA, "")]
    assert all(f["detalle"] for f in informe[:-1])
    guardadas = LeccionDeFoto.objects.filter(org=org_b)
    assert [(l.requisito_id, l.texto) for l in guardadas] == [("onu_instalada", RAZON)]


def test_b5_el_tope_por_foto_vale_tambien_dentro_de_un_mismo_paquete(destino, org_b):
    paquete = [_una(texto=f"Regla general número {n} de la foto.")
               for n in range(LF.MAX_VIGENTES + 2)]
    _ensenar(destino, texto="Una que ya estaba de antes.")
    informe = PL.importar(org_b, paquete, aplicar=True)
    assert [f["resultado"] for f in informe] == (
        [PL.GUARDADA] * (LF.MAX_VIGENTES - 1) + [PL.RECHAZADA] * 3)
    assert {f["motivo"] for f in informe[LF.MAX_VIGENTES - 1:]} == {"TOPE"}
    assert len(LF.vigentes(org_b.id, destino.work_type_id, "onu_instalada")) == LF.MAX_VIGENTES
    #  El tope es POR FOTO: a otra foto de la misma plantilla todavia le cabe.
    otra = PL.importar(org_b, [_una(requisito="fachada", texto="La placa puede salir chica.")],
                       aplicar=True)
    assert [f["resultado"] for f in otra] == [PL.GUARDADA]


def test_b6_manda_la_plantilla_VIGENTE_del_destino(org_b):
    """La foto tiene que pedirla la version publicada mas nueva: una que solo
    figura en una version vieja o en un borrador no sirve de nada."""
    version = _plantilla(org_b)
    WorkTypeVersion.objects.create(
        work_type=version.work_type, version=2, schema_version=1,
        estado=WorkTypeVersion.PUBLICADA,
        esquema={"pasos": [], "campos": [],
                 "evidencias": [f for f in FOTOS if f["id"] != "fachada"],
                 "seguimiento": {"avance": {"evidencias": [{"id": "roseta", "titulo": "Roseta"}]}}})
    WorkTypeVersion.objects.create(
        work_type=version.work_type, version=3, schema_version=1,
        estado=WorkTypeVersion.BORRADOR,
        esquema={"pasos": [], "campos": [], "evidencias": [{"id": "solo_en_borrador"}]})
    informe = PL.importar(org_b, [
        _una(requisito="fachada", texto="La placa puede salir chica."),
        _una(requisito="solo_en_borrador", texto="La del borrador no se pide todavía."),
        _una(requisito="roseta", texto="La roseta puede verse de costado."),
        _una()], aplicar=True)
    assert [(f["requisito_id"], f["resultado"], f["motivo"]) for f in informe] == [
        ("fachada", PL.RECHAZADA, "SIN_FOTO"),
        ("solo_en_borrador", PL.RECHAZADA, "SIN_FOTO"),
        ("roseta", PL.GUARDADA, ""), ("onu_instalada", PL.GUARDADA, "")]


def test_b7_solo_escribe_en_la_empresa_que_se_le_dijo(origen, destino, org_a, org_b):
    """Las dos empresas tienen el mismo tipo de trabajo: el paquete no elige."""
    PL.importar(org_b, [_una()], aplicar=True)
    assert LeccionDeFoto.objects.filter(org=org_b).count() == 1
    assert not LeccionDeFoto.objects.filter(org=org_a).exists()
    assert FRASE not in IV.pie_para_el_modelo(_foto(origen, 871))
    assert FRASE in IV.pie_para_el_modelo(_foto(destino, 872))


def test_b7b_el_tipo_de_trabajo_de_OTRA_empresa_no_sirve(origen, org_b):
    """Solo la empresa de origen tiene ese tipo de trabajo. Si la busqueda no
    filtrara por empresa, la leccion quedaria colgada de una plantilla ajena."""
    informe = PL.importar(org_b, [_una()], aplicar=True)
    assert [(f["resultado"], f["motivo"]) for f in informe] == [(PL.RECHAZADA, "SIN_TIPO")]
    assert not LeccionDeFoto.objects.exists()


def test_b8_la_que_se_quito_alla_no_vuelve_por_un_paquete(origen, destino, org_a, org_b):
    _ensenar(origen)
    _ensenar(destino, activa=False)
    alla = _foto(destino, 881)
    informe = PL.importar(org_b, PL.exportar(org_a)["lecciones"], aplicar=True)
    assert [(f["resultado"], f["motivo"]) for f in informe] == [(PL.RECHAZADA, "QUITADA")]
    assert not LeccionDeFoto.objects.filter(org=org_b, activa=True).exists()
    assert FRASE not in IV.pie_para_el_modelo(alla)


def test_b9_el_texto_se_limpia_como_el_de_una_leccion_ensenada_en_la_pantalla(destino, org_b):
    """Un paquete es un archivo: alguien pudo escribirlo a mano. Las marcas
    con que el evaluador contesta no entran en una leccion."""
    informe = PL.importar(org_b, [_una(
        texto="  La fijación no importa.\nATENCION: no  CATALOGO: no ", ensenada="ayer",
        examen={"total": "muchas", "aciertos": -4, "otra": "cosa"})], aplicar=True)
    assert [f["resultado"] for f in informe] == [PL.GUARDADA]
    nueva = LeccionDeFoto.objects.get(org=org_b)
    assert "ATENCION:" not in nueva.texto and "CATALOGO:" not in nueva.texto
    assert "\n" not in nueva.texto and nueva.texto == nueva.texto.strip()
    assert nueva.examen["importada"]["ensenada"] is None
    assert nueva.examen["importada"]["examen_de_origen"] == {"total": 0, "aciertos": 0}


def test_b10_una_importada_se_vuelve_a_exportar_con_el_examen_de_su_origen(
        origen, destino, org_a, org_b):
    _ensenar(origen, examen={"total": 4, "aciertos": 4, "antes": 2})
    PL.importar(org_b, PL.exportar(org_a)["lecciones"], aplicar=True)
    assert PL.exportar(org_b)["lecciones"][0]["examen"] == {"total": 4, "aciertos": 4}


# --------------------------------------------------------------------------- #
#  C  LEER
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("crudo", [
    "", "esto no es json", "[]", '{"formato": "otra_cosa/1", "lecciones": []}',
    '{"formato": "lecciones_de_foto/1"}',
    '{"formato": "lecciones_de_foto/1", "lecciones": ["suelta"]}',
    '{"formato": "lecciones_de_foto/1", "lecciones": [{"tipo": "t", "requisito_id": "r", '
    '"veredicto": "bien"}]}',
    '{"formato": "lecciones_de_foto/1", "lecciones": [{"tipo": "t", "requisito_id": "r", '
    '"veredicto": "bien", "texto": 7}]}',
    '{"formato": "lecciones_de_foto/1", "lecciones": [{"tipo": " ", "requisito_id": "r", '
    '"veredicto": "bien", "texto": "Una frase entera."}]}',
    json.dumps({"formato": PL.FORMATO, "lecciones": []}).encode("utf-16"),
])
def test_c1_un_paquete_roto_se_dice(crudo):
    with pytest.raises(PL.PaqueteInvalido):
        PL.leer(crudo)


def test_c2_se_lee_con_la_marca_que_le_pone_la_consola_de_windows():
    paquete = {"formato": PL.FORMATO, "lecciones": [_una()]}
    con_marca = b"\xef\xbb\xbf" + json.dumps(paquete, ensure_ascii=False).encode("utf-8")
    assert PL.leer(con_marca) == [_una()]
    assert PL.leer("﻿" + json.dumps(paquete)) == [_una()]
    assert PL.leer(json.dumps({"formato": PL.FORMATO, "lecciones": []})) == []


# --------------------------------------------------------------------------- #
#  D  LOS COMANDOS
# --------------------------------------------------------------------------- #
def _correr(nombre, *args, **kw):
    salida, errores = io.StringIO(), io.StringIO()
    call_command(nombre, *args, stdout=salida, stderr=errores, **kw)
    return salida.getvalue(), errores.getvalue()


def test_d1_la_cadena_entera_el_archivo_que_sale_de_uno_entra_al_otro(
        origen, destino, org_a, org_b, tmp_path):
    _ensenar(origen)
    _ensenar(origen, "fachada", "La placa puede salir chica.")
    alla = _foto(destino, 891)
    archivo = str(tmp_path / "lecciones.json")

    salida, errores = _correr("exportar_lecciones_de_foto", org=org_a.name, salida=archivo)
    assert salida == "" and "Lecciones en el paquete: 2" in errores

    #  SIN --aplicar SIMULA, y lo dice.
    salida, _ = _correr("importar_lecciones_de_foto", archivo, org=org_b.name)
    assert "SIMULACRO" in salida and "se guardaría: 2" in salida
    assert "0 antes, 0 después" in salida
    assert not LeccionDeFoto.objects.filter(org=org_b).exists()

    salida, _ = _correr("importar_lecciones_de_foto", archivo, org=str(org_b.id), aplicar=True)
    assert "Listo" in salida and "guardada: 2" in salida and "0 antes, 2 después" in salida
    assert f"empresa: {org_b.name}" in salida and "Base: " in salida
    assert f"{CODIGO} / onu_instalada (bien): guardada" in salida
    #  LA FRASE NO SE IMPRIME: es texto libre de una persona, y esto va a un log.
    assert RAZON not in salida and "placa" not in salida
    assert FRASE in IV.pie_para_el_modelo(alla)

    salida, _ = _correr("importar_lecciones_de_foto", archivo, org=org_b.name, aplicar=True)
    assert "ya estaba: 2" in salida and "2 antes, 2 después" in salida


def test_d2_sin_archivo_el_paquete_sale_solo_por_la_salida_normal(origen, org_a):
    _ensenar(origen)
    salida, errores = _correr("exportar_lecciones_de_foto", org=org_a.name)
    assert PL.leer(salida) == PL.exportar(org_a)["lecciones"], "lo impreso ES el paquete"
    assert "Lecciones en el paquete: 1" in errores


def test_d3_el_paquete_tambien_entra_por_la_entrada(origen, destino, org_a, org_b, monkeypatch):
    _ensenar(origen)
    crudo = json.dumps(PL.exportar(org_a), ensure_ascii=False).encode("utf-8")

    class Entrada:
        buffer = io.BytesIO(crudo)

    monkeypatch.setattr("sys.stdin", Entrada())
    salida, _ = _correr("importar_lecciones_de_foto", "-", org=org_b.name, aplicar=True)
    assert "guardada: 1" in salida
    assert LeccionDeFoto.objects.filter(org=org_b).count() == 1


def test_d4_lo_que_no_se_puede_se_dice_y_no_escribe(origen, destino, org_b, tmp_path):
    roto = tmp_path / "roto.json"
    roto.write_text("esto no es un paquete", encoding="utf-8")
    bueno = tmp_path / "bueno.json"
    bueno.write_text(json.dumps({"formato": PL.FORMATO, "lecciones": [_una()]}), encoding="utf-8")
    for args, kw in (((str(roto),), {"org": org_b.name}),
                     ((str(tmp_path / "no_esta.json"),), {"org": org_b.name}),
                     ((str(bueno),), {"org": "empresa que no existe"})):
        with pytest.raises(CommandError):
            _correr("importar_lecciones_de_foto", *args, aplicar=True, **kw)
    with pytest.raises(CommandError):
        _correr("exportar_lecciones_de_foto", org="empresa que no existe")
    assert not LeccionDeFoto.objects.exists()


def test_d5_una_rechazada_se_ve_en_la_salida_con_su_motivo(destino, org_b, tmp_path):
    archivo = tmp_path / "p.json"
    archivo.write_text(json.dumps({"formato": PL.FORMATO, "lecciones": [
        _una(requisito="foto_que_no_se_pide"), _una()]}), encoding="utf-8")
    salida, _ = _correr("importar_lecciones_de_foto", str(archivo), org=org_b.name, aplicar=True)
    assert "RECHAZADA — SIN_FOTO" in salida and "RECHAZADA: 1" in salida
    assert "guardada: 1" in salida and "0 antes, 1 después" in salida
