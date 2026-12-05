/**
 * LA FICHA DE UN MATERIAL  --  03/12/2026.
 *
 * El panel lateral que se abre al tocar un material en Existencias. Contesta
 * lo que la matriz no puede: además de cuánto hay en cada lado, qué está
 * apartado y por qué hay lo que hay (los últimos movimientos, con quién, de
 * dónde, a dónde y para qué orden).
 *
 * «Dónde está» sale de las existencias que la página YA tiene; del servidor
 * se pide solo lo que falta (movimientos y reservas, `ficha/`).
 */
import { cantidad, unidadDe } from './cantidad.js';
import { NOMBRE_TIPO } from './existencias.js';

/** Cómo se dice cada tipo de movimiento del libro. */
export const NOMBRE_MOVIMIENTO = {
  entrada: 'Entrada',
  despacho: 'Despacho',
  traslado: 'Traslado',
  devolucion: 'Devolución',
  consumo: 'Consumo',
  ajuste: 'Ajuste',
  baja: 'Baja'
};

/** Los estados que no son «aceptado» y por eso se marcan. */
export const ESTADO_RARO = { descuadre: 'Descuadre', conflicto: 'Conflicto' };

/**
 * Dónde está el material: una línea por ubicación que lo tuvo alguna vez,
 * primero las que tienen algo (las más cargadas arriba), al final las que
 * quedaron en cero. Un negativo va con las que tienen algo: es lo que más
 * hay que ver.
 *
 * @param {any[]} existencias  bloques de la página: {ubicacion, materiales}
 * @param {string} materialId
 * @param {{ubicacion: string, cantidad: string}[]} [reservas]
 */
export function dondeEsta(existencias, materialId, reservas = []) {
  /** @type {Map<string, number>} */
  const apartado = new Map();
  for (const r of reservas ?? []) {
    const n = Number(r.cantidad);
    if (Number.isFinite(n)) apartado.set(r.ubicacion, (apartado.get(r.ubicacion) ?? 0) + n);
  }

  /** @type {any} */
  let material = null;
  const lugares = [];
  for (const b of existencias ?? []) {
    const m = (b.materiales ?? []).find((/** @type {any} */ x) => x.material_id === materialId);
    if (!m) continue;
    material ??= m;
    const valor = Number(m.existencia);
    const u = b.ubicacion;
    const reservado = apartado.get(u.nombre) ?? 0;
    lugares.push({
      id: u.id,
      nombre: u.nombre,
      tipo: u.tipo,
      tipoTexto: NOMBRE_TIPO[u.tipo] ?? u.tipo,
      valor: Number.isFinite(valor) ? valor : 0,
      texto: cantidad(valor, m.clase),
      unidad: unidadDe(valor, m.unidad),
      reservado,
      reservadoTexto: reservado ? cantidad(reservado, m.clase) : ''
    });
  }
  lugares.sort((a, b) => (b.valor !== 0) - (a.valor !== 0) || b.valor - a.valor || a.nombre.localeCompare(b.nombre, 'es'));
  const total = lugares.reduce((s, l) => s + l.valor, 0);
  return {
    material,
    lugares,
    total,
    totalTexto: material ? cantidad(total, material.clase) : '',
    totalUnidad: material ? unidadDe(total, material.unidad) : ''
  };
}

/**
 * Un movimiento del libro dicho como lo diría la bodega.
 *
 * @param {any} m  como lo devuelve `ficha/`
 * @param {{clase?: string, unidad?: string}} [material]
 */
export function lineaDeMovimiento(m, material = {}) {
  const n = Number(m.cantidad);
  const desde = m.desde || (m.tipo === 'entrada' ? 'afuera' : '');
  const hacia = m.hacia || (m.orden_numero ? `OT-${m.orden_numero}` : m.tipo === 'consumo' ? 'instalado' : m.tipo === 'baja' ? 'de baja' : '');
  return {
    tipo: NOMBRE_MOVIMIENTO[m.tipo] ?? m.tipo,
    cantidadTexto: m.serie ? m.serie : `${cantidad(n, material.clase)} ${unidadDe(n, material.unidad ?? '')}`.trim(),
    conSerie: Boolean(m.serie),
    // Un ajuste tiene un solo lado: sale de donde faltaba o entra donde
    // sobraba. «Bodega Sur» a secas no decía cuál de las dos.
    ruta:
      m.tipo === 'ajuste'
        ? m.desde
          ? `faltaban en ${m.desde}`
          : m.hacia
            ? `sobraban en ${m.hacia}`
            : ''
        : [desde, hacia].filter(Boolean).join(' → '),
    estado: ESTADO_RARO[m.estado] ?? '',
    cuando: fechaCorta(m.en),
    quien: m.quien || '',
    orden: m.orden_numero ? `OT-${m.orden_numero}` : '',
    referencia: m.referencia || '',
    motivo: m.motivo || ''
  };
}

/**
 * Fecha y hora en Bogotá, corta: «3 dic. 2026, 4:05 p. m.». Sin año si es
 * del año en curso: en una lista de movimientos recientes el año es ruido.
 *
 * @param {string|null|undefined} iso
 * @param {Date} [ahora]
 */
export function fechaCorta(iso, ahora = new Date()) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const zona = 'America/Bogota';
  const anio = (/** @type {Date} */ x) => new Intl.DateTimeFormat('es-CO', { timeZone: zona, year: 'numeric' }).format(x);
  return d.toLocaleString('es-CO', {
    timeZone: zona,
    day: 'numeric',
    month: 'short',
    ...(anio(d) === anio(ahora) ? {} : { year: 'numeric' }),
    hour: 'numeric',
    minute: '2-digit'
  });
}
