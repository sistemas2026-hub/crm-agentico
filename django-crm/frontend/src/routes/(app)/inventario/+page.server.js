import { fail, redirect } from '@sveltejs/kit';
import { mensajeDeError } from '$lib/server/v2/mensaje-de-error.js';
import {
  leerExistencias,
  leerCatalogo,
  leerUbicaciones,
  crearUbicacion,
  leerSerie,
  leerPersonas,
  registrarEntrada,
  despachar,
  recibirDevolucion,
  // Fase 2
  leerLibre,
  leerReservas,
  reservar,
  liberarReserva,
  ponerPlazoReservas,
  trasladar,
  leerConteos,
  leerConteo,
  abrirConteo,
  anotarConteoEnLote,
  descartarConteo,
  cerrarConteo,
  // Fase 3
  leerProveedores,
  crearProveedor,
  registrarCompra,
  leerValorizacion,
  leerReporte,
  resolverPedido,
  // Plantillas de kit
  leerPlantillas,
  crearPlantilla,
  editarPlantilla,
  desactivarPlantilla,
  // El maestro del catálogo
  leerMateriales,
  crearMaterial,
  editarMaterial,
  editarUbicacion,
  subirImagenMaterial,
  quitarImagenMaterial,
} from '$lib/server/v2/inventario.js';

/** Las pestañas de la pantalla (las mismas que GRUPOS en +page.svelte).
 *  Sin `export`: un +page.server.js no puede exportar otros nombres. */
const PESTANAS_VALIDAS = new Set([
  'existencias', 'entrada', 'despacho', 'devolucion', 'traslado', 'reservas',
  'conteo', 'compras', 'reportes', 'serie', 'materiales', 'ubicaciones',
]);

/**
 * El inventario de la empresa.
 *
 * LAS TRES LECTURAS VAN EN PARALELO porque ninguna depende de la otra, y la
 * pantalla no sirve con dos de tres: sin catálogo no se puede despachar, sin
 * ubicaciones no se sabe de dónde, sin existencias no se sabe cuánto hay.
 *
 * Y NINGUNA INVENTA UN CERO: cada lectura devuelve `error` aparte de su forma
 * vacía. Una bodega que dice «0 conectores» porque la API falló manda a un
 * técnico a la calle sin material, y eso no se distingue de una bodega vacía si
 * la pantalla no lo dice.
 *
 * @type {import('./$types').PageServerLoad}
 */
