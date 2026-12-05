/// EL AVISO DEL COTEJO, DEBAJO DEL DATO  --  04/12/2026
///
/// Lo que el técnico ve cuando lo escrito se compara con su foto. Ver
/// SPEC/objetivos/cotejo-foto-datos.md. NUNCA FRENA NADA: es un aviso con dos
/// botones, no una validación. «Usar el de la foto» solo aparece cuando el
/// código sabe qué número dice la foto.
library;

import 'package:flutter/material.dart';

import '../theme/app_theme.dart';
import '../widgets/dexter_bloques.dart';
import 'cotejo_de_foto.dart';

class AvisoDeCotejo extends StatelessWidget {
  const AvisoDeCotejo({
    super.key,
    required this.resultado,
    required this.textoCoincide,
    required this.textoNoCoincide,
    this.alUsar,
    this.alDejar,
    this.textoUsar = 'Usar el de la foto',
  });

  final ResultadoDeCotejo resultado;
  final String textoCoincide;
  final String textoNoCoincide;

  /// Pone en el dato lo que dice la foto. Quien llama lo pasa SOLO cuando
  /// sabe qué dice la foto (la propuesta del cotejo, o la dirección del recibo).
  final VoidCallback? alUsar;
  final String textoUsar;

  /// Esconde el aviso para el valor de ahora; si el valor cambia, vuelve.
  final VoidCallback? alDejar;

  @override
  Widget build(BuildContext context) {
    switch (resultado.estado) {
      case EstadoDeCotejo.incompleto:
        //  Mientras se escribe, nada (revisión final, 04/12/2026).
        return const SizedBox.shrink();
      case EstadoDeCotejo.coincide:
        return DexterFilaDeDato(
          icono: Icons.check_circle_outline,
          texto: textoCoincide,
          estilo: AppTypography.cuerpoChico.copyWith(color: AppColors.exito),
          colorDelIcono: AppColors.exito,
        );
      case EstadoDeCotejo.noSePudoLeer:
        //  Gris, no amarillo: una foto borrosa no es un error del técnico.
        return DexterFilaDeDato(
          icono: Icons.help_outline,
          texto: 'No se pudo leer la foto: revísalo a mano',
          estilo: AppTypography.cuerpoChico.copyWith(color: AppColors.textoSecundario),
          colorDelIcono: AppColors.textoSecundario,
        );
      case EstadoDeCotejo.noCoincide:
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            DexterFilaDeDato(
              icono: Icons.warning_amber_rounded,
              texto: textoNoCoincide,
              estilo: AppTypography.cuerpoChico.copyWith(color: AppColors.precaucion),
              colorDelIcono: AppColors.precaucion,
            ),
            Wrap(
              spacing: AppSpacing.sm,
              children: <Widget>[
                if (alUsar != null) TextButton(onPressed: alUsar, child: Text(textoUsar)),
                if (alDejar != null)
                  TextButton(onPressed: alDejar, child: const Text('Dejar el mío')),
              ],
            ),
          ],
        );
    }
  }
}
