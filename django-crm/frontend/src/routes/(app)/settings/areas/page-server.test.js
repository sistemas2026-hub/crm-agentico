import { describe, expect, it, vi } from 'vitest';

/**
 * ÁREAS: solo un administrador las cambia (17/12/2026). Un área decide en qué
 * columna cae cada ticket y si el importador llega a crearlo; el motor no mira
 * el rol, así que si esta puerta falta, cualquiera del equipo las borra.
 */
const areas = vi.hoisted(() => ({
  leerAreas: vi.fn(async () => ({ areas: [{ nombre: 'soporte', etiqueta: 'Soporte' }], areaPorPersona: {} })),
  crearArea: vi.fn(async () => ({ nombre: 'nueva' })),
  editarArea: vi.fn(async () => ({})),
  borrarArea: vi.fn(async () => ({}))
}));
vi.mock('$lib/server/v2/areas.js', () => areas);

const { actions, load } = await import('./+page.server.js');

/** @param {Record<string, string>} campos @param {any} locals */
const pedido = (campos, locals) => {
  const f = new FormData();
  for (const [k, v] of Object.entries(campos)) f.set(k, v);
  return /** @type {any} */ ({ request: { formData: async () => f }, locals, fetch: vi.fn() });
};

describe('Áreas: solo un administrador', () => {
  it.each(['USER', 'BODEGA', 'SUPERVISOR', 'OPERACIONES', undefined])(
    'con rol %s no se crea, edita ni borra nada',
    async (rol) => {
      const locals = { profile: { role: rol } };
      const c = /** @type {any} */ (await actions.crear(pedido({ etiqueta: 'Cobros' }, locals)));
      const e = /** @type {any} */ (await actions.editar(pedido({ nombre: 'soporte', etiqueta: 'X' }, locals)));
      const b = /** @type {any} */ (await actions.borrar(pedido({ nombre: 'soporte' }, locals)));
      expect([c.status, e.status, b.status]).toEqual([403, 403, 403]);
      expect(areas.crearArea).not.toHaveBeenCalled();
      expect(areas.editarArea).not.toHaveBeenCalled();
      expect(areas.borrarArea).not.toHaveBeenCalled();
    }
  );

  it('quien no es ADMIN vuelve a Configuración sin leer nada', async () => {
    await expect(
      load(/** @type {any} */ ({ locals: { profile: { role: 'USER' } }, fetch: vi.fn() }))
    ).rejects.toMatchObject({ status: 303, location: '/settings' });
    expect(areas.leerAreas).not.toHaveBeenCalled();
  });

  it('un ADMIN sí crea', async () => {
    const r = /** @type {any} */ (await actions.crear(pedido({ etiqueta: 'Cobros' }, { profile: { role: 'ADMIN' } })));
    expect(r.crear.ok).toBe(true);
    expect(areas.crearArea).toHaveBeenCalledOnce();
  });
});
