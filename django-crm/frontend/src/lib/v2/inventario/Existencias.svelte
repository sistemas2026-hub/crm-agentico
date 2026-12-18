<script>
  /**
   * Existencias: la pestaña de entrada, y la que contesta «¿tengo con qué
   * despachar?» y «¿dónde está tal cosa?».
   *
   * REDISEÑO DEL 02/12/2026. Antes era un panel por ubicación, apilados: en
   * producción, siete tablas y 61 filas (4.500 px de alto), sin buscador, con
   * «0» y «nunca tuvo» iguales y un aviso de «4 materiales en negativo» que no
   * decía cuáles. Ahora:
   *   - una MATRIZ material × ubicación (`existencias.js`), con buscador,
   *     filtro por tipo de ubicación y «Ocultar ceros»; la vista por ubicación
   *     sigue a un clic;
   *   - los descuadres con nombre y apellido: qué material, dónde y cuánto;
   *   - el indicador «Equipos en tránsito —», que nunca tuvo dato, pasa a
   *     «Equipos con serie fuera de bodega», que sale de lo mismo que se ve.
   *
   * LOS NEGATIVOS SE MUESTRAN, Y CON ÉNFASIS. Lo que no se hace es corregirlos
   * a cero: el descuadre desaparecería de la pantalla sin haberse resuelto.
   */
  import { tick } from 'svelte';
  import { cantidad, unidadDe } from './cantidad.js';
  import FichaMaterial from './FichaMaterial.svelte';
  import {
    NOMBRE_TIPO,
    descuadres,
    equiposFueraDeBodega,
    matriz,
    ubicacionesPorTipo
  } from './existencias.js';

  /** @type {{ existencias: any[], metricas: any, enlace: (v: string) => string }} */
  let { existencias, metricas, enlace } = $props();

  let tipo = $state('todas');
  let busqueda = $state('');
  let ocultarCeros = $state(false);
  let vista = $state('material');

  /**
   * La ficha lateral (03/12): el material abierto, y quién la abrió para
   * devolverle el foco al cerrar -- sin eso, el teclado vuelve al principio
   * de la página y quien recorría la matriz pierde el lugar.
   */
  let elegido = $state('');
  /** @type {HTMLElement | null} */
  let disparador = null;

  /** @param {string} id @param {Event} e */
  function abrir(id, e) {
    disparador = /** @type {HTMLElement} */ (e.currentTarget);
    elegido = id;
  }

  async function cerrar() {
    elegido = '';
    await tick();
    disparador?.focus();
  }

  let tabla = $derived(matriz(existencias, { tipo, busqueda, ocultarCeros }));
  let negativos = $derived(descuadres(existencias));
  let porTipo = $derived(ubicacionesPorTipo(existencias));
  let equiposFuera = $derived(equiposFueraDeBodega(existencias));
  let leyoBien = $derived(metricas?.ubicaciones != null);

  /** La vista por ubicación, con los mismos filtros que la matriz. */
  let bloques = $derived(
    (existencias ?? [])
      .filter((b) => tipo === 'todas' || b.ubicacion.tipo === tipo)
      .map((b) => {
        const ids = new Set(tabla.filas.map((f) => f.id));
        return { ...b, materiales: (b.materiales ?? []).filter((m) => ids.has(m.material_id)) };
      })
  );

  const ICONO = { bodega: 'home_work', vehiculo: 'directions_car', tecnico: 'person_pin' };
  const FILTROS = [
    ['todas', 'Todas'],
    ['bodega', 'Bodegas'],
    ['vehiculo', 'Vehículos'],
    ['tecnico', 'Técnicos']
  ];
  const MAX_DESCUADRES = 6;

  /** @param {Record<string, number>} n */
  function desglose(n) {
    const partes = [];
    if (n.bodega) partes.push(`${n.bodega} ${n.bodega === 1 ? 'bodega' : 'bodegas'}`);
    if (n.vehiculo) partes.push(`${n.vehiculo} ${n.vehiculo === 1 ? 'vehículo' : 'vehículos'}`);
    if (n.tecnico) partes.push(`${n.tecnico} ${n.tecnico === 1 ? 'técnico' : 'técnicos'}`);
    return partes.join(' · ');
  }
</script>

