<script>
  /**
   * Ubicaciones: dónde puede estar el material.
   *
   * POR QUÉ EXISTE ESTA PANTALLA
   * El endpoint estaba desde el primer día; el botón, no. Sin una bodega no hay
   * dónde registrar una entrada, así que el inventario quedaba trabado antes de
   * empezar: el catálogo se podía llenar y «Registrar entrada» no tenía destino.
   *
   * TRES TIPOS, Y SOLO DOS SE CREAN ACÁ
   *     bodega    el depósito de la empresa.
   *     vehículo  en una cuadrilla el material vive en la camioneta, no en la
   *               mochila de una persona.
   *     técnico   la custodia de alguien. NO se crea ni se edita acá: nace sola
   *               la primera vez que se le despacha material.
   *
   * REDISEÑO DEL 04/12/2026
   *   - cada ubicación dice QUÉ TIENE (sale de las existencias que la página ya
   *     carga), con atajos a contarla y a trasladar desde ella;
   *   - se puede CORREGIR el nombre y las notas, y DAR DE BAJA una que quedó
   *     vacía. Antes no había forma: «XXX48», cargada de prueba, quedaba para
   *     siempre en todos los desplegables;
   *   - la baja se ofrece solo si está vacía; si no, se dice qué falta y se da
   *     el atajo para vaciarla. El backend lo vuelve a exigir.
   */
  import { enhance } from '$app/forms';
  import { cantidad } from './cantidad.js';

  /** @type {{ ubicaciones: any[], existencias: any[], form: any }} */
  let { ubicaciones, existencias, form } = $props();

  let abierto = $state(false);
  let nombre = $state('');
  let tipo = $state('bodega');
  /** La que se está editando, y si se está confirmando su baja. */
  let editando = $state('');
  let confirmandoBaja = $state(false);
  let enviando = $state(false);

  const TIPOS = [
    { id: 'bodega', texto: 'Bodega', ayuda: 'Un depósito de la empresa.' },
    {
      id: 'vehiculo',
      texto: 'Vehículo',
      ayuda: 'Una camioneta de cuadrilla: el material viaja con ella, no con una persona.'
    }
  ];
  const ICONO = { bodega: 'warehouse', vehiculo: 'local_shipping', tecnico: 'person' };
  const NOMBRE_TIPO = { bodega: 'Bodega', vehiculo: 'Vehículo', tecnico: 'Custodia' };

  /**
   * Qué tiene cada ubicación: los materiales con existencia distinta de cero,
   * y cuántos en negativo. De las existencias que la página ya trae.
   */
  let contenido = $derived.by(() => {
    /** @type {Map<string, {materiales: number, negativos: number, resumen: string}>} */
    const m = new Map();
    for (const b of existencias ?? []) {
      const conAlgo = (b.materiales ?? []).filter((x) => Number(x.existencia) !== 0);
      const negativos = conAlgo.filter((x) => Number(x.existencia) < 0).length;
      const resumen = conAlgo
        .slice()
        .sort((a, z) => Math.abs(Number(z.existencia)) - Math.abs(Number(a.existencia)))
        .slice(0, 3)
        .map((x) => `${x.nombre} ${cantidad(x.existencia, x.clase)}`)
        .join(' · ');
      m.set(b.ubicacion.id, { materiales: conAlgo.length, negativos, resumen });
    }
    return m;
  });

  let ordenadas = $derived(
    [...(ubicaciones ?? [])].sort((a, b) => String(a.nombre ?? '').localeCompare(String(b.nombre ?? ''), 'es'))
  );
  let internas = $derived(ordenadas.filter((u) => u.tipo !== 'tecnico'));
  let custodias = $derived(ordenadas.filter((u) => u.tipo === 'tecnico'));

  function nueva() {
    abierto = true;
    nombre = '';
    tipo = 'bodega';
  }

  /** @param {string} id */
  function editar(id) {
    editando = editando === id ? '' : id;
    confirmandoBaja = false;
  }

  /** @type {import('@sveltejs/kit').SubmitFunction} */
  const alEnviar = () => {
    enviando = true;
    return async ({ result, update }) => {
      await update({ reset: false });
      enviando = false;
      if (result.type === 'success') {
        editando = '';
        confirmandoBaja = false;
        abierto = false;
      }
    };
  };

  /** @param {number} n @param {string} uno @param {string} varios */
  const plural = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;
