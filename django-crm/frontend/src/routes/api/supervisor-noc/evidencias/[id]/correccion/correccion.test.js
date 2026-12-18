/**
 * La ruta del modo entrenamiento (05/12/2026): qué deja pasar al backend y qué
 * no. Mismas puertas que `probar-instruccion`.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('$env/dynamic/private', () => ({ env: { PRIVATE_DJANGO_API_URL: 'http://backend:8000' } }));
vi.mock('$env/dynamic/public', () => ({ env: {} }));

const { POST } = await import('./+server.js');

const ID = '0b6f5a2e-1c3d-4e5f-8a9b-0c1d2e3f4a5b';
const cookies = { get: (/** @type {string} */ k) => (k === 'jwt_access' ? 'tok' : undefined) };
/** @param {any} cuerpo */
const evento = (cuerpo, rol = 'SUPERVISOR', id = ID) => /** @type {any} */ ({
  params: { id },
  cookies,
  locals: { user: { id: 'u' }, profile: { role: rol } },
  request: new Request('http://x', { method: 'POST', body: JSON.stringify(cuerpo) })
});

const fetchOriginal = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = fetchOriginal;
});

describe('corrección de una foto', () => {
  it('manda al backend SOLO el veredicto y la razón, y devuelve su respuesta tal cual', async () => {
    const llamadas = /** @type {any[]} */ ([]);
    globalThis.fetch = /** @type {any} */ (vi.fn(async (url, init) => {
      llamadas.push({ url, init });
      return new Response(JSON.stringify({ correccion: { veredicto: 'bien' } }), { status: 200 });
    }));
    const r = await POST(evento({ veredicto: 'bien', razon: 'cables normales', extra: 'no' }));
    expect(r.status).toBe(200);
    expect(llamadas[0].url).toBe(`http://backend:8000/api/campo/evidencias/${ID}/correccion/`);
    expect(JSON.parse(llamadas[0].init.body)).toEqual({ veredicto: 'bien', razon: 'cables normales' });
    expect(llamadas[0].init.headers.Authorization).toBe('Bearer tok');
  });

  it('quien no gestiona no llega al backend', async () => {
    globalThis.fetch = /** @type {any} */ (vi.fn());
    expect((await POST(evento({ veredicto: 'bien' }, 'USER'))).status).toBe(403);
    expect(globalThis.fetch).not.toHaveBeenCalled();
  });

  it('un id que no es un UUID no se convierte en otra ruta', async () => {
    globalThis.fetch = /** @type {any} */ (vi.fn());
    expect((await POST(evento({ veredicto: 'bien' }, 'ADMIN', '../../otra'))).status).toBe(404);
    expect(globalThis.fetch).not.toHaveBeenCalled();
  });

  it('un 409 del backend (no hay qué corregir) llega igual a la pantalla', async () => {
    globalThis.fetch = /** @type {any} */ (vi.fn(async () =>
      new Response(JSON.stringify({ detalle: 'El evaluador todavía no miró esta foto' }), { status: 409 })));
    const r = await POST(evento({ veredicto: 'mal' }));
    expect(r.status).toBe(409);
    expect((await r.json()).detalle).toContain('todavía no miró');
  });
});
