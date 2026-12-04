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
}
