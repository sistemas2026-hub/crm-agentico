/**
 * El personal del proveedor (28/11/2026), para elegir qué usuario es cada
 * técnico de campo en Programación → El contrato de instalación.
 *
 * Lo da el motor, que es el que habla con el proveedor:
 * GET /configuracion/personal-del-proveedor en nucleo/canales/api.py. Solo lee,
 * y trae solo el id y el nombre de cada usuario (sin correo ni usuario). Lo
 * que se muestra y se guarda de la tabla está en
 * $lib/supervisor/tecnicos-en-el-proveedor.js (puro).
 */
import { headersMotor } from './motor-headers.js';
import { destinoDelAsistente } from './tenant.js';

/** @typedef {import('$lib/supervisor/tecnicos-en-el-proveedor.js').Personal} Personal */

/** Cuánto se espera al motor (que le pregunta al proveedor) antes de rendirse. */
export const PLAZO_PERSONAL_MS = 15000;

/**
 * Lo que dice el motor. `null` si no contesta: la pantalla lo dice y NO
 * muestra la tabla, para que un guardado no la borre.
 * @param {any} locals @param {typeof fetch} fetch
 * @returns {Promise<Personal | null>}
 */
export async function leerPersonal(locals, fetch) {
  const cfg = await destinoDelAsistente(locals, fetch);
  if (!cfg) return null;
  try {
    //  CON TIEMPO LÍMITE (CLAUDE.md §3.4): sin él, un proveedor colgado deja la
    //  tabla «cargando» para siempre. Pasado el plazo, la pantalla dice que no
    //  se pudo leer, como cuando falla.
    const r = await fetch(
      `${cfg.baseUrl}/configuracion/personal-del-proveedor?tenant=${encodeURIComponent(cfg.tenant)}`,
      { headers: headersMotor(), signal: AbortSignal.timeout(PLAZO_PERSONAL_MS) }
    );
    return r.ok ? await r.json() : null;
  } catch {
    return null;
  }
}
