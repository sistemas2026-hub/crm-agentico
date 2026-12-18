import { describe, expect, it } from 'vitest';

import { filasDeMeta, medidorDelCupo, MOTIVO_ES, nombreDelTipo } from './whatsapp.js';

const conMeta = (meta) => ({ cupo_servicio_gratis: 1000, meta });

describe('WhatsApp en el mes', () => {
  it('el medidor cuenta las respuestas que Meta contó, gratis y cobradas', () => {
    const m = medidorDelCupo(conMeta({ disponible: true, servicio_gratis: 250, servicio_cobrado: 0 }));
    expect(m).toEqual({ usados: 250, cupo: 1000, cobrados: 0, pct: 0.25, pasado: false });
  });

  it('pasado el cupo, lo dice y el medidor no se sale del círculo', () => {
    const m = medidorDelCupo(conMeta({ disponible: true, servicio_gratis: 1000, servicio_cobrado: 40 }));
    expect(m?.pasado).toBe(true);
    expect(m?.cobrados).toBe(40);
    expect(m?.pct).toBe(1);
  });

  it('SIN DATO DE META NO HAY MEDIDOR: un «0 de 1.000» con el canal apagado diría «no se usó nada»', () => {
    expect(medidorDelCupo(conMeta({ disponible: false, motivo: 'canal_apagado' }))).toBe(null);
    expect(medidorDelCupo(null)).toBe(null);
    expect(medidorDelCupo({ meta: { disponible: true } })).toBe(null);
  });

  it('cada motivo de «no hay dato» se dice en palabras', () => {
    expect(MOTIVO_ES.canal_apagado).toContain('todavía no está conectado');
    expect(MOTIVO_ES.meta_no_contesta).toContain('Meta no devolvió');
  });

  it('las filas de Meta salen en castellano, las de más volumen primero', () => {
    const f = filasDeMeta(conMeta({
      disponible: true,
      filas: [
        { categoria: 'UTILITY', tipo: 'REGULAR', volumen: 3, costo: 0.03 },
        { categoria: 'SERVICE', tipo: 'FREE_CUSTOMER_SERVICE', volumen: 90, costo: 0 },
        { categoria: 'NUEVA', tipo: 'OTRO', volumen: 1, costo: null }
      ]
    }));
    expect(f.map((x) => x.categoria_es)).toEqual(['Respuestas (servicio)', 'Avisos (utilidad)', 'NUEVA']);
    expect(f[0].tipo_es).toBe('gratis');
    expect(f[1].tipo_es).toBe('cobrado');
    expect(f[2].tipo_es).toBe('OTRO');
    expect(filasDeMeta(conMeta({ disponible: false }))).toEqual([]);
  });

  it('el tipo de caso se lee en castellano', () => {
    expect(nombreDelTipo('soporte_tecnico')).toBe('Soporte técnico');
    expect(nombreDelTipo('facturacion')).toBe('Facturación');
    expect(nombreDelTipo('sin_tipo')).toBe('Sin clasificar');
  });
});
