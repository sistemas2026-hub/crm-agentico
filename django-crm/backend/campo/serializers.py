# -*- coding: utf-8 -*-
"""Serializadores para la API REST del módulo campo."""

from __future__ import annotations

from rest_framework import serializers

from campo import material_habitual, puntos_de_tv
from campo.models import AsignacionTrabajo, EvidenciaTrabajo, OrdenTrabajo, WorkType, WorkTypeVersion
from campo.services.validador import devolucion_vigente


class WorkTypeVersionEsquemaSerializer(serializers.ModelSerializer):
    codigo = serializers.CharField(source="work_type.codigo", read_only=True)
    nombre = serializers.CharField(source="work_type.nombre", read_only=True)

    class Meta:
        model = WorkTypeVersion
        fields = [
            "codigo",
            "nombre",
            "version",
            "schema_version",
            "estado",
            "esquema",
            "schema_hash",
            "publicada_en",
        ]


def _valida_una_persona(obj: OrdenTrabajo) -> bool:
    """Si esta orden, al terminarla, la revisa una PERSONA antes de cerrarse
    (`campo/instalacion.py`): el tecnico la ENVIA A VALIDACION y, aprobada,
    FINALIZA el trabajo entregandola al cliente (27/11/2026).

    La empresa lo pide (`validar_antes_de_activar`) y la orden es de las que
    llevan contrato: labor «instalacion» (el mismo criterio con el que la app
    ofrece el contrato) o ya tiene uno firmado. No exige el contrato porque la
    app lo pregunta ANTES de firmarlo, para nombrar el boton del final.

    Nunca levanta: este dato no puede tumbar el detalle de la orden. Ante la
    duda dice que no, y la entrega igual la decide el servidor al confirmarla
    (`InstalacionEntregadaView`)."""
    from campo.contrato import vigente_de

    try:
        if not _config_de_contrato(obj).get("validar_antes_de_activar"):
            return False
        labor = getattr(obj.tipo_trabajo_version.work_type, "labor", "") or ""
        return labor == "instalacion" or vigente_de(obj) is not None
    except Exception:                                            # noqa: BLE001
        return False


def _config_de_contrato(obj: OrdenTrabajo) -> dict:
    """La configuracion de contrato de la empresa de la orden, UNA vez por
    orden: la leen `_valida_una_persona` y `_la_onu_antes_de_enviar`, y el
    detalle se pide por cada orden en cada sincronizacion del telefono."""
    guardada = getattr(obj, "_config_de_contrato", None)
    if guardada is None:
        from campo.contrato import configuracion_de

        guardada = configuracion_de(obj.org)
        obj._config_de_contrato = guardada
    return guardada


def _la_onu_antes_de_enviar(obj: OrdenTrabajo) -> dict:
    """`{pide_activar_onu, onu_activada}` (06/12/2026): si la app exige activar
    la ONU antes de enviar esta orden a validacion, y si ya quedo activada.
    Ver `campo/onu_antes_de_enviar.py`.

    Nunca levanta: este dato no puede tumbar el detalle de la orden. Ante la
    duda no la pide, que es no frenar al tecnico."""
    from campo import onu_antes_de_enviar

    try:
        return onu_antes_de_enviar.para_la_app(obj, _config_de_contrato(obj))
    except Exception:                                            # noqa: BLE001
        return {"pide_activar_onu": False, "onu_activada": False}


def _origen(obj: OrdenTrabajo) -> dict:
    """De donde salio la orden: que sistema la pidio y con que referencia."""
    return {
        "sistema": obj.origen_sistema,
        "tipo": obj.origen_tipo,
        "ref": obj.origen_ref,
    }


