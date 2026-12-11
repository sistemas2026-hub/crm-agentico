import { describe, expect, it, vi } from 'vitest';

/**
 * INSTALACIONES: volver a pedir que el cliente de un contrato se cree en el
 * proveedor (25/11/2026). La acción atraviesa formulario → acción → API: lo
 * que se afirma es a qué contrato le llega el pedido, no que la función exista.
 */
const apiRequest = vi.fn();
vi.mock('$lib/api-helpers.js', () => ({ apiRequest: (...a) => apiRequest(...a) }));

const { actions, load } = await import('./+page.server.js');

/** @param {Record<string, string>} campos */
const pedido = (campos) => {
  const f = new FormData();
  for (const [k, v] of Object.entries(campos)) f.set(k, v);
  return /** @type {any} */ ({ request: { formData: async () => f }, cookies: { get: () => 'token' } });
};

describe('Instalaciones: crear al cliente en el proveedor', () => {
  it('el pedido le llega al contrato de ESA fila, no a la solicitud', async () => {
    apiRequest.mockReset();
    apiRequest.mockResolvedValue({ contrato: { estado: 'firmado', alta: { estado: 'pedida' } } });

    const r = /** @type {any} */ (await actions.crearEnElIsp(pedido({ id: 'sol-1', contrato: 'con-9' })));

    expect(apiRequest).toHaveBeenCalledTimes(1);
    expect(apiRequest.mock.calls[0][0]).toBe('/campo/contratos/con-9/crear-en-el-isp/');
    expect(apiRequest.mock.calls[0][1]).toEqual({ method: 'POST', body: {} });
    expect(r).toEqual({ altaPedida: true, id: 'sol-1', alta: { estado: 'pedida' }, estado: 'firmado' });
  });

  it('sin contrato no se pide nada', async () => {
    apiRequest.mockReset();

    const r = /** @type {any} */ (await actions.crearEnElIsp(pedido({ id: 'sol-1' })));

    expect(r.status).toBe(400);
    expect(apiRequest).not.toHaveBeenCalled();
  });

  it('GESTIÓN DICE QUE SÍ QUEDÓ: viaja el número del cliente, al contrato de esa fila', async () => {
    apiRequest.mockReset();
    apiRequest.mockResolvedValue({ contrato: { estado: 'en_el_isp' } });

    const r = /** @type {any} */ (await actions.resolverAlta(
      pedido({ id: 'sol-1', contrato: 'con-9', quedo: 'si', id_cliente: ' 9020 ' })));

    expect(apiRequest.mock.calls[0][0]).toBe('/campo/contratos/con-9/resolver-alta/');
    expect(apiRequest.mock.calls[0][1]).toEqual({ method: 'POST', body: { quedo_creado: true, id_cliente: '9020' } });
    expect(r).toEqual({ altaResuelta: true, id: 'sol-1', estado: 'en_el_isp' });
  });

  it('GESTIÓN DICE QUE NO QUEDÓ: viaja un «no» de verdad, sin número', async () => {
    apiRequest.mockReset();
    apiRequest.mockResolvedValue({ contrato: { estado: 'firmado' } });

    await actions.resolverAlta(pedido({ id: 'sol-1', contrato: 'con-9', quedo: 'no', id_cliente: '123' }));

    expect(apiRequest.mock.calls[0][1]).toEqual({ method: 'POST', body: { quedo_creado: false } });
  });

  it('UN FORMULARIO A MEDIAS NO SE LEE COMO «NO QUEDÓ»', async () => {
    //  Sin decir sí o no, o con un «sí» sin número, no se manda nada: un «no»
    //  por descuido liberaría el contrato para crear OTRO cliente.
    for (const campos of [
      { id: 'sol-1', contrato: 'con-9' },
      { id: 'sol-1', contrato: 'con-9', quedo: 'quizas' },
      { id: 'sol-1', contrato: 'con-9', quedo: 'si', id_cliente: '   ' },
      { id: 'sol-1', quedo: 'no' }
    ]) {
      apiRequest.mockReset();
      const r = /** @type {any} */ (await actions.resolverAlta(pedido(campos)));
      expect(r.status).toBe(400);
      expect(apiRequest).not.toHaveBeenCalled();
    }
  });

  it('lo que el servidor rechaza llega a la pantalla con su motivo', async () => {
    apiRequest.mockReset();
    apiRequest.mockRejectedValue(Object.assign(new Error('El cliente ya se está creando. Espera a que termine.'), { status: 409 }));

    const r = /** @type {any} */ (await actions.crearEnElIsp(pedido({ id: 'sol-1', contrato: 'con-9' })));

    expect(r.status).toBe(400);
    expect(r.data.error).toContain('ya se está creando');
    expect(r.data.id).toBe('sol-1');
  });
});

