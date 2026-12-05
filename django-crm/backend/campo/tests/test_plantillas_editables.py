# -*- coding: utf-8 -*-
"""
================================================================================
 LAS PLANTILLAS SE EDITAN DESDE LA PLATAFORMA, Y LO QUE SALE LA APP LO ENTIENDE
================================================================================

Hasta el 13/10/2026 una plantilla solo se creaba por el admin de Django,
escribiendo JSON. `campo/plantillas.py` la arma desde una definicion guiada.
Se afirma sobre el EFECTO:

  A  todo el catalogo de partida compone, y solo con lo que la app y el
     backend entienden IGUAL (la lista medida en campo/plantillas.py)
  B  crear desde el catalogo deja una version PUBLICADA, con hash, que
     DESPACHO ofrece y con la que se crea una ORDEN -- la cadena entera, por
     los endpoints de verdad
  C  publicar cambia lo que viene, NO lo que ya salio: la orden vieja conserva
     su version
  D  publicar lo mismo no crea otra version
  E  los ids sobreviven a un cambio de titulo: lo anotado ayer no queda huerfano
  F  lo que el editor no maneja no se pisa en silencio
  G  lo que se rechaza, se rechaza con texto para quien edita
  H  permisos y aislamiento entre empresas
  I  el backend acepta lo que el tecnico anota en cada tipo

    pytest campo/tests/test_plantillas_editables.py
================================================================================
"""

import pytest

from campo import plantillas as P
from campo.models import OrdenTrabajo, WorkType, WorkTypeVersion
from campo.services.validador import validar_campos_tecnicos

pytestmark = pytest.mark.django_db

LISTA = "/api/campo/plantillas/"
DESPACHO = "/api/campo/plantillas-de-trabajo/"
CREAR_ORDEN = "/api/campo/trabajos/crear/"


def _una(pk):
    return f"/api/campo/plantillas/{pk}/"


def _publicar(pk):
    return f"/api/campo/plantillas/{pk}/publicar/"


#: Lo que la app dibuja y valida igual que el backend. Ver la cabecera de
#: campo/plantillas.py: cualquier otra cosa deja ordenes cerradas en el
#: telefono y trabadas en el servidor.
TIPOS_SEGUROS = {"texto", "decimal", "seleccion"}


def _definicion_minima(**extra):
    return {"campos": [{"titulo": "Que se hizo", "tipo": "texto"}],
            "evidencias": [{"titulo": "Trabajo terminado"}], **extra}


# ---------------------------------------------------------------------------
# A · el catalogo de partida
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("base", P.CATALOGO_BASE, ids=lambda b: b["codigo"])
def test_a_cada_plantilla_del_catalogo_compone_con_tipos_seguros(base):
    esquema = P.componer(P.definicion_de_base(base))

    for c in esquema["campos"]:
        assert c["tipo"] in TIPOS_SEGUROS, c
        assert "regex" not in c["reglas"], c
        if c["tipo"] == "texto":
            assert not {"min", "max"} & set(c["reglas"]), c
        if c["tipo"] == "seleccion":
            assert len(c["reglas"]["options"]) >= 2, c
    for e in esquema["evidencias"]:
        assert e["tipo"] == "foto", e
    assert base["labor"] in dict(WorkType.LABORES)
    #  Algo que registrar: una plantilla vacia se cierra con un toque.
    assert esquema["campos"] or esquema["evidencias"]


def test_a2_los_codigos_del_catalogo_no_se_repiten():
    codigos = [b["codigo"] for b in P.CATALOGO_BASE]
    assert len(codigos) == len(set(codigos))


def test_a3_el_checklist_viaja_como_seleccion_y_vuelve_como_checklist():
    """No como booleano: la app da por completo un booleano sin tocar."""
    esquema = P.componer({"campos": [{"titulo": "Probado", "tipo": "checklist"}]})
    c = esquema["campos"][0]
    assert c["tipo"] == "seleccion"
    assert c["reglas"]["options"] == P.OPCIONES_CHECKLIST
    assert c["reglas"]["required"] is True

    definicion, motivos = P.leer_definicion(esquema)
    assert motivos == []
    assert definicion["campos"][0]["tipo"] == "checklist"


# ---------------------------------------------------------------------------
# B · la cadena: crear -> despacho -> orden -> lo que recibe la app
# ---------------------------------------------------------------------------

def test_b_crear_desde_el_catalogo_llega_a_despacho_y_a_una_orden(admin_client, org_a):
    r = admin_client.post(LISTA, {"base": "retiro_equipos"}, format="json")
    assert r.status_code == 201, r.content
    tipo_id = r.json()["id"]

    v = WorkTypeVersion.objects.get(work_type_id=tipo_id)
    assert v.estado == WorkTypeVersion.PUBLICADA
    assert v.version == 1 and v.schema_version == 1
    assert v.schema_hash and v.publicada_en

    ofrecidas = admin_client.get(DESPACHO).json()["plantillas"]
    mia = next(p for p in ofrecidas if p["codigo"] == "retiro_equipos")
    assert mia["labor"] == "trabajos"
    assert mia["id"] == str(v.id)

    r = admin_client.post(CREAR_ORDEN, {
        "work_type_version_id": mia["id"], "cliente_nombre": "Cliente prueba",
        "zona": "CENTRO"}, format="json")
    assert r.status_code in (200, 201), r.content
    orden = OrdenTrabajo.objects.get(org=org_a)
    assert orden.tipo_trabajo_version_id == v.id

    #  Y lo que la app recibe es el esquema que se compuso, no otro.
    detalle = admin_client.get(f"/api/campo/trabajos/{orden.id}/").json()
    assert detalle["schema"] == v.esquema


