/**
 * Las lecciones de las fotos (05/12/2026): el paso al backend de sus cuatro
 * rutas. La lógica, con su porqué, en `campo/leccion_de_foto.py`.
 *
 * Mismo proxy que `evidencias/[id]/correccion`: el token del backend vive en
 * una cookie del servidor, el permiso lo decide el backend (gestión) y acá se
 * repite el gate de rol. Es una función y no cuatro copias porque las cuatro
 * rutas hacen lo mismo con otra dirección y otro cuerpo.
 *
 * CON PLAZO (CLAUDE.md §3.4): el examen vuelve a mirar varias fotos y tarda;
 * sin plazo, un motor colgado deja la pantalla «mirando» para siempre. Un
 * plazo vencido contesta 504 con un texto que la pantalla puede mostrar.
 */
import { env } from '$env/dynamic/private';
import { env as publicEnv } from '$env/dynamic/public';

const API_BASE_URL = `${env.PRIVATE_DJANGO_API_URL || publicEnv.PUBLIC_DJANGO_API_URL}/api`;

/** El mismo conjunto que campo/permissions.py::ROLES_GESTION. */
const ROLES_GESTION = new Set(['ADMIN', 'SUPERVISOR', 'OPERACIONES']);
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Lo que espera una ruta corta. */
export const PLAZO_CORTO_MS = 20_000;
/**
 * El examen. El backend espera hasta 60 s la foto que se enseña y después da
 * 90 s al examen entero (`leccion_de_foto.ESPERA_DE_ESTA_FOTO` y
 * `PLAZO_DEL_EXAMEN`): 150 s, y acá se espera un poco más.
 */
export const PLAZO_DEL_EXAMEN_MS = 170_000;

/**
 * `no-store`: una lección es texto libre de una persona y la respuesta trae
 * quién la enseñó; no se queda en la caché de ningún navegador.
 */
const CABECERAS = { 'content-type': 'application/json', 'cache-control': 'no-store' };

/** @param {number} status @param {Record<string, unknown>} cuerpo */
const json = (status, cuerpo) => new Response(JSON.stringify(cuerpo), { status, headers: CABECERAS });

/**
 * @param {{ params: { id: string }, cookies: import('@sveltejs/kit').Cookies, locals: App.Locals, request: Request }} evento
 * @param {(id: string) => string} ruta la ruta del backend, sin `/api`
 * @param {{ method?: 'GET' | 'POST', cuerpo?: Record<string, unknown>, plazoMs?: number, escribe?: boolean }} [opciones]
 *   `cuerpo` es SOLO lo que esa ruta acepta: nunca el cuerpo del navegador entero.
 *   `escribe`: la ruta guarda o quita algo. Si no contesta, NO se puede decir
 *   «no se guardó nada»: el backend pudo haberlo hecho y la respuesta perderse.
 */
export async function pasarAlBackend(evento, ruta, opciones = {}) {
  const { params, cookies, locals, request } = evento;
  if (!locals.user) return new Response(null, { status: 401 });
  if (!ROLES_GESTION.has(locals.profile?.role)) return new Response(null, { status: 403 });
  //  Lo que va en la URL del backend se valida antes: un id que no es UUID no
  //  puede convertirse en otra ruta.
  if (!UUID_RE.test(params.id)) return new Response(null, { status: 404 });
  const accessToken = cookies.get('jwt_access');
  if (!accessToken) return new Response(null, { status: 401 });

  const { method = 'POST', cuerpo, plazoMs = PLAZO_CORTO_MS, escribe = false } = opciones;
  try {
    const upstream = await fetch(`${API_BASE_URL}${ruta(params.id)}`, {
      method,
      headers: {
        Authorization: `Bearer ${accessToken}`,
        ...(cuerpo ? { 'content-type': 'application/json' } : {})
      },
      body: cuerpo ? JSON.stringify(cuerpo) : undefined,
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(plazoMs)])
    });
    //  El estado se respeta tal cual: un 409 del backend —«primero marca la
    //  foto», «cambiaron las lecciones»— es información para quien enseña.
    return new Response(await upstream.text(), { status: upstream.status, headers: CABECERAS });
  } catch (e) {
    const vencio = /** @type {any} */ (e)?.name === 'TimeoutError';
    const queHacer = escribe
      ? 'No se sabe si quedó hecho: cierra y vuelve a abrir el entrenamiento para verlo.'
      : 'No se guardó nada: vuelve a probar.';
    return json(vencio ? 504 : 502, {
      error: vencio ? 'PLAZO' : 'SIN_BACKEND',
      detalle: `${vencio ? 'Dexter tardó demasiado en contestar.' : 'No se pudo hablar con el servidor.'} ${queHacer}`
    });
  }
}

/** El cuerpo JSON de la petición, o `null` si no lo es. @param {Request} request */
export async function cuerpoDe(request) {
  try {
    return await request.json();
  } catch {
    return null;
  }
}

/** La respuesta a un cuerpo que no es JSON. */
export const cuerpoInvalido = () => json(400, { error: 'CUERPO_INVALIDO' });
