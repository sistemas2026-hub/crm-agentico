import { describe, expect, it } from 'vitest';
import { opcionesDeCondicion, condicionDe, ponerCondicion, condicionesParaGuardar } from './condiciones.js';

const campos = [
  { titulo: 'Contrato firmado', tipo: 'seleccion', opciones: ['Sí', 'No'], paso: 'Contrato' },
  { titulo: '¿Hay puerto disponible en la caja?', tipo: 'seleccion', opciones: ['Sí', 'No'], paso: 'Puerto y acceso' },
  { titulo: 'Precintos', tipo: 'texto', paso: 'Puerto y acceso' },
  { titulo: '', tipo: 'seleccion', opciones: ['A', 'B'], paso: 'Puerto y acceso' }
];

describe('«Mostrar solo si…» en el editor de plantillas', () => {
  it('ofrece cada respuesta de cada pregunta de opciones, primero las del mismo paso', () => {
    const o = opcionesDeCondicion(campos, 'puerto y acceso');
    expect(o.map((x) => x.texto)).toEqual([
      'Solo si «¿Hay puerto disponible en la caja?» es «Sí»',
      'Solo si «¿Hay puerto disponible en la caja?» es «No»',
      'Solo si «Contrato firmado» es «Sí»',
      'Solo si «Contrato firmado» es «No»'
    ]);
  });

  it('poner, leer y quitar la condición de un botón', () => {
    /** @type {any} */
    const b = {};
    const no = opcionesDeCondicion(campos, 'Puerto y acceso')[1];
    ponerCondicion(b, 'Puerto y acceso', 'censo', no.clave);
    expect(b.condiciones_de_botones).toEqual({
      'Puerto y acceso': { censo: { campo: '¿Hay puerto disponible en la caja?', valor: 'No' } }
    });
    expect(condicionDe(b, 'Puerto y acceso', 'censo')).toBe(no.clave);
    expect(condicionDe(b, 'Puerto y acceso', 'reportar')).toBe('');
    ponerCondicion(b, 'Puerto y acceso', 'censo', '');
    expect(b.condiciones_de_botones).toEqual({});
  });

  it('no guarda la condición de un paso que ya no existe ni la de un botón desmarcado', () => {
    const condiciones = {
      'Puerto y acceso': { censo: { campo: 'x', valor: 'No' }, onu: { campo: 'x', valor: 'Sí' } },
      'Paso borrado': { censo: { campo: 'x', valor: 'No' } }
    };
    expect(condicionesParaGuardar(condiciones, { 'Puerto y acceso': ['censo'] }, ['Puerto y acceso']))
      .toEqual({ 'Puerto y acceso': { censo: { campo: 'x', valor: 'No' } } });
    expect(condicionesParaGuardar(condiciones, {}, ['Puerto y acceso'])).toEqual({});
  });
});
