/**
 * SI ALCANZA, LÍNEA POR LÍNEA, ANTES DE DESPACHAR  --  02/12/2026.
 *
 * La pantalla mostraba cuánto había en la bodega y dejaba la cuenta a quien
 * despacha: la falta se descubría al enviar, con el rechazo del servidor. Acá
 * se hace la cuenta al lado de cada línea, SUMANDO las líneas del mismo
 * material (dos líneas de 10 conectores contra 15 en la bodega no alcanzan,
 * aunque cada una por separado sí), y se dice qué hacer.
 *
 * Sale de lo que la página ya tiene (las existencias del load). El servidor
 * sigue siendo quien decide: esto evita el viaje, no lo reemplaza.
 */
import { cantidad, unidadDe } from './cantidad.js';

/**
 * @typedef {{ n: number, material: string, cantidad: string, serie: string }} Linea
 * @typedef {{ estado: 'vacia'|'sin_registro'|'alcanza'|'falta'|'no_queda', texto: string, puedeLlevar: number|null }} Revision
 *
 * @param {Linea[]} lineas
 * @param {(codigo: string) => any} materialDe     ficha del catálogo (clase, unidad, es_serializado)
 * @param {(codigo: string) => any} disponibleDe   existencia en la bodega de origen, o null si nunca tuvo
 * @returns {Map<number, Revision>}
 */
export function revisarLineas(lineas, materialDe, disponibleDe) {
  /** Cuánto pide en total cada material, sumando sus líneas. */
  /** @type {Map<string, number>} */
  const pedido = new Map();
  for (const l of lineas) {
    if (!l.material) continue;
    const m = materialDe(l.material);
    const n = m?.es_serializado ? 1 : Number(l.cantidad) || 0;
    pedido.set(l.material, (pedido.get(l.material) ?? 0) + n);
  }

  /** @type {Map<number, Revision>} */
  const salida = new Map();
  for (const l of lineas) {
    if (!l.material) {
      salida.set(l.n, { estado: 'vacia', texto: '', puedeLlevar: null });
      continue;
    }
    const m = materialDe(l.material);
    const disp = disponibleDe(l.material);
    if (disp == null) {
      salida.set(l.n, { estado: 'sin_registro', texto: 'Esta bodega nunca tuvo este material', puedeLlevar: null });
      continue;
    }
    const hay = Number(disp.existencia) || 0;
    const unidad = disp.unidad ?? m?.unidad ?? '';
    if (hay <= 0) {
      salida.set(l.n, { estado: 'no_queda', texto: 'No queda en esta bodega', puedeLlevar: null });
      continue;
    }
    const total = pedido.get(l.material) ?? 0;
    const clase = disp.clase ?? m?.clase;
    if (total <= hay) {
      const quedan = hay - total;
      salida.set(l.n, {
        estado: 'alcanza',
        texto: `Alcanza · quedan ${cantidad(quedan, clase)} ${unidadDe(quedan, unidad)}`.trim(),
        puedeLlevar: null
      });
      continue;
    }
    //  No alcanza. Lo que esta línea puede llevar es lo que queda después de
    //  las OTRAS líneas del mismo material.
    const propia = m?.es_serializado ? 1 : Number(l.cantidad) || 0;
    const otras = total - propia;
    const puede = Math.max(0, hay - otras);
    const falta = total - hay;
    salida.set(l.n, {
      estado: 'falta',
      texto: `Hay ${cantidad(hay, clase)}: faltan ${cantidad(falta, clase)} ${unidadDe(falta, unidad)}`.trim(),
      puedeLlevar: m?.es_serializado ? null : puede
    });
  }
  return salida;
}

/**
 * Lo que impide despachar, en palabras. Vacío = se puede.
 * @param {Map<number, Revision>} revision
 * @param {Linea[]} lineas
 * @param {string} [verbo]  «despachar» o «trasladar»: lo que el botón hace
 */
export function porQueNoSePuede(revision, lineas, verbo = 'despachar') {
  const con = lineas.filter((l) => l.material);
  if (con.length === 0) return 'Agregá al menos un material.';
  const malas = con.filter((l) => {
    const r = revision.get(l.n);
    return r && (r.estado === 'falta' || r.estado === 'no_queda' || r.estado === 'sin_registro');
  });
  if (malas.length === 0) return '';
  return malas.length === 1
    ? `Una línea no se puede ${verbo} desde esta ubicación: resolvela para ${verbo}.`
    : `${malas.length} líneas no se pueden ${verbo} desde esta ubicación: resolvelas para ${verbo}.`;
}
