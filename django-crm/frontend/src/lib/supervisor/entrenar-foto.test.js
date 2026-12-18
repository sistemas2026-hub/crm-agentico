import { describe, expect, it } from 'vitest';
import { render } from 'svelte/server';

import EntrenarFoto from './EntrenarFoto.svelte';
import {
  fotosDelExamen,
  fraseDeLaLeccion,
  loContradice,
  loQueDijo,
  queDijoLaLeccion,
  textoDeAciertos
} from './entrenar-foto.js';

/**
 * EL MODO ENTRENAMIENTO DE LAS FOTOS (05/12/2026). El usuario: «como hago en
 * modo entrenamiento para que sepa que una foto está bien». Y el mismo día:
 * «que no vuelva a repetir ese mismo error» — las lecciones y su examen.
 */

describe('lo que dijo Dexter y si se lo contradice', () => {
  it('dice lo que dijo el evaluador', () => {
    expect(loQueDijo(true)).toBe('Cuando la miró, Dexter dudó.');
    expect(loQueDijo(false)).toBe('Cuando la miró, a Dexter le pareció bien.');
    expect(loQueDijo(null)).toBe('Dexter no la miró.');
  });

  it('contradecirlo es decir «bien» cuando dudó, o «mal» cuando no', () => {
    expect(loContradice(true, 'bien')).toBe(true);
    expect(loContradice(false, 'mal')).toBe(true);
    expect(loContradice(true, 'mal')).toBe(false);
    expect(loContradice(false, 'bien')).toBe(false);
    expect(loContradice(null, 'bien')).toBe(null);
  });
});

describe('cuánto acierta', () => {
  it('sin correcciones no dice nada', () => {
    expect(textoDeAciertos(null, 'ONU instalada')).toBe('');
    expect(textoDeAciertos({ total: 0, aciertos: 0, falsas_alarmas: 0, se_le_pasaron: 0 }, 'X')).toBe('');
  });

  it('con correcciones, los aciertos y aparte lo que falló', () => {
    expect(textoDeAciertos({ total: 4, aciertos: 2, falsas_alarmas: 1, se_le_pasaron: 1 }, 'ONU instalada'))
      .toBe('Con «ONU instalada», Dexter acertó 2 de 4 (1 falsa alarma, 1 se le pasó).');
    expect(textoDeAciertos({ total: 3, aciertos: 3, falsas_alarmas: 0, se_le_pasaron: 0 }, 'Fachada'))
      .toBe('Con «Fachada», Dexter acertó 3 de 3.');
  });
});

describe('la lección, como la va a leer Dexter', () => {
  //  LOS MISMOS EJEMPLOS que `test_a4_como_se_le_dice` del backend
  //  (campo/tests/test_lecciones_de_foto.py): la frase que manda es la de
  //  allá, y esta es la que se muestra antes de probar.
  it.each([
    ['bien', 'Los cables sueltos son normales.', 'No es motivo para dudar: los cables sueltos son normales.'],
    ['mal', '  no se ven   las luces ', 'Hay que dudar si no se ven las luces.'],
    ['mal', 'ONU sin luces', 'Hay que dudar si ONU sin luces.'],
    ['mal', 'WiFi apagado.', 'Hay que dudar si WiFi apagado.'],
    ['bien', 'A veces el cable baja suelto', 'No es motivo para dudar: a veces el cable baja suelto.'],
    ['bien', 'No es motivo para dudar: los cables bajan sueltos', 'No es motivo para dudar: los cables bajan sueltos.'],
    ['mal', 'Hay que dudar si no hay luces.', 'Hay que dudar si no hay luces.'],
    ['bien', 'no es motivo para dudar.', ''],
    ['bien', ' . ', '']
  ])('%s · %s', (veredicto, texto, esperado) => {
    expect(fraseDeLaLeccion(/** @type {'bien' | 'mal'} */ (veredicto), texto)).toBe(esperado);
  });
});