export async function load({ url, cookies }) {
  // `apiRequest` lee el token de aca. `locals` no tiene cookies en un load.
  const ctx = { cookies };
  const serie = (url.searchParams.get('serie') ?? '').trim();
  // Una pestaña que no existe abre Existencias: antes dejaba la pantalla en
  // blanco, sin ninguna pestaña marcada (02/12/2026, `?ver=despachar`).
  const pedida = (url.searchParams.get('ver') ?? '').trim();
  const ver = PESTANAS_VALIDAS.has(pedida) ? pedida : 'existencias';
  const ubicacionPedida = (url.searchParams.get('ubicacion') ?? '').trim();

  const [existencias, catalogo, ubicaciones, personas] = await Promise.all([
    leerExistencias(ctx),
    leerCatalogo(ctx),
    leerUbicaciones(ctx),
    leerPersonas(ctx),
  ]);

  // La ubicación de trabajo: la pedida, o la primera interna. Las pestañas de
  // reservas, conteo y valorización son SIEMPRE sobre una ubicación concreta —
  // un «reservado» global no se puede despachar desde ningún lado.
  const internas = (ubicaciones.ubicaciones ?? []).filter(
    (u) => u.tipo === 'bodega' || u.tipo === 'vehiculo'
  );
  const elegida = ubicacionPedida || internas[0]?.id || '';

  // LO QUE SE CARGA BAJO PEDIDO, y por qué no todo siempre: cargar la
  // valorización y los tres reportes en cada visita costaría cinco consultas más
  // para pintar pestañas que nadie abrió.
  /** @type {Record<string, any>} */
  const extra = {};
  if (ver === 'reservas' && elegida) {
    const [libre, reservas] = await Promise.all([
      leerLibre(ctx, elegida),
      leerReservas(ctx, elegida, url.searchParams.get('todas') === '1'),
    ]);
    extra.libre = libre.materiales;
    extra.reservas = reservas.reservas;
    extra.errorExtra = libre.error || reservas.error;
  } else if (ver === 'despacho') {
    // Solo acá: son la ayuda para armar una entrega, y cargarlas en las otras
    // nueve pestañas costaría una consulta que nadie mira.
    const p = await leerPlantillas(ctx, true);
    extra.plantillas = p.plantillas;
    extra.errorExtra = p.error;
  } else if (ver === 'materiales') {
    const m = await leerMateriales(ctx);
    extra.catalogo = m.materiales;
    extra.errorExtra = m.error;
  } else if (ver === 'conteo') {
    // El conteo que se muestra: el pedido por link (`?conteo=`, uno cerrado del
    // historial o uno abierto de otra ubicación), o si no el abierto de la
    // ubicación elegida. Con `?conteo=` las dos lecturas van en paralelo.
    const pedido = (url.searchParams.get('conteo') ?? '').trim();
    const [conteos, delPedido] = await Promise.all([
      leerConteos(ctx),
      pedido ? leerConteo(ctx, pedido) : Promise.resolve(null),
    ]);
    extra.conteos = conteos.conteos;
    let detalle = delPedido;
    if (!pedido) {
      const abierto = conteos.conteos.find(
        (c) => c.estado === 'borrador' && c.ubicacion_id === elegida
      );
      if (abierto) detalle = await leerConteo(ctx, abierto.id);
    }
    extra.conteo = detalle?.conteo ?? null;
    extra.errorExtra = conteos.error || Boolean(detalle?.error);
  } else if (ver === 'compras') {
    const [provs, val] = await Promise.all([
      leerProveedores(ctx),
      elegida ? leerValorizacion(ctx, elegida) : Promise.resolve(null),
    ]);
    extra.proveedores = provs.proveedores;
    extra.valorizacion = val;
    extra.errorExtra = provs.error || Boolean(val?.error);
  } else if (ver === 'reportes') {
    const cual = (url.searchParams.get('de') ?? 'consumo').trim();
    const desde = (url.searchParams.get('desde') ?? '').trim();
    const hasta = (url.searchParams.get('hasta') ?? '').trim();
    const rep = await leerReporte(ctx, cual, desde, hasta);
    extra.reporte = { de: cual, filas: rep.filas, desde, hasta };
    extra.errorExtra = rep.error;
  }

  const consulta = serie ? await leerSerie(ctx, serie) : null;

  return {
    metricas: contar(existencias),
    existencias: existencias.ubicaciones,
    materiales: catalogo.materiales,
    ubicaciones: ubicaciones.ubicaciones,
    personas: personas.personas,
    ubicacionElegida: elegida,
    ver,
    serieConsultada: serie,
    consulta,
    ...extra,
    // Un solo lugar decide si la pantalla puede confiar en lo que muestra.
    noSePudoLeer:
      existencias.error || catalogo.error || ubicaciones.error || personas.error,
  };
}

/**
 * Las líneas de material de un formulario multilínea.
 *
 * Los campos llegan repetidos --tres `material`, tres `cantidad`, tres `serie`--
 * y `getAll` los devuelve en orden, así que la posición es lo que las une. Se
 * descartan las que no dicen de qué material son: una fila vacía que el operador
 * agregó y no llenó no es una línea, y mandarla haría fallar el lote entero.
 *
 * @param {FormData} f
 */
function leerLineas(f) {
  const materiales = f.getAll('material');
  const cantidades = f.getAll('cantidad');
  const series = f.getAll('serie');
  const esperados = f.getAll('esperado');
  const costos = f.getAll('costo_unitario');
  const lineas = [];
  for (let i = 0; i < materiales.length; i += 1) {
    const material = String(materiales[i] ?? '').trim();
    if (!material) continue;
    const esperado = String(esperados[i] ?? '').trim();
    lineas.push({
      material,
      cantidad: cantidades[i] ?? '',
      serie: String(series[i] ?? '').trim(),
      // Solo viaja si quien recibe lo declaró. Sin esto el backend NO adivina un
      // faltante: devolver parte de lo que se tiene es legítimo.
      ...(esperado ? { esperado } : {}),
      // Y el costo solo lo usa la compra. `null` cuando no se sabe: cero diría
      // que el material es gratis, que es distinto de no conocer su precio.
      ...(String(costos[i] ?? '').trim()
        ? { costo_unitario: String(costos[i]).trim() }
        : {})
    });
  }
  return lineas;
}

