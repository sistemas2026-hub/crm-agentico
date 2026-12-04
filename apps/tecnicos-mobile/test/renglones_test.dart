/// LOS RENGLONES DE UNA FOTO, POR POSICIÓN (04/12/2026). El recibo pone los
/// rótulos en una columna y los valores en otra, y el lector devuelve primero
/// todos los rótulos y después todos los valores: «Dirección:» quedaba lejos
/// de su dirección. Se arman los renglones como los ve una persona.
library;

import 'dart:math' as math;

import 'package:campo/core/cotejo/renglones.dart';
import 'package:flutter_test/flutter_test.dart';

/// Una línea horizontal: arriba-izquierda en (x, y), de ancho `w` y alto `h`.
LineaLeida _h(String t, double x, double y, double w, [double h = 20]) => LineaLeida(t, <math.Point<double>>[
      math.Point<double>(x, y), math.Point<double>(x + w, y),
      math.Point<double>(x + w, y + h), math.Point<double>(x, y + h),
    ]);

/// La misma línea con la foto girada 90°: el texto se lee de abajo hacia
/// arriba (la cédula atravesada en una foto vertical).
LineaLeida _girada(LineaLeida l) => LineaLeida(l.texto, <math.Point<double>>[
      for (final math.Point<double> p in l.esquinas) math.Point<double>(p.y, 2000 - p.x),
    ]);

//  Como lo devuelve el lector: primero la columna de rótulos, después la de valores.
final List<LineaLeida> _recibo = <LineaLeida>[
  _h('Nombre:', 100, 100, 90), _h('Dirección:', 100, 130, 110), _h('Localidad:', 100, 160, 110),
  _h('PEDRO PEREZ', 240, 100, 200), _h('KR 1 CL 2 - 3', 240, 130, 220), _h('CIUDAD', 240, 160, 120),
];

void main() {
  test('el rótulo y su valor quedan en el mismo renglón, en el orden en que se leen', () {
    expect(enRenglones(_recibo),
        'Nombre: PEDRO PEREZ\nDirección: KR 1 CL 2 - 3\nLocalidad: CIUDAD');
  });

  test('con la foto girada sale lo mismo', () {
    expect(enRenglones(<LineaLeida>[for (final LineaLeida l in _recibo) _girada(l)]),
        'Nombre: PEDRO PEREZ\nDirección: KR 1 CL 2 - 3\nLocalidad: CIUDAD');
  });

  test('un rótulo chico y su valor grande debajo son dos renglones', () {
    expect(enRenglones(<LineaLeida>[
      _h('Apellidos', 300, 100, 60, 10), _h('PEREZ GOMEZ', 300, 114, 180, 22),
    ]), 'Apellidos\nPEREZ GOMEZ');
  });

  test('algo lejos en el mismo renglón va aparte, no pegado a la dirección', () {
    expect(enRenglones(<LineaLeida>[_h('Dirección: KR 1 CL 2', 100, 130, 220), _h('24', 900, 130, 20)]),
        'Dirección: KR 1 CL 2\n24');
  });

  test('esquinas que no siguen el sentido del texto: no se arma, se usa lo de siempre', () {
    //  Más alto que ancho en la mayoría: las esquinas no vienen en el sentido de lectura.
    expect(enRenglones(<LineaLeida>[_h('PEREZ GOMEZ', 0, 0, 20, 200), _h('JUAN', 0, 300, 20, 100)]), isNull);
    expect(enRenglones(const <LineaLeida>[]), isNull);
  });
}
