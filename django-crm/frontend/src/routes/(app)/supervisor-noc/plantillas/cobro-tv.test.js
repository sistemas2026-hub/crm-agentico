/**
 * El ejemplo del cobro de TV que ve quien configura (01/12/2026). La cuenta
 * tiene que dar lo mismo que en la app y el servidor. Los metros van por
 * tramos: desde 30 a $1.500 y desde 50 a $2.000, 60 m son 20 × 1.500 +
 * 10 × 2.000 = $50.000.
 */
import { describe, it, expect } from 'vitest';
import { ejemploDeCobroTv, metrosPorTramo, numeroDePlata, pesos } from './cobro-tv.js';

const UN_TRAMO = {
  incluidos: '1', precio_punto: '20.000', maximo: '5', cable: 'RG6',
  tramos: [{ desde: '20', precio: '1500' }]
};
const DOS_TRAMOS = {
  ...UN_TRAMO, precio_punto: '0',
  tramos: [{ desde: '50', precio: '2.000' }, { desde: '30', precio: '1500' }, { desde: '', precio: '' }]
};

describe('la plata como se escribe acá', () => {
  it('«20.000» es veinte mil, no veinte', () => {
    expect(numeroDePlata('20.000')).toBe(20000);
    expect(numeroDePlata('$ 1.500.000')).toBe(1500000);
    expect(numeroDePlata('1,5')).toBe(1.5);
    expect(numeroDePlata('')).toBe(0);
  });

  it('lo que no es un número positivo no se entiende', () => {
    expect(numeroDePlata('veinte')).toBeNaN();
    expect(numeroDePlata('-5')).toBeNaN();
  });

  it('pesos con punto de miles', () => {
    expect(pesos(62500)).toBe('$62.500');
    expect(pesos(0)).toBe('$0');
  });
});

describe('los metros por tramos', () => {
  const tramos = [{ desde: 30, precio: 1500 }, { desde: 50, precio: 2000 }];
  const cuenta = (/** @type {number} */ m) =>
    metrosPorTramo(tramos, m).reduce((s, t) => s + t.metros * t.precio, 0);

  it('los mismos casos que el servidor (test_b2)', () => {
    expect(cuenta(60)).toBe(50000);
    expect(cuenta(45)).toBe(22500);
    expect(cuenta(50)).toBe(30000);
    expect(cuenta(30)).toBe(0);
  });
});

describe('el ejemplo', () => {
  it('un tramo: la regla simple', () => {
    expect(ejemploDeCobroTv(UN_TRAMO)).toBe(
      'Ejemplo: 3 puntos y 30 m de cable → 2 puntos adicionales × $20.000 + 10 m × $1.500 = $55.000');
  });

  it('DOS TRAMOS, ordenados aunque se escriban al revés, sin la fila vacía', () => {
    expect(ejemploDeCobroTv(DOS_TRAMOS)).toBe(
      'Ejemplo: 3 puntos y 60 m de cable → 20 m × $1.500 + 10 m × $2.000 = $50.000');
  });

  it('sin precios dice que no se cobra nada', () => {
    expect(ejemploDeCobroTv({ ...UN_TRAMO, precio_punto: '0', tramos: [] }))
      .toBe('Sin precios: no se cobra nada adicional.');
  });

  it('sin cable no hay metros que cobrar', () => {
    expect(ejemploDeCobroTv({ ...UN_TRAMO, cable: '' }))
      .toBe('Ejemplo: 3 puntos → 2 puntos adicionales × $20.000 = $40.000');
  });

  it('no pasa del máximo de puntos', () => {
    expect(ejemploDeCobroTv({ ...UN_TRAMO, maximo: '2' })).toMatch(/^Ejemplo: 2 puntos y 30 m/);
  });

  it('algo mal escrito no inventa un ejemplo', () => {
    expect(ejemploDeCobroTv({ ...UN_TRAMO, precio_punto: 'veinte' })).toBe('');
    expect(ejemploDeCobroTv({ ...DOS_TRAMOS, tramos: [{ desde: 'treinta', precio: '1' }] })).toBe('');
  });
});
