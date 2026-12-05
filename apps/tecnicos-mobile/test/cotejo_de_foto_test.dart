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

  // ==========================================================================
  //  LO QUE ENCONTRÓ LA REVISIÓN FINAL (04/12/2026), con sus casos medidos.
  // ==========================================================================
  group('revisión: un número con puntos de miles no se parte (C1)', () {
    const String foto = 'NUMERO 1.098.765.432';
    test('un pedazo del número NO coincide', () {
      expect(_documento('765432', foto).estado, isNot(EstadoDeCotejo.coincide));
      expect(_documento('098765432', foto).estado, isNot(EstadoDeCotejo.coincide));
      expect(_documento('1098765', foto).estado, isNot(EstadoDeCotejo.coincide));
    });
    test('la foto nunca propone un pedazo', () {
      expect(_documento('109876', foto).propuesta, isNot('1098765'));
      expect(_documento('10987654', foto).propuesta, isNot('1098765'));
      expect(_documento('098765432', foto).propuesta, anyOf(isNull, '1098765432'));
    });
    test('con espacios de miles se junta entero, y una fecha al lado no se pega', () {
      expect(_documento('1098765432', 'NUMERO 1 098 765 432').estado, EstadoDeCotejo.coincide);
      expect(_documento('1098765432', 'NUMERO 1.098.765.432 12 05 1990').estado,
          EstadoDeCotejo.coincide);
    });
  });

  group('revisión: un carácter mal leído no hace proponer quitar un dígito (I1)', () {
    test('I, l y O pegados a dígitos se leen como 1 y 0', () {
      expect(_documento('1098765432', 'NUMERO I.098.765.432').estado, EstadoDeCotejo.coincide);
      expect(_documento('1098765432', 'NUMERO l.098.765.432').estado, EstadoDeCotejo.coincide);
      expect(_precinto('0514', 'PRECINTO O514').estado, EstadoDeCotejo.coincide);
    });
    test('una candidata que es lo escrito sin un borde: la foto perdió un carácter, no se propone', () {
      final ResultadoDeCotejo r = _documento('1098765432', 'NUMERO ?.098.765.432');
      expect(r.estado, EstadoDeCotejo.noSePudoLeer);
      expect(r.propuesta, isNull);
      expect(_precinto('0514', 'PRECINTO ?514').propuesta, isNull);
    });
    test('el cero de adelante sigue proponiéndose cuando falta en lo ESCRITO', () {
      expect(_precinto('514', 'PRECINTO 0514').propuesta, '0514');
    });
  });

  group('revisión: la dirección se busca en una línea del recibo, no en todo (I2)', () {
    const String recibo = 'EMPRESA DE ENERGIA S.A. NIT 800.123.456-7\n'
        'CARRERA 19 # 24-56 BARRANQUILLA\n'
        'FACTURA No 123456789 CUENTA 5555511111\n'
        'DIRECCION DEL SUMINISTRO\n'
        'CALLE 80 # 12-40\n'
        'FECHA EXPEDICION 10/05/2026 PAGO OPORTUNO 09/06/2026 SUSPENSION 20/06/2026\n'
        'CONSUMO 150 KWH VALOR 85.000';
    test('la del suministro coincide', () {
      expect(cotejarDireccion('Calle 80 # 12-40', recibo).estado, EstadoDeCotejo.coincide);
    });
    test('otras direcciones NO coinciden con un recibo cualquiera', () {
      for (final String d in <String>[
        'Cra 10 # 5-20', 'Calle 10 # 5-20', 'Carrera 9 # 30-20', 'Calle 15 # 22-10'
      ]) {
        expect(cotejarDireccion(d, recibo).estado, EstadoDeCotejo.noCoincide, reason: d);
      }
    });
    test('una dirección partida en dos líneas igual coincide', () {
      expect(cotejarDireccion('Calle 80 # 12-40', 'FACTURA DE ENERGIA\nCALLE 80\n# 12-40 CENTRO').estado,
          EstadoDeCotejo.coincide);
    });
  });

  group('revisión: mientras se escribe no se avisa (M1, re-graduado: avisar de más)', () {
    test('un número a medias es «incompleto», no gris ni amarillo', () {
      expect(_documento('109876', 'NUMERO 1.098.765.432').estado, EstadoDeCotejo.incompleto);
      expect(_documento('12', 'NUMERO 1.098.765.432').estado, EstadoDeCotejo.incompleto);
      expect(_precinto('05', 'PRECINTO 0514').estado, EstadoDeCotejo.incompleto);
    });
    test('un apellido a medias es «incompleto»', () {
      expect(cotejarNombre('Juan', 'PE', 'PEREZ JUAN').estado, EstadoDeCotejo.incompleto);
    });
  });

  // ==========================================================================
  //  REVISIÓN FINAL DE LA 1.0.43 (04/12/2026), casos medidos por el revisor.
  // ==========================================================================
  group('revisión 1.0.43: la O de «No.» no es un cero (I1)', () {
    test('«PRECINTO No.0514» coincide con 0514, y nunca propone 00514', () {
      expect(_precinto('0514', 'PRECINTO No.0514').estado, EstadoDeCotejo.coincide);
      expect(_documento('1098765432', 'C.C. No.1098765432').estado, EstadoDeCotejo.coincide);
    });
    test('la O suelta pegada al número sigue siendo cero', () {
      expect(_precinto('0514', 'PRECINTO O514').estado, EstadoDeCotejo.coincide);
    });
  });

  group('revisión 1.0.43: al que le falta UN dígito se le avisa (I2)', () {
    test('al documento le falta el último: la foto propone el completo', () {
      final ResultadoDeCotejo r = _documento('109876543', 'NUMERO 1.098.765.432');
      expect(r.estado, EstadoDeCotejo.noCoincide);
      expect(r.propuesta, '1098765432');
    });
    test('al precinto le falta el último', () {
      expect(_precinto('051', 'PRECINTO 0514').propuesta, '0514');
    });
    test('un nombre al que le falta una letra se avisa', () {
      expect(cotejarNombre('Juan', 'Gómez', 'JUANA GOMEZ').faltan, <String>['JUAN']);
    });
  });

  group('revisión 1.0.43: la misma dirección escrita distinto coincide (M6, re-graduado)', () {
    const String recibo = 'FACTURA DE ENERGIA\nDIRECCION CL 45B # 12-30\nVALOR 85.000 CONSUMO 150';
    test('«Calle 45 B» es «CL 45B»', () {
      expect(cotejarDireccion('Calle 45 B # 12-30', recibo).estado, EstadoDeCotejo.coincide);
    });
    test('«Diagonal» es «DIAG», y «Cra10» pegado es «Cra 10»', () {
      expect(cotejarDireccion('Diagonal 4 # 2-10', 'RECIBO DE AGUA\nDIAG 4 # 2-10 BARRIO SUR').estado,
          EstadoDeCotejo.coincide);
      expect(cotejarDireccion('Cra10 # 5-20', 'RECIBO DE GAS\nCARRERA 10 # 5-20 CENTRO').estado,
          EstadoDeCotejo.coincide);
    });
  });

  group('revisión: nombres compuestos y eñes combinadas (M2, re-graduado)', () {
    test('un apellido con guion', () {
      expect(cotejarNombre('Juan', 'Pérez-Gómez', 'PEREZ GOMEZ\nJUAN').estado, EstadoDeCotejo.coincide);
    });
    test('una eñe escrita como N más tilde combinante', () {
      expect(cotejarNombre('Juan', 'MUÑOZ', 'MUÑOZ JUAN').estado, EstadoDeCotejo.coincide);
    });
  });
}
