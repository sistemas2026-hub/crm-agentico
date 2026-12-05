import { json } from '@sveltejs/kit';
import { leerFichaMaterial } from '$lib/server/v2/inventario.js';

/**
 * La ficha lateral de UN material (03/12/2026): la pide el panel de
 * Existencias al abrirse, sin recargar la página entera (que trae todas las
 * ubicaciones). No es un proxy abierto: una sola cosa, por id. El 404 de un
 * material de otra empresa lo decide el backend con el JWT de la cookie.
 */

/** @type {import('./$types').RequestHandler} */
export async function GET({ params, cookies, locals }) {
  if (!locals.user) {
    return json({ error: 'Tu sesión expiró. Volvé a iniciar sesión.' }, { status: 401 });
  }
  const { ficha, error } = await leerFichaMaterial({ cookies }, params.id);
  if (error || !ficha) {
    return json({ error: 'No se pudo leer la historia de este material.' }, { status: 502 });
  }
  return json(ficha);
}
