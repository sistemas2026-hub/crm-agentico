/**
 * El modo entrenamiento de las fotos (05/12/2026): lo que se muestra y lo que
 * se arma, puro. El componente es `EntrenarFoto.svelte`; el backend,
 * campo/correccion_de_foto.py y campo/leccion_de_foto.py.
 *
 * El usuario: «como hago en modo entrenamiento para que sepa que una foto está
 * bien». Se le dice «Está bien» o «Está mal»; si no coincide con lo que dijo el
 * evaluador, se le escribe por qué.
 *
 * Y esa razón se vuelve una LECCIÓN (el mismo día, más tarde: «que no vuelva a
 * repetir ese mismo error»): Dexter la recibe cada vez que mira una foto de
 * ese tipo, y antes de guardarla pasa un examen con las fotos ya corregidas y
 * con las imágenes de catálogo de ese tipo, que tiene que seguir reconociendo.
 */

/**
 * @typedef {{ total: number, aciertos: number, falsas_alarmas: number, se_le_pasaron: number }} Aciertos
 * @typedef {{ veredicto: 'bien' | 'mal', razon: string, quien: string, cuando: string | null }} Correccion
 * @typedef {{ evidencia_id: string, orden: number, esperado: 'bien' | 'mal' | 'catalogo' | 'otra_cosa' }} FotoDelExamen
 * @typedef {{ total: number, aciertos: number, antes: number, sin_mirar: number,
 *             se_danaron: FotoDelExamen[], ya_fallaban: FotoDelExamen[],
 *             en_el_limite: FotoDelExamen[], no_miradas?: FotoDelExamen[],
 *             de_guardia?: number }} Examen
 * @typedef {{ esta_foto: { dudaria: boolean | null, acierta: boolean | null, confirmada?: boolean | null, texto: string, motivo: string },
 *             examen: Examen | null, se_puede_guardar: boolean, pase: string | null }} Prueba
 * @typedef {{ id: string, veredicto: 'bien' | 'mal', texto: string, frase: string, quien: string,
 *             cuando: string | null, examen: { total: number, aciertos: number } | null }} Leccion
 */

/** El mismo tope que `correccion_de_foto.MAX_RAZON`. */
export const MAX_RAZON = 300;
/** El mismo piso que `leccion_de_foto.MIN_LECCION`. */
export const MIN_LECCION = 8;

/**
 * Lo que dijo el evaluador, en una frase.
 * @param {boolean | null | undefined} dudo
 */
export function loQueDijo(dudo) {
  //  «CUANDO LA MIRÓ» (05/12/2026): el usuario enseñó, guardó, y esperaba que
  //  la frase cambiara: «ya lo guardé y sigue dudando». Lo que dijo de ESTA
  //  foto no cambia; lo enseñado vale para las próximas.
  if (dudo === true) return 'Cuando la miró, Dexter dudó.';
  if (dudo === false) return 'Cuando la miró, a Dexter le pareció bien.';
  return 'Dexter no la miró.';
}

/**
 * Si se le puede enseñar a dejar de dudar. NO cuando dudó porque la imagen es
 * de catálogo o de internet (05/12/2026, la primera práctica: una medición de
 * potencia bajada de internet, marcada «Está bien», y la frase para enseñarle
 * hacía que Dexter la aceptara). Detectar eso es lo que frena una foto
 * descargada. El backend lo niega igual (`puede_ensenarse`): esto es para no
 * ofrecer un botón que no va a funcionar.
 * @param {string | null | undefined} porQue @param {'bien' | 'mal'} veredicto
 */
export function sePuedeEnsenar(porQue, veredicto) {
  return !(veredicto === 'bien' && porQue === 'catalogo');
}

/** El aviso al marcar «Está bien» una foto de la que Dexter dudó, según por qué. */
export const AVISO_CATALOGO =
  'Ojo: Dexter dudó porque parece una imagen de internet o de catálogo, no una foto tomada en el trabajo. '
  + 'Márcala «Está bien» solo si estás seguro de que el técnico la tomó en la casa del cliente.';

/**
 * Si lo que dice la persona contradice al evaluador: ahí es donde hay algo que
 * enseñarle. `null` si el evaluador no la miró.
 * @param {boolean | null | undefined} dudo @param {'bien' | 'mal'} veredicto
 */
