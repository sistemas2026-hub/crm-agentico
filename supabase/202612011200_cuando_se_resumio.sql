-- =============================================================================
--  CUANDO SE RESUMIO  -  la hora y el autor del resumen de una conversacion
-- =============================================================================
--
--  Por que existe (01/12/2026)
--  ---------------------------
--  La bandeja gano un boton para hacer o actualizar el resumen de una
--  conversacion (nucleo/seguimiento/resumen.py::redactar_para_el_equipo). El
--  usuario pidio, en el mismo pedido: «que se guarde registro de cuando fue
--  la ultima que se preparo resumen». Sin eso, quien mira un resumen no sabe
--  si es de antes o de despues de los ultimos mensajes del cliente -- que es
--  justo lo que decide si hay que actualizarlo.
--
--  QUE GUARDA
--  ----------
--    resumen_en      cuando se escribio el resumen que esta puesto ahora.
--    resumen_origen  quien lo escribio:
--                      'persona'      con el boton de la bandeja
--                      'escalada'     la IA, al pasarle el caso a una persona
--                      'inactividad'  la IA, al cerrar por inactividad
--    resumen_por     el nombre de la persona, solo con origen 'persona'. Lo
--                    arma el proxy del CRM desde la SESION, nunca el
--                    navegador (django-crm/frontend/src/lib/server/v2/autor.js).
--
--  Se sellan solo cuando el texto del resumen CAMBIA: al cerrar por
--  inactividad se reusa el de la escalada, y volver a sellarlo diria que se
--  preparo uno nuevo cuando no.
--
--  NULL es "no se sabe": todo resumen anterior a esta migracion. Se muestra
--  como "sin registro de cuando", no se inventa una hora. No se completa con
--  escalada_en: el resumen de una conversacion cerrada por inactividad no es
--  de esa hora.
--
--  SE PUEDE APLICAR DESPUES DEL DEPLOY
--  -----------------------------------
--  nucleo/persistencia/db.py pregunta si las columnas existen antes de
--  nombrarlas (_hay_columnas_del_resumen): con el codigo nuevo y sin esta
--  migracion el resumen se escribe igual, sin la hora. Mismo criterio que
--  202611131400_autor_del_historial.sql.
-- =============================================================================

alter table asistente.conversations
  add column if not exists resumen_en timestamptz,
  add column if not exists resumen_por text,
  add column if not exists resumen_origen text;

alter table asistente.conversations
  drop constraint if exists conversations_resumen_origen_check;

alter table asistente.conversations
  add constraint conversations_resumen_origen_check
  check (resumen_origen is null
         or resumen_origen in ('persona', 'escalada', 'inactividad'));

comment on column asistente.conversations.resumen_en is
  'Cuando se escribio el resumen que esta puesto. NULL = no se sabe (anterior '
  'al 01/12/2026). Se sella solo cuando el texto cambia.';

comment on column asistente.conversations.resumen_por is
  'Quien lo escribio con el boton de la bandeja (nombre o email de la sesion '
  'del CRM). NULL cuando lo escribio la IA o no se sabe.';

comment on column asistente.conversations.resumen_origen is
  'persona = boton de la bandeja; escalada = la IA al escalar; inactividad = la '
  'IA al cerrar por inactividad. NULL = no se sabe.';
