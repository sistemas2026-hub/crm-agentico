/**
 * LAS REGIONES DE LOS BARRIOS, EN CONFIGURACIÓN (12/12/2026).
 *
 * El usuario: «esta parte debe ir donde se configuran las localidades, en
 * configuración, y así solo deben aparecer las regiones, sin puntos de los
 * clientes». Lo guardado vive en Django (`campo.zonas.UbicacionDeBarrio`); los
 * nombres reales de los barrios, en el motor (`leerLocalidades`).
 */
import { apiRequest } from '$lib/api-helpers.js';
import { mensajeDeError } from '$lib/server/v2/mensaje-de-error.js';

/**
 * Como `campo.zonas.normalizar_localidad`: mayúsculas y sin espacios de
 * sobra. Las tildes quedan, igual que allá.
 * @param {string | null | undefined} texto
 */
export function normalizarBarrio(texto) {
  return String(texto ?? '').toUpperCase().split(/\s+/).filter(Boolean).join(' ');
}

/**
 * Lo guardado de cada barrio y el centro de sus órdenes (nunca los puntos).
 * @param {any} cookies
 */
export async function leerRegiones(cookies) {
  try {
    const d = await apiRequest('/campo/ubicacion-de-barrio/', {}, cookies);
    return { barrios: d?.barrios ?? [], centros: d?.centros ?? {}, error: '', sinPermiso: false };
  } catch (e) {
    const err = /** @type {any} */ (e);
    return {
      barrios: [], centros: {}, sinPermiso: err?.status === 403,
      error: err?.status === 403 ? mensajeDeError(err) : 'No se pudieron leer los barrios. Recarga la página.'
    };
  }
}

/**
 * La lista de la pantalla: cada localidad real, más los barrios guardados que
 * no estén entre ellas, sin repetir. Los de más clientes primero.
 *
 * @param {any[]} localidades  del motor: `{ localidad, n_clientes }`
 * @param {any[]} guardados    de Django: `{ barrio, ubicacion, contorno }`
 * @param {Record<string, {lat: number, lng: number}>} centros
 */
export function listaDeBarrios(localidades, guardados, centros) {
  /** @type {Map<string, any>} */
  const por = new Map();
  for (const l of localidades ?? []) {
    const barrio = normalizarBarrio(l?.localidad);
    if (!barrio) continue;
    const ya = por.get(barrio);
    if (ya) ya.n_clientes += l?.n_clientes ?? 0;
    else por.set(barrio, { barrio, n_clientes: l?.n_clientes ?? 0, ubicacion: null, contorno: [], centro: null });
  }
  for (const g of guardados ?? []) {
    const barrio = normalizarBarrio(g?.barrio);
    if (!barrio) continue;
    const b = por.get(barrio) ?? { barrio, n_clientes: 0, ubicacion: null, contorno: [], centro: null };
    b.ubicacion = g.ubicacion ?? null;
    b.contorno = g.contorno ?? [];
    por.set(barrio, b);
  }
  for (const b of por.values()) b.centro = centros?.[b.barrio] ?? null;
  return [...por.values()].sort((a, b) => b.n_clientes - a.n_clientes || a.barrio.localeCompare(b.barrio));
}
