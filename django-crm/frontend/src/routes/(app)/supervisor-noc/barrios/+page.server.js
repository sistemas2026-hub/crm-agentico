/**
 * BARRIOS EN EL MAPA (11/12/2026). Ver campo/mapa_de_tickets.py y
 * SPEC/objetivos/mapa-de-barrios.md.
 */
import { fail } from '@sveltejs/kit';
import { apiRequest } from '$lib/api-helpers.js';
import { leerMapaDeTickets } from '$lib/server/v2/mapa-de-tickets.js';
import { mensajeDeError } from '$lib/server/v2/mensaje-de-error.js';

/** @type {import('./$types').PageServerLoad} */
export async function load({ cookies }) {
  return leerMapaDeTickets(cookies);
}

/** «10.95, -74.77» (o con espacio) -> [lat, lng], o null. @param {string} texto */
function coordenadasDe(texto) {
  const partes = (texto ?? '').trim().split(/[\s,;]+/).filter(Boolean);
  if (partes.length !== 2) return null;
  const [lat, lng] = partes.map(Number);
  if (!Number.isFinite(lat) || !Number.isFinite(lng)) return null;
  return [lat, lng];
}

/** @type {import('./$types').Actions} */
export const actions = {
  //  LA UBICACIÓN DE UN BARRIO (11/12/2026): ahí va su burbuja. La pone la
  //  oficina; «Quitar» la borra.
  async ubicar({ request, cookies }) {
    const form = await request.formData();
    const barrio = form.get('barrio')?.toString()?.trim() ?? '';
    if (!barrio) return fail(400, { error: 'Falta el barrio.' });
    let cuerpo;
    if (form.get('quitar')?.toString() === 'si') {
      cuerpo = { barrio, lat: null, lng: null };
    } else {
      const c = coordenadasDe(form.get('coordenadas')?.toString() ?? '');
      if (!c) return fail(400, { barrio, error: 'Escribe la ubicación como «latitud, longitud» (por ejemplo 10.9123, -74.8012), o elígela en el mapa.' });
      cuerpo = { barrio, lat: c[0], lng: c[1] };
    }
    try {
      await apiRequest('/campo/ubicacion-de-barrio/', { method: 'PUT', body: cuerpo }, cookies);
      return { barrio, hecho: cuerpo.lat === null ? `Ubicación de ${barrio} quitada.` : `Ubicación de ${barrio} guardada.` };
    } catch (e) {
      return fail(400, { barrio, error: mensajeDeError(e) });
    }
  }
};
