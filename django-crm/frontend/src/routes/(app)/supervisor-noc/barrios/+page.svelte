<script>
  /**
   * BARRIOS EN EL MAPA (11/12/2026). Ver campo/mapa_de_tickets.py.
   *
   * El usuario: «poner el nombre del barrio y al lado las coordenadas, y que
   * esa región se pueda ver en el mapa, así el supervisor sabe organizar por
   * barrios cercanos y no por dirección»; «todos, y que se diferencie un color
   * despachado y un color en espera». Y al verlo: «yo quería poner las
   * coordenadas de un barrio, y el supervisor lee el barrio del cliente y lo
   * agrega a la burbuja del barrio».
   */
  import { enhance } from '$app/forms';
  import MapaDeTickets from '$lib/supervisor/MapaDeTickets.svelte';

  /** @type {{ data: any, form: any }} */
  let { data, form } = $props();

  let elegido = $state('');
  let verTickets = $state(false);
  /** El barrio al que se le está eligiendo la ubicación tocando el mapa. */
  let eligiendo = $state('');
  /** Lo escrito en la ubicación de cada barrio. @type {Record<string, string>} */
  let escrito = $state({});
  let guardando = $state('');

  /** @param {number} n */
  const coord = (n) => Number(n).toFixed(5);
  /** @param {number} n @param {string} uno @param {string} varios */
  const plural = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;
  /** Lo que se ofrece escrito: lo que ya escribió, o la sugerida por sus tickets. @param {any} b */
  const valorDe = (b) => escrito[b.barrio] ?? (b.ubicacion ? `${coord(b.ubicacion.lat)}, ${coord(b.ubicacion.lng)}`
    : b.centro ? `${coord(b.centro.lat)}, ${coord(b.centro.lng)}` : '');
  const conBurbuja = $derived((data.barrios ?? []).filter((/** @type {any} */ b) => b.ubicacion).length);
</script>

<svelte:head>
  <title>Barrios en el mapa · Supervisor NOC</title>
</svelte:head>

