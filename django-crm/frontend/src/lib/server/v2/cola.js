/**
 * LA URL DE LA COLA, EN UN SOLO LUGAR  --  01/12/2026.
 *
 * La piden dos rutas con los MISMOS parámetros: el `load` del layout de
 * Conversaciones (la cola entera) y `/api/conversaciones/marca` (solo la
 * huella, para saber si hay que volver a pedir la entera). Si los parámetros
 * difirieran, la marca sería la de OTRA respuesta y la pantalla recargaría
 * siempre, o nunca.
 */

/* Cuántos días de CERRADAS trae la cola. Las abiertas entran siempre. La
   consulta del motor paga por conversación y se repite cada pocos segundos:
   sin tope, el costo crece con todo el historial de la empresa y no con lo
   que hay abierto. Más atrás se llega buscando, no cargándolo todo. */
export const CERRADAS_DIAS = 30;

/**
 * @param {string} baseUrl
 * @param {string} tenant
 * @param {{ soloMarca?: boolean }} [opciones]
 */
export function urlDeLaCola(baseUrl, tenant, { soloMarca = false } = {}) {
  /* `por_numero=1` (21/10/2026, contrato §4.5): cada fila operativa es un
     CHAT -- todas las conversaciones de un mismo número --, agrupado por el
     motor una sola vez. La pantalla no reimplementa la agrupación. */
  const p = new URLSearchParams({ tenant, por_numero: '1', cerradas_dias: String(CERRADAS_DIAS) });
  if (soloMarca) p.set('solo_marca', '1');
  return `${baseUrl}/conversaciones?${p}`;
}
