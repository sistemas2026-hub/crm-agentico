<script>
  /**
   * Despachar: la bodega le entrega material a un técnico.
   *
   * Portada de la pantalla "Despachar" de Stitch, que es la más rica de las diez.
   *
   * ES EL ÚNICO ACTO DEL CICLO QUE SE PUEDE NEGAR
   * Un consumo ya ocurrió en la calle; un despacho todavía no — el material está
   * sobre el mostrador. Por eso acá sí hay validación que impide, y por eso el
   * banner de conflicto es el elemento central del diseño: cuando una serie
   * figura en otra custodia, el mensaje del servidor dice DÓNDE está y el camino
   * para resolverlo es registrar su devolución.
   *
   * EL EDITOR DE VARIAS LÍNEAS ES REAL, NO UNA MAQUETA
   * El diseño pide cargar varios materiales en un acta, y el servicio del backend
   * ya lo aceptaba: lo que faltaba era que la pantalla los mandara. La columna
   * «disponible en origen» también sale de datos de verdad — la existencia de esa
   * bodega, que el load ya trae— así que avisa antes de que el técnico viaje.
   *
   * LO QUE EL DISEÑO PIDE Y NO EXISTE
   * El legajo y el vehículo del técnico, el último arqueo, «imprimir remito» y
   * «omitir serie en conflicto». Los tres primeros mostraban `—` y desde el
   * 02/12/2026 no se muestran: un campo que nunca tiene dato es ruido. El cuarto no
   * se pone: sería un botón que promete saltear la única validación que protege de
   * entregar dos veces el mismo aparato.
   */
  import { untrack } from 'svelte';
  import { enhance } from '$app/forms';
  import PlantillasDeKit from './PlantillasDeKit.svelte';

  /** @type {{ materiales: any[], personas: any[], internas: any[], existencias: any[], ubicaciones: any[], plantillas: any[], form: any }} */
  let { materiales, personas, internas, existencias, ubicaciones, plantillas, form } =
    $props();

  // svelte-ignore state_referenced_locally
  // Es a propósito: se quiere el valor INICIAL. Los props de esta pantalla no
  // cambian sin una recarga --vienen del load-- y lo que sigue es una elección
  // del usuario, que no debe volver al primer elemento cuando el padre repinta.
  let origen = $state(internas[0]?.id ?? '');
  // svelte-ignore state_referenced_locally
  // Es a propósito: se quiere el valor INICIAL. Los props de esta pantalla no
  // cambian sin una recarga --vienen del load-- y lo que sigue es una elección
  // del usuario, que no debe volver al primer elemento cuando el padre repinta.
  let tecnico = $state(personas[0]?.id ?? '');

  /** Las líneas del acta. `n` es solo la clave del bucle. */
  let lineas = $state([{ n: 1, material: '', cantidad: '', serie: '' }]);
  let siguiente = 2;

  // ======================================================================
  //  ELEGIR LA SERIE, NO ESCRIBIRLA
  // ======================================================================
  //  Despachar una ONT pedía teclear doce caracteres sin separadores leídos de
  //  una etiqueta, teniendo la bodega el dato. Un error de tipeo no se nota
  //  hasta que el aparato aparece «en otra custodia», que es el peor momento.
  //
  //  Se piden al cambiar de bodega o de material y se guardan por material: en
  //  un acta con tres líneas del mismo equipo, una sola consulta.

  /** @type {Record<string, string[]>} */
  let seriesDe = $state({});
  /** @type {Record<string, boolean>} */
  let cargandoSeries = $state({});

  /** @param {string} material */
  async function traerSeries(material) {
    if (!material || !origen) return;
    const clave = `${origen}|${material}`;
    if (seriesDe[clave] || cargandoSeries[clave]) return;
    cargandoSeries = { ...cargandoSeries, [clave]: true };
    try {
      const r = await fetch(
        `/api/inventario/series?ubicacion=${encodeURIComponent(origen)}`
          + `&material=${encodeURIComponent(material)}`
      );
      const d = await r.json();
      seriesDe = { ...seriesDe, [clave]: d?.series ?? [] };
    } catch {
      // Si no se pueden traer, el campo sigue aceptando texto: que falle la
      // comodidad no puede impedir despachar.
      seriesDe = { ...seriesDe, [clave]: [] };
    } finally {
      cargandoSeries = { ...cargandoSeries, [clave]: false };
    }
  }

  /** Las que quedan para ESTA línea: sin las ya elegidas en las otras. */
  function disponiblesPara(linea) {
    const clave = `${origen}|${linea.material}`;
    const todas = seriesDe[clave] ?? [];
    const tomadas = new Set(
      lineas.filter((l) => l.n !== linea.n && l.serie).map((l) => l.serie)
    );
    return todas.filter((x) => !tomadas.has(x));
  }

  /**
   * Al cambiar la bodega de origen, lo que había dejado de valer: las series de
   * otra bodega no se pueden despachar desde ésta.
   *
   * CON `untrack` Y CON UN PREVIO, Y LOS DOS HACEN FALTA.
   *
   * La primera versión era `$effect(() => { origen; lineas = lineas.map(...) })`
   * y se re-disparaba sola: el efecto LEÍA `lineas` dentro del `map` y además
   * la escribía, y como `map` devuelve un array nuevo aunque no cambie nada, la
   * referencia cambiaba en cada vuelta. Resultado medido en producción:
   * «Agregar material» no agregaba nada —la línea nueva la pisaba el propio
   * efecto— y la columna de disponible quedaba en `—`.
   *
   * `untrack` saca la lectura de `lineas` de las dependencias; el `previo` evita
   * trabajar cuando el origen no cambió de verdad.
   */
  // svelte-ignore state_referenced_locally
  // Es a propósito: se quiere el valor INICIAL, para comparar contra él cuando
  // el origen cambie. Es el mismo criterio con el que ya se leen `origen` y
  // `tecnico` arriba.
  let origenPrevio = origen;
  $effect(() => {
    const ahora = origen;
    untrack(() => {
      if (ahora === origenPrevio) return;
      origenPrevio = ahora;
      seriesDe = {};
      // Solo si hay alguna serie puesta: si no, no se toca el array y no se
      // repinta la tabla entera por nada.
      if (lineas.some((l) => l.serie)) {
        lineas = lineas.map((l) => (l.serie ? { ...l, serie: '' } : l));
      }
    });
  });

  // ======================================================================
  //  EL BORRADOR: UN ACTA A MEDIO ARMAR NO SE PIERDE
  // ======================================================================
  //  Armar un despacho no es un acto: se empieza, falta material, se va a
  //  buscar, se vuelve. Cerrar la pestaña en el medio obligaba a rehacerlo
  //  entero, y lo que se rehace a las apuradas se rehace mal.
  //
  //  VIVE EN ESTE NAVEGADOR, y eso es parte de lo que promete: no se comparte
  //  con nadie, no se sigue desde otra máquina y no sobrevive a limpiar los
  //  datos del sitio. Un borrador que pareciera compartido sin serlo haría que
  //  dos personas creyeran estar armando la misma acta.
  //
  //  NO ES UN DESPACHO. Nada salió de la bodega hasta tocar «Despachar»: el
  //  borrador es papel, no movimiento. Por eso no reserva ni compromete stock,
  //  y la serie que anotaste puede habérsela llevado otro mientras tanto --el
  //  envío lo valida contra el libro, que es donde vive la verdad.
  const LLAVE = 'inventario:despacho:borrador';

  let guardadoEn = $state('');

  function hayAlgo() {
    return lineas.some((l) => l.material || l.cantidad || l.serie);
  }

  function guardarBorrador() {
    try {
      localStorage.setItem(
        LLAVE,
        JSON.stringify({ origen, tecnico, lineas, cuando: new Date().toISOString() })
      );
      guardadoEn = new Date().toISOString();
    } catch {
      // Modo privado, almacenamiento lleno o bloqueado por el navegador. No se
      // puede guardar y no se finge que sí: el aviso de abajo no aparece.
      guardadoEn = '';
    }
  }

  function descartarBorrador() {
    try {
      localStorage.removeItem(LLAVE);
    } catch {
      /* si no se puede borrar, tampoco se pudo guardar */
    }
    guardadoEn = '';
  }

  /** Lo que había guardado al abrir la pantalla, sin aplicarlo todavía. */
  let pendiente = $state(/** @type {any} */ (null));

  let yaMire = false;
  $effect(() => {
    // SOLO AL MONTAR, y con `untrack` por el mismo motivo que el efecto de
    // arriba: este leía `pendiente` y lo escribía, así que se suscribía a lo
    // que él mismo cambiaba. Sin borrador guardado volvía a leer
    // `localStorage` en cada repintado de la tabla.
    untrack(() => {
      if (yaMire) return;
      yaMire = true;
      try {
        const crudo = localStorage.getItem(LLAVE);
        if (!crudo) return;
        const d = JSON.parse(crudo);
        if (d?.lineas?.length) pendiente = d;
      } catch {
        /* un borrador ilegible se ignora: no vale romper la pantalla por él */
      }
    });
  });

  function retomar() {
    if (!pendiente) return;
    origen = pendiente.origen ?? origen;
    tecnico = pendiente.tecnico ?? tecnico;
    lineas = pendiente.lineas.map((l, i) => ({ ...l, n: siguiente + i }));
    siguiente += pendiente.lineas.length;
    pendiente = null;
    // Las series del borrador pueden ya no estar: se vuelven a pedir y el
    // selector muestra lo que HAY ahora, no lo que había cuando se guardó.
    for (const l of lineas) traerSeries(l.material);
  }

  /** `hace 3 min`, para que el aviso diga algo verificable. */
  function cuandoFue(iso) {
    const ms = Date.now() - new Date(iso).getTime();
    const min = Math.floor(ms / 60000);
    if (min < 1) return 'recién';
    if (min < 60) return `hace ${min} min`;
    const h = Math.floor(min / 60);
    if (h < 24) return `hace ${h} h`;
    return `el ${new Date(iso).toLocaleDateString('es-CO', { timeZone: 'America/Bogota' })}`;
  }

  function agregar() {
    lineas = [...lineas, { n: siguiente++, material: '', cantidad: '', serie: '' }];
  }

  /** @param {number} n */
  function quitar(n) {
    lineas = lineas.filter((l) => l.n !== n);
    if (lineas.length === 0) agregar();
  }

  /** @param {string} codigo */
  function materialDe(codigo) {
    return materiales.find((m) => m.codigo === codigo) ?? null;
  }

  // --- PLANTILLAS DE KIT ----------------------------------------------------
  //
  // Una plantilla es la lista que se repite todas las mañanas, y es de la
  // empresa: lo que lleva un kit en una no es lo que lleva en otra.

  let plantillaElegida = $state('');
  /** Lo que se descontó al cargar, para poder decirlo. */
  let loQueYaTenia = $state(/** @type {any[]} */ ([]));

  let activas = $derived((plantillas ?? []).filter((p) => p.activa));

  /**
   * Carga la plantilla en el editor, descontando lo que el técnico ya tiene.
   *
   * POR QUÉ SE DESCUENTA
   * La custodia no se vacía al terminar el día: si le quedaron 6 conectores y el
   * kit pide 24, entregarle 24 le deja 30 y el saldo empieza a crecer solo. Lo
   * que hace falta a la mañana es la diferencia.
   *
   * La sugerencia se puede cambiar: es una cuenta, no una orden. Un técnico que
   * arranca una zona lejos puede querer llevar el kit completo igual.
   *
   * UN SERIALIZADO NO SE DESCUENTA ASÍ. Cada aparato es uno, y «ya tiene una
   * ONT» no significa que sea la que necesita hoy: se abren tantas líneas como
   * pida el kit, con la serie vacía para leerla con el lector.
   */
  function cargarPlantilla() {
    const p = activas.find((x) => x.id === plantillaElegida);
    if (!p) return;

    /** @type {any[]} */
    const nuevas = [];
    /** @type {any[]} */
    const descontado = [];

    for (const l of p.lineas) {
      const enMano = custodia
        ? (custodia.materiales.find((/** @type {any} */ m) => m.codigo === l.material)
            ?.existencia ?? 0)
        : 0;

      if (l.es_serializado) {
        const cuantos = Math.max(1, Math.round(Number(l.cantidad)));
        for (let i = 0; i < cuantos; i += 1) {
          nuevas.push({ n: siguiente++, material: l.material, cantidad: '1', serie: '' });
        }
        continue;
      }

      const pide = Number(l.cantidad);
      const tiene = Number(enMano);
      const falta = Math.max(0, pide - tiene);
      if (tiene > 0) {
        descontado.push({ material: l.material, pide, tiene, falta });
      }
      // Una línea en cero NO se agrega: el servidor la rechazaría --«la línea 1
      // no dice cuánto se entrega»-- y el despacho entero fallaría por un
      // material que justamente no hace falta entregar. Que no esté se explica
      // arriba, en el aviso, con los tres números.
      if (falta > 0) {
        nuevas.push({
          n: siguiente++,
          material: l.material,
          cantidad: String(falta),
          serie: ''
        });
      }
    }

    lineas = nuevas.length ? nuevas : [{ n: siguiente++, material: '', cantidad: '', serie: '' }];
    loQueYaTenia = descontado;
  }

  /**
   * Cuánto hay de ese material en la bodega de origen, de verdad.
   *
   * `null` no es cero: significa que ese material nunca tuvo movimientos en esa
   * ubicación, y decirlo así evita el «0» que parece un faltante confirmado.
   * @param {string} codigo
   * @param {string} ubicacionId
   */
  function disponible(codigo, ubicacionId) {
    const bloque = existencias.find((b) => b.ubicacion.id === ubicacionId);
    if (!bloque) return null;
    return bloque.materiales.find((m) => m.codigo === codigo) ?? null;
  }

  /** La custodia de una persona, con lo que tiene encima ahora. */
  function custodiaDe(profileId) {
    const u = ubicaciones.find((x) => x.tipo === 'tecnico' && x.profile === profileId);
    if (!u) return null;
    return existencias.find((b) => b.ubicacion.id === u.id) ?? { ubicacion: u, materiales: [] };
  }

  let persona = $derived(personas.find((p) => p.id === tecnico) ?? null);
  let custodia = $derived(custodiaDe(tecnico));
  let bloqueOrigen = $derived(existencias.find((b) => b.ubicacion.id === origen) ?? null);
  let nombreOrigen = $derived(internas.find((u) => u.id === origen)?.nombre ?? '');

  /** Las iniciales para el círculo del diseño. */
  let iniciales = $derived(
    (persona?.nombre ?? '?')
      .split(/\s+/)
      .slice(0, 2)
      .map((/** @type {string} */ p) => p[0] ?? '')
      .join('')
      .toUpperCase()
  );

  /** Cuántos equipos con serie tiene encima, y cuántas bobinas. */
  let enPosesion = $derived({
    serializados: (custodia?.materiales ?? []).filter(
      (/** @type {any} */ m) => m.clase === 'serializado' && Number(m.existencia) > 0
    ),
    bobinas: (custodia?.materiales ?? []).filter(
      (/** @type {any} */ m) => m.clase === 'bobina' && Number(m.existencia) > 0
    )
  });

  //  Una sola forma de mostrar cantidades para todo Inventario (02/12/2026).
  import { cantidad, unidadDe } from './cantidad.js';
  import { porQueNoSePuede, revisarLineas } from './despacho.js';

  /* SI ALCANZA, AL LADO DE CADA LÍNEA (02/12/2026). Ver `despacho.js`: suma
     las líneas del mismo material y dice qué hacer cuando no alcanza. El
     botón «Despachar» dice por qué no se puede, en vez de enterarse con el
     rechazo del servidor. */
  let revision = $derived(revisarLineas(lineas, materialDe, (c) => disponible(c, origen)));
  let bloqueo = $derived(porQueNoSePuede(revision, lineas));

  /** «Llevar lo que hay»: la línea pasa a pedir lo que la bodega puede dar. */
  function llevar(/** @type {number} */ n, /** @type {number} */ cuanto) {
    lineas = lineas.map((l) => (l.n === n ? { ...l, cantidad: String(cuanto) } : l));
  }

  /** Lo que el técnico YA tiene de lo que se le está por despachar. Lo que la
   *  plantilla ya descontó no se repite: ese aviso está arriba, con sus números. */
  let yaLleva = $derived(
    (custodia?.materiales ?? []).filter(
      (/** @type {any} */ m) =>
        Number(m.existencia) > 0 &&
        lineas.some((l) => l.material === m.codigo) &&
        !loQueYaTenia.some((d) => d.material === m.codigo)
    )
  );
  /** Lo que tiene encima: los negativos primero (son lo que hay que mirar),
   *  después por nombre. Por cantidad no: mezclaría metros con unidades. */
  let loQueTiene = $derived(
    [...(custodia?.materiales ?? [])]
      .filter((/** @type {any} */ m) => Number(m.existencia) !== 0)
      .sort(
        (/** @type {any} */ a, /** @type {any} */ b) =>
          Number(Number(b.existencia) < 0) - Number(Number(a.existencia) < 0) ||
          String(a.nombre).localeCompare(String(b.nombre), 'es')
      )
  );

  const ICONO_CLASE = { consumible: 'join_inner', bobina: 'cable', serializado: 'router' };
