# Pasos de la instalación más claros — diseño corto (04/12/2026)

## Por qué

El usuario, con la orden de instalación en el teléfono (capturas del 04/12/2026):

> «lo de probar conexión quitarlo, y en 4 configuración y entrega quitar el
> cliente informado de cómo pedir soporte y dejarlo para el final, y un solo
> botón de informado, quitar el no aplica, y el equipo configurado que sea un
> checklist que tenga 1. wan configurada 2. wifi configurado 3. acceso remoto
> activo 4. clave de acceso cambiada, y que al final de marcar el checklist se
> auto presione listo o hecho, y en contrato quitar el no aplica y el hecho se
> marque automático al llenar el contrato»

Y antes: «cuando en un paso le falte algo le indique cuál es el campo que
falta», «las leyendas explicativas que indiquen bien a qué hacen referencia»,
«el botón de contrato hecho quitarlo porque no cumple función», «mejorar el
diseño de los botones, que se vea más presentable».

## Decisión del usuario

Aprobó el 04/12/2026 la propuesta de abajo, que es **configuración de la
plantilla y no código por empresa** (CLAUDE.md §3.3): «Instalación de fibra»
se ajusta desde Plantillas; la app dibuja lo que la plantilla declara.

## El diseño

1. **Un dato de verificación** (`checklist`, hoy «Hecho / No aplica») puede llevar:
   - `sin_no_aplica`: solo «Hecho».
   - `texto_del_boton`: lo que dice el botón de «Hecho», por ejemplo
     «Informado». El valor guardado sigue siendo «Hecho», y eso lo cambia
     solo la pantalla.
   - `lista`: sub-ítems para marcar (2 a 8). Al marcar todos, el dato queda
     en «Hecho» solo. Si se desmarca uno, deja de estar hecho.
   - `se_marca_con: contrato`: no tiene botones. Dice «Pendiente: se marca
     solo cuando confirmes el contrato», y queda «Hecho» cuando la orden tiene
     contrato (firmado o confirmado, no anulado).
   - `lista` y `se_marca_con` no van juntos.
2. **«Comprobar conexión»** pasa a ser un bloque más de los que la plantilla
   ubica por paso (`conexion`, junto a contrato, ip, onu y censo). Si la
   plantilla reparte bloques por paso y no le da uno, no sale. Si no reparte
   bloques, sale donde siempre.
3. **«Falta: …» dice el dato exacto**: «Falta: Cédula por delante · Valor de
   la instalación», no «Datos del trabajo · Evidencia fotográfica».
4. **La ayuda de cada dato** va debajo de su título y antes de los botones.
   Hoy queda entre ese dato y el siguiente, y no se sabe de cuál es.
5. **Botones más claros.** Sin elegir: borde y fondo claro. Elegido: lleno,
   con ✓. Las casillas de la lista son de tamaño de dedo.

## Decisiones mías (para revisar)

- **Los sub-ítems marcados a medias no se guardan en el servidor.** Si el
  dato está «Hecho», la lista se ve toda marcada; si no, vacía. Una lista
  marcada a medias se pierde al salir de la pantalla. Así no hace falta una
  clave nueva que el validador del servidor rechazaría (`validar_campos_tecnicos`
  rechaza toda clave que no sea un dato).
- **El contrato se mira al abrir la orden y al volver de la pantalla del
  contrato.** Sin señal no se puede leer: el dato queda como estaba.
- **Anular un contrato no desmarca el dato** en esta versión. Lo revisa la
  oficina, igual que hoy.

## Fuera

- Los textos de cada ayuda los escribe la empresa en Plantillas: acá solo
  cambia dónde se ven.
