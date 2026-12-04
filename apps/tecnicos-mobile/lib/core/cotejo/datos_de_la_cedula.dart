/// LOS DATOS DE UNA CÉDULA, LEÍDOS DE SU FOTO  --  04/12/2026
///
/// El usuario: «si es a nombre de otra persona se monta la cédula y lee los
/// datos y genere el precontrato con esos nuevos datos». Ver
/// SPEC/objetivos/titular-desde-la-cedula.md.
///
/// Sale del texto que el teléfono ya leyó de la foto (`texto_de_las_fotos.dart`).
/// LO QUE NO SE LEE QUEDA NULO, NO INVENTADO: lo leído es una propuesta que el
/// técnico revisa en el contrato, nunca un dato que se confirma solo.
library;

class DatosDeLaCedula {
  const DatosDeLaCedula({this.numero, this.apellidos, this.nombres});

  final String? numero;
  final String? apellidos;
  final String? nombres;

  bool get vacio => numero == null && apellidos == null && nombres == null;
}

/// Lo que se puede leer de la cédula en `texto` (las dos caras juntas sirven).
DatosDeLaCedula leerLaCedula(String texto) {
  final List<String> lineas = <String>[
    for (final String l in texto.split(RegExp(r'[\r\n]+')))
      if (l.trim().isNotEmpty) l.trim(),
  ];
  return DatosDeLaCedula(
    numero: _numero(texto),
    apellidos: _valorDelRotulo(lineas, 'APELLIDOS'),
    nombres: _valorDelRotulo(lineas, 'NOMBRES'),
  );
}

/// Lo que sigue a «NUMERO», «NÚMERO» o «NUIP»; si no hay rótulo, el ÚNICO
/// número con puntos de miles de 6 a 10 dígitos. Dos posibles: no se adivina.
String? _numero(String texto) {
  final RegExpMatch? rotulado = RegExp(r'(?:N[UÚ]MERO|NUIP)\s*[:.]?\s*(\d[\d. ]{4,16}\d)',
          caseSensitive: false)
      .firstMatch(texto);
  if (rotulado != null) {
    final String n = rotulado.group(1)!.replaceAll(RegExp(r'\D'), '');
    if (n.length >= 6 && n.length <= 10) return n;
  }
  final Set<String> sueltos = <String>{
    for (final RegExpMatch m in RegExp(r'(?<![\d.])\d{1,3}(?:\.\d{3}){1,3}(?![\d.])').allMatches(texto))
      m.group(0)!.replaceAll('.', ''),
  }..removeWhere((String n) => n.length < 6 || n.length > 10);
  return sueltos.length == 1 ? sueltos.single : null;
}

/// El valor de un rótulo. En la cédula AMARILLA va ARRIBA («PEREZ GOMEZ» y
/// debajo «APELLIDOS»); en la DIGITAL va ABAJO de un rótulo bilingüe
/// («Apellidos / Surnames» y debajo «PÉREZ GÓMEZ»). El formato lo dice el
/// rótulo: con «/» o en inglés, es la digital.
String? _valorDelRotulo(List<String> lineas, String rotulo) {
  for (int i = 0; i < lineas.length; i++) {
    final String llano = _llano(lineas[i]);
    if (!llano.contains(rotulo)) continue;
    final bool digital = lineas[i].contains('/') ||
        llano.contains('SURNAME') ||
        llano.contains('GIVEN');
    final int j = digital ? i + 1 : i - 1;
    if (j < 0 || j >= lineas.length) return null;
    return _comoNombre(lineas[j]);
  }
  return null;
}

/// Solo letras y espacios, y que no sea otro rótulo de la cédula.
String? _comoNombre(String linea) {
  final String v = linea.trim().replaceAll(RegExp(r'\s+'), ' ');
  if (!RegExp(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ' ]{2,}$").hasMatch(v)) return null;
  const List<String> rotulos = <String>[
    'APELLIDOS', 'NOMBRES', 'NUMERO', 'CEDULA', 'REPUBLICA', 'COLOMBIA', 'IDENTIFICACION', 'FIRMA',
  ];
  final String llano = _llano(v);
  if (rotulos.any(llano.contains)) return null;
  return v.toUpperCase();
}

String _llano(String texto) {
  const Map<String, String> sinTilde = <String, String>{
    'Á': 'A', 'É': 'E', 'Í': 'I', 'Ó': 'O', 'Ú': 'U', 'Ü': 'U',
  };
  return texto.toUpperCase().split('').map((String c) => sinTilde[c] ?? c).join();
}
