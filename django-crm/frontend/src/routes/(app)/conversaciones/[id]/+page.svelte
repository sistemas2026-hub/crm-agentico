<script>
  import { untrack, onDestroy } from 'svelte';
  import { invalidate, goto } from '$app/navigation';
  import { enhance } from '$app/forms';
  import Pill from '$lib/v2/components/Pill.svelte';
  import Avatar from '$lib/v2/components/Avatar.svelte';
  import { relativeTime } from '$lib/v2/format.js';
  import ConversationHeader from '$lib/conversaciones/conversation/ConversationHeader.svelte';
  import EscalationSummary from '$lib/conversaciones/conversation/EscalationSummary.svelte';
  import HandoffControls from '$lib/conversaciones/conversation/HandoffControls.svelte';
  import CierrePanel from '$lib/conversaciones/conversation/CierrePanel.svelte';
  import { cargarDesenlaces, cuerpoDeCierre } from '$lib/conversaciones/desenlaces.js';
  import { incorporarMensaje } from '$lib/conversaciones/eco_local.js';
  import { rotuloDe } from '$lib/conversaciones/rotulos.js';
  import { horaDeEspera } from '$lib/conversaciones/espera.js';
  import MessageComposer from '$lib/conversaciones/composer/MessageComposer.svelte';
  import CasePanel from '$lib/conversaciones/context/CasePanel.svelte';
  import ActivityPanel from '$lib/conversaciones/context/ActivityPanel.svelte';
  import ContextTabs from '$lib/conversaciones/context/ContextTabs.svelte';
  import CustomerPanel from '$lib/conversaciones/context/CustomerPanel.svelte';
  import NetworkPanel from '$lib/conversaciones/context/NetworkPanel.svelte';
  import SyncPanel from '$lib/conversaciones/context/SyncPanel.svelte';
  import AssigneesPanel from '$lib/conversaciones/context/AssigneesPanel.svelte';
  import ActionsPanel from '$lib/conversaciones/context/ActionsPanel.svelte';
  import RetentionToggle from '$lib/conversaciones/context/RetentionToggle.svelte';
  import {
    etiquetasDe, vistaPrevia, cuantosValores, sePuedeEnviar, motivoDeBloqueo
  } from '$lib/conversaciones/plantillas.js';
  import TracePanel from '$lib/conversaciones/context/TracePanel.svelte';
  import DocumentationPanel from '$lib/conversaciones/context/DocumentationPanel.svelte';
  import MessageThread from '$lib/conversaciones/messages/MessageThread.svelte';
  import { diaDe, etiquetaDia } from '$lib/conversaciones/formato.js';
  import { itemsDelChat } from '$lib/conversaciones/chat.js';
  import { estadoDeLaConversacion, cierreDe } from '$lib/conversaciones/estado-unico.js';
  import { estadoDeDevolucion } from '$lib/conversaciones/devolucion.js';
  import {
    noLeidos,
    ultimoDelCliente,
    filaDelChat,
    debeMarcarLeida,
    ofreceMarcarNoLeida
  } from '$lib/conversaciones/lectura.js';
  import {
    sesionDeGrabacion,
    soltarRecursosDelCompositor
  } from '$lib/conversaciones/grabacion.js';
  import {
    TriangleAlert,
    ChevronDown,
    ArrowRight,
    CircleCheck,
    CircleX,
    Send,
    X,
    Paperclip,
    ShieldCheck,
    Smile,
    Mic,
    Image as ImageIcon,
    FileText
  } from '@lucide/svelte';

  /** @type {{ data: any }} */
  let { data } = $props();

  // untrack: la conversacion/hilo/caso se mutan localmente despues (enviar(),
  // la asignacion) -- capturar el valor inicial es lo que se quiere, no
  // seguir a `data` en cada re-render (mismo patron que goals/[id]/edit).
  //
  // Este componente se REMONTA por completo al pasar de una conversacion a
  // otra -- ver el {#key abierta} en +layout.svelte -- asi que este
  // untrack corre de nuevo, fresco, en cada chat. Se probaron dos versiones
  // de un $effect que resincronizaba sin remontar (para evitar el parpadeo),
  // pero en pruebas reales (grabaciones de Jam, agosto 2026) el panel se
  // quedaba mostrando la conversacion anterior pese al effect -- se volvio a
  // este enfoque, mas simple y con la garantia estructural de Svelte de que
  // un componente remontado siempre arranca de cero.
  let conversacion = $state(untrack(() => data.conversacion));
  let mensajes = $state(untrack(() => data.mensajes ?? []));
  /* EL CHAT DEL NÚMERO (21/10/2026, contrato §4.5): las conversaciones
     anteriores, que se muestran arriba como en WhatsApp, y cuál es la actual. */
  let chat = $state(untrack(() => data.chat ?? { tramos: [], hay_anteriores: false, antes: null }));
  let cargandoAnteriores = $state(false);
  /* LO QUE LLEGA DESPUÉS  --  07/11/2026
     La ficha del cliente (sistema del ISP), la óptica (sistema de las OLT),
     el ticket del CRM y la lista de operadores ya no retienen la pantalla: el
     load los devuelve como promesas y la conversación se dibuja apenas llega
     el hilo (ver +page.server.js). Cada uno se pone cuando llega.

     `undefined` es «todavía viaja», y no es lo mismo que `null` («llegó y no
     hay»): el panel dice «consultando» en el primer caso y su aviso de
     ausencia en el segundo. Las promesas nunca rechazan. Y se acepta también
     el valor plano --lo que no hacía falta pedir viaja así, y así arman
     `data` las pruebas--, que se pone de una, sin pasar por «consultando». */
  const esPromesa = (/** @type {any} */ v) => !!v && typeof v.then === 'function';
  const yaVino = (/** @type {any} */ v) => (esPromesa(v) ? undefined : v);

  // La ficha, la óptica y los operadores se siguen de `data`: una
  // invalidación (refrescarRelevo) trae promesas nuevas, y mientras viajan
  // queda el valor anterior en vez de volver a «consultando».
  let fichaCliente = $state(untrack(() => yaVino(data.fichaCliente)));
  let cuenta = $state(untrack(() => yaVino(data.cuenta)));
  let optica = $state(untrack(() => yaVino(data.optica)));
  let operadores = $state(untrack(() => yaVino(data.operadores)));
  $effect(() => {
    let vigente = true;
    /** @param {any} v @param {(x: any) => void} poner */
    const cuandoLlegue = (v, poner) => {
      if (!esPromesa(v)) poner(v);
      else v.then((/** @type {any} */ x) => { if (vigente) poner(x); });
    };
    cuandoLlegue(data.fichaCliente, (x) => (fichaCliente = x));
    cuandoLlegue(data.cuenta, (x) => (cuenta = x));
    cuandoLlegue(data.optica, (x) => (optica = x));
    cuandoLlegue(data.operadores, (x) => (operadores = x));
    return () => {
      vigente = false;
    };
  });

  // El ticket se toma UNA vez, como el resto del estado de arriba: después
  // lo cambia la pantalla (la asignación) y una invalidación no lo pisa.
  let caso = $state(untrack(() => yaVino(data.caso) ?? null));
  let owners = $state(untrack(() => yaVino(data.owners) ?? []));
  let cargandoCaso = $state(untrack(() => esPromesa(data.caso)));
  untrack(() => {
    if (esPromesa(data.caso)) {
      data.caso.then((/** @type {any} */ v) => {
        caso = v ?? null;
        cargandoCaso = false;
        // El responsable del ticket arranca del ticket: si llegó después de
        // montar, lo que se tomó al montar era vacío.
        if (!asignadoA) asignadoA = v?.assignee_id ?? '';
      });
    }
    if (esPromesa(data.owners)) {
      data.owners.then((/** @type {any} */ v) => (owners = v ?? []));
    }
  });
  let herramientas = $state(untrack(() => data.herramientas ?? []));
  // El registro del relevo. Mismo patrón que el resto: untrack porque el
  // componente se remonta entero al cambiar de conversación ({#key abierta}).
  let relevo = $state(untrack(() => data.relevo ?? []));
  // Lo que se le hizo al equipo del cliente, con su veredicto.
  let accionesEquipo = $state(untrack(() => data.equipo ?? []));
  // Lo que quedó sin hacer afuera: estado actual, no historia.
  let sincronizaciones = $state(untrack(() => data.sincronizaciones ?? []));
  let acciones = $state(untrack(() => data.acciones ?? []));
  let aprobandoAccion = $state(/** @type {string|null} */ (null));

  /** Aprobar es EJECUTAR. Quien decide si se puede es el motor: esta pantalla
      sólo ofrece el botón donde el backend lo aceptaría, y relee después
      porque el desenlace puede no ser el que se esperaba -- puede quedar
      'desconocida', que no es ni hecha ni fallada. */
  async function aprobarAccion(/** @type {string} */ id) {
    if (aprobandoAccion) return 'Ya se está aprobando otra acción.';
    aprobandoAccion = id;
    let aviso = '';
    try {
      const resp = await fetch(`/api/conversaciones/${conversacion.id}/acciones/${id}/aprobar`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({})
      });
      // Un «no» del motor se le dice a la persona (17/12/2026): por ejemplo,
      // que la conversación la tiene otra persona. Antes se tragaba.
      if (!resp.ok) {
        const cuerpo = await resp.json().catch(() => ({}));
        aviso = cuerpo?.error || 'No se pudo aprobar esta acción.';
      }
      // Se relee pase lo que pase: el estado real lo tiene la base, no la
      // respuesta de este fetch.
      const r = await fetch(`/api/conversaciones/${conversacion.id}/acciones`);
      if (r.ok) acciones = (await r.json()).acciones ?? [];
    } catch {
      aviso = 'No se pudo contactar al asistente.';
    } finally {
      aprobandoAccion = null;
    }
    return aviso;
  }

  /* RECHAZAR CON MOTIVO (12/11/2026). Rechazar no ejecuta nada: deja la
     acción en `rechazada`, que es el «no» que la evidencia de autonomía
     ganada necesita contar. Quién rechaza lo pone el servidor desde la
     sesión. Devuelve '' si salió bien, o lo que hay que decirle a la persona;
     se relee siempre, porque si otra persona la resolvió antes (409) lo que
     importa es cómo quedó. */
  let rechazandoAccion = $state(/** @type {string|null} */ (null));
  async function rechazarAccion(/** @type {string} */ id, /** @type {string} */ motivo) {
    if (rechazandoAccion) return 'Ya se está rechazando otra acción.';
    rechazandoAccion = id;
    let aviso = '';
    try {
      const resp = await fetch(`/api/conversaciones/${conversacion.id}/acciones/${id}/rechazar`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ motivo })
      });
      if (!resp.ok) {
        const datos = await resp.json().catch(() => ({}));
        aviso = resp.status === 409
          ? 'Otra persona ya la resolvió: se muestra cómo quedó.'
          : datos?.error || 'No se pudo rechazar.';
      }
      const r = await fetch(`/api/conversaciones/${conversacion.id}/acciones`);
      if (r.ok) acciones = (await r.json()).acciones ?? [];
    } catch {
      aviso = 'No se pudo rechazar: revisá la conexión y probá de nuevo.';
    } finally {
      rechazandoAccion = null;
    }
    return aviso;
  }

  /**
   * Vuelve a leer el registro del relevo desde el motor.
   *
   * Se llama DESPUÉS de que una transición terminó bien, nunca antes: si se
   * refrescara al lanzarla, el panel mostraría un movimiento que todavía puede
   * no haber ocurrido. Nada de optimismo acá — es un registro de auditoría.
   *
   * Sin esto, la pantalla sabía que acababa de reasignar la conversación y el
   * panel seguía mostrando el estado anterior hasta que alguien recargara.
   *
   * No hay sondeo ni temporizador: se refresca por un hecho, no por el paso
   * del tiempo. Un movimiento hecho desde OTRA pantalla aparece la próxima vez
   * que esta se abra, que es cuando alguien va a leerlo.
   */
  async function refrescarRelevo() {
    try {
      await invalidate('app:relevo');
      relevo = data.relevo ?? [];
    } catch {
      // El panel queda como estaba. Un registro desactualizado es mejor que
      // uno inventado, y la conversación se sigue atendiendo igual.
    }
  }
  let diagnostico = $state(untrack(() => data.diagnostico ?? null));
  let casos = $state(untrack(() => data.casos ?? []));

  // Que significa cada bloqueo, en el idioma de quien atiende. Un codigo como
  // PRECONDICION_NO_CUMPLIDA no le dice nada a alguien de soporte -- y de
  // esto depende que haga lo correcto: si el sistema lo freno por falta de
  // identidad, la accion es pedir la cedula, no reportar que la API fallo.
  const MOTIVO_BLOQUEO = {
    IDENTIDAD_NO_VERIFICADA: 'pidió datos de cuenta sin haber confirmado quién es',
    IDENTIDAD_NO_RESUELTA: 'no se pudo establecer de qué cliente se trata',
    DATO_DEL_EQUIPO_NO_CARGADO: 'la cuenta no tiene cargado el dato del equipo que esa consulta necesita',
    PRECONDICION_NO_CUMPLIDA: 'quiso ejecutar algo sin el paso previo que exige el procedimiento',
    DECLARACION_NO_ALCANZA: 'lo que el cliente reportó no corresponde a esa acción',
    FALTA_HABLAR_CON_EL_CLIENTE: 'la acción interrumpe el servicio y el cliente todavía no dijo qué le pasa',
    HERRAMIENTA_DESCONOCIDA: 'intentó usar algo que este rol no tiene permitido',
    LIMITE_DE_CONVERSACION: 'se alcanzó el tope de pasos de la conversación',
    CAMBIO_DE_CONTROL: 'una persona tomó la conversación antes de que la acción empezara',
    AUTONOMIA_DETENIDA: 'las acciones automáticas de la empresa están detenidas',
    OPERACION_EN_CURSO: 'esa misma acción ya se está ejecutando en otro proceso',
    CLAVE_REUTILIZADA: 'llegó con la misma identificación que otra acción distinta',
    OPERACION_FALLIDA_PREVIA: 'ya falló antes y repetirla no está autorizado',
    OPERACION_SIN_REGISTRO: 'no se pudo registrar la acción, y sin registro no se ejecuta',
    REGISTRO_NO_INSTALADO: 'falta instalar el registro de acciones externas, y sin él no se ejecuta',
    ACCION_EXTERNA_SIN_TENANT: 'la acción llegó sin empresa válida, así que no hay interruptor que consultar',
    ACCION_EXTERNA_SIN_AUTORIZAR: 'la acción llegó al sistema externo sin pasar por la autorización',
    ACCION_EXTERNA_TENANT_DISTINTO: 'el permiso era de otra empresa',
    DECISION_DE_RECLAMO_DESCONOCIDA: 'el registro de acciones contestó algo que el sistema no supo interpretar, y ante la duda no se ejecuta',
    IRREVERSIBLE_SIN_APROBACION_VINCULANTE: 'es una acción que no se puede deshacer y solo se ejecuta con la aprobación de una persona para esa acción exacta',
    PERMISO_CRITICO_DE_OTRA_ACCION: 'la aprobación que había era para otra acción u otros datos',
    PREVIAS_NO_VIGENTES_AL_APROBAR: 'al aprobarla, las condiciones que la justificaban ya no se cumplían',
    CONTEXTO_DE_APROBACION_INCOHERENTE: 'lo aprobado no correspondía al equipo o cliente que se había revisado',
    TECHO_AUTONOMIA_AUSENTE: 'la empresa no tiene fijado hasta dónde puede actuar sola, y sin eso no actúa',
    TECHO_AUTONOMIA_INVALIDO: 'el nivel de autonomía guardado no es válido, así que no se actúa',
    TECHO_AUTONOMIA_NO_LEGIBLE: 'no se pudo leer hasta dónde puede actuar sola la empresa, y ante la duda no actúa',
    TECHO_AUTONOMIA_NO_INSTALADO: 'falta instalar el registro del nivel de autonomía, y sin él no se actúa',
    TECHO_AUTONOMIA_DE_OTRO_TENANT: 'el nivel de autonomía leído no era de esta empresa',
    TECHO_AUTONOMIA_INSUFICIENTE: 'la acción pide más autonomía de la que la empresa tiene permitida',
    NIVEL_REQUERIDO_INVALIDO: 'la acción declara un nivel de autonomía que no existe',
    APROBACION_HUMANA_REQUERIDA: 'la acción requiere que una persona la apruebe, y el sistema no la ejecuta solo'
  };

  /** Si los renglones de bloqueos y errores valen su lugar aunque uno esté en
      cero. El cero NO es ruido cuando el otro no lo está: con cuatro acciones
      bloqueadas, leer "0 errores en herramienta" es lo que confirma que no se
      rompió nada afuera y que el sistema frenó a propósito — justo la
      distinción que este panel existe para hacer. Con los dos en cero no dicen
      nada: son dos renglones de ceros debajo de "5 ejecuciones normales", que
      sola ya cuenta la historia entera. */
  let contrasteUtil = $derived(
    (diagnostico?.bloqueadas ?? 0) > 0 || (diagnostico?.errores ?? 0) > 0
  );

  // --- qué pasó acá, en cuatro renglones ------------------------------------
  // Lo que se le prometió al cliente no está guardado en ningún campo: es el
  // mensaje que el asistente mandó al escalar. Se lo busca por CERCANÍA en el
  // tiempo a 'escalada_en' y no por su texto, porque ese texto lo redacta el
  // modelo y cambia cada vez que alguien mejora el prompt. Después de escalar
  // el asistente sigue acusando recibo, así que "el último" no sirve: el que
  // importa es el de ese momento.
  let prometido = $derived.by(() => {
    if (!conversacion?.escalada_en) return '';
    const t = new Date(conversacion.escalada_en).getTime();
    let mejor = null;
    let dist = Infinity;
    for (const m of mensajes) {
      if (m.rol !== 'assistant' || !m.contenido) continue;
      const d = Math.abs(new Date(m.creado_en).getTime() - t);
      if (d < dist) { dist = d; mejor = m; }
    }
    // Si el mensaje más cercano está a más de cinco minutos de la escalada,
    // no es el anuncio: es otra cosa que pasó cerca. Mejor no decir nada que
    // afirmar que le prometimos algo que no le dijimos.
    return dist <= 5 * 60 * 1000 ? (mejor?.contenido ?? '') : '';
  });

  // Qué hizo la IA, sacado de la traza. Los nombres de herramienta los declara
  // cada empresa en su config, así que acá NO puede haber una tabla que
  // traduzca 'consultar_mi_servicio' a "Consultó el servicio": el próximo ISP
  // que se conecte tiene otras herramientas y esa tabla dejaría de coincidir
  // en silencio. Se humaniza el nombre y se conjuga el verbo, que es lo que
  // se puede hacer sin saber de qué empresa se trata.
  //
  // Deduplicado: el asistente llama a la misma herramienta varias veces en un
  // caso largo, y catorce renglones repetidos no son un resumen.
  let hizoLaIA = $derived.by(() => {
    const vistas = new Map();
    for (const h of herramientas) {
      const previo = vistas.get(h.herramienta);
      // Un bloqueo o un error pesa más que un éxito: si la misma herramienta
      // corrió bien y además se bloqueó, lo que hay que contar es el bloqueo.
      const rango = h.es_bloqueo ? 2 : h.exito ? 0 : 1;
      if (!previo || rango > previo.rango) {
        vistas.set(h.herramienta, { rango, llamada: h });
      }
    }
    return [...vistas.values()]
      // Primero lo que salió mal: es lo que cambia lo que hay que hacer.
      .sort((a, b) => b.rango - a.rango)
      .map(({ rango, llamada }) => ({
        estado: rango === 2 ? 'bloqueo' : rango === 1 ? 'error' : 'ok',
        texto: llamada.herramienta.replaceAll('_', ' '),
        detalle: rango === 2 ? (MOTIVO_BLOQUEO[llamada.codigo_error] ?? 'el sistema la frenó')
               : rango === 1 ? 'falló el sistema externo'
               : ''
      }));
  });

  // La palabra de la empresa si la tiene; los rótulos vienen con la cola,
  // en el load del layout (lib/conversaciones/rotulos.js).
  const motivoLabel = (/** @type {string} */ m) => rotuloDe(m, data.rotulos);

  /** Lo primero que escribió el cliente. Es el respaldo de "Qué quiere"
      cuando el modelo no dejó un resumen: no es tan bueno, pero es de él y es
      cierto -- y sirve mucho más que un renglón ausente. */
  let primerPedido = $derived.by(() => {
    const m = mensajes.find((x) => x.rol === 'user' && (x.contenido ?? '').trim());
    return (m?.contenido ?? '').trim();
  });

  /** Si el caso quedó en una cola de alguien. Es el ticket del CRM ya cargado,
      o al menos su id en la conversación cuando la ficha todavía no llegó.
      Decide si que falte el próximo paso es una alarma o solo una nota. */
  let tieneCaso = $derived(!!caso || !!conversacion?.caso_id);

  // Las CUATRO preguntas, siempre las cuatro. Antes se filtraban las vacías, y
  // el resultado era que en 49 de las 51 conversaciones escaladas el bloque
  // mostraba solo "Le prometimos" y "Qué hizo la IA" -- justo las dos que NO
  // dicen qué pide el cliente ni qué falta hacer. Medido contra produccion:
  // 'resumen' y 'escalada_siguiente_paso' los escribe el modelo al escalar y
  // eso existe desde el 06/09/2026; todo lo anterior los tiene en null.
  //
  // Un renglón que falta se lee como que la pantalla está incompleta. Uno que
  // dice qué falta y por qué se lee como información. Y el orden es el de
  // quien toma el caso: qué pide, qué se intentó, qué se le dijo, qué queda.
  /* Sin resumen del modelo, el renglón es una CITA, y el rótulo lo dice
     (04/11/2026): «Qué quiere: Hola» presentaba un saludo como el pedido.
     `cita` también le avisa a EscalationSummary que no lo muestre como el
     motivo de la escalada. */
  let resumenDelCaso = $derived((conversacion?.resumen ?? '').trim());
  let pedidoEsCita = $derived(!resumenDelCaso && !!primerPedido);
  let resumenEscalada = $derived([
    {
      //  «Resumen» y no «Qué quiere» (01/12/2026): lo que escribe el modelo
      //  cuenta qué pasa, qué se hizo y en qué quedó, no solo el pedido.
      rotulo: pedidoEsCita ? 'Primer mensaje del cliente' : 'Resumen',
      orden: 0,
      texto: resumenDelCaso || primerPedido,
      cita: pedidoEsCita,
      // Se dice que es el mensaje del cliente y no un resumen: quien lee
      // tiene que saber si está viendo una síntesis o una cita.
      nota: resumenDelCaso ? '' : 'lo que escribió, sin resumir',
      vacio: 'Sin mensajes del cliente todavía.'
    },
    {
      rotulo: 'Le prometimos',
      orden: 2,
      texto: prometido,
      //  Es el mensaje entero: dos renglones y «ver más» (01/12/2026).
      recortar: true,
      vacio: 'No se encontró el mensaje con el que se le avisó.'
    },
    {
      rotulo: 'Qué falta',
      orden: 3,
      texto: (conversacion?.escalada_siguiente_paso ?? '').trim(),
      // La advertencia se guarda para cuando de verdad no hay a quién
      // preguntarle. Medido el 08/09/2026: este campo estaba vacío en las 52
      // conversaciones escaladas —no solo en las anteriores al 06/09, como
      // decía este comentario— porque el evaluador lo tenía como opcional y
      // no lo completaba nunca (corregido en nucleo/seguimiento/
      // escalamiento.py). Con eso, el triángulo salía en el 100% de los
      // casos: una alarma que suena siempre deja de ser una alarma.
      //
      // Y sonaba aun teniendo el caso abierto en el CRM, con responsable
      // asignado, a la vista en esta misma pantalla. Eso no es "nadie sabe
      // qué sigue": es que el asistente no lo dejó escrito, y el caso está
      // en una cola. Lo que SÍ merece alarma es lo otro: ni paso anotado ni
      // caso abierto, que es un cliente esperando a nadie.
      //
      // 04/11/2026: y solo mientras está abierta. Cerrada, nadie espera: la
      // alarma en ámbar sobre un caso resuelto era el mismo ruido que esta
      // regla vino a quitar.
      alerta: !tieneCaso && conversacion.estado !== 'cerrada',
      vacio: tieneCaso
        ? 'El asistente no dejó anotado el próximo paso. El caso quedó abierto en el CRM.'
        : conversacion.estado === 'cerrada'
          ? 'Se cerró sin próximo paso anotado.'
          : 'Sin próximo paso anotado y sin caso abierto en el CRM: no está en ninguna cola.'
    },
    {
      rotulo: 'No se pudo comprobar',
      orden: 4,
      texto: (conversacion?.escalada_no_comprobado ?? '').trim(),
      // Este SÍ se oculta si está vacío: los otros tres son preguntas que
      // siempre tienen respuesta, y este es una excepción -- decir "no hay
      // nada sin comprobar" en cada caso es ruido.
      ocultarSiVacio: true
    }
  ].filter((f) => f.texto || !f.ocultarSiVacio));

  // El bloque se dibuja siempre que la conversación haya escalado: es
  // entonces cuando alguien tiene que entender el caso rápido.
  /* `hayContexto` se retiró el 21/09/2026. Decidía si la columna derecha valía
     su ancho --"sin caso, herramientas, etiqueta ni retención son dos controles
     sueltos ocupando 292px que el chat necesita"-- y la encogía a 0.
     El razonamiento era defendible y el efecto no: en la mayoría de las
     conversaciones la columna simplemente no estaba, la única puerta era el
     botón del encabezado, y lo que se veía no era una tercera zona sino una
     pantalla secundaria escondida. La decisión ahora es la contraria y está
     escrita en el `<aside>`. */

  /* LAS CINCO PESTAÑAS DE LA COLUMNA DE CONTEXTO.
     Los nombres son los de la referencia; los rótulos van en español, como el
     resto de la aplicación. El orden también es el de la referencia.

     La cuenta de "Herramientas" es lo que espera aprobación: meter algo detrás
     de una pestaña lo esconde, y una propuesta sin aprobar es justo lo que no
     se puede esconder. Sólo se dibuja si hay alguna. */
  let pestanaContexto = $state('cliente');

  let accionesPendientes = $derived(
    (acciones ?? []).filter((/** @type {any} */ a) => a?.estado === 'pendiente').length
  );

  /* Los rótulos son cortos porque tienen que entrar cinco en 304px: medido,
     "Herramientas" a 12px pide 76px y la pestaña da 60. "Proceso" es el
     nombre honesto de lo que hay adentro -- qué hizo el asistente (la traza),
     qué propone (las acciones) y con qué guías trabajó. */
  let pestanasContexto = $derived([
    { id: 'cliente', etiqueta: 'Cliente' },
    { id: 'equipo', etiqueta: 'Equipo' },
    { id: 'caso', etiqueta: 'Caso' },
    { id: 'actividad', etiqueta: 'Actividad' },
    { id: 'herramientas', etiqueta: 'Proceso', cuenta: accionesPendientes }
  ]);

  let hayResumenDelCaso = $derived(
    !!conversacion?.escalada_a_humano || resumenEscalada.some((f) => f.texto) || hizoLaIA.length > 0
  );

  let entrada = $state('');
  let enviando = $state(false);
  let error = $state('');
  /** Desenlace del último intento de devolver a la IA (T6), o null si el
      último envío no lo pidió. Lo calcula devolucion.js: la pantalla no
      deduce el desenlace, lo traduce. */
  let avisoDevolucion = $state(/** @type {any} */ (null));
  /** Solo se usa por debajo de 1240px, donde la columna de contexto no cabe
      al lado y pasa a abrirse como panel. */
  let contextoAbierto = $state(false);

  /* «Queda en espera» del compositor (opción de T5). Se manda con la
     respuesta y se limpia al enviar: la próxima respuesta sin marcar la
     quita, como dice el contrato. */
  let quedaEnEspera = $state(false);
  let notaEspera = $state('');
  let esperaHasta = $state('');

  /* BORRADOR DE LA IA (30/10/2026). A pedido; llena el cuadro y NO envía.
     Lo que había escrito se guarda para «Deshacer»: pedir una sugerencia no
     puede borrar lo que la persona ya escribió. */
  let pidiendoBorrador = $state(false);
  let errorBorrador = $state('');
  let textoAntesDelBorrador = $state(/** @type {string|null} */ (null));
  async function pedirBorrador() {
    if (pidiendoBorrador) return;
    pidiendoBorrador = true;
    errorBorrador = '';
    try {
      const resp = await fetch(`/api/conversaciones/${conversacion.id}/borrador`, { method: 'POST' });
      const datos = await resp.json().catch(() => ({}));
      if (!resp.ok || !datos.borrador) {
        errorBorrador = datos.error || 'No hay sugerencia.';
        return;
      }
      textoAntesDelBorrador = entrada;
      entrada = datos.borrador;
    } catch {
      errorBorrador = 'No se pudo pedir la sugerencia.';
    } finally {
      pidiendoBorrador = false;
    }
  }
  function deshacerBorrador() {
    if (textoAntesDelBorrador === null) return;
    entrada = textoAntesDelBorrador;
    textoAntesDelBorrador = null;
  }

  /* ESCALAR A UN ÁREA (T22, contrato v3.3, 30/10/2026). Cualquier operador
     con la conversación suya o sin dueño; el motor valida el área contra las
     de la empresa y deja la nota también como nota interna del hilo. */
  let escalandoArea = $state(false);
  let errorEscalarArea = $state('');
  async function escalarArea(/** @type {{ area: string, motivo: string, nota: string }} */ e) {
    if (escalandoArea) return false;
    escalandoArea = true;
    errorEscalarArea = '';
    try {
      const resp = await fetch(`/api/conversaciones/${conversacion.id}/escalar-area`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...e, clave_operacion: crypto.randomUUID() })
      });
      const datos = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        errorEscalarArea = datos.error || 'No se pudo escalar.';
        return false;
      }
      conversacion = {
        ...conversacion,
        area_destino: datos.area,
        area_destino_nota: e.nota,
        area_destino_en: new Date().toISOString(),
        asignada_a_usuario_id: null,
        asignada_a_nombre: null,
        tomada_por: null
      };
      invalidate('app:conversaciones');
      await refrescarRelevo();
      await sondearMensajesNuevos();
      return true;
    } catch {
      errorEscalarArea = 'No se pudo contactar al servidor.';
      return false;
    } finally {
      escalandoArea = false;
    }
  }

  /* EN PANTALLA ANCHA LA COLUMNA TAMBIÉN SE RECOGE (29/10/2026). Hasta hoy
     estaba siempre fija por encima de 1240px, y en una conversación donde no
     hay nada que mirar ahí -- sin verificar, sin ficha -- ocupaba 350px que el
     hilo necesitaba. Se recuerda por navegador: es una preferencia de quien
     mira, no un dato de la conversación. Si el almacenamiento no está (modo
     privado), simplemente arranca desplegada. */
  const CLAVE_RECOGIDO = 'bandeja.contexto.recogido';
  let contextoRecogido = $state(false);
  let pantallaAncha = $state(true);
  $effect(() => {
    try {
      contextoRecogido = localStorage.getItem(CLAVE_RECOGIDO) === '1';
    } catch {
      /* sin almacenamiento: desplegada */
    }
    const mq = window.matchMedia('(min-width: 1241px)');
    pantallaAncha = mq.matches;
    const alCambiar = (/** @type {MediaQueryListEvent} */ e) => (pantallaAncha = e.matches);
    mq.addEventListener('change', alCambiar);
    return () => mq.removeEventListener('change', alCambiar);
  });
  function recogerContexto(/** @type {boolean} */ recoger) {
    contextoRecogido = recoger;
    try {
      localStorage.setItem(CLAVE_RECOGIDO, recoger ? '1' : '0');
    } catch {
      /* sin almacenamiento: vale para esta visita */
    }
  }
  /** Un solo botón para los dos tamaños: en ancha recoge, en angosta abre el cajón. */
  function alternarContexto() {
    if (pantallaAncha) recogerContexto(!contextoRecogido);
    else contextoAbierto = !contextoAbierto;
  }

  // --- atender: sacar el caso de "Sin atender" sin pasar por el chat -------
  // 'atendida' hoy se calcula sola en cuanto alguien responde de verdad
  // (ver nucleo/persistencia/db.py::ultima_actividad) -- esto es el camino
  // manual para cuando el caso se resolvio por telefono, en persona, o por
  // otro canal, y no corresponde mandarle un mensaje al cliente solo para
  // que el calculo lo cuente. Sin desmarcar a proposito: ver
  // marcar_atendida() en el motor.
  let atendida = $state(untrack(() => !!data.conversacion?.atendida));
  let marcandoAtendida = $state(false);
  let errorAtender = $state('');

  /* Quien tiene la conversacion, leido SIEMPRE del encabezado que manda el
      motor -- nunca puesto a mano por un clic (B3.4, D4). Si dos personas la
      toman a la vez, la pantalla de la que perdio no puede creer que gano: el
      409 refresca y muestra a quien quedo.
      Gobernada: asignada_a_* por id de usuario. Legado: tomada_por, que es un
      nombre, hasta que G8 la adopte. */
  let gobernada = $derived((conversacion.relevo_version ?? 0) > 0);
  let asignadaA = $derived(
    (gobernada ? conversacion.asignada_a_nombre : conversacion.tomada_por) ?? ''
  );
  let esMia = $derived(
    gobernada
      ? !!conversacion.asignada_a_usuario_id &&
          String(conversacion.asignada_a_usuario_id) === String(data.yo?.id ?? '')
      : !!conversacion.tomada_por && conversacion.tomada_por === (data.yo?.nombre ?? '')
  );
  let esAdmin = $derived(data.rol === 'ADMIN');

  async function marcarAtendida() {
    if (marcandoAtendida) return;
    marcandoAtendida = true;
    errorAtender = '';
    try {
      const resp = await fetch(`/api/conversaciones/${conversacion.id}/atender`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          caso_id: conversacion.caso_id ?? null,
          // Soltar es el mismo camino: quien lo tomo por error, o termina su
          // turno, lo devuelve a la cola. Tomar un caso NO es resolverlo, y
          // por eso se puede deshacer -- 'Marcar como resuelta' no.
          soltar: esMia,
          // Una por clic: si la respuesta se pierde y se vuelve a pulsar, el
          // motor reconoce la misma operacion y no deja dos eventos.
          clave_operacion: crypto.randomUUID()
        })
      });
      const datos = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        errorAtender = conflictoDeAsignacion(datos);
        // Otra persona gano, o ya no era de quien la soltaba: se relee para
        // mostrar como quedo, en vez de dejar la pantalla con lo que se creia.
        await sondearMensajesNuevos();
        return;
      }
      await sondearMensajesNuevos();
      // El servidor toma el ticket a nombre de quien dio "Atender" (ver el
      // proxy) -- reflejarlo ya mismo en "Asignado a", sin esperar a que
      // alguien reabra el ticket para verlo.
      if (datos.asignado) asignadoA = datos.asignado.id;
      // Tomó la conversación pero el ticket del CRM no quedó a su nombre
      // (12/11/2026): se dice, en vez de dejarlo «Sin asignar» en silencio.
      if (datos.aviso_ticket) errorAtender = datos.aviso_ticket;
      // Sin esto, la lista de la izquierda (+layout.svelte, otro load())
      // no se entera hasta el proximo sondeo -- hasta 8s despues. Con
      // invalidate() se refresca al instante, apenas se guarda.
      invalidate('app:conversaciones');
      await refrescarRelevo();
    } catch (/** @type {any} */ err) {
      errorAtender = err?.message || 'No se pudo guardar.';
    } finally {
      marcandoAtendida = false;
    }
  }

  /** Un 409 de asignacion, dicho como lo que paso. */
  function conflictoDeAsignacion(/** @type {any} */ datos) {
    const quien = datos?.asignada_a;
    switch (datos?.codigo) {
      case 'ya_asignada':
        return quien ? `La tomó ${quien} antes.` : 'Otra persona la tomó antes.';
      case 'no_es_suya':
        return quien ? `La tiene ${quien}: solo esa persona puede soltarla.` : 'Ya no la tenés asignada.';
      case 'control_ia':
        return 'La atiende la IA: para tomarla usá «Intervenir».';
      case 'no_abierta':
        return 'La conversación ya está cerrada.';
      // Solo puede venir de Reasignar (transiciones.py::reasignar): una
      // reasignación deja evento de auditoría y el legado no tiene eventos,
      // así que primero hay que adoptarla -- eso es G8 y todavía no existe.
      // Se dice lo que pasa y por qué, sin sugerir que mirarla la adopte.
      case 'legado_sin_relevo':
        return 'Es anterior al relevo: no se puede reasignar hasta adoptarla.';
      default:
        return datos?.error || 'No se pudo guardar.';
    }
  }

  // --- reasignar (solo ADMIN, B3.4 / T4) -------------------------------------
  let reasignando = $state(false);
  let destinoReasignar = $state('');
  let motivoReasignar = $state('');
  let guardandoReasignar = $state(false);
  let errorReasignar = $state('');

  async function reasignar() {
    if (guardandoReasignar) return;
    errorReasignar = '';
    if (!destinoReasignar) {
      errorReasignar = 'Elegí a quién.';
      return;
    }
    if (!motivoReasignar.trim()) {
      errorReasignar = 'El motivo es obligatorio.';
      return;
    }
    guardandoReasignar = true;
    try {
      const resp = await fetch(`/api/conversaciones/${conversacion.id}/reasignar`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          destino_usuario_id: destinoReasignar,
          motivo: motivoReasignar.trim(),
          clave_operacion: crypto.randomUUID()
        })
      });
      const datos = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        errorReasignar = conflictoDeAsignacion(datos);
      } else {
        reasignando = false;
        destinoReasignar = '';
        motivoReasignar = '';
        invalidate('app:conversaciones');
        await refrescarRelevo();
      }
      await sondearMensajesNuevos();
    } catch (/** @type {any} */ err) {
      errorReasignar = err?.message || 'No se pudo reasignar.';
    } finally {
      guardandoReasignar = false;
    }
  }

  // Los cuatro estados de un envío, en palabras. 'pendiente' dice "saliendo"
  // y no "pendiente": lo segundo suena a que quedó algo por hacer, y lo que
  // pasa es que el acuse todavía no volvió.


  // --- responder al cliente vs. nota interna --------------------------------
  // Dos modos, no una casilla. El compositor entero cambia de aspecto -- no
  // sólo una pestaña chiquita-- porque el error que hay que hacer imposible es
  // escribir algo interno creyendo que es privado y que le llegue al cliente.
  // Y las rutas son distintas: la nota va a /nota, que NO toca el canal en
  // ningún punto. No es que se decida no enviar; es que no hay con qué.
  let modo = $state('responder');

  async function guardarNota() {
    const texto = entrada.trim();
    if (!texto || enviando) return;
    enviando = true;
    error = '';
    try {
      const resp = await fetch(`/api/conversaciones/${conversacion.id}/nota`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mensaje: texto })
      });
      const datos = await resp.json();
      if (!resp.ok) {
        error = datos.error || 'No se pudo guardar la nota.';
        return;
      }
      entrada = '';
      await sondearMensajesNuevos();
    } catch (/** @type {any} */ err) {
      error = err?.message || 'No se pudo guardar la nota.';
    } finally {
      enviando = false;
    }
  }

  /** El paso resaltado tras pulsar un contador del diagnóstico. */
  let pasoMarcado = $state(/** @type {number | null} */ (null));

  /** Lleva al primer paso bloqueado o fallido y lo resalta un momento. El
      numero ya dice que paso algo; esto contesta cuál, sin que nadie tenga que
      buscarlo entre catorce lineas de traza. */
  function irAlPaso(/** @type {'bloqueo' | 'error'} */ tipo) {
    const i = herramientas.findIndex((h) =>
      tipo === 'bloqueo' ? h.es_bloqueo : !h.exito && !h.es_bloqueo
    );
    if (i < 0) return;
    pasoMarcado = i;
    queueMicrotask(() => {
      document
        .querySelector(`[data-paso="${i}"]`)
        ?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    });
    // Se apaga solo: un resaltado permanente deja de señalar nada en cuanto
    // alguien mira otra cosa.
    setTimeout(() => (pasoMarcado = null), 2500);
  }

  /** id del mensaje que se está reintentando, o null. */
  let reintentando = $state(/** @type {string | null} */ (null));

  /** Vuelve a mandar lo que ya está escrito. No crea un mensaje nuevo en la
      pantalla: si sale, el hilo se resincroniza y el estado cambia solo. */
  async function reintentar(/** @type {any} */ m) {
    if (reintentando) return;
    // Sin su clave, "reintentar" solo podria mandar OTRO mensaje igual: es lo
    // que pasaba antes -- cada intento dejaba una copia en el hilo (D15). Los
    // mensajes guardados antes de que existiera la clave no se reintentan.
    if (!m.clave_idempotencia) {
      error = 'Este mensaje no se puede reintentar sin duplicarlo. Escribilo de nuevo.';
      return;
    }
    reintentando = m.id ?? m.clave_idempotencia;
    error = '';
    // El desenlace del intento anterior deja de valer en cuanto empieza otro:
    // mostrarlo mientras este está en vuelo diría algo de un envío que ya no es
    // el que el operador está mirando.
    avisoDevolucion = null;
    try {
      const resp = await fetch(`/api/conversaciones/${conversacion.id}/humano`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        // MISMA clave y MISMA intención. La clave evita el segundo mensaje al
        // cliente; la intención evita que un T6 se convierta en un envío normal
        // y la conversación se quede en manos de la persona sin que nadie lo
        // haya decidido.
        body: JSON.stringify({
          mensaje: m.contenido,
          clave_idempotencia: m.clave_idempotencia,
          devolver_al_asistente: m.devolver === true
        })
      });
      const datos = await resp.json();
      avisoDevolucion = estadoDeDevolucion({ pedida: m.devolver === true, ok: resp.ok, datos });
      if (!resp.ok) {
        error = datos.error || 'No se pudo reenviar.';
        return;
      }
      if (datos.aviso) error = `Tampoco salió esta vez: ${datos.aviso}`;
      if (datos.devuelto_al_asistente) {
        conversacion.control_efectivo = 'ia';
        conversacion.control = 'ia';
        conversacion.escalada_a_humano = false;
        conversacion.necesita_atencion_humana = false;
        modo = 'responder';
        invalidate('app:conversaciones');
      }
      // Igual que en el envío: reintentar un T6 deja evento haya vuelto o no
      // a la IA. Un reenvío que no pedía devolver no toca el relevo, y por eso
      // no se refresca nada.
      if (m.devolver === true) await refrescarRelevo();
      await sondearMensajesNuevos();
    } catch (/** @type {any} */ err) {
      error = err?.message || 'No se pudo reenviar.';
      avisoDevolucion = estadoDeDevolucion({ pedida: m.devolver === true, ok: false, datos: null });
    } finally {
      reintentando = null;
    }
  }

  // ==========================================================================
  //  COMPOSITOR -- adjuntos, emoji y nota de voz
  // ==========================================================================
  //  Los límites (formatos y tamaños) NO están acá: los declara el canal
  //  (nucleo/canales/whatsapp.py) y llegan por /api/canales/limites-media. Una
  //  copia en el frontend se desincroniza el día que Meta cambia un tope, y el
  //  síntoma sería un archivo que se sube entero para que lo rechacen al final.
  /** @type {any} */
  let limites = $state(null);
  $effect(() => {
    fetch('/api/canales/limites-media')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => (limites = d?.limites ?? null))
      .catch(() => {});
  });

  /** {archivo, tipo, url, error} — uno solo por vez. WhatsApp manda un
      archivo por mensaje, así que una cola de varios daría a entender que van
      juntos cuando en realidad saldrían como mensajes separados. */
  let adjunto = $state(/** @type {any} */ (null));
  let arrastrando = $state(false);

  /** De qué tipo es para WhatsApp. image y audio se reconocen por su mime;
      todo lo demás es 'document', que es el tipo abierto de la API. */
  function tipoDe(/** @type {File} */ f) {
    const m = f.type || '';
    if (m.startsWith('image/')) return 'image';
    if (m.startsWith('audio/')) return 'audio';
    return 'document';
  }

  /** Valida contra lo que dijo el canal y deja el adjunto listo, con su
      previsualización. Rechaza ACÁ lo que WhatsApp rechazaría igual: hacer
      esperar una subida para dar un error evitable es maltrato. */
  function tomarArchivo(/** @type {File} */ f) {
    // Pegar, arrastrar y elegir pasan todos por aca: un adjunto le llega al
    // cliente igual que un texto, asi que con la IA atendiendo no se toma.
    if (!f || bloqueadoPorIA) return;
    const tipo = tipoDe(f);
    const lim = limites?.[tipo];
    if (lim) {
      if (lim.mime?.length && !lim.mime.includes(f.type)) {
        error = `WhatsApp no acepta ${f.type || 'ese formato'} como ${lim.etiqueta.toLowerCase()}. Acepta: ${lim.mime.join(', ')}.`;
        return;
      }
      if (f.size > lim.max_bytes) {
        error = `El archivo pesa ${(f.size / 1048576).toFixed(1)} MB y el tope para ${lim.etiqueta.toLowerCase()} es ${Math.round(lim.max_bytes / 1048576)} MB.`;
        return;
      }
    }
    error = '';
    // El objectURL anterior se libera: sin esto cada archivo elegido deja su
    // blob en memoria hasta que se recarga la página.
    if (adjunto?.url) URL.revokeObjectURL(adjunto.url);
    adjunto = {
      archivo: f,
      // Una por adjunto compuesto: si el envio se corta y se vuelve a apretar
      // Enviar, el motor reconoce el mismo adjunto en vez de guardar otro.
      clave_idempotencia: crypto.randomUUID(),
      tipo,
      nombre: f.name || 'archivo',
      bytes: f.size,
      url: tipo === 'image' || tipo === 'audio' ? URL.createObjectURL(f) : ''
    };
  }

  function quitarAdjunto() {
    if (adjunto?.url) URL.revokeObjectURL(adjunto.url);
    adjunto = null;
  }

  /** Arrastrar un archivo sobre la conversación. */
  function alSoltar(/** @type {DragEvent} */ e) {
    e.preventDefault();
    arrastrando = false;
    const f = e.dataTransfer?.files?.[0];
    if (f) tomarArchivo(f);
  }

  /** Pegar una captura. Se trata igual que un adjunto elegido a mano: se
      previsualiza y espera confirmación, nunca se manda sola. */
  function alPegar(/** @type {ClipboardEvent} */ e) {
    const item = [...(e.clipboardData?.items ?? [])].find((i) => i.kind === 'file');
    if (!item) return;
    const f = item.getAsFile();
    if (!f) return;
    e.preventDefault();
    // Una captura pegada no trae nombre; sin esto llega como "image.png" o
    // vacío y en el hilo del cliente no se distingue de ninguna otra.
    tomarArchivo(
      f.name && f.name !== 'image.png'
        ? f
        : new File([f], `captura-${new Date().toISOString().slice(0, 16).replace(/[:T]/g, '')}.png`, {
            type: f.type
          })
    );
  }

  // --- emoji ----------------------------------------------------------------
  // Una lista corta y fija, no un catálogo completo: esto es soporte de un
  // ISP, no una app de mensajería. Los que están son los que de verdad se usan
  // al contestarle a alguien que espera.
  const EMOJIS = [
    '🙂', '😀', '😅', '👍', '🙏', '👌', '💪', '🎉',
    '✅', '❌', '⚠️', '📶', '📡', '🔌', '🔧', '🏠',
    '📞', '📅', '⏰', '💬', '📄', '📷', '❤️', '👋'
  ];
  let emojisAbiertos = $state(false);
  let adjuntarAbierto = $state(false);

  /** Compartido por las dos opciones del menú: lo único que cambia entre
      "Imagen" y "Documento" es el filtro del diálogo del navegador. */
  function alElegirArchivo(/** @type {any} */ e) {
    const f = e.currentTarget.files?.[0];
    if (f) tomarArchivo(f);
    e.currentTarget.value = '';
    adjuntarAbierto = false;
  }
  /** @type {HTMLTextAreaElement | null} */
  let campoTexto = $state(null);

  /** Inserta en la POSICIÓN DEL CURSOR, no al final: quien escribió una frase
      y volvió al medio espera que el emoji caiga donde está mirando. */
  function ponerEmoji(/** @type {string} */ e) {
    const el = campoTexto;
    const i = el?.selectionStart ?? entrada.length;
    const j = el?.selectionEnd ?? i;
    entrada = entrada.slice(0, i) + e + entrada.slice(j);
    emojisAbiertos = false;
    // El foco vuelve al texto con el cursor DESPUÉS del emoji, para poder
    // seguir escribiendo sin tocar el mouse.
    queueMicrotask(() => {
      el?.focus();
      el?.setSelectionRange(i + e.length, i + e.length);
    });
  }

  // --- nota de voz ----------------------------------------------------------
  // Nunca se envía sola al terminar de grabar: se para, se escucha si se
  // quiere, y recién ahí se manda o se descarta. Una nota de voz que sale sin
  // que nadie la haya escuchado es la forma más rápida de mandarle al cliente
  // treinta segundos de ruido de oficina.
  let grabando = $state(false);
  let grabPausada = $state(false);
  let segundos = $state(0);

  // El micrófono, el MediaRecorder y el cronómetro viven en `grabacion.js`
  // (D29). Esta página sigue siendo la dueña -- crea la sesión, refleja su
  // estado y la suelta al desmontar -- pero el recurso tiene un solo camino de
  // liberación y se puede probar sin montar un componente.
  const voz = sesionDeGrabacion({
    alArchivo: (f) => tomarArchivo(f),
    alFallar: (m) => (error = m),
    alCambiar: ({ grabando: g, pausada }) => {
      grabando = g;
      grabPausada = pausada;
    },
    alSegundo: (s) => (segundos = s)
  });

  function grabar() {
    if (bloqueadoPorIA) return;
    voz.iniciar();
  }

  const pausarGrabacion = () => voz.pausar();
  /** Parar deja la grabación como adjunto pendiente de confirmación. */
  const pararGrabacion = () => voz.parar();
  /** Cancelar la tira: el onstop no llega a armar el adjunto. */
  const cancelarGrabacion = () => voz.cancelar();

  // D29. La conversación se REMONTA entera al cambiar de chat (el {#key
  // abierta} de +layout.svelte), y hasta acá no había un solo onDestroy: el
  // micrófono podía quedar abierto, el cronómetro vivo y el object URL del
  // adjunto sin revocar. Irse de una conversación no es terminar de grabar, así
  // que esto suelta sin armar ningún adjunto.
  onDestroy(() => soltarRecursosDelCompositor({ sesion: voz, adjunto }));

  const reloj = (/** @type {number} */ s) =>
    `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;

  /** Manda el adjunto. El texto del cuadro viaja como pie cuando el tipo lo
      acepta -- el AUDIO no lo acepta (Meta lo ignora en silencio), así que en
      ese caso el texto se manda aparte, como mensaje propio, en vez de
      perderse. */
  async function enviarAdjunto() {
    if (!adjunto || enviando || bloqueadoPorIA) return;
    enviando = true;
    error = '';
    const aceptaPie = limites?.[adjunto.tipo]?.acepta_pie ?? false;
    const pie = aceptaPie ? entrada.trim() : '';
    try {
      const cuerpo = new FormData();
      cuerpo.set('archivo', adjunto.archivo, adjunto.nombre);
      cuerpo.set('tipo', adjunto.tipo);
      cuerpo.set('pie', pie);
      cuerpo.set('clave_idempotencia', adjunto.clave_idempotencia);
      const resp = await fetch(`/api/conversaciones/${conversacion.id}/media`, {
        method: 'POST',
        body: cuerpo
      });
      const datos = await resp.json();
      if (!resp.ok) {
        error = datos.error || 'No se pudo enviar el archivo.';
        return;
      }
      if (datos.aviso) error = `Se guardó, pero no le llegó al cliente: ${datos.aviso}`;
      const texto = entrada.trim();
      quitarAdjunto();
      if (pie) entrada = '';
      await sondearMensajesNuevos();
      // El texto que no cabía como pie sale como mensaje aparte, después del
      // audio. Se manda acá y no antes para que el orden en el hilo del
      // cliente sea el mismo que el de esta pantalla.
      if (texto && !aceptaPie) await enviar();
    } catch (/** @type {any} */ err) {
      error = err?.message || 'No se pudo enviar el archivo.';
    } finally {
      enviando = false;
    }
  }

  // --- resolver: el caso termino -------------------------------------------
  // Distinto de "Atender", que dice "alguien esta en esto". Esto dice "esto ya
  // se resolvio": cierra la conversacion para que el proximo mensaje de esa
  // persona empiece un hilo limpio en vez de arrastrar el caso viejo. Pide
  // confirmacion porque no hay boton para deshacerlo.
  let resolviendo = $state(false);
  let errorResolver = $state('');
  // B6: cerrar dejo de ser un '¿seguro?'. Ahora se elige en que termino el
  // caso, y sin eso no se cierra -- ver CierrePanel.svelte.
  let panelCierre = $state(false);
  let catalogoDesenlaces = $state(/** @type {any[]} */ ([]));
  let errorCatalogo = $state('');

  async function resolver() {
    if (resolviendo || conversacion.estado === 'cerrada') return;
    errorResolver = '';
    // «Resuelto» abre y cierra el panel (10/11/2026): se ve apretado mientras
    // está abierto, y un botón apretado que no se suelta confunde.
    if (panelCierre) {
      panelCierre = false;
      return;
    }
    panelCierre = true;
    if (!catalogoDesenlaces.length) {
      const r = await cargarDesenlaces(fetch);
      catalogoDesenlaces = r.desenlaces;
      errorCatalogo = r.error;
    }
  }

  /** @param {{codigo: string, nota: string}} eleccion */
  async function confirmarCierre(eleccion) {
    if (resolviendo || conversacion.estado === 'cerrada') return;
    resolviendo = true;
    errorResolver = '';
    try {
      const resp = await fetch(`/api/conversaciones/${conversacion.id}/resolver`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(cuerpoDeCierre(eleccion))
      });
      const datos = await resp.json();
      if (!resp.ok) {
        errorResolver = datos.error || 'No se pudo guardar.';
        return;
      }
      conversacion = { ...conversacion, estado: 'cerrada' };
      atendida = true;
      panelCierre = false;
      invalidate('app:conversaciones');
      await refrescarRelevo();
    } catch (/** @type {any} */ err) {
      errorResolver = err?.message || 'No se pudo guardar.';
    } finally {
      resolviendo = false;
    }
  }

  // --- sondeo: mensajes nuevos sin recargar (para cuando WhatsApp real este
  // integrado y el cliente escriba mientras esta pantalla esta abierta) ----
  // Todavia no hay WebSocket -- sondea cada pocos segundos mientras la
  // pestaña esta visible (una de fondo no gasta pedidos). Nunca REEMPLAZA
  // 'mensajes': solo agrega lo que no estaba, para no perder ni duplicar los
  // push() optimistas de enviar().
  async function sondearMensajesNuevos() {
    try {
      const resp = await fetch(`/api/conversaciones/${conversacion.id}/mensajes`);
      if (!resp.ok) return;
      const datos = await resp.json();
      const ahora = Date.now();
      for (const crudo of datos.mensajes ?? []) {
        // LA RUTA DEVUELVE OTRA FORMA. /api/conversaciones/<id>/mensajes se
        // escribio para la vista de TICKETS y responde {quien, texto}; esta
        // pantalla trabaja con {rol, contenido}. Reusar la ruta sin traducir
        // metia en el hilo mensajes sin texto y sin rol: se dibujaban como
        // burbujas vacias, con el aviso de "tipo que todavia no mostramos" --
        // y el texto SI estaba en la base.
        //
        // Se traduce aca y no se cambia la ruta: la vista de tickets espera
        // su forma, y romperla para arreglar esta seria cambiar dos cosas
        // para arreglar una.
        const m = {
          ...crudo,
          rol: crudo.rol
            ?? (crudo.quien === 'cliente' ? 'user'
              : crudo.quien === 'humano' ? 'humano' : 'assistant'),
          contenido: crudo.contenido ?? crudo.texto ?? ''
        };
        // Lo que ESTA pestaña ya dibujó sin id se reconoce por su clave y toma
        // el id, el autor y la entrega de la fila real (ver eco_local.js).
        incorporarMensaje(mensajes, m, ahora);
      }

      // La conversacion tambien cambia sin que esta pestaña lo sepa -- se
      // puede escalar (o alguien mas la atiende/asigna el ticket) DESPUES
      // de que esta pantalla ya cargo. 'conversacion' se reemplaza entera
      // (no hay push() locales sobre ella como si hay en 'mensajes', asi que
      // no hay nada que perder). 'atendida' sigue la misma logica -- salvo
      // que este a mitad de guardarse desde ESTA pestaña ahora mismo, para
      // no pisar el propio click con una respuesta vieja del sondeo.
      // MEZCLA, no reemplazo: la ruta de sondeo devuelve el encabezado que
      // arma el motor, y la pantalla arranca con el que le dio el servidor.
      // Son el mismo objeto, pero si alguno de los dos gana un campo antes
      // que el otro, reemplazar entero lo borraria a mitad de sesion.
      if (datos.conversacion) conversacion = { ...conversacion, ...datos.conversacion };
      if (!marcandoAtendida && datos.conversacion) {
        atendida = !!datos.conversacion.atendida;
      }
      // Mirando un chat CERRADO, lo nuevo del cliente cae en OTRA conversación
      // y el sondeo de arriba no la ve. Se relee solo el mapa del chat --no los
      // tramos-- y solo con la caja vacía: con un borrador a medias, que el
      // compositor desaparezca se lo llevaría (al enviar, el 409 lo avisa).
      if (chatCerrado && !entrada.trim()) {
        const r = await fetch(`/api/conversaciones/${conversacion.id}/hilo?limite=1`);
        if (r.ok) {
          const mapa = await r.json();
          chat = { ...chat, mas_reciente_id: mapa.mas_reciente_id, abiertas: mapa.abiertas,
                   posteriores: mapa.posteriores, agrupa: mapa.agrupa };
        }
      }
    } catch {
      // un sondeo que falla no tiene que avisar nada -- se reintenta solo.
    }
  }

  $effect(() => {
    const intervalo = setInterval(() => {
      if (document.visibilityState === 'visible') sondearMensajesNuevos();
    }, 5000);
    // Igual que en +layout.svelte: sin esto, volver a esta pestaña despues
    // de estar en otra espera hasta el proximo tick (y los navegadores
    // frenan los timers de pestañas de fondo) para notar algo nuevo. Dos
    // señales (visibilitychange + focus de ventana), no una -- entre las
    // dos es dificil que ninguna dispare al volver.
    const alVolver = () => sondearMensajesNuevos();
    document.addEventListener('visibilitychange', alVolver);
    window.addEventListener('focus', alVolver);
    return () => {
      clearInterval(intervalo);
      document.removeEventListener('visibilitychange', alVolver);
      window.removeEventListener('focus', alVolver);
    };
  });

  // --- leída / no leída (11/11/2026, como WhatsApp Business) -----------------
  // La marca es del EQUIPO y del CHAT (motor: db.marcar_leida). Cuándo se
  // avisa lo decide `debeMarcarLeida` (lib/conversaciones/lectura.js): al
  // abrir y cuando llega algo nuevo del cliente con la pestaña a la vista --
  // lo trae el sondeo de acá, o la cola dice que el chat tiene no leídos
  // (otra abierta del mismo número). Nunca en cada sondeo sin novedad.
  let lectura = $state({
    enVuelo: false,
    marcadaAlAbrir: false,
    /** @type {number | null} sello del proxy, mismo reloj que `sondeadoEn` */
    marcadaEn: null,
    /** @type {number | null} el último del cliente que había al marcar */
    marcadoHasta: null
  });
  let marcandoNoLeida = $state(false);
  let avisoLectura = $state('');
  /* «Marcar como no leída» solo donde el contador se va a ver (H5,
     11/11/2026): con una persona en el caso. En un chat que lleva la IA no
     dejaría nada en negrita. Marcar LEÍDA al abrir sigue igual: usa la cuenta
     cruda, porque que alguien lo vio es cierto lo lleve quien lo lleve. */
  const ofreceNoLeida = $derived(ofreceMarcarNoLeida(data.conversaciones, conversacion));

  async function intentarMarcarLeida() {
    // Recién marcada «no leída», la cola nueva va a decir que tiene no leídos
    // mientras se sale a la lista: no se la vuelve a marcar leída en el medio.
    if (typeof document === 'undefined' || marcandoNoLeida) return;
    const ultimoCliente = ultimoDelCliente(mensajes);
    const debe = debeMarcarLeida({
      visible: document.visibilityState === 'visible',
      enVuelo: lectura.enVuelo,
      marcadaAlAbrir: lectura.marcadaAlAbrir,
      marcadaEn: lectura.marcadaEn,
      ultimoCliente,
      marcadoHasta: lectura.marcadoHasta,
      noLeidosEnCola: noLeidos(filaDelChat(data.conversaciones, conversacion.id)),
      colaLeidaEn: data.sondeadoEn ? Date.parse(data.sondeadoEn) : null
    });
    if (!debe) return;
    lectura.enVuelo = true;
    try {
      const resp = await fetch(`/api/conversaciones/${conversacion.id}/leida`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ leida: true })
      });
      const datos = await resp.json().catch(() => ({}));
      // Aunque falle, no se reintenta en cada sondeo: se vuelve a intentar
      // cuando llegue algo nuevo. Un aviso que no se pudo guardar deja el
      // chat en negrita, que es el lado seguro.
      lectura.marcadaAlAbrir = true;
      lectura.marcadoHasta = ultimoCliente;
      if (resp.ok) {
        lectura.marcadaEn = datos.marcada_en ? Date.parse(datos.marcada_en) : null;
        // La cola lo muestra ya, no a la vuelta del reloj de 8 s.
        invalidate('app:conversaciones');
      }
    } catch {
      lectura.marcadaAlAbrir = true;
      lectura.marcadoHasta = ultimoCliente;
    } finally {
      lectura.enVuelo = false;
    }
  }

  // Al abrir, y cada vez que la cola trae una vuelta nueva: `data.sondeadoEn`
  // cambia con cada lectura de la cola, y `mensajes` con cada sondeo de acá.
  $effect(() => {
    void data.sondeadoEn;
    void mensajes.length;
    untrack(() => intentarMarcarLeida());
  });
  // Volver a la pestaña es "verla": si llegó algo mientras estaba de fondo, se
  // marca sin esperar al próximo sondeo.
  $effect(() => {
    const alVer = () => {
      if (document.visibilityState === 'visible') intentarMarcarLeida();
    };
    document.addEventListener('visibilitychange', alVer);
    return () => document.removeEventListener('visibilitychange', alVer);
  });

  /* «Marcar como no leída»: vuelve a contar el último mensaje del cliente y
     LLEVA A LA LISTA, como en WhatsApp. Quedarse en la conversación abierta
     la volvería a marcar leída con el próximo mensaje, que es lo contrario de
     lo que se pidió: «esto lo miro después». */
  async function marcarNoLeida() {
    if (marcandoNoLeida) return;
    marcandoNoLeida = true;
    avisoLectura = '';
    try {
      const resp = await fetch(`/api/conversaciones/${conversacion.id}/leida`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ leida: false })
      });
      const datos = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        avisoLectura = datos.error || 'No se pudo marcar como no leída.';
        marcandoNoLeida = false;
        return;
      }
      // `marcandoNoLeida` queda en true a propósito: el componente se
      // desmonta al llegar a la lista, y hasta entonces no se marca nada.
      await goto('/conversaciones', { invalidate: ['app:conversaciones'] });
    } catch {
      avisoLectura = 'No se pudo contactar al asistente.';
      marcandoNoLeida = false;
    }
  }

  // --- etiquetas del equipo (11/11/2026) ------------------------------------
  // Son del CHAT y las guarda el motor contra el catálogo de la empresa. Se
  // dibujan al instante (optimista) y, si el motor las rechaza, vuelven a lo
  // que había con el motivo a la vista.
  let etiquetasChat = $state(untrack(() => data.conversacion?.etiquetas_del_equipo ?? []));
  let guardandoEtiquetas = $state(false);
  let errorEtiquetas = $state('');

  async function cambiarEtiquetas(/** @type {string[]} */ claves) {
    if (guardandoEtiquetas) return;
    const antes = etiquetasChat;
    etiquetasChat = claves;
    guardandoEtiquetas = true;
    errorEtiquetas = '';
    try {
      const resp = await fetch(`/api/conversaciones/${conversacion.id}/etiquetas`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ etiquetas: claves })
      });
      const datos = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        etiquetasChat = antes;
        errorEtiquetas = datos.error || 'No se pudieron guardar las etiquetas.';
        return;
      }
      etiquetasChat = datos.etiquetas ?? claves;
      invalidate('app:conversaciones');
    } catch {
      etiquetasChat = antes;
      errorEtiquetas = 'No se pudo contactar al asistente.';
    } finally {
      guardandoEtiquetas = false;
    }
  }

  // --- conservar: sacar la conversacion de la purga por retencion ----------
  // Distinto de marcar un ejemplo: eso dice "esta respuesta fue buena" y
  // alimenta el manual; esto dice "no la borres todavia" -- un reclamo, un
  // incidente. Justo lo que NO hay que copiar como ejemplo.
  let conservada = $state(untrack(() => !!data.conversacion?.conservar));
  let motivoConservar = $state(untrack(() => data.conversacion?.conservar_motivo ?? ''));
  let pidiendoMotivo = $state(false);
  let guardandoConservar = $state(false);
  let errorConservar = $state('');

  async function guardarConservar(/** @type {boolean} */ valor) {
    if (guardandoConservar) return;
    // El motivo es obligatorio al conservar: dentro de seis meses nadie va a
    // saber si la marca sigue teniendo sentido sin el.
    if (valor && !motivoConservar.trim()) {
      pidiendoMotivo = true;
      return;
    }
    guardandoConservar = true;
    errorConservar = '';
    try {
      const resp = await fetch(`/api/conversaciones/${conversacion.id}/conservar`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ conservar: valor, motivo: motivoConservar.trim() })
      });
      const datos = await resp.json();
      if (!resp.ok) {
        errorConservar = datos.error || 'No se pudo guardar.';
        return;
      }
      conservada = valor;
      if (!valor) motivoConservar = '';
      pidiendoMotivo = false;
    } catch (/** @type {any} */ err) {
      errorConservar = err?.message || 'No se pudo guardar.';
    } finally {
      guardandoConservar = false;
    }
  }


  const ETIQUETA_TONE = { soporte_tecnico: 'clay', facturacion: 'moss', comercial: 'slate', queja: 'rust' };
  const etiquetaTone = (e) => ETIQUETA_TONE[e] ?? 'ink';
  const etiquetaLabel = (/** @type {string} */ e) => rotuloDe(e, data.rotulos);


  // El valor al montar; si el ticket llega después, lo pone su `then` (arriba).
  let asignadoA = $state(untrack(() => caso?.assignee_id ?? ''));
  let ownerActual = $derived(owners.find((o) => o.id === asignadoA) ?? null);
  let listaAbierta = $state(false);
  /** @type {HTMLFormElement} */
  let formularioAsignar = $state();


  // Una vez que hay ticket, la caja deja de simular al cliente para que
  // conteste el bot -- pasa a ser la respuesta de la persona que tomo el
  // caso, tal cual la escribe, sin pasar por el modelo. El cliente del otro
  // lado no deberia notar el cambio de quien le esta escribiendo.
  //
  // LA MISMA condicion que usa el motor para callar al bot
  // (nucleo/canales/api.py: `previo["escalada"] and previo["necesita_atencion_humana"]`).
  //
  // Antes se derivaba de 'caso_id', y eso produjo una contradiccion visible en
  // la misma pantalla: el banner decia "Escalada · IA no responde" y el
  // compositor, diez centimetros abajo, "Responde el asistente". Pasa cuando
  // el modelo escala pero el CRM no llego a crear el ticket -- hay 2
  // conversaciones asi en produccion.
  //
  // No es solo cosmetico: con el bot en pausa y el compositor creyendo que no
  // lo esta, lo que alguien escribe se manda COMO SI FUERA EL CLIENTE, y como
  // el bot esta callado no contesta nadie. El mensaje no sale y nada lo dice.
  //
  // Y la escalada 'agendada sola' (necesita_atencion_humana=false) queda del
  // lado correcto: ahi el bot SIGUE contestando, asi que el cuadro simula al
  // cliente, que es lo que corresponde.
  let iaEnPausa = $derived(
    !!conversacion.escalada_a_humano && !!conversacion.necesita_atencion_humana
  );
  // Quien controla la conversacion HOY lo calcula el motor (control_efectivo,
  // B3.3b): legado -> las banderas; gobernada -> la columna control, que
  // incluye una intervencion. Si el motor todavia no lo manda, se cae a la
  // regla de siempre.
  let escalada = $derived(
    conversacion.control_efectivo ? conversacion.control_efectivo === 'humano' : iaEnPausa
  );


  /** El hilo con separadores de dia intercalados: un chat largo sin ellos
      obliga a pasar el mouse por cada burbuja para ubicarse en el tiempo. */

  /** El hilo, para poder pedirle que baje al final cuando UNO envia.
      El autoscroll que sigue al cliente vive dentro del componente. */
  let hiloRef = $state();

  /* El chat entero: las conversaciones anteriores del número, cada una con su
     marca de cierre, y después la actual. Lo arma lib/conversaciones/chat.js,
     que tiene sus pruebas: la marca dice solo lo que quedó registrado. */
  const horaDeCierre = (/** @type {string} */ iso) =>
    new Date(iso).toLocaleString('es-CO', { day: 'numeric', month: 'short', hour: 'numeric',
                                            minute: '2-digit', timeZone: 'America/Bogota' });
  let hilo = $derived(itemsDelChat(chat.tramos, mensajes, {
    diaDe, etiquetaDia, formatoHora: horaDeCierre, hayAnteriores: chat.hay_anteriores
  }));

  /* La conversación pedida está cerrada y es la ÚLTIMA del chat: se puede
     escribir igual, y el motor abre una nueva del mismo número a cargo de
     quien escribe (T21). La cerrada no se reabre. */
  let chatCerrado = $derived(
    conversacion.estado === 'cerrada' && chat.agrupa !== false &&
      (!chat.mas_reciente_id || chat.mas_reciente_id === conversacion.id)
  );

  /* EL ESTADO, EN UNA SOLA LÍNEA (04/11/2026). Una conversación cerrada
     mostraba a la vez el chip «cerrada», la caja «Control humano · Sin
     asignar», la franja del relevo, el motivo y «Resuelta» en verde, y
     varios se contradecían. estado-unico.js elige cuál de esas verdades --ya
     resueltas por el motor y por esta página-- se dice primero; la dibuja
     HandoffControls y nadie más. `relevo` trae quién cerró y cuándo. */
  let cierre = $derived(cierreDe(relevo, conversacion));
  let estadoUnico = $derived(estadoDeLaConversacion({
    estado: conversacion.estado, iaEnPausa, escalada, atendida, esMia, asignadaA, cierre
  }));
  /* Un enlace viejo: hay una conversación más reciente de este mismo chat. */
  let hayMasReciente = $derived(!!chat.mas_reciente_id && chat.mas_reciente_id !== conversacion.id);
  /* Esta es la actual del chat, pero el número tiene OTRA abierta (más vieja):
     nada impide dos en la base, y la fila de la bandeja puede estar «Por
     atender» por esa otra. Sin un enlace no había forma de llegar a tomarla
     (auditor independiente, 21/10/2026). */
  let otrasAbiertas = $derived(
    hayMasReciente ? [] : (chat.abiertas || []).filter((/** @type {string} */ id) => id !== conversacion.id)
  );
  /* Y conversaciones creadas DESPUÉS de esta que ya se cerraron: su último
     mensaje es el que muestra la fila del chat. */
  let posterioresCerradas = $derived(
    hayMasReciente ? [] : (chat.posteriores || []).filter((/** @type {string} */ id) => !(chat.abiertas || []).includes(id))
  );
  /* El motor no escribió en el chat cerrado porque el número ya sigue en otra
     conversación (409 'hay_conversacion_abierta'): el borrador vuelve a la caja
     y esto lleva a ella. */
  let continuaEn = $state(/** @type {string|null} */ (null));

  async function verAnteriores() {
    if (cargandoAnteriores || !chat.antes) return;
    cargandoAnteriores = true;
    try {
      const resp = await fetch(`/api/conversaciones/${conversacion.id}/hilo?antes=${encodeURIComponent(chat.antes)}`);
      const datos = await resp.json();
      if (!resp.ok) {
        error = datos.error || 'No se pudieron leer las conversaciones anteriores.';
        return;
      }
      chat = { ...chat, tramos: [...(datos.tramos || []), ...chat.tramos],
               hay_anteriores: datos.hay_anteriores, antes: datos.antes };
    } catch {
      error = 'No se pudieron leer las conversaciones anteriores.';
    } finally {
      cargandoAnteriores = false;
    }
  }

  /** Si la respuesta de un envío trae otra conversación (T21), se pasa a ella:
      es el mismo chat, y lo que sigue pasa ahí. */
  async function seguirEnLaNueva(/** @type {any} */ datos) {
    if (datos?.conversation_id && datos.conversation_id !== conversacion.id) {
      await goto(`/conversaciones/${datos.conversation_id}`, { invalidateAll: true });
      return true;
    }
    return false;
  }

  // --- copiloto documental -------------------------------------------------
  // Lo que dice la documentacion interna sobre lo ultimo que pregunto el
  // cliente. Recupera, no genera: son fragmentos reales con su procedencia, y
  // el agente decide que hacer con ellos. Cuesta un embedding, no una llamada
  // al modelo.
  let sugerencias = $state([]);
  let buscandoDocs = $state(false);
  let errorDocs = $state('');
  let mejorSimilitud = $state(null);
  let docsAbierto = $state(false);
  let expandido = $state(null);
  let copiado = $state(null);
  // La ultima pregunta del cliente es la mejor consulta de arranque; si no
  // sirve, el agente la reescribe.
  let consultaDocs = $state(
    untrack(() => [...(data.mensajes ?? [])].reverse().find((m) => m.rol === 'user')?.contenido ?? '')
  );

  async function buscarDocs() {
    const texto = consultaDocs.trim();
    if (!texto || buscandoDocs) return;
    buscandoDocs = true;
    errorDocs = '';
    expandido = null;
    try {
      const resp = await fetch('/api/sugerencias', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ texto })
      });
      const datos = await resp.json();
      if (resp.ok) {
        sugerencias = datos.sugerencias ?? [];
        mejorSimilitud = datos.mejor_similitud ?? null;
      } else {
        errorDocs = datos.error || 'No se pudo consultar la documentacion.';
      }
    } catch (/** @type {any} */ err) {
      errorDocs = err?.message || 'No se pudo consultar la documentacion.';
    } finally {
      buscandoDocs = false;
    }
  }

  /** Busca la primera vez que se abre el panel, no al cargar la pagina: si
      nadie lo mira, no se gasta el embedding. */
  function alAbrirDocs(/** @type {Event} */ ev) {
    docsAbierto = /** @type {HTMLDetailsElement} */ (ev.currentTarget).open;
    if (docsAbierto && sugerencias.length === 0 && !buscandoDocs && !errorDocs) buscarDocs();
  }

  /** @param {SubmitEvent} ev */
  function alBuscarDocs(ev) {
    ev.preventDefault();
    buscarDocs();
  }

  /**
   * Copiar, nunca insertar en el compositor: la documentacion esta escrita en
   * lenguaje interno y mandarsela cruda a un cliente seria peor que no
   * tenerla. El agente lee y redacta.
   *
   * @param {string} texto
   * @param {number} i
   */
  async function copiarFragmento(texto, i) {
    try {
      await navigator.clipboard.writeText(texto);
      copiado = i;
      setTimeout(() => (copiado = null), 1600);
    } catch {
      // Portapapeles bloqueado (sin https o sin permiso). El texto esta a la
      // vista para seleccionarlo a mano; no hay nada que avisar.
    }
  }

  // ==========================================================================
  //  VENTANA DE 24 H DE WHATSAPP
  //
  //  Meta solo acepta texto libre dentro de las 24 h desde el último mensaje
  //  DEL CLIENTE. Hasta ahora eso se descubría cuando Enviar fallaba.
  //
  //  Esto INFORMA, no autoriza. Quien decide es Meta al recibir el envío, y
  //  el manejo del rechazo (burbuja `sinEntregar` con el motivo) sigue igual
  //  de vivo: si el reloj de acá está corrido, el que manda es el de allá.
  // ==========================================================================

  /** Lo que dijo el servidor, más el instante MONOTÓNICO en que llegó. */
  let ventanaBase = $state(
    /** @type {{abierta: boolean|null, restante_seg: number|null, recibidoEn: number}|null} */ (
      null
    )
  );

  // Se resincroniza en cada sondeo: 'conversacion' se reemplaza entera, así
  // que un mensaje nuevo del cliente reabre la ventana en pantalla sin
  // recargar, que es justo lo que hace falta cuando alguien está mirando.
  //
  // 'performance.now()' y no 'Date.now()': es un reloj MONOTÓNICO, que no
  // salta si el sistema ajusta la hora (un sync de NTP, un cambio de zona, un
  // portátil que vuelve de suspensión). Con Date.now() un ajuste de reloj
  // hacia atrás haría que el contador CREZCA, y uno hacia adelante cerraría
  // la ventana en pantalla antes de tiempo. Ninguno de los dos avisa.
  $effect(() => {
    const v = conversacion?.ventana_whatsapp;
    ventanaBase = v ? { ...v, recibidoEn: performance.now() } : null;
  });

  /** Sólo para que el contador avance entre sondeos. */
  let tic = $state(performance.now());
  $effect(() => {
    if (!ventanaBase) return;
    const id = setInterval(() => (tic = performance.now()), 15000);
    // Un navegador RALENTIZA los timers de una pestaña en segundo plano --
    // hasta un tic por minuto, o ninguno. Sin esto, volver después de veinte
    // minutos mostraba el contador congelado en donde había quedado. Al
    // volver se recalcula de una y además el sondeo (que ya escucha 'focus')
    // trae el dato autoritativo del servidor.
    const alVolver = () => (tic = performance.now());
    document.addEventListener('visibilitychange', alVolver);
    window.addEventListener('focus', alVolver);
    return () => {
      clearInterval(id);
      document.removeEventListener('visibilitychange', alVolver);
      window.removeEventListener('focus', alVolver);
    };
  });

  // Se descuenta el tiempo TRANSCURRIDO, no se recalcula desde la fecha
  // absoluta: un navegador con la hora corrida daría un contador equivocado
  // que se ve igual de convincente que uno correcto. El instante autoritativo
  // lo puso el servidor; acá sólo se le resta lo que pasó desde que llegó.
  let ventanaRestante = $derived(
    ventanaBase?.restante_seg == null
      ? null
      : Math.max(0, ventanaBase.restante_seg - Math.floor((tic - ventanaBase.recibidoEn) / 1000))
  );

  /** true abierta · false cerrada · null no aplica (otro canal, o el cliente
      nunca escribió). null NO es cerrada: no se bloquea por un dato que no
      existe. */
  let ventanaAbierta = $derived(
    ventanaBase?.abierta == null ? null : ventanaBase.abierta && (ventanaRestante ?? 0) > 0
  );

  let ventanaPorCerrarse = $derived(
    ventanaAbierta === true && (ventanaRestante ?? 0) <= 60 * 60
  );

  /** El cuadro de texto se bloquea SOLO para lo que va al cliente. La nota
      interna sigue disponible: no sale por el canal, asi que la ventana de
      Meta no la gobierna -- y anotar lo que pasa mientras no se puede
      contestar es justo lo que alguien necesita hacer en ese momento. */
  let bloqueadoPorVentana = $derived(ventanaAbierta === false && modo !== 'nota');

  /* Hilo REAL de WhatsApp que atiende la IA: acá no se puede "continuar la
      conversación". Ese camino le hablaba al asistente como si fuera el
      cliente -- /chat nunca envía a Meta--, así que dejaba guardado un mensaje
      que el cliente no escribió y le movía la ventana de 24 h. El motor ya lo
      rechaza (403); esto evita ofrecer un gesto que no puede funcionar.
      Tomar el control para responder como persona es "Intervenir", que llega
      en una fase posterior (SPEC/CONTRATO_RELEVO_IA_HUMANO.md, T8).
      Cubre TODO lo que le llega al cliente: texto, imagen, documento, nota de
      voz y plantilla. Solo la nota interna sigue, porque no sale del equipo. */
  let bloqueadoPorIA = $derived(
    !escalada && !chatCerrado && conversacion.canal === 'whatsapp' && modo !== 'nota'
  );

  let interviniendo = $state(false);
  let errorIntervenir = $state('');

  /* Tomar el control de una conversacion que atiende la IA. Solo adquiere el
      control: no le manda nada al cliente. El compositor se habilita cuando el
      motor CONFIRMA (se relee la conversacion), nunca antes: si otra persona
      intervino primero, el 409 lo dice y no se habilita nada. */
  /* DEVOLVER LA CONVERSACION A LA IA. La inversa de intervenir().
     Hasta el 22/09/2026 esto solo existia pegado a un envio: el modo
     "responder y devolver" manda un mensaje y, si sale, devuelve. Quien
     queria devolver sin decir nada no tenia como, y en produccion alguien
     apreto el boton esperando eso -- el cliente escribio dos veces mas y la
     IA no contesto, porque el control seguia en 'humano'.

     UN SOLO BOTON QUE HACE LO QUE SU NOMBRE DICE, y con algo escrito hace las
     dos cosas: si hay texto lo manda Y devuelve (que es el camino de siempre,
     con su garantia -- la conversacion vuelve SOLO si el mensaje sale); si no
     hay texto, devuelve y punto. Obligar a escribir un mensaje de relleno
     para poder devolver es peor que no decir nada. */
  let devolviendoAIA = $state(false);
  let errorDevolver = $state('');

  async function devolverAIA() {
    if (devolviendoAIA || enviando) return;
    errorDevolver = '';
    if (entrada.trim()) {
      // Con texto: el camino de siempre. `enviar()` lee `modo` para decidir,
      // asi que la intencion se fija ANTES de llamarlo.
      modo = 'responder_y_devolver';
      await enviar();
      return;
    }
    devolviendoAIA = true;
    try {
      const resp = await fetch(`/api/conversaciones/${conversacion.id}/devolver`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ clave_operacion: crypto.randomUUID() })
      });
      const datos = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        errorDevolver = datos.error || 'No se pudo devolver la conversacion.';
      } else {
        modo = 'responder';
        invalidate('app:conversaciones');
        await refrescarRelevo();
      }
    } catch (/** @type {any} */ err) {
      errorDevolver = err?.message || 'No se pudo devolver la conversacion.';
    } finally {
      devolviendoAIA = false;
    }
  }

  async function intervenir() {
    if (interviniendo) return;
    interviniendo = true;
    errorIntervenir = '';
    try {
      const resp = await fetch(`/api/conversaciones/${conversacion.id}/intervenir`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ clave_operacion: crypto.randomUUID() })
      });
      const datos = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        errorIntervenir = datos.error || 'No se pudo tomar el control.';
      } else {
        await refrescarRelevo();
      }
      await sondearMensajesNuevos();
    } catch (/** @type {any} */ err) {
      errorIntervenir = err?.message || 'No se pudo tomar el control.';
    } finally {
      interviniendo = false;
    }
  }

  function comoDuracion(/** @type {number} */ seg) {
    const h = Math.floor(seg / 3600);
    const m = Math.floor((seg % 3600) / 60);
    return h > 0 ? `${h} h ${m} min` : `${m} min`;
  }

  // --- plantillas -----------------------------------------------------------
  //  Se piden recién cuando alguien las necesita: es una llamada en vivo a
  //  Meta, y la mayoría de las conversaciones se atienden con la ventana
  //  abierta. Pedirlas en cada carga del hilo sería pagarlas siempre para
  //  usarlas casi nunca.

  let eligiendoPlantilla = $state(false);
  let plantillas = $state(/** @type {any[]} */ ([]));
  let cargandoPlantillas = $state(false);
  let errorPlantillas = $state('');
  let plantillaElegida = $state(/** @type {any} */ (null));
  let valoresPlantilla = $state(/** @type {string[]} */ ([]));
  let enviandoPlantilla = $state(false);

  async function abrirPlantillas() {
    if (bloqueadoPorIA) return;
    eligiendoPlantilla = true;
    plantillaElegida = null;
    if (plantillas.length || cargandoPlantillas) return;
    cargandoPlantillas = true;
    errorPlantillas = '';
    try {
      const resp = await fetch('/api/canales/plantillas');
      const datos = await resp.json();
      if (!resp.ok) {
        errorPlantillas = datos.error || 'No se pudieron leer las plantillas.';
        return;
      }
      plantillas = datos.plantillas ?? [];
      // Distinguir "no hay ninguna aprobada" de "hay, pero ninguna lista":
      // en el segundo caso alguien está esperando una aprobación de Meta y
      // eso se resuelve solo; en el primero hay que ir a crear una.
      if (!plantillas.length && (datos.total_en_meta ?? 0) > 0) {
        errorPlantillas =
          `Esta cuenta tiene ${datos.total_en_meta} plantilla(s) en Meta, pero ` +
          `ninguna aprobada todavía. Hasta que Meta apruebe una no hay forma ` +
          `de escribirle al cliente fuera de la ventana.`;
      }
    } catch (/** @type {any} */ err) {
      errorPlantillas = err?.message || 'No se pudieron leer las plantillas.';
    } finally {
      cargandoPlantillas = false;
    }
  }

  /** Si hay alguna plantilla que sirva para RETOMAR UN CASO.

      Meta clasifica cada plantilla, y la categoria no es una etiqueta
      cosmetica: una MARKETING existe para promocionar, se le puede haber
      dado de baja al cliente, y llega con la cara equivocada cuando lo que
      se quiere es seguir una falla de servicio. UTILITY es la que
      corresponde.

      Se mira la categoria y no el texto: el texto lo escribio alguien y
      puede decir cualquier cosa; la categoria la aprobo Meta.

      Hoy Rapilink tiene UNA sola aprobada, MARKETING, y su encabezado dice
      "Bienvenido a Isergy". Sin este aviso la pantalla ofreceria una salida
      que en la practica no lo es. */
  let hayPlantillaDeServicio = $derived(
    plantillas.some((p) => ['UTILITY', 'SERVICE'].includes((p.categoria ?? '').toUpperCase()))
  );

  function elegirPlantilla(/** @type {any} */ p) {
    plantillaElegida = p;
    valoresPlantilla = Array.from({ length: cuantosValores(p) }, () => '');
  }

  /** Cómo se rotula cada campo: el nombre real si la plantilla usa parámetros
      nombrados, y de qué parte es cuando el encabezado también tiene. */
  let etiquetasPlantilla = $derived(etiquetasDe(plantillaElegida));

  /** El texto tal como lo va a leer el cliente. Se arma acá sólo para la
      vista previa: el que se envía y se guarda lo arma el motor, con la
      plantilla que vuelve a leer de Meta en ese momento. El reparto de los
      valores es el mismo de los dos lados (plantillas.js lo explica). */
  let vistaPreviaPlantilla = $derived(vistaPrevia(plantillaElegida, valoresPlantilla));

  let plantillaCompleta = $derived(sePuedeEnviar(plantillaElegida, valoresPlantilla));

  /** Por qué no se puede enviar, cuando el motivo no es un campo sin llenar. */
  let plantillaBloqueada = $derived(motivoDeBloqueo(plantillaElegida));

  async function enviarPlantilla() {
    if (!plantillaElegida || enviandoPlantilla || !plantillaCompleta || bloqueadoPorIA) return;
    enviandoPlantilla = true;
    errorPlantillas = '';
    try {
      const resp = await fetch(`/api/conversaciones/${conversacion.id}/plantilla`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          plantilla: plantillaElegida.nombre,
          variables: valoresPlantilla,
          clave_idempotencia: crypto.randomUUID()
        })
      });
      const datos = await resp.json();
      if (!resp.ok) {
        errorPlantillas = datos.error || 'No se pudo enviar la plantilla.';
        return;
      }
      eligiendoPlantilla = false;
      if (await seguirEnLaNueva(datos)) return;
      // Si el canal la rechazó, se dice acá y además queda en la burbuja: el
      // aviso de arriba desaparece y el mensaje se queda en el hilo.
      if (datos.aviso) error = `Se guardó pero no salió: ${datos.aviso}`;
      await sondearMensajesNuevos();
      requestAnimationFrame(() => hiloRef?.alFinal(true));
    } catch (/** @type {any} */ err) {
      errorPlantillas = err?.message || 'No se pudo enviar la plantilla.';
    } finally {
      enviandoPlantilla = false;
    }
  }

  async function enviar() {
    const texto = entrada.trim();
    // `enviando` es la guarda del doble envío: Enter repetido, doble clic y el
    // botón entran todos por acá y salen sin hacer nada mientras el anterior
    // siga en vuelo. Es lo que impide que la clave de idempotencia se
    // regenere: no hay segundo intento hasta que el primero termina.
    if (!texto || enviando) return;
    avisoDevolucion = null;

    // El caso frontera: empezó a escribir con la ventana abierta y pulsa
    // Enviar después del vencimiento. El borrador NO se pierde -- se corta
    // ANTES de vaciar 'entrada' -- y se le ofrece la salida que sí existe.
    //
    // Vale para las dos ramas de abajo, no sólo la escalada. Si no está
    // escalada, lo que se escribe acá entra como si lo hubiera dicho el
    // cliente y contesta el asistente -- y ESA respuesta también sale por
    // WhatsApp, así que también la rechaza Meta. Dejarla pasar sería además
    // peor que un envío fallido: escribiría un mensaje de cliente que el
    // cliente no mandó, y la ventana pasaría a verse abierta por un mensaje
    // nuestro. Justo lo que este cálculo existe para no hacer.
    //
    // (Corrección 16/09/2026: esa respuesta NO sale por WhatsApp -- /chat no
    // envía a ningún medio. El daño era igual: el mensaje falso del cliente
    // quedaba guardado. Hoy ese camino está cerrado para hilos reales; ver
    // bloqueadoPorIA.)
    if (bloqueadoPorIA) return;
    if (ventanaAbierta === false) {
      error =
        'La ventana de 24 h de WhatsApp se cerró mientras escribías. Tu texto ' +
        'sigue acá; para volver a contactar al cliente hay que usar una plantilla.';
      abrirPlantillas();
      return;
    }

    entrada = '';
    enviando = true;
    error = '';

    if (escalada || chatCerrado) {
      // Una sola burbuja: lo que el agente escribio ES la respuesta, no hay
      // nada que "contestar" del otro lado.
      // La intención se congela ACÁ, con la burbuja. Si se leyera `modo` más
      // tarde, un clic en otra pestaña del compositor mientras el envío está
      // en vuelo cambiaría lo que el reintento le pide al motor.
      // En un chat cerrado no se devuelve en el mismo paso (T21): primero se
      // escribe, y la conversación nueva se devuelve a la IA después.
      const devolviendo = modo === 'responder_y_devolver' && !chatCerrado;
      const burbuja = {
        rol: 'assistant',
        // Lo escribió quien está en esta sesión, y eso SÍ se sabe. Sin el
        // origen, autorDe() la dibujaba como «Origen no registrado» -- la
        // etiqueta de las filas viejas -- sobre un mensaje de hace un segundo.
        origen: 'humano',
        autor_nombre: data.yo?.nombre || null,
        contenido: texto,
        creado_en: new Date().toISOString(),
        // La clave viaja con la burbuja: "Reintentar" la reusa y el motor
        // reintenta la entrega de ESA fila en vez de guardar otra (D15).
        clave_idempotencia: crypto.randomUUID(),
        // Y la intención viaja con ella por el mismo motivo: reintentar un T6
        // como si fuera un envío normal dejaría la conversación en manos de la
        // persona sin que nadie lo hubiera decidido.
        devolver: devolviendo,
        /** @type {string|null} */ sinEntregar: null
      };
      mensajes.push(burbuja);
      // Forzado, no condicional: el efecto de arriba solo sigue al que ya
      // estaba mirando el final, y quien acaba de apretar Enviar quiere ver
      // lo que envio aunque hubiera subido a releer algo.
      hiloRef?.forzarAlFinal(mensajes.length);
      try {
        const resp = await fetch(`/api/conversaciones/${conversacion.id}/humano`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            mensaje: texto,
            clave_idempotencia: burbuja.clave_idempotencia,
            devolver_al_asistente: devolviendo,
            // Sin marcar = null = cierra la espera que hubiera (contrato T5).
            pendiente_interno:
              !devolviendo && quedaEnEspera ? notaEspera.trim() || 'En espera' : null,
            pendiente_interno_hasta:
              !devolviendo && quedaEnEspera ? horaDeEspera(esperaHasta) : null
          })
        });
        const datos = await resp.json();
        if (resp.ok && (await seguirEnLaNueva(datos))) return;
        if (resp.ok && !devolviendo) {
          // Lo que la pantalla muestra ya, sin esperar al sondeo: la marca se
          // envió con la respuesta y el motor la abrió o la cerró (T5).
          conversacion.pendiente_interno_desde = quedaEnEspera ? new Date().toISOString() : null;
          conversacion.pendiente_interno_nota = quedaEnEspera ? notaEspera.trim() || 'En espera' : null;
          conversacion.pendiente_interno_hasta = quedaEnEspera ? horaDeEspera(esperaHasta) : null;
          quedaEnEspera = false;
          notaEspera = '';
          esperaHasta = '';
          textoAntesDelBorrador = null;
        }
        if (!resp.ok && chatCerrado && datos?.codigo === 'hay_conversacion_abierta') {
          // No se guardó ni se envió nada: la burbuja se va y el texto vuelve.
          const i = mensajes.findIndex((m) => m.clave_idempotencia === burbuja.clave_idempotencia);
          if (i >= 0) mensajes.splice(i, 1);
          entrada = texto;
          continuaEn = datos.conversation_id || null;
          error = 'El cliente ya escribió de nuevo y este chat sigue en otra conversación. Tu texto sigue acá.';
          return;
        }
        avisoDevolucion = estadoDeDevolucion({ pedida: devolviendo, ok: resp.ok, datos });
        if (!resp.ok) {
          error = datos.error || 'No se pudo guardar la respuesta.';
        } else if (datos.aviso) {
          // Se guardo pero NO salio por el canal. El caso mas comun es la
          // ventana de 24 h de WhatsApp. Va marcado en la burbuja y no solo
          // como error suelto: dentro de un rato el aviso de arriba ya no
          // esta, y la burbuja sigue ahi pareciendo entregada.
          // Sobre la burbuja que está EN el hilo, buscada por su clave: si el
          // sondeo ya la fundió con la fila real, `burbuja` es otro objeto.
          const enHilo = mensajes.find((m) => m.clave_idempotencia === burbuja.clave_idempotencia);
          if (enHilo) enHilo.sinEntregar = datos.aviso;
          error = datos.aviso;
        }
        if (datos.devuelto_al_asistente) {
          conversacion.control_efectivo = 'ia';
          conversacion.control = 'ia';
          conversacion.escalada_a_humano = false;
          conversacion.necesita_atencion_humana = false;
          modo = 'responder';
          invalidate('app:conversaciones');
        }
        // Fuera del `if`: una devolución que NO se aplicó también deja su
        // evento ('devolucion_fallida'), y ese es justo el movimiento que
        // alguien va a querer ver en el registro.
        if (devolviendo) await refrescarRelevo();
      } catch (/** @type {any} */ err) {
        error = err?.message || 'No se pudo guardar la respuesta.';
        // Un error de transporte NO es "no salió": la petición pudo haber
        // llegado. Se dice que no se sabe, y el control se queda donde está.
        avisoDevolucion = estadoDeDevolucion({ pedida: devolviendo, ok: false, datos: null });
      } finally {
        enviando = false;
      }
      return;
    }

    mensajes.push({ rol: 'user', contenido: texto, creado_en: new Date().toISOString() });
    hiloRef?.forzarAlFinal(mensajes.length);
    try {
      const resp = await fetch(`/api/conversaciones/${conversacion.id}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          mensaje: texto,
          usuario_externo: conversacion.usuario_externo,
          rol_efectivo: conversacion.rol_efectivo,
          canal: conversacion.canal
        })
      });
      const datos = await resp.json();
      if (!resp.ok) {
        error = datos.error || 'El asistente no pudo responder.';
        return;
      }
      mensajes.push({
        rol: 'assistant',
        contenido: datos.respuesta,
        creado_en: new Date().toISOString(),
        id: datos.mensaje_id,
        caso_marcado: null
      });
    } catch (/** @type {any} */ err) {
      error = err?.message || 'No se pudo contactar al asistente.';
    } finally {
      enviando = false;
    }
  }

  /** @param {SubmitEvent} evento */
  /* EL EVENTO ES OPCIONAL, Y ESA ES LA CORRECCION (22/09/2026).
     Esta funcion llega por dos caminos: el `onsubmit` del formulario, que
     trae evento y hay que frenarlo para que el navegador no recargue; y la
     tecla Enter del cuadro de texto, que llama `onEnviar?.()` SIN argumento.
     Por el segundo camino esto tiraba TypeError antes de llegar a `enviar()`:
     Enter no mandaba nada y en la pantalla no pasaba absolutamente nada --
     ni un error, ni un intento. Reportado desde produccion. */
  function alEnviar(evento) {
    evento?.preventDefault();
    enviar();
  }
