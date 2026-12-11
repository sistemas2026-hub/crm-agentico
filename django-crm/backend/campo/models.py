# -*- coding: utf-8 -*-
"""Modelos del dominio Campo para operaciones de cuadrillas y app móvil."""

from __future__ import annotations

import hashlib
import json
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from common.base import BaseModel
from common.models import Org, Profile


class WorkType(BaseModel):
    """Catálogo de tipos de trabajo configurados por organización."""

    org = models.ForeignKey(Org, on_delete=models.CASCADE, related_name="work_types")
    codigo = models.CharField(max_length=64)
    nombre = models.CharField(max_length=128)
    activo = models.BooleanField(default=True)

    #: A QUE LABOR PERTENECE ESTE TIPO DE TRABAJO.
    #
    # Una cuadrilla se pone cada dia en una labor --instalacion, correctivo o
    # trabajos-- y hasta el 08/10/2026 el reparto la IGNORABA: la palabra
    # `labor` no aparecia ni una vez en `reparto.py`, asi que una cuadrilla
    # puesta en correctivo podia recibir instalaciones. La zona si era dura;
    # esto no existia.
    #
    # El cruce no se puede adivinar desde plataforma: cada empresa nombra sus
    # tipos ('ftth', 'soporte', 'retiro'...) y ningun codigo dice a que labor
    # corresponde. Por eso se DECLARA, igual que los barrios se mapean a zonas.
    #
    # VACIO SIGNIFICA SIN CLASIFICAR, Y NO SE REPARTE. Es el mismo criterio que
    # la zona: lo que no se puede rutear bien no se rutea, y aparece nombrado
    # en el aviso de la madrugada. Repartirlo igual lo mandaria a cualquier
    # cuadrilla; esconderlo lo dejaria sin hacer sin que nadie lo note.
    INSTALACION = "instalacion"
    CORRECTIVO = "correctivo"
    TRABAJOS = "trabajos"
    LABORES = (
        (INSTALACION, "Instalacion"),
        (CORRECTIVO, "Correctivo"),
        (TRABAJOS, "Trabajos"),
    )
    #  Sin `choices` desde el 20/10/2026: las labores son de cada empresa
    #  (`campo.labores`). Las valida `labor_valida`, no la columna.
    labor = models.CharField(
        max_length=20, blank=True, default="",
        help_text="Que cuadrillas pueden tomarlo. Vacio = sin clasificar.",
    )
    # LO QUE DESPACHO NECESITA PARA LLENAR EL FORMULARIO SOLO  --  19/10/2026
    #
    # Pedido por el usuario: al tocar «Despachar», que la plantilla, la fecha y
    # la prioridad vengan elegidas. La labor no alcanza para la plantilla: una
    # labor tiene varias (trabajos = traslado, punto de TV, cambio de router), y
    # el Supervisor no la concluye en un trabajo pedido por el cliente -- lo
    # dice él mismo: «qué tipo de trabajo es lo decide quien despacha».
    #
    # Lo que identifica el trabajo es el ASUNTO del ticket del proveedor
    # («Cambio De Domicilio»). Cada empresa dice que asuntos atiende cada
    # plantilla: es configuracion de la empresa, no una regla del codigo. Se
    # comparan sin mayusculas, tildes ni espacios de mas.
    asuntos = models.JSONField(
        default=list, blank=True,
        help_text="Asuntos de tickets del proveedor que se despachan con esta "
                  "plantilla. Dos plantillas de la empresa no comparten asunto.",
    )
    # Cuantos dias, desde que se CREO el ticket, tiene la empresa para hacer
    # este trabajo. Despacho propone «para cuando» = creacion + plazo; si ya
    # paso, hoy. Vacio = no se propone fecha.
    plazo_dias = models.PositiveSmallIntegerField(
        null=True, blank=True,
        help_text="Dias desde la creacion del ticket para hacer el trabajo.",
    )

    class Meta:
        db_table = "campo_work_type"
        ordering = ["codigo"]
        constraints = [
            models.UniqueConstraint(
                fields=["org", "codigo"],
                name="unique_work_type_codigo_per_org",
            )
        ]

    def __str__(self) -> str:
        return f"{self.nombre} ({self.codigo})"


class WorkTypeVersionQuerySet(models.QuerySet):
    """Protege la inmutabilidad contra escrituras directas por queryset.update()."""

    CAMPOS_PROTEGIDOS = {
        "work_type",
        "work_type_id",
        "version",
        "schema_version",
        "esquema",
        "schema_hash",
    }

    def update(self, **kwargs):
        # Bloquear mutación directa si el queryset incluye versiones publicadas o retiradas
        congeladas = self.filter(estado__in=[WorkTypeVersion.PUBLICADA, WorkTypeVersion.RETIRADA])
        if congeladas.exists():
            if any(campo in kwargs for campo in self.CAMPOS_PROTEGIDOS):
                raise ValidationError(
                    "Operación prohibida: No se permite modificar el esquema ni la definición de versiones "
                    "PUBLICADAS o RETIRADAS mediante update() de ORM. Cree una nueva versión vN+1."
                )
            if kwargs.get("estado") == WorkTypeVersion.BORRADOR:
                raise ValidationError(
                    "Operación prohibida: Una versión PUBLICADA o RETIRADA no puede regresar a BORRADOR."
                )
        return super().update(**kwargs)


