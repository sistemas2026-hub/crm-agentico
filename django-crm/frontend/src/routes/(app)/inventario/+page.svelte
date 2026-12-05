<script>
  /**
   * El inventario: qué hay, dónde, y por dónde pasó cada aparato.
   *
   * DE DÓNDE SALE ESTE DISEÑO
   * -------------------------
   * Del proyecto "Modulo Inventario Dexter" de Google Stitch: diez pantallas, una
   * por pestaña, portadas una a una. El sistema visual vive en `inventario.css`
   * --tokens Material 3, generados desde el config de Stitch-- y las clases
   * conservan el nombre que les puso Stitch para que el marcado no pase por un
   * renombrado donde se pierde fidelidad.
   *
   * LO QUE EL DISEÑO PIDE Y EL SISTEMA TODAVÍA NO TIENE
   * ---------------------------------------------------
   * Stitch agregó indicadores que no existen en el backend: "equipos en
   * tránsito", la última sincronización del teléfono, un historial de entregas.
   * Quedan PUESTOS, con `—` en lugar del número, porque el dato llega después y
   * el hueco tiene que verse. Lo que no se hace nunca es inventar la cifra: un
   * número falso en una pantalla de inventario manda a un técnico a la calle sin
   * material. Cada uno está marcado con `data-sin-dato` para poder encontrarlos.
   *
   * LO QUE SÍ ES REAL SE CALCULA, NO SE SUPONE
   * ------------------------------------------
   * Las tres primeras métricas, el aviso de descuadre y todas las tablas salen de
   * `+page.server.js`. El botón "Ajustar saldo" del diseño resultó ser una
   * función que ya existe --el conteo físico de esa ubicación-- así que lleva ahí.
   */
  import { enhance } from '$app/forms';
  import './inventario.css';

  import Existencias from '$lib/v2/inventario/Existencias.svelte';
  import RegistrarEntrada from '$lib/v2/inventario/RegistrarEntrada.svelte';
  import Despachar from '$lib/v2/inventario/Despachar.svelte';
  import RecibirDevolucion from '$lib/v2/inventario/RecibirDevolucion.svelte';
  import Trasladar from '$lib/v2/inventario/Trasladar.svelte';
  import Reservas from '$lib/v2/inventario/Reservas.svelte';
  import ConteoFisico from '$lib/v2/inventario/ConteoFisico.svelte';
  import ComprasYValor from '$lib/v2/inventario/ComprasYValor.svelte';
  import Reportes from '$lib/v2/inventario/Reportes.svelte';
  import BuscarAparato from '$lib/v2/inventario/BuscarAparato.svelte';
  import Materiales from '$lib/v2/inventario/Materiales.svelte';
  import Ubicaciones from '$lib/v2/inventario/Ubicaciones.svelte';

  /** @type {{ data: any, form: any }} */
  let { data, form } = $props();

  let existencias = $derived(data.existencias ?? []);
  let materiales = $derived(data.materiales ?? []);
  let ubicaciones = $derived(data.ubicaciones ?? []);
  let personas = $derived(data.personas ?? []);
  let metricas = $derived(data.metricas ?? {});

  /** Las bodegas y vehículos: de acá sale y acá vuelve el material. */
  let internas = $derived(
    ubicaciones.filter((u) => u.tipo === 'bodega' || u.tipo === 'vehiculo')
  );

  /**
   * La pestaña viene de la URL y no de un `$state`.
   *
   * Las secciones de Fase 2 y 3 se cargan en el servidor según `?ver=`, así que
   * una pestaña local mostraría la sección vacía: el load no se vuelve a correr
   * al cambiar una variable. Y de paso una pestaña abierta se puede compartir por
   * link, que es lo que alguien hace cuando quiere mostrarle un descuadre a otra
   * persona.
   */
  let pestana = $derived(data.ver ?? 'existencias');
  let ubicacionElegida = $derived(data.ubicacionElegida ?? '');

  /**
   * Las doce pestañas, AGRUPADAS POR LO QUE LA PERSONA VIENE A HACER (03/12).
   *
   * Sueltas, doce pestañas no entraban en una fila y envolvían a dos: la
   * segunda fila no se leía como pestañas y nada decía que «Trasladar» y
   * «Despachar» son lo mismo (mover material) ni que «Materiales» es otra
   * cosa (el catálogo). Con cuatro grupos rotulados entran en una fila con
   * menos relleno y cada una se encuentra por su grupo.
   *
   * El catálogo va al final y empujado a la derecha: contesta «qué cosas
   * maneja la empresa y dónde pueden estar», se toca casi nunca y ponerlo
   * primero correría de lugar el trabajo de todos los días. Sin una bodega
   * cargada en Ubicaciones, «Registrar entrada» no tiene destino.
   */
  const GRUPOS = [
    {
      titulo: 'Consultar',
      pestanas: [
        { id: 'existencias', texto: 'Existencias' },
        { id: 'reservas', texto: 'Reservas' },
        { id: 'serie', texto: 'Buscar aparato' }
      ]
    },
    {
      titulo: 'Mover material',
      pestanas: [
        { id: 'entrada', texto: 'Entrada' },
        { id: 'despacho', texto: 'Despacho' },
        { id: 'devolucion', texto: 'Devolución' },
        { id: 'traslado', texto: 'Traslado' }
      ]
    },
    {
      titulo: 'Controlar',
      pestanas: [
        { id: 'conteo', texto: 'Conteo físico' },
        { id: 'compras', texto: 'Compras y valor' },
        { id: 'reportes', texto: 'Reportes' }
      ]
    },
    {
      titulo: 'Catálogo',
      aLaDerecha: true,
      pestanas: [
        { id: 'materiales', texto: 'Materiales' },
        { id: 'ubicaciones', texto: 'Ubicaciones' }
      ]
    }
  ];

  /**
   * Las pestañas que pintan el resultado con su propio aviso, más rico que el
   * genérico. En esas, el de arriba no se muestra: el mismo mensaje dos veces en
   * la misma pantalla se lee como dos problemas distintos.
   */
  const CON_AVISO_PROPIO = new Set([
    'materiales',
    'despacho',
    'devolucion',
    'traslado',
    'reservas',
    'conteo',
    'compras',
    'ubicaciones'
  ]);

  /** @param {string} ver */
  function enlace(ver) {
    const q = new URLSearchParams();
    q.set('ver', ver);
    if (ubicacionElegida) q.set('ubicacion', ubicacionElegida);
    return `?${q}`;
  }
