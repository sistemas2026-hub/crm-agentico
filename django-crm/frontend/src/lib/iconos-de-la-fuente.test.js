import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

/**
 * LA FUENTE DE ICONOS ESTÁ RECORTADA (02/12/2026): trae solo los que usa la
 * aplicación (scripts/iconos-material.txt). Un icono que no está se ve como
 * su NOMBRE en texto, encima de lo que haya al lado, y nadie lo nota hasta
 * abrir la pantalla.
 *
 * Esta prueba mira los nombres escritos en el marcado
 * (`<span class="material-symbols-outlined">warehouse</span>`). Los que se
 * eligen por código los encuentra scripts/recortar-iconos.py al regenerar.
 */
const RAIZ = resolve(__dirname, '../..');
const LISTA = new Set(
  readFileSync(join(RAIZ, 'scripts/iconos-material.txt'), 'utf8').split(/\s+/).filter(Boolean)
);

/** @param {string} dir @returns {string[]} */
function archivos(dir) {
  return readdirSync(dir).flatMap((n) => {
    const p = join(dir, n);
    if (statSync(p).isDirectory()) return archivos(p);
    return /\.(svelte|js|html)$/.test(n) && !n.endsWith('.test.js') ? [p] : [];
  });
}

const ESCRITO = /class="[^"]*material-symbols-outlined[^"]*"[^>]*>\s*([a-z][a-z0-9_]*)\s*</g;

describe('la fuente de iconos recortada', () => {
  it('trae todos los iconos que el marcado nombra', () => {
    /** @type {string[]} */
    const faltan = [];
    for (const p of archivos(join(RAIZ, 'src'))) {
      const texto = readFileSync(p, 'utf8');
      for (const [, nombre] of texto.matchAll(ESCRITO)) {
        if (!LISTA.has(nombre)) faltan.push(`${nombre} (${p.slice(RAIZ.length + 1)})`);
      }
    }
    // Si falla: correr scripts/recortar-iconos.py (las instrucciones están en
    // su encabezado) y commitear la fuente y la lista nuevas.
    expect(faltan).toEqual([]);
    // Recorre todo src: en un volumen montado de Windows tarda ~11 s.
  }, 60000);

  it('la lista no está vacía y trae los que usa Inventario', () => {
    for (const n of ['warehouse', 'home_work', 'person_pin', 'directions_car', 'expand_more']) {
      expect(LISTA.has(n), n).toBe(true);
    }
  });
});
