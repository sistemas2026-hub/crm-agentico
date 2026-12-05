<script>
  /**
   * Horario y frecuencia del recordatorio a suspendidos (01/12/2026). Lo
   * aplica el motor (nucleo/seguimiento/aviso_de_suspension.py) y vuelve a
   * validar cada rango: entre dos recordatorios al mismo cliente no pasan
   * menos de 7 días (Ley 2300 de 2023, cobranza una vez por semana).
   */
  import { untrack } from 'svelte';
  import { enhance } from '$app/forms';

  /** @type {{ limites: {
   *   horario_semana: { desde: number, hasta: number },
   *   horario_sabado: { desde: number, hasta: number } | null,
   *   festivos_pais: string, cada_dias: number, maximo_avisos: number,
   *   max_dias_en_mora: number, maximo_por_dia: number }, canEdit: boolean, form: any }} */
  let { limites, canEdit, form } = $props();

  //  untrack: se parte de lo guardado y después manda lo que se edita.
  let conSabado = $state(untrack(() => Boolean(limites.horario_sabado)));
  let guardando = $state(false);
  let mio = $derived(form?.limites === 'suspension');
  //  Si el sábado estaba apagado, se ofrece el horario de la ley al prenderlo.
  let sabado = $derived(limites.horario_sabado ?? { desde: 8, hasta: 15 });
</script>

<form
  method="POST"
  action="?/suspension"
  class="limites"
  use:enhance={() => {
    guardando = true;
    return async ({ update }) => {
      await update({ reset: false });
      guardando = false;
    };
  }}
>
  <div class="v2-label">Cuándo se manda</div>
  <div class="fila">
    <span class="dia">Lunes a viernes</span>
    <span class="horas">
      <label>de <input name="semana_desde" type="number" min="0" max="23" step="1" class="v2-input hora"
        value={limites.horario_semana.desde} disabled={!canEdit} aria-label="Lunes a viernes, desde la hora" /></label>
      <label>a <input name="semana_hasta" type="number" min="1" max="24" step="1" class="v2-input hora"
        value={limites.horario_semana.hasta} disabled={!canEdit} aria-label="Lunes a viernes, hasta la hora" /> h</label>
    </span>
  </div>
  <div class="fila">
    <label class="dia"><input type="checkbox" name="sabado" bind:checked={conSabado} disabled={!canEdit} /> Sábados</label>
    <span class="horas">
      <label>de <input name="sabado_desde" type="number" min="0" max="23" step="1" class="v2-input hora"
        value={sabado.desde} disabled={!canEdit || !conSabado} aria-label="Sábados, desde la hora" /></label>
      <label>a <input name="sabado_hasta" type="number" min="1" max="24" step="1" class="v2-input hora"
        value={sabado.hasta} disabled={!canEdit || !conSabado} aria-label="Sábados, hasta la hora" /> h</label>
    </span>
  </div>
  <div class="fila">
    <label><input type="checkbox" name="festivos" checked={limites.festivos_pais === 'CO'} disabled={!canEdit} />
      No mandar en festivos de Colombia</label>
    <span class="v2-hint">Los domingos nunca se manda.</span>
  </div>

  <div class="v2-label">Cada cuánto</div>
  <div class="fila">
    <label>Al mismo cliente, como mucho una vez cada
      <input name="cada_dias" type="number" min="7" max="90" step="1" class="v2-input num"
        value={limites.cada_dias} disabled={!canEdit} /> días</label>
  </div>
  <div class="fila">
    <label>Hasta
      <input name="maximo_avisos" type="number" min="1" max="10" step="1" class="v2-input num"
        value={limites.maximo_avisos} disabled={!canEdit} /> recordatorios por la misma deuda</label>
  </div>
  <div class="fila">
    <label>No recordar deudas vencidas hace más de
      <input name="max_dias_en_mora" type="number" min="1" max="365" step="1" class="v2-input num"
        value={limites.max_dias_en_mora} disabled={!canEdit} /> días</label>
  </div>
  <div class="fila">
    <label>Como mucho
      <input name="maximo_por_dia" type="number" min="1" max="5000" step="1" class="v2-input num"
        value={limites.maximo_por_dia} disabled={!canEdit} /> recordatorios por día en total</label>
  </div>

  <p class="v2-hint" style="margin:0">
    La Ley 2300 de 2023 permite contactar por cobranza de lunes a viernes de 7 a 19 y los sábados de 8
    a 15, nunca domingos ni festivos, y una vez por semana por el mismo medio. Por eso no se puede bajar
    de 7 días. El sistema revisa cada 15 minutos a quién le toca; que un cliente esté suspendido no hace
    que le llegue un mensaje cada vez.
  </p>

  {#if canEdit}
    <div class="acciones">
      <button class="v2-btn v2-btn-sm" type="submit" disabled={guardando}>
        {guardando ? 'Guardando…' : 'Guardar horario y frecuencia'}
      </button>
      {#if mio && form?.error}<span class="mal">{form.error}</span>{/if}
      {#if mio && form?.limites_guardados}<span class="ok">Guardado.</span>{/if}
    </div>
  {/if}
</form>

<style>
  .limites {
    display: grid;
    gap: 10px;
    font-size: 13px;
    padding: 12px;
    border: 1px solid var(--v2-line);
    border-radius: 8px;
  }
  .fila {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
  }
  .fila label {
    display: inline-flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
  }
  .dia {
    min-width: 120px;
  }
  .horas {
    display: inline-flex;
    flex-wrap: nowrap;
    align-items: center;
    gap: 8px;
  }
  .hora {
    width: 64px;
  }
  .num {
    width: 80px;
  }
  .acciones {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 10px;
  }
  .mal {
    font-size: 12.5px;
    color: var(--v2-rust);
  }
  .ok {
    font-size: 12.5px;
    color: var(--v2-moss);
  }
</style>
