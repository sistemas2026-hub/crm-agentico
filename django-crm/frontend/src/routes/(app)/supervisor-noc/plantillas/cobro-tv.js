/**
 * LO ADICIONAL DE TV, VISTO POR QUIEN CONFIGURA (01/12/2026).
 *
 * El usuario: «que calcule automatico los gastos adicionales como puntos de tv
 * y metraje extra de cable coaxial», y «tiene que quedar configurable desde la
 * plataforma». La cuenta de verdad la hacen la app (`puntos_de_tv.dart`) y el
 * servidor (`campo/puntos_de_tv.py::calcular`); acá solo se muestra un ejemplo
 * con la tarifa que se está escribiendo, para que un error de un cero se vea
 * ANTES de guardar y no en la casa del cliente.
 */

/**
 * Plata como se escribe acá: «20.000» es veinte mil (punto de miles), «1,5»
 * es uno y medio. Vacío es 0. Lo que no es un número positivo da NaN.
 * @param {unknown} texto
 */
export function numeroDePlata(texto) {
  let t = String(texto ?? '').trim().replace(/[$\s]/g, '');
  if (!t) return 0;
  if (/^\d{1,3}(\.\d{3})+$/.test(t)) t = t.replace(/\./g, '');
  t = t.replace(',', '.');
  const n = Number(t);
  return Number.isFinite(n) && n >= 0 ? n : NaN;
}

/** «$62.500», con punto de miles, sin depender del idioma del navegador. @param {number} n */
export function pesos(n) {
  const [entero, dec] = (Math.round(n * 100) / 100).toString().split('.');
  return `$${entero.replace(/\B(?=(\d{3})+(?!\d))/g, '.')}${dec ? `,${dec}` : ''}`;
}

/**
 * El ejemplo que ve quien edita. '' si algo no se entiende (el servidor dirá qué).
 * @param {{incluidos: string, precio_punto: string, metros_incluidos: string,
 *          precio_metro: string, maximo: string, cable: string}} tv
 */
export function ejemploDeCobroTv(tv) {
  const precioPunto = numeroDePlata(tv.precio_punto);
  const precioMetro = numeroDePlata(tv.precio_metro);
  const metrosIncluidos = numeroDePlata(tv.metros_incluidos);
  const incluidos = Number(tv.incluidos);
  if (![precioPunto, precioMetro, metrosIncluidos, incluidos].every(Number.isFinite)) return '';
  if (!precioPunto && !precioMetro) return 'Sin precios: no se cobra nada adicional.';
  const maximo = Number(tv.maximo) > 0 ? Number(tv.maximo) : 5;
  const puntos = Math.min(maximo, incluidos + 2);
  const metros = precioMetro && tv.cable ? metrosIncluidos + 15 : 0;
  const extraPuntos = Math.max(0, puntos - incluidos);
  const extraMetros = Math.max(0, metros - metrosIncluidos);
  const partes = [];
  if (precioPunto) partes.push(`${extraPuntos} punto${extraPuntos === 1 ? '' : 's'} adicional${extraPuntos === 1 ? '' : 'es'} × ${pesos(precioPunto)}`);
  if (precioMetro && tv.cable) partes.push(`${extraMetros} m adicionales × ${pesos(precioMetro)}`);
  const total = extraPuntos * precioPunto + extraMetros * precioMetro;
  const que = `${puntos} punto${puntos === 1 ? '' : 's'}${metros ? ` y ${metros} m de cable` : ''}`;
  return `Ejemplo: ${que} → ${partes.join(' + ')} = ${pesos(total)}`;
}