<!-- ============ INDICADORES: cada uno dice de dónde sale ============ -->
<div class="grid grid-cols-2 lg:grid-cols-4 gap-gutter">
  <div class="bg-surface-container-lowest p-space-md rounded-xl shadow-sm flex flex-col gap-1">
    <span class="font-body-sm text-body-sm text-secondary uppercase tracking-wider font-semibold">Ubicaciones</span>
    <span class="font-headline-md text-headline-md text-on-surface tabular-nums">{metricas.ubicaciones ?? '—'}</span>
    <span class="font-body-sm text-body-sm text-secondary">{leyoBien ? desglose(porTipo) : 'no se pudo leer'}</span>
  </div>
  <div class="bg-surface-container-lowest p-space-md rounded-xl shadow-sm flex flex-col gap-1">
    <span class="font-body-sm text-body-sm text-secondary uppercase tracking-wider font-semibold">Materiales con movimiento</span>
    <span class="font-headline-md text-headline-md text-on-surface tabular-nums">{metricas.materiales ?? '—'}</span>
    <span class="font-body-sm text-body-sm text-secondary">en todas las ubicaciones</span>
  </div>
  <div class="bg-surface-container-lowest p-space-md rounded-xl shadow-sm flex flex-col gap-1">
    <span class="font-body-sm text-body-sm text-secondary uppercase tracking-wider font-semibold">Equipos con serie fuera de bodega</span>
    <span class="font-headline-md text-headline-md text-on-surface tabular-nums">{leyoBien ? cantidad(equiposFuera) : '—'}</span>
    <span class="font-body-sm text-body-sm text-secondary">en custodia de técnicos y vehículos</span>
  </div>
  <div class="p-space-md rounded-xl shadow-sm flex flex-col gap-1 {metricas.negativos ? 'bg-error-container/40' : 'bg-surface-container-lowest'}">
    <span class="font-body-sm text-body-sm uppercase tracking-wider font-semibold {metricas.negativos ? 'text-error' : 'text-secondary'}">En negativo</span>
    <span class="font-headline-md text-headline-md tabular-nums {metricas.negativos ? 'text-error' : 'text-on-surface'}">{metricas.negativos ?? '—'}</span>
    <span class="font-body-sm text-body-sm text-secondary">
      {metricas.negativos ? 'salió más de lo que entró' : 'todo cuadra'}
    </span>
  </div>
</div>