<div class="snoc">
  <div class="v2-scroll">
    <div class="snoc-lienzo">
      <header class="snoc-encabezado">
        <div class="snoc-encabezado-texto">
          <h1 class="snoc-h1">Barrios en el mapa</h1>
          <p class="snoc-bajada">
            Una burbuja por barrio, en la ubicación que le pone la oficina, con todos los tickets cuyo cliente es
            de ese barrio: crece con la cantidad, ámbar si alguno espera y azul si están todos despachados. Así se
            organiza por barrios cercanos y no por dirección.
          </p>
        </div>
      </header>

      {#if data.sinPermiso}
        <p class="snoc-recuadro">Esta pantalla es de gestión. {data.error}</p>
      {:else}
        {#if data.error}<p class="snoc-recuadro error" role="alert">{data.error}</p>{/if}
        {#if form?.error}<p class="snoc-recuadro error" role="alert">{form.error}</p>{/if}
        {#if form?.hecho}<p class="snoc-recuadro" role="status">{form.hecho}</p>{/if}

        <div class="leyenda">
          <span><i class="punto espera"></i>En espera</span>
          <span><i class="punto despachado"></i>Despachado</span>
          <label><input type="checkbox" bind:checked={verTickets} /> Ver cada ticket</label>
          {#if eligiendo}<span class="aviso">Toca el mapa donde queda {eligiendo}.
            <button type="button" class="enlace" onclick={() => (eligiendo = '')}>Cancelar</button></span>{/if}
        </div>

        {#if !(data.barrios ?? []).length}
          <p class="snoc-recuadro">No hay tickets abiertos.</p>
        {:else}
          {#if !conBurbuja}
            <p class="snoc-recuadro">Todavía ningún barrio tiene ubicación: ponésela desde la lista y aparece su burbuja.</p>
          {/if}
          <div class="tablero">
            <div class="mapa"><MapaDeTickets puntos={data.puntos} barrios={data.barrios} {elegido} {verTickets} {eligiendo}
                                              alElegir={(b) => (elegido = elegido === b ? '' : b)}
                                              alElegirPunto={(lat, lng) => {
                                                escrito[eligiendo] = `${coord(lat)}, ${coord(lng)}`;
                                                eligiendo = '';
                                              }} /></div>
            <ul class="barrios">
              {#each data.barrios as b (b.barrio)}
                <li class:elegido={elegido === b.barrio}>
                  <button type="button" class="cabeza" onclick={() => (elegido = elegido === b.barrio ? '' : b.barrio)}>
                    <strong>{b.barrio}</strong>
                    {#if b.ubicacion}
                      <span class="coordenadas">{coord(b.ubicacion.lat)}, {coord(b.ubicacion.lng)}</span>
                    {:else}
                      <span class="coordenadas tenue">Sin ubicación</span>
                    {/if}
                    <span class="cuentas">
                      <span class="espera">{plural(b.en_espera, 'en espera', 'en espera')}</span>
                      <span class="despachado">{plural(b.despachados, 'despachado', 'despachados')}</span>
                      {#if b.sin_ubicacion}<span class="tenue">{b.sin_ubicacion} sin coordenadas propias</span>{/if}
                      {#if b.lejanos}<span class="tenue" title="Sus coordenadas quedan tan lejos del resto del barrio que probablemente están mal cargadas.">{b.lejanos} lejos de su barrio</span>{/if}
                    </span>
                  </button>
                  <details class="ubicar" open={eligiendo === b.barrio || (form?.barrio === b.barrio && !!form?.error)}>
                    <summary>{b.ubicacion ? 'Cambiar ubicación' : 'Ponerle ubicación'}</summary>
                    <form method="POST" action="?/ubicar" use:enhance={() => {
                      guardando = b.barrio;
                      return async ({ update }) => { await update({ reset: false }); guardando = ''; delete escrito[b.barrio]; };
                    }}>
                      <input type="hidden" name="barrio" value={b.barrio} />
                      <input type="text" name="coordenadas" value={valorDe(b)} placeholder="latitud, longitud"
                             oninput={(e) => (escrito[b.barrio] = /** @type {HTMLInputElement} */ (e.currentTarget).value)} />
                      <div class="botones">
                        <button type="button" class="enlace" onclick={() => (eligiendo = b.barrio)}>Elegir en el mapa</button>
                        <button type="submit" class="cancelar" disabled={guardando === b.barrio}>Guardar</button>
                        {#if b.ubicacion}<button type="submit" name="quitar" value="si" class="enlace">Quitar</button>{/if}
                      </div>
                      {#if !b.ubicacion && b.centro && escrito[b.barrio] === undefined}
                        <p class="tenue">Sugerida por las coordenadas de sus tickets: revísala antes de guardar.</p>
                      {/if}
                    </form>
                  </details>
                </li>
              {/each}
            </ul>
          </div>
        {/if}
      {/if}
    </div>
  </div>
</div>

<style>
  .leyenda { display: flex; flex-wrap: wrap; gap: 16px; margin: 8px 0 12px; font-size: 13px; align-items: center; }
  .leyenda span, .leyenda label { display: inline-flex; align-items: center; gap: 6px; }
  .punto { display: inline-block; width: 12px; height: 12px; border-radius: 50%; border: 2px solid #fff;
           box-shadow: 0 0 0 1px #d1d5db; }
  .punto.espera { background: #d97706; }
  .punto.despachado { background: #2563eb; }
  .aviso { color: #b45309; font-weight: 600; }
  .tablero { display: grid; grid-template-columns: minmax(0, 1fr) 340px; gap: 16px; height: 72vh; min-height: 460px; }
  .mapa { min-height: 420px; }
  .barrios { list-style: none; margin: 0; padding: 0; overflow-y: auto; display: flex; flex-direction: column; gap: 6px; }
  .barrios li { border: 1px solid #e5e7eb; border-radius: 10px; background: #fff; }
  .barrios li.elegido { border-color: #111827; box-shadow: 0 0 0 1px #111827; }
  .cabeza { width: 100%; text-align: left; display: flex; flex-direction: column; gap: 2px; padding: 8px 10px;
            border: 0; background: transparent; cursor: pointer; }
  .coordenadas { font-family: ui-monospace, monospace; font-size: 12px; color: #374151; }
  .cuentas { display: flex; flex-wrap: wrap; gap: 8px; font-size: 12px; }
  .cuentas .espera { color: #b45309; font-weight: 600; }
  .cuentas .despachado { color: #1d4ed8; font-weight: 600; }
  .ubicar { padding: 0 10px 8px; font-size: 12px; }
  .ubicar summary { cursor: pointer; color: #1d4ed8; }
  .ubicar form { display: flex; flex-direction: column; gap: 6px; margin-top: 6px; }
  .ubicar input[type='text'] { padding: 5px 8px; border: 1px solid #d1d5db; border-radius: 6px; font-family: ui-monospace, monospace; }
  .botones { display: flex; gap: 10px; align-items: center; }
  .enlace { background: none; border: none; color: #1d4ed8; padding: 0; cursor: pointer; font-size: 12px; }
  .tenue { color: #6b7280; }
  @media (max-width: 900px) {
    .tablero { grid-template-columns: 1fr; height: auto; }
    .mapa { height: 55vh; }
  }
</style>
