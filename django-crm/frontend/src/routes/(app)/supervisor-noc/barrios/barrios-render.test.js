import { describe, expect, it } from 'vitest';
import { render } from 'svelte/server';

const { default: Pagina } = await import('./+page.svelte');

/**
 * BARRIOS EN EL MAPA (11/12/2026): la lista del costado, probada por lo que
 * dibuja la página. El mapa no se dibuja en el servidor (Leaflet necesita el
 * navegador); la lista sí, y es la que dice los números.
 */
/** @param {any} data */
const pintar = (data) => render(Pagina, {
  props: { data: { puntos: [], barrios: [], error: '', sinPermiso: false, ...data } }
}).body;

const BARRIOS = [
  { barrio: 'VILLA ESTADIO', en_espera: 2, despachados: 1, sin_ubicacion: 1,
    centro: { lat: 10.912345, lng: -74.801234 }, envolvente: [] },
  { barrio: 'LAS MORAS', en_espera: 1, despachados: 0, sin_ubicacion: 1, centro: null, envolvente: [] }
];

describe('Barrios en el mapa: la lista por barrio', () => {
  it('cada barrio con sus coordenadas al lado y sus cuentas', () => {
    const html = pintar({ barrios: BARRIOS });
    expect(html).toContain('VILLA ESTADIO');
    expect(html).toContain('10.91235, -74.80123');
    expect(html).toContain('2 en espera');
    expect(html).toContain('1 despachado');
    expect(html).toContain('1 sin ubicación');
  });

  it('los puntos que quedaron fuera de la zona por estar lejos se cuentan', () => {
    const html = pintar({ barrios: [{ ...BARRIOS[0], lejanos: 2 }] });
    expect(html).toContain('2 lejos de su barrio');
  });

  it('un barrio sin puntos lo dice, no inventa coordenadas', () => {
    const html = pintar({ barrios: BARRIOS });
    expect(html).toContain('LAS MORAS');
    expect(html).toContain('Sin ubicación en el mapa');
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
