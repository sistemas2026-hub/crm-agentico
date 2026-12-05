import { describe, it, expect, vi } from 'vitest';

/**
 * El botón del resumen (01/12/2026): el salto que el motor no ve. Que el
 * autor salga de la SESIÓN y no del cuerpo, que el navegador no pueda mandar
 * el texto del resumen, que el error del motor llegue con su código y sus
 * palabras, y que sin sesión no se llegue al motor.
 */
vi.mock('$env/dynamic/private', () => ({ env: { PRIVATE_ASISTENTE_URL: 'http://motor' } }));
vi.mock('$lib/server/v2/motor-headers.js', () => ({ headersMotor: (h = {}) => h }));
vi.mock('$lib/server/v2/tenant.js', () => ({ tenantDeLaSesion: async () => 'empresa' }));
vi.mock('$lib/server/v2/autor.js', () => ({
  autorDeSesion: () => ({ autor: 'Ana', autor_usuario_id: 'u-ana' })
}));

const { POST } = await import('./+server.js');

/** @param {any} respuesta @param {number} status @param {any} [user] */
async function llamar(respuesta = { resumen: 'x' }, status = 200, user = { id: 'u-ana' }) {
  const fetch = vi.fn(async () => new Response(JSON.stringify(respuesta), { status }));
  const r = await POST(/** @type {any} */ ({
    //  Lo que mande el navegador no tiene que llegar: ni texto ni autor.
    request: { json: async () => ({ resumen: 'inventado', autor: 'Impostor' }) },
    params: { id: 'c1' }, locals: { user }, fetch
  }));
  const llamada = /** @type {any} */ (fetch.mock.calls[0]);
  return {
    r, fetch, url: llamada?.[0], init: llamada?.[1],
    body: llamada ? JSON.parse(llamada[1].body) : null,
    datos: await r.json()
  };
}

describe('POST /api/conversaciones/[id]/resumen', () => {
  it('va al motor con el autor de la sesión y SIN texto del navegador', async () => {
    const { url, init, body } = await llamar();
    expect(url).toBe('http://motor/conversaciones/c1/resumen');
    expect(init.method).toBe('POST');
    expect(body).toEqual({ tenant: 'empresa', autor: 'Ana', autor_usuario_id: 'u-ana' });
  });

  it('devuelve lo que guardó el motor, con la hora', async () => {
    const { r, datos } = await llamar({
      resumen: 'La persona reporta lentitud.', siguiente_paso: 'Revisar la ONU.',
      resumen_en: '2026-12-01T15:00:00+00:00', resumen_por: 'Ana', resumen_origen: 'persona'
    });
    expect(r.status).toBe(200);
    expect(datos.resumen_en).toBe('2026-12-01T15:00:00+00:00');
    expect(datos.resumen_por).toBe('Ana');
  });

  it('el rechazo del motor vuelve con su código y sus palabras', async () => {
    const { r, datos } = await llamar(
      { error: 'Todavía no hay conversación para resumir.' }, 422);
    expect(r.status).toBe(422);
    expect(datos.error).toBe('Todavía no hay conversación para resumir.');
  });

  it('si cambió mientras tanto, el 409 llega como 409', async () => {
    const { r } = await llamar({ error: 'cambió' }, 409);
    expect(r.status).toBe(409);
  });

  it('sin sesión no llega al motor', async () => {
    const { r, fetch } = await llamar(undefined, 200, null);
    expect(r.status).toBe(401);
    expect(fetch).not.toHaveBeenCalled();
  });
});