def test_b2_el_catalogo_dice_cual_ya_se_adopto(admin_client):
    admin_client.post(LISTA, {"base": "servicio_tv"}, format="json")
    cuerpo = admin_client.get(LISTA).json()
    adoptadas = {c["codigo"] for c in cuerpo["catalogo"] if c["adoptada"]}
    assert adoptadas == {"servicio_tv"}
    assert [p["codigo"] for p in cuerpo["propias"]] == ["servicio_tv"]


def test_b3_adoptar_dos_veces_es_409_y_no_crea_nada(admin_client, org_a):
    admin_client.post(LISTA, {"base": "servicio_tv"}, format="json")
    r = admin_client.post(LISTA, {"base": "servicio_tv"}, format="json")
    assert r.status_code == 409
    assert r.json()["error"] == "YA_EXISTE"
    assert WorkType.objects.filter(org=org_a).count() == 1


def test_b4_crear_desde_cero(admin_client):
    r = admin_client.post(LISTA, {"nombre": "Instalacion de camara",
                                  "labor": "trabajos",
                                  "definicion": _definicion_minima()},
                          format="json")
    assert r.status_code == 201, r.content
    assert r.json()["codigo"] == "instalacion_de_camara"


# ---------------------------------------------------------------------------
# C · publicar cambia lo que viene, no lo que ya salio
# ---------------------------------------------------------------------------

def test_c_al_publicar_pasan_todas_las_que_el_tecnico_no_termino(admin_client, org_a):
    """04/12/2026, el usuario: «que al actualizar algo en plantilla se aplique
    en todas las órdenes que la tengan cargada». Pasan las abiertas que el
    técnico no terminó, EMPEZADAS O NO. Lo respondido se conserva si sigue
    siendo válido; lo que la versión nueva no acepta se borra y se dice. La
    que el técnico ya terminó conserva su versión."""
    tipo_id = admin_client.post(LISTA, {"base": "trabajo_general"},
                                format="json").json()["id"]
    definicion = admin_client.get(_una(tipo_id)).json()["definicion"]
    definicion["campos"].append({"titulo": "Revisado", "tipo": "checklist", "obligatorio": False})
    assert admin_client.post(_publicar(tipo_id), {"definicion": definicion},
                             format="json").status_code == 200
    v2 = WorkTypeVersion.objects.get(work_type_id=tipo_id, version=2)
    revisado = next(c["id"] for c in v2.esquema["campos"] if c["titulo"] == "Revisado")
    for _ in range(4):
        admin_client.post(CREAR_ORDEN, {"work_type_version_id": str(v2.id)}, format="json")
    vale, no_vale, terminada, sin_empezar = OrdenTrabajo.objects.filter(org=org_a).order_by("numero")
    OrdenTrabajo.objects.filter(pk=vale.pk).update(
        datos={revisado: "Hecho"}, estado_operativo=OrdenTrabajo.EN_SITIO)
    OrdenTrabajo.objects.filter(pk=no_vale.pk).update(datos={revisado: "No aplica", "viejo": "x"})
    OrdenTrabajo.objects.filter(pk=terminada.pk).update(
        datos={revisado: "No aplica"}, estado_operativo=OrdenTrabajo.COMPLETADA_CAMPO)

    #  La versión nueva le quita el «No aplica» a «Revisado».
    definicion = admin_client.get(_una(tipo_id)).json()["definicion"]
    next(c for c in definicion["campos"] if c["titulo"] == "Revisado")["sin_no_aplica"] = True
    r = admin_client.post(_publicar(tipo_id), {"definicion": definicion}, format="json")
    assert r.status_code == 200, r.content
    assert r.json()["version"] == 3
    assert r.json()["ordenes_movidas"] == 3
    assert r.json()["ordenes_en_otra_version"] == 1
    assert r.json()["respuestas_borradas"] == [{"numero": no_vale.numero, "datos": ["Revisado"]}]

    for o in (vale, no_vale, terminada, sin_empezar):
        o.refresh_from_db()
    assert vale.tipo_trabajo_version.version == 3 and vale.datos == {revisado: "Hecho"}, \
        "lo que sigue valiendo se conserva"
    assert no_vale.tipo_trabajo_version.version == 3
    assert no_vale.datos == {"viejo": "x"}, \
        "se borra SOLO lo que la nueva no acepta; un dato que ya no existe se conserva"
    assert terminada.tipo_trabajo_version.version == 2 and terminada.datos == {revisado: "No aplica"}, \
        "la que el técnico terminó no se toca"
    assert sin_empezar.tipo_trabajo_version.version == 3
    ofrecida = next(p for p in admin_client.get(DESPACHO).json()["plantillas"]
                    if p["codigo"] == "trabajo_general")
    assert ofrecida["version"] == 3

    #  LO QUITADO QUEDA EN LA BITÁCORA DE LA ORDEN (revisión, 04/12/2026): con
    #  su valor, de qué versión a cuál. Sin esto se perdía sin rastro.
    from campo.models import EventoTrabajo
    ev = EventoTrabajo.objects.filter(orden=no_vale, tipo="plantilla_actualizada").get()
    assert ev.datos == {"de": 2, "a": 3, "quitadas": {revisado: "No aplica"}}
    assert EventoTrabajo.objects.filter(orden=vale, tipo="plantilla_actualizada").get().datos == \
        {"de": 2, "a": 3, "quitadas": {}}
    assert not EventoTrabajo.objects.filter(orden=terminada, tipo="plantilla_actualizada").exists()


