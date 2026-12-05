<script module>
  /**
   * Lo ya leído queda a mano mientras la página viva: volver a abrir el mismo
   * material es instantáneo (regla del «último visto al volver», CLAUDE.md
   * §3.4). Se vuelve a pedir igual por detrás, así que nunca queda viejo.
   * @type {Map<string, any>}
   */
  const yaLeidas = new Map();
</script>

<script>
  /**
   * La ficha lateral de un material (03/12/2026).
   *
   * Se abre al tocar un material en Existencias y contesta lo que la matriz no
   * puede: qué está apartado y por qué hay lo que hay. «Dónde está» sale de
   * las existencias que la página ya tiene, así que se ve AL INSTANTE; los
   * movimientos y las reservas llegan después (`/inventario/material/<id>`)
   * y mientras tanto se dice que se están trayendo, sin inventar un vacío.
   */
  import { onMount, tick } from 'svelte';
  import { cantidad } from './cantidad.js';
  import { dondeEsta, lineaDeMovimiento } from './ficha.js';

  /** @type {{ materialId: string, existencias: any[], alCerrar: () => void }} */
  let { materialId, existencias, alCerrar } = $props();

  /** @type {any} */
  let ficha = $state(null);
  let cargando = $state(false);
  let fallo = $state('');
  let intento = $state(0);
  /** @type {HTMLElement | undefined} */
  let panel = $state();

  $effect(() => {
    const id = materialId;
    void intento;
    ficha = yaLeidas.get(id) ?? null;
    fallo = '';
    cargando = true;
    const ctl = new AbortController();
    fetch(`/inventario/material/${id}`, { signal: ctl.signal })
      .then(async (r) => {
        const cuerpo = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(cuerpo.error || 'No se pudo leer la historia de este material.');
        yaLeidas.set(id, cuerpo);
        ficha = cuerpo;
      })
      .catch((e) => {
        if (ctl.signal.aborted) return;
        fallo = e?.message || 'No se pudo leer la historia de este material.';
      })
      .finally(() => {
        if (!ctl.signal.aborted) cargando = false;
      });
    return () => ctl.abort();
  });

  let donde = $derived(dondeEsta(existencias, materialId, ficha?.reservas ?? []));
  let material = $derived(donde.material ?? ficha?.material ?? {});
  let movimientos = $derived((ficha?.movimientos ?? []).map((/** @type {any} */ m) => lineaDeMovimiento(m, material)));
  let apartadoTotal = $derived(donde.lugares.reduce((s, l) => s + l.reservado, 0));

  const ICONO_LUGAR = { bodega: 'home_work', vehiculo: 'directions_car', tecnico: 'person_pin' };
  const ICONO_MOV = {
    Entrada: 'input',
    Despacho: 'local_shipping',
    Traslado: 'swap_horiz',
    'Devolución': 'assignment_return',
    Consumo: 'engineering',
    Ajuste: 'tune',
    Baja: 'delete_forever'
  };
  const CLASE = { consumible: 'Consumible', bobina: 'Bobina', serializado: 'Con serie' };

  onMount(async () => {
    await tick();
    panel?.focus();
  });

  /** @param {KeyboardEvent} e */
  function teclas(e) {
    if (e.key === 'Escape') {
      e.stopPropagation();
      alCerrar();
    }
  }

  /** @param {string|null} iso */
  function vence(iso) {
    if (!iso) return 'sin plazo';
    return 'vence ' + new Date(iso).toLocaleString('es-CO', {
      timeZone: 'America/Bogota', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit'
    });
  }
</script>

<svelte:window onkeydown={teclas} />

<!-- El fondo cierra al tocarlo; no es un control para el teclado (Esc y el botón lo son). -->
<button type="button" tabindex="-1" aria-hidden="true" class="fixed inset-0 z-40 bg-black/20 cursor-default" onclick={alCerrar}></button>

