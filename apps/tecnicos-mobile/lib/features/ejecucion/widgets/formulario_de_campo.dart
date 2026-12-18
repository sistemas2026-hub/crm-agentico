import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../../core/acciones/lector_de_codigo.dart';
import '../../../core/cotejo/aviso_de_cotejo.dart';
import '../../../core/cotejo/cotejo_de_foto.dart';
import '../../../demo/field_mock_data.dart';
import '../../../core/theme/app_theme.dart';
import '../campo_del_formulario.dart';

/// El formulario de campo: el aspecto del diseño, el contenido del backend.
///
/// Las preguntas **no viven acá**. Llegan con la orden en
/// `formulario_campos_json` y cambian por tipo de trabajo, por empresa y por
/// versión del esquema. Este widget solo decide cómo se dibuja cada tipo de
/// campo y avisa cuando el técnico responde; quién guarda, valida y encola
/// sigue siendo la pantalla de ejecución.
///
/// Por eso el diseño de Stitch se copió como *forma*, no como contenido: sus
/// tres preguntas de ejemplo no están escritas en ningún lado de este archivo.
class FormularioDeCampo extends StatelessWidget {
  const FormularioDeCampo({
    super.key,
    required this.campos,
    required this.valores,
    required this.controladores,
    required this.alCambiar,
    this.mostrarDatosFuturos = FieldMockData.modoDemo,
    this.conEncabezado = true,
    this.textoDelPrecinto,
  });

  /// LA FOTO COTEJA LO ESCRITO (04/12/2026): el texto que el teléfono leyó de
  /// la foto marcada `precinto`. Nulo: no hay foto en este teléfono y no se
  /// dice nada. Ver `core/cotejo/`.
  final String? textoDelPrecinto;

  /// Los campos **ya interpretados**.
  ///
  /// No se reciben crudos a propósito. Leer el esquema acá adentro fue lo que
  /// produjo dos lecturas distintas del mismo campo: este widget buscaba las
  /// opciones en `opciones` mientras el servidor las manda en
  /// `reglas.options`, y un campo de selección obligatorio salía con "Sin
  /// opciones definidas". Quien arma esta lista es `CampoDelFormulario`.
  final List<CampoDelFormulario> campos;

  /// Lo respondido hasta ahora (base del servidor + lo escrito sin enviar).
  final Map<String, dynamic> valores;

  /// Un controlador por campo de texto, creado por la pantalla para que el
  /// cursor no se reinicie en cada redibujo.
  final Map<String, TextEditingController> controladores;

  /// Se llama con la clave del campo y el valor nuevo. La persistencia es
  /// inmediata: la hace quien recibe este aviso.
  final void Function(String clave, dynamic valor) alCambiar;

  final bool mostrarDatosFuturos;

  /// Sin la tarjeta ni el rótulo «Formulario de Validación»: solo los campos.
  ///
  /// Lo usa la ejecución por pasos (17/10/2026), donde cada paso ya tiene su
  /// título y su tarjeta. Repetir el rótulo dentro de cada paso hacía que tres
  /// pasos parecieran tres formularios distintos.
  final bool conEncabezado;

