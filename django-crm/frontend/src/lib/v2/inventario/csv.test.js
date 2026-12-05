import { describe, expect, it } from 'vitest';
import { aCsv, celda, nombreDeArchivo } from './csv.js';

describe('celda', () => {
  it('los números de la API van con coma decimal y sin ceros de relleno', () => {
    expect(celda('630.000')).toBe('630');
    expect(celda('845.500')).toBe('845,5');
    expect(celda('-3.000')).toBe('-3');
    expect(celda(12.25)).toBe('12,25');
  });

  it('las fechas van en hora de Bogotá y sin ambigüedad de día y mes', () => {
    expect(celda('2026-12-03T21:05:00Z')).toBe('2026-12-03 16:05');
    expect(celda('2026-10-18T14:05:00-05:00')).toBe('2026-10-18 14:05');
  });

  it('vacíos, booleanos y listas', () => {
    expect(celda(null)).toBe('');
    expect(celda(undefined)).toBe('');
    expect(celda(true)).toBe('sí');
    expect(celda([{ material: 'Grapa', cantidad: '3.000' }, { material: 'ONU', serie: 'SN-1' }])).toBe('Grapa 3 | ONU SN-1');
  });

  it('un texto que parece código no se toca', () => {
    expect(celda('CON-APC')).toBe('CON-APC');
    expect(celda('2026-10-18')).toBe('2026-10-18');
  });
});

describe('aCsv', () => {
  const filas = [
    { id: 'x', material_id: 'y', codigo: 'GRAPA', nombre: 'Grapa; de pared', consumido: '99.000', unidad: 'unidades' },
    { id: 'z', codigo: 'DROP', nombre: 'Cable "drop"', consumido: '630.500', unidad: 'm' }
  ];

  it('separa con punto y coma, empieza con BOM y no lleva los ids internos', () => {
    const t = aCsv(filas);
    expect(t.startsWith('﻿')).toBe(true);
    const lineas = t.slice(1).trim().split('\r\n');
    expect(lineas[0]).toBe('codigo;nombre;consumido;unidad');
    expect(lineas[1]).toBe('GRAPA;"Grapa; de pared";99;unidades');
    expect(lineas[2]).toBe('DROP;"Cable ""drop""";630,5;m');
  });

  it('sin filas sale solo una línea vacía, no un error', () => {
    expect(aCsv([])).toBe('﻿\r\n');
  });
});

describe('nombreDeArchivo', () => {
  it('dice el reporte y el período', () => {
    expect(nombreDeArchivo('consumo')).toBe('inventario-consumo-todo.csv');
    expect(nombreDeArchivo('tecnicos', '2026-11-01', '2026-11-30')).toBe('inventario-tecnicos-2026-11-01_a_2026-11-30.csv');
    expect(nombreDeArchivo('consumo', '2026-11-01')).toBe('inventario-consumo-2026-11-01_a_hoy.csv');
  });
});
