/**
 * Las rutas de las lecciones de las fotos (05/12/2026): qué dejan pasar al
 * backend y qué no. Se prueban las cuatro rutas de verdad —no solo la función
 * que comparten—: lo que importa es a qué dirección sale cada una y con qué
 * cuerpo.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('$env/dynamic/private', () => ({ env: { PRIVATE_DJANGO_API_URL: 'http://backend:8000' } }));
vi.mock('$env/dynamic/public', () => ({ env: {} }));

const probar = await import('../../../routes/api/supervisor-noc/evidencias/[id]/leccion/probar/+server.js');
const guardar = await import('../../../routes/api/supervisor-noc/evidencias/[id]/leccion/+server.js');
const retirar = await import('../../../routes/api/supervisor-noc/lecciones-de-foto/[id]/retirar/+server.js');
const listar = await import('../../../routes/api/supervisor-noc/ordenes/[id]/lecciones-de-foto/+server.js');

const ID = '0b6f5a2e-1c3d-4e5f-8a9b-0c1d2e3f4a5b';
const cookies = { get: (/** @type {string} */ k) => (k === 'jwt_access' ? 'tok' : undefined) };
/** @param {any} [cuerpo] */
const evento = (cuerpo, rol = 'SUPERVISOR', id = ID) => /** @type {any} */ ({
  params: { id },
  cookies,
  locals: { user: { id: 'u' }, profile: { role: rol } },
  request: new Request('http://x', cuerpo === undefined
    ? { method: 'POST' }
    : { method: 'POST', body: typeof cuerpo === 'string' ? cuerpo : JSON.stringify(cuerpo) })
});

const fetchOriginal = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = fetchOriginal;
});

/** @param {any} respuesta @param {number} [status] */
function backend(respuesta, status = 200) {
  const llamadas = /** @type {any[]} */ ([]);
  globalThis.fetch = /** @type {any} */ (vi.fn(async (url, init) => {
    llamadas.push({ url, init });
    return new Response(JSON.stringify(respuesta), { status });
  }));
  return llamadas;
}

describe('las lecciones de las fotos: lo que llega al backend', () => {
  it('probar manda SOLO el veredicto y la razón', async () => {
    const llamadas = backend({ se_puede_guardar: true, pase: 'p' });
    const r = await probar.POST(evento({ veredicto: 'bien', razon: 'cables normales', pase: 'colado' }));
    expect(r.status).toBe(200);
    expect(llamadas[0].url).toBe(`http://backend:8000/api/campo/evidencias/${ID}/leccion/probar/`);
    expect(JSON.parse(llamadas[0].init.body)).toEqual({ veredicto: 'bien', razon: 'cables normales' });
    expect(llamadas[0].init.headers.Authorization).toBe('Bearer tok');
    expect(llamadas[0].init.signal).toBeInstanceOf(AbortSignal);
  });

  it('guardar manda SOLO el pase: ni el veredicto ni el texto viajan desde la pantalla', async () => {
    const llamadas = backend({ guardada: true });
    await guardar.POST(evento({ pase: 'firmado', veredicto: 'bien', razon: 'otra cosa' }));
    expect(llamadas[0].url).toBe(`http://backend:8000/api/campo/evidencias/${ID}/leccion/`);
    expect(JSON.parse(llamadas[0].init.body)).toEqual({ pase: 'firmado' });
  });

  it('quitar y listar no llevan cuerpo y van a su ruta', async () => {
    const llamadas = backend({ lecciones: [] });
    await retirar.POST(evento());
    await listar.GET(evento());
    expect(llamadas[0].url).toBe(`http://backend:8000/api/campo/lecciones-de-foto/${ID}/retirar/`);
    expect(llamadas[0].init.method).toBe('POST');
    expect(llamadas[0].init.body).toBeUndefined();
    expect(llamadas[1].url).toBe(`http://backend:8000/api/campo/trabajos/${ID}/lecciones-de-foto/`);
    expect(llamadas[1].init.method).toBe('GET');
  });

  it('lo que el backend niega llega igual a la pantalla, con su texto', async () => {
    backend({ error: 'CAMBIARON', detalle: 'Las lecciones de esta foto cambiaron' }, 409);
    const r = await guardar.POST(evento({ pase: 'viejo' }));
    expect(r.status).toBe(409);
    expect((await r.json()).detalle).toContain('cambiaron');
  });
});

