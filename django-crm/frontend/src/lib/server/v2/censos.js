/**
 * EL CENSO DE UNA CAJA LLENA, PARA LA OFICINA (02/12/2026). Ver
 * campo/censo_de_caja.py.
 *
 * Todo va contra Django: la empresa sale de la org de quien entra, no de una
 * variable del frontend (CLAUDE.md §13, D5).
 *
 * Leer NUNCA inventa un vacío: si la API falla, `error` lo dice. «Nada por
 * limpiar» porque no se pudo leer escondería un puerto ocupado dos veces.
 */
import { apiRequest } from '$lib/api-helpers.js';
import { mensajeDeError } from '$lib/server/v2/mensaje-de-error.js';

/** @param {any} cookies */
export async function leerCensos(cookies) {
  const [censos, config] = await Promise.allSettled([
    apiRequest('/campo/censos-de-caja/', {}, cookies),
    apiRequest('/campo/censos-de-caja/configuracion/', {}, cookies)
  ]);
  const fallo = (/** @type {any} */ r, /** @type {string} */ que) =>
    r.status === 'rejected' ? mensajeDeError(r.reason, que) : '';
  const c = censos.status === 'fulfilled' ? censos.value : null;
  const k = config.status === 'fulfilled' ? config.value : null;
  return {
    censos: c?.censos ?? [],
    porLimpiar: c?.por_limpiar ?? [],
    error: fallo(censos, 'No se pudieron leer los censos.'),
    sinPermiso: censos.status === 'rejected' && /** @type {any} */ (censos.reason)?.status === 403,
    configuracion: k
      ? {
          estados_que_liberan: k.estados_que_liberan ?? [],
          cajas_sin_dato: k.cajas_sin_dato ?? [],
          //  El PON y la dirección (03/12/2026). Faltaban acá y la pantalla
          //  mostraba vacío lo que el motor tenía: «Guardar» mandaba ese vacío
          //  y apagaba el PON. Lo que el formulario escribe, la lectura lo trae.
          estados_con_onu: k.estados_con_onu ?? [],
          umbral_de_direccion: k.umbral_de_direccion ?? null,
          tiene_el_pon: Boolean(k.tiene_el_pon),
          tiene_la_busqueda: Boolean(k.tiene_la_busqueda),
          disponible: Boolean(k.disponible)
        }
      : null,
    errorDeConfiguracion: fallo(config, 'No se pudo leer qué estados liberan un puerto.')
  };
}

/**
 * Una lista escrita en un cuadro de texto, una por renglón o separada por
 * comas, sin vacíos. «Cancelado, Retirado» → ['Cancelado', 'Retirado'].
 * @param {unknown} texto
 */
export function listaDe(texto) {
  return String(texto ?? '')
    .split(/[\n,]/)
    .map((x) => x.trim())
    .filter(Boolean);
}

/**
 * @param {any} cookies
 * @param {{ estados_que_liberan: string[], cajas_sin_dato: string[] }} valores
 */
export async function guardarConfiguracionDelCenso(cookies, valores) {
  return apiRequest('/campo/censos-de-caja/configuracion/', { method: 'PUT', body: valores }, cookies);
}

/** @param {any} cookies @param {string} lineaId */
export async function marcarLimpiada(cookies, lineaId) {
  return apiRequest(`/campo/censos-de-caja/lineas/${encodeURIComponent(lineaId)}/limpiada/`,
    { method: 'POST', body: {} }, cookies);
}