class WorkTypeVersion(BaseModel):
    """
    Versión inmutable de una plantilla de trabajo.
    Inmutabilidad garantizada por dominio, Custom QuerySet y servicio;
    escrituras directas por ORM quedan interceptadas.
    """

    BORRADOR = "borrador"
    PUBLICADA = "publicada"
    RETIRADA = "retirada"
    ESTADOS = (
        (BORRADOR, "Borrador"),
        (PUBLICADA, "Publicada"),
        (RETIRADA, "Retirada"),
    )

    work_type = models.ForeignKey(
        WorkType, on_delete=models.CASCADE, related_name="versions"
    )
    #: Que REVISION de esta plantilla es. Sube cada vez que alguien publica un
    #: cambio: v1, v2, v3... No tiene techo y no le importa a la aplicacion.
    version = models.PositiveIntegerField(default=1)

    #: Que CONTRATO DE INTERFAZ habla el esquema. Es otra cosa, y confundirlas
    #: cuesta caro -- ver `CONTRATOS_CONOCIDOS`.
    schema_version = models.PositiveIntegerField(
        default=1,
        help_text=(
            "Version del CONTRATO que entiende la aplicacion movil. NO es el "
            "numero de revision de la plantilla: hoy el unico contrato que "
            "existe es el 1, y una plantilla nueva sigue hablando el 1."
        ),
    )
    estado = models.CharField(max_length=20, choices=ESTADOS, default=BORRADOR)
    esquema = models.JSONField(
        default=dict,
        help_text="Pasos, campos técnicos, evidencias requeridas y validaciones deterministas",
    )
    schema_hash = models.CharField(max_length=64, blank=True, default="")
    publicada_en = models.DateTimeField(null=True, blank=True)

    objects = WorkTypeVersionQuerySet.as_manager()

    #: Los contratos de interfaz que esta plataforma sabe servir HOY.
    #:
    #: POR QUE ESTA GUARDA EXISTE (05/10/2026)
    #: ---------------------------------------
    #: `version` y `schema_version` son dos numeros distintos y se confunden
    #: solos. Paso: alguien publico la **revision 6** de `ftth_correctivo` y le
    #: puso `schema_version = 6`.
    #:
    #: Las consecuencias no se parecen a un numero mal:
    #:
    #: 1. La aplicacion de campo BLOQUEA toda orden con un contrato que no sabe
    #:    ejecutar --fail-closed, y esta bien que lo haga--. El tecnico abre la
    #:    orden y lee «necesita una version mas nueva de la aplicacion». No hay
    #:    version mas nueva: el contrato 6 no existe en ningun lado.
    #:
    #: 2. Peor: `clean()` solo validaba la plantilla cuando `schema_version == 1`.
    #:    Esa puerta, pensada para un contrato futuro, era tambien la unica forma
    #:    de SALTEARSE la validacion. Medido en el caso real: esa plantilla
    #:    habria pasado igual, asi que no entro nada malo -- esta vez.
    #:
    #: O sea que un numero mal escrito al publicar un cambio de formulario deja
    #: a la cuadrilla sin poder trabajar, y de paso apaga la unica guarda que
    #: habia. Por eso no se confia en que nadie se equivoque: se rechaza.
    #:
    #: El dia que de verdad exista un contrato 2 --cuando el vocabulario del
    #: esquema cambie y la app aprenda a leerlo-- se agrega aca, junto con la
    #: version de la app que lo entiende. Agregarlo ANTES es publicar para
    #: telefonos que no existen.
    CONTRATOS_CONOCIDOS = frozenset({1})

    class Meta:
        db_table = "campo_work_type_version"
        ordering = ["-version"]
        constraints = [
            models.UniqueConstraint(
                fields=["work_type", "version"],
                name="unique_version_per_work_type",
            )
        ]

    def __str__(self) -> str:
        return f"{self.work_type.nombre} v{self.version} [{self.get_estado_display()}]"

    def clean(self):
        super().clean()

        # EL CONTRATO TIENE QUE SER UNO QUE EXISTA.
        #
        # Se comprueba aca y no solo en un formulario porque `save()` llama a
        # `clean()`, asi que esto cubre tambien `objects.create()` -- que es
        # justo por donde entro la fila que rompio la OT #1843.
        #
        # El mensaje nombra la confusion, no el numero: quien se equivoca esta
        # publicando la revision N de una plantilla, y el error tiene que
        # decirle que ese no es el campo.
        if self.schema_version not in self.CONTRATOS_CONOCIDOS:
            conocidos = ", ".join(str(c) for c in sorted(self.CONTRATOS_CONOCIDOS))
            raise ValidationError(
                f"schema_version={self.schema_version} no existe. La aplicacion "
                f"de campo solo sabe ejecutar el contrato {conocidos}, y una "
                "orden con otro queda BLOQUEADA en el telefono del tecnico. "
                "Si lo que subio es la revision de la plantilla, ese campo es "
                "`version`, no `schema_version`."
            )

        # Una plantilla se vuelve inmutable al publicarse, y a partir de ahi
        # viaja a los telefonos. Si su vocabulario no es el que la aplicacion
        # sabe ejecutar, el error no aparece aca: aparece en la calle, cuando
        # el tecnico abre la orden y el formulario no se puede responder.
        #
        # `validar_esquema_plantilla` existia desde el principio y no la
        # llamaba nadie (hallazgo del inventario del 22/09/2026). Se llama al
        # publicar, no en borrador: un borrador puede estar a medias.
        if self.estado == self.PUBLICADA:
            # SIN el `and schema_version == 1` que tenia antes. Esa condicion
            # convertia la puerta del contrato futuro en un bypass de la unica
            # validacion que hay: poner un numero cualquiera saltaba las dos
            # cosas. Ahora `save()` solo deja publicar contratos conocidos, asi
            # que esto corre siempre.
            from campo.services.validador import validar_esquema_plantilla

            validar_esquema_plantilla(self.esquema or {})

        if self.pk:
            original = WorkTypeVersion.objects.filter(pk=self.pk).first()
            if original and original.estado == self.PUBLICADA:
                # Una versión publicada SOLO puede cambiar su estado a RETIRADA
                if self.estado not in (self.PUBLICADA, self.RETIRADA):
                    raise ValidationError(
                        "Una versión de trabajo PUBLICADA no puede regresar a borrador."
                    )
                # El resto de los campos de definición son inmutables
                campos_inmutables = [
                    "work_type_id",
                    "version",
                    "schema_version",
                    "esquema",
                    "schema_hash",
                ]
                for campo in campos_inmutables:
                    if getattr(self, campo) != getattr(original, campo):
                        raise ValidationError(
                            f"El campo '{campo}' no puede modificarse en una versión PUBLICADA. "
                            "Cree una nueva versión (vN+1) para alterar la plantilla."
                        )

    def save(self, *args, **kwargs):
        self.clean()
        # Si se publica por primera vez, congelar hash y fecha de publicación
        if self.estado == self.PUBLICADA and not self.publicada_en:
            self.publicada_en = timezone.now()
            canonica = json.dumps(self.esquema, sort_keys=True, separators=(",", ":"))
            self.schema_hash = hashlib.sha256(canonica.encode("utf-8")).hexdigest()
        super().save(*args, **kwargs)


