// Endpoints exactos del contrato API Campo v1 y Auth de Django

class ApiEndpoints {
  // URL base configurada desde variable de entorno de compilación (--dart-define=BACKEND_URL=...)
  // En desarrollo local por defecto usa http://127.0.0.1:8000
  static const String defaultEnvironmentUrl = String.fromEnvironment(
    'BACKEND_URL',
    defaultValue: 'http://127.0.0.1:8000',
  );

  static String baseUrl = defaultEnvironmentUrl;

  // Autenticación (common/views/auth_views.py)
  static String get login => '$baseUrl/api/auth/login/';
  static String get refreshToken => '$baseUrl/api/auth/refresh-token/';
  static String get me => '$baseUrl/api/auth/me/';
  static String get switchOrg => '$baseUrl/api/auth/switch-org/';
  static String get logout => '$baseUrl/api/auth/logout/';

  // Módulo Campo v1 (campo/views.py)
  static String get bootstrap => '$baseUrl/api/campo/bootstrap/';

  /// Con qué cuadrilla y qué labor sale hoy el técnico (29/10/2026).
  static String get miDia => '$baseUrl/api/campo/mi-dia/';

  /// Donde esta el telefono del tecnico (31/10/2026). El servidor rechaza
  /// la de quien no sale hoy o esta fuera del horario de las cuadrillas:
  /// responde 200 con `guardada: false`, no un error.
  static String get ubicacion => '$baseUrl/api/campo/ubicacion/';

  /// Las novedades de la cuadrilla (30/10/2026): «se pinchó la llanta».
  static String get novedades => '$baseUrl/api/campo/novedades/';
  static String resolverNovedad(String id) =>
      '$baseUrl/api/campo/novedades/$id/resolver/';
  static String get trabajos => '$baseUrl/api/campo/trabajos/';

  // Materiales: la custodia del tecnico y lo que gasta.
  static String get kit => '$baseUrl/api/campo/kit/';

  // La recepción del kit (28/10/2026): confirmar lo recibido y escanear los
  // equipos apartados a su nombre. Ver campo/recepcion_del_kit.py.
  static String get recepcion => '$baseUrl/api/campo/kit/recepcion/';
  static String get recepcionEscanear =>
      '$baseUrl/api/campo/kit/recepcion/escanear/';
  static String confirmarEntrega(String id) =>
      '$baseUrl/api/campo/kit/recepcion/$id/confirmar/';
  static String get movimientosMaterial =>
      '$baseUrl/api/campo/materiales/movimientos/';
  static String get incidenciasMaterial =>
      '$baseUrl/api/campo/materiales/incidencias/';

  /// Lo que el tecnico le pide a bodega desde el terreno.
  ///
  /// `GET` devuelve los SUYOS --esta pantalla contesta «¿pedi esto o no?»--.
  /// `POST` crea uno, idempotente por la clave que genera el telefono.
  static String get pedidosMaterial =>
      '$baseUrl/api/campo/inventario/pedidos/';

  /// El seguimiento de una intervencion: la linea de tiempo y los formularios
  /// que ESE tipo de trabajo declara para cada momento.
  ///
  /// Los campos los decide `WorkTypeVersion`, no la aplicacion: por eso una
  /// empresa puede cambiar lo que se pide sin que haya que publicar una version
  /// nueva de la app.
  /// Este telefono, para poder recibir un aviso push.
  ///
  /// POST al entrar y cada vez que el token cambia --el proveedor lo rota solo--.
  /// DELETE al cerrar sesion: un telefono de cuadrilla pasa de mano en mano, y
  /// el que entra no tiene por que recibir los avisos del que salio.
  static String get dispositivo => '$baseUrl/api/campo/dispositivo/';

  /// Las notificaciones de esta persona.
  ///
  /// NO es de campo: vive en `/api/notifications/`, que es el unico
  /// despachador de la plataforma --el mismo que alimenta la campanita de
  /// la web--. Campo era la unica parte que no lo usaba.
  static String get notificaciones => '$baseUrl/api/notifications/';

  /// Marcar una como leida.
  static String notificacionLeida(String id) =>
      '$baseUrl/api/notifications/$id/read/';

  /// Que material toco ESTA orden: comprometido, consumido, devuelto.
  ///
  /// Distinto del kit, que es lo que el tecnico lleva encima para toda la
  /// jornada: con los mismos 150 m de drop hace cinco instalaciones. Esto es
  /// lo que de verdad paso en este trabajo.
  static String materialesDeOrden(String ordenId) =>
      '$baseUrl/api/campo/trabajos/$ordenId/materiales/';

  /// Las visitas anteriores al MISMO servicio.
  ///
  /// La llamada al NOC mas frecuente del tecnico: el cliente dice «ya llame
  /// tres veces» y la ficha solo daba el numero de ticket, que sirve para
  /// buscar el historial EN OTRO LADO.
  static String historialDeOrden(String ordenId) =>
      '$baseUrl/api/campo/trabajos/$ordenId/historial/';

  /// Destrabar un trabajo detenido.
  ///
  /// El estado al que vuelve lo guardo el bloqueo al abrirse: ni la app ni
  /// quien resuelve lo eligen.
  static String resolverBloqueo(String ordenId) =>
      '$baseUrl/api/campo/trabajos/$ordenId/bloqueo/resolver/';