  @override
  Widget build(BuildContext context) {
    if (!conEncabezado) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: _camposNumerados(context),
      );
    }
    return Container(
      padding: const EdgeInsets.all(AppSpacing.lg),
      decoration: BoxDecoration(
        color: AppColors.surfaceContainerLowest,
        borderRadius: AppRadius.brTarjeta,
        boxShadow: AppTheme.sombraNivel1,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Row(
            children: <Widget>[
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Text('Formulario de Validación', style: AppTypography.tituloChico),
                    Text(
                      'Parámetros técnicos obligatorios de campo',
                      style: AppTypography.cuerpoChico,
                    ),
                  ],
                ),
              ),
              const Icon(Icons.tune, size: 20, color: AppColors.outline),
            ],
          ),
          const SizedBox(height: AppSpacing.lg),
          if (campos.isEmpty)
            Text(
              'Esta orden no trae formulario de campo. Registrá la evidencia '
              'fotográfica y cerrala.',
              style: AppTypography.cuerpoChico,
            )
          else
            ..._camposNumerados(context),
        ],
      ),
    );
  }

  /// El diseño numera las preguntas que se contestan eligiendo, y deja sin
  /// número el interruptor y la medición. Si el número saliera del índice del
  /// arreglo, un booleano en el medio haría saltar la cuenta a la vista.
  List<Widget> _camposNumerados(BuildContext context) {
    final List<Widget> salida = <Widget>[];
    var numero = 0;

    for (var i = 0; i < campos.length; i++) {
      final CampoDelFormulario campo = campos[i];
      final bool llevaNumero =
          !campo.esBooleano && !campo.unidad.toLowerCase().contains('dbm');
      if (llevaNumero) numero++;

      if (i > 0) salida.add(const SizedBox(height: AppSpacing.lg));
      salida.add(_campo(context, campo, llevaNumero ? numero : null));
    }

    return salida;
  }

  Widget _campo(BuildContext context, CampoDelFormulario campo, int? numero) {
    final String clave = campo.id;
    final String etiqueta = campo.titulo;
    final String tipo = campo.tipo;
    final bool obligatorio = campo.obligatorio;
    final String? unidad = campo.unidad.isEmpty ? null : campo.unidad;
    final String? ayuda = campo.ayuda.isEmpty ? null : campo.ayuda;

    switch (tipo) {
      case 'seleccion':
        return _bloque(
          numero: numero,
          etiqueta: etiqueta,
          obligatorio: obligatorio,
          ayuda: ayuda,
          contenido: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              //  LAS VERIFICACIONES COMO LAS DECLARA LA PLANTILLA (04/12/2026).
              if (campo.esVerificacion && campo.seMarcaCon.isNotEmpty)
                _SeMarcaSola(hecho: campo.valor?.toString() == 'Hecho')
              else if (campo.esVerificacion && campo.lista.isNotEmpty)
                _ListaParaMarcar(
                  key: ValueKey<String>('lista-$clave'),
                  items: campo.lista,
                  hecho: campo.valor?.toString() == 'Hecho',
                  alCompletar: () => alCambiar(clave, 'Hecho'),
                )
              else
                _opciones(
                  campo.opciones,
                  clave,
                  campo.valor?.toString(),
                  campo.motivoDelError,
                  etiquetas: campo.esVerificacion && campo.textoDelBoton.isNotEmpty
                      ? <String, String>{'Hecho': campo.textoDelBoton}
                      : const <String, String>{},
                ),
              // «OTRO» CON TEXTO (18/10/2026): al elegirlo aparece la caja
              // para escribir qué fue. Lo escrito se guarda al lado del campo.
              if (campo.eligioOtro) ...<Widget>[
                const SizedBox(height: AppSpacing.sm),
                Text('¿Qué fue?', style: AppTypography.etiqueta),
                const SizedBox(height: 4),
                _entradaDeOtro(campo),
              ],
            ],
          ),
        );

      case 'booleano':
        return _interruptor(clave, etiqueta, obligatorio, ayuda);

      default:
        return _bloque(
          numero: numero,
          etiqueta: etiqueta,
          obligatorio: obligatorio,
          ayuda: ayuda,
          motivoDelError: campo.motivoDelError,
          contenido: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              if (campo.referencia != null) ...<Widget>[
                _loQueYaSeSabia(campo.referencia!),
                const SizedBox(height: AppSpacing.sm),
              ],
              _entrada(
                clave,
                tipo,
                unidad,
                conError: campo.estado == EstadoDeCampo.error,
                escaneable: campo.escaneable,
                dinero: campo.dinero,
                etiqueta: campo.titulo,
              ),
              if (campo.alProveedor == 'precinto_del_cliente' && textoDelPrecinto != null)
                _AvisoDelPrecinto(
                  key: ValueKey<String>('cotejo-$clave'),
                  valor: controladores[clave]?.text ?? (campo.valor ?? '').toString(),
                  textoDeLaFoto: textoDelPrecinto!,
                  alUsar: (String propuesta) {
                    controladores[clave]?.text = propuesta;
                    alCambiar(clave, propuesta);
                  },
                ),
            ],
          ),
        );
    }
  }

  /// Lo que la ficha ya sabía de esta medición, arriba del campo.
  ///
  /// POR QUÉ ARRIBA Y NO EN OTRA PANTALLA
  /// ------------------------------------
  /// Porque las dos lecturas sirven MÁS juntas. El técnico mide con el power
  /// meter en la casa; la OLT ya tenía la suya de la misma señal, congelada al
  /// despachar. Si difieren mucho, el problema está entre la central y el
  /// equipo — y eso solo se ve con los dos números a la vez. Estaban en
  /// pantallas distintas, así que había que memorizar uno y volver.
  ///
  /// NO VALIDA NADA. No compara, no marca en rojo, no bloquea. Muestra.
  Widget _loQueYaSeSabia(ReferenciaDeFicha referencia) {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(AppSpacing.sm),
      decoration: const BoxDecoration(
        color: AppColors.surfaceContainer,
        borderRadius: AppRadius.brTarjeta,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: <Widget>[
          if (referencia.titulo.isNotEmpty)
            Text(
              referencia.titulo.toUpperCase(),
              style: AppTypography.labelCaption
                  .copyWith(color: AppColors.outline),
            ),
          Row(
            crossAxisAlignment: CrossAxisAlignment.center,
            children: <Widget>[
              Flexible(
                child: Text(
                  referencia.valor,
                  style: AppTypography.labelTelemetry,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
              if (referencia.veredicto.isNotEmpty) ...<Widget>[
                const SizedBox(width: AppSpacing.sm),
                Flexible(
                  child: Text(
                    referencia.veredicto.replaceAll('_', ' ').toUpperCase(),
                    style: AppTypography.labelBadge
                        .copyWith(color: AppColors.onSurfaceVariant),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
              ],
            ],
          ),
          // La hora va SIEMPRE con el valor: al congelarse, una medición deja
          // de ser una medición y pasa a ser un registro de lo que se veía en
          // un momento. Sin la hora al lado se lee como la señal de ahora.
          if (referencia.medidaEn != null)
            Text(
              'medida ${_cuando(referencia.medidaEn!)}',
              style: AppTypography.labelCaption,
            ),
        ],
      ),
    );
  }

  static String _cuando(DateTime f) {
    String dos(int n) => n.toString().padLeft(2, '0');
    return '${dos(f.day)}/${dos(f.month)} ${dos(f.hour)}:${dos(f.minute)}';
  }


  /// La forma común: número, etiqueta y debajo la respuesta.
  Widget _bloque({
    required int? numero,
    required String etiqueta,
    required bool obligatorio,
    required Widget contenido,
    String? ayuda,
    String? alDerecha,
    String motivoDelError = '',
  }) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Expanded(
              child: Text.rich(
                TextSpan(
                  children: <InlineSpan>[
                    TextSpan(text: numero == null ? etiqueta : '$numero. $etiqueta'),
                    if (obligatorio)
                      const TextSpan(
                        text: ' *',
                        style: TextStyle(color: AppColors.error),
                      ),
                  ],
                ),
                style: AppTypography.etiqueta.copyWith(color: AppColors.onSurface),
              ),
            ),
            if (alDerecha != null) ...<Widget>[
              const SizedBox(width: AppSpacing.sm),
              Text(
                alDerecha,
                style: AppTypography.etiquetaChica.copyWith(
                  color: AppColors.secondary,
                  fontWeight: FontWeight.w600,
                ),
              ),
            ],
          ],
        ),
        //  LA AYUDA, DEBAJO DE SU TÍTULO Y ANTES DE LOS BOTONES (04/12/2026).
        //  El usuario: «que las leyendas explicativas indiquen bien a qué hacen
        //  referencia». Abajo de los botones quedaba pegada al dato SIGUIENTE.
        if (ayuda != null && ayuda.isNotEmpty) ...<Widget>[
          const SizedBox(height: 2),
          Text(ayuda, style: AppTypography.etiquetaChica),
        ],
        const SizedBox(height: AppSpacing.sm),
        contenido,
        // El motivo va pegado al campo, no en un resumen al final.
        //
        // Antes el error se detectaba y no se dibujaba: un -45 dBm fuera del
        // rango se veia igual que un valor bueno, y el tecnico se enteraba
        // abajo, en un contador que ni siquiera nombraba el campo.
        if (motivoDelError.isNotEmpty) ...<Widget>[
          const SizedBox(height: AppSpacing.xs),
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              const Icon(Icons.error_outline, size: 14, color: AppColors.error),
              const SizedBox(width: 4),
              Expanded(
                child: Text(
                  motivoDelError,
                  style: AppTypography.etiquetaChica
                      .copyWith(color: AppColors.error),
                ),
              ),
            ],
          ),
        ],
      ],
    );
  }


  /// Las opciones, como botones grandes: con guantes y al sol, una lista
  /// desplegable obliga a apuntar dos veces a un texto chico.
  Widget _opciones(
    List<String> opciones,
    String clave,
    String? valorActual,
    String motivoDelError, {
    //  Lo que DICE cada botón, si no es la opción misma (04/12/2026): «Hecho»
    //  que se lee «Informado». Se guarda la opción, no la etiqueta.
    Map<String, String> etiquetas = const <String, String>{},
  }) {
    if (opciones.isEmpty) {
      // Antes decía "Sin opciones definidas", que le habla al programador.
      // Quien lee esto está en la calle y necesita saber dos cosas: que no es
      // culpa suya y a quién avisar.
      return Container(
        width: double.infinity,
        padding: const EdgeInsets.all(AppSpacing.sm),
        decoration: const BoxDecoration(
          color: AppColors.errorContainer,
          borderRadius: AppRadius.brCampo,
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            const Icon(Icons.error_outline,
                size: 16, color: AppColors.onErrorContainer),
            const SizedBox(width: AppSpacing.sm),
            Expanded(
              child: Text(
                motivoDelError.isEmpty
                    ? 'Este campo llegó sin opciones para elegir.'
                    : motivoDelError,
                style: AppTypography.cuerpoChico
                    .copyWith(color: AppColors.onErrorContainer),
              ),
            ),
          ],
        ),
      );
    }

    final int columnas = opciones.length <= 3 ? opciones.length : 2;
    final List<Widget> filas = <Widget>[];

    for (var i = 0; i < opciones.length; i += columnas) {
      final List<dynamic> grupo =
          opciones.sublist(i, math.min(i + columnas, opciones.length));
      filas.add(
        Row(
          children: <Widget>[
            for (var j = 0; j < columnas; j++) ...<Widget>[
              if (j > 0) const SizedBox(width: AppSpacing.xs),
              Expanded(
                child: j < grupo.length
                    ? _BotonOpcion(
                        key: Key('opcion-$clave-${grupo[j]}'),
                        texto: etiquetas[grupo[j].toString()] ?? grupo[j].toString(),
                        seleccionado: grupo[j].toString() == valorActual,
                        alTocar: () => alCambiar(clave, grupo[j].toString()),
                      )
                    : const SizedBox.shrink(),
              ),
            ],
          ],
        ),
      );
      if (i + columnas < opciones.length) {
        filas.add(const SizedBox(height: AppSpacing.xs));
      }
    }

    return Column(children: filas);
  }

  /// Un sí/no, con su bloque condicional debajo.
  Widget _interruptor(String clave, String etiqueta, bool obligatorio, String? ayuda) {
    final bool encendido = valores[clave] == true;

    return Container(
      padding: const EdgeInsets.all(AppSpacing.md),
      decoration: const BoxDecoration(
        color: AppColors.surfaceContainerLow,
        borderRadius: AppRadius.brTarjeta,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Row(
            children: <Widget>[
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Text(
                      '$etiqueta${obligatorio ? ' *' : ''}',
                      style: AppTypography.etiqueta.copyWith(color: AppColors.onSurface),
                    ),
                    if (ayuda != null && ayuda.isNotEmpty)
                      Text(ayuda, style: AppTypography.etiquetaChica),
                  ],
                ),
              ),
              const SizedBox(width: AppSpacing.sm),
              _Interruptor(
                key: Key('interruptor-$clave'),
                encendido: encendido,
                alCambiar: (bool valor) => alCambiar(clave, valor),
              ),
            ],
          ),
          // CAMPO-DATA-026 · La sugerencia de reemplazo todavía no existe: no
          // hay inventario que cruzar. Se muestra cuando el técnico dice que sí
          // —esa parte es real— y nunca se guarda con la respuesta.
          if (encendido && mostrarDatosFuturos) ...<Widget>[
            const SizedBox(height: AppSpacing.md),
            Text(
              'EQUIPO SUGERIDO PARA REEMPLAZO',
              style: AppTypography.etiquetaChica.copyWith(
                color: AppColors.primary,
                fontWeight: FontWeight.w700,
                letterSpacing: 0.6,
              ),
            ),
            const SizedBox(height: AppSpacing.xs),
            Container(
              padding: const EdgeInsets.all(AppSpacing.md),
              decoration: const BoxDecoration(
                color: AppColors.surfaceContainer,
                borderRadius: AppRadius.brTarjeta,
              ),
              child: Row(
                children: <Widget>[
                  const Icon(Icons.memory, size: 18, color: AppColors.secondary),
                  const SizedBox(width: AppSpacing.sm),
                  Expanded(
                    child: Text(
                      FieldMockData.equipoSugerido,
                      style: AppTypography.etiqueta.copyWith(color: AppColors.onSurface),
                    ),
                  ),
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                    decoration: const BoxDecoration(
                      color: AppColors.exitoFondo,
                      borderRadius: AppRadius.brChico,
                    ),
                    child: Text(
                      FieldMockData.equipoSugeridoStock,
                      style: AppTypography.etiquetaChica.copyWith(
                        color: AppColors.exitoTexto,
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ],
        ],
      ),
    );
  }

  /// Lee un código con la cámara y lo escribe en el campo.
  ///
  /// CANCELAR NO BORRA LO QUE HABIA. El lector devuelve `null` cuando la
  /// persona salió sin leer, y eso es distinto de una lectura vacía: alguien
  /// que tecleó medio serial, abrió el lector por las dudas y salió no puede
  /// perder lo que llevaba. Es la misma distinción que el propio lector
  /// documenta, y la que ya respeta el consumo de material.
  ///
  /// NO VALIDA LO LEIDO. El lector entrega el texto crudo; un plan de seriales
  /// no es igual en dos marcas de ONT, y rechazar el que no encaja le quitaría
  /// al técnico la única forma rápida que tiene. Lo que llegue queda en el
  /// campo, a la vista, y se puede corregir a mano.
  Future<void> _leerConLaCamara(
      BuildContext contexto, String clave, String etiqueta) async {
    final String? leido = await LectorDeCodigo.abrir(
      contexto,
      titulo: etiqueta.isEmpty ? 'Leer el código' : etiqueta,
      ayuda: 'Apuntá al código. Si no se lee, se puede escribir a mano.',
    );
    if (leido == null || leido.isEmpty) {
      return;
    }
    controladores[clave]?.text = leido;
    alCambiar(clave, leido);
  }

  /// Texto y números. La lectura óptica se escribe grande y centrada porque es
  /// el dato que el técnico compara contra el umbral mientras lo mide.
  /// La caja de «Otro». Su controlador se crea acá la primera vez: la
  /// pantalla los arma por campo de la plantilla, y este no es uno.
  Widget _entradaDeOtro(CampoDelFormulario campo) {
    controladores.putIfAbsent(
      campo.idOtro,
      () => TextEditingController(text: campo.textoOtro),
    );
    return _entrada(
      campo.idOtro,
      'texto',
      null,
      conError: campo.textoOtro.trim().isEmpty,
    );
  }

  Widget _entrada(String clave, String tipo, String? unidad,
      {bool conError = false, bool escaneable = false, bool dinero = false,
      String etiqueta = ''}) {
    final bool esNumero = tipo == 'numero' || tipo == 'decimal' || tipo == 'integer';
    //  DINERO (26/11/2026): pesos enteros, con «$» delante y «efectivo»
    //  detrás. Sin signo ni coma: la plata que se recibe no es negativa y un
    //  «80.000» con punto se leería como ochenta.
    final bool esDinero = dinero && esNumero;
    final bool esMedicionOptica = (unidad ?? '').toLowerCase().contains('dbm');

    //  SOLO EN TEXTO. Un número no está en ninguna etiqueta de código de
    //  barras, y la caja del número ya está ocupada por la unidad a la
    //  derecha: meter ahí un botón taparía el `dBm`.
    final bool conLector = escaneable && !esNumero;

    final Widget caja = Container(
      height: esNumero ? AppSpacing.objetivoTactilAmplio : AppSpacing.objetivoTactil,
      decoration: BoxDecoration(
        color: conError ? AppColors.errorContainer : AppColors.surfaceContainer,
        borderRadius: AppRadius.brTarjeta,
        // El borde sólo aparece cuando hay error: un recuadro permanente
        // alrededor de cada campo hace que el del campo malo no se distinga.
        border: conError
            ? Border.all(color: AppColors.error, width: 1.5)
            : null,
      ),
      child: Stack(
        alignment: Alignment.center,
        children: <Widget>[
          TextField(
            controller: controladores[clave],
            keyboardType: esDinero
                ? TextInputType.number
                : esNumero
                    ? const TextInputType.numberWithOptions(decimal: true, signed: true)
                    : TextInputType.text,
            inputFormatters: esDinero
                ? <TextInputFormatter>[FilteringTextInputFormatter.digitsOnly]
                : null,
            textAlign: esNumero ? TextAlign.center : TextAlign.start,
            style: esNumero
                ? AppTypography.medicion.copyWith(color: AppColors.onSurface)
                : AppTypography.cuerpo.copyWith(color: AppColors.onSurface),
            decoration: InputDecoration(
              border: InputBorder.none,
              isDense: true,
              contentPadding: EdgeInsets.only(
                left: AppSpacing.md,
                //  Lugar para el botón: sin esto el serial pasa por debajo.
                right: conLector ? AppSpacing.objetivoTactil : AppSpacing.md,
                top: AppSpacing.sm,
                bottom: AppSpacing.sm,
              ),
              hintText: esDinero ? '0' : (esNumero ? '-00.0' : null),
            ),
            onChanged: (String val) {
              dynamic valor = val;
              if (esNumero && val.isNotEmpty) {
                valor = num.tryParse(val) ?? val;
              }
              alCambiar(clave, valor);
            },
          ),
          if (esDinero)
            Positioned(
              left: AppSpacing.md,
              child: Text(
                r'$',
                style: AppTypography.medicion.copyWith(color: AppColors.secondary),
              ),
            ),
          if (esDinero && (unidad == null || unidad.isEmpty))
            Positioned(
              right: AppSpacing.md,
              bottom: AppSpacing.sm,
              child: Text(
                'efectivo',
                style: AppTypography.etiquetaChica.copyWith(color: AppColors.outline),
              ),
            ),
          if (esNumero && unidad != null && unidad.isNotEmpty)
            Positioned(
              right: AppSpacing.md,
              bottom: AppSpacing.sm,
              child: Text(
                unidad,
                style: AppTypography.etiquetaChica.copyWith(color: AppColors.outline),
              ),
            ),
          //  EL LECTOR, cuando la plantilla lo pidió.
          //
          //  `Builder` para tener un `context` sin pasarlo por toda la cadena
          //  de helpers: este widget es `StatelessWidget` y `_entrada` se
          //  llama desde tres lugares distintos.
          if (conLector)
            Positioned(
              right: 0,
              child: Builder(
                builder: (BuildContext contexto) => IconButton(
                  onPressed: () => _leerConLaCamara(contexto, clave, etiqueta),
                  icon: const Icon(Icons.qr_code_scanner_rounded),
                  color: AppColors.secondary,
                  tooltip: 'Leer con la cámara',
                ),
              ),
            ),
        ],
      ),
    );

    // CAMPO-DATA-027 · El medidor por Bluetooth no está integrado. El botón se
    // ve para mostrar a dónde va el producto, pero no escribe la lectura: una
    // medición inventada quedaría firmada por el técnico.
    if (!(esMedicionOptica && mostrarDatosFuturos)) return caja;

    return Row(
      children: <Widget>[
        Expanded(child: caja),
        const SizedBox(width: AppSpacing.xs),
        _BotonMedir(clave: clave),
      ],
    );
  }
}

