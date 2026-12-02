/**
 * El dinero por día (02/12/2026): cómo se nombra cada día y qué se recibe
 * cuando la oficina recibe UN día.
 */
import { describe, expect, it } from 'vitest';
import { nombreDelDia, paraRecibir } from './por-dia.js';

describe('el nombre del día', () => {
  it('el día que manda el servidor, sin correrse por la zona del navegador', () => {
    expect(nombreDelDia('2026-12-01')).toMatch(/^Martes,? 1 de diciembre$/);
    expect(nombreDelDia('2026-11-30')).toMatch(/^Lunes,? 30 de noviembre$/);
  });

  it('sin fecha, o con una que no es fecha, no inventa una', () => {
    expect(nombreDelDia(null)).toBe('Sin fecha');
    expect(nombreDelDia('01/12/2026')).toBe('Sin fecha');
  });
});

describe('recibir un día', () => {
  it('solo lo que se debe de ESE día, con la cifra que se ve', () => {
    expect(paraRecibir({ ordenes: [
      { orden_id: 'a', pendiente: 60000 },
      { orden_id: 'b', pendiente: 0 },
      { orden_id: 'c', pendiente: -5000 }
    ] })).toEqual([{ orden_id: 'a', monto: 60000 }]);
  });
});
