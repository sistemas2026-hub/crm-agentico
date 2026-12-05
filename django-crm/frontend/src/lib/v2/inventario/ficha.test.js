import { describe, expect, it } from 'vitest';
import { dondeEsta, fechaCorta, lineaDeMovimiento } from './ficha.js';

const fila = (material_id, existencia, extra = {}) => ({
  material_id,
  codigo: 'CON-1',
  nombre: 'Conector inventado',
  clase: 'consumible',
  unidad: 'unidades',
  existencia,
  ...extra
});
const bloque = (id, nombre, tipo, materiales) => ({ ubicacion: { id, nombre, tipo }, materiales });

const EXISTENCIAS = [
  bloque('b1', 'Bodega Uno', 'bodega', [fila('m1', '0.000'), fila('m2', '5.000')]),
  bloque('b2', 'Bodega Dos', 'bodega', [fila('m1', '1200.000')]),
  bloque('t1', 'Técnico Inventado', 'tecnico', [fila('m1', '-3.000')]),
  bloque('v1', 'Camioneta Prueba', 'vehiculo', [fila('m2', '1.000')])
];

describe('dondeEsta', () => {
  it('lista solo donde estuvo, primero lo que tiene algo y al final los ceros', () => {
    const d = dondeEsta(EXISTENCIAS, 'm1');
    expect(d.lugares.map((l) => l.nombre)).toEqual(['Bodega Dos', 'Técnico Inventado', 'Bodega Uno']);
    expect(d.lugares[0].texto).toBe('1.200');
    expect(d.lugares[1].texto).toBe('-3');
    expect(d.totalTexto).toBe('1.197');
    expect(d.material.nombre).toBe('Conector inventado');
  });

  it('suma lo apartado por ubicación', () => {
    const d = dondeEsta(EXISTENCIAS, 'm1', [
      { ubicacion: 'Bodega Dos', cantidad: '10.000' },
      { ubicacion: 'Bodega Dos', cantidad: '5.000' }
    ]);
    expect(d.lugares[0].reservadoTexto).toBe('15');
    expect(d.lugares[2].reservadoTexto).toBe('');
  });

  it('un material que no está en ninguna ubicación no inventa un total', () => {
    const d = dondeEsta(EXISTENCIAS, 'no-existe');
    expect(d.lugares).toEqual([]);
    expect(d.material).toBeNull();
    expect(d.totalTexto).toBe('');
  });

  it('«1 unidad» en singular', () => {
    const d = dondeEsta(EXISTENCIAS, 'm2');
    expect(d.lugares.find((l) => l.nombre === 'Camioneta Prueba').unidad).toBe('unidad');
  });
});

describe('lineaDeMovimiento', () => {
  const material = { clase: 'consumible', unidad: 'unidades' };

  it('una entrada viene de afuera', () => {
    const l = lineaDeMovimiento(
      { tipo: 'entrada', cantidad: '100.000', desde: null, hacia: 'Bodega Uno', referencia: 'FAC-9', estado: 'aceptado' },
      material
    );
    expect(l.tipo).toBe('Entrada');
    expect(l.ruta).toBe('afuera → Bodega Uno');
    expect(l.cantidadTexto).toBe('100 unidades');
    expect(l.referencia).toBe('FAC-9');
    expect(l.estado).toBe('');
  });

  it('un consumo termina en la orden, y un descuadre se marca', () => {
    const l = lineaDeMovimiento(
      { tipo: 'consumo', cantidad: '2.000', desde: 'Técnico Inventado', hacia: null, orden_numero: 77, estado: 'descuadre' },
      material
    );
    expect(l.ruta).toBe('Técnico Inventado → OT-77');
    expect(l.orden).toBe('OT-77');
    expect(l.estado).toBe('Descuadre');
  });

  it('un equipo con serie muestra la serie en vez de «1 unidad»', () => {
    const l = lineaDeMovimiento({ tipo: 'despacho', cantidad: '1.000', serie: 'SN-INVENTADA-1', desde: 'Bodega Uno', hacia: 'Técnico Inventado' });
    expect(l.cantidadTexto).toBe('SN-INVENTADA-1');
    expect(l.conSerie).toBe(true);
  });
});

describe('un ajuste dice de qué lado', () => {
  it('sale de donde faltaba y entra donde sobraba', () => {
    expect(lineaDeMovimiento({ tipo: 'ajuste', cantidad: '12.000', desde: 'Bodega Uno', hacia: null }).ruta).toBe('faltaban en Bodega Uno');
    expect(lineaDeMovimiento({ tipo: 'ajuste', cantidad: '2.000', desde: null, hacia: 'Bodega Dos' }).ruta).toBe('sobraban en Bodega Dos');
  });
});

describe('fechaCorta', () => {
  const ahora = new Date('2026-12-03T15:00:00Z');

  it('dice la hora de Bogotá y omite el año en curso', () => {
    const t = fechaCorta('2026-12-03T21:05:00Z', ahora);
    expect(t).toMatch(/3/);
    expect(t).toMatch(/4:05/);
    expect(t).not.toMatch(/2026/);
  });

  it('pone el año si es de otro año', () => {
    expect(fechaCorta('2025-06-01T15:00:00Z', ahora)).toMatch(/2025/);
  });

  it('sin fecha no inventa una', () => {
    expect(fechaCorta(null)).toBe('');
    expect(fechaCorta('no es fecha')).toBe('');
  });
});
