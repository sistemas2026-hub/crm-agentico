<script>
  /**
   * Materiales: el maestro del catálogo.
   *
   * DOS PREGUNTAS DISTINTAS, DOS PESTAÑAS
   *     Materiales   «¿qué cosas maneja esta empresa?»   -- esto
   *     Existencias  «¿cuánto tenemos y dónde está?»     -- el libro
   * La segunda cambia todo el día y la primera casi nunca. Mezclarlas es lo que
   * vuelve ilegible un módulo de inventario.
   *
   * TRES CAMPOS SE BLOQUEAN CUANDO EL MATERIAL YA TIENE MOVIMIENTOS
   *     código   es lo que aparece en las actas y en los registros viejos
   *     clase    un consumible que pasa a serializado deja movimientos sin serie
   *     unidad   si antes medía metros y ahora midiera unidades, TODO el libro
   *              cambia de significado sin que ningún movimiento se toque
   * El nombre y la categoría se corrigen siempre: son descriptivos.
   *
   * Y EL BLOQUEO DE ACÁ ES SOLO UNA AYUDA. La regla vive en el servidor, que
   * rechaza el cambio aunque el PATCH llegue a mano. Deshabilitar un campo en la
   * pantalla no protege de nada por sí solo.
   *
   * UN MATERIAL NO SE BORRA. Se da de baja: sus movimientos lo referencian y son
   * los que explican una existencia.
   */
  import { enhance } from '$app/forms';
  import { tick } from 'svelte';

  /** @type {{ catalogo: any[], form: any }} */
  let { catalogo, form } = $props();

  let editando = $state('');
  let codigo = $state('');
  let nombre = $state('');
  let categoria = $state('');
  let clase = $state('consumible');
  let unidad = $state('unidades');
  /** De a cuánto se reparte cuando no alcanza (29/10/2026): el drop, de a 50 m. */
  let deA = $state('1');
  /** Del material que se está editando: de esto dependen los bloqueos. */
  let conMovimientos = $state(false);
  let verBajas = $state(false);
  /**
   * El formulario se abre al pedirlo (04/12/2026). Estaba siempre a la
   * derecha y se llevaba un tercio del ancho: los códigos se partían en dos
   * líneas y la columna de acciones quedaba cortada en el borde.
   */
  let formAbierto = $state(false);
  let busqueda = $state('');
  /** @type {HTMLElement | undefined} */
  let panel = $state();
  /**
   * Qué fila está preguntando «¿seguro?».
   *
   * Dar de baja cambia lo que la empresa puede despachar mañana, y estaba
   * ocurriendo con un solo clic -- sin aviso y sin poder volver atrás en el
   * momento. La confirmación va EN LÍNEA y no en un `confirm()` del navegador:
   * así se lee qué material es y qué implica, que es lo que falta cuando uno
   * aprieta sin querer.
   */
  let confirmando = $state('');

  const CLASES = [
    { id: 'consumible', texto: 'Consumible', ayuda: 'Se cuenta en unidades enteras. Un conector y medio no existe.' },
    { id: 'bobina', texto: 'Bobina', ayuda: 'Se fracciona: la fibra se consume en metros con decimales.' },
    { id: 'serializado', texto: 'Serializado', ayuda: 'Cada unidad es un aparato con número de serie único.' },
    { id: 'terminal', texto: 'Terminal', ayuda: 'Equipo de red que se instala en el cliente.' }
  ];

  let activos = $derived((catalogo ?? []).filter((m) => m.activo));
  let bajas = $derived((catalogo ?? []).filter((m) => !m.activo));
  /** @param {string} t */
  const plano = (t) => String(t ?? '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
  let mostrados = $derived.by(() => {
    const base = verBajas ? (catalogo ?? []) : activos;
    const q = plano(busqueda.trim());
    return q ? base.filter((m) => plano(`${m.codigo} ${m.nombre} ${m.categoria ?? ''}`).includes(q)) : base;
  });

  /** Abre el formulario y lo trae a la vista: en pantallas angostas queda debajo de la lista. */
  async function abrirFormulario() {
    formAbierto = true;
    await tick();
    panel?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }

  function cerrarFormulario() {
    formAbierto = false;
    editando = '';
  }

  /** @type {import('@sveltejs/kit').SubmitFunction} */
  const alGuardar = () => async ({ result, update }) => {
    await update();
    if (result.type === 'success') cerrarFormulario();
  };

  function nuevo() {
    editando = '';
    codigo = '';
    nombre = '';
    categoria = '';
    clase = 'consumible';
    unidad = 'unidades';
    deA = '1';
    conMovimientos = false;
    abrirFormulario();
  }

  /** @param {any} m */
  function editar(m) {
    editando = m.id;
    codigo = m.codigo;
    nombre = m.nombre;
    categoria = m.categoria ?? '';
    clase = m.clase;
    unidad = m.unidad;
    deA = m.se_entrega_de_a ?? '1';
    conMovimientos = m.tiene_movimientos === true;
    abrirFormulario();
  }

  const MOTIVO = 'Este campo no puede modificarse porque el material ya tiene movimientos registrados.';

  /** Con qué se dibuja un material que todavía no tiene foto. */
  const ICONO_CLASE = {
    consumible: 'join_inner',
    bobina: 'cable',
    serializado: 'router',
    terminal: 'settings_input_antenna'
  };

  /** El material que se está editando, para poder mostrar y cambiar su foto. */
  let enEdicion = $derived((catalogo ?? []).find((m) => m.id === editando) ?? null);

  /**
   * Dónde pedir la foto de un material.
   *
   * Pasa por `/api` del propio CRM y no por `/media/` del backend: ese prefijo
   * solo existe en desarrollo, y una foto del catálogo es un dato de la empresa
   * que tiene que viajar con la sesión como todo lo demás.
   * @param {any} m
   */
  function fotoDe(m) {
    return m?.tiene_imagen ? `/api/inventario/material-imagen/${m.id}` : '';
  }

  let ayudaClase = $derived(CLASES.find((c) => c.id === clase)?.ayuda ?? '');
</script>

<!-- ============ QUÉ ES ESTA PESTAÑA ============ -->
<div class="bg-surface-container-lowest p-space-lg rounded-xl shadow-sm flex items-start gap-space-md">
  <div class="w-10 h-10 rounded bg-surface-container flex items-center justify-center text-primary shrink-0">
    <span class="material-symbols-outlined text-[22px]">inventory_2</span>
  </div>
  <div class="flex flex-col">
    <span class="font-headline-sm text-headline-sm text-on-surface">
      Qué cosas maneja esta empresa
    </span>
    <p class="font-body-sm text-body-sm text-secondary mt-0.5 max-w-3xl">
      El catálogo es el maestro: define qué materiales existen y cómo se cuentan.
      <strong>Existencias</strong> contesta otra pregunta —cuánto hay y dónde— y cambia
      todo el día; esto casi nunca. Cada empresa tiene el suyo.
    </p>
  </div>
</div>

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

<div class="grid grid-cols-1 xl:grid-cols-12 gap-space-lg items-start">
  <!-- ============ LA LISTA ============ -->
  <section class="{formAbierto ? 'xl:col-span-7' : 'xl:col-span-12'} bg-surface-container-lowest rounded-xl shadow-sm overflow-hidden">
    <div class="p-space-lg flex flex-wrap items-center justify-between gap-space-md">
      <div>
        <h2 class="font-headline-sm text-headline-sm text-on-surface">Catálogo</h2>
        <p class="font-body-sm text-body-sm text-secondary mt-0.5">
          {activos.length} en uso{bajas.length ? ` · ${bajas.length} dados de baja` : ''}
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-space-sm">
        <label class="h-9 w-64 max-w-full flex items-center gap-space-xs px-3 bg-surface-container-low rounded">
          <span class="material-symbols-outlined text-[18px] text-secondary">search</span>
          <span class="sr-only">Buscar material</span>
          <input
            type="search"
            bind:value={busqueda}
            placeholder="Buscar código o nombre…"
            class="flex-1 min-w-0 bg-transparent border-0 outline-none font-body-sm text-body-sm text-on-surface"
          />
        </label>
        {#if bajas.length}
          <button
            type="button"
            onclick={() => (verBajas = !verBajas)}
            class="h-9 px-space-md rounded font-body-sm text-body-sm font-medium transition-colors {verBajas
              ? 'bg-primary-fixed text-on-primary-fixed'
              : 'bg-surface-container-low text-secondary hover:bg-surface-container'}"
          >
            {verBajas ? 'Ocultar los dados de baja' : 'Ver los dados de baja'}
          </button>
        {/if}
        <button
          type="button"
          onclick={nuevo}
          class="h-9 px-space-md bg-surface-container hover:bg-surface-container-high text-on-surface rounded font-body-sm text-body-sm font-medium shadow-sm transition-colors inline-flex items-center gap-1"
        >
          <span class="material-symbols-outlined text-[16px]">add</span>
          Material nuevo
        </button>
      </div>
    </div>

    <div class="w-full overflow-x-auto">
      <table class="w-full text-left">
        <thead>
          <tr class="bg-surface-container-low text-secondary font-table-header text-table-header uppercase">
            <th class="py-2.5 px-space-lg w-16"></th>
            <th class="py-2.5 px-space-lg w-44">Código</th>
            <th class="py-2.5 px-space-lg">Material</th>
            {#if !formAbierto}
              <th class="py-2.5 px-space-lg w-32">Clase</th>
              <th class="py-2.5 px-space-lg w-28">Unidad</th>
              <th class="py-2.5 px-space-lg w-40">Estado</th>
            {/if}
            <th class="py-2.5 px-space-lg w-48"></th>
          </tr>
        </thead>
        <tbody>
          {#if mostrados.length === 0 && busqueda.trim()}
            <tr>
              <td colspan="7" class="py-space-lg px-space-lg font-body-md text-body-md text-secondary">
                Nada coincide con «{busqueda}».
              </td>
            </tr>
          {:else if mostrados.length === 0}
            <tr>
              <td colspan="7" class="py-space-lg px-space-lg font-body-md text-body-md text-secondary">
                Todavía no hay materiales en el catálogo. Hasta que exista al menos uno no
                se puede registrar una entrada ni despachar nada: los formularios eligen
                de acá.
              </td>
            </tr>
          {/if}
          {#each mostrados as m (m.id)}
            <tr
              class="transition-colors {m.activo
                ? 'hover:bg-surface-container-low/40'
                : 'bg-surface-container-low/40'}"
            >
              <td class="py-space-md px-space-lg">
                <!--
                  La foto, para reconocer el material de un vistazo. Cuando no
                  hay, un recuadro con el icono de su clase: un hueco vacío se
                  lee como que la imagen no cargó.
                -->
                {#if m.tiene_imagen}
                  <img
                    src={fotoDe(m)}
                    alt={m.nombre}
                    class="w-10 h-10 rounded object-cover bg-surface-container"
                    loading="lazy"
                  />
                {:else}
                  <div
                    class="w-10 h-10 rounded bg-surface-container flex items-center justify-center text-secondary"
                    title="Sin foto"
                  >
                    <span class="material-symbols-outlined text-[18px]">
                      {ICONO_CLASE[m.clase] ?? 'inventory_2'}
                    </span>
                  </div>
                {/if}
              </td>
              <td class="py-space-md px-space-lg font-label-code text-label-code font-semibold whitespace-nowrap {m.activo ? 'text-on-surface' : 'text-secondary'}">
                {m.codigo}
              </td>
              <td class="py-space-md px-space-lg">
                <span class="font-body-md text-body-md {m.activo ? 'text-on-surface' : 'text-secondary'}">
                  {m.nombre}
                </span>
                {#if m.categoria}
                  <span class="font-body-sm text-body-sm text-secondary block">{m.categoria}</span>
                {/if}
                {#if formAbierto}
                  <!-- Con el formulario abierto, clase, unidad y estado van acá
                       abajo: tres columnas más no entran al lado del panel. -->
                  <span class="font-body-sm text-body-sm text-secondary block">
                    {CLASES.find((c) => c.id === m.clase)?.texto ?? m.clase} · {m.unidad}{!m.activo
                      ? ' · dado de baja'
                      : m.tiene_movimientos
                        ? ' · con movimientos'
                        : ''}
                  </span>
                {/if}
              </td>
              {#if !formAbierto}
              <td class="py-space-md px-space-lg">
                <span class="px-2 py-0.5 rounded font-body-sm text-body-sm bg-surface-container text-secondary">
                  {CLASES.find((c) => c.id === m.clase)?.texto ?? m.clase}
                </span>
              </td>
              <td class="py-space-md px-space-lg font-body-sm text-body-sm text-secondary">
                {m.unidad}
              </td>
              <td class="py-space-md px-space-lg">
                {#if !m.activo}
                  <span class="px-2 py-0.5 rounded font-table-header text-table-header uppercase bg-surface-container text-secondary">
                    Dado de baja
                  </span>
                {:else if m.tiene_movimientos}
                  <span
                    class="inline-flex items-center gap-1 font-body-sm text-body-sm text-secondary"
                    title="Su código, su clase y su unidad ya no se pueden cambiar"
                  >
                    <span class="material-symbols-outlined text-[14px]">lock</span>
                    con movimientos
                  </span>
                {:else}
                  <span class="font-body-sm text-body-sm text-secondary">sin movimientos</span>
                {/if}
              </td>
              {/if}
              <td class="py-space-md px-space-lg">
                <div class="flex items-center gap-space-xs justify-end">
                  <button
                    type="button"
                    onclick={() => editar(m)}
                    class="h-8 px-space-md bg-surface-container-lowest hover:bg-surface-container text-on-surface rounded font-body-sm text-body-sm font-medium shadow-sm transition-colors"
                  >
                    Editar
                  </button>
                  {#if !m.activo}
                    <!-- Reactivar no pregunta: devuelve algo, no lo saca. -->
                    <form method="POST" action="?/materialEstado" use:enhance>
                      <input type="hidden" name="material_id" value={m.id} />
                      <input type="hidden" name="activo" value="true" />
                      <button
                        type="submit"
                        class="h-8 px-space-md bg-surface-container-lowest rounded font-body-sm text-body-sm font-medium shadow-sm transition-colors text-primary hover:bg-primary-fixed/40"
                        title="Vuelve a ofrecerse en las operaciones"
                      >
                        Reactivar
                      </button>
                    </form>
                  {:else if confirmando === m.id}
                    <div class="flex items-center gap-space-xs">
                      <span class="font-body-sm text-body-sm text-secondary">¿Darlo de baja?</span>
                      <form method="POST" action="?/materialEstado" use:enhance={() => {
                        confirmando = '';
                        return async ({ update }) => await update();
                      }}>
                        <input type="hidden" name="material_id" value={m.id} />
                        <input type="hidden" name="activo" value="false" />
                        <button
                          type="submit"
                          class="h-8 px-space-md bg-error text-on-error rounded font-body-sm text-body-sm font-medium shadow-sm transition-colors"
                        >
                          Sí, darlo de baja
                        </button>
                      </form>
                      <button
                        type="button"
                        onclick={() => (confirmando = '')}
                        class="h-8 px-space-md bg-surface-container-lowest hover:bg-surface-container text-on-surface rounded font-body-sm text-body-sm font-medium shadow-sm transition-colors"
                      >
                        No
                      </button>
                    </div>
                  {:else}
                    <button
                      type="button"
                      onclick={() => (confirmando = m.id)}
                      class="h-8 px-space-md bg-surface-container-lowest rounded font-body-sm text-body-sm font-medium shadow-sm transition-colors text-secondary hover:text-error hover:bg-error-container/30"
                      title="Deja de ofrecerse en operaciones nuevas. No se borra: sigue explicando los movimientos que lo usaron"
                    >
                      Dar de baja
                    </button>
                  {/if}
                </div>
              </td>
            </tr>
          {/each}
        </tbody>
      </table>
    </div>

    <div class="px-space-lg py-space-md bg-surface-container-low/40">
      <p class="font-body-sm text-body-sm text-secondary">
        Un material nunca se borra. Dar de baja lo saca de los formularios de despacho,
        entrada, traslado, reserva, compra y plantillas, y lo deja intacto en los
        registros viejos y en las existencias.
      </p>
    </div>
  </section>

  <!-- ============ ALTA Y EDICIÓN ============ -->
  {#if formAbierto}
  <section bind:this={panel} class="xl:col-span-5">
    <form
      method="POST"
      action="?/material"
      use:enhance={alGuardar}
      class="bg-surface-container-lowest rounded-xl shadow-sm p-space-lg flex flex-col gap-space-md max-w-[520px]"
    >
      <input type="hidden" name="material_id" value={editando} />

      <div class="flex items-center gap-space-xs">
        <span class="material-symbols-outlined text-primary text-[20px]">
          {editando ? 'edit' : 'add_circle'}
        </span>
        <h2 class="font-headline-sm text-headline-sm text-on-surface">
          {editando ? `Editar ${codigo}` : 'Material nuevo'}
        </h2>
      </div>

      {#if editando && conMovimientos}
        <!--
          El aviso va ARRIBA y no solo en cada campo: quien viene a corregir algo
          tiene que entender la regla antes de encontrarse tres campos apagados.
        -->
        <div class="bg-surface-container-low p-space-md rounded flex items-start gap-space-sm">
          <span class="material-symbols-outlined text-secondary text-[18px] shrink-0">lock</span>
          <p class="font-body-sm text-body-sm text-on-surface">
            Este material ya tiene movimientos registrados, así que su <strong>código</strong>,
            su <strong>clase</strong> y su <strong>unidad</strong> quedaron fijos. El nombre y
            la categoría se pueden corregir igual.
          </p>
        </div>
      {/if}

      <div class="flex flex-col gap-space-xs">
        <label for="mat-codigo" class="font-table-header text-table-header text-on-surface-variant uppercase tracking-wider">
          Código <span class="text-error">*</span>
        </label>
        <input
          id="mat-codigo"
          name="codigo"
          bind:value={codigo}
          required
          readonly={conMovimientos}
          placeholder="CON-SC-APC"
          title={conMovimientos ? MOTIVO : 'Se guarda en mayúsculas'}
          class="h-10 px-3 font-label-code text-label-code uppercase rounded shadow-sm focus:outline-none focus:ring-2 focus:ring-primary {conMovimientos
            ? 'bg-surface-container-low text-secondary cursor-not-allowed'
            : 'bg-surface-container-lowest text-on-surface'}"
        />
        <span class="font-body-sm text-body-sm text-secondary">
          {#if conMovimientos}
            {MOTIVO}
          {:else}
            Es lo que se escribe en las pantallas. Se guarda en mayúsculas y es único en
            esta empresa — otra empresa puede usar el mismo.
          {/if}
        </span>
      </div>

      <div class="flex flex-col gap-space-xs">
        <label for="mat-nombre" class="font-table-header text-table-header text-on-surface-variant uppercase tracking-wider">
          Nombre <span class="text-error">*</span>
        </label>
        <input
          id="mat-nombre"
          name="nombre"
          bind:value={nombre}
          required
          placeholder="Conector SC/APC monomodo"
          class="h-10 px-3 bg-surface-container-lowest text-on-surface font-body-md text-body-md rounded shadow-sm focus:outline-none focus:ring-2 focus:ring-primary"
        />
      </div>

      <div class="flex flex-col gap-space-xs">
        <label for="mat-categoria" class="font-table-header text-table-header text-on-surface-variant uppercase tracking-wider">
          Categoría <span class="text-secondary font-normal opacity-75">(opcional)</span>
        </label>
        <input
          id="mat-categoria"
          name="categoria"
          bind:value={categoria}
          placeholder="Conectividad"
          class="h-10 px-3 bg-surface-container-lowest text-on-surface font-body-md text-body-md rounded shadow-sm focus:outline-none focus:ring-2 focus:ring-primary"
        />
        <span class="font-body-sm text-body-sm text-secondary">
          Agrupa las filas en Existencias. Se puede cambiar siempre.
        </span>
      </div>

      <div class="flex flex-col gap-space-xs">
        <label for="mat-clase" class="font-table-header text-table-header text-on-surface-variant uppercase tracking-wider">
          Clase <span class="text-error">*</span>
        </label>
        <select
          id="mat-clase"
          name="clase"
          bind:value={clase}
          disabled={conMovimientos}
          title={conMovimientos ? MOTIVO : ''}
          class="h-10 px-3 rounded shadow-sm focus:outline-none focus:ring-2 focus:ring-primary {conMovimientos
            ? 'bg-surface-container-low text-secondary cursor-not-allowed'
            : 'bg-surface-container-lowest text-on-surface cursor-pointer'}"
        >
          {#each CLASES as c (c.id)}
            <option value={c.id}>{c.texto}</option>
          {/each}
        </select>
        <!-- Un `select` deshabilitado no se envía, así que el valor viaja igual. -->
        {#if conMovimientos}
          <input type="hidden" name="clase" value={clase} />
        {/if}
        <span class="font-body-sm text-body-sm text-secondary">
          {conMovimientos ? MOTIVO : ayudaClase}
        </span>
      </div>

      <div class="flex flex-col gap-space-xs">
        <label for="mat-unidad" class="font-table-header text-table-header text-on-surface-variant uppercase tracking-wider">
          Unidad <span class="text-error">*</span>
        </label>
        <input
          id="mat-unidad"
          name="unidad"
          bind:value={unidad}
          required
          readonly={conMovimientos}
          placeholder="unidades"
          title={conMovimientos ? MOTIVO : ''}
          class="h-10 px-3 font-body-md text-body-md rounded shadow-sm focus:outline-none focus:ring-2 focus:ring-primary {conMovimientos
            ? 'bg-surface-container-low text-secondary cursor-not-allowed'
            : 'bg-surface-container-lowest text-on-surface'}"
        />
        <span class="font-body-sm text-body-sm text-secondary">
          {#if conMovimientos}
            {MOTIVO}
          {:else}
            Cómo se cuenta: unidades, m, kg. Es lo que se lee en cada existencia.
          {/if}
        </span>
      </div>

      <div class="flex flex-col gap-space-xs">
        <label for="mat-de-a" class="font-table-header text-table-header text-on-surface-variant uppercase tracking-wider">
          Se entrega de a
        </label>
        <div class="flex items-center gap-space-sm">
          <input
            id="mat-de-a"
            name="se_entrega_de_a"
            inputmode="decimal"
            value={clase === 'serializado' ? '1' : deA}
            oninput={(e) => (deA = e.currentTarget.value)}
            readonly={clase === 'serializado'}
            class="h-10 w-32 px-3 font-body-md text-body-md rounded shadow-sm focus:outline-none focus:ring-2 focus:ring-primary {clase === 'serializado'
              ? 'bg-surface-container-low text-secondary cursor-not-allowed'
              : 'bg-surface-container-lowest text-on-surface'}"
          />
          <span class="font-body-md text-body-md text-secondary">{unidad}</span>
        </div>
        <span class="font-body-sm text-body-sm text-secondary">
          {#if clase === 'serializado'}
            Un equipo con serie se entrega de a uno.
          {:else}
            Si la bodega no alcanza para los kits del día, el Supervisor reparte de a esta
            cantidad. El drop, por ejemplo, de a 50 m: la cispa más chica. Al entregar se
            mira si va una cispa o un tramo del rollo. Se puede cambiar siempre.
          {/if}
        </span>
      </div>

      {#if clase === 'serializado' && !editando}
        <div class="bg-surface-container-low p-space-md rounded flex items-start gap-space-sm">
          <span class="material-symbols-outlined text-primary text-[18px] shrink-0">info</span>
          <p class="font-body-sm text-body-sm text-on-surface">
            Acá se crea el <strong>tipo</strong> de equipo, no los aparatos. Cada número de
            serie nace cuando ese equipo entra al inventario, en Registrar entrada o en una
            compra.
          </p>
        </div>
      {/if}

      <div class="flex items-center justify-end gap-space-sm pt-space-xs">
        <button
          type="button"
          onclick={cerrarFormulario}
          class="h-10 px-space-md bg-surface-container-lowest hover:bg-surface-container text-secondary rounded font-body-sm text-body-sm font-medium transition-colors"
        >
          Cancelar
        </button>
        <button
          type="submit"
          class="h-10 px-space-lg bg-primary-container hover:bg-primary text-on-primary rounded font-headline-sm text-body-md font-medium shadow-sm transition-colors flex items-center gap-space-xs"
        >
          <span class="material-symbols-outlined text-[18px]">save</span>
          <span>{editando ? 'Guardar los cambios' : 'Dar de alta'}</span>
        </button>
      </div>
    </form>

    <!--
      LA FOTO VA EN SU PROPIO FORMULARIO, y no es capricho: una subida es
      multipart y el resto de la edición es JSON. Mezclarlas obligaría a que
      cambiar un nombre viajara como multipart. Y un `<form>` dentro de otro no
      es HTML válido, así que va después.

      Solo aparece al editar: para poner la foto hace falta que el material ya
      exista --su identificador es parte de la clave del archivo--.
    -->
    {#if editando}
      <form
        method="POST"
        action="?/materialImagen"
        enctype="multipart/form-data"
        use:enhance
        class="bg-surface-container-lowest rounded-xl shadow-sm p-space-lg flex flex-col gap-space-md max-w-[520px] mt-space-lg"
      >
        <input type="hidden" name="material_id" value={editando} />

        <div class="flex items-center gap-space-xs">
          <span class="material-symbols-outlined text-primary text-[20px]">photo_camera</span>
          <h3 class="font-headline-sm text-body-md text-on-surface font-semibold">
            Foto del material
          </h3>
        </div>

        <div class="flex items-start gap-space-md">
          {#if enEdicion?.tiene_imagen}
            <img
              src={fotoDe(enEdicion)}
              alt={enEdicion.nombre}
              class="w-24 h-24 rounded-lg object-cover bg-surface-container shrink-0"
            />
          {:else}
            <div class="w-24 h-24 rounded-lg bg-surface-container flex items-center justify-center text-secondary shrink-0">
              <span class="material-symbols-outlined text-[32px]">
                {ICONO_CLASE[clase] ?? 'inventory_2'}
              </span>
            </div>
          {/if}

          <div class="flex flex-col gap-space-sm flex-1 min-w-0">
            <input
              type="file"
              name="imagen"
              accept="image/jpeg,image/png,image/webp"
              class="font-body-sm text-body-sm text-on-surface file:mr-3 file:h-9 file:px-space-md file:rounded file:border-0 file:bg-surface-container file:text-on-surface file:font-body-sm file:text-body-sm file:cursor-pointer hover:file:bg-surface-container-high"
            />
            <span class="font-body-sm text-body-sm text-secondary">
              JPG, PNG o WebP, hasta 5 MB. Sirve para reconocer el material de un
              vistazo en la lista y al despachar.
            </span>
            <div class="flex items-center gap-space-sm">
              <button
                type="submit"
                class="h-9 px-space-md bg-primary-container hover:bg-primary text-on-primary rounded font-body-sm text-body-sm font-medium shadow-sm transition-colors inline-flex items-center gap-1"
              >
                <span class="material-symbols-outlined text-[16px]">upload</span>
                {enEdicion?.tiene_imagen ? 'Reemplazar' : 'Subir'}
              </button>
              {#if enEdicion?.tiene_imagen}
                <!-- Enviar el formulario sin archivo es lo que la quita. -->
                <button
                  type="submit"
                  onclick={(e) => {
                    const f = /** @type {HTMLInputElement | null} */ (
                      e.currentTarget.form?.querySelector('input[type=file]') ?? null
                    );
                    if (f) f.value = '';
                  }}
                  class="h-9 px-space-md bg-surface-container-lowest hover:bg-error-container/30 text-secondary hover:text-error rounded font-body-sm text-body-sm font-medium shadow-sm transition-colors"
                >
                  Quitar la foto
                </button>
              {/if}
            </div>
          </div>
        </div>
      </form>
    {/if}
  </section>
  {/if}
</div>