class OrdenTrabajo(BaseModel):
    """Orden de trabajo unificada de campo (Instalación, Correctivo, Mantenimiento, etc.)."""

    ASIGNADA = "asignada"
    EN_CAMINO = "en_camino"
    EN_SITIO = "en_sitio"
    COMPLETADA_CAMPO = "completada_campo"
    # El supervisor devolvio el trabajo. La orden vuelve a estar disponible
    # para el tecnico, con una vuelta mas y una lista de que hay que rehacer.
    # No es "en proceso otra vez": es un estado propio para poder contarlo,
    # filtrarlo en la bandeja y medir cuantas ordenes se aprueban a la primera.
    CORRECCION_REQUERIDA = "correccion_requerida"
    # El trabajo esta detenido por algo que el tecnico no puede resolver solo: no
    # hay acceso al poste, falta material, el cliente no esta.
    #
    # ES UN ESTADO Y NO UNA BANDERA, y tampoco se deduce de "el ultimo evento":
    # entra por la misma maquina de transiciones que niega los saltos invalidos.
    # Reportar un bloqueo --`bloqueo_campo` en la bitacora-- y DETENER el trabajo
    # son dos hechos distintos aunque nazcan de una sola pantalla: el primero es
    # lo que una persona dice, el segundo es lo que el sistema hace.
    #
    # Y no confundir con `requiere_noc`, que es otra cosa: ver campo/bloqueos.py.
    BLOQUEADA = "bloqueada"
    CERRADA = "cerrada"
    CANCELADA = "cancelada"
    ESTADOS_OPERATIVOS = (
        (ASIGNADA, "Asignada"),
        (EN_CAMINO, "En camino"),
        (EN_SITIO, "En sitio"),
        (BLOQUEADA, "Bloqueada"),
        (COMPLETADA_CAMPO, "Completada en campo"),
        (CORRECCION_REQUERIDA, "Corrección requerida"),
        (CERRADA, "Cerrada"),
        (CANCELADA, "Cancelada"),
    )

    SIN_EVALUAR = "sin_evaluar"
    PENDIENTE = "pendiente"
    APROBABLE = "aprobable"
    REQUIERE_CORRECCION = "requiere_correccion"
    REQUIERE_REVISION = "requiere_revision"
    APROBADO = "aprobado"
    ESTADOS_VALIDACION = (
        (SIN_EVALUAR, "Sin evaluar"),
        (PENDIENTE, "Pendiente de validación"),
        (APROBABLE, "Aprobable"),
        (REQUIERE_CORRECCION, "Requiere corrección"),
        (REQUIERE_REVISION, "Requiere revisión humana"),
        (APROBADO, "Aprobado"),
    )

    org = models.ForeignKey(Org, on_delete=models.CASCADE, related_name="ordenes_trabajo")
    numero = models.PositiveIntegerField(help_text="Consecutivo interno por organización")
    tipo_trabajo_version = models.ForeignKey(
        WorkTypeVersion, on_delete=models.PROTECT, related_name="ordenes"
    )

    # Origen desacoplado (polimórfico sin GenericForeignKey)
    origen_sistema = models.CharField(
        max_length=64,
        default="manual",
        help_text="Sistema originador: wisphub, solicitudes, crm, manual",
    )
    origen_tipo = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="Entidad originadora: ticket, solicitud, case, orden_manual",
    )
    origen_ref = models.CharField(
        max_length=128,
        blank=True,
        default="",
        help_text="ID o número del origen externo (ej. #91288)",
    )

    #  EL TICKET DE ESTA VISITA, COMO UNION Y NO COMO TEXTO  --  12/11/2026
    #
    #  Auditoria del menu (SPEC/AUDITORIA_MENU_2026-11-12.md §2 «Tickets»): el
    #  ticket no podia decir «¿hay tecnico asignado?» porque la orden lo
    #  nombraba solo por texto (`origen_tipo="case"` + `origen_ref` con el id
    #  del caso). El texto se queda --cinco lectores lo usan y no se tocan en
    #  esta entrega--; esto lo vuelve una union que la base respalda:
    #
    #  * el caso EXISTE y es de la MISMA empresa: se resuelve en
    #    `campo.hilo_del_cliente.caso_de_origen`, que filtra por org. Un
    #    `origen_ref` de otra empresa o que no es un id deja esto en NULL, nunca
    #    une a ciegas;
    #  * SET_NULL y no CASCADE: borrar un ticket no borra el trabajo que se hizo
    #    en la calle, ni su material, ni sus fotos;
    #  * lo escribe `crear_orden` --el unico camino que crea ordenes-- y las
    #    existentes se rellenan en `campo/0049`.
    caso = models.ForeignKey(
        "cases.Case",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ordenes_de_campo",
        help_text="El ticket del que nacio esta visita, si nacio de uno.",
    )

    # Datos del cliente y ubicación física
    cliente_nombre = models.CharField(max_length=255)
    cliente_telefono = models.CharField(max_length=64, blank=True, default="")
    cliente_direccion = models.CharField(max_length=255)
    gps_lat = models.FloatField(null=True, blank=True)
    gps_lng = models.FloatField(null=True, blank=True)

    # Como se entra al inmueble: torre, piso, apartamento, a quien preguntar.
    #
    # Sin esto el tecnico llega al edificio y no al apartamento. La direccion
    # sola alcanza para el GPS y no para tocar la puerta correcta.
    cliente_detalle_acceso = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="Torre, piso, apartamento, portería: cómo se entra.",
    )

    # A QUIEN MAS LLAMAR CUANDO EL CLIENTE NO ESTA.
    #
    # Lo pidio el tecnico al recorrer la app: «cuando el cliente no esta,
    # necesito a quien mas llamar. Hoy tengo un solo numero. En un edificio eso
    # significa porteria, y la app no la tiene».
    #
    # Son DOS campos y no uno con todo adentro: un numero tiene que poder
    # marcarse de un toque, y «Porteria 3001234567 preguntar por Don Luis» no se
    # marca. El nombre dice a quien pedir; el telefono es lo que el marcador
    # necesita limpio.
    #
    # Los dos vacios por omision, y eso es lo normal: casi ninguna orden va a
    # traerlos. La aplicacion no dibuja la fila cuando no hay numero, en vez de
    # dejar un renglon en blanco que se lee como un dato que no cargo.
    contacto_alterno_nombre = models.CharField(
        max_length=120,
        blank=True,
        default="",
        help_text="A quién preguntar si el cliente no está: portería, vecino, familiar.",
    )
    contacto_alterno_telefono = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="El número del contacto alterno. Se marca de un toque desde la app.",
    )

    # El identificador del abonado en el sistema del ISP. Sirve para que el
    # tecnico lo dicte por telefono al NOC sin tener que buscarlo.
    cliente_id_abonado = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="Identificador del abonado en el sistema del ISP (ej. WispHub).",
    )

    # Contexto técnico y datos recolectados
    diagnostico_previo = models.JSONField(
        default=dict,
        blank=True,
        help_text="Diagnóstico previo arrojado por el asistente IA en WhatsApp o SmartOLT",
    )
    datos = models.JSONField(
        default=dict,
        blank=True,
        help_text="Valores de campos técnicos diligenciados en campo (serial_ont, potencia_rx, etc.)",
    )
    revision = models.PositiveIntegerField(
        default=1,
        help_text="Control de concurrencia optimista para sincronización offline",
    )

    # --- Lo que la orden promete -------------------------------------------

    #: Prioridades. Se ordena por ellas, asi que el valor guardado importa.
    PRIORIDAD_ALTA = "alta"
    PRIORIDAD_MEDIA = "media"
    PRIORIDAD_BAJA = "baja"
    PRIORIDADES = [
        (PRIORIDAD_ALTA, "Alta"),
        (PRIORIDAD_MEDIA, "Media"),
        (PRIORIDAD_BAJA, "Baja"),
    ]

    prioridad = models.CharField(
        max_length=10,
        choices=PRIORIDADES,
        default=PRIORIDAD_MEDIA,
        db_index=True,
        help_text="Con qué urgencia se despacha. Ordena la lista del técnico.",
    )

    zona = models.CharField(
        max_length=128,
        blank=True,
        default="",
        db_index=True,
        help_text="Zona operativa del trabajo. Agrupa la jornada por cercanía.",
    )

    #  TEXTO, no varchar(255) (13/10/2026). Desde que Despacho precarga la
    #  lectura del Supervisor, «que hay que hacer» es un parrafo: el primer
    #  despacho real paso de 300 caracteres y Postgres rechazo el guardado
    #  entero -- un 500 al crear la orden. El tope razonable lo pone el
    #  serializer, con un mensaje, no la base con un error.
    resumen = models.TextField(
        blank=True,
        default="",
        help_text="Qué hay que hacer. El tipo de trabajo dice la categoría; "
                  "esto dice el caso.",
    )

    # La franja que se le prometio al cliente.
    #
    # No alcanza con 'programada_para', que es un instante: al abonado se le
    # dice "entre 9 y 11", y el SLA de la visita se mide contra esa franja.
    ventana_inicio = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Comienzo de la franja comprometida con el cliente.",
    )
    ventana_fin = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Fin de la franja comprometida con el cliente.",
    )

    # Cuando vence el compromiso de atencion.
    #
    # El telefono no puede calcularlo: no sabe las reglas de SLA de la empresa
    # ni su calendario laboral. Si lo calculara, cada version de la aplicacion
    # tendria su propia idea de cuando una orden esta vencida.
    sla_vence_en = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Cuándo vence el compromiso. Lo calcula el backend, no la app.",
    )

    # Que hace falta para poder ejecutar este trabajo.
    #
    # Lista de identificadores de requisito (trabajo en altura, espacios
    # confinados, certificacion electrica). Se MUESTRA; no habilita ni bloquea:
    # decidir si alguien puede subir a un poste exige saber si su certificacion
    # esta vigente, y eso todavia no vive en ningun lado.
    requisitos_seguridad = models.JSONField(
        default=list,
        blank=True,
        help_text="Requisitos de seguridad del trabajo. Se informan; no habilitan.",
    )

    # Estados
    estado_operativo = models.CharField(
        max_length=32, choices=ESTADOS_OPERATIVOS, default=ASIGNADA
    )
    estado_validacion = models.CharField(
        max_length=32, choices=ESTADOS_VALIDACION, default=SIN_EVALUAR
    )

    # Cuantas veces se presento este trabajo a validacion. Empieza en 1 y sube
    # con cada devolucion.
    #
    # No es lo mismo que 'revision', que cuenta ESCRITURAS y existe para que la
    # cola offline detecte que alguien piso sus datos. 'vuelta' cuenta INTENTOS
    # de dar el trabajo por terminado, que es una nocion del negocio: de aca
    # salen "aprobadas a la primera" y "cuantas veces volvio".
    vuelta = models.PositiveIntegerField(
        default=1,
        help_text="Presentacion a validacion. Sube con cada devolucion a correccion.",
    )

    # Lo que se sabia del cliente y del equipo CUANDO SE DESPACHO al tecnico.
    #
    # Es una fotografia, no una fuente de verdad: el Case sigue resolviendo en
    # vivo contra el sistema del ISP en cada apertura. Aca se congela porque el
    # tecnico sale sin red y porque, al cerrar el trabajo, importa contra que
    # datos se lo despacho -- la ONU pudo haberse reemplazado desde entonces.
    #
    # Solo campos ya filtrados por las listas blancas del motor: nunca la
    # respuesta cruda del proveedor, que trae cuatro contraseñas y el GPS del
    # domicilio. Toda medicion viva viaja con su hora adentro.
    contexto = models.JSONField(
        default=dict,
        blank=True,
        help_text="Snapshot tecnico al momento de crear la orden. Historico, no vigente.",
    )

    # Tiempos
    programada_para = models.DateTimeField(null=True, blank=True)
    iniciada_en = models.DateTimeField(null=True, blank=True)
    completada_campo_en = models.DateTimeField(null=True, blank=True)
    cerrada_en = models.DateTimeField(null=True, blank=True)

    # EL ORDEN DEL DIA (29/10/2026): en que lugar la hace su cuadrilla ese dia,
    # 1 la primera. Lo arma el Supervisor al publicar (`campo.orden_del_dia`)
    # y lo sigue la app; Programacion muestra el mismo. Pedido del usuario:
    # «que el mismo supervisor le arme el orden en que trabaja los tickets».
    # Con su FECHA: el numero de ayer no dice nada hoy, y una orden que pasa
    # al dia siguiente se vuelve a ordenar.
    orden_del_dia = models.PositiveSmallIntegerField(null=True, blank=True)
    orden_del_dia_fecha = models.DateField(null=True, blank=True)

    class Meta:
        db_table = "campo_orden_trabajo"
        ordering = ["-numero"]
        constraints = [
            models.UniqueConstraint(
                fields=["org", "numero"],
                name="unique_numero_orden_per_org",
            ),
            # Una sola orden por identidad externa, PERO solo donde duplicar
            # seria un error de maquina.
            #
            # 'wisphub' y 'solicitudes' entran por importadores automaticos: si
            # aparecen dos ordenes para el mismo ticket, eso es un bug y la base
            # tiene que cortarlo. 'crm' y 'manual' los origina una persona, y
            # una segunda visita al mismo caso es normal -- la falla volvio dos
            # dias despues, hay que rehacer el trabajo, hay una etapa mas. Ahi
            # el duplicado accidental se evita con Idempotency-Key, que es el
            # mecanismo para "el mismo clic dos veces", no con una restriccion
            # que tambien prohibe la segunda visita legitima.
            models.UniqueConstraint(
                fields=["org", "origen_sistema", "origen_tipo", "origen_ref"],
                condition=~models.Q(origen_sistema__in=["manual", "crm"]),
                name="unique_origen_externo_por_org",
            ),
        ]

    def __str__(self) -> str:
        return f"OT #{self.numero} - {self.cliente_nombre} ({self.get_estado_operativo_display()})"

    @property
    def tecnico_principal(self) -> Profile | None:
        """Fuente única de verdad: obtiene el responsable principal desde AsignacionTrabajo."""
        asig = (
            self.asignaciones.filter(es_principal=True)
            .select_related("profile__user")
            .first()
        )
        return asig.profile if asig else None


