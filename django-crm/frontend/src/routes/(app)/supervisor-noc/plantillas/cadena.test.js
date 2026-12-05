/**
 * La cadena de Plantillas: formulario → acción → API, y la vuelta.
 *
 * CLAUDE.md §6: el 29/09/2026 un dato viajaba bien desde el backend, con su
 * prueba en verde, y la capa servidor del frontend lo dejaba caer. Acá se
 * afirma lo que cada acción MANDA y lo que devuelve a la pantalla.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';

const apiRequest = vi.fn();
vi.mock('$lib/api-helpers.js', () => ({ apiRequest: (/** @type {any[]} */ ...a) => apiRequest(...a) }));

const modulo = await import('./+page.server.js');
/** Las acciones devuelven datos o `fail`; el tipo generado dice `void | ...`. */
const actions = /** @type {any} */ (modulo.actions);
const load = /** @type {any} */ (modulo.load);

const cookies = { get: () => 'token' };

/** @param {Record<string, string>} campos */
const peticion = (campos) => {
  const f = new FormData();
  for (const [k, v] of Object.entries(campos)) f.set(k, v);
  return /** @type {any} */ ({ request: { formData: async () => f }, cookies });
};

/** Un error con la forma que arroja `apiRequest`. */
const httpError = (/** @type {number} */ status, /** @type {any} */ body) =>
  Object.assign(new Error(body?.error ?? 'x'), { status, body });

//  CON LLAVES, a propósito. `mockReset()` devuelve el mock, y vitest 4 toma una
//  función devuelta por `beforeEach` como LIMPIEZA y la llama al terminar la
//  prueba: una llamada más a la API simulada, que en los casos de error lanza
//  y pone en rojo una prueba cuyas afirmaciones pasaron todas. Costó cinco
//  hipótesis falsas encontrarlo (13/10/2026).
beforeEach(() => {
  apiRequest.mockReset();
});

/** Que la API falle, como falla `apiRequest`. @param {any} e */
const rechazar = (e) => apiRequest.mockRejectedValue(e);

