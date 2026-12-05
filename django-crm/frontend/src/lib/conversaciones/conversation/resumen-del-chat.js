/**
 * El resumen de la conversación: cuándo se preparó, quién, y qué dice el
 * botón (01/12/2026).
 *
 * El usuario, con una conversación de agosto en la pantalla: «este no me
 * parece un resumen que sea entendido». Y después, sobre el botón que lo
 * hace: «que se guarde registro de cuándo fue la última que se preparó
 * resumen». Lo que esa hora contesta es si el resumen es de antes o de
 * después de los últimos mensajes del cliente — que es lo que decide si hay
 * que actualizarlo.
 *
 * El motor guarda la hora (`resumen_en`), quién (`resumen_por`, solo si fue
 * una persona) y de dónde salió (`resumen_origen`). Acá solo se dice. Lo que
 * no consta no se inventa: un resumen anterior al 01/12/2026 no tiene hora, y
 * se dice que no la tiene.
 */
import { haceCuanto } from '$lib/v2/supervisor-noc-detalle.js';

/**
 * Quién y cuándo, en una frase. Vacío si no hay resumen.
 *
 * @param {{ resumen_en?: string | null, resumen_por?: string | null,
 *           resumen_origen?: string | null } | null | undefined} sello
 * @param {boolean} hayResumen
 * @param {number} [ahora]  para poder probarlo sin depender del reloj
 */
export function quienYCuando(sello, hayResumen, ahora = Date.now()) {
  if (!hayResumen) return '';
  const en = sello?.resumen_en ?? null;
  if (!en || Number.isNaN(new Date(en).getTime())) {
    return 'Sin registro de cuándo se preparó.';
  }
  //  «hace 0 min» recién preparado se lee como un error.
  const hace = ahora - new Date(en).getTime() < 60_000 ? 'recién' : haceCuanto(en, ahora);
  switch (sello?.resumen_origen) {
    case 'persona': {
      //  Sin nombre no se atribuye a nadie en particular (misma regla que
      //  la pestaña Actividad: lo que no consta, no se completa).
      const por = (sello?.resumen_por ?? '').trim();
      return `Preparado ${hace}${por ? ` por ${por}` : ' por alguien del equipo'}.`;
    }
    case 'escalada':
      return `Lo escribió la IA al pasar el caso, ${hace}.`;
    case 'inactividad':
      return `Lo escribió la IA al cerrar la conversación, ${hace}.`;
    default:
      return `Preparado ${hace}.`;
  }
}

/**
 * Si el cliente escribió DESPUÉS de que se preparó el resumen. Es lo que
 * vuelve útil la hora: un resumen de las 10 con un mensaje de las 11 ya no
 * cuenta todo. Sin hora del resumen no se puede saber, y se dice que no.
 *
 * @param {string | null | undefined} resumenEn
 * @param {string | null | undefined} ultimoMensajeCliente
 */
export function hayMensajesDespues(resumenEn, ultimoMensajeCliente) {
  if (!resumenEn || !ultimoMensajeCliente) return false;
  const r = new Date(resumenEn).getTime();
  const m = new Date(ultimoMensajeCliente).getTime();
  if (Number.isNaN(r) || Number.isNaN(m)) return false;
  return m > r;
}

/**
 * Qué dice el botón. Uno solo para las dos cosas: hacerlo cuando no hay, y
 * rehacerlo con todo el chat cuando ya hay uno.
 *
 * @param {boolean} hayResumen
 * @param {boolean} preparando
 */
export function textoDelBoton(hayResumen, preparando) {
  if (preparando) return 'Preparando el resumen…';
  return hayResumen ? 'Actualizar el resumen' : 'Hacer el resumen';
}
