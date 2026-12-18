import 'dart:convert';

import 'package:campo/features/ejecucion/datos_de_ejecucion.dart';

/// Una ejecución armada a mano, sin base ni sesión.
///
/// PARA QUÉ
/// --------
/// Para poder dibujar la pantalla de ejecución en una prueba o en una captura.
/// Antes leía SQLite y el almacenamiento seguro por su cuenta, así que montarla
/// exigía levantar la base entera — y mezclar eso con pruebas de widget ya
/// colgó la suite de este proyecto una vez.
///
/// Devuelve exactamente la misma forma de datos que la fuente real: las filas
/// son las de la base, con sus columnas en `snake_case` y sus JSON como texto,
/// porque es así como llegan. Si esto los devolviera "más lindos", la pantalla
/// se probaría contra algo que en el teléfono nunca pasa.
class FuenteDeEjecucionFalsa implements FuenteDeEjecucion {
  FuenteDeEjecucionFalsa({
    this.orgId = 'org_rapilink',
    this.profileId = 'prof_carlos',
    this.numero = 4832,
    this.revision = 7,
    List<Map<String, dynamic>>? campos,
    List<Map<String, dynamic>>? requisitos,
    Map<String, dynamic>? valores,
    List<Map<String, dynamic>>? evidencias,
    List<Map<String, dynamic>>? materiales,
    this.pasos = const <Map<String, dynamic>>[],
    this.sinIdentidad = false,
    this.sinOrden = false,
    this.sinContexto = false,
    this.correccionJson,
    this.tipoCodigo = 'ftth_instalacion',
    this.materialHabitual = const <Map<String, dynamic>>[],
    this.kitDado = const <Map<String, dynamic>>[],
    this.puntosDeTv,
    this.labor,
    this.validaUnaPersona = 0,
    this.pideActivarOnu,
    this.onuActivada,
  })  : campos = campos ?? camposTipicos,
        requisitos = requisitos ?? requisitosTipicos,
        valores = valores ?? <String, dynamic>{},
        evidencias = evidencias ?? <Map<String, dynamic>>[],
        materiales = materiales ?? <Map<String, dynamic>>[];

  /// Monta la orden SIN la ficha que congeló el motor.
  ///
  /// Pasa de verdad: una orden puede llegar sin lectura del equipo --el
  /// cliente no tiene serial cargado, o SmartOLT no contestó al despachar--.
  /// La pantalla tiene que seguir siendo usable, no llenarse de guiones.
  final bool sinContexto;

  /// Lo que el supervisor devolvio para rehacer, como lo guarda la base
  /// (JSON en texto). Nulo = la orden no viene devuelta.
  final String? correccionJson;

  /// El tipo de trabajo. Uno que diga «instalacion» lleva contrato y ordena
  /// la pantalla distinto (26/11/2026).
  final String tipoCodigo;

  /// El material que se precarga en este tipo de trabajo (26/11/2026).
  final List<Map<String, dynamic>> materialHabitual;

  /// El kit del técnico, como lo guarda el teléfono.
  final List<Map<String, dynamic>> kitDado;

  /// Los puntos de TV del tipo de trabajo, o nulo.
  final Map<String, dynamic>? puntosDeTv;

  /// La labor y si la revisa una persona, como los guarda la base (27/11/2026):
  /// `valida_una_persona` en 1/0, o nulo si el detalle no lo trajo. Por
  /// omisión 0: las pruebas de siempre son de un trabajo que se finaliza.
  final String? labor;
  final int? validaUnaPersona;

  /// Lo de la ONU antes de enviar (06/12/2026), como lo guarda la base: 1/0,
  /// o nulo si el detalle no lo trajo (una orden bajada antes de la v34).
  final int? pideActivarOnu;
  int? onuActivada;

  /// Las órdenes que la pantalla marcó como «ONU activada».
  final List<String> onusMarcadas = <String>[];

  @override
  Future<void> marcarOnuActivada({
    required String orgId,
    required String profileId,
    required String ordenId,
  }) async {
    onusMarcadas.add(ordenId);
    onuActivada = 1;
  }

  /// Los consumos que la pantalla encoló.
  final List<Map<String, dynamic>> consumos = <Map<String, dynamic>>[];

