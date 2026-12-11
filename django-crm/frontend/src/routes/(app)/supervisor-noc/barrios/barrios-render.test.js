import { describe, expect, it, vi } from 'vitest';
import { render } from 'svelte/server';

vi.mock('$app/forms', () => ({ enhance: () => ({ destroy() {} }) }));

const { default: Pagina } = await import('./+page.svelte');

/**
 * BARRIOS EN EL MAPA (11/12/2026): la lista del costado, probada por lo que
 * dibuja la página. El mapa no se dibuja en el servidor (Leaflet necesita el
 * navegador); la lista sí. Desde el mismo día, cada barrio lleva la ubicación
 * que le pone la oficina, y ahí va su burbuja.
 */
/** @param {any} data */
const pintar = (data) => render(Pagina, {
  props: { data: { puntos: [], barrios: [], error: '', sinPermiso: false, ...data }, form: null }
}).body;

const BARRIOS = [
  { barrio: 'VILLA ESTADIO', en_espera: 2, despachados: 1, sin_ubicacion: 1,
    ubicacion: { lat: 10.912345, lng: -74.801234 }, centro: { lat: 10.9, lng: -74.8 }, envolvente: [] },
  { barrio: 'LAS MORAS', en_espera: 1, despachados: 0, sin_ubicacion: 1, ubicacion: null,
    centro: { lat: 10.95, lng: -74.77 }, envolvente: [] }
];

describe('Barrios en el mapa: la lista por barrio', () => {
  it('cada barrio con SU ubicación al lado y sus cuentas', () => {
    const html = pintar({ barrios: BARRIOS });
    expect(html).toContain('VILLA ESTADIO');
    expect(html).toContain('10.91235, -74.80123');
    expect(html).toContain('2 en espera');
    expect(html).toContain('1 despachado');
    expect(html).toContain('Cambiar ubicación');
  });

  it('un barrio sin ubicación ofrece ponérsela, con la sugerida por sus tickets', () => {
    const html = pintar({ barrios: BARRIOS });
    expect(html).toContain('LAS MORAS');
    expect(html).toContain('Ponerle ubicación');
    expect(html).toContain('action="?/ubicar"');
    expect(html).toContain('value="10.95000, -74.77000"');
    expect(html).toContain('Elegir en el mapa');
  });

  it('los puntos de cada cliente son una opción', () => {
    expect(pintar({ barrios: BARRIOS })).toContain('Ver cada ticket');
  });

  it('los puntos que quedaron fuera de la zona por estar lejos se cuentan', () => {
    expect(pintar({ barrios: [{ ...BARRIOS[0], lejanos: 2 }] })).toContain('2 lejos de su barrio');
  });

  it('la leyenda nombra los dos colores', () => {
    const html = pintar({ barrios: BARRIOS });
    expect(html).toContain('En espera');
    expect(html).toContain('Despachado');
  });

  it('sin permiso lo dice; sin tickets también', () => {
    expect(pintar({ sinPermiso: true, error: 'Hace falta gestión.' })).toContain('de gestión');
    expect(pintar({})).toContain('No hay tickets abiertos');
  });
});

describe('Barrios en el mapa: dibujar el barrio', () => {
  it('cada barrio ofrece dibujarlo; el que ya está dibujado, volver a dibujarlo o borrarlo', () => {
    const html = pintar({ barrios: [
      BARRIOS[1],
      { ...BARRIOS[0], contorno: [[10.9, -74.8], [10.9, -74.78], [10.88, -74.78]] }
    ] });
    expect(html).toContain('Dibujar el barrio');
    expect(html).toContain('Volver a dibujar');
    expect(html).toContain('Borrar el dibujo');
    expect(html).toContain('action="?/dibujar"');
  });
});
