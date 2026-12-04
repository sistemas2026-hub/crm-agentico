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
  final (String?, String?) nombres = _apellidosYNombres(lineas);
  return DatosDeLaCedula(numero: _numero(texto), apellidos: nombres.$1, nombres: nombres.$2);
}

/// Lo que sigue a «NUMERO», «NÚMERO» o «NUIP»; si no hay rótulo, el ÚNICO
/// número con puntos de miles de 6 a 10 dígitos. Dos posibles: no se adivina.
String? _numero(String texto) {
  //  Un espacio solo entre grupos de TRES dígitos: «72.111.222 12» es el
  //  documento y un número suelto, no un documento de diez cifras.
  final RegExpMatch? rotulado = RegExp(
          r'(?:N[UÚ]MERO|NUIP)\s*[:.]?\s*(\d{1,3}(?:[. ]\d{3})+|\d{6,10})(?!\d)',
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

/// Apellidos y nombres, SOLO si las líneas vienen en el orden de la cédula.
/// En la AMARILLA el valor va ARRIBA de su rótulo:
///   PEREZ GOMEZ / APELLIDOS / JUAN CARLOS / NOMBRES
/// En la DIGITAL va ABAJO de un rótulo bilingüe (en una línea o en dos):
///   Apellidos / Surnames / PÉREZ GÓMEZ / Nombres / Given names / JUAN CARLOS
/// El formato lo dice el rótulo: con «/» o en inglés, es la digital.
///
/// REVISIÓN FINAL (04/12/2026): mirar solo la línea vecina de cada rótulo
/// ponía «CARLOS ANDRES» como apellido cuando el OCR leía los dos valores
/// antes que los dos rótulos. Un nombre en el campo equivocado es peor que
/// un campo vacío: si el orden no es exacto, los DOS quedan nulos.
(String?, String?) _apellidosYNombres(List<String> crudas) {
  //  Junta el rótulo en inglés partido en su propia línea con el de arriba.
  final List<String> lineas = <String>[];
  final List<bool> bilingue = <bool>[];
  for (final String l in crudas) {
    final String llano = _llano(l);
    final bool soloIngles = RegExp(r'^(SURNAMES?|GIVEN NAMES?)$').hasMatch(llano);
    if (soloIngles && lineas.isNotEmpty && _esRotuloDeNombre(lineas.last)) {
      bilingue[bilingue.length - 1] = true;
      continue;
    }
    lineas.add(l);
    bilingue.add(l.contains('/') || llano.contains('SURNAME') || llano.contains('GIVEN'));
  }
  final int a = lineas.indexWhere((String l) => _llano(l).contains('APELLIDOS'));
  final int n = lineas.indexWhere((String l) => _llano(l).contains('NOMBRES'));
  if (a < 0 || n != a + 2) return (null, null);
  final bool digital = bilingue[a] || bilingue[n];
  final int ia = digital ? a + 1 : a - 1;
  final int iN = digital ? n + 1 : n - 1;
  if (ia < 0 || iN >= lineas.length) return (null, null);
  final String? apellidos = _comoNombre(lineas[ia]);
  final String? nombres = _comoNombre(lineas[iN]);
  if (apellidos == null || nombres == null) return (null, null);
  return (apellidos, nombres);
}

bool _esRotuloDeNombre(String linea) {
  final String llano = _llano(linea);
  return llano.contains('APELLIDOS') || llano.contains('NOMBRES');
}

/// Solo letras y espacios, y que no sea otro rótulo de la cédula.
String? _comoNombre(String linea) {
  final String v = linea.trim().replaceAll(RegExp(r'\s+'), ' ');
  if (!RegExp(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ' ]{2,}$").hasMatch(v)) return null;
  const List<String> rotulos = <String>[
    'APELLIDOS', 'NOMBRES', 'NUMERO', 'CEDULA', 'REPUBLICA', 'COLOMBIA', 'IDENTIFICACION', 'FIRMA',
    'CIUDADANIA', 'SURNAME', 'GIVEN', 'NACIONALIDAD',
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
