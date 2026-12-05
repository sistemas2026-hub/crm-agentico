import { fail } from '@sveltejs/kit';
import {
  leerPlantillas,
  leerPlantilla,
  crearPlantilla,
  publicarPlantilla,
  activarPlantilla,
  guardarMaterialHabitual,
  lineasDeMaterial,
  guardarPuntosDeTv,
  puntosDeTvDel,
  mensajeDePlantilla
} from '$lib/server/v2/plantillas.js';
import { leerCatalogo } from '$lib/server/v2/inventario.js';
import { leerNiveles, guardarNiveles, ponerNivelDeAsunto } from '$lib/server/v2/niveles.js';

/** Los códigos de los tres niveles: los del backend (`campo/niveles.py`). */
const CODIGOS_DE_NIVEL = ['urgente', 'normal', 'programable'];

/**
 * El aviso al publicar una versión nueva (04/12/2026). Todas las órdenes
 * abiertas que el técnico no terminó pasan a ella (el usuario: «que se aplique
 * en todas las órdenes que la tengan cargada»); las terminadas conservan la
 * suya, y las respuestas que la nueva no acepta se nombran por orden.
 * @param {any} r
 */
function mensajeDePublicar(r) {
  const movidas = Number(r.ordenes_movidas ?? 0);
  const atras = Number(r.ordenes_en_otra_version ?? 0);
  const borradas = Array.isArray(r.respuestas_borradas) ? r.respuestas_borradas : [];
  let texto = `Guardado. Cambió lo que anota el técnico: versión ${r.version}, ` +
    'y las órdenes nuevas salen con ella.';
  if (movidas === 1) texto += ' 1 orden abierta pasó a la nueva.';
  else if (movidas > 1) texto += ` ${movidas} órdenes abiertas pasaron a la nueva.`;
  if (atras === 1) texto += ' 1 sigue con la anterior porque el técnico ya la terminó.';
  else if (atras > 1) texto += ` ${atras} siguen con la anterior porque el técnico ya las terminó.`;
  if (borradas.length) {
    const lista = borradas
      .map((/** @type {any} */ b) => `#${b.numero} (${(b.datos ?? []).join(', ')})`)
      .join(', ');
    texto += borradas.length === 1
      ? ` En 1 orden se borró una respuesta que la nueva versión no acepta: ${lista}.`
      : ` En ${borradas.length} órdenes se borró una respuesta que la nueva versión no acepta: ${lista}.`;
    texto += ' El técnico la vuelve a responder.';
  }
  return texto;
}

/**
 * Plantillas de trabajo — Supervisor NOC.
 *
 * Hasta el 13/10/2026 no existía esta pantalla: una plantilla se creaba en el
 * admin de Django escribiendo JSON, o con un comando semilla. Cada empresa
 * trabaja distinto, así que eso dejaba a cada ISP esperando a un desarrollador
 * para algo que es suyo.
 *
 * `?editar=<id>` abre una en el editor. Va en la URL y no en un estado de la
 * página para que recargar no pierda dónde estabas.
 *
 * QUIÉN PUEDE: el backend exige rol de gestión para escribir y lo dice con un
 * 403; acá no se repite la regla, se muestra su mensaje.
 */

/** @type {import('./$types').PageServerLoad} */
export async function load({ url, cookies }) {
  //  Los niveles de respuesta (24/10/2026) se leen junto con las plantillas:
  //  si no responden, la pantalla de plantillas sigue funcionando igual.
  const [lista, niveles] = await Promise.all([
    leerPlantillas({ cookies }),
    leerNiveles({ cookies })
  ]);
  const editar = url.searchParams.get('editar');

  let edicion = null;
  let edicionError = null;
  //  El catálogo de materiales, para elegir el que se precarga (26/11/2026).
  //  Solo al editar: la lista de plantillas no lo necesita.
  let materiales = /** @type {any[]} */ ([]);
  if (editar) {
    try {
      [edicion, { materiales }] = await Promise.all([
        leerPlantilla({ cookies }, editar),
        leerCatalogo({ cookies })
      ]);
    } catch (e) {
      edicionError = mensajeDePlantilla(e, 'No se pudo abrir esa plantilla.');
    }
  }
  return { ...lista, edicion, edicionError, niveles, materiales };
}

/** @param {FormData} f */
function definicionDel(f) {
  try {
    return JSON.parse(String(f.get('definicion') ?? ''));
  } catch {
    return null;
  }
}

