/// «NO PUDE ACTIVAR LA ONU» (06/12/2026): la hoja donde el técnico dice por qué.
///
/// La regla y los motivos viven en `onu_antes_de_enviar.dart`. Acá solo se
/// pregunta: el motivo, y —si es «otro»— qué pasó, con sus palabras.
library;

import 'package:flutter/material.dart';

import '../../../core/theme/app_theme.dart';
import '../onu_antes_de_enviar.dart';

/// Abre la hoja. Devuelve el aviso, o nulo si se cerró sin avisar.
Future<AvisoDeOnu?> pedirAvisoDeOnu(BuildContext context, {AvisoDeOnu? actual}) =>
    showModalBottomSheet<AvisoDeOnu>(
      context: context,
      isScrollControlled: true,
      builder: (BuildContext _) => SafeArea(child: HojaDeAvisoDeOnu(actual: actual)),
    );

class HojaDeAvisoDeOnu extends StatefulWidget {
  const HojaDeAvisoDeOnu({super.key, this.actual});

  /// El aviso que ya había, para cambiarlo sin volver a escribir.
  final AvisoDeOnu? actual;

  @override
  State<HojaDeAvisoDeOnu> createState() => _EstadoHojaDeAvisoDeOnu();
}

class _EstadoHojaDeAvisoDeOnu extends State<HojaDeAvisoDeOnu> {
  String? _motivo;
  late final TextEditingController _detalle;

  @override
  void initState() {
    super.initState();
    _motivo = widget.actual?.motivo;
    _detalle = TextEditingController(text: widget.actual?.detalle ?? '');
  }

  @override
  void dispose() {
    _detalle.dispose();
    super.dispose();
  }

  AvisoDeOnu? get _aviso =>
      _motivo == null ? null : AvisoDeOnu(motivo: _motivo!, detalle: _detalle.text);

  @override
  Widget build(BuildContext context) {
    final AvisoDeOnu? aviso = _aviso;
    final String? falta = aviso == null ? 'Elige el motivo.' : aviso.loQueLeFalta;
    final bool esOtro = _motivo == motivoOtro;
    return Padding(
      padding: EdgeInsets.fromLTRB(
        AppSpacing.margen,
        AppSpacing.md,
        AppSpacing.margen,
        AppSpacing.md + MediaQuery.of(context).viewInsets.bottom,
      ),
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            Text('¿Por qué no pudiste activar la ONU?', style: AppTypography.tituloChico),
            const SizedBox(height: AppSpacing.xs),
            Text(
              'La oficina lo lee antes de aprobar la instalación y la activa '
              'desde allá, o te devuelve el trabajo.',
              style: AppTypography.cuerpoChico.copyWith(color: AppColors.onSurfaceVariant),
            ),
            const SizedBox(height: AppSpacing.sm),
            Wrap(
              spacing: AppSpacing.xs,
              runSpacing: AppSpacing.xs,
              children: <Widget>[
                for (final MapEntry<String, String> m in motivosDeOnuNoActivada.entries)
                  ChoiceChip(
                    key: ValueKey<String>('motivo-onu-${m.key}'),
                    label: Text(m.value),
                    selected: _motivo == m.key,
                    onSelected: (_) => setState(() => _motivo = m.key),
                  ),
              ],
            ),
            const SizedBox(height: AppSpacing.md),
            TextField(
              key: const ValueKey<String>('detalle-del-aviso-de-onu'),
              controller: _detalle,
              maxLength: maxDetalleDeOnu,
              maxLines: 2,
              onChanged: (_) => setState(() {}),
              decoration: InputDecoration(
                labelText: esOtro ? 'Qué pasó' : 'Algo más (opcional)',
                border: const OutlineInputBorder(),
              ),
            ),
            if (esOtro && falta != null)
              Padding(
                padding: const EdgeInsets.only(bottom: AppSpacing.xs),
                child: Text(
                  falta,
                  style: AppTypography.cuerpoChico.copyWith(color: AppColors.precaucion),
                ),
              ),
            const SizedBox(height: AppSpacing.sm),
            FilledButton.icon(
              key: const ValueKey<String>('avisar-onu'),
              onPressed: falta == null ? () => Navigator.of(context).pop(aviso) : null,
              icon: const Icon(Icons.campaign_outlined),
              label: const Text('Avisar a la oficina'),
            ),
          ],
        ),
      ),
    );
  }
}
