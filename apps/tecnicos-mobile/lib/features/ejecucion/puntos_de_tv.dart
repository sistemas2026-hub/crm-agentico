/// LA CUENTA DEL MATERIAL DE TV (26/11/2026).
///
/// El usuario: «1 punto de TV lleva 2 conectores coaxiales; 2 puntos, 6
/// conectores y un spliter de dos; debe tener en cuenta qué material tiene
/// asignado el técnico para ver qué spliter utilizar; y sigue sumando la
/// cantidad de material a medida que instale, como máximo 5». Para 3 a 5
/// eligió: 2 por punto + 2 de entrada.
///
/// Los números y los materiales son de la empresa y llegan con la orden
/// (`tipo.puntos_de_tv`, ver `campo/puntos_de_tv.py`). Acá solo se cuenta, sin
/// pantalla, para poder probar la regla sola.
library;

/// Un material de la cuenta.
class MaterialDeLaCuenta {
  const MaterialDeLaCuenta({required this.codigo, required this.nombre, this.salidas});
  final String codigo;
  final String nombre;

  /// Solo en un spliter.
  final int? salidas;
}

/// Lo que llevan N puntos de TV.
class CuentaDeTv {
  const CuentaDeTv({
    required this.puntos,
    required this.conectores,
    this.spliter,
    this.spliterEnElKit = false,
    this.ningunSpliterAlcanza = false,
  });

  final int puntos;
  final int conectores;

  /// El spliter que va: el más chico que alcance entre los que el técnico
  /// tiene; si no tiene ninguno que alcance, el más chico de la empresa que
  /// alcance (y `spliterEnElKit` lo dice). Nulo con un solo punto.
  final MaterialDeLaCuenta? spliter;
  final bool spliterEnElKit;

  /// Ningún spliter de la empresa tiene salidas para tantos puntos.
  final bool ningunSpliterAlcanza;
}

int _entero(dynamic v, int porDefecto) => int.tryParse('${v ?? ''}') ?? porDefecto;

double _disponible(List<Map<String, dynamic>> kit, String codigo) {
  for (final Map<String, dynamic> k in kit) {
    if (k['codigo'] == codigo) return double.tryParse('${k['disponible'] ?? ''}') ?? 0;
  }
  return 0;
}

/// Los spliters de la empresa, del más chico al más grande.
List<MaterialDeLaCuenta> spliteresDe(Map<String, dynamic> config) {
  final List<MaterialDeLaCuenta> s = <MaterialDeLaCuenta>[
    for (final dynamic x in (config['spliters'] as List? ?? const <dynamic>[]))
      if (x is Map && (x['codigo'] ?? '').toString().isNotEmpty)
        MaterialDeLaCuenta(
          codigo: x['codigo'].toString(),
          nombre: (x['nombre'] ?? x['codigo']).toString(),
          salidas: _entero(x['salidas'], 0),
        ),
  ]..sort((MaterialDeLaCuenta a, MaterialDeLaCuenta b) => a.salidas!.compareTo(b.salidas!));
  return s;
}

// =============================================================================
//  LO ADICIONAL QUE SE COBRA (01/12/2026)
// =============================================================================
//  El usuario: «que calcule automático los gastos adicionales como puntos de
//  tv y metraje extra de cable coaxial»; «el sistema le muestra al técnico y
//  él confirma si es correcto; si no, se pide el correcto con su
//  explicación». La tarifa llega con la orden (`tipo.puntos_de_tv.cobro`), y
//  es la MISMA cuenta que `calcular` en `campo/puntos_de_tv.py`.

/// Las claves del cobro en los datos de la orden. Viajan juntas.
const String claveTvPuntos = '_tv_puntos';
const String claveTvMetros = '_tv_metros';
const String claveTvCalculado = '_tv_calculado';
const String claveTvAdicional = '_tv_adicional';
const String claveTvExplicacion = '_tv_explicacion';

/// Lo que el servidor exige para un valor distinto del calculado.
const int minimoDeLaExplicacion = 5;
const int maximoDeLaExplicacion = 300;

/// Los metros que caen en un tramo y su precio (01/12/2026: «agrégalo por
/// tramos»). Un tramo rige desde [desde] hasta donde empieza el siguiente.
class TramoCobrado {
  const TramoCobrado({required this.desde, required this.metros, required this.precio});
  final double desde;
  final double metros;
  final double precio;
}

class CobroDeTv {
  const CobroDeTv({
    required this.etiqueta,
    required this.puntosAdicionales,
    required this.precioPunto,
    required this.tramos,
  });

  final String etiqueta;
  final int puntosAdicionales;
  final double precioPunto;

  /// Todos los tramos de la empresa, con los metros que cayeron en cada uno.
  final List<TramoCobrado> tramos;

  /// Si la empresa cobra los metros (algún tramo con precio).
  bool get cobraMetros => tramos.any((TramoCobrado t) => t.precio > 0);

