<script>
  /**
   * Conteo físico: alguien cuenta una ubicación a mano y registra lo que encontró.
   *
   * CERRAR UN CONTEO NO REESCRIBE EL SALDO
   * Escribe un movimiento de ajuste por cada diferencia, con su motivo y su
   * responsable. «El sistema dice 50 y tengo 48» no es un error del sistema: es un
   * hecho nuevo que alguien tiene que explicar.
   *
   * REDISEÑO DEL 02/12/2026
   * Antes se anotaba un material por vez, sin ver lo ya anotado, y lo de un
   * conteo cerrado se veía una sola vez. Ahora:
   *   - sin conteo abierto: elegir la ubicación y empezar;
   *   - con uno abierto: la planilla entera (`PlanillaDeConteo.svelte`);
   *   - uno cerrado (desde el historial): su resultado, que se puede reabrir;
   *   - abajo, siempre, el historial.
   * El backend ganó en esa fecha leer un conteo con sus líneas, anotar en lote
   * y descartar un borrador.
   */
  import { enhance } from '$app/forms';
  import { cantidad, unidadDe } from './cantidad.js';
  import { armarPlanilla } from './conteo.js';
  import PlanillaDeConteo from './PlanillaDeConteo.svelte';

  /** @type {{ conteos: any[], conteo: any, materiales: any[], internas: any[], existencias: any[], ubicacionElegida: string, form: any }} */
  let { conteos, conteo, materiales, internas, existencias, ubicacionElegida, form } = $props();

  let lista = $derived(conteos ?? []);
  /** Las ubicaciones con un conteo abierto, para marcarlas en el selector. */
  let conAbierto = $derived(new Set(lista.filter((c) => c.estado === 'borrador').map((c) => c.ubicacion_id)));
  let nombreElegida = $derived(internas.find((u) => u.id === ubicacionElegida)?.nombre ?? '');
  let materialesActivos = $derived(materiales.filter((m) => m.activo !== false).length);

  let filasIniciales = $derived(
    conteo?.estado === 'borrador'
      ? armarPlanilla(
          materiales,
          existencias.find((b) => b.ubicacion.id === conteo.ubicacion_id) ?? null,
          conteo.lineas
        )
      : []
  );

  /** Las líneas de un conteo cerrado: las que no cuadraron primero. */
  let resultado = $derived(
    conteo?.estado === 'cerrado'
      ? [...conteo.lineas].sort(
          (a, b) => Number(Boolean(b.ajuste)) - Number(Boolean(a.ajuste)) || String(a.nombre).localeCompare(String(b.nombre), 'es')
        )
      : []
  );
  let conAjuste = $derived(resultado.filter((l) => l.ajuste).length);

  /** @param {string|null|undefined} iso */
  function fecha(iso) {
    if (!iso) return '—';
    try {
      return new Date(iso).toLocaleString('es-CO', {
        timeZone: 'America/Bogota',
        day: 'numeric',
        month: 'short',
        year: 'numeric',
        hour: 'numeric',
        minute: '2-digit'
      });
    } catch {
      return iso.slice(0, 16).replace('T', ' ');
    }
  }

  /** @param {any} c */
  function enlace(c) {
    return `?ver=conteo&conteo=${encodeURIComponent(c.id)}&ubicacion=${encodeURIComponent(c.ubicacion_id ?? '')}`;
  }
</script>

