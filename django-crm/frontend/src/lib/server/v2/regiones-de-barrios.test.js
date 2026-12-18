import { describe, expect, it, vi } from 'vitest';

/**
 * LAS REGIONES DE LOS BARRIOS, EN CONFIGURACIÓN (12/12/2026). La lista mezcla
 * las localidades reales de la empresa (del motor) con lo que la oficina ya
 * guardó: un barrio dibujado sin clientes sincronizados también aparece.
 */
const apiRequest = vi.fn();
vi.mock('$lib/api-helpers.js', () => ({ apiRequest: (...a) => apiRequest(...a) }));

const { leerRegiones, listaDeBarrios, normalizarBarrio } = await import('./regiones-de-barrios.js');

describe('normalizarBarrio', () => {
  it('mayúsculas y sin espacios de sobra, como el backend; las tildes quedan', () => {
    expect(normalizarBarrio('  villa   sol ')).toBe('VILLA SOL');
    expect(normalizarBarrio('Viña del Rey')).toBe('VIÑA DEL REY');
    expect(normalizarBarrio(null)).toBe('');
  });
});

describe('listaDeBarrios', () => {
  const CONTORNO = [[10.9, -74.8], [10.9, -74.78], [10.88, -74.78]];

  it('une localidades y guardados sin repetir, con lo guardado de cada uno', () => {
    const l = listaDeBarrios(
      [{ localidad: 'Villa Sol', n_clientes: 300 }, { localidad: 'LAS MORAS', n_clientes: 20 }],
      [{ barrio: 'VILLA SOL', ubicacion: { lat: 10.89, lng: -74.79 }, contorno: CONTORNO },
       { barrio: 'SOLO GUARDADO', ubicacion: { lat: 10.8, lng: -74.7 }, contorno: [] }],
      { 'LAS MORAS': { lat: 10.95, lng: -74.77 } }
    );
    expect(l.map((b) => b.barrio)).toEqual(['VILLA SOL', 'LAS MORAS', 'SOLO GUARDADO']);
    expect(l[0]).toMatchObject({ n_clientes: 300, contorno: CONTORNO, ubicacion: { lat: 10.89, lng: -74.79 } });
    expect(l[1]).toMatchObject({ ubicacion: null, contorno: [], centro: { lat: 10.95, lng: -74.77 } });
    expect(l[2]).toMatchObject({ n_clientes: 0 });
  });

  it('sin localidades del motor igual lista lo guardado', () => {
    expect(listaDeBarrios([], [{ barrio: 'A', ubicacion: null, contorno: [] }], {})).toHaveLength(1);
  });
});

describe('leerRegiones', () => {
  it('pide lo guardado y los centros', async () => {
    apiRequest.mockReset();
    apiRequest.mockResolvedValue({ barrios: [{ barrio: 'A' }], centros: { A: { lat: 1, lng: 2 } } });
    const r = await leerRegiones({});
    expect(apiRequest.mock.calls[0][0]).toBe('/campo/ubicacion-de-barrio/');
    expect(r).toMatchObject({ barrios: [{ barrio: 'A' }], centros: { A: { lat: 1, lng: 2 } }, error: '', sinPermiso: false });
  });

  it('un 403 es falta de permiso; otro error se dice', async () => {
    apiRequest.mockReset();
    apiRequest.mockRejectedValue(Object.assign(new Error('x'), { status: 403, body: { detail: 'Hace falta gestión.' } }));
    expect((await leerRegiones({})).sinPermiso).toBe(true);
    apiRequest.mockReset();
    apiRequest.mockRejectedValue(Object.assign(new Error('x'), { status: 500 }));
    const r = await leerRegiones({});
    expect(r.sinPermiso).toBe(false);
    expect(r.error).toBeTruthy();
    expect(r.barrios).toEqual([]);
  });
});
