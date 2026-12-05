/**
 * EXPORTAR UN REPORTE A CSV  --  04/12/2026.
 *
 * El botón «Exportar CSV» de Reportes existía deshabilitado desde que se portó
 * el diseño. Se arma en el navegador con las filas que la pantalla ya tiene:
 * no hace falta otra consulta, y lo que se descarga es exactamente lo que se ve.
 *
 * PARA EL EXCEL DE ACÁ, no para el de Estados Unidos:
 *   - separador `;` y coma decimal: un Excel en español lee «630.000» como
 *     seiscientos treinta mil, que es el mismo malentendido que ya hubo en
 *     pantalla con las reservas;
 *   - BOM al principio, para que las tildes no salgan como «Ã³»;
 *   - fechas en hora de Bogotá y en forma «2026-12-03 16:05», que Excel
 *     reconoce sin adivinar el orden de día y mes.
 */

const ZONA = 'America/Bogota';
const NUMERO = /^-?\d+(\.\d+)?$/;
const FECHA_HORA = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/;

/**
 * Un valor suelto, tal como va en la celda.
 * @param {unknown} v
 * @returns {string}
 */
export function celda(v) {
  if (v === null || v === undefined) return '';
  if (typeof v === 'boolean') return v ? 'sí' : 'no';
  if (typeof v === 'number') return Number.isFinite(v) ? String(v).replace('.', ',') : '';
  if (Array.isArray(v)) {
    return v
      .map((x) => (x && typeof x === 'object' ? Object.values(x).filter((y) => y !== null && y !== '' && typeof y !== 'object').map(celda).join(' ') : celda(x)))
      .filter(Boolean)
      .join(' | ');
  }
  if (typeof v === 'object') return '';
  const s = String(v);
  if (NUMERO.test(s)) return String(Number(s)).replace('.', ',');
  if (FECHA_HORA.test(s)) {
    const d = new Date(s);
    if (!Number.isNaN(d.getTime())) {
      const p = Object.fromEntries(
        new Intl.DateTimeFormat('en-CA', {
          timeZone: ZONA, year: 'numeric', month: '2-digit', day: '2-digit',
          hour: '2-digit', minute: '2-digit', hourCycle: 'h23'
        }).formatToParts(d).map((x) => [x.type, x.value])
      );
      return `${p.year}-${p.month}-${p.day} ${p.hour}:${p.minute}`;
    }
  }
  return s;
}

/** @param {string} s */
const comillas = (s) => (/[;"\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s);

/**
 * Las filas de un reporte como texto CSV. Las columnas salen de las claves de
 * las filas, en el orden en que aparecen; los identificadores internos (`id`,
 * `*_id`) no van: a quien abre la planilla no le dicen nada.
 *
 * @param {Record<string, unknown>[]} filas
 * @returns {string}
 */
export function aCsv(filas) {
  /** @type {string[]} */
  const columnas = [];
  for (const f of filas ?? []) {
    for (const k of Object.keys(f ?? {})) {
      if (k === 'id' || k.endsWith('_id') || columnas.includes(k)) continue;
      const v = f[k];
      if (v && typeof v === 'object' && !Array.isArray(v)) continue;
      columnas.push(k);
    }
  }
  const cabecera = columnas.map((c) => comillas(c.replace(/_/g, ' '))).join(';');
  const cuerpo = (filas ?? []).map((f) => columnas.map((c) => comillas(celda(f?.[c]))).join(';'));
  return '﻿' + [cabecera, ...cuerpo].join('\r\n') + '\r\n';
}

/**
 * El nombre del archivo: qué reporte y qué período, para no tener cinco
 * «reporte (3).csv» en Descargas.
 * @param {string} cual @param {string} [desde] @param {string} [hasta]
 */
export function nombreDeArchivo(cual, desde = '', hasta = '') {
  const periodo = desde || hasta ? `${desde || 'inicio'}_a_${hasta || 'hoy'}` : 'todo';
  return `inventario-${cual}-${periodo}.csv`;
}
