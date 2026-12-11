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

/** El contorno dibujado: lista de al menos 3 pares de números, o null. @param {string} texto */
function contornoDe(texto) {
  try {
    const v = JSON.parse(texto ?? '');
    if (!Array.isArray(v) || v.length < 3) return null;
    const ok = v.every((p) => Array.isArray(p) && p.length === 2 && p.every((n) => Number.isFinite(n)));
    return ok ? v : null;
  } catch {
    return null;
  }
}

/** @type {import('./$types').Actions} */
export const actions = {
  //  EL CONTORNO DEL BARRIO, DIBUJADO A MANO (11/12/2026): la región que se
  //  pinta siempre. «Borrar el dibujo» lo quita y deja la ubicación.
  async dibujar({ request, cookies }) {
    const form = await request.formData();
    const barrio = form.get('barrio')?.toString()?.trim() ?? '';
    if (!barrio) return fail(400, { error: 'Falta el barrio.' });
    let contorno = [];
    if (form.get('borrar')?.toString() !== 'si') {
      contorno = contornoDe(form.get('contorno')?.toString() ?? '');
      if (!contorno) return fail(400, { barrio, error: 'El dibujo necesita al menos 3 puntos: toca el mapa por el borde del barrio.' });
    }
    try {
      await apiRequest('/campo/ubicacion-de-barrio/', { method: 'PUT', body: { barrio, contorno } }, cookies);
      return { barrio, hecho: contorno.length ? `Dibujo de ${barrio} guardado.` : `Dibujo de ${barrio} borrado.` };
    } catch (e) {
      return fail(400, { barrio, error: mensajeDeError(e) });
    }
  },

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