class _BotonOpcion extends StatelessWidget {
  const _BotonOpcion({
    super.key,
    required this.texto,
    required this.seleccionado,
    required this.alTocar,
  });

  final String texto;
  final bool seleccionado;
  final VoidCallback alTocar;

  @override
  Widget build(BuildContext context) {
    //  BOTONES QUE SE VEN BOTONES (04/12/2026, el usuario: «mejorar el diseño
    //  de los botones, que se vea más presentable»). Sin elegir: fondo claro
    //  con borde, para que se lea que se puede tocar. Elegido: lleno y con ✓.
    return Material(
      color: seleccionado ? AppColors.primary : AppColors.surfaceContainerLowest,
      shape: RoundedRectangleBorder(
        borderRadius: AppRadius.brTarjeta,
        side: seleccionado
            ? BorderSide.none
            : const BorderSide(color: AppColors.outlineVariant, width: 1.2),
      ),
      child: InkWell(
        borderRadius: AppRadius.brTarjeta,
        onTap: alTocar,
        child: Container(
          height: AppSpacing.objetivoTactil,
          alignment: Alignment.center,
          padding: const EdgeInsets.symmetric(horizontal: AppSpacing.sm),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              if (seleccionado) ...<Widget>[
                const Icon(Icons.check, size: 16, color: AppColors.onPrimary),
                const SizedBox(width: AppSpacing.xs),
              ],
              Flexible(
                child: Text(
                  texto,
                  textAlign: TextAlign.center,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: AppTypography.etiqueta.copyWith(
                    color: seleccionado ? AppColors.onPrimary : AppColors.onSurface,
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _Interruptor extends StatelessWidget {
  const _Interruptor({super.key, required this.encendido, required this.alCambiar});

  final bool encendido;
  final ValueChanged<bool> alCambiar;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      toggled: encendido,
      button: true,
      child: GestureDetector(
        onTap: () => alCambiar(!encendido),
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 150),
          width: 56,
          height: 32,
          padding: const EdgeInsets.all(AppSpacing.xs),
          decoration: BoxDecoration(
            color: encendido ? AppColors.secondary : AppColors.surfaceVariant,
            borderRadius: BorderRadius.circular(AppRadius.circulo),
          ),
          child: Align(
            alignment: encendido ? Alignment.centerRight : Alignment.centerLeft,
            child: Container(
              width: 24,
              height: 24,
              decoration: const BoxDecoration(
                color: AppColors.onSecondary,
                shape: BoxShape.circle,
                boxShadow: AppTheme.sombraNivel1,
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _BotonMedir extends StatelessWidget {
  const _BotonMedir({required this.clave});

  final String clave;

  @override
  Widget build(BuildContext context) {
    return Material(
      key: Key('medidor-$clave'),
      color: AppColors.secondaryContainer,
      borderRadius: AppRadius.brTarjeta,
      child: InkWell(
        borderRadius: AppRadius.brTarjeta,
        onTap: () {
          ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(content: Text(FieldMockData.medidorPendiente)),
          );
        },
        child: Container(
          height: AppSpacing.objetivoTactilAmplio,
          padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md),
          alignment: Alignment.center,
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              const Icon(
                Icons.bluetooth_searching,
                size: 20,
                color: AppColors.onSecondaryContainer,
              ),
              const SizedBox(width: AppSpacing.xs),
              Text(
                FieldMockData.medidorBluetooth,
                style: AppTypography.etiqueta.copyWith(
                  color: AppColors.onSecondaryContainer,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}


/// El aviso debajo del precinto (04/12/2026). Con estado propio solo para
/// «Dejar el mío»: esconde el aviso para ESE valor, y si el valor cambia,
/// vuelve a evaluarse.
class _AvisoDelPrecinto extends StatefulWidget {
  const _AvisoDelPrecinto({
    super.key,
    required this.valor,
    required this.textoDeLaFoto,
    required this.alUsar,
  });

  final String valor;
  final String textoDeLaFoto;
  final void Function(String propuesta) alUsar;

  @override
  State<_AvisoDelPrecinto> createState() => _EstadoAvisoDelPrecinto();
}

class _EstadoAvisoDelPrecinto extends State<_AvisoDelPrecinto> {
  String? _dejado;

  //  Una foto NUEVA del precinto vuelve a preguntar: «Dejar el mío» valía para
  //  la foto de antes (revisión final del cotejo, 04/12/2026).
  @override
  void didUpdateWidget(covariant _AvisoDelPrecinto anterior) {
    super.didUpdateWidget(anterior);
    if (anterior.textoDeLaFoto != widget.textoDeLaFoto) _dejado = null;
  }

  @override
  Widget build(BuildContext context) {
    final String valor = widget.valor.trim();
    if (!RegExp(r'^\d+$').hasMatch(valor) || _dejado == valor) return const SizedBox.shrink();
    final ResultadoDeCotejo r = cotejarNumero(valor, widget.textoDeLaFoto,
        minimoDeDigitos: digitosMinimosPrecinto, maximoDeDiferencias: diferenciasPrecinto);
    if (r.estado == EstadoDeCotejo.incompleto) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(top: AppSpacing.xs),
      child: AvisoDeCotejo(
        resultado: r,
        textoCoincide: 'Coincide con la foto',
        textoNoCoincide: r.propuesta != null
            ? 'El precinto de la foto dice ${r.propuesta}'
            : 'La foto no muestra ese precinto: revísalo',
        alUsar: r.propuesta == null ? null : () => widget.alUsar(r.propuesta!),
        alDejar: () => setState(() => _dejado = valor),
      ),
    );
  }
}

/// UNA VERIFICACIÓN QUE SE MARCA SOLA (04/12/2026): el contrato. Sin botones:
/// dice qué espera, o que ya está. La marca la pone la pantalla de ejecución
/// cuando la orden tiene contrato.
class _SeMarcaSola extends StatelessWidget {
  const _SeMarcaSola({required this.hecho});

  final bool hecho;

  @override
  Widget build(BuildContext context) {
    final Color color = hecho ? AppColors.exito : AppColors.textoSecundario;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md, vertical: AppSpacing.sm),
      decoration: BoxDecoration(
        color: AppColors.surfaceContainerLowest,
        borderRadius: AppRadius.brTarjeta,
        border: Border.all(color: AppColors.outlineVariant),
      ),
      child: Row(
        children: <Widget>[
          Icon(hecho ? Icons.check_circle : Icons.schedule, size: 20, color: color),
          const SizedBox(width: AppSpacing.sm),
          Expanded(
            child: Text(
              hecho
                  ? 'Hecho: el contrato está confirmado'
                  : 'Pendiente: se marca solo cuando confirmes el contrato',
              style: AppTypography.cuerpoChico.copyWith(color: color, fontWeight: FontWeight.w600),
            ),
          ),
        ],
      ),
    );
  }
}

/// UNA LISTA PARA MARCAR (04/12/2026). El usuario: «el equipo configurado que
/// sea un checklist … y que al final de marcar el checklist se auto presione
/// hecho». Lo marcado a medias vive en la pantalla; al marcar el último se
/// guarda «Hecho». Ya hecho, queda fijo: un «Hecho» vacío el servidor lo
/// rechazaría, y una verificación nunca se pudo des-hacer.
class _ListaParaMarcar extends StatefulWidget {
  const _ListaParaMarcar({
    super.key,
    required this.items,
    required this.hecho,
    required this.alCompletar,
  });

  final List<String> items;
  final bool hecho;
  final VoidCallback alCompletar;

  @override
  State<_ListaParaMarcar> createState() => _EstadoListaParaMarcar();
}

class _EstadoListaParaMarcar extends State<_ListaParaMarcar> {
  final Set<int> _marcados = <int>{};

  void _tocar(int i) {
    if (widget.hecho) return;
    setState(() => _marcados.contains(i) ? _marcados.remove(i) : _marcados.add(i));
    if (_marcados.length == widget.items.length) widget.alCompletar();
  }

  @override
  Widget build(BuildContext context) {
    return Container(
      decoration: BoxDecoration(
        color: AppColors.surfaceContainerLowest,
        borderRadius: AppRadius.brTarjeta,
        border: Border.all(color: widget.hecho ? AppColors.exito : AppColors.outlineVariant),
      ),
      child: Column(
        children: <Widget>[
          for (int i = 0; i < widget.items.length; i++)
            InkWell(
              onTap: () => _tocar(i),
              child: ConstrainedBox(
                constraints: const BoxConstraints(minHeight: AppSpacing.objetivoTactil),
                child: Row(
                  children: <Widget>[
                    Checkbox(
                      value: widget.hecho || _marcados.contains(i),
                      onChanged: widget.hecho ? null : (_) => _tocar(i),
                    ),
                    Expanded(
                      child: Text('${i + 1}. ${widget.items[i]}', style: AppTypography.cuerpo),
                    ),
                  ],
                ),
              ),
            ),
          if (widget.hecho)
            Padding(
              padding: const EdgeInsets.fromLTRB(AppSpacing.md, 0, AppSpacing.md, AppSpacing.sm),
              child: Row(
                children: <Widget>[
                  const Icon(Icons.check_circle, size: 18, color: AppColors.exito),
                  const SizedBox(width: AppSpacing.xs),
                  Text('Hecho', style: AppTypography.etiqueta.copyWith(color: AppColors.exito)),
                ],
              ),
            ),
        ],
      ),
    );
  }
}
