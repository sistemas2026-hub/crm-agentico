# El titular se elige antes de la cédula, y el contrato sale de su foto — diseño corto (04/12/2026)

## Por qué

El usuario: «en la app, poner el botón de a nombre de otra persona afuera,
antes de poner la cédula, porque si es a nombre de otra persona se monta la
cédula y lee los datos y genere el precontrato con esos nuevos datos
montados en las fotos». Aprobado el 04/12/2026.

## Cómo

1. **Paso del contrato, arriba de las fotos:** una tarjeta «Titular del
   contrato» con dos opciones: «Quien pidió el servicio — {cliente}» y «Otra
   persona».
   - Sale en el paso que tiene el bloque `contrato` (en la plantilla de
     instalación, el paso 2).
   - El teléfono la recuerda **por orden** en la base local: tabla
     `local_titular_del_contrato`, versión 33 de la base.
   - Se borra al purgar la identidad, como el resto de lo local.
2. **Si es otra persona:** el contrato abre ya en «A nombre de otra persona», y
   nombre, apellido y documento llegan **leídos de la foto de la cédula**.
   - Usa el mismo texto que ya lee el cotejo (`TextoDeLasFotos`, marca
     `documento`).
   - Debajo de cada dato: «Leído de la cédula: revisalo».
   - **Nunca pisa** algo que el técnico ya escribió.
   - Lo que no se pudo leer queda vacío.
3. **Si es quien pidió:** como hoy, con el cotejo.
4. **El lector de la cédula** (`lib/core/cotejo/datos_de_la_cedula.dart`):
   funciones puras con pruebas.
   - **Número:** lo que sigue a «NUMERO», «NÚMERO» o «NUIP», o si no, el único
     número de 6 a 10 dígitos con puntos de miles.
   - **Apellidos y nombres:**
     - en la **cédula amarilla** el valor va **arriba** de su rótulo
       («PEREZ GOMEZ» / «APELLIDOS»);
     - en la **digital** va **abajo** de un rótulo bilingüe («Apellidos /
       Surnames» / «PÉREZ GÓMEZ»);
     - el formato se decide por el rótulo.
   - Solo letras y espacios; si no, nada.

## Lo que no hace

- No escribe nada en el servidor: el contrato se confirma como hoy.
- No cambia el tipo de documento ni las autorizaciones de la persona nueva.
  Siguen en el contrato.
