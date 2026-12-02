/**
 * El ejemplo del cobro de TV que ve quien configura (01/12/2026). La cuenta
 * tiene que dar lo mismo que en la app y el servidor: 3 puntos y 35 m, con 1
 * punto y 20 m incluidos, a $20.000 y $1.500, son $62.500.
 */
import { describe, it, expect } from 'vitest';
import { ejemploDeCobroTv, numeroDePlata, pesos } from './cobro-tv.js';

const RAPILINK = {
  incluidos: '1', precio_punto: '20.000', metros_incluidos: '20', precio_metro: '1500',
  maximo: '5', cable: 'RG6'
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

describe('el ejemplo', () => {
  it('la misma cuenta que la app y el servidor', () => {
    expect(ejemploDeCobroTv(RAPILINK)).toBe(
      'Ejemplo: 3 puntos y 35 m de cable → 2 puntos adicionales × $20.000 + 15 m adicionales × $1.500 = $62.500');
  });

  it('sin precios dice que no se cobra nada', () => {
    expect(ejemploDeCobroTv({ ...RAPILINK, precio_punto: '0', precio_metro: '' }))
      .toBe('Sin precios: no se cobra nada adicional.');
  });

  it('sin cable no hay metros que cobrar', () => {
    expect(ejemploDeCobroTv({ ...RAPILINK, cable: '' }))
      .toBe('Ejemplo: 3 puntos → 2 puntos adicionales × $20.000 = $40.000');
  });

  it('no pasa del máximo de puntos', () => {
    expect(ejemploDeCobroTv({ ...RAPILINK, maximo: '2' })).toMatch(/^Ejemplo: 2 puntos y 35 m/);
  });

  it('algo mal escrito no inventa un ejemplo', () => {
    expect(ejemploDeCobroTv({ ...RAPILINK, precio_punto: 'veinte' })).toBe('');
  });
});