class AsignacionTrabajo(BaseModel):
    """Asignación de un colaborador o cuadrilla a una orden de trabajo."""

    orden = models.ForeignKey(
        OrdenTrabajo, on_delete=models.CASCADE, related_name="asignaciones"
    )
    profile = models.ForeignKey(
        Profile, on_delete=models.CASCADE, related_name="asignaciones_campo"
    )
    #  RESTAURADO  --  59cf2a6 dejo el campo sin su catalogo.
    #
    #  El catalogo estaba solo en el help_text, y ya habia divergido: las 3
    #  asignaciones de produccion dicen 'tecnico_lider', que no estaba entre los
    #  cuatro documentados. 'tecnico_lider' se INCLUYE en vez de corregirse --
    #  las filas existentes son datos de produccion y renombrarlas seria
    #  reescribir historico por una razon cosmetica. Lo que se cierra es lo que
    #  se puede escribir de ahora en adelante.
    #
    #  SI HACE FALTA MIGRACION, y esta: '0012_restaurar_catalogo_de_rol'.
    #  '0003' habia cerrado el catalogo, pero '0008' volvio a declarar 'rol'
    #  SIN choices -- Django la genero desde el modelo ya roto por 59cf2a6 --
    #  asi que el estado de las migraciones describe un campo abierto. 0012
    #  devuelve el modelo y sus migraciones al mismo estado.
    TECNICO = "tecnico"
    TECNICO_LIDER = "tecnico_lider"
    AYUDANTE = "ayudante"
    CHOFER = "chofer"
    SUPERVISOR = "supervisor"
    ROLES_CUADRILLA = (
        (TECNICO, "Técnico"),
        (TECNICO_LIDER, "Técnico líder"),
        (AYUDANTE, "Ayudante"),
        (CHOFER, "Chofer"),
        (SUPERVISOR, "Supervisor"),
    )

    rol = models.CharField(
        max_length=64,
        choices=ROLES_CUADRILLA,
        default=TECNICO,
        help_text="Rol en la cuadrilla. Catálogo cerrado, ver ROLES_CUADRILLA.",
    )
    es_principal = models.BooleanField(
        default=False,
        help_text="Marca si este técnico es el responsable principal de la orden",
    )
    asignado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "campo_asignacion_trabajo"
        ordering = ["-es_principal", "asignado_en"]
        constraints = [
            models.UniqueConstraint(
                fields=["orden", "profile"],
                name="unique_profile_per_orden",
            ),
            models.UniqueConstraint(
                fields=["orden"],
                condition=models.Q(es_principal=True),
                name="unique_tecnico_principal_por_orden",
            ),
        ]

    def __str__(self) -> str:
        quien = self.profile.user.name or self.profile.user.email
        cargo = " (Principal)" if self.es_principal else ""
        return f"{quien} -> OT #{self.orden.numero}{cargo}"


class EventoTrabajo(BaseModel):
    """Bitácora append-only de eventos y auditoría operativa de campo."""

    org = models.ForeignKey(Org, on_delete=models.CASCADE, related_name="eventos_campo")
    orden = models.ForeignKey(
        OrdenTrabajo, on_delete=models.CASCADE, related_name="eventos"
    )
    tipo = models.CharField(
        max_length=64,
        help_text="Ej: orden_creada, tecnico_asignado, trabajo_iniciado, datos_actualizados, etc.",
    )
    profile = models.ForeignKey(
        Profile, on_delete=models.SET_NULL, null=True, blank=True
    )
    datos = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "campo_evento_trabajo"
        ordering = ["created_at"]

    def __str__(self) -> str:
        return f"OT #{self.orden.numero}: {self.tipo} ({self.created_at})"


class EvidenciaTrabajo(BaseModel):
    """Evidencia fotográfica o documental de campo ligada a un requisito."""

    PENDIENTE = "pendiente"
    SUBIENDO = "subiendo"
    RECIBIDO = "recibido"
    VERIFICADO = "verificado"
    FALLIDO = "fallido"
    ESTADOS_ARCHIVO = (
        (PENDIENTE, "Pendiente"),
        (SUBIENDO, "Subiendo"),
        (RECIBIDO, "Recibido"),
        (VERIFICADO, "Verificado"),
        (FALLIDO, "Fallido"),
    )

    org = models.ForeignKey(Org, on_delete=models.CASCADE, related_name="evidencias_campo")
    orden_trabajo = models.ForeignKey(
        OrdenTrabajo, on_delete=models.CASCADE, related_name="evidencias"
    )
    requisito_id = models.CharField(
        max_length=64,
        help_text="Identificador del requisito en la versión de plantilla (ej. foto_ont)",
    )
    # A QUE PERTENECE LA FOTO, Y POR QUE SON DOS COSAS DISTINTAS
    # ---------------------------------------------------------
    # Vacio: la foto satisface un REQUISITO DEL CHECKLIST de la orden. Es la
    # unica clase que existia hasta la Fase 4, y el checklist pregunta por ella
    # ("¿existe evidencia de 'foto_ont'?") para decidir si el trabajo se puede
    # cerrar.
    #
    # Con valor: la foto pertenece a UN REPORTE de la bitacora -- la casa
    # cerrada del BLOQUEO, la roseta del AVANCE. No satisface ningun requisito
    # de cierre y no debe contarse como tal: es lo que hace creible una frase.
    #
    # Son dos preguntas distintas y por eso no comparten campo. Meter los
    # reportes dentro de `requisito_id` haria que un bloqueo fotografiado diera
    # por cumplido un requisito del cierre que nadie cumplio.
    evento = models.ForeignKey(
        "campo.EventoTrabajo",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="evidencias",
        help_text="El reporte de la bitácora al que pertenece. Vacío = evidencia del checklist.",
    )
    # En que presentacion del trabajo se tomo esta evidencia. La pone el
    # servidor desde 'orden.vuelta' -- nunca el cliente, que podria declarar
    # cualquier numero y dar por corregido lo que no corrigio.
    #
    # Sirve para que una foto de la vuelta 1 no satisfaga un requisito que el
    # supervisor devolvio en la vuelta 2. Sin esto la devolucion no tendria
    # dientes: el checklist mira si EXISTE evidencia del requisito, y la vieja
    # sigue ahi.
    vuelta = models.PositiveIntegerField(default=1)
    storage_key = models.CharField(max_length=255, blank=True, default="")
    nombre_original = models.CharField(max_length=255)
    mime_type = models.CharField(max_length=128)
    bytes = models.PositiveIntegerField(default=0)
    sha256 = models.CharField(max_length=64)
    estado_archivo = models.CharField(
        max_length=32, choices=ESTADOS_ARCHIVO, default=PENDIENTE
    )
    capturada_en_cliente = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Timestamp del reloj del dispositivo en el momento de la captura",
    )
    recibida_en_servidor = models.DateTimeField(auto_now_add=True)
    metadatos_captura = models.JSONField(
        default=dict,
        blank=True,
        help_text="Metadatos técnicos: coordenadas GPS del móvil, precisión, modelo, etc.",
    )

    class Meta:
        db_table = "campo_evidencia_trabajo"
        ordering = ["created_at"]
        constraints = [
            # DOS RESTRICCIONES, NO UNA AMPLIADA
            # ----------------------------------
            # Agregar `evento` a la constraint original habria ROTO el deduplicado
            # del checklist: en PostgreSQL NULL no es igual a NULL, asi que dos
            # filas con `evento` vacio, el mismo requisito y el mismo sha256
            # pasarian como distintas. La garantia que existia desde el principio
            # -- la misma foto del mismo requisito entra una sola vez -- se habria
            # apagado sin que ninguna prueba lo dijera.
            #
            # Por eso la original se conserva tal cual, acotada a su caso, y la
            # evidencia de bitacora recibe la suya.
            models.UniqueConstraint(
                fields=["orden_trabajo", "requisito_id", "sha256"],
                condition=models.Q(evento__isnull=True),
                name="unique_evidencia_requisito_sha",
            ),
            models.UniqueConstraint(
                fields=["evento", "requisito_id", "sha256"],
                condition=models.Q(evento__isnull=False),
                name="unique_evidencia_evento_sha",
            ),
        ]

    def __str__(self) -> str:
        return f"Evidencia {self.requisito_id} en OT #{self.orden_trabajo.numero}"


