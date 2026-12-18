import { describe, expect, it, vi } from 'vitest';

/**
 * LO QUE APRENDIÓ DEXTER (11/12/2026): qué pide la página a Django y qué le
 * llega al quitar una lección. Ver campo/aprendizaje_de_fotos.py.
 */
const apiRequest = vi.fn();
vi.mock('$lib/api-helpers.js', () => ({ apiRequest: (...a) => apiRequest(...a) }));

const { actions, load } = await import('./+page.server.js');
const ctx = /** @type {any} */ ({ cookies: { get: () => 't' } });

/** @param {Record<string, string>} campos */
const pedido = (campos) => {
  const f = new FormData();
  for (const [k, v] of Object.entries(campos)) f.set(k, v);
  return /** @type {any} */ ({ request: { formData: async () => f }, cookies: { get: () => 't' } });
};

describe('Lo que aprendió Dexter: leer', () => {
  it('pide lo aprendido y lo pasa tal cual', async () => {
    apiRequest.mockReset();
    apiRequest.mockResolvedValue({ fotos: [{ requisito_id: 'fachada' }], correcciones: [], tope: 8 });
    const d = /** @type {any} */ (await load(ctx));
    expect(apiRequest.mock.calls[0][0]).toBe('/campo/aprendizaje-de-fotos/');
    expect(d.fotos).toHaveLength(1);
    expect(d.error).toBe('');
  });

  it('un 403 dice que es de gestión', async () => {
    apiRequest.mockReset();
    apiRequest.mockRejectedValue(Object.assign(new Error('x'), { status: 403, body: { detail: 'Hace falta gestión.' } }));
    const d = /** @type {any} */ (await load(ctx));
    expect(d.sinPermiso).toBe(true);
    expect(d.fotos).toEqual([]);
  });
});

describe('Lo que aprendió Dexter: quitar una lección', () => {
  it('le llega a ESA lección, por la ruta que ya existe', async () => {
    apiRequest.mockReset();
    apiRequest.mockResolvedValue({ retirada: true });
    const r = /** @type {any} */ (await actions.quitar(pedido({ leccion: 'lec-7' })));
    expect(apiRequest.mock.calls[0][0]).toBe('/campo/lecciones-de-foto/lec-7/retirar/');
    expect(apiRequest.mock.calls[0][1]).toEqual({ method: 'POST', body: {} });
    expect(r.hecho).toContain('Quitada');
  });

  it('sin lección no llama; un error se dice', async () => {
    apiRequest.mockReset();
    const sin = /** @type {any} */ (await actions.quitar(pedido({})));
    expect(sin.status).toBe(400);
    expect(apiRequest).not.toHaveBeenCalled();
    apiRequest.mockRejectedValue(Object.assign(new Error('x'), { status: 404, body: { detail: 'No encontrada.' } }));
    const no = /** @type {any} */ (await actions.quitar(pedido({ leccion: 'lec-7' })));
    expect(no.status).toBe(400);
    expect(no.data.error).toBeTruthy();
  });
});