{#if form?.error}
  <div class="bg-error-container/40 px-space-lg py-space-md rounded-xl flex items-start gap-space-md shadow-sm">
    <span class="material-symbols-outlined text-error text-[20px] shrink-0">error</span>
    <p class="font-body-md text-body-md text-on-surface">{form.error}</p>
  </div>
{/if}
{#if form?.hecho}
  <div class="bg-primary-fixed/40 px-space-lg py-space-md rounded-xl flex items-start gap-space-md shadow-sm">
    <span class="material-symbols-outlined text-primary text-[20px] shrink-0">check_circle</span>
    <p class="font-body-md text-body-md text-on-surface">{form.hecho}</p>
  </div>
{/if}

<!-- ============ UBICACIÓN ============ -->
<div class="w-full bg-surface-container-lowest p-space-md rounded-lg shadow-sm flex flex-col md:flex-row md:items-center justify-between gap-space-md">
  <div class="flex flex-wrap items-center gap-space-md">
    <div class="flex items-center gap-space-xs">
      <span class="material-symbols-outlined text-[20px] text-primary">warehouse</span>
      <label for="ct-ubicacion" class="font-table-header text-table-header uppercase tracking-wider text-on-surface-variant">
        Ubicación a contar
      </label>
    </div>
    <form method="GET" class="relative min-w-[280px]">
      <input type="hidden" name="ver" value="conteo" />
      <select
        id="ct-ubicacion"
        name="ubicacion"
        onchange={(e) => e.currentTarget.form?.requestSubmit()}
        class="w-full h-10 pl-3 pr-9 bg-surface-container-low text-on-surface font-headline-sm text-body-md rounded appearance-none focus:outline-none focus:bg-surface-container-lowest cursor-pointer"
      >
        {#each internas as u (u.id)}
          <option value={u.id} selected={u.id === ubicacionElegida}>
            {u.nombre}{conAbierto.has(u.id) ? ' · conteo abierto' : ''}
          </option>
        {/each}
      </select>
      <span class="material-symbols-outlined absolute right-2.5 top-2.5 text-[20px] pointer-events-none text-secondary">
        arrow_drop_down
      </span>
    </form>
  </div>
  <p class="font-body-sm text-body-sm text-secondary max-w-xl">
    Contar no corrige a mano: al cerrar, cada diferencia queda como un ajuste con su motivo y
    quién contó. Lo que no se cuente queda como está.
  </p>
</div>

<!-- ============ LO QUE SE MUESTRA ============ -->
{#if conteo?.estado === 'borrador'}
  {#key conteo}
    <PlanillaDeConteo {conteo} {filasIniciales} ubicacionNombre={conteo.ubicacion} />
  {/key}
{:else if conteo?.estado === 'cerrado'}
  <section class="bg-surface-container-lowest rounded-xl shadow-sm overflow-hidden">
    <div class="p-space-lg flex flex-wrap items-center justify-between gap-space-md">
      <div class="flex flex-col">
        <h2 class="font-headline-sm text-headline-sm text-on-surface">Conteo de {conteo.ubicacion}</h2>
        <span class="font-body-sm text-body-sm text-secondary">
          Cerrado el {fecha(conteo.cerrado_en)}{conteo.contado_por ? ` · contó ${conteo.contado_por}` : ''}
        </span>
      </div>
      <div class="flex items-center gap-space-lg">
        <div class="flex flex-col items-end">
          <span class="font-table-header text-table-header text-secondary uppercase">Contados</span>
          <span class="font-headline-md text-headline-md text-on-surface tabular-nums">{resultado.length}</span>
        </div>
        <div class="flex flex-col items-end">
          <span class="font-table-header text-table-header text-secondary uppercase">Cuadraron</span>
          <span class="font-headline-md text-headline-md text-primary tabular-nums">{resultado.length - conAjuste}</span>
        </div>
        <div class="flex flex-col items-end">
          <span class="font-table-header text-table-header text-tertiary uppercase">Con ajuste</span>
          <span class="font-headline-md text-headline-md text-tertiary tabular-nums">{conAjuste}</span>
        </div>
      </div>
    </div>

    <div class="w-full overflow-x-auto">
      <table class="w-full text-left">
        <thead>
          <tr class="bg-surface-container-low text-secondary font-table-header text-table-header uppercase">
            <th class="py-2.5 px-space-lg">Material</th>
            <th class="py-2.5 px-space-md text-right">Contado</th>
            <th class="py-2.5 px-space-md text-right whitespace-nowrap">Decía el sistema</th>
            <th class="py-2.5 px-space-md text-right">Diferencia</th>
            <th class="py-2.5 px-space-lg">Motivo</th>
          </tr>
        </thead>
        <tbody>
          {#each resultado as l (l.material)}
            {@const dif = Number(l.diferencia)}
            <tr class="border-t border-surface-container {dif !== 0 ? 'bg-tertiary-container/10' : ''}">
              <td class="py-2 px-space-lg">
                <div class="flex flex-col">
                  <span class="font-body-md text-body-md text-on-surface">{l.nombre}</span>
                  <span class="font-label-code text-label-code text-secondary">{l.material}</span>
                </div>
              </td>
              <td class="py-2 px-space-md text-right whitespace-nowrap font-body-md text-body-md tabular-nums text-on-surface">
                {cantidad(l.contado, l.clase)} <span class="text-secondary">{unidadDe(l.contado, l.unidad)}</span>
              </td>
              <td class="py-2 px-space-md text-right whitespace-nowrap font-body-md text-body-md tabular-nums text-secondary">
                {cantidad(l.segun_sistema, l.clase)}
              </td>
              <td class="py-2 px-space-md text-right whitespace-nowrap font-body-sm text-body-sm font-semibold tabular-nums">
                {#if dif === 0}
                  <span class="text-primary">cuadró</span>
                {:else if dif > 0}
                  <span class="text-tertiary">sobraban {cantidad(dif, l.clase)}</span>
                {:else}
                  <span class="text-error">faltaban {cantidad(-dif, l.clase)}</span>
                {/if}
              </td>
              <td class="py-2 px-space-lg font-body-sm text-body-sm {l.motivo ? 'text-on-surface' : 'text-secondary'}">
                {l.motivo || (dif !== 0 ? 'sin motivo declarado' : '')}
              </td>
            </tr>
          {/each}
        </tbody>
      </table>
    </div>
    <p class="px-space-lg py-space-md bg-surface-container-low/40 font-body-sm text-body-sm text-secondary">
      Cada ajuste quedó como un movimiento: lo que sobraba entró a la ubicación y lo que faltaba
      salió de ella. La existencia ya lo refleja.
    </p>
  </section>
{:else if nombreElegida}
  <section class="bg-surface-container-lowest p-space-lg rounded-xl shadow-sm flex flex-col md:flex-row md:items-center justify-between gap-space-lg">
    <div class="flex items-start gap-space-md">
      <div class="w-10 h-10 rounded bg-surface-container flex items-center justify-center text-primary shrink-0">
        <span class="material-symbols-outlined text-[22px]">inventory</span>
      </div>
      <div class="flex flex-col">
        <h2 class="font-headline-sm text-headline-sm text-on-surface">Contar {nombreElegida}</h2>
        <p class="font-body-sm text-body-sm text-secondary mt-0.5 max-w-2xl">
          Se arma la lista de los {materialesActivos} materiales con lo que dice el sistema. Anotás lo
          que encontrás, guardás cuando quieras y lo cerrás al terminar. Mientras esté abierto, el
          inventario sigue funcionando normal.
        </p>
      </div>
    </div>
    <form method="POST" action="?/abrirConteo" use:enhance>
      <input type="hidden" name="ubicacion" value={ubicacionElegida} />
      <button
        type="submit"
        class="h-10 px-space-lg bg-primary-container hover:bg-primary text-on-primary rounded font-headline-sm text-body-md font-medium shadow-sm flex items-center gap-space-xs whitespace-nowrap"
      >
        <span class="material-symbols-outlined text-[18px]">fact_check</span>
        Empezar el conteo
      </button>
    </form>
  </section>
{:else}
  <section class="bg-surface-container-lowest p-space-lg rounded-xl shadow-sm font-body-md text-body-md text-secondary">
    No hay bodegas ni vehículos dados de alta. Se crean en la pestaña Ubicaciones.
  </section>
{/if}

<!-- ============ HISTORIAL ============ -->
<section class="bg-surface-container-lowest rounded-xl shadow-sm overflow-hidden">
  <div class="p-space-lg flex items-center justify-between gap-space-md">
    <div class="flex items-center gap-space-sm">
      <span class="material-symbols-outlined text-[20px] text-secondary">history</span>
      <h2 class="font-headline-sm text-headline-sm text-on-surface">Conteos</h2>
    </div>
    <span class="font-label-numeric text-body-sm text-secondary bg-surface-container px-2 py-0.5 rounded">{lista.length}</span>
  </div>
  <div class="w-full overflow-x-auto">
    <table class="w-full text-left">
      <thead>
        <tr class="bg-surface-container-low text-secondary font-table-header text-table-header uppercase">
          <th class="py-2.5 px-space-lg">Ubicación</th>
          <th class="py-2.5 px-space-md">Estado</th>
          <th class="py-2.5 px-space-md">Fecha</th>
          <th class="py-2.5 px-space-md">Contó</th>
          <th class="py-2.5 px-space-md text-right">Contados</th>
          <th class="py-2.5 px-space-md text-right">Ajustes</th>
          <th class="py-2.5 px-space-lg"></th>
        </tr>
      </thead>
      <tbody>
        {#if lista.length === 0}
          <tr>
            <td colspan="7" class="py-space-lg px-space-lg font-body-sm text-body-sm text-secondary">
              Todavía no se contó ninguna ubicación.
            </td>
          </tr>
        {/if}
        {#each lista as c (c.id)}
          <tr class="border-t border-surface-container {conteo?.id === c.id ? 'bg-surface-container-low' : 'hover:bg-surface-container-low/40'}">
            <td class="py-2.5 px-space-lg font-body-md text-body-md text-on-surface">{c.ubicacion}</td>
            <td class="py-2.5 px-space-md">
              <span
                class="px-2 py-0.5 rounded font-table-header text-table-header uppercase whitespace-nowrap {c.estado === 'borrador'
                  ? 'bg-tertiary-container/40 text-tertiary'
                  : 'bg-surface-container text-secondary'}"
              >
                {c.estado === 'borrador' ? 'En progreso' : 'Cerrado'}
              </span>
            </td>
            <td class="py-2.5 px-space-md font-body-sm text-body-sm text-secondary whitespace-nowrap">
              {fecha(c.cerrado_en ?? c.iniciado_en)}
            </td>
            <td class="py-2.5 px-space-md font-body-sm text-body-sm text-secondary">{c.contado_por || '—'}</td>
            <td class="py-2.5 px-space-md text-right font-body-md text-body-md tabular-nums text-on-surface">{c.lineas}</td>
            <td class="py-2.5 px-space-md text-right font-body-md text-body-md tabular-nums {c.ajustes ? 'text-tertiary font-semibold' : 'text-secondary'}">
              {c.estado === 'borrador' ? '—' : (c.ajustes ?? 0)}
            </td>
            <td class="py-2.5 px-space-lg text-right">
              {#if conteo?.id !== c.id}
                <a href={enlace(c)} class="font-body-sm text-body-sm font-semibold text-primary whitespace-nowrap hover:underline">
                  {c.estado === 'borrador' ? 'Seguir contando' : 'Ver'}
                </a>
              {/if}
            </td>
          </tr>
        {/each}
      </tbody>
    </table>
  </div>
</section>
