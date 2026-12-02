/**
 * CÓMO SE MUESTRA UNA CANTIDAD DE INVENTARIO  --  02/12/2026.
 *
 * La API manda las cantidades con tres decimales fijos («4.000», «290.000»,
 * «42909.000»). Mostradas así, en Colombia «4.000 unidades» se lee CUATRO MIL
 * y una reserva de 4 ONU parecía de 4.000. Había además cinco copias de esta
 * función, cada pantalla con su variante, y varias mostraban el número crudo.
 *
 * Una sola forma, la del país: separador de miles con punto, decimales con
 * coma, y los decimales solo si los hay. «4.000» → «4», «42909.000» → «42.909»,
 * «845.500» → «845,5». Una bobina se corta a dos decimales (centímetros); el
 * resto, a tres. Lo que no es un número se devuelve tal cual: inventarle un
 * cero escondería un dato que no llegó.
 *
 * @param {string | number | null | undefined} valor
 * @param {string} [clase]  'bobina' | 'consumible' | 'serializado'
 * @returns {string}
 */
/**
 * «1 unidad», no «1 unidades». La API manda la unidad en plural; las demás
 * (m, kg) no cambian.
 * @param {string | number | null | undefined} valor
 * @param {string | null | undefined} unidad
 */
export function unidadDe(valor, unidad) {
  return Math.abs(Number(valor)) === 1 && unidad === 'unidades' ? 'unidad' : (unidad ?? '');
}

export function cantidad(valor, clase = '') {
  if (valor === null || valor === undefined || valor === '') return '';
  const n = Number(valor);
  if (!Number.isFinite(n)) return String(valor);
  return n.toLocaleString('es-CO', {
    minimumFractionDigits: 0,
    maximumFractionDigits: clase === 'bobina' ? 2 : 3
  });
}
