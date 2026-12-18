import { describe, it, expect } from 'vitest';
import { palomitaDe } from './palomita-de-entrega.js';

/**
 * LOS NOMBRES VAN A MANO, Y NO IMPORTADOS DEL MODULO  --  20/11/2026
 * ------------------------------------------------------------------
 * La primera versión de este archivo hacía `it.each(SIN_PALOMITA)` y
 * `toEqual([...AFIRMAN_ENTREGA])`, o sea sacaba la respuesta esperada de la
 * misma constante que estaba verificando. Dos mutaciones sobrevivieron por
 * eso: vaciar `SIN_PALOMITA` dejaba la prueba iterando CERO casos y pasando,
 * y meter `desconocido` en `AFIRMAN_ENTREGA` cambiaba los dos lados de la
 * igualdad a la vez.
 *
 * Una prueba que deriva su expectativa de lo que mide no mide nada. Acá los
 * nombres están escritos, así que cambiar la tabla rompe la prueba, que es
 * exactamente lo que tiene que pasar.
 */
const AFIRMAN_ENTREGA = ['entregado', 'leido'];
const SIN_PALOMITA = ['descartado', 'fallido'];

/**
 * El defecto que estas pruebas existen para que no vuelva (20/11/2026):
 * `desconocido` --que `db.py::registrar_entrega` SÍ escribe cuando el envío a
 * Meta queda incierto-- caía en el `{:else}` de `MessageThread.svelte` y se
 * dibujaba con el DOBLE TILDE, el mismo de «Entregado». Un mensaje que pudo no
 * haber llegado se le mostraba al operador como entregado.
 *
 * Se afirma sobre el EFECTO (qué ícono sale, y si la pantalla afirma la
 * entrega), nunca sobre la redacción del texto.
 */

describe('la entrega incierta no se dibuja como entregada', () => {
  it('«desconocido» NO lleva el doble tilde', () => {
    //  ESTA es la línea que cazaba el defecto. Lo demás la rodea.
    expect(palomitaDe('desconocido').icono).not.toBe('dos-tildes');
  });

  it('«desconocido» no afirma la entrega', () => {
    expect(palomitaDe('desconocido').afirmaEntrega).toBe(false);
  });

  it('«desconocido» se dibuja como una pregunta', () => {
    expect(palomitaDe('desconocido').icono).toBe('interrogacion');
  });

  it('«desconocido» tiene texto propio, no la cadena cruda del estado', () => {
    const texto = palomitaDe('desconocido').texto;
    expect(texto).not.toBe('desconocido');
    expect(texto.length).toBeGreaterThan(0);
  });

  it('«desconocido» es un estado RECONOCIDO: tiene su entrada en el diccionario', () => {
    //  Sin esta línea, borrar `desconocido` de ENTREGA_TEXTO pasaba inadvertido:
    //  caía en la rama de «sin reconocer», que también evita el doble tilde y
    //  también evita decir «falló», así que las otras pruebas seguían verdes.
    //  El estado existe en el motor y la pantalla tiene que nombrarlo.
    expect(palomitaDe('desconocido').texto).not.toMatch(/^Sin reconocer:/);
  });

  it('su texto no dice que falló: eso invitaría a reenviar y el cliente lo recibiría dos veces', () => {
    expect(palomitaDe('desconocido').texto.toLowerCase()).not.toMatch(/fall|error|no se envi/);
  });
});

describe('solo dos estados pueden afirmar que el mensaje llegó', () => {
  it('«entregado» y «leido», y nadie más', () => {
    //  El universo entero del campo, incluido un estado que no existe: si
    //  mañana alguien agrega uno, tiene que entrar acá a mano y no colarse.
    const todos = ['pendiente', 'enviado', 'entregado', 'leido',
                   'desconocido', 'descartado', 'fallido', 'inventado_manana'];
    const afirman = todos.filter((e) => palomitaDe(e)?.afirmaEntrega);
    expect(afirman.sort()).toEqual([...AFIRMAN_ENTREGA].sort());
  });

  it('el doble tilde sale EXACTAMENTE para los que afirman la entrega', () => {
    const todos = ['pendiente', 'enviado', 'entregado', 'leido',
                   'desconocido', 'descartado', 'fallido', 'inventado_manana'];
    const conDobleTilde = todos.filter((e) => palomitaDe(e)?.icono === 'dos-tildes');
    expect(conDobleTilde.sort()).toEqual([...AFIRMAN_ENTREGA].sort());
  });
});

describe('un estado que la tabla no conoce cae del lado que no afirma nada', () => {
  it('se dibuja como pregunta, no como entregado', () => {
    expect(palomitaDe('un_estado_que_el_motor_agregue_manana')).toEqual({
      icono: 'interrogacion',
      texto: 'Sin reconocer: un_estado_que_el_motor_agregue_manana',
      afirmaEntrega: false
    });
  });

  it('el texto nombra el estado, para que quien lo vea sepa qué buscar', () => {
    expect(palomitaDe('zzz_raro').texto).toContain('zzz_raro');
  });
});

describe('lo que no se envió no lleva palomita', () => {
  it.each(SIN_PALOMITA)('«%s» no dibuja ninguna', (estado) => {
    expect(palomitaDe(estado)).toBeNull();
  });

  it.each([null, undefined, ''])('sin estado (%s) tampoco', (estado) => {
    expect(palomitaDe(estado)).toBeNull();
  });
});

describe('los estados que ya funcionaban siguen igual', () => {
  it('«pendiente» es el reloj', () => {
    expect(palomitaDe('pendiente').icono).toBe('reloj');
  });

  it('«enviado» es UN tilde: los acuses de Meta todavía lo pueden alcanzar', () => {
    expect(palomitaDe('enviado').icono).toBe('un-tilde');
  });

  it('«entregado» y «leido» conservan el doble tilde', () => {
    expect(palomitaDe('entregado').icono).toBe('dos-tildes');
    expect(palomitaDe('leido').icono).toBe('dos-tildes');
  });

  it('cada uno trae su palabra, que es lo que lee quien no distingue los tonos', () => {
    //  El comentario de MessageThread.svelte lo tiene medido: entregado y
    //  leido comparten ícono y sólo los separa el azul, y un 8% de la gente
    //  no distingue esos tonos. La palabra no es decorativa.
    expect(palomitaDe('entregado').texto).not.toBe(palomitaDe('leido').texto);
  });
});