  /// Los pasos del protocolo de la plantilla. Vacío es una plantilla sin pasos.
  final List<Map<String, dynamic>> pasos;

  final String orgId;
  final String profileId;
  final int numero;
  final int revision;
  final List<Map<String, dynamic>> campos;
  final List<Map<String, dynamic>> requisitos;
  final Map<String, dynamic> valores;
  final List<Map<String, dynamic>> evidencias;
  final List<Map<String, dynamic>> materiales;

  /// Nadie con la sesión iniciada. La pantalla no puede mostrar nada.
  final bool sinIdentidad;

  /// La orden no está en la base del teléfono todavía.
  final bool sinOrden;

  /// Lo que se le pidió escribir. Sirve para comprobar que la pantalla guarda
  /// lo que dice guardar, sin abrir la base.
  final List<Map<String, dynamic>> guardados = <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> transiciones = <Map<String, dynamic>>[];
  int colasProcesadas = 0;
  int resumenesRefrescados = 0;

  /// Campos con el vocabulario que manda el servidor.
  ///
  /// `id`, `titulo` y `reglas.required`, NO `clave`/`etiqueta`/`obligatorio`.
  /// El cliente acepta las dos formas, pero el backend sólo produce ésta
  /// (`campo/services/validador.py`), y un fixture con la otra hace que las
  /// capturas muestren una pantalla que en el teléfono nunca se ve: la
  /// primera tanda dibujó un campo de selección como texto libre por esto.
  static const List<Map<String, dynamic>> camposTipicos =
      <Map<String, dynamic>>[
    <String, dynamic>{
      'id': 'tipo_intervencion',
      'titulo': 'Tipo de intervención física',
      'tipo': 'seleccion',
      'ayuda': 'Seleccioná el tramo de fibra intervenido durante la visita.',
      'reglas': <String, dynamic>{
        'required': true,
        'options': <String>[
          'Acometida / Drop',
          'Roseta / Conector',
          'Empalme Fusión CTO',
          'Configuración CPE',
        ],
      },
    },
    <String, dynamic>{
      'id': 'reemplazo_ont',
      'titulo': '¿Se reemplazó la ONT o el equipo del cliente?',
      'tipo': 'booleano',
      'ayuda': 'Activar únicamente si retiraste el equipo por daño.',
    },
    <String, dynamic>{
      'id': 'potencia_rx',
      'titulo': 'Potencia óptica en el equipo del cliente',
      'tipo': 'decimal',
      'unidad': 'dBm',
      'ayuda': 'Lo que marcó tu power meter. Queda como registro.',
      // SIN RANGO: es un registro de lo que midió el técnico, no una
      // respuesta que haya que aprobar.
      'reglas': <String, dynamic>{'required': true},
      // Lo que la ficha ya sabía, para verlo al lado. Rutas dentro del
      // contexto de la orden: la aplicación no conoce estos nombres.
      'referencia': <String, dynamic>{
        'titulo': 'Lo que ve la OLT',
        'valor': 'equipo.onu_signal_1490',
        'veredicto': 'equipo.onu_signal_1490_veredicto',
        'medida_en': 'capturado_en',
      },
    },
    <String, dynamic>{
      'id': 'observaciones',
      'titulo': 'Observaciones técnicas del empalme',
      'tipo': 'texto',
      'reglas': <String, dynamic>{'required': false},
    },
  ];

  static const List<Map<String, dynamic>> requisitosTipicos =
      <Map<String, dynamic>>[
    <String, dynamic>{
      'id': 'foto_power_meter',
      'titulo': 'Foto de la pantalla del power meter',
      'descripcion': 'Lectura clara mostrando el valor en dBm.',
      'tipo': 'foto',
    },
    <String, dynamic>{
      'id': 'foto_roseta',
      'titulo': 'Foto de la roseta y el cableado final',
      'descripcion': 'Evidencia de fijación mecánica y curvatura adecuada.',
      'tipo': 'foto',
    },
    <String, dynamic>{
      'id': 'firma_cliente',
      'titulo': 'Firma del abonado',
      'descripcion': 'Conformidad del cliente con el trabajo realizado.',
      'tipo': 'firma',
    },
  ];