def test_c2_guardar_sin_cambios_igual_mueve_las_que_quedaron_atras(admin_client, org_a):
    """Revisión, 04/12/2026: si la publicación falló a mitad de mover, la
    versión quedaba publicada y las órdenes que faltaban no se movían nunca:
    reintentar decía «No había cambios». Mover es idempotente y corre siempre."""
    from campo import plantillas as P

    tipo_id = admin_client.post(LISTA, {"base": "trabajo_general"},
                                format="json").json()["id"]
    v1 = WorkTypeVersion.objects.get(work_type_id=tipo_id)
    admin_client.post(CREAR_ORDEN, {"work_type_version_id": str(v1.id)}, format="json")
    definicion = admin_client.get(_una(tipo_id)).json()["definicion"]
    definicion["evidencias"].append({"titulo": "Fachada", "obligatorio": False})
    #  La versión 2 queda publicada SIN mover nada (como si hubiera fallado).
    P.publicar(v1.work_type, definicion)
    r = admin_client.post(_publicar(tipo_id), {"definicion": definicion}, format="json")
    assert r.status_code == 200, r.content
    assert r.json()["cambio"] is False
    assert r.json()["ordenes_movidas"] == 1
    assert OrdenTrabajo.objects.get(org=org_a).tipo_trabajo_version.version == 2


# ---------------------------------------------------------------------------
# D · publicar lo mismo no ensucia la historia
# ---------------------------------------------------------------------------

def test_d_publicar_sin_cambios_no_crea_version(admin_client):
    tipo_id = admin_client.post(LISTA, {"base": "trabajo_general"},
                                format="json").json()["id"]
    definicion = admin_client.get(_una(tipo_id)).json()["definicion"]

    r = admin_client.post(_publicar(tipo_id), {"definicion": definicion,
                                               "nombre": "Trabajo varios"},
                          format="json")
    assert r.json()["cambio"] is False
    assert r.json()["version"] == 1
    #  El nombre SI cambia: es del tipo, no de la version.
    assert r.json()["nombre"] == "Trabajo varios"
    assert WorkTypeVersion.objects.filter(work_type_id=tipo_id).count() == 1


def test_d2_tampoco_sobre_una_version_que_salio_de_publicar(admin_client):
    """La v1 la crea `crear()`; la v2, `publicar()`. Sin esta prueba, una v2
    sellada SIN hash pasaba: la comparacion nunca la reconocia como igual y
    cada «publicar» sin cambios creaba otra version (mutacion medida el
    13/10/2026, sobrevivia a todo lo demas)."""
    tipo_id = admin_client.post(LISTA, {"base": "trabajo_general"},
                                format="json").json()["id"]
    definicion = admin_client.get(_una(tipo_id)).json()["definicion"]
    definicion["evidencias"].append({"titulo": "Fachada", "obligatorio": False})

    assert admin_client.post(_publicar(tipo_id), {"definicion": definicion},
                             format="json").json()["version"] == 2
    r = admin_client.post(_publicar(tipo_id), {"definicion": definicion},
                          format="json").json()
    assert r["cambio"] is False
    assert r["version"] == 2
    assert WorkTypeVersion.objects.get(work_type_id=tipo_id, version=2).schema_hash


# ---------------------------------------------------------------------------
# E · ids estables
# ---------------------------------------------------------------------------

def test_e_renombrar_un_dato_conserva_su_id(admin_client):
    tipo_id = admin_client.post(LISTA, {"base": "trabajo_general"},
                                format="json").json()["id"]
    definicion = admin_client.get(_una(tipo_id)).json()["definicion"]
    id_antes = definicion["campos"][0]["id"]
    definicion["campos"][0]["titulo"] = "Que trabajo se hizo en la casa"

    admin_client.post(_publicar(tipo_id), {"definicion": definicion},
                      format="json")
    despues = admin_client.get(_una(tipo_id)).json()["definicion"]
    assert despues["campos"][0]["id"] == id_antes


def test_e2_dos_datos_con_el_mismo_titulo_no_comparten_id():
    esquema = P.componer({"campos": [{"titulo": "Serial"}, {"titulo": "Serial"}]})
    ids = [c["id"] for c in esquema["campos"]]
    assert len(set(ids)) == 2


# ---------------------------------------------------------------------------
# F · lo armado a mano no se pisa
# ---------------------------------------------------------------------------

def test_f_una_plantilla_con_booleano_no_se_edita_ni_se_pisa(admin_client, org_a):
    tipo = WorkType.objects.create(org=org_a, codigo="vieja", nombre="Vieja")
    WorkTypeVersion.objects.create(
        work_type=tipo, version=1, estado=WorkTypeVersion.PUBLICADA,
        esquema={"campos": [{"id": "ok", "titulo": "Quedo bien",
                             "tipo": "booleano", "reglas": {"required": True}}],
                 "evidencias": []})

    cuerpo = admin_client.get(_una(tipo.id)).json()
    assert cuerpo["editable"] is False
    assert cuerpo["definicion"] is None
    assert any("booleano" in m for m in cuerpo["por_que_no"])

    r = admin_client.post(_publicar(tipo.id),
                          {"definicion": _definicion_minima()}, format="json")
    assert r.status_code == 409
    assert WorkTypeVersion.objects.filter(work_type=tipo).count() == 1


def test_f2_texto_con_minimo_tampoco_se_abre():
    """La app compara el numero; el backend, el largo."""
    _, motivos = P.leer_definicion({"campos": [
        {"id": "s", "titulo": "Serial", "tipo": "texto",
         "reglas": {"required": True, "min": 5}}]})
    assert motivos