  /// En pesos, redondeado a centavos (lo que guarda el servidor).
  double get total {
    double suma = puntosAdicionales * precioPunto;
    for (final TramoCobrado t in tramos) {
      suma += t.metros * t.precio;
    }
    return (suma * 100).round() / 100;
  }
}

double _real(dynamic v) => double.tryParse('${v ?? ''}') ?? 0;

/// Lo adicional de [puntos] puntos y [metros] metros de cable de la empresa,
/// o `null` si la empresa no cobra nada adicional en este trabajo. Misma
/// cuenta que `calcular` / `metros_por_tramo` en `campo/puntos_de_tv.py`.
CobroDeTv? cobroDeTv({
  required Map<String, dynamic> config,
  required int puntos,
  required double metros,
}) {
  final dynamic c = config['cobro'];
  if (c is! Map) return null;
  final double precioPunto = _real(c['precio_punto_adicional']);
  final List<Map<dynamic, dynamic>> crudos = <Map<dynamic, dynamic>>[
    for (final dynamic t in (c['tramos_de_metros'] as List? ?? const <dynamic>[]))
      if (t is Map) t,
  ]..sort((Map<dynamic, dynamic> a, Map<dynamic, dynamic> b) =>
      _real(a['desde']).compareTo(_real(b['desde'])));
  final List<TramoCobrado> tramos = <TramoCobrado>[];
  for (int i = 0; i < crudos.length; i++) {
    final double desde = _real(crudos[i]['desde']);
    final double? hasta = i + 1 < crudos.length ? _real(crudos[i + 1]['desde']) : null;
    final double tope = hasta == null || metros < hasta ? metros : hasta;
    final double enEste = tope - desde;
    tramos.add(TramoCobrado(
        desde: desde, metros: enEste > 0 ? enEste : 0, precio: _real(crudos[i]['precio'])));
  }
  if (precioPunto <= 0 && !tramos.any((TramoCobrado t) => t.precio > 0)) return null;
  final int extraPuntos = puntos - _entero(c['puntos_incluidos'], 1);
  return CobroDeTv(
    etiqueta: (c['etiqueta'] ?? '').toString().trim().isEmpty
        ? 'Adicional'
        : c['etiqueta'].toString().trim(),
    puntosAdicionales: extraPuntos > 0 ? extraPuntos : 0,
    precioPunto: precioPunto,
    tramos: tramos,
  );
}

/// Plata como se escribe acá: «50.000» es cincuenta mil, «1,5» uno y medio.
/// `null` si no es un número positivo.
double? leerPlata(String texto) {
  String t = texto.trim().replaceAll(r'$', '').replaceAll(' ', '');
  if (t.isEmpty) return null;
  if (RegExp(r'^\d{1,3}(\.\d{3})+$').hasMatch(t)) t = t.replaceAll('.', '');
  final double? v = double.tryParse(t.replaceAll(',', '.'));
  return (v == null || v.isNaN || v.isInfinite || v < 0) ? null : v;
}

/// «$62.500», con punto de miles.
String pesos(double v) {
  final double redondo = (v * 100).round() / 100;
  final int entero = redondo.truncate();
  final String miles = entero.toString().replaceAllMapped(
      RegExp(r'\B(?=(\d{3})+(?!\d))'), (Match m) => '.');
  final int centavos = ((redondo - entero) * 100).round();
  return '\$$miles${centavos == 0 ? '' : ',${centavos.toString().padLeft(2, '0')}'}';
}

/// Un número para el JSON: entero si no tiene decimales.
num paraEnviar(double v) => v == v.roundToDouble() ? v.toInt() : v;

/// Cuánto lleva [puntos] puntos de TV, con el kit del técnico delante.
CuentaDeTv cuentaDeTv({
  required Map<String, dynamic> config,
  required int puntos,
  required List<Map<String, dynamic>> kit,
}) {
  final int porPunto = _entero(config['conectores_por_punto'], 2);
  final int entrada = _entero(config['conectores_de_entrada'], 2);
  //  Con un solo punto no hay spliter, y por eso tampoco cable de entrada.
  final int conectores = puntos <= 0 ? 0 : porPunto * puntos + (puntos >= 2 ? entrada : 0);
  if (puntos < 2) return CuentaDeTv(puntos: puntos, conectores: conectores);

  final List<MaterialDeLaCuenta> alcanzan = spliteresDe(config)
      .where((MaterialDeLaCuenta s) => s.salidas! >= puntos)
      .toList();
  if (alcanzan.isEmpty) {
    return CuentaDeTv(puntos: puntos, conectores: conectores, ningunSpliterAlcanza: true);
  }
  final MaterialDeLaCuenta? enElKit = alcanzan
      .where((MaterialDeLaCuenta s) => _disponible(kit, s.codigo) > 0)
      .firstOrNull;
  return CuentaDeTv(
    puntos: puntos,
    conectores: conectores,
    spliter: enElKit ?? alcanzan.first,
    spliterEnElKit: enElKit != null,
  );
}
