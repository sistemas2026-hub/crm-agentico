import { describe, expect, it, vi } from 'vitest';

/**
 * BARRIOS EN EL MAPA (11/12/2026). Lo que la página pide a Django y lo que ve
 * cuando no puede. Ver campo/mapa_de_tickets.py.
 */
const apiRequest = vi.fn();
vi.mock('$lib/api-helpers.js', () => ({ apiRequest: (...a) => apiRequest(...a) }));

const { load } = await import('./+page.server.js');
const ctx = /** @type {any} */ ({ cookies: { get: () => 't' } });

describe('Barrios en el mapa: leer', () => {
  it('pide el mapa de tickets y lo pasa tal cual', async () => {
    apiRequest.mockReset();
    apiRequest.mockResolvedValue({ puntos: [{ tipo: 'en_espera', barrio: 'VILLA ESTADIO', lat: 10.9, lng: -74.8 }],
                                   barrios: [{ barrio: 'VILLA ESTADIO', en_espera: 1, despachados: 0 }] });
    const d = /** @type {any} */ (await load(ctx));
    expect(apiRequest.mock.calls[0][0]).toBe('/campo/mapa-de-tickets/');
    expect(d.puntos).toHaveLength(1);
    expect(d.barrios[0].barrio).toBe('VILLA ESTADIO');
    expect(d.error).toBe('');
  });

  it('un 403 dice que es de gestión; otro error, que no se pudo leer', async () => {
    apiRequest.mockReset();
    apiRequest.mockRejectedValue(Object.assign(new Error('x'), { status: 403, body: { detail: 'Hace falta gestión.' } }));
    const no = /** @type {any} */ (await load(ctx));
    expect(no.sinPermiso).toBe(true);
    expect(no.puntos).toEqual([]);
    apiRequest.mockReset();
    apiRequest.mockRejectedValue(Object.assign(new Error('x'), { status: 500 }));
    const roto = /** @type {any} */ (await load(ctx));
    expect(roto.sinPermiso).toBe(false);
    expect(roto.error).toBeTruthy();
  });
});
