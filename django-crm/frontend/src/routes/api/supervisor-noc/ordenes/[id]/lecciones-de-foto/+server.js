/**
 * Las lecciones vigentes de las fotos de la plantilla de una orden
 * (05/12/2026). La pantalla las pide al abrir «Entrenar a Dexter con estas
 * fotos», no al cargar: la revisión de cada orden no las lee (CLAUDE.md §3.4).
 */
import { pasarAlBackend } from '$lib/server/v2/lecciones-de-foto.js';

/** @type {import('./$types').RequestHandler} */
export function GET(evento) {
  return pasarAlBackend(evento, (id) => `/campo/trabajos/${id}/lecciones-de-foto/`, {
    method: 'GET'
  });
}
