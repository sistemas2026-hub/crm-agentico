import { beforeEach, describe, expect, it, vi } from 'vitest';

const apiRequest = vi.fn();
vi.mock('$lib/api-helpers.js', () => ({ apiRequest: (...a) => apiRequest(...a) }));

const { actions } = await import('./+page.server.js');

/**
 * «Que venzan en 48 h» (02/12/2026): las reservas sin plazo de una ubicación
 * pasan a vencer. Lo que el backend decide (solo las activas sin plazo de esa
 * ubicación) está en `campo/tests/test_reservas_vencen.py`; acá se mide lo que
 * SALE al backend y lo que dice la pantalla.
 */
/** @param {Record<string, string>} campos */
function evento(campos) {
  const f = new FormData();
  for (const [k, v] of Object.entries(campos)) f.set(k, v);
  return /** @type {any} */ ({ request: { formData: async () => f }, cookies: { get: () => 'token' } });
}

describe('poner plazo a las reservas sin plazo', () => {
  beforeEach(() => apiRequest.mockReset());

  it('manda la ubicación y las horas a la ruta del plazo, y dice cuántas cambiaron', async () => {
    apiRequest.mockResolvedValue({ con_plazo: 13, horas: 48 });
    const r = /** @type {any} */ (await actions.plazoReservas(evento({ ubicacion: 'u-1', horas: '48' })));
    expect(apiRequest.mock.calls[0][0]).toBe('/campo/inventario/reservas/plazo/');
    expect(apiRequest.mock.calls[0][1]).toEqual({ method: 'POST', body: { ubicacion: 'u-1', horas: 48 } });
    expect(r).toEqual({ de: 'plazo', hecho: 'Las 13 reservas vencen en 48 h. Al vencer se liberan solas.' });
  });

  it('sin reservas sin plazo, lo dice en vez de festejar un cero', async () => {
    apiRequest.mockResolvedValue({ con_plazo: 0, horas: 48 });
    const r = /** @type {any} */ (await actions.plazoReservas(evento({ ubicacion: 'u-1', horas: '48' })));
    expect(r.hecho).toBe('No había reservas sin plazo en esta ubicación.');
  });

  it('sin horas no sale nada', async () => {
    const r = /** @type {any} */ (await actions.plazoReservas(evento({ ubicacion: 'u-1' })));
    expect(r.status).toBe(400);
    expect(apiRequest).not.toHaveBeenCalled();
  });
});
