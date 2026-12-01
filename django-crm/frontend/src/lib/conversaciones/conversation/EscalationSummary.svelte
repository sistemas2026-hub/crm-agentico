<script>
  /**
   * El resumen de por qué esto llegó a una persona: qué quiere el cliente, qué
   * hizo la IA, qué se le prometió y qué falta.
   *
   * Es presentación pura. Los textos los escribe el modelo al evaluar la
   * escalada y llegan ya armados en `resumenEscalada`; `hizoLaIA` sale de la
   * traza. Acá no se resume nada ni se vuelve a derivar: solo se dibuja.
   */
  import { TriangleAlert, CircleCheck, CircleX, ShieldCheck,
           ChevronDown, ChevronRight } from '@lucide/svelte';
  import { resumenRecogido } from '$lib/conversaciones/barra-lateral.svelte.js';
  import { hayMensajesDespues, quienYCuando, textoDelBoton }
    from '$lib/conversaciones/conversation/resumen-del-chat.js';

  let {
    resumenEscalada,
    hizoLaIA,
    /** EL BOTÓN DEL RESUMEN (01/12/2026). Sin `conversacionId` no se dibuja:
        la franja sigue sirviendo para leer aunque no se pueda pedir otro. */
    conversacionId = '',
    /** {resumen_en, resumen_por, resumen_origen}: cuándo y quién. */
    sello = null,
    /** La hora del último mensaje del CLIENTE, para decir si el resumen ya
        no cuenta todo. */
    ultimoMensajeCliente = null,
    /** Qué hacer cuando el motor guardó el resumen nuevo: la página recarga
        la conversación, y la franja se redibuja con él. */
    onResumido = () => {},
    /** Si la conversación espera a una persona y nadie se hizo cargo. Lo
        decide la página con estado-unico.js; acá solo pinta el rótulo en rojo
        (04/11/2026). Antes iba en rojo siempre --también cerrada, también
        con dueño--, y una alarma que suena siempre deja de serlo. */
    urgente = false
  } = $props();

  /* SE PUEDE RECOGER, y el estado dura entre conversaciones.
     Estos cuatro renglones ocupan un tercio de la altura util del hilo, y no
     hacen falta las dos veces: al abrir una conversacion se leen una vez para
     entender por que llego, y despues estorban a lo que se esta haciendo, que
     es la conversacion.

     Por que la preferencia se guarda y no arranca abierta siempre: quien
     trabaja un turno entero abre decenas de conversaciones, y volver a
     cerrarlo en cada una es la clase de friccion que hace que la pantalla se
     sienta en contra. Mismo criterio que la barra lateral, y por eso comparte
     su modulo.

     La linea de arriba sigue visible con el resumen recogido: dice CUANTOS
     datos hay debajo, asi que recoger no esconde que exista algo. */
  const recogido = $derived(resumenRecogido.valor);
  const conDato = $derived(resumenEscalada.filter((f) => f.texto).length);

  /* EL MOTIVO, EN EL RENGLON DE ARRIBA.
     La referencia (franja «WHY DEXTER ESCALATED») no esconde el motivo detras
     de un desplegable: lo dice en la misma linea que el rotulo, y deja el
     detalle para quien lo abra. Recoger tiene que ahorrar ALTURA, no ahorrar
     la respuesta.

     Se toma el renglon de menor `orden` que tenga texto --que es «que quiere»
     cuando el modelo lo escribio-- y NO se inventa nada si esta vacio: ahi el
     renglon queda con el rotulo solo, igual que antes. */
  const primera = $derived(
    resumenEscalada
      .filter((f) => f.texto)
      .sort((a, b) => (a.orden ?? 99) - (b.orden ?? 99))[0] ?? null
  );
  const motivo = $derived(primera?.texto ?? '');
  /* UNA CITA NO ES UN MOTIVO (04/11/2026). Sin resumen del modelo, «qué
     quiere» cae en el primer mensaje del cliente, y la franja mostraba
     «Por qué llegó acá · Hola»: un saludo presentado como la razón de la
     escalada. La página marca esa fila con `cita`, y entonces se dice lo que
     es. */
  const motivoEsCita = $derived(!!primera?.cita);

  /* HACER O ACTUALIZAR EL RESUMEN (01/12/2026). Hay resumen cuando el renglón
     de arriba tiene texto y NO es la cita del primer mensaje: esa cita es lo
     que la pantalla muestra justamente cuando falta. */
  const filaResumen = $derived(resumenEscalada.find((f) => f.orden === 0) ?? null);
  const hayResumen = $derived(!!filaResumen?.texto);
  const cuando = $derived(quienYCuando(sello, hayResumen));
  const desactualizado = $derived(
    hayResumen && hayMensajesDespues(sello?.resumen_en, ultimoMensajeCliente)
  );
  let preparando = $state(false);
  let errorResumen = $state('');

  async function prepararResumen() {
    if (preparando || !conversacionId) return;
    preparando = true;
    errorResumen = '';
    try {
      const resp = await fetch(`/api/conversaciones/${conversacionId}/resumen`, {
        method: 'POST'
      });
      const datos = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        errorResumen = datos.error || 'No se pudo preparar el resumen.';
        return;
      }
      await onResumido(datos);
    } catch {
      errorResumen = 'No se pudo contactar al servidor. Probá de nuevo.';
    } finally {
      preparando = false;
    }
  }

  /* «LE PROMETIMOS» EN DOS RENGLONES (01/12/2026). Es el mensaje entero que
     se le mandó al cliente; arriba de un resumen de tres frases, un párrafo
     de cinco renglones tapa lo que importa. Se corta y se abre a pedido. */
  const LARGO_PARA_CORTAR = 160;
  /** @type {Record<string, boolean>} */
  let abiertas = $state({});