def _cliente(obj: OrdenTrabajo) -> dict:
    """
    El cliente y como llegar hasta el.

    `detalle_acceso` no es un adorno: con la direccion sola el tecnico llega al
    edificio y no al apartamento.
    """
    return {
        "nombre": obj.cliente_nombre,
        "telefono": obj.cliente_telefono,
        "direccion": obj.cliente_direccion,
        "detalle_acceso": obj.cliente_detalle_acceso,
        # A quien mas llamar si el cliente no esta. Van siempre --aunque esten
        # vacios-- porque la app distingue «no hay contacto alterno» de «la
        # version vieja del servidor no lo manda», y eso ultimo se ve igual que
        # lo primero si la clave falta.
        "contacto_alterno_nombre": obj.contacto_alterno_nombre,
        "contacto_alterno_telefono": obj.contacto_alterno_telefono,
        "id_abonado": obj.cliente_id_abonado,
        "lat": obj.gps_lat,
        "lng": obj.gps_lng,
    }


def _compromiso(obj: OrdenTrabajo) -> dict:
    """
    Cuando hay que estar y hasta cuando hay tiempo.

    `programada_para` es un instante; la ventana es lo que se le prometio al
    cliente ("entre 9 y 11"), y `sla_vence_en` es el compromiso de la empresa.
    Son tres cosas distintas y la aplicacion las muestra distinto.
    """
    return {
        "programada_para": obj.programada_para,
        "ventana_inicio": obj.ventana_inicio,
        "ventana_fin": obj.ventana_fin,
        "sla_vence_en": obj.sla_vence_en,
        #  El lugar que le dio el Supervisor en el dia de su cuadrilla
        #  (29/10/2026, `campo.orden_del_dia`), con el dia al que se refiere: la
        #  app lo sigue solo si es el de hoy.
        "orden_del_dia": obj.orden_del_dia,
        "orden_del_dia_fecha": obj.orden_del_dia_fecha,
    }


def _asunto(serializer, obj: OrdenTrabajo) -> str:
    """
    El asunto del ticket del que nacio, como se ve: «No Tiene Internet».

    Vacio si no nacio de un ticket. Va siempre, aunque este vacio: la app
    distingue «no tiene asunto» de «el servidor viejo no lo manda». La lista lo
    calcula de una vez para todas (`context["asuntos"]`); el detalle, para la
    suya (29/10/2026: la tarjeta de la app, igual que la de Programacion).
    """
    from campo.niveles import asuntos_de_las_ordenes

    asuntos = serializer.context.get("asuntos")
    if asuntos is None:
        asuntos = asuntos_de_las_ordenes(obj.org_id, [obj])
    return asuntos.get(obj.id, "")


def _cuadrilla(obj: OrdenTrabajo) -> list[dict]:
    """
    Quienes van al trabajo, con su rol.

    El tecnico principal ya viaja aparte por compatibilidad; esto agrega al
    resto, que hasta ahora no salia de la base: un ayudante asignado era
    invisible para la aplicacion.
    """
    return [
        {
            "profile_id": str(a.profile_id),
            "nombre": a.profile.user.name or a.profile.user.email,
            "rol": a.rol,
            #  La etiqueta del catalogo, no una traduccion en el cliente. 'rol'
            #  se conserva porque es la clave con la que la aplicacion decide;
            #  'rol_display' es lo unico que se muestra. Sale de
            #  'get_rol_display()', que lee los 'choices' del modelo -- si el
            #  catalogo se vuelve a abrir, esto devuelve el valor crudo y se
            #  nota.
            "rol_display": a.get_rol_display(),
            "es_principal": a.es_principal,
            "asignado_en": a.asignado_en.isoformat(),
        }
        for a in obj.asignaciones.select_related("profile__user").order_by(
            "-es_principal", "asignado_en"
        )
    ]


class EvidenciaTrabajoSerializer(serializers.ModelSerializer):
    class Meta:
        model = EvidenciaTrabajo
        fields = [
            "id",
            "requisito_id",
            "storage_key",
            "nombre_original",
            "mime_type",
            "bytes",
            "sha256",
            "estado_archivo",
            "capturada_en_cliente",
            "recibida_en_servidor",
            "metadatos_captura",
        ]


