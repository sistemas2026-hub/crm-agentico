import 'package:campo/features/ejecucion/cierre_de_orden.dart';
import 'package:flutter_test/flutter_test.dart';

/// Qué deja cerrar un trabajo y qué no.
///
/// LO QUE CUIDAN ESTAS PRUEBAS
/// ---------------------------
/// Dos errores opuestos, y los dos caros.
///
/// Dejar cerrar sin lo obligatorio manda al técnico a la casa siguiente con un
/// trabajo que el servidor va a rechazar; cuando eso se descubre, ya está a
/// veinte cuadras y el cliente cerró la puerta.
///
/// Bloquear por lo que no corresponde —una foto opcional, un material que
/// nadie gastó, una cola que todavía no subió— deja a la cuadrilla parada en
/// una vereda esperando señal. Y lo que hace es enseñarle a la gente a evitar
/// la aplicación.
///
/// La frontera la decide Dexter con `obligatorio`, no el teléfono.
void main() {
  List<Map<String, dynamic>> foto(String id, {bool obligatorio = true}) =>
      <Map<String, dynamic>>[
        {'id': id, 'descripcion': 'Foto $id', 'obligatorio': obligatorio},
      ];

  CierreDeOrden evaluar({
    List<String> camposSinLlenar = const <String>[],
    List<dynamic> requisitos = const <dynamic>[],
    List<Map<String, dynamic>> fotos = const <Map<String, dynamic>>[],
    List<Map<String, dynamic>> materiales = const <Map<String, dynamic>>[],
    bool exigeFirma = false,
    bool hayFirma = false,
    bool firmaSinSubir = false,
  }) =>
      CierreDeOrden.evaluar(
        camposObligatoriosSinLlenar: camposSinLlenar,
        requisitosDeFoto: requisitos,
        fotosCapturadas: fotos,
        materialesRegistrados: materiales,
        exigeFirma: exigeFirma,
        hayFirma: hayFirma,
        firmaSinSubir: firmaSinSubir,
      );

  group('1. Un trabajo sin nada pendiente se puede cerrar', () {
    test('Sin fotos pedidas y sin material, cierra', () {
      final cierre = evaluar();

      expect(cierre.puedeCerrar, isTrue);
      expect(cierre.bloqueantes, isEmpty);
    });

    test('El checklist tiene siempre las mismas líneas', () {
      // Un checklist que aparece y desaparece obliga a leerlo entero cada vez.
      final vacio = evaluar();
      final lleno = evaluar(
        requisitos: foto('a'),
        fotos: <Map<String, dynamic>>[{'requisito_id': 'a'}],
        materiales: <Map<String, dynamic>>[
          {'estado': 'confirmado', 'resultado': 'aceptado'},
        ],
      );

      expect(vacio.requisitos.map((r) => r.titulo).toList(), <String>[
        'Datos del trabajo',
        'Evidencia fotográfica',
        'Materiales utilizados',
      ]);
      expect(lleno.requisitos.map((r) => r.titulo).toList(),
          vacio.requisitos.map((r) => r.titulo).toList());
    });
  });

  group('2. Lo obligatorio lo decide Dexter', () {
    test('Un campo obligatorio sin llenar bloquea', () {
      final cierre = evaluar(camposSinLlenar: <String>['Potencia RX']);

      expect(cierre.puedeCerrar, isFalse);
      expect(cierre.bloqueantes.single.titulo, 'Datos del trabajo');
      expect(cierre.bloqueantes.single.detalle, contains('Potencia RX'));
    });

    test('Una foto obligatoria sin tomar bloquea', () {
      final cierre = evaluar(requisitos: foto('a'));

      expect(cierre.puedeCerrar, isFalse);
      expect(cierre.bloqueantes.single.titulo, 'Evidencia fotográfica');
    });

    test('Una foto OPCIONAL sin tomar no bloquea, pero se ve', () {
      final cierre = evaluar(requisitos: foto('a', obligatorio: false));

      expect(cierre.puedeCerrar, isTrue);
      final linea = cierre.requisitos
          .firstWhere((r) => r.titulo == 'Evidencia fotográfica');
      expect(linea.estado, EstadoDeRequisito.opcional);
      expect(linea.detalle, contains('opcional'));
    });

    test('Con la obligatoria tomada, la opcional que falta no bloquea', () {
      final cierre = evaluar(
        requisitos: <dynamic>[
          ...foto('a'),
          ...foto('b', obligatorio: false),
        ],
        fotos: <Map<String, dynamic>>[{'requisito_id': 'a'}],
      );

      expect(cierre.puedeCerrar, isTrue);
    });

    test('Varios campos sin llenar se cuentan, no se enumeran', () {
      final cierre = evaluar(
        camposSinLlenar: <String>['Potencia RX', 'Serial ONT', 'Puerto'],
      );

      expect(cierre.bloqueantes.single.detalle, contains('3'));
    });
  });

  group('3. Los materiales nunca bloquean', () {
    test('Una OT sin materiales cierra igual', () {
      // Hay trabajos que no gastan nada: una revisión, una medición. Exigir
      // material ahí obligaría a inventar un consumo para poder cerrar.
      final cierre = evaluar();

      final linea = cierre.requisitos
          .firstWhere((r) => r.titulo == 'Materiales utilizados');
      expect(linea.estado, EstadoDeRequisito.opcional);
      expect(cierre.puedeCerrar, isTrue);
    });

    test('Una OT con consumo confirmado lo muestra completo', () {
      final cierre = evaluar(materiales: <Map<String, dynamic>>[
        {'estado': 'confirmado', 'resultado': 'aceptado'},
        {'estado': 'confirmado', 'resultado': 'aceptado'},
      ]);

      final linea = cierre.requisitos
          .firstWhere((r) => r.titulo == 'Materiales utilizados');
      expect(linea.estado, EstadoDeRequisito.completo);
      expect(linea.detalle, contains('2'));
    });

    test('Un consumo sin subir no bloquea, pero se avisa', () {
      final cierre = evaluar(materiales: <Map<String, dynamic>>[
        {'estado': 'pendiente'},
      ]);

      final linea = cierre.requisitos
          .firstWhere((r) => r.titulo == 'Materiales utilizados');
      expect(linea.estado, EstadoDeRequisito.sinSubir);
      expect(cierre.puedeCerrar, isTrue);
      expect(cierre.hayPendienteDeSubir, isTrue);
    });

    test('Un descuadre se ve con su motivo y tampoco bloquea', () {
      final cierre = evaluar(materiales: <Map<String, dynamic>>[
        {
          'estado': 'confirmado',
          'resultado': 'descuadre',
          'motivo': 'Se registraron 30 y había 24.',
        },
      ]);

      final linea = cierre.requisitos
          .firstWhere((r) => r.titulo == 'Materiales utilizados');
      expect(linea.estado, EstadoDeRequisito.conConflicto);
      expect(linea.detalle, contains('30'));
      expect(cierre.puedeCerrar, isTrue,
          reason: 'el trabajo se hizo; el descuadre lo resuelve la oficina');
      expect(cierre.hayConflictos, isTrue);
    });

    test('Un equipo repetido también se ve', () {
      final cierre = evaluar(materiales: <Map<String, dynamic>>[
        {
          'estado': 'confirmado',
          'resultado': 'conflicto',
          'motivo': 'La serie 48575448A9B0C1 ya figura instalada.',
        },
      ]);

      expect(cierre.hayConflictos, isTrue);
      final linea = cierre.requisitos
          .firstWhere((r) => r.titulo == 'Materiales utilizados');
      expect(linea.detalle, contains('48575448A9B0C1'));
    });
  });

  group('4. La firma, solo si esta empresa la pide', () {
    test('Sin exigencia, no aparece la línea', () {
      final cierre = evaluar(exigeFirma: false);

      expect(
        cierre.requisitos.any((r) => r.titulo == 'Firma del cliente'),
        isFalse,
        reason: 'no se inventa un requisito que nadie declaró',
      );
    });

    test('Exigida y sin firmar, bloquea', () {
      final cierre = evaluar(exigeFirma: true, hayFirma: false);

      expect(cierre.puedeCerrar, isFalse);
      expect(cierre.bloqueantes.single.titulo, 'Firma del cliente');
    });

    test('Firmada, deja cerrar', () {
      final cierre = evaluar(exigeFirma: true, hayFirma: true);

      expect(cierre.puedeCerrar, isTrue);
    });

    test('Firmada sin subir tampoco bloquea: la cola sube sola', () {
      final cierre = evaluar(
        exigeFirma: true, hayFirma: true, firmaSinSubir: true,
      );

      expect(cierre.puedeCerrar, isTrue);
      expect(cierre.hayPendienteDeSubir, isTrue);
      final linea =
          cierre.requisitos.firstWhere((r) => r.titulo == 'Firma del cliente');
      expect(linea.estado, EstadoDeRequisito.sinSubir);
      expect(linea.detalle, contains('señal'));
    });
  });

  group('5. Cerrar sin señal es cerrar', () {
    test('Todo hecho y nada subido: se puede cerrar igual', () {
      // Un trabajo terminado sin señal está terminado. Bloquear acá dejaría a
      // la cuadrilla esperando red en la puerta del cliente.
      final cierre = evaluar(
        requisitos: foto('a'),
        fotos: <Map<String, dynamic>>[{'requisito_id': 'a'}],
        materiales: <Map<String, dynamic>>[{'estado': 'pendiente'}],
        exigeFirma: true,
        hayFirma: true,
        firmaSinSubir: true,
      );

      expect(cierre.puedeCerrar, isTrue);
      expect(cierre.hayPendienteDeSubir, isTrue,
          reason: 'pero el técnico tiene que saber que no llegó a la oficina');
    });

    test('Lo pendiente de subir no se confunde con lo pendiente de hacer', () {
      final cierre = evaluar(
        materiales: <Map<String, dynamic>>[{'estado': 'pendiente'}],
      );

      expect(cierre.bloqueantes, isEmpty);
      expect(cierre.hayPendienteDeSubir, isTrue);
    });
  });

  /// LA FOTO VIEJA NO CIERRA UNA ORDEN DEVUELTA (09/11/2026).
  ///
  /// El usuario: «solo me notifica una sola vez que la orden fue devuelta;
  /// después la mando y ya no notifica, pero la orden sigue apareciendo otra
  /// vez». Y al mismo tiempo: «queda en enviando cambios al servidor y después
  /// salen 5 cambios pendientes, y sigue así».
  ///
  /// Era un solo defecto. El servidor exige evidencia NUEVA para lo que se
  /// pidió rehacer (`validador.py`, CORRECCION_PENDIENTE: «la anterior queda
  /// en el historial pero no alcanza»). El checklist de la aplicación no
  /// miraba la vuelta en ninguna línea: daba por satisfecho el requisito con
  /// la foto vieja y dejaba tocar «Finalizar». El cierre salía, el servidor lo
  /// rechazaba, la orden no salía nunca de devuelta --y no volvía a avisar,
  /// porque no había una devolución nueva--.
  group('una orden devuelta exige foto nueva', () {
    final DateTime devueltaEn = DateTime(2026, 11, 9, 10, 0);

    Map<String, dynamic> foto(String requisito, DateTime cuando) =>
        <String, dynamic>{
          'requisito_id': requisito,
          'capturada_en': cuando.millisecondsSinceEpoch,
        };

    List<Map<String, dynamic>> requisitos() => <Map<String, dynamic>>[
          <String, dynamic>{
            'id': 'foto_roseta',
            'titulo': 'Foto de la roseta',
            'obligatorio': true,
          },
          <String, dynamic>{
            'id': 'foto_ont',
            'titulo': 'Foto de la ONT',
            'obligatorio': true,
          },
        ];

    CierreDeOrden conFotos(
      List<Map<String, dynamic>> fotos, {
      LoDevuelto devuelto = LoDevuelto.nada,
    }) =>
        CierreDeOrden.evaluar(
          camposObligatoriosSinLlenar: const <String>[],
          requisitosDeFoto: requisitos(),
          fotosCapturadas: fotos,
          materialesRegistrados: const <Map<String, dynamic>>[],
          exigeFirma: false,
          hayFirma: false,
          devuelto: devuelto,
        );

    test('EL DEFECTO: con la foto de antes de la devolución, NO se puede cerrar',
        () {
      final cierre = conFotos(
        <Map<String, dynamic>>[
          foto('foto_roseta', devueltaEn.subtract(const Duration(hours: 3))),
          foto('foto_ont', devueltaEn.subtract(const Duration(hours: 3))),
        ],
        devuelto: LoDevuelto(
          requisitos: const <String>{'foto_roseta'},
          desde: devueltaEn,
        ),
      );

      expect(cierre.puedeCerrar, isFalse,
          reason: 'el servidor lo iba a rechazar igual, y nadie se enteraba');
    });

    test('con la foto rehecha después de la devolución, sí', () {
      final cierre = conFotos(
        <Map<String, dynamic>>[
          foto('foto_roseta', devueltaEn.add(const Duration(minutes: 20))),
          foto('foto_ont', devueltaEn.subtract(const Duration(hours: 3))),
        ],
        devuelto: LoDevuelto(
          requisitos: const <String>{'foto_roseta'},
          desde: devueltaEn,
        ),
      );

      expect(cierre.puedeCerrar, isTrue);
    });

    /// Lo que NO se pidió rehacer se satisface con la de cualquier vuelta:
    /// mandar a repetir una foto que nadie objetó sería rehacer trabajo bueno,
    /// y es la misma regla que aplica el servidor.
    test('lo que nadie objetó NO hay que repetirlo', () {
      final cierre = conFotos(
        <Map<String, dynamic>>[
          foto('foto_roseta', devueltaEn.add(const Duration(minutes: 20))),
          //  Esta es vieja, y está bien que lo sea.
          foto('foto_ont', devueltaEn.subtract(const Duration(days: 2))),
        ],
        devuelto: LoDevuelto(
          requisitos: const <String>{'foto_roseta'},
          desde: devueltaEn,
        ),
      );

      expect(cierre.puedeCerrar, isTrue);
    });

    /// EL SERVIDOR LO EXIGE AUNQUE SEA OPCIONAL: «if not obligatorio and eid
    /// not in a_corregir: continue». Si acá solo contaran las obligatorias,
    /// una foto opcional devuelta dejaria cerrar y el servidor rechazaria el
    /// cierre -- el mismo defecto, por otra puerta.
    test('una foto OPCIONAL que se pidio rehacer tambien bloquea', () {
      final cierre = CierreDeOrden.evaluar(
        camposObligatoriosSinLlenar: const <String>[],
        requisitosDeFoto: <Map<String, dynamic>>[
          <String, dynamic>{
            'id': 'foto_extra',
            'titulo': 'Foto adicional',
            'obligatorio': false,
          },
        ],
        fotosCapturadas: <Map<String, dynamic>>[
          foto('foto_extra', devueltaEn.subtract(const Duration(hours: 5))),
        ],
        materialesRegistrados: const <Map<String, dynamic>>[],
        exigeFirma: false,
        hayFirma: false,
        devuelto: LoDevuelto(
          requisitos: const <String>{'foto_extra'},
          desde: devueltaEn,
        ),
      );

      expect(cierre.puedeCerrar, isFalse);
    });

    test('sin devolución, todo sigue como antes', () {
      final cierre = conFotos(<Map<String, dynamic>>[
        foto('foto_roseta', devueltaEn.subtract(const Duration(days: 5))),
        foto('foto_ont', devueltaEn.subtract(const Duration(days: 5))),
      ]);

      expect(cierre.puedeCerrar, isTrue);
    });

    /// FAIL-CLOSED. Sin hora no se puede distinguir lo nuevo de lo viejo, y
    /// dejar pasar lo que el servidor va a rechazar es lo que produjo este
    /// defecto.
    test('sin hora de devolución, o sin hora de captura, se pide igual', () {
      final sinHoraDeDevolucion = conFotos(
        <Map<String, dynamic>>[foto('foto_roseta', devueltaEn), foto('foto_ont', devueltaEn)],
        devuelto: const LoDevuelto(
          requisitos: <String>{'foto_roseta'},
          desde: null,
        ),
      );
      expect(sinHoraDeDevolucion.puedeCerrar, isFalse);

      final sinHoraDeCaptura = conFotos(
        <Map<String, dynamic>>[
          <String, dynamic>{'requisito_id': 'foto_roseta'},
          foto('foto_ont', devueltaEn),
        ],
        devuelto: LoDevuelto(
          requisitos: const <String>{'foto_roseta'},
          desde: devueltaEn,
        ),
      );
      expect(sinHoraDeCaptura.puedeCerrar, isFalse);
    });

    test('la tomada en el mismo instante de la devolución cuenta como nueva', () {
      //  El borde: `isBefore` es estricto a proposito, para no descartar una
      //  foto por milisegundos de reloj.
      final cierre = conFotos(
        <Map<String, dynamic>>[foto('foto_roseta', devueltaEn), foto('foto_ont', devueltaEn)],
        devuelto: LoDevuelto(
          requisitos: const <String>{'foto_roseta'},
          desde: devueltaEn,
        ),
      );

      expect(cierre.puedeCerrar, isTrue);
    });
  });

  //  «FALTA» NOMBRA EL DATO (04/12/2026). El usuario: «cuando en un paso le
  //  falte algo, le indique cuál es el campo que falta». Antes decía
  //  «Falta: Datos del trabajo · Evidencia fotográfica».
  group('«Falta» nombra cada dato y cada foto', () {
    final List<Map<String, dynamic>> fotos = <Map<String, dynamic>>[
      <String, dynamic>{'id': 'cedula', 'titulo': 'Cédula por delante', 'obligatorio': true},
      <String, dynamic>{'id': 'opcional', 'titulo': 'Opcional', 'obligatorio': false},
    ];
    test('los datos vacíos y las fotos obligatorias, por nombre', () {
      final CierreDeOrden c = evaluar(camposSinLlenar: <String>['Valor de la instalación'],
          requisitos: fotos);
      expect(textoDeLoQueFalta(c.bloqueantes), 'Valor de la instalación · Cédula por delante');
    });
    test('con más de tres, se nombran tres y «y N más»', () {
      final CierreDeOrden c = evaluar(
          camposSinLlenar: <String>['Uno', 'Dos', 'Tres', 'Cuatro', 'Cinco']);
      expect(textoDeLoQueFalta(c.bloqueantes), 'Uno · Dos · Tres y 2 más');
    });
    test('un requisito sin nombres (la firma) se nombra por su título', () {
      final CierreDeOrden c = evaluar(exigeFirma: true);
      expect(textoDeLoQueFalta(c.bloqueantes), contains('Firma'));
    });
  });
}
