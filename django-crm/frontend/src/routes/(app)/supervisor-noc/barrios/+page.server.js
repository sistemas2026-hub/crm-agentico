/**
 * BARRIOS EN EL MAPA (11/12/2026). Ver campo/mapa_de_tickets.py y
 * SPEC/objetivos/mapa-de-barrios.md.
 */
import { leerMapaDeTickets } from '$lib/server/v2/mapa-de-tickets.js';

/** @type {import('./$types').PageServerLoad} */
export async function load({ cookies }) {
  return leerMapaDeTickets(cookies);
}
