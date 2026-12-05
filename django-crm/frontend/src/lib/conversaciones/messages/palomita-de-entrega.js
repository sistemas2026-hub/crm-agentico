/**
 * ============================================================================
 *  QUÉ PALOMITA LE CORRESPONDE A UN ESTADO DE ENTREGA  --  20/11/2026
 * ============================================================================
 * `MessageThread.svelte` decidía esto con tres ramas dentro de la plantilla:
 *
 *     {#if estado === 'pendiente'}   <Clock/>
 *     {:else if estado === 'enviado'} <Check/>
 *     {:else}                         <CheckCheck/>
 *
 * El `{:else}` es el defecto. `desconocido` —que el motor SÍ escribe, en
 * `db.py::registrar_entrega` cuando el resultado es «incierto»— caía ahí y se
 * dibujaba con el DOBLE TILDE, el mismo de `entregado` y `leido`. Y como
 * `ENTREGA_TEXTO` tampoco lo tenía, el tooltip mostraba la cadena cruda
 * «desconocido».
 *
 * O sea: un mensaje que pudo no haberle llegado nunca al cliente se le
 * mostraba al operador como entregado.
 *
 * ESO ES PEOR QUE DECIR «FALLÓ»
 * -----------------------------
 * CLAUDE.md §12 congela `aceptado ≠ entregado ≠ leído` y `unknown ≠ failed`,
 * y el motor lo respeta: `db.py` elige `desconocido` a propósito y su
 * comentario explica por qué no pone `fallido` —ofrecería reintentar, y el
 * cliente recibiría el mensaje dos veces—. Toda esa precisión llegaba hasta
 * la base y se perdía en el último metro, en un `{:else}` de la plantilla.
 *
 * Un «falló» mal puesto hace que alguien revise de más. Un «entregado» mal
 * puesto hace que nadie revise, que es el error que no se descubre. Es la
 * misma regla que gobierna `supervisor/estado-de-la-foto.js` —«silencio no es
 * aprobación»— aplicada a la entrega: sin acuse no se dibuja el acuse.
 *
 * POR QUÉ ES UN MÓDULO Y NO TRES RAMAS MÁS
 * ----------------------------------------
 * Para que la regla se pueda medir sin renderizar nada, y sobre todo para que
 * el defecto no vuelva: acá el estado que NO está en la tabla devuelve la
 * interrogación, nunca el doble tilde. El próximo estado que alguien agregue
 * en el motor va a aparecer como «no sé» —que es la verdad— en vez de colarse
 * como entregado. El defecto original existió porque el defecto por omisión
 * era la afirmación más fuerte; ahora es la más débil.
 */

import { ENTREGA_TEXTO } from '../formato.js';

/**
 * Los únicos dos estados en los que la pantalla puede AFIRMAR que el mensaje
 * llegó. Cualquier cosa fuera de acá no dibuja el doble tilde, y eso se
 * afirma en la prueba: es la guarda que cierra el `{:else}`.
 */
export const AFIRMAN_ENTREGA = ['entregado', 'leido'];

/**
 * Estados que no llevan palomita porque el mensaje no se envió. La plantilla
 * ya los excluía antes de llegar acá; queda escrito para que la tabla sea
 * completa y no haya un cuarto lugar donde buscar.
 */
export const SIN_PALOMITA = ['descartado', 'fallido'];

/** @type {Record<string, 'reloj' | 'un-tilde' | 'dos-tildes'>} */
const ICONO = {
  pendiente: 'reloj',
  enviado: 'un-tilde',
  entregado: 'dos-tildes',
  leido: 'dos-tildes'
};

/**
 * @typedef {object} Palomita
 * @property {'reloj' | 'un-tilde' | 'dos-tildes' | 'interrogacion'} icono
 * @property {string} texto             Lo que se lee en el tooltip y el aria-label.
 * @property {boolean} afirmaEntrega    `true` solo si la pantalla puede decir que llegó.
 */

/**
 * @param {string | null | undefined} estado  `messages.estado_entrega`.
 * @returns {Palomita | null}  `null` cuando no corresponde dibujar nada.
 */
export function palomitaDe(estado) {
  if (!estado || SIN_PALOMITA.includes(estado)) return null;

  const icono = ICONO[estado];
  if (!icono) {
    //  UN ESTADO QUE ESTA TABLA NO CONOCE NO SE DIBUJA COMO ENTREGADO.
    //  Si el motor empieza a escribir un estado nuevo, el operador lo ve como
    //  una pregunta y el texto le dice cuál es, en vez de verlo como un acuse
    //  que nadie recibió.
    return {
      icono: 'interrogacion',
      texto: ENTREGA_TEXTO[estado] ?? `Sin reconocer: ${estado}`,
      afirmaEntrega: false
    };
  }

  return {
    icono,
    texto: ENTREGA_TEXTO[estado] ?? estado,
    afirmaEntrega: AFIRMAN_ENTREGA.includes(estado)
  };
}
