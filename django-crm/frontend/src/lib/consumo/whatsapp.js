/**
 * WHATSAPP EN EL MES, PARA LA PANTALLA DE CONSUMO  --  01/12/2026.
 *
 * Desde el 1/10/2026 Meta cobra por mensaje también las respuestas dentro de
 * la ventana de 24 h, con un cupo gratis por número y por mes. El motor manda
 * tres bloques (GET /consumo/whatsapp): lo que Meta cuenta y cobra, lo que
 * salió desde Dexter y cuánto lleva cada tipo de caso. Acá se decide cómo se
 * lee cada uno; la pantalla solo dibuja.
 *
 * LO QUE COBRA LO DICE META. El medidor del cupo usa los mensajes de servicio
 * que Meta contó, no los que cuenta Dexter: el cupo, la entrada por anuncio y
 * la categoría los decide Meta. Sin dato de Meta no hay medidor: un «0 de
 * 1.000» con el canal apagado se leería como «no se usó nada».
 */

/** @type {Record<string, string>} */
export const CATEGORIA_ES = {
  SERVICE: 'Respuestas (servicio)',
  UTILITY: 'Avisos (utilidad)',
  MARKETING: 'Promociones (marketing)',
  MARKETING_LITE: 'Promociones (marketing liviano)',
  AUTHENTICATION: 'Códigos de acceso',
  AUTHENTICATION_INTERNATIONAL: 'Códigos de acceso (internacional)',
  REFERRAL_CONVERSION: 'Conversión de anuncios'
};

/** @type {Record<string, string>} */
export const TIPO_ES = {
  FREE_CUSTOMER_SERVICE: 'gratis',
  FREE_ENTRY_POINT: 'gratis (llegó por un anuncio)',
  REGULAR: 'cobrado'
};

/** @type {Record<string, string>} */
export const MOTIVO_ES = {
  canal_apagado:
    'WhatsApp todavía no está conectado. Cuando se encienda, acá se ve lo que Meta cuenta y cobra cada mes.',
  meta_no_contesta:
    'Meta no devolvió el uso del mes. Lo que mandó Dexter, abajo, se muestra igual.'
};

/**
 * El medidor del cupo gratis de respuestas, o null si no se puede afirmar.
 * @param {any} w  lo que devolvió /consumo/whatsapp
 * @returns {{ usados: number, cupo: number, pct: number, cobrados: number, pasado: boolean } | null}
 */
export function medidorDelCupo(w) {
  const meta = w?.meta;
  const cupo = Number(w?.cupo_servicio_gratis) || 0;
  if (!meta?.disponible || !cupo) return null;
  const gratis = Number(meta.servicio_gratis) || 0;
  const cobrados = Number(meta.servicio_cobrado) || 0;
  const usados = gratis + cobrados;
  return { usados, cupo, cobrados, pct: Math.min(1, usados / cupo), pasado: usados > cupo || cobrados > 0 };
}

/**
 * Las filas de Meta, con su nombre en castellano y las de más volumen primero.
 * @param {any} w
 */
export function filasDeMeta(w) {
  const filas = w?.meta?.disponible ? w.meta.filas ?? [] : [];
  return [...filas]
    .sort((a, b) => (b.volumen ?? 0) - (a.volumen ?? 0))
    .map((f) => ({
      ...f,
      categoria_es: CATEGORIA_ES[f.categoria] ?? f.categoria,
      tipo_es: TIPO_ES[f.tipo] ?? f.tipo
    }));
}

/**
 * «soporte_tecnico» -> «Soporte técnico». Solo para leer: la clave sigue siendo la del motor.
 * @param {string} clave
 */
export function nombreDelTipo(clave) {
  if (!clave || clave === 'sin_tipo') return 'Sin clasificar';
  const t = String(clave).replace(/_/g, ' ').replace('tecnico', 'técnico').replace('facturacion', 'facturación');
  return t.charAt(0).toUpperCase() + t.slice(1);
}