class OrdenTrabajoListSerializer(serializers.ModelSerializer):
    tipo = serializers.SerializerMethodField()
    cliente = serializers.SerializerMethodField()
    tecnico_principal = serializers.SerializerMethodField()
    origen = serializers.SerializerMethodField()
    compromiso = serializers.SerializerMethodField()
    asunto = serializers.SerializerMethodField()

    class Meta:
        model = OrdenTrabajo
        fields = [
            "id",
            "numero",
            "revision",
            "vuelta",
            "tipo",
            "cliente",
            "tecnico_principal",
            "origen",
            "prioridad",
            "zona",
            "resumen",
            "asunto",
            "compromiso",
            "estado_operativo",
            "estado_validacion",
            "programada_para",
            "iniciada_en",
            "created_at",
        ]

    def get_origen(self, obj: OrdenTrabajo) -> dict:
        return _origen(obj)

    def get_compromiso(self, obj: OrdenTrabajo) -> dict:
        return _compromiso(obj)

    def get_asunto(self, obj: OrdenTrabajo) -> str:
        return _asunto(self, obj)

    def get_tipo(self, obj: OrdenTrabajo) -> dict:
        v = obj.tipo_trabajo_version
        return {
            "codigo": v.work_type.codigo,
            "nombre": v.work_type.nombre,
            "version": v.version,
        }

    def get_cliente(self, obj: OrdenTrabajo) -> dict:
        return _cliente(obj)

    def get_tecnico_principal(self, obj: OrdenTrabajo) -> dict | None:
        tec = obj.tecnico_principal
        if not tec:
            return None
        #  'str' y no el UUID crudo. Sobre HTTP no cambia nada -- el renderer
        #  de DRF ya lo serializaba a texto -- pero el cuerpo se GUARDA tal
        #  cual en 'MutacionIdempotente', y ahi un UUID no es JSON. Hasta
        #  M03-F-B, cualquier POST a /asignar/ con cabecera 'Idempotency-Key'
        #  reventaba por esto; no se veia porque ninguna prueba la enviaba a
        #  este endpoint.
        #
        #  RESTAURADO: 59cf2a6 quito el str() y este comentario a la vez, en
        #  los DOS serializers, y el fallo volvio tal como esta descrito
        #  arriba -- 'Object of type UUID is not JSON serializable' al guardar
        #  el cuerpo de la respuesta. El decorador de idempotencia no cambio;
        #  cambio lo que se le da para guardar.
        return {
            "id": str(tec.id),
            "nombre": tec.user.name or tec.user.email,
        }


