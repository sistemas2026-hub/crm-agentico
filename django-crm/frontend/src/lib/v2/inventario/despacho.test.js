import { describe, expect, it } from 'vitest';

import { porQueNoSePuede, revisarLineas } from './despacho.js';

const CATALOGO = {
  'CON-UPC': { clase: 'consumible', unidad: 'unidades', es_serializado: false },
  'CABLE-DROP': { clase: 'bobina', unidad: 'm', es_serializado: false },
  'ONU-WIFI': { clase: 'serializado', unidad: 'unidades', es_serializado: true },
  TENSOR: { clase: 'consumible', unidad: 'unidades', es_serializado: false }
};
const BODEGA = {
  'CON-UPC': { existencia: '15.000', clase: 'consumible', unidad: 'unidades' },
  'CABLE-DROP': { existencia: '42909.000', clase: 'bobina', unidad: 'm' },
  'ONU-WIFI': { existencia: '0.000', clase: 'serializado', unidad: 'unidades' }
};
const materialDe = (c) => CATALOGO[c] ?? null;
const disponibleDe = (c) => BODEGA[c] ?? null;
const linea = (n, material, cantidad = '', serie = '') => ({ n, material, cantidad, serie });

describe('si alcanza, línea por línea', () => {
  it('alcanza: dice cuánto queda después', () => {
    const r = revisarLineas([linea(1, 'CABLE-DROP', '300')], materialDe, disponibleDe);
    expect(r.get(1)).toEqual({ estado: 'alcanza', texto: 'Alcanza · quedan 42.609 m', puedeLlevar: null });
  });

  it('no alcanza: dice cuánto hay, cuánto falta y cuánto se puede llevar', () => {
    const r = revisarLineas([linea(1, 'CON-UPC', '20')], materialDe, disponibleDe);
    expect(r.get(1)).toEqual({ estado: 'falta', texto: 'Hay 15: faltan 5 unidades', puedeLlevar: 15 });
  });

  it('SUMA las líneas del mismo material: 10 + 10 contra 15 no alcanza', () => {
    const r = revisarLineas([linea(1, 'CON-UPC', '10'), linea(2, 'CON-UPC', '10')], materialDe, disponibleDe);
    expect(r.get(1)?.estado).toBe('falta');
    expect(r.get(2)?.puedeLlevar).toBe(5);
  });

  it('sin existencia, o nunca la tuvo: se dice distinto', () => {
    const r = revisarLineas([linea(1, 'ONU-WIFI', '1', 'S-1'), linea(2, 'TENSOR', '3')], materialDe, disponibleDe);
    expect(r.get(1)?.estado).toBe('no_queda');
    expect(r.get(2)).toEqual({ estado: 'sin_registro', texto: 'Esta bodega nunca tuvo este material', puedeLlevar: null });
  });

  it('una línea sin material no se revisa', () => {
    expect(revisarLineas([linea(1, '')], materialDe, disponibleDe).get(1)?.estado).toBe('vacia');
  });

  it('por qué no se puede despachar, en palabras', () => {
    const ok = [linea(1, 'CABLE-DROP', '300')];
    expect(porQueNoSePuede(revisarLineas(ok, materialDe, disponibleDe), ok)).toBe('');
    const mal = [linea(1, 'CON-UPC', '20'), linea(2, 'ONU-WIFI', '1')];
    expect(porQueNoSePuede(revisarLineas(mal, materialDe, disponibleDe), mal)).toBe(
      '2 líneas no se pueden despachar desde esta ubicación: resolvelas para despachar.'
    );
    expect(porQueNoSePuede(revisarLineas(mal, materialDe, disponibleDe), mal, 'trasladar')).toBe(
      '2 líneas no se pueden trasladar desde esta ubicación: resolvelas para trasladar.'
    );
    expect(porQueNoSePuede(new Map(), [linea(1, '')])).toBe('Agregá al menos un material.');
  });
});
