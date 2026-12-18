/**
 * El resumen de la conversación: cuándo, quién, y el botón (01/12/2026).
 *
 * El usuario: «que se guarde registro de cuándo fue la última que se preparó
 * resumen». Se afirma sobre lo que SALE dibujado, no sobre que la función
 * exista: la hora, quién, el aviso de que el cliente escribió después, el
 * texto del botón en los dos casos, y que lo que no consta no se inventa.
 */
import { describe, it, expect } from 'vitest';
import { render } from 'svelte/server';
import EscalationSummary from './EscalationSummary.svelte';
import { hayMensajesDespues, quienYCuando, textoDelBoton } from './resumen-del-chat.js';
import { resumenRecogido } from '$lib/conversaciones/barra-lateral.svelte.js';

const AHORA = new Date('2026-12-01T18:00:00Z').getTime();
const HACE_2H = '2026-12-01T16:00:00Z';

describe('quién y cuándo', () => {
  it('una persona, con su nombre y hace cuánto', () => {
    expect(quienYCuando({ resumen_en: HACE_2H, resumen_por: 'Ana', resumen_origen: 'persona' },
      true, AHORA)).toBe('Preparado hace 2 h por Ana.');
  });

  it('una persona sin nombre no se atribuye a nadie en particular', () => {
    expect(quienYCuando({ resumen_en: HACE_2H, resumen_por: '', resumen_origen: 'persona' },
      true, AHORA)).toBe('Preparado hace 2 h por alguien del equipo.');
  });

  it('la IA dice cuándo lo escribió: al pasar el caso o al cerrar', () => {
    expect(quienYCuando({ resumen_en: HACE_2H, resumen_origen: 'escalada' }, true, AHORA))
      .toBe('Lo escribió la IA al pasar el caso, hace 2 h.');
    expect(quienYCuando({ resumen_en: HACE_2H, resumen_origen: 'inactividad' }, true, AHORA))
      .toBe('Lo escribió la IA al cerrar la conversación, hace 2 h.');
  });

  it('un resumen sin hora dice que no la tiene: no se inventa una', () => {
    expect(quienYCuando({ resumen_en: null }, true, AHORA))
      .toBe('Sin registro de cuándo se preparó.');
    expect(quienYCuando(null, true, AHORA)).toBe('Sin registro de cuándo se preparó.');
  });

  it('recién preparado dice «recién», no «hace 0 min»', () => {
    expect(quienYCuando({ resumen_en: new Date(AHORA - 20_000).toISOString(),
      resumen_por: 'Ana', resumen_origen: 'persona' }, true, AHORA))
      .toBe('Preparado recién por Ana.');
  });

  it('sin resumen no hay nada que fechar', () => {
    expect(quienYCuando({ resumen_en: HACE_2H, resumen_origen: 'persona' }, false, AHORA)).toBe('');
  });
});

describe('si el cliente escribió después', () => {
  it('un mensaje posterior al resumen lo deja desactualizado', () => {
    expect(hayMensajesDespues(HACE_2H, '2026-12-01T17:00:00Z')).toBe(true);
  });

  it('uno anterior, o sin hora de alguno de los dos, no', () => {
    expect(hayMensajesDespues(HACE_2H, '2026-12-01T15:00:00Z')).toBe(false);
    expect(hayMensajesDespues(null, '2026-12-01T17:00:00Z')).toBe(false);
    expect(hayMensajesDespues(HACE_2H, null)).toBe(false);
  });
});

describe('el botón', () => {
  it('uno solo para las dos cosas', () => {
    expect(textoDelBoton(false, false)).toBe('Hacer el resumen');
    expect(textoDelBoton(true, false)).toBe('Actualizar el resumen');
    expect(textoDelBoton(true, true)).toBe('Preparando el resumen…');
  });
});

