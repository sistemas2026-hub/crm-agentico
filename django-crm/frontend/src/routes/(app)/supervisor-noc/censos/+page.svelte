<script>
  /**
   * LOS CENSOS DE CAJAS LLENAS (02/12/2026). Ver campo/censo_de_caja.py.
   *
   * El usuario: «se realiza un censo en caso de que la caja esté llena; toca
   * validar los precintos de esa caja y confirmar que entre ellos haya un
   * usuario cancelado, y ocupar ese puerto». Acá la oficina configura qué
   * estados liberan un puerto, limpia la ficha del cancelado cuyo puerto ya se
   * usó, y ve los censos con el cliente de cada precinto.
   */
  import { enhance } from '$app/forms';
  import { avisar } from '$lib/supervisor/ui/avisos.svelte.js';

  /** @type {{ data: any, form: any }} */
  let { data, form } = $props();

  let guardando = $state(false);

  const cuando = (/** @type {string} */ iso) =>
    iso
      ? new Date(iso).toLocaleString('es-CO', {
          timeZone: 'America/Bogota', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit'
        })
      : '';

  const conAviso = () => async (/** @type {any} */ { result, update }) => {
    await update({ reset: false });
    guardando = false;
    if (result?.type === 'success') avisar(result.data?.hecho ?? 'Guardado.');
    else if (result?.type === 'failure') avisar(result.data?.error ?? 'No se pudo.', { tono: 'error' });
  };

  /** @type {Record<string, string>} */
  const COLOR = { libre: 'libre', ocupado: 'ocupado', revisar: 'revisar', no_se_pudo: 'revisar' };
</script>

<svelte:head>
  <title>Censos de caja · Supervisor NOC</title>
</svelte:head>