</script>

<!-- ── CENTRO: la conversación ────────────────────────────────────────────── -->
<section class="centro">
  <ConversationHeader
    {conversacion}
    contextoAbierto={pantallaAncha ? !contextoRecogido : contextoAbierto}
    rotulos={data.rotulos ?? {}}
    ficha={fichaCliente?.cliente ?? null}
    onAlternarContexto={alternarContexto}
    catalogoEtiquetas={data.etiquetas_del_equipo ?? []}
    etiquetasAsignadas={etiquetasChat}
    {guardandoEtiquetas}
    {errorEtiquetas}
    onCambiarEtiquetas={cambiarEtiquetas}
    onMarcarNoLeida={ofreceNoLeida ? marcarNoLeida : undefined}
    {marcandoNoLeida}
    {avisoLectura}
  />

  <HandoffControls
    {conversacion}
    {caso}
    rotulos={data.rotulos ?? {}}
    areas={data.areas ?? {}}
    {escalandoArea} {errorEscalarArea} onEscalarArea={escalarArea}
    operadores={operadores ?? []}
    {iaEnPausa} {escalada} {atendida} {esMia} {asignadaA} {esAdmin} {gobernada}
    {estadoUnico}
    {marcandoAtendida} {errorAtender} onAtender={marcarAtendida}
    {resolviendo} {errorResolver} onResolver={resolver}
    cerrando={panelCierre && conversacion.estado !== 'cerrada'}
    bind:reasignando bind:destinoReasignar bind:motivoReasignar
    {guardandoReasignar} {errorReasignar} onReasignar={reasignar}
  />

  {#if panelCierre && conversacion.estado !== 'cerrada'}
    <CierrePanel
      catalogo={catalogoDesenlaces}
      {errorCatalogo}
      guardando={resolviendo}
      error={errorResolver}
      onCerrar={confirmarCierre}
      onCancelar={() => (panelCierre = false)}
    />
  {/if}

  <!-- Tomar un caso escalado empieza siempre igual: leer el hilo entero para
       reconstruir que queria el cliente, que alcanzo a hacer el asistente,
       que se le prometio y que falta. Los tres primeros textos los ESCRIBE el
       modelo al evaluar la escalada y hasta ahora solo iban a la descripcion
       del ticket del CRM -- quien atendia desde acá no los veia nunca.

       Solo se dibuja lo que existe de verdad. Ojo con la razon, que hasta el
       08/09/2026 estaba mal escrita aca: no es que "antes del 06/09 estos
       campos estan vacios". Medido contra produccion, estaban vacios en las
       52 conversaciones escaladas, sin excepcion -- el evaluador los tenia
       como opcionales y no los completaba nunca. Se corrigio del lado que
       los produce (nucleo/seguimiento/escalamiento.py); las 52 viejas se
       quedan vacias igual, y por eso el estado vacio tiene que seguir
       diciendo algo util en vez de un renglon en blanco. -->
  {#if hayResumenDelCaso}
    <!-- Rojo solo si espera a una persona y nadie la tomó (04/11/2026). -->
    <EscalationSummary
      {resumenEscalada}
      urgente={estadoUnico.clave === 'espera'}
      conversacionId={conversacion?.id ?? ''}
      sello={{
        resumen_en: conversacion?.resumen_en ?? null,
        resumen_por: conversacion?.resumen_por ?? null,
        resumen_origen: conversacion?.resumen_origen ?? null
      }}
      ultimoMensajeCliente={conversacion?.ultimo_mensaje_cliente ?? null}
      onResumido={(/** @type {any} */ d) => {
        //  Se pone ya, sin esperar al sondeo: quien tocó el botón tiene que
        //  ver el resumen nuevo apenas termina. La nota con el anterior llega
        //  con el sondeo del hilo, como cualquier nota.
        conversacion = {
          ...conversacion,
          resumen: d.resumen,
          escalada_siguiente_paso: d.siguiente_paso,
          resumen_en: d.resumen_en,
          resumen_por: d.resumen_por,
          resumen_origen: d.resumen_origen
        };
        invalidate('app:conversaciones');
      }}
    />
  {/if}

  {#if continuaEn}
    <p class="chat-aviso" role="status">
      Este chat sigue en otra conversación.
      <a href="/conversaciones/{continuaEn}">Ir a la conversación actual</a>
    </p>
  {:else if hayMasReciente}
    <!-- D8: se llegó por un enlace a una conversación vieja del chat. -->
    <p class="chat-aviso" role="status">
      Esta es una conversación anterior de este chat.
      <a href="/conversaciones/{chat.mas_reciente_id}">Ir a la conversación actual</a>
    </p>
  {/if}
  {#each otrasAbiertas as otra (otra)}
    <p class="chat-aviso" role="status">
      Este chat tiene otra conversación abierta, más vieja: puede estar esperando a una persona.
      <a href="/conversaciones/{otra}">Abrirla</a>
    </p>
  {/each}
  {#if posterioresCerradas.length}
    <p class="chat-aviso" role="status">
      Este chat tiene una conversación más reciente, ya cerrada.
      <a href="/conversaciones/{posterioresCerradas[posterioresCerradas.length - 1]}">Verla</a>
    </p>
  {/if}

  <MessageThread
    bind:this={hiloRef}
    {hilo}
    cantidadMensajes={mensajes.length}
    conversacionId={conversacion.id}
    nombreCliente={conversacion.nombre_cliente ?? ''}
    {casos}
    escribiendo={enviando && !escalada && !chatCerrado}
    {reintentando}
    onReintentar={reintentar}
    onVerAnteriores={verAnteriores}
    {cargandoAnteriores}
    puedeReintentar={conversacion.estado === 'abierta'}
    rolActivo={conversacion.rol_efectivo ?? ''}
  />

  <!-- El aviso gris «Esta conversación está cerrada. Si le escribís, se abre
       una nueva…» se fue el 04/11/2026: lo dice la línea de estado de arriba
       (estado-unico.js, `detalle` de la cerrada), y con la ventana de WhatsApp
       cerrada la pantalla llegaba a repetir lo mismo cuatro veces. -->
  {#if conversacion.estado === 'abierta' || chatCerrado}
    <MessageComposer
      {conversacion} {error} escalada={escalada || chatCerrado} {chatCerrado} {enviando} {avisoDevolucion}
      {bloqueadoPorIA} {bloqueadoPorVentana}
      {interviniendo} {errorIntervenir}
      {adjunto} {grabando} {grabPausada} {segundos} {limites}
      {ventanaAbierta} {ventanaRestante} {ventanaPorCerrarse}
      bind:quedaEnEspera bind:notaEspera bind:esperaHasta
      {pidiendoBorrador} {errorBorrador} puedeDeshacerBorrador={textoAntesDelBorrador !== null}
      onPedirBorrador={pedirBorrador} onDeshacerBorrador={deshacerBorrador}
      {plantillas} {cargandoPlantillas} {errorPlantillas}
      {enviandoPlantilla} {plantillaCompleta}
      {vistaPreviaPlantilla} {hayPlantillaDeServicio}
      {etiquetasPlantilla} {plantillaBloqueada}
      bind:entrada bind:modo bind:campoTexto
      bind:adjuntarAbierto bind:emojisAbiertos bind:arrastrando
      bind:eligiendoPlantilla bind:plantillaElegida bind:valoresPlantilla
      {EMOJIS} {reloj} {comoDuracion}
      onEnviar={alEnviar} onGuardarNota={guardarNota}
      onSoltar={alSoltar} onPegar={alPegar} onElegirArchivo={alElegirArchivo}
      onQuitarAdjunto={quitarAdjunto} onEnviarAdjunto={enviarAdjunto}
      onGrabar={grabar} onPausar={pausarGrabacion} onParar={pararGrabacion}
      onCancelarGrabacion={cancelarGrabacion}
      onPonerEmoji={ponerEmoji} onAbrirPlantillas={abrirPlantillas}
      onElegirPlantilla={elegirPlantilla} onEnviarPlantilla={enviarPlantilla}
      onIntervenir={intervenir}
      onDevolver={devolverAIA} {devolviendoAIA} {errorDevolver}
      respuestasRapidas={data.respuestas_rapidas ?? []}
    />
  {/if}
</section>

<!-- ── DERECHA: el contexto de la conversación ────────────────────────────
     Todo lo que ayuda a contestar pero no es la conversación: el ticket, qué
     hizo el asistente y qué dice la documentación. Antes vivía apilado encima
     del hilo y lo empujaba fuera de la vista. -->
{#if contextoAbierto}
  <!-- Fondo para cerrar el panel al hacer clic afuera. Solo existe mientras el
       panel está desplegado sobre el hilo. -->
  <button
    type="button"
    class="info-fondo"
    aria-label="Cerrar contexto"
    onclick={() => (contextoAbierto = false)}
  ></button>
{/if}

<!-- La columna de contexto es una de las TRES ZONAS, siempre. Hasta el
     21/09/2026 se encogía a 0px cuando no había caso, herramientas, etiqueta
     ni retención -- la mayoría de las conversaciones--, y entonces la única
     puerta era el botón "Contexto" del encabezado. El resultado medido era
     una columna de ancho 0 con cuatro controles enfocables fuera de la
     pantalla, y la sensación de una pantalla secundaria escondida en vez de
     una tercera zona.
     Lo que hay siempre --quién es el cliente, qué se le hizo al equipo, la
     retención, qué consultó el asistente-- alcanza para que la columna diga
     algo. Cuando una sección no tiene dato, lo dice con su propio texto, que
     para eso existe. -->
<aside
  class="info"
  class:abierto={contextoAbierto}
  class:recogida={contextoRecogido}
  aria-label="Contexto de la conversación"
>
  <!-- UN SOLO BOTÓN EN ANCHA (10/11/2026). Había dos que hacían lo mismo: el
       de la cabecera y este. En ancha queda solo el de la cabecera, que
       alterna recoger/expandir y cambia de ícono, siempre en el mismo lugar.
       En angosta el panel es un cajón ENCIMA del hilo que tapa la cabecera, y
       ahí sí hace falta cerrarlo desde adentro: con una cruz, porque es un
       cajón que se cierra. Solo ícono, con el nombre en 'aria-label' y
       'title'. -->
  {#if !pantallaAncha}
    <button
      type="button"
      class="v2-btn v2-btn-sm info-cerrar"
      onclick={() => (contextoAbierto = false)}
      aria-label="Cerrar el panel de contexto"
      title="Cerrar el panel de contexto"
    >
      <X size={16} aria-hidden="true" />
    </button>
  {/if}

  <ContextTabs
    pestanas={pestanasContexto}
    activa={pestanaContexto}
    onIr={(/** @type {string} */ id) => (pestanaContexto = id)}
  />

  <!-- EL REPARTO. Los diez paneles son los mismos de siempre y ninguno se
       fue; lo único que cambió es en cuál de las cinco pestañas vive cada
       uno. Va escrito acá, al lado de los paneles, para que se pueda
       verificar de un vistazo contra el manifiesto. -->
  <div class="info-cuerpo">
    {#if pestanaContexto === 'cliente'}
      <CustomerPanel {conversacion} ficha={fichaCliente?.cliente ?? null}
        consultando={fichaCliente === undefined}
        cuenta={cuenta ?? null} consultandoCuenta={cuenta === undefined} />

    {:else if pestanaContexto === 'equipo'}
      <NetworkPanel
        acciones={accionesEquipo}
        serial={conversacion?.equipo?.sn_onu ?? null}
        optica={optica ?? null}
        consultandoAlAbrir={optica === undefined}
        conversacionId={conversacion.id}
        profundaSola={!!conversacion?.escalada_a_humano && conversacion.estado !== 'cerrada'}
      />

    {:else if pestanaContexto === 'caso'}
      <!-- Todo lo que es EL CASO, no la conversación: el caso del CRM, quién
           lo tiene allá (que puede no ser el dueño de Dexter -- D28), lo que
           se creó o cerró en sistemas externos, y la retención. La referencia
           pone RETENTION en esta misma pestaña. -->
      <!-- TRES BLOQUES SEPARADOS, como la referencia (DEXTER CONVERSATION /
           CRM CASE / OPERATIONAL TICKET) mas RETENTION. No es maquetacion:
           separarlos es lo que hace VISIBLE que el dueño del ticket del CRM
           puede no ser el dueño de la conversacion en Dexter -- D28, y Dexter
           es la fuente de verdad. Mezclados bajo un solo titulo, esa
           diferencia hay que deducirla. -->
      <!-- LOS ROTULOS DE SECCION AHORA SON DEL PANEL, no de la pestaña.
           `CasePanel` dibuja sus tres bloques (Dexter / CRM / operativo) con
           sus propios encabezados, porque cuáles existen depende de sus
           datos: una conversación sin caso en el CRM no tiene ese bloque, y
           un rótulo puesto desde acá quedaba encabezando el vacío. Los que
           siguen sí son de la pestaña: encabezan paneles que no saben en qué
           pantalla los montaron. -->
      <CasePanel
        {caso} {conversacion} {owners} {ownerActual} {cargandoCaso}
        rotulos={data.rotulos ?? {}}
        asignadaDexter={asignadaA}
        bind:asignadoA bind:listaAbierta bind:formularioAsignar
      />

      <AssigneesPanel asignados={data.asignados_crm ?? null}
                      aCargoEnDexter={conversacion.asignada_a_nombre ?? ''} />

      <p class="seccion-ctx seccion-ctx-sep">Efectos en sistemas externos</p>
      <SyncPanel {sincronizaciones} />

      <p class="seccion-ctx seccion-ctx-sep">Retención</p>
      <RetentionToggle
        {conservada} {guardandoConservar} {errorConservar}
        bind:motivoConservar bind:pidiendoMotivo
        onGuardar={guardarConservar}
      />

    {:else if pestanaContexto === 'actividad'}
      <ActivityPanel eventos={relevo} />

    {:else if pestanaContexto === 'herramientas'}
      <!-- Lo que HIZO y lo que PROPONE el asistente. Las acciones propuestas
           entran acá y no en otra parte porque son la salida de ese proceso,
           esperando que una persona las apruebe -- y como quedan detrás de una
           pestaña, la pestaña lleva su número (ver `pestanasContexto`). -->
      <!-- DOS BLOQUES CON ROTULO, como la referencia (AI PROCESS /
           DOCUMENTATION). Antes los tres paneles se apilaban sin encabezado y
           no se veia donde terminaba lo que hizo el asistente y donde
           empezaban las guias. Los rotulos viven acá y no dentro de cada
           panel porque son de la PESTAÑA: el mismo TracePanel, montado en
           otro lado, no tendria por que traerlos. -->
      <p class="seccion-ctx">Lo que hizo el asistente</p>
      <ActionsPanel {acciones} aprobando={aprobandoAccion} onAprobar={aprobarAccion}
        rechazando={rechazandoAccion} onRechazar={rechazarAccion} />
      <TracePanel
        {herramientas} {diagnostico} {contrasteUtil} {pasoMarcado}
        motivoBloqueo={MOTIVO_BLOQUEO}
        onIrAlPaso={irAlPaso}
      />

      <p class="seccion-ctx seccion-ctx-sep">Documentación</p>
      <DocumentationPanel
        {sugerencias} {buscandoDocs} {errorDocs} {mejorSimilitud} {copiado}
        bind:consultaDocs bind:expandido
        onAbrir={alAbrirDocs} onBuscar={alBuscarDocs} onCopiar={copiarFragmento}
      />
    {/if}
  </div>
</aside>

<style>
  /* ── el chat del número: avisos de tramo (21/10/2026) ────────────────── */
  .chat-aviso {
    margin: 6px 16px;
    padding: 6px 10px;
    border: 1px solid var(--bandeja-borde);
    border-radius: 3px;
    background: var(--bandeja-superficie-suave);
    color: var(--bandeja-texto-2);
    font-size: 12px;
  }
  .chat-aviso a {
    margin-left: 6px;
    text-decoration: underline;
  }

  /* ── columna del centro: la conversación ────────────────────────────── */
  /* El centro en blanco y el contexto apenas gris (04/11/2026): la
     conversación es lo que se viene a leer, y el contraste de superficies
     dice cuál de las dos columnas es la principal sin un filete más. */
  .centro {
    flex: 1;
    min-width: 0;
    min-height: 0;
    display: flex;
    flex-direction: column;
    background: var(--bandeja-superficie);
  }

  /* ── columna de la derecha: el contexto ─────────────────────────────── */
  .info {
    /* Superficie propia, como las otras dos zonas. Desde el 04/11/2026 es el
       gris apenas marcado del lienzo y no blanco: el blanco es del centro, y
       con el filete de la izquierda la columna sigue leyéndose como panel. */
    background: var(--bandeja-canvas);
    /* Ningun contenido de esta columna puede desbordarla. Es la red por si
       algo nuevo se agrega sin acordarse de truncarlo. */
    overflow-x: hidden;
    /* 350px, el número EXACTO de la referencia. Se pudo usar recién cuando
       la Bandeja pasó a ocupar la pantalla entera: mientras convivía con la
       barra lateral del CRM había que repartir en proporción sobre los 1218
       que quedaban. Ahora 360/730/350 sobre 1440 cierra igual que el diseño.
       Y las cinco pestañas respiran: 350/5 = 70 por pestaña, que es
       justamente el ancho que tienen en la referencia. */
    width: 350px;
    flex: none;
    min-height: 0;
    overflow-y: auto;
    /* El padding se fue a `.info-cuerpo`: la tira de pestañas va pegada arriba
       y de borde a borde, como en la referencia. Con el padding acá quedaba
       hundida 16px de cada lado y con el filete inferior cortado. */
    padding: 0;
    border-left: 1px solid var(--v2-line);
  }

  .info-cuerpo {
    padding: 12px 14px 20px;
  }

  /* El rótulo de una sección DENTRO de una pestaña. Misma forma que
     `.panel-titulo` --mono, versalita, apagado-- porque es lo mismo: un
     rótulo. Va acá y no en bandeja.css porque sólo esta columna agrupa
     paneles bajo un encabezado propio. */
  /* LA BARRA DE SECCION, como la referencia dibuja AI PROCESS y
     DOCUMENTATION: versalita en mono sobre una franja con su propio fondo y
     un filete abajo, no un texto suelto flotando sobre el panel.

     El cambio (22/09/2026) es de legibilidad, no de gusto: estos rótulos
     encabezan paneles que a su vez traen rótulos propios --`.panel-titulo`
     usa exactamente la misma tipografía-- así que un rótulo de PESTAÑA y uno
     de PANEL se veían idénticos y no se distinguía cuál abarcaba a cuál. El
     fondo y el filete son lo que marca la jerarquía. */
  .seccion-ctx {
    margin: 0 0 10px;
    padding: 5px 9px;
    border: 1px solid var(--bandeja-borde);
    border-radius: var(--bandeja-radio-sm);
    background: var(--bandeja-superficie);
    /* Escrito normal desde el 04/11/2026, como todos los rótulos de la
       Bandeja. La jerarquía la siguen marcando la franja y el filete. */
    font-family: var(--bandeja-sans);
    font-size: var(--bandeja-rotulo-tam);
    font-weight: 600;
    color: var(--bandeja-texto);
  }

  .seccion-ctx-sep {
    margin-top: 18px;
  }
  /* Por encima de 1240px la columna está siempre a la vista: ni botón para
     cerrarla, ni fondo que interceptar. El del encabezado que la abre vive
     con el encabezado. */
  .info-fondo {
    display: none;
  }
  /* En ancha el botón de la columna la RECOGE, y se despliega de nuevo con
     «Contexto» en la cabecera. Va chico y a la derecha, arriba de las
     pestañas. */
  .info-cerrar {
    display: flex;
    align-items: center;
    justify-content: center;
    /* Cuadrado: solo ícono (10/11/2026). */
    width: 32px;
    height: 32px;
    padding: 0;
    margin: 8px 8px 0 auto;
  }
  @media (min-width: 1241px) {
    .info.recogida {
      display: none;
    }
  }
  .info-fondo {
    position: fixed;
    inset: 0;
    z-index: 55;
    background: rgba(28, 25, 23, 0.18);
    border: 0;
    padding: 0;
    cursor: default;
  }
  @media (max-width: 1240px) {
    .info-fondo {
      display: block;
    }
  }
  @keyframes latir {
    50% {
      opacity: 0.25;
    }
  }

  .adjunto-otro {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    margin-top: 6px;
    font-size: 11.5px;
    color: inherit;
    opacity: 0.85;
  }

  /* Debajo de 1240px las tres columnas ahogan el hilo. El contexto deja de
     estar fijo al lado y pasa a abrirse con el botón del encabezado -- no
     desaparece: el ticket y la documentación siguen estando a un clic. */
  @media (max-width: 1240px) {
    .info {
      display: none;
    }
    .info.abierto {
      display: block;
      position: fixed;
      top: 0;
      right: 0;
      bottom: 0;
      /* 360px: el ancho del cajón en la pantalla de tablet de la referencia.
         Estaba en 340 --el de la columna fija de entonces-- y la columna ya
         creció a 350, así que el cajón mostraba menos que el panel que
         reemplaza. El `88vw` sigue acotándolo en teléfonos. */
      width: min(360px, 88vw);
      z-index: 60;
      background: var(--v2-paper);
      box-shadow: -8px 0 24px rgba(0, 0, 0, 0.12);
    }
    .info-cerrar {
      display: inline-flex;
      margin-bottom: 12px;
    }
  }
</style>
