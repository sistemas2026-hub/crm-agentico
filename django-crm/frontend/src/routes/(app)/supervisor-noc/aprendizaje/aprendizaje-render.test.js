import { describe, expect, it, vi } from 'vitest';
import { render } from 'svelte/server';

vi.mock('$app/forms', () => ({ enhance: () => ({ destroy() {} }) }));

const { default: Pagina } = await import('./+page.svelte');

/**
 * LO QUE APRENDIÓ DEXTER (11/12/2026), probado por lo que dibuja la página.
 */
/** @param {any} data */
const pintar = (data) => render(Pagina, {
  props: { data: { fotos: [], correcciones: [], tope: 8, error: '', sinPermiso: false, ...data }, form: null }
}).body;

const FOTO = {
  tipo_de_trabajo: 'Instalación', requisito_id: 'onu_instalada', titulo: 'ONU instalada',
  aciertos: { total: 4, aciertos: 3, falsas_alarmas: 1, se_le_pasaron: 0 },
  lecciones: [{ id: 'lec-1', veredicto: 'bien', texto: 'la sombra no es motivo',
                frase: 'No es motivo para dudar: la sombra no es motivo', quien: 'Rosa',
                cuando: '2026-12-05T15:00:00Z', examen: { total: 3, aciertos: 3 } }],
  retiradas: 2
};
const CORRECCION = { orden: 'OT-575', orden_id: 'o-575', requisito_id: 'onu_instalada', titulo: 'ONU instalada',
                     dexter: 'pidio_mirada', persona: 'bien', razon: 'se ven los tornillos',
                     quien: 'Rosa', cuando: '2026-12-05T15:00:00Z' };

describe('Lo que aprendió Dexter', () => {
  it('por foto: cuánto acierta, con las falsas alarmas aparte', () => {
    const html = pintar({ fotos: [FOTO] });
    expect(html).toContain('ONU instalada');
    expect(html).toContain('Instalación');
    expect(html).toContain('3 de 4');
    expect(html).toContain('1 falsa alarma');
  });

  it('sus lecciones con su examen y «Quitar», y cuántas se quitaron', () => {
    const html = pintar({ fotos: [FOTO] });
    expect(html).toContain('No es motivo para dudar: la sombra no es motivo');
    expect(html).toContain('examen 3 de 3');
    expect(html).toContain('action="?/quitar"');
    expect(html).toContain('value="lec-1"');
    expect(html).toContain('2 quitadas');
  });

  it('una foto sin correcciones no inventa un porcentaje', () => {
    expect(pintar({ fotos: [{ ...FOTO, aciertos: null }] })).toContain('Todavía sin correcciones');
  });

  it('las correcciones recientes: qué dijo Dexter y qué dijo la persona', () => {
    const html = pintar({ correcciones: [CORRECCION] });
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
