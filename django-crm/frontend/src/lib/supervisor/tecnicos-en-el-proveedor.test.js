import { describe, expect, it } from 'vitest';
import { render } from 'svelte/server';

import TablaDeTecnicos from './TablaDeTecnicos.svelte';
import {
  elegidos,
  filasDeTecnicos,
  llano,
  sugerirUsuario,
  tecnicosDelFormulario
} from './tecnicos-en-el-proveedor.js';

/**
 * EL TÉCNICO EN LA FICHA DEL PROVEEDOR (28/11/2026). La oficina elige una vez
 * qué usuario de WispHub es cada técnico de campo; la pantalla sugiere el del
 * mismo nombre y NO lo elige sola.
 */

//  Nombres de personal inventados, con la forma de los reales (mayúsculas,
//  tildes, nombres completos).
const PERSONAL = [
  { id: '1428053', nombre: 'Mario Vasquez' },
  { id: '1425058', nombre: 'TOMAS ENRIQUE MORENO' },
  { id: '1400001', nombre: 'José Pérez' },
  { id: '1400002', nombre: 'Jose Perez Gil' },
  { id: '1400003', nombre: 'Oficina' }
];
const TECNICOS = [
  { profile: 'p-1', nombre: 'MARIO VÁSQUEZ' },
  { profile: 'p-2', nombre: 'Tomas Moreno' },
  { profile: 'p-3', nombre: 'Ana Ruiz' }
];

describe('la sugerencia: el usuario que parece ser ese técnico', () => {
  it('compara sin tildes ni mayúsculas', () => {
    expect(llano('  MARIO   VÁSQUEZ ')).toBe('mario vasquez');
    expect(sugerirUsuario('MARIO VÁSQUEZ', PERSONAL)).toBe('1428053');
  });

  it('con dos palabras del nombre alcanza, si hay uno solo', () => {
    expect(sugerirUsuario('Tomas Moreno', PERSONAL)).toBe('1425058');
  });

  it('dos que se parecen igual: no sugiere ninguno', () => {
    //  «José Pérez» es igual a uno, pero «Jose Perez» también está en «Jose Perez Gil».
    expect(sugerirUsuario('Jose Perez', PERSONAL)).toBe('1400001');
    expect(sugerirUsuario('Perez', PERSONAL)).toBe('');
  });

  it('sin parecido, o con una sola palabra, nada', () => {
    expect(sugerirUsuario('Ana Ruiz', PERSONAL)).toBe('');
    expect(sugerirUsuario('Mario', PERSONAL)).toBe('');
    expect(sugerirUsuario('', PERSONAL)).toBe('');
  });
});

describe('las filas de la tabla', () => {
  it('cada técnico con lo guardado y lo sugerido; lo guardado manda', () => {
    const filas = filasDeTecnicos(TECNICOS, [{ profile: 'p-2', id: '1400003', nombre: 'Oficina' }], PERSONAL);
    expect(filas.map((f) => [f.profile, f.id, f.sugerido, f.yaNoEsta, f.deBaja])).toEqual([
      ['p-1', '', '1428053', false, false],
      ['p-2', '1400003', '1425058', false, false],
      ['p-3', '', '', false, false]
    ]);
    expect(elegidos(filas)).toBe(1);
  });

  it('un usuario guardado que ya no está en el proveedor se marca', () => {
    const [f] = filasDeTecnicos([TECNICOS[0]], [{ profile: 'p-1', id: '999', nombre: 'Se fue' }], PERSONAL);
    expect(f.yaNoEsta).toBe(true);
    expect(f.guardadoComo).toBe('Se fue');
  });

  it('un técnico guardado que ya no está en campo NO desaparece (el guardado lo borraría)', () => {
    const filas = filasDeTecnicos(TECNICOS, [{ profile: 'p-9', id: '1428053', nombre: 'Mario Vasquez' }], PERSONAL);
    expect(filas.at(-1)).toMatchObject({ profile: 'p-9', id: '1428053', deBaja: true });
  });
});

describe('lo que viaja al guardar', () => {
  /** @param {Record<string, string>} campos */
  const formulario = (campos) => {
    const f = new FormData();
    for (const [k, v] of Object.entries(campos)) f.set(k, v);
    return f;
  };

  it('sin la tabla en pantalla no viaja nada (lo guardado no se toca)', () => {
    expect(tecnicosDelFormulario(formulario({ nit: '900' }))).toBe(undefined);
  });

  it('cada técnico con su usuario y el nombre que tenía en la lista', () => {
    expect(tecnicosDelFormulario(formulario({
      tecnicos_en_el_formulario: '1',
      personal_nombres: JSON.stringify({ 1428053: 'Mario Vasquez' }),
      tecnico_profile_0: 'p-1', tecnico_usuario_0: '1428053',
      tecnico_profile_1: 'p-2', tecnico_usuario_1: ''
    }))).toEqual([
      { profile: 'p-1', id: '1428053', nombre: 'Mario Vasquez' },
      { profile: 'p-2', id: '', nombre: '' }
    ]);
  });

  it('una lista de nombres rota no impide guardar los usuarios', () => {
    expect(tecnicosDelFormulario(formulario({
      tecnicos_en_el_formulario: '1', personal_nombres: '{roto',
      tecnico_profile_0: 'p-1', tecnico_usuario_0: '1428053'
    }))).toEqual([{ profile: 'p-1', id: '1428053', nombre: '' }]);
  });
});

describe('la tabla, por lo que dibuja', () => {
  /** @param {any[]} guardados */
  const pintar = (guardados) => render(TablaDeTecnicos, {
    props: { filas: filasDeTecnicos(TECNICOS, guardados, PERSONAL), personal: PERSONAL }
  }).body.replace(/<!--[^>]*-->/g, '');

  it('marca el sugerido sin elegirlo', () => {
    const html = pintar([]);
    expect(html).toContain('Mario Vasquez · sugerido');
    expect(html).not.toMatch(/<option[^>]*selected[^>]*>Mario Vasquez/);
  });

  it('avisa si el usuario guardado ya no está en WispHub', () => {
    const html = pintar([{ profile: 'p-1', id: '999', nombre: 'Se fue' }]);
    expect(html).toContain('Se fue (ya no está en WispHub)');
    expect(html).toContain('el usuario guardado ya no está en WispHub');
  });

  it('sin técnicos de campo, dice dónde se cargan', () => {
    const html = render(TablaDeTecnicos, { props: { filas: [], personal: PERSONAL } }).body;
    expect(html).toContain('Cuadrillas');
  });
});
