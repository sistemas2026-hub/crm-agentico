import { json } from '@sveltejs/kit';
import { env } from '$env/dynamic/private';
import { headersMotor } from '$lib/server/v2/motor-headers.js';
import { tenantDeLaSesion } from '$lib/server/v2/tenant.js';
import { leerConPlazo } from '$lib/server/v2/plazo.js';
import { urlDeLaCola } from '$lib/server/v2/cola.js';

/* El mismo plazo que la cola entera: si el motor tarda más que esto, la
   pantalla recarga como antes y el load dirá lo que diga. */
const PLAZO_MARCA_MS = 10000;

/**
 * LA HUELLA DE LA COLA, SIN LA COLA  --  01/12/2026.
 *
 * Medido en producción: la Bandeja pedía la cola entera (373 KB, 268 chats)
 * cada 8 s por pestaña, y según el momento tardaba 1 s o 27 s —no por armarla
 * (0,05 s en el motor) sino por hacer cola en un motor que además atiende
 * WhatsApp, y por mandarla y volver a dibujarla—. El sondeo pide esto, que
 * es una línea, y solo si la marca cambió vuelve a pedir la cola.
 *
 * `{ marca: null }` significa «no se pudo saber» (motor viejo, sin respuesta,
 * plazo): la pantalla recarga como siempre. Nunca es un error que corte el
 * sondeo.
 *
 * @type {import('./$types').RequestHandler}
 */
export async function GET({ locals, fetch }) {
  if (!locals.user) {
    return json({ error: 'No autenticado' }, { status: 401 });
  }
  const sinSaber = () => json({ marca: null }, { headers: { 'cache-control': 'no-store' } });

  const baseUrl = env.PRIVATE_ASISTENTE_URL;
  const tenant = await tenantDeLaSesion(locals, fetch);
  if (!baseUrl || !tenant) return sinSaber();

  try {
    const resp = await leerConPlazo(
      fetch,
      urlDeLaCola(baseUrl, tenant, { soloMarca: true }),
      { headers: headersMotor() },
      PLAZO_MARCA_MS,
      'marca de la cola'
    );
    const marca = resp?.ok ? resp.cuerpo?.marca : null;
    if (typeof marca !== 'string' || !marca) return sinSaber();
    return json({ marca }, { headers: { 'cache-control': 'no-store' } });
  } catch {
    return sinSaber();
  }
}