describe('qué dijo la prueba de una lección', () => {
  const ESTA = { dudaria: false, acierta: true, confirmada: true, texto: '', motivo: '' };
  const EXAMEN = { total: 3, aciertos: 3, antes: 2, sin_mirar: 0, se_danaron: [], ya_fallaban: [], en_el_limite: [] };
  /** @param {any} cambios */
  const prueba = (cambios = {}) => /** @type {any} */ ({
    esta_foto: ESTA, examen: EXAMEN, se_puede_guardar: true, pase: 'firmado', ...cambios
  });

  it('si con la lección ESTA foto no cambia, no sirve', () => {
    const r = queDijoLaLeccion(prueba({ esta_foto: { ...ESTA, dudaria: true, acierta: false }, examen: null, pase: null }), 'bien');
    expect(r.ok).toBe(false);
    expect(r.texto).toContain('todavía duda de esta foto');
    expect(queDijoLaLeccion(prueba({ esta_foto: { ...ESTA, acierta: false }, examen: null, pase: null }), 'mal').texto)
      .toContain('todavía le parece bien');
  });

  it('tiene que convencerlo DOS veces: una sí y otra no, no es firme', () => {
    const r = queDijoLaLeccion(prueba({ esta_foto: { ...ESTA, confirmada: false }, se_puede_guardar: false, pase: null }), 'bien');
    expect(r.ok).toBe(false);
    expect(r.texto).toContain('no dijo lo mismo');
    //  Sin la segunda mirada no se sabe: ni sí ni no.
    const sin = queDijoLaLeccion(prueba({ esta_foto: { ...ESTA, confirmada: null }, se_puede_guardar: false, pase: null }), 'bien');
    expect(sin.ok).toBe(null);
    expect(sin.texto).toContain('no se pudo confirmar');
  });

  it('si pasó el examen dice cuántas acierta y cuántas acertaba', () => {
    const r = queDijoLaLeccion(prueba(), 'bien');
    expect(r.ok).toBe(true);
    expect(r.texto).toBe('Pasó el examen: Dexter ya no duda de esta foto y acierta 3 de 3 fotos del examen (antes acertaba 2). Puedes guardarla.');
    expect(r.detalle).toEqual([]);
    //  Las imágenes de catálogo «de guardia» se nombran: son parte del examen.
    expect(queDijoLaLeccion(prueba({ examen: { ...EXAMEN, de_guardia: 2 } }), 'bien').detalle)
      .toEqual(['El examen incluye 2 imágenes de catálogo: Dexter las sigue reconociendo.']);
    expect(queDijoLaLeccion(prueba({ examen: { ...EXAMEN, de_guardia: 1 } }), 'bien').detalle)
      .toEqual(['El examen incluye 1 imagen de catálogo: Dexter la sigue reconociendo.']);
  });

  it('si deja de reconocer una imagen de catálogo o una foto de otra cosa, lo dice con ese nombre', () => {
    const r = queDijoLaLeccion(prueba({
      examen: { ...EXAMEN, aciertos: 1, de_guardia: 1, se_danaron: [
        { evidencia_id: 'x', orden: 908, esperado: 'catalogo' },
        { evidencia_id: 'y', orden: 911, esperado: 'otra_cosa' }] },
      se_puede_guardar: false, pase: null
    }), 'bien');
    expect(r.ok).toBe(false);
    expect(r.texto).toContain('se equivoca en 2 fotos que antes acertaba');
    expect(r.detalle[0]).toBe(
      'Las que dañó: OT #908 (es una imagen de internet o de catálogo, y con esta lección Dexter deja de reconocerla); '
      + 'OT #911 (no es la foto que se pidió, y con esta lección Dexter deja de decirlo).');
    expect(r.detalle.join(' ')).not.toContain('las sigue reconociendo');
  });

  it('si DAÑA una foto que acertaba, no se puede guardar y la nombra', () => {
    const r = queDijoLaLeccion(prueba({
      examen: { ...EXAMEN, aciertos: 2, se_danaron: [{ evidencia_id: 'x', orden: 903, esperado: 'mal' }] },
      se_puede_guardar: false, pase: null
    }), 'bien');
    expect(r.ok).toBe(false);
    expect(r.texto).toContain('se equivoca en 1 foto que antes acertaba');
    expect(r.detalle[0]).toBe('Las que dañó: OT #903 (dijiste que estaba mal, y ahora a Dexter le parece bien).');
  });

  it('lo que no se pudo mirar no es un sí: pide volver a probar', () => {
    const r = queDijoLaLeccion(prueba({ examen: { ...EXAMEN, sin_mirar: 2 }, se_puede_guardar: false, pase: null }), 'bien');
    expect(r.ok).toBe(null);
    expect(r.texto).toBe('Dexter no pudo mirar 2 fotos del examen. Vuelve a probar.');
    //  Y dice cuáles, cuando el servidor las nombra.
    const cuales = queDijoLaLeccion(prueba({
      examen: { ...EXAMEN, sin_mirar: 1, no_miradas: [{ evidencia_id: 'z', orden: 904, esperado: 'bien' }] },
      se_puede_guardar: false, pase: null
    }), 'bien');
    expect(cuales.ok).toBe(null);
    expect(cuales.texto).toBe('Dexter no pudo mirar 1 foto del examen (OT #904). Vuelve a probar.');
    expect(queDijoLaLeccion(prueba({ esta_foto: { ...ESTA, dudaria: null, acierta: null }, examen: null, pase: null }), 'bien').ok)
      .toBe(null);
  });

  it('NUNCA dice «puedes guardarla» sin el pase del servidor', () => {
    expect(queDijoLaLeccion(prueba({ pase: null }), 'bien').ok).not.toBe(true);
    expect(queDijoLaLeccion(prueba({ examen: { ...EXAMEN, total: 0 }, pase: null }), 'bien').ok).not.toBe(true);
    expect(queDijoLaLeccion(prueba({ examen: { ...EXAMEN, total: 0 } }), 'bien').ok).toBe(true);
  });

  it('avisa de las que quedaron en el límite y de las que ya fallaban', () => {
    const r = queDijoLaLeccion(prueba({
      examen: { ...EXAMEN, en_el_limite: [{ evidencia_id: 'a', orden: 903, esperado: 'mal' }],
        ya_fallaban: [{ evidencia_id: 'b', orden: 905, esperado: 'bien' }, { evidencia_id: 'c', orden: 906, esperado: 'bien' }] }
    }), 'bien');
    expect(r.ok).toBe(true);
    expect(r.detalle).toEqual([
      'En el límite (OT #903): Dexter cambió de opinión al mirarla dos veces.',
      'Sigue sin acertar, igual que antes: OT #905, OT #906.'
    ]);
    expect(fotosDelExamen(null)).toBe('');
  });
});

