/**
 * LO QUE APRENDIÓ DEXTER DE LAS FOTOS (11/12/2026). Ver campo/aprendizaje_de_fotos.py.
 */
import { fail } from '@sveltejs/kit';
import { apiRequest } from '$lib/api-helpers.js';
import { mensajeDeError } from '$lib/server/v2/mensaje-de-error.js';

/** @type {import('./$types').PageServerLoad} */
export async function load({ cookies }) {
  try {
    const d = await apiRequest('/campo/aprendizaje-de-fotos/', {}, cookies);
    return { fotos: d?.fotos ?? [], correcciones: d?.correcciones ?? [], tope: d?.tope ?? 8,
             error: '', sinPermiso: false };
  } catch (e) {
    const err = /** @type {any} */ (e);
    return { fotos: [], correcciones: [], tope: 8, sinPermiso: err?.status === 403,
             error: err?.status === 403 ? mensajeDeError(err) : 'No se pudo leer lo que aprendió Dexter. Recarga la página.' };
  }
}

/** @type {import('./$types').Actions} */
export const actions = {
  //  Quitar una lección: el evaluador deja de recibirla (la ruta que ya usa el
  //  entrenamiento de cada orden).
  async quitar({ request, cookies }) {
    const form = await request.formData();
    const leccion = form.get('leccion')?.toString() ?? '';
    if (!leccion) return fail(400, { error: 'Falta la lección.' });
    try {
      await apiRequest(`/campo/lecciones-de-foto/${encodeURIComponent(leccion)}/retirar/`,
        { method: 'POST', body: {} }, cookies);
      return { hecho: 'Quitada: Dexter deja de recibir esa lección.' };
    } catch (e) {
      return fail(400, { error: mensajeDeError(e) });
    }
  }
};
