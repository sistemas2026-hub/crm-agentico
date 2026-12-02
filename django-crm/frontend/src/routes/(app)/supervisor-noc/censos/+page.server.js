/**
 * LOS CENSOS DE CAJAS LLENAS (02/12/2026). Ver campo/censo_de_caja.py.
 *
 * Qué estados liberan un puerto (configurable por empresa), qué fichas de
 * clientes cancelados hay que limpiar porque su puerto ya lo ocupa otro, y los
 * últimos censos con el cliente de cada precinto.
 */
import { fail } from '@sveltejs/kit';
import {
  guardarConfiguracionDelCenso,
  leerCensos,
  listaDe,
  marcarLimpiada
} from '$lib/server/v2/censos.js';
import { mensajeDeError } from '$lib/server/v2/mensaje-de-error.js';

/** @type {import('./$types').PageServerLoad} */
export async function load({ cookies }) {
  return leerCensos(cookies);
}

/** @type {import('./$types').Actions} */
export const actions = {
  async configuracion({ request, cookies }) {
    const f = await request.formData();
    const valores = {
      estados_que_liberan: listaDe(f.get('estados_que_liberan')),
      cajas_sin_dato: listaDe(f.get('cajas_sin_dato'))
    };
    try {
      await guardarConfiguracionDelCenso(cookies, valores);
      return {
        hecho: valores.estados_que_liberan.length
          ? 'Guardado. Los próximos censos lo usan.'
          : 'Guardado sin estados: ningún puerto se libera hasta que pongas al menos uno.'
      };
    } catch (err) {
      return fail(400, { error: mensajeDeError(/** @type {any} */ (err), 'No se pudo guardar.') });
    }
  },

  async limpiada({ request, cookies }) {
    const f = await request.formData();
    const id = String(f.get('linea_id') ?? '');
    if (!id) return fail(400, { error: 'Falta qué línea marcar.' });
    try {
      await marcarLimpiada(cookies, id);
      return { hecho: 'Marcada como limpiada.' };
    } catch (err) {
      return fail(400, { error: mensajeDeError(/** @type {any} */ (err), 'No se pudo marcar.') });
    }
  }
};