<div
  bind:this={panel}
  tabindex="-1"
  role="dialog"
  aria-modal="true"
  aria-labelledby="ficha-titulo"
  class="ficha fixed top-0 right-0 z-50 h-full w-[440px] max-w-full bg-surface-container-lowest shadow-xl flex flex-col outline-none"
>
  <!-- ============ CABECERA ============ -->
  <header class="px-space-lg pt-space-lg pb-space-md border-b border-surface-container flex items-start gap-space-md">
    <div class="flex-1 min-w-0">
      <span class="font-table-header text-table-header uppercase text-secondary">{CLASE[material.clase] ?? 'Material'}</span>
      <h2 id="ficha-titulo" class="font-headline-sm text-headline-sm text-on-surface font-semibold">{material.nombre ?? '…'}</h2>
      <p class="font-label-code text-label-code text-secondary">{material.codigo ?? ''}{material.categoria ? ` · ${material.categoria}` : ''}</p>
    </div>
    <button
      type="button"
      onclick={alCerrar}
      class="h-9 px-space-md rounded font-body-sm text-body-sm font-semibold text-secondary hover:text-on-surface hover:bg-surface-container-low shrink-0"
    >Cerrar</button>
  </header>

  <div class="flex-1 overflow-y-auto px-space-lg py-space-md flex flex-col gap-space-lg">
    <!-- ============ CUÁNTO Y DÓNDE (al instante: sale de la página) ============ -->
    <section aria-labelledby="ficha-donde" class="flex flex-col gap-space-sm">
      <div class="flex items-baseline justify-between gap-space-sm">
        <h3 id="ficha-donde" class="font-table-header text-table-header uppercase text-secondary">Dónde está</h3>
        {#if donde.lugares.length}
          <span class="font-body-sm text-body-sm text-secondary">
            <span class="font-headline-sm text-headline-sm tabular-nums {donde.total < 0 ? 'text-error' : 'text-on-surface'}">{donde.totalTexto}</span>
            {donde.totalUnidad} en total{apartadoTotal ? ` · ${cantidad(apartadoTotal, material.clase)} apartadas` : ''}
          </span>
        {/if}
      </div>
      {#if donde.lugares.length === 0}
        <p class="font-body-sm text-body-sm text-secondary">Ninguna ubicación tuvo nunca este material.</p>
      {:else}
        <ul class="flex flex-col">
          {#each donde.lugares as l (l.id)}
            <li class="flex items-center gap-space-sm py-2 border-t border-surface-container first:border-t-0">
              <span class="material-symbols-outlined text-[18px] text-secondary">{ICONO_LUGAR[l.tipo] ?? 'inventory_2'}</span>
              <div class="flex-1 min-w-0">
                <span class="block font-body-sm text-body-sm text-on-surface truncate">{l.nombre}</span>
                <span class="block font-body-sm text-body-sm text-secondary">
                  {l.tipoTexto}{#if l.reservado}{' · '}<span class="text-tertiary font-semibold">{l.reservadoTexto} apartadas</span>{/if}
                  {#if l.valor < 0}{' · '}<a href="?ver=conteo&ubicacion={l.id}" class="text-primary font-semibold">Contar</a>{/if}
                </span>
              </div>
              <span class="tabular-nums whitespace-nowrap font-body-md text-body-md {l.valor < 0 ? 'text-error font-bold' : l.valor === 0 ? 'text-secondary' : 'text-on-surface font-semibold'}">
                {l.texto} <span class="font-normal font-body-sm text-body-sm text-secondary">{l.unidad}</span>
              </span>
            </li>
          {/each}
        </ul>
      {/if}
    </section>

    {#if fallo}
      <div class="bg-error-container/40 px-space-md py-space-sm rounded-lg flex items-start gap-space-sm">
        <span class="material-symbols-outlined text-error text-[18px] shrink-0">report_problem</span>
        <p class="flex-1 font-body-sm text-body-sm text-on-surface">
          {fallo} Lo de arriba sí está al día: sale de la página.
        </p>
        <button type="button" onclick={() => intento++} class="font-body-sm text-body-sm font-semibold text-primary shrink-0">Reintentar</button>
      </div>
    {/if}

    <!-- ============ APARTADO ============ -->
    {#if ficha?.reservas?.length}
      <section aria-labelledby="ficha-apartado" class="flex flex-col gap-space-sm">
        <h3 id="ficha-apartado" class="font-table-header text-table-header uppercase text-secondary">Apartado</h3>
        <ul class="flex flex-col">
          {#each ficha.reservas as r, i (i)}
            <li class="flex items-center gap-space-sm py-2 border-t border-surface-container first:border-t-0 font-body-sm text-body-sm">
              <span class="material-symbols-outlined text-[18px] text-tertiary">lock</span>
              <span class="flex-1 min-w-0 truncate text-on-surface">
                {r.serie || cantidad(r.cantidad, material.clase)} en {r.ubicacion}{r.orden_numero ? ` · OT-${r.orden_numero}` : ''}
              </span>
              <span class="text-secondary whitespace-nowrap">{vence(r.vence_en)}</span>
            </li>
          {/each}
        </ul>
      </section>
    {/if}

    <!-- ============ ÚLTIMOS MOVIMIENTOS ============ -->
    <!-- Si falló y no hay nada leído antes, el aviso de arriba ya lo dice: un
         título sin nada abajo se lee como «no tiene movimientos». -->
    {#if ficha || !fallo}
    <section aria-labelledby="ficha-movs" aria-busy={cargando && !ficha} class="flex flex-col gap-space-sm">
      <h3 id="ficha-movs" class="font-table-header text-table-header uppercase text-secondary">Últimos movimientos</h3>
      {#if !ficha && cargando}
        <p class="font-body-sm text-body-sm text-secondary">Trayendo la historia…</p>
      {:else if ficha && movimientos.length === 0}
        <p class="font-body-sm text-body-sm text-secondary">Este material no tiene ningún movimiento todavía.</p>
      {:else if ficha}
        <ol class="flex flex-col">
          {#each movimientos as m, i (i)}
            <li class="flex gap-space-sm py-2.5 border-t border-surface-container first:border-t-0">
              <span class="material-symbols-outlined text-[18px] text-secondary mt-0.5">{ICONO_MOV[m.tipo] ?? 'circle'}</span>
              <div class="flex-1 min-w-0 font-body-sm text-body-sm">
                <div class="flex items-baseline justify-between gap-space-sm">
                  <span class="text-on-surface">
                    <span class="font-semibold">{m.tipo}</span>
                    <span class="{m.conSerie ? 'font-label-code text-label-code' : 'tabular-nums'}">· {m.cantidadTexto}</span>
                    {#if m.estado}<span class="ml-1 px-1.5 py-0.5 rounded bg-error-container text-error font-semibold">{m.estado}</span>{/if}
                  </span>
                  <span class="text-secondary whitespace-nowrap">{m.cuando}</span>
                </div>
                {#if m.ruta}<span class="block text-on-surface-variant truncate">{m.ruta}</span>{/if}
                {#if m.quien || m.referencia}
                  <span class="block text-secondary truncate">
                    {m.quien}{m.quien && m.referencia ? ' · ' : ''}{m.referencia}
                  </span>
                {/if}
                {#if m.motivo}<span class="block text-secondary italic">«{m.motivo}»</span>{/if}
              </div>
            </li>
          {/each}
        </ol>
        {#if ficha.total_movimientos > movimientos.length}
          <p class="font-body-sm text-body-sm text-secondary">
            Se muestran los últimos {movimientos.length} de {ficha.total_movimientos.toLocaleString('es-CO')}.
            {#if material.clase === 'serializado'}Para un equipo en particular, buscá su serie en
              <a href="?ver=serie" class="text-primary font-semibold">Buscar aparato</a>.{/if}
          </p>
        {/if}
      {/if}
    </section>
    {/if}
  </div>
</div>
