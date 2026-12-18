import { describe, expect, it, vi } from 'vitest';
import { readFileSync } from 'node:fs';

/**
 * «Aprobar y ejecutar» en la Bandeja (17/12/2026). Quién puede lo decide el
 * motor (nucleo/canales/api.py, `_no_puede_aprobar`): un jefe o quien tomó la
 * conversación. Para eso este proxy le manda el rol y el usuario de la SESIÓN,
 * nunca lo que diga el navegador. Y la página le muestra a la persona el «no».
 */
vi.mock('$env/dynamic/private', () => ({ env: { PRIVATE_ASISTENTE_URL: 'http://motor' } }));
vi.mock('$lib/server/v2/tenant.js', () => ({ tenantDeLaSesion: async () => 'empresa-uno' }));
vi.mock('$lib/server/v2/motor-headers.js', () => ({ headersMotor: () => ({}) }));

const { POST } = await import('./+server.js');

/** @param {any} locals */
const pedir = async (locals) => {
  const fetchFalso = vi.fn(async (/** @type {string} */ _u, /** @type {any} */ _o) => ({
    status: 200,
    json: async () => ({ estado: 'aprobada' })
  }));
  await POST(/** @type {any} */ ({ locals, fetch: fetchFalso, params: { id: 'c1', accion: 'a1' } }));
  return fetchFalso.mock.calls.length ? JSON.parse(fetchFalso.mock.calls[0][1].body) : null;
};

describe('el proxy de aprobar le dice al motor quién aprueba', () => {
  it('manda el rol y el usuario de la sesión', async () => {
    const cuerpo = await pedir({
      user: { id: 'u-ana', name: 'Ana', email: 'ana@x.co' },
      profile: { role: 'BODEGA' }
    });
    expect(cuerpo).toMatchObject({ tenant: 'empresa-uno', autor_rol: 'BODEGA', autor_usuario_id: 'u-ana' });
    expect(cuerpo.revisado_por).toBeTruthy();
  });

  it('un perfil sin rol viaja como USER, nunca como jefe', async () => {
    const cuerpo = await pedir({ user: { id: 'u1', name: 'X', email: 'x@x.co' }, profile: {} });
    expect(cuerpo.autor_rol).toBe('USER');
  });

  it('sin sesión no llega al motor', async () => {
    expect(await pedir({})).toBeNull();
  });
});

describe('la página le muestra a la persona por qué no se aprobó', () => {
  const pagina = readFileSync(
    new URL('../../../../../../(app)/conversaciones/[id]/+page.svelte', import.meta.url),
    'utf-8'
  );
  it('aprobarAccion devuelve el error del motor en vez de tragárselo', () => {
    const cuerpo = pagina.slice(pagina.indexOf('async function aprobarAccion')).slice(0, 1600);
    expect(cuerpo).toMatch(/if \(!resp\.ok\)/);
    expect(cuerpo).toMatch(/cuerpo\?\.error/);
    expect(cuerpo).toMatch(/return aviso;/);
  });
});