describe('Instalaciones: el contrato a nombre de otra persona (26/11/2026)', () => {
  it('a nombre de quién quedó llega a la página tal como lo dice el backend', async () => {
    apiRequest.mockReset();
    const contrato = {
      id: 'con-9', numero: 'C-2026-000301', estado: 'firmado', alta: { estado: null },
      otro_titular: true, documento_cambiado: false,
      titular: { nombre: 'Carlos Pérez Díaz', documento: 'Cédula de ciudadanía 72111222' }
    };
    apiRequest.mockResolvedValue({ solicitudes: [{ id: 'sol-1', contrato }] });

    const d = /** @type {any} */ (await load(/** @type {any} */ ({
      cookies: { get: () => 'token' }, url: new URL('http://x/instalaciones?estado=aprobada')
    })));

    expect(d.solicitudes[0].contrato.otro_titular).toBe(true);
    expect(d.solicitudes[0].contrato.titular).toEqual(contrato.titular);
  });
});

describe('Instalaciones: Por activar (26/11/2026)', () => {
  it('la pestaña lee las instalaciones por activar y no la bandeja', async () => {
    apiRequest.mockReset();
    const instalaciones = [{ orden_id: 'o-1', numero: 21, espera: 'validacion', contrato: { estado: 'instalacion' } }];
    apiRequest.mockResolvedValue({ instalaciones });
    const d = /** @type {any} */ (await load(/** @type {any} */ ({
      cookies: { get: () => 'token' }, url: new URL('http://x/instalaciones?vista=por_activar')
    })));
    expect(apiRequest.mock.calls[0][0]).toBe('/campo/instalaciones/por-activar/');
    expect(d.vista).toBe('por_activar');
    expect(d.instalaciones).toEqual(instalaciones);
  });

  it('APROBAR le pide al servidor que la active, para ESA orden', async () => {
    apiRequest.mockReset();
    apiRequest.mockResolvedValue({ contrato: { estado: 'instalacion' } });
    const r = /** @type {any} */ (await actions.aprobarInstalacion(pedido({ orden: 'o-1' })));
    expect(apiRequest.mock.calls[0][0]).toBe('/campo/trabajos/o-1/aprobar-instalacion/');
    expect(apiRequest.mock.calls[0][1]).toEqual({ method: 'POST', body: {} });
    expect(r.hecho).toContain('activando');
  });

  it('si no se puede (409), lo dice tal cual', async () => {
    apiRequest.mockReset();
    apiRequest.mockRejectedValue(Object.assign(new Error('x'), {
      status: 409, body: { detail: 'Todavía no hay una instalación en el proveedor: se está creando, espera un momento.' } }));
    const r = /** @type {any} */ (await actions.aprobarInstalacion(pedido({ orden: 'o-1' })));
    expect(r.status).toBe(409);
    expect(r.data.error).toContain('Todavía no hay una instalación');
  });

  it('VOLVER A PREPARAR el contrato del proveedor le llega a ESE contrato (26/11/2026)', async () => {
    apiRequest.mockReset();
    apiRequest.mockResolvedValue({ contrato: { firma_proveedor: { estado: 'pedida' } } });
    const r = /** @type {any} */ (await actions.prepararContratoProveedor(
      pedido({ contrato: 'con-7', orden: 'o-1' })));
    expect(apiRequest.mock.calls[0][0]).toBe('/campo/contratos/con-7/preparar-contrato-proveedor/');
    expect(apiRequest.mock.calls[0][1]).toEqual({ method: 'POST', body: {} });
    expect(r.hecho).toContain('preparando');
  });

  it('...y si no se puede (409), lo dice tal cual; sin contrato no llama', async () => {
    apiRequest.mockReset();
    apiRequest.mockRejectedValue(Object.assign(new Error('x'), {
      status: 409, body: { detail: 'Ahora no se puede pedir: o se está preparando, o ya está listo.' } }));
    const r = /** @type {any} */ (await actions.prepararContratoProveedor(
      pedido({ contrato: 'con-7', orden: 'o-1' })));
    expect(r.status).toBe(409);
    expect(r.data.error).toContain('Ahora no se puede pedir');
    apiRequest.mockReset();
    const sin = /** @type {any} */ (await actions.prepararContratoProveedor(pedido({ orden: 'o-1' })));
    expect(sin.status).toBe(400);
    expect(apiRequest).not.toHaveBeenCalled();
  });

  it('VOLVER A SUBIR LAS FOTOS le llega a ESE contrato; un 403 se dice tal cual (26/11/2026)', async () => {
    apiRequest.mockReset();
    apiRequest.mockResolvedValue({ contrato: {} });
    const r = /** @type {any} */ (await actions.subirFotosDelTrabajo(pedido({ contrato: 'con-7', orden: 'o-1' })));
    expect(apiRequest.mock.calls[0][0]).toBe('/campo/contratos/con-7/subir-fotos/');
    expect(apiRequest.mock.calls[0][1]).toEqual({ method: 'POST', body: {} });
    expect(r.hecho).toContain('subiendo');
    apiRequest.mockReset();
    apiRequest.mockRejectedValue(Object.assign(new Error('x'), {
      status: 403, body: { detail: 'No se sabe si las fotos quedaron en el proveedor.' } }));
    const no = /** @type {any} */ (await actions.subirFotosDelTrabajo(pedido({ contrato: 'con-7', orden: 'o-1' })));
    expect(no.status).toBe(403);
    expect(no.data.error).toContain('No se sabe');
  });

  it('DEVOLVER pide qué rehacer y por qué, y va por la validación de siempre', async () => {
    apiRequest.mockReset();
    apiRequest.mockResolvedValue({});
    const f = new FormData();
    f.set('orden', 'o-1'); f.set('vuelta', '2'); f.append('requisito', 'foto_onu'); f.set('observacion', 'La foto salió movida');
    const r = /** @type {any} */ (await actions.devolverInstalacion(/** @type {any} */ ({
      request: { formData: async () => f }, cookies: { get: () => 'token' } })));
    expect(apiRequest.mock.calls[0][0]).toBe('/campo/trabajos/o-1/validar/');
    expect(apiRequest.mock.calls[0][1].body).toEqual({
      decision: 'requerir_correccion', requisitos_a_corregir: ['foto_onu'], observacion: 'La foto salió movida' });
    expect(apiRequest.mock.calls[0][1].headers).toEqual({ 'Idempotency-Key': 'devolver|o-1|2' });
    expect(r.hecho).toContain('Devuelta');
  });

  it.each([
    [{ orden: 'o-1', observacion: 'x' }, 'Marca qué foto'],
    [{ orden: 'o-1', requisito: 'foto_onu' }, 'Escribe por qué']
  ])('devolver sin lo necesario no llega a la API (%o)', async (campos, texto) => {
    apiRequest.mockReset();
    const r = /** @type {any} */ (await actions.devolverInstalacion(pedido(campos)));
    expect(r.status).toBe(400);
    expect(r.data.error).toContain(texto);
    expect(apiRequest).not.toHaveBeenCalled();
  });
});

