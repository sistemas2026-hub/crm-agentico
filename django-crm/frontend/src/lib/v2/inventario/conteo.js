/**
 * LA PLANILLA DE UN CONTEO FÍSICO  --  02/12/2026.
 *
 * Contar una bodega es recorrerla con la lista en la mano. La pantalla de antes
 * pedía un material por vez, sin mostrar lo ya anotado: nadie podía saber qué le
 * faltaba contar. Esta arma la lista entera de la ubicación --cada material del
 * catálogo con lo que dice el sistema-- y calcula la diferencia mientras se
 * escribe.
 *
 * Una casilla VACÍA es «no lo conté», no «hay cero»: al cerrar, lo que no se
 * contó queda como estaba. Cero se escribe 0.
 */

/**
 * @typedef {{ codigo: string, nombre: string, unidad: string, clase: string,
 *             categoria: string, sistema: number|null, contado: string,
 *             motivo: string, guardado: boolean }} Fila
 */

/**
 * @param {any[]} materiales           el catálogo
 * @param {any} bloque                 las existencias de la ubicación, o null
 * @param {any[]} lineasGuardadas      lo anotado en el borrador
 * @returns {Fila[]}
 */
export function armarPlanilla(materiales, bloque, lineasGuardadas) {
  /** @type {Map<string, any>} */
  const guardadas = new Map((lineasGuardadas ?? []).map((l) => [l.material, l]));
  /** @type {Map<string, any>} */
  const hay = new Map((bloque?.materiales ?? []).map((/** @type {any} */ x) => [x.codigo, x]));
  return (materiales ?? [])
    // Un material dado de baja que todavía tiene existencia o ya fue anotado
    // se sigue contando: esconderlo dejaría un saldo que nadie puede corregir.
    .filter((m) => m.activo !== false || hay.has(m.codigo) || guardadas.has(m.codigo))
    .map((m) => {
      const g = guardadas.get(m.codigo);
      const e = hay.get(m.codigo);
      return {
        codigo: m.codigo,
        nombre: m.nombre,
        unidad: e?.unidad ?? m.unidad ?? '',
        clase: e?.clase ?? m.clase ?? '',
        categoria: m.categoria ?? '',
        sistema: e ? Number(e.existencia) : null,
        contado: g ? String(Number(g.contado)) : '',
        motivo: g?.motivo ?? '',
        guardado: Boolean(g)
      };
    })
    .sort((a, b) => String(a.nombre).localeCompare(String(b.nombre), 'es'));
}

/**
 * Lo contado menos lo que dice el sistema, o null si la casilla está vacía o
 * no es un número. Un material que nunca tuvo movimientos acá tiene sistema 0.
 * @param {Fila} fila
 */
export function diferenciaDe(fila) {
  const texto = String(fila.contado ?? '').trim().replace(',', '.');
  if (texto === '') return null;
  const n = Number(texto);
  if (!Number.isFinite(n) || n < 0) return null;
  // Redondeado a los tres decimales del libro: 0.1 + 0.2 no tiene que dar una
  // diferencia de 0.00000000004 y pedir un ajuste.
  return Math.round((n - (fila.sistema ?? 0)) * 1000) / 1000;
}

/** @param {Fila} fila */
export function esInvalida(fila) {
  const texto = String(fila.contado ?? '').trim().replace(',', '.');
  if (texto === '') return false;
  const n = Number(texto);
  return !Number.isFinite(n) || n < 0;
}

/** @param {Fila[]} filas */
export function resumir(filas) {
  let contados = 0;
  let conDiferencia = 0;
  let invalidas = 0;
  let sinMotivo = 0;
  for (const f of filas) {
    if (esInvalida(f)) {
      invalidas += 1;
      continue;
    }
    const d = diferenciaDe(f);
    if (d === null) continue;
    contados += 1;
    if (d !== 0) {
      conDiferencia += 1;
      if (!String(f.motivo ?? '').trim()) sinMotivo += 1;
    }
  }
  return { total: filas.length, contados, sinContar: filas.length - contados - invalidas, conDiferencia, invalidas, sinMotivo };
}

/**
 * Lo que viaja al guardar: cada fila con casilla, y las que se vaciaron después
 * de guardarse (cantidad null = quitar lo anotado). Las nunca tocadas no viajan.
 * @param {Fila[]} filas
 */
export function lineasParaGuardar(filas) {
  return filas
    .filter((f) => !esInvalida(f))
    .flatMap((f) => {
      const texto = String(f.contado ?? '').trim().replace(',', '.');
      if (texto === '') return f.guardado ? [{ material: f.codigo, cantidad: null, motivo: '' }] : [];
      return [{ material: f.codigo, cantidad: texto, motivo: String(f.motivo ?? '').trim() }];
    });
}

/**
 * Para buscar sin tildes ni mayúsculas: «conector» encuentra «CONECTOR APC».
 * @param {string} s
 */
export function normalizar(s) {
  return String(s ?? '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
}
