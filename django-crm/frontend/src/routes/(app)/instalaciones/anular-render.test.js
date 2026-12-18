import { describe, expect, it, vi } from 'vitest';
import { render } from 'svelte/server';

vi.mock('$app/forms', () => ({ enhance: () => ({ destroy() {} }) }));
vi.mock('$app/navigation', () => ({ invalidateAll: async () => {} }));

const { default: Pagina } = await import('./+page.svelte');

/**
 * EL SERVICIO SE BORRÓ EN EL PROVEEDOR (11/12/2026, caso OT-576): la fila de
 * «Por activar» ofrece «Anular y devolver al técnico» y, al tope, «Reiniciar
 * los intentos». Lo decide el servidor (`se_puede_*`); la página lo lee.
 */
/** @param {any} contrato */
const pintar = (contrato) => render(Pagina, {
  props: {
    data: /** @type {any} */ ({
      vista: 'por_activar', trabadas: [], solicitudes: [], estado: '', automatica: false,
      sinPermiso: false, error: '',
      instalaciones: [{ orden_id: 'o-576', numero: 576, vuelta: 1, cliente: 'CLIENTE DE PRUEBA',
                        contrato: { id: 'con-576', numero: 'C-2026-000576', servicio_isp: '8096',
                                    estado: 'en_el_isp', ...contrato } }]
    }),
    form: null
  }
}).body;

const AL_TOPE = { activa: true, estado: 'fallida', se_puede_pedir: true, se_puede_reiniciar: true,
                  ronda: 1, detalle: 'Se pidió demasiadas veces: revísalo en el proveedor.' };

describe('Instalaciones → Por activar: el servicio se borró en el proveedor', () => {
  it('ofrece «Anular y devolver al técnico» con su motivo, y avisa de la ONU', () => {
    const html = pintar({ se_puede_anular_y_devolver: true });
    expect(html).toContain('Anular y devolver al técnico');
    expect(html).toContain('action="?/anularYDevolver"');
    expect(html).toContain('name="motivo"');
    expect(html).toContain('value="con-576"');
    //  Gestión confirma que miró en el proveedor (auditoría de frontera,
    //  11/12/2026), y los textos no nombran a un proveedor concreto (§3.3).
    expect(html).toContain('name="revisado"');
    expect(html).toContain('Revisé en el proveedor');
    expect(html).toContain('¿El servicio ya no está en el proveedor?');
    expect(html).toContain('la OLT');
  });

  it('sin la marca del servidor, no lo ofrece', () => {
    expect(pintar({ se_puede_anular_y_devolver: false })).not.toContain('Anular y devolver al técnico');
  });

  it('al tope ofrece «Reiniciar los intentos»; sin tope, no', () => {
    const html = pintar({ firma_proveedor: AL_TOPE });
    expect(html).toContain('Reiniciar los intentos');
    expect(html).toContain('action="?/reiniciarIntentos"');
    expect(pintar({ firma_proveedor: { ...AL_TOPE, se_puede_reiniciar: false } }))
      .not.toContain('Reiniciar los intentos');
  });
});
