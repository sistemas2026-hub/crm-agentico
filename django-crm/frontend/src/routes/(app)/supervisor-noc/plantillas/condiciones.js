//  «MOSTRAR SOLO SI…» (02/12/2026). El usuario, probando el censo de caja
//  llena: «deberia salir apenas se presiona no en hay puerto disponible en la
//  caja». Un botón de un paso puede depender de la respuesta a una pregunta
//  de opciones. La regla la valida el servidor (campo/plantillas.py,
//  `_poner_condiciones`); esto solo arma lo que el editor ofrece y guarda.

const SEP = '␟';

/** @param {any} v */
const llano = (v) => String(v ?? '').trim().toLowerCase();

/**
 * Las condiciones que se pueden elegir: cada respuesta de cada pregunta de
 * opciones que tenga nombre. Primero las del mismo paso, que es lo habitual.
 * @param {any[]} campos @param {string} paso
 * @returns {{ clave: string, campo: string, valor: string, texto: string }[]}
 */
export function opcionesDeCondicion(campos, paso) {
  const propios = [];
  const otros = [];
  for (const c of campos ?? []) {
    const titulo = String(c?.titulo ?? '').trim();
    if (!titulo || c?.tipo !== 'seleccion') continue;
    const destino = llano(c.paso) === llano(paso) ? propios : otros;
    for (const o of c.opciones ?? []) {
      const valor = String(o ?? '').trim();
      if (!valor) continue;
      destino.push({ clave: titulo + SEP + valor, campo: titulo, valor,
                     texto: `Solo si «${titulo}» es «${valor}»` });
    }
  }
  return [...propios, ...otros];
}

/** La clave de la condición puesta, o '' si el botón sale siempre.
 *  @param {any} borrador @param {string} paso @param {string} boton */
export function condicionDe(borrador, paso, boton) {
  const c = borrador?.condiciones_de_botones?.[paso]?.[boton];
  return c ? c.campo + SEP + c.valor : '';
}

/** Pone (o quita, con '') la condición de un botón.
 *  @param {any} borrador @param {string} paso @param {string} boton @param {string} clave */
export function ponerCondicion(borrador, paso, boton, clave) {
  borrador.condiciones_de_botones ??= {};
  const del = { ...(borrador.condiciones_de_botones[paso] ?? {}) };
  if (clave) {
    const i = clave.indexOf(SEP);
    del[boton] = { campo: clave.slice(0, i), valor: clave.slice(i + SEP.length) };
  } else {
    delete del[boton];
  }
  if (Object.keys(del).length) borrador.condiciones_de_botones[paso] = del;
  else delete borrador.condiciones_de_botones[paso];
}

/**
 * Lo que se guarda: sin la condición de un paso que ya no existe ni la de un
 * botón que se desmarcó. El servidor las rechazaría con razón, y quien edita
 * no sabría por qué no puede guardar.
 * @param {any} condiciones @param {any} botonesPorPaso @param {string[]} pasos
 */
export function condicionesParaGuardar(condiciones, botonesPorPaso, pasos) {
  const existen = new Set((pasos ?? []).map(llano));
  /** @type {Record<string, any>} */
  const salida = {};
  for (const [paso, del] of Object.entries(condiciones ?? {})) {
    if (!existen.has(llano(paso))) continue;
    const marcados = new Set(botonesPorPaso?.[paso] ?? []);
    const quedan = Object.fromEntries(Object.entries(del ?? {}).filter(([b]) => marcados.has(b)));
    if (Object.keys(quedan).length) salida[paso] = quedan;
  }
  return salida;
}
