import { describe, it, expect, vi, beforeEach } from 'vitest';

/**
 * Mensajes automáticos (28/10/2026): solo un administrador cambia, los datos
 * viajan EN ORDEN (el primero es {{1}}), y uno sin elegir no se manda: la
 * pantalla del CRM anterior dejaba guardar a medias y el envío fallaba con el
 * cliente.
 */

const guardarMensajeAutomatico = vi.fn();
const leerMensajesAutomaticos = vi.fn();
const guardarEsperaEncuesta = vi.fn();
const guardarLimitesSuspension = vi.fn();
vi.mock('$lib/server/v2/canal-whatsapp.js', () => ({
  guardarEsperaEncuesta: (...a) => guardarEsperaEncuesta(...a),
  guardarLimitesSuspension: (...a) => guardarLimitesSuspension(...a),
  guardarMensajeAutomatico: (...a) => guardarMensajeAutomatico(...a),
  leerMensajesAutomaticos: (...a) => leerMensajesAutomaticos(...a)
}));

const { actions, load } = await import('./+page.server.js');

/** @param {Record<string, string | string[]>} campos @param {string} [rol] */
function evento(campos, rol = 'ADMIN') {
  const fd = new FormData();
  for (const [k, v] of Object.entries(campos)) for (const x of Array.isArray(v) ? v : [v]) fd.append(k, x);
  return /** @type {any} */ ({ fetch: vi.fn(), request: { formData: async () => fd }, locals: { profile: { role: rol } } });
}

