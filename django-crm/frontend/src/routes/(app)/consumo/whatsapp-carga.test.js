import { describe, expect, it, vi } from 'vitest';

/**
 * Consumo: el uso de WhatsApp viaja como PROMESA y la pantalla no lo espera
 * (01/12/2026, CLAUDE.md §3.4). Sale a Meta: con el motor colgado en esa
 * lectura, la pantalla carga igual.
 */
const { envMock } = vi.hoisted(() => ({ envMock: { PRIVATE_ASISTENTE_URL: 'http://motor' } }));
vi.mock('$env/dynamic/private', () => ({ env: envMock }));
vi.mock('$lib/server/v2/tenant.js', () => ({ tenantDeLaSesion: async () => 'empresa-uno' }));

const { load } = await import('./+page.server.js');

const ctx = (/** @type {any} */ fetch) =>
  /** @type {any} */ ({ locals: { profile: { role: 'ADMIN' } }, fetch });

describe('Consumo: WhatsApp en el mes', () => {
  it('con la lectura de WhatsApp colgada, la pantalla carga igual', async () => {
    const fetch = vi.fn((/** @type {string} */ url) => (url.includes('/consumo/whatsapp')
      ? new Promise(() => {})
      : Promise.resolve({ ok: true, json: async () => ({ estado: 'sin_tarifa' }) })));
    const d = /** @type {any} */ (await load(ctx(fetch)));
    expect(d.consumo).toEqual({ estado: 'sin_tarifa' });
    expect(d.whatsapp).toBeInstanceOf(Promise);
  });

  it('pide la ruta del motor con la empresa, y entrega lo que contesta', async () => {
    const urls = /** @type {string[]} */ ([]);
    const fetch = vi.fn(async (/** @type {string} */ url) => {
      urls.push(url);
      return { ok: true, json: async () => (url.includes('/consumo/whatsapp') ? { meta: { disponible: false } } : {}) };
    });
    const d = /** @type {any} */ (await load(ctx(fetch)));
    expect(urls).toContain('http://motor/consumo/whatsapp?tenant=empresa-uno');
    expect(await d.whatsapp).toEqual({ meta: { disponible: false } });
  });

  it('si el motor falla, null (la sección dice que no hay dato, no muestra ceros)', async () => {
    const fetch = vi.fn(async (/** @type {string} */ url) => (url.includes('/consumo/whatsapp')
      ? { ok: false, json: async () => ({ error: 'x' }) }
      : { ok: true, json: async () => ({}) }));
    const d = /** @type {any} */ (await load(ctx(fetch)));
    expect(await d.whatsapp).toBe(null);
  });
});