</script>

<!-- ============ CABECERA DE CONTEXTO ============ -->
<div class="flex flex-wrap items-center justify-between gap-space-md bg-surface-container-lowest p-space-md rounded-xl shadow-sm">
  <div class="flex items-center gap-space-md">
    <div class="w-10 h-10 rounded bg-primary-container/10 flex items-center justify-center text-primary-container shrink-0">
      <span class="material-symbols-outlined text-[22px]">local_shipping</span>
    </div>
    <div class="flex flex-col">
      <span class="font-headline-sm text-headline-sm text-on-surface">Despacho a técnicos y vehículos</span>
      <p class="font-body-sm text-body-sm text-secondary">
        El material sale de una bodega y entra a la custodia de una persona. Queda el acta
        que las dos firman y los movimientos de los que sale la existencia.
      </p>
    </div>
  </div>
  <!-- 02/12/2026: el recuadro «Último despacho —» se fue. Fuera de esta sesión
       no tenía dato nunca; el despacho que acaba de hacerse ya lo dice el aviso
       de resultado, justo abajo. -->
</div>

<!-- ============ RESULTADO ============ -->
{#if form?.hecho}
  <div class="flex items-start justify-between gap-space-md bg-primary-fixed/40 p-space-md rounded-xl shadow-sm">
    <div class="flex items-start gap-space-sm">
      <span class="material-symbols-outlined text-primary text-[20px] mt-0.5 shrink-0">check_circle</span>
      <div class="flex flex-col">
        <span class="font-headline-sm text-body-md text-on-surface font-semibold">{form.hecho}</span>
        <p class="font-body-sm text-body-sm text-secondary mt-0.5">
          El movimiento quedó en el libro y la custodia del técnico ya lo refleja. Si el
          acta se repite, el segundo intento devuelve este mismo despacho en vez de
          descontar otra vez.
        </p>
      </div>
    </div>
  </div>
{/if}

{#if form?.error}
  <!--
    EL BANNER QUE DEFINE ESTA PANTALLA. El texto viene del servidor y viaja
    entero: nombra la serie y la custodia donde está el aparato. Debajo, el único
    camino que resuelve el caso de verdad.
  -->
  <div class="flex items-start gap-space-md bg-error-container/40 p-space-lg rounded-xl shadow-sm">
    <div class="w-10 h-10 rounded-full bg-error-container flex items-center justify-center shrink-0 text-error">
      <span class="material-symbols-outlined text-[24px]">gpp_maybe</span>
    </div>
    <div class="flex-1 flex flex-col gap-space-xs">
      <span class="font-headline-sm text-body-md text-error font-semibold tracking-tight">
        El despacho no se registró
      </span>
      <p class="font-body-md text-body-md text-on-surface leading-relaxed">{form.error}</p>
      <div class="mt-space-xs flex items-center gap-space-md">
        <a
          href="?ver=devolucion"
          class="h-8 px-space-md bg-error hover:bg-on-error-container text-on-error rounded font-body-sm text-body-sm font-medium flex items-center gap-space-xs transition-colors shadow-sm"
        >
          <span class="material-symbols-outlined text-[16px]">assignment_return</span>
          <span>Ir a registrar la devolución</span>
        </a>
      </div>
    </div>
  </div>
{/if}

<!--
  EL BORRADOR QUE QUEDO DE ANTES. Se ofrece, no se aplica solo: alguien pudo
  haber empezado otra cosa, y pisarle lo que tiene en pantalla seria peor que
  no haber guardado nada.
-->
{#if pendiente}
  <div class="mb-space-lg flex items-start gap-space-md p-space-md rounded-xl bg-surface-container-lowest shadow-sm">
    <div class="w-8 h-8 rounded-full bg-surface-container flex items-center justify-center shrink-0">
      <span class="material-symbols-outlined text-primary text-[20px]">history</span>
    </div>
    <div class="flex flex-col gap-space-xs flex-1 min-w-0">
      <span class="font-headline-sm text-body-md font-semibold text-on-surface">
        Tenías un despacho a medio armar
      </span>
      <p class="font-body-sm text-body-sm text-secondary">
        {pendiente.lineas.length}
        {pendiente.lineas.length === 1 ? 'línea' : 'líneas'}, guardado
        {cuandoFue(pendiente.cuando)} en este navegador. Nada salió de la bodega:
        las series se vuelven a consultar al retomarlo, porque pueden habérselas
        llevado mientras tanto.
      </p>
      <div class="flex items-center gap-space-sm mt-space-xs">
        <button
          type="button"
          onclick={retomar}
          class="h-9 px-space-md bg-primary-container text-on-primary-container rounded font-body-sm text-body-sm font-medium transition-colors"
        >
          Retomarlo
        </button>
        <button
          type="button"
          onclick={() => {
            descartarBorrador();
            pendiente = null;
          }}
          class="h-9 px-space-md text-secondary rounded font-body-sm text-body-sm transition-colors hover:bg-surface-container-low"
        >
          Descartarlo
        </button>
      </div>
    </div>
  </div>
{/if}

<!--
  DESPUES DE UN DESPACHO, EL ACTA SE CIERRA.
  Sin esto quedaban las lineas vacias en pantalla --`use:enhance` limpia los
  campos del DOM pero no el estado-- y parecia un formulario a medio llenar
  cuando el despacho YA habia ocurrido. Y el borrador seguia ofreciendose,
  invitando a rearmar algo que ya salio de la bodega.
-->
<form
  method="POST"
  action="?/despacho"
  use:enhance={() => {
    return async ({ result, update }) => {
      await update();
      if (result.type === 'success') {
        descartarBorrador();
        pendiente = null;
        seriesDe = {};
        lineas = [{ n: siguiente++, material: '', cantidad: '', serie: '' }];
      }
    };
  }}
  class="grid grid-cols-1 lg:grid-cols-12 gap-space-lg items-start"
>
  <!-- ============ COLUMNA IZQUIERDA ============ -->
  <div class="lg:col-span-8 flex flex-col gap-space-lg">
    <!-- Cabecera de la orden -->
    <section class="bg-surface-container-lowest p-space-lg rounded-xl shadow-sm flex flex-col gap-space-md">
      <div class="flex items-center justify-between pb-space-xs gap-space-sm">
        <div class="flex items-center gap-space-xs">
          <span class="material-symbols-outlined text-primary text-[20px]">tune</span>
          <h2 class="font-headline-sm text-body-md text-on-surface font-semibold">
            Cabecera del despacho
          </h2>
        </div>
      </div>

      <div class="grid grid-cols-1 md:grid-cols-3 gap-space-md">
        <div class="flex flex-col gap-1.5">
          <label
            for="despacho-origen"
            class="font-table-header text-table-header text-on-surface-variant flex items-center gap-1 uppercase tracking-wider"
          >
            <span>Bodega de origen</span><span class="text-error">*</span>
          </label>
          <div class="relative">
            <select
              id="despacho-origen"
              name="ubicacion_origen"
              bind:value={origen}
              required
              class="w-full h-10 px-3 pr-8 bg-surface-container-lowest text-on-surface font-body-md text-body-md rounded focus:outline-none focus:ring-2 focus:ring-primary shadow-sm appearance-none cursor-pointer"
            >
              {#each internas as u (u.id)}
                <option value={u.id}>{u.nombre}</option>
              {/each}
            </select>
            <span class="material-symbols-outlined absolute right-2.5 top-2.5 pointer-events-none text-secondary text-[20px]">
              expand_more
            </span>
          </div>
          <span class="font-body-sm text-body-sm text-secondary">De dónde sale la carga</span>
        </div>

        <div class="flex flex-col gap-1.5">
          <label
            for="despacho-tecnico"
            class="font-table-header text-table-header text-on-surface-variant flex items-center gap-1 uppercase tracking-wider"
          >
            <span>Técnico que recibe</span><span class="text-error">*</span>
          </label>
          <div class="relative">
            <select
              id="despacho-tecnico"
              name="profile_destino"
              bind:value={tecnico}
              required
              class="w-full h-10 px-3 pr-8 bg-surface-container-lowest text-on-surface font-body-md text-body-md rounded focus:outline-none focus:ring-2 focus:ring-primary shadow-sm appearance-none cursor-pointer"
            >
              {#each personas as p (p.id)}
                <option value={p.id}>{p.nombre}</option>
              {/each}
            </select>
            <span class="material-symbols-outlined absolute right-2.5 top-2.5 pointer-events-none text-secondary text-[20px]">
              person
            </span>
          </div>
          <span class="font-body-sm text-body-sm text-secondary">Queda como responsable</span>
        </div>

        <div class="flex flex-col gap-1.5">
          <div class="flex items-center justify-between gap-space-xs">
            <label for="despacho-acta" class="font-table-header text-table-header text-on-surface-variant uppercase tracking-wider">
              N° de acta
            </label>
            <span class="font-body-sm text-body-sm text-secondary italic">Opcional</span>
          </div>
          <div class="relative">
            <input
              id="despacho-acta"
              name="acta"
              placeholder="K-0412"
              class="w-full h-10 px-3 pr-8 bg-surface-container-lowest text-on-surface font-label-code text-body-md rounded focus:outline-none focus:ring-2 focus:ring-primary shadow-sm"
            />
            <span class="material-symbols-outlined absolute right-2.5 top-2.5 text-secondary text-[18px]">tag</span>
          </div>
          <span class="font-body-sm text-body-sm text-secondary leading-tight">
            Con acta, un doble clic o el reintento de un proxy no genera un segundo
            despacho: el mismo acta es el mismo hecho.
          </span>
        </div>
      </div>
    </section>

    <!-- Editor de líneas -->
    <section class="bg-surface-container-lowest rounded-xl shadow-sm overflow-hidden flex flex-col">
      <div class="p-space-lg flex items-center justify-between gap-space-md flex-wrap">
        <div class="flex items-center gap-space-sm">
          <div class="w-8 h-8 rounded bg-surface-container flex items-center justify-center text-primary">
            <span class="material-symbols-outlined text-[18px]">format_list_bulleted</span>
          </div>
          <div>
            <h2 class="font-headline-sm text-body-md text-on-surface font-semibold">
              Materiales a entregar
            </h2>
            <p class="font-body-sm text-body-sm text-secondary">
              Consumibles por unidad, bobinas por metro y equipos con su número de serie.
            </p>
          </div>
        </div>
        <div class="flex items-center gap-space-md flex-wrap">
          <!--
            CARGAR UN KIT ARMADO. Las plantillas son de la empresa: lo que lleva
            un kit de instalación acá no es lo que lleva en otra.
          -->
          {#if activas.length}
            <div class="flex items-center gap-space-xs">
              <select
                bind:value={plantillaElegida}
                class="h-9 px-2.5 bg-surface-container-lowest text-on-surface font-body-sm text-body-sm rounded shadow-sm focus:outline-none focus:ring-2 focus:ring-primary cursor-pointer"
                aria-label="Plantilla de kit"
              >
                <option value="">Cargar una plantilla…</option>
                {#each activas as p (p.id)}
                  <option value={p.id}>{p.nombre}</option>
                {/each}
              </select>
              <button
                type="button"
                onclick={cargarPlantilla}
                disabled={!plantillaElegida}
                class="h-9 px-space-md rounded font-body-sm text-body-sm font-medium shadow-sm transition-colors inline-flex items-center gap-1 {plantillaElegida
                  ? 'bg-surface-container hover:bg-surface-container-high text-on-surface'
                  : 'bg-surface-container-low text-outline'}"
              >
                <span class="material-symbols-outlined text-[16px]">playlist_add</span>
                Cargar
              </button>
            </div>
          {/if}
          <div class="flex items-center gap-space-xs font-label-numeric text-body-sm text-secondary">
            <span class="w-2 h-2 rounded-full bg-primary-container"></span>
            <span>{lineas.length} {lineas.length === 1 ? 'línea' : 'líneas'}</span>
            {#if guardadoEn}
              <span class="font-body-sm text-body-sm text-secondary flex items-center gap-1">
                <span class="material-symbols-outlined text-[14px]">save</span>
                Borrador guardado {cuandoFue(guardadoEn)}
              </span>
            {/if}
          </div>
        </div>
      </div>

      {#if loQueYaTenia.length}
        <!--
          Lo que la plantilla descontó, dicho. Una cantidad que aparece más chica
          que la del kit sin explicación se lee como un error de carga.
        -->
        <div class="mx-space-lg mb-space-md bg-surface-container-low rounded p-space-md flex items-start gap-space-sm">
          <span class="material-symbols-outlined text-primary text-[18px] shrink-0">calculate</span>
          <div class="flex flex-col gap-space-xs">
            <span class="font-headline-sm text-body-sm font-semibold text-on-surface">
              Se descontó lo que ya tiene encima
            </span>
            <ul class="flex flex-col">
              {#each loQueYaTenia as d (d.material)}
                <li class="font-body-sm text-body-sm text-secondary">
                  <span class="font-label-code text-label-code text-on-surface">{d.material}</span>
                  · el kit pide {d.pide}, tiene {d.tiene} →
                  {#if d.falta > 0}
                    se propone {d.falta}
                  {:else}
                    ya tiene suficiente, no se agregó la línea
                  {/if}
                </li>
              {/each}
            </ul>
            <span class="font-body-sm text-body-sm text-secondary">
              Es una cuenta, no una orden: cambiá el número si querés entregarle el kit
              completo igual.
            </span>
          </div>
        </div>
      {/if}

      <div class="w-full overflow-x-auto">
        <table class="w-full text-left">
          <thead>
            <tr class="bg-surface-container-low text-secondary font-table-header text-table-header uppercase">
              <th class="py-2.5 px-space-md tracking-wider">Material</th>
              <th class="py-2.5 px-space-md tracking-wider w-64">Cantidad o serie</th>
              <th class="py-2.5 px-space-md tracking-wider text-right w-56">Disponible en origen</th>
              <th class="py-2.5 px-space-md tracking-wider text-center w-20">Quitar</th>
            </tr>
          </thead>
          <tbody>
            {#each lineas as linea (linea.n)}
              {@const m = materialDe(linea.material)}
              {@const disp = linea.material ? disponible(linea.material, origen) : null}
              {@const rev = revision.get(linea.n)}
              <tr class="hover:bg-surface-container-low/60 transition-colors">
                <td class="py-3 px-space-md">
                  <select
                    name="material"
                    bind:value={linea.material}
                    onchange={() => traerSeries(linea.material)}
                    class="w-full min-w-[220px] h-9 px-2.5 bg-surface-container-lowest text-on-surface font-body-md text-body-md rounded shadow-sm focus:outline-none focus:ring-2 focus:ring-primary cursor-pointer"
                  >
                    <option value="">Elegí un material…</option>
                    {#each materiales as mm (mm.id)}
                      <option value={mm.codigo}>{mm.codigo} · {mm.nombre}</option>
                    {/each}
                  </select>
                  {#if m}
                    <span class="font-body-sm text-body-sm text-secondary mt-0.5 block">
                      {m.clase === 'serializado'
                        ? 'Serializado: una unidad, con su número'
                        : m.clase === 'bobina'
                          ? 'Bobina: se fracciona en metros'
                          : 'Consumible: unidades enteras'}
                    </span>
                  {/if}
                </td>

                <td class="py-3 px-space-md">
                  {#if m?.es_serializado}
                    {@const libres = disponiblesPara(linea)}
                    {@const clave = `${origen}|${linea.material}`}
                    <div class="flex flex-col gap-1">
                      <!--
                        SE ELIGE DE LA LISTA cuando la bodega tiene series
                        cargadas; si no tiene ninguna --o no se pudieron
                        traer-- queda el campo de texto. Que falle la comodidad
                        no puede impedir despachar.
                      -->
                      {#if libres.length}
                        <div class="relative flex items-center">
                          <select
                            name="serie"
                            required
                            bind:value={linea.serie}
                            class="w-full h-9 pl-8 pr-2.5 font-label-code text-label-code text-on-surface bg-surface-container-lowest rounded shadow-sm focus:outline-none focus:ring-2 focus:ring-primary"
                          >
                            <option value="" disabled>Elegí la serie…</option>
                            {#each libres as x (x)}
                              <option value={x}>{x}</option>
                            {/each}
                          </select>
                          <span class="material-symbols-outlined absolute left-2 text-secondary text-[16px] pointer-events-none">
                            barcode_scanner
                          </span>
                        </div>
                        <span class="font-body-sm text-body-sm text-secondary italic">
                          {libres.length}
                          {libres.length === 1 ? 'disponible' : 'disponibles'} en origen ·
                          1 unidad
                        </span>
                      {:else}
                        <div class="relative flex items-center">
                          <input
                            name="serie"
                            required
                            bind:value={linea.serie}
                            placeholder="HWTCA6FB5263"
                            class="w-full h-9 pl-8 pr-2.5 font-label-code text-label-code text-on-surface bg-surface-container-lowest rounded shadow-sm focus:outline-none focus:ring-2 focus:ring-primary uppercase"
                          />
                          <span class="material-symbols-outlined absolute left-2 text-secondary text-[16px]">
                            barcode_scanner
                          </span>
                        </div>
                        <span class="font-body-sm text-body-sm text-secondary italic">
                          {cargandoSeries[clave]
                            ? 'Buscando las series de esta bodega…'
                            : 'Cantidad fija: 1 unidad'}
                        </span>
                      {/if}
                      <input type="hidden" name="cantidad" value="1" />
                    </div>
                  {:else}
                    <div class="flex items-center gap-2">
                      <!--
                        `bind:value` no es decoracion: sin el, cargar una
                        plantilla escribia las cantidades en el estado y los
                        campos quedaban vacios. Se vio probando la carga, no
                        leyendo el codigo.
                      -->
                      <input
                        name="cantidad"
                        type="number"
                        step={m?.clase === 'bobina' ? '0.001' : '1'}
                        min={m?.clase === 'bobina' ? '0.001' : '1'}
                        bind:value={linea.cantidad}
                        class="w-28 h-9 px-2.5 text-right font-label-numeric text-body-md bg-surface-container-lowest text-on-surface rounded shadow-sm focus:outline-none focus:ring-2 focus:ring-primary"
                      />
                      <span class="font-body-sm text-body-sm text-secondary">{m?.unidad ?? ''}</span>
                      <input type="hidden" name="serie" value="" />
                    </div>
                  {/if}
                </td>

                <td class="py-3 px-space-md text-right">
                  <div class="flex flex-col items-end gap-1">
                    {#if !linea.material || !rev || rev.estado === 'vacia'}
                      <span class="font-body-sm text-body-sm text-secondary">—</span>
                    {:else if rev.estado === 'alcanza'}
                      <span class="font-body-sm text-body-sm text-primary font-semibold">{rev.texto}</span>
                      <span class="font-body-sm text-body-sm text-secondary">
                        en {nombreOrigen}: {cantidad(disp?.existencia, disp?.clase)} {unidadDe(disp?.existencia, disp?.unidad)}
                      </span>
                    {:else if rev.estado === 'falta'}
                      <span class="font-body-sm text-body-sm text-tertiary font-semibold">{rev.texto}</span>
                      {#if rev.puedeLlevar}
                        <button
                          type="button"
                          onclick={() => llevar(linea.n, rev.puedeLlevar)}
                          class="h-7 px-2.5 rounded bg-surface-container-lowest shadow-sm font-body-sm text-body-sm font-semibold text-tertiary"
                        >Llevar {cantidad(rev.puedeLlevar, disp?.clase)}</button>
                      {/if}
                    {:else}
                      <!-- no_queda / sin_registro: no se puede despachar de acá. -->
                      <span class="font-body-sm text-body-sm text-error font-semibold">{rev.texto}</span>
                      <a href="?ver=existencias" class="font-body-sm text-body-sm text-primary">¿Dónde hay?</a>
                    {/if}
                  </div>
                </td>

                <td class="py-3 px-space-md text-center">
                  <button
                    type="button"
                    onclick={() => quitar(linea.n)}
                    class="w-8 h-8 inline-flex items-center justify-center rounded text-secondary hover:text-error hover:bg-error-container/30 transition-colors"
                    title="Quitar la línea"
                  >
                    <span class="material-symbols-outlined text-[18px]">delete</span>
                  </button>
                </td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>

      <div class="p-space-md bg-surface-container-low/40 flex flex-wrap items-center justify-between gap-space-md">
        <button
          type="button"
          onclick={agregar}
          class="h-9 px-4 bg-surface-container-lowest hover:bg-surface-container text-on-surface font-body-sm text-body-sm font-medium rounded shadow-sm transition-colors flex items-center gap-1.5"
        >
          <span class="material-symbols-outlined text-[18px] text-primary">add_circle</span>
          <span>Agregar material</span>
        </button>
        <div class="flex items-center gap-space-sm text-secondary font-body-sm text-body-sm">
          <span class="material-symbols-outlined text-[16px]">qr_code_scanner</span>
          <span>El campo de serie acepta un lector de código de barras</span>
        </div>
      </div>
    </section>

    <!-- Acción principal -->
    <div class="flex flex-wrap items-center justify-between gap-space-md p-space-md bg-surface-container-lowest rounded-xl shadow-sm">
      <div class="flex items-center gap-space-sm flex-1 min-w-[260px]">
        {#if bloqueo}
          <span class="material-symbols-outlined text-[18px] text-tertiary">pending_actions</span>
          <span class="font-body-sm text-body-sm text-on-surface">
            {bloqueo} Si acaba de entrar material, recargá la página.
          </span>
        {:else}
          <span class="material-symbols-outlined text-[18px] text-primary">info</span>
          <span class="font-body-sm text-body-sm text-secondary">
            Nada sale de la bodega hasta despachar: el acta y los movimientos se escriben juntos.
          </span>
        {/if}
      </div>
      <!--
        GUARDAR NO ES DESPACHAR, y los dos botones tienen que verse distinto.
        El borrador es papel: nada sale de la bodega hasta el de la derecha.
      -->
      <button
        type="button"
        onclick={guardarBorrador}
        disabled={!hayAlgo()}
        class="h-10 px-space-lg bg-surface-container hover:bg-surface-container-high text-on-surface font-body-sm text-body-md rounded-lg shadow-sm transition-colors flex items-center gap-space-xs disabled:opacity-40 disabled:cursor-not-allowed"
      >
        <span class="material-symbols-outlined text-[20px]">save</span>
        <span>Guardar borrador</span>
      </button>
      <button
        type="submit"
        disabled={Boolean(bloqueo)}
        class="h-10 px-space-xl bg-primary-container hover:bg-primary text-on-primary font-headline-sm text-body-md font-medium rounded-lg shadow-sm transition-all flex items-center gap-space-xs disabled:opacity-40 disabled:cursor-not-allowed"
      >
        <span class="material-symbols-outlined text-[20px]">send_and_archive</span>
        <span>Despachar</span>
      </button>
    </div>
  </div>

  <!-- ============ COLUMNA DERECHA ============ -->
  <div class="lg:col-span-4 flex flex-col gap-space-lg">
    <!-- Perfil de custodia -->
    <div class="bg-surface-container-lowest p-space-lg rounded-xl shadow-sm flex flex-col gap-space-md">
      <div class="flex items-center justify-between pb-space-xs gap-space-sm">
        <span class="font-table-header text-table-header text-secondary uppercase tracking-wider">
          Qué tiene encima ahora
        </span>
      </div>

      <div class="flex items-center gap-space-md">
        <div class="w-12 h-12 rounded-full bg-primary flex items-center justify-center text-on-primary shrink-0 shadow-sm font-headline-sm text-headline-sm">
          {iniciales}
        </div>
        <div class="flex flex-col min-w-0">
          <span class="font-headline-sm text-body-md text-on-surface font-semibold truncate">
            {persona?.nombre ?? 'Sin técnico elegido'}
          </span>
          <!-- 02/12/2026: «Legajo — · vehículo —» y «Último arqueo —» se fueron:
               el sistema no los guarda y nunca tuvieron dato. Lo que sí sabe
               es lo que tiene encima, y eso va abajo. -->
          <span class="font-body-sm text-body-sm text-secondary">
            {#if custodia}
              {enPosesion.serializados.length} {enPosesion.serializados.length === 1 ? 'equipo' : 'equipos'} con serie ·
              {loQueTiene.length} {loQueTiene.length === 1 ? 'material' : 'materiales'}
            {:else}
              Sin material encima
            {/if}
          </span>
        </div>
      </div>

      {#if loQueTiene.length}
        <ul class="flex flex-col">
          {#each loQueTiene.slice(0, 6) as m (m.material_id)}
            <li class="flex items-center justify-between gap-space-sm py-1.5 border-t border-surface-container first:border-t-0">
              <span class="font-body-sm text-body-sm text-on-surface truncate">{m.nombre}</span>
              <span class="font-body-sm text-body-sm tabular-nums whitespace-nowrap {Number(m.existencia) < 0 ? 'text-error font-bold' : 'text-on-surface font-semibold'}">
                {cantidad(m.existencia, m.clase)} <span class="font-normal text-secondary">{unidadDe(m.existencia, m.unidad)}</span>
              </span>
            </li>
          {/each}
        </ul>
        {#if loQueTiene.length > 6}
          <span class="font-body-sm text-body-sm text-secondary">y {loQueTiene.length - 6} más</span>
        {/if}
      {/if}

      {#if yaLleva.length}
        <!-- Lo que ya tiene de lo que se le está por dar: quizás no hace falta. -->
        <div class="bg-tertiary-container/20 p-space-sm rounded flex items-start gap-1.5">
          <span class="material-symbols-outlined text-tertiary text-[16px] shrink-0">info</span>
          <span class="font-body-sm text-body-sm text-on-surface leading-tight">
            Ya lleva
            {#each yaLleva as m, i (m.material_id)}{i ? ', ' : ''}<b>{cantidad(m.existencia, m.clase)} {unidadDe(m.existencia, m.unidad)} de {m.nombre}</b>{/each}:
            quizás no hace falta darle tanto.
          </span>
        </div>
      {/if}

      {#if custodia && custodia.materiales.some((/** @type {any} */ m) => Number(m.existencia) < 0)}
        <div class="bg-error-container/30 p-space-sm rounded flex items-start gap-1.5">
          <span class="material-symbols-outlined text-error text-[16px] shrink-0">warning</span>
          <span class="font-body-sm text-body-sm text-on-surface leading-tight">
            Esta custodia tiene material en negativo: consumió más de lo que se le
            despachó. Conviene resolverlo antes de entregarle más.
          </span>
        </div>
      {:else if custodia === null}
        <p class="font-body-sm text-body-sm text-secondary">
          Todavía no tiene custodia abierta: se crea sola con el primer despacho.
        </p>
      {/if}
    </div>

    <!-- Existencias de la bodega de origen: real, del mismo load -->
    <div class="bg-surface-container-lowest p-space-lg rounded-xl shadow-sm flex flex-col gap-space-md">
      <h3 class="font-table-header text-table-header text-secondary uppercase tracking-wider">
        Existencias en {nombreOrigen || 'la bodega'}
      </h3>
      <div class="flex flex-col gap-space-sm">
        {#if !bloqueOrigen || bloqueOrigen.materiales.length === 0}
          <p class="font-body-sm text-body-sm text-secondary">
            Esta bodega todavía no tuvo movimientos.
          </p>
        {:else}
          {#each bloqueOrigen.materiales.slice(0, 6) as m (m.material_id)}
            <div class="flex items-center justify-between gap-space-sm p-space-sm rounded bg-surface-container-low">
              <div class="flex items-center gap-space-xs min-w-0">
                <span class="material-symbols-outlined text-[18px] text-primary shrink-0">
                  {ICONO_CLASE[m.clase] ?? 'inventory_2'}
                </span>
                <span class="font-body-sm text-body-sm text-on-surface truncate">{m.nombre}</span>
              </div>
              <span
                class="font-label-numeric text-body-sm font-semibold tabular-nums shrink-0 {Number(m.existencia) < 0
                  ? 'text-error'
                  : 'text-on-surface'}"
              >
                {cantidad(m.existencia, m.clase)} {m.unidad}
              </span>
            </div>
          {/each}
          {#if bloqueOrigen.materiales.length > 6}
            <a href="?ver=existencias" class="font-body-sm text-body-sm text-primary hover:underline">
              Ver las {bloqueOrigen.materiales.length} filas en Existencias
            </a>
          {/if}
        {/if}
      </div>
    </div>

    <!-- La regla, con el texto del sistema y no el de la maqueta -->
    <div class="bg-surface-container-low/60 p-space-md rounded-xl flex items-start gap-space-sm">
      <span class="material-symbols-outlined text-secondary text-[20px] mt-0.5">policy</span>
      <div class="flex flex-col">
        <span class="font-headline-sm text-body-sm font-semibold text-on-surface">
          Qué pasa al despachar
        </span>
        <p class="font-body-sm text-body-sm text-secondary mt-0.5 leading-relaxed">
          El material pasa a la custodia del técnico y deja de estar en la bodega. Nada se
          borra después: corregir un despacho es registrar su devolución, que es otro
          hecho con su propia acta.
        </p>
      </div>
    </div>
  </div>
</form>

<!--
  Las plantillas van DESPUÉS del formulario y no adentro: un `<form>` dentro de
  otro no es HTML válido, y este panel tiene los suyos para guardar y dar de baja.
-->
<PlantillasDeKit {plantillas} {materiales} />