describe('Mensajes automáticos', () => {
  beforeEach(() => {
    guardarMensajeAutomatico.mockReset();
    leerMensajesAutomaticos.mockReset();
  });

  it('la carga dice si puede editar', async () => {
    leerMensajesAutomaticos.mockResolvedValue({ eventos: [] });
    const d = /** @type {any} */ (await load(/** @type {any} */ ({ fetch: vi.fn(), locals: { profile: { role: 'USER' } } })));
    expect(d.can_edit).toBe(false);
  });

  it('guarda el momento con los datos en orden y el interruptor', async () => {
    guardarMensajeAutomatico.mockResolvedValue({});
    const r = /** @type {any} */ (await actions.guardar(evento({
      evento: 'ticket_creado_cliente', plantilla: 'ticket_creado', activo: 'on',
      dato: ['cliente_nombre', 'ticket_numero']
    })));
    expect(guardarMensajeAutomatico.mock.calls[0][2]).toBe('ticket_creado_cliente');
    expect(guardarMensajeAutomatico.mock.calls[0][3]).toEqual({
      activo: true, plantilla: 'ticket_creado', datos: ['cliente_nombre', 'ticket_numero']
    });
    expect(r.guardado).toBe('ticket_creado_cliente');
  });

  it('los números de prueba viajan como lista, uno por línea o con coma', async () => {
    guardarMensajeAutomatico.mockResolvedValue({});
    await actions.guardar(evento({
      evento: 'encuesta_cierre', plantilla: 'encuesta_satisfaccion', activo: 'on',
      dato: ['cliente_nombre'], solo_a: '573001112233\n 573009998877 , \n'
    }));
    expect(guardarMensajeAutomatico.mock.calls[0][3].solo_a).toEqual(['573001112233', '573009998877']);
  });

  it('vaciar el campo de prueba lo manda vacío (abre a todos); sin el campo no se manda', async () => {
    guardarMensajeAutomatico.mockResolvedValue({});
    await actions.guardar(evento({ evento: 'encuesta_cierre', plantilla: 'x', dato: ['cliente_nombre'], solo_a: '' }));
    expect(guardarMensajeAutomatico.mock.calls[0][3].solo_a).toEqual([]);
    await actions.guardar(evento({ evento: 'seguimiento_ticket', plantilla: 'x', dato: ['cliente_nombre'] }));
    expect('solo_a' in guardarMensajeAutomatico.mock.calls[1][3]).toBe(false);
  });

  it('la espera de la encuesta viaja como número; fuera de 0 a 1440 no se manda', async () => {
    guardarEsperaEncuesta.mockReset();
    guardarEsperaEncuesta.mockResolvedValue({ espera_minutos: 5 });
    const r = /** @type {any} */ (await actions.espera(evento({ espera_minutos: '5' })));
    expect(guardarEsperaEncuesta.mock.calls[0][2]).toBe(5);
    expect(r.guardado).toBe('encuesta_cierre');
    for (const malo of ['', '-1', '1441', '2.5', 'cinco']) {
      const x = /** @type {any} */ (await actions.espera(evento({ espera_minutos: malo })));
      expect(x.status).toBe(400);
    }
    expect(guardarEsperaEncuesta).toHaveBeenCalledTimes(1);
    const y = /** @type {any} */ (await actions.espera(evento({ espera_minutos: '5' }, 'USER')));
    expect(y.status).toBe(403);
  });

  describe('horario y frecuencia del recordatorio a suspendidos (01/12/2026)', () => {
    const BIEN = {
      semana_desde: '7', semana_hasta: '19', sabado: 'on', sabado_desde: '8', sabado_hasta: '15',
      festivos: 'on', cada_dias: '7', maximo_avisos: '3', max_dias_en_mora: '90', maximo_por_dia: '200'
    };
    beforeEach(() => {
      guardarLimitesSuspension.mockReset();
      guardarLimitesSuspension.mockResolvedValue({});
    });

    it('viaja todo como números, con el sábado y los festivos', async () => {
      const r = /** @type {any} */ (await actions.suspension(evento(BIEN)));
      expect(guardarLimitesSuspension.mock.calls[0][2]).toEqual({
        horario_semana: { desde: 7, hasta: 19 }, horario_sabado: { desde: 8, hasta: 15 },
        festivos_pais: 'CO', cada_dias: 7, maximo_avisos: 3, max_dias_en_mora: 90, maximo_por_dia: 200
      });
      expect(r).toEqual({ limites: 'suspension', limites_guardados: true });
    });

    it('sin la casilla del sábado no se manda el sábado; sin la de festivos, sin país', async () => {
      const { sabado, festivos, ...resto } = BIEN;
      await actions.suspension(evento(resto));
      const v = guardarLimitesSuspension.mock.calls[0][2];
      expect(v.horario_sabado).toBeNull();
      expect(v.festivos_pais).toBe('');
    });

    it('menos de 7 días, un horario al revés o un tope vacío no llegan al motor', async () => {
      for (const cambio of [{ cada_dias: '3' }, { cada_dias: '' }, { semana_desde: '19', semana_hasta: '7' },
        { semana_hasta: '25' }, { sabado_desde: 'ocho' }, { maximo_por_dia: '0' }, { maximo_avisos: '1.5' }]) {
        const r = /** @type {any} */ (await actions.suspension(evento({ ...BIEN, ...cambio })));
        expect(r.status).toBe(400);
        expect(r.data.limites).toBe('suspension');
      }
      expect(guardarLimitesSuspension).not.toHaveBeenCalled();
    });

    it('solo un administrador; el motivo del motor vuelve a este bloque', async () => {
      const y = /** @type {any} */ (await actions.suspension(evento(BIEN, 'USER')));
      expect(y.status).toBe(403);
      guardarLimitesSuspension.mockRejectedValue(new Error('aviso_de_suspension.cada_dias: ...'));
      const r = /** @type {any} */ (await actions.suspension(evento(BIEN)));
      expect(r.data).toEqual({ limites: 'suspension', error: 'aviso_de_suspension.cada_dias: ...' });
    });
  });

  it('un lugar sin dato no se manda al motor', async () => {
    const r = /** @type {any} */ (await actions.guardar(evento({
      evento: 'ticket_creado_cliente', plantilla: 'ticket_creado', dato: ['cliente_nombre', '']
    })));
    expect(r.status).toBe(400);
    expect(guardarMensajeAutomatico).not.toHaveBeenCalled();
  });

  it('el motivo del motor vuelve, atado a su momento', async () => {
    guardarMensajeAutomatico.mockRejectedValue(new Error('La plantilla pide 2 dato(s) y elegiste 1.'));
    const r = /** @type {any} */ (await actions.guardar(evento({
      evento: 'bienvenida', plantilla: 'x', activo: 'on', dato: ['cliente_nombre']
    })));
    expect(r.status).toBe(400);
    expect(r.data).toEqual({ evento: 'bienvenida', error: 'La plantilla pide 2 dato(s) y elegiste 1.' });
  });

  it('el interruptor enciende al instante con lo ya guardado', async () => {
    guardarMensajeAutomatico.mockResolvedValue({});
    const r = /** @type {any} */ (await actions.encender(evento({
      evento: 'seguimiento_ticket', activo: '1', plantilla: 'seguimiento_caso', dato: ['cliente_nombre', 'escrito']
    })));
    expect(guardarMensajeAutomatico.mock.calls[0][3]).toEqual({
      activo: true, plantilla: 'seguimiento_caso', datos: ['cliente_nombre', 'escrito']
    });
    expect(r.guardado).toBe('seguimiento_ticket');
  });

  it('apagar no exige datos completos; encender incompleto lo rechaza el motor y se dice', async () => {
    guardarMensajeAutomatico.mockResolvedValue({});
    await actions.encender(evento({ evento: 'bienvenida', activo: '0', plantilla: '' }));
    expect(guardarMensajeAutomatico.mock.calls[0][3]).toEqual({ activo: false, plantilla: '', datos: [] });
    guardarMensajeAutomatico.mockRejectedValue(new Error('Para encenderlo, la plantilla tiene que estar aprobada por Meta.'));
    const r = /** @type {any} */ (await actions.encender(evento({ evento: 'bienvenida', activo: '1', plantilla: '' })));
    expect(r.status).toBe(400);
    expect(r.data.evento).toBe('bienvenida');
  });

  it('el interruptor tampoco lo usa quien no es administrador', async () => {
    const r = /** @type {any} */ (await actions.encender(evento({ evento: 'bienvenida', activo: '1' }, 'USER')));
    expect(r.status).toBe(403);
  });

  it('quien no es administrador no cambia nada', async () => {
    const r = /** @type {any} */ (await actions.guardar(evento({ evento: 'bienvenida' }, 'SUPERVISOR')));
    expect(r.status).toBe(403);
    expect(guardarMensajeAutomatico).not.toHaveBeenCalled();
  });
});
