<script>
  /**
   * BARRIOS EN EL MAPA, EN CONFIGURACIÓN (12/12/2026). Ver +page.server.js.
   *
   * Nació el 11/12 en Supervisor («poner el nombre del barrio y al lado las
   * coordenadas, y que esa región se pueda ver en el mapa»), y al usarla el
   * usuario la mandó acá: «esta parte debe ir donde se configuran las
   * localidades, en configuración, y así solo deben aparecer las regiones,
   * sin puntos de los clientes». Lo que se dibuja acá se ve en Programación.
   */
  import { enhance } from '$app/forms';
  import MapaDeRegiones from '$lib/supervisor/MapaDeRegiones.svelte';

  /** @type {{ data: any, form: any }} */
  let { data, form } = $props();

  /** Cuántos se listan sin buscar: los de más clientes primero. */
  const TOPE = 40;

  let busca = $state('');
  let elegido = $state('');
  /** El barrio al que se le está eligiendo la ubicación tocando el mapa. */
  let eligiendo = $state('');
  /** El barrio cuya ubicación se acaba de elegir en el mapa: falta tocar «Guardar». */
  let listoPara = $state('');
  /** Lo escrito en la ubicación de cada barrio. @type {Record<string, string>} */
  let escrito = $state({});
  let guardando = $state('');
  /** El barrio que se está dibujando, y los puntos de su borde. */
  let dibujando = $state('');
  /** @type {number[][]} */
  let trazo = $state.raw([]);

  /** @param {number} n */
  const coord = (n) => Number(n).toFixed(5);
  /** @param {any} b */
  const dibujado = (b) => (b.contorno ?? []).length >= 3;
  /** Lo que se ofrece escrito: lo que ya escribió, la guardada, o la sugerida por sus órdenes. @param {any} b */
  const valorDe = (b) => escrito[b.barrio] ?? (b.ubicacion ? `${coord(b.ubicacion.lat)}, ${coord(b.ubicacion.lng)}`
    : b.centro ? `${coord(b.centro.lat)}, ${coord(b.centro.lng)}` : '');

  const todos = $derived(data.barrios ?? []);
  const coinciden = $derived(busca.trim()
    ? todos.filter((/** @type {any} */ b) => b.barrio.includes(busca.trim().toUpperCase()))
    : todos);
  const visibles = $derived(coinciden.slice(0, TOPE));
  const cuantosDibujados = $derived(todos.filter(dibujado).length);

  /** @param {string} barrio */
  function empezarDibujo(barrio) {
    eligiendo = '';
    listoPara = '';
    dibujando = barrio;
    elegido = barrio;
    trazo = [];
  }
  function terminarDibujo() {
    dibujando = '';
    trazo = [];
  }
</script>

<svelte:head><title>Barrios en el mapa · Ajustes</title></svelte:head>

