/// LA DIRECCIÓN DEL RECIBO, LEÍDA DE SU FOTO  --  04/12/2026
///
/// El usuario: «en todos los recibos dice dirección y sigue la dirección». Sale
/// del texto que el teléfono ya leyó de la foto, armado por renglones
/// (`renglones.dart`). Es una PROPUESTA: el contrato la ofrece con «Usar la del
/// recibo» cuando no coincide con la escrita, nunca la pone sola.
library;

/// Lo que sigue a «Dirección» (con o sin tilde y dos puntos); si el rótulo
/// está solo en su renglón, el renglón siguiente. Sin un número, no es una
/// dirección.
String? direccionDelRecibo(String texto) {
  final List<String> lineas = <String>[
    for (final String l in texto.split(RegExp(r'[\r\n]+')))
      if (l.trim().isNotEmpty) l.trim(),
  ];
  final RegExp rotulo = RegExp(r'DIRECCI[OÓ]N\s*:?\s*(.*)$', caseSensitive: false);
  for (int i = 0; i < lineas.length; i++) {
    final RegExpMatch? m = rotulo.firstMatch(lineas[i]);
    if (m == null) continue;
    String valor = m.group(1)!.trim();
    if (valor.isEmpty && i + 1 < lineas.length) valor = lineas[i + 1];
    valor = valor.replaceAll(RegExp(r'\s+'), ' ').trim();
    if (valor.length >= 5 && RegExp(r'\d').hasMatch(valor)) return valor;
  }
  return null;
}
