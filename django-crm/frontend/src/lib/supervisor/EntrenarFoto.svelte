<script>
  /**
   * EL MODO ENTRENAMIENTO DE UNA FOTO (05/12/2026).
   *
   * El usuario, practicando con el evaluador: «como hago en modo entrenamiento
   * para que sepa que una foto está bien». Tres pasos:
   *
   *   1. «Está bien» / «Está mal». Si coincide con lo que dijo Dexter, se guarda
   *      de una; si lo contradice, pide en una frase por qué.
   *   2. La corrección queda al lado de lo que dijo el evaluador (nunca lo pisa)
   *      y es la que vale en la revisión. Se ve cuánto acierta con esta foto.
   *   3. «Enseñarle»: la razón se vuelve una LECCIÓN que Dexter recibe cada vez
   *      que mira una foto de este tipo. Antes de guardarla se PRUEBA: con esta
   *      foto, y con las otras fotos de este tipo que ya corrigió una persona
   *      (el examen). Si daña una que acertaba, no se puede guardar. El mismo
   *      día, el usuario: «que no vuelva a repetir ese mismo error».
   *
   * Lo que habilita «Guardar la lección» es el `pase` que firma el backend
   * cuando el examen sale bien, no una cuenta hecha acá.
   */
  import {
    AVISO_CATALOGO,
    MAX_RAZON,
    MIN_LECCION,
    fraseDeLaLeccion,
    loContradice,
    loQueDijo,
    queDijoLaLeccion,
    sePuedeEnsenar,
    textoDeAciertos
  } from './entrenar-foto.js';
  import { sinMarcas } from './texto-de-la-foto.js';

  /**
   * `lecciones`: las vigentes de esta foto de la plantilla, o `null` si la
   * página todavía no las trajo (se piden al abrir el entrenamiento).
   * @type {{ e: any, lecciones?: import('./entrenar-foto.js').Leccion[] | null, tope?: number,
   *          alCambiar?: () => void, alCambiarLecciones?: () => void }}
   */
  let { e, lecciones = null, tope = 8, alCambiar = () => {}, alCambiarLecciones = () => {} } = $props();

  //  SIGUEN A LOS DATOS y se pueden sobrescribir al corregir (derivados
  //  escribibles): la respuesta de la corrección se ve al instante, y cuando
  //  la página se refresca manda otra vez lo que dice el servidor.
  /** @type {any} */
  let correccion = $derived(e.correccion ?? null);
  /** @type {any} */
  let aciertos = $derived(e.aciertos ?? null);
  /** @type {import('./entrenar-foto.js').Leccion[] | null} */
  let aprendido = $derived(lecciones);
  /** @type {'' | 'bien' | 'mal'} */
  let eligiendo = $state('');
  let razon = $state('');
  let enviando = $state(false);
  let error = $state('');

  //  Enseñarle.
  let ensenando = $state(false);
  let texto = $state('');
  let probando = $state(false);
  /** @type {import('./entrenar-foto.js').Prueba | null} */
  let prueba = $state(null);
  /** El texto que se probó: si se cambia después, el pase ya no es de este texto. */
  let probado = $state('');
  let avisoEnsenar = $state('');
  let quitando = $state('');

  const dudo = $derived(e.evaluador_dudo);
  const porQue = $derived(e.evaluador_por_que);
  const contradice = $derived(correccion ? loContradice(dudo, correccion.veredicto) : null);
  const resumen = $derived(textoDeAciertos(aciertos, e.titulo));
  const lleno = $derived((aprendido?.length ?? 0) >= tope);
  const resultado = $derived(prueba && correccion ? queDijoLaLeccion(prueba, correccion.veredicto) : null);
  const sePuedeGuardar = $derived(Boolean(prueba?.pase) && texto.trim() === probado);

  /** @param {'bien' | 'mal'} v */
  function elegir(v) {
    error = '';
    if (loContradice(dudo, v)) {
      eligiendo = v;
      razon = '';
      return;
    }
    enviar(v, '');
  }

  /** @param {'bien' | 'mal'} v @param {string} r */
  async function enviar(v, r) {
    enviando = true;
    error = '';
    try {
      const resp = await fetch(`/api/supervisor-noc/evidencias/${e.evidencia_id}/correccion`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ veredicto: v, razon: r })
      });
      const datos = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        error = datos?.detalle || `No se pudo guardar (HTTP ${resp.status}).`;
        return;
      }
      correccion = datos.correccion;
      aciertos = datos.aciertos;
      eligiendo = '';
      ensenando = false;
      prueba = null;
      alCambiar();
    } catch {
      error = 'No se pudo guardar: revisa la conexión.';
    } finally {
      enviando = false;
    }
  }

  function abrirEnsenar() {
    texto = correccion?.razon ?? '';
    prueba = null;
    probado = '';
    avisoEnsenar = '';
    ensenando = true;
  }

  /**
   * @param {string} ruta @param {Record<string, unknown>} [cuerpo]
   * @returns {Promise<{ ok: boolean, datos: any, falla: string }>}
   */
  async function pedir(ruta, cuerpo) {
    try {
      const resp = await fetch(ruta, {
        method: 'POST',
        headers: cuerpo ? { 'content-type': 'application/json' } : {},
        body: cuerpo ? JSON.stringify(cuerpo) : undefined
      });
      const datos = await resp.json().catch(() => ({}));
      return { ok: resp.ok, datos, falla: resp.ok ? '' : (datos?.detalle || `No se pudo (HTTP ${resp.status}).`) };
    } catch {
      return { ok: false, datos: {}, falla: 'No se pudo: revisa la conexión.' };
    }
  }

  async function probar() {
    probando = true;
    avisoEnsenar = '';
    prueba = null;
    const enviado = texto.trim();
    const r = await pedir(`/api/supervisor-noc/evidencias/${e.evidencia_id}/leccion/probar`,
      { veredicto: correccion.veredicto, razon: enviado });
    if (r.ok) {
      prueba = r.datos;
      probado = enviado;
    } else {
      avisoEnsenar = r.falla;
    }
    probando = false;
  }

  async function guardarLaLeccion() {
    if (!prueba?.pase) return;
    probando = true;
    avisoEnsenar = '';
    const r = await pedir(`/api/supervisor-noc/evidencias/${e.evidencia_id}/leccion`, { pase: prueba.pase });
    if (r.ok) {
      aprendido = r.datos.lecciones ?? aprendido;
      ensenando = false;
      prueba = null;
      avisoEnsenar = `Lección guardada. Desde ahora Dexter la recibe cada vez que mira una foto de «${e.titulo}». `
        + 'Lo que ya dijo de esta foto no cambia.';
      alCambiarLecciones();
    } else {
      //  El pase ya no sirve (venció, o alguien cambió las lecciones): hay que
      //  volver a probar, y el botón de guardar se apaga solo.
      prueba = null;
      avisoEnsenar = r.falla;
    }
    probando = false;
  }

  /** @param {string} id */
  async function quitar(id) {
    probando = true;
    avisoEnsenar = '';
    const r = await pedir(`/api/supervisor-noc/lecciones-de-foto/${id}/retirar`);
    if (r.ok) {
      aprendido = r.datos.lecciones ?? [];
      prueba = null;
      avisoEnsenar = 'Lección quitada: Dexter ya no la recibe.';
      alCambiarLecciones();
    } else {
      avisoEnsenar = r.falla;
    }
    quitando = '';
    probando = false;
  }
