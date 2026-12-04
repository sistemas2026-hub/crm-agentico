import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

/*
 * LAS CLASES DE DISEÑO DE INVENTARIO TIENEN QUE EXISTIR (04/12/2026).
 *
 * Las pantallas de inventario se portaron de Stitch y sus clases de tokens
 * (`text-on-tertiary`, `font-title-md`, `bg-outline-variant/40`…) no son de
 * Tailwind: se definen a mano en `inventario.css`, bajo `.inv`. Una que falta
 * no rompe nada visible al compilar: el elemento sale con el color o la letra
 * por defecto. Así quedaron un título sin estilo en Ubicaciones, el texto del
 * botón «Que venzan en 48 h» y la línea de tiempo de Buscar aparato, que no se
 * dibujaba. Esta prueba las busca todas, como `iconos-de-la-fuente.test.js`
 * con los íconos.
 */
const AQUI = new URL('.', import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1');
const LIB = join(AQUI, '../../../lib/v2/inventario');

const css = readFileSync(join(AQUI, 'inventario.css'), 'utf8');
const definidas = new Set(
  [...css.matchAll(/\.inv \.((?:[\w-]|\\.)+)/g)].map((m) => m[1].replace(/\\/g, ''))
);

/** Las palabras que delatan un token del diseño y no una utilidad de Tailwind. */
const TOKEN =
  /(?:^|-)(?:surface|primary|secondary|tertiary|error|outline|on|headline|body|label|table|title|display|space|gutter|margin|inverse)(?:-|\/|$)/;

function clasesUsadas() {
  const archivos = [
    ...readdirSync(LIB).filter((n) => n.endsWith('.svelte')).map((n) => join(LIB, n)),
    join(AQUI, '+page.svelte')
  ];
  /** @type {Map<string, Set<string>>} */
  const usadas = new Map();
  for (const f of archivos) {
    const s = readFileSync(f, 'utf8');
    const trozos = [...s.matchAll(/class="([^"]*)"/g), ...s.matchAll(/'([^'{}<>]*)'/g)].map((m) => m[1]);
    for (const trozo of trozos) {
      for (const crudo of trozo.split(/\s+/)) {
        const t = crudo.replace(/^[{}'"]+|[{}'"]+$/g, '');
        const base = t.split(':').at(-1) ?? '';
        if (!/^-?[a-z]/.test(base) || !base.includes('-') || !TOKEN.test(base)) continue;
        if (/^(outline-none|focus:outline-none)$/.test(t)) continue;
        if (!usadas.has(t)) usadas.set(t, new Set());
        usadas.get(t)?.add(f.split(/[\\/]/).at(-1) ?? f);
      }
    }
  }
  return usadas;
}

describe('las clases de diseño de inventario', () => {
  it('cada clase de token que el marcado usa está definida en inventario.css', () => {
    const faltan = [...clasesUsadas()]
      // Con prefijo (`hover:`, `focus:`, `disabled:`…) tiene que estar definida
      // CON el prefijo: Tailwind no genera la variante de una clase que no es
      // suya, así que `hover:bg-surface-container` sin su regla no hace nada.
      .filter(([t]) => !definidas.has(t))
      .map(([t, en]) => `${t} (${[...en].join(', ')})`);
    expect(faltan).toEqual([]);
  });

  it('la prueba ve las clases (no pasa por no encontrar nada)', () => {
    expect(clasesUsadas().size).toBeGreaterThan(50);
  });
});