  /// Una evidencia ya capturada, como la guarda la base.
  static Map<String, dynamic> evidencia({
    required String requisitoId,
    String estado = 'confirmada',
    DateTime? capturadaEn,
  }) =>
      <String, dynamic>{
        'id': 'ev_$requisitoId',
        'requisito_id': requisitoId,
        'archivo_path': '/datos/evidencias/$requisitoId.jpg',
        'subida_estado': estado,
        'mime_type': 'image/jpeg',
        //  Milisegundos, como los guarda `cola_evidencias`. La usa el
        //  checklist para saber si una foto es de esta vuelta.
        if (capturadaEn != null)
          'capturada_en': capturadaEn.millisecondsSinceEpoch,
      };

  static Map<String, dynamic> material({
    String codigo = 'CON-SC-APC',
    String nombre = 'Conector SC/APC',
    String cantidad = '2',
    String? serie,
  }) =>
      <String, dynamic>{
        'material_codigo': codigo,
        'material_nombre': nombre,
        'cantidad': cantidad,
        'serie': serie ?? '',
        'estado': 'confirmado',
      };

  @override
  Future<DatosDeEjecucion?> cargar(String ordenId) async {
    if (sinIdentidad || sinOrden) return null;
    return DatosDeEjecucion(
      orgId: orgId,
      profileId: profileId,
      orden: <String, dynamic>{
        'id': ordenId,
        'numero': numero,
        'revision': revision,
        'estado': 'en_sitio',
        'cliente_nombre': 'Carlos Gómez Rincón',
        'direccion': 'Cra 45 #12-88, Barrio San José',
        'tipo_nombre': 'Instalación FTTH',
        'tipo_codigo': tipoCodigo,
        'labor': labor,
        'valida_una_persona': validaUnaPersona,
        'pide_activar_onu': pideActivarOnu,
        'onu_activada': onuActivada,
        'schema_version': 1,
        'correccion_json': correccionJson,
        // La ficha que el motor congeló al despachar. Los valores son los
        // de la orden 1849 tal como están en producción, no inventados: si
        // el formato que manda SmartOLT cambia ('-21.19 dBm' como texto, no
        // como número), las pruebas se enteran.
        'contexto_json': sinContexto
            ? null
            : jsonEncode(<String, dynamic>{
                'capturado_en': '2026-09-24T19:39:15.917233+00:00',
                'equipo': <String, dynamic>{
                  'onu_status': 'Online',
                  'onu_signal_1490': '-21.19 dBm',
                  'onu_signal_1490_veredicto': 'aceptable',
                  'onu_signal_1310': '-19.42 dBm',
                },
              }),
        // Como en la base: JSON en texto, no estructuras de Dart.
        'formulario_campos_json': jsonEncode(campos),
        'formulario_evidencias_json': jsonEncode(requisitos),
      },
      campos: campos,
      requisitosDeEvidencia: requisitos,
      valores: valores,
      evidenciasCapturadas: evidencias,
      materialesUsados: materiales,
      pasos: pasos,
      materialHabitual: materialHabitual,
      puntosDeTv: puntosDeTv,
    );
  }

  /// El titular del contrato elegido en el paso (04/12/2026), por orden.
  final Map<String, bool> titularOtraPersona = <String, bool>{};

  @override
  Future<bool> titularEsOtraPersona({
    required String orgId,
    required String profileId,
    required String ordenId,
  }) async =>
      titularOtraPersona[ordenId] ?? false;

  @override
  Future<void> guardarTitularDelContrato({
    required String orgId,
    required String profileId,
    required String ordenId,
    required bool otraPersona,
  }) async {
    titularOtraPersona[ordenId] = otraPersona;
  }

  @override
  Future<void> guardarCampo({
    required String orgId,
    required String profileId,
    required String ordenId,
    required String clave,
    required dynamic valor,
  }) async {
    guardados.add(<String, dynamic>{'clave': clave, 'valor': valor});
    valores[clave] = valor;
  }

  /// Lo guardado JUNTO, de a un envío: así una prueba ve que viajó entero.
  final List<Map<String, dynamic>> guardadosJuntos = <Map<String, dynamic>>[];

