# Mapa de barrios para el supervisor

**Fecha:** 11/12/2026 · **Estado:** en construcción. El usuario pidió construirlo y revisarlo después, así que las decisiones de abajo son mías.

## El pedido

El usuario: «poner el nombre del barrio y al lado las coordenadas, y que esa región se pueda ver en el mapa, así el supervisor sabe organizar por barrios cercanos y no por dirección». Después, sobre qué tickets mostrar: «todos, y que se diferencie un color despachado y un color en espera».

## Qué existe (mapa de arquitecto-dexter, 11/12/2026)

- Leaflet 1.9.4 ya se usa en Programación (`MapaDeCuadrillas.svelte`). Las capas son de Esri y no piden clave.
- **Órdenes vigentes:**
  - tienen `gps_lat`/`gps_lng`;
  - su barrio lo da `reparto._localidad_de(orden)`, que lee `zona` y, si no hay, la localidad del contexto congelado. No llama al motor.
- **Casos en espera:**
  - el barrio está guardado en la propuesta (`localidad_guardada`, combinado con `barrio_del_caso`);
  - **las coordenadas no se guardan en ningún lado**, y pedirlas al motor cuesta hasta 30 s por caso.
- `campo.zonas.MapaDeBarrios` ya existe, pero es otra cosa: un diccionario que dice de qué zona es cada barrio.

## Decisiones

1. **Pantalla nueva:** Supervisor → «Barrios en el mapa». Solo gestión. **Endpoint nuevo:** `GET /api/campo/mapa-de-tickets/`, de solo lectura y filtrado por empresa.
2. **Dos colores:**
   - **despachado:** orden vigente con cuadrilla asignada;
   - **en espera:** orden vigente sin cuadrilla, o caso en la cola de Despacho todavía sin orden.
3. **Cada ticket con coordenadas es un punto.** Un ticket sin coordenadas **no se ubica en el centro de su barrio**: se cuenta como «sin ubicación» en su barrio. La razón es `coordenadas_del_cliente.py`: un dato inventado sobre un mapa engaña. Los casos en espera sin orden no tienen coordenadas guardadas, así que van solo en la cuenta de su barrio.
4. **La región de un barrio** es la envolvente de sus puntos y la calcula el backend (§4: el código calcula). Con 1 o 2 puntos no hay polígono: se marcan los puntos.
5. **La lista del costado:** por barrio, con el nombre, las coordenadas del centro de sus puntos, cuántos esperan, cuántos están despachados y cuántos no tienen ubicación.
6. **Privacidad:** solo viaja el tipo, el barrio, las coordenadas, el número de la orden o del ticket, y el tipo de trabajo. No viajan el nombre, el teléfono, la dirección, la cédula ni el asunto, porque el asunto puede traer el nombre del cliente.
7. **El mapa se encuadra con los puntos.** No lleva un centro fijo, que sería un dato de una sola empresa en el código (§3.3).

## Cambio del mismo día, después de verlo (aprobado)

El usuario: «yo quería poner las coordenadas de un barrio, y el supervisor lee el barrio del cliente y lo agrega a la región o burbuja del barrio».

- **La oficina pone la ubicación de cada barrio** desde la misma pantalla, escribiendo «lat, lng» o con «Elegir en el mapa». Se guarda en `campo.zonas.UbicacionDeBarrio`, una por empresa y barrio, con el nombre normalizado. La ruta es `PUT /api/campo/ubicacion-de-barrio/`; sin coordenadas, se quita.
- **El mapa dibuja una burbuja por barrio en esa ubicación.**
  - Su tamaño crece con los tickets.
  - Es ámbar si alguno espera y azul si están todos despachados.
  - En ella cuentan **todos** los tickets del barrio, también los que están en espera sin coordenadas propias.