//  LAS TRABADAS (27/11/2026): la OT-502 salió de un ticket, su contrato no tiene
//  solicitud, y los botones vivían solo en la tarjeta de una solicitud.
describe('Instalaciones: las que no quedaron creadas en el proveedor (27/11/2026)', () => {
  it('Por activar trae también las trabadas', async () => {
    apiRequest.mockReset();
    const trabadas = [{ orden_id: 'o-2', numero: 502, cliente: 'X',
                        contrato: { id: 'con-502', numero: 'C-2026-000502', alta: { por_revisar: true } } }];
    apiRequest.mockResolvedValue({ instalaciones: [], trabadas });
    const d = /** @type {any} */ (await load(/** @type {any} */ ({
      cookies: { get: () => 'token' }, url: new URL('http://x/instalaciones?vista=por_activar')
    })));
    expect(d.trabadas).toEqual(trabadas);
  });

  it('«No quedó creado» funciona SIN solicitud: le llega al contrato', async () => {
    apiRequest.mockReset();
    apiRequest.mockResolvedValue({ contrato: { estado: 'firmado' } });
    const r = /** @type {any} */ (await actions.resolverAlta(pedido({ contrato: 'con-502', quedo: 'no' })));
    expect(apiRequest.mock.calls[0][0]).toBe('/campo/contratos/con-502/resolver-alta/');
    expect(apiRequest.mock.calls[0][1].body).toMatchObject({ quedo_creado: false });
    expect(r.altaResuelta).toBe(true);
  });

  it('«Volver a crear» funciona SIN solicitud', async () => {
    apiRequest.mockReset();
    apiRequest.mockResolvedValue({ contrato: { estado: 'firmado', alta: { estado: 'pedida' } } });
    const r = /** @type {any} */ (await actions.crearEnElIsp(pedido({ contrato: 'con-502' })));
    expect(apiRequest.mock.calls[0][0]).toBe('/campo/contratos/con-502/crear-en-el-isp/');
    expect(r.altaPedida).toBe(true);
  });
});