</script>

<div class="ef">
  <a class="ef-mini" href={`/api/supervisor-noc/evidencias/${e.evidencia_id}/archivo`} target="_blank" rel="noopener" title="Abrir la foto">
    <img src={`/api/supervisor-noc/evidencias/${e.evidencia_id}/archivo`} alt={e.titulo} loading="lazy" />
  </a>
  <div class="ef-cuerpo">
    <p class="ef-titulo"><b>{e.titulo}</b> <span class:ef-dudo={dudo === true}>{loQueDijo(dudo)}</span></p>
    <details class="ef-detalle">
      <summary>Qué vio Dexter</summary>
      {#if e.instrucciones}<span class="ef-pedia">Tenía que mostrar: {e.instrucciones}</span>{/if}
      {#if e.analisis}<span>{sinMarcas(e.analisis)}</span>{/if}
    </details>

    <div class="ef-botones" role="group" aria-label={`¿La foto «${e.titulo}» está bien?`}>
      <button type="button" class="ef-bien" class:ef-elegido={correccion?.veredicto === 'bien'}
              disabled={enviando} onclick={() => elegir('bien')}>✓ Está bien</button>
      <button type="button" class="ef-mal" class:ef-elegido={correccion?.veredicto === 'mal'}
              disabled={enviando} onclick={() => elegir('mal')}>✗ Está mal</button>
    </div>

    {#if eligiendo}
      <div class="ef-razon">
        <label for={`razon-${e.id}`}>
          {eligiendo === 'bien' ? 'Dexter dudó. ¿Por qué está bien?' : 'A Dexter le pareció bien. ¿Por qué está mal?'}
          <span class="ef-tenue">Una frase: Dexter la puede aprender.</span>
        </label>
        {#if eligiendo === 'bien' && porQue === 'catalogo'}
          <p class="ef-error">{AVISO_CATALOGO}</p>
        {/if}
        <textarea id={`razon-${e.id}`} rows="2" maxlength={MAX_RAZON} bind:value={razon}
                  placeholder={eligiendo === 'bien' ? 'Ej.: los cables que bajan hasta el router son normales' : 'Ej.: no se ven las luces de la ONU'}></textarea>
        <div class="ef-botones">
          <button type="button" class="ef-guardar" disabled={enviando} onclick={() => enviar(/** @type {'bien'|'mal'} */ (eligiendo), razon)}>
            {enviando ? 'Guardando…' : 'Guardar'}
          </button>
          <button type="button" disabled={enviando} onclick={() => (eligiendo = '')}>Cancelar</button>
        </div>
      </div>
    {/if}

    {#if error}<p class="ef-error">{error}</p>{/if}

    {#if correccion && !eligiendo}
      <p class="ef-tenue">
        Marcada: <b>{correccion.veredicto === 'bien' ? 'está bien' : 'está mal'}</b>{#if correccion.quien}{' · '}{correccion.quien}{/if}{#if correccion.razon}{' · «'}{correccion.razon}{'»'}{/if}
      </p>
    {/if}
    {#if resumen}<p class="ef-tenue">{resumen}</p>{/if}

    <!-- LO QUE DEXTER YA APRENDIÓ DE ESTA FOTO. Se ve aunque nadie haya corregido
         esta foto: es lo que explica por qué ahora mira distinto. -->
    {#if aprendido?.length}
      <div class="ef-aprendido">
        <p class="ef-tenue"><b>Lo que Dexter ya aprendió de «{e.titulo}»</b> ({aprendido.length} de {tope}):</p>
        <ul>
          {#each aprendido as l (l.id)}
            <li>
              <span>{l.frase}{#if l.quien}<span class="ef-tenue">{' · '}{l.quien}</span>{/if}</span>
              {#if quitando === l.id}
                <span class="ef-botones">
                  <button type="button" class="ef-guardar" disabled={probando} onclick={() => quitar(l.id)}>Sí, quitarla</button>
                  <button type="button" disabled={probando} onclick={() => (quitando = '')}>No</button>
                </span>
              {:else}
                <button type="button" class="ef-quitar" disabled={probando} onclick={() => (quitando = l.id)}>Quitar</button>
              {/if}
            </li>
          {/each}
        </ul>
      </div>
    {/if}

    {#if correccion && contradice && !eligiendo && !sePuedeEnsenar(porQue, correccion.veredicto)}
      <p class="ef-tenue">
        Esto no se le enseña: Dexter dudó porque parece una imagen de internet o de catálogo, y
        detectar eso es lo que frena las fotos descargadas. Tu marca vale solo para esta foto.
      </p>
    {:else if correccion && contradice && !eligiendo}
      {#if !ensenando}
        {#if lleno}
          <p class="ef-tenue">Esta foto ya tiene {tope} lecciones. Quita una para enseñarle otra: muchas juntas se pisan entre sí.</p>
        {:else}
          <button type="button" class="ef-ensenar" onclick={abrirEnsenar}>Enseñarle a Dexter con esta razón</button>
        {/if}
      {:else}
        <div class="ef-razon">
          <label for={`leccion-${e.id}`}>
            {correccion.veredicto === 'bien' ? '¿Qué no es motivo para dudar?' : '¿Cuándo hay que dudar?'}
            <span class="ef-tenue">Una frase. Vale para todas las fotos de «{e.titulo}», de cualquier cliente: escribe la regla en general, sin nombres, teléfonos ni direcciones.</span>
          </label>
          <textarea id={`leccion-${e.id}`} rows="2" maxlength={MAX_RAZON} bind:value={texto}
                    placeholder={correccion.veredicto === 'bien' ? 'Ej.: los cables que bajan hasta el router son normales' : 'Ej.: no se ven las luces de la ONU'}></textarea>
          {#if fraseDeLaLeccion(correccion.veredicto, texto)}
            <p class="ef-tenue">Dexter va a leer: <i>{fraseDeLaLeccion(correccion.veredicto, texto)}</i></p>
          {/if}
          <div class="ef-botones">
            <button type="button" disabled={probando || texto.trim().length < MIN_LECCION} onclick={probar}>
              {probando ? 'Mirando las fotos…' : 'Probar la lección'}
            </button>
            <button type="button" class="ef-guardar" disabled={probando || !sePuedeGuardar} onclick={guardarLaLeccion}>
              Guardar la lección
            </button>
            <button type="button" disabled={probando} onclick={() => (ensenando = false)}>Cerrar</button>
          </div>
          <!-- POR QUÉ NO SE PUEDE GUARDAR TODAVÍA (05/12/2026): en la primera práctica el
               usuario tocó «Guardar» con la prueba en rojo; el botón estaba apagado, no
               pasó nada, y creyó que había guardado. -->
          {#if probando}
            <p class="ef-tenue">Dexter está mirando esta foto y las otras fotos de este tipo que ya corregiste. Puede tardar un minuto o dos.</p>
          {:else if !prueba}
            <p class="ef-tenue">Primero «Probar la lección»: se puede guardar cuando pasa la prueba.</p>
          {:else if prueba.pase && texto.trim() !== probado}
            <p class="ef-tenue">Cambiaste el texto: vuelve a probar antes de guardar.</p>
          {/if}
          {#if resultado && !probando}
            <p class:ef-ok={resultado.ok === true} class:ef-error={resultado.ok === false}>{resultado.texto}</p>
            {#each resultado.detalle as renglon, n (n)}<p class="ef-tenue">{renglon}</p>{/each}
            {#if prueba?.examen?.se_danaron?.length}
              <p class="ef-fotos-examen">
                {#each prueba.examen.se_danaron as f (f.evidencia_id)}
                  <a href={`/api/supervisor-noc/evidencias/${f.evidencia_id}/archivo`} target="_blank" rel="noopener" title={`Abrir la foto de la OT #${f.orden}`}>
                    <img src={`/api/supervisor-noc/evidencias/${f.evidencia_id}/archivo`} alt={`Foto de la OT #${f.orden}`} loading="lazy" />
                  </a>
                {/each}
              </p>
            {/if}
            {#if prueba?.esta_foto?.texto && resultado.ok !== true}
              <p class="ef-tenue">Lo que dijo de esta foto: {sinMarcas(prueba.esta_foto.texto)}</p>
            {/if}
          {/if}
        </div>
      {/if}
    {/if}
    {#if avisoEnsenar}<p class="ef-tenue" role="status">{avisoEnsenar}</p>{/if}
  </div>
</div>

<style>
  .ef { display: grid; grid-template-columns: 88px 1fr; gap: 10px; padding: 10px 0; border-top: 1px solid var(--v2-line, #e5e7eb); }
  .ef-mini img { width: 88px; height: 88px; object-fit: cover; border-radius: 6px; border: 1px solid var(--v2-line, #e5e7eb); }
  .ef-cuerpo { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
  .ef-titulo { margin: 0; font-size: .9rem; }
  .ef-titulo span { color: var(--v2-slate, #64748b); }
  .ef-titulo span.ef-dudo { color: var(--v2-rust, #b45309); }
  .ef-detalle { font-size: .8rem; color: var(--v2-slate, #64748b); }
  .ef-detalle span { display: block; margin-top: 4px; }
  .ef-pedia { font-style: italic; }
  .ef-botones { display: flex; gap: 6px; flex-wrap: wrap; }
  .ef-botones button, .ef-ensenar, .ef-quitar { font: inherit; font-size: .82rem; padding: 4px 10px; border-radius: 999px; border: 1px solid var(--v2-line-strong, #cbd5e1); background: var(--v2-paper, #fff); cursor: pointer; }
  .ef-botones button:disabled, .ef-quitar:disabled { opacity: .55; cursor: default; }
  .ef-bien.ef-elegido { background: #dcfce7; border-color: #16a34a; }
  .ef-mal.ef-elegido { background: #fee2e2; border-color: #dc2626; }
  .ef-guardar { font-weight: 600; }
  .ef-ensenar { align-self: flex-start; }
  .ef-razon { display: flex; flex-direction: column; gap: 6px; font-size: .82rem; }
  .ef-razon textarea { font: inherit; font-size: .85rem; padding: 6px 8px; border-radius: 6px; border: 1px solid var(--v2-line-strong, #cbd5e1); resize: vertical; }
  .ef-aprendido ul { margin: 4px 0 0; padding: 0; list-style: none; display: flex; flex-direction: column; gap: 4px; }
  .ef-aprendido li { display: flex; gap: 8px; align-items: baseline; justify-content: space-between; flex-wrap: wrap; font-size: .82rem; padding: 4px 8px; border-radius: 6px; background: var(--v2-mist, #f1f5f9); }
  .ef-quitar { font-size: .76rem; padding: 2px 8px; }
  .ef-fotos-examen { margin: 0; display: flex; gap: 6px; flex-wrap: wrap; }
  .ef-fotos-examen img { width: 64px; height: 64px; object-fit: cover; border-radius: 6px; border: 1px solid var(--v2-rust, #b91c1c); }
  .ef-tenue { margin: 0; font-size: .8rem; color: var(--v2-slate, #64748b); }
  .ef-error { margin: 0; font-size: .8rem; color: var(--v2-rust, #b91c1c); }
  .ef-ok { margin: 0; font-size: .8rem; color: #15803d; }
  @media (max-width: 480px) {
    .ef { grid-template-columns: 64px 1fr; }
    .ef-mini img { width: 64px; height: 64px; }
  }
</style>