  static String seguimientoDeOrden(String ordenId) =>
      '$baseUrl/api/campo/trabajos/$ordenId/seguimiento/';

  static String get jornada => '$baseUrl/api/campo/jornada/';
  static String get cerrarJornada => '$baseUrl/api/campo/jornada/cerrar/';
  static String trabajoDetalle(String id) => '$baseUrl/api/campo/trabajos/$id/';
  static String trabajoAcciones(String id) =>
      '$baseUrl/api/campo/trabajos/$id/acciones/';
  static String trabajoDatos(String id) =>
      '$baseUrl/api/campo/trabajos/$id/datos/';
  static String trabajoProbarConexion(String id) =>
      '$baseUrl/api/campo/trabajos/$id/probar-conexion/';

  /// Volver a medir la señal optica AHORA.
  ///
  /// La de la ficha es de cuando se armo la orden. Despues de limpiar un
  /// conector o cambiar una roseta, esa lectura ya no contesta «¿quedo bien?».
  static String trabajoMedirSenal(String id) =>
      '$baseUrl/api/campo/trabajos/$id/medir-senal/';

  /// Dejar escrita la ubicacion de la CASA en los sistemas del ISP.
  ///
  /// No confundir con `/api/campo/ubicacion/`, que es donde esta el TECNICO:
  /// esa se pisa cada 90 segundos y no sale de Dexter. Esta queda, y la usa
  /// despues cualquiera que busque esa casa.
  static String trabajoUbicacionDelCliente(String id) =>
      '$baseUrl/api/campo/trabajos/$id/ubicacion-del-cliente/';

  /// Volver a pedir la ficha del equipo cuando al crear la orden no llegó.
  static String trabajoRefrescarFicha(String id) =>
      '$baseUrl/api/campo/trabajos/$id/ficha/refrescar/';
  static String trabajoEvidencias(String id) =>
      '$baseUrl/api/campo/trabajos/$id/evidencias/';
  static String trabajoCompletar(String id) =>
      '$baseUrl/api/campo/trabajos/$id/completar/';

  /// El técnico validó el servicio y entregó la instalación (26/11/2026).
  static String instalacionEntregada(String id) =>
      '$baseUrl/api/campo/trabajos/$id/instalacion-entregada/';
  static String confirmarEvidencia(String trabajoId, String evidenciaId) =>
      '$baseUrl/api/campo/evidencias/$evidenciaId/confirmar/';
  static String evidenciaUrl(String id) =>
      '$baseUrl/api/campo/evidencias/$id/url/';

  // La marca de agua de la empresa, para pintarla encima de la foto en el
  // teléfono (13/11/2026). El archivo lo estampa solo el servidor.
  static String get marcaDeAgua => '$baseUrl/api/campo/marca-de-agua/';
  static String get marcaDeAguaLogo => '$baseUrl/api/campo/marca-de-agua/logo/';

  // El contrato del cliente, firmado desde la app (13/11/2026).
  static String contratoDeLaOrden(String ordenId) =>
      '$baseUrl/api/campo/trabajos/$ordenId/contrato/';

  // El cliente firma el contrato del proveedor (26/11/2026): el enlace (no se
  // guarda: se pide cada vez) y comprobar si ya firmo.
  static String enlaceDeFirma(String ordenId) =>
      '$baseUrl/api/campo/trabajos/$ordenId/contrato/enlace-de-firma/';
  static String comprobarFirma(String ordenId) =>
      '$baseUrl/api/campo/trabajos/$ordenId/contrato/comprobar-firma/';
  // Volver a preparar el contrato del proveedor cuando el proveedor dijo que no.
  static String prepararContratoProveedor(String contratoId) =>
      '$baseUrl/api/campo/contratos/$contratoId/preparar-contrato-proveedor/';

  // Las IP libres de una zona, para ofrecerselas al tecnico en vez de
  // pedirle que las teclee (14/11/2026).
  static String ipsLibresDeLaOrden(String ordenId, int idZona) =>
      '$baseUrl/api/campo/trabajos/$ordenId/ips-libres/?zona=$idZona';

  // Activar la ONU de una instalacion (26/11/2026): como esta y el ultimo
  // pedido (con `serial`, ademas busca la ONU), y pedir la activacion.
  static String onuDeLaOrden(String ordenId, {String? serial}) =>
      '$baseUrl/api/campo/trabajos/$ordenId/onu/'
      '${serial == null ? '' : '?serial=${Uri.encodeQueryComponent(serial)}'}';
  static String activarOnuDeLaOrden(String ordenId) =>
      '$baseUrl/api/campo/trabajos/$ordenId/onu/activar/';

  // El censo de una caja llena (02/12/2026). Ver campo/censo_de_caja.py.
  static String censoDeCaja(String ordenId) =>
      '$baseUrl/api/campo/trabajos/$ordenId/censo-de-caja/';
  static String usarPuertoDelCenso(String ordenId) =>
      '$baseUrl/api/campo/trabajos/$ordenId/censo-de-caja/usar/';

  // Aliases convenientes
  static String accionTrabajo(String id, String accion) {
    if (accion == 'completar') return trabajoCompletar(id);
    return trabajoAcciones(id);
  }

  static String datosTrabajo(String id) => trabajoDatos(id);
  static String evidenciasTrabajo(String id) => trabajoEvidencias(id);
}