# ---------------------------------------------------------------------------
# G · lo que se rechaza
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("definicion,codigo", [
    ({"campos": [{"titulo": "Ok", "tipo": "booleano"}]}, "TIPO_NO_PERMITIDO"),
    ({"campos": [{"titulo": "Cuando", "tipo": "fecha"}]}, "TIPO_NO_PERMITIDO"),
    ({"campos": [{"titulo": "Uno", "tipo": "seleccion", "opciones": ["Si"]}]},
     "FALTAN_OPCIONES"),
    ({"campos": [{"titulo": "Pot", "tipo": "numero", "min": 5, "max": 1}]},
     "RANGO_INVERTIDO"),
    ({"campos": [{"titulo": "", "tipo": "texto"}]}, "FALTA_TITULO"),
    ({"campos": [], "evidencias": []}, "PLANTILLA_VACIA"),
    ({"campos": [{"titulo": "x"}], "duracion_estimada_minutos": 0},
     "DURACION_INVALIDA"),
])
def test_g_lo_que_no_se_puede_publicar(admin_client, definicion, codigo):
    tipo_id = admin_client.post(LISTA, {"base": "trabajo_general"},
                                format="json").json()["id"]
    r = admin_client.post(_publicar(tipo_id), {"definicion": definicion},
                          format="json")
    assert r.status_code == 400
    assert r.json()["error"] == codigo
    assert r.json()["detalle"]
    assert WorkTypeVersion.objects.filter(work_type_id=tipo_id).count() == 1


# ---------------------------------------------------------------------------
# H · permisos y aislamiento
# ---------------------------------------------------------------------------

def test_h_sin_rol_de_gestion_se_lee_pero_no_se_escribe(user_client, org_a):
    assert user_client.get(LISTA).status_code == 200
    r = user_client.post(LISTA, {"base": "servicio_tv"}, format="json")
    assert r.status_code == 403
    assert not WorkType.objects.filter(org=org_a).exists()


def test_h2_otra_empresa_no_la_ve_ni_la_publica(admin_client, org_b_client):
    tipo_id = admin_client.post(LISTA, {"base": "servicio_tv"},
                                format="json").json()["id"]

    assert org_b_client.get(LISTA).json()["propias"] == []
    assert org_b_client.get(_una(tipo_id)).status_code == 404
    #  Ni con rol: org_b_client es USER, asi que tampoco pasaria la puerta de
    #  gestion; lo que se afirma aca es que no existe para ella.
    assert WorkTypeVersion.objects.filter(work_type_id=tipo_id).count() == 1


def test_h3_desactivar_la_saca_de_despacho(admin_client):
    tipo_id = admin_client.post(LISTA, {"base": "servicio_tv"},
                                format="json").json()["id"]
    r = admin_client.patch(_una(tipo_id), {"activo": False}, format="json")
    assert r.status_code == 200 and r.json()["activo"] is False
    codigos = [p["codigo"] for p in admin_client.get(DESPACHO).json()["plantillas"]]
    assert "servicio_tv" not in codigos


# ---------------------------------------------------------------------------
# I · el backend acepta lo que el tecnico anota
# ---------------------------------------------------------------------------

def test_i_lo_que_anota_el_tecnico_pasa_el_validador_del_backend():
    esquema = P.componer({"campos": [
        {"titulo": "Nota", "tipo": "texto"},
        {"titulo": "Potencia", "tipo": "numero", "min": -28, "max": -8,
         "unidad": "dBm"},
        {"titulo": "Resultado", "tipo": "seleccion", "opciones": ["Bien", "Mal"]},
        {"titulo": "Probado", "tipo": "checklist"},
    ]})
    ids = [c["id"] for c in esquema["campos"]]

    #  Como lo manda la app: el numero llega como texto.
    limpios, errores = validar_campos_tecnicos(esquema, dict(zip(ids, [
        "cambio de conector", "-19.5", "Bien", "Hecho"])))
    assert errores == {}
    assert limpios[ids[1]] == -19.5

    _, errores = validar_campos_tecnicos(esquema, {ids[1]: "-40"})
    assert ids[1] in errores          # fuera de rango
    _, errores = validar_campos_tecnicos(esquema, {ids[3]: "Quizas"})
    assert ids[3] in errores          # fuera de las opciones del checklist


# ---------------------------------------------------------------------------
# I · asuntos y plazo  --  19/10/2026
# ---------------------------------------------------------------------------
# Lo que Despacho usa para llenar el formulario solo: el asunto del ticket
# elige la plantilla, y el plazo propone «para cuando». Son del TIPO, como la
# labor: se guardan aunque el formulario del tecnico no cambie.

def _nueva(admin_client, nombre):
    return admin_client.post(LISTA, {"nombre": nombre, "labor": "trabajos",
                                     "definicion": _definicion_minima()},
                             format="json").json()["id"]


def test_i_publicar_guarda_asuntos_y_plazo_sin_crear_version(admin_client):
    tipo_id = _nueva(admin_client, "Traslado")
    r = admin_client.post(_publicar(tipo_id), {
        "definicion": _definicion_minima(),
        "asuntos": ["Cambio De Domicilio", "  cambio de  domicilio ", "", "Traslado"],
        "plazo_dias": 3}, format="json")
    assert r.status_code == 200, r.content
    assert r.json()["cambio"] is False
    #  Repetidos (sin mayusculas ni espacios) y vacios se descartan.
    assert r.json()["asuntos"] == ["Cambio De Domicilio", "Traslado"]
    assert r.json()["plazo_dias"] == 3


def test_i2_no_mandarlos_no_los_borra_y_null_borra_el_plazo(admin_client):
    tipo_id = _nueva(admin_client, "Traslado")
    admin_client.post(_publicar(tipo_id), {"definicion": _definicion_minima(),
                                           "asuntos": ["Cambio De Domicilio"],
                                           "plazo_dias": 3}, format="json")
    r = admin_client.post(_publicar(tipo_id), {"definicion": _definicion_minima(),
                                               "nombre": "Traslado de servicio"},
                          format="json")
    assert r.json()["asuntos"] == ["Cambio De Domicilio"]
    assert r.json()["plazo_dias"] == 3
    r = admin_client.post(_publicar(tipo_id), {"definicion": _definicion_minima(),
                                               "plazo_dias": None}, format="json")
    assert r.json()["plazo_dias"] is None