</script>

  <button
    type="button"
    class="brief-toggle"
    onclick={() => resumenRecogido.alternar()}
    aria-expanded={!recogido}
    title={recogido ? 'Mostrar el resumen de la escalada' : 'Recoger el resumen'}
  >
    {#if recogido}<ChevronRight size={13} />{:else}<ChevronDown size={13} />{/if}
    <span class="brief-rotulo" class:brief-rotulo-urgente={urgente}>
      {recogido && motivo && motivoEsCita ? 'Primer mensaje del cliente' : 'Por qué llegó acá'}
    </span>
    <!-- Solo con el panel RECOGIDO. Abierto, el mismo texto esta tres
         renglones mas abajo con su rotulo: repetirlo no agrega nada y hace
         que la franja compita con la primera fila del detalle. -->
    {#if recogido && motivo}
      <span class="brief-motivo">{motivoEsCita ? `«${motivo}»` : motivo}</span>
    {/if}
    <span class="brief-cuenta">{conDato} de {resumenEscalada.length}</span>
  </button>

  <dl class="brief" class:brief-recogido={recogido}>
    {#each resumenEscalada as fila (fila.rotulo)}
      <div
        class="brief-fila"
        class:brief-sin-dato={!fila.texto}
        class:brief-primero={fila.orden === 0}
        style="order:{fila.orden}"
      >
        <dt>{fila.rotulo}</dt>
        <dd>
          {#if fila.texto}
            {#if fila.recortar && fila.texto.length > LARGO_PARA_CORTAR}
              <span class="brief-texto" class:brief-cortado={!abiertas[fila.rotulo]}>{fila.texto}</span>
              <button
                type="button"
                class="brief-ver"
                onclick={() => (abiertas[fila.rotulo] = !abiertas[fila.rotulo])}
              >{abiertas[fila.rotulo] ? 'ver menos' : 'ver más'}</button>
            {:else}
              {fila.texto}
            {/if}
            {#if fila.nota}<span class="brief-nota">— {fila.nota}</span>{/if}
          {:else if fila.alerta}
            <span class="brief-alerta"><TriangleAlert size={12} /> {fila.vacio}</span>
          {:else}
            <span class="brief-nada">{fila.vacio}</span>
          {/if}
        </dd>
      </div>
    {/each}

    <!-- Qué hizo la IA. Va después de "qué quiere" porque el orden en que
         alguien entiende un caso es ese: primero qué pedían, después qué se
         intentó. Y antes de "qué falta", que es lo que hay que hacer. -->
    <div class="brief-fila" style="order:{hayResumen ? 5 : 1}" class:brief-sin-dato={!hizoLaIA.length}>
      <dt>Qué hizo la IA</dt>
      <dd>
        {#if hizoLaIA.length === 0}
          <!-- No es lo mismo "no sabemos" que "no hizo nada". Esto ultimo se
               sabe con certeza --la traza esta vacia-- y le dice a quien
               toma el caso que arranca desde cero, sin ninguna medicion
               hecha. Ocultarlo perderia esa informacion. -->
          <span class="brief-nada">No consultó ningún sistema antes de derivar.</span>
        {:else}
          <ul class="hizo">
            {#each hizoLaIA as h (h.texto)}
              <li class="hizo-{h.estado}">
                {#if h.estado === 'ok'}
                  <CircleCheck size={13} style="color:var(--v2-moss);flex:none" />
                {:else if h.estado === 'bloqueo'}
                  <ShieldCheck size={13} style="color:var(--v2-clay);flex:none" />
                {:else}
                  <CircleX size={13} style="color:var(--v2-rust);flex:none" />
                {/if}
                <span>{h.texto}</span>
                {#if h.detalle}<span class="v2-muted">— {h.detalle}</span>{/if}
              </li>
            {/each}
          </ul>
        {/if}
      </dd>
    </div>
  </dl>

  {#if conversacionId}
    <!-- Fuera de la lista y visible aunque esté recogida (auditoría
         01/12/2026): recoger ahorra altura, no esconde el botón. -->
    <div class="brief-pie" class:brief-pie-recogido={recogido}>
        {#if cuando}
          <span class="brief-cuando">
            {cuando}
            {#if desactualizado}
              <span class="brief-desactualizado">El cliente escribió después.</span>
            {/if}
          </span>
        {:else}
          <span class="brief-cuando">Esta conversación no tiene resumen.</span>
        {/if}
        <button
          type="button"
          class="brief-boton"
          onclick={prepararResumen}
          disabled={preparando}
          aria-busy={preparando}
        >{textoDelBoton(hayResumen, preparando)}</button>
        {#if errorResumen}
          <span class="brief-error" role="alert">{errorResumen}</span>
        {/if}
    </div>
  {/if}

<style>
  /* EL PIE: quién y cuándo, y el botón (01/12/2026). Separado del último
     renglón por una línea: no es una respuesta más, es sobre el resumen. */
  .brief-pie {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px 12px;
    margin: 0 0 4px;
    padding: 6px 20px;
    border-bottom: 1px solid var(--bandeja-borde);
    background: var(--bandeja-superficie);
  }
  /* Recogida, el pie es un renglón: lo que se ahorra es el detalle. */
  .brief-pie.brief-pie-recogido {
    margin: 0;
    padding: 4px 20px;
  }
  .brief-cuando {
    flex: 1 1 14rem;
    color: var(--bandeja-texto-2);
    font-size: 11.5px;
  }
  .brief-desactualizado {
    margin-left: 4px;
    color: var(--bandeja-error);
    font-weight: 600;
  }
  .brief-boton {
    flex: none;
    padding: 4px 12px;
    border: 1px solid var(--v2-line);
    border-radius: var(--bandeja-radio-sm);
    background: var(--bandeja-superficie);
    color: var(--v2-ink);
    font: inherit;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
  }
  .brief-boton:hover:not(:disabled) {
    background: var(--bandeja-superficie-suave);
  }
  .brief-boton:disabled {
    cursor: progress;
    opacity: 0.7;
  }
  .brief-error {
    flex: 1 1 100%;
    color: var(--bandeja-error);
    font-size: 11.5px;
  }
  /* Dos renglones y «ver más». */
  .brief-cortado {
    display: -webkit-box;
    -webkit-line-clamp: 2;
    line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
  }
  .brief-ver {
    padding: 0;
    border: 0;
    background: none;
    color: var(--bandeja-texto-2);
    font: inherit;
    font-size: 11.5px;
    text-decoration: underline;
    cursor: pointer;
  }
  /* LA FRANJA. En la referencia es una fila de 34px sobre blanco, con filete
     abajo: un rotulo rojo en ficha, el motivo en texto llano al lado, y los
     datos tecnicos a la derecha en mono. No es una tarjeta ni un aviso -- el
     aviso de escalada es otro, y dos fondos de alerta seguidos se anulan. */
  .brief-toggle {
    display: flex;
    align-items: center;
    gap: 8px;
    width: 100%;
    padding: 6px 20px;
    border: 0;
    border-bottom: 1px solid var(--bandeja-borde);
    background: var(--bandeja-superficie);
    font-family: var(--bandeja-sans);
    font-size: 11.5px;
    color: var(--bandeja-texto-2);
    cursor: pointer;
    text-align: left;
  }
  .brief-toggle:hover {
    background: var(--bandeja-superficie-suave);
  }
  .brief-toggle :global(svg) {
    flex: none;
    color: var(--bandeja-texto-3);
  }
  /* EL RÓTULO, ESCRITO NORMAL Y EN GRIS (04/11/2026). Iba en ficha roja
     siempre, en mono y versalita: también con la conversación cerrada o ya
     tomada, donde no hay nada que alarmar. El rojo queda para cuando espera a
     una persona y nadie se hizo cargo, que es lo que `urgente` dice. */
  .brief-rotulo {
    flex: none;
    padding: 1px 0;
    font-family: var(--bandeja-sans);
    font-size: var(--bandeja-rotulo-tam);
    font-weight: 600;
    color: var(--bandeja-texto-2);
  }
  .brief-rotulo-urgente {
    padding: 1px 8px;
    border: 1px solid var(--bandeja-error-borde);
    border-radius: var(--bandeja-radio-sm);
    background: var(--bandeja-error-fondo);
    color: var(--bandeja-error);
  }
  /* El motivo en un renglon. Se recorta y no envuelve: la franja tiene que
     medir lo mismo con un motivo de seis palabras que con uno de sesenta --
     ese es el punto de recoger. Entero se lee al abrir. */
  .brief-motivo {
    min-width: 0;
    flex: 1 1 auto;
    color: var(--bandeja-texto);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  /* A la derecha y en cifras: es el dato que dice si vale la pena abrirlo. */
  /* Una cifra, no un dato a comparar: Barlow tabular (04/11/2026). */
  .brief-cuenta {
    margin-left: auto;
    flex: none;
    font-family: var(--bandeja-titulo);
    font-size: 12px;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    color: var(--bandeja-texto-3);
  }


  /* ── qué pasó acá ───────────────────────────────────────────────────────
     Rótulo a la izquierda, texto a la derecha: se leen los cuatro rótulos en
     vertical de un vistazo y se entra al que interesa. Con el texto debajo
     del rótulo habría que recorrer ocho renglones para lo mismo. */
  /* RECOGIDO. La regla va DESPUES de '.brief' y repite la clase
     ('.brief.brief-recogido') por dos motivos, y el segundo es el que
     importa: en un <style> de Svelte el orden ES especificidad entre
     selectores de la misma fuerza. La primera version puso
     '.brief-recogido { display: none }' ANTES de '.brief { display: flex }'
     y perdia siempre -- el panel nunca se recogia, aunque la flecha cambiara.
     Visto en produccion el 22/09/2026.

     Repetir la clase lo vuelve inmune a que alguien reordene el archivo
     despues; depender del orden es dejar una trampa para el proximo.

     'display:none' y no altura cero: con altura cero los cuatro renglones
     siguen en el arbol de accesibilidad y un lector de pantalla los lee
     igual, que es justo lo contrario de recoger. */
  .brief.brief-recogido {
    display: none;
  }

  .brief {
    margin: 0 0 4px;
    padding: 10px 20px;
    display: flex;
    flex-direction: column;
    gap: 6px;
    background: var(--v2-ember-soft);
    border-radius: 7px;
    font-size: 12.5px;
    line-height: 1.45;
  }
  .brief-fila {
    display: grid;
    grid-template-columns: 8.5rem 1fr;
    gap: 10px;
    align-items: baseline;
  }
  /* LOS RÓTULOS SON RÓTULOS, NO TEXTO.
     Estaban a 11px con peso 650 en la misma familia que la respuesta, así que
     las cuatro preguntas pesaban casi tanto como sus cuatro respuestas y el
     bloque se leía como ocho cosas en vez de cuatro. La referencia usa mono
     de 9,5-10px en versalita para todo lo que rotula, y es la misma forma que
     ya tienen `.panel-titulo` en la columna de contexto y `.autor` en el hilo.
     Acá era el único rótulo de la Bandeja que no la usaba. */
  /* 04/11/2026: la diferencia de peso con la respuesta se sostiene con el
     gris y el tamaño, escrito normal; la versalita en mono que decía este
     comentario se fue de todos los rótulos de la Bandeja. */
  .brief dt {
    color: var(--bandeja-texto-2);
    font-family: var(--bandeja-sans);
    font-size: var(--bandeja-rotulo-tam);
    font-weight: 400;
  }
  .brief dd {
    margin: 0;
    color: var(--v2-ink);
  }
  /* El bloque era una sola masa rosa donde promesa, acciones y estado se
     fundian. El fondo de alerta se queda arriba, en el aviso de escalada, que
     es lo unico que de verdad alerta; el resumen pasa a tarjeta neutra con los
     renglones separados por una linea, para que el ojo encuentre cada
     pregunta sin leerlas todas. */
  .brief {
    background: var(--v2-card);
    border: 1px solid var(--v2-line);
  }
  /* El orden en que alguien entiende un caso: que pide, que se intento, que
     se le dijo, que queda. 'Que hizo la IA' sale de un bloque aparte --viene
     de la traza, no de los textos del modelo-- asi que cada renglon lleva su
     posicion como dato y no por el lugar que ocupa en el marcado. */
  .brief {
    display: flex;
    flex-direction: column;
  }

  /* Con 'order' el orden visual no es el del DOM, asi que un selector de
     hermano adyacente pondria la linea entre los renglones equivocados. Se
     usa gap y un borde en todos menos el primero VISUAL, marcado por dato. */
  .brief {
    gap: 7px;
  }

  /* EL RESUMEN CEDE ALTURA ANTES QUE EL HILO.
     'Qué quiere' imprime el mensaje del cliente entero y sin resumir (es el
     punto: "lo que escribió, sin resumir"), así que este bloque crece sin
     techo. Medido el 21/09/2026 a 390x844: el resumen se llevaba 224px y al
     hilo le quedaban 28 -- ni un mensaje completo en pantalla. A 1024x768,
     175px contra 121.
     La causa es de flex, no de contenido: el resumen no podía encogerse
     (`min-height: auto` = min-content) y el hilo tiene `flex-basis: 0`, así que
     toda la falta de espacio caía del lado del hilo. Con `min-height: 0` el
     resumen sí encoge, y con su propio scroll no se pierde nada: sigue entero,
     se lee bajando. El piso del hilo lo pone `.hilo { min-height }`. */
  .brief {
    min-height: 0;
    overflow-y: auto;
  }

  /* DENSIDAD.
     Medido el 21/09/2026: 157px a 1440 y 224 a 390, contra los 38px que ocupa
     la franja equivalente en la referencia. No se saca información --las
     cuatro preguntas siguen enteras-- se saca AIRE: el separador por fila deja
     de ser una línea con 7px de padding y pasa a ser 5px de espacio, el
     interlineado baja de 1,45 a 1,35 y el texto a 11,5px, que es el tamaño con
     el que la referencia escribe el motivo de la escalada.

     La grilla de 8,5rem se queda: es lo que alinea las cuatro respuestas en
     una columna y deja leer los cuatro rótulos en vertical de un vistazo, que
     era el motivo de usar grilla. */
  .brief {
    gap: 5px;
    padding: 8px 20px;
    font-size: 11.5px;
    line-height: 1.35;
  }

  .brief-fila:not(.brief-primero) {
    padding-top: 5px;
  }
  /* Un renglon sin dato no puede pesar lo mismo que uno con dato: se ve, para
     que las cuatro preguntas esten siempre, pero no compite. */
  .brief-nada {
    color: var(--v2-slate);
    font-style: italic;
  }
  .brief-alerta {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    color: var(--v2-clay);
    font-weight: 600;
  }
  .brief-nota {
    color: var(--v2-slate);
    font-size: 11px;
  }

  .hizo {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 3px;
  }
  .hizo li {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  /* Lo que se freno o fallo se lee distinto de lo que corrio bien, y no solo
     por el color: tambien por el peso y por el icono. */
  .hizo-bloqueo span:first-of-type {
    color: var(--v2-clay);
    font-weight: 600;
  }
  .hizo-error span:first-of-type {
    color: var(--v2-rust);
    font-weight: 600;
  }
  @media (max-width: 640px) {
    /* En pantalla chica el rótulo de 8.5rem deja al texto en una columna
       inservible: pasan a apilarse. */
    .brief-fila {
      grid-template-columns: 1fr;
      gap: 1px;
    }
  }
</style>