# =============================================================================
# Materiales: la custodia del tecnico
#
# POR QUE ESTO VIVE EN DEXTER Y NO ES UN ESPEJO DEL ISP
# -----------------------------------------------------
# La pregunta quedo abierta en SPEC/BACKEND_CAMPO_DATOS.md (tanda 4) y se
# resolvio mirando que expone el ISP: WispHub y SmartOLT hablan de equipos ya
# instalados en un cliente (consultar_estado_ont, cambiar_tipo_onu), no de
# bodega ni de custodia. No hay de que ser espejo. Y hacerlo depender del
# sistema de cada empresa obligaria a una integracion distinta por tenant, que
# es justo lo que la regla multi-tenant del proyecto prohibe.
#
# Lo que si viaja hacia el ISP es el serial instalado, que ya va hoy en el
# `datos_json` de la orden.
#
# LA DECISION QUE ORDENA TODO EL DISENO
# -------------------------------------
# Un movimiento de material **es un hecho que ya ocurrio en la calle**, no una
# solicitud que el servidor pueda aprobar. Cuando el telefono lo envia, el
# conector ya esta ponchado y los metros de fibra ya no estan en la bobina.
#
# De ahi sale todo lo demas: la tabla es append-only como la bitacora, el saldo
# se calcula y no se guarda, y un consumo que deja el saldo en negativo **se
# acepta igual** y se marca como descuadre. Rechazarlo no devolveria el
# material a la camioneta: solo borraria el unico registro de que se uso, y
# dejaria al tecnico explicando de memoria a fin de mes.
# =============================================================================


class MaterialCatalogo(BaseModel):
    """Que materiales maneja esta empresa. Uno por codigo y por organizacion."""

    CONSUMIBLE = "consumible"
    BOBINA = "bobina"
    SERIALIZADO = "serializado"
    TERMINAL = "terminal"
    CLASES = (
        (CONSUMIBLE, "Consumible"),
        (BOBINA, "Bobina"),
        (SERIALIZADO, "Serializado"),
        (TERMINAL, "Terminal"),
    )

    org = models.ForeignKey(
        Org, on_delete=models.CASCADE, related_name="materiales_campo"
    )
    codigo = models.CharField(max_length=64)
    nombre = models.CharField(max_length=200)
    categoria = models.CharField(max_length=100, blank=True, default="")
    clase = models.CharField(max_length=20, choices=CLASES, default=CONSUMIBLE)
    unidad = models.CharField(
        max_length=20,
        default="unidades",
        help_text="Como se cuenta: unidades, m, kg.",
    )
    #: DE A CUANTO SE ENTREGA cuando no alcanza para todos (29/10/2026). El
    #: drop viene en cispas de 50, 100, 150 o 200 m y en rollos de 1000: si la
    #: bodega no alcanza, repartirlo metro a metro le daba 10 m a una cuadrilla,
    #: que no sirven para ninguna acometida. Con 50, el Supervisor reparte de a
    #: 50 (`material_del_dia.repartir_lo_que_hay`); al entregar se mira si va
    #: una cispa o un tramo del rollo. Es de cada empresa y de cada material, no
    #: del codigo. No toca el libro: se puede cambiar siempre.
    se_entrega_de_a = models.DecimalField(max_digits=12, decimal_places=3, default=1)
    #: La foto del material, para reconocerlo de un vistazo.
    #:
    #: Se guarda la CLAVE del archivo en el storage, no la URL: la URL depende de
    #: quien sirva los medios --hoy el disco local, manaña un S3-- y guardarla
    #: dejaria filas apuntando a un dominio viejo el dia que eso cambie. La URL
    #: se arma al leer, con la misma abstraccion que usan las evidencias.
    imagen_key = models.CharField(max_length=255, blank=True, default="")
    activo = models.BooleanField(default=True)

    class Meta:
        db_table = "campo_material_catalogo"
        ordering = ["categoria", "nombre"]
        constraints = [
            models.UniqueConstraint(
                fields=["org", "codigo"], name="unique_material_codigo_por_org"
            )
        ]

    def __str__(self) -> str:
        return f"{self.codigo} - {self.nombre}"

    @property
    def es_serializado(self) -> bool:
        return self.clase == self.SERIALIZADO

    @property
    def admite_fraccion(self) -> bool:
        """Una bobina se consume en metros con decimales; un conector, no."""
        return self.clase == self.BOBINA


class EntregaDeKit(BaseModel):
    """El acta de lo que la bodega le entrego a un tecnico.

    Es el punto de partida de la custodia: sin una entrega, un consumo no
    tiene contra que descontarse.
    """

    org = models.ForeignKey(Org, on_delete=models.CASCADE, related_name="kits_campo")
    profile = models.ForeignKey(
        Profile, on_delete=models.CASCADE, related_name="kits_recibidos"
    )
    acta = models.CharField(max_length=64, blank=True, default="")
    despachado_por = models.ForeignKey(
        Profile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="kits_despachados",
    )
    entregado_en = models.DateTimeField(default=timezone.now)
    confirmado_en = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Cuando el tecnico confirmo que recibio lo que dice el acta.",
    )
    notas = models.TextField(blank=True, default="")

    class Meta:
        db_table = "campo_entrega_kit"
        ordering = ["-entregado_en"]
        constraints = [
            models.UniqueConstraint(
                fields=["org", "acta"],
                condition=models.Q(acta__gt=""),
                name="unique_acta_por_org",
            )
        ]

    def __str__(self) -> str:
        return f"Kit {self.acta or self.pk}"


class ItemDeKit(BaseModel):
    """Una linea del acta: cuanto de un material se entrego."""

    entrega = models.ForeignKey(
        EntregaDeKit, on_delete=models.CASCADE, related_name="items"
    )
    material = models.ForeignKey(
        MaterialCatalogo, on_delete=models.PROTECT, related_name="entregas"
    )
    cantidad = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    serie = models.CharField(
        max_length=128,
        blank=True,
        default="",
        help_text="Solo para material serializado. Una serie, una unidad.",
    )

    class Meta:
        db_table = "campo_item_kit"
        # SIN CONSTRAINT DE SERIE, y el motivo importa.
        #
        # Aca habia un `unique(material, serie)` con el comentario "una serie no
        # se entrega dos veces SIN HABER VUELTO: es el mismo aparato fisico". La
        # intencion era correcta y la condicion no la modelaba: era absoluto, asi
        # que una ONT que volvia intacta de un cliente que cancelo no se podia
        # volver a entregar NUNCA.
        #
        # Medido el 28/09/2026 ejecutandolo, no leyendolo:
        #     IntegrityError: UNIQUE constraint failed:
        #     campo_item_kit.material_id, campo_item_kit.serie
        # (campo/tests/test_inventario_ciclo.py::test_a3_...)
        #
        # Un acta es un DOCUMENTO historico: la misma serie aparece en tantas
        # actas como veces se entrego, y eso es el registro correcto, no un
        # duplicado. La garantia de que un aparato no esta en dos manos a la vez
        # la da `UbicacionDeActivo` --una fila por activo--, que es donde
        # pertenece: es una invariante sobre el PRESENTE, no sobre la historia.
        constraints = []

    def __str__(self) -> str:
        return f"{self.material.codigo} x{self.cantidad}"


