import { describe, expect, it, vi } from 'vitest';
import { render } from 'svelte/server';

vi.mock('$app/forms', () => ({ enhance: () => ({ destroy() {} }) }));

const { default: Pagina } = await import('./+page.svelte');

/**
 * BARRIOS EN EL MAPA, EN CONFIGURACIÓN (12/12/2026). La lista del costado,
 * probada por lo que dibuja la página (el mapa necesita el navegador). El
 * usuario: «así solo deben aparecer las regiones, sin puntos de los
 * clientes»: acá no hay tickets ni «Ver cada ticket».
 */
/** @param {any} data */
const pintar = (data) => render(Pagina, {
  props: { data: { barrios: [], error: '', sinPermiso: false, sinLocalidades: false, ...data }, form: null }
}).body;

const CONTORNO = [[10.9, -74.8], [10.9, -74.78], [10.88, -74.78]];
const BARRIOS = [
  { barrio: 'VILLA SOL', n_clientes: 300, ubicacion: { lat: 10.891961, lng: -74.792091 }, contorno: CONTORNO, centro: null },
  { barrio: 'LAS MORAS', n_clientes: 20, ubicacion: null, contorno: [], centro: { lat: 10.95, lng: -74.77 } }
];

describe('Barrios en el mapa (Configuración): la lista', () => {
  it('cada barrio con su ubicación, sus clientes y si está dibujado', () => {
    const html = pintar({ barrios: BARRIOS });
    expect(html).toContain('VILLA SOL');
    expect(html).toContain('10.89196, -74.79209');
    expect(html).toContain('300 clientes');
    expect(html).toContain('Dibujado');
    expect(html).toContain('Sin dibujar');
  });

  it('dibujar, volver a dibujar y borrar el dibujo', () => {
    const html = pintar({ barrios: BARRIOS });
    expect(html).toContain('Dibujar el barrio');
    expect(html).toContain('Volver a dibujar');
    expect(html).toContain('Borrar el dibujo');
    expect(html).toContain('action="?/dibujar"');
  });

  it('la ubicación se puede poner, sugerida por sus órdenes', () => {
    const html = pintar({ barrios: BARRIOS });
    expect(html).toContain('Ponerle ubicación');
    expect(html).toContain('action="?/ubicar"');
    expect(html).toContain('value="10.95000, -74.77000"');
  });

  it('sin tickets ni puntos de clientes', () => {
    const html = pintar({ barrios: BARRIOS });
    expect(html).not.toContain('Ver cada ticket');
    expect(html).not.toContain('en espera');
  });

  it('con muchos barrios muestra los primeros y pide buscar', () => {
    const muchos = Array.from({ length: 80 }, (_, i) => ({
      barrio: `BARRIO ${String(i).padStart(2, '0')}`, n_clientes: 80 - i, ubicacion: null, contorno: [], centro: null
    }));
    const html = pintar({ barrios: muchos });
    expect(html).toContain('Buscar un barrio');
    expect(html).toContain('BARRIO 00');
    expect(html).not.toContain('BARRIO 79');
    expect(html).toContain('Escribe para buscar');
  });

  it('sin permiso lo dice; sin barrios también; sin el motor, que faltan', () => {
    expect(pintar({ sinPermiso: true, error: 'Hace falta gestión.' })).toContain('de gestión');
    expect(pintar({})).toContain('No hay barrios');
    expect(pintar({ barrios: BARRIOS, sinLocalidades: true })).toContain('No se pudieron leer las localidades');
  });
});