</script>

{#if form?.hecho}
  <div class="bg-primary-fixed/40 px-space-lg py-space-md rounded-xl flex items-start gap-space-md shadow-sm">
    <span class="material-symbols-outlined text-primary text-[20px] shrink-0">task_alt</span>
    <p class="font-body-md text-body-md text-on-surface">{form.hecho}</p>
  </div>
{/if}
{#if form?.error && !form?.ubicacionConError}
  <div class="bg-error-container/40 px-space-lg py-space-md rounded-xl flex items-start gap-space-md shadow-sm">
    <span class="material-symbols-outlined text-error text-[20px] shrink-0">report_problem</span>
    <p class="font-body-md text-body-md text-on-surface">{form.error}</p>
  </div>
{/if}

<div class="grid grid-cols-1 {abierto ? 'xl:grid-cols-[1fr_380px]' : ''} gap-space-lg items-start">
  <div class="flex flex-col gap-space-lg">
    <!-- ============ DE LA EMPRESA ============ -->
    <section class="bg-surface-container-lowest rounded-xl shadow-sm overflow-hidden">
      <header class="flex flex-wrap items-center justify-between gap-space-md px-space-lg pt-space-lg pb-space-md">
        <div>
          <h2 class="font-headline-sm text-headline-sm text-on-surface font-semibold">Bodegas y vehículos</h2>
          <p class="font-body-sm text-body-sm text-secondary">
            {plural(internas.length, 'ubicación de la empresa', 'ubicaciones de la empresa')} ·
            {plural(custodias.length, 'custodia de técnico', 'custodias de técnicos')}
          </p>
        </div>
        <button
          type="button"
          onclick={nueva}
          class="h-9 px-space-md bg-primary text-on-primary hover:opacity-90 rounded font-body-sm text-body-sm font-semibold shadow-sm transition-colors inline-flex items-center gap-1"
        >
          <span class="material-symbols-outlined text-[16px]">add</span>
          Ubicación nueva
        </button>
      </header>

      {#if internas.length === 0}
        <p class="px-space-lg pb-space-lg font-body-md text-body-md text-secondary">
          Todavía no hay ninguna bodega. Hasta que exista al menos una no se puede registrar una
          entrada: el material tiene que entrar a algún lado.
        </p>
      {:else}
        <ul class="flex flex-col">
          {#each internas as u (u.id)}
            {@const c = contenido.get(u.id) ?? { materiales: 0, negativos: 0, resumen: '' }}
            {@const vacia = c.materiales === 0}
            <li class="border-t border-surface-container">
              <div class="flex flex-wrap items-center gap-space-md px-space-lg py-space-md">
                <div class="w-10 h-10 rounded bg-surface-container flex items-center justify-center text-secondary shrink-0">
                  <span class="material-symbols-outlined text-[18px]">{ICONO[u.tipo] ?? 'place'}</span>
                </div>
                <div class="flex-1 min-w-[200px]">
                  <div class="flex items-center gap-space-sm flex-wrap">
                    <span class="font-body-md text-body-md text-on-surface font-semibold">{u.nombre}</span>
                    <span class="px-2 py-0.5 rounded font-body-sm text-body-sm bg-surface-container text-secondary">{NOMBRE_TIPO[u.tipo] ?? u.tipo}</span>
                  </div>
                  {#if u.notas}<p class="font-body-sm text-body-sm text-secondary">{u.notas}</p>{/if}
                  <p class="font-body-sm text-body-sm {c.negativos ? 'text-error' : 'text-secondary'}">
                    {#if vacia}
                      Vacía
                    {:else}
                      {plural(c.materiales, 'material', 'materiales')}{c.negativos ? ` · ${c.negativos} en negativo` : ''}
                      <span class="text-outline"> — {c.resumen}{c.materiales > 3 ? '…' : ''}</span>
                    {/if}
                  </p>
                </div>
                <div class="flex items-center gap-space-xs shrink-0">
                  {#if !vacia}
                    <a href="?ver=conteo&ubicacion={u.id}" class="h-9 px-space-md rounded font-body-sm text-body-sm text-primary font-semibold hover:bg-surface-container-low inline-flex items-center">Contar</a>
                  {/if}
                  <button
                    type="button"
                    onclick={() => editar(u.id)}
                    aria-expanded={editando === u.id}
                    class="h-9 px-space-md rounded font-body-sm text-body-sm font-semibold inline-flex items-center gap-1 {editando === u.id ? 'bg-surface-container text-on-surface' : 'text-secondary hover:text-on-surface hover:bg-surface-container-low'}"
                  >
                    <span class="material-symbols-outlined text-[16px]">edit</span>
                    Editar
                  </button>
                </div>
              </div>

              {#if form?.error && form?.ubicacionConError === u.id}
                <p class="mx-space-lg mb-space-md px-space-md py-2 rounded bg-error-container/40 font-body-sm text-body-sm text-on-surface">{form.error}</p>
              {/if}

              {#if editando === u.id}
                <div class="mx-space-lg mb-space-md p-space-md rounded-lg bg-surface-container-low flex flex-col gap-space-md">
                  <form method="POST" action="?/editarUbicacion" use:enhance={alEnviar} class="grid grid-cols-1 md:grid-cols-[1fr_1fr_auto] gap-space-md items-end">
                    <input type="hidden" name="id" value={u.id} />
                    <label class="flex flex-col gap-1">
                      <span class="font-table-header text-table-header uppercase text-secondary">Nombre</span>
                      <input name="nombre" required value={u.nombre} class="h-10 px-space-md bg-surface-container-lowest rounded font-body-md text-body-md text-on-surface shadow-sm" />
                    </label>
                    <label class="flex flex-col gap-1">
                      <span class="font-table-header text-table-header uppercase text-secondary">Notas <span class="normal-case font-normal">(opcional)</span></span>
                      <input name="notas" value={u.notas ?? ''} placeholder="Zona, dirección, placa…" class="h-10 px-space-md bg-surface-container-lowest rounded font-body-md text-body-md text-on-surface shadow-sm" />
                    </label>
                    <div class="flex gap-space-xs">
                      <button type="submit" disabled={enviando} class="h-10 px-space-lg bg-primary text-on-primary rounded font-body-sm text-body-sm font-semibold disabled:opacity-60">Guardar</button>
                      <button type="button" onclick={() => (editando = '')} class="h-10 px-space-md text-secondary rounded font-body-sm text-body-sm hover:bg-surface-container">Cancelar</button>
                    </div>
                  </form>

                  <div class="border-t border-surface-container pt-space-md flex flex-wrap items-center justify-between gap-space-md">
                    {#if !vacia}
                      <p class="font-body-sm text-body-sm text-secondary max-w-2xl">
                        Para darla de baja tiene que quedar vacía: hoy tiene
                        {plural(c.materiales, 'material', 'materiales')}. Si salió de servicio, trasladá lo que tiene a otra
                        ubicación; si en realidad no hay nada, contala.
                      </p>
                      <a href="?ver=traslado&ubicacion={u.id}" class="h-9 px-space-md rounded bg-surface-container-lowest shadow-sm font-body-sm text-body-sm font-semibold text-primary inline-flex items-center">Trasladar desde acá</a>
                    {:else if confirmandoBaja}
                      <p class="font-body-sm text-body-sm text-on-surface max-w-2xl">
                        <span class="font-semibold">{u.nombre}</span> deja de aparecer para operar (entradas, despachos,
                        traslados, conteos). Sus movimientos quedan en el libro.
                      </p>
                      <form method="POST" action="?/editarUbicacion" use:enhance={alEnviar} class="flex gap-space-xs">
                        <input type="hidden" name="id" value={u.id} />
                        <input type="hidden" name="baja" value="1" />
                        <button type="button" onclick={() => (confirmandoBaja = false)} class="h-9 px-space-md text-secondary rounded font-body-sm text-body-sm hover:bg-surface-container">Volver</button>
                        <button type="submit" disabled={enviando} class="h-9 px-space-md bg-error text-on-error rounded font-body-sm text-body-sm font-semibold disabled:opacity-60">Sí, dar de baja</button>
                      </form>
                    {:else}
                      <p class="font-body-sm text-body-sm text-secondary">Está vacía: se puede dar de baja si ya no se usa.</p>
                      <button type="button" onclick={() => (confirmandoBaja = true)} class="h-9 px-space-md rounded font-body-sm text-body-sm font-semibold text-error hover:bg-error-container/40">Dar de baja</button>
                    {/if}
                  </div>
                </div>
              {/if}
            </li>
          {/each}
        </ul>
      {/if}
    </section>

    <!-- ============ CUSTODIAS ============ -->
    {#if custodias.length}
      <section class="bg-surface-container-lowest rounded-xl shadow-sm overflow-hidden">
        <header class="px-space-lg pt-space-lg pb-space-sm">
          <h2 class="font-headline-sm text-headline-sm text-on-surface font-semibold">Custodias de técnicos</h2>
          <p class="font-body-sm text-body-sm text-secondary max-w-3xl">
            No se crean ni se editan a mano: aparecen solas la primera vez que se le despacha material a una
            persona, y quedan para siempre porque sus movimientos las referencian.
          </p>
        </header>
        <ul class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3">
          {#each custodias as u (u.id)}
            {@const c = contenido.get(u.id) ?? { materiales: 0, negativos: 0, resumen: '' }}
            <li class="flex items-center gap-space-sm px-space-lg py-space-sm border-t border-surface-container">
              <span class="material-symbols-outlined text-[18px] text-secondary">person</span>
              <div class="flex-1 min-w-0">
                <span class="block font-body-sm text-body-sm text-on-surface truncate">{u.nombre.replace(/^Custodia de /, '')}</span>
                <span class="block font-body-sm text-body-sm {c.negativos ? 'text-error' : 'text-secondary'}">
                  {c.materiales === 0 ? 'No tiene nada' : plural(c.materiales, 'material', 'materiales')}{c.negativos ? ` · ${c.negativos} en negativo` : ''}
                </span>
              </div>
              {#if c.materiales}
                <a href="?ver=conteo&ubicacion={u.id}" class="font-body-sm text-body-sm font-semibold text-primary shrink-0">Contar</a>
              {/if}
            </li>
          {/each}
        </ul>
      </section>
    {/if}
  </div>

  {#if abierto}
    <aside class="bg-surface-container-lowest rounded-xl shadow-sm p-space-lg">
      <h2 class="font-headline-sm text-headline-sm text-on-surface font-semibold flex items-center gap-2 mb-space-md">
        <span class="material-symbols-outlined text-primary text-[20px]">add_circle</span>
        Ubicación nueva
      </h2>

      <form method="POST" action="?/ubicacion" use:enhance={alEnviar} class="flex flex-col gap-space-md">
        <div>
          <label for="ubi-nombre" class="block font-table-header text-table-header uppercase text-secondary mb-1">
            Nombre <span class="text-error">*</span>
          </label>
          <input
            id="ubi-nombre"
            name="nombre"
            bind:value={nombre}
            required
            placeholder="Bodega Principal"
            class="w-full h-10 px-space-md bg-surface-container-low rounded font-body-md text-body-md text-on-surface"
          />
          <p class="font-body-sm text-body-sm text-secondary mt-1">
            Es lo que se elige en Entrada, Despacho y Traslado.
          </p>
        </div>

        <div>
          <label for="ubi-tipo" class="block font-table-header text-table-header uppercase text-secondary mb-1">
            Tipo <span class="text-error">*</span>
          </label>
          <select
            id="ubi-tipo"
            name="tipo"
            bind:value={tipo}
            class="w-full h-10 px-space-md bg-surface-container-low rounded font-body-md text-body-md text-on-surface"
          >
            {#each TIPOS as t (t.id)}
              <option value={t.id}>{t.texto}</option>
            {/each}
          </select>
          <p class="font-body-sm text-body-sm text-secondary mt-1">
            {TIPOS.find((t) => t.id === tipo)?.ayuda ?? ''}
          </p>
        </div>

        <div class="flex items-center gap-space-sm">
          <button
            type="submit"
            disabled={enviando}
            class="h-10 px-space-lg bg-primary text-on-primary rounded font-body-sm text-body-sm font-semibold transition-colors disabled:opacity-60"
          >
            Dar de alta
          </button>
          <button
            type="button"
            onclick={() => (abierto = false)}
            class="h-10 px-space-md text-secondary rounded font-body-sm text-body-sm transition-colors hover:bg-surface-container-low"
          >
            Cancelar
          </button>
        </div>
      </form>
    </aside>
  {/if}
</div>
