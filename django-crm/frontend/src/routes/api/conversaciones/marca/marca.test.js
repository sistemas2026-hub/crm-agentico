import { describe, expect, it, vi } from 'vitest';

/**
 * /api/conversaciones/marca: la huella de la cola, sin la cola (01/12/2026).
 *
 * Lo que se afirma es el EFECTO: la URL que sale al motor es LA MISMA que la
 * del load del layout más `solo_marca=1` (si difiriera, la marca sería la de
 * otra respuesta y la pantalla recargaría siempre), y que cualquier falla
 * termina en `{ marca: null }` con 200 —nunca en un error que corte el sondeo—.
 */
const { envMock } = vi.hoisted(() => ({ envMock: { PRIVATE_ASISTENTE_URL: 'http://motor:5000' } }));
vi.mock('$env/dynamic/private', () => ({ env: envMock }));
vi.mock('$lib/server/v2/tenant.js', () => ({ tenantDeLaSesion: async () => 'rapilink' }));

const { GET } = await import('./+server.js');
const { urlDeLaCola } = await import('$lib/server/v2/cola.js');

const locals = /** @type {any} */ ({ user: { id: '1' } });

describe('la marca de la cola', () => {
  it('pide al motor solo la marca, con los mismos parámetros que la cola entera', async () => {
    const urls = /** @type {string[]} */ ([]);
    const fetch = vi.fn(async (/** @type {string} */ url) => {
      urls.push(url);
      return { ok: true, status: 200, json: async () => ({ tenant: 'rapilink', marca: 'f00' }) };
    });
    const r = await GET(/** @type {any} */ ({ locals, fetch }));

    expect(urls).toHaveLength(1);
    expect(urls[0]).toBe(urlDeLaCola('http://motor:5000', 'rapilink', { soloMarca: true }));
    expect(urls[0].replace('&solo_marca=1', '')).toBe(urlDeLaCola('http://motor:5000', 'rapilink'));
    expect(await r.json()).toEqual({ marca: 'f00' });
    expect(r.headers.get('cache-control')).toBe('no-store');
  });

  it('un motor viejo (sin marca), un 500 o una excepción: { marca: null } con 200', async () => {
    for (const fetch of [
      vi.fn(async () => ({ ok: true, status: 200, json: async () => ({ tenant: 'rapilink' }) })),
      vi.fn(async () => ({ ok: false, status: 500, json: async () => ({ error: 'x' }) })),
      vi.fn(async () => { throw new Error('caído'); })
    ]) {
      const r = await GET(/** @type {any} */ ({ locals, fetch }));
      expect(r.status).toBe(200);
      expect(await r.json()).toEqual({ marca: null });
    }
  });

  it('sin sesión, 401', async () => {
    const r = await GET(/** @type {any} */ ({ locals: {}, fetch: vi.fn() }));
    expect(r.status).toBe(401);
  });
});
