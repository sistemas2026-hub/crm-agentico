import { fail } from '@sveltejs/kit';
import {
  guardarEsperaEncuesta,
  guardarLimitesSuspension,
  guardarMensajeAutomatico,
  leerMensajesAutomaticos
} from '$lib/server/v2/canal-whatsapp.js';

/*
 * Mensajes automáticos (28/10/2026): para cada momento en que Dexter le escribe
 * a alguien por plantilla, qué plantilla usa y qué dato va en cada {{n}}.
 * Reemplaza la pantalla de avisos del CRM anterior. Solo administradores
 * cambian; el motor valida contra Meta antes de encender.
 */

const SOLO_ADMIN = 'Solo un administrador puede cambiar los mensajes automáticos.';

/** @type {import('./$types').PageServerLoad} */
export async function load({ fetch, locals }) {
  return {
    mensajes: await leerMensajesAutomaticos(locals, fetch),
    can_edit: locals.profile?.role === 'ADMIN'
  };
}

/** @type {import('./$types').Actions} */
export const actions = {
  /**
   * El interruptor de la cabecera (28/10/2026): enciende o apaga AL INSTANTE,
   * con la plantilla y los datos que ya estaban guardados. Encender un armado
   * incompleto lo rechaza el motor, y el motivo vuelve a su momento.
   */
  async encender({ fetch, request, locals }) {
    if (locals.profile?.role !== 'ADMIN') return fail(403, { error: SOLO_ADMIN });
    const form = await request.formData();
    const evento = form.get('evento')?.toString() ?? '';
    if (!evento) return fail(400, { error: 'Falta el momento.' });
    const valores = {
      activo: form.get('activo') === '1',
      plantilla: form.get('plantilla')?.toString() ?? '',
      datos: form.getAll('dato').map((d) => d.toString())
    };
    try {
      await guardarMensajeAutomatico(locals, fetch, evento, valores);
      return { guardado: evento };
    } catch (/** @type {any} */ err) {
      return fail(400, { evento, error: err?.message || 'No se pudo cambiar.' });
    }
  },

  /** Cuántos minutos después de cerrar sale la encuesta (29/10/2026). */
  async espera({ fetch, request, locals }) {
    if (locals.profile?.role !== 'ADMIN') return fail(403, { error: SOLO_ADMIN });
    const crudo = (await request.formData()).get('espera_minutos')?.toString().trim() ?? '';
    const minutos = Number(crudo);
    if (crudo === '' || !Number.isInteger(minutos) || minutos < 0 || minutos > 1440) {
      return fail(400, { evento: 'encuesta_cierre', error: 'La espera va de 0 a 1440 minutos.' });
    }
    try {
      await guardarEsperaEncuesta(locals, fetch, minutos);
      return { guardado: 'encuesta_cierre' };
    } catch (/** @type {any} */ err) {
      return fail(400, { evento: 'encuesta_cierre', error: err?.message || 'No se pudo guardar.' });
    }
  },

  /**
   * Horario y frecuencia del recordatorio a suspendidos (01/12/2026). Lo
   * que vuelve va atado a 'limites' y no a 'evento': el error se muestra en
   * este bloque, no en el de la plantilla. Los rangos los vuelve a validar
   * el motor; acá se frena lo que no es un número para no mandarlo.
   */
  async suspension({ fetch, request, locals }) {
    if (locals.profile?.role !== 'ADMIN') return fail(403, { limites: 'suspension', error: SOLO_ADMIN });
    const form = await request.formData();
    /** @param {string} campo */
    const entero = (campo) => {
      const crudo = form.get(campo)?.toString().trim() ?? '';
      const n = Number(crudo);
      return crudo !== '' && Number.isInteger(n) ? n : null;
    };
    const malo = (/** @type {string} */ error) => fail(400, { limites: 'suspension', error });
    const semana = { desde: entero('semana_desde'), hasta: entero('semana_hasta') };
    const conSabado = form.get('sabado') === 'on';
    const sabado = { desde: entero('sabado_desde'), hasta: entero('sabado_hasta') };
    const horas = conSabado ? [semana, sabado] : [semana];
    for (const h of horas) {
      if (h.desde === null || h.hasta === null || h.desde < 0 || h.hasta > 24 || h.desde >= h.hasta) {
        return malo('Cada horario va de 0 a 24 y la hora de inicio tiene que ser antes que la de fin.');
      }
    }
    const valores = {
      horario_semana: semana,
      horario_sabado: conSabado ? sabado : null,
      //  Solo Colombia se sabe calcular hoy (nucleo/seguimiento/festivos.py).
      festivos_pais: form.get('festivos') === 'on' ? 'CO' : '',
      cada_dias: entero('cada_dias'),
      maximo_avisos: entero('maximo_avisos'),
      max_dias_en_mora: entero('max_dias_en_mora'),
      maximo_por_dia: entero('maximo_por_dia')
    };
    if (valores.cada_dias === null || valores.cada_dias < 7) {
      return malo('Entre dos recordatorios al mismo cliente tienen que pasar al menos 7 días.');
    }
    if ([valores.maximo_avisos, valores.max_dias_en_mora, valores.maximo_por_dia].some((n) => n === null || n < 1)) {
      return malo('Los topes van en números enteros mayores que cero.');
    }
    try {
      await guardarLimitesSuspension(locals, fetch, /** @type {any} */ (valores));
      return { limites: 'suspension', limites_guardados: true };
    } catch (/** @type {any} */ err) {
      return malo(err?.message || 'No se pudo guardar.');
    }
  },

  async guardar({ fetch, request, locals }) {
    if (locals.profile?.role !== 'ADMIN') return fail(403, { error: SOLO_ADMIN });
    const form = await request.formData();
    const evento = form.get('evento')?.toString() ?? '';
    const valores = {
      activo: form.get('activo') === 'on',
      plantilla: form.get('plantilla')?.toString() ?? '',
      //  En orden: el primero es {{1}}, el segundo {{2}}... Uno vacío no se manda.
      datos: form.getAll('dato').map((d) => d.toString()),
      //  Modo prueba (29/10/2026): uno por línea o separados por coma. Solo
      //  viaja si el formulario tiene el campo: un momento manual no lo tiene,
      //  y sin el campo el motor conserva los que había.
      ...(form.has('solo_a')
        ? {
            solo_a: (form.get('solo_a')?.toString() ?? '')
              .split(/[\n,;]+/)
              .map((n) => n.trim())
              .filter(Boolean)
          }
        : {})
    };
    if (!evento) return fail(400, { error: 'Falta el momento.' });
    if (valores.datos.some((d) => !d)) {
      return fail(400, { evento, error: 'Elegí qué dato va en cada lugar de la plantilla.' });
    }
    try {
      await guardarMensajeAutomatico(locals, fetch, evento, valores);
      return { guardado: evento };
    } catch (/** @type {any} */ err) {
      return fail(400, { evento, error: err?.message || 'No se pudo guardar.' });
    }
  }
};
