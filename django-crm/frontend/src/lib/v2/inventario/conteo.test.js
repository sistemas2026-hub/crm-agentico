import { describe, expect, it } from 'vitest';
import { armarPlanilla, diferenciaDe, lineasParaGuardar, resumir } from './conteo.js';

// Materiales y cantidades inventados.
const MATERIALES = [
  { codigo: 'GRAPA', nombre: 'Grapa', unidad: 'unidades', clase: 'consumible' },
  { codigo: 'CABLE', nombre: 'Cable de prueba', unidad: 'm', clase: 'bobina' },
  { codigo: 'VIEJO', nombre: 'Material retirado', unidad: 'unidades', activo: false },
  { codigo: 'OTRO', nombre: 'Otro retirado', unidad: 'unidades', activo: false }
];
const BLOQUE = {
  materiales: [
    { codigo: 'GRAPA', existencia: '500.000', clase: 'consumible', unidad: 'unidades' },
    { codigo: 'VIEJO', existencia: '3.000', clase: 'consumible', unidad: 'unidades' }
  ]
};

describe('armarPlanilla', () => {
  it('lista el catálogo con lo que dice el sistema, ordenado por nombre', () => {
    const filas = armarPlanilla(MATERIALES, BLOQUE, []);
    expect(filas.map((f) => f.codigo)).toEqual(['CABLE', 'GRAPA', 'VIEJO']);
    expect(filas.find((f) => f.codigo === 'GRAPA')?.sistema).toBe(500);
    // Nunca tuvo movimientos acá: el sistema no dice nada.
    expect(filas.find((f) => f.codigo === 'CABLE')?.sistema).toBeNull();
  });

  it('un retirado con existencia se sigue contando; uno sin nada, no', () => {
    const codigos = armarPlanilla(MATERIALES, BLOQUE, []).map((f) => f.codigo);
    expect(codigos).toContain('VIEJO');
    expect(codigos).not.toContain('OTRO');
  });

  it('trae lo ya anotado en el borrador', () => {
    const filas = armarPlanilla(MATERIALES, BLOQUE, [
      { material: 'GRAPA', contado: '480.000', motivo: 'se usaron' }
    ]);
    const g = filas.find((f) => f.codigo === 'GRAPA');
    expect(g).toMatchObject({ contado: '480', motivo: 'se usaron', guardado: true });
  });
});

describe('diferenciaDe', () => {
  const fila = { codigo: 'G', nombre: 'G', unidad: '', clase: '', categoria: '', sistema: 500, contado: '', motivo: '', guardado: false };

  it('vacía no es cero: es «no lo conté»', () => {
    expect(diferenciaDe(fila)).toBeNull();
  });

  it('acepta coma decimal y redondea a tres decimales', () => {
    expect(diferenciaDe({ ...fila, sistema: 0.3, contado: '0,1' })).toBe(-0.2);
    expect(diferenciaDe({ ...fila, contado: '480' })).toBe(-20);
  });

  it('sin existencia en el sistema compara contra cero', () => {
    expect(diferenciaDe({ ...fila, sistema: null, contado: '7' })).toBe(7);
  });

  it('negativo o texto no es una cantidad', () => {
    expect(diferenciaDe({ ...fila, contado: '-1' })).toBeNull();
    expect(diferenciaDe({ ...fila, contado: 'diez' })).toBeNull();
  });
});

describe('resumir y lineasParaGuardar', () => {
  const filas = armarPlanilla(MATERIALES, BLOQUE, [{ material: 'VIEJO', contado: '3', motivo: '' }]);
  filas[0].contado = '100'; // CABLE: sistema null → +100, sin motivo
  filas[1].contado = '500'; // GRAPA: cuadra
  filas[2].contado = ''; // VIEJO: estaba guardado y se vació

  it('cuenta contados, diferencias y lo que falta explicar', () => {
    expect(resumir(filas)).toEqual({
      total: 3, contados: 2, sinContar: 1, conDiferencia: 1, invalidas: 0, sinMotivo: 1
    });
  });

  it('manda lo contado y quita lo que se vació; lo nunca tocado no viaja', () => {
    expect(lineasParaGuardar(filas)).toEqual([
      { material: 'CABLE', cantidad: '100', motivo: '' },
      { material: 'GRAPA', cantidad: '500', motivo: '' },
      { material: 'VIEJO', cantidad: null, motivo: '' }
    ]);
  });

  it('una casilla inválida no viaja y se cuenta aparte', () => {
    const otra = filas.map((f) => ({ ...f }));
    otra[1].contado = '-5';
    expect(resumir(otra).invalidas).toBe(1);
    expect(lineasParaGuardar(otra).map((l) => l.material)).toEqual(['CABLE', 'VIEJO']);
  });
});
