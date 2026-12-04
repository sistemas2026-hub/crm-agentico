/// LA DIRECCIÓN DEL RECIBO, LEÍDA DE SU FOTO  --  04/12/2026
///
/// El usuario: «en todos los recibos dice dirección y sigue la dirección». Sale
/// del texto que el teléfono ya leyó de la foto, armado por renglones
/// (`renglones.dart`). Es una PROPUESTA: el contrato la ofrece con «Usar la del
/// recibo» cuando no coincide con la escrita, nunca la pone sola.
///
/// REVISIÓN FINAL (04/12/2026): la primera «Dirección» no siempre es la del
/// cliente. La de la empresa suele ir en el encabezado, y hay «Dirección
/// electrónica» y «Dirección de cobro». Vale la que sigue al nombre del
/// cliente; sin nombre, la primera que sirva.
library;

import 'renglones.dart' show separadorDePiezas;

/// Lo que sigue a «Dirección:» hasta la columna de al lado; si el rótulo
/// está solo en su renglón, el renglón siguiente. Sin un número, no es una
/// dirección.
String? direccionDelRecibo(String texto) {
  final List<String> lineas = <String>[
    for (final String l in texto.split(RegExp(r'[\r\n]+')))
      if (l.trim().isNotEmpty) l.trim(),
  ];
  //  «Dirección» y, después, solo dos puntos o espacio: «Dirección de
  //  cobro» o «electrónica» no.
  final RegExp rotulo = RegExp(r'\bDIRECCI[OÓ]N\b\s*:?(?=\s|$)(.*)$', caseSensitive: false);
  final RegExp otraCosa = RegExp(r'^\s*(DE\b|ELECTR|WEB|DEL\b|E-?MAIL)', caseSensitive: false);
  final RegExp nombre = RegExp(r'\b(NOMBRE|SUSCRIPTOR|USUARIO|CLIENTE)\b', caseSensitive: false);

  String? primera;
  bool vioNombre = false;
  for (int i = 0; i < lineas.length; i++) {
    final RegExpMatch? m = rotulo.firstMatch(lineas[i]);
    if (m == null) {
      if (nombre.hasMatch(lineas[i])) vioNombre = true;
      continue;
    }
    final String resto = m.group(1)!;
    if (otraCosa.hasMatch(resto)) continue;
    //  Hasta la columna de al lado.
    String valor = resto.trim().split(separadorDePiezas).first.trim();
    if (valor.isEmpty && i + 1 < lineas.length) {
      valor = lineas[i + 1].split(separadorDePiezas).first.trim();
    }
    valor = valor.replaceAll(RegExp(r'\s+'), ' ').trim();
    if (valor.length < 5 || !RegExp(r'\d').hasMatch(valor)) continue;
    if (vioNombre) return valor;
    primera ??= valor;
  }
  return primera;
}