class OrdenTrabajoDetailSerializer(serializers.ModelSerializer):
    tipo = serializers.SerializerMethodField()
    cliente = serializers.SerializerMethodField()
    schema = serializers.SerializerMethodField()
    evidencias = EvidenciaTrabajoSerializer(many=True, read_only=True)
    tecnico_principal = serializers.SerializerMethodField()
    origen = serializers.SerializerMethodField()
    cuadrilla = serializers.SerializerMethodField()
    correccion = serializers.SerializerMethodField()
    compromiso = serializers.SerializerMethodField()
    asunto = serializers.SerializerMethodField()

    class Meta:
        model = OrdenTrabajo
        fields = [
            "id",
            "numero",
            "revision",
            "vuelta",
            "tipo",
            "cliente",
            "tecnico_principal",
            "cuadrilla",
            "origen",
            "prioridad",
            "zona",
            "resumen",
            "asunto",
            "compromiso",
            "requisitos_seguridad",
            "contexto",
            "correccion",
            "diagnostico_previo",
            "schema",
            "datos",
            "evidencias",
            "estado_operativo",
            "estado_validacion",
            "programada_para",
            "iniciada_en",
            "completada_campo_en",
            "cerrada_en",
            "created_at",
            "updated_at",
        ]

    def get_origen(self, obj: OrdenTrabajo) -> dict:
        return _origen(obj)

    def get_cuadrilla(self, obj: OrdenTrabajo) -> list[dict]:
        return _cuadrilla(obj)

    def get_compromiso(self, obj: OrdenTrabajo) -> dict:
        return _compromiso(obj)

    def get_asunto(self, obj: OrdenTrabajo) -> str:
        return _asunto(self, obj)

    def get_correccion(self, obj: OrdenTrabajo) -> dict | None:
        """
        Que hay que rehacer, cuando la orden viene devuelta.

        Es 'null' mientras nadie la haya devuelto. Cuando el supervisor la
        devuelve, el tecnico recibe la lista de requisitos y la observacion en
        la misma respuesta que la orden: antes esto vivia solo en la bitacora
        del servidor y se averiguaba por telefono.
        """
        devolucion = devolucion_vigente(obj)
        if devolucion is None:
            return None
        return {
            "vuelta": devolucion["vuelta"],
            "requisitos": devolucion["requisitos"],
            "observacion": devolucion["observacion"],
            "devuelta_en": devolucion["devuelta_en"],
        }

    def get_tipo(self, obj: OrdenTrabajo) -> dict:
        v = obj.tipo_trabajo_version
        return {
            "codigo": v.work_type.codigo,
            "nombre": v.work_type.nombre,
            "version": v.version,
            "schema_version": v.schema_version,
            "schema_hash": v.schema_hash,
            #  La labor (instalacion, correctivo...). La app la usa para
            #  ofrecer el contrato del cliente solo donde hay uno que firmar.
            "labor": getattr(v.work_type, "labor", "") or "",
            #  SI ESTA ORDEN LA VALIDA UNA PERSONA ANTES DE CERRARSE (27/11/2026).
            #  Lo decide el servidor (`instalacion.requiere_validacion_humana`).
            #  La app lo adivinaba por el CODIGO de la plantilla («contiene
            #  instalacion»), y en produccion la de instalaciones se llama
            #  `traslado_servicio`: el tecnico nunca veia el boton para entregar
            #  y el ticket no se cerraba (OT-501).
            "valida_una_persona": _valida_una_persona(obj),
            #  LA ONU SE ACTIVA ANTES DE ENVIAR A VALIDACION (06/12/2026): si la
            #  app lo exige en esta orden y si ya quedo activada. Lo decide el
            #  servidor, por lo mismo que lo de arriba: la app no adivina.
            **_la_onu_antes_de_enviar(obj),
            # Los pasos del procedimiento ya venian con la plantilla y nadie
            # los entregaba: la aplicacion los dibujaba de ejemplo.
            "pasos": v.esquema.get("pasos", []),
            # EL MATERIAL QUE SE PRECARGA (26/11/2026): la app lo trae puesto
            # en «Material utilizado» y el tecnico lo ajusta. Es de la empresa
            # para este tipo de trabajo, no de la version.
            "material_habitual": material_habitual.de_tipo(obj.org, v.work_type),
            # LOS PUNTOS DE TV (26/11/2026): con esto la app calcula, sin señal,
            # los conectores, el spliter y el cable. Nulo si no aplica.
            "puntos_de_tv": puntos_de_tv.de_tipo(obj.org, v.work_type),
        }

    def get_cliente(self, obj: OrdenTrabajo) -> dict:
        return _cliente(obj)

    def get_schema(self, obj: OrdenTrabajo) -> dict:
        return obj.tipo_trabajo_version.esquema

    def get_tecnico_principal(self, obj: OrdenTrabajo) -> dict | None:
        tec = obj.tecnico_principal
        if not tec:
            return None
        #  'str' y no el UUID crudo. Sobre HTTP no cambia nada -- el renderer
        #  de DRF ya lo serializaba a texto -- pero el cuerpo se GUARDA tal
        #  cual en 'MutacionIdempotente', y ahi un UUID no es JSON. Hasta
        #  M03-F-B, cualquier POST a /asignar/ con cabecera 'Idempotency-Key'
        #  reventaba por esto; no se veia porque ninguna prueba la enviaba a
        #  este endpoint.
        #
        #  RESTAURADO: 59cf2a6 quito el str() y este comentario a la vez, en
        #  los DOS serializers, y el fallo volvio tal como esta descrito
        #  arriba -- 'Object of type UUID is not JSON serializable' al guardar
        #  el cuerpo de la respuesta. El decorador de idempotencia no cambio;
        #  cambio lo que se le da para guardar.
        return {
            "id": str(tec.id),
            "nombre": tec.user.name or tec.user.email,
        }