/**
 * Asuntos y plazo, si el formulario los trae. Uno por línea; vacío en el plazo
 * SÍ viaja, como null: es «sin plazo». Lo usan crear y publicar: dos copias del
 * mismo parseo se desincronizan.
 * @param {FormData} f
 */
function asuntosYPlazoDel(f) {
  /** @type {{ asuntos?: string[], plazo_dias?: number | null }} */
  const r = {};
  if (f.has('asuntos')) {
    r.asuntos = String(f.get('asuntos'))
      .split('\n').map((a) => a.trim()).filter(Boolean);
  }
  if (f.has('plazo_dias')) {
    const p = String(f.get('plazo_dias')).trim();
    r.plazo_dias = p === '' ? null : Number(p);
  }
  return r;
}

/** @type {import('./$types').Actions} */
export const actions = {
  //  LOS PUNTOS DE TV (26/11/2026). Aparte de publicar, como el material.
  puntosDeTv: async ({ request, cookies }) => {
    const f = await request.formData();
    try {
      const r = await guardarPuntosDeTv({ cookies }, String(f.get('id') ?? ''), puntosDeTvDel(f));
      return {
        hecho: r.puntos_de_tv.activo
          ? 'Puntos de TV guardados. Llegan a las órdenes que el teléfono lea desde ahora.'
          : 'Puntos de TV apagados para este trabajo.'
      };
    } catch (e) {
      return fail(e?.status ?? 502, { error: mensajeDePlantilla(e, 'No se pudo guardar.') });
    }
  },
  //  EL MATERIAL QUE SE PRECARGA (26/11/2026). Se guarda aparte de publicar:
  //  es de la empresa para ese tipo de trabajo, no de una versión.
  materialHabitual: async ({ request, cookies }) => {
    const f = await request.formData();
    try {
      const r = await guardarMaterialHabitual(
        { cookies }, String(f.get('id') ?? ''), lineasDeMaterial(f));
      return {
        hecho: `Material guardado: ${r.material_habitual.length} en la lista. ` +
          'Llega a las órdenes que el teléfono lea desde ahora.'
      };
    } catch (e) {
      return fail(e?.status ?? 502, {
        error: mensajeDePlantilla(e, 'No se pudo guardar el material.')
      });
    }
  },
  /** Adoptar una del catálogo: queda publicada como v1 de la empresa. */
  adoptar: async ({ request, cookies }) => {
    const f = await request.formData();
    try {
      const r = await crearPlantilla({ cookies }, { base: String(f.get('base') ?? '') });
      return { hecho: `«${r.nombre}» ya está disponible en Despacho.`, abrir: r.id };
    } catch (e) {
      return fail(e?.status ?? 502, { error: mensajeDePlantilla(e, 'No se pudo adoptar.') });
    }
  },

  /**
   * Una desde cero. Arranca con la definición de «Trabajo general» para que no
   * nazca vacía —el backend rechaza una plantilla que no pide nada— y se edita
   * después. Con sus asuntos y su plazo desde el alta (21/10/2026).
   */
  crear: async ({ request, cookies }) => {
    const f = await request.formData();
    const definicion = definicionDel(f);
    if (!definicion) return fail(400, { error: 'La plantilla llegó vacía.' });
    try {
      const r = await crearPlantilla({ cookies }, {
        nombre: String(f.get('nombre') ?? '').trim(),
        labor: String(f.get('labor') ?? '').trim(),
        definicion,
        ...asuntosYPlazoDel(f)
      });
      const n = (r.asuntos ?? []).length;
      const conAsuntos = n ? ` con ${n} ${n === 1 ? 'asunto' : 'asuntos'}` : '';
      return {
        hecho: `«${r.nombre}» creada${conAsuntos}. Abajo ajustás qué anota el técnico.`,
        abrir: r.id
      };
    } catch (e) {
      return fail(e?.status ?? 502, { error: mensajeDePlantilla(e, 'No se pudo crear.') });
    }
  },

  publicar: async ({ request, cookies }) => {
    const f = await request.formData();
    const id = String(f.get('id') ?? '');
    const definicion = definicionDel(f);
    if (!id || !definicion) return fail(400, { error: 'Faltan datos para publicar.' });
    //  Nombre y labor viajan SOLO si el formulario los trae. Mandarlos vacíos
    //  no es «sin cambios»: el backend borraría la labor, y una plantilla sin
    //  labor deja de repartirse sin que nada lo diga.
    /** @type {{ definicion: any, nombre?: string, labor?: string,
     *           asuntos?: string[], plazo_dias?: number | null }} */
    const cuerpo = { definicion };
    if (f.has('nombre')) cuerpo.nombre = String(f.get('nombre')).trim();
    if (f.has('labor')) cuerpo.labor = String(f.get('labor')).trim();
    //  Asuntos y plazo (19/10/2026), con la misma regla: solo si el formulario
    //  los trae.
    Object.assign(cuerpo, asuntosYPlazoDel(f));
    try {
      const r = await publicarPlantilla({ cookies }, id, cuerpo);
      if (!r.cambio) {
        //  El formulario del técnico no cambió, pero nombre, labor, asuntos y
        //  plazo son de la plantilla y se guardan igual: decir "no había
        //  cambios" a quien acaba de cargar asuntos sería falso. Y al revés:
        //  decir "guardados" cuando no viajó ninguno también.
        const deLaPlantilla = ['nombre', 'labor', 'asuntos', 'plazo_dias'].some((k) => f.has(k));
        //  Guardar sin cambios igual termina de mover las órdenes que quedaron
        //  atrás (04/12/2026): si pasaron, se dice.
        const movidas = Number(r.ordenes_movidas ?? 0);
        const pasaron = movidas === 1
          ? ` 1 orden abierta pasó a la versión ${r.version}.`
          : movidas > 1 ? ` ${movidas} órdenes abiertas pasaron a la versión ${r.version}.` : '';
        return {
          hecho: (deLaPlantilla
            ? 'Guardados nombre, labor, asuntos y plazo. El formulario del técnico no cambió: ' +
              'sigue la misma versión.'
            : 'No había cambios en el formulario: sigue la misma versión.') + pasaron
        };
      }
      //  LAS QUE NADIE EMPEZÓ PASAN SOLAS (04/12/2026, el usuario: «que las
      //  actualizaciones abarquen todas las órdenes actuales y nuevas»). Lo
      //  que sí queda atrás se dice, con su porqué.
      return { hecho: mensajeDePublicar(r) };
    } catch (e) {
      return fail(e?.status ?? 502, { error: mensajeDePlantilla(e, 'No se pudo publicar.') });
    }
  },

  /** Los tres niveles de respuesta: nombre, plazo y prioridad de cada uno. */
  guardarNiveles: async ({ request, cookies }) => {
    const f = await request.formData();
    const niveles = CODIGOS_DE_NIVEL
      .filter((c) => f.has(`nombre_${c}`))
      .map((c) => ({
        codigo: c,
        nombre: String(f.get(`nombre_${c}`) ?? '').trim(),
        plazo_dias: Number(String(f.get(`plazo_${c}`) ?? '').trim()),
        prioridad: String(f.get(`prioridad_${c}`) ?? '')
      }));
    try {
      await guardarNiveles({ cookies }, niveles);
      //  Lo que NO pasa todavía se dice (auditor independiente, 25/10/2026):
      //  ninguna orden lee estos niveles hasta que el Supervisor cree órdenes.
      return { hecho: 'Niveles guardados. Todavía no cambian ninguna orden: los va a usar el Supervisor cuando cree las órdenes.' };
    } catch (e) {
      return fail(e?.status ?? 502, { error: mensajeDePlantilla(e, 'No se pudieron guardar los niveles.') });
    }
  },

  /** Una persona pone un asunto en un nivel: desde ahí el Supervisor no lo toca. */
  nivelDeAsunto: async ({ request, cookies }) => {
    const f = await request.formData();
    const asunto = String(f.get('asunto') ?? '');
    try {
      await ponerNivelDeAsunto({ cookies }, asunto, String(f.get('nivel') ?? ''));
      return { hecho: `«${asunto}» quedó en ese nivel. El Supervisor ya no lo cambia.` };
    } catch (e) {
      return fail(e?.status ?? 502, { error: mensajeDePlantilla(e, 'No se pudo cambiar el nivel.') });
    }
  },

  activar: async ({ request, cookies }) => {
    const f = await request.formData();
    const activo = String(f.get('activo')) === 'true';
    try {
      const r = await activarPlantilla({ cookies }, String(f.get('id') ?? ''), activo);
      return {
        hecho: activo
          ? `«${r.nombre}» vuelve a estar en Despacho.`
          : `«${r.nombre}» ya no aparece en Despacho. Las órdenes que la usan siguen igual.`
      };
    } catch (e) {
      return fail(e?.status ?? 502, { error: mensajeDePlantilla(e, 'No se pudo cambiar.') });
    }
  }
};
