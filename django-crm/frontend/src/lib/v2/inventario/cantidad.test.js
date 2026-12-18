import { describe, expect, it } from 'vitest';

import { cantidad } from './cantidad.js';

describe('cómo se muestra una cantidad de inventario', () => {
  it('«4.000» de la API son CUATRO, no cuatro mil', () => {
    expect(cantidad('4.000')).toBe('4');
    expect(cantidad('290.000', 'bobina')).toBe('290');
    expect(cantidad('0.000')).toBe('0');
  });

  it('los miles llevan punto, como se leen en Colombia', () => {
    expect(cantidad('42909.000', 'bobina')).toBe('42.909');
    expect(cantidad('1000.000')).toBe('1.000');
  });

  it('los decimales solo si los hay, con coma; la bobina a dos', () => {
    expect(cantidad('845.500', 'bobina')).toBe('845,5');
    expect(cantidad('12.345', 'bobina')).toBe('12,35');
    expect(cantidad('2.125')).toBe('2,125');
  });

  it('los negativos se muestran, no se esconden', () => {
    expect(cantidad('-25.000', 'bobina')).toBe('-25');
  });

  it('lo que no es un número no se convierte en cero', () => {
    expect(cantidad('')).toBe('');
    expect(cantidad(null)).toBe('');
    expect(cantidad('—')).toBe('—');
  });
});
