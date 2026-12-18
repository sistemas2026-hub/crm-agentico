/// LA ONU SE ACTIVA ANTES DE ENVIAR A VALIDACIÓN (06/12/2026).
///
/// El usuario, mirando una instalación en «Por activar» con «La ONU no aparece
/// activada desde la app»: «cómo se hace si el técnico se le olvidó activar la
/// ONU». Nada se lo recordaba: la app dejaba enviar y la oficina se enteraba
/// al revisar, con el técnico ya en otra casa. Pidió construirlo.
///
/// LA REGLA
/// --------
/// * Si el SERVIDOR dice que esta orden la pide (`tipo.pide_activar_onu`,
///   desde la v34 de la base local) y el botón «Activar la ONU» le sale al
///   técnico en algún paso, no se envía a validación sin activarla.
/// * HAY UNA SALIDA, porque a veces de verdad no se puede (sin señal en el
///   sitio, la ONU no aparece en la red): «No pude activarla», con su motivo.
///   Con eso sí envía, y la oficina lo lee antes de aprobar. El motivo viaja
///   en los datos de la orden con [claveOnuNoActivada], por la cola de
///   siempre: se guarda sin señal y sube sola.
///
/// Sin Flutter a propósito, como `cierre_de_orden.dart`: es la cuenta que
/// decide si un técnico puede enviar, y se prueba sin emulador.
///
/// UNA ORDEN BAJADA ANTES DE LA v34 no trae el dato hasta que se vuelva a
/// leer: mientras, no se exige. Frenar a un técnico por un dato que el
/// teléfono todavía no tiene sería peor que no recordárselo una vez.
library;

/// La clave del aviso en los datos de la orden. La conoce el servidor
/// (`campo/onu_antes_de_enviar.py`): cualquier otra clave que no sea de la
/// plantilla la rechaza.
const String claveOnuNoActivada = '_onu_no_activada';

/// Los motivos, en el orden en que se ofrecen. Las claves son las del
/// servidor; un motivo que no conozca lo guarda como «otro».
const Map<String, String> motivosDeOnuNoActivada = <String, String>{
  'sin_senal': 'No hay señal en el sitio',
  'no_aparece': 'La ONU no aparece en la red',
  'dio_error': 'La activación dio error',
  motivoYaEstaba: 'Ya está activada en la red',
  motivoOtro: 'Otro motivo',
};

const String motivoOtro = 'otro';

/// NO ES «NO PUDE»: la ONU ya estaba autorizada en la red cuando se la buscó,
/// o la activó la oficina por teléfono. Buscar solo lee y no deja ningún
/// pedido en el servidor, así que sin este aviso la app exigiría activar algo
/// que ya no se puede activar. Cuando la búsqueda la encuentra así, la
/// pantalla lo avisa SOLA ([AvisoDeOnu.yaEstaba]).
const String motivoYaEstaba = 'ya_estaba';

/// Lo mínimo que hay que escribir cuando el motivo es «otro», y el tope.
const int minDetalleDeOtro = 5;
const int maxDetalleDeOnu = 200;

/// «No pude activar la ONU», con su motivo.
class AvisoDeOnu {
  const AvisoDeOnu({required this.motivo, this.detalle = ''});

  /// El aviso que la app deja sola cuando la búsqueda encuentra la ONU ya
  /// activada: con el serial, para que la oficina sepa cuál mirar.
  factory AvisoDeOnu.yaEstaba(String serial) => AvisoDeOnu(
      motivo: motivoYaEstaba,
      detalle: serial.trim().isEmpty ? '' : 'serial ${serial.trim()}');

  final String motivo;
  final String detalle;

  /// Si dice que la ONU ya estaba activada (no que no se pudo).
  bool get esQueYaEstaba => motivo == motivoYaEstaba;

  /// Lo guardado en los datos de la orden, o nulo si no hay aviso.
  ///
  /// Tolerante: el servidor lo devuelve limpio, pero lo que está en el
  /// teléfono pudo escribirlo otra versión de la app.
  static AvisoDeOnu? leer(Object? crudo) {
    if (crudo is! Map) return null;
    final String motivo = (crudo['motivo'] ?? '').toString().trim();
    if (motivo.isEmpty) return null;
    return AvisoDeOnu(
      motivo: motivosDeOnuNoActivada.containsKey(motivo) ? motivo : motivoOtro,
      detalle: _acotar((crudo['detalle'] ?? '').toString()),
    );
  }

  /// Como viaja: ya acotado, para que lo que el servidor guarda sea lo mismo
  /// que lo que el teléfono manda.
  Map<String, dynamic> comoDato() =>
      <String, dynamic>{'motivo': motivo, 'detalle': _acotar(detalle)};

  /// Por qué este aviso todavía no se puede guardar, o nulo si está bien.
  String? get loQueLeFalta {
    if (!motivosDeOnuNoActivada.containsKey(motivo)) return 'Elige el motivo.';
    if (motivo == motivoOtro && _acotar(detalle).length < minDetalleDeOtro) {
      return 'Escribe qué pasó, para que la oficina lo entienda.';
    }
    return null;
  }

  /// «No hay señal en el sitio» / «La ONU no aparece en la red (probé 3
  /// veces)» / lo que escribió, si el motivo es «otro».
  String get texto {
    final String d = _acotar(detalle);
    if (motivo == motivoOtro) return d.isEmpty ? motivosDeOnuNoActivada[motivoOtro]! : d;
    final String base = motivosDeOnuNoActivada[motivo] ?? motivosDeOnuNoActivada[motivoOtro]!;
    return d.isEmpty ? base : '$base ($d)';
  }

  static String _acotar(String texto) {
    final String limpio = texto.replaceAll(RegExp(r'\s+'), ' ').trim();
    return limpio.length <= maxDetalleDeOnu
        ? limpio
        : limpio.substring(0, maxDetalleDeOnu).trim();
  }
}

/// Cómo está la ONU de esta orden para poder enviarla.
enum EstadoDeLaOnu {
  /// Esta orden no la exige: no se dice nada.
  noSePide,

  /// Activada en la red.
  activada,

  /// No se activó, y el técnico avisó por qué. No frena.
  avisada,

  /// Ni activada ni avisada: no se envía.
  falta,
}

bool _si(Object? v) => v == 1 || v == true;

/// El estado de la ONU de una orden.
///
/// [orden] es la fila de la base local; [valores], lo respondido (ahí vive el
/// aviso); [elBotonSale], si «Activar la ONU» le sale al técnico en algún
/// paso CON lo que ya respondió —un botón con «mostrar solo si…» que no se
/// cumple no se le puede exigir—; [activadaAhora], si esta misma pantalla la
/// vio quedar activada (la fila se refresca recién en la próxima
/// sincronización).
EstadoDeLaOnu estadoDeLaOnu({
  required Map<String, dynamic>? orden,
  required Map<String, dynamic> valores,
  required bool elBotonSale,
  bool activadaAhora = false,
}) {
  if (orden == null || !_si(orden['pide_activar_onu']) || !elBotonSale) {
    return EstadoDeLaOnu.noSePide;
  }
  if (activadaAhora || _si(orden['onu_activada'])) return EstadoDeLaOnu.activada;
  if (AvisoDeOnu.leer(valores[claveOnuNoActivada]) != null) return EstadoDeLaOnu.avisada;
  return EstadoDeLaOnu.falta;
}

/// Si lo que contestó el servidor sobre el último pedido es «quedó activada».
bool esOnuActivada(Object? estadoDelPedido) =>
    estadoDelPedido == 'activada' || estadoDelPedido == 'ya_estaba';
