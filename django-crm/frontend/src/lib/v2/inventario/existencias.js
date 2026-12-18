/**
 * EXISTENCIAS COMO MATRIZ  --  02/12/2026.
 *
 * Antes eran siete tablas apiladas, una por ubicación (61 filas, 4.500 px de
 * alto en producción): para contestar «¿dónde hay ONU wifi?» había que
 * recorrerlas todas. Una fila por material y una columna por ubicación
 * contesta las dos preguntas de esta pestaña --qué hay en un lugar y dónde
 * está una cosa-- en la misma vista.
 *
 * Sale de lo mismo que ya carga la página (`existencias`: un bloque por
 * ubicación con sus materiales). No se consulta nada más.
 *
 * «Nunca tuvo» y «tuvo y hoy no queda» son dos cosas distintas y se dicen
 * distinto: la celda vacía y el cero. Un negativo se muestra, no se corrige.
 */
import { cantidad, unidadDe } from './cantidad.js';

export const NOMBRE_TIPO = { bodega: 'Bodega', vehiculo: 'Vehículo', tecnico: 'Técnico' };

/** @param {string} t */
const plano = (t) => String(t ?? '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();

/**
 * @typedef {{ tipo?: string, busqueda?: string, ocultarCeros?: boolean }} Filtro
 * @param {any[]} existencias
 * @param {Filtro} [filtro]
 */
export function matriz(existencias, { tipo = 'todas', busqueda = '', ocultarCeros = false } = {}) {
  const bloques = (existencias ?? []).filter(
    (b) => tipo === 'todas' || b?.ubicacion?.tipo === tipo
  );
  const columnas = bloques.map((b) => ({
    id: b.ubicacion.id,
    nombre: b.ubicacion.nombre,
    tipo: b.ubicacion.tipo,
    tipoTexto: NOMBRE_TIPO[b.ubicacion.tipo] ?? b.ubicacion.tipo
  }));

  /** @type {Map<string, any>} */
  const porMaterial = new Map();
  bloques.forEach((b, i) => {
    for (const m of b.materiales ?? []) {
      let f = porMaterial.get(m.material_id);
      if (!f) {
        f = {
          id: m.material_id,
          codigo: m.codigo,
          nombre: m.nombre,
          categoria: m.categoria || '',
          unidad: m.unidad,
          clase: m.clase,
          valores: Array(bloques.length).fill(null)
        };
        porMaterial.set(m.material_id, f);
      }
      const n = Number(m.existencia);
      f.valores[i] = Number.isFinite(n) ? n : null;
    }
  });

  const q = plano(busqueda.trim());
  const filas = [...porMaterial.values()]
    .filter((f) => !q || plano(`${f.codigo} ${f.nombre} ${f.categoria}`).includes(q))
    .map((f) => {
      const celdas = f.valores.map((/** @type {number|null} */ v) => ({
        estado: v == null ? 'vacio' : v < 0 ? 'negativo' : v === 0 ? 'cero' : 'ok',
        texto: v == null ? '' : cantidad(v, f.clase)
      }));
      const total = f.valores.reduce((/** @type {number} */ a, /** @type {number|null} */ v) => a + (v ?? 0), 0);
      return {
        ...f,
        celdas,
        total: cantidad(total, f.clase),
        unidadTotal: unidadDe(total, f.unidad),
        totalNegativo: total < 0,
        hayAlgo: f.valores.some((/** @type {number|null} */ v) => v != null && v !== 0),
        hayNegativo: f.valores.some((/** @type {number|null} */ v) => v != null && v < 0)
      };
    })
    .filter((f) => !ocultarCeros || f.hayAlgo)
    .sort((a, b) => a.categoria.localeCompare(b.categoria, 'es') || a.nombre.localeCompare(b.nombre, 'es'));

  return { columnas, filas };
}

/**
 * Cada existencia negativa, con nombre y apellido: qué material, dónde y
 * cuánto. Un «4 materiales en negativo» sin decir cuáles obliga a buscarlos.
 * @param {any[]} existencias
 */
export function descuadres(existencias) {
  const salida = [];
  for (const b of existencias ?? []) {
    for (const m of b.materiales ?? []) {
      const n = Number(m.existencia);
      if (Number.isFinite(n) && n < 0) {
        salida.push({
          material: m.nombre,
          codigo: m.codigo,
          ubicacion: b.ubicacion.nombre,
          valor: n,
          texto: `${cantidad(n, m.clase)} ${unidadDe(n, m.unidad)}`.trim()
        });
      }
    }
  }
  return salida.sort((a, b) => a.valor - b.valor);
}

/**
 * Cuántas ubicaciones hay de cada tipo, para el indicador.
 * @param {any[]} existencias
 */
export function ubicacionesPorTipo(existencias) {
  /** @type {Record<string, number>} */
  const n = {};
  for (const b of existencias ?? []) n[b.ubicacion.tipo] = (n[b.ubicacion.tipo] ?? 0) + 1;
  return n;
}

/**
 * Equipos con serie fuera de las bodegas: en custodia de técnicos y en
 * vehículos. Reemplaza al «Equipos en tránsito —» que el diseño pedía y nunca
 * tuvo dato: sale de lo mismo que ya está en pantalla.
 * @param {any[]} existencias
 */
export function equiposFueraDeBodega(existencias) {
  let total = 0;
  for (const b of existencias ?? []) {
    if (b.ubicacion.tipo === 'bodega') continue;
    for (const m of b.materiales ?? []) {
      const n = Number(m.existencia);
      if (m.clase === 'serializado' && Number.isFinite(n) && n > 0) total += n;
    }
  }
  return total;
}
