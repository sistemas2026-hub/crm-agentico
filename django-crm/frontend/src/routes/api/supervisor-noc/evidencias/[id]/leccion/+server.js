/**
 * Guardar una lección que pasó su examen (05/12/2026). Solo viaja el `pase`
 * que firmó el backend al probarla: la pantalla no decide si el examen pasó.
 */
import { cuerpoDe, cuerpoInvalido, pasarAlBackend } from '$lib/server/v2/lecciones-de-foto.js';

/** @type {import('./$types').RequestHandler} */
export async function POST(evento) {
  const cuerpo = await cuerpoDe(evento.request);
  if (cuerpo === null) return cuerpoInvalido();
  return pasarAlBackend(evento, (id) => `/campo/evidencias/${id}/leccion/`, {
    cuerpo: { pase: String(cuerpo?.pase ?? '') },
    escribe: true
  });
}