class ReglaDeConsumo(BaseModel):
    """Cuanto material se suele usar, segun esta empresa.

    POR QUE ES UNA TABLA Y NO UN NUMERO EN EL CODIGO
    ------------------------------------------------
    "Una instalacion usa dos conectores" es verdad en una empresa y falso en
    la siguiente: depende del tipo de acometida, del proveedor del material y
    de como cada ISP arma sus kits. Escribirlo en el codigo obligaria a una
    sesion de programacion para cambiar un numero que un supervisor conoce
    mejor que nadie, y es exactamente lo que la regla multi-tenant del
    proyecto prohibe.

    La regla puede ser general para un material, o especifica para un tipo de
    trabajo: cambiar una ONT gasta distinto que instalar desde cero. Cuando
    hay dos, gana la del tipo de trabajo, que es la mas concreta.

    NINGUNA DE ESTAS REGLAS BLOQUEA POR SI SOLA
    -------------------------------------------
    Lo habitual es una referencia, no un limite: el material ya se gasto
    cuando el telefono lo informa. Por eso `cantidad_habitual` solo produce un
    aviso y, si la empresa lo pide, la obligacion de escribir por que. Bloquear
    de verdad solo ocurre con `bloquea_sobre_maximo`, que viene apagado.
    """

    org = models.ForeignKey(
        Org, on_delete=models.CASCADE, related_name="reglas_consumo"
    )
    material = models.ForeignKey(
        MaterialCatalogo, on_delete=models.CASCADE, related_name="reglas"
    )
    work_type = models.ForeignKey(
        WorkType,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="reglas_consumo",
        help_text="Vacio: vale para cualquier trabajo. Con valor: solo para ese tipo.",
    )
    cantidad_habitual = models.DecimalField(
        max_digits=12,
        decimal_places=3,
        null=True,
        blank=True,
        help_text="Lo que se suele usar. Es una referencia, no un limite.",
    )
    maximo = models.DecimalField(
        max_digits=12,
        decimal_places=3,
        null=True,
        blank=True,
        help_text="Por encima de esto se avisa fuerte. Vacio: sin tope.",
    )
    exige_motivo_sobre_habitual = models.BooleanField(
        default=False,
        help_text="Si se pasa de lo habitual, hay que escribir por que.",
    )
    bloquea_sobre_maximo = models.BooleanField(
        default=False,
        help_text=(
            "La unica opcion que RECHAZA un consumo. Apagada por defecto: el "
            "material ya se gasto cuando el telefono lo informa, y rechazarlo "
            "borra el registro en vez de devolver el material."
        ),
    )
    #  EL MATERIAL QUE SE PRECARGA (26/11/2026). Ver `campo/material_habitual.py`.
    precargar = models.BooleanField(
        default=False,
        help_text=(
            "Va en la lista que la app trae puesta en las ordenes de este tipo "
            "de trabajo, con `cantidad_habitual` (vacia: la escribe el tecnico)."
        ),
    )
    orden_en_la_lista = models.PositiveSmallIntegerField(
        default=0, help_text="Donde va en esa lista.")
    #  LA CANTIDAD SALE DE UN CAMPO (26/11/2026). El usuario: «cuando se pone
    #  la fibra utilizada y se pone la cantidad, que lo marque en material
    #  utilizado». El TITULO del campo de la plantilla («Metros de fibra
    #  usados»): por titulo y no por id, porque la regla es de la empresa y
    #  dura mas que una version de la plantilla.
    cantidad_de_campo = models.CharField(
        max_length=120, blank=True, default="",
        help_text="Titulo del campo de la plantilla de donde sale la cantidad.")

    class Meta:
        db_table = "campo_regla_consumo"
        constraints = [
            models.UniqueConstraint(
                fields=["org", "material", "work_type"],
                name="unique_regla_por_material_y_tipo",
            )
        ]

    def __str__(self) -> str:
        alcance = self.work_type.codigo if self.work_type else "cualquier trabajo"
        return f"{self.material.codigo} en {alcance}"


class PuntosDeTv(BaseModel):
    """Cuanto material de TV lleva una instalacion, segun los puntos.

    El usuario, el 26/11/2026: «para saber cuanto gastaron en material para
    TV, unos botones preguntando cuantos puntos de TV; cada uno ya tendria el
    material: 1 punto lleva 2 conectores coaxiales; 2 puntos, 6 conectores y un
    spliter de dos -- teniendo en cuenta que material tiene asignado el tecnico
    para ver que spliter utilizar --; preguntar si utilizo el cable de la
    empresa y cuantos metros; como maximo 5». Y eligio la regla para 3 a 5: 2
    por punto + 2 de entrada.

    LOS NUMEROS Y LOS MATERIALES SON DE LA EMPRESA (CLAUDE.md §3.3): otra usa
    otro conector, otros spliters u otra cuenta. La app hace la cuenta con
    esto, sin señal; ver `campo/puntos_de_tv.py`.
    """

    org = models.ForeignKey(Org, on_delete=models.CASCADE, related_name="puntos_de_tv")
    work_type = models.OneToOneField(
        WorkType, on_delete=models.CASCADE, related_name="puntos_de_tv")
    activo = models.BooleanField(default=True)
    #  Codigos del catalogo de la empresa (`MaterialCatalogo.codigo`).
    conector = models.CharField(max_length=64, blank=True, default="")
    conectores_por_punto = models.PositiveSmallIntegerField(default=2)
    #  Los del cable que entra al spliter: solo cuando hay spliter (2 puntos o mas).
    conectores_de_entrada = models.PositiveSmallIntegerField(default=2)
    maximo_de_puntos = models.PositiveSmallIntegerField(default=5)
    cable = models.CharField(max_length=64, blank=True, default="")
    #  `[{"codigo": "SPL2", "salidas": 2}, ...]`
    spliters = models.JSONField(default=list, blank=True)

    #  LO QUE SE LE COBRA AL CLIENTE POR LO ADICIONAL (01/12/2026). El
    #  usuario: «que calcule automatico los gastos adicionales como puntos de
    #  tv y metraje extra de cable coaxial», que «el tecnico confirme si es
    #  correcto y si no, se pide el correcto con su explicacion», y que «lleven
    #  su etiqueta diferente: valor instalacion y adicional». Los dos precios
    #  en 0 = no se cobra nada (asi queda todo tipo de trabajo existente).
    cobro_etiqueta = models.CharField(max_length=40, blank=True, default="Adicional")
    puntos_incluidos = models.PositiveSmallIntegerField(default=1)
    precio_punto_adicional = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    #  LOS METROS POR TRAMOS (01/12/2026, el usuario: «si, agregalo por
    #  tramos»): `[{"desde": 30, "precio": 1500}, {"desde": 50, "precio":
    #  2000}]`. Es lo que se lee. Las dos columnas de abajo son la regla simple
    #  del primer dia (0070): se escriben con el primer tramo y no se leen; se
    #  conservan para que el codigo viejo no se caiga durante el despliegue.
    tramos_de_metros = models.JSONField(default=list, blank=True)
    metros_incluidos = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    precio_metro_adicional = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    class Meta:
        db_table = "campo_puntos_de_tv"

    def __str__(self) -> str:
        return f"TV en {self.work_type.codigo}"


