import { redirect } from '@sveltejs/kit';
import { env } from '$env/dynamic/private';
import { headersMotor } from '$lib/server/v2/motor-headers.js';
import { tenantDeLaSesion } from '$lib/server/v2/tenant.js';

/* Cuánto se espera al motor (que le pregunta a Meta) por el uso de WhatsApp.
   Sin exportar: una ruta de SvelteKit no puede exportar nombres propios
   (rompe el build; ver src/routes/exportaciones-de-rutas.test.js). */
const PLAZO_WHATSAPP_MS = 15000;

/**
 * Consumo: cuánto gasta la empresa en el modelo y en qué punto del tope está.
 * Ver nucleo/observabilidad/consumo.py.
 *
 * Solo ADMIN. El gasto y su tope son datos de administración: un colaborador
 * de soporte no tiene por qué ver la factura.
 *
 * El ESTADO lo decide el motor, no esta pantalla. La maqueta original mostraba
 * "sin tope configurado", "0% del tope" y "asistente frenado por alcanzar el
 * tope" a la vez — tres cosas que no pueden ser ciertas juntas. Si cada
 * tarjeta decide sola si mostrarse, tarde o temprano se contradicen.
 *
 * @type {import('./$types').PageServerLoad}
 */
export async function load({ locals, fetch }) {
  if (locals.profile?.role !== 'ADMIN') {
    redirect(303, '/');
  }

  const baseUrl = env.PRIVATE_ASISTENTE_URL;
  const tenant = await tenantDeLaSesion(locals, fetch);
  if (!baseUrl || !tenant) {
    return { consumo: null, error: 'Asistente no configurado (falta PRIVATE_ASISTENTE_URL/TENANT)' };
  }

  /* WHATSAPP EN EL MES (01/12/2026): lo que cobra Meta, lo que mandó Dexter y
     cuánto lleva cada tipo de caso. Sale a Meta, así que la pantalla NO lo
     espera (CLAUDE.md §3.4): viaja como promesa, con plazo, y `null` si no
     llegó -- la sección dice que no hay dato en vez de mostrar ceros. */
  const whatsapp = fetch(`${baseUrl}/consumo/whatsapp?tenant=${encodeURIComponent(tenant)}`,
    { headers: headersMotor(), signal: AbortSignal.timeout(PLAZO_WHATSAPP_MS) })
    .then((r) => (r.ok ? r.json() : null))
    .catch(() => null);

  try {
    const resp = await fetch(`${baseUrl}/consumo?tenant=${encodeURIComponent(tenant)}&dias=30`,
      { headers: headersMotor() });
    const datos = await resp.json();
    if (!resp.ok) return { consumo: null, whatsapp, error: datos.error || 'No se pudo leer el consumo.' };
    return { consumo: datos, whatsapp };
  } catch (/** @type {any} */ err) {
    console.error('[consumo] motor inalcanzable:', err?.message);
    return { consumo: null, whatsapp, error: 'No se pudo contactar al asistente.' };
  }
}
