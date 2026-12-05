import { beforeEach, describe, expect, it } from 'vitest';

import { TOPE_DE_DIAS, _olvidarLosDias, diaVisto, recordarDia } from './dia-visto.js';

/** @param {number} n */
const leido = (n) => ({
  publicado: { cuentas: { publicadas: n }, cuadrillas: [] },
  error: false,
  material: { cuentas: { con_faltantes: 0 } },
  errorMaterial: false
});

describe('lo último que se vio de cada día', () => {
  beforeEach(() => _olvidarLosDias());

  it('sin nada visto no hay nada', () => {
    expect(diaVisto('2026-12-01')).toBe(null);
  });

  it('recuerda lo leído, con la hora en que se leyó', () => {
    recordarDia('2026-12-01', leido(3), 1000);
    expect(diaVisto('2026-12-01')).toEqual({ ...leido(3), cuando: 1000 });
  });

  it('lo fresco reemplaza lo viejo del mismo día', () => {
    recordarDia('2026-12-01', leido(3), 1000);
    recordarDia('2026-12-01', leido(4), 2000);
    expect(diaVisto('2026-12-01')?.publicado.cuentas.publicadas).toBe(4);
    expect(diaVisto('2026-12-01')?.cuando).toBe(2000);
  });

  it('UN ERROR NO REEMPLAZA LO QUE HABÍA: se sigue mostrando lo último bueno', () => {
    recordarDia('2026-12-01', leido(3), 1000);
    recordarDia('2026-12-01', { publicado: null, error: true, material: null, errorMaterial: true }, 2000);
    recordarDia('2026-12-01', null, 3000);
    expect(diaVisto('2026-12-01')?.cuando).toBe(1000);
  });

  it('cada día es suyo', () => {
    recordarDia('2026-12-01', leido(3), 1000);
    expect(diaVisto('2026-12-02')).toBe(null);
  });

  it('se olvida el que hace más que no se mira, no el más viejo', () => {
    for (let i = 0; i < TOPE_DE_DIAS; i++) recordarDia(`dia-${i}`, leido(i), i);
    //  El primero se vuelve a mirar: deja de ser el candidato a olvidarse.
    diaVisto('dia-0');
    recordarDia('dia-nuevo', leido(9), 99);

    expect(diaVisto('dia-1')).toBe(null);
    expect(diaVisto('dia-0')).not.toBe(null);
    expect(diaVisto('dia-nuevo')).not.toBe(null);
  });
});
