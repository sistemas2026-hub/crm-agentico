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
 * Cuántos metros caen en cada tramo (cada uno rige desde su «desde» hasta el
 * del siguiente). La misma cuenta que `metros_por_tramo` en el servidor.
 * @param {{desde: number, precio: number}[]} tramos ordenados
 * @param {number} metros
 */
export function metrosPorTramo(tramos, metros) {
  return tramos.map((t, i) => {
    const hasta = i + 1 < tramos.length ? tramos[i + 1].desde : Infinity;
    return { ...t, metros: Math.max(0, Math.min(metros, hasta) - t.desde) };
  });
}

/**
 * El ejemplo que ve quien edita. '' si algo no se entiende (el servidor dirá qué).
 * @param {{incluidos: string, precio_punto: string, maximo: string, cable: string,
 *          tramos: {desde: string, precio: string}[]}} tv
 */
export function ejemploDeCobroTv(tv) {
  const precioPunto = numeroDePlata(tv.precio_punto);
  const incluidos = Number(tv.incluidos);
  const filas = (tv.cable ? tv.tramos ?? [] : []).filter((t) => `${t.desde}`.trim() || `${t.precio}`.trim());
  const tramos = filas.map((t) => ({ desde: numeroDePlata(t.desde), precio: numeroDePlata(t.precio) }))
    .sort((a, b) => a.desde - b.desde);
  if (![precioPunto, incluidos, ...tramos.flatMap((t) => [t.desde, t.precio])].every(Number.isFinite)) return '';
  const cobraMetros = tramos.some((t) => t.precio > 0);
  if (!precioPunto && !cobraMetros) return 'Sin precios: no se cobra nada adicional.';
  const maximo = Number(tv.maximo) > 0 ? Number(tv.maximo) : 5;
  const puntos = Math.min(maximo, incluidos + 2);
  //  Unos metros que pasen por TODOS los tramos: 10 más allá del último.
  const metros = cobraMetros ? tramos[tramos.length - 1].desde + 10 : 0;
  const extraPuntos = Math.max(0, puntos - incluidos);
  const partes = [];
  let total = extraPuntos * precioPunto;
  if (precioPunto) partes.push(`${extraPuntos} punto${extraPuntos === 1 ? '' : 's'} adicional${extraPuntos === 1 ? '' : 'es'} × ${pesos(precioPunto)}`);
  if (cobraMetros) {
    for (const t of metrosPorTramo(tramos, metros)) {
      if (!t.metros || !t.precio) continue;
      partes.push(`${t.metros} m × ${pesos(t.precio)}`);
      total += t.metros * t.precio;
    }
  }
  const que = `${puntos} punto${puntos === 1 ? '' : 's'}${metros ? ` y ${metros} m de cable` : ''}`;
  return `Ejemplo: ${que} → ${partes.join(' + ')} = ${pesos(total)}`;
}
