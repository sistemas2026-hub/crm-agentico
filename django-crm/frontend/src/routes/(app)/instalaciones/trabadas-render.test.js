import { describe, expect, it, vi } from 'vitest';
import { render } from 'svelte/server';

//  `enhance` es del navegador: en el dibujo del servidor no hace nada.
vi.mock('$app/forms', () => ({ enhance: () => ({ destroy() {} }) }));
//  Lo mismo con `invalidateAll` (el modo entrenamiento de las fotos, 05/12/2026).
vi.mock('$app/navigation', () => ({ invalidateAll: async () => {} }));

const { default: Pagina } = await import('./+page.svelte');

/**
 * LAS TRABADAS SE VEN CON SUS BOTONES (27/11/2026), probado por lo que dibuja
 * la página. Un contrato SIN solicitud (sale del ticket, como la OT-502).
 */
/** @param {any} alta */
const pintar = (alta) => render(Pagina, {
  props: {
    data: /** @type {any} */ ({
      vista: 'por_activar', instalaciones: [], solicitudes: [], estado: '', automatica: false,
      sinPermiso: false, error: '',
      trabadas: [{ orden_id: 'o-2', numero: 502, cliente: 'CLIENTE DE PRUEBA',
                   contrato: { id: 'con-502', numero: 'C-2026-000502', alta } }]
    }),
    form: null
  }
}).body;

describe('Instalaciones → Por activar: las que no quedaron creadas', () => {
  it('POR REVISAR: dice qué pasa y ofrece «Sí quedó» y «No quedó creado»', () => {
    const html = pintar({ estado: 'por_revisar', por_revisar: true, se_puede_pedir: false,
                          detalle: 'Se pidió crear al cliente y no se pudo confirmar si quedó.' });
    expect(html).toContain('OT-502');
    expect(html).toContain('No se sabe si la instalación quedó creada');
    expect(html).toContain('No quedó creado');
    expect(html).toContain('Sí quedó: es este número');
    expect(html).toContain('value="con-502"');
    expect(html).not.toContain('Volver a crear');
    expect(html).not.toContain('No hay instalaciones esperando validación');
  });

  //  30/11/2026: «ya encontré la cédula, ya estaba; en esos casos debería
  //  decir eso».
  it('CÉDULA QUE YA ESTÁ: lo dice así, con el número, y pregunta si es el mismo u otro servicio', () => {
    const html = pintar({ estado: 'por_revisar', por_revisar: true, se_puede_pedir: false,
                          codigo: 'cedula_existente',
                          detalle: 'Ya hay un cliente con esta cédula en el proveedor y no se pidió crearlo. (ya hay un cliente con esa cedula en el proveedor: N.º 4321)' });
    expect(html).toContain('Ya hay un cliente con esta cédula en el proveedor.');
    expect(html).toContain('4321');
    expect(html).not.toContain('No se sabe si la instalación quedó creada');
    expect(html).toContain('Es este cliente: es este número');
    expect(html).toContain('Es otro servicio: crearlo aparte');
    expect(html).not.toContain('No quedó creado');
  });

  it('FALLIDA: dice el motivo y ofrece «Volver a crear»', () => {
    const html = pintar({ estado: 'fallida', por_revisar: false, se_puede_pedir: true,
                          detalle: 'Una persona revisó en el proveedor: el cliente no quedó creado.' });
    expect(html).toContain('La instalación NO quedó creada en el proveedor.');
    expect(html).toContain('Volver a crear');
  });
});

//  EL MODO ENTRENAMIENTO DE LAS FOTOS (05/12/2026): la tarjeta de una
//  instalación por validar ofrece entrenar a Dexter con las fotos que miró, y
//  no con las privadas (cédula, recibo), que no se miran.
describe('Instalaciones → Por activar: entrenar a Dexter con las fotos', () => {
  const ID = '0b6f5a2e-1c3d-4e5f-8a9b-0c1d2e3f4a5b';
  /** @param {any[]} evidencias */
  const conFotos = (evidencias) => render(Pagina, {
    props: {
      data: /** @type {any} */ ({
        vista: 'por_activar', solicitudes: [], estado: '', automatica: false, sinPermiso: false,
        error: '', trabadas: [],
        instalaciones: [{ orden_id: 'o-24', numero: 24, cliente: 'CLIENTE DE PRUEBA', espera: 'validacion',
                          contrato: { id: 'c-24', numero: 'C-2026-000024', instalacion: {} },
                          revision: { puntos: [], evidencias } }]
      }),
      form: null
    }
  }).body;

  it('con fotos miradas aparece la sección, con una fila por foto mirada', () => {
    const html = conFotos([
      { id: 'onu_instalada', titulo: 'ONU instalada', evidencia_id: ID, instrucciones: 'x',
        analisis: 'ONT blanca. MUESTRA: si ATENCION: si', pide_atencion: true, evaluador_dudo: true,
        correccion: null, aciertos: null },
      { id: 'cedula', titulo: 'Cédula por delante', evidencia_id: ID, instrucciones: '', analisis: '',
        pide_atencion: false, evaluador_dudo: null, correccion: null, aciertos: null }
    ]);
    expect(html).toContain('Entrenar a Dexter con estas fotos');
    expect(html).toContain('Cuando la miró, Dexter dudó.');
    expect(html.match(/✓ Está bien/g)?.length).toBe(1);
  });

  it('sin ninguna foto mirada no aparece', () => {
    const html = conFotos([{ id: 'cedula', titulo: 'Cédula', evidencia_id: ID, analisis: '',
                             pide_atencion: false, evaluador_dudo: null }]);
    expect(html).not.toContain('Entrenar a Dexter con estas fotos');
  });
});