class AccionOperativaSerializer(serializers.Serializer):
    accion = serializers.CharField(max_length=64)
    client_mutation_id = serializers.CharField(max_length=128, required=False, allow_blank=True)
    client_time = serializers.DateTimeField(required=False)
    metadatos = serializers.DictField(required=False, default=dict)


class GuardarDatosSerializer(serializers.Serializer):
    revision_base = serializers.IntegerField(min_value=1)
    valores = serializers.DictField()
    client_mutation_id = serializers.CharField(max_length=128, required=False, allow_blank=True)


class RegistroEvidenciaSerializer(serializers.Serializer):
    requisito_id = serializers.CharField(max_length=64)
    #: A que reporte de la bitacora pertenece la foto. Vacio = evidencia del
    #: checklist de la orden, que es como funciono hasta la Fase 4.
    evento_id = serializers.UUIDField(required=False, allow_null=True)
    nombre = serializers.CharField(max_length=255)
    mime_type = serializers.CharField(max_length=128)
    bytes = serializers.IntegerField(min_value=0)
    sha256 = serializers.CharField(max_length=64)
    capturada_en_cliente = serializers.DateTimeField(required=False, allow_null=True)
    metadatos_captura = serializers.DictField(required=False, default=dict)
    client_mutation_id = serializers.CharField(max_length=128, required=False, allow_blank=True)


# =============================================================================
#  DESPACHO  --  lo que la oficina manda para crear, asignar y validar
# =============================================================================
#
# Ninguno acepta 'org' ni 'profile'. Los dos salen de la sesion: son
# exactamente los campos con los que se cruza un tenant si se leen del cuerpo.


class CrearOrdenSerializer(serializers.Serializer):
    """Alta de una orden, con o sin caso detras."""

    work_type_version_id = serializers.UUIDField()
    # Vacio = orden manual (preventivo, inspeccion, obra). Con valor = nace de
    # un caso del CRM y hereda su ficha tecnica congelada.
    case_id = serializers.CharField(required=False, allow_blank=True, default="")
    cliente_nombre = serializers.CharField(required=False, allow_blank=True, default="",
                                        max_length=255)
    cliente_telefono = serializers.CharField(required=False, allow_blank=True, default="",
                                          max_length=64)
    cliente_direccion = serializers.CharField(required=False, allow_blank=True, default="",
                                           max_length=255)
    gps_lat = serializers.FloatField(required=False, allow_null=True)
    gps_lng = serializers.FloatField(required=False, allow_null=True)
    programada_para = serializers.DateTimeField(required=False, allow_null=True)
    # La franja que se le promete al cliente y el compromiso de la empresa.
    ventana_inicio = serializers.DateTimeField(required=False, allow_null=True)
    ventana_fin = serializers.DateTimeField(required=False, allow_null=True)
    sla_vence_en = serializers.DateTimeField(required=False, allow_null=True)
    prioridad = serializers.ChoiceField(
        choices=[p[0] for p in OrdenTrabajo.PRIORIDADES],
        required=False,
        default=OrdenTrabajo.PRIORIDAD_MEDIA,
    )
    #  LOS LARGOS SE VALIDAN ACA, con un mensaje, y no en la base con un 500.
    #  Antes ningun campo de texto tenia `max_length` y un texto largo llegaba
    #  a Postgres, que rechazaba el guardado entero (13/10/2026). Los topes son
    #  los de las columnas; `resumen` es texto y se acota por sentido comun.
    zona = serializers.CharField(required=False, allow_blank=True, default="",
                                 max_length=128)
    resumen = serializers.CharField(required=False, allow_blank=True, default="",
                                    max_length=2000)
    cliente_detalle_acceso = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=255
    )
    cliente_id_abonado = serializers.CharField(
        required=False, allow_blank=True, default=""
    )
    requisitos_seguridad = serializers.ListField(
        child=serializers.CharField(), required=False, default=list
    )
    # A quien se le asigna de entrada. Opcional: una orden puede quedar sin
    # asignar esperando que alguien la tome, y esa es una columna util en la
    # bandeja del supervisor.
    tecnico_profile_id = serializers.UUIDField(required=False, allow_null=True)
    #  La cuadrilla del dia elegida al despachar (13/10/2026). Le llega a sus
    #  integrantes con cuenta, como al publicar el reparto.
    jornada_id = serializers.UUIDField(required=False, allow_null=True)


