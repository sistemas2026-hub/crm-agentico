<!--
  BARRIOS EN EL MAPA (11/12/2026). Cada ticket con coordenadas es un punto
  (ámbar en espera, azul despachado) y cada barrio, la zona que encierran sus
  puntos con su nombre encima. Los cálculos (centro, envolvente, cuentas) los
  hace el backend: acá solo se dibuja.

  Leaflet se carga en `onMount`: necesita el navegador (`window`), y el
  servidor que dibuja la página no lo tiene. Se encuadra con los puntos: sin
  centro fijo, que sería el de una sola empresa (CLAUDE.md §3.3).
-->
<script>
  import { onMount } from 'svelte';

  /** @type {{ puntos: any[], barrios: any[], elegido?: string, alElegir?: (b: string) => void }} */
  let { puntos = [], barrios = [], elegido = '', alElegir = () => {} } = $props();

  /** @type {HTMLDivElement | null} */
  let caja = $state(null);
  /** @type {any} */ let L = null;
  /** @type {any} */ let mapa = null;
  /** @type {any} */ let capa = null;

  export const COLOR = { en_espera: '#d97706', despachado: '#2563eb' };

  function dibujar() {
    if (!mapa || !L || !capa) return;
    capa.clearLayers();
    const limites = [];
    for (const b of barrios) {
      const borde = (b.envolvente ?? []).map((/** @type {number[]} */ p) => [p[0], p[1]]);
      if (borde.length >= 3) {
        L.polygon(borde, {
          color: b.barrio === elegido ? '#111827' : '#6b7280',
          weight: b.barrio === elegido ? 3 : 1.5,
          fillOpacity: b.barrio === elegido ? 0.18 : 0.08
        })
          .bindTooltip(`${b.barrio} · ${b.en_espera} en espera · ${b.despachados} despachados`, { sticky: true })
          .on('click', () => alElegir(b.barrio))
          .addTo(capa);
      }
      if (b.centro) {
        L.marker([b.centro.lat, b.centro.lng], {
          icon: L.divIcon({ className: 'barrio-etiqueta', html: `<span>${b.barrio}</span>`, iconSize: null })
        }).on('click', () => alElegir(b.barrio)).addTo(capa);
      }
    }
    for (const p of puntos) {
      if (p.lat == null || p.lng == null) continue;
      limites.push([p.lat, p.lng]);
      L.circleMarker([p.lat, p.lng], {
        radius: 7, color: '#ffffff', weight: 2, fillOpacity: 0.95,
        fillColor: COLOR[/** @type {'en_espera' | 'despachado'} */ (p.tipo)] ?? '#6b7280'
      })
        .bindTooltip(`${p.numero}${p.trabajo ? ' · ' + p.trabajo : ''} · ${p.barrio} · ${p.tipo === 'despachado' ? 'Despachado' : 'En espera'}`)
        .on('click', () => alElegir(p.barrio))
        .addTo(capa);
    }
    if (limites.length) mapa.fitBounds(limites, { padding: [30, 30], maxZoom: 16 });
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
      dibujar();
    })();
    return () => { vivo = false; mapa?.remove(); mapa = null; capa = null; };
  });

  $effect(() => {
    void puntos; void barrios; void elegido;
    dibujar();
  });
</script>

<div class="mapa-de-tickets" bind:this={caja} aria-label="Mapa de los tickets por barrio"></div>

<style>
  .mapa-de-tickets { width: 100%; height: 100%; min-height: 420px; border-radius: 12px; }
  :global(.barrio-etiqueta span) {
    background: rgba(255, 255, 255, 0.9); border: 1px solid #d1d5db; border-radius: 6px;
    padding: 1px 6px; font-size: 11px; font-weight: 600; white-space: nowrap; color: #111827;
  }
</style>