def test_i3_un_asunto_va_en_una_sola_plantilla(admin_client):
    a = _nueva(admin_client, "Traslado")
    b = _nueva(admin_client, "Visita general")
    admin_client.post(_publicar(a), {"definicion": _definicion_minima(),
                                     "asuntos": ["Cambio De Domicilio"]},
                      format="json")
    r = admin_client.post(_publicar(b), {"definicion": _definicion_minima(),
                                         "asuntos": ["CAMBIO DE DOMICILIO"]},
                          format="json")
    assert r.status_code == 400, r.content
    assert "Traslado" in str(r.content.decode())
    assert WorkType.objects.get(pk=b).asuntos == []


@pytest.mark.parametrize("plazo", [-1, 61, "tres"])
def test_i4_un_plazo_fuera_de_rango_no_se_guarda(admin_client, plazo):
    tipo_id = _nueva(admin_client, "Traslado")
    r = admin_client.post(_publicar(tipo_id), {"definicion": _definicion_minima(),
                                               "plazo_dias": plazo}, format="json")
    assert r.status_code == 400, r.content
    assert WorkType.objects.get(pk=tipo_id).plazo_dias is None


# =============================================================================
#  EL CAMPO QUE SE LEE CON LA CAMARA  --  12/11/2026
# =============================================================================
#  El usuario, sobre las instalaciones: «al momento de digitar los datos hay
#  muchos errores, mala escritura del nombre, direcciones mal digitalizadas».
#  La app ya tiene lector de codigos --lo usa para materiales-- y no estaba
#  conectado a ningun campo del formulario.
#
#  Que un campo se pueda leer con la camara lo decide LA PLANTILLA, no la app:
#  un serial de ONU se lee de una etiqueta, «conta que paso» no se lee de
#  ninguna parte. Estas pruebas afirman que la bandera viaja, y que NO viaja
#  donde no corresponde -- el defecto simetrico es igual de malo, porque una
#  camara en cada campo de texto ensucia los formularios de todas las empresas.
def test_j1_un_texto_escaneable_lo_dice_en_el_esquema():
    esquema = P.componer({"campos": [
        {"titulo": "Serial de la ONU", "escaneable": True},
    ]})
    assert esquema["campos"][0]["escaneable"] is True


def test_j2_un_texto_cualquiera_NO_lo_dice():
    #  AUSENTE, no `False`: la app lee `campo['escaneable'] == true`, asi que
    #  una clave que no viaja es lo mismo que un `false` y ahorra bytes en
    #  cada formulario de cada orden. Lo que importa es que no aparezca sola.
    esquema = P.componer({"campos": [{"titulo": "Comentarios"}]})
    assert "escaneable" not in esquema["campos"][0]


def test_j3_en_un_numero_no_viaja_aunque_se_pida():
    #  Un numero no esta en ninguna etiqueta de codigo de barras. Si alguien lo
    #  marca, se ignora en vez de ensuciar el esquema con algo que la app no va
    #  a dibujar igual.
    esquema = P.componer({"campos": [
        {"titulo": "Metros de fibra", "tipo": "numero", "escaneable": True},
    ]})
    assert "escaneable" not in esquema["campos"][0]


def test_j4_en_una_seleccion_tampoco():
    esquema = P.componer({"campos": [
        {"titulo": "Que encontro", "tipo": "seleccion",
         "opciones": ["Una", "Otra"], "escaneable": True},
    ]})
    assert "escaneable" not in esquema["campos"][0]


def test_j5_la_bandera_no_cambia_nada_mas_del_campo():
    #  EL CONTROL: una bandera nueva que de paso moviera el tipo, el id o las
    #  reglas seria un cambio silencioso en plantillas que ya estan publicadas.
    sin = P.componer({"campos": [{"titulo": "Serial de la ONU"}]})["campos"][0]
    con = P.componer({"campos": [
        {"titulo": "Serial de la ONU", "escaneable": True},
    ]})["campos"][0]
    assert con.pop("escaneable") is True
    assert con == sin


# =============================================================================
#  LA VUELTA COMPLETA: lo que se publica tiene que poder volver a editarse
# =============================================================================
#  `leer_definicion` reconstruye la definicion EDITABLE desde el esquema
#  publicado, campo por campo. Lo que no vuelva por ahi SE PIERDE en el
#  proximo «Publicar» desde la pantalla -- sin error, sin aviso: publica bien y
#  la bandera desaparece.
#
#  Ya habia pasado con el rango bueno, y el codigo lo dice en su comentario:
#  «EL RANGO BUENO VUELVE A SALIR POR DONDE ENTRO». `escaneable` se agrego el
#  12/11/2026 sin esa vuelta, y se encontro antes de que mordiera: revisando
#  que pasos darle al usuario en la pantalla de plantillas. Habria sido
#  invisible hasta que alguien editara la plantilla por cualquier otro motivo.
def test_k1_la_camara_sobrevive_a_la_vuelta_COMPLETA():
    publicado = P.componer({"campos": [
        {"titulo": "Serial de la ONU", "escaneable": True},
    ]})
    definicion, motivos = P.leer_definicion(publicado)

    assert definicion is not None, motivos
    assert definicion["campos"][0].get("escaneable") is True, (
        "si no vuelve, el primer «Publicar» desde la pantalla la borra")

    #  Y LA VUELTA ENTERA: publicar lo que volvio tiene que dar lo mismo.
    assert P.componer(definicion)["campos"][0].get("escaneable") is True