/**
 * Los indicadores de la cabecera, calculados de lo que ya se leyó.
 *
 * NINGUNO SE INVENTA, Y SI LA LECTURA FALLÓ NO HAY NÚMERO. Cuando `existencias`
 * viene con error, sus listas están vacías: contar sobre eso daría «0 ubicaciones,
 * 0 alertas», que es la peor respuesta posible — un cero tranquilizador sobre un
 * dato que no se pudo leer. En ese caso se devuelve `null` y la pantalla muestra
 * `—`.
 *
 * El diseño pide un cuarto indicador, «equipos en tránsito», que no sale de acá:
 * haría falta contar los activos serializados que están en la custodia de un
 * técnico, y esa consulta todavía no existe en la API.
 *
 * @param {any} existencias
 */
function contar(existencias) {
  if (existencias?.error) return { ubicaciones: null, materiales: null, negativos: null };

  const bloques = existencias?.ubicaciones ?? [];
  const materiales = new Set();
  let negativos = 0;
  for (const bloque of bloques) {
    for (const m of bloque.materiales ?? []) {
      materiales.add(m.material_id);
      if (Number(m.existencia) < 0) negativos += 1;
    }
  }
  return { ubicaciones: bloques.length, materiales: materiales.size, negativos };
}

/**
 * Las tres acciones que mueven material. Cada una devuelve el mensaje del
 * backend tal cual: el 409 del despacho imposible dice DÓNDE está el aparato, y
 * reescribirlo con un «no se pudo» perdería justo el dato que resuelve el caso.
 *
 * @type {import('./$types').Actions}
 */