class MovimientoDeMaterial(BaseModel):
    """Append-only: lo que se consumio, se devolvio o se ajusto.

    Nunca se edita ni se borra. Corregir un movimiento es registrar otro en
    sentido contrario, igual que en cualquier libro contable, porque lo que
    paso en la calle paso y el registro tiene que poder explicarlo despues.
    """

    CONSUMO = "consumo"
    DEVOLUCION = "devolucion"
    AJUSTE = "ajuste"
    #: Los cuatro que trae el inventario. Ver campo/inventario.py sobre por que
    #: una entrada no tiene origen y un consumo no tiene destino: son las dos
    #: fronteras del sistema y los dos nulls son legitimos.
    ENTRADA = "entrada"
    DESPACHO = "despacho"
    TRASLADO = "traslado"
    BAJA = "baja"
    TIPOS = (
        (CONSUMO, "Consumo"),
        (DEVOLUCION, "Devolucion"),
        (AJUSTE, "Ajuste"),
        (ENTRADA, "Entrada"),
        (DESPACHO, "Despacho"),
        (TRASLADO, "Traslado"),
        (BAJA, "Baja"),
    )

    #: El movimiento entro y cuadra con lo que el tecnico tenia.
    ACEPTADO = "aceptado"
    #: Entro, pero deja el saldo en negativo. El hecho se respeta; la oficina
    #: tiene que mirarlo.
    DESCUADRE = "descuadre"
    #: Una serie que otro ya consumio. Dos tecnicos no instalaron la misma ONT.
    CONFLICTO = "conflicto"
    ESTADOS = (
        (ACEPTADO, "Aceptado"),
        (DESCUADRE, "Descuadre"),
        (CONFLICTO, "Conflicto"),
    )

    org = models.ForeignKey(
        Org, on_delete=models.CASCADE, related_name="movimientos_material"
    )
    profile = models.ForeignKey(
        Profile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="movimientos_material",
    )
    material = models.ForeignKey(
        MaterialCatalogo, on_delete=models.PROTECT, related_name="movimientos"
    )
    orden = models.ForeignKey(
        OrdenTrabajo,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="movimientos_material",
        help_text="En que trabajo se uso. Vacio para una devolucion de jornada.",
    )
    tipo = models.CharField(max_length=20, choices=TIPOS, default=CONSUMO)
    # --- de donde sale y a donde va -----------------------------------------
    #
    # LOS DOS SON NULLABLES Y ESO NO ES LAXITUD: son las dos fronteras del
    # sistema. Una ENTRADA no tiene origen interno --el material entra-- y un
    # CONSUMO no tiene destino interno --el material sale hacia una casa, y de
    # eso el dueño es WispHub, no Dexter--. Ver campo/inventario.py.
    #
    # Nullables tambien por compatibilidad: los movimientos que ya existen
    # --consumo, devolucion y ajuste, escritos por la app del tecnico-- no los
    # traen, y rellenarlos con una suposicion seria inventar de donde salio
    # material que nadie sabe de donde salio.
    ubicacion_origen = models.ForeignKey(
        "campo.UbicacionInventario",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="movimientos_de_salida",
    )
    ubicacion_destino = models.ForeignKey(
        "campo.UbicacionInventario",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="movimientos_de_entrada",
    )
    # --- costo, solo en las ENTRADAS -----------------------------------------
    #
    # Lo trae la compra y viaja con el movimiento que la registra. No se propaga
    # a los consumos: el costo de lo que sale se calcula por promedio ponderado
    # sobre lo que entro (services/inventario_operacion.py::valorizacion), y
    # copiarlo a cada salida seria guardar un derivado que se puede recalcular.
    #
    # Nullable porque la mayoria del material ya adentro no lo tiene, y porque
    # hay entradas sin costo: un equipo retirado de un cliente no se compro.
    # Rellenarlo con cero diria que es gratis, que es distinto de no saberlo.
    costo_unitario = models.DecimalField(
        max_digits=14, decimal_places=4, null=True, blank=True
    )
    compra = models.ForeignKey(
        "campo.Compra",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="movimientos",
    )
    cantidad = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    serie = models.CharField(max_length=128, blank=True, default="")
    estado = models.CharField(max_length=20, choices=ESTADOS, default=ACEPTADO)
    motivo = models.TextField(
        blank=True,
        default="",
        help_text="Por que quedo en descuadre o conflicto, en palabras.",
    )
    motivo_tecnico = models.TextField(
        blank=True,
        default="",
        help_text=(
            "Lo que escribio el tecnico al usar mas de lo habitual. Es suyo y "
            "no se mezcla con `motivo`, que lo escribe el servidor: cuando hay "
            "que reconstruir que paso, importa quien dijo cada cosa."
        ),
    )
    idempotency_key = models.CharField(max_length=128, db_index=True)
    ocurrido_en = models.DateTimeField(
        default=timezone.now,
        help_text=(
            "Cuando paso en la calle, segun el telefono. No es created_at: un "
            "movimiento sin senal puede llegar horas despues, y el orden del "
            "consumo importa para explicar un saldo."
        ),
    )
    datos = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "campo_movimiento_material"
        ordering = ["ocurrido_en", "created_at"]
        constraints = [
            # El reenvio de una cola offline no puede duplicar un consumo.
            models.UniqueConstraint(
                fields=["org", "idempotency_key"],
                name="unique_movimiento_idempotente_por_org",
            ),
            # Un serializado se consume una sola vez. El segundo intento entra
            # como conflicto, no como consumo, y por eso la condicion mira el
            # estado: los conflictos pueden repetirse, los consumos buenos no.
            models.UniqueConstraint(
                fields=["org", "material", "serie"],
                condition=models.Q(serie__gt="", tipo="consumo", estado="aceptado"),
                name="unique_serie_consumida_por_org",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_tipo_display()} {self.material.codigo} x{self.cantidad}"


# =============================================================================
# El cierre del ciclo: devolucion, diferencias y acta
#
# UNA DEVOLUCION NO CORRIGE NADA: ES UN HECHO NUEVO
# -------------------------------------------------
# Devolver diez conectores no edita el consumo de ayer ni lo anula. Son dos
# cosas que pasaron, en ese orden, y las dos tienen que poder explicarse
# despues. Por eso la devolucion entra como un MovimientoDeMaterial mas --tipo
# `devolucion`-- y ningun movimiento anterior se toca jamas.
#
# Es la misma razon por la que un libro contable no se corrige con goma.
#
# LO QUE FALTA NO SE ESCONDE: SE NOMBRA
# -------------------------------------
# Cuando lo que vuelve no coincide con lo que deberia volver, la diferencia no
# se absorbe en un ajuste silencioso. Se abre una incidencia con su motivo,
# porque "faltan 3 conectores" y "se dañaron 3 conectores al retirarlos" son
# hechos distintos y la empresa necesita saber cual de los dos tiene.
# =============================================================================


class IncidenciaDeMaterial(BaseModel):
    """Por que lo que volvio no es lo que deberia haber vuelto.

    No bloquea el cierre por existir --las cosas se pierden y se rompen-- pero
    sin motivo escrito no se puede cerrar la jornada: una diferencia sin
    explicacion es exactamente lo que despues nadie puede reconstruir.
    """

    PERDIDO = "perdido"
    DANADO = "danado"
    USADO_SIN_REGISTRAR = "usado_sin_registrar"
    ENTREGADO_A_OTRO = "entregado_a_otro"
    OTRO = "otro"
    TIPOS = (
        (PERDIDO, "Perdido"),
        (DANADO, "Dañado"),
        (USADO_SIN_REGISTRAR, "Utilizado y no registrado"),
        (ENTREGADO_A_OTRO, "Entregado a otro tecnico"),
        (OTRO, "Otro"),
    )

    org = models.ForeignKey(
        Org, on_delete=models.CASCADE, related_name="incidencias_material"
    )
    profile = models.ForeignKey(
        Profile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="incidencias_material",
    )
    material = models.ForeignKey(
        MaterialCatalogo, on_delete=models.PROTECT, related_name="incidencias"
    )
    acta = models.ForeignKey(
        "campo.ActaDeDevolucion",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="incidencias",
    )
    tipo = models.CharField(max_length=32, choices=TIPOS, default=OTRO)
    cantidad = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    serie = models.CharField(max_length=128, blank=True, default="")
    motivo = models.TextField(
        help_text="En palabras. Es lo que alguien va a leer para decidir."
    )
    evidencia = models.ForeignKey(
        "campo.EvidenciaTrabajo",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="incidencias_material",
        help_text=(
            "Preparado para cuando las evidencias se integren con materiales. "
            "Hoy no se exige: pedir una foto de algo que se perdio hace seis "
            "horas no la hace aparecer."
        ),
    )
    idempotency_key = models.CharField(max_length=128, db_index=True)
    ocurrido_en = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "campo_incidencia_material"
        ordering = ["-ocurrido_en"]
        constraints = [
            models.UniqueConstraint(
                fields=["org", "idempotency_key"],
                name="unique_incidencia_idempotente_por_org",
            )
        ]

    def __str__(self) -> str:
        return f"{self.get_tipo_display()}: {self.material.codigo} x{self.cantidad}"


class TransferenciaDeMaterial(BaseModel):
    """Material que pasa de un tecnico a otro.

    EL MATERIAL NO DESAPARECE MIENTRAS NADIE LO ACEPTA
    --------------------------------------------------
    Entre que uno entrega y el otro acepta hay un rato --a veces una jornada--
    y en ese rato el material tiene que seguir siendo de alguien. Si se
    descontara al enviarla, una transferencia que el otro nunca acepta haria
    desaparecer inventario sin que nadie responda por el.

    Asi que solo la transferencia ACEPTADA mueve el saldo: descuenta de quien
    entrega y suma a quien recibe, en el mismo instante. Pendiente y rechazada
    no mueven nada, y la rechazada deja el material donde estaba.

    Se modela ahora aunque el flujo completo venga despues: el calculo del
    esperado a devolver ya tiene que contarla, o el primer traspaso real
    aparecera como un faltante.
    """

    PENDIENTE = "pendiente"
    ACEPTADA = "aceptada"
    RECHAZADA = "rechazada"
    ESTADOS = (
        (PENDIENTE, "Pendiente"),
        (ACEPTADA, "Aceptada"),
        (RECHAZADA, "Rechazada"),
    )

    org = models.ForeignKey(
        Org, on_delete=models.CASCADE, related_name="transferencias_material"
    )
    material = models.ForeignKey(
        MaterialCatalogo, on_delete=models.PROTECT, related_name="transferencias"
    )
    entrega = models.ForeignKey(
        Profile, on_delete=models.CASCADE, related_name="transferencias_enviadas"
    )
    recibe = models.ForeignKey(
        Profile, on_delete=models.CASCADE, related_name="transferencias_recibidas"
    )
    cantidad = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    serie = models.CharField(max_length=128, blank=True, default="")
    estado = models.CharField(max_length=20, choices=ESTADOS, default=PENDIENTE)
    motivo = models.TextField(blank=True, default="")
    idempotency_key = models.CharField(max_length=128, db_index=True)
    resuelta_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "campo_transferencia_material"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["org", "idempotency_key"],
                name="unique_transferencia_idempotente_por_org",
            )
        ]

    def __str__(self) -> str:
        return f"{self.material.codigo} x{self.cantidad} ({self.estado})"


