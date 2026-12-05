/**
 * LO ÚLTIMO QUE SE VIO DE CADA DÍA  --  01/12/2026.
 *
 * El usuario: «le doy a Programación y demora en cargar; paso a otra pestaña,
 * vuelvo, y demora otra vez». Volver pedía todo de nuevo y la pantalla
 * esperaba sin mostrar nada. Ahora, al volver, se muestra al instante lo
 * último que se vio de ese día —con la hora en que se leyó, que es la que la
 * pantalla dice en «En vivo»— y lo fresco lo reemplaza cuando llega.
 *
 * Vive en memoria mientras la aplicación siga abierta en esa pestaña del
 * navegador: recargar (F5) empieza de cero. No se guarda en el navegador a
 * propósito: lo del día tiene nombres y direcciones de clientes.
 *
 * Solo se recuerda lo que se leyó bien: un error no reemplaza lo que había.
 */

/** @typedef {{ publicado: any, error: boolean, material: any, errorMaterial: boolean }} LoDelDia */
/** @typedef {LoDelDia & { cuando: number }} DiaVisto */

/** Cuántos días se recuerdan. Pasado eso se olvida el que hace más que no se mira. */
export const TOPE_DE_DIAS = 5;

/** @type {Map<string, DiaVisto>} */
const vistos = new Map();

/**
 * Lo último que se vio de `dia`, o `null`.
 * @param {string} dia
 * @returns {DiaVisto | null}
 */
export function diaVisto(dia) {
  const v = vistos.get(dia);
  if (!v) return null;
  //  Lo que se mira pasa al final: es lo último en olvidarse.
  vistos.delete(dia);
  vistos.set(dia, v);
  return v;
}

/**
 * Recuerda lo que llegó de `dia`, si llegó bien.
 * @param {string} dia
 * @param {LoDelDia | null | undefined} d
 * @param {number} [cuando]
 */
export function recordarDia(dia, d, cuando = Date.now()) {
  if (!d || !d.publicado) return;
  vistos.delete(dia);
  vistos.set(dia, { ...d, cuando });
  while (vistos.size > TOPE_DE_DIAS) {
    const masViejo = vistos.keys().next().value;
    if (masViejo === undefined) break;
    vistos.delete(masViejo);
  }
}

/** Solo para las pruebas. */
export function _olvidarLosDias() {
  vistos.clear();
}