- **Es la ubicación del barrio, no la de un cliente.** La regla de no inventarle una ubicación a un cliente sigue en pie: los puntos de cada cliente quedan detrás de la casilla «Ver cada ticket», apagada de entrada.
- **Para un barrio sin ubicación,** la pantalla sugiere el centro de las coordenadas de sus tickets, que hay que revisar antes de guardar.
- **Un punto muy lejos del resto de su barrio** no estira la zona ni corre el centro, y se cuenta como «lejos de su barrio».

## Segundo cambio del mismo día: la región dibujada a mano (aprobado)

El usuario, con la captura de Villa Sol: «cómo se hace para que se ponga la región así como está en la foto»; eligió dibujarla a mano («haz la A y el aviso de guardar»), y agregó: «que la región se marque sin tener que ver los tickets».

- **«Dibujar el barrio»:** cada toque en el mapa es un punto del borde; con 3 o más ya es una región. Se puede deshacer el último punto, guardar o cancelar. «Volver a dibujar» la reemplaza y «Borrar el dibujo» la quita sin tocar la ubicación.
- **Se guarda en `UbicacionDeBarrio.contorno`** (migración 0080), entre 3 y 200 puntos validados. Por la misma `PUT /api/campo/ubicacion-de-barrio/`: `contorno: []` borra el dibujo. Dibujar no mueve la ubicación puesta; si el barrio no tenía ubicación, toma el centro del dibujo.
- **La región se pinta siempre**, con o sin «Ver cada ticket», del color de su estado (ámbar si alguno espera, azul si están todos despachados). Con región, la burbuja queda chica y hace de etiqueta.
- **Aviso al elegir en el mapa:** después de tocar el punto, la pantalla dice «Listo: ahora toca «Guardar».», porque elegir solo llena el campo y no guarda.

## Tercer cambio (12/12/2026): el dibujo va a Configuración, el mapa a Programación (aprobado)

El usuario, con Villa Sol ya dibujado: «esta parte debe ir donde se configuran las localidades, en configuración, y así solo deben aparecer las regiones, sin puntos de los clientes; y en Supervisor → Programación debe salir el mapa ya con las regiones dibujadas, y un botón que muestre los puntos y otro las regiones; los puntos no deben conectarse». Eligió: una tarjeta propia en Configuración, las regiones dentro del mapa de cuadrillas que ya existía, y quitar la pestaña Supervisor → Barrios.

- **Configuración → Barrios en el mapa** (`/settings/barrios`). Lista cada localidad real de la empresa (las sincronizadas en el motor, las de más clientes primero), más los barrios ya guardados que no estén entre ellas, con un buscador y un tope de 40 sin buscar.
  - Ahí se dibuja, se borra el dibujo y se pone la ubicación. «Quitar todo» borra la ubicación y el dibujo.
  - **Solo regiones.** No llega ningún ticket ni punto de cliente. Para llevar el mapa a un barrio sin dibujo se usa el **centro** de sus órdenes, que no se dibuja: `GET /api/campo/ubicacion-de-barrio/` devuelve lo guardado y `centros`, nunca la lista de puntos.
- **Programación → mapa de las cuadrillas.** Tiene dos botones: «Regiones (n)», prendido de entrada, y «Puntos (n)», apagado de entrada.
  - Las regiones se pintan en ámbar si algo espera y en azul si está todo despachado.
  - Cada punto va suelto. Ya no se dibuja la envolvente que unía los puntos, y una guarda lo afirma.
  - Van en una capa propia, debajo de las cuadrillas: prenderlas o apagarlas no mueve el mapa.
  - Llegan después del resto (`barriosDelMapa`, una promesa): la pantalla no las espera, y sin ellas el mapa sigue con las cuadrillas.
- **La pestaña Supervisor → Barrios se quitó.**

## Fuera de alcance (paso siguiente si se pide)

- **Guardar las coordenadas de los casos en espera.** El ciclo horario ya las recibe, pero hace falta una columna propia que el anonimizador cubra, para que todos sean puntos.
- **Mover tickets o asignar cuadrillas desde el mapa.**