</script>

<svelte:head>
  <title>Inventario</title>
  <!--
    Las tres familias del diseño. Material Symbols es la fuente de iconos: sin
    ella, cada `<span class="material-symbols-outlined">warehouse</span>` se
    dibuja como la palabra "warehouse". Mismo enlace que usa supervisor-noc, que
    es la otra pantalla portada de Stitch.
  -->
  <!-- Las fuentes se sirven desde la plataforma (static/fuentes/fuentes.css,
       cargado en app.html) desde el 12/11/2026: Google no se entera de
       cada pantalla que se abre. -->
</svelte:head>

<div class="inv">
  <!--
    v2-scroll NO ES DECORACIÓN: es el único contenedor que hace scroll.

    El shell de (app) es `height:100vh; overflow:hidden` y `.v2-main` también
    recorta (lib/v2/styles/v2.css). Sin esta envoltura la pantalla se ve entera
    solo si cabe: todo lo que pase del alto de la ventana queda cortado y no hay
    forma de llegar a lo de abajo. Ya pasó dos veces en este repo, las dos por
    una pantalla que traía su propio CSS.
  -->
  <div class="v2-scroll">
    <div class="w-full px-gutter pb-space-xl">
      <!-- ============ CABECERA ============ -->
      <div class="pt-margin pb-space-lg">
        <h1 class="font-headline-lg text-headline-lg text-on-surface">Inventario</h1>
        <p class="font-body-md text-body-md text-secondary mt-space-xs">
          Controlá qué hay en bodega, qué tiene cada técnico y por dónde pasó cada equipo.
        </p>
      </div>

      <!-- ============ PESTAÑAS ============ -->
      <!--
        Son enlaces y no botones: cada pestaña es una URL (`?ver=`), se puede
        compartir y el servidor carga solo lo de esa sección.
      -->
      <!--
        NADA DE SCROLL HORIZONTAL: el shell se lleva 222px y con `overflow-x`
        la última pestaña quedaba cortada con una barra gris dentro de la
        página. Los grupos envuelven enteros en pantallas angostas (cada uno
        con su rótulo), nunca una pestaña suelta en otra fila.

        La pestaña activa NO cambia de tipografía (antes pasaba a headline y
        las de al lado saltaban de lugar al cambiar): solo color y raya.
      -->
      <nav aria-label="Secciones de inventario" class="barra flex flex-wrap items-end border-b border-surface-container">
        {#each GRUPOS as g, i (g.titulo)}
          <div
            role="group"
            aria-labelledby="grupo-{i}"
            class="grupo flex flex-col {i > 0 ? 'con-raya' : ''} {g.aLaDerecha ? 'derecha' : ''}"
          >
            <span id="grupo-{i}" class="px-space-sm font-table-header text-table-header uppercase text-outline">{g.titulo}</span>
            <div class="flex flex-wrap">
              {#each g.pestanas as p (p.id)}
                <a
                  href={enlace(p.id)}
                  aria-current={p.id === pestana ? 'page' : undefined}
                  class="pestana h-10 px-space-sm inline-flex items-center whitespace-nowrap font-body-md text-body-md transition-colors border-b-2 -mb-px {p.id === pestana
                    ? 'text-primary border-primary'
                    : 'text-on-surface-variant hover:text-on-surface border-transparent'}"
                >{p.texto}</a>
              {/each}
            </div>
          </div>
        {/each}
      </nav>

      <div class="pt-margin flex flex-col w-full gap-space-lg">
        <!-- ============ AVISOS ============ -->
        {#if data.noSePudoLeer}
          <div class="bg-error-container/40 px-space-lg py-space-md rounded-xl flex items-start gap-space-md shadow-sm">
            <span class="material-symbols-outlined text-error text-[20px] shrink-0">report_problem</span>
            <p class="font-body-md text-body-md text-on-surface">
              <span class="font-semibold text-error">No se pudo leer el inventario.</span>
              Lo que sigue puede estar incompleto: no se muestran ceros porque no sabemos si
              son ceros. Reintentá, y si sigue así avisá a soporte.
            </p>
          </div>
        {/if}

        {#if data.errorExtra}
          <div class="bg-error-container/40 px-space-lg py-space-md rounded-xl flex items-start gap-space-md shadow-sm">
            <span class="material-symbols-outlined text-error text-[20px] shrink-0">report_problem</span>
            <p class="font-body-md text-body-md text-on-surface">
              <span class="font-semibold text-error">No se pudo leer esta sección.</span>
              Lo que sigue puede estar incompleto. No se muestran ceros porque no sabemos si
              son ceros.
            </p>
          </div>
        {/if}

        {#if form?.hecho && !CON_AVISO_PROPIO.has(pestana)}
          <div class="bg-primary-fixed/40 px-space-lg py-space-md rounded-xl flex items-start gap-space-md shadow-sm">
            <span class="material-symbols-outlined text-primary text-[20px] shrink-0">task_alt</span>
            <p class="font-body-md text-body-md text-on-surface">{form.hecho}</p>
          </div>
        {/if}

        {#if form?.error && !CON_AVISO_PROPIO.has(pestana)}
          <!--
            EL MENSAJE DEL BACKEND VIAJA ENTERO. Cuando un despacho choca, dice
            DÓNDE está el aparato: «la serie X figura en la Custodia de Juan»
            resuelve el caso en el acto, y un «no se pudo despachar» obliga a
            investigar de cero.
          -->
          <div class="bg-error-container/40 px-space-lg py-space-md rounded-xl flex items-start gap-space-md shadow-sm">
            <span class="material-symbols-outlined text-error text-[20px] shrink-0">error</span>
            <p class="font-body-md text-body-md text-on-surface">{form.error}</p>
          </div>
        {/if}

        {#if form?.incidencias?.length && !CON_AVISO_PROPIO.has(pestana)}
          <!--
            NI ÉXITO NI ERROR: algo que hay que MIRAR. La devolución entró y
            además falta material. En verde se leería «todo bien» y en rojo
            «falló la operación», y ninguna de las dos es cierta.
          -->
          <div class="bg-tertiary-container/20 px-space-lg py-space-md rounded-xl shadow-sm">
            <div class="flex items-start gap-space-md">
              <span class="material-symbols-outlined text-tertiary text-[20px] shrink-0">pending_actions</span>
              <div class="flex flex-col gap-space-xs">
                <p class="font-body-md text-body-md text-on-surface">
                  <span class="font-semibold text-tertiary">Quedó una diferencia abierta.</span>
                  La devolución se registró por lo que llegó, y lo que falta quedó como
                  incidencia — no se absorbió en un ajuste:
                </p>
                <ul class="flex flex-col gap-space-xs">
                  {#each form.incidencias as i (i.id)}
                    <li class="font-body-sm text-body-sm text-on-surface">
                      <span class="font-label-code text-label-code font-semibold">{i.material}</span>
                      · faltan {i.cantidad} · {i.motivo}
                    </li>
                  {/each}
                </ul>
              </div>
            </div>
          </div>
        {/if}

        <!-- ============ LA SECCIÓN DE LA PESTAÑA ============ -->
        {#if pestana === 'existencias'}
          <Existencias {existencias} {metricas} {enlace} />
        {:else if pestana === 'entrada'}
          <RegistrarEntrada {materiales} {internas} {existencias} {form} />
        {:else if pestana === 'despacho'}
          <Despachar
            {materiales}
            {personas}
            {internas}
            {existencias}
            {ubicaciones}
            plantillas={data.plantillas}
            {form}
          />
        {:else if pestana === 'devolucion'}
          <RecibirDevolucion {materiales} {personas} {internas} {existencias} {ubicaciones} {form} />
        {:else if pestana === 'traslado'}
          <Trasladar {materiales} {internas} {existencias} {form} />
        {:else if pestana === 'reservas'}
          <Reservas
            libre={data.libre}
            reservas={data.reservas}
            {materiales}
            {internas}
            {ubicacionElegida}
            {form}
          />
        {:else if pestana === 'conteo'}
          <ConteoFisico
            conteos={data.conteos}
            conteo={data.conteo}
            {existencias}
            {materiales}
            {internas}
            {ubicacionElegida}
            {form}
          />
        {:else if pestana === 'compras'}
          <ComprasYValor
            proveedores={data.proveedores}
            valorizacion={data.valorizacion}
            {materiales}
            {internas}
            {ubicacionElegida}
            {form}
          />
        {:else if pestana === 'reportes'}
          <Reportes reporte={data.reporte} {internas} />
        {:else if pestana === 'serie'}
          <BuscarAparato consulta={data.consulta} serieConsultada={data.serieConsultada} />
        {:else if pestana === 'materiales'}
          <Materiales catalogo={data.catalogo} {form} />
        {:else if pestana === 'ubicaciones'}
          <Ubicaciones ubicaciones={data.ubicaciones} {existencias} {form} />
        {/if}
      </div>
    </div>
  </div>
</div>
