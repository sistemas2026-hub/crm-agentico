/// LA DIRECCIÓN DEL RECIBO (04/12/2026). El usuario: «en todos los recibos dice
/// dirección y sigue la dirección». Es una propuesta para el contrato, que el
/// técnico usa o no.
library;

import 'package:campo/core/cotejo/datos_del_recibo.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('lo que sigue a «Dirección:» en el mismo renglón', () {
    expect(direccionDelRecibo('DATOS DEL CONTRATO\nNombre: PEDRO PEREZ\nDirección: KR 1B CL 2 - 3 APTO 4\n'
        'Localidad: CIUDAD'), 'KR 1B CL 2 - 3 APTO 4');
  });

  test('sin tilde, sin dos puntos y en mayúsculas', () {
    expect(direccionDelRecibo('DIRECCION CRA 5 # 10-20'), 'CRA 5 # 10-20');
  });

  test('el rótulo solo en su renglón: la dirección es el siguiente', () {
    expect(direccionDelRecibo('Dirección:\nCRA 5 # 10-20\nBarrio'), 'CRA 5 # 10-20');
  });

  //  REVISIÓN FINAL (04/12/2026): la primera «Dirección» no siempre es la del
  //  cliente.
  test('la dirección de la empresa en el encabezado no gana: vale la que sigue al nombre', () {
    expect(direccionDelRecibo('GASES S.A.\nDirección: Cra 57 # 99A-65 Barranquilla\n'
        'DATOS DEL CONTRATO\nNombre:  PEDRO PEREZ\nDirección:  KR 1 CL 2 - 3'), 'KR 1 CL 2 - 3');
  });

  test('«Dirección electrónica» y «de cobro» no son la del servicio', () {
    expect(direccionDelRecibo('Dirección electrónica: pqr2024@empresa.co'), isNull);
    expect(direccionDelRecibo('Dirección de cobro: CRA 5 # 10-20'), isNull);
  });

  test('el valor termina donde empieza la columna de al lado', () {
    expect(direccionDelRecibo('Dirección:  KR 1 CL 2 - 3  Estrato: 3'), 'KR 1 CL 2 - 3');
  });

  test('sin número no es una dirección', () {
    expect(direccionDelRecibo('Dirección: ver al respaldo'), isNull);
    expect(direccionDelRecibo('FOTO BORROSA'), isNull);
  });
}