def test_k2_un_texto_SIN_camara_no_la_gana_en_la_vuelta():
    #  El control. Una vuelta que agregara la bandera sola pondria cámaras en
    #  todos los campos de texto de todas las empresas al primer guardado.
    publicado = P.componer({"campos": [{"titulo": "Comentarios"}]})
    definicion, _ = P.leer_definicion(publicado)

    assert "escaneable" not in definicion["campos"][0]
    assert "escaneable" not in P.componer(definicion)["campos"][0]


def test_k3_la_vuelta_no_marca_la_plantilla_como_no_editable():
    #  Si `escaneable` cayera en «cosas que el editor no maneja», la pantalla
    #  mostraria «Ver» en vez de «Editar» y la empresa perderia el editor
    #  entero por una bandera.
    publicado = P.componer({"campos": [
        {"titulo": "Serial de la ONU", "escaneable": True},
        {"titulo": "Potencia", "tipo": "numero", "unidad": "dBm"},
    ]})
    definicion, motivos = P.leer_definicion(publicado)

    assert definicion is not None
    assert motivos == [], f"la plantilla dejo de ser editable por: {motivos}"


# =========================================================================== #
#  LOS BOTONES DE CADA PASO  --  26/11/2026
#
#  El usuario: «en cada paso al ultimo siempre sale ver contrato y reportar».
#  En que paso va cada uno lo dice la plantilla de cada empresa.
# =========================================================================== #
_DOS_PASOS = [{"titulo": "¿Hay puerto?", "paso": "Puerto y acceso"},
              {"titulo": "Contrato firmado", "tipo": "checklist", "paso": "Contrato y documentos"}]


def test_z1_los_BOTONES_DE_CADA_PASO_van_al_esquema_y_vuelven_al_editor():
    esquema = P.componer({"campos": _DOS_PASOS, "botones_por_paso": {
        "puerto y acceso": ["reportar"],                      # sin importar mayusculas
        "Contrato y documentos": ["contrato", "contrato"]}})  # repetido, una vez
    assert [p.get("botones") for p in esquema["pasos"]] == [["reportar"], ["contrato"]]
    definicion, motivos = P.leer_definicion(esquema)
    assert motivos == []
    assert definicion["botones_por_paso"] == {"Puerto y acceso": ["reportar"],
                                              "Contrato y documentos": ["contrato"]}


def test_z1b_el_recuadro_de_la_IP_va_como_un_boton_mas():
    esquema = P.componer({"campos": _DOS_PASOS, "botones_por_paso": {
        "Contrato y documentos": ["contrato", "ip"]}})
    assert esquema["pasos"][1]["botones"] == ["contrato", "ip"]


def test_z2_sin_botones_la_plantilla_queda_como_siempre():
    esquema = P.componer({"campos": _DOS_PASOS})
    assert all("botones" not in p for p in esquema["pasos"])
    assert "botones_por_paso" not in P.leer_definicion(esquema)[0]


@pytest.mark.parametrize("botones,codigo", [
    ({"No existe": ["contrato"]}, "PASO_INEXISTENTE"),
    ({"Puerto y acceso": ["llamar"]}, "BOTON_DESCONOCIDO"),
    ({"Puerto y acceso": "reportar"}, "DEFINICION_INVALIDA"),
    (["reportar"], "DEFINICION_INVALIDA"),
])
def test_z3_una_marca_que_la_app_no_mostraria_SE_RECHAZA(botones, codigo):
    with pytest.raises(P.ErrorPlantilla) as e:
        P.componer({"campos": _DOS_PASOS, "botones_por_paso": botones})
    assert e.value.codigo == codigo


@pytest.mark.parametrize("boton", P.BOTONES_DE_PASO)
def test_z3b_TODO_boton_que_ofrece_el_editor_PASA_EL_VALIDADOR(boton):
    """02/12/2026: «censo» se sumo a `BOTONES_DE_PASO` y el validador tenia
    su propia lista, escrita a mano. `componer` lo aceptaba y GUARDAR la
    plantilla lo rechazaba («tiene botones que la aplicacion no conoce»), en
    produccion, con el usuario delante. Las dos puertas tienen que decir lo
    mismo para cada boton."""
    from campo.services.validador import validar_esquema_plantilla
    esquema = P.componer({"campos": _DOS_PASOS, "botones_por_paso": {"Puerto y acceso": [boton]}})
    validar_esquema_plantilla(esquema)
    assert esquema["pasos"][0]["botones"] == [boton]


# =========================================================================== #
#  «MOSTRAR SOLO SI…»  --  02/12/2026
#
#  El usuario, probando el censo: «deberia salir apenas se presiona no en hay
#  puerto disponible en la caja».
# =========================================================================== #
_CON_PUERTO = [{"titulo": "¿Hay puerto disponible en la caja?", "tipo": "seleccion",
                "opciones": ["Sí", "No"], "paso": "Puerto y acceso"},
               {"titulo": "Precintos", "paso": "Puerto y acceso"},
               {"titulo": "Contrato firmado", "tipo": "checklist", "paso": "Contrato"}]


def _con_condicion(cond, botones=("reportar", "censo")):
    return P.componer({"campos": _CON_PUERTO,
                       "botones_por_paso": {"Puerto y acceso": list(botones)},
                       "condiciones_de_botones": {"Puerto y acceso": {"censo": cond}}})