class AsignarSerializer(serializers.Serializer):
    """
    A quien se le pone la orden. El 'rol' viaja por CATALOGO CERRADO -- F-4.

    Era un CharField, y por eso la API aceptaba y persistia cualquier cadena:
    el modelo declara 'choices', pero Django solo los valida en formularios y
    admin, nunca al guardar, y nadie llamaba a full_clean(). El catalogo se
    habia cerrado en el modelo el 15/09/2026 y la puerta de entrada habia
    quedado abierta -- medido en M03-F-A.1.

    'allow_blank' se conserva: la vista ya traduce "" a 'tecnico', y quitarlo
    romperia a un cliente que hoy manda el campo vacio.

    RESTAURADO: 59cf2a6 lo devolvio a CharField y la puerta quedo abierta otra
    vez. La validacion vive AQUI, no en el modelo -- 'choices' en el campo del
    modelo no valida en save(), asi que la migracion 0011 sola no la repone.
    """

    profile_id = serializers.UUIDField()
    rol = serializers.ChoiceField(
        choices=AsignacionTrabajo.ROLES_CUADRILLA,
        required=False, allow_blank=True, default=AsignacionTrabajo.TECNICO)
    motivo = serializers.CharField(required=False, allow_blank=True, default="")


class ValidarSerializer(serializers.Serializer):
    """Aprobar, o devolver diciendo QUE hay que rehacer."""

    decision = serializers.ChoiceField(choices=["aprobar", "requerir_correccion"])
    observacion = serializers.CharField(required=False, allow_blank=True, default="")
    requisitos_a_corregir = serializers.ListField(
        child=serializers.CharField(), required=False, default=list)

    def validate(self, attrs):
        # Una devolucion sin requisitos deja al tecnico adivinando, y ademas el
        # checklist no exigiria nada nuevo: la orden volveria a completarse sin
        # que nadie corrija nada.
        if attrs["decision"] == "requerir_correccion" and not attrs.get(
                "requisitos_a_corregir"):
            raise serializers.ValidationError({
                "requisitos_a_corregir":
                    "Hay que decir que se devuelve. Una devolucion sin "
                    "requisitos no exige nada nuevo al completar."})
        return attrs


# ===========================================================================
#  RESTAURADOS  --  los siete se fueron en 59cf2a6 ("La bodega existe"), que
#  reescribio este archivo (149 lineas nuevas, 179 borradas) al agregar los
#  serializers de materiales. Sin ellos, 'campo/despacho_views.py' no se puede
#  ni importar, y toda la app de campo responde 500.
# ===========================================================================

class ProgramarSerializer(serializers.Serializer):
    """
    Lo que entra al programar una orden  --  paso M03-B.

    NO declara 'org' ni 'organization_id'. Es la misma decision que A-3.3:
    lo que el cliente no debe elegir, no se declara. La organizacion sale de
    la sesion ya validada, asi que un 'organization_id' en el cuerpo no tiene
    donde aterrizar -- no se ignora despues, no llega a existir.

    Tampoco declara 'estado': la linea nace 'planificada' y el estado
    operativo de la orden no lo toca esta operacion.
    """

    programacion_semanal_id = serializers.UUIDField()
    programada_para = serializers.DateTimeField()
    #  M03-D3: agregar una orden a un plan YA PUBLICADO es una adicion formal
    #  y exige causa. Sobre un borrador siguen siendo opcionales -- la conducta
    #  que M03-B dejo validada no cambia.
    causa = serializers.CharField(required=False, allow_blank=True, default="")
    motivo = serializers.CharField(required=False, allow_blank=True,
                                   default="", max_length=255)
    zona = serializers.CharField(required=False, allow_blank=True, default="")
    prioridad = serializers.IntegerField(required=False, min_value=0,
                                         max_value=32767, allow_null=True,
                                         default=None)
    secuencia = serializers.IntegerField(required=False, min_value=0,
                                         max_value=32767, allow_null=True,
                                         default=None)

