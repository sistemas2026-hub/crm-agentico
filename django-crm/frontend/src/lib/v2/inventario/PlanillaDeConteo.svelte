<script>
  /**
   * LA PLANILLA DEL CONTEO ABIERTO  --  02/12/2026.
   *
   * Reemplaza al formulario de un material por vez, que no mostraba lo ya
   * anotado: cada material de la ubicación en una fila, lo que dice el sistema,
   * la casilla de lo contado y la diferencia mientras se escribe. Guardar o
   * cerrar manda la planilla entera de una vez (ver `conteo.js`).
   *
   * Las casillas NO tienen `name` y viven fuera del formulario: lo que viaja es
   * el JSON de `lineasParaGuardar`, y un Enter en una casilla no dispara ningún
   * botón por accidente --el primero del formulario era «Descartar».
   */
  import { enhance } from '$app/forms';
  import { beforeNavigate } from '$app/navigation';
  import { cantidad, unidadDe } from './cantidad.js';
  import { diferenciaDe, esInvalida, lineasParaGuardar, normalizar, resumir } from './conteo.js';

  /** @type {{ conteo: any, filasIniciales: import('./conteo.js').Fila[], ubicacionNombre: string }} */
  let { conteo, filasIniciales, ubicacionNombre } = $props();

  // svelte-ignore state_referenced_locally
  // Es a propósito: el valor INICIAL. El padre recrea este componente con
  // {#key} cuando el servidor devuelve el conteo guardado.
  let filas = $state(filasIniciales.map((f) => ({ ...f })));
  // svelte-ignore state_referenced_locally
  const foto = JSON.stringify(filasIniciales.map((f) => [f.contado, f.motivo]));

  let busqueda = $state('');
  /** @type {'todos' | 'sin-contar' | 'con-diferencia'} */
  let filtro = $state('todos');
  /** @type {null | 'cerrar' | 'descartar'} */
  let confirmando = $state(null);
  let enviando = $state(false);

  let resumen = $derived(resumir(filas));
  let lineas = $derived(JSON.stringify(lineasParaGuardar(filas)));
  let sucio = $derived(JSON.stringify(filas.map((f) => [f.contado, f.motivo])) !== foto);

  let visibles = $derived.by(() => {
    const q = normalizar(busqueda.trim());
    return filas.filter((f) => {
      if (q && !normalizar(`${f.nombre} ${f.codigo} ${f.categoria}`).includes(q)) return false;
      const d = diferenciaDe(f);
      if (filtro === 'sin-contar') return d === null && !esInvalida(f);
      if (filtro === 'con-diferencia') return esInvalida(f) || (d !== null && d !== 0);
      return true;
    });
  });

  let porQueNoCierra = $derived(
    resumen.invalidas
      ? `${resumen.invalidas === 1 ? 'Hay una casilla' : `Hay ${resumen.invalidas} casillas`} con algo que no es una cantidad.`
      : resumen.contados === 0
        ? 'Todavía no contaste ningún material.'
        : ''
  );

  beforeNavigate(({ cancel, type }) => {
    if (enviando || !sucio || type === 'leave') return;
    if (!confirm('Hay cantidades sin guardar en el conteo. ¿Salir igual y perderlas?')) cancel();
  });

  /** @type {import('@sveltejs/kit').SubmitFunction} */
  function alEnviar() {
    enviando = true;
    return async ({ update }) => {
      await update({ reset: false });
      enviando = false;
      confirmando = null;
    };
  }

  const FILTROS = /** @type {const} */ ([
    ['todos', 'Todos'],
    ['sin-contar', 'Sin contar'],
    ['con-diferencia', 'Con diferencia']
  ]);
</script>

