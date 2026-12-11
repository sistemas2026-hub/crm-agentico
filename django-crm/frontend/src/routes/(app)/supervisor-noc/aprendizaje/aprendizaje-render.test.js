import { describe, expect, it, vi } from 'vitest';
import { render } from 'svelte/server';

vi.mock('$app/forms', () => ({ enhance: () => ({ destroy() {} }) }));

const { default: Pagina } = await import('./+page.svelte');

/**
 * LO QUE APRENDIÓ DEXTER (11/12/2026), probado por lo que dibuja la página.
 * Rediseño aprobado el mismo día («cuando haya muchos se verá empachado, y que
 * el historial no estorbe»): por tipo de trabajo, una línea por foto que se
 * abre, primero donde más se equivoca, buscador, y el historial cerrado.
 */
/** @param {any} data */
const pintar = (data) => render(Pagina, {
  props: { data: { fotos: [], correcciones: [], tope: 8, error: '', sinPermiso: false, ...data }, form: null }
}).body;

const LECCION = { id: 'lec-1', veredicto: 'bien', texto: 'la sombra no es motivo',
                  frase: 'No es motivo para dudar: la sombra no es motivo', quien: 'Rosa',
                  cuando: '2026-12-05T15:00:00Z', examen: { total: 3, aciertos: 3 } };
const FOTO = {
  tipo_de_trabajo: 'Instalación', requisito_id: 'onu_instalada', titulo: 'ONU instalada',
  aciertos: { total: 4, aciertos: 3, falsas_alarmas: 1, se_le_pasaron: 0 }, lecciones: [LECCION], retiradas: 2
};
const MALA = { ...FOTO, requisito_id: 'fachada', titulo: 'Fachada', lecciones: [], retiradas: 0,
               aciertos: { total: 4, aciertos: 1, falsas_alarmas: 2, se_le_pasaron: 1 } };
const corr = (/** @type {number} */ n) => ({
  orden: `OT-${n}`, orden_id: `o-${n}`, requisito_id: 'onu_instalada', titulo: 'ONU instalada',
  dexter: 'pidio_mirada', persona: 'bien', razon: 'se ven los tornillos', quien: 'Rosa',
  cuando: `2026-12-05T15:${String(n % 60).padStart(2, '0')}:00Z` });

describe('Lo que aprendió Dexter: por tipo de trabajo, una línea por foto', () => {
  it('cada tipo de trabajo es una sección con cuántas fotos tiene', () => {
    const html = pintar({ fotos: [FOTO, MALA] });
    expect(html).toContain('Instalación');
    expect(html).toContain('2 fotos');
  });

  it('cada foto en una línea: cuánto acierta y cuántas lecciones', () => {
    const html = pintar({ fotos: [FOTO] });
    expect(html).toContain('ONU instalada');
    expect(html).toContain('acierta 3 de 4');
    expect(html).toContain('1 lección');
  });

  it('primero la foto donde más se equivoca', () => {
    const html = pintar({ fotos: [FOTO, MALA] });
    expect(html.indexOf('Fachada')).toBeLessThan(html.indexOf('ONU instalada'));
  });

  it('al abrir la foto: sus lecciones con su examen y «Quitar», y cuántas se quitaron', () => {
    const html = pintar({ fotos: [FOTO] });
    expect(html).toContain('No es motivo para dudar: la sombra no es motivo');
    expect(html).toContain('examen 3 de 3');
    expect(html).toContain('action="?/quitar"');
    expect(html).toContain('value="lec-1"');
    expect(html).toContain('2 quitadas');
  });

  it('una foto sin correcciones no inventa un porcentaje', () => {
    expect(pintar({ fotos: [{ ...FOTO, aciertos: null }] })).toContain('sin correcciones');
  });

  it('hay un buscador por nombre de foto', () => {
    expect(pintar({ fotos: [FOTO] })).toContain('Buscar una foto');
  });
});

describe('Lo que aprendió Dexter: el historial no estorba', () => {
  it('empieza cerrado y dice cuántas hay', () => {
    const html = pintar({ correcciones: [corr(1), corr(2)] });
    expect(html).toContain('Ver correcciones recientes (2)');
    expect(html).not.toMatch(/<details[^>]*class="historial"[^>]*open/);
  });

  it('muestra de a 10, con «Ver más»', () => {
    const html = pintar({ correcciones: Array.from({ length: 14 }, (_, i) => corr(i + 1)) });
    //  Svelte le suma su clase de estilo («correccion svelte-…»).
    expect((html.match(/class="correccion[ "]/g) ?? []).length).toBe(10);
    expect(html).toContain('Ver más');
  });

  it('cada corrección: qué dijo Dexter y qué dijo la persona', () => {
    const html = pintar({ correcciones: [corr(575)] });
    expect(html).toContain('OT-575');
    expect(html).toContain('Dexter pidió una mirada');
    expect(html).toContain('Está bien');
    expect(html).toContain('se ven los tornillos');
  });

  it('sin permiso lo dice; sin nada todavía, cómo se empieza', () => {
    expect(pintar({ sinPermiso: true, error: 'x' })).toContain('de gestión');
    expect(pintar({})).toContain('Entrenar a Dexter con estas fotos');
  });
});