<div class="snoc">
  <div class="v2-scroll">
    <div class="snoc-lienzo">
      <header class="snoc-encabezado">
        <div class="snoc-encabezado-texto">
          <h1 class="snoc-h1">Censos de caja</h1>
          <p class="snoc-bajada">
            Cuando la caja está llena, el técnico anota los precintos de sus puertos y Dexter busca de quién es
            cada uno. Solo un cliente en un estado que libera —y de esa caja— deja el puerto libre. Si el
            técnico lo usa, la ficha del cliente viejo queda acá para limpiarla.
          </p>
        </div>
      </header>

      {#if data.sinPermiso}
        <p class="snoc-recuadro">Esta pantalla es de gestión. {data.error}</p>
      {:else}
        {#if data.error}<p class="snoc-recuadro error" role="alert">{data.error}</p>{/if}

        <!-- POR LIMPIAR: lo primero, porque es lo único que pide una acción. -->
        <section class="snoc-recuadro snoc-pila" style="gap:10px;">
          <h2 class="snoc-h3" style="margin:0;">Fichas por limpiar</h2>
          <p class="snoc-body-sm snoc-secundario" style="margin:0;">
            El técnico ocupó el puerto de un cliente cancelado. En el proveedor, a ese cliente hay que borrarle el
            precinto («Usuario Antena») y la caja («Password Antena»): si no, el próximo censo lo vuelve a encontrar.
            Dexter no lo hace solo porque escribir en la ficha de otro cliente la reemplaza entera.
          </p>
          {#if !(data.porLimpiar ?? []).length}
            <p class="snoc-body-sm" style="margin:0;">No hay fichas por limpiar.</p>
          {:else}
            <ul class="lista">
              {#each data.porLimpiar as l (l.id)}
                <li>
                  <div>
                    <b>Precinto {l.precinto}</b> · caja {l.caja} · OT-{l.orden_numero}
                    <span class="snoc-secundario">· usado {cuando(l.usada_en)}</span>
                    <div class="snoc-body-sm">
                      Servicio en el proveedor: <b>{(l.servicios ?? []).join(', ') || '—'}</b>
                      ({(l.estados ?? []).join(', ')})
                    </div>
                  </div>
                  <form method="POST" action="?/limpiada" use:enhance={conAviso}>
                    <input type="hidden" name="linea_id" value={l.id} />
                    <button class="snoc-btn" type="submit">Ya la limpié</button>
                  </form>
                </li>
              {/each}
            </ul>
          {/if}
        </section>

        <!-- LA CONFIGURACIÓN DE ESTA EMPRESA (CLAUDE.md §3.3). -->
        <form method="POST" action="?/configuracion" class="snoc-recuadro snoc-pila" style="gap:10px; margin-top:16px;"
              use:enhance={() => { guardando = true; return conAviso(); }}>
          <h2 class="snoc-h3" style="margin:0;">Qué libera un puerto</h2>
          {#if data.errorDeConfiguracion}
            <p class="error" role="alert">{data.errorDeConfiguracion}</p>
          {:else if data.configuracion}
            {#if !data.configuracion.tiene_la_busqueda}
              <p class="error">Tu empresa todavía no tiene cómo buscar un precinto en el proveedor: el censo no está
                disponible aunque pongas estados.</p>
            {:else if !data.configuracion.disponible}
              <p class="error">Sin ningún estado, ningún puerto se libera: el técnico no puede hacer censos.</p>
            {/if}
            <label class="snoc-campo-grupo">
              <span class="snoc-label">Estados del cliente que liberan su puerto (uno por renglón)</span>
              <textarea class="snoc-campo" name="estados_que_liberan" rows="3"
                        >{data.configuracion.estados_que_liberan.join('\n')}</textarea>
              <span class="snoc-body-sm snoc-secundario">Tal como los escribe el proveedor, por ejemplo «Cancelado».
                Un suspendido sigue siendo cliente.</span>
            </label>
            <label class="snoc-campo-grupo">
              <span class="snoc-label">Textos de caja que significan «no se sabe la caja» (uno por renglón)</span>
              <textarea class="snoc-campo" name="cajas_sin_dato" rows="2"
                        >{data.configuracion.cajas_sin_dato.join('\n')}</textarea>
              <span class="snoc-body-sm snoc-secundario">Por ejemplo «CAJA NO MARCADA»: cuenta como caja vacía, no
                como otra caja.</span>
            </label>
            <!-- EL PON Y LA DIRECCIÓN (03/12/2026): avisan, no deciden. -->
            <label class="snoc-campo-grupo">
              <span class="snoc-label">Estados del cliente que tienen ONU en la red (uno por renglón)</span>
              <textarea class="snoc-campo" name="estados_con_onu" rows="2"
                        >{(data.configuracion.estados_con_onu ?? []).join('\n')}</textarea>
              <span class="snoc-body-sm snoc-secundario">De estos clientes se lee en qué puerto PON está su ONU, para saber
                el de la caja y avisar del precinto que figura en otro. Vacío: no se consulta.
                {#if !data.configuracion.tiene_el_pon}<b>Tu empresa todavía no tiene cómo leer el PON.</b>{/if}</span>
            </label>
            <label class="snoc-campo-grupo">
              <span class="snoc-label">Umbral de dirección (0 a 1)</span>
              <input class="snoc-campo" name="umbral_de_direccion" inputmode="decimal" style="max-width:8rem;"
                     value={data.configuracion.umbral_de_direccion ?? ''} />
              <span class="snoc-body-sm snoc-secundario">Debajo de este parecido, la dirección de un cliente «no se parece»
                a las de la caja y el técnico ve un aviso. Vacío: sin aviso. Elígelo con
                <code>medir_direcciones_del_censo</code>, no a ojo.</span>
            </label>
            <div><button class="snoc-btn snoc-btn-primario" type="submit" disabled={guardando}>
              {guardando ? 'Guardando…' : 'Guardar'}</button></div>
          {/if}
        </form>

        <!-- LOS ÚLTIMOS CENSOS, con el cliente de cada precinto. -->
        <section class="snoc-pila" style="gap:10px; margin-top:16px;">
          <h2 class="snoc-h3" style="margin:0;">Últimos censos</h2>
          {#if !(data.censos ?? []).length}
            <p class="snoc-body-sm snoc-secundario">Todavía no hay censos.</p>
          {/if}
          <!-- Los de una orden van juntos (03/12/2026): arriba el último, los
               anteriores adentro. Seis «Consultar» eran seis filas iguales. -->
          {#snippet tabla(/** @type {any} */ c)}
            {#if c.pon_de_la_caja}<p class="snoc-body-sm" style="margin:8px 0 0;">{c.pon_de_la_caja}</p>{/if}
            <table>
              <thead><tr><th>Precinto</th><th>Veredicto</th><th>Cliente</th><th>Servicio</th><th>Estado</th><th></th></tr></thead>
              <tbody>
                {#each c.precintos as p (p.id)}
                  <tr>
                    <td>{p.precinto}</td>
                    <td><span class="veredicto {COLOR[p.veredicto] ?? ''}">{p.veredicto_etiqueta}</span>
                      {#if p.aviso}<div class="aviso">{p.aviso}</div>{/if}
                      {#if p.donde_figura}<div class="snoc-body-sm">{p.donde_figura}</div>{/if}
                      {#if p.donde_buscar}<div class="snoc-body-sm">{p.donde_buscar}</div>{/if}</td>
                    <!-- El nombre (03/12/2026): uno por renglón si el precinto tiene varios clientes. -->
                    <td>{#each (p.nombres ?? []).filter(Boolean) as n}<div>{n}</div>{:else}—{/each}</td>
                    <td>{(p.servicios ?? []).join(', ') || '—'}</td>
                    <td>{(p.estados ?? []).join(', ') || '—'}</td>
                    <td>{p.usada ? 'Usado' : ''}{p.limpieza === 'limpiada' ? ' · limpiada' : ''}</td>
                  </tr>
                {/each}
              </tbody>
            </table>
          {/snippet}
          {#each data.censos ?? [] as c (c.id)}
            <details class="snoc-recuadro censo">
              <summary>
                <b>{c.caja}</b> · OT-{c.orden_numero} · {c.tecnico || 'técnico'} ·
                <span class="snoc-secundario">{cuando(c.hecho_en)} · {c.estado_etiqueta}</span>
                {#if (c.anteriores ?? []).length}
                  <span class="snoc-secundario"> · {c.anteriores.length}
                    {c.anteriores.length === 1 ? 'censo anterior' : 'censos anteriores'}</span>
                {/if}
              </summary>
              {@render tabla(c)}
              {#if (c.anteriores ?? []).length}
                <details class="anteriores">
                  <summary class="snoc-body-sm">Censos anteriores de esta orden ({c.anteriores.length})</summary>
                  {#each c.anteriores as a (a.id)}
                    <div class="anterior">
                      <p class="snoc-body-sm" style="margin:10px 0 0;"><b>{a.caja}</b> ·
                        <span class="snoc-secundario">{cuando(a.hecho_en)} · {a.estado_etiqueta}</span></p>
                      {@render tabla(a)}
                    </div>
                  {/each}
                </details>
              {/if}
            </details>
          {/each}
        </section>
      {/if}
    </div>
  </div>
</div>

<style>
  .error { color: var(--v2-rust); margin: 0; }
  .lista { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; }
  .lista li { display: flex; justify-content: space-between; gap: 12px; align-items: center; flex-wrap: wrap;
    padding: 9px 0; border-top: 1px solid var(--v2-line); }
  .censo summary { cursor: pointer; }
  .anteriores { margin-top: 12px; padding-top: 8px; border-top: 1px dashed var(--v2-line); }
  .anterior { opacity: .85; }
  table { width: 100%; border-collapse: collapse; font-size: .85rem; margin-top: 8px; }
  th { text-align: left; font-size: .72rem; text-transform: uppercase; letter-spacing: .05em; color: var(--v2-slate);
    padding: 6px 8px; border-bottom: 1px solid var(--v2-line); }
  td { padding: 6px 8px; border-bottom: 1px solid var(--v2-line); overflow-wrap: anywhere; }
  .veredicto { font-weight: 600; }
  .veredicto.libre { color: var(--v2-moss); }
  .veredicto.ocupado { color: var(--v2-slate); }
  .veredicto.revisar { color: var(--v2-clay); }
  .aviso { color: var(--v2-clay); font-size: .8rem; }
  /* En el teléfono se esconden Servicio y Estado; el nombre se queda. */
  @media (max-width: 560px) { th:nth-child(4), td:nth-child(4), th:nth-child(5), td:nth-child(5) { display: none; } }
</style>
