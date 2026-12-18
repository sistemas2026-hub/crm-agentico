import { describe, expect, it } from 'vitest';

import { descuadres, equiposFueraDeBodega, matriz, ubicacionesPorTipo } from './existencias.js';

/* Forma de lo que manda la API, con datos inventados. */
const bloque = (id, nombre, tipo, materiales) => ({ ubicacion: { id, nombre, tipo }, materiales });
const mat = (material_id, codigo, nombre, categoria, existencia, clase = 'consumible', unidad = 'unidades') =>
  ({ material_id, codigo, nombre, categoria, existencia, clase, unidad });

const EXISTENCIAS = [
  bloque('b1', 'Bodega Centro', 'bodega', [
    mat('m1', 'CABLE-DROP', 'Cable drop', 'Cables', '42909.000', 'bobina', 'm'),
    mat('m2', 'CON-UPC', 'Conector UPC', 'Conectores', '15.000'),
    mat('m3', 'ONU-WIFI', 'ONU wifi', 'Equipos', '0.000', 'serializado')
  ]),
  bloque('v1', 'Moto 1', 'vehiculo', [mat('m3', 'ONU-WIFI', 'ONU wifi', 'Equipos', '2.000', 'serializado')]),
  bloque('t1', 'Técnico A', 'tecnico', [
    mat('m2', 'CON-UPC', 'Conector UPC', 'Conectores', '-4.000'),
    mat('m3', 'ONU-WIFI', 'ONU wifi', 'Equipos', '3.000', 'serializado')
  ])
];

describe('existencias como matriz', () => {
  it('una fila por material y una columna por ubicación', () => {
    const { columnas, filas } = matriz(EXISTENCIAS);
    expect(columnas.map((c) => c.nombre)).toEqual(['Bodega Centro', 'Moto 1', 'Técnico A']);
    expect(filas.map((f) => f.codigo)).toEqual(['CABLE-DROP', 'CON-UPC', 'ONU-WIFI']);
  });

  it('«nunca tuvo» es una celda vacía; «tuvo y no queda» es cero', () => {
    const drop = matriz(EXISTENCIAS).filas.find((f) => f.codigo === 'CABLE-DROP');
    expect(drop?.celdas.map((c) => c.estado)).toEqual(['ok', 'vacio', 'vacio']);
    const onu = matriz(EXISTENCIAS).filas.find((f) => f.codigo === 'ONU-WIFI');
    expect(onu?.celdas.map((c) => c.estado)).toEqual(['cero', 'ok', 'ok']);
  });

  it('los números como en Colombia, y el total suma todas las ubicaciones', () => {
    const drop = matriz(EXISTENCIAS).filas.find((f) => f.codigo === 'CABLE-DROP');
    expect(drop?.celdas[0].texto).toBe('42.909');
    const onu = matriz(EXISTENCIAS).filas.find((f) => f.codigo === 'ONU-WIFI');
    expect(onu?.total).toBe('5');
  });

  it('un negativo se marca, no se corrige', () => {
    const upc = matriz(EXISTENCIAS).filas.find((f) => f.codigo === 'CON-UPC');
    expect(upc?.celdas[2]).toEqual({ estado: 'negativo', texto: '-4' });
    expect(upc?.hayNegativo).toBe(true);
  });

  it('filtrar por tipo quita columnas; buscar, filas (sin importar tildes)', () => {
    const solo = matriz(EXISTENCIAS, { tipo: 'tecnico' });
    expect(solo.columnas.map((c) => c.id)).toEqual(['t1']);
    expect(solo.filas.map((f) => f.codigo)).toEqual(['CON-UPC', 'ONU-WIFI']);
    expect(matriz(EXISTENCIAS, { busqueda: 'cónector' }).filas.map((f) => f.codigo)).toEqual(['CON-UPC']);
    expect(matriz(EXISTENCIAS, { busqueda: 'equipos' }).filas.map((f) => f.codigo)).toEqual(['ONU-WIFI']);
  });

  it('ocultar ceros saca solo lo que no tiene nada en ninguna ubicación visible', () => {
    const bodega = matriz(EXISTENCIAS, { tipo: 'bodega', ocultarCeros: true });
    expect(bodega.filas.map((f) => f.codigo)).toEqual(['CABLE-DROP', 'CON-UPC']);
  });

  it('los descuadres dicen qué, dónde y cuánto', () => {
    expect(descuadres(EXISTENCIAS)).toEqual([
      { material: 'Conector UPC', codigo: 'CON-UPC', ubicacion: 'Técnico A', valor: -4, texto: '-4 unidades' }
    ]);
  });

  it('«1 unidad», no «1 unidades»', () => {
    const uno = [bloque('t9', 'Técnico B', 'tecnico', [mat('m3', 'ONU-WIFI', 'ONU wifi', 'Equipos', '-1.000', 'serializado')])];
    expect(descuadres(uno)[0].texto).toBe('-1 unidad');
    expect(matriz(uno).filas[0].unidadTotal).toBe('unidad');
    expect(matriz(EXISTENCIAS).filas.find((f) => f.codigo === 'ONU-WIFI')?.unidadTotal).toBe('unidades');
  });

  it('los indicadores salen de lo mismo que está en pantalla', () => {
    expect(ubicacionesPorTipo(EXISTENCIAS)).toEqual({ bodega: 1, vehiculo: 1, tecnico: 1 });
    expect(equiposFueraDeBodega(EXISTENCIAS)).toBe(5);
  });
});
