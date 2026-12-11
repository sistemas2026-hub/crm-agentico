# Plan: anular y devolver al técnico + reiniciar los intentos

**Spec:** `SPEC/objetivos/anular-contrato-borrado-en-el-proveedor.md` (aprobado el 05/12/2026).
**Ejecución:** directa, en el worktree `C:\wt-cierre`. Revisión final con un revisor nuevo. Push solo con el «haz el push» del usuario.

## Restricciones

- **Solo gestión** puede usar los dos botones (`_exigir_gestion`).
- **La comprobación en WispHub es solo lectura.** Responde `existe`, `no_existe` o `no_se_pudo`, y el motivo va sin datos del cliente.
- `existe` o `no_se_pudo` **nunca** anulan.
- **Nada en vuelo:** no se anula con alta, activación, contrato del proveedor o fotos pedidas o en curso.
- `/api/instalaciones/?id_servicio=` **no está verificado**: el disco lleno impidió medirlo. La comprobación busca por la IP y la cédula del contrato en las dos listas, con lo que ya existe (`_quien_tiene`, `_con_el_documento`).

## Tareas

1. **Motor: `sigue_en_el_proveedor`.**
   - `nucleo/seguimiento/alta_de_cliente.py`: devuelve `EXISTE`, `NO_EXISTE` o `NO_SE_PUDO_COMPROBAR`. `EXISTE` si alguna fila de clientes o instalaciones, por la IP o por la cédula, tiene ese número de servicio.
   - Ruta nueva: `POST /interno/contrato/<id>/sigue-en-el-proveedor`, con cuerpo `{datos, id_servicio}`.
   - Pruebas en `tests/test_sigue_en_el_proveedor.py`.
2. **Motor: la ronda en `preparar-contrato-proveedor`.** Un campo opcional `ronda`, de 1 a 10. Con `ronda` vacío o 1, el `origen` es el de siempre; desde la 2, `contrato_del_proveedor:<id>:r<ronda>:<intento>`. Prueba en `tests/test_contrato_del_proveedor.py`.
3. **Backend: anular y devolver.**
   - `alta_en_el_isp.sigue_en_el_proveedor(contrato)` llama al motor.
   - `contrato.anular_borrado_en_el_proveedor(contrato, profile, motivo)`: comprueba, anula y devuelve en una sola transacción.
   - `transiciones.devolver_por_contrato_anulado`: desde `aprobado`, `pendiente` o `requiere_revision`; la orden pasa a `correccion_requerida`; registra el evento `contrato_anulado_borrado_en_el_proveedor`; borra el «Hecho» de las verificaciones `se_marca_con: contrato`.
   - Vista `AnularYDevolverView` y la marca `se_puede_anular_y_devolver` en `como_dict`.
   - Pruebas contra PostgreSQL.
4. **Backend: reiniciar los intentos.**
   - Migración con `firma_proveedor_ronda`.
   - `pedir` manda la ronda.
   - `reiniciar_intentos(contrato, profile)`: sube la ronda, pone el intento en 0 y deja registro.
   - Vista y marca `se_puede_reiniciar_intentos`.
   - Pruebas.
5. **Web:** los dos botones en «Por activar» (`instalaciones/+page.svelte`, `+page.server.js`, `lib/server/v2/contrato.js`), con sus pruebas vitest.
6. **App:** una orden devuelta sin contrato vigente desmarca la verificación del contrato, y la app pasa a la 1.0.48. Prueba en `instalacion_en_la_ejecucion_test`.
7. **Cierre:** PRD, revisión final con `auditor-de-frontera` y `revisor-de-pii`, guardas, push y APK.

## Registro