export const actions = {
  entrada: async ({ request, cookies }) => {
    const f = await request.formData();
    const material = f.get('material');
    const destino = f.get('ubicacion_destino');
    const origenRef = String(f.get('origen_ref') ?? '').trim();

    // VARIAS SERIES EN UNA SOLA RECEPCION
    // -----------------------------------
    // Un lote de 50 ONT eran 50 envios del formulario. El backend ya lo
    // soportaba bien y nadie lo habia expuesto: la clave de idempotencia de una
    // entrada incluye la SERIE --`_clave_de_hecho("entrada", origen_ref, org,
    // material, serie or cantidad)`-- asi que 50 series distintas con la misma
    // factura son 50 claves distintas, y repetir una serie ya cargada con esa
    // misma factura queda bloqueada como duplicado. O sea: cargar de a muchas
    // es seguro por diseño, de a una era solo la pantalla.
    const lote = String(f.get('series') ?? '').trim();
    if (lote) {
      // Una por linea, o separadas por coma/punto y coma: de una factura se
      // copia de las tres formas.
      const crudas = lote
        .split(/[\s,;]+/)
        .map((x) => x.trim().toUpperCase())
        .filter(Boolean);

      // LOS REPETIDOS DE LA PROPIA LISTA SE AVISAN, NO SE MANDAN.
      // Pegar dos veces la misma serie es el error mas comun al copiar de una
      // factura, y mandarla dos veces produciria un rechazo del servidor que
      // se lee como «ya esta en otra custodia» y asusta sin motivo.
      const vistas = new Set();
      const repetidas = [];
      const series = [];
      for (const x of crudas) {
        if (vistas.has(x)) repetidas.push(x);
        else {
          vistas.add(x);
          series.push(x);
        }
      }

      if (series.length === 0) {
        return fail(400, { error: 'No se leyó ninguna serie en la lista.' });
      }
      if (!origenRef) {
        // En una carga de muchas deja de ser un detalle: sin referencia el
        // sistema no puede distinguir un segundo registro del mismo hecho.
        return fail(400, {
          error: 'Para cargar varias series hace falta la referencia de origen: '
            + 'es lo que evita duplicar la recepción entera si se envía dos veces.'
        });
      }

      const entraron = [];
      const fallaron = [];
      for (const serie of series) {
        try {
          await registrarEntrada({ cookies }, {
            material,
            cantidad: 1,
            serie,
            ubicacion_destino: destino,
            origen_ref: origenRef
          });
          entraron.push(serie);
        } catch (e) {
          // NO SE CORTA ANTE EL PRIMER ERROR. Si la septima serie ya esta en
          // otra custodia, las otras 49 tienen que entrar igual: cortar
          // obligaria a rehacer la lista a mano para reintentar.
          fallaron.push({ serie, motivo: mensajeDe(e) });
        }
      }

      return {
        lote: {
          entraron: entraron.length,
          total: series.length,
          repetidas,
          fallaron
        },
        hecho:
          fallaron.length === 0 && repetidas.length === 0
            ? `Entraron las ${entraron.length} series.`
            : undefined
      };
    }

    try {
      await registrarEntrada({ cookies }, {
        material,
        cantidad: f.get('cantidad'),
        serie: f.get('serie') ?? '',
        ubicacion_destino: destino,
        origen_ref: origenRef,
      });
      return { hecho: 'La entrada quedó registrada.' };
    } catch (e) {
      return fail(400, { error: mensajeDe(e) });
    }
  },

  despacho: async ({ request, cookies }) => {
    const f = await request.formData();
    // VARIAS LÍNEAS EN UN DESPACHO, que es como se entrega un kit de verdad: el
    // técnico se lleva conectores, metros de fibra y una ONT en el mismo acta.
    // El servicio del backend ya recibía una lista; la pantalla mandaba una sola
    // línea y obligaba a repetir el acta, que además es la clave idempotente --
    // el segundo despacho con la misma acta habría devuelto el primero sin
    // agregar nada.
    const lineas = leerLineas(f);
    if (lineas.length === 0) {
      return fail(400, { error: 'Un despacho sin líneas no es un despacho.' });
    }
    try {
      const r = await despachar({ cookies }, {
        ubicacion_origen: f.get('ubicacion_origen'),
        profile_destino: f.get('profile_destino'),
        acta: f.get('acta') ?? '',
        lineas,
      });
      return { hecho: `Despachado. Acta: ${r?.acta || r?.entrega}` };
    } catch (e) {
      return fail(409, { error: mensajeDe(e) });
    }
  },

  devolucion: async ({ request, cookies }) => {
    const f = await request.formData();
    const lineas = leerLineas(f);
    if (lineas.length === 0) {
      return fail(400, { error: 'Hace falta decir qué material volvió.' });
    }
    try {
      const r = await recibirDevolucion({ cookies }, {
        profile_origen: f.get('profile_origen'),
        ubicacion_destino: f.get('ubicacion_destino'),
        notas: f.get('notas') ?? '',
        referencia: f.get('referencia') ?? '',
        lineas,
      });
      const abiertas = r?.incidencias ?? [];
      if (abiertas.length) {
        // La diferencia se DICE. Un 201 silencioso sobre una devolución que no
        // cuadra es esconder justo lo que hay que mirar.
        return {
          hecho: 'La devolución quedó registrada.',
          incidencias: abiertas,
        };
      }
      return { hecho: 'La devolución quedó registrada.' };
    } catch (e) {
      return fail(409, { error: mensajeDe(e) });
    }
  },

  // --- Fase 2 -------------------------------------------------------------

  reservar: async ({ request, cookies }) => {
    const f = await request.formData();
    try {
      const r = await reservar({ cookies }, {
        ubicacion: f.get('ubicacion'),
        material: f.get('material'),
        cantidad: f.get('cantidad'),
        serie: f.get('serie') ?? '',
        // Para que trabajo se aparta. Vacio es el caso normal --una reserva
        // contra la bodega-- y por eso se manda '' en vez de omitirlo: el
        // backend distingue "no viene" de "viene vacio" sin ambiguedad.
        orden_numero: f.get('orden_numero') ?? '',
        vence_en: f.get('vence_en') || null,
        motivo: f.get('motivo') ?? '',
      });
      return { hecho: `Reservado. Quedan ${r?.libre_ahora} libres.` };
    } catch (e) {
      // 409: el dato está bien, el material no alcanza. El mensaje del backend
      // trae los tres números (hay, comprometido, libre) y por eso viaja entero.
      return fail(409, { error: mensajeDe(e) });
    }
  },

  liberar: async ({ request, cookies }) => {
    const f = await request.formData();
    try {
      const r = await liberarReserva(
        { cookies }, String(f.get('reserva')), String(f.get('motivo') ?? '')
      );
      return { hecho: `Reserva liberada. Quedan ${r?.libre_ahora} libres.` };
    } catch (e) {
      return fail(400, { error: mensajeDe(e) });
    }
  },

  /** Las reservas sin plazo de una ubicación pasan a vencer (02/12/2026). */
  plazoReservas: async ({ request, cookies }) => {
    const f = await request.formData();
    const horas = Number.parseInt(String(f.get('horas') ?? ''), 10);
    if (!Number.isFinite(horas)) {
      return fail(400, { error: 'Falta cuántas horas de plazo.' });
    }
    try {
      const r = await ponerPlazoReservas({ cookies }, String(f.get('ubicacion') ?? ''), horas);
      const n = r?.con_plazo ?? 0;
      return {
        //  Para que la pantalla lo diga donde estaba el aviso, no en el panel
        //  de «Nueva reserva».
        de: 'plazo',
        hecho: n
          ? `${n === 1 ? 'La reserva vence' : `Las ${n} reservas vencen`} en ${horas} h. Al vencer se liberan solas.`
          : 'No había reservas sin plazo en esta ubicación.'
      };
    } catch (e) {
      return fail(400, { error: mensajeDe(e) });
    }
  },

  /** Bodega atiende o rechaza un pedido del técnico (18/10/2026). */
  resolverPedido: async ({ request, cookies }) => {
    const f = await request.formData();
    const estado = String(f.get('estado') ?? '');
    try {
      await resolverPedido(
        { cookies }, String(f.get('pedido') ?? ''), estado, String(f.get('nota') ?? '').trim()
      );
      return { hecho: estado === 'rechazado' ? 'Pedido rechazado.' : 'Pedido atendido.' };
    } catch (e) {
      return fail(e?.status === 409 ? 409 : 400, { error: mensajeDe(e) });
    }
  },

  traslado: async ({ request, cookies }) => {
    const f = await request.formData();
    try {
      const lineas = leerLineas(f);
      if (lineas.length === 0) {
        return fail(400, { error: 'Un traslado sin líneas no mueve nada.' });
      }
      await trasladar({ cookies }, {
        ubicacion_origen: f.get('ubicacion_origen'),
        ubicacion_destino: f.get('ubicacion_destino'),
        motivo: f.get('motivo') ?? '',
        referencia: f.get('referencia') ?? '',
        lineas,
      });
      return { hecho: 'El traslado quedó registrado.' };
    } catch (e) {
      return fail(409, { error: mensajeDe(e) });
    }
  },

  abrirConteo: async ({ request, cookies }) => {
    const f = await request.formData();
    try {
      await abrirConteo({ cookies }, String(f.get('ubicacion')));
    } catch (e) {
      return fail(409, { error: mensajeDe(e) });
    }
    // A la planilla de esa ubicación: la carga la encuentra como el abierto.
    redirect(303, `?ver=conteo&ubicacion=${encodeURIComponent(String(f.get('ubicacion')))}`);
  },

  /** La planilla entera, sin cerrar (02/12/2026). */
  guardarConteo: async ({ request, cookies }) => {
    const f = await request.formData();
    try {
      const lineas = JSON.parse(String(f.get('lineas') ?? '[]'));
      if (!lineas.length) return { hecho: 'No había nada nuevo que guardar.' };
      const r = await anotarConteoEnLote({ cookies }, String(f.get('conteo')), lineas);
      return { hecho: `Guardado: ${r?.anotadas ?? 0} material(es) contados${r?.quitadas ? `, ${r.quitadas} quitado(s)` : ''}.` };
    } catch (e) {
      return fail(409, { error: mensajeDe(e) });
    }
  },

  /** Tira un borrador: todavía no escribió nada en el libro. */
  descartarConteo: async ({ request, cookies }) => {
    const f = await request.formData();
    try {
      await descartarConteo({ cookies }, String(f.get('conteo')));
    } catch (e) {
      return fail(409, { error: mensajeDe(e) });
    }
    redirect(303, `?ver=conteo&ubicacion=${encodeURIComponent(String(f.get('ubicacion') ?? ''))}`);
  },


  cerrarConteo: async ({ request, cookies }) => {
    const f = await request.formData();
    const id = String(f.get('conteo'));
    try {
      // Lo que está en la planilla y no se guardó viaja con el cierre: cerrar
      // sin guardar antes no puede perder lo que se acaba de escribir.
      const lineas = JSON.parse(String(f.get('lineas') ?? '[]'));
      if (lineas.length) await anotarConteoEnLote({ cookies }, id, lineas);
      await cerrarConteo({ cookies }, id);
    } catch (e) {
      return fail(409, { error: mensajeDe(e) });
    }
    // Al resultado guardado (02/12/2026): se puede volver a abrir desde el
    // historial, y no solo verse una vez en la respuesta del cierre. Fuera del
    // `try`: `redirect` se lanza, y el `catch` lo convertiría en error.
    redirect(303, `?ver=conteo&conteo=${encodeURIComponent(id)}&ubicacion=${encodeURIComponent(String(f.get('ubicacion') ?? ''))}`);
  },

  // --- Fase 3 -------------------------------------------------------------

  proveedor: async ({ request, cookies }) => {
    const f = await request.formData();
    try {
      const r = await crearProveedor({ cookies }, {
        nombre: f.get('nombre'),
        identificacion: f.get('identificacion') ?? '',
        contacto: f.get('contacto') ?? '',
      });
      return {
        hecho: r?.creado
          ? `Proveedor «${r.nombre}» creado.`
          : `«${r?.nombre}» ya existía: se usa el que había.`,
      };
    } catch (e) {
      return fail(400, { error: mensajeDe(e) });
    }
  },

  material: async ({ request, cookies }) => {
    const f = await request.formData();
    const id = String(f.get('material_id') ?? '').trim();
    // El formulario manda los campos bloqueados igual; el servidor los acepta
    // mientras no cambien y los rechaza si cambian. La regla vive allá, no acá:
    // deshabilitar un campo en la pantalla no protege de un PATCH a mano.
    const cuerpo = {
      codigo: f.get('codigo'),
      nombre: f.get('nombre'),
      clase: f.get('clase'),
      unidad: f.get('unidad'),
      categoria: f.get('categoria') ?? '',
      // De a cuánto se reparte cuando no alcanza (29/10/2026). Vacío = no se
      // cambia: el servidor deja el que tenía.
      se_entrega_de_a: String(f.get('se_entrega_de_a') ?? '').trim() || undefined
    };
    try {
      const r = id
        ? await editarMaterial({ cookies }, id, cuerpo)
        : await crearMaterial({ cookies }, cuerpo);
      return {
        hecho: id
          ? `El material ${r?.codigo} quedó actualizado.`
          : `El material ${r?.codigo} quedó dado de alta.`
      };
    } catch (e) {
      return fail(409, { error: mensajeDe(e) });
    }
  },

  // DONDE PUEDE ESTAR EL MATERIAL. Faltaba la pantalla, y sin una bodega no
  // hay donde registrar una entrada: el inventario quedaba trabado antes de
  // empezar. El endpoint existia desde el primer dia; lo que no existia era el
  // boton.
  //
  // La custodia de un TECNICO no se crea aca --el backend la rechaza-- porque
  // nace sola al despacharle material. Asi no puede quedar una custodia sin
  // dueño ni dos para la misma persona.
  ubicacion: async ({ request, cookies }) => {
    const f = await request.formData();
    const nombre = String(f.get('nombre') ?? '').trim();
    const tipo = String(f.get('tipo') ?? 'bodega').trim();
    try {
      const r = await crearUbicacion({ cookies }, { nombre, tipo });
      const que = r?.tipo === 'vehiculo' ? 'El vehículo' : 'La bodega';
      return { hecho: `${que} ${r?.nombre} quedó dada de alta.` };
    } catch (e) {
      return fail(409, { error: mensajeDe(e) });
    }
  },

  // Corregir o dar de baja una bodega o vehículo (04/12/2026). Un solo
  // formulario: `baja=1` es el botón de dar de baja; si no, se guardan el
  // nombre y las notas. El backend se niega a dar de baja una con material.
  editarUbicacion: async ({ request, cookies }) => {
    const f = await request.formData();
    const id = String(f.get('id') ?? '').trim();
    const baja = String(f.get('baja') ?? '') === '1';
    try {
      const r = baja
        ? await editarUbicacion({ cookies }, id, { activa: false })
        : await editarUbicacion({ cookies }, id, {
            nombre: String(f.get('nombre') ?? '').trim(),
            notas: String(f.get('notas') ?? '').trim()
          });
      return {
        hecho: baja
          ? `${r?.nombre} quedó dada de baja: ya no aparece para operar. Sus movimientos siguen en el libro.`
          : `${r?.nombre} quedó guardada.`
      };
    } catch (e) {
      return fail(409, { error: mensajeDe(e), ubicacionConError: id });
    }
  },

  materialImagen: async ({ request, cookies }) => {
    const f = await request.formData();
    const id = String(f.get('material_id') ?? '').trim();
    const archivo = f.get('imagen');
    try {
      if (!archivo || typeof archivo === 'string' || archivo.size === 0) {
        // Sin archivo, el botón es el de quitar: el mismo formulario sirve para
        // las dos cosas y así no hay dos rutas para una foto.
        await quitarImagenMaterial({ cookies }, id);
        return { hecho: 'La foto se quitó. El material queda como estaba.' };
      }
      const datos = new FormData();
      datos.append('imagen', archivo);
      await subirImagenMaterial({ cookies }, id, datos);
      return { hecho: 'La foto quedó guardada.' };
    } catch (e) {
      return fail(409, { error: mensajeDe(e) });
    }
  },

  materialEstado: async ({ request, cookies }) => {
    const f = await request.formData();
    const activo = String(f.get('activo')) === 'true';
    try {
      const r = await editarMaterial({ cookies }, String(f.get('material_id')), {
        activo
      });
      return {
        hecho: activo
          ? `${r?.codigo} vuelve a ofrecerse en las operaciones.`
          : `${r?.codigo} ya no se ofrece en operaciones nuevas. No se borró: sigue explicando los movimientos que lo usaron.`
      };
    } catch (e) {
      return fail(409, { error: mensajeDe(e) });
    }
  },

  plantilla: async ({ request, cookies }) => {
    const f = await request.formData();
    const id = String(f.get('plantilla') ?? '').trim();
    // Las líneas llegan con el mismo formato que las de un despacho, así que
    // las lee la misma función. La plantilla ignora `serie`: no fija aparatos.
    const lineas = leerLineas(f).map((l) => ({
      material: l.material,
      cantidad: l.cantidad
    }));
    const cuerpo = {
      nombre: f.get('nombre'),
      descripcion: f.get('descripcion') ?? '',
      lineas
    };
    try {
      const r = id
        ? await editarPlantilla({ cookies }, id, cuerpo)
        : await crearPlantilla({ cookies }, cuerpo);
      return { hecho: `La plantilla «${r?.nombre}» quedó guardada.` };
    } catch (e) {
      return fail(409, { error: mensajeDe(e) });
    }
  },

  plantillaBaja: async ({ request, cookies }) => {
    const f = await request.formData();
    try {
      await desactivarPlantilla({ cookies }, String(f.get('plantilla')));
      return {
        hecho: 'La plantilla ya no se ofrece. No se borró: sigue explicando los despachos que la usaron.'
      };
    } catch (e) {
      return fail(400, { error: mensajeDe(e) });
    }
  },

  compra: async ({ request, cookies }) => {
    const f = await request.formData();
    try {
      const lineas = leerLineas(f);
      if (lineas.length === 0) {
        return fail(400, { error: 'Una compra sin líneas no es una compra.' });
      }
      await registrarCompra({ cookies }, {
        ubicacion_destino: f.get('ubicacion_destino'),
        proveedor: f.get('proveedor') || null,
        referencia: f.get('referencia') ?? '',
        moneda: f.get('moneda') || 'COP',
        lineas,
      });
      return { hecho: 'La compra quedó registrada y el material entró.' };
    } catch (e) {
      return fail(409, { error: mensajeDe(e) });
    }
  },
};

/**
 * El texto que el backend mandó, no una reescritura.
 *
 * `apiRequest` mete el cuerpo del error en el mensaje cuando puede; si no,
 * queda el genérico. Preferir el del backend importa porque ahí está el dato
 * útil: «la serie X figura en la Custodia de Juan» resuelve el caso, y
 * «no se pudo despachar» obliga a investigar de cero.
 *
 * @param {any} e
 */
function mensajeDe(e) {
  //  Buscaba `detail` (DRF) y se perdía `detalle`, que es la clave que usan
  //  los endpoints de campo. El detalle está en `mensaje-de-error.js`.
  return mensajeDeError(e);
}