<!-- ============ DESCUADRES: con nombre y apellido ============ -->
{#if negativos.length}
  <div class="bg-error-container/30 px-space-lg py-space-md rounded-xl shadow-sm flex flex-wrap items-center gap-space-md">
    <div class="flex items-start gap-space-sm flex-1 min-w-[280px]">
      <span class="material-symbols-outlined text-error text-[20px] shrink-0">report_problem</span>
      <p class="font-body-sm text-body-sm text-on-surface">
        <span class="font-semibold text-error">
          {negativos.length === 1 ? 'Una existencia en negativo' : `${negativos.length} existencias en negativo`}:
        </span>
        salió más de lo que entró, así que falta registrar un movimiento. Se muestran, no se corrigen a cero.
      </p>
    </div>
    <ul class="flex flex-wrap gap-space-xs">
      {#each negativos.slice(0, MAX_DESCUADRES) as d, i (i)}
        <li class="px-2.5 py-1 rounded-full bg-surface-container-lowest font-body-sm text-body-sm text-on-surface shadow-sm">
          <span class="font-semibold">{d.material}</span> · {d.ubicacion} ·
          <span class="text-error font-semibold tabular-nums">{d.texto}</span>
        </li>
      {/each}
      {#if negativos.length > MAX_DESCUADRES}
        <li class="px-2.5 py-1 font-body-sm text-body-sm text-secondary">y {negativos.length - MAX_DESCUADRES} más</li>
      {/if}
    </ul>
    <a
      href="?ver=reportes&de=descuadres"
      class="h-9 px-space-md bg-error text-on-error rounded text-body-sm font-semibold shrink-0 inline-flex items-center"
    >Revisar descuadres</a>
  </div>
{/if}

<!-- ============ BARRA: buscar, filtrar, ocultar ceros, cambiar de vista ============ -->
<div class="flex flex-wrap items-center gap-space-sm">
  <label class="flex-1 min-w-[260px] h-10 flex items-center gap-space-xs px-3 bg-surface-container-lowest rounded shadow-sm">
    <span class="material-symbols-outlined text-[18px] text-secondary">search</span>
    <span class="sr-only">Buscar material</span>
    <input
      type="search"
      bind:value={busqueda}
      placeholder="Buscar material, código o categoría…"
      class="flex-1 min-w-0 bg-transparent border-0 outline-none font-body-md text-body-md text-on-surface"
    />
  </label>
  <div role="group" aria-label="Tipo de ubicación" class="flex gap-1 p-1 bg-surface-container-lowest rounded shadow-sm">
    {#each FILTROS as [id, texto] (id)}
      <button
        type="button"
        aria-pressed={tipo === id}
        onclick={() => (tipo = id)}
        class="h-8 px-space-md rounded font-body-sm text-body-sm transition-colors {tipo === id
          ? 'bg-primary-fixed text-on-primary-fixed font-semibold'
          : 'text-secondary hover:text-on-surface'}"
      >{texto}</button>
    {/each}
  </div>
  <button
    type="button"
    aria-pressed={ocultarCeros}
    onclick={() => (ocultarCeros = !ocultarCeros)}
    class="h-10 px-space-md rounded shadow-sm font-body-sm text-body-sm inline-flex items-center gap-1 transition-colors {ocultarCeros
      ? 'bg-primary-fixed text-on-primary-fixed font-semibold'
      : 'bg-surface-container-lowest text-secondary hover:text-on-surface'}"
  >
    <span class="material-symbols-outlined text-[18px]">filter_alt</span>
    Ocultar ceros
  </button>
  <div role="group" aria-label="Vista" class="flex gap-1 p-1 bg-surface-container-lowest rounded shadow-sm">
    {#each [['material', 'Por material'], ['ubicacion', 'Por ubicación']] as [id, texto] (id)}
      <button
        type="button"
        aria-pressed={vista === id}
        onclick={() => (vista = id)}
        class="h-8 px-space-md rounded font-body-sm text-body-sm transition-colors {vista === id
          ? 'bg-primary-fixed text-on-primary-fixed font-semibold'
          : 'text-secondary hover:text-on-surface'}"
      >{texto}</button>
    {/each}
  </div>
</div>

{#if (existencias ?? []).length === 0}
  <div class="bg-surface-container-lowest rounded-xl shadow-sm px-space-lg py-space-lg">
    <p class="font-body-md text-body-md text-secondary">
      Todavía no hay ninguna ubicación con movimientos. Empezá registrando una entrada:
      hasta que el material entre al sistema, no hay nada que despachar.
    </p>
  </div>
{:else if vista === 'material'}
  <!-- ============ LA MATRIZ: una fila por material, una columna por ubicación ============ -->
  <div class="bg-surface-container-lowest rounded-xl shadow-sm overflow-x-auto">
    <table class="w-full text-left font-body-md text-body-md">
      <thead class="bg-surface-container-low">
        <tr>
          <th scope="col" class="sticky left-0 z-10 bg-surface-container-low py-2.5 px-space-lg font-table-header text-table-header uppercase tracking-wider text-secondary min-w-[220px]">
            Material
          </th>
          {#each tabla.columnas as c (c.id)}
            <th scope="col" class="py-2 px-space-md text-right align-bottom min-w-[110px]">
              <span class="block font-table-header text-table-header uppercase tracking-wider text-secondary">{c.tipoTexto}</span>
              <span class="block font-body-sm text-body-sm font-semibold text-on-surface whitespace-nowrap">{c.nombre}</span>
            </th>
          {/each}
          <th scope="col" class="py-2.5 px-space-lg text-right font-table-header text-table-header uppercase tracking-wider text-secondary border-l border-surface-container">
            Total
          </th>
        </tr>
      </thead>
      <tbody>
        {#each tabla.filas as f (f.id)}
          <tr class="border-t border-surface-container hover:bg-surface-container-low/60 transition-colors">
            <th scope="row" class="sticky left-0 z-10 bg-surface-container-lowest py-2 px-space-lg font-normal">
              <button
                type="button"
                onclick={(e) => abrir(f.id, e)}
                aria-haspopup="dialog"
                class="material text-left w-full rounded"
              >
                <span class="block font-medium text-on-surface">{f.nombre}</span>
                <span class="block font-label-code text-label-code text-secondary">{f.codigo}{f.categoria ? ` · ${f.categoria}` : ''}</span>
              </button>
            </th>
            {#each f.celdas as x, i (i)}
              <td class="py-2 px-space-md text-right tabular-nums whitespace-nowrap">
                {#if x.estado === 'negativo'}
                  <span class="inline-block px-2 py-0.5 rounded-full bg-error-container text-error font-bold">{x.texto}</span>
                {:else if x.estado === 'ok'}
                  <span class="font-semibold text-on-surface">{x.texto}</span>
                {:else if x.estado === 'cero'}
                  <span class="text-secondary">0</span>
                {:else}
                  <span class="text-outline" title="Esta ubicación nunca tuvo este material">·</span>
                {/if}
              </td>
            {/each}
            <td class="py-2 px-space-lg text-right tabular-nums whitespace-nowrap border-l border-surface-container font-bold {f.totalNegativo ? 'text-error' : 'text-on-surface'}">
              {f.total} <span class="font-normal font-body-sm text-body-sm text-secondary">{f.unidadTotal}</span>
            </td>
          </tr>
        {/each}
      </tbody>
    </table>
    {#if tabla.filas.length === 0}
      <p class="px-space-lg py-space-lg text-center font-body-md text-body-md text-secondary">
        {busqueda ? `Nada coincide con «${busqueda}».` : 'Nada para mostrar con estos filtros.'}
      </p>
    {/if}
  </div>
  <p class="font-body-sm text-body-sm text-secondary px-space-xs">
    «·» = esa ubicación nunca tuvo ese material · «0» = lo tuvo y hoy no queda. Cada existencia
    se calcula sumando el libro de movimientos: no hay ningún contador guardado. Tocá un
    material para ver dónde está, qué está apartado y sus últimos movimientos.
  </p>
{:else}
  <!-- ============ POR UBICACIÓN: una tarjeta por lugar ============ -->
  <div class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-gutter">
    {#each bloques as b (b.ubicacion.id)}
      {@const u = b.ubicacion}
      {@const enRojo = b.materiales.filter((m) => Number(m.existencia) < 0).length}
      <article class="bg-surface-container-lowest rounded-xl shadow-sm p-space-md flex flex-col gap-space-sm">
        <header class="flex items-start justify-between gap-space-sm">
          <div class="flex items-center gap-space-xs min-w-0">
            <span class="material-symbols-outlined text-secondary text-[20px]">{ICONO[u.tipo] ?? 'inventory_2'}</span>
            <div class="min-w-0">
              <span class="block font-table-header text-table-header uppercase tracking-wider text-secondary">{NOMBRE_TIPO[u.tipo] ?? u.tipo}</span>
              <h2 class="font-headline-sm text-headline-sm text-on-surface font-semibold truncate">{u.nombre}</h2>
            </div>
          </div>
          {#if enRojo}
            <span class="px-2 py-0.5 rounded-full bg-error-container text-error font-body-sm text-body-sm font-semibold whitespace-nowrap">{enRojo} en negativo</span>
          {/if}
        </header>
        {#if b.materiales.length === 0}
          <p class="font-body-sm text-body-sm text-secondary">Nada con estos filtros.</p>
        {:else}
          <ul class="flex flex-col">
            {#each b.materiales as m (m.material_id)}
              <li class="flex items-center justify-between gap-space-sm py-1.5 border-t border-surface-container first:border-t-0">
                <button
                  type="button"
                  onclick={(e) => abrir(m.material_id, e)}
                  aria-haspopup="dialog"
                  class="material text-left font-body-sm text-body-sm text-on-surface truncate rounded"
                >{m.nombre}</button>
                <span class="font-body-sm text-body-sm tabular-nums whitespace-nowrap {Number(m.existencia) < 0 ? 'text-error font-bold' : Number(m.existencia) === 0 ? 'text-secondary' : 'text-on-surface font-semibold'}">
                  {cantidad(m.existencia, m.clase)} <span class="font-normal text-secondary">{unidadDe(m.existencia, m.unidad)}</span>
                </span>
              </li>
            {/each}
          </ul>
        {/if}
        {#if u.tipo === 'tecnico' || u.tipo === 'vehiculo'}
          <!-- «Ajustar saldo» es el conteo físico de esa ubicación. -->
          <a href="?ver=conteo&ubicacion={u.id}" class="self-start font-body-sm text-body-sm font-semibold text-primary">
            Contar lo que tiene →
          </a>
        {/if}
      </article>
    {/each}
  </div>
{/if}

{#if elegido}
  <FichaMaterial materialId={elegido} {existencias} alCerrar={cerrar} />
{/if}
