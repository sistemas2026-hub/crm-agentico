<script>
  /**
   * EL TÉCNICO EN LA FICHA DEL PROVEEDOR (28/11/2026): las filas de la tabla de
   * Programación → El contrato de instalación. Cada técnico de campo con su
   * usuario en el proveedor.
   *
   * La lista solo marca el «sugerido» (el usuario con el mismo nombre): no lo
   * elige. Lo decidió el usuario: la oficina elige. Y la lista muestra lo
   * guardado, no lo que recuerde el navegador (autocomplete="off" en el
   * formulario: con la tabla de ancho de banda se guardó un perfil que nadie
   * eligió, 27/11/2026).
   */
  /** @type {{ filas: import('./tecnicos-en-el-proveedor.js').Fila[],
   *   personal: import('./tecnicos-en-el-proveedor.js').Usuario[] }} */
  let { filas, personal } = $props();

  //  El nombre de cada usuario viaja con el formulario para guardarlo junto al
  //  id (se muestra si un día ese usuario ya no está en el proveedor).
  const nombres = $derived(JSON.stringify(Object.fromEntries(personal.map((u) => [u.id, u.nombre]))));
</script>

<input type="hidden" name="personal_nombres" value={nombres} />
{#each filas as fila, i}
  <div class="snoc-fila" style="gap:var(--snoc-xs); flex-wrap:wrap; align-items:center;">
    <input type="hidden" name={`tecnico_profile_${i}`} value={fila.profile} />
    <span class="snoc-body-sm" style="flex:1; min-width:12rem;">
      {fila.nombre}
      {#if fila.deBaja}<span class="snoc-secundario"> · lo guardado se conserva</span>{/if}
    </span>
    <select class="snoc-select" name={`tecnico_usuario_${i}`} value={fila.id}
            aria-label={`Usuario en WispHub de ${fila.nombre}`}>
      <option value="">Sin elegir</option>
      {#if fila.yaNoEsta}
        <option value={fila.id}>{fila.guardadoComo || fila.id} (ya no está en WispHub)</option>
      {/if}
      {#each personal as u}
        <option value={u.id}>{u.nombre}{u.id === fila.sugerido ? ' · sugerido' : ''}</option>
      {/each}
    </select>
  </div>
  {#if fila.yaNoEsta}
    <span class="snoc-body-sm snoc-error-txt">
      {fila.nombre}: el usuario guardado ya no está en WispHub. Elige otro, o la ficha queda sin técnico.
    </span>
  {/if}
{:else}
  <span class="snoc-body-sm snoc-secundario">
    No hay técnicos de campo con cuenta. Se cargan en Supervisor NOC → Cuadrillas.
  </span>
{/each}
