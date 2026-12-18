/**
 * BARRIOS EN EL MAPA (11/12/2026): los tickets abiertos por barrio, despachados
 * y en espera. Ver campo/mapa_de_tickets.py.
 */
import { apiRequest } from '$lib/api-helpers.js';
import { mensajeDeError } from '$lib/server/v2/mensaje-de-error.js';

/** @param {any} cookies */
export async function leerMapaDeTickets(cookies) {
  try {
    const d = await apiRequest('/campo/mapa-de-tickets/', {}, cookies);
    return { puntos: d?.puntos ?? [], barrios: d?.barrios ?? [], error: '', sinPermiso: false };
  } catch (e) {
    const err = /** @type {any} */ (e);
    return { puntos: [], barrios: [], sinPermiso: err?.status === 403,
             error: err?.status === 403 ? mensajeDeError(err) : 'No se pudo leer el mapa de tickets. Recarga la página.' };
  }
}
