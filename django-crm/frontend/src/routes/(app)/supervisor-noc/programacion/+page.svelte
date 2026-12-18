<script>
  /**
   * Programación — lo que quedó publicado un día (28/10/2026).
   *
   * El mismo dibujo que «Simular el día» en Despacho, a propósito: el simulacro
   * dice lo que el Supervisor HARÍA; esto, lo que QUEDÓ. Por cuadrilla, cada
   * orden con quién la asignó y a qué hora, y si al técnico le llegó el aviso.
   *
   * REDISEÑO DEL 21/11/2026 (maqueta aprobada):
   *   - El día, Planes semanales y el «en vivo» van en el encabezado: estaban
   *     casi al fondo, debajo del mapa, las alertas y la configuración.
   *   - Cuatro pestañas: Hoy, Cerradas, Por revisar y Configuración.
   *   - La configuración de la empresa (contrato, marca de agua, recordatorios
   *     del Supervisor, kit y bodega) sale del día a su pestaña, y se ve
   *     siempre: la marca de agua y los recordatorios desaparecían los días
   *     sin cuadrillas.
   *   - Los resultados de guardar salen en un aviso a la vista.
   */
  import { enhance } from '$app/forms';

  //  GUARDAR NO VACÍA EL FORMULARIO (26/11/2026). `use:enhance` sin opciones
  //  reinicia el formulario después de un guardado bueno, y en una pestaña que
  //  se dibuja en el navegador eso deja las casillas en blanco: los datos
  //  siguen guardados, pero el siguiente «Guardar» manda el blanco. Así se
  //  borró la configuración del contrato ese día. Estos formularios muestran
  //  lo guardado: después de guardar, se quedan como están.
  /** @type {import('@sveltejs/kit').SubmitFunction} */
  const sinVaciar = () => async ({ update }) => {
    await update({ reset: false });
  };
  import { goto } from '$app/navigation';
  import EsperanCuadrilla from '$lib/supervisor/EsperanCuadrilla.svelte';
  import FaltantesDelDia from '$lib/supervisor/FaltantesDelDia.svelte';
  import OrdenCerrada from '$lib/supervisor/OrdenCerrada.svelte';
  import MaterialDeLaCuadrilla from '$lib/supervisor/MaterialDeLaCuadrilla.svelte';
  import NovedadesDeLaCuadrilla from '$lib/supervisor/NovedadesDeLaCuadrilla.svelte';
  import SeguimientoDeCuadrillas from '$lib/supervisor/SeguimientoDeCuadrillas.svelte';
  import OrdenesDeLaCuadrilla from '$lib/supervisor/OrdenesDeLaCuadrilla.svelte';
  import { FILTROS, cuentasDeLosFiltros } from '$lib/supervisor/filas-de-ordenes.js';
  import PorRevisar from '$lib/supervisor/PorRevisar.svelte';
  import MapaDeCuadrillas from '$lib/supervisor/MapaDeCuadrillas.svelte';
  import FranjaDeIndicadores from '$lib/supervisor/FranjaDeIndicadores.svelte';
  import AlertasDelDia from '$lib/supervisor/AlertasDelDia.svelte';
  import ResumenDelDia from '$lib/supervisor/ResumenDelDia.svelte';
  import TablaDeAnchoDeBanda from '$lib/supervisor/TablaDeAnchoDeBanda.svelte';
  import TablaDeTecnicos from '$lib/supervisor/TablaDeTecnicos.svelte';
  import {
    aQuienSeLePuedeMover,
    cupoDeLaCuadrilla,
    pastillasDePersona,
    quienLaAsigno,
    resumenDeLoSinBajar,
    seDibujaElMapa,
    textoDeLaSiguiente
  } from '$lib/supervisor/dia-publicado.js';
  import {
    equipoQueFalta,
    equiposDeTodas,
    opcionDelSupervisor,
    tituloDelMaterial
  } from '$lib/supervisor/material-del-dia.js';
  import '../supervisor-noc.css';
  import { page } from '$app/state';
  import { replaceState } from '$app/navigation';
  import { untrack } from 'svelte';
  import { avisar } from '$lib/supervisor/ui/avisos.svelte.js';
  import { diaVisto, recordarDia } from '$lib/supervisor/dia-visto.js';

  /** @type {{ data: any, form: any }} */
  let { data, form } = $props();

  /** La sección de la vista «hoy»: el día, lo que falta revisar o la configuración. */
  let seccion = $state(untrack(() => page.url.searchParams.get('pestana') ?? 'hoy'));
  /** @param {MouseEvent} e @param {string} s */
  function irA(e, s) {
    if (data.vista !== 'hoy') return; // desde Cerradas, el enlace carga la vista de hoy
    e.preventDefault();
    seccion = s;
    const u = new URL(page.url);
    if (s === 'hoy') u.searchParams.delete('pestana');
    else u.searchParams.set('pestana', s);
    replaceState(u, page.state);
  }

  //  El resultado de cada formulario de la página, en un aviso a la vista.
  //  Los de las tarjetas de orden también se siguen viendo en la tarjeta.
  $effect(() => {
    const f = form;
    if (!f) return;
    untrack(() => {
      if (f.error) avisar(f.error, { tono: 'error' });
      else if (f.hecho) avisar(f.hecho);
    });
  });

  //  PROGRAMACIÓN VIVA (30/10/2026). El usuario: «estas tarjetas tienen que
  //  estar vivas: si manda un reporte desde la app, que no se tenga que
  //  recargar ni presionar un botón; solo y sin que se vea». Cada 15 s, con
  //  la pestaña a la vista (y al volver a ella), se pide lo publicado del día
  //  y se cambia en su lugar: las tarjetas se conservan por su id, así que un
  //  log abierto sigue abierto. Sin respuesta, queda lo último que se vio.
  let vivo = $state(/** @type {any} */ (null));
  let vivoDe = $state('');
  //  EL FILTRO DE LAS ÓRDENES (24/11/2026). Ver filas-de-ordenes.js.
  let filtroOrdenes = $state('todas');
  //  Los rangos de IP que se están escribiendo, por zona (25/11/2026). Sirve
  //  para que «Usar los sugeridos» llene la casilla sin guardar nada.
  /** @type {Record<string, string>} */
  let rangosEscritos = $state({});
  let leyendoOcupacion = $state(false);
  let buscarOrden = $state('');
  //  Cuando la pantalla verifico las ubicaciones por ultima vez, con exito.
  //  Lo lee el mapa para decirlo abajo. Ver el comentario en 'refrescar'.
  let verificadoEn = $state(/** @type {number | null} */ (null));

  //  LO DEL DÍA LLEGA DESPUÉS, Y MIENTRAS TANTO SE VE LO ÚLTIMO (01/12/2026).
  //  `data.loDelDia` es una promesa: lo publicado y el material del día. Al
  //  entrar se muestra al instante lo último que se vio de ese día —con la
  //  hora en que se leyó— y cuando llega lo fresco lo reemplaza. Ver
  //  `$lib/supervisor/dia-visto.js`.
  /** @type {import('$lib/supervisor/dia-visto.js').LoDelDia | null} */
  let recibido = $state(null);
  //  Hay una lectura en camino: la pantalla lo dice junto a «En vivo».
  let actualizando = $state(false);
  const publicado = $derived(vivo && vivoDe === data.dia ? vivo : (recibido?.publicado ?? null));
  const cuentas = $derived(publicado?.cuentas ?? {});

  //  Un load nuevo (otro día, o después de aprobar o devolver) trae lo más
  //  fresco: lo vivo de antes ya no manda.
  $effect(() => {
    const enCamino = data.loDelDia;
    const dia = data.dia;
    let vigente = true;
    untrack(() => {
      const previo = enCamino ? diaVisto(dia) : null;
      recibido = previo;
      vivo = null;
      //  La hora que se dice es la de la lectura que se está mostrando, no
      //  la de ahora: lo de antes es de antes.
      verificadoEn = previo ? previo.cuando : null;
      actualizando = Boolean(enCamino);
    });
    enCamino?.then((/** @type {any} */ d) => {
      if (!vigente) return;
      recibido = d;
      vivo = null;
      actualizando = false;
      //  El load también verificó (24/11/2026): trajo las posiciones recién
      //  leídas. Sin esto el mapa decía «Verificando ubicaciones…» los
      //  primeros 15 s, con las ubicaciones ya en pantalla.
      if (d?.publicado) {
        verificadoEn = Date.now();
        recordarDia(dia, d);
      }
    });
    return () => {
      vigente = false;
    };
  });

  //  LAS REGIONES DE LOS BARRIOS Y LOS PUNTOS DE LOS TICKETS (12/12/2026),
  //  para el mapa de las cuadrillas. Llegan después; mientras tanto el mapa
  //  se ve sin ellas.
  let delMapa = $state(/** @type {{ puntos: any[], barrios: any[] }} */ ({ puntos: [], barrios: [] }));
  $effect(() => {
    const enCamino = data.barriosDelMapa;
    let vigente = true;
    Promise.resolve(enCamino).then((/** @type {any} */ m) => {
      if (vigente && m) delMapa = { puntos: m.puntos ?? [], barrios: m.barrios ?? [] };
    });
    return () => {
      vigente = false;
    };
  });

  $effect(() => {
    if (!data.puedeVer || data.vista !== 'hoy') return;
    const dia = data.dia;
    let parado = false;
    //  UNO A LA VEZ (01/12/2026): si la lectura tarda más que el intervalo,
    //  no se apila otra encima. Antes cada 15 s salía una nueva aunque la
    //  anterior no hubiera vuelto, y las que esperaban frenaban a las demás.
    let enCamino = false;
    async function refrescar() {
      if (document.visibilityState !== 'visible' || enCamino) return;
      enCamino = true;
      try {
        const r = await fetch(`/supervisor-noc/programacion/vivo?dia=${encodeURIComponent(dia)}`);
        if (!r.ok) return;
        const d = await r.json();
        if (!parado && d?.publicado) {
          vivo = d.publicado;
          vivoDe = dia;
          //  Lo vivo también es lo último que se vio: si se cambia de pestaña
          //  y se vuelve, se muestra esto y no lo del load de hace rato.
          if (recibido?.publicado) recordarDia(dia, { ...recibido, publicado: d.publicado });
          //  CUANDO SE VERIFICO DE VERDAD (05/11/2026). Se anota aca --con la
          //  respuesta ya en la mano-- y no al disparar la consulta: un
          //  `fetch` que falla o devuelve 500 no verifico nada, y marcarlo
          //  como verificado haria que una pantalla ciega se vea al dia.
          verificadoEn = Date.now();
        }
      } catch {
        //  Sin red: queda lo último que se vio.
      } finally {
        enCamino = false;
      }
    }
    //  CADA 15 s, y solo con la pestana visible (ver la guarda de arriba).
    //  La app del tecnico manda su posicion cada 90 s: preguntar mas seguido
    //  que eso no trae un dato nuevo, solo trafico.
    const intervalo = setInterval(refrescar, 15000);
    document.addEventListener('visibilitychange', refrescar);
    window.addEventListener('focus', refrescar);
    return () => {
      parado = true;
      clearInterval(intervalo);
      document.removeEventListener('visibilitychange', refrescar);
      window.removeEventListener('focus', refrescar);
    };
  });

  const enlaceDe = (/** @type {string} */ vista, /** @type {string} */ rango = 'hoy') =>
    vista === 'cerradas'
      ? `/supervisor-noc/programacion?dia=${data.dia}&vista=cerradas&rango=${rango}`
      : `/supervisor-noc/programacion?dia=${data.dia}`;
  const RANGOS = [
    { clave: 'hoy', nombre: 'Hoy' },
    { clave: 'ayer', nombre: 'Ayer' },
    { clave: '7d', nombre: 'Últimos 7 días' }
  ];

  //  EL MATERIAL DEL DÍA (28/10/2026): la propuesta, por jornada, para
  //  dibujarla dentro de la tarjeta de cada cuadrilla.
  const material = $derived(recibido?.material ?? null);
  const materialPor = $derived(
    new Map((material?.cuadrillas ?? []).map((/** @type {any} */ m) => [m.jornada, m]))
  );
  const faltantes = $derived(
    (material?.bodegas ?? []).filter((/** @type {any} */ b) => Number(b.falta) > 0)
  );
  //  LO QUE LE FALTA A TODAS (07/11/2026): no se repite en cada tarjeta, se
  //  dice una vez arriba. Ver `pastillaDeAvisos`.
  const comunes = $derived(equiposDeTodas(material?.cuadrillas ?? []));
  const conf = $derived(data.configuracion);
  //  A QUIÉN SE LE PUEDE PASAR UNA ORDEN  --  14/11/2026
  //
  //  Todas las personas que salen ESE día, de cualquier cuadrilla: mover
  //  dentro de la misma rara vez resuelve algo, y mover a alguien que no
  //  sale deja la orden en «con alguien que este día no sale», que es el
  //  problema que esto viene a evitar, no a crear.
  //
  //  SE DEDUPLICA POR `profile`: una persona en dos cuadrillas saldría dos
  //  veces en el selector y las dos opciones harían lo mismo.
  //
  //  NO SE SACA A QUIEN YA LA TIENE, a propósito: la fila trae nombres, no
  //  ids, y filtrar por nombre es comparar dos cadenas que nadie garantiza
  //  iguales. Si se elige a esa persona, `asignar()` lo ve y devuelve sin
  //  tocar nada (campo/services/despacho.py) — ni evento ni aviso.
  const aQuienMover = $derived(aQuienSeLePuedeMover(publicado?.cuadrillas));
  //  LOS KITS INCOMPLETOS (31/10/2026): si el material no se pudo leer es
  //  `null`, y la franja NO muestra la ficha. Un 0 ahi diria «estan todos
  //  completos», que es justo lo que no se sabe.
  const kitsIncompletos = $derived(
    recibido?.errorMaterial || !material ? null : (material?.cuentas?.con_faltantes ?? 0)
  );

  /** @param {Event} e */
  function cambiarDia(e) {
    const v = /** @type {HTMLInputElement} */ (e.currentTarget).value;
    if (/^\d{4}-\d{2}-\d{2}$/.test(v)) goto(`/supervisor-noc/programacion?dia=${v}`, { keepFocus: true });
  }
