/// LOS RENGLONES DE UNA FOTO, POR POSICIÓN (04/12/2026). El recibo pone los
/// rótulos en una columna y los valores en otra, y el lector devuelve primero
/// todos los rótulos y después todos los valores: «Dirección:» quedaba lejos
/// de su dirección. Se arman los renglones como los ve una persona.
library;

import 'dart:math' as math;

import 'package:campo/core/cotejo/cotejo_de_foto.dart';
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

//  La cédula digital, como en la foto de campo: rótulo chico y valor grande debajo.
final List<LineaLeida> _cedulaDigital = <LineaLeida>[
  _h('REPÚBLICA DE COLOMBIA', 300, 40, 320, 26), _h('NUIP 1.098.765.432', 420, 76, 200, 16),
  _h('Apellidos', 300, 100, 60, 10), _h('PEREZ GOMEZ', 300, 114, 180, 22),
  _h('Nombres', 300, 146, 56, 10), _h('JUAN CARLOS', 300, 160, 190, 22),
];

void main() {
  test('el rótulo y su valor quedan en el mismo renglón, en el orden en que se leen', () {
    expect(enRenglones(_recibo),
        'Nombre:  PEDRO PEREZ\nDirección:  KR 1 CL 2 - 3\nLocalidad:  CIUDAD');
  });

  test('con la foto girada sale lo mismo', () {
    expect(enRenglones(<LineaLeida>[for (final LineaLeida l in _recibo) _girada(l)]),
        'Nombre:  PEDRO PEREZ\nDirección:  KR 1 CL 2 - 3\nLocalidad:  CIUDAD');
  });

  //  REVISIÓN FINAL (04/12/2026): la marca de agua de la cámara va derecha
  //  sobre la cédula atravesada. Sumar todos los sentidos inclinaba el giro y
  //  fundía «Apellidos» con su valor: los nombres volvían a salir vacíos.
  test('la cédula girada con la marca de agua derecha: la marca no tuerce los renglones', () {
    final String? r = enRenglones(<LineaLeida>[
      for (final LineaLeida l in _cedulaDigital) _girada(l),
      _h('04/12/2026, 17:17', 20, 1900, 400, 30),
    ]);
    expect(r, 'REPÚBLICA DE COLOMBIA\nNUIP 1.098.765.432\nApellidos\nPEREZ GOMEZ\nNombres\nJUAN CARLOS\n'
        '04/12/2026, 17:17', reason: 'lo que va en otro sentido sale aparte, al final');
  });

  test('el recibo con un texto vertical al margen: los rótulos siguen con sus valores', () {
    final String? r = enRenglones(<LineaLeida>[
      ..._recibo,
      _girada(_h('VIGILADO SUPERSERVICIOS', 0, 1950, 400, 20)),
    ]);
    expect(r, startsWith('Nombre:  PEDRO PEREZ\nDirección:  KR 1 CL 2 - 3\nLocalidad:  CIUDAD'));
  });

  test('dos números a la misma altura no se pegan en uno', () {
    final String r = enRenglones(<LineaLeida>[
      _h('1098765432', 100, 100, 200), _h('170', 330, 100, 60),
    ])!;
    expect(cotejarNumero('1098765432', r, minimoDeDigitos: 6, maximoDeDiferencias: 2).estado, EstadoDeCotejo.coincide);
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