describe('la franja, dibujada', () => {
  const cita = [{ rotulo: 'Primer mensaje del cliente', orden: 0, texto: 'Hola', cita: true, vacio: '' }];
  const conResumen = [{ rotulo: 'Resumen', orden: 0, texto: 'La persona reporta lentitud.', vacio: '' }];
  const dibuja = (/** @type {any} */ props) =>
    render(EscalationSummary, { props: { hizoLaIA: [], ...props } }).body;

  it('sin resumen: dice que no tiene, y el botón es «Hacer el resumen»', () => {
    const html = dibuja({ resumenEscalada: cita, conversacionId: 'c1' });
    expect(html).toMatch(/Esta conversación no tiene resumen/);
    expect(html).toMatch(/Hacer el resumen/);
    expect(html).not.toMatch(/Actualizar el resumen/);
  });

  it('con resumen: quién y cuándo, y el botón es «Actualizar el resumen»', () => {
    const html = dibuja({
      resumenEscalada: conResumen, conversacionId: 'c1',
      sello: { resumen_en: new Date(Date.now() - 2 * 3600e3).toISOString(),
               resumen_por: 'Ana', resumen_origen: 'persona' }
    });
    expect(html).toMatch(/Preparado hace 2 h por Ana/);
    expect(html).toMatch(/Actualizar el resumen/);
  });

  it('con mensajes del cliente después del resumen, lo avisa', () => {
    const en = new Date(Date.now() - 2 * 3600e3).toISOString();
    const despues = new Date(Date.now() - 3600e3).toISOString();
    const html = dibuja({
      resumenEscalada: conResumen, conversacionId: 'c1',
      sello: { resumen_en: en, resumen_origen: 'escalada' }, ultimoMensajeCliente: despues
    });
    expect(html).toMatch(/El cliente escribió después/);
  });

  it('con la franja recogida el botón se sigue viendo', () => {
    resumenRecogido.alternar();
    try {
      const html = dibuja({ resumenEscalada: cita, conversacionId: 'c1' });
      expect(html).toMatch(/brief-recogido/);
      expect(html).toMatch(/Hacer el resumen/);
      //  Y fuera de la lista: un <div> suelto dentro de <dl> no es HTML válido.
      expect(html.indexOf('Hacer el resumen')).toBeGreaterThan(html.indexOf('</dl>'));
    } finally {
      resumenRecogido.alternar();
    }
  });

  it('sin id de conversación no hay botón: la franja sigue sirviendo para leer', () => {
    const html = dibuja({ resumenEscalada: conResumen });
    expect(html).not.toMatch(/Actualizar el resumen|Hacer el resumen/);
  });

  it('«Le prometimos» largo sale cortado con «ver más»; uno corto, entero', () => {
    const largo = 'Tenés razón en que con corte el 20 no tendría por qué estar afectado. '.repeat(4);
    const html = dibuja({ resumenEscalada: [...conResumen,
      { rotulo: 'Le prometimos', orden: 2, texto: largo, recortar: true, vacio: '' }] });
    expect(html).toMatch(/brief-cortado/);
    expect(html).toMatch(/ver más/);
    const corto = dibuja({ resumenEscalada: [...conResumen,
      { rotulo: 'Le prometimos', orden: 2, texto: 'Te derivo.', recortar: true, vacio: '' }] });
    expect(corto).not.toMatch(/ver más/);
  });

  it('la franja ya no lista lo que hizo la IA: eso está en Proceso', () => {
    const hizo = [{ estado: 'ok', texto: 'registrar pedido wifi', detalle: '' }];
    for (const resumenEscalada of [conResumen, cita]) {
      const html = dibuja({ resumenEscalada, hizoLaIA: hizo, conversacionId: 'c1' });
      expect(html).not.toMatch(/Qué hizo la IA/);
      expect(html).not.toMatch(/registrar pedido wifi/);
    }
  });

  it('la cita del primer mensaje NO cuenta como resumen, aunque esté en el renglón de arriba', () => {
    //  Lo que se desplegó roto el 01/12/2026: la conversación de prueba sin
    //  resumen decía «Actualizar el resumen» y «Sin registro de cuándo».
    const html = dibuja({ resumenEscalada: cita, conversacionId: 'c1',
                          sello: { resumen_en: null, resumen_por: null, resumen_origen: null } });
    expect(html).toMatch(/Hacer el resumen/);
    expect(html).not.toMatch(/Sin registro de cuándo/);
  });
});
