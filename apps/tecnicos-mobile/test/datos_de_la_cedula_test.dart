/// EL CONTRATO SALE DE LA FOTO DE LA CÉDULA (04/12/2026). El usuario: «si es a
/// nombre de otra persona se monta la cédula y lee los datos y genere el
/// precontrato con esos nuevos datos». Ver SPEC/objetivos/titular-desde-la-cedula.md.
library;

import 'package:campo/core/cotejo/datos_de_la_cedula.dart';
import 'package:flutter_test/flutter_test.dart';

const String _amarilla = 'REPUBLICA DE COLOMBIA\nIDENTIFICACION PERSONAL\nCEDULA DE CIUDADANIA\n'
    'NUMERO 1.098.765.432\nPEREZ GOMEZ\nAPELLIDOS\nJUAN CARLOS\nNOMBRES\nFIRMA';

const String _digital = 'REPÚBLICA DE COLOMBIA\nCédula de Ciudadanía\nNUIP 1.098.765.432\n'
    'Apellidos / Surnames\nPÉREZ GÓMEZ\nNombres / Given names\nJUAN CARLOS\n'
    'Nacionalidad / Nationality COL';

void main() {
  test('la cédula amarilla: el valor va ARRIBA de su rótulo', () {
    final DatosDeLaCedula d = leerLaCedula(_amarilla);
    expect(d.numero, '1098765432');
    expect(d.apellidos, 'PEREZ GOMEZ');
    expect(d.nombres, 'JUAN CARLOS');
  });

  test('la cédula digital: el valor va ABAJO del rótulo bilingüe', () {
    final DatosDeLaCedula d = leerLaCedula(_digital);
    expect(d.numero, '1098765432');
    expect(d.apellidos, 'PÉREZ GÓMEZ');
    expect(d.nombres, 'JUAN CARLOS');
  });

  test('las dos caras juntas (el reverso no confunde)', () {
    final DatosDeLaCedula d = leerLaCedula(
        '$_amarilla\nFECHA DE NACIMIENTO 12-MAY-1990\nESTATURA 1.70 G.S. RH O+\nSEXO M');
    expect(d.numero, '1098765432');
    expect(d.nombres, 'JUAN CARLOS');
  });

  test('sin rótulo de número: el único número con puntos de miles', () {
    expect(leerLaCedula('CEDULA\n1.098.765.432\nPEREZ\nAPELLIDOS').numero, '1098765432');
  });

  test('lo que no se lee queda NULO, no inventado', () {
    final DatosDeLaCedula d = leerLaCedula('FOTO BORROSA');
    expect(d.numero, isNull);
    expect(d.apellidos, isNull);
    expect(d.nombres, isNull);
    //  Un «valor» con números (otro rótulo, una fecha) no es un nombre.
    expect(leerLaCedula('NUMERO 1.098.765.432\nAPELLIDOS\n12-MAY-1990\nNOMBRES').apellidos, isNull);
  });

  test('dos números con puntos y ningún rótulo: no se adivina', () {
    expect(leerLaCedula('1.098.765.432\n52.111.222').numero, isNull);
  });

  //  REVISIÓN FINAL (04/12/2026): un OCR desordenado ponía un valor en el campo
  //  equivocado. Si el orden no es el de la cédula, los dos quedan NULOS.
  group('un OCR desordenado no pone un nombre en el campo equivocado', () {
    void sinNombres(String texto) {
      final DatosDeLaCedula d = leerLaCedula(texto);
      expect(d.apellidos, isNull, reason: texto);
      expect(d.nombres, isNull, reason: texto);
    }

    test('amarilla con los dos valores antes de los dos rótulos',
        () => sinNombres('PEREZ DIAZ\nCARLOS ANDRES\nAPELLIDOS\nNOMBRES'));
    test('amarilla con el rótulo leído antes que su valor',
        () => sinNombres('NUMERO 72.111.222\nAPELLIDOS\nPEREZ DIAZ\nNOMBRES\nCARLOS ANDRES'));
    test('el rótulo de la cédula no es un apellido',
        () => sinNombres('CEDULA\nDE CIUDADANIA\nAPELLIDOS'));

    test('digital con «Apellidos» y «Surnames» partidos en dos líneas: lee bien', () {
      final DatosDeLaCedula d = leerLaCedula(
          'Apellidos\nSurnames\nPÉREZ GÓMEZ\nNombres\nGiven names\nJUAN');
      expect(d.apellidos, 'PÉREZ GÓMEZ');
      expect(d.nombres, 'JUAN');
    });
  });

  test('un número suelto después del documento no se le pega', () {
    expect(leerLaCedula('NUMERO 72.111.222 12').numero, '72111222');
    //  Los grupos de tres separados por espacio sí son el documento.
    expect(leerLaCedula('NUMERO 1 098 765 432').numero, '1098765432');
    //  Más de diez cifras no es una cédula.
    expect(leerLaCedula('NUMERO 1.234.567.890.123').numero, isNull);
  });

  //  LA CÉDULA DIGITAL DE VERDAD (probada en campo, 04/12/2026): los rótulos
  //  van solo en español, «Apellidos» y «Nombres», con el valor DEBAJO. La
  //  regla esperaba «/ Surnames» y la leía como amarilla: dejó todo vacío.
  test('la digital con rótulos solo en español: el valor va debajo', () {
    final DatosDeLaCedula d = leerLaCedula('CÉDULA DE CIUDADANÍA\nREPÚBLICA DE COLOMBIA\n'
        'NUIP 1.098.765.432\nApellidos\nPEREZ GOMEZ\nNombres\nJUAN CARLOS\n'
        'Nacionalidad Estatura Sexo\nCOL 1.70 M');
    expect(d.numero, '1098765432');
    expect(d.apellidos, 'PEREZ GOMEZ');
    expect(d.nombres, 'JUAN CARLOS');
  });

  test('una marca rara del lector sobre una letra no tumba el nombre', () {
    final DatosDeLaCedula d = leerLaCedula('Apellidos\nPEREZ DIAŹ\nNombres\nJUAN CARLOS');
    expect(d.apellidos, 'PEREZ DIAZ');
  });

  //  EL REVERSO DE LA DIGITAL trae la franja de máquina: apellidos «<<»
  //  nombres. Es el respaldo cuando el frente no se pudo leer.
  test('del reverso: la franja de máquina', () {
    final DatosDeLaCedula d = leerLaCedula('ICCOL0012345678001<<<<<<<<<<\n'
        '9001017M3001014COL1098765432<5\nPEREZ<GOMEZ<<JUAN<CARLOS<<<<<<<');
    expect(d.apellidos, 'PEREZ GOMEZ');
    expect(d.nombres, 'JUAN CARLOS');
  });

  test('la franja con espacios que mete el lector, y el frente manda si se leyó', () {
    expect(leerLaCedula('PEREZ < GOMEZ << JUAN <<<').apellidos, 'PEREZ GOMEZ');
    final DatosDeLaCedula d = leerLaCedula('Apellidos\nPÉREZ GÓMEZ\nNombres\nJUAN CARLOS\n'
        'PEREZ<GOMEZ<<JUAN<CARLOS<<<');
    expect(d.apellidos, 'PÉREZ GÓMEZ', reason: 'el frente trae las tildes');
  });

  test('otro rótulo de la cédula en el lugar del valor no es un nombre', () {
    final DatosDeLaCedula d = leerLaCedula('FIRMA\nAPELLIDOS\nJUAN\nNOMBRES');
    expect(d.apellidos, isNull);
    expect(d.nombres, isNull);
  });
}