</script>

<svelte:head>
  <title>Programación · Supervisor NOC</title>
</svelte:head>

<div class="snoc">
  <div class="v2-scroll">
    <div class="snoc-lienzo">
      <header class="snoc-encabezado">
        <div class="snoc-encabezado-texto">
          <h1 class="snoc-h1">Programación</h1>
          <p class="snoc-bajada">
            Lo que quedó publicado para el día: a quién le tocó cada orden, quién se la asignó —el
            Supervisor o una persona— y si al técnico le llegó el aviso.
          </p>
        </div>
        {#if data.puedeVer}
          <div class="snoc-encabezado-acciones">
            <label class="snoc-fila snoc-body-sm">
              <span class="snoc-secundario">Día</span>
              <input class="snoc-campo" type="date" value={data.dia} onchange={cambiarDia} />
            </label>
            <a class="snoc-btn" href="/supervisor-noc/planes-semanales">Planes semanales</a>
            {#if data.vista === 'hoy' && verificadoEn}
              <span class="snoc-insignia snoc-insignia-ok" title="Se actualiza sola cada 15 s">
                En vivo · {new Date(verificadoEn).toLocaleTimeString('es-CO', { hour: '2-digit', minute: '2-digit', second: '2-digit' })}
              </span>
            {/if}
            {#if data.vista === 'hoy' && actualizando && publicado}
              <span class="snoc-body-sm snoc-secundario" aria-live="polite">Actualizando…</span>
            {/if}
          </div>
        {/if}
      </header>

      {#if data.puedeVer}
        <nav class="pg-pestanas" aria-label="Vista">
          <a href={enlaceDe('hoy')} class:pg-activa={data.vista === 'hoy' && seccion === 'hoy'}
             aria-current={data.vista === 'hoy' && seccion === 'hoy' ? 'page' : undefined}
             onclick={(e) => irA(e, 'hoy')}>Hoy</a>
          <a href={enlaceDe('cerradas')} class:pg-activa={data.vista === 'cerradas'}
             aria-current={data.vista === 'cerradas' ? 'page' : undefined}>Cerradas</a>
          <a href="{enlaceDe('hoy')}&pestana=revisar" class:pg-activa={data.vista === 'hoy' && seccion === 'revisar'}
             aria-current={data.vista === 'hoy' && seccion === 'revisar' ? 'page' : undefined}
             onclick={(e) => irA(e, 'revisar')}>
            Por revisar {#if (publicado?.por_revisar ?? []).length}<span class="snoc-cuenta">{publicado.por_revisar.length}</span>{/if}
          </a>
          <a href="{enlaceDe('hoy')}&pestana=config" class:pg-activa={data.vista === 'hoy' && seccion === 'config'}
             aria-current={data.vista === 'hoy' && seccion === 'config' ? 'page' : undefined}
             onclick={(e) => irA(e, 'config')}>Configuración</a>
        </nav>
      {/if}

      {#if !data.puedeVer}
        <section class="snoc-panel">
          <p class="snoc-body">Esta pantalla es para quien gestiona el trabajo de campo.</p>
        </section>
      {:else if data.vista === 'cerradas'}
        <!-- ============ LAS CERRADAS (30/10/2026) ============ -->
        <section class="snoc-panel" style="gap:var(--snoc-sm);">
          <div class="snoc-fila-sep" style="flex-wrap:wrap; gap:var(--snoc-sm);">
            <div class="snoc-fila" role="group" aria-label="Rango" style="gap:var(--snoc-xs); flex-wrap:wrap;">
              {#each RANGOS as r (r.clave)}
                <a class="snoc-pildora" class:snoc-pildora-activa={data.rango === r.clave}
                   aria-current={data.rango === r.clave ? 'page' : undefined} href={enlaceDe('cerradas', r.clave)}>{r.nombre}</a>
              {/each}
            </div>
            {#if data.cerradas}
              <p class="snoc-body-sm">
                {data.cerradas.cuentas.cerradas} {data.cerradas.cuentas.cerradas === 1 ? 'cerrada' : 'cerradas'}
                · {data.cerradas.cuentas.por_una_persona} por una persona
                · {data.cerradas.cuentas.por_el_supervisor} por el Supervisor
                {#if data.cerradas.cuentas.ticket_sin_cerrar}
                  · <span class="snoc-error-txt">{data.cerradas.cuentas.ticket_sin_cerrar} con el ticket del ISP sin cerrar</span>
                {/if}
              </p>
            {/if}
          </div>
          {#if data.errorCerradas}
            <p class="snoc-aviso snoc-error-txt">No se pudieron leer las cerradas. No es que no haya: no se sabe.</p>
          {:else if data.cerradas && !data.cerradas.ordenes.length}
            <p class="snoc-body-sm snoc-secundario">No se cerró ninguna orden en estos días.</p>
          {:else if data.cerradas}
            <div style="display:grid; grid-template-columns:repeat(auto-fill, minmax(min(100%, 380px), 1fr)); gap:var(--snoc-sm); align-items:start;">
              {#each data.cerradas.ordenes as o (o.id)}
                <OrdenCerrada orden={o} />
              {/each}
            </div>
          {/if}
        </section>
      {:else}
        {#if seccion === 'revisar'}
        <!-- POR REVISAR (31/10/2026): lo terminado de días anteriores que nadie
             cerró. Antes no salía en ningún lado (la OT #4 en producción). -->
        <PorRevisar ordenes={publicado?.por_revisar ?? []} dia={data.dia} />
          {#if !(publicado?.por_revisar ?? []).length}
            <p class="snoc-recuadro">Nada por revisar de días anteriores: todo lo terminado está cerrado.</p>
          {/if}
        {:else if seccion === 'config'}
          <div class="pg-config">
        <!-- EL CONTRATO DE INSTALACIÓN (13/11/2026). Fuera del bloque que pide
             cuadrillas publicadas a propósito: es de la empresa, no del día, y
             una opción que desaparece los días sin reparto no se encuentra. -->
        {#if data.contrato}
          <section class="snoc-panel" style="gap:var(--snoc-sm);">
                          <h2 class="snoc-h2">El contrato de instalación</h2>
              <!-- autocomplete="off" (27/11/2026): al recargar, el navegador volvía a poner
                   en las listas lo que tenían antes, y se guardó un perfil que nadie
                   eligió (ELITE con PLAN_300MB en vez del sugerido PLAN_1000MB). -->
              <form method="POST" action="?/contrato" use:enhance={sinVaciar} autocomplete="off" class="snoc-pila-xs" style="padding-top:var(--snoc-xs);">
                <p class="snoc-body-sm" style="margin:0;">
                  El técnico crea el contrato del cliente desde la app: los datos salen de la solicitud,
                  él elige el servidor y el cliente firma. Aquí se decide entre qué servidores elige y qué dice el contrato.
                </p>
                <span class="snoc-label">Servidores</span>
                <span class="snoc-body-sm">El número es el de la <b>zona</b> en WispHub (no el del router: tienen números distintos aunque se llamen igual).</span>
                {#each Array(6) as _, i}
                  <div class="snoc-fila" style="gap:var(--snoc-xs); flex-wrap:wrap;">
                    <input class="snoc-campo" style="width:7rem;" inputmode="numeric" name={`servidor_id_${i}`}
                           placeholder="N.º de zona" aria-label={`Número de zona del servidor ${i + 1}`}
                           value={data.contrato.servidores?.[i]?.id_zona ?? ''} />
                    <input class="snoc-campo" style="flex:1; min-width:12rem;" name={`servidor_nombre_${i}`}
                           placeholder="Nombre que ve el técnico" aria-label={`Nombre del servidor ${i + 1}`}
                           maxlength="80" value={data.contrato.servidores?.[i]?.nombre ?? ''} />
                    <input class="snoc-campo" style="width:6rem;" inputmode="numeric" name={`servidor_vlan_${i}`}
                           placeholder="VLAN" aria-label={`VLAN del servidor ${i + 1} en SmartOLT`}
                           value={data.contrato.servidores?.[i]?.vlan ?? ''} />
                  </div>
                {/each}
                <span class="snoc-body-sm snoc-secundario">La VLAN es la de SmartOLT con la que queda la ONU de los clientes de ese servidor (por ejemplo 300 para el servidor 1).</span>
                <!-- EL ANCHO DE BANDA DE CADA PLAN (27/11/2026). El usuario: «en SmartOLT
                     también hay que ponerle el ancho de banda de descarga y carga». Sin
                     la lista del proveedor la tabla NO se muestra (y entonces el guardado
                     no la toca): una tabla vacía en pantalla borraría la guardada. -->
                <span class="snoc-label">Ancho de banda de cada plan en SmartOLT</span>
                <!-- LLEGA DESPUÉS (01/12/2026): la pantalla ya no espera a SmartOLT
                     para pintarse. Mientras tanto la tabla no está en el formulario,
                     así que guardar no la toca, igual que cuando no se pudo leer. -->
                {#await data.perfiles}
                  <span class="snoc-body-sm snoc-secundario">Leyendo los perfiles de SmartOLT…</span>
                {:then perfiles}
                {#if perfiles?.disponible && !perfiles?.error}
                  <input type="hidden" name="perfiles_en_el_formulario" value="1" />
                  <span class="snoc-body-sm">
                    Al activar la ONU se le pone el perfil de bajada y el de subida del plan del contrato.
                    Lo «sugerido» es el perfil más chico que alcanza la velocidad del plan en WispHub.
                  </span>
                  <TablaDeAnchoDeBanda {perfiles} />
                  <span class="snoc-body-sm snoc-secundario">
                    Con la tabla guardada, un plan sin perfil no se activa: quedaría con el perfil por defecto.
                    Sin ninguna fila, la ONU se activa sin perfil, como hasta ahora.
                  </span>
                  <!-- UN GUARDAR AQUÍ MISMO (27/11/2026). El del final queda debajo de las
                       condiciones y entre medio hay otros «Guardar» de otras secciones: un
                       cambio en la tabla se perdió por tocar el que no era. Es el mismo
                       formulario: guarda todo el contrato, igual que el de abajo. -->
                  <div class="snoc-fila" style="gap:var(--snoc-sm); align-items:center; flex-wrap:wrap;">
                    <button class="snoc-btn" type="submit">Guardar</button>
                    {#if form?.de === 'contrato'}<span class="snoc-body-sm" class:snoc-error-txt={!!form?.error}>{form?.hecho ?? form?.error}</span>{/if}
                  </div>
                {:else if perfiles?.disponible === false}
                  <span class="snoc-body-sm snoc-secundario">
                    Tu empresa todavía no tiene conectada la lista de perfiles de velocidad de SmartOLT.
                  </span>
                {:else}
                  <span class="snoc-body-sm snoc-error-txt">
                    No se pudieron leer los perfiles de SmartOLT. La tabla no se muestra y lo guardado no cambia al guardar.
                  </span>
                {/if}
                {/await}
                <!-- EL TÉCNICO EN LA FICHA DE WISPHUB (28/11/2026). El usuario: «esta parte
                     que registre el técnico, ¿se puede poner?». La oficina elige una vez qué
                     usuario de WispHub es cada técnico. Igual que la tabla de arriba: sin la
                     lista del proveedor no se muestra, y entonces el guardado no la toca. -->
                <span class="snoc-label">El técnico en la ficha de WispHub</span>
                <!-- LLEGA DESPUÉS, como la de arriba (CLAUDE.md §3.4): la pantalla no espera
                     al proveedor para pintarse, y mientras tanto la tabla no está en el
                     formulario, así que guardar no la toca. -->
                {#await data.tecnicos}
                  <span class="snoc-body-sm snoc-secundario">Leyendo los usuarios de WispHub…</span>
                {:then tecnicos}
                {#if tecnicos?.disponible && !tecnicos?.error}
                  <input type="hidden" name="tecnicos_en_el_formulario" value="1" />
                  <span class="snoc-body-sm">
                    Al completar la ficha del cliente activado, queda como técnico el usuario de WispHub
                    del técnico que hizo la instalación. Lo «sugerido» es el usuario con el mismo nombre.
                  </span>
                  <TablaDeTecnicos filas={tecnicos.filas} personal={tecnicos.personal ?? []} />
                  <span class="snoc-body-sm snoc-secundario">
                    Un técnico sin usuario elegido no cambia nada: su ficha queda como hasta ahora.
                  </span>
                  <div class="snoc-fila" style="gap:var(--snoc-sm); align-items:center; flex-wrap:wrap;">
                    <button class="snoc-btn" type="submit">Guardar</button>
                    {#if form?.de === 'contrato'}<span class="snoc-body-sm" class:snoc-error-txt={!!form?.error}>{form?.hecho ?? form?.error}</span>{/if}
                  </div>
                {:else if tecnicos?.disponible === false}
                  <span class="snoc-body-sm snoc-secundario">
                    Tu empresa todavía no tiene conectada la lista de usuarios de WispHub.
                  </span>
                {:else}
                  <span class="snoc-body-sm snoc-error-txt">
                    No se pudo leer la lista de usuarios de WispHub. La tabla no se muestra y lo guardado no cambia al guardar.
                  </span>
                {/if}
                {/await}
                <label class="snoc-body-sm snoc-pila-xs">
                  NIT de la empresa
                  <input class="snoc-campo" name="nit" maxlength="80" value={data.contrato.nit ?? ''} />
                </label>
                <!-- CÓMO ESCRIBE LA EMPRESA LOS DATOS DEL CLIENTE (25/11/2026).
                     Son costumbres de cada empresa, no reglas del producto: por
                     eso están aquí y no fijas en el código. Lo que no varía —la
                     cédula solo con números, el correo en minúsculas— se hace
                     siempre y no se pregunta. -->
                <span class="snoc-label">Cómo llegan escritos los datos del cliente</span>
                <span class="snoc-body-sm">
                  El técnico no los teclea: los revisa contra la cédula y confirma. La cédula llega siempre
                  solo con números y el correo en minúsculas.
                </span>
                <label class="snoc-body-sm">
                  <input type="checkbox" name="datos_en_mayusculas" checked={data.contrato.datos_en_mayusculas} />
                  Nombre, dirección y barrio en MAYÚSCULAS
                </label>
                <label class="snoc-body-sm">
                  <input type="checkbox" name="barrio_en_la_direccion" checked={data.contrato.barrio_en_la_direccion} />
                  El barrio pegado al final de la dirección (además de ir solo en su campo)
                </label>
                <label class="snoc-body-sm snoc-pila-xs">
                  Cómo se escribe la dirección — un renglón por palabra: las formas en que la escriben, un «=» y
                  cómo debe quedar. Por ejemplo «CLL, CL = CALLE» o «KRA, KR, CR = CRA».
                  <textarea class="snoc-campo" name="abreviaturas_de_direccion" rows="4"
                            placeholder="CLL, CL, CALL = CALLE&#10;KRA, KR, CR, CARRERA = CRA">{(data.contrato.abreviaturas_de_direccion ?? []).map((/** @type {any} */ r) => `${(r.como_lo_escriben ?? []).join(', ')} = ${r.como_queda}`).join('\n')}</textarea>
                </label>
                <label class="snoc-body-sm snoc-pila-xs">
                  Dígitos del teléfono — con 10, «+57 300 555 0101» queda «3005550101». Con 0 no se recorta.
                  <input class="snoc-campo" style="width:7rem;" inputmode="numeric" name="digitos_del_telefono"
                         value={data.contrato.digitos_del_telefono ?? 0} />
                </label>
                <!-- CREAR AL CLIENTE EN EL PROVEEDOR AL FIRMAR (25/11/2026).
                     Viene APAGADO: crear un cliente en el sistema del proveedor
                     no se deshace solo. Lo enciende la empresa cuando ya cargó
                     sus servidores y los rangos de IP de cada uno. -->
                <!-- ACTIVAR LA ONU DESDE LA APP (26/11/2026). Apagado de fábrica:
                     escribe en SmartOLT. Necesita la VLAN de cada servidor. -->
                <span class="snoc-label">Activar la ONU desde la app</span>
                <label class="snoc-body-sm">
                  <input type="checkbox" name="activar_onu" checked={data.contrato.activar_onu} />
                  El técnico puede activar la ONU en SmartOLT después de poner el serial
                </label>
                <span class="snoc-body-sm snoc-secundario">
                  Solo se activa si SmartOLT la muestra esperando autorización, con la zona que confirma el
                  técnico, la VLAN del servidor del contrato y el nombre del cliente.
                </span>
                <span class="snoc-label">Crear al cliente en el sistema del proveedor</span>
                <label class="snoc-body-sm">
                  <input type="checkbox" name="crear_en_el_isp" checked={data.contrato.crear_en_el_isp} />
                  Al firmar el contrato, crear al cliente en el proveedor (WispHub) con esos datos
                </label>
                <span class="snoc-body-sm snoc-secundario">
                  Apagado, el contrato queda firmado y la oficina crea al cliente como hasta ahora.
                  Encendido, se crea solo después de comprobar que la IP elegida está libre y es de los
                  rangos de ese servidor; si algo no cuadra no se crea, y el contrato dice por qué.
                </span>
                <!-- LA INSTALACIÓN LA VALIDA UNA PERSONA (26/11/2026). Ya existía en
                     el servidor; desde hoy también se ve y se cambia aquí. -->
                <span class="snoc-label">Una persona valida la instalación</span>
                <label class="snoc-body-sm">
                  <input type="checkbox" name="validar_antes_de_activar" checked={data.contrato.validar_antes_de_activar} />
                  Se crea como instalación y pasa a cliente cuando alguien la aprueba en Instalaciones → «Por activar»
                </label>
                <!-- EL CLIENTE FIRMA EL CONTRATO DEL PROVEEDOR (26/11/2026). -->
                <span class="snoc-label">El cliente firma el contrato del proveedor</span>
                <label class="snoc-body-sm">
                  <input type="checkbox" name="firma_en_el_proveedor" checked={data.contrato.firma_en_el_proveedor} />
                  En vez de firmar en Dexter, el cliente firma el contrato de WispHub desde el teléfono del técnico
                </label>
                <span class="snoc-body-sm snoc-secundario">
                  El técnico confirma los datos sin firma; antes tienen que estar subidas la cédula y el recibo.
                  Al confirmar se crea la instalación y Dexter guarda el contrato de WispHub con esos documentos
                  en «Subir Archivos». Necesita encendidas las dos de arriba.
                </span>
                <label class="snoc-body-sm snoc-pila-xs">
                  Condiciones del servicio (el texto de su contrato, tal cual va en el PDF)
                  <textarea class="snoc-campo" name="texto_condiciones" rows="8" maxlength="20000">{data.contrato.texto_condiciones ?? ''}</textarea>
                </label>
                <div class="snoc-fila" style="gap:var(--snoc-sm); align-items:center; flex-wrap:wrap;">
                  <button class="snoc-btn" type="submit">Guardar</button>
                  {#if form?.de === 'contrato'}<span class="snoc-body-sm" class:snoc-error-txt={!!form?.error}>{form?.hecho ?? form?.error}</span>{/if}
                </div>
              </form>
            
          </section>

          <!-- LOS RANGOS DE IP DE CADA SERVIDOR (25/11/2026). De aquí salen las IP
               libres que el técnico ve en el contrato, y los rangos que el alta
               comprueba antes de crear un cliente. Sin rangos, ni una cosa ni la
               otra. Los sugeridos salen de los clientes que ya existen en cada
               zona: se revisan y se guardan, no se aplican solos. -->
          <section class="snoc-panel" style="gap:var(--snoc-sm);">
            <h2 class="snoc-h2">Los rangos de IP de cada servidor</h2>
            {#if !data.rangos}
              <p class="snoc-body-sm snoc-error-txt" style="margin:0;">
                El asistente no contestó: no se pueden mostrar ni guardar los rangos ahora.
              </p>
            {:else if !(data.contrato?.servidores ?? []).length}
              <p class="snoc-body-sm" style="margin:0;">Primero carga los servidores del contrato, arriba.</p>
            {:else}
              <p class="snoc-body-sm" style="margin:0;">
                Escribe los rangos /24 de cada servidor, así: <b>172.16.9.</b> (varios, separados por coma).
                De ahí salen las IP libres que el técnico elige en el contrato, y el cliente solo se crea
                en el proveedor si su IP es de estos rangos.
              </p>
              <p class="snoc-body-sm" style="margin:0;">
                {#if data.rangos.ocupacion?.leida}
                  Direcciones tomadas leídas del proveedor el
                  {new Date(data.rangos.ocupacion.actualizado_en).toLocaleString('es-CO', { timeZone: 'America/Bogota' })}{#if !data.rangos.ocupacion.completa}<b> — la lectura quedó incompleta</b>{/if}.
                  {#if data.rangos.ocupacion.cada_horas}Se vuelve a leer sola cada {data.rangos.ocupacion.cada_horas} hora{data.rangos.ocupacion.cada_horas === 1 ? '' : 's'}.{/if}
                {:else}
                  <b>Todavía no se ha leído qué direcciones están tomadas</b>: sin eso no hay sugeridos ni IP libres.
                {/if}
              </p>
              <form method="POST" action="?/rangos" use:enhance={sinVaciar} class="snoc-pila-xs">
                {#each data.contrato.servidores as s, i}
                  {@const guardado = (data.rangos.pools ?? []).find((/** @type {any} */ p) => p.zona_id === s.id_zona)}
                  {@const sugeridos = (data.rangos.sugeridos?.[String(s.id_zona)] ?? []).filter((/** @type {any} */ x) => x.privado)}
                  {@const otros = (data.rangos.sugeridos?.[String(s.id_zona)] ?? []).filter((/** @type {any} */ x) => !x.privado)}
                  <div class="snoc-pila-xs" style="padding:var(--snoc-xs) 0; border-top:1px solid var(--snoc-borde, #e5e7eb);">
                    <input type="hidden" name={`rango_zona_${i}`} value={s.id_zona} />
                    <input type="hidden" name={`rango_nombre_${i}`} value={s.nombre} />
                    <label class="snoc-body-sm snoc-pila-xs">
                      <span><b>{s.nombre}</b> <span class="snoc-secundario">(zona {s.id_zona})</span></span>
                      <input class="snoc-campo" id={`rango_prefijos_${i}`} name={`rango_prefijos_${i}`}
                             placeholder="172.16.9., 172.16.10."
                             value={(rangosEscritos[s.id_zona] ?? (guardado?.prefijos ?? []).join(', '))}
                             oninput={(e) => (rangosEscritos[s.id_zona] = /** @type {HTMLInputElement} */ (e.currentTarget).value)} />
                    </label>
                    {#each guardado?.prefijos ?? [] as pref}
                      {@const uso = data.rangos.uso?.[pref]}
                      <span class="snoc-body-sm snoc-secundario">
                        {pref} — {#if uso && data.rangos.ocupacion?.leida}{uso.tomadas} tomada{uso.tomadas === 1 ? '' : 's'}, {uso.libres} libre{uso.libres === 1 ? '' : 's'}{#if uso.libres === 0}<b> — lleno</b>{/if}{:else}sin leer{/if}
                      </span>
                    {/each}
                    {#if sugeridos.length}
                      <span class="snoc-body-sm">
                        Sugeridos por los clientes de esta zona:
                        {sugeridos.map((/** @type {any} */ x) => `${x.prefijo} (${x.clientes} clientes)`).join(', ')}
                        <button class="snoc-btn" type="button" style="margin-left:var(--snoc-xs);"
                                onclick={() => (rangosEscritos[s.id_zona] = sugeridos.map((/** @type {any} */ x) => x.prefijo).join(', '))}>
                          Usar los sugeridos
                        </button>
                      </span>
                    {/if}
                    {#if otros.length}
                      <!-- No son de red privada. Pueden ser una red de verdad o IP mal
                           escritas: el sistema no lo sabe y no los llena solo. -->
                      <span class="snoc-body-sm snoc-secundario">
                        Otros prefijos con clientes de esta zona, que <b>no son de red privada</b>
                        (por ejemplo, la IP que se les pone al cancelarlos): no se sugieren.
                        {otros.map((/** @type {any} */ x) => `${x.prefijo} (${x.clientes})`).join(', ')}
                      </span>
                    {/if}
                  </div>
                {/each}
                {#if data.rangos.mal_escritas}
                  <!-- LAS IP FUERA DE RED PRIVADA (25/11/2026). Pueden ser la que se
                       les pone a los clientes al cancelarlos --en la primera empresa
                       es eso, y la opción queda sin marcar-- o errores de digitación;
                       en ese caso la IP real del cliente no está en ningún lado que la
                       plataforma pueda leer, y una dirección del rango puede verse
                       libre y estar en uso. -->
                  <label class="snoc-body-sm">
                    <input type="checkbox" name="contar_ip_mal_escritas" checked={data.rangos.contar_ip_mal_escritas} />
                    No ofrecer las IP que podrían ser de un cliente con su IP mal escrita en el proveedor
                  </label>
                  <span class="snoc-body-sm snoc-secundario">
                    Hay {data.rangos.mal_escritas} clientes con una IP que no es de red privada. Si es la IP que se
                    les pone al cancelarlos, deja esto sin marcar. Si son errores de digitación, márcalo: no se
                    ofrecerá la IP del rango que termina en los mismos dos números que la de ellos (se pierden
                    direcciones libres, pero no se le da a un cliente nuevo la IP de uno que ya existe).
                  </span>
                {/if}
                {#if data.rangos.ocupacion?.se_puede_leer}
                  <!-- LAS IP TOMADAS SE LEEN SOLAS (27/11/2026). Una tarea de la
                       plataforma mira cada hora; esto dice cada cuántas le toca a
                       esta empresa. La lista solo propone: la IP de un contrato se
                       pregunta en vivo al confirmar, y la base no acepta dos
                       contratos con la misma. -->
                  <label class="snoc-body-sm snoc-fila" style="gap:var(--snoc-xs); align-items:center; flex-wrap:wrap;">
                    Leer solas las IP tomadas cada
                    <input class="snoc-campo" type="number" min="0" max="168" step="1" inputmode="numeric"
                           name="ocupacion_cada_horas" style="width:5.5rem;"
                           value={data.rangos.ocupacion?.cada_horas ?? 0} />
                    horas <span class="snoc-secundario">(0 = solo con el botón)</span>
                  </label>
                {/if}
                <div class="snoc-fila" style="gap:var(--snoc-sm); align-items:center; flex-wrap:wrap;">
                  <button class="snoc-btn" type="submit">Guardar los rangos</button>
                  {#if form?.de === 'rangos'}<span class="snoc-body-sm" class:snoc-error-txt={!!form?.error}>{form?.hecho ?? form?.error}</span>{/if}
                </div>
              </form>
              {#if data.rangos.ocupacion?.se_puede_leer}
                <form method="POST" action="?/leerOcupacion" use:enhance={() => {
                  leyendoOcupacion = true;
                  return async ({ update }) => { await update({ reset: false }); leyendoOcupacion = false; };
                }}>
                  <button class="snoc-btn" type="submit" disabled={leyendoOcupacion}>
                    {leyendoOcupacion ? 'Leyendo el proveedor… (tarda un minuto)' : 'Leer del proveedor qué IP están tomadas'}
                  </button>
                </form>
              {/if}
            {/if}
          </section>
        {/if}

            {#if data.marcaDeAgua}
            <section class="snoc-panel" style="gap:var(--snoc-sm);">
              <!-- LA MARCA DE AGUA DE LAS FOTOS (12/11/2026). Se dibuja en el
                   servidor, al recibir cada foto: la aplicación se actualiza a
                   mano teléfono por teléfono, y esto se va a querer ajustar
                   varias veces. El costo de esa decisión, dicho acá abajo: la
                   copia que queda EN el teléfono sale sin marca. -->
                              <h2 class="snoc-h2">La marca de agua de las fotos</h2>
                <form method="POST" action="?/marcaDeAgua" use:enhance={sinVaciar} class="snoc-pila-xs" style="padding-top:var(--snoc-xs);">
                  <label class="snoc-body-sm">
                    <input type="checkbox" name="activa" checked={data.marcaDeAgua.activa} />
                    Las fotos de campo salen con marca de agua
                  </label>

                  <span class="snoc-body-sm snoc-secundario">Qué dice:</span>
                  <label class="snoc-body-sm">
                    <input type="checkbox" name="mostrar_logo" checked={data.marcaDeAgua.mostrar_logo} />
                    El logo de la empresa
                    {#if data.marcaDeAgua.mostrar_logo && !data.marcaDeAgua.logo_cargado}
                      <!-- Prender el logo sin haberlo cargado deja una marca a la
                           que le falta justo lo que la persona creía poner. -->
                      <span class="snoc-error-txt">— falta cargarlo en <a href="/settings/organization">el perfil de la empresa</a></span>
                    {/if}
                  </label>
                  <label class="snoc-body-sm">
                    <input type="checkbox" name="mostrar_empresa" checked={data.marcaDeAgua.mostrar_empresa} />
                    El nombre de la empresa{#if data.marcaDeAgua.empresa}{' '}({data.marcaDeAgua.empresa}){/if}
                  </label>
                  <label class="snoc-body-sm">
                    <input type="checkbox" name="mostrar_tecnico" checked={data.marcaDeAgua.mostrar_tecnico} />
                    Quién tomó la foto
                  </label>
                  <label class="snoc-body-sm">
                    <input type="checkbox" name="mostrar_fecha" checked={data.marcaDeAgua.mostrar_fecha} />
                    Cuándo se tomó — el instante del obturador, en hora de Colombia
                  </label>
                  <label class="snoc-body-sm">
                    <input type="checkbox" name="mostrar_coordenadas" checked={data.marcaDeAgua.mostrar_coordenadas} />
                    Dónde se tomó
                  </label>
                  <span class="snoc-body-sm snoc-secundario">
                    Las coordenadas quedan grabadas <strong>dentro</strong> de la imagen, que después viaja al ticket del ISP y se puede reenviar. Si la foto se eligió de la galería en vez de tomarse, no se estampan: la marca lo dice en vez de afirmar un lugar que no se midió.
                  </span>

                  <span class="snoc-body-sm snoc-secundario">Cómo se ve:</span>
                  <label class="snoc-body-sm snoc-fila" style="gap:var(--snoc-xs); align-items:center; flex-wrap:wrap;">
                    En la esquina
                    <select class="snoc-campo" name="posicion" style="width:auto;" value={data.marcaDeAgua.posicion}>
                      <option value="abajo_izquierda">abajo a la izquierda</option>
                      <option value="abajo_derecha">abajo a la derecha</option>
                      <option value="arriba_izquierda">arriba a la izquierda</option>
                      <option value="arriba_derecha">arriba a la derecha</option>
                    </select>
                    con opacidad
                    <input class="snoc-campo" type="number" name="opacidad" min="10" max="100" step="5" style="width:4.5rem;" value={data.marcaDeAgua.opacidad} />
                    de 100
                  </label>
                  <label class="snoc-body-sm snoc-pila-xs">
                    Una línea más, si hace falta
                    <input class="snoc-campo" type="text" name="texto_extra" maxlength="80" value={data.marcaDeAgua.texto_extra} />
                  </label>
                  <label class="snoc-body-sm">
                    <input type="checkbox" name="estampar_capturas" checked={data.marcaDeAgua.estampar_capturas} />
                    Marcar también las capturas de pantalla
                  </label>
                  <span class="snoc-body-sm snoc-secundario">
                    Apagado, porque la marca encima de un test de velocidad puede tapar justo los números que la captura prueba. La firma del cliente nunca se marca.
                  </span>
                  <span class="snoc-body-sm snoc-secundario">
                    La marca se dibuja al recibir la foto, así que vale para las nuevas: las que ya están guardadas no cambian. Y la copia que queda en el teléfono del técnico sale sin marca.
                  </span>
                  <div class="snoc-fila" style="gap:var(--snoc-sm); flex-wrap:wrap;">
                    <button class="snoc-btn" type="submit">Guardar</button>
                    {#if form?.de === 'marcaDeAgua'}<span class="snoc-body-sm" class:snoc-error-txt={!!form?.error}>{form?.hecho ?? form?.error}</span>{/if}
                  </div>
                </form>
            </section>
            {/if}

            {#if data.seguimiento}
            <section class="snoc-panel" style="gap:var(--snoc-sm);">
              <!-- LO QUE EL SUPERVISOR HACE SOLO (30/10/2026). Que cierre solo
                   NO se enciende acá: se le delega desde su chat, con el nivel
                   3 y el interruptor de emergencia, como las otras tareas. -->
                              <h2 class="snoc-h2">Lo que el Supervisor hace solo en campo</h2>
                <form method="POST" action="?/seguimiento" use:enhance={sinVaciar} class="snoc-pila-xs" style="padding-top:var(--snoc-xs);">
                  <label class="snoc-body-sm">
                    <input type="checkbox" name="recordar_al_tecnico" checked={data.seguimiento.recordar_al_tecnico} />
                    Le recuerda al técnico, en su teléfono, la orden que pasa la ventana sin reporte
                  </label>
                  <!-- INSISTE HASTA QUE LLEGA EL REPORTE (11/11/2026): antes
                       avisaba una sola vez por atraso, y una orden que nadie
                       reportaba quedaba así. La cuenta arranca en el último
                       reporte, no en el aviso anterior. -->
                  <label class="snoc-body-sm snoc-fila" style="gap:var(--snoc-xs); align-items:center; flex-wrap:wrap;">
                    Y se lo vuelve a recordar cada
                    <!-- `snoc-campo` ES EL RECUADRO (11/11/2026): sin la clase
                         el numero se ve como texto plano y no parece editable;
                         el ancho se pisa porque la clase trae `width:100%`. -->
                    <input
                      class="snoc-campo"
                      type="number"
                      name="repetir_recordatorio_cada_minutos"
                      min="0"
                      max="1440"
                      step="1"
                      style="width:4.5rem;"
                      value={data.seguimiento.repetir_recordatorio_cada_minutos}
                    />
                    minutos mientras siga sin reportar
                  </label>
                  <span class="snoc-body-sm snoc-secundario">
                    En 0 avisa una sola vez por atraso, como antes. La tarea mira cada 5 minutos, así que un valor más chico que eso no lo hace más preciso.
                  </span>
                  <span class="snoc-body-sm snoc-secundario">
                    Para que apruebe y cierre solo las órdenes que da por buenas, pedíselo en su chat («aprobá y cerrá las órdenes que des por buenas»). Necesita el nivel 3 de autonomía, y el ticket del ISP lo cierra solo si el motor lo deja: hoy esa herramienta exige aprobación humana.
                  </span>
                  <div class="snoc-fila" style="gap:var(--snoc-sm); flex-wrap:wrap;">
                    <button class="snoc-btn" type="submit">Guardar</button>
                    {#if form?.de === 'seguimiento'}<span class="snoc-body-sm" class:snoc-error-txt={!!form?.error}>{form?.hecho ?? form?.error}</span>{/if}
                  </div>
                </form>
            </section>
            {/if}

              {#if conf}
                <!-- EL SUPERVISOR ELIGE SOLO (28/10/2026: «la idea era que lo
                     hiciera el Supervisor»). Esto es para corregirlo: lo que
                     queda en «Que elija el Supervisor» lo deduce él. -->
                <section class="snoc-panel" style="gap:var(--snoc-sm);">
                  <h2 class="snoc-h2">Material: kit de cada labor y bodega de cada cuadrilla</h2>
                  <p class="snoc-body-sm snoc-secundario" style="margin:0;">Para corregir lo que eligió el Supervisor: lo que queda en «Que elija el Supervisor» lo deduce él.</p>
                  <form method="POST" action="?/material" use:enhance={sinVaciar} class="snoc-pila-xs" style="padding-top:var(--snoc-xs);">
                    <span class="snoc-label">Kit de cada labor</span>
                    {#each conf.labores as l (l.codigo)}
                      <label class="snoc-pila-xs">
                        <span class="snoc-fila-sep" style="gap:var(--snoc-sm); flex-wrap:wrap;">
                          <span class="snoc-body-sm">{l.nombre}</span>
                          <select class="snoc-select" name={`kit:${l.codigo}`} value={l.kit ?? ''}>
                            <option value="">{opcionDelSupervisor(l.elige_el_supervisor)}</option>
                            {#each conf.kits as k (k.id)}<option value={k.id}>{k.nombre}</option>{/each}
                          </select>
                          <!-- SI SE TOMA DE APOYO (30/10/2026): una cuadrilla con
                               cupo libre recibe órdenes de esta labor. La obra de
                               red arranca en «no»: pide equipo de empalme. -->
                          <select class="snoc-select" name={`apoyo:${l.codigo}`}
                                  value={l.de_apoyo === false ? 'no' : 'si'}
                                  aria-label={`¿${l.nombre} se toma de apoyo?`}>
                            <option value="si">Se toma de apoyo</option>
                            <option value="no">No se toma de apoyo</option>
                          </select>
                        </span>
                        {#if !l.kit}<span class="snoc-body-sm snoc-secundario">{l.motivo}</span>{/if}
                      </label>
                    {/each}
                    <span class="snoc-label">Bodega de cada cuadrilla</span>
                    {#each conf.cuadrillas as c (c.id)}
                      <label class="snoc-pila-xs">
                        <span class="snoc-fila-sep" style="gap:var(--snoc-sm); flex-wrap:wrap;">
                          <span class="snoc-body-sm">{c.nombre}</span>
                          <select class="snoc-select" name={`bodega:${c.id}`} value={c.bodega ?? ''}>
                            <option value="">{opcionDelSupervisor(c.elige_el_supervisor)}</option>
                            {#each conf.bodegas as b (b.id)}<option value={b.id}>{b.nombre}</option>{/each}
                          </select>
                        </span>
                        {#if !c.bodega}<span class="snoc-body-sm snoc-secundario">{c.motivo}</span>{/if}
                      </label>
                    {/each}
                    <div class="snoc-fila" style="gap:var(--snoc-sm); flex-wrap:wrap;">
                      <button class="snoc-btn" type="submit">Guardar</button>
                      {#if form?.hecho && !form?.de}<span class="snoc-body-sm">{form.hecho}</span>{/if}
                      {#if form?.error && !form?.de}<span class="snoc-body-sm snoc-error-txt">{form.error}</span>{/if}
                    </div>
                  </form>
                </section>
              {/if}
          </div>
        {:else}
        <!-- ============ EL SEGUIMIENTO DE LAS CUADRILLAS (30/10/2026) ============
             Arriba de todo: en qué está cada una, hace cuánto, y su log del día. -->
        <!-- Lo que pasó al aprobar o devolver un cierre (30/10/2026). -->
        {#if form?.de === 'revision'}
          <p class="snoc-body-sm" class:snoc-error-txt={!!form?.error} role="status">{form?.hecho ?? form?.error}</p>
        {/if}
        <!-- LA FRANJA DE INDICADORES (31/10/2026): lo primero que se lee.
             Los números los calcula el servidor; acá solo se muestran. -->
        {#if publicado}
          <FranjaDeIndicadores {cuentas} {kitsIncompletos} />

          <!-- EL MAPA (31/10/2026, movido el 01/11/2026). Vivía dentro del
               bloque de cuadrillas, así que un día sin cuadrillas armadas no
               lo dibujaba -- y desde afuera eso no se distingue de un mapa
               roto: le pasó al usuario. Decisión suya: se ve con programación
               y sin ella; cuando no hay nadie, lo dice.

               Sale de lo mismo que la pantalla ya carga, así que el sondeo de
               cada 15 s lo mueve solo. Solo el día de hoy: una fecha pasada
               no tiene posiciones, y mostrar las de ahora bajo otra fecha
               sería mentir. -->
          <!-- EL MAPA Y EL SEGUIMIENTO, JUNTOS (05/11/2026). El usuario:
               «el seguimiento de cuadrilla aparece abajo de eso, ponelo
               debajo del mapa, y organizá que el mapa no ocupe toda la
               interfaz». Son la misma pregunta --dónde está cada cuadrilla y
               en qué anda-- y estaban separadas por dos paneles. Lado a lado
               en pantalla ancha; apilados en una angosta. -->
          <div class="pg-donde">
            {#if seDibujaElMapa(data.dia, data.hoy)}
              <section class="snoc-panel" style="gap:var(--snoc-sm);">
                <MapaDeCuadrillas cuadrillas={publicado.cuadrillas ?? []} {verificadoEn}
                                  barrios={delMapa.barrios} puntos={delMapa.puntos} />
              </section>
            {/if}
            {#if publicado?.cuadrillas?.length}
              <section class="snoc-panel" style="gap:var(--snoc-sm);">
                <span class="snoc-label">Seguimiento de las cuadrillas</span>
                <SeguimientoDeCuadrillas cuadrillas={publicado.cuadrillas} />
              </section>
            {/if}
          </div>

          <!-- LO QUE NECESITA QUE ALGUIEN HAGA ALGO, junto; y cuánto se lleva
               del día. Los dos salen de lo que la página ya cargó. -->
          <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(min(100%, 320px), 1fr)); gap:var(--snoc-sm);">
            <section class="snoc-panel" style="gap:var(--snoc-sm);">
              <AlertasDelDia {publicado} {material} />
            </section>
            <section class="snoc-panel" style="gap:var(--snoc-sm);">
              <ResumenDelDia {cuentas} />
            </section>
          </div>
        {/if}


        <section class="snoc-panel" style="gap:var(--snoc-sm);" aria-labelledby="pg-cuadrillas">
          <h2 class="snoc-h2" id="pg-cuadrillas">Las cuadrillas del día</h2>

          {#if recibido?.error}
            <p class="snoc-aviso snoc-error-txt">
              No se pudo leer lo publicado. No es que no haya nada: no se sabe.
            </p>
          {:else if publicado}
            <p class="snoc-body-sm">
              {cuentas.publicadas} {cuentas.publicadas === 1 ? 'orden publicada' : 'órdenes publicadas'}:
              {cuentas.por_el_supervisor} por el Supervisor · {cuentas.por_personas} por una persona
              {#if cuentas.sin_registro}· {cuentas.sin_registro} sin registro de quién{/if}
              · {cuentas.avisadas} con aviso enviado al teléfono
              {#if cuentas.esperan}· {cuentas.esperan} esperan cuadrilla{/if}
            </p>

            <!-- EL MATERIAL DEL DÍA (28/10/2026, SPEC/objetivos/material-del-dia.md).
                 Fase 1: propone. Nada de esto mueve material todavía. -->
            <div class="snoc-pila-xs" style="border-top:1px solid var(--snoc-outline-variant); padding-top:var(--snoc-sm);">
              <span class="snoc-label">{tituloDelMaterial(material?.cuadrillas ?? [])}</span>
              {#if recibido?.errorMaterial}
                <p class="snoc-body-sm snoc-error-txt">
                  No se pudo calcular el material. No es que no haga falta: no se sabe.
                </p>
              {:else if material}
                <!-- Las cuentas en pastillas y una línea por bodega, con la
                     tabla plegada (29/10/2026: eran trece líneas rojas iguales). -->
                <FaltantesDelDia cuentas={material.cuentas} {faltantes}
                                 equipos={equipoQueFalta(material.cuadrillas)}
                                 apps={resumenDeLoSinBajar(publicado.cuadrillas)} />
              {/if}
              {#if conf}
                <div>
                  <a class="snoc-btn" href="{enlaceDe('hoy')}&pestana=config" onclick={(e) => irA(e, 'config')}>
                    Corregir lo que eligió el Supervisor
                  </a>
                </div>
              {/if}
            </div>

            {#if !publicado.cuadrillas.length}
              <p class="snoc-body-sm snoc-secundario">No hay cuadrillas armadas para este día.</p>
            {/if}
            <!-- LAS APPS QUE NO BAJARON LO PUBLICADO ya no viven acá
                 (07/11/2026, tercera vuelta). Eran un párrafo rojo de ancho
                 completo, suelto entre la franja del material y las tarjetas.
                 Ahora entran al bloque «Para que el día salga completo», con
                 las otras dos cosas que alguien tiene que resolver hoy: es la
                 misma clase de cosa y se lee de una. En la tarjeta queda la
                 marca de a quién le pasa. -->
            <!-- FILTRAR Y BUSCAR (24/11/2026): con 47 órdenes, ir directo a
                 lo que importa en vez de recorrerlas. Con un filtro puesto,
                 ninguna cuadrilla pliega nada. -->
            {#if publicado.cuadrillas.length}
              {@const nFiltro = cuentasDeLosFiltros(publicado.cuadrillas, data.dia)}
              <div class="pg-filtro">
                <div class="snoc-segmentado" role="group" aria-label="Qué órdenes ver">
                  {#each FILTROS as f (f.id)}
                    <button type="button" aria-pressed={filtroOrdenes === f.id}
                            onclick={() => (filtroOrdenes = f.id)}>
                      {f.texto} <span class="pg-filtro-n" class:pg-filtro-alerta={f.id === 'atencion' && nFiltro[f.id] > 0}>{nFiltro[f.id]}</span>
                    </button>
                  {/each}
                </div>
                <input class="snoc-input pg-buscar" type="search" bind:value={buscarOrden}
                       placeholder="Buscar OT, cliente o barrio" aria-label="Buscar una orden" />
              </div>
            {/if}
            <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(min(100%, 260px), 1fr)); gap:var(--snoc-xs); align-items:start;">
              {#each publicado.cuadrillas as c (c.jornada)}
                {@const m = materialPor.get(c.jornada)}
                <!-- «20 de 10 órdenes» se leía como una pantalla rota
                     (07/11/2026): pasada de cupo lo dice con todas las letras,
                     y en rojo. -->
                {@const cupo = cupoDeLaCuadrilla(c.ordenes.length, c.tope)}
                <div class="snoc-tarjeta pg-ct" style="min-width:0; justify-content:flex-start;">
                  <div class="snoc-fila-sep" style="flex-wrap:wrap; gap:4px; align-items:baseline;">
                    <strong style="font-size:14px;">{c.cuadrilla}</strong>
                    <span class="snoc-body-sm" class:snoc-secundario={!cupo.pasada}
                          class:snoc-error-txt={cupo.pasada}>{cupo.texto}</span>
                  </div>
                  <div class="snoc-fila" style="gap:6px; flex-wrap:wrap; align-items:center;">
                    {#if c.labor}<span style="padding:0 8px; border-radius:999px; background:var(--snoc-surface-container); color:var(--snoc-on-surface-variant); font-size:12px; line-height:18px; font-weight:600;">{c.labor}</span>{/if}
                    <!-- La de apoyo (30/10/2026): con el cupo libre, órdenes de esta otra. -->
                    {#if c.apoyo}<span style="padding:0 8px; border-radius:999px; border:1px dashed var(--snoc-outline-variant); color:var(--snoc-secondary); font-size:12px; line-height:18px; font-weight:600;">Apoyo: {c.apoyo}</span>{/if}
                    {#each c.zonas as z (z)}<span class="snoc-body-sm snoc-secundario">{z}</span>{/each}
                  </div>
                  <!-- EL DÍA DE LA CUADRILLA NO SE REPITE ACÁ (07/11/2026). Era
                       una línea gris —«Todavía no sale · 0 de 10 hechas»— que
                       el cuadro de «Seguimiento de las cuadrillas», arriba en
                       esta misma pantalla, ya dice con el estado como título,
                       los minutos en grande y su barra de avance. Ver el
                       comentario en dia-publicado.js. -->
                  <!-- LO QUE AVISÓ LA CUADRILLA (30/10/2026): «se pinchó la llanta». -->
                  <NovedadesDeLaCuadrilla novedades={c.novedades ?? []} />
                  <!-- POR PERSONA: lo que la app de cada uno debería tener. La
                       tarjeta cuenta las de toda la cuadrilla; la app, las de la
                       cuenta con que se entró (28/10/2026). -->
                  {#each c.personas ?? [] as p, i (i)}
                    {@const persona = pastillasDePersona(p, data.dia)}
                    <div class="pg-persona">
                      <span class="pg-quien">{persona.nombre}</span>
                      {#each persona.pastillas as b (b.texto)}
                        <span class="pg-marca" class:pg-marca-falta={b.falta}>{b.texto}</span>
                      {/each}
                    </div>
                  {/each}
                  <!-- EL MATERIAL: compacto, con los avisos y la lista plegados
                       (29/10/2026). Ver MaterialDeLaCuadrilla.svelte. -->
                  {#if m && (m.lineas.length || m.avisos.length)}
                    <MaterialDeLaCuadrilla {m} {comunes} />
                  {/if}
                  {#if !c.ordenes.length}
                    <p class="snoc-body-sm snoc-secundario">Sin órdenes publicadas.</p>
                  {/if}
                  <!-- Las órdenes en el orden del día que arma el Supervisor y
                       sigue la app (29/10/2026); desde el 24/11/2026 en filas
                       que se abren a su tarjeta. Ver OrdenesDeLaCuadrilla. -->
                  {#if c.ordenes.length}
                    <div style="padding-top:var(--snoc-xs);">
                      <OrdenesDeLaCuadrilla ordenes={c.ordenes} dia={data.dia}
                                            marca={textoDeLaSiguiente(c.ordenes)} {aQuienMover} {form}
                                            filtro={filtroOrdenes} texto={buscarOrden} />
                    </div>
                  {/if}
                </div>
              {/each}
            </div>

            {#if publicado.con_alguien_que_no_sale.length}
              <span class="snoc-label">
                Con alguien que este día no sale ({publicado.con_alguien_que_no_sale.length})
              </span>
              <p class="snoc-body-sm snoc-secundario">
                Las tiene alguien que no está en ninguna cuadrilla del día. Si el Supervisor publica
                solo, las libera en su próxima vuelta.
              </p>
              {#each publicado.con_alguien_que_no_sale as o (o.id)}
                <p class="snoc-body-sm">
                  <span class="snoc-mono">#{o.numero}</span> {o.tipo} · {o.barrio} · {o.tecnicos.join(', ')}
                  · {o.estado_texto} · Asignó: {quienLaAsigno(o, data.dia)}
                </p>
              {/each}
            {/if}

            <!-- PLEGADAS Y POR MOTIVO (30/10/2026): «que se puedan contraer». -->
            <EsperanCuadrilla esperan={publicado.esperan} />
          {:else if actualizando}
            <!-- Primera vez en este día (o después de recargar): no hay nada
                 de antes que mostrar mientras llega. -->
            <p class="snoc-body-sm snoc-secundario" aria-live="polite">Leyendo lo publicado del día…</p>
          {/if}
        </section>
        {/if}
      {/if}
    </div>
  </div>
</div>

<style>
  .pg-filtro { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: space-between; }
  .pg-filtro-n { font-variant-numeric: tabular-nums; color: var(--v2-slate); font-weight: 700; }
  .pg-filtro-alerta { color: var(--v2-rust); }
  .pg-buscar { width: min(100%, 280px); min-height: 32px; font-size: 13px; }
  .pg-pestanas { display: flex; gap: 2px; border-bottom: 1px solid var(--v2-line); flex-wrap: wrap; }
  .pg-pestanas a {
    font-size: 13.5px; font-weight: 600; color: var(--v2-slate); text-decoration: none;
    border-bottom: 2px solid transparent; margin-bottom: -1px; padding: 10px 14px;
    display: inline-flex; gap: 7px; align-items: center;
  }
  .pg-pestanas a:hover { color: var(--v2-ink); }
  .pg-pestanas a:focus-visible { outline: 2px solid var(--v2-ember); outline-offset: -2px; border-radius: 6px; }
  .pg-pestanas .pg-activa { color: var(--v2-ember-text); border-bottom-color: var(--v2-ember); }
  .pg-config { display: grid; gap: 16px; grid-template-columns: repeat(auto-fit, minmax(min(100%, 440px), 1fr)); align-items: start; }

  /*  EL MAPA NO SE COME LA PANTALLA (05/11/2026): al lado del seguimiento
      cuando hay ancho, apilados cuando no. */
  .pg-donde {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    gap: var(--snoc-sm);
    align-items: start;
  }
  @media (max-width: 1100px) {
    .pg-donde { grid-template-columns: 1fr; }
  }

  /*  CADA PERSONA: SU NOMBRE, Y SUS ESTADOS EN PASTILLAS (07/11/2026). Era una
      frase gris con todo pegado y de dos renglones; ver `pastillasDePersona`.
      Lo rojo es lo que hay que atender —sin teléfono, nunca se conectó, lo que
      no bajó a la app—; el porqué y el qué hacer se dicen una sola vez arriba
      de las tarjetas. */
  /*  MÁS CHICA (07/11/2026, tercera vuelta). El usuario, sobre la maqueta:
      «hacelo así pero más pequeño». La tarjeta aprieta sus espacios; el
      cuerpo del texto no baja de 12-13 px, que es donde deja de leerse de un
      vistazo desde el escritorio del Supervisor. */
  .pg-ct {
    display: grid;
    /*  EL CONTENIDO ARRIBA, NO REPARTIDO (07/11/2026). La rejilla estira cada
        tarjeta a la altura de la más alta --la Cuadrilla #3, con 20 órdenes--
        y en `grid` las filas se reparten ese alto sobrante: el nombre del
        técnico quedaba flotando a media tarjeta, con huecos enormes (captura
        del usuario). Es el MISMO defecto que `snoc-tarjeta` ya tenía con su
        `justify-content: space-between`, que `snoc-pila-xs` tapaba con
        `justify-content: flex-start`; al pasar a `grid` ese `flex-start`
        dejó de hacer nada, porque en una rejilla ese eje es el horizontal.
        El vertical lo manda `align-content`. */
    align-content: start;
    gap: 3px;
    padding: 8px 10px;
  }
  .pg-persona {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: 3px 5px;
  }
  .pg-quien {
    font-size: 13px;
    font-weight: 600;
    color: var(--snoc-on-surface);
    overflow-wrap: anywhere;
  }
  .pg-marca {
    padding: 0 7px;
    border-radius: 999px;
    background: var(--snoc-surface-container);
    color: var(--snoc-on-surface-variant);
    font-size: 12px;
    line-height: 18px;
    font-weight: 600;
    white-space: nowrap;
  }
  .pg-marca-falta {
    background: var(--snoc-error-container);
    color: var(--snoc-on-error-container);
  }
</style>