export function loContradice(dudo, veredicto) {
  if (dudo !== true && dudo !== false) return null;
  return dudo === (veredicto === 'bien');
}

/**
 * «Con «ONU instalada», Dexter acertó 3 de 4 (1 falsa alarma).» o '' sin datos.
 * @param {Aciertos | null | undefined} a @param {string} titulo
 */
export function textoDeAciertos(a, titulo) {
  if (!a || !a.total) return '';
  const partes = [];
  if (a.falsas_alarmas) {
    partes.push(`${a.falsas_alarmas} falsa${a.falsas_alarmas === 1 ? '' : 's'} alarma${a.falsas_alarmas === 1 ? '' : 's'}`);
  }
  if (a.se_le_pasaron) {
    partes.push(`${a.se_le_pasaron} se le ${a.se_le_pasaron === 1 ? 'pasó' : 'pasaron'}`);
  }
  return `Con «${titulo}», Dexter acertó ${a.aciertos} de ${a.total}` + (partes.length ? ` (${partes.join(', ')}).` : '.');
}

/**
 * La lección como la va a leer Dexter, para mostrarla ANTES de probarla. Es la
 * misma regla que `leccion_de_foto.frase` del backend, que es la que manda: la
 * prueba `entrenar-foto.test.js` las ata con los mismos ejemplos.
 * @param {'bien' | 'mal'} veredicto @param {string} texto
 */
export function fraseDeLaLeccion(veredicto, texto) {
  let r = String(texto ?? '').split(/\s+/).filter(Boolean).join(' ').replace(/[.\s]+$/, '');
  //  Si la persona ya escribió el encabezado, no se repite (05/12/2026: una
  //  razón empezaba con «no es motivo para dudar:»).
  const cabeza = veredicto === 'mal' ? 'hay que dudar si' : 'no es motivo para dudar';
  while (r.toLowerCase().startsWith(cabeza)) {
    r = r.slice(cabeza.length).replace(/^[\s:,]+/, '').replace(/[.\s]+$/, '');
  }
  if (!r) return '';
  //  Minúscula al empezar, salvo que la primera palabra sea una sigla o una
  //  marca («ONU sin luces», «WiFi apagado»): ahí el resto no va en minúscula.
  const resto = r.split(' ')[0].slice(1);
  if (resto === resto.toLowerCase()) r = r.charAt(0).toLowerCase() + r.slice(1);
  return veredicto === 'mal' ? `Hay que dudar si ${r}.` : `No es motivo para dudar: ${r}.`;
}

/**
 * «OT #903, OT #905» de una lista de fotos del examen.
 * @param {FotoDelExamen[] | null | undefined} fotos
 */
export function fotosDelExamen(fotos) {
  return (fotos ?? []).map((f) => `OT #${f.orden}`).join(', ');
}

/** @param {number} n @param {string} uno @param {string} varios */
const plural = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;

/**
 * Qué se rompió en una foto del examen, según lo que Dexter tenía que decir de
 * ella. «Dudar» no alcanza para las dos últimas: una imagen de catálogo y una
 * foto de otra cosa se devuelven solas, y una que solo «pide una mirada» no.
 * @param {FotoDelExamen} f
 */
function queSeDano(f) {
  if (f.esperado === 'catalogo') return 'es una imagen de internet o de catálogo, y con esta lección Dexter deja de reconocerla';
  if (f.esperado === 'otra_cosa') return 'no es la foto que se pidió, y con esta lección Dexter deja de decirlo';
  return f.esperado === 'mal'
    ? 'dijiste que estaba mal, y ahora a Dexter le parece bien'
    : 'dijiste que estaba bien, y ahora Dexter duda';
}

/**
 * Qué significa el resultado de probar una lección: `ok` (true = se puede
 * guardar, false = no, null = no se sabe: volver a probar), una frase, y los
 * renglones de detalle.
 *
 * NUNCA DICE «PUEDES GUARDARLA» SI EL BACKEND NO DIO EL PASE: lo que habilita
 * guardar es `prueba.pase`, no la cuenta que se haga acá.
 * @param {Prueba | null | undefined} prueba @param {'bien' | 'mal'} veredicto
 * @returns {{ ok: boolean | null, texto: string, detalle: string[] }}
 */