//  ANULAR Y DEVOLVER, y REINICIAR LOS INTENTOS (11/12/2026). Caso OT-576: el
//  servicio se borró en WispHub y el contrato quedó trabado.
describe('Instalaciones: el servicio se borró en el proveedor', () => {
  it('ANULAR Y DEVOLVER le llega a ESE contrato, con el motivo que se escribió', async () => {
    apiRequest.mockReset();
    apiRequest.mockResolvedValue({ contrato: { estado: 'anulado' } });
    const r = /** @type {any} */ (await actions.anularYDevolver(
      pedido({ contrato: 'con-576', orden: 'o-576', motivo: 'El 8096 se borró en WispHub', revisado: 'si' })));
    expect(apiRequest.mock.calls[0][0]).toBe('/campo/contratos/con-576/anular-y-devolver/');
    expect(apiRequest.mock.calls[0][1]).toEqual({ method: 'POST',
      body: { motivo: 'El 8096 se borró en WispHub', revisado: true } });
    expect(r.hecho).toContain('devuelta al técnico');
  });

  it('...sin motivo no llama; y si el servicio sigue (409) lo dice tal cual', async () => {
    apiRequest.mockReset();
    const sin = /** @type {any} */ (await actions.anularYDevolver(pedido({ contrato: 'con-576', orden: 'o-576', motivo: '  ', revisado: 'si' })));
    expect(sin.status).toBe(400);
    expect(apiRequest).not.toHaveBeenCalled();
    //  Sin marcar «Revisé en el proveedor» tampoco llama (auditoría, 11/12/2026).
    const sinRevisar = /** @type {any} */ (await actions.anularYDevolver(
      pedido({ contrato: 'con-576', orden: 'o-576', motivo: 'Se borró' })));
    expect(sinRevisar.status).toBe(400);
    expect(sinRevisar.data.error).toContain('Revisé');
    expect(apiRequest).not.toHaveBeenCalled();
    apiRequest.mockRejectedValue(Object.assign(new Error('x'), {
      status: 409, body: { detail: 'El N.º 8096 sigue en el proveedor (puede ser otro registro).' } }));
    const no = /** @type {any} */ (await actions.anularYDevolver(
      pedido({ contrato: 'con-576', orden: 'o-576', motivo: 'Se borró', revisado: 'si' })));
    expect(no.status).toBe(409);
    expect(no.data.error).toContain('sigue en el proveedor');
  });

  it('REINICIAR LOS INTENTOS le llega a ESE contrato; un 403 se dice tal cual', async () => {
    apiRequest.mockReset();
    apiRequest.mockResolvedValue({ contrato: { firma_proveedor: { estado: 'pedida', ronda: 2 } } });
    const r = /** @type {any} */ (await actions.reiniciarIntentos(pedido({ contrato: 'con-576', orden: 'o-576' })));
    expect(apiRequest.mock.calls[0][0]).toBe('/campo/contratos/con-576/reiniciar-intentos/');
    expect(apiRequest.mock.calls[0][1]).toEqual({ method: 'POST', body: {} });
    expect(r.hecho).toContain('Reiniciado');
    apiRequest.mockReset();
    apiRequest.mockRejectedValue(Object.assign(new Error('x'), { status: 403, body: { detail: 'Hace falta un rol de gestión.' } }));
    const no = /** @type {any} */ (await actions.reiniciarIntentos(pedido({ contrato: 'con-576', orden: 'o-576' })));
    expect(no.status).toBe(403);
  });
});