describe('publicar', () => {
  it('manda la definición tal como la armó el editor, con nombre y labor', async () => {
    apiRequest.mockResolvedValue({ cambio: true, version: 3, ordenes_vivas: 0 });
    const definicion = { campos: [{ titulo: 'Qué se hizo', tipo: 'texto' }], evidencias: [] };

    await actions.publicar(peticion({
      id: 'abc', definicion: JSON.stringify(definicion), nombre: ' Retiro ', labor: 'trabajos'
    }));

    expect(apiRequest).toHaveBeenCalledWith(
      '/campo/plantillas/abc/publicar/',
      { method: 'POST', body: { definicion, nombre: 'Retiro', labor: 'trabajos' } },
      { cookies }
    );
  });

  it('sin nombre ni labor en el formulario, no los manda vacíos', async () => {
    //  Vacíos borrarían la labor, y la plantilla dejaría de repartirse.
    apiRequest.mockResolvedValue({ cambio: true, version: 2, ordenes_vivas: 0 });
    await actions.publicar(peticion({ id: 'abc', definicion: '{"campos":[]}' }));
    expect(apiRequest.mock.calls[0][1].body).toEqual({ definicion: { campos: [] } });
  });

  it('asuntos uno por línea y plazo vacío = sin plazo (19/10/2026)', async () => {
    apiRequest.mockResolvedValue({ cambio: false, version: 1 });
    const r = await actions.publicar(peticion({
      id: 'abc', definicion: '{"campos":[]}',
      asuntos: 'Cambio De Domicilio\n\n  Traslado  \n', plazo_dias: ''
    }));
    expect(apiRequest.mock.calls[0][1].body).toEqual({
      definicion: { campos: [] },
      asuntos: ['Cambio De Domicilio', 'Traslado'],
      plazo_dias: null
    });
    //  Se guardaron aunque el formulario del técnico no cambió: decirlo.
    expect(r.hecho).toMatch(/Guardados/);
    expect(r.hecho).toMatch(/sigue la misma versión/);
  });

  //  04/12/2026: las que nadie empezó pasan solas; se dice cuántas, y cuántas
  //  quedan atrás porque ya tenían algo escrito.
  it('dice cuántas órdenes abiertas pasaron y cuántas quedan en la anterior', async () => {
    apiRequest.mockResolvedValue({ cambio: true, version: 2, ordenes_vivas: 7,
      ordenes_movidas: 4, ordenes_en_otra_version: 3 });
    const r = await actions.publicar(peticion({ id: 'abc', definicion: '{"campos":[]}' }));
    expect(r.hecho).toContain('versión 2');
    expect(r.hecho).toContain('4 órdenes abiertas pasaron a la nueva');
    expect(r.hecho).toContain('3 siguen con la anterior porque el técnico ya las terminó');
  });

  it('nombra las respuestas que la versión nueva no acepta, por orden', async () => {
    apiRequest.mockResolvedValue({ cambio: true, version: 3, ordenes_movidas: 5,
      ordenes_en_otra_version: 0,
      respuestas_borradas: [{ numero: 575, datos: ['Contrato creado y firmado'] },
        { numero: 568, datos: ['Revisado', 'Otro'] }] });
    const r = await actions.publicar(peticion({ id: 'abc', definicion: '{"campos":[]}' }));
    expect(r.hecho).toContain('En 2 órdenes se borró una respuesta que la nueva versión no acepta');
    expect(r.hecho).toContain('#575 (Contrato creado y firmado)');
    expect(r.hecho).toContain('#568 (Revisado, Otro)');
  });

  it('una sola, en singular; y sin ninguna, no se nombran', async () => {
    apiRequest.mockResolvedValue({ cambio: true, version: 2, ordenes_movidas: 1,
      ordenes_en_otra_version: 0 });
    let r = await actions.publicar(peticion({ id: 'abc', definicion: '{"campos":[]}' }));
    expect(r.hecho).toContain('1 orden abierta pasó a la nueva');
    expect(r.hecho).not.toContain('siguen');
    expect(r.hecho).not.toContain('se borró');
    apiRequest.mockResolvedValue({ cambio: true, version: 2, ordenes_movidas: 0,
      ordenes_en_otra_version: 0 });
    r = await actions.publicar(peticion({ id: 'abc', definicion: '{"campos":[]}' }));
    expect(r.hecho).not.toMatch(/pas(ó|aron)/);
  });

  it('sin cambios lo dice, en vez de anunciar una versión que no existe', async () => {
    apiRequest.mockResolvedValue({ cambio: false, version: 1 });
    const r = await actions.publicar(peticion({ id: 'abc', definicion: '{"campos":[]}' }));
    expect(r.hecho).toMatch(/No había cambios/);
  });

  it('sin cambios, igual dice si pasaron órdenes que habían quedado atrás (04/12/2026)', async () => {
    apiRequest.mockResolvedValue({ cambio: false, version: 10, ordenes_movidas: 2,
      ordenes_en_otra_version: 0, respuestas_borradas: [] });
    const r = await actions.publicar(peticion({ id: 'abc', definicion: '{"campos":[]}' }));
    expect(r.hecho).toMatch(/No había cambios/);
    expect(r.hecho).toContain('2 órdenes abiertas pasaron a la versión 10');
  });

  it('el error llega como FRASE, no como el código', async () => {
    //  apiRequest pone el código en `message`; la frase vive en body.detalle.
    rechazar(httpError(400, {
      error: 'FALTAN_OPCIONES', detalle: '«Resultado» necesita al menos dos opciones.'
    }));
    const r = await actions.publicar(peticion({ id: 'abc', definicion: '{"campos":[]}' }));
    expect(r.status).toBe(400);
    expect(r.data.error).toBe('«Resultado» necesita al menos dos opciones.');
    expect(r.data.error).not.toContain('FALTAN_OPCIONES');
  });

  it('una plantilla que no se edita dice POR QUÉ', async () => {
    rechazar(httpError(409, {
      error: 'NO_EDITABLE', detalle: 'Tiene cosas que el editor no maneja.',
      por_que_no: ["«Ok» es de tipo 'booleano'"]
    }));
    const r = await actions.publicar(peticion({ id: 'abc', definicion: '{"campos":[]}' }));
    expect(r.status).toBe(409);
    expect(r.data.error).toContain('booleano');
  });

  it('una definición rota no llega al backend', async () => {
    const r = await actions.publicar(peticion({ id: 'abc', definicion: '{no es json' }));
    expect(r.status).toBe(400);
    expect(apiRequest).not.toHaveBeenCalled();
  });
});

