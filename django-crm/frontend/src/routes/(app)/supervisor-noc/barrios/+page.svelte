<script>
  /**
   * BARRIOS EN EL MAPA (11/12/2026). Ver campo/mapa_de_tickets.py.
   *
   * El usuario: «poner el nombre del barrio y al lado las coordenadas, y que
   * esa región se pueda ver en el mapa, así el supervisor sabe organizar por
   * barrios cercanos y no por dirección»; «todos, y que se diferencie un color
   * despachado y un color en espera».
   */
  import MapaDeTickets from '$lib/supervisor/MapaDeTickets.svelte';

  /** @type {{ data: any }} */
  let { data } = $props();

  let elegido = $state('');

  /** @param {number} n */
  const coord = (n) => Number(n).toFixed(5);
  /** @param {number} n @param {string} uno @param {string} varios */
  const plural = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;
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
            Los tickets abiertos por barrio, para organizar por barrios cercanos y no por dirección. Cada
            punto es un ticket en su ubicación; la zona gris de cada barrio la forman sus puntos. Un ticket sin
            coordenadas se cuenta en su barrio, pero no se pone en el mapa: no se inventa dónde está.
          </p>
        </div>
      </header>

      {#if data.sinPermiso}
        <p class="snoc-recuadro">Esta pantalla es de gestión. {data.error}</p>
      {:else}
        {#if data.error}<p class="snoc-recuadro error" role="alert">{data.error}</p>{/if}

        <div class="leyenda">
          <span><i class="punto espera"></i>En espera</span>
          <span><i class="punto despachado"></i>Despachado</span>
        </div>

        {#if !(data.barrios ?? []).length}
          <p class="snoc-recuadro">No hay tickets abiertos.</p>
        {:else}
          <div class="tablero">
            <div class="mapa"><MapaDeTickets puntos={data.puntos} barrios={data.barrios} {elegido}
                                              alElegir={(b) => (elegido = elegido === b ? '' : b)} /></div>
            <ul class="barrios">
              {#each data.barrios as b (b.barrio)}
                <li class:elegido={elegido === b.barrio}>
                  <button type="button" onclick={() => (elegido = elegido === b.barrio ? '' : b.barrio)}>
                    <strong>{b.barrio}</strong>
                    {#if b.centro}
                      <span class="coordenadas">{coord(b.centro.lat)}, {coord(b.centro.lng)}</span>
                    {:else}
                      <span class="coordenadas tenue">Sin ubicación en el mapa</span>
                    {/if}
                    <span class="cuentas">
                      <span class="espera">{plural(b.en_espera, 'en espera', 'en espera')}</span>
                      <span class="despachado">{plural(b.despachados, 'despachado', 'despachados')}</span>
                      {#if b.sin_ubicacion}<span class="tenue">{b.sin_ubicacion} sin ubicación</span>{/if}
                      {#if b.lejanos}<span class="tenue" title="Se ven en el mapa, pero quedan tan lejos del resto que no se usan para la zona ni para el centro: revisa sus coordenadas.">{b.lejanos} lejos de su barrio</span>{/if}
                    </span>
                  </button>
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
  .leyenda { display: flex; gap: 16px; margin: 8px 0 12px; font-size: 13px; }
  .leyenda span { display: inline-flex; align-items: center; gap: 6px; }
  .punto { display: inline-block; width: 12px; height: 12px; border-radius: 50%; border: 2px solid #fff;
           box-shadow: 0 0 0 1px #d1d5db; }
  .punto.espera { background: #d97706; }
  .punto.despachado { background: #2563eb; }
  .tablero { display: grid; grid-template-columns: minmax(0, 1fr) 320px; gap: 16px; height: 70vh; min-height: 460px; }
  .mapa { min-height: 420px; }
  .barrios { list-style: none; margin: 0; padding: 0; overflow-y: auto; display: flex; flex-direction: column; gap: 6px; }
  .barrios button { width: 100%; text-align: left; display: flex; flex-direction: column; gap: 2px;
                    padding: 8px 10px; border: 1px solid #e5e7eb; border-radius: 10px; background: #fff; cursor: pointer; }
  .barrios li.elegido button { border-color: #111827; box-shadow: 0 0 0 1px #111827; }
  .coordenadas { font-family: ui-monospace, monospace; font-size: 12px; color: #374151; }
  .cuentas { display: flex; flex-wrap: wrap; gap: 8px; font-size: 12px; }
  .cuentas .espera { color: #b45309; font-weight: 600; }
  .cuentas .despachado { color: #1d4ed8; font-weight: 600; }
  .tenue { color: #6b7280; }
  @media (max-width: 900px) {
    .tablero { grid-template-columns: 1fr; height: auto; }
    .mapa { height: 55vh; }
  }
</style>
