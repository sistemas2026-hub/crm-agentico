<script>
  /**
   * LO QUE APRENDIÓ DEXTER DE LAS FOTOS (11/12/2026). Ver campo/aprendizaje_de_fotos.py.
   *
   * El usuario: «cuando uno lo corrige, ¿a dónde va esa corrección y cómo
   * puedo verla?». Y al verla: «cuando haya muchos se verá empachado; que no
   * se haga tan grande y que el historial no estorbe». Por eso: por tipo de
   * trabajo, una línea por foto que se abre, primero donde más se equivoca,
   * un buscador, y el historial cerrado y de a diez.
   */
  import { enhance } from '$app/forms';

  /** @type {{ data: any, form: any }} */
  let { data, form } = $props();

  const DE_A = 10;
  let quitando = $state('');
  let buscar = $state('');
  let deLaFoto = $state('');
  let mostrar = $state(DE_A);

  const cuando = (/** @type {string} */ iso) =>
    iso ? new Date(iso).toLocaleString('es-CO', {
      timeZone: 'America/Bogota', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit'
    }) : '';
  /** @param {number} n @param {string} uno @param {string} varios */
  const plural = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;
  /** @type {Record<string, string>} */
  const DEXTER = { pidio_mirada: 'Dexter pidió una mirada', bien: 'Dexter la dio por buena' };
  /** @type {Record<string, string>} */
  const PERSONA = { bien: 'Está bien', mal: 'Está mal' };

  /** Cuánto se equivoca: sin correcciones va al final (no se sabe). @param {any} f */
  const error = (f) => (f.aciertos?.total ? 1 - f.aciertos.aciertos / f.aciertos.total : -1);
  const llano = (/** @type {string} */ t) => (t ?? '').normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();

  const grupos = $derived.by(() => {
    const q = llano(buscar.trim());
    /** @type {Map<string, any[]>} */
    const por = new Map();
    for (const f of data.fotos ?? []) {
      if (q && !llano(f.titulo).includes(q)) continue;
      if (!por.has(f.tipo_de_trabajo)) por.set(f.tipo_de_trabajo, []);
      por.get(f.tipo_de_trabajo)?.push(f);
    }
    return [...por.entries()].map(([tipo, fotos]) => ({
      tipo, fotos: [...fotos].sort((a, b) => error(b) - error(a) || a.titulo.localeCompare(b.titulo))
    }));
  });

  const historial = $derived((data.correcciones ?? []).filter(
    (/** @type {any} */ c) => !deLaFoto || c.requisito_id === deLaFoto));
</script>

<svelte:head>
  <title>Lo que aprendió Dexter · Supervisor NOC</title>
</svelte:head>

