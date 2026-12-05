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
    /** @type {Record<string, any>} */
    const valores = {
      estados_que_liberan: listaDe(f.get('estados_que_liberan')),
      cajas_sin_dato: listaDe(f.get('cajas_sin_dato'))
    };
    //  EL PON Y LA DIRECCIÓN (03/12/2026). Solo si el formulario los trae: un
    //  campo que no vino no se manda vacío, porque vaciaría la configuración.
    if (f.has('estados_con_onu')) valores.estados_con_onu = listaDe(f.get('estados_con_onu'));
    if (f.has('umbral_de_direccion')) {
      const texto = String(f.get('umbral_de_direccion') ?? '').trim().replace(',', '.');
      if (!texto) {
        valores.umbral_de_direccion = null; // vacío = sin aviso de dirección
      } else {
        const n = Number(texto);
        if (!Number.isFinite(n) || n < 0 || n > 1) {
          return fail(400, { error: 'El umbral de dirección es un número entre 0 y 1, o vacío.' });
        }
        valores.umbral_de_direccion = n;
      }
    }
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
