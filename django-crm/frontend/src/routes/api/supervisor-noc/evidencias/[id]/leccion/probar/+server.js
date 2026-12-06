/**
 * Probar una lección antes de guardarla (05/12/2026): esta foto y el examen
 * con las fotos ya corregidas de ese tipo. No guarda nada; si sale bien
 * devuelve el `pase` que deja guardarla. Backend: campo/leccion_de_foto.py.
 */
import {
  PLAZO_DEL_EXAMEN_MS,
  cuerpoDe,
  cuerpoInvalido,
  pasarAlBackend
} from '$lib/server/v2/lecciones-de-foto.js';

/** @type {import('./$types').RequestHandler} */
export async function POST(evento) {
  const cuerpo = await cuerpoDe(evento.request);
  if (cuerpo === null) return cuerpoInvalido();
  return pasarAlBackend(evento, (id) => `/campo/evidencias/${id}/leccion/probar/`, {
    cuerpo: { veredicto: String(cuerpo?.veredicto ?? ''), razon: String(cuerpo?.razon ?? '') },
    plazoMs: PLAZO_DEL_EXAMEN_MS
  });
}
