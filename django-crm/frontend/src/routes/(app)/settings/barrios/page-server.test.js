import { describe, expect, it, vi } from 'vitest';

/**
 * BARRIOS EN EL MAPA, EN CONFIGURACIÓN (12/12/2026; nació en Supervisor el
 * 11/12). Lo que la página pide y lo que ve cuando no puede. Solo regiones:
 * ningún punto de cliente viaja a esta pantalla.
 */
const apiRequest = vi.fn();
vi.mock('$lib/api-helpers.js', () => ({ apiRequest: (...a) => apiRequest(...a) }));
const leerLocalidades = vi.fn();
vi.mock('$lib/server/v2/cuadrillas.js', () => ({ leerLocalidades: (...a) => leerLocalidades(...a) }));

const { load } = await import('./+page.server.js');
const ctx = /** @type {any} */ ({ cookies: { get: () => 't' }, locals: {}, fetch: () => {} });

describe('Barrios en el mapa: leer', () => {
  it('une las localidades reales con lo guardado, sin puntos de clientes', async () => {
    apiRequest.mockReset();
    apiRequest.mockResolvedValue({ barrios: [{ barrio: 'VILLA SOL', ubicacion: { lat: 10.89, lng: -74.79 }, contorno: [] }],
                                   centros: { 'LAS MORAS': { lat: 10.95, lng: -74.77 } } });
    leerLocalidades.mockResolvedValue({ localidades: [{ localidad: 'LAS MORAS', n_clientes: 5 }], error: false });
    const d = /** @type {any} */ (await load(ctx));
    expect(apiRequest.mock.calls[0][0]).toBe('/campo/ubicacion-de-barrio/');
    expect(d.barrios.map((/** @type {any} */ b) => b.barrio)).toEqual(['LAS MORAS', 'VILLA SOL']);
    expect(d.puntos).toBeUndefined();
    expect(d.error).toBe('');
  });

  it('un 403 dice que es de gestión; otro error, que no se pudo leer', async () => {
    leerLocalidades.mockResolvedValue({ localidades: [], error: false });
    apiRequest.mockReset();
    apiRequest.mockRejectedValue(Object.assign(new Error('x'), { status: 403, body: { detail: 'Hace falta gestión.' } }));
    const no = /** @type {any} */ (await load(ctx));
    expect(no.sinPermiso).toBe(true);
    apiRequest.mockReset();
    apiRequest.mockRejectedValue(Object.assign(new Error('x'), { status: 500 }));
    const roto = /** @type {any} */ (await load(ctx));
    expect(roto.sinPermiso).toBe(false);
    expect(roto.error).toBeTruthy();
  });

  it('sin las localidades del motor lo dice, y lista igual lo guardado', async () => {
    apiRequest.mockReset();
    apiRequest.mockResolvedValue({ barrios: [{ barrio: 'VILLA SOL', ubicacion: null, contorno: [] }], centros: {} });
    leerLocalidades.mockResolvedValue({ localidades: [], error: true });
    const d = /** @type {any} */ (await load(ctx));
    expect(d.sinLocalidades).toBe(true);
    expect(d.barrios).toHaveLength(1);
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

describe('Barrios en el mapa: el dibujo del barrio', () => {
  /** @param {Record<string, string>} campos */
  const pedido = (campos) => {
    const f = new FormData();
    for (const [k, v] of Object.entries(campos)) f.set(k, v);
    return /** @type {any} */ ({ request: { formData: async () => f }, cookies: { get: () => 't' } });
  };
  const DIBUJO = [[10.9, -74.8], [10.9, -74.78], [10.88, -74.78]];

  it('el contorno dibujado le llega al barrio', async () => {
    const { actions } = await import('./+page.server.js');
    apiRequest.mockReset();
    apiRequest.mockResolvedValue({ barrio: 'VILLA SOL', contorno: DIBUJO });
    const r = /** @type {any} */ (await actions.dibujar(pedido({ barrio: 'VILLA SOL', contorno: JSON.stringify(DIBUJO) })));
    expect(apiRequest.mock.calls[0][1]).toEqual({ method: 'PUT', body: { barrio: 'VILLA SOL', contorno: DIBUJO } });
    expect(r.hecho).toContain('VILLA SOL');
  });

  it('con menos de 3 puntos o algo que no se entiende no llama; «Borrar el dibujo» lo borra', async () => {
    const { actions } = await import('./+page.server.js');
    apiRequest.mockReset();
    for (const contorno of [JSON.stringify(DIBUJO.slice(0, 2)), 'no es json']) {
      const no = /** @type {any} */ (await actions.dibujar(pedido({ barrio: 'VILLA SOL', contorno })));
      expect(no.status).toBe(400);
    }
    expect(apiRequest).not.toHaveBeenCalled();
    apiRequest.mockResolvedValue({ barrio: 'VILLA SOL', contorno: [] });
    await actions.dibujar(pedido({ barrio: 'VILLA SOL', borrar: 'si' }));
    expect(apiRequest.mock.calls[0][1]).toEqual({ method: 'PUT', body: { barrio: 'VILLA SOL', contorno: [] } });
  });
});
