/// LOS RENGLONES DE UNA FOTO, POR POSICIÓN  --  04/12/2026
///
/// El lector de texto devuelve las líneas por bloques, no por renglones: en un
/// recibo con los rótulos en una columna y los valores en otra, salen primero
/// todos los rótulos y después todos los valores, y «Dirección:» queda lejos de
/// su dirección. Acá se arman los renglones como los ve una persona: se gira
/// todo al sentido en que se lee el texto (la cédula suele ir atravesada en una
/// foto vertical), se agrupan las líneas que están a la misma altura y se
/// ordenan de izquierda a derecha.
///
/// REVISIÓN FINAL (04/12/2026):
///   * El sentido es el de la MAYORÍA (ponderada por largo, con 15° de
///     tolerancia), no la suma de todos: la marca de agua de la cámara va
///     derecha sobre una cédula atravesada, y sumarla torcía el giro y fundía
///     «Apellidos» con su valor. Lo que va en otro sentido sale aparte, al final.
///   * Dos piezas que el lector separó y quedan a la misma altura se unen con
///     DOS espacios: el cotejo junta números separados por uno solo, y un
///     «170» de al lado no puede pegarse a la cédula.
///
/// Si las esquinas no dicen hacia dónde se lee, devuelve `null` y quien llama
/// usa el texto como lo dio el lector: nunca algo peor que antes.
library;

import 'dart:math' as math;

class LineaLeida {
  const LineaLeida(this.texto, this.esquinas);

  final String texto;

  /// Arriba-izquierda, arriba-derecha, abajo-derecha y abajo-izquierda, en el
  /// sentido en que se lee el texto (así las da ML Kit).
  final List<math.Point<double>> esquinas;
}

/// Lo que separa dos piezas del mismo renglón.
const String separadorDePiezas = '  ';

/// Más lejos que esto (en altos de renglón), dos líneas a la misma altura son
/// cosas distintas: un número del gráfico no se pega a la dirección.
const double _separacionMaxima = 3;

/// Cuánto puede torcerse una línea y seguir siendo del mismo sentido.
const double _tolerancia = 15 * math.pi / 180;

class _Ubicada {
  _Ubicada(this.texto, this.izquierda, this.derecha, this.centro, this.alto);
  final String texto;
  final double izquierda;
  final double derecha;
  final double centro;
  final double alto;
}

double _diferencia(double a, double b) {
  final double d = (a - b).abs() % (2 * math.pi);
  return d > math.pi ? 2 * math.pi - d : d;
}

String? enRenglones(List<LineaLeida> lineas) {
  final List<LineaLeida> validas = <LineaLeida>[
    for (final LineaLeida l in lineas)
      if (l.esquinas.length == 4 && l.texto.trim().isNotEmpty) l,
  ];
  if (validas.isEmpty) return null;
  double angulo(LineaLeida l) =>
      math.atan2(l.esquinas[1].y - l.esquinas[0].y, l.esquinas[1].x - l.esquinas[0].x);
  double largo(LineaLeida l) => l.esquinas[0].distanceTo(l.esquinas[1]);

  //  El sentido de la mayoría: el de la línea cuyo vecindario (±15°) suma
  //  más largo. Solo votan las de 3 letras o más: una «M» suelta no dice nada.
  final List<LineaLeida> votantes = <LineaLeida>[
    for (final LineaLeida l in validas)
      if (l.texto.trim().length >= 3) l,
  ];
  if (votantes.isEmpty) return null;
  double mejorPeso = -1, sentido = 0;
  for (final LineaLeida l in votantes) {
    final double a = angulo(l);
    final double peso = votantes
        .where((LineaLeida o) => _diferencia(angulo(o), a) <= _tolerancia)
        .fold(0, (double s, LineaLeida o) => s + largo(o));
    if (peso > mejorPeso) {
      mejorPeso = peso;
      sentido = a;
    }
  }
  //  Promedio fino del sentido, entre las que van con la mayoría.
  double sx = 0, sy = 0;
  for (final LineaLeida l in votantes) {
    if (_diferencia(angulo(l), sentido) > _tolerancia) continue;
    sx += l.esquinas[1].x - l.esquinas[0].x;
    sy += l.esquinas[1].y - l.esquinas[0].y;
  }
  sentido = math.atan2(sy, sx);

  final List<LineaLeida> alineadas = <LineaLeida>[
    for (final LineaLeida l in validas)
      if (_diferencia(angulo(l), sentido) <= _tolerancia || l.texto.trim().length < 3) l,
  ];
  final List<LineaLeida> aparte = <LineaLeida>[
    for (final LineaLeida l in validas)
      if (!alineadas.contains(l)) l,
  ];

  //  Las esquinas tienen que ir en el sentido de lectura: las líneas largas,
  //  más anchas que altas. Si no, no se arma nada.
  final List<LineaLeida> largas = <LineaLeida>[
    for (final LineaLeida l in alineadas)
      if (l.texto.trim().length >= 3) l,
  ];
  final int coherentes = largas
      .where((LineaLeida l) => largo(l) >= l.esquinas[0].distanceTo(l.esquinas[3]))
      .length;
  if (largas.isEmpty || coherentes * 2 <= largas.length) return null;

  final double c = math.cos(sentido), s = math.sin(sentido);
  final List<_Ubicada> ubicadas = <_Ubicada>[];
  for (final LineaLeida l in alineadas) {
    final List<double> xs = <double>[for (final math.Point<double> p in l.esquinas) p.x * c + p.y * s];
    final List<double> ys = <double>[for (final math.Point<double> p in l.esquinas) -p.x * s + p.y * c];
    ubicadas.add(_Ubicada(
      l.texto.trim(),
      xs.reduce(math.min),
      xs.reduce(math.max),
      ys.reduce((double a, double b) => a + b) / 4,
      //  El alto de la línea misma, no el de su caja girada: una línea
      //  larga apenas torcida tiene una caja mucho más alta que su letra.
      l.esquinas[0].distanceTo(l.esquinas[3]),
    ));
  }
  ubicadas.sort((_Ubicada a, _Ubicada b) => a.centro.compareTo(b.centro));

  //  A la misma altura: el centro a menos de medio alto del renglón.
  final List<List<_Ubicada>> filas = <List<_Ubicada>>[];
  for (final _Ubicada u in ubicadas) {
    if (filas.isNotEmpty) {
      final List<_Ubicada> f = filas.last;
      final double centro = f.map((_Ubicada x) => x.centro).reduce((double a, double b) => a + b) / f.length;
      final double alto = f.map((_Ubicada x) => x.alto).reduce(math.max);
      if ((u.centro - centro).abs() <= 0.5 * math.max(alto, u.alto)) {
        f.add(u);
        continue;
      }
    }
    filas.add(<_Ubicada>[u]);
  }

  final List<String> renglones = <String>[];
  for (final List<_Ubicada> f in filas) {
    f.sort((_Ubicada a, _Ubicada b) => a.izquierda.compareTo(b.izquierda));
    final double alto = f.map((_Ubicada x) => x.alto).reduce(math.max);
    final StringBuffer actual = StringBuffer(f.first.texto);
    for (int i = 1; i < f.length; i++) {
      if (f[i].izquierda - f[i - 1].derecha > _separacionMaxima * alto) {
        renglones.add(actual.toString());
        actual.clear();
        actual.write(f[i].texto);
      } else {
        actual.write('$separadorDePiezas${f[i].texto}');
      }
    }
    renglones.add(actual.toString());
  }
  return <String>[...renglones, for (final LineaLeida l in aparte) l.texto.trim()].join('\n');
}
