/**
 * Credenciales del asistente.
 *
 * El valor se manda en un solo sentido y nunca vuelve: la carga se hace desde
 * el servidor para que el secreto no pase por el navegador más que en el envío
 * del formulario, igual que hace la pantalla de tokens de API.
 */
import { fail, redirect } from '@sveltejs/kit';

import {
  borrarCredencial,
  guardarCredencial,
  leerCredenciales
} from '$lib/server/v2/credenciales.js';

//  Solo ADMIN (17/12/2026). El motor no sabe quién pide: confía en el token de
//  servicio y deja el rol en manos de este servidor (nucleo/canales/api.py,
//  `_autor_de_la_edicion`). Sin esta puerta, cualquier persona del equipo
//  --un técnico, bodega-- podía pisar o borrar la clave de WispHub y dejar a
//  Dexter sin atender a nadie. Mismo criterio que Variables y Conectores.
const SOLO_ADMIN = 'Solo un administrador puede cambiar las credenciales.';

/** @param {any} locals */
const esAdmin = (locals) => locals.profile?.role === 'ADMIN';

export async function load({ locals, fetch }) {
  if (!esAdmin(locals)) redirect(303, '/settings');
  return await leerCredenciales(locals, fetch);
}

export const actions = {
  guardar: async ({ request, locals, fetch }) => {
    if (!esAdmin(locals)) return fail(403, { error: SOLO_ADMIN });
    const form = await request.formData();
    //  La de «agregar otra» llega como `nombre_de_la_credencial` (para que el
    //  navegador no la llene como si fuera un usuario) y la de cada fila, como
    //  `nombre`. Se pasa a MAYÚSCULAS y con guion bajo, la única forma que
    //  acepta la base (26/11/2026).
    const nombre = (form.get('nombre_de_la_credencial') ?? form.get('nombre') ?? '')
      .toString().trim().toUpperCase().replace(/[\s-]+/g, '_');
    const valor = (form.get('valor') ?? '').toString().trim();
    const descripcion = (form.get('descripcion') ?? '').toString().trim();
    if (!nombre) return fail(400, { error: 'Falta el nombre de la credencial.' });
    if (!valor) return fail(400, { error: 'Pegá el valor de la credencial.' });

    const r = await guardarCredencial(locals, fetch, nombre, valor, descripcion);
    if (!r.ok) return fail(400, { error: r.error });
    return { guardado: nombre };
  },

  borrar: async ({ request, locals, fetch }) => {
    if (!esAdmin(locals)) return fail(403, { error: SOLO_ADMIN });
    const form = await request.formData();
    const nombre = (form.get('nombre') ?? '').toString().trim();
    if (!nombre) return fail(400, { error: 'Falta el nombre.' });
    const r = await borrarCredencial(locals, fetch, nombre);
    if (!r.ok) return fail(400, { error: r.error });
    return { borrado: nombre };
  }
};
