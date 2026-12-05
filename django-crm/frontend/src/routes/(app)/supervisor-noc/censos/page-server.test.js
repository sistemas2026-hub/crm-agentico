import { describe, expect, it, vi } from 'vitest';

/**
 * LOS CENSOS DE CAJA, PARA LA OFICINA (02/12/2026). Se afirma lo que atraviesa
 * formulario → acción → API: qué le llega al servidor, y qué ve la página
 * cuando la API falla. Ver campo/censo_de_caja.py.
 */
const apiRequest = vi.fn();
vi.mock('$lib/api-helpers.js', () => ({ apiRequest: (...a) => apiRequest(...a) }));

const { actions, load } = await import('./+page.server.js');
const { listaDe } = await import('$lib/server/v2/censos.js');

/** @param {Record<string, string>} campos */
const pedido = (campos) => {
  const f = new FormData();
  for (const [k, v] of Object.entries(campos)) f.set(k, v);
  return /** @type {any} */ ({ request: { formData: async () => f }, cookies: { get: () => 't' } });
};
const cookies = /** @type {any} */ ({ cookies: { get: () => 't' } });

describe('leer', () => {
  it('los censos, lo por limpiar y la configuración, contra Django', async () => {
    apiRequest.mockReset();
    apiRequest.mockImplementation(async (/** @type {string} */ ruta) => ruta.endsWith('configuracion/')
      ? { estados_que_liberan: ['Cancelado'], cajas_sin_dato: [], tiene_la_busqueda: true, disponible: true }
      : { censos: [{ id: 'c1' }], por_limpiar: [{ id: 'l1', precinto: '9429' }] });
    const d = /** @type {any} */ (await load(cookies));
    expect(apiRequest.mock.calls.map((c) => c[0]).sort()).toEqual(
      ['/campo/censos-de-caja/', '/campo/censos-de-caja/configuracion/']);
    expect(d.porLimpiar).toEqual([{ id: 'l1', precinto: '9429' }]);
    expect(d.configuracion.estados_que_liberan).toEqual(['Cancelado']);
    expect(d.error).toBe('');
  });

  //  03/12/2026, medido en producción: la lectura copiaba solo cuatro campos y
  //  la pantalla mostraba «Estados con ONU» vacío con la config cargada. Peor
  //  que verse mal: «Guardar» mandaba ese vacío y APAGABA el PON del censo.
  it('el PON y la dirección llegan a la pantalla tal como los tiene el motor', async () => {
    apiRequest.mockReset();
    apiRequest.mockImplementation(async (/** @type {string} */ ruta) => ruta.endsWith('configuracion/')
      ? { estados_que_liberan: ['Cancelado'], cajas_sin_dato: [], estados_con_onu: ['Activo', 'Suspendido'],
          umbral_de_direccion: 0, tiene_el_pon: true, tiene_la_busqueda: true, disponible: true }
      : { censos: [], por_limpiar: [] });
    const d = /** @type {any} */ (await load(cookies));
    expect(d.configuracion.estados_con_onu).toEqual(['Activo', 'Suspendido']);
    expect(d.configuracion.umbral_de_direccion).toBe(0);   // 0 es un umbral, no «sin umbral»
    expect(d.configuracion.tiene_el_pon).toBe(true);
  });

  it('sin umbral el motor manda null, y la pantalla lo recibe null', async () => {
    apiRequest.mockReset();
    apiRequest.mockImplementation(async (/** @type {string} */ ruta) => ruta.endsWith('configuracion/')
      ? { estados_que_liberan: [], cajas_sin_dato: [], umbral_de_direccion: null }
      : { censos: [], por_limpiar: [] });
    const d = /** @type {any} */ (await load(cookies));
    expect(d.configuracion.umbral_de_direccion).toBeNull();
    expect(d.configuracion.estados_con_onu).toEqual([]);
    expect(d.configuracion.tiene_el_pon).toBe(false);
  });

  it('si la API falla NO dice «nada por limpiar» callado: dice el error', async () => {
    apiRequest.mockReset();
    apiRequest.mockRejectedValue(Object.assign(new Error('x'), { status: 500, body: { detail: 'Se cayó' } }));
    const d = /** @type {any} */ (await load(cookies));
    expect(d.error).toBe('Se cayó');
    expect(d.configuracion).toBeNull();
    expect(d.errorDeConfiguracion).toBe('Se cayó');
  });
});

