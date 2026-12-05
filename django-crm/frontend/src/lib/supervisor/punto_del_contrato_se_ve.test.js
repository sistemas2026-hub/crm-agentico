/**
 * EL PUNTO DEL CONTRATO SE VE EN LA PANTALLA DEL SUPERVISOR  --  02/12/2026
 *
 * `revision_del_cierre._de_la_instalacion` (26/11/2026) agrega un punto
 * `contrato` cuando el tecnico firmo con un documento distinto al de la
 * solicitud (`datos.documento_cambiado`), y vale `None`: «revisa la cedula».
 * Tambien cubre `otro_titular`, que vale `True` porque esa persona acepto sus
 * datos al firmar, y «no hay contrato», que vale `False` y frena el cierre.
 *
 * ESE PUNTO NO TENIA PRUEBA DE QUE SE VEA. Que exista en la respuesta no es
 * que aparezca en la pantalla: son dos capas, y hasta hoy solo se medía la
 * primera. Los tres consumidores de `revision.puntos`
 * --`RevisionDelCierre.svelte`, `OrdenCerrada.svelte` y `motivosDeLaRevision`--
 * recorren la lista de forma generica y el icono sale de `marca[String(p.ok)]`,
 * que depende del ESTADO y no de la clave, asi que deberia salir solo.
 *
 * «DEBERIA» NO ES UNA MEDICION. Esto lo renderiza y lo mira. Es la regla de
 * CLAUDE.md §6: afirmar sobre el EFECTO, nunca sobre la presencia del
 * mecanismo.
 *
 * SE RENDERIZA CON `svelte/server`, no con @testing-library/svelte, que no
 * esta instalado. Se afirma sobre SUBCADENAS del HTML, nunca comparando dos
 * renders completos: el 02/12 se midio que Svelte codifica la rama tomada en
 * un comentario invisible (`<!--[2-->`), asi que dos renders con el mismo
 * contenido visible salen distintos y una comparacion byte a byte pasa en
 * verde con el defecto vivo.
 */
import { describe, expect, it } from 'vitest';
import { render } from 'svelte/server';

import OrdenCerrada from './OrdenCerrada.svelte';
import { motivosDeLaRevision } from './dia-publicado.js';

/** El punto tal como lo arma `_de_la_instalacion` cuando cambió la cédula. */
const DOCUMENTO_CAMBIADO = {
  clave: 'contrato',
  ok: null,
  texto: 'Contrato C-2026-009400 firmado, con un documento distinto al de la '
    + 'solicitud: revisa la cédula.',
};

/** Y cuando el contrato va a nombre de otra persona, que aceptó sus datos. */
const OTRO_TITULAR = {
  clave: 'contrato',
  ok: true,
  texto: 'Contrato C-2026-009400 firmado a nombre de otra persona, que aceptó '
    + 'sus datos al firmar.',
};

function dibujar(puntos) {
  return render(OrdenCerrada, {
    props: {
      orden: {
        numero: 9400,
        cliente_nombre: 'Laura Gómez',
        solucion: '',
        historial: [],
        revision: {
          veredicto: 'revisar',
          texto: 'Revisar antes de cerrar',
          puntos,
        },
      },
    },
  }).body;
}

describe('el punto del contrato en la pantalla del supervisor', () => {
  it('la cédula distinta aparece en la pantalla', () => {
    expect(dibujar([DOCUMENTO_CAMBIADO])).toContain('revisa la cédula');
  });

  it('se dibuja como PREGUNTA, no como tilde ni como cruz', () => {
    const html = dibujar([DOCUMENTO_CAMBIADO]);
    expect(html).toContain('oc-punto-null');
    expect(html).toContain('?');
    expect(html).not.toContain('oc-punto-true');
    expect(html).not.toContain('oc-punto-false');
  });

  it('no se come el punto cuando convive con los otros', () => {
    const html = dibujar([
      { clave: 'checklist', ok: true, texto: 'El checklist está completo' },
      { clave: 'onu', ok: true, texto: 'ONU activada en la red.' },
      DOCUMENTO_CAMBIADO,
    ]);
    expect(html).toContain('El checklist está completo');
    expect(html).toContain('revisa la cédula');
    expect(html).toContain('oc-punto-null');
  });

  it('otro titular se dibuja con tilde y no pide revisión', () => {
    const html = dibujar([OTRO_TITULAR]);
    expect(html).toContain('oc-punto-true');
    expect(html).toContain('a nombre de otra persona');
    expect(html).not.toContain('oc-punto-null');
  });

  /**
   * EL EFECTO QUE CONVIENE DEJAR ESCRITO.
   *
   * `motivosDeLaRevision` arma el porque prellenado de una devolucion con
   * todo punto que no este en `true`. La cedula distinta vale `null`, asi que
   * su texto entra ahi solo -- y esta escrito para el SUPERVISOR («revisa la
   * cedula»), no para el tecnico que recibiria la devolucion.
   *
   * No es un defecto: ese campo es un borrador que el supervisor edita antes
   * de mandarlo. Queda medido para que nadie lo descubra de nuevo leyendo una
   * devolucion con una frase que no le hablaba al tecnico.
   */
  it('el texto entra en el porque prellenado de una devolución', () => {
    expect(motivosDeLaRevision({ puntos: [DOCUMENTO_CAMBIADO] }))
      .toContain('revisa la cédula');
  });

  it('otro titular NO entra en el porque de una devolución', () => {
    expect(motivosDeLaRevision({ puntos: [OTRO_TITULAR] })).toBe('');
  });

  /**
   * Y el que SI puede decir que no: «No hay un contrato firmado» vale `False`,
   * se vuelve NO_CERRAR, y tiene que verse como cruz. Es la unica de las tres
   * ramas del contrato que frena, y distinguirla en pantalla es la diferencia
   * entre «miralo» y «no cierra».
   */
  it('sin contrato firmado se dibuja como cruz', () => {
    const html = dibujar([
      { clave: 'contrato', ok: false, texto: 'No hay un contrato firmado.' },
    ]);
    expect(html).toContain('oc-punto-false');
    expect(html).toContain('✖');
    expect(html).not.toContain('oc-punto-null');
  });
});