describe('las lecciones de las fotos: las puertas', () => {
  /** @type {[string, () => any][]} */
  const RUTAS = [
    ['probar', () => probar.POST],
    ['guardar', () => guardar.POST],
    ['quitar', () => retirar.POST],
    ['listar', () => listar.GET]
  ];

  it.each(RUTAS)('%s: quien no gestiona no llega al backend', async (_n, ruta) => {
    globalThis.fetch = /** @type {any} */ (vi.fn());
    expect((await ruta()(evento({ pase: 'p' }, 'USER'))).status).toBe(403);
    expect(globalThis.fetch).not.toHaveBeenCalled();
  });

  it.each(RUTAS)('%s: un id que no es un UUID no se convierte en otra ruta', async (_n, ruta) => {
    globalThis.fetch = /** @type {any} */ (vi.fn());
    expect((await ruta()(evento({ pase: 'p' }, 'ADMIN', '../../otra'))).status).toBe(404);
    expect(globalThis.fetch).not.toHaveBeenCalled();
  });

  it('un cuerpo que no es JSON no sale', async () => {
    globalThis.fetch = /** @type {any} */ (vi.fn());
    expect((await probar.POST(evento('esto no es json'))).status).toBe(400);
    expect((await guardar.POST(evento('tampoco'))).status).toBe(400);
    expect(globalThis.fetch).not.toHaveBeenCalled();
  });

  it('si el backend no contesta a tiempo, dice que no se guardó nada', async () => {
    globalThis.fetch = /** @type {any} */ (vi.fn(async () => {
      throw Object.assign(new Error('vencio'), { name: 'TimeoutError' });
    }));
    const r = await probar.POST(evento({ veredicto: 'bien', razon: 'cables normales' }));
    expect(r.status).toBe(504);
    expect((await r.json()).detalle).toContain('No se guardó nada');
    expect(r.headers.get('cache-control')).toBe('no-store');
  });

  it('pero si era GUARDAR o QUITAR no afirma que no se hizo: no se sabe', async () => {
    globalThis.fetch = /** @type {any} */ (vi.fn(async () => {
      throw Object.assign(new Error('vencio'), { name: 'TimeoutError' });
    }));
    for (const r of [await guardar.POST(evento({ pase: 'p' })), await retirar.POST(evento())]) {
      const d = await r.json();
      expect(r.status).toBe(504);
      expect(d.detalle).toContain('No se sabe si quedó hecho');
      expect(d.detalle).not.toContain('No se guardó nada');
    }
  });

  it('el examen espera más que las demás: su plazo cubre el del backend', async () => {
    //  El backend mira esta foto (hasta 60 s) y después da 90 s al examen. Con
    //  el plazo corto, la pantalla diría «tardó demasiado» con el examen andando.
    const plazos = vi.spyOn(AbortSignal, 'timeout');
    try {
      backend({ se_puede_guardar: false, pase: null });
      await probar.POST(evento({ veredicto: 'bien', razon: 'cables normales' }));
      await guardar.POST(evento({ pase: 'p' }));
      await retirar.POST(evento());
      await listar.GET(evento());
      expect(plazos.mock.calls.map((c) => c[0])).toEqual([170_000, 20_000, 20_000, 20_000]);
      expect(170_000).toBeGreaterThan((60 + 90) * 1000);
    } finally {
      plazos.mockRestore();
    }
  });

  it('nada de esto se queda en la caché del navegador', async () => {
    backend({ por_foto: {}, tope: 8 });
    expect((await listar.GET(evento())).headers.get('cache-control')).toBe('no-store');
  });
});
