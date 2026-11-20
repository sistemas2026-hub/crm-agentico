import { describe, it, expect } from 'vitest';
import { render } from 'svelte/server';

import MessageThread from './MessageThread.svelte';

/**
 * ============================================================================
 *  QUE LA PANTALLA DE VERDAD LA DIBUJE  --  20/11/2026
 * ============================================================================
 * `palomita-de-entrega.test.js` mide la REGLA. Esto mide que la PLANTILLA la
 * use: son dos cosas distintas y la primera puede estar en verde con la
 * segunda desconectada --«PARSEA ≠ IMPORTA ≠ FUNCIONA», CLAUDE.md §6--. Sin
 * este archivo, borrar la llamada a `palomitaDe` de `MessageThread.svelte`
 * dejaría las 19 pruebas del módulo intactas y el defecto vivo.
 *
 * Se afirma comparando DOS renders entre sí, no contra el SVG que lucide
 * emite hoy: lo que importa es que un estado incierto no se dibuje igual que
 * uno entregado. Un `toContain('<path d="M18 6...')` se rompería con una
 * actualización de iconos sin que nada estuviera mal.
 */

const mensaje = (estado) => ({
  tipo: 'msg',
  inicioDeGrupo: true,
  m: {
    id: 'm1',
    rol: 'assistant',
    texto: 'Su servicio quedó activo.',
    creado_en: '2026-11-20T15:00:00Z',
    estado_entrega: estado
  }
});

const hilo = (estado) =>
  render(MessageThread, {
    props: {
      hilo: [mensaje(estado)],
      cantidadMensajes: 1,
      conversacionId: 'c1',
      rolActivo: 'soporte_tecnico'
    }
  }).body;

/**
 * EL ICONO SOLO, SIN LA CLASE NI LA ETIQUETA.
 *
 * La primera versión comparaba los renders ENTEROS, y eso no servía: el
 * `class="palomita palomita-{estado}"` y el `aria-label` ya difieren entre dos
 * estados cualesquiera, así que devolver el doble tilde para «desconocido»
 * --el defecto original-- dejaba los dos renders distintos igual y la
 * afirmación pasaba. Se aísla lo que de verdad se está midiendo.
 *
 * LOS COMENTARIOS HTML SE QUITAN, Y NO ES COSMETICA
 * -------------------------------------------------
 * Svelte 5 codifica en un comentario CUÁL rama del `{#if}` se tomó:
 * `<!--[-1-->` para el `{:else}`, `<!--[2-->` para la tercera rama. Sin
 * quitarlos, dos renders con el MISMO ícono salen distintos y un
 * `not.toBe` pasa por el marcador en vez de por el dibujo.
 *
 * Medido: con el defecto original restaurado --el `{:else}` devolviendo
 * CheckCheck-- «desconocido» y «entregado» emitían el mismo
 * `lucide-check-check` y la prueba igual pasaba, por `-1` contra `2`.
 */
const icono = (estado) => {
  const encontrado = hilo(estado).match(/<span class="palomita[\s\S]*?<\/span>/);
  if (!encontrado) return null;
  return encontrado[0]
    .replace(/<span[^>]*>/, '')
    .replace(/<!--[\s\S]*?-->/g, '')
    .trim();
};

describe('el hilo dibuja la entrega incierta distinta de la entregada', () => {
  it('el ÍCONO de «desconocido» no es el de «entregado»', () => {
    //  La afirmación que cierra el hueco: si la plantilla volviera al
    //  `{:else}`, los dos íconos serían el mismo doble tilde.
    expect(icono('desconocido')).not.toBe(icono('entregado'));
  });

  it('el ícono de «desconocido» no es el de «leido»', () => {
    expect(icono('desconocido')).not.toBe(icono('leido'));
  });

  it('el ícono de «desconocido» tampoco es el de «enviado» ni el de «pendiente»', () => {
    expect(icono('desconocido')).not.toBe(icono('enviado'));
    expect(icono('desconocido')).not.toBe(icono('pendiente'));
  });

  it('«entregado» y «leido» SÍ comparten el ícono: ahí la palabra es la única diferencia', () => {
    //  Control positivo. Sin él, un helper roto que devolviera algo distinto
    //  cada vez haría pasar todas las afirmaciones de arriba.
    expect(icono('entregado')).toBe(icono('leido'));
    expect(icono('entregado')).not.toBeNull();
  });

  it('el texto que lee una persona --o un lector de pantalla-- dice que no se sabe', () => {
    //  No se afirma la frase exacta: se afirma que NO es la cadena cruda del
    //  estado, que era lo que se mostraba.
    const salida = hilo('desconocido');
    expect(salida).toContain('aria-label="No sabemos si le llegó"');
    expect(salida).not.toContain('aria-label="desconocido"');
  });

  it('«entregado» y «leido» sí comparten el ícono, y se separan por la palabra', () => {
    //  Esto no es un detalle: el comentario de la plantilla lo tiene medido
    //  --un 8% de la gente no distingue esos tonos de azul-- y la palabra es
    //  la que hace la diferencia accesible.
    expect(hilo('entregado')).toContain('aria-label="Entregado"');
    expect(hilo('leido')).toContain('aria-label="Leído"');
  });

  it('lo descartado sigue sin palomita', () => {
    expect(hilo('descartado')).not.toContain('class="palomita');
  });
});
