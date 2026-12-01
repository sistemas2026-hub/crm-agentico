<script>
  /**
   * Bandeja de conversaciones — la mesa de trabajo.
   *
   * TRES COLUMNAS, NO DOS PANTALLAS
   * Antes esto eran dos rutas separadas: una lista, y al hacer clic, una
   * pantalla aparte. Atender una bandeja no funciona asi: se entra, se
   * contesta, se pasa a la siguiente. Con dos pantallas cada salto cuesta un
   * "volver" y se pierde de vista que mas hay esperando.
   *
   * Por eso la lista vive en el layout y acompaña siempre:
   *   izquierda   quienes escribieron (esta columna)
   *   centro      la conversacion abierta            -> [id]/+page.svelte
   *   derecha     el ticket, el proceso, la documentacion   -> idem
   *
   * Las URLs no cambian: /conversaciones/<id> sigue siendo un enlace que se
   * puede compartir y abrir directo.
   *
   * COMO SE LEE  (la regla de v2.css: ember marca lo que te necesita o
   * aquello sobre lo que podes actuar, nunca cromo)
   *   Sin atender   escalada y NADIE del equipo escribio todavia. Es el unico
   *                 estado que pide algo, y el unico con ember.
   *   En curso      escalada y ya contestada por una persona. Sigue abierta
   *                 pero no espera a nadie -> clay, quieto.
   *   (sin marca)   el bot la esta resolviendo solo. Es el caso normal: una
   *                 pildora por fila para decir "todo bien" es ruido.
   *
   * Las pestanas, el buscador y el filtro trabajan sobre lo ya cargado: la
   * bandeja entra en una pagina y filtrar del lado del cliente es instantaneo,
   * sin un viaje de red por cada clic. La UNICA excepcion es «En mensajes»
   * (11/11/2026): con 3 letras o mas el buscador ademas le pregunta al motor
   * por el contenido de todos los mensajes, que la cola no tiene cargado.
   */
  import { untrack } from 'svelte';
  import { page } from '$app/state';
  import { invalidate } from '$app/navigation';
  // El sistema visual de la Bandeja. Todo cuelga de `.bandeja`, que es la
  // clase de la mesa de abajo: cubre las tres columnas y la conversación
  // abierta, y no puede alcanzar ninguna otra ruta del CRM.
  import '$lib/conversaciones/estilos/bandeja.css';
  import { pendiente, resuelta } from '$lib/conversaciones/estado.js';
  import { ordenar, tramoEspera, esperaMaximaDe } from '$lib/conversaciones/cola/ordenamiento.js';
  import { deLaPestana, contarPestanas, titularDeCola } from '$lib/conversaciones/cola/pestanas.js';
  import { intencionDelEnlace, deLaBanda } from '$lib/conversaciones/cola/enlace.js';
  import { hayQueRecargar } from '$lib/conversaciones/cola/sondeo.js';
  import { rotuloDe } from '$lib/conversaciones/rotulos.js';
  import CargaEquipo from '$lib/conversaciones/cola/CargaEquipo.svelte';
  import { restanteDeVentana } from '$lib/conversaciones/ventana.js';
  import { saludDelCanal } from '$lib/conversaciones/canal.js';
  import { barra, alternar } from '$lib/conversaciones/barra-lateral.svelte.js';
  import { PanelLeftClose, PanelLeftOpen } from '@lucide/svelte';
  import QueueTabs from '$lib/conversaciones/cola/QueueTabs.svelte';
  import QueueSearch from '$lib/conversaciones/cola/QueueSearch.svelte';
  import QueueFilters from '$lib/conversaciones/cola/QueueFilters.svelte';
  import ConversationList from '$lib/conversaciones/cola/ConversationList.svelte';
  import {
    crearBuscadorMensajes,
    resultadosDeLaVista,
    SIN_BUSQUEDA
  } from '$lib/conversaciones/busqueda-mensajes.js';
  import { noLeidosVisibles } from '$lib/conversaciones/lectura.js';
  import { contarEtiquetas, tieneEtiqueta } from '$lib/conversaciones/etiquetas.js';

  /** @type {{ data: any, children: import('svelte').Snippet }} */
  let { data, children } = $props();

  /* Los módulos de la barra de consola. Rutas REALES del CRM, las cuatro con
     las que se trabaja un turno de atención. No es la barra lateral entera:
     poner los veinte destinos acá arriba sería mudarla, no reemplazarla. */
  const MODULOS = [
    { href: '/conversaciones', label: 'Conversaciones' },
    { href: '/tickets', label: 'Tickets' },
    { href: '/asistente', label: 'Asistente' },
    { href: '/agentes', label: 'Agentes' }
  ];

  let conversaciones = $derived(data.conversaciones ?? []);
  /* El plazo de toma que definió la empresa, en minutos. Viene con la cola
     --es uno solo para todas-- y 0 significa que no hay objetivo definido:
     entonces no se dibuja ninguna cuenta regresiva. Ver
     TenantConfig.sla_toma_minutos y lib/conversaciones/sla.js. */
  let slaToma = $derived(Number(data.sla_toma_minutos) || 0);

  /* Si el canal de WhatsApp está funcionando, medido sobre los acuses que
     volvieron. El veredicto vive en `canal.js` con sus pruebas: acá sólo se
     dibuja. Ver ahí por qué se miden los acuses y no la tasa de error. */
  let canal = $derived(saludDelCanal(data.canal_whatsapp));
  let abierta = $derived(page.params.id ?? null);

  // Sondeo: mientras esta pestaña esta abierta, revisa cada pocos segundos
  // si hay algo nuevo (un chat que nadie tenia, un mensaje que cambio el
  // "ultimo_mensaje" de una fila) -- para cuando WhatsApp real este
  // integrado y un cliente escriba sin que nadie tenga que recargar. Solo
  // si la pestaña esta visible: una de fondo no gasta pedidos al motor.
  // Todavia no hay WebSocket, esto es sondeo simple.
  //
  // El intervalo NO alcanza solo: si la pestaña estuvo de fondo (otra
  // pestaña, otra app), el intervalo de 8s puede haber estado corriendo
  // igual pero cada disparo se descartaba por el chequeo de arriba -- al
  // volver, el proximo disparo real puede tardar hasta 8s mas (y los
  // navegadores frenan los timers de pestañas de fondo, asi que puede ser
  // bastante mas). El listener de 'visibilitychange' sondea AL INSTANTE
  // apenas la pestaña vuelve a estar visible, en vez de esperar al proximo
  // tick -- confirmado en vivo (agosto 2026): sin esto, dos pestañas
  // (conversaciones + simulador) no mostraban el mensaje nuevo en minutos.
  //
  // PRIMERO LA MARCA, DESPUÉS LA COLA (01/12/2026). Medido en producción: la
  // cola entera son 373 KB (268 chats) y tardaba 1 s o 27 s según cuán
  // ocupado estuviera el motor; pedirla cada 8 s por pestaña era la mayor
  // parte de lo que el motor atendía. Ahora cada vuelta pide solo la marca
  // (`/api/conversaciones/marca`, una línea) y recarga únicamente si cambió
  // (`hayQueRecargar`, que ante cualquier duda recarga como antes). Y de a
  // una: si una vuelta no volvió, la siguiente no se apila encima.
  $effect(() => {
    let enCamino = false;
    async function revisar() {
      if (document.visibilityState !== 'visible' || enCamino) return;
      enCamino = true;
      try {
        /** @type {{ marca?: string | null } | null} */
        let respuesta = null;
        try {
          const r = await fetch('/api/conversaciones/marca');
          if (r.ok) respuesta = await r.json();
        } catch {
          // Sin red: `respuesta` queda en null y se recarga como siempre.
        }
        if (hayQueRecargar(data.marca ?? null, respuesta)) await invalidate('app:conversaciones');
      } finally {
        enCamino = false;
      }
    }
    const intervalo = setInterval(revisar, 8000);
    // Dos señales, no una: 'visibilitychange' no siempre alcanza (algunos
    // navegadores/arreglos de ventana no la disparan de forma confiable
    // segun como se cambia de pestaña o ventana). 'focus' de la ventana es
    // una segunda red -- entre las dos, es dificil que ninguna dispare al
    // volver.
    const alVolver = () => {
      revisar();
    };
    document.addEventListener('visibilitychange', alVolver);
    window.addEventListener('focus', alVolver);
    return () => {
      clearInterval(intervalo);
      document.removeEventListener('visibilitychange', alVolver);
      window.removeEventListener('focus', alVolver);
    };
  });


  // pendiente / resuelta / enAtencion viven en $lib/conversaciones/estado.js:
  // el indice necesita el mismo criterio y una copia ya se desincronizo
  // una vez (la cabecera decia 41 y el panel vacio 44, el 07/09/2026).


  // 'por-atender' de entrada: es a lo que se viene. Antes abria en "Todas",
  // que es la vista en la que un caso urgente se ve exactamente igual que uno
  // de hace un mes ya resuelto.
  let filtro = $state('por-atender');
  let busqueda = $state('');

  /* BUSCAR EN LOS MENSAJES (11/11/2026). El filtro de `visibles` sigue
     siendo local e instantáneo, y solo ve el último mensaje de cada chat
     cargado. Con 3 letras o más se pregunta ADEMÁS al motor por el contenido
     de todos los mensajes, 300 ms después de la última tecla y cancelando el
     pedido anterior. Va por la ruta del servidor (/api/conversaciones/buscar),
     que pone la empresa de la sesión. Ver lib/conversaciones/busqueda-mensajes.js.
     La vista de canales viaja con la búsqueda y la base filtra antes de
     cortar en 30 (11/11/2026, auditoría H2); cambiarla repite la búsqueda. */
  let busquedaMensajes = $state(
    /** @type {import('$lib/conversaciones/busqueda-mensajes.js').EstadoBusqueda} */ ({ ...SIN_BUSQUEDA })
  );
  const buscadorMensajes = crearBuscadorMensajes({
    buscar: async (q, signal, vistaPedida) => {
      const resp = await fetch(
        `/api/conversaciones/buscar?q=${encodeURIComponent(q)}&vista=${encodeURIComponent(vistaPedida)}`,
        { signal }
      );
      const datos = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(datos?.error || 'el asistente no contestó');
      return datos;
    },
    alCambiar: (e) => (busquedaMensajes = e)
  });
  $effect(() => {
    buscadorMensajes.pedir(busqueda, vista);
  });
  $effect(() => () => buscadorMensajes.cancelar());

  /* El logo de la empresa se cargó pero el archivo no se pudo mostrar. No es
     lo mismo que no tener logo: acá SÍ hay una URL y falló. Se separa para
     que el respaldo de texto cubra los dos casos sin dibujar una imagen rota
     donde está la única salida de la consola. */
  let logoRoto = $state(false);
  /* Que canales se ven. Por defecto SOLO los reales: el simulador, el
     asistente interno y las baterias escriben en las mismas tablas, y mezclar
     una prueba de hace dos horas con un cliente esperando hace que la cola
     deje de servir para trabajar. El motor marca cada fila con
     'canal_operativo' (canal.REALES); aca no hay una lista de canales. */
  let vista = $state('operativo');
  /** '' = todos. Filtra por el motivo por el que el asistente escalo. */
  let motivo = $state('');
  /** Escalada no es un estado paralelo a los otros: una conversacion escalada
      esta ADEMAS por atender, o en atencion, o resuelta. Por eso es un filtro
      que se cruza con la pestaña, y no una quinta pestaña. */
  let soloEscaladas = $state(false);
  /* «No leídas» y la etiqueta del equipo (11/11/2026). Los dos se cruzan con
     la pestaña, como «Solo escaladas» y el motivo. */
  let soloNoLeidas = $state(false);
  /** '' = todas. La clave de una etiqueta del equipo. */
  let etiqueta = $state('');
  /** El catálogo [{clave, nombre, color}], uno solo para la empresa. */
  let catalogoEtiquetas = $derived(data.etiquetas_del_equipo ?? []);
  /* El panel de carga del equipo y el filtro por persona (29/10/2026). */
  const esAdmin = $derived(data.yo?.rol === 'ADMIN');
  let verCarga = $state(false);
  let filtroOperador = $state(/** @type {string|null} */ (null));
  /* «Mi área» (T22, 30/10/2026): lo que se escaló al área de quien mira.
     El área se pide UNA vez al montar (/api/bandeja/mi-area) y no en el load,
     que se repite cada 8 s: resolverla exige la lista del equipo. */
  let soloMiArea = $state(false);
  let miArea = $state(/** @type {string|null} */ (null));
  $effect(() => {
    fetch('/api/bandeja/mi-area')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => (miArea = d?.area || null))
      .catch(() => (miArea = null));
  });
  /** Ver ORDENES y ORDEN_POR_PESTANA. Arranca con el de 'Por atender', que es
      la pestaña con la que abre la bandeja. */
  let orden = $state('recomendado');

  /* LA BASE DE TODA CUENTA. Hasta el 26/09/2026 la lista se filtraba por
     'canal_operativo' pero la cabecera y las pestañas contaban sobre TODO:
     la misma pantalla decia "N por atender" arriba y mostraba otra cosa
     abajo -- el mismo defecto que estado.js documenta del 07/09, esta vez
     por canal, y con 294 corridas de laboratorio viviendo en produccion.
     Regla de FASE_0B: si 'canal_operativo' falta, no se esconde nada. */
  let base = $derived.by(() => {
    if (vista === 'todos') return conversaciones;
    const operativo = vista === 'operativo';
    return conversaciones.filter((/** @type {any} */ c) =>
      c.canal_operativo === undefined ? true : c.canal_operativo === operativo);
  });

  let pendientes = $derived(base.filter(pendiente).length);

  /* Cuántas abiertas se escalaron al área de quien mira (T22). */
  const cuantasMiArea = $derived(
    miArea
      ? base.filter((/** @type {any} */ c) =>
          [c, ...(c.abiertas || [])].some(
            (/** @type {any} */ x) => x.area_destino === miArea && x.estado !== 'cerrada')).length
      : 0
  );

  /* INDICADORES DE LA BARRA DE CONSOLA.
     La referencia pone arriba el estado del sistema: SLA de entrada, espera
     máxima, poller, latencia. Acá se calculan los que salen de datos que ya
     están cargados -- no hay ninguna llamada nueva ni ningún número fabricado.

     `esperaMaxima`  el mayor `horasEsperando()` entre las que de verdad
                     esperan. Es el mismo cálculo con el que la cola ordena,
                     así que la barra y la lista no pueden decir cosas
                     distintas.
     `sondeadoEn`    cuándo se leyó la cola por última vez. El layout se
                     invalida cada 8s, así que este número dice si lo que se
                     está mirando es de hace un momento o de hace un rato --
                     que es lo que un operador necesita saber de una consola. */
  /* Sin el legado: ver esperaMaximaDe en ordenamiento.js. */
  let esperaMaxima = $derived(esperaMaximaDe(base));

  const enHoras = (/** @type {number|null} */ h) => {
    if (h === null) return '—';
    if (h < 1) return `${Math.max(1, Math.round(h * 60))}m`;
    if (h < 48) return `${Math.round(h)}h`;
    return `${Math.round(h / 24)}d`;
  };

  /* EL REPARTO DEL TRABAJO, para la barra de estado de abajo.
     Quién está llevando cada conversación ahora mismo. `control` lo decide el
     motor (control_efectivo, B3.3b) y acá sólo se cuenta -- esta pantalla no
     vuelve a deducir quién la lleva. "Sin dueño" son las que están en manos
     de una persona pero que todavía no tomó nadie: es el número que dice si
     la cola se está quedando sin atender. */
  /* Cada fila es un CHAT (21/10/2026): lo lleva una persona si CUALQUIERA de
     sus abiertas está en manos de personas, no solo la que lo representa. */
  /* OJO (04/11/2026): lo de arriba es la intención, no lo que llega. El
     listado (`GET /conversaciones`, api.py) NO manda `control_efectivo`: solo
     el detalle de una conversación lo trae. Lo que se cuenta es la columna
     cruda `control`, y en una legada (relevo_version = 0) el control efectivo
     sale de otras dos columnas. No se deduce acá -- sería reimplementar
     control.py en la pantalla --: el arreglo es que el motor lo proyecte en
     el listado, y entonces esto pasa a `x.control_efectivo ?? x.control`. */
  const abiertasDe = (/** @type {any} */ c) =>
    [c, ...(c.abiertas || [])].filter((/** @type {any} */ x) => x.estado !== 'cerrada');
  const enManosDePersonas = (/** @type {any} */ c) =>
    abiertasDe(c).some((/** @type {any} */ x) => x.control === 'humano');
  let llevaIA = $derived(
    base.filter((/** @type {any} */ c) => !resuelta(c) && !enManosDePersonas(c)).length
  );
  let llevaHumano = $derived(
    base.filter((/** @type {any} */ c) => !resuelta(c) && enManosDePersonas(c)).length
  );
  let sinDueno = $derived(
    base.filter((/** @type {any} */ c) =>
      abiertasDe(c).some((/** @type {any} */ x) => x.control === 'humano' && !x.asignada_a_usuario_id)
    ).length
  );

  // El numero que de verdad duele. Va en la cabecera al lado del total
  // porque "44 por atender" no dice nada si 20 llevan mas de una semana.
  let criticas = $derived(
    base.filter((/** @type {any} */ c) => tramoEspera(c) === 'critico').length
  );

  // --- por donde empezar ----------------------------------------------------
  // El orden vive en $lib/conversaciones/cola/ordenamiento.js -- las MISMAS
  // funciones que se importan acá, no una copia. De ahí depende D18 (que una
  // escalada nueva sin dueño no quede enterrada detrás de las viejas) y es lo
  // único de esta pantalla que puede romperse sin que se note mirándola: una
  // lista mal ordenada se ve perfecta. El harness no compila .svelte, así que
  // sin extraerlas no había forma de ponerles una guarda.

  // Cada cuanto se recalcula "activa". El sondeo de la lista ya corre cada 8s
  // e invalida el load, asi que la posicion se reordena sola; esto es solo
  // para que el punto se APAGUE sin depender de que llegue algo nuevo.
  let ahora = $state(Date.now());
  $effect(() => {
    const i = setInterval(() => (ahora = Date.now()), 20000);
    return () => clearInterval(i);
  });

  /* Hace cuánto se leyó la cola, para la barra de consola y la de estado.
     Va DESPUÉS de `ahora` y no antes: `$derived` se evalúa perezoso, así que
     en ejecución funcionaba igual, pero leer una variable declarada más abajo
     es una zona muerta esperando a que alguien mueva una línea. svelte-check
     lo marcó como error y tenía razón. */
  let sondeoHaceSegundos = $derived(
    data.sondeadoEn
      ? Math.max(0, Math.round((ahora - new Date(data.sondeadoEn).getTime()) / 1000))
      : null
  );


  // tramoEspera vive en ordenamiento.js, con el legado aparte.

  /* Lo que le queda a la ventana de 24 h de cada fila: lo que mandó el motor
     menos lo que pasó desde que se leyó la cola (lib/conversaciones/ventana.js).
     Usa el mismo reloj de 20 s que el resto de la lista. */
  const ventanaDe = (/** @type {any} */ c) =>
    restanteDeVentana(c.ventana_whatsapp, data.sondeadoEn, ahora);

  // Se dibuja en QueueFilters pero se declara acá, al lado de
  // ORDEN_POR_PESTANA: ese mapa apunta a estos mismos ids, y separarlos
  // dejaría la correspondencia repartida en dos archivos sin nada que la
  // mantenga junta.
  /* Rótulos cortos: el selector se dibuja al ancho de su opción MÁS LARGA, y
     "Más reciente creación" lo estiraba a 216px en una columna de 304 -- o sea
     que una sola palabra de más obligaba a los filtros a ocupar dos renglones.
     Los ids no cambian: `ORDEN_POR_PESTANA` y `ordenamiento.js` siguen
     apuntando a los mismos cuatro. */
  const ORDENES = [
    { id: 'actividad', label: 'Actividad' },
    { id: 'recomendado', label: 'Recomendado' },
    { id: 'espera', label: 'Mayor espera' },
    { id: 'creacion', label: 'Más recientes' }
  ];

  // Cada pestaña arranca con el orden que le corresponde POR LO QUE ES.
  //
  //   Por atender   decide a quien atender primero -> prioridad
  //   En atencion   es trabajo en curso            -> lo ultimo que se movio
  //   Resueltas     es un archivo                  -> lo ultimo cerrado
  //   Todas         es "que esta pasando ahora"    -> actividad
  //
  // Todas ordenaba por prioridad, y eso la hacia inutil para vigilar: un
  // mensaje que acababa de entrar quedaba en la posicion 40 de 169, detras de
  // las 39 que esperan a alguien. Medido el 07/09/2026 con un mensaje real.
  //
  // Lleva la IA (04/11/2026) es "que pasa sin nosotros": Todas sin lo que ya
  // tiene dueño o esta cerrado -> actividad, por el mismo motivo.
  const ORDEN_POR_PESTANA = {
    'por-atender': 'recomendado',
    'en-atencion': 'actividad',
    'lleva-ia': 'actividad',
    resueltas: 'creacion',
    todas: 'actividad'
  };

  /** Cuando se cambia de pestaña, el orden vuelve al que le toca -- salvo que
      la persona haya elegido uno a mano, que manda hasta que se cambie de
      pestaña otra vez. */
  let ordenElegido = $state(false);
  function irA(/** @type {string} */ id) {
    filtro = id;
    ordenElegido = false;
    orden = ORDEN_POR_PESTANA[id] ?? 'actividad';
  }

  /* EL ENLACE CON INTENCIÓN (12/11/2026, auditoría del menú §4 ítem 13).
     `/conversaciones?pestana=…` abre esa pestaña, o «Todos» filtrado por una
     banda del motor (lib/conversaciones/cola/enlace.js dice qué valores se
     aceptan y por qué). Se aplica cuando CAMBIA el valor de la URL, no en
     cada sondeo: el $derived es un texto, así que la invalidación de cada
     8 s no lo vuelve a disparar y no le pisa la pestaña a quien ya eligió
     otra. Abrir una conversación cambia la URL y quita el parámetro: no se
     aplica nada, y lo que la persona eligió se queda. */
  let bandaDelEnlace = $state(/** @type {number|null} */ (null));
  let etiquetaBanda = $state('');
  const pedidoDelEnlace = $derived(page.url.searchParams.get('pestana') ?? '');
  $effect(() => {
    if (!pedidoDelEnlace) return;
    const intencion = untrack(() => intencionDelEnlace(page.url.searchParams));
    if (!intencion) return;
    untrack(() => {
      irA(intencion.pestana);
      bandaDelEnlace = intencion.banda;
      etiquetaBanda = intencion.etiqueta;
    });
  });

  // Los motivos que de verdad hay en la bandeja, no una lista fija: los
  // declara cada empresa en su config, y una lista hardcodeada aca dejaria
  // de coincidir en cuanto alguien agregue uno.
  // Se cuentan sobre la PESTAÑA actual, no sobre todo: estando en "Resueltas",
  // unos chips que cuentan las que estan por atender ofrecen filtros que no
  // devuelven nada.
  // El predicado de cada pestaña vive en cola/pestanas.js (04/11/2026): esta
  // cuenta y `visibles` usaban la misma cadena de ternarios escrita dos veces.
  let motivos = $derived.by(() => {
    const cuenta = new Map();
    for (const c of deLaPestana(base, filtro)) {
      if (!c.motivo_escalamiento) continue;
      cuenta.set(c.motivo_escalamiento, (cuenta.get(c.motivo_escalamiento) ?? 0) + 1);
    }
    /* El elegido se queda aunque en esta pestaña cuente 0: un filtro activo
       que no se ve es la forma mas rapida de creer que la bandeja esta vacia,
       y sin su chip no hay donde tocar para sacarlo. */
    if (motivo && !cuenta.has(motivo)) cuenta.set(motivo, 0);
    return [...cuenta.entries()].sort((a, b) => b[1] - a[1]);
  });

  /* Lo que muestran los dos filtros nuevos, contado sobre la PESTAÑA actual
     por lo mismo que los motivos (11/11/2026). */
  /* «No leídas» cuenta lo que la fila MUESTRA (H5, 11/11/2026): solo chats
     con una persona en el caso. Contar los que lleva la IA daría un filtro con
     cifra que, puesto, lista filas sin ningún número a la vista. */
  let nNoLeidas = $derived(deLaPestana(base, filtro).filter((c) => noLeidosVisibles(c) > 0).length);
  let etiquetasCola = $derived(contarEtiquetas(deLaPestana(base, filtro), catalogoEtiquetas, etiqueta));

  /* Los chips de motivo ya no se recortan a cuatro con un «+N más»
     (04/11/2026): van todos en una tira que se desplaza de costado, en un solo
     renglón. Ver QueueFilters. */

  // La palabra de la empresa si la tiene (lib/conversaciones/rotulos.js).
  const motivoLabel = (/** @type {string} */ m) => rotuloDe(m, data.rotulos);

  // Los estados, en el orden en que transcurre un caso. Para una conversacion
  // se excluyen entre si; un CHAT con dos abiertas cuenta en la pestaña de
  // cada una (contrato §4.5, regla 2), asi que la suma puede pasar del total
  // -- y QueueTabs lo dice cuando pasa.
  // La pestaña de las que el bot lleva solo se habia quitado por "no ser un
  // estado de atencion sino su ausencia". Vuelve el 04/11/2026 como «Lleva la
  // IA», despues de «En atención»: sin ella los números no cerraban, y una
  // cuenta que no cierra hace desconfiar de todas.
  /* Los números cuentan CHATS, no conversaciones (21/10/2026, D7): un número
     que escribió tres veces es una fila. El Centro de mando sigue contando
     conversaciones; por eso cada bloque lo dice al pasar el cursor. */
  const CUENTA_CHATS = 'Cuenta chats: todas las conversaciones de un mismo número son una fila';
  /* «Lleva la IA» (04/11/2026): los abiertos que nadie pidió ni tomó. Sin
     ella las cuatro de antes no sumaban el total -- 20 + 2 + 17 sobre 50 --
     y los 11 que faltaban solo se veían mezclados en «Todos». */
  let cuenta = $derived(contarPestanas(base));
  let pestanas = $derived([
    { id: 'por-atender', label: 'Por atender', n: cuenta.n['por-atender'], titulo: CUENTA_CHATS },
    { id: 'en-atencion', label: 'En atención', n: cuenta.n['en-atencion'], titulo: CUENTA_CHATS },
    { id: 'lleva-ia', label: 'Lleva la IA', n: cuenta.n['lleva-ia'],
      titulo: 'Chats abiertos que la IA contesta sola: nadie los pidió ni los tomó' },
    { id: 'resueltas', label: 'Resueltas', n: cuenta.n.resueltas,
      titulo: CUENTA_CHATS + (data.cerradas_dias ? `. Solo las de los últimos ${data.cerradas_dias} días` : '') },
    { id: 'todas', label: 'Todos', n: cuenta.n.todas, titulo: CUENTA_CHATS }
  ]);
  /* La frase de arriba de la columna. Los mismos dos números que ya mostraba
     la barra de consola, que ahora no repite el primero. */
  let titular = $derived(titularDeCola(pendientes, esperaMaxima));

  let visibles = $derived.by(() => {
    // La vista por canal ya esta aplicada en 'base': la lista y las cuentas
    // de la cabecera salen del MISMO conjunto, o dicen numeros distintos.
    let lista = deLaPestana(base, filtro);
    // La banda que pidió un enlace (Hoy). Se ve como chip y se quita con un clic.
    lista = deLaBanda(lista, bandaDelEnlace);

    if (soloEscaladas) lista = lista.filter((/** @type {any} */ c) => c.escalada_a_humano);
    // «Mi área» (T22): lo escalado al área de quien mira.
    if (soloMiArea && miArea) {
      lista = lista.filter((/** @type {any} */ c) =>
        [c, ...(c.abiertas || [])].some((/** @type {any} */ x) => x.area_destino === miArea));
    }
    // La cola de UNA persona, desde el panel de carga (29/10/2026). Mira
    // también las otras abiertas del chat: la suya puede no ser la fila.
    if (filtroOperador) {
      lista = lista.filter((/** @type {any} */ c) =>
        [c, ...(c.abiertas || [])].some(
          (/** @type {any} */ x) => String(x.asignada_a_usuario_id ?? '') === filtroOperador));
    }
    if (motivo) lista = lista.filter((/** @type {any} */ c) => c.motivo_escalamiento === motivo);
    if (soloNoLeidas) lista = lista.filter((/** @type {any} */ c) => noLeidosVisibles(c) > 0);
    if (etiqueta) lista = lista.filter((/** @type {any} */ c) => tieneEtiqueta(c, etiqueta));

    const q = busqueda.trim().toLowerCase();
    if (q) {
      lista = lista.filter((/** @type {any} */ c) =>
        // 'buscable': nombres y motivos de TODAS las conversaciones del chat
        // (21/10/2026). Un cliente que vuelve y todavía no se identificó en la
        // nueva se encuentra por el nombre que dio antes.
        [c.usuario_externo, c.nombre_cliente, c.ultimo_mensaje, c.resumen,
         c.etiqueta, c.caso_manual, c.motivo_escalamiento, ...(c.buscable || [])]
          .filter(Boolean)
          .some((campo) => String(campo).toLowerCase().includes(q))
      );
    }
    return ordenar(lista, orden);
  });