  @override
  Future<void> guardarCampos({
    required String orgId,
    required String profileId,
    required String ordenId,
    required Map<String, dynamic> valores,
  }) async {
    guardadosJuntos.add(Map<String, dynamic>.from(valores));
    this.valores.addAll(valores);
  }

  @override
  Future<void> encolarEvidencia({
    required String id,
    required String orgId,
    required String profileId,
    required String ordenId,
    required String requisitoId,
    required String archivoPath,
    required String sha256,
    required int tamanoBytes,
    required String mimeType,
    required String registroIdempotencyKey,
    required String confirmacionIdempotencyKey,
    required DateTime capturadaEn,
    required Map<String, dynamic> metadatosCaptura,
  }) async {
    evidencias.add(<String, dynamic>{
      'id': id,
      'requisito_id': requisitoId,
      'archivo_path': archivoPath,
      'subida_estado': 'pendiente',
      'mime_type': mimeType,
      // Se guarda para que una prueba pueda afirmar sobre ella. Sin esto, el
      // doble aceptaria la hora y la tiraria, que es como una prueba pasa sin
      // haber mirado nada.
      'capturada_en': capturadaEn.millisecondsSinceEpoch,
      'metadatos_captura': metadatosCaptura,
    });
  }

  @override
  Future<List<Map<String, dynamic>>> evidenciasDe({
    required String orgId,
    required String profileId,
    required String ordenId,
  }) async =>
      evidencias;

  @override
  Future<List<Map<String, dynamic>>> materialesDe({
    required String orgId,
    required String profileId,
    required String ordenId,
  }) async =>
      <Map<String, dynamic>>[...materiales, ...consumos];

  @override
  Future<List<Map<String, dynamic>>> kit({
    required String orgId,
    required String profileId,
  }) async =>
      kitDado;

  @override
  Future<void> encolarConsumo({
    required String id,
    required String orgId,
    required String profileId,
    required String codigo,
    required String nombre,
    required String cantidad,
    String serie = '',
    required String ordenId,
    int? ordenNumero,
  }) async {
    consumos.add(<String, dynamic>{
      'id': id,
      'material_codigo': codigo,
      'material_nombre': nombre,
      'cantidad': cantidad,
      'serie': serie,
      'estado': 'pendiente',
    });
  }

  @override
  Future<void> transicionar({
    required String orgId,
    required String profileId,
    required String ordenId,
    required String nuevoEstadoLocal,
    required String tipoAccion,
    required int revisionBase,
    required String idempotencyKey,
  }) async {
    transiciones.add(<String, dynamic>{
      'orden': ordenId,
      'estado': nuevoEstadoLocal,
      'accion': tipoAccion,
      'revision_base': revisionBase,
    });
  }

  @override
  void refrescarResumen() => resumenesRefrescados++;

  @override
  void procesarCola() => colasProcesadas++;

  /// Los reportes encolados, en orden: el cierre que sale de «Finalizar» se
  /// afirma acá.
  final List<Map<String, dynamic>> reportes = <Map<String, dynamic>>[];

  @override
  Future<String> encolarReporte({
    required String orgId,
    required String profileId,
    required String ordenId,
    required String momento,
    required Map<String, dynamic> respuestas,
    required String borradorId,
    bool requiereNoc = false,
    bool detener = true,
    String? idFijo,
  }) async {
    final String id = idFijo ?? 'seg-$ordenId-$momento-${reportes.length}';
    if (reportes.any((Map<String, dynamic> r) => r['id'] == id)) return id;
    reportes.add(<String, dynamic>{
      'id': id,
      'momento': momento,
      'respuestas': respuestas,
      'borrador': borradorId,
    });
    return id;
  }

  /// Lo que devuelve `seguimiento`. Nulo es «nunca se descargó».
  Map<String, dynamic>? seguimientoDado;

  @override
  Future<Map<String, dynamic>?> seguimiento(String ordenId) async =>
      seguimientoDado;

  @override
  Future<bool> existeReporte(String id) async =>
      reportes.any((Map<String, dynamic> r) => r['id'] == id);
}