<div class="v2-scroll">
  <div class="hoja">
    <header>
      <a class="volver" href="/settings">← Configuración</a>
      <h1>Barrios en el mapa</h1>
      <p class="bajada">
        Dibuja la región de cada barrio tocando el mapa por su borde. Se ve en Supervisor → Programación, sobre el
        mapa de las cuadrillas, para organizar el trabajo por barrios cercanos y no por dirección. Acá solo hay
        regiones: ningún punto de cliente.
      </p>
    </header>

    {#if data.sinPermiso}
      <p class="recuadro">Esta pantalla es de gestión. {data.error}</p>
    {:else}
      {#if data.error}<p class="recuadro error" role="alert">{data.error}</p>{/if}
      {#if data.sinLocalidades}
        <p class="recuadro" role="status">No se pudieron leer las localidades de la empresa: se listan solo los barrios ya guardados.</p>
      {/if}
      {#if form?.error}<p class="recuadro error" role="alert">{form.error}</p>{/if}
      {#if form?.hecho}<p class="recuadro ok" role="status">{form.hecho}</p>{/if}

      {#if dibujando}
        <!-- DIBUJAR EL BARRIO: cada toque en el mapa es un punto de su borde;
             con 3 o más ya es una región. -->
        <div class="barra-dibujo" role="status">
          <span><strong>Dibujando {dibujando}:</strong> toca el mapa por el borde del barrio, punto por punto.
            {trazo.length} {trazo.length === 1 ? 'punto' : 'puntos'}.</span>
          <div class="botones">
            <button type="button" class="enlace" disabled={!trazo.length} onclick={() => (trazo = trazo.slice(0, -1))}>Deshacer</button>
            <form method="POST" action="?/dibujar" use:enhance={() => {
              guardando = dibujando;
              return async ({ result, update }) => {
                await update({ reset: false });
                guardando = '';
                if (result.type === 'success') terminarDibujo();
              };
            }}>
              <input type="hidden" name="barrio" value={dibujando} />
              <input type="hidden" name="contorno" value={JSON.stringify(trazo)} />
              <button type="submit" class="guardar" disabled={trazo.length < 3 || guardando === dibujando}>Guardar el dibujo</button>
            </form>
            <button type="button" class="enlace" onclick={terminarDibujo}>Cancelar</button>
          </div>
        </div>
      {:else if eligiendo}
        <div class="barra-dibujo" role="status">
          <span>Toca el mapa donde queda <strong>{eligiendo}</strong>.</span>
          <button type="button" class="enlace" onclick={() => (eligiendo = '')}>Cancelar</button>
        </div>
      {:else if listoPara}
        <p class="recuadro aviso" role="status">Listo: ahora toca «Guardar» en {listoPara}.</p>
      {/if}

      {#if !todos.length}
        <p class="recuadro">No hay barrios para mostrar todavía.</p>
      {:else}
        <div class="tablero">
          <div class="mapa">
            <MapaDeRegiones barrios={todos} {elegido} {eligiendo} {dibujando} {trazo}
                            alElegir={(b) => { if (!dibujando) elegido = elegido === b ? '' : b; }}
                            alElegirPunto={(lat, lng) => {
                              escrito[eligiendo] = `${coord(lat)}, ${coord(lng)}`;
                              listoPara = eligiendo;
                              eligiendo = '';
                            }}
                            alAgregarVertice={(lat, lng) => (trazo = [...trazo, [lat, lng]])} />
          </div>
          <div class="costado">
            <input class="buscar" type="search" placeholder="Buscar un barrio…" bind:value={busca} aria-label="Buscar un barrio" />
            <p class="cuenta">{cuantosDibujados} de {todos.length} dibujados</p>
            <ul class="barrios">
              {#each visibles as b (b.barrio)}
                <li class:elegido={elegido === b.barrio}>
                  <button type="button" class="cabeza" onclick={() => (elegido = elegido === b.barrio ? '' : b.barrio)}>
                    <strong>{b.barrio}</strong>
                    {#if b.ubicacion}
                      <span class="coordenadas">{coord(b.ubicacion.lat)}, {coord(b.ubicacion.lng)}</span>
                    {:else}
                      <span class="coordenadas tenue">Sin ubicación</span>
                    {/if}
                    <span class="datos">
                      {#if b.n_clientes}<span>{b.n_clientes} {b.n_clientes === 1 ? 'cliente' : 'clientes'}</span>{/if}
                      <span class={dibujado(b) ? 'si' : 'tenue'}>{dibujado(b) ? 'Dibujado' : 'Sin dibujar'}</span>
                    </span>
                  </button>
                  <div class="acciones">
                    {#if dibujando !== b.barrio}
                      <button type="button" class="enlace" onclick={() => empezarDibujo(b.barrio)}>
                        {dibujado(b) ? 'Volver a dibujar' : 'Dibujar el barrio'}
                      </button>
                    {/if}
                    {#if dibujado(b)}
                      <form method="POST" action="?/dibujar" use:enhance={() => {
                        guardando = b.barrio;
                        return async ({ update }) => { await update({ reset: false }); guardando = ''; };
                      }}>
                        <input type="hidden" name="barrio" value={b.barrio} />
                        <button type="submit" name="borrar" value="si" class="enlace" disabled={guardando === b.barrio}>Borrar el dibujo</button>
                      </form>
                    {/if}
                  </div>
                  <details class="ubicar" open={eligiendo === b.barrio || listoPara === b.barrio || (form?.barrio === b.barrio && !!form?.error)}>
                    <summary>{b.ubicacion ? 'Cambiar ubicación' : 'Ponerle ubicación'}</summary>
                    <form method="POST" action="?/ubicar" use:enhance={() => {
                      guardando = b.barrio;
                      return async ({ update }) => {
                        await update({ reset: false }); guardando = ''; delete escrito[b.barrio];
                        if (listoPara === b.barrio) listoPara = '';
                      };
                    }}>
                      <input type="hidden" name="barrio" value={b.barrio} />
                      <input type="text" name="coordenadas" value={valorDe(b)} placeholder="latitud, longitud"
                             oninput={(e) => (escrito[b.barrio] = /** @type {HTMLInputElement} */ (e.currentTarget).value)} />
                      <div class="botones">
                        <button type="button" class="enlace" onclick={() => { dibujando = ''; eligiendo = b.barrio; elegido = b.barrio; }}>Elegir en el mapa</button>
                        <button type="submit" class="guardar" disabled={guardando === b.barrio}>Guardar</button>
                        {#if b.ubicacion}<button type="submit" name="quitar" value="si" class="enlace">Quitar todo</button>{/if}
                      </div>
                      {#if listoPara === b.barrio}
                        <p class="listo">Listo: ahora toca «Guardar».</p>
                      {:else if !b.ubicacion && b.centro && escrito[b.barrio] === undefined}
                        <p class="tenue">Sugerida por dónde quedan sus órdenes: revísala antes de guardar.</p>
                      {/if}
                    </form>
                  </details>
                </li>
              {/each}
            </ul>
            {#if coinciden.length > visibles.length}
              <p class="tenue mas">Se muestran {visibles.length} de {coinciden.length}. Escribe para buscar el que falta.</p>
            {/if}
          </div>
        </div>
      {/if}
    {/if}
  </div>
</div>

<style>
  .hoja { max-width: 1280px; margin: 0 auto; padding: 24px 16px 48px; }
  .volver { font-size: 13px; color: #1d4ed8; text-decoration: none; }
  h1 { margin: 6px 0 4px; font-size: 22px; }
  .bajada { margin: 0 0 14px; color: #4b5563; font-size: 14px; max-width: 760px; }
  .recuadro { margin: 0 0 12px; padding: 8px 12px; border: 1px solid #e5e7eb; border-radius: 10px; background: #fff; font-size: 13px; }
  .recuadro.error { border-color: #fca5a5; background: #fef2f2; color: #991b1b; }
  .recuadro.ok { border-color: #86efac; background: #f0fdf4; color: #166534; }
  .recuadro.aviso { border-color: #fcd34d; background: #fffbeb; color: #92400e; font-weight: 600; }
  .barra-dibujo { display: flex; flex-wrap: wrap; gap: 10px 16px; align-items: center; justify-content: space-between;
                  margin: 0 0 12px; padding: 8px 12px; border: 1px solid #111827; border-radius: 10px;
                  background: #f9fafb; font-size: 13px; }
  .barra-dibujo form, .acciones form { display: inline; }
  .tablero { display: grid; grid-template-columns: minmax(0, 1fr) 340px; gap: 16px; height: 72vh; min-height: 460px; }
  .mapa { min-height: 420px; }
  .costado { display: flex; flex-direction: column; gap: 6px; min-height: 0; }
  .buscar { padding: 7px 10px; border: 1px solid #d1d5db; border-radius: 8px; font-size: 13px; }
  .cuenta { margin: 0; font-size: 12px; color: #6b7280; }
  .barrios { list-style: none; margin: 0; padding: 0; overflow-y: auto; display: flex; flex-direction: column; gap: 6px; }
  .barrios li { border: 1px solid #e5e7eb; border-radius: 10px; background: #fff; }
  .barrios li.elegido { border-color: #111827; box-shadow: 0 0 0 1px #111827; }
  .cabeza { width: 100%; text-align: left; display: flex; flex-direction: column; gap: 2px; padding: 8px 10px;
            border: 0; background: transparent; cursor: pointer; }
  .coordenadas { font-family: ui-monospace, monospace; font-size: 12px; color: #374151; }
  .datos { display: flex; flex-wrap: wrap; gap: 8px; font-size: 12px; color: #374151; }
  .datos .si { color: #0f766e; font-weight: 600; }
  .acciones { display: flex; gap: 12px; align-items: center; padding: 0 10px 6px; font-size: 12px; }
  .ubicar { padding: 0 10px 8px; font-size: 12px; }
  .ubicar summary { cursor: pointer; color: #1d4ed8; }
  .ubicar form { display: flex; flex-direction: column; gap: 6px; margin-top: 6px; }
  .ubicar input[type='text'] { padding: 5px 8px; border: 1px solid #d1d5db; border-radius: 6px; font-family: ui-monospace, monospace; }
  .botones { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
  .enlace { background: none; border: none; color: #1d4ed8; padding: 0; cursor: pointer; font-size: 12px; }
  .guardar { padding: 4px 10px; border-radius: 6px; border: 1px solid #111827; background: #111827; color: #fff;
             font-size: 12px; cursor: pointer; }
  .guardar:disabled, .enlace:disabled { opacity: 0.45; cursor: default; }
  .listo { color: #047857; font-weight: 600; margin: 0; }
  .tenue { color: #6b7280; }
  .mas { font-size: 12px; margin: 0; }
  @media (max-width: 900px) {
    .tablero { grid-template-columns: 1fr; height: auto; }
    .mapa { height: 55vh; }
    .barrios { max-height: 60vh; }
  }
</style>