def test_z5_la_condicion_va_al_esquema_POR_ID_y_vuelve_al_editor_POR_TITULO():
    from campo.services.validador import validar_esquema_plantilla
    esquema = _con_condicion({"campo": "¿hay puerto disponible en la caja?", "valor": " no "})
    paso = esquema["pasos"][0]
    campo_id = esquema["campos"][0]["id"]
    #  La respuesta se guarda ESCRITA COMO LA OPCION, no como la tipeo quien
    #  edita: la app compara contra lo que el tecnico toco.
    assert paso["botones_si"] == {"censo": {"campo": campo_id, "valor": "No"}}
    assert "botones_si" not in esquema["pasos"][1]
    validar_esquema_plantilla(esquema)
    definicion, motivos = P.leer_definicion(esquema)
    assert motivos == []
    assert definicion["condiciones_de_botones"] == {
        "Puerto y acceso": {"censo": {"campo": "¿Hay puerto disponible en la caja?",
                                      "valor": "No"}}}
    #  Y abrirla y guardarla sin tocar nada no la borra.
    assert P.componer(definicion)["pasos"][0]["botones_si"] == paso["botones_si"]


def test_z5b_sin_condicion_la_plantilla_queda_como_siempre():
    esquema = P.componer({"campos": _CON_PUERTO,
                          "botones_por_paso": {"Puerto y acceso": ["censo"]}})
    assert "botones_si" not in esquema["pasos"][0]
    assert "condiciones_de_botones" not in P.leer_definicion(esquema)[0]


@pytest.mark.parametrize("cond,botones,codigo", [
    ({"campo": "¿Hay puerto disponible en la caja?", "valor": "No"}, ("reportar",),
     "CONDICION_SIN_BOTON"),
    ({"campo": "No existe", "valor": "No"}, ("censo",), "CONDICION_DATO_INEXISTENTE"),
    ({"campo": "Precintos", "valor": "No"}, ("censo",), "CONDICION_DATO_SIN_OPCIONES"),
    ({"campo": "¿Hay puerto disponible en la caja?", "valor": "Tal vez"}, ("censo",),
     "CONDICION_VALOR_INEXISTENTE"),
    ({"campo": "", "valor": "No"}, ("censo",), "CONDICION_INCOMPLETA"),
    ({"campo": "¿Hay puerto disponible en la caja?", "valor": ""}, ("censo",),
     "CONDICION_INCOMPLETA"),
    ("No", ("censo",), "DEFINICION_INVALIDA"),
])
def test_z6_una_condicion_que_esconderia_el_boton_PARA_SIEMPRE_se_rechaza(cond, botones, codigo):
    with pytest.raises(P.ErrorPlantilla) as e:
        _con_condicion(cond, botones)
    assert e.value.codigo == codigo


def test_z6b_dos_datos_con_el_mismo_nombre_no_dejan_saber_cual_mirar():
    campos = _CON_PUERTO + [{"titulo": "¿Hay puerto disponible en la caja?", "tipo": "seleccion",
                             "opciones": ["Sí", "No"], "paso": "Contrato"}]
    with pytest.raises(P.ErrorPlantilla) as e:
        P.componer({"campos": campos, "botones_por_paso": {"Puerto y acceso": ["censo"]},
                    "condiciones_de_botones": {"Puerto y acceso": {"censo": {
                        "campo": "¿Hay puerto disponible en la caja?", "valor": "No"}}}})
    assert e.value.codigo == "CONDICION_DATO_AMBIGUO"


def test_z6c_un_paso_que_no_existe_se_rechaza():
    with pytest.raises(P.ErrorPlantilla) as e:
        P.componer({"campos": _CON_PUERTO, "condiciones_de_botones": {"Otro paso": {}}})
    assert e.value.codigo == "PASO_INEXISTENTE"


@pytest.mark.parametrize("romper", [
    lambda p, cid: p.update(botones_si={"onu": {"campo": cid, "valor": "No"}}),
    lambda p, cid: p.update(botones_si={"censo": {"campo": "inventado", "valor": "No"}}),
    lambda p, cid: p.update(botones_si={"censo": {"campo": cid, "valor": "Quizas"}}),
    lambda p, cid: p.update(botones_si={"censo": {"campo": ["x"], "valor": "No"}}),
    lambda p, cid: p.update(botones_si=["censo"]),
])
def test_z7_el_validador_de_siempre_dice_lo_mismo_que_el_editor(romper):
    from campo.services.validador import ValidationError as VE, validar_esquema_plantilla
    esquema = _con_condicion({"campo": "¿Hay puerto disponible en la caja?", "valor": "No"})
    romper(esquema["pasos"][0], esquema["campos"][0]["id"])
    with pytest.raises(VE):
        validar_esquema_plantilla(esquema)


def test_z4_el_validador_de_siempre_tampoco_deja_pasar_un_boton_desconocido():
    from campo.services.validador import ValidationError as VE, validar_esquema_plantilla
    esquema = P.componer({"campos": _DOS_PASOS})
    esquema["pasos"][0]["botones"] = ["borrar_todo"]
    with pytest.raises(VE, match="botones"):
        validar_esquema_plantilla(esquema)


# =========================================================================== #
#  UNA PLANTILLA ARMADA A MANO SE PUEDE EDITAR SIN PERDER NADA  --  03/12/2026
#
#  La de instalacion de Rapilink decia «No se edita acá: el reporte de
#  bloqueo pide datos propios» (lo puso `motivos_del_bloqueo`), y por eso no
#  podia recibir el «Mostrar solo si…». Ahora esos datos se conservan, y lo
#  que de verdad se perderia lo detecta un control que no depende de haberlo
#  previsto: rearmar y comparar.
# =========================================================================== #
def _a_mano():
    """Con las formas que dejan los comandos y la mano, no `componer`."""
    from campo.management.commands.motivos_del_bloqueo import campos_del_bloqueo
    return {
        "pasos": [{"id": "puerto", "titulo": "Puerto y acceso", "botones": ["reportar"]},
                  {"id": "equipo", "titulo": "Equipo"}],
        "campos": [
            {"id": "hay_puerto", "titulo": "¿Hay puerto disponible en la caja?",
             "tipo": "seleccion", "paso": "puerto", "obligatorio": True,
             #  `permitir_otro` deja las opciones en las dos claves.
             "opciones": ["Sí", "No"], "reglas": {"required": True, "options": ["Sí", "No"]}},
            {"id": "serial", "titulo": "Serial de la ONU", "tipo": "texto",
             "paso": "equipo", "escaneable": True, "reglas": {"required": True}},
        ],
        "evidencias": [{"id": "fachada", "titulo": "Fachada", "obligatorio": True,
                        "paso": "puerto"}],
        "seguimiento": {"bloqueo": {"campos": campos_del_bloqueo(
            ["Falta material", "Sin acceso al sitio"])}},
    }


