import { json } from '@sveltejs/kit';
import { env } from '$env/dynamic/private';
import { headersMotor } from '$lib/server/v2/motor-headers.js';
import { tenantDeLaSesion } from '$lib/server/v2/tenant.js';
import { autorDeSesion } from '$lib/server/v2/autor.js';

/**
 * Hace o actualiza el resumen de una conversación (01/12/2026). El botón de
 * la franja «Por qué llegó acá». Ver nucleo/canales/api.py:
 * POST /conversaciones/<id>/resumen.
 *
 * El usuario, con una conversación de agosto en la pantalla: «este no me
 * parece un resumen que sea entendido». No lo era: no tenía resumen, y la
 * franja mostraba «Hola» como lo que quería el cliente.
 *
 * El navegador no manda nada: ni el texto (lo escribe el modelo en el motor)
 * ni el autor (sale de la sesión). Un resumen firmado por quien dice el
 * navegador no sirve para nada, y la nota con el resumen anterior tampoco.
 *
 * @type {import('./$types').RequestHandler}
 */
export async function POST({ params, locals, fetch }) {
  if (!locals.user) {
    return json({ error: 'No autenticado' }, { status: 401 });
  }

  const baseUrl = env.PRIVATE_ASISTENTE_URL;
  const tenant = await tenantDeLaSesion(locals, fetch);
  if (!baseUrl || !tenant) {
    return json(
      { error: 'Asistente no configurado (falta PRIVATE_ASISTENTE_URL/TENANT)' },
      { status: 500 }
    );
  }

  try {
    const resp = await fetch(`${baseUrl}/conversaciones/${params.id}/resumen`, {
      method: 'POST',
      headers: headersMotor({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ tenant, ...autorDeSesion(locals) })
    });
    const datos = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      //  El motor ya dice qué pasó en palabras de la pantalla (no hay chat
      //  que resumir, cambió mientras tanto, la IA no contestó).
      return json({ error: datos.error || 'No se pudo preparar el resumen.' },
        { status: resp.status });
    }
    return json(datos);
  } catch {
    return json({ error: 'No se pudo contactar al asistente.' }, { status: 502 });
  }
}