<div class="snoc">
  <div class="v2-scroll">
    <div class="snoc-lienzo">
      <header class="snoc-encabezado">
        <div class="snoc-encabezado-texto">
          <h1 class="snoc-h1">Lo que aprendió Dexter</h1>
          <p class="snoc-bajada">
            Una corrección («Está bien» / «Está mal») cambia solo esa foto. Lo que Dexter usa para las fotos
            siguientes son las <strong>lecciones</strong>, que pasan un examen antes de guardarse. Se enseñan
            desde Instalaciones → la tarjeta → «Entrenar a Dexter con estas fotos».
          </p>
        </div>
      </header>

      {#if data.sinPermiso}
        <p class="snoc-recuadro">Esta pantalla es de gestión. {data.error}</p>
      {:else}
        {#if data.error}<p class="snoc-recuadro error" role="alert">{data.error}</p>{/if}
        {#if form?.error}<p class="snoc-recuadro error" role="alert">{form.error}</p>{/if}
        {#if form?.hecho}<p class="snoc-recuadro" role="status">{form.hecho}</p>{/if}

        {#if !(data.fotos ?? []).length && !(data.correcciones ?? []).length}
          <p class="snoc-recuadro">
            Todavía no hay correcciones ni lecciones. Se empieza en Instalaciones → la tarjeta de una orden →
            «Entrenar a Dexter con estas fotos».
          </p>
        {/if}

        {#if (data.fotos ?? []).length}
          <input class="buscar" type="search" bind:value={buscar} placeholder="Buscar una foto…"
                 aria-label="Buscar una foto" />
          {#each grupos as g (g.tipo)}
            <details class="grupo" open>
              <summary><strong>{g.tipo || 'Sin tipo de trabajo'}</strong>
                <span class="tenue">{plural(g.fotos.length, 'foto', 'fotos')}</span></summary>
              <ul class="fotos">
                {#each g.fotos as f (f.requisito_id)}
                  <li>
                    <details class="foto">
                      <summary>
                        <span class="nombre">{f.titulo}</span>
                        {#if f.aciertos}
                          <span class:flojo={error(f) >= 0.5}>acierta {f.aciertos.aciertos} de {f.aciertos.total}</span>
                        {:else}
                          <span class="tenue">sin correcciones</span>
                        {/if}
                        <span class="tenue">{plural((f.lecciones ?? []).length, 'lección', 'lecciones')}</span>
                      </summary>
                      <div class="detalle">
                        {#if f.aciertos}
                          <p class="tenue">
                            {plural(f.aciertos.falsas_alarmas, 'falsa alarma', 'falsas alarmas')} ·
                            {plural(f.aciertos.se_le_pasaron, 'se le pasó', 'se le pasaron')}
                          </p>
                        {/if}
                        {#each f.lecciones ?? [] as l (l.id)}
                          <div class="leccion">
                            <span>{l.frase}</span>
                            <span class="tenue">{l.quien}{#if l.cuando} · {cuando(l.cuando)}{/if}{#if l.examen} · examen {l.examen.aciertos} de {l.examen.total}{/if}</span>
                            <form method="POST" action="?/quitar" use:enhance={() => {
                              quitando = l.id;
                              return async ({ update }) => { await update({ reset: false }); quitando = ''; };
                            }}>
                              <input type="hidden" name="leccion" value={l.id} />
                              <button type="submit" class="cancelar" disabled={quitando === l.id}>Quitar</button>
                            </form>
                          </div>
                        {:else}
                          <p class="tenue">Sin lecciones: Dexter mira esta foto solo con lo que pide la plantilla.</p>
                        {/each}
                        {#if f.retiradas}<p class="tenue">{plural(f.retiradas, 'quitada', 'quitadas')}</p>{/if}
                        {#if (data.correcciones ?? []).some((/** @type {any} */ c) => c.requisito_id === f.requisito_id)}
                          <button type="button" class="enlace"
                                  onclick={() => { deLaFoto = f.requisito_id; mostrar = DE_A; }}>
                            Ver sus correcciones en el historial
                          </button>
                        {/if}
                      </div>
                    </details>
                  </li>
                {/each}
              </ul>
            </details>
          {:else}
            <p class="tenue">Ninguna foto se llama así.</p>
          {/each}
        {/if}

        {#if (data.correcciones ?? []).length}
          <details class="historial" open={!!deLaFoto}>
            <summary>Ver correcciones recientes ({historial.length})</summary>
            {#if deLaFoto}
              <p class="tenue">Solo de una foto. <button type="button" class="enlace" onclick={() => (deLaFoto = '')}>Ver todas</button></p>
            {/if}
            <ul class="correcciones">
              {#each historial.slice(0, mostrar) as c (c.orden_id + c.requisito_id + c.cuando)}
                <li class="correccion">
                  <span><strong>{c.orden}</strong> · {c.titulo}</span>
                  <span>{DEXTER[c.dexter] ?? 'Dexter no la miró'} → <strong class:mal={c.persona === 'mal'}>{PERSONA[c.persona] ?? ''}</strong>{#if c.razon}: «{c.razon}»{/if}</span>
                  <span class="tenue">{c.quien}{#if c.cuando} · {cuando(c.cuando)}{/if}</span>
                </li>
              {/each}
            </ul>
            {#if historial.length > mostrar}
              <button type="button" class="enlace" onclick={() => (mostrar += DE_A)}>Ver más</button>
            {/if}
          </details>
        {/if}
      {/if}
    </div>
  </div>
</div>

<style>
  .buscar { width: 100%; max-width: 360px; padding: 6px 10px; border: 1px solid #d1d5db; border-radius: 8px; margin: 4px 0 10px; }
  .grupo { margin-bottom: 10px; }
  .grupo > summary { cursor: pointer; display: flex; gap: 8px; align-items: baseline; padding: 4px 0; }
  .fotos { list-style: none; margin: 4px 0 0; padding: 0; display: flex; flex-direction: column; gap: 4px; }
  .foto { border: 1px solid #e5e7eb; border-radius: 10px; background: #fff; }
  .foto > summary { cursor: pointer; display: flex; gap: 12px; align-items: baseline; padding: 8px 10px; font-size: 13px; }
  .nombre { font-weight: 600; flex: 1; }
  .flojo { color: #b45309; font-weight: 600; }
  .detalle { padding: 0 10px 10px; display: flex; flex-direction: column; gap: 6px; }
  .leccion { display: flex; flex-direction: column; gap: 2px; border-left: 3px solid #2563eb; padding-left: 8px; font-size: 13px; }
  .leccion form { align-self: flex-start; }
  .historial { margin-top: 14px; }
  .historial > summary { cursor: pointer; font-weight: 600; padding: 4px 0; }
  .correcciones { list-style: none; margin: 6px 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
  .correccion { display: flex; flex-direction: column; gap: 2px; border: 1px solid #e5e7eb; border-radius: 10px;
                background: #fff; padding: 8px 10px; font-size: 13px; }
  .enlace { background: none; border: none; color: #1d4ed8; padding: 0; cursor: pointer; text-align: left; font-size: 13px; }
  .mal { color: #b91c1c; }
  .tenue { color: #6b7280; font-size: 12px; }
</style>