</script>

<!-- 04/11/2026: la Bandeja habla el mismo idioma que el Supervisor NOC --
     Barlow Semi Condensed para nombres, títulos y cifras; Atkinson Hyperlegible
     para leer mensajes durante horas. Los tokens están en bandeja.css. JetBrains
     Mono se carga en 600 porque los datos la piden en ese peso: app.html la
     trae solo en 400 y 500, y el navegador inventaba la negrita. -->
<svelte:head>
  <!-- Las fuentes se sirven desde la plataforma (static/fuentes/fuentes.css,
       cargado en app.html) desde el 12/11/2026: Google no se entera de
       cada pantalla que se abre. -->
</svelte:head>

<!-- LA BARRA DE CONSOLA.
     Era un `<PageHeader>` del CRM: título "Conversaciones" a 26px con su
     subtítulo debajo, 76px de alto. Medido contra la referencia, esos primeros
     píxeles son los que hacían que las dos pantallas se leyeran como dos
     productos distintos -- la referencia arranca con una barra fina de consola
     y enseguida las tres columnas; acá arrancaba con una portada de página
     administrativa.

     Lo que va adentro es TODO dato real y ya calculado acá: no hay ningún
     indicador inventado. La referencia muestra además "Telemetry", "Incidents"
     y el estado de Radius; Dexter no tiene ninguna de esas tres medidas, así
     que no se dibujan -- una barra de consola con indicadores falsos es peor
     que una sin ellos.

     El nombre de la organización NO se repite acá: ya está arriba a la
     izquierda, en la barra lateral, y sale de la config del tenant. -->
