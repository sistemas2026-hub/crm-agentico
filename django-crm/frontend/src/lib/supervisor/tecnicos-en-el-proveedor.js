/**
 * El técnico en la ficha del proveedor (28/11/2026): lo que se muestra en la
 * tabla de Programación y lo que se guarda de ella. Puro, sin red ni entorno:
 * la lectura del motor está en $lib/server/v2/personal-del-proveedor.js.
 *
 * El usuario, viendo la ficha de un cliente en WispHub: «esta parte que
 * registre el técnico, ¿se puede poner?». La oficina elige UNA VEZ qué usuario
 * del proveedor es cada técnico de campo; al completar la ficha del cliente
 * activado va el del técnico de la instalación.
 */

/**
 * @typedef {{ id: string, nombre: string }} Usuario
 * @typedef {{ disponible: boolean, error: string, personal: Usuario[] }} Personal
 * @typedef {{ profile: string, nombre: string }} TecnicoDeCampo
 * @typedef {{ profile: string, id: string, nombre: string }} Guardado
 * @typedef {{ profile: string, nombre: string, id: string, guardadoComo: string,
 *             sugerido: string, yaNoEsta: boolean, deBaja: boolean }} Fila
 */

/**
 * Para COMPARAR nombres: sin tildes, sin mayúsculas, un espacio entre palabras.
 * @param {unknown} t
 */
export function llano(t) {
  return String(t ?? '')
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .join(' ');
}

/**
 * El usuario del proveedor que parece ser este técnico, o '' si no hay uno
 * solo claro. Primero el nombre igual; si no, el que tiene todas las palabras
 * del otro (con al menos dos: «Mario» suelto no alcanza). Es una SUGERENCIA:
 * la pantalla la marca, no la elige.
 * @param {string} nombre @param {Usuario[]} personal
 */
export function sugerirUsuario(nombre, personal) {
  const n = llano(nombre);
  if (!n) return '';
  const iguales = personal.filter((u) => llano(u.nombre) === n);
  if (iguales.length === 1) return iguales[0].id;
  if (iguales.length > 1) return '';
  const palabras = n.split(' ');
  const contiene = (/** @type {string[]} */ a, /** @type {string[]} */ b) =>
    a.length >= 2 && a.every((x) => b.includes(x));
  const parecidos = personal.filter((u) => {
    const otras = llano(u.nombre).split(' ');
    return contiene(palabras, otras) || contiene(otras, palabras);
  });
  return parecidos.length === 1 ? parecidos[0].id : '';
}

/**
 * Las filas de la tabla: un técnico de campo por fila, con lo guardado y lo
 * sugerido. Un técnico guardado que ya no está en campo sigue en la tabla
 * (dado de baja): si no se mostrara, el próximo guardado lo borraría.
 * @param {TecnicoDeCampo[]} tecnicos @param {Guardado[]} guardados @param {Usuario[]} personal
 * @returns {Fila[]}
 */
export function filasDeTecnicos(tecnicos, guardados, personal) {
  const porCuenta = new Map((guardados ?? []).map((g) => [String(g.profile), g]));
  const ids = new Set((personal ?? []).map((u) => String(u.id)));
  /** @param {string} profile @param {string} nombre @param {boolean} deBaja @returns {Fila} */
  const fila = (profile, nombre, deBaja) => {
    const g = porCuenta.get(profile);
    const id = String(g?.id ?? '');
    return {
      profile, nombre, id, guardadoComo: String(g?.nombre ?? ''),
      sugerido: sugerirUsuario(nombre, personal ?? []),
      yaNoEsta: !!id && !ids.has(id),
      deBaja
    };
  };
  const filas = (tecnicos ?? []).map((t) => fila(String(t.profile), String(t.nombre ?? ''), false));
  const mostrados = new Set(filas.map((f) => f.profile));
  for (const g of guardados ?? []) {
    if (!mostrados.has(String(g.profile))) filas.push(fila(String(g.profile), 'Técnico que ya no está en campo', true));
  }
  return filas;
}

/**
 * Cuántas filas tienen usuario elegido.
 * @param {Fila[]} filas
 */
export const elegidos = (filas) => filas.filter((f) => f.id).length;

/**
 * Lo que viaja al backend, o `undefined` si la tabla no estaba en pantalla:
 * sin ella (el motor no contestó), no se toca lo guardado. El nombre de cada
 * usuario sale de la lista que la pantalla tenía, para mostrarlo después.
 * @param {FormData} f
 * @returns {Guardado[] | undefined}
 */
export function tecnicosDelFormulario(f) {
  if (f.get('tecnicos_en_el_formulario') !== '1') return undefined;
  /** @type {Record<string, string>} */
  let nombres = {};
  try {
    const crudo = JSON.parse(String(f.get('personal_nombres') ?? '{}'));
    if (crudo && typeof crudo === 'object' && !Array.isArray(crudo)) nombres = crudo;
  } catch {
    nombres = {};
  }
  /** @type {Guardado[]} */
  const filas = [];
  for (const k of new Set(f.keys())) {
    const m = /^tecnico_profile_(\d+)$/.exec(k);
    if (!m) continue;
    const id = String(f.get(`tecnico_usuario_${m[1]}`) ?? '').trim();
    filas.push({ profile: String(f.get(k) ?? '').trim(), id, nombre: id ? String(nombres[id] ?? '') : '' });
  }
  return filas;
}
