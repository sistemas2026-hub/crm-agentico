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

describe('Barrios en el mapa: la ubicación de un barrio', () => {
  /** @param {Record<string, string>} campos */
  const pedido = (campos) => {
    const f = new FormData();
    for (const [k, v] of Object.entries(campos)) f.set(k, v);
    return /** @type {any} */ ({ request: { formData: async () => f }, cookies: { get: () => 't' } });
  };

  it('«lat, lng» le llega al barrio, como números', async () => {
    const { actions } = await import('./+page.server.js');
    apiRequest.mockReset();
    apiRequest.mockResolvedValue({ barrio: 'LAS MORAS', ubicacion: { lat: 10.95, lng: -74.77 } });
    const r = /** @type {any} */ (await actions.ubicar(pedido({ barrio: 'LAS MORAS', coordenadas: ' 10.95 , -74.77 ' })));
    expect(apiRequest.mock.calls[0][0]).toBe('/campo/ubicacion-de-barrio/');
    expect(apiRequest.mock.calls[0][1]).toEqual({ method: 'PUT', body: { barrio: 'LAS MORAS', lat: 10.95, lng: -74.77 } });
    expect(r.hecho).toContain('LAS MORAS');
  });

  it('lo que no son dos números no llama; «Quitar» la quita', async () => {
    const { actions } = await import('./+page.server.js');
    apiRequest.mockReset();
    const mal = /** @type {any} */ (await actions.ubicar(pedido({ barrio: 'LAS MORAS', coordenadas: 'por la iglesia' })));
    expect(mal.status).toBe(400);
    expect(apiRequest).not.toHaveBeenCalled();
    apiRequest.mockResolvedValue({ barrio: 'LAS MORAS', ubicacion: null });
    await actions.ubicar(pedido({ barrio: 'LAS MORAS', quitar: 'si' }));
    expect(apiRequest.mock.calls[0][1]).toEqual({ method: 'PUT', body: { barrio: 'LAS MORAS', lat: null, lng: null } });
  });
});
