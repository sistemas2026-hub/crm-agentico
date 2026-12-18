# -*- coding: utf-8 -*-
"""Rutas de la API REST del módulo campo."""

from django.urls import path

from campo import analisis_para_el_tecnico
from campo import probar_instruccion_de_foto
from campo import correccion_de_foto
from campo import leccion_de_foto_views
from campo import mapa_de_tickets_views
from campo import (
    avisos_views,
    configuracion_de_seguimiento_views,
    marca_de_agua_views,
    contrato_views,
    activacion_onu_views,
    censo_de_caja_views,
    dinero_views,
    instalacion_views,
    ips_libres_views,
    cuadrillas_views,
    despacho_pantalla_views,
    despacho_views,
    dia_publicado_views,
    hilo_del_cliente_views,
    inventario_operacion_views,
    inventario_views,
    material_del_dia_views,
    materiales_views,
    niveles_views,
    novedades_views,
    pedidos_views,
    plantillas_views,
    ubicacion_views,
    recepcion_views,
    views,
)

app_name = "campo"

urlpatterns = [
    #  El mapa de barrios del supervisor (11/12/2026): los tickets abiertos por
    #  barrio, despachados y en espera. Ver campo/mapa_de_tickets.py.
    path("mapa-de-tickets/", mapa_de_tickets_views.MapaDeTicketsView.as_view(),
         name="mapa_de_tickets"),
    path("ubicacion-de-barrio/", mapa_de_tickets_views.UbicacionDeBarrioView.as_view(),
         name="ubicacion_de_barrio"),
    #  Lo que aprendio Dexter de las fotos (11/12/2026). Ver campo/aprendizaje_de_fotos.py.
    path("aprendizaje-de-fotos/", mapa_de_tickets_views.AprendizajeDeFotosView.as_view(),
         name="aprendizaje_de_fotos"),
    path("bootstrap/", views.BootstrapView.as_view(), name="bootstrap"),
    path("mi-dia/", views.MiDiaView.as_view(), name="mi_dia"),
    #  La novedad de la cuadrilla (30/10/2026): «se pincho la llanta».
    path("novedades/", novedades_views.NovedadesView.as_view(), name="novedades"),
    path("novedades/<uid:pk>/resolver/", novedades_views.ResolverNovedadView.as_view(),
         name="novedad_resolver"),
    path("trabajos/", views.TrabajosListView.as_view(), name="trabajos_list"),
    # Materiales: la custodia del tecnico y lo que gasta en la calle.
    path("kit/", materiales_views.KitView.as_view(), name="kit"),
    # La recepcion del kit (28/10/2026, fase 2 del material del dia): confirmar
    # lo recibido y escanear los equipos apartados a su nombre.
    path("kit/recepcion/", recepcion_views.RecepcionView.as_view(), name="kit_recepcion"),
    path("kit/recepcion/escanear/", recepcion_views.EscanearEquipoView.as_view(),
         name="kit_recepcion_escanear"),
    path("kit/recepcion/<uid:pk>/confirmar/", recepcion_views.ConfirmarEntregaView.as_view(),
         name="kit_recepcion_confirmar"),
    path(
        "materiales/movimientos/",
        materiales_views.MovimientosMaterialView.as_view(),
        name="materiales_movimientos",
    ),
    path(
        "materiales/incidencias/",
        materiales_views.IncidenciasMaterialView.as_view(),
        name="materiales_incidencias",
    ),
    path("jornada/", materiales_views.JornadaView.as_view(), name="jornada"),
    path(
        "jornada/cerrar/",
        materiales_views.CerrarJornadaView.as_view(),
        name="jornada_cerrar",
    ),
    # Inventario: lo que hace la oficina. Ver campo/inventario_views.py sobre
    # por que el bodeguero es un rol aparte y no hereda lo de un supervisor.
    path("inventario/personas/", inventario_views.PersonasView.as_view(), name="inv_personas"),
    path("inventario/ubicaciones/", inventario_views.UbicacionesView.as_view(), name="inv_ubicaciones"),
    path("inventario/ubicaciones/<uid:pk>/", inventario_views.UbicacionView.as_view(), name="inv_ubicacion"),
    # Las cuadrillas: quienes son, y que hacen cada dia.
    path("cuadrillas/", cuadrillas_views.CuadrillasView.as_view(), name="cuadrillas"),
    path("zonas/", cuadrillas_views.ZonasView.as_view(), name="zonas"),
    path("zonas/conocidas/", cuadrillas_views.ZonasConocidasView.as_view(), name="zonas_conocidas"),
    path("zonas/<uid:pk>/", cuadrillas_views.ZonaView.as_view(), name="zona"),
    path("zonas/<uid:pk>/localidades/", cuadrillas_views.LocalidadesDeZonaView.as_view(), name="zona_localidades"),
    #  Quien trabaja en campo, tenga cuenta o no: un auxiliar sin celular
    #  no puede tener `Profile` y aun asi integra la cuadrilla.
    path("personas-de-campo/", cuadrillas_views.PersonasDeCampoView.as_view(), name="personas_de_campo"),
    path("personas-de-campo/<uid:pk>/", cuadrillas_views.PersonaDeCampoView.as_view(), name="persona_de_campo"),
    #  Como y a que hora reparte esta empresa. Es configuracion, no
    #  constantes: el tope vivia fijo en el codigo y la hora habria vivido
    #  fija en Celery beat, y las dos varian por empresa.
    #  Que labor tiene cada tipo de trabajo. Define que cuadrillas pueden
    #  tomarlo; lo que no se clasifica NO se reparte, asi que sin esta
    #  pantalla el reparto no tendria como arrancar.
    #  Las plantillas de trabajo, editables desde la plataforma: sin esto solo
    #  se creaban por el admin de Django escribiendo JSON. Ver campo/plantillas.py.
    path("plantillas/", plantillas_views.PlantillasView.as_view(), name="plantillas"),
    path("plantillas/<uid:pk>/", plantillas_views.PlantillaView.as_view(), name="plantilla"),
    path("plantillas/<uid:pk>/publicar/", plantillas_views.PublicarPlantillaView.as_view(), name="plantilla_publicar"),
    path("plantillas/<uid:pk>/material-habitual/", plantillas_views.MaterialHabitualView.as_view(),
         name="plantilla_material_habitual"),
    path("plantillas/<uid:pk>/puntos-de-tv/", plantillas_views.PuntosDeTvView.as_view(),
         name="plantilla_puntos_de_tv"),
    #  Los niveles de respuesta (24/10/2026): plazo y prioridad por asunto.
    #  Ver campo/niveles.py.
    path("niveles-de-respuesta/", niveles_views.NivelesDeRespuestaView.as_view(), name="niveles_de_respuesta"),
    path("niveles-de-respuesta/asunto/", niveles_views.NivelDeAsuntoView.as_view(), name="nivel_de_asunto"),
    path("tipos-de-trabajo/", cuadrillas_views.TiposDeTrabajoView.as_view(), name="tipos_de_trabajo"),
    path("tipos-de-trabajo/<uid:pk>/", cuadrillas_views.TiposDeTrabajoView.as_view(), name="tipo_de_trabajo"),
    path("cuadrillas/configuracion/", cuadrillas_views.ConfiguracionDeRepartoView.as_view(), name="reparto_configuracion"),
    #  Cuando trabajan las cuadrillas: aparte del horario de atencion al
    #  cliente (21/10/2026). Ver campo/horario_de_cuadrillas.py.
    path("cuadrillas/horario/", cuadrillas_views.HorarioDeCuadrillasView.as_view(), name="horario_de_cuadrillas"),
    path("cuadrillas/reparto/", cuadrillas_views.RepartoView.as_view(), name="cuadrilla_reparto"),
    #  Lo que quedo publicado un dia, con quien lo asigno (28/10/2026): la
    #  pantalla de Programacion. Ver campo/dia_publicado.py.
    path("dia-publicado/", dia_publicado_views.DiaPublicadoView.as_view(), name="dia_publicado"),
    #  La pestaña Cerradas de Programacion (30/10/2026).
    path("cerradas/", dia_publicado_views.CerradasView.as_view(), name="ordenes_cerradas"),
    path("material-del-dia/", material_del_dia_views.MaterialDelDiaView.as_view(),
         name="material_del_dia"),
    path("material-del-dia/configuracion/",
         material_del_dia_views.ConfiguracionDeMaterialView.as_view(),
         name="material_del_dia_configuracion"),
    #  Donde esta el telefono del tecnico (31/10/2026). El servidor rechaza
    #  la de quien no sale hoy: ver `campo/ubicacion_de_cuadrilla.py`.
    path("ubicacion/", ubicacion_views.UbicacionDelTecnicoView.as_view(),
         name="ubicacion_del_tecnico"),
    #  Lo que el Supervisor hace solo con el seguimiento (30/10/2026).
    path("seguimiento/configuracion/",
         configuracion_de_seguimiento_views.ConfiguracionDeSeguimientoView.as_view(),
         name="seguimiento_configuracion"),
    #  Que dice la marca de agua de las fotos de campo (12/11/2026).
    #  Lo que el telefono lee para pintar la marca encima de la foto
    #  (13/11/2026). El archivo lo sigue estampando solo el servidor.
    #  El contrato del cliente, firmado desde la app (13/11/2026).
    path("trabajos/<uuid:pk>/contrato/",
         contrato_views.ContratoDeLaOrdenView.as_view(), name="contrato_de_la_orden"),
    path("contratos/<uuid:pk>/pdf/",
         contrato_views.PdfDelContratoView.as_view(), name="pdf_del_contrato"),
    path("contratos/<uuid:pk>/anular/",
         contrato_views.AnularContratoView.as_view(), name="anular_contrato"),
    path("contratos/<uuid:pk>/crear-en-el-isp/",
         contrato_views.CrearEnElIspView.as_view(), name="crear_contrato_en_el_isp"),
    path("contratos/<uuid:pk>/resolver-alta/",
         contrato_views.ResolverAltaView.as_view(), name="resolver_alta_del_contrato"),
    #  El servicio se borro en el proveedor: anular y devolver al tecnico, y
    #  reiniciar los intentos del contrato del proveedor (11/12/2026).
    path("contratos/<uuid:pk>/anular-y-devolver/",
         contrato_views.AnularYDevolverView.as_view(), name="anular_y_devolver_contrato"),
    path("contratos/<uuid:pk>/reiniciar-intentos/",
         contrato_views.ReiniciarIntentosView.as_view(), name="reiniciar_intentos_contrato"),
    #  El cliente firma el contrato del proveedor (26/11/2026).
    path("trabajos/<uuid:pk>/contrato/enlace-de-firma/",
         contrato_views.EnlaceDeFirmaView.as_view(), name="enlace_de_firma"),
    path("trabajos/<uuid:pk>/contrato/comprobar-firma/",
         contrato_views.ComprobarFirmaView.as_view(), name="comprobar_firma"),
    path("contratos/<uuid:pk>/preparar-contrato-proveedor/",
         contrato_views.PrepararContratoProveedorView.as_view(),
         name="preparar_contrato_proveedor"),
    path("contratos/<uuid:pk>/subir-fotos/",
         contrato_views.SubirFotosDelTrabajoView.as_view(), name="subir_fotos_del_trabajo"),
    #  Las IP que se le ofrecen al tecnico, en la misma pantalla y despues
    #  de que elija la zona (14/11/2026). Ver `ips_libres_views`.
    #  Activar la ONU de una instalacion (26/11/2026). Ver campo/activacion_onu.py.
    path("trabajos/<uuid:pk>/onu/", activacion_onu_views.OnuDeLaOrdenView.as_view(),
         name="onu_de_la_orden"),
    path("trabajos/<uuid:pk>/onu/activar/", activacion_onu_views.ActivarOnuView.as_view(),
         name="activar_onu_de_la_orden"),
    #  El censo de una caja llena (02/12/2026). Ver campo/censo_de_caja.py.
    path("trabajos/<uuid:pk>/censo-de-caja/", censo_de_caja_views.CensoDeLaOrdenView.as_view(),
         name="censo_de_caja_de_la_orden"),
    path("trabajos/<uuid:pk>/censo-de-caja/usar/", censo_de_caja_views.UsarPuertoView.as_view(),
         name="usar_puerto_del_censo"),
    path("censos-de-caja/", censo_de_caja_views.CensosDeLaOficinaView.as_view(),
         name="censos_de_caja"),
    path("censos-de-caja/configuracion/", censo_de_caja_views.ConfiguracionDelCensoView.as_view(),
         name="configuracion_del_censo"),
    path("censos-de-caja/lineas/<uuid:pk>/limpiada/", censo_de_caja_views.LineaLimpiadaView.as_view(),
         name="linea_de_censo_limpiada"),
    #  El dinero que recibe el tecnico, para la oficina (26/11/2026). Ver campo/dinero.py.
    path("dinero/", dinero_views.DineroDeLosTecnicosView.as_view(), name="dinero_de_los_tecnicos"),
    path("dinero/recibir/", dinero_views.RecibirDineroView.as_view(), name="recibir_dinero"),
    #  Cada dia, con lo de dias anteriores (02/12/2026).
    path("dinero/historial/", dinero_views.HistorialDeDineroView.as_view(),
         name="historial_de_dinero"),
    #  La instalacion que valida una persona (26/11/2026). Ver campo/instalacion.py.
    path("instalaciones/por-activar/", instalacion_views.InstalacionesPorActivarView.as_view(),
         name="instalaciones_por_activar"),
    path("trabajos/<uuid:pk>/aprobar-instalacion/",
         instalacion_views.AprobarInstalacionView.as_view(), name="aprobar_instalacion"),
    path("trabajos/<uuid:pk>/instalacion-entregada/",
         instalacion_views.InstalacionEntregadaView.as_view(), name="instalacion_entregada"),
    path("trabajos/<uuid:pk>/ips-libres/",
         ips_libres_views.IpsLibresDeLaOrdenView.as_view(), name="ips_libres_de_la_orden"),
    path("contrato/configuracion/",
         contrato_views.ConfiguracionDeContratoView.as_view(), name="contrato_configuracion"),
    path("marca-de-agua/",
         marca_de_agua_views.MarcaDeAguaParaLaAppView.as_view(),
         name="marca_de_agua_para_la_app"),
    path("marca-de-agua/logo/",
         marca_de_agua_views.LogoParaLaMarcaView.as_view(),
         name="marca_de_agua_logo"),
    path("marca-de-agua/configuracion/",
         marca_de_agua_views.ConfiguracionDeMarcaDeAguaView.as_view(),
         name="marca_de_agua_configuracion"),
    path("cuadrillas/jornada/", cuadrillas_views.JornadaDeCuadrillaView.as_view(), name="cuadrilla_jornada"),
    path("cuadrillas/<uid:pk>/", cuadrillas_views.CuadrillaView.as_view(), name="cuadrilla"),
    path("inventario/series/", inventario_views.SeriesDisponiblesView.as_view(), name="inv_series"),
    path("inventario/existencias/", inventario_views.ExistenciasView.as_view(), name="inv_existencias"),
    path("inventario/catalogo/", inventario_views.CatalogoView.as_view(), name="inv_catalogo"),
    # El maestro del catalogo: `catalogo/` sirve los desplegables (solo activos),
    # `materiales/` administra (todos, y escribe).
    path("inventario/materiales/", inventario_views.MaterialesView.as_view(), name="inv_materiales"),
    path("inventario/materiales/<uid:pk>/", inventario_views.MaterialView.as_view(), name="inv_material"),
    path("inventario/materiales/<uid:pk>/ficha/", inventario_views.MaterialFichaView.as_view(), name="inv_material_ficha"),
    path("inventario/materiales/<uid:pk>/imagen/", inventario_views.MaterialImagenView.as_view(), name="inv_material_imagen"),
    path("inventario/entradas/", inventario_views.EntradasView.as_view(), name="inv_entradas"),
    path("inventario/despachos/", inventario_views.DespachosView.as_view(), name="inv_despachos"),
    path("inventario/devoluciones/", inventario_views.DevolucionesView.as_view(), name="inv_devoluciones"),
    path("inventario/serie/<str:serie>/", inventario_views.HistoriaDeSerieView.as_view(), name="inv_serie"),
    # Fase 2: reservas, traslados y conteo fisico.
    # Pedir material a bodega desde el terreno. NO es un movimiento: un
    # movimiento es un hecho que ya ocurrio, y esto todavia no paso.
    path("inventario/pedidos/", pedidos_views.PedidosDeMaterialView.as_view(), name="inv_pedidos"),
    path("inventario/pedidos/<uid:pk>/resolver/", pedidos_views.ResolverPedidoView.as_view(), name="inv_pedido_resolver"),
    path("inventario/libre/", inventario_operacion_views.LibreView.as_view(), name="inv_libre"),
    path("inventario/reservas/", inventario_operacion_views.ReservasView.as_view(), name="inv_reservas"),
    path("inventario/reservas/<uid:pk>/liberar/", inventario_operacion_views.LiberarReservaView.as_view(), name="inv_reserva_liberar"),
    path("inventario/reservas/plazo/", inventario_operacion_views.PlazoDeReservasView.as_view(), name="inv_reservas_plazo"),
    path("inventario/traslados/", inventario_operacion_views.TrasladosView.as_view(), name="inv_traslados"),
    path("inventario/conteos/", inventario_operacion_views.ConteosView.as_view(), name="inv_conteos"),
    path("inventario/conteos/<uid:pk>/", inventario_operacion_views.ConteoDetalleView.as_view(), name="inv_conteo_detalle"),
    path("inventario/conteos/<uid:pk>/anotar/", inventario_operacion_views.AnotarConteoView.as_view(), name="inv_conteo_anotar"),
    path("inventario/conteos/<uid:pk>/cerrar/", inventario_operacion_views.CerrarConteoView.as_view(), name="inv_conteo_cerrar"),
    # Fase 3: proveedores, compras y valorizacion.
    path("inventario/plantillas/", inventario_operacion_views.PlantillasView.as_view(), name="inv_plantillas"),
    path("inventario/plantillas/<uid:pk>/", inventario_operacion_views.PlantillaView.as_view(), name="inv_plantilla"),
    path("inventario/proveedores/", inventario_operacion_views.ProveedoresView.as_view(), name="inv_proveedores"),
    path("inventario/compras/", inventario_operacion_views.ComprasView.as_view(), name="inv_compras"),
    path("inventario/valorizacion/", inventario_operacion_views.ValorizacionView.as_view(), name="inv_valorizacion"),
    path("inventario/reportes/", inventario_operacion_views.ReportesView.as_view(), name="inv_reportes"),
    # Despacho: lo que hace la oficina, no el tecnico.
    #  Lo que la pantalla de despacho necesita para existir. `trabajos/crear/`
    #  existia y NADIE lo llamaba: sin estas dos lecturas no hay por donde
    #  decir "este caso va a campo".
    path("plantillas-de-trabajo/", despacho_pantalla_views.PlantillasDeTrabajoView.as_view(), name="plantillas_de_trabajo"),
    path("casos-despachables/", despacho_pantalla_views.CasosDespachablesView.as_view(), name="casos_despachables"),
    path("despacho/cobertura/", despacho_pantalla_views.CoberturaView.as_view(), name="despacho_cobertura"),
    path("casos-despachables/<uid:pk>/ficha/", despacho_pantalla_views.FichaDespachableView.as_view(), name="caso_despachable_ficha"),
    path("trabajos/crear/", despacho_views.CrearOrdenView.as_view(), name="trabajo_crear"),
    path("trabajos/<uid:pk>/asignar/", despacho_views.AsignarTrabajoView.as_view(), name="trabajo_asignar"),
    path("trabajos/<uid:pk>/validar/", despacho_views.ValidarTrabajoView.as_view(), name="trabajo_validar"),
    #  EL HILO DEL CLIENTE (12/11/2026): ticket ↔ orden ↔ cliente, en tres
    #  lecturas. Ver campo/hilo_del_cliente.py.
    path("casos/<uid:pk>/ordenes/", hilo_del_cliente_views.OrdenesDelCasoView.as_view(),
         name="ordenes_del_caso"),
    path("trabajos/<uid:pk>/hilo/", hilo_del_cliente_views.HiloDeOrdenView.as_view(),
         name="trabajo_hilo"),
    path("clientes/<str:servicio>/", hilo_del_cliente_views.FichaDelClienteView.as_view(),
         name="ficha_del_cliente"),
    path("trabajos/<uid:pk>/", views.TrabajoDetailView.as_view(), name="trabajo_detail"),
    path("trabajos/<uid:pk>/acciones/", views.AccionesTrabajoView.as_view(), name="trabajo_acciones"),
    # Que material toco esta orden. Solo lectura: mover inventario entra por
    # las rutas de inventario/, que son las que tienen la frontera puesta.
    path("trabajos/<uid:pk>/materiales/", views.MaterialesDeOrdenView.as_view(), name="trabajo_materiales"),
    # Las ultimas visitas al mismo servicio. La llamada al NOC mas frecuente
    # del tecnico, con el dato que ya estaba en la base.
    path("trabajos/<uid:pk>/historial/", views.HistorialDelServicioView.as_view(), name="trabajo_historial"),
    # La bitacora de la intervencion: INICIO, AVANCE, BLOQUEO y CIERRE. No
    # mueve el estado operativo; eso sigue siendo cosa de las transiciones.
    path("trabajos/<uid:pk>/seguimiento/", views.SeguimientoDeOrdenView.as_view(), name="trabajo_seguimiento"),
    path("trabajos/<uid:pk>/ficha/refrescar/", views.RefrescarFichaView.as_view(), name="trabajo_ficha_refrescar"),
    # Destrabar un trabajo detenido. El estado al que vuelve lo guardo el
    # bloqueo al abrirse, y la maquina de transiciones lo valida.
    path("trabajos/<uid:pk>/bloqueo/resolver/", views.ResolverBloqueoView.as_view(), name="trabajo_bloqueo_resolver"),
    # Los bloqueos vivos de la empresa. `?requiere_noc=1` es el otro filtro:
    # estar detenido y necesitar al NOC no son lo mismo.
    path("bloqueos/", views.BloqueosAbiertosView.as_view(), name="bloqueos_abiertos"),
    # La salud del seguimiento de la jornada. Se CALCULA al preguntar: no hay
    # ningun "estado_seguimiento" guardado que pueda quedar viejo.
    path("seguimiento/salud/", views.SaludDelSeguimientoView.as_view(), name="seguimiento_salud"),
    # El telefono se registra para poder recibir un aviso. POST al entrar y cada
    # vez que el token cambia; DELETE al cerrar sesion, porque un telefono de
    # cuadrilla pasa de mano en mano.
    path("dispositivo/", views.DispositivoDeCampoView.as_view(), name="dispositivo_campo"),
    # La configuracion de avisos, que la empresa edita desde su pantalla. No es
    # una fila que carga un programador: ver el encabezado de `avisos_views`.
    path("avisos/canales/", avisos_views.CanalesDeAvisosView.as_view(), name="avisos_canales"),
    path("avisos/canales/<uid:pk>/", avisos_views.CanalDeAvisosView.as_view(), name="avisos_canal"),
    path("avisos/canales/<uid:pk>/probar/", avisos_views.ProbarCanalView.as_view(), name="avisos_probar"),
    path("trabajos/<uid:pk>/datos/", views.GuardarDatosTrabajoView.as_view(), name="trabajo_datos"),
    path("trabajos/<uid:pk>/probar-conexion/", views.ProbarConexionView.as_view(), name="trabajo_probar_conexion"),
    # Volver a medir la señal AHORA. La de la ficha es de cuando se armo la
    # orden, y despues de mover un conector eso ya no contesta nada.
    path("trabajos/<uid:pk>/medir-senal/", views.MedirSenalView.as_view(), name="trabajo_medir_senal"),
    #  LA UBICACION DE LA CASA, que no es la del tecnico (10/11/2026).
    #  La ruta ubicacion/ de mas arriba es donde esta el telefono y se
    #  pisa cada 90 segundos; esta se escribe en los sistemas del ISP y queda.
    path("trabajos/<uid:pk>/ubicacion-del-cliente/",
         ubicacion_views.UbicacionDelClienteView.as_view(),
         name="ubicacion_del_cliente"),

    # RESTAURADAS  --  estas ocho desaparecieron en 59cf2a6 junto con sus vistas.
    # El frontend nunca dejo de llamar a 'programar' y 'reprogramar'
    # (programacion-noc.js:398 y :316), asi que programar una orden devolvia 404
    # en produccion. Se reponen con los MISMOS nombres de ruta: cambiar uno
    # habria roto cualquier 'reverse()' que los use.
    #
    # Cuadrilla ad-hoc por OT  --  M03-F-B. 'asignar' pone al responsable;
    # estas cuatro manejan la composicion sin moverlo por accidente.
    path("trabajos/<uid:pk>/cuadrilla/agregar/", despacho_views.AgregarIntegranteView.as_view(), name="cuadrilla_agregar"),
    path("trabajos/<uid:pk>/cuadrilla/principal/", despacho_views.CambiarPrincipalView.as_view(), name="cuadrilla_principal"),
    path("trabajos/<uid:pk>/cuadrilla/retirar/", despacho_views.RetirarIntegranteView.as_view(), name="cuadrilla_retirar"),
    path("trabajos/<uid:pk>/cuadrilla/desasignar/", despacho_views.DesasignarTrabajoView.as_view(), name="cuadrilla_desasignar"),
    #  MOVER la orden: no es asignar. Ver `MoverLaOrdenView`.
    path("trabajos/<uid:pk>/mover/", despacho_views.MoverLaOrdenView.as_view(), name="trabajo_mover"),
    path("trabajos/<uid:pk>/programar/", despacho_views.ProgramarTrabajoView.as_view(), name="trabajo_programar"),
    path("trabajos/<uid:pk>/reprogramar/", despacho_views.ReprogramarTrabajoView.as_view(), name="trabajo_reprogramar"),
    path("trabajos/<uid:pk>/contingencia/", despacho_views.ContingenciaTrabajoView.as_view(), name="trabajo_contingencia"),
    #  El ultimo paso del recorrido. 'cerrar_orden' existia en el servicio desde
    #  el primer dia y no la llamaba nadie: una orden aprobada se quedaba en
    #  'completada_campo' para siempre.
    path("trabajos/<uid:pk>/cerrar/", despacho_views.CerrarTrabajoView.as_view(), name="trabajo_cerrar"),
    path("trabajos/<uid:pk>/evidencias/", views.EvidenciasTrabajoView.as_view(), name="trabajo_evidencias"),
    path("trabajos/<uid:pk>/completar/", views.CompletarTrabajoView.as_view(), name="trabajo_completar"),
    # Solo backend local de desarrollo: en produccion la subida va
    # directo al proveedor con una URL prefirmada y esta vista devuelve
    # 404. Ver CampoStorage.descriptor_subida.
    path("evidencias/<uid:pk>/subir/", views.SubirEvidenciaDirectoView.as_view(), name="evidencia_subir"),
    path("evidencias/<uid:pk>/confirmar/", views.ConfirmarEvidenciaView.as_view(), name="evidencia_confirmar"),
    path("evidencias/<uid:pk>/url/", views.ObtenerUrlEvidenciaView.as_view(), name="evidencia_url"),
    #  Lo que la mirada concluyo de la foto, para la app del tecnico
    #  (06/11/2026). Sin esto el analisis solo lo lee el Supervisor, horas
    #  despues, cuando el tecnico ya se fue de la casa del cliente.
    #  Probar una instruccion candidata contra la foto que ya fallo, antes
    #  de guardarla en la plantilla (06/11/2026). No escribe nada.
    #  Y guardarla en la plantilla: publica una version nueva, y avisa
    #  cuantas ordenes vivas conservan la anterior.
    path("evidencias/<uid:pk>/guardar-instruccion/",
         probar_instruccion_de_foto.GuardarInstruccionDeFotoView.as_view(),
         name="evidencia_guardar_instruccion"),
    path("evidencias/<uid:pk>/probar-instruccion/",
         probar_instruccion_de_foto.ProbarInstruccionDeFotoView.as_view(),
         name="evidencia_probar_instruccion"),
    path("evidencias/<uid:pk>/analisis/",
         analisis_para_el_tecnico.AnalisisDeLaFotoView.as_view(),
         name="evidencia_analisis"),
    #  El modo entrenamiento (05/12/2026): una persona le dice al evaluador
    #  si la foto estaba bien o mal. Fila nueva; ver campo/correccion_de_foto.py.
    path("evidencias/<uid:pk>/correccion/",
         correccion_de_foto.CorregirFotoView.as_view(),
         name="evidencia_correccion"),
    #  Las lecciones de las fotos y su examen (05/12/2026): lo que una persona
    #  corrige queda aprendido, y no se guarda si rompe una foto ya corregida.
    #  Ver campo/leccion_de_foto.py.
    path("evidencias/<uid:pk>/leccion/probar/",
         leccion_de_foto_views.ProbarLeccionView.as_view(),
         name="evidencia_leccion_probar"),
    path("evidencias/<uid:pk>/leccion/",
         leccion_de_foto_views.GuardarLeccionView.as_view(),
         name="evidencia_leccion"),
    path("lecciones-de-foto/<uid:pk>/retirar/",
         leccion_de_foto_views.RetirarLeccionView.as_view(),
         name="leccion_de_foto_retirar"),
    path("trabajos/<uid:pk>/lecciones-de-foto/",
         leccion_de_foto_views.LeccionesDeLaOrdenView.as_view(),
         name="trabajo_lecciones_de_foto"),
    path("evidencias/<uid:pk>/archivo/", views.ArchivoDeEvidenciaView.as_view(), name="evidencia_archivo"),
]
