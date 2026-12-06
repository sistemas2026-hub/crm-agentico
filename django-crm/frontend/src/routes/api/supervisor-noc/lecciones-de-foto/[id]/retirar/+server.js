/**
 * Quitar una lección (05/12/2026): Dexter deja de recibirla al mirar las
 * fotos de ese tipo. No lleva cuerpo.
 */
import { pasarAlBackend } from '$lib/server/v2/lecciones-de-foto.js';

/** @type {import('./$types').RequestHandler} */
export function POST(evento) {
  return pasarAlBackend(evento, (id) => `/campo/lecciones-de-foto/${id}/retirar/`, { escribe: true });
}