class ActaDeDevolucion(BaseModel):
    """Lo que un tecnico devolvio al terminar su jornada, y que falto.

    NO ES UN RESUMEN QUE SE PUEDA RECALCULAR DESPUES
    ------------------------------------------------
    Mientras esta `pendiente` todo se calcula al vuelo desde los movimientos,
    que es la regla de esta fase entera. Pero al CONFIRMARLA se congelan los
    numeros: un acta es lo que dos personas acordaron ese dia, y si el mes que
    viene alguien corrige un movimiento viejo, el acta no puede cambiar sola y
    contar otra historia.

    Es la unica tabla de este modulo que guarda totales, y por esa razon.
    """

    PENDIENTE = "pendiente"
    CONFIRMADA = "confirmada"
    ESTADOS = (
        (PENDIENTE, "Pendiente"),
        (CONFIRMADA, "Confirmada"),
    )

    org = models.ForeignKey(
        Org, on_delete=models.CASCADE, related_name="actas_devolucion"
    )
    profile = models.ForeignKey(
        Profile, on_delete=models.CASCADE, related_name="actas_devolucion"
    )
    jornada = models.DateField(
        default=timezone.localdate,
        help_text="El dia de trabajo que cierra esta acta.",
    )
    estado = models.CharField(max_length=20, choices=ESTADOS, default=PENDIENTE)
    recibida_por = models.ForeignKey(
        Profile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="actas_recibidas",
    )
    confirmada_en = models.DateTimeField(null=True, blank=True)
    resumen = models.JSONField(
        default=dict,
        blank=True,
        help_text=(
            "Los numeros congelados al confirmar. Vacio mientras esta "
            "pendiente: hasta entonces se calculan desde los movimientos."
        ),
    )
    notas = models.TextField(blank=True, default="")

    class Meta:
        db_table = "campo_acta_devolucion"
        ordering = ["-jornada"]
        constraints = [
            models.UniqueConstraint(
                fields=["org", "profile", "jornada"],
                name="unique_acta_por_jornada",
            )
        ]

    def __str__(self) -> str:
        return f"Acta {self.jornada} de {self.profile_id} ({self.estado})"


class MutacionIdempotente(BaseModel):
    """Registro de control de idempotencia para mutaciones offline y reintentos móviles."""

    PROCESANDO = "procesando"
    COMPLETADA = "completada"
    ESTADOS = (
        (PROCESANDO, "Procesando"),
        (COMPLETADA, "Completada"),
    )

    org = models.ForeignKey(
        Org, on_delete=models.CASCADE, related_name="mutaciones_idempotentes"
    )
    idempotency_key = models.CharField(max_length=128, db_index=True)
    http_method = models.CharField(max_length=10)
    endpoint = models.CharField(max_length=255)
    request_hash = models.CharField(
        max_length=64,
        help_text="SHA256 del cuerpo canónico de la petición",
    )
    status_code = models.PositiveIntegerField(null=True, blank=True)
    respuesta_json = models.JSONField(null=True, blank=True)
    estado = models.CharField(max_length=20, choices=ESTADOS, default=PROCESANDO)

    class Meta:
        db_table = "campo_mutacion_idempotente"
        constraints = [
            models.UniqueConstraint(
                fields=["org", "idempotency_key"],
                name="unique_idempotency_key_per_org",
            )
        ]

    def __str__(self) -> str:
        return f"{self.org.name} - Key {self.idempotency_key} [{self.estado}]"


# =============================================================================
# EL INVENTARIO, en su propio modulo
#
# Los modelos de `campo/inventario.py` se importan aca para que Django los
# registre en esta app. Viven aparte a proposito: este archivo ya es uno de los
# monolitos que CLAUDE.md marca como superficie de conflicto alta (1.149 lineas
# antes de esto), y el inventario es un dominio completo con su propio porque.
#
# El import va al FINAL y no arriba: `inventario.py` referencia
# `campo.MaterialCatalogo` y `campo.MovimientoDeMaterial` por cadena --no por
# clase-- justamente para no depender del orden, pero un import al principio
# crearia un ciclo con el modulo a medio cargar.
# =============================================================================

from campo.inventario import (  # noqa: E402,F401
    ActivoSerializado,
    UbicacionDeActivo,
    UbicacionInventario,
)
from campo.bloqueos import BloqueoDeTrabajo  # noqa: E402,F401
from campo.seguimiento import (  # noqa: E402,F401
    ConfiguracionDeSeguimiento,
    ContactoDeDispositivo,
)
from campo.avisos import (  # noqa: E402,F401
    AvisoEnviado,
    CanalDeAvisos,
    ConfiguracionDeAvisos,
    DispositivoDeTecnico,
)
from campo.marca_de_agua import (  # noqa: E402,F401
    ConfiguracionDeMarcaDeAgua,
)
from campo.pedidos import PedidoDeMaterial  # noqa: E402,F401
from campo.contrato import (  # noqa: E402,F401
    ConfiguracionDeContrato,
    ContratoDeServicio,
)
from campo.activacion_onu import ActivacionDeOnu  # noqa: E402,F401
from campo.dinero import EntregaDeDinero  # noqa: E402,F401
from campo.inventario_operacion import (  # noqa: E402,F401
    Compra,
    ConteoFisico,
    LineaDeConteo,
    LineaDePlantilla,
    PlantillaDeKit,
    Proveedor,
    ReservaDeMaterial,
)

# Las cuadrillas viven en su propio módulo por el mismo motivo que el
# inventario: `models.py` ya concentra demasiado, y un equipo de campo es un
# dominio con sus propias reglas. Se re-exportan para que Django las registre
# y para que nadie tenga que saber en qué archivo quedó cada una.
from campo.zonas import (  # noqa: E402,F401
    AliasDeZona,
    UbicacionDeBarrio,
    ZonaOperativa,
)
from campo.cuadrillas import (  # noqa: E402,F401
    Cuadrilla,
    IntegranteDeJornada,
    JornadaDeCuadrilla,
)
from campo.labores import (  # noqa: E402,F401
    AsuntoDeLabor,
    Labor,
)
from campo.niveles import (  # noqa: E402,F401
    NivelDeAsunto,
    NivelDeRespuesta,
)
from campo.novedades import NovedadDeCuadrilla  # noqa: E402,F401
from campo.ubicacion_de_cuadrilla import PosicionDeTecnico  # noqa: E402,F401
from campo.analisis_de_evidencia import AnalisisDeEvidencia  # noqa: E402,F401
from campo.leccion_de_foto import LeccionDeFoto  # noqa: E402,F401
from campo.cotejo_del_reporte import CotejoDelReporte  # noqa: E402,F401
from campo.censo_de_caja import CensoDeCaja, LineaDeCenso  # noqa: E402,F401
