<!--
  LAS REGIONES DE LOS BARRIOS, PARA DIBUJARLAS (Configuración, 12/12/2026).

  Nació el 11/12 como el mapa de tickets de Supervisor → Barrios. El usuario lo
  mandó a Configuración: «así solo deben aparecer las regiones, sin puntos de
  los clientes». Acá no hay tickets: cada barrio dibujado es una región, y uno
  que solo tiene ubicación, un punto chico con su nombre (es el lugar del
  BARRIO, no el de un cliente).

  Al elegir un barrio el mapa va hasta él: su región, su ubicación o, si no
  tiene ninguna, el centro de sus órdenes (que no se dibuja).

  Leaflet se carga en `onMount`: necesita el navegador. Sin centro fijo de una
  empresa (CLAUDE.md §3.3): se encuadra con lo que hay.
-->
<script>
  import { onMount } from 'svelte';

  /**
   * @type {{ barrios: any[], elegido?: string, eligiendo?: string,
   *          dibujando?: string, trazo?: number[][],
   *          alElegir?: (b: string) => void,
   *          alElegirPunto?: (lat: number, lng: number) => void,
   *          alAgregarVertice?: (lat: number, lng: number) => void }}
   */
  let { barrios = [], elegido = '', eligiendo = '', dibujando = '', trazo = [],
        alElegir = () => {}, alElegirPunto = () => {}, alAgregarVertice = () => {} } = $props();

  /** @type {HTMLDivElement | null} */
  let caja = $state(null);
  /** @type {any} */ let L = null;
  /** @type {any} */ let mapa = null;
  /** @type {any} */ let capa = null;
  let encuadrado = false;

  const COLOR = '#0f766e';

  /** @param {any} b */
  const bordeDe = (b) => (b.contorno ?? []).map((/** @type {number[]} */ p) => [p[0], p[1]]);

  function dibujar() {
    if (!mapa || !L || !capa) return;
    capa.clearLayers();
    const limites = [];
    for (const b of barrios) {
      const borde = bordeDe(b);
      const esElegido = b.barrio === elegido;
      if (borde.length >= 3) {
        for (const p of borde) limites.push(p);
        L.polygon(borde, { color: COLOR, weight: esElegido ? 4 : 2, fillColor: COLOR,
                           fillOpacity: esElegido ? 0.35 : 0.18 })
          .bindTooltip(b.barrio, { permanent: true, direction: 'center', className: 'region-etiqueta' })
          .on('click', () => alElegir(b.barrio))
          .addTo(capa);
      } else if (b.ubicacion) {
        limites.push([b.ubicacion.lat, b.ubicacion.lng]);
        L.circleMarker([b.ubicacion.lat, b.ubicacion.lng], {
          radius: esElegido ? 8 : 6, color: '#ffffff', weight: 2, fillColor: COLOR, fillOpacity: 0.9
        })
          .bindTooltip(b.barrio, { permanent: true, direction: 'top', className: 'region-etiqueta' })
          .on('click', () => alElegir(b.barrio))
          .addTo(capa);
      }
    }
    //  EL TRAZO QUE SE ESTÁ DIBUJANDO: la línea por los puntos tocados.
    if (dibujando && trazo.length) {
      const linea = trazo.length >= 3 ? [...trazo, trazo[0]] : trazo;
      L.polyline(linea, { color: '#111827', weight: 2, dashArray: '6 4' }).addTo(capa);
      for (const p of trazo) {
        L.circleMarker(p, { radius: 4, color: '#111827', weight: 1, fillColor: '#ffffff', fillOpacity: 1 }).addTo(capa);
      }
    }
    if (!encuadrado) {
      //  Sin nada guardado, se encuadra con los centros de las órdenes (sin
      //  dibujarlos): es dónde trabaja la empresa.
      const donde = limites.length ? limites
        : barrios.filter((b) => b.centro).map((b) => [b.centro.lat, b.centro.lng]);
      if (donde.length) {
        mapa.fitBounds(donde, { padding: [40, 40], maxZoom: 16 });
        encuadrado = true;
      }
    }
  }

  /** Lleva el mapa al barrio elegido. @param {string} nombre */
  function irA(nombre) {
    if (!mapa || !nombre) return;
    const b = barrios.find((x) => x.barrio === nombre);
    if (!b) return;
    const borde = bordeDe(b);
    if (borde.length >= 3) mapa.fitBounds(borde, { padding: [40, 40], maxZoom: 17 });
    else if (b.ubicacion) mapa.setView([b.ubicacion.lat, b.ubicacion.lng], 16);
    else if (b.centro) mapa.setView([b.centro.lat, b.centro.lng], 16);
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
      mapa.on('click', (/** @type {any} */ e) => {
        if (dibujando) alAgregarVertice(e.latlng.lat, e.latlng.lng);
        else if (eligiendo) alElegirPunto(e.latlng.lat, e.latlng.lng);
      });
      dibujar();
      irA(elegido);
    })();
    return () => { vivo = false; mapa?.remove(); mapa = null; capa = null; };
  });

  $effect(() => {
    void barrios; void elegido; void dibujando; void trazo.length;
    dibujar();
  });

  //  Elegir un barrio de la lista lleva el mapa hasta él.
  $effect(() => {
    const nombre = elegido;
    irA(nombre);
  });

  $effect(() => {
    if (caja) caja.style.cursor = eligiendo || dibujando ? 'crosshair' : '';
  });
</script>

<div class="mapa-de-regiones" bind:this={caja} aria-label="Mapa de las regiones de los barrios"></div>

<style>
  .mapa-de-regiones { width: 100%; height: 100%; min-height: 420px; border-radius: 12px; }
  :global(.region-etiqueta) { font-size: 11px; font-weight: 600; padding: 1px 6px; }
</style>
