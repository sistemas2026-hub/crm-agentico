<!--
  BARRIOS EN EL MAPA (11/12/2026).

  Una BURBUJA por barrio, en la ubicación que le puso la oficina: crece con sus
  tickets, ámbar si alguno espera y azul si están todos despachados, y dice
  cuántos de cada uno. En ella cuentan todos los tickets del barrio, también
  los que no tienen coordenadas propias (el usuario: «el supervisor lee el
  barrio del cliente y lo agrega a la burbuja del barrio»).

  «Ver cada ticket» suma los puntos de los clientes con coordenadas y la zona
  que forman. Los cálculos los hace el backend: acá solo se dibuja.

  Leaflet se carga en `onMount`: necesita el navegador. Se encuadra con lo que
  hay que ver: sin centro fijo de una empresa (CLAUDE.md §3.3).
-->
<script>
  import { onMount } from 'svelte';

  /**
   * @type {{ puntos: any[], barrios: any[], elegido?: string, verTickets?: boolean,
   *          eligiendo?: string, alElegir?: (b: string) => void,
   *          alElegirPunto?: (lat: number, lng: number) => void }}
   */
  let { puntos = [], barrios = [], elegido = '', verTickets = false, eligiendo = '',
        alElegir = () => {}, alElegirPunto = () => {} } = $props();

  /** @type {HTMLDivElement | null} */
  let caja = $state(null);
  /** @type {any} */ let L = null;
  /** @type {any} */ let mapa = null;
  /** @type {any} */ let capa = null;
  let encuadrado = false;

  const COLOR = { en_espera: '#d97706', despachado: '#2563eb' };

  /** El radio de la burbuja: crece con los tickets, con tope. @param {number} n */
  const radio = (n) => Math.min(42, 12 + 5 * Math.sqrt(Math.max(n, 0)));

  function dibujar() {
    if (!mapa || !L || !capa) return;
    capa.clearLayers();
    const limites = [];
    for (const b of barrios) {
      if (!b.ubicacion) continue;
      const total = (b.en_espera ?? 0) + (b.despachados ?? 0);
      limites.push([b.ubicacion.lat, b.ubicacion.lng]);
      L.circleMarker([b.ubicacion.lat, b.ubicacion.lng], {
        radius: radio(total), weight: b.barrio === elegido ? 4 : 2, color: '#ffffff',
        fillColor: b.en_espera ? COLOR.en_espera : COLOR.despachado, fillOpacity: 0.75
      })
        .bindTooltip(`${b.barrio} · ${b.en_espera} en espera · ${b.despachados} despachados`,
          { permanent: true, direction: 'top', className: 'burbuja-etiqueta' })
        .on('click', () => alElegir(b.barrio))
        .addTo(capa);
    }
    if (verTickets) {
      for (const b of barrios) {
        const borde = (b.envolvente ?? []).map((/** @type {number[]} */ p) => [p[0], p[1]]);
        if (borde.length >= 3) {
          L.polygon(borde, { color: '#6b7280', weight: 1, fillOpacity: 0.06 }).addTo(capa);
        }
      }
      for (const p of puntos) {
        if (p.lat == null || p.lng == null) continue;
        limites.push([p.lat, p.lng]);
        L.circleMarker([p.lat, p.lng], {
          radius: 5, color: '#ffffff', weight: 1.5, fillOpacity: 0.95,
          fillColor: COLOR[/** @type {'en_espera' | 'despachado'} */ (p.tipo)] ?? '#6b7280'
        })
          .bindTooltip(`${p.numero}${p.trabajo ? ' · ' + p.trabajo : ''} · ${p.barrio}`)
          .addTo(capa);
      }
    }
    //  Se encuadra la primera vez (y al cambiar qué se ve), no en cada
    //  redibujo: si no, elegir un barrio movería el mapa.
    if (limites.length && !encuadrado) {
      mapa.fitBounds(limites, { padding: [40, 40], maxZoom: 16 });
      encuadrado = true;
    }
  }

  onMount(() => {
    let vivo = true;
    (async () => {
      L = (await import('leaflet')).default;
      await import('leaflet/dist/leaflet.css');
      if (!vivo || !caja) return;
      mapa = L.map(caja, { attributionControl: true, zoomControl: true });
      //  Esri no pide clave (la misma capa que el mapa de cuadrillas).
      L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}',
        { maxZoom: 19, attribution: 'Mapa &copy; Esri' }).addTo(mapa);
      capa = L.layerGroup().addTo(mapa);
      mapa.setView([0, 0], 2);
      //  «Elegir en el mapa»: el toque da la ubicación del barrio que se está poniendo.
      mapa.on('click', (/** @type {any} */ e) => {
        if (eligiendo) alElegirPunto(e.latlng.lat, e.latlng.lng);
      });
      dibujar();
    })();
    return () => { vivo = false; mapa?.remove(); mapa = null; capa = null; };
  });

  $effect(() => {
    void verTickets;
    encuadrado = false;
  });

  $effect(() => {
    void puntos; void barrios; void elegido; void verTickets;
    dibujar();
  });

  $effect(() => {
    if (caja) caja.style.cursor = eligiendo ? 'crosshair' : '';
  });
</script>

<div class="mapa-de-tickets" bind:this={caja} aria-label="Mapa de los barrios con sus tickets"></div>

<style>
  .mapa-de-tickets { width: 100%; height: 100%; min-height: 420px; border-radius: 12px; }
  :global(.burbuja-etiqueta) { font-size: 11px; font-weight: 600; padding: 1px 6px; }
</style>