export function queDijoLaLeccion(prueba, veredicto) {
  const esta = prueba?.esta_foto;
  if (!esta || (esta.acierta !== true && esta.acierta !== false)) {
    return { ok: null, texto: 'Dexter no pudo mirar la foto ahora. Vuelve a probar.', detalle: [] };
  }
  if (esta.acierta === false) {
    return {
      ok: false,
      texto: veredicto === 'bien'
        ? 'Con esta lección, Dexter todavía duda de esta foto. Escríbela de otra forma y vuelve a probar.'
        : 'Con esta lección, a Dexter todavía le parece bien esta foto. Escríbela de otra forma y vuelve a probar.',
      detalle: []
    };
  }
  const arreglo = veredicto === 'bien' ? 'Dexter ya no duda de esta foto' : 'Dexter ya duda de esta foto';
  //  TIENE QUE CONVENCERLO DOS VECES (05/12/2026): la misma lección sobre la
  //  misma foto falló en una mirada y pasó en la siguiente. Una que pasa por
  //  suerte queda «aprendida» y el error vuelve.
  if (esta.confirmada === false) {
    return {
      ok: false,
      texto: 'Con esta lección, Dexter miró esta foto dos veces y no dijo lo mismo: una vez acertó y la otra no. Todavía no es firme: escríbela más clara y vuelve a probar.',
      detalle: []
    };
  }
  if (esta.confirmada !== true) {
    return { ok: null, texto: `Con esta lección, ${arreglo}, pero no se pudo confirmar con una segunda mirada. Vuelve a probar.`, detalle: [] };
  }
  const x = prueba?.examen;
  if (!x || !x.total) {
    return prueba?.pase
      ? { ok: true, texto: `Con esta lección, ${arreglo}. Todavía no hay otras fotos corregidas de este tipo para el examen. Puedes guardarla.`, detalle: [] }
      : { ok: null, texto: `Con esta lección, ${arreglo}, pero no se pudo terminar la prueba. Vuelve a probar.`, detalle: [] };
  }
  const detalle = [];
  if (x.en_el_limite?.length) {
    detalle.push(`En el límite (${fotosDelExamen(x.en_el_limite)}): Dexter cambió de opinión al mirarla dos veces.`);
  }
  if (x.ya_fallaban?.length) {
    detalle.push(`Sigue sin acertar, igual que antes: ${fotosDelExamen(x.ya_fallaban)}.`);
  }
  if (x.se_danaron?.length) {
    const cuales = x.se_danaron.map((f) => `OT #${f.orden} (${queSeDano(f)})`);
    return {
      ok: false,
      texto: `No se puede guardar: con esta lección, ${arreglo}, pero se equivoca en ${plural(x.se_danaron.length, 'foto', 'fotos')} que antes acertaba.`,
      detalle: [`Las que dañó: ${cuales.join('; ')}.`, 'Escribe la lección de otra forma, más específica, y vuelve a probar.', ...detalle]
    };
  }
  if (x.sin_mirar || !prueba?.pase) {
    //  LO QUE NO SE PUDO MIRAR NO CUENTA A FAVOR: una respuesta cortada, un
    //  archivo que no se leyó o una mirada que no volvió a tiempo.
    const cuales = fotosDelExamen(x.no_miradas);
    return {
      ok: null,
      texto: `Dexter no pudo mirar ${plural(x.sin_mirar || 1, 'foto', 'fotos')} del examen${cuales ? ` (${cuales})` : ''}. Vuelve a probar.`,
      detalle
    };
  }
  if (x.de_guardia) {
    detalle.push(x.de_guardia === 1
      ? 'El examen incluye 1 imagen de catálogo: Dexter la sigue reconociendo.'
      : `El examen incluye ${x.de_guardia} imágenes de catálogo: Dexter las sigue reconociendo.`);
  }
  return {
    ok: true,
    texto: `Pasó el examen: ${arreglo} y acierta ${x.aciertos} de ${plural(x.total, 'foto', 'fotos')} del examen (antes acertaba ${x.antes}). Puedes guardarla.`,
    detalle
  };
}
