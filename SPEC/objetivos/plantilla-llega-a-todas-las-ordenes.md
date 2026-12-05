# Un cambio de plantilla llega a todas las órdenes abiertas — diseño corto (04/12/2026)

## Por qué

El usuario: «lo correcto sería que al actualizar algo en plantilla se aplique en
todas las órdenes que la tengan cargada, sin hacer comando ni creando más
órdenes nuevas». La §8.65 del PRD ya pasa solas las que nadie empezó; las
empezadas quedaban en su versión.

## Decisión del usuario (aprobada el 04/12/2026)

1. Al guardar pasan a la versión nueva **todas las órdenes abiertas que el
   técnico todavía no terminó**: asignada, en camino, en sitio, bloqueada y
   corrección requerida.
2. **Lo respondido se conserva** cuando sigue siendo válido en la versión nueva.
3. **Lo que la versión nueva ya no acepta se borra y se avisa**, por número de
   orden y por dato. El técnico lo vuelve a responder.
4. **Las que el técnico ya terminó** (completada en campo, y por supuesto
   cerradas y canceladas) no cambian: se revisan con el formulario que tenían.
5. El teléfono toma el formulario nuevo en la próxima sincronización.

## Cómo

- `repuntar_plantilla.al_publicar(tipo)` mueve cada orden abierta y no terminada
  a la vigente. Toma la orden bajo `select_for_update` y vuelve a mirar el
  estado en ese momento.
- Cada respuesta de `datos` que corresponde a un dato **que sigue existiendo**
  se valida con `validar_campos_tecnicos` contra el esquema nuevo. Si no pasa,
  se quita.
- **La respuesta de un dato que ya no existe en la versión nueva se conserva
  tal cual.** No se muestra ni se valida, y no se pierde lo escrito por nada.
  *(Decisión mía.)*
- **`revision` no se toca**, igual que el comando. Si el teléfono tiene una
  escritura vieja sin subir sobre un dato que cambió, el servidor la rechaza
  como cualquier valor inválido, y la app ya muestra los rechazos.
- **El comando `repuntar_plantilla` sigue siendo el conservador** (solo lo que
  nadie empezó). Queda para simular y leer el diff a mano.
- La respuesta del guardado trae:
  - `ordenes_movidas`;
  - `ordenes_en_otra_version` (las terminadas que quedan en su versión);
  - `respuestas_borradas`: `[{numero, datos: [títulos]}]`.