describe('la foto, por lo que dibuja', () => {
  const BASE = {
    id: 'onu_instalada', titulo: 'ONU instalada', evidencia_id: '0b6f5a2e-1c3d-4e5f-8a9b-0c1d2e3f4a5b',
    instrucciones: 'El router completo.', analisis: 'ONT blanca. MUESTRA: si ATENCION: si',
    evaluador_dudo: true, correccion: null, aciertos: null
  };
  const CORREGIDA = {
    ...BASE,
    correccion: { veredicto: 'bien', razon: 'cables normales', quien: 'Ana', cuando: null },
    aciertos: { total: 1, aciertos: 0, falsas_alarmas: 1, se_le_pasaron: 0 }
  };
  const LECCION = { id: 'l1', veredicto: 'bien', texto: 'Los cables', quien: 'Ana', cuando: null, examen: null,
    frase: 'No es motivo para dudar: los cables que bajan son normales.' };
  /** @param {any} e @param {any} [mas] */
  const pintar = (e, mas = {}) => render(EntrenarFoto, { props: { e, ...mas } }).body.replace(/<!--[^>]*-->/g, '');

  it('muestra lo que dijo Dexter y los dos botones, sin las marcas del modelo', () => {
    const html = pintar(BASE);
    expect(html).toContain('Cuando la miró, Dexter dudó.');
    expect(html).toContain('✓ Está bien');
    expect(html).toContain('✗ Está mal');
    expect(html).not.toContain('ATENCION:');
  });

  it('con una corrección que lo contradice, ofrece enseñarle', () => {
    const html = pintar(CORREGIDA);
    expect(html).toContain('Marcada: <b>está bien</b>');
    expect(html).toContain('Dexter acertó 0 de 1 (1 falsa alarma).');
    expect(html).toContain('Enseñarle a Dexter con esta razón');
  });

  it('si la persona dice lo mismo que Dexter, no hay nada que enseñarle', () => {
    const html = pintar({ ...BASE, correccion: { veredicto: 'mal', razon: '', quien: '', cuando: null } });
    expect(html).not.toContain('Enseñarle');
  });

  it('muestra lo que Dexter ya aprendió de esa foto, con cómo quitarlo', () => {
    const html = pintar(BASE, { lecciones: [LECCION], tope: 8 });
    expect(html).toContain('Lo que Dexter ya aprendió de «ONU instalada»');
    expect(html).toContain('(1 de 8)');
    expect(html).toContain('No es motivo para dudar: los cables que bajan son normales.');
    expect(html).toContain('Quitar');
    expect(pintar(BASE, { lecciones: [] })).not.toContain('ya aprendió');
    expect(pintar(BASE)).not.toContain('ya aprendió');
  });

  it('con el tope de lecciones lleno no ofrece enseñarle otra', () => {
    const html = pintar(CORREGIDA, { lecciones: [LECCION, { ...LECCION, id: 'l2' }], tope: 2 });
    expect(html).toContain('ya tiene 2 lecciones');
    expect(html).not.toContain('Enseñarle a Dexter con esta razón');
  });
});

//  05/12/2026, la primera práctica: una imagen de catálogo no se enseña a
//  dejar pasar.
describe('una imagen de internet o de catálogo no se le enseña a aceptar', () => {
  it('sePuedeEnsenar: no, si dudó por catálogo y se marcó bien', async () => {
    const { sePuedeEnsenar } = await import('./entrenar-foto.js');
    expect(sePuedeEnsenar('catalogo', 'bien')).toBe(false);
    expect(sePuedeEnsenar('atencion', 'bien')).toBe(true);
    expect(sePuedeEnsenar('catalogo', 'mal')).toBe(true);
    expect(sePuedeEnsenar(null, 'bien')).toBe(true);
  });

  it('la foto lo dice y no ofrece enseñarle', () => {
    const html = render(EntrenarFoto, { props: { e: {
      id: 'medicion', titulo: 'Medición de potencia', evidencia_id: '0b6f5a2e-1c3d-4e5f-8a9b-0c1d2e3f4a5b',
      instrucciones: 'Pantalla del medidor.', analisis: 'Imagen de producto. CATALOGO: si',
      evaluador_dudo: true, evaluador_por_que: 'catalogo',
      correccion: { veredicto: 'bien', razon: 'muestra el power meter', quien: 'admin', cuando: null },
      aciertos: null
    } } }).body;
    expect(html).toContain('Esto no se le enseña');
    expect(html).not.toContain('Enseñarle a Dexter con esta razón');
  });
});
