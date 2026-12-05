/**
 * EL DINERO POR DÍA (02/12/2026). El usuario: «debe ser separado por día y
 * debe quedar guardado el registro de días anteriores». El servidor ya manda
 * las fechas en el día de la empresa (AAAA-MM-DD); acá solo se nombran.
 */

const NOMBRE = new Intl.DateTimeFormat('es-CO', {
  timeZone: 'UTC', weekday: 'long', day: 'numeric', month: 'long'
});

/**
 * «lunes, 1 de diciembre». La fecha ya es el día de la empresa: se nombra en
 * UTC a mediodía para que ningún reloj la corra al día de al lado.
 * @param {string | null | undefined} fecha AAAA-MM-DD
 */
export function nombreDelDia(fecha) {
  if (!fecha || !/^\d{4}-\d{2}-\d{2}$/.test(fecha)) return 'Sin fecha';
  const texto = NOMBRE.format(new Date(`${fecha}T12:00:00Z`));
  return texto.charAt(0).toUpperCase() + texto.slice(1);
}

/**
 * Lo que se le puede recibir a un técnico de ESE día: solo lo que debe, con
 * la cifra que se ve (el servidor rechaza si cambió).
 * @param {{ ordenes: { orden_id: string, pendiente: number }[] }} dia
 */
export function paraRecibir(dia) {
  return (dia?.ordenes ?? [])
    .filter((o) => o.pendiente > 0)
    .map((o) => ({ orden_id: o.orden_id, monto: o.pendiente }));
}
