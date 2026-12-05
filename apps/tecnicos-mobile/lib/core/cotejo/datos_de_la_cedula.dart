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
  //  En la franja los NOMBRES son solo letras, y el lector confunde algunas
  //  con números (en campo, 04/12/2026: «MOREN0», con cero). En el renglón de
  //  los nombres --casi sin dígitos; los otros dos de la franja tienen
  //  muchos-- un dígito parecido vale la letra.
  const Map<String, String> letraDe = <String, String>{
    '0': 'O', '1': 'I', '2': 'Z', '5': 'S', '6': 'G', '8': 'B',
  };
  for (final String l in lineas) {
    String limpia =
        l.replaceAll(RegExp(r'\s+'), '').replaceAll('«', '<<').replaceAll('‹', '<').toUpperCase();
    if (RegExp(r'\d').allMatches(limpia).length <= 2) {
      limpia = limpia.split('').map((String c) => letraDe[c] ?? c).join();
    }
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
        RegExp(r'Ap[ei]l|Nombre').hasMatch(l));
  }
  //  PROBADO EN CAMPO CON LA 1.0.45 (04/12/2026): el holograma y el fondo de
  //  la cédula meten ruido. Un renglón SIN LETRAS no dice nada y se saca
  //  antes de mirar el orden; el orden sigue siendo el estricto de la cédula
  //  (la revisión de la 1.0.46 midió que aflojarlo llenaba el nombre con
  //  «ESTATURA» o «COL» cuando el lector perdía el valor).
  final bool digital = <bool>[
    for (int i = 0; i < lineas.length; i++)
      if (_esRotuloDeNombre(lineas[i]) && valorAbajo[i]) true,
  ].isNotEmpty;
  //  EN LA DIGITAL, la pieza del número (NUIP) no es un nombre ni un rótulo
  //  de nombre, y en campo quedó ENTRE «Apellidos» y su valor (04/12/2026):
  //  se saca esa pieza, y el renglón si no queda nada. EN LA AMARILLA NO: ahí
  //  el «NUMERO» es la barrera de arriba del apellido, y sin ella entraba lo
  //  de encima (la marca de agua con el nombre del técnico; revisión 1.0.47).
  final RegExp delNumero = RegExp(r'N[UÚ]IP|N[UÚ]MERO', caseSensitive: false);
  final List<String> utiles = <String>[];
  for (final String l in lineas) {
    String r = l;
    if (digital) {
      r = l
          .split(RegExp(r'\s{2,}'))
          .where((String p) => !delNumero.hasMatch(p))
          .join('  ');
    }
    if (!_sinLetras(r)) utiles.add(r);
  }
  final int a = utiles.indexWhere(_esRotuloDeApellidos);
  final int n = utiles.indexWhere(_esRotuloDeNombres);
  if (a < 0 || n != a + 2) return (null, null);
  final int ia = digital ? a + 1 : a - 1;
  final int iN = digital ? n + 1 : n - 1;
  if (ia < 0 || iN >= utiles.length) return (null, null);
  final String? apellidos = _nombreDelRenglon(utiles[ia]);
  final String? nombres = _nombreDelRenglon(utiles[iN]);
  if (apellidos == null || nombres == null) return (null, null);
  return (apellidos, nombres);
}

/// El nombre de un renglón. El lector puede partir el valor en piezas
/// (`renglones.dart` las une con dos espacios) y el holograma meter ruido al
/// lado: se descartan SOLO las piezas de ruido y se une el resto. Si lo que
/// queda no es un nombre, nulo.
String? _nombreDelRenglon(String linea) {
  final List<String> piezas = <String>[
    for (final String p in linea.split(RegExp(r'\s{2,}')))
      if (!_esRuido(p)) p.trim(),
  ];
  if (piezas.isEmpty) return null;
  return _comoNombre(piezas.join(' '));
}

/// Ruido: menos de tres letras, o una letra repetida cuatro veces seguidas
/// («MMMMM»), que ningún nombre trae.
bool _esRuido(String pieza) =>
    RegExp(r'[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]').allMatches(pieza).length < 3 ||
    RegExp(r'([A-Za-z])\1{3,}', caseSensitive: false).hasMatch(pieza);

bool _sinLetras(String linea) => !RegExp(r'[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]').hasMatch(linea);

bool _esRotuloDeNombre(String linea) => _esRotuloDeApellidos(linea) || _esRotuloDeNombres(linea);

/// «APELLIDOS», también como lo equivoca el lector: en campo salió
/// «Apelidos» (04/12/2026). Y «APELLIDO» sin la S.
bool _esRotuloDeApellidos(String linea) => RegExp(r'\bAP[EI]LL?IDOS?\b').hasMatch(_llano(linea));

bool _esRotuloDeNombres(String linea) => RegExp(r'\bNOMBRES?\b').hasMatch(_llano(linea));

/// Solo letras y espacios, y que no sea otro rótulo de la cédula.
String? _comoNombre(String linea) {
  final String v = _sinMarcasRaras(linea.trim().replaceAll(RegExp(r'\s+'), ' ').toUpperCase());
  if (!RegExp(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ' ]{2,}$").hasMatch(v)) return null;
  const List<String> rotulos = <String>[
    'APELLIDO', 'APELIDO', 'NOMBRE', 'NUMERO', 'CEDULA', 'REPUBLICA', 'COLOMBIA', 'IDENTIFICACION', 'FIRMA',
    'CIUDADANIA', 'SURNAME', 'GIVEN', 'NACIONALIDAD',
    //  El resto de la cédula (revisión de la 1.0.46): si el lector pierde el
    //  valor, lo que sigue es otro rótulo y no puede entrar como nombre.
    'ESTATURA', 'SEXO', 'FECHA', 'LUGAR', 'NACIMIENTO', 'EXPEDICION', 'EXPIRACION',
    'REGISTRADOR',
  ];
  final String llano = _llano(v);
  if (rotulos.any(llano.contains)) return null;
  //  «COL» (la nacionalidad) como PALABRA: «NICOLAS» sí es un nombre.
  if (llano.split(' ').contains('COL')) return null;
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