<header class="consola bandeja">
  <!-- RECOGER LA BARRA LATERAL. Recogida, la Bandeja ocupa la pantalla
       entera y las tres columnas llegan a 360/730/350 -- los números de la
       referencia. Desplegada, la navegación del CRM está donde la gente la
       conoce. Lo decide quien trabaja, y se recuerda entre visitas. -->
  <button
    type="button"
    class="consola-recoger"
    onclick={alternar}
    aria-pressed={barra.recogida}
    title={barra.recogida ? 'Mostrar el menú lateral' : 'Recoger el menú lateral'}
    aria-label={barra.recogida ? 'Mostrar el menú lateral' : 'Recoger el menú lateral'}
  >
    {#if barra.recogida}<PanelLeftOpen size={15} />{:else}<PanelLeftClose size={15} />{/if}
  </button>

  <!-- LA SALIDA. Con la barra lateral recogida, ésta es la única puerta de
       vuelta al resto del CRM: por eso la marca es un enlace y no un rótulo.
       Una consola a pantalla completa sin salida visible es una trampa.

       EL LOGO ES UN SLOT, NO UN DIBUJO FIJO. La empresa que cargó el suyo en
       Ajustes → Organización lo ve acá; la que no, ve la marca Dexter. Es la
       misma regla multi-tenant del resto del proyecto: un dato que varía por
       empresa no se escribe en el código.

       El respaldo cubre DOS casos, no uno: que no haya logo cargado (lo
       corriente) y que el archivo esté cargado pero no se pueda mostrar
       (borrado del almacenamiento, URL vencida). Lo segundo dibujaría el
       ícono de imagen rota justo donde está la única salida de la consola. -->
  <a class="consola-marca" href="/" title="Volver al inicio">
    {#if data.org?.logo_url && !logoRoto}
      <img
        class="consola-logo"
        src={data.org.logo_url}
        alt={data.org.name || 'Inicio'}
        onerror={() => (logoRoto = true)}
      />
    {:else}
      Dexter
    {/if}
  </a>

  <!-- Los módulos operativos. Son rutas que YA existen -- no hay ninguna
       inventada -- y son las cuatro con las que se trabaja un turno: la
       cola, los tickets del CRM, el asistente y su configuración.
       El resto del CRM (facturación, negociaciones, ajustes) sigue a un clic
       por la marca: no se duplica acá la barra lateral entera, que era el
       motivo por el que esta navegación no existía. -->
  <nav class="consola-nav" aria-label="Módulos">
    {#each MODULOS as m (m.href)}
      <a
        href={m.href}
        class="consola-modulo"
        aria-current={page.url.pathname.startsWith(m.href) ? 'page' : undefined}
      >{m.label}</a>
    {/each}
  </nav>

  <!-- El buscador vive acá, como en la referencia, y no dentro de la columna
       de la cola. Sigue escribiendo en el mismo `busqueda` del layout y el
       filtrado se deriva igual en `visibles`: no cambió qué busca ni cómo,
       cambió dónde está. Sólo tiene sentido si hay algo que buscar. -->
  {#if !data.error && conversaciones.length > 0}
    <QueueSearch bind:busqueda />
  {/if}

  <span class="consola-datos">
    <!-- «Por atender N» se fue de acá el 04/11/2026: lo dice la frase de
         arriba de la columna, a 18px, y dos veces el mismo número en la misma
         pantalla es uno de más. Con él se fue «Ninguna esperando», que era su
         otra cara: la columna dice «Nada por atender». La espera máxima
         queda porque es el número de la barra que pide una reacción. -->
    {#if pendientes > 0 && esperaMaxima !== null}
      <span class="consola-dato" class:consola-critico={criticas > 0}>
        Espera máx. <b class="b-cifra">{enHoras(esperaMaxima)}</b>
      </span>
    {/if}

    <!-- El estado del enlace con el motor. No es un "99.99% uptime"
         inventado: es cuándo se leyó esta cola. Si el sondeo se cae, el
         número crece a la vista en vez de quedarse todo igual y mentir. -->
    {#if sondeoHaceSegundos !== null}
      <span class="consola-dato consola-sondeo" class:consola-frio={sondeoHaceSegundos > 60}>
        <span class="consola-punto"></span>
        {#if sondeoHaceSegundos < 60}En vivo{:else}Hace {enHoras(sondeoHaceSegundos / 3600)}{/if}
      </span>
    {/if}

    <!-- El estado del canal. No es un "uptime" del proveedor: es cuántos de
         los mensajes que salieron tienen acuse de vuelta. -->
    <span
      class="consola-dato consola-canal"
      class:consola-canal-mal={canal.alerta}
      class:consola-canal-mudo={canal.estado === 'sin_trafico' || canal.estado === 'no_medido'}
      title={canal.detalle}
    >
      <span class="consola-punto"></span>{canal.etiqueta}
    </span>

    {#if miArea}
      <button type="button" class="v2-btn v2-btn-sm v2-btn-quiet consola-equipo"
        aria-pressed={soloMiArea} onclick={() => (soloMiArea = !soloMiArea)}
        title="Lo que se escaló a tu área">
        Mi área <b class="b-cifra">{cuantasMiArea}</b>
      </button>
    {/if}
    {#if esAdmin}
      <!-- La carga del equipo (29/10/2026). Solo ADMIN: reasignar es suyo. -->
      <button type="button" class="v2-btn v2-btn-sm v2-btn-quiet consola-equipo"
        aria-expanded={verCarga} onclick={() => (verCarga = !verCarga)}>
        Equipo
      </button>
    {/if}
    {#if data.yo?.nombre}
      <span class="consola-operador" title="Sesión de {data.yo.nombre}">{data.yo.nombre}</span>
    {/if}
  </span>
</header>

<div class="mesa bandeja" data-privado>
  <aside class="columna" class:hay-abierta={abierta} aria-label="Conversaciones">
    {#if !data.error && conversaciones.length > 0}
      <!-- La frase de cuánto espera y las pestañas de estado. Nunca rojo en la
           activa: "donde estoy" no es una accion. El rojo es de la cifra de
           la frase, y solo si hay alguna crítica. -->
      <QueueTabs {pestanas} {filtro} onIr={irA} {titular}
        critico={criticas > 0} cierra={cuenta.cierra} />

      {#if esAdmin && verCarga}
        <CargaEquipo
          conversaciones={base}
          filtro={filtroOperador}
          onFiltrar={(/** @type {string|null} */ id) => (filtroOperador = id)}
          onCambio={() => invalidate('app:conversaciones')}
        />
      {/if}

      {#if bandaDelEnlace != null}
        <!-- Un filtro activo que no se ve es la forma más rápida de creer que
             la bandeja está vacía: el que vino en el enlace se muestra y se
             quita acá. -->
        <p class="filtro-enlace" role="status">
          <span>Mostrando: <b>{etiquetaBanda}</b></span>
          <button type="button" class="v2-btn v2-btn-sm v2-btn-quiet"
            onclick={() => { bandaDelEnlace = null; etiquetaBanda = ''; }}
            aria-label="Quitar el filtro {etiquetaBanda}">Quitar</button>
        </p>
      {/if}

      <QueueFilters
        bind:vista bind:orden bind:ordenElegido
        bind:soloEscaladas bind:motivo
        bind:soloNoLeidas bind:etiqueta {nNoLeidas} {etiquetasCola}
        {motivos} {motivoLabel} {ORDENES}
      />
    {/if}

    <ConversationList
      {visibles} {conversaciones} error={data.error} {busqueda}
      {abierta} {ahora} {tramoEspera} {motivoLabel} {ventanaDe} {slaToma}
      areas={data.areas ?? {}}
      busquedaMensajes={busquedaMensajes.estado === 'inactivo' ? null : busquedaMensajes}
      resultadosMensajes={resultadosDeLaVista(busquedaMensajes.resultados, vista)}
      etiquetas={catalogoEtiquetas}
    />
  </aside>

  <!-- 'abierta' (el id de la URL) como key: [id]/+page.svelte inicializa su
       estado local con $state(untrack(...)) a proposito (para que enviar()
       no se pise con una relectura reactiva mientras se escribe), y ese
       mismo untrack hace que SvelteKit, al reusar este componente entre una
       conversacion y otra, se quede mostrando la anterior -- confirmado con
       grabaciones reales (Jam, agosto 2026): sin esto el panel no actualiza
       NUNCA, solo cambia la URL. Se probo resincronizar con un $effect en
       vez de esto (evitaba el parpadeo de remontar), pero en las mismas
       pruebas grabadas el effect no alcanzaba a aplicar el cambio a tiempo.
       La key fuerza a Svelte a destruir y recrear el componente -- unico
       mecanismo que garantiza la reinicializacion, al costo de un
       parpadeo breve. Solo envuelve el hijo, no <aside> de arriba: la
       lista de conversaciones NO se remonta al cambiar de chat. -->
  {#key abierta}
    {@render children()}
  {/key}
</div>

<!-- LA BARRA DE ESTADO.
     La referencia cierra con una franja de estado del sistema. Acá lleva lo
     mismo que la de arriba pero del lado del proceso, y todo sale de datos ya
     cargados: cuántas lleva cada quién, y de cuándo es lo que se está
     mirando. Nada de SLA, cluster ni latencia inventados -- si alguna de esas
     se mide algún día, éste es el lugar donde va. -->
<footer class="pie-consola bandeja">
  <!-- «Control», con la misma palabra que la cabecera de la conversación.
       Decía «Las lleva la IA 33 · En manos de una persona 1» al lado de la
       pestaña «En atención 3», y se leían como dos cuentas de lo mismo que no
       cuadraban. No lo son: «En atención» es quien se HIZO CARGO (tomó o
       escribió); esto es quién tiene el control AHORA. Quien contesta y
       devuelve a la IA suma en la pestaña y no acá. -->
  <span class="pie-rotulo">Control ahora</span>
  <span class="pie-dato" title="Chats abiertos que hoy contesta la IA">
    <span class="pie-marca pie-ia"></span>
    IA <b class="b-cifra">{llevaIA}</b>
  </span>
  <span class="pie-dato" title="Chats abiertos con el control en manos de una persona. No es lo mismo que «En atención»: esa pestaña cuenta quién se hizo cargo, aunque después lo haya devuelto a la IA">
    <span class="pie-marca pie-humano"></span>
    Persona <b class="b-cifra">{llevaHumano}</b>
  </span>
  {#if sinDueno > 0}
    <span class="pie-dato pie-alerta">Sin dueño <b class="b-cifra">{sinDueno}</b></span>
  {/if}
  <!-- Hace cuánto se leyó la cola ya lo dice «En vivo» arriba, y cambia a
       «Hace …» cuando se enfría: acá solo queda el corte, que es lo que no
       puede pasar desapercibido. -->
  <span class="pie-derecha">
    {#if data.error}
      <span class="pie-dato pie-alerta">Sin conexión con el motor</span>
    {/if}
  </span>
</footer>

<style>
  /* El filtro que trajo un enlace (12/11/2026): un renglón, quitable. */
  .filtro-enlace {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin: 4px 12px;
    font-size: 12px;
    color: var(--bandeja-texto-2);
  }

  /* ── la barra de consola ────────────────────────────────────────────────
     Fina, de borde a borde y con una sola línea de contenido. 40px contra los
     76 del encabezado de página que reemplaza: 36px que se van enteros a las
     tres columnas. */

  .consola {
    flex: none;
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 0 16px;
    height: 40px;
    background: var(--bandeja-superficie);
    border-bottom: 1px solid var(--bandeja-borde);
  }

  /* El botón de recoger. Icono solo: es un control de cromo, no una acción
     sobre una conversación, y en una barra de 40px un rótulo al lado le
     quitaría lugar a lo que sí se lee. Lleva `aria-label` y `title`. */
  .consola-recoger {
    display: grid;
    place-items: center;
    flex: none;
    width: 26px;
    height: 26px;
    padding: 0;
    border: 1px solid transparent;
    border-radius: var(--bandeja-radio-sm);
    background: none;
    color: var(--bandeja-texto-2);
    cursor: pointer;
  }

  .consola-recoger:hover {
    color: var(--bandeja-texto);
    background: var(--bandeja-superficie-suave);
    border-color: var(--bandeja-borde);
  }

  /* La marca, y la salida. Con la barra lateral oculta es la única puerta de
     vuelta al resto del CRM, así que se ve como lo que es: un enlace. */
  .consola-marca {
    flex: none;
    display: flex;
    align-items: center;
    font-weight: 700;
    font-size: 13px;
    letter-spacing: -0.01em;
    color: var(--bandeja-texto);
    text-decoration: none;
  }
  /* Alto fijo y ancho libre: un logo es de la proporción que la empresa
     haya subido, y recortarlo a una caja cuadrada deforma marcas anchas.
     El tope de ancho evita que un logo apaisado empuje la navegación. */
  .consola-logo {
    height: 22px;
    max-width: 132px;
    width: auto;
    object-fit: contain;
    display: block;
  }

  .consola-marca:hover {
    color: var(--bandeja-humano);
  }

  /* Los módulos. En angosto la tira se desplaza en horizontal en vez de
     envolver: una barra de consola que crece a dos renglones deja de ser una
     barra. Sin barra de desplazamiento a la vista, como las pestañas del
     CRM. */
  .consola-nav {
    display: flex;
    align-items: center;
    gap: 2px;
    /* `1 1 auto` y no `none`: con `none` la tira no podía encogerse y era la
       BARRA la que se desbordaba -- medido a 390px, se salía de la pantalla.
       Encogiendo, el desplazamiento ocurre adentro de la tira, que es donde
       tiene que ocurrir. */
    flex: 1 1 auto;
    min-width: 0;
    padding-left: 10px;
    border-left: 1px solid var(--bandeja-borde);
    overflow-x: auto;
    scrollbar-width: none;
  }

  .consola-nav::-webkit-scrollbar {
    display: none;
  }

  /* 04/11/2026, a pedido: en pantalla ancha los módulos se van. La barra
     lateral del CRM ya lleva a los mismos cuatro lugares, y el botón de
     arriba a la izquierda la trae de vuelta cuando está recogida. En
     angosto SE QUEDAN: ahí la barra lateral no existe (v2.css la oculta
     bajo 769 px) y el shell no dibuja su tabbar en la Bandeja, así que esta
     tira es la única forma de salir a Tickets. Es el mismo corte que v2.css. */
  @media (min-width: 769px) {
    .consola-nav {
      display: none;
    }
    /* La tira era la que ocupaba el espacio sobrante y empujaba los
       indicadores a la derecha; sin ella, lo hacen ellos solos. */
    .consola-datos {
      margin-left: auto;
    }
  }

  /* El módulo, en la letra de los títulos y escrito normal (04/11/2026). Era
     mono de 9.5px en versalita espaciada: a ese tamaño una palabra en
     mayúsculas se descifra, no se lee, y estas son las cuatro puertas de
     la consola. La mono queda para los datos. El activo lleva el azul de
     "acá estás", el mismo que las pestañas de la cola y las del contexto. */
  .consola-modulo {
    padding: 4px 8px;
    border-radius: var(--bandeja-radio-sm);
    font-family: var(--bandeja-titulo);
    font-size: 15px;
    font-weight: 600;
    line-height: 20px;
    color: var(--bandeja-texto-2);
    text-decoration: none;
    white-space: nowrap;
  }

  .consola-modulo:hover {
    color: var(--bandeja-texto);
    background: var(--bandeja-superficie-suave);
  }

  .consola-modulo[aria-current='page'] {
    color: var(--bandeja-humano);
    background: var(--bandeja-humano-fondo);
  }

  /* Los indicadores van a la derecha, como en la referencia. Sin `margin-left:
     auto`: ahora el buscador crece en el medio y ya los empuja. */
  .consola-datos {
    display: flex;
    align-items: center;
    gap: 14px;
    min-width: 0;
  }

  /* El rótulo de un indicador: los valores de `.b-rotulo` (texto chico gris,
     escrito normal); la cifra, en `.b-cifra`. Mismo motivo que el módulo. */
  .consola-dato {
    display: inline-flex;
    align-items: baseline;
    gap: 4px;
    font-family: var(--bandeja-sans);
    font-size: var(--bandeja-rotulo-tam);
    color: var(--bandeja-texto-2);
    white-space: nowrap;
  }

  .consola-dato b {
    font-size: 14px;
    color: var(--bandeja-texto);
  }

  /* El único número de la barra que pide una reacción. */
  .consola-critico,
  .consola-critico b {
    color: var(--bandeja-error);
  }

  /* El latido del sondeo. Verde mientras la cola es reciente; apagado cuando
     pasó más de un minuto sin releerla, que con un intervalo de 8s significa
     que algo no está andando. Es «en vivo», uno de los dos usos del verde. */
  .consola-sondeo {
    color: var(--bandeja-ok);
  }

  .consola-punto {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: currentColor;
    flex: none;
    align-self: center;
  }

  .consola-frio {
    color: var(--bandeja-aviso);
  }

  /* El canal. Verde cuando los acuses vuelven, ámbar cuando no vuelve
     ninguno, apagado cuando no hay con qué afirmar nada -- que NO es lo
     mismo que estar bien. */
  .consola-canal {
    color: var(--bandeja-ok);
  }

  .consola-canal-mal {
    color: var(--bandeja-aviso);
  }

  .consola-canal-mudo {
    color: var(--bandeja-texto-3);
  }

  /* Quién está operando. Sale del JWT ya verificado, igual que `esMia`. */
  .consola-operador {
    padding-left: 12px;
    border-left: 1px solid var(--bandeja-borde);
    font-size: 12px;
    font-weight: 600;
    color: var(--bandeja-texto);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    max-width: 170px;
  }

  /* Angosto: la marca y el módulo alcanzan. Los contadores de la cola siguen
     estando en sus pestañas, que es donde se usan. */
  @media (max-width: 760px) {
    .consola-datos {
      display: none;
    }
    /* El buscador tampoco: en un teléfono la barra tiene que ser una línea
       con la marca y los módulos, y nada más. Buscar se hace desde la cola. */
    .consola :global(.buscar) {
      display: none;
    }
  }

  /* ── la barra de estado ─────────────────────────────────────────────────
     Mismo lenguaje que la de arriba -- rótulo chico gris escrito normal, la
     cifra en Barlow, filete -- y menos alto: es cromo de fondo, no algo que
     se lea todo el tiempo. */
  .pie-consola {
    flex: none;
    display: flex;
    align-items: center;
    gap: 16px;
    height: 26px;
    padding: 0 16px;
    background: var(--bandeja-superficie);
    border-top: 1px solid var(--bandeja-borde);
  }

  .pie-rotulo {
    font-family: var(--bandeja-sans);
    font-size: var(--bandeja-rotulo-tam);
    color: var(--bandeja-texto-2);
    margin-right: -8px;
  }

  .pie-dato {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    font-family: var(--bandeja-sans);
    font-size: var(--bandeja-rotulo-tam);
    color: var(--bandeja-texto-2);
    white-space: nowrap;
  }

  .pie-dato b {
    font-size: 13px;
    color: var(--bandeja-texto);
  }

  /* Los dos puntos de color son los mismos dos de toda la Bandeja: violeta la
     IA, azul la persona. Nunca van solos -- la palabra está al lado. */
  .pie-marca {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    flex: none;
  }

  .pie-ia {
    background: var(--bandeja-ia);
  }

  .pie-humano {
    background: var(--bandeja-humano);
  }

  .pie-alerta,
  .pie-alerta b {
    color: var(--bandeja-aviso);
  }

  .pie-derecha {
    margin-left: auto;
    display: inline-flex;
    align-items: center;
    gap: 16px;
    min-width: 0;
  }

  @media (max-width: 760px) {
    .pie-consola {
      display: none;
    }
  }

  /* La mesa ocupa lo que queda bajo el encabezado y no scrollea: cada columna
     maneja su propio desborde, para que leer un hilo largo no arrastre la
     lista fuera de la vista. */
  .mesa {
    flex: 1;
    min-height: 0;
    display: flex;
    align-items: stretch;
    /* Sin `border-top` (04/11/2026): la barra de consola ya cierra con su
       filete, y los dos juntos dibujaban una línea de 2px que no separaba
       nada que la de arriba no separara. */
  }
  .columna {
    /* 360px: el número EXACTO de la referencia, que ahora sí se puede usar
       porque la Bandeja ocupa la pantalla entera. Mientras convivía con la
       barra lateral del CRM había que trabajar en proporción (304 sobre los
       1218 que quedaban); sin ella, 360/730/350 sobre 1440 cierra igual que
       en el diseño. */
    width: 360px;
    flex: none;
    display: flex;
    flex-direction: column;
    min-height: 0;
    /* Apenas gris (04/11/2026): la columna es el índice, y la conversación
       abierta, en blanco al lado, es lo que se lee. Con las dos en blanco no
       había un lugar adonde mirar primero. */
    background: var(--bandeja-canvas);
    border-right: 1px solid var(--bandeja-borde);
  }

  /* ── filas ──────────────────────────────────────────────────────────── */
  /* `.critico` se fue con el `<PageHeader>`: su único consumidor era el
     subtítulo de esa portada. El mismo número lo marca ahora
     `.consola-critico`, arriba. */
  /* `.marca` se fue el 22/09/2026, por el mismo motivo que `.critico` de
     arriba: no le quedaba ningún consumidor en el marcado. Marcaba «trabajo
     sin tomar» en ámbar, y ese sentido lo lleva hoy el chip de plazo de la
     fila de la cola (`.plazo` en ConversationRow). svelte-check lo venía
     reportando como selector sin usar. */

  /* En pantallas angostas no caben tres columnas al lado. La lista pasa a ser
     la pantalla, y abrir una conversación la reemplaza -- el comportamiento
     de dos pantallas de antes, que es el correcto en un teléfono. */
  @media (max-width: 1000px) {
    .columna {
      width: 100%;
      border-right: 0;
    }
    .columna.hay-abierta {
      display: none;
    }
  }
</style>
