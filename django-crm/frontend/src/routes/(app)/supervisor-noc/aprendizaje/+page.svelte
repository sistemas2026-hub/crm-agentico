<script>
  /**
   * LO QUE APRENDIÓ DEXTER DE LAS FOTOS (11/12/2026). Ver campo/aprendizaje_de_fotos.py.
   *
   * El usuario: «cuando uno lo corrige, ¿a dónde va esa corrección y cómo
   * puedo verla?». Hasta hoy se veía orden por orden, en la tarjeta de cada
   * instalación. Acá se junta, por foto de la plantilla.
   */
  import { enhance } from '$app/forms';

  /** @type {{ data: any, form: any }} */
  let { data, form } = $props();

  let quitando = $state('');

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
            Cada corrección («Está bien» / «Está mal») cambia solo esa foto. Lo que Dexter usa para las
            fotos siguientes son las <strong>lecciones</strong>: viajan con cada foto de ese tipo, y antes de
            guardarse pasaron un examen. Se enseñan desde Instalaciones → la tarjeta → «Entrenar a Dexter con
            estas fotos».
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
          <h2 class="titulo">Por foto de la plantilla</h2>
          <div class="fotos">
            {#each data.fotos as f (f.tipo_de_trabajo + f.requisito_id)}
              <article class="foto">
                <header>
                  <strong>{f.titulo}</strong>
                  <span class="tenue">{f.tipo_de_trabajo}</span>
                </header>
                {#if f.aciertos}
                  <p class="aciertos">
                    Acierta <strong>{f.aciertos.aciertos} de {f.aciertos.total}</strong> fotos corregidas
                    {#if f.aciertos.falsas_alarmas}<span class="alarma">· {plural(f.aciertos.falsas_alarmas, 'falsa alarma', 'falsas alarmas')}</span>{/if}
                    {#if f.aciertos.se_le_pasaron}<span class="pasada">· {plural(f.aciertos.se_le_pasaron, 'se le pasó', 'se le pasaron')}</span>{/if}
                  </p>
                {:else}
                  <p class="aciertos tenue">Todavía sin correcciones: no se sabe cuánto acierta.</p>
                {/if}
                {#if (f.lecciones ?? []).length}
                  <ul class="lecciones">
                    {#each f.lecciones as l (l.id)}
                      <li>
                        <span class="frase">{l.frase}</span>
                        <span class="tenue">
                          {l.quien}{#if l.cuando} · {cuando(l.cuando)}{/if}{#if l.examen} · examen {l.examen.aciertos} de {l.examen.total}{/if}
                        </span>
                        <form method="POST" action="?/quitar" use:enhance={() => {
                          quitando = l.id;
                          return async ({ update }) => { await update({ reset: false }); quitando = ''; };
                        }}>
                          <input type="hidden" name="leccion" value={l.id} />
                          <button type="submit" class="cancelar" disabled={quitando === l.id}>Quitar</button>
                        </form>
                      </li>
                    {/each}
                  </ul>
                  <p class="tenue">{f.lecciones.length} de {data.tope} lecciones posibles para esta foto.</p>
                {:else}
                  <p class="tenue">Sin lecciones: Dexter mira esta foto solo con lo que pide la plantilla.</p>
                {/if}
                {#if f.retiradas}<p class="tenue">{plural(f.retiradas, 'quitada', 'quitadas')}</p>{/if}
              </article>
            {/each}
          </div>
        {/if}

        {#if (data.correcciones ?? []).length}
          <h2 class="titulo">Las correcciones más recientes</h2>
          <ul class="correcciones">
            {#each data.correcciones as c (c.orden_id + c.requisito_id + c.cuando)}
              <li>
                <span><strong>{c.orden}</strong> · {c.titulo}</span>
                <span>{DEXTER[c.dexter] ?? 'Dexter no la miró'} → <strong class:mal={c.persona === 'mal'}>{PERSONA[c.persona] ?? ''}</strong>{#if c.razon}: «{c.razon}»{/if}</span>
                <span class="tenue">{c.quien}{#if c.cuando} · {cuando(c.cuando)}{/if}</span>
              </li>
            {/each}
          </ul>
        {/if}
      {/if}
    </div>
  </div>
</div>

<style>
  .titulo { font-size: 15px; font-weight: 700; margin: 18px 0 8px; }
  .fotos { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 12px; }
  .foto { border: 1px solid #e5e7eb; border-radius: 12px; background: #fff; padding: 12px; display: flex;
          flex-direction: column; gap: 6px; }
  .foto header { display: flex; justify-content: space-between; gap: 8px; align-items: baseline; }
  .aciertos { margin: 0; font-size: 13px; }
  .alarma { color: #b45309; }
  .pasada { color: #b91c1c; }
  .lecciones { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
  .lecciones li { display: flex; flex-direction: column; gap: 2px; border-left: 3px solid #2563eb; padding-left: 8px; }
  .lecciones form { align-self: flex-start; }
  .frase { font-size: 13px; }
  .correcciones { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
  .correcciones li { display: flex; flex-direction: column; gap: 2px; border: 1px solid #e5e7eb; border-radius: 10px;
                     background: #fff; padding: 8px 10px; font-size: 13px; }
  .mal { color: #b91c1c; }
  .tenue { color: #6b7280; font-size: 12px; }
</style>
