/**
 * EL SONDEO DE LA COLA RECARGA SOLO SI ALGO CAMBIÓ  --  01/12/2026.
 *
 * Antes, cada 8 s la Bandeja invalidaba el layout y volvía a pedir la cola
 * entera (373 KB) aunque no hubiera pasado nada. Ahora pide primero la marca
 * (`/api/conversaciones/marca`, una línea) y la compara con la que trajo la
 * última cola. Esta función es la regla; vive aparte para probarla sin DOM.
 *
 * FALLA ABIERTA, a propósito: cualquier duda («no sé la marca», «el motor
 * no contestó», «motor viejo sin marca») termina en RECARGAR, que es lo que
 * se hacía siempre. Lo único que esto puede quitar es una recarga inútil;
 * nunca una necesaria.
 */

/**
 * @param {string | null | undefined} marcaVista  la marca de la cola que la pantalla tiene
 * @param {{ marca?: string | null } | null | undefined} respuesta  lo que contestó `/api/conversaciones/marca`, o null si no contestó
 * @returns {boolean}
 */
export function hayQueRecargar(marcaVista, respuesta) {
  if (!respuesta || typeof respuesta.marca !== 'string' || !respuesta.marca) return true;
  if (typeof marcaVista !== 'string' || !marcaVista) return true;
  return respuesta.marca !== marcaVista;
}
