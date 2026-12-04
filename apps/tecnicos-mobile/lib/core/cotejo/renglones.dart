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

class _Ubicada {
  _Ubicada(this.texto, this.izquierda, this.derecha, this.centro, this.alto);
  final String texto;
  final double izquierda;
  final double derecha;
  final double centro;
  final double alto;
}

/// Más lejos que esto (en altos de renglón), dos líneas a la misma altura son
/// cosas distintas: un número del gráfico no se pega a la dirección.
const double _separacionMaxima = 3;

String? enRenglones(List<LineaLeida> lineas) {
  final List<LineaLeida> validas = <LineaLeida>[
    for (final LineaLeida l in lineas)
      if (l.esquinas.length == 4 && l.texto.trim().isNotEmpty) l,
  ];
  //  El sentido de lectura: la suma de los «arriba-izquierda → arriba-derecha».
  //  Solo cuentan las líneas de 3 letras o más: una «M» suelta es más alta
  //  que ancha y no dice nada.
  double sx = 0, sy = 0;
  int largas = 0, coherentes = 0;
  for (final LineaLeida l in validas) {
    final math.Point<double> a = l.esquinas[0], b = l.esquinas[1], d = l.esquinas[3];
    sx += b.x - a.x;
    sy += b.y - a.y;
    if (l.texto.trim().length >= 3) {
      largas++;
      if (a.distanceTo(b) >= a.distanceTo(d)) coherentes++;
    }
  }
  if (largas == 0 || coherentes * 2 <= largas || (sx == 0 && sy == 0)) return null;

  final double angulo = math.atan2(sy, sx);
  final double c = math.cos(angulo), s = math.sin(angulo);
  final List<_Ubicada> ubicadas = <_Ubicada>[];
  for (final LineaLeida l in validas) {
    final List<double> xs = <double>[for (final math.Point<double> p in l.esquinas) p.x * c + p.y * s];
    final List<double> ys = <double>[for (final math.Point<double> p in l.esquinas) -p.x * s + p.y * c];
    final double arriba = ys.reduce(math.min), abajo = ys.reduce(math.max);
    ubicadas.add(_Ubicada(l.texto.trim(), xs.reduce(math.min), xs.reduce(math.max),
        (arriba + abajo) / 2, abajo - arriba));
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
        actual.write(' ${f[i].texto}');
      }
    }
    renglones.add(actual.toString());
  }
  return renglones.join('\n');
}
