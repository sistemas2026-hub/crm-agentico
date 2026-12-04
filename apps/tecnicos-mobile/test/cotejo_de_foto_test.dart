/// LA FOTO COTEJA LO ESCRITO (04/12/2026). Las comparaciones, sin cámara ni
/// pantalla: lo escrito contra el texto que el teléfono leyó de la foto. Ver
/// SPEC/objetivos/cotejo-foto-datos.md.
library;

import 'package:campo/core/cotejo/cotejo_de_foto.dart';
import 'package:flutter_test/flutter_test.dart';

ResultadoDeCotejo _documento(String escrito, String leido) => cotejarNumero(escrito, leido,
    minimoDeDigitos: digitosMinimosDocumento, maximoDeDiferencias: diferenciasDocumento);
ResultadoDeCotejo _precinto(String escrito, String leido) => cotejarNumero(escrito, leido,
    minimoDeDigitos: digitosMinimosPrecinto, maximoDeDiferencias: diferenciasPrecinto);

void main() {
  group('número', () {
    test('coincide aunque la foto lo traiga con puntos o espacios', () {
      expect(_documento('1098765432', 'REPUBLICA DE COLOMBIA\nNUMERO 1.098.765.432').estado,
          EstadoDeCotejo.coincide);
      expect(_documento('1098765432', 'NUMERO 1 098 765 432 PEREZ').estado,
          EstadoDeCotejo.coincide);
    });

    test('un dígito cambiado: no coincide y la foto propone el suyo', () {
      final ResultadoDeCotejo r = _documento('1098765423', 'NUMERO 1.098.765.432');
      expect(r.estado, EstadoDeCotejo.noCoincide);
      expect(r.propuesta, '1098765432');
    });

    test('dos candidatas igual de cerca: no se propone ninguna', () {
      final ResultadoDeCotejo r = _documento('1098765400', 'NUIP 1098765401 OTRO 1098765402');
      expect(r.estado, EstadoDeCotejo.noCoincide);
      expect(r.propuesta, isNull);
    });

    test('sin ningún número parecido: no se pudo leer (callar antes que gritar)', () {
      expect(_documento('1098765432', 'FOTO BORROSA SIN NUMEROS').estado,
          EstadoDeCotejo.noSePudoLeer);
      expect(_documento('1098765432', 'FECHA 12 05 1990 ESTATURA 1.70').estado,
          EstadoDeCotejo.noSePudoLeer);
      expect(_documento('1098765432', 'CUENTA 5555511111').estado,
          EstadoDeCotejo.noSePudoLeer, reason: 'una corrida lejana no es una propuesta');
    });

    test('el cero de adelante del precinto cuenta', () {
      final ResultadoDeCotejo r = _precinto('514', 'PRECINTO 0514');
      expect(r.estado, EstadoDeCotejo.noCoincide);
      expect(r.propuesta, '0514');
      expect(_precinto('0514', 'PRECINTO 0514').estado, EstadoDeCotejo.coincide);
    });

    test('escrito vacío: no se pudo leer', () {
      expect(_documento('', 'NUMERO 1.098.765.432').estado, EstadoDeCotejo.noSePudoLeer);
    });
  });

  group('nombre', () {
    test('sin tildes ni eñes, en cualquier orden: coincide', () {
      expect(cotejarNombre('Juan', 'Pérez Muñoz', 'APELLIDOS\nPEREZ MUNOZ\nNOMBRES\nJUAN').estado,
          EstadoDeCotejo.coincide);
      expect(cotejarNombre('JUAN', 'PEREZ MUNOZ', 'PÉREZ MUÑOZ JUAN').estado,
          EstadoDeCotejo.coincide);
    });

    test('falta una palabra: se nombra como la escribió el técnico, y no se propone nada', () {
      final ResultadoDeCotejo r = cotejarNombre('Juan', 'Pérez Muñoz', 'PEREZ JUAN');
      expect(r.estado, EstadoDeCotejo.noCoincide);
      expect(r.faltan, <String>['MUÑOZ']);
      expect(r.propuesta, isNull);
    });

    test('ninguna palabra en la foto: no se pudo leer', () {
      expect(cotejarNombre('Juan', 'Pérez', 'RECIBO DE ENERGIA').estado,
          EstadoDeCotejo.noSePudoLeer);
    });
  });

  group('dirección', () {
    test('con las abreviaturas de siempre: coincide', () {
      expect(cotejarDireccion('Cra 10 # 5-20',
              'ELECTRICARIBE FACTURA\nDIRECCION CARRERA 10 NO 5 20 BARRIO CENTRO').estado,
          EstadoDeCotejo.coincide);
    });

    test('otra dirección: no coincide, sin propuesta', () {
      final ResultadoDeCotejo r = cotejarDireccion(
          'Cra 10 # 5-20', 'FACTURA DE SERVICIO\nCALLE 80 # 12-40 BARRIO NORTE');
      expect(r.estado, EstadoDeCotejo.noCoincide);
      expect(r.propuesta, isNull);
    });

    test('un texto de menos de cinco palabras: no se pudo leer', () {
      expect(cotejarDireccion('Cra 10 # 5-20', 'CALLE 80').estado, EstadoDeCotejo.noSePudoLeer);
    });
  });
}
