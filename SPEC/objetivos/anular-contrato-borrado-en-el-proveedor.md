# Anular y devolver al técnico un contrato cuyo servicio se borró en WispHub

**Fecha:** 04/12/2026 · **Estado:** diseño para aprobar

## El pedido

Caso real: OT-576. El contrato C-2026-000576 creó el servicio 8096 en WispHub. Alguien lo borró a mano y el contrato quedó trabado:
- los avisos siguen fallando («No se pudieron escribir el costo y el serial», «Se pidió demasiadas veces»);
- la plataforma no ofrece ninguna salida.

El usuario pidió poder «mandar para atrás» desde la plataforma y, si vuelve a fallar, reiniciar desde ahí. Eligió dos botones, los dos **solo para gestión**:

1. **«Anular y devolver al técnico»**: anula el contrato y la orden vuelve al técnico para firmar uno nuevo.
2. **«Reiniciar los intentos»**: para el contrato del proveedor cuando dice «se pidió demasiadas veces».

## Qué existe hoy (mapa de arquitecto-dexter, 04/12/2026)

- `anular()` (`campo/contrato.py:1173`) solo anula contratos `firmado`. Uno en `instalacion` o `en_el_isp` no tiene salida, a propósito: anularlo dejaría al cliente creado en WispHub y otro nuevo en camino.
- `requerir_correccion` (`campo/services/transiciones.py:217`) devuelve la orden al técnico, pero:
  - solo desde la validación `pendiente` o `requiere_revision`, porque `aprobado` es terminal;
  - pide requisitos que sean evidencias.
- La lectura de WispHub busca por IP o por cédula, nunca por número de servicio. `GET /api/clientes/?id_servicio=` está medido; `/api/instalaciones/?id_servicio=` **no**. WispHub **reutiliza los números** al borrar.
- El contrato del proveedor usa como clave idempotente `contrato_del_proveedor:{id}:{intento}`. Volver el contador a 0 repetiría claves ya usadas, y el motor devolvería la respuesta vieja.

## Decisiones (las recomendadas; el usuario las toma así salvo que diga otra cosa)

1. **Antes de anular, se comprueba en WispHub (solo lectura) que el servicio no existe.** El motor tiene una ruta nueva de lectura que devuelve solo `existe` / `no_existe` / `no_se_pudo`, sin filas. Mira el número del contrato:
   - en la lista de **clientes** (`?id_servicio=`, ya medido);
   - en la de **instalaciones** por número, si `verificador-de-api` confirma el filtro con el método del valor imposible; si no lo confirma, por la IP y la cédula del contrato.

   Si existe, o no se pudo leer, **no se anula**, y se dice por qué. «Existe» puede ser otro registro, porque WispHub reutiliza los números. El filtro por número es **configuración**: un campo en `ParametrosDeBusquedaPorIp`, declarado por lista en el YAML del tenant.
2. **`aprobado` deja de ser terminal solo por este camino.** Es una transición nueva y explícita, con este orden:
   - se anula el contrato y se exige que no haya nada en vuelo (alta, activación, contrato del proveedor, fotos);
   - la orden vuelve a `correccion_requerida`;
   - la bitácora registra un evento `contrato_anulado_borrado_en_el_proveedor` con quién, cuándo, el motivo y el número viejo.

   Todo en una transacción, con la condición dentro de la misma sentencia.
3. **Lo que la devolución le pide al técnico: «Firmar un contrato nuevo»**, no una foto. El servidor borra la respuesta «Hecho» de las verificaciones `se_marca_con: contrato`; si no, la app las dejaría marcadas por la vuelta anterior. Al finalizar otra vez, el alta nueva sale sola, porque hay un contrato `firmado`.
4. **«Reiniciar los intentos» no vuelve el contador a 0.** El contrato pasa a una **ronda** nueva y el número de ronda entra en el `origen`, así cada pedido tiene una clave nueva y legítima: lo pidió una persona después de mirar. Queda escrito quién reinició. El motor acepta el `origen` con ronda.
5. **La ONU en SmartOLT no se toca.** Al anular, la pantalla avisa que la ONU sigue autorizada con el nombre anterior, para que la oficina decida qué hacer con ella.

## Fuera de alcance

- Borrar algo en WispHub desde Dexter. La baja ya la hizo una persona allá; acá solo se comprueba.
- Un botón «volver a crear con los mismos datos». El usuario eligió anular y devolver.

## Verificación

- Pruebas del backend contra PostgreSQL real:
  - se anula solo si el motor dice `no_existe`;
  - se niega con `existe`, con `no_se_pudo` y con algo en vuelo;
  - la orden vuelve a `correccion_requerida` con su evento;
  - las verificaciones del contrato quedan sin «Hecho»;
  - la ronda da claves nuevas.
- Motor: `test_nucleo_sin_tenants`, más una prueba de la ruta nueva (sí/no sin filas) y de la ronda en el `origen`.
- Web: vitest de los dos botones. App: que la orden devuelta pida firmar el contrato nuevo.
- Agentes: `verificador-de-api` antes de usar el filtro; `auditor-de-frontera` y `revisor-de-pii` en paralelo; `auditor-independiente` al cerrar.
