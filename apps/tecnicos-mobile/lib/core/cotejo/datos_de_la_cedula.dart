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
  //  El frente manda (trae las tildes); la franja del reverso es el respaldo.
  (String?, String?) nombres = _apellidosYNombres(lineas);
  if (nombres.$1 == null) nombres = _deLaFranjaDeMaquina(lineas);
  return DatosDeLaCedula(numero: _numero(texto), apellidos: nombres.$1, nombres: nombres.$2);
}

/// EL REVERSO DE LA DIGITAL (probado en campo, 04/12/2026) trae la franja de
/// lectura por máquina, con un formato fijo: `PEREZ<GOMEZ<<JUAN<CARLOS<<<`,
/// apellidos y nombres separados por «<<». La letra es la que mejor lee el
/// teléfono, y el formato no se confunde con nada más de la cédula.
(String?, String?) _deLaFranjaDeMaquina(List<String> lineas) {
  final RegExp franja = RegExp(r'^([A-Z]{2,}(?:<[A-Z]+)*)<<([A-Z]{2,}(?:<[A-Z]+)*)<*$');
  for (final String l in lineas) {
    final String limpia =
        l.replaceAll(RegExp(r'\s+'), '').replaceAll('«', '<<').replaceAll('‹', '<').toUpperCase();
    final RegExpMatch? m = franja.firstMatch(limpia);
    if (m == null) continue;
    final String? apellidos = _comoNombre(m.group(1)!.replaceAll('<', ' '));
    final String? nombres = _comoNombre(m.group(2)!.replaceAll('<', ' '));
    if (apellidos != null && nombres != null) return (apellidos, nombres);
  }
  return (null, null);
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
/// En la DIGITAL va ABAJO del rótulo, que puede ser bilingüe:
///   Apellidos / PÉREZ GÓMEZ / Nombres / JUAN CARLOS
///   Apellidos / Surnames / PÉREZ GÓMEZ / Nombres / Given names / JUAN CARLOS
/// El formato lo dice el rótulo: la amarilla lo escribe TODO EN MAYÚSCULAS; la
/// digital, «Apellidos» con minúsculas (probado en campo, 04/12/2026), o con
/// «/» o en inglés.
///
/// REVISIÓN FINAL (04/12/2026): mirar solo la línea vecina de cada rótulo
/// ponía «CARLOS ANDRES» como apellido cuando el OCR leía los dos valores
/// antes que los dos rótulos. Un nombre en el campo equivocado es peor que
/// un campo vacío: si el orden no es exacto, los DOS quedan nulos.
(String?, String?) _apellidosYNombres(List<String> crudas) {
  //  Junta el rótulo en inglés partido en su propia línea con el de arriba.
  final List<String> lineas = <String>[];
  final List<bool> valorAbajo = <bool>[];
  for (final String l in crudas) {
    final String llano = _llano(l);
    final bool soloIngles = RegExp(r'^(SURNAMES?|GIVEN NAMES?)$').hasMatch(llano);
    if (soloIngles && lineas.isNotEmpty && _esRotuloDeNombre(lineas.last)) {
      valorAbajo[valorAbajo.length - 1] = true;
      continue;
    }
    lineas.add(l);
    valorAbajo.add(l.contains('/') ||
        llano.contains('SURNAME') ||
        llano.contains('GIVEN') ||
        RegExp(r'Apellidos|Nombres').hasMatch(l));
  }
  final int a = lineas.indexWhere((String l) => _llano(l).contains('APELLIDOS'));
  final int n = lineas.indexWhere((String l) => _llano(l).contains('NOMBRES'));
  if (a < 0 || n != a + 2) return (null, null);
  final bool digital = valorAbajo[a] || valorAbajo[n];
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
  final String v = _sinMarcasRaras(linea.trim().replaceAll(RegExp(r'\s+'), ' ').toUpperCase());
  if (!RegExp(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ' ]{2,}$").hasMatch(v)) return null;
  const List<String> rotulos = <String>[
    'APELLIDOS', 'NOMBRES', 'NUMERO', 'CEDULA', 'REPUBLICA', 'COLOMBIA', 'IDENTIFICACION', 'FIRMA',
    'CIUDADANIA', 'SURNAME', 'GIVEN', 'NACIONALIDAD',
  ];
  final String llano = _llano(v);
  if (rotulos.any(llano.contains)) return null;
  return v.toUpperCase();
}

/// Una marca que el español no usa es ruido del lector sobre la letra (en
/// campo salió «DIAŹ»): vale la letra de abajo. Las tildes y la Ñ se quedan.
String _sinMarcasRaras(String mayusculas) {
  const Map<String, String> base = <String, String>{
    'À': 'A', 'Â': 'A', 'Ä': 'A', 'Ã': 'A', 'È': 'E', 'Ê': 'E', 'Ë': 'E',
    'Ì': 'I', 'Î': 'I', 'Ï': 'I', 'Ò': 'O', 'Ô': 'O', 'Ö': 'O', 'Õ': 'O',
    'Ù': 'U', 'Û': 'U', 'Ź': 'Z', 'Ż': 'Z', 'Ž': 'Z', 'Ś': 'S', 'Š': 'S',
    'Ć': 'C', 'Č': 'C', 'Ç': 'C', 'Ń': 'N', 'Ň': 'N', 'Ý': 'Y', 'Ł': 'L',
  };
  return mayusculas.split('').map((String c) => base[c] ?? c).join();
}

String _llano(String texto) {
  const Map<String, String> sinTilde = <String, String>{
    'Á': 'A', 'É': 'E', 'Í': 'I', 'Ó': 'O', 'Ú': 'U', 'Ü': 'U',
  };
  return texto.toUpperCase().split('').map((String c) => sinTilde[c] ?? c).join();
}
