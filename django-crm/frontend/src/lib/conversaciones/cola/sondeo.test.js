import { describe, expect, it } from 'vitest';

import { hayQueRecargar } from './sondeo.js';

describe('el sondeo de la cola recarga solo si algo cambió', () => {
  it('la misma marca: NO se recarga (es lo único que esto puede ahorrar)', () => {
    expect(hayQueRecargar('abc123', { marca: 'abc123' })).toBe(false);
  });

  it('otra marca: se recarga', () => {
    expect(hayQueRecargar('abc123', { marca: 'def456' })).toBe(true);
  });

  it('FALLA ABIERTA: sin respuesta, sin marca o con un motor viejo, se recarga como siempre', () => {
    expect(hayQueRecargar('abc123', null)).toBe(true);
    expect(hayQueRecargar('abc123', undefined)).toBe(true);
    expect(hayQueRecargar('abc123', {})).toBe(true);
    expect(hayQueRecargar('abc123', { marca: null })).toBe(true);
    expect(hayQueRecargar('abc123', { marca: '' })).toBe(true);
  });

  it('si la pantalla no tiene marca (la cola vino sin ella), se recarga', () => {
    expect(hayQueRecargar(null, { marca: 'abc123' })).toBe(true);
    expect(hayQueRecargar(undefined, { marca: 'abc123' })).toBe(true);
    expect(hayQueRecargar('', { marca: 'abc123' })).toBe(true);
  });
});
