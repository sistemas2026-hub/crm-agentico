/**
 * El modo entrenamiento de las fotos (05/12/2026): una persona le dice al
 * evaluador si una foto estaba bien o mal.
 *
 * El usuario: «como hago en modo entrenamiento para que sepa que una foto está
 * bien». La corrección queda como una fila NUEVA al lado de lo que dijo el
 * evaluador (backend: campo/correccion_de_foto.py), y es la que vale en la
 * revisión: una foto marcada «Está bien» deja de pedir una mirada.
 *
 * Mismo proxy que `probar-instruccion`: el token del backend vive en una cookie
 * del servidor, el permiso lo decide el backend (gestión) y acá se repite el
 * gate de rol. Solo viajan el veredicto y la razón.
 */

import { env } from '$env/dynamic/private';
import { env as publicEnv } from '$env/dynamic/public';

const API_BASE_URL = `${env.PRIVATE_DJANGO_API_URL || publicEnv.PUBLIC_DJANGO_API_URL}/api`;

/** El mismo conjunto que campo/permissions.py::ROLES_GESTION. */
const ROLES_GESTION = new Set(['ADMIN', 'SUPERVISOR', 'OPERACIONES']);
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** @type {import('./$types').RequestHandler} */
export async function POST({ params, cookies, locals, request }) {
  if (!locals.user) return new Response(null, { status: 401 });
  if (!ROLES_GESTION.has(locals.profile?.role)) return new Response(null, { status: 403 });
  if (!UUID_RE.test(params.id)) return new Response(null, { status: 404 });

  const accessToken = cookies.get('jwt_access');
  if (!accessToken) return new Response(null, { status: 401 });

  let cuerpo;
  try {
    cuerpo = await request.json();
  } catch {
    return new Response(JSON.stringify({ error: 'CUERPO_INVALIDO' }), {
      status: 400,
      headers: { 'content-type': 'application/json' }
    });
  }

  const upstream = await fetch(`${API_BASE_URL}/campo/evidencias/${params.id}/correccion/`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${accessToken}`, 'content-type': 'application/json' },
    //  SOLO lo que esta ruta acepta.
    body: JSON.stringify({
      veredicto: String(cuerpo?.veredicto ?? ''),
      razon: String(cuerpo?.razon ?? '')
    }),
    signal: request.signal
  });

  const texto = await upstream.text();
  return new Response(texto, {
    status: upstream.status,
    headers: { 'content-type': 'application/json' }
  });
}