<section class="bg-surface-container-lowest rounded-xl shadow-sm overflow-hidden">
  <!-- Encabezado: qué se está contando y cuánto falta. -->
  <div class="p-space-lg flex flex-wrap items-center justify-between gap-space-md bg-tertiary-container/10">
    <div class="flex items-center gap-space-md min-w-0">
      <div class="w-10 h-10 rounded bg-tertiary-container/40 flex items-center justify-center text-tertiary shrink-0">
        <span class="material-symbols-outlined text-[22px]">fact_check</span>
      </div>
      <div class="flex flex-col min-w-0">
        <div class="flex items-center gap-space-xs flex-wrap">
          <h2 class="font-headline-sm text-headline-sm text-on-surface">Contando {ubicacionNombre}</h2>
          <span class="px-2 py-0.5 rounded font-table-header text-table-header uppercase bg-tertiary-container/40 text-tertiary">
            En progreso
          </span>
        </div>
        <span class="font-body-sm text-body-sm text-secondary">
          Contaste {resumen.contados} de {resumen.total}
          {#if resumen.conDiferencia}· {resumen.conDiferencia} con diferencia{/if}
          {#if conteo.contado_por}· lo abrió {conteo.contado_por}{/if}
        </span>
      </div>
    </div>
    <div class="w-full md:w-64 h-2 rounded-full bg-surface-container overflow-hidden" aria-hidden="true">
      <div class="h-full bg-primary transition-all" style="width: {resumen.total ? (resumen.contados / resumen.total) * 100 : 0}%"></div>
    </div>
  </div>

  <!-- Buscador y filtros. -->
  <div class="px-space-lg py-space-md flex flex-wrap items-center gap-space-md">
    <div class="relative flex-1 min-w-[220px] max-w-md">
      <span class="material-symbols-outlined absolute left-2.5 top-2.5 text-secondary text-[20px] pointer-events-none">search</span>
      <input
        bind:value={busqueda}
        placeholder="Buscar material o código"
        aria-label="Buscar material o código"
        class="w-full h-10 pl-9 pr-3 bg-surface-container-low text-on-surface font-body-md text-body-md rounded focus:outline-none focus:ring-2 focus:ring-primary"
      />
    </div>
    <div class="flex items-center gap-1 bg-surface-container-low rounded p-1" role="group" aria-label="Filtrar">
      {#each FILTROS as [id, texto] (id)}
        <button
          type="button"
          onclick={() => (filtro = id)}
          aria-pressed={filtro === id}
          class="h-8 px-3 rounded font-body-sm text-body-sm whitespace-nowrap {filtro === id
            ? 'bg-surface-container-lowest text-primary font-semibold shadow-sm'
            : 'text-secondary'}"
        >
          {texto}
          {#if id === 'sin-contar'}<span class="tabular-nums">· {resumen.sinContar}</span>{/if}
          {#if id === 'con-diferencia'}<span class="tabular-nums">· {resumen.conDiferencia + resumen.invalidas}</span>{/if}
        </button>
      {/each}
    </div>
  </div>

  <!-- La planilla. -->
  <div class="w-full overflow-x-auto">
    <table class="w-full text-left">
      <thead>
        <tr class="bg-surface-container-low text-secondary font-table-header text-table-header uppercase">
          <th class="py-2.5 px-space-lg">Material</th>
          <th class="py-2.5 px-space-md text-right whitespace-nowrap">Dice el sistema</th>
          <th class="py-2.5 px-space-md text-right">Contado</th>
          <th class="py-2.5 px-space-md text-right">Diferencia</th>
          <th class="py-2.5 px-space-lg min-w-[220px]">Motivo</th>
        </tr>
      </thead>
      <tbody>
        {#if visibles.length === 0}
          <tr>
            <td colspan="5" class="py-space-lg px-space-lg font-body-sm text-body-sm text-secondary">
              {filas.length === 0
                ? 'El catálogo no tiene materiales activos.'
                : 'Ningún material coincide con la búsqueda o el filtro.'}
            </td>
          </tr>
        {/if}
        {#each visibles as f (f.codigo)}
          {@const d = diferenciaDe(f)}
          {@const mala = esInvalida(f)}
          <tr class="border-t border-surface-container {d !== null && d !== 0 ? 'bg-tertiary-container/10' : ''}">
            <td class="py-2 px-space-lg">
              <div class="flex flex-col min-w-0">
                <span class="font-body-md text-body-md text-on-surface">{f.nombre}</span>
                <span class="font-label-code text-label-code text-secondary">
                  {f.codigo}{f.categoria ? ` · ${f.categoria}` : ''}{f.clase === 'serializado' ? ' · con serie' : ''}
                </span>
              </div>
            </td>
            <td class="py-2 px-space-md text-right whitespace-nowrap font-body-md text-body-md tabular-nums {f.sistema === null ? 'text-secondary' : 'text-on-surface'}">
              {#if f.sistema === null}
                nunca tuvo
              {:else}
                {cantidad(f.sistema, f.clase)} <span class="text-secondary">{unidadDe(f.sistema, f.unidad)}</span>
              {/if}
            </td>
            <td class="py-2 px-space-md text-right">
              <input
                bind:value={f.contado}
                inputmode="decimal"
                autocomplete="off"
                aria-label="Contado de {f.nombre}"
                placeholder="—"
                class="w-28 h-9 px-2 text-right font-label-numeric text-body-md tabular-nums rounded shadow-sm bg-surface-container-lowest text-on-surface focus:outline-none focus:ring-2 {mala
                  ? 'ring-2 ring-error'
                  : 'focus:ring-primary'}"
              />
            </td>
            <td class="py-2 px-space-md text-right whitespace-nowrap font-body-sm text-body-sm font-semibold tabular-nums">
              {#if mala}
                <span class="text-error">no es una cantidad</span>
              {:else if d === null}
                <span class="text-secondary font-normal">sin contar</span>
              {:else if d === 0}
                <span class="text-primary">cuadra</span>
              {:else if d > 0}
                <span class="text-tertiary">sobran {cantidad(d, f.clase)}</span>
              {:else}
                <span class="text-error">faltan {cantidad(-d, f.clase)}</span>
              {/if}
            </td>
            <td class="py-2 px-space-lg">
              {#if d !== null && d !== 0}
                <input
                  bind:value={f.motivo}
                  autocomplete="off"
                  aria-label="Motivo de la diferencia de {f.nombre}"
                  placeholder="por qué no coincide"
                  class="w-full h-9 px-2 bg-surface-container-lowest text-on-surface font-body-sm text-body-sm rounded shadow-sm placeholder:text-secondary/60 focus:outline-none focus:ring-2 focus:ring-primary"
                />
              {/if}
            </td>
          </tr>
        {/each}
      </tbody>
    </table>
  </div>

  <!-- Las tres salidas. Fuera de la tabla: ver la nota de arriba. -->
  <form
    method="POST"
    use:enhance={alEnviar}
    class="sticky bottom-0 px-space-lg py-space-md bg-surface-container-low flex flex-col gap-space-md"
  >
    <input type="hidden" name="conteo" value={conteo.id} />
    <input type="hidden" name="ubicacion" value={conteo.ubicacion_id} />
    <input type="hidden" name="lineas" value={lineas} />

    {#if confirmando === 'cerrar'}
      <div class="flex flex-wrap items-center justify-between gap-space-md">
        <p class="font-body-md text-body-md text-on-surface max-w-2xl">
          {#if resumen.conDiferencia}
            Se {resumen.conDiferencia === 1 ? 'escribe 1 ajuste' : `escriben ${resumen.conDiferencia} ajustes`} en {ubicacionNombre}{resumen.sinMotivo
              ? `, ${resumen.sinMotivo} sin motivo (quedan como diferencia sin explicar)`
              : ''}.
          {:else}
            Todo lo contado cuadra: no se escribe ningún ajuste.
          {/if}
          {#if resumen.sinContar}
            {resumen.sinContar === 1 ? 'El material' : `Los ${resumen.sinContar} materiales`} sin contar
            {resumen.sinContar === 1 ? 'queda' : 'quedan'} como {resumen.sinContar === 1 ? 'está' : 'están'}.
          {/if}
          Un conteo cerrado no se modifica.
        </p>
        <div class="flex items-center gap-space-sm">
          <button type="button" onclick={() => (confirmando = null)} class="h-10 px-space-md rounded font-body-md text-body-md text-secondary hover:bg-surface-container">
            Volver
          </button>
          <button
            type="submit"
            formaction="?/cerrarConteo"
            disabled={enviando}
            class="h-10 px-space-lg bg-primary-container hover:bg-primary text-on-primary rounded font-headline-sm text-body-md font-medium shadow-sm flex items-center gap-space-xs"
          >
            <span class="material-symbols-outlined text-[18px]">verified</span>
            {enviando ? 'Cerrando…' : 'Sí, cerrar el conteo'}
          </button>
        </div>
      </div>
    {:else if confirmando === 'descartar'}
      <div class="flex flex-wrap items-center justify-between gap-space-md">
        <p class="font-body-md text-body-md text-on-surface max-w-2xl">
          Se borra este conteo con todo lo anotado. No cambia nada del inventario: todavía no
          había escrito ningún ajuste.
        </p>
        <div class="flex items-center gap-space-sm">
          <button type="button" onclick={() => (confirmando = null)} class="h-10 px-space-md rounded font-body-md text-body-md text-secondary hover:bg-surface-container">
            Volver
          </button>
          <button
            type="submit"
            formaction="?/descartarConteo"
            disabled={enviando}
            class="h-10 px-space-lg bg-error text-on-primary rounded font-body-md text-body-md font-medium shadow-sm"
          >
            {enviando ? 'Descartando…' : 'Sí, descartar el conteo'}
          </button>
        </div>
      </div>
    {:else}
      <div class="flex flex-wrap items-center justify-between gap-space-md">
        <div class="flex flex-col">
          <span class="font-body-sm text-body-sm text-on-surface">
            {#if porQueNoCierra}
              {porQueNoCierra}
            {:else}
              {resumen.contados} contados · {resumen.conDiferencia} con diferencia · {resumen.sinContar} sin contar,
              que quedan como están
            {/if}
          </span>
          <span class="font-body-sm text-body-sm {sucio ? 'text-tertiary' : 'text-secondary'}">
            {sucio ? 'Hay cambios sin guardar.' : 'Todo guardado. Podés seguir otro día.'}
          </span>
        </div>
        <div class="flex flex-wrap items-center gap-space-sm">
          <button
            type="button"
            onclick={() => (confirmando = 'descartar')}
            class="h-10 px-space-md rounded font-body-md text-body-md text-error hover:bg-surface-container"
          >
            Descartar
          </button>
          <button
            type="submit"
            formaction="?/guardarConteo"
            disabled={enviando || !sucio || resumen.invalidas > 0}
            class="h-10 px-space-md rounded font-body-md text-body-md font-medium shadow-sm {enviando || !sucio || resumen.invalidas > 0
              ? 'bg-surface-container text-outline'
              : 'bg-surface-container-lowest text-on-surface hover:bg-surface-container-high'}"
          >
            {enviando ? 'Guardando…' : 'Guardar avance'}
          </button>
          <button
            type="button"
            onclick={() => (confirmando = 'cerrar')}
            disabled={Boolean(porQueNoCierra)}
            class="h-10 px-space-lg rounded font-headline-sm text-body-md font-medium shadow-sm flex items-center gap-space-xs {porQueNoCierra
              ? 'bg-surface-container text-outline'
              : 'bg-primary-container hover:bg-primary text-on-primary'}"
          >
            <span class="material-symbols-outlined text-[18px]">verified</span>
            Cerrar y escribir ajustes
          </button>
        </div>
      </div>
    {/if}
  </form>
</section>