def _version_a_mano(org, esquema=None):
    tipo = WorkType.objects.create(org=org, codigo="instalacion_a_mano",
                                   nombre="Instalación de fibra")
    WorkTypeVersion.objects.create(work_type=tipo, version=1,
                                   estado=WorkTypeVersion.PUBLICADA,
                                   esquema=esquema or _a_mano())
    return tipo


def test_r1_los_datos_propios_del_bloqueo_YA_NO_traban_el_editor():
    definicion, motivos = P.leer_definicion(_a_mano())
    assert motivos == []
    assert definicion["datos_de_reportes"] == {
        "bloqueo": ["Por qué no se puede seguir", "Contá qué pasó", "Qué se necesita del NOC"]}


def test_r2_poner_el_censo_SOLO_SI_conserva_el_bloqueo_tal_cual(admin_client, org_a):
    tipo = _version_a_mano(org_a)
    cuerpo = admin_client.get(_una(tipo.id)).json()
    assert cuerpo["editable"] is True, cuerpo.get("por_que_no")
    definicion = cuerpo["definicion"]
    definicion["botones_por_paso"]["Puerto y acceso"] = ["reportar", "censo"]
    definicion["condiciones_de_botones"] = {"Puerto y acceso": {"censo": {
        "campo": "¿Hay puerto disponible en la caja?", "valor": "No"}}}

    r = admin_client.post(_publicar(tipo.id), {"definicion": definicion}, format="json")
    assert r.status_code == 200, r.json()
    assert r.json()["version"] == 2
    nueva = WorkTypeVersion.objects.get(work_type=tipo, version=2).esquema
    assert nueva["seguimiento"]["bloqueo"]["campos"] == _a_mano()["seguimiento"]["bloqueo"]["campos"]
    puerto = next(p for p in nueva["pasos"] if p["titulo"] == "Puerto y acceso")
    assert puerto["botones_si"] == {"censo": {"campo": "hay_puerto", "valor": "No"}}
    #  Y la v2 se sigue pudiendo editar.
    assert admin_client.get(_una(tipo.id)).json()["editable"] is True


def test_r3_abrir_y_guardar_sin_tocar_nada_no_saca_version(admin_client, org_a):
    """Los ids de los pasos cambian (los arma `componer`), y da igual."""
    tipo = _version_a_mano(org_a)
    definicion = admin_client.get(_una(tipo.id)).json()["definicion"]
    r = admin_client.post(_publicar(tipo.id), {"definicion": definicion}, format="json")
    assert r.json()["cambio"] is False
    assert WorkTypeVersion.objects.filter(work_type=tipo).count() == 1


def test_r4_el_navegador_NO_puede_escribir_los_datos_de_un_reporte(admin_client, org_a):
    tipo = _version_a_mano(org_a)
    definicion = admin_client.get(_una(tipo.id)).json()["definicion"]
    definicion["datos_de_reportes"] = {"inicio": ["Inventado"]}
    definicion["seguimiento"] = {"inicio": {"campos": [{"id": "x", "tipo": "texto"}]}}
    definicion["evidencias"].append({"titulo": "Otra foto", "obligatorio": False})
    admin_client.post(_publicar(tipo.id), {"definicion": definicion}, format="json")
    nueva = WorkTypeVersion.objects.get(work_type=tipo, version=2).esquema
    assert "campos" not in nueva["seguimiento"]["inicio"]
    assert nueva["seguimiento"]["bloqueo"]["campos"][0]["id"] == "categoria"


@pytest.mark.parametrize("romper,se_nombra", [
    #  Una clave que el editor no conoce, en un paso.
    (lambda e: e["pasos"][0].update(descripcion="Mirar la caja"), "descripcion"),
    #  Un paso sin datos ni fotos: `componer` no lo armaria.
    (lambda e: e["pasos"].append({"id": "x", "titulo": "Firma"}), "pasos"),
    #  Una marca en un dato que el lector no devuelve.
    (lambda e: e["campos"][1].update(mascara="AAAA"), "mascara"),
])
def test_r5_lo_que_se_perderia_SIN_que_nadie_lo_previera_traba_y_se_nombra(romper, se_nombra):
    esquema = _a_mano()
    romper(esquema)
    definicion, motivos = P.leer_definicion(esquema)
    assert definicion is None
    assert len(motivos) == 1 and "cambiaria" in motivos[0] and se_nombra in motivos[0], motivos


@pytest.mark.parametrize("base", P.CATALOGO_BASE, ids=lambda b: b["codigo"])
def test_r6_lo_que_arma_el_editor_PASA_su_propio_control(base):
    """Sin esto, el control nuevo podria trabar plantillas que hoy se editan."""
    esquema = P.componer(P.definicion_de_base(base))
    assert P.leer_definicion(esquema)[1] == []
    #  Y con el bloqueo de `motivos_del_bloqueo` encima: el caso de produccion.
    from campo.management.commands.motivos_del_bloqueo import campos_del_bloqueo
    esquema.setdefault("seguimiento", {}).setdefault("bloqueo", {})["campos"] = \
        campos_del_bloqueo(["Falta material"])
    assert P.leer_definicion(esquema)[1] == []