describe('adoptar y crear', () => {
  it('adoptar manda el código del catálogo y devuelve qué abrir', async () => {
    apiRequest.mockResolvedValue({ id: 'nuevo', nombre: 'Retiro de equipos' });
    const r = await actions.adoptar(peticion({ base: 'retiro_equipos' }));
    expect(apiRequest).toHaveBeenCalledWith(
      '/campo/plantillas/', { method: 'POST', body: { base: 'retiro_equipos' } }, { cookies });
    expect(r.abrir).toBe('nuevo');
  });

  it('crear manda nombre, labor, asuntos y plazo, y abre la nueva (21/10/2026)', async () => {
    apiRequest.mockResolvedValue({ id: 'nueva', nombre: 'Traslado', asuntos: ['A', 'B'] });
    const definicion = { campos: [{ titulo: 'Qué se hizo', tipo: 'texto' }], evidencias: [] };
    const r = await actions.crear(peticion({
      definicion: JSON.stringify(definicion), nombre: ' Traslado ', labor: 'correctivo',
      asuntos: 'Cambio De Domicilio\n\n  Traslado  \n', plazo_dias: '3'
    }));
    expect(apiRequest).toHaveBeenCalledWith(
      '/campo/plantillas/',
      { method: 'POST', body: {
        nombre: 'Traslado', labor: 'correctivo', definicion,
        asuntos: ['Cambio De Domicilio', 'Traslado'], plazo_dias: 3
      } },
      { cookies }
    );
    expect(r.abrir).toBe('nueva');
    expect(r.hecho).toContain('con 2 asuntos');
  });

  it('crear sin asuntos ni plazo en el formulario no los manda', async () => {
    apiRequest.mockResolvedValue({ id: 'nueva', nombre: 'Traslado', asuntos: [] });
    const r = await actions.crear(peticion({
      definicion: '{"campos":[]}', nombre: 'Traslado', labor: ''
    }));
    expect(apiRequest.mock.calls[0][1].body).toEqual({
      nombre: 'Traslado', labor: '', definicion: { campos: [] }
    });
    expect(r.hecho).not.toContain('asunto');
  });

  it('un asunto sin labor llega como la frase del backend', async () => {
    rechazar(httpError(400, {
      error: 'ASUNTOS_SIN_LABOR', detalle: 'Elegi la labor antes de ponerle asuntos.' }));
    const r = await actions.crear(peticion({
      definicion: '{"campos":[]}', nombre: 'X', labor: '', asuntos: 'Traslado'
    }));
    expect(r.status).toBe(400);
    expect(r.data.error).toContain('Elegi la labor');
  });

  it('un 403 de gestión llega con su texto y su estado', async () => {
    rechazar(httpError(403, {
      detail: 'Para armar cuadrillas hace falta un rol de gestion.' }));
    const r = await actions.adoptar(peticion({ base: 'retiro_equipos' }));
    expect(r.status).toBe(403);
    expect(r.data.error).toContain('rol de gestion');
  });
});

describe('load', () => {
  it('abre la plantilla de ?editar y no rompe la lista si esa falla', async () => {
    apiRequest.mockImplementation((/** @type {string} */ ruta) => {
      if (ruta === '/campo/plantillas/') return Promise.resolve({ propias: [{ id: 'x' }], catalogo: [] });
      throw httpError(404, { detail: 'No existe.' });
    });
    const d = await load(/** @type {any} */ ({
      url: new URL('http://x/supervisor-noc/plantillas?editar=otra'), cookies }));
    expect(d.propias).toHaveLength(1);
    expect(d.edicion).toBeNull();
    expect(d.edicionError).toBe('No existe.');
  });
});