class ReprogramarSerializer(serializers.Serializer):
    """
    Lo que entra al reprogramar  --  paso M03-D3.

    NO declara 'org' ni 'organization_id': la organizacion sale de la sesion ya
    validada, asi que un 'organization_id' en el cuerpo no tiene donde
    aterrizar -- no se ignora despues, no llega a existir.

    'causa' pertenece al catalogo cerrado de NovedadOperativa y se valida en el
    servicio, no aca: la lista vive en el modelo y duplicarla en un serializer
    seria dos catalogos que se desincronizan.
    """

    programacion_semanal_id = serializers.UUIDField()
    programada_para = serializers.DateTimeField()
    causa = serializers.CharField(required=False, allow_blank=True, default="")
    motivo = serializers.CharField(required=False, allow_blank=True,
                                   default="", max_length=255)
    contexto = serializers.DictField(required=False, default=dict)

class ContingenciaSerializer(serializers.Serializer):
    """
    Lo que entra al registrar una contingencia  --  paso M03-D3.

    No lleva fecha: una contingencia NO propone una fecha nueva. Registra que
    un trabajo en curso se complico, y por que.
    """

    causa = serializers.CharField()
    motivo = serializers.CharField(required=False, allow_blank=True,
                                   default="", max_length=255)
    contexto = serializers.DictField(required=False, default=dict)

class AgregarIntegranteSerializer(serializers.Serializer):
    """Sumar a alguien a la cuadrilla. NO declara 'es_principal' a proposito:
    mover el principal es otra operacion. Lo que el cliente no debe elegir, no
    se declara -- misma decision que 'ProgramarSerializer' en M03-B."""

    profile_id = serializers.UUIDField()
    rol = serializers.ChoiceField(
        choices=AsignacionTrabajo.ROLES_CUADRILLA,
        required=False, allow_blank=True, default=AsignacionTrabajo.TECNICO)
    motivo = serializers.CharField(required=False, allow_blank=True, default="")

class CambiarPrincipalSerializer(serializers.Serializer):
    """Quien pasa a responder por la orden. Tiene que estar ya en la cuadrilla."""

    profile_id = serializers.UUIDField()
    motivo = serializers.CharField(required=False, allow_blank=True, default="")

class RetirarIntegranteSerializer(serializers.Serializer):
    """
    Quien sale, y -- si es la persona principal y quedan otros -- quien queda
    a cargo, EN LA MISMA OPERACION (decision A de M03-F-A.3).

    'nuevo_principal_id' es opcional en el esquema y obligatorio en la regla:
    se exige solo cuando hace falta, igual que '_validar_causa(exigida=...)'
    en M03. Un esquema que lo hiciera siempre obligatorio impediria retirar al
    ultimo integrante, que es un caso legitimo.
    """

    profile_id = serializers.UUIDField()
    nuevo_principal_id = serializers.UUIDField(required=False, allow_null=True)
    motivo = serializers.CharField(required=False, allow_blank=True, default="")

class DesasignarSerializer(serializers.Serializer):
    """Dejar la orden sin nadie. 0 integrantes es un estado valido (F-2)."""

    motivo = serializers.CharField(required=False, allow_blank=True, default="")


class MoverLaOrdenSerializer(serializers.Serializer):
    """A quien pasa la orden, y por que.

    EL MOTIVO ES OBLIGATORIO, al reves que en `AsignarSerializer`. Un
    movimiento de trabajo entre personas es lo unico de esta familia que
    despues nadie puede reconstruir: el evento guarda quien la tenia y quien
    la recibe, pero no por que, y ese «por que» es lo que una persona lee
    cuando revisa la bitacora un mes despues. Medido en la devolucion al
    tecnico, que ya lo exige por la misma razon.
    """

    profile_id = serializers.UUIDField()
    motivo = serializers.CharField(allow_blank=False, trim_whitespace=True,
                                   max_length=200)