describe('guardar qué libera un puerto', () => {
  it('una lista por renglón o por comas, sin vacíos', () => {
    expect(listaDe('Cancelado\n Retirado ,\n\n')).toEqual(['Cancelado', 'Retirado']);
    expect(listaDe('')).toEqual([]);
  });

  it('manda las dos listas a Django', async () => {
    apiRequest.mockReset();
    apiRequest.mockResolvedValue({});
    const r = /** @type {any} */ (await actions.configuracion(pedido({
      estados_que_liberan: 'Cancelado\nRetirado', cajas_sin_dato: 'CAJA NO MARCADA' })));
    expect(apiRequest.mock.calls[0][0]).toBe('/campo/censos-de-caja/configuracion/');
    expect(apiRequest.mock.calls[0][1]).toEqual({ method: 'PUT', body: {
      estados_que_liberan: ['Cancelado', 'Retirado'], cajas_sin_dato: ['CAJA NO MARCADA'] } });
    expect(r.hecho).toMatch(/Guardado/);
  });

  it('el PON y la dirección (03/12/2026): estados con ONU y el umbral, con coma o punto', async () => {
    apiRequest.mockReset();
    apiRequest.mockResolvedValue({});
    await actions.configuracion(pedido({ estados_que_liberan: 'Cancelado', cajas_sin_dato: '',
      estados_con_onu: 'Activo\nSuspendido', umbral_de_direccion: '0,25' }));
    expect(apiRequest.mock.calls[0][1].body).toEqual({ estados_que_liberan: ['Cancelado'],
      cajas_sin_dato: [], estados_con_onu: ['Activo', 'Suspendido'], umbral_de_direccion: 0.25 });
  });

  it('el umbral vacío lo APAGA (null), y uno que no es número no llega a Django', async () => {
    apiRequest.mockReset();
    apiRequest.mockResolvedValue({});
    await actions.configuracion(pedido({ estados_que_liberan: 'Cancelado', estados_con_onu: '',
      umbral_de_direccion: ' ' }));
    expect(apiRequest.mock.calls[0][1].body.umbral_de_direccion).toBeNull();
    apiRequest.mockReset();
    for (const malo of ['abc', '1,5', '-0.1']) {
      const r = /** @type {any} */ (await actions.configuracion(pedido({ estados_que_liberan: 'Cancelado',
        umbral_de_direccion: malo })));
      expect(r.status).toBe(400);
      expect(r.data.error).toMatch(/0 y 1/);
    }
    expect(apiRequest).not.toHaveBeenCalled();
  });

  it('vaciar los estados se puede, pero dice qué significa', async () => {
    apiRequest.mockReset();
    apiRequest.mockResolvedValue({});
    const r = /** @type {any} */ (await actions.configuracion(pedido({ estados_que_liberan: '' })));
    expect(r.hecho).toMatch(/ningún puerto se libera/);
  });
});

describe('marcar limpiada', () => {
  it('la línea que se tocó, y si falla lo dice', async () => {
    apiRequest.mockReset();
    apiRequest.mockResolvedValue({});
    await actions.limpiada(pedido({ linea_id: 'l-1' }));
    expect(apiRequest.mock.calls[0][0]).toBe('/campo/censos-de-caja/lineas/l-1/limpiada/');
    apiRequest.mockReset();
    apiRequest.mockRejectedValue(Object.assign(new Error('x'), { status: 400,
      body: { detail: 'Esa línea no está por limpiar.' } }));
    const r = /** @type {any} */ (await actions.limpiada(pedido({ linea_id: 'l-1' })));
    expect(r.status).toBe(400);
    expect(r.data.error).toBe('Esa línea no está por limpiar.');
  });
});
