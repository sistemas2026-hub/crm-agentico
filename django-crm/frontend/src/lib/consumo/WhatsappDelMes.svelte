<script>
  /**
   * WhatsApp en el mes (01/12/2026). Ver `./whatsapp.js`: qué cobra Meta, qué
   * mandó Dexter y cuánto lleva cada tipo de caso. Se dibuja lo que hay; lo
   * que no hay se dice, nunca se rellena con ceros.
   */
  import { MessageCircle } from '@lucide/svelte';
  import { filasDeMeta, medidorDelCupo, MOTIVO_ES, nombreDelTipo } from './whatsapp.js';

  /** @type {{ w: any }} */
  let { w } = $props();

  const medidor = $derived(medidorDelCupo(w));
  const filas = $derived(filasDeMeta(w));
  const p = $derived(w?.propios ?? {});
  const tipos = $derived(w?.por_tipo?.filas ?? []);
  const mes = $derived(
    w?.desde ? new Date(w.desde).toLocaleDateString('es-CO', { month: 'long', year: 'numeric' }) : 'este mes'
  );
  const num = (/** @type {number} */ n) => (Number(n) || 0).toLocaleString('es-CO');
  const dinero = (/** @type {number|null} */ n) => (n == null ? '—' : '$' + Number(n).toFixed(2));
</script>

<div class="v2-card wa">
  <div class="v2-label wa-titulo"><MessageCircle size={14} /> WhatsApp en {mes}</div>

  <!-- 1. LO QUE META CUENTA Y COBRA -->
  {#if !w?.meta?.disponible}
    <p class="wa-nota">{MOTIVO_ES[w?.meta?.motivo] ?? 'No hay dato de Meta todavía.'}</p>
  {:else}
    <div class="wa-fila">
      {#if medidor}
        <div class="wa-cupo">
          <div class="wa-rotulo">Respuestas gratis del mes</div>
          <div class="wa-cifra">{num(medidor.usados)} <span class="wa-de">de {num(medidor.cupo)}</span></div>
          <div class="wa-barra" aria-hidden="true">
            <div class="wa-lleno" class:pasado={medidor.pasado} style="width:{medidor.pct * 100}%"></div>
          </div>
          <div class="wa-pie">
            {#if medidor.cobrados}{num(medidor.cobrados)} ya se cobraron.{:else}Ninguna cobrada todavía.{/if}
          </div>
        </div>
      {/if}
      <div class="wa-cupo">
        <div class="wa-rotulo">Costo del mes según Meta</div>
        <div class="wa-cifra">{dinero(w.meta.costo)}</div>
        <div class="wa-pie">
          {w.meta.costo == null ? 'Meta no informa el costo de esta cuenta.' : 'Aproximado, en la moneda de la cuenta.'}
        </div>
      </div>
    </div>
    {#if filas.length}
      <table class="tabla-desglose">
        <thead><tr><th>Qué</th><th>Cómo</th><th class="num">Mensajes</th><th class="num">Costo</th></tr></thead>
        <tbody>
          {#each filas as f (f.categoria + f.tipo)}
            <tr><td>{f.categoria_es}</td><td class="tenue">{f.tipo_es}</td>
                <td class="num">{num(f.volumen)}</td><td class="num">{dinero(f.costo)}</td></tr>
          {/each}
        </tbody>
      </table>
    {/if}
  {/if}

  <!-- 2. LO QUE MANDÓ DEXTER -->
  <div class="wa-sub">Lo que mandó Dexter</div>
  <div class="wa-chips">
    <span>IA <strong>{num(p.respuestas_ia)}</strong></span>
    <span>Personas <strong>{num(p.respuestas_personas)}</strong></span>
    <span>Avisos automáticos <strong>{num(p.avisos_automaticos)}</strong></span>
    <span>Encuestas <strong>{num(p.encuestas)}</strong></span>
    {#if p.del_sistema}<span>Del sistema <strong>{num(p.del_sistema)}</strong></span>{/if}
    <span class="tenue">Mensajes de clientes {num(p.mensajes_del_cliente)}</span>
  </div>

  <!-- 3. CUÁNTO LLEVA CADA TIPO DE CASO -->
  <div class="wa-sub">Mensajes por conversación, por tipo de caso (últimos {w?.por_tipo?.dias ?? 90} días)</div>
  {#if tipos.length}
    <table class="tabla-desglose">
      <thead><tr><th>Tipo</th><th class="num">Conversaciones</th><th class="num">Del cliente</th>
                 <th class="num">Respuestas</th><th class="num">De personas</th><th class="num">Pasaron a una persona</th></tr></thead>
      <tbody>
        {#each tipos as t (t.tipo)}
          <tr><td>{nombreDelTipo(t.tipo)}</td><td class="num">{num(t.conversaciones)}</td>
              <td class="num">{t.del_cliente}</td><td class="num">{t.respuestas}</td>
              <td class="num">{t.de_personas}</td><td class="num">{num(t.escaladas)}</td></tr>
        {/each}
      </tbody>
    </table>
    <p class="wa-nota">Las «Respuestas» por conversación son las que cobra Meta pasado el cupo: donde son más, hay más idas y vueltas para resolver.</p>
  {:else}
    <p class="wa-nota">Sin conversaciones de WhatsApp en ese período.</p>
  {/if}
</div>

<style>
  .wa { padding: 16px 18px; display: flex; flex-direction: column; gap: 10px; }
  .wa-titulo { display: flex; align-items: center; gap: 6px; }
  .wa-fila { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 14px; }
  .wa-cupo { display: flex; flex-direction: column; gap: 4px; }
  .wa-rotulo { font-size: 11.5px; color: var(--v2-slate); text-transform: uppercase; letter-spacing: .4px; }
  .wa-cifra { font-size: 22px; font-weight: 700; font-variant-numeric: tabular-nums; }
  .wa-de { font-size: 13px; font-weight: 500; color: var(--v2-slate); }
  .wa-barra { height: 6px; border-radius: 3px; background: var(--v2-line-soft); overflow: hidden; }
  .wa-lleno { height: 100%; background: var(--v2-moss); }
  .wa-lleno.pasado { background: var(--v2-clay); }
  .wa-pie, .wa-nota { font-size: 11.5px; color: var(--v2-slate); line-height: 1.45; margin: 0; }
  .wa-sub { font-size: 12px; font-weight: 600; margin-top: 4px; }
  .wa-chips { display: flex; flex-wrap: wrap; gap: 8px; font-size: 12.5px; }
  .wa-chips span { padding: 4px 10px; border-radius: 999px; border: 1px solid var(--v2-line, #e2e8f0); }
  .tenue { color: var(--v2-slate); }
  .tabla-desglose { width: 100%; border-collapse: collapse; font-size: 0.8125rem; }
  .tabla-desglose th { text-align: left; font-weight: 600; font-size: 0.7rem; padding: 4px 8px;
                       color: var(--v2-slate); border-bottom: 1px solid var(--v2-line, #e2e8f0); }
  .tabla-desglose td { padding: 5px 8px; border-bottom: 1px solid var(--v2-line, #f1f5f9); }
  .tabla-desglose .num { text-align: right; font-variant-numeric: tabular-nums; }
</style>
