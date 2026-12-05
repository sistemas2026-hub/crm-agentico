/// EL CENSO DE UNA CAJA LLENA (02/12/2026).
///
/// El usuario: «en algunos casos se realiza un censo en caso de que la caja a
/// la que se conectará el cliente esté llena; toca validar los precintos de esa
/// caja y confirmar que entre ellos haya un usuario cancelado, y ocupar ese
/// puerto para la instalación».
///
/// El técnico anota la caja y el precinto de cada puerto ocupado (a mano o con
/// la cámara). El SERVIDOR decide qué puerto se puede usar —no la app—, y acá
/// solo se muestra: libre, ocupado o «lo revisa la oficina». Del cliente de
/// cada precinto no llega nada al teléfono.
///
/// Necesita señal para consultar. Lo anotado queda en la pantalla mientras
/// esté abierta: sin señal, se vuelve a tocar «Consultar» cuando haya.
library;

import 'dart:async';
import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:uuid/uuid.dart';

import '../../core/acciones/lector_de_codigo.dart';
import '../../core/api/api_client.dart';
import '../../core/api/api_endpoints.dart';
import '../../core/theme/app_theme.dart';
import '../../core/widgets/dexter_bloques.dart';

/// Lo que contesta el servidor. Reemplazable en pruebas.
class ApiDelCenso {
  const ApiDelCenso();

  static Map<String, dynamic> _cuerpo(dynamic d) =>
      Map<String, dynamic>.from((d is String ? jsonDecode(d) : d) as Map);

  static String _mensaje(Object e) {
    if (e is DioException) {
      final dynamic d = e.response?.data;
      if (d is Map && d['detail'] is String) return d['detail'] as String;
      if (e.response == null) return 'Sin señal. Lo anotado sigue aquí: toca «Consultar» cuando tengas señal.';
      return 'El servidor no respondió bien (${e.response?.statusCode}).';
    }
    return 'Sin señal. Lo anotado sigue aquí: toca «Consultar» cuando tengas señal.';
  }

  /// `{disponible, censo}` o `{error}`.
  Future<Map<String, dynamic>> leer(String ordenId) async {
    try {
      final Response<dynamic> r = await ApiClient()
          .get<dynamic>(ApiEndpoints.censoDeCaja(ordenId))
          .timeout(const Duration(seconds: 25));
      return _cuerpo(r.data);
    } catch (e) {
      return <String, dynamic>{'error': _mensaje(e)};
    }
  }

  /// `{censo}` o `{error}`.
  Future<Map<String, dynamic>> pedir(String ordenId, String caja, List<String> precintos) async {
    try {
      final Response<dynamic> r = await ApiClient()
          .post<dynamic>(ApiEndpoints.censoDeCaja(ordenId),
              data: <String, dynamic>{'caja': caja, 'precintos': precintos},
              options: Options(headers: <String, String>{'Idempotency-Key': const Uuid().v4()}))
          .timeout(const Duration(seconds: 25));
      return _cuerpo(r.data);
    } catch (e) {
      return <String, dynamic>{'error': _mensaje(e)};
    }
  }

  /// `{precinto}` o `{error}`.
  Future<Map<String, dynamic>> usar(String ordenId, String lineaId) async {
    try {
      final Response<dynamic> r = await ApiClient()
          .post<dynamic>(ApiEndpoints.usarPuertoDelCenso(ordenId),
              data: <String, dynamic>{'linea_id': lineaId},
              options: Options(headers: <String, String>{'Idempotency-Key': const Uuid().v4()}))
          .timeout(const Duration(seconds: 25));
      return _cuerpo(r.data);
    } catch (e) {
      return <String, dynamic>{'error': _mensaje(e)};
    }
  }
}

/// Lo que viaja como caja con «La caja no tiene marca». El servidor lo
/// reconoce por este texto (`campo/censo_de_caja.py`, `CAJA_SIN_MARCA`).
const String cajaSinMarca = 'Sin marca';

/// Lo que se espera entre una pregunta y otra mientras el servidor consulta.
const Duration esperaEntreConsultas = Duration(seconds: 3);
const int vueltasDeConsulta = 40;

/// El recuadro del paso: dice si se puede censar y abre la pantalla.
class CensoDeCaja extends StatefulWidget {
  const CensoDeCaja({super.key, required this.ordenId, this.api = const ApiDelCenso(),
      this.alUsarPuerto});

  final String ordenId;
  final ApiDelCenso api;

  /// Se llama cuando el servidor confirmó «Usar este puerto» (03/12/2026):
  /// la pantalla de la orden contesta que ya hay puerto.
  final VoidCallback? alUsarPuerto;

  @override
  State<CensoDeCaja> createState() => _EstadoCensoDeCaja();
}

class _EstadoCensoDeCaja extends State<CensoDeCaja> {
  bool _leyendo = true;
  Map<String, dynamic> _datos = const <String, dynamic>{};

  @override
  void initState() {
    super.initState();
    _leer();
  }

  Future<void> _leer() async {
    final Map<String, dynamic> d = await widget.api.leer(widget.ordenId);
    if (!mounted) return;
    setState(() {
      _leyendo = false;
      _datos = d;
    });
  }

  Future<void> _abrir() async {
    await Navigator.of(context).push<void>(MaterialPageRoute<void>(
      builder: (_) => CensoDeCajaPantalla(ordenId: widget.ordenId, api: widget.api,
          alUsarPuerto: widget.alUsarPuerto,
          inicial: _datos['censo'] is Map ? Map<String, dynamic>.from(_datos['censo'] as Map) : null),
    ));
    if (mounted) _leer();
  }

  @override
  Widget build(BuildContext context) {
    final dynamic disponible = _datos['disponible'];
    final Map<String, dynamic>? censo =
        _datos['censo'] is Map ? Map<String, dynamic>.from(_datos['censo'] as Map) : null;
    final List<dynamic> precintos = (censo?['precintos'] as List?) ?? const <dynamic>[];
    final Map<String, dynamic>? usado = precintos
        .whereType<Map<dynamic, dynamic>>()
        .map((Map<dynamic, dynamic> p) => Map<String, dynamic>.from(p))
        .where((Map<String, dynamic> p) => p['usada'] == true)
        .firstOrNull;
    return DexterHundido(
      padding: const EdgeInsets.all(AppSpacing.md),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: <Widget>[
        Row(children: <Widget>[
          const Icon(Icons.inventory_2_outlined, size: 20, color: AppColors.secondary),
          const SizedBox(width: AppSpacing.xs),
          Expanded(child: Text('¿La caja está llena?', style: AppTypography.tituloChico)),
        ]),
        const SizedBox(height: 2),
        if (_leyendo)
          const LinearProgressIndicator()
        else if (_datos['error'] != null || disponible == null)
          Text((_datos['error'] ?? 'No se pudo saber si el censo está disponible.').toString(),
              style: AppTypography.cuerpoChico.copyWith(color: AppColors.precaucion))
        else if (disponible == false)
          Text('Tu empresa no tiene el censo de caja encendido. Avisa a la oficina.',
              style: AppTypography.cuerpoChico.copyWith(color: AppColors.onSurfaceVariant))
        else ...<Widget>[
          Text(
            usado != null
                ? 'Usaste el puerto del precinto ${usado['precinto']} (caja ${censo?['caja']}).'
                : 'Anota los precintos de la caja y Dexter te dice qué puerto es de un cliente cancelado.',
            style: AppTypography.cuerpoChico.copyWith(color: AppColors.onSurfaceVariant),
          ),
          const SizedBox(height: AppSpacing.sm),
          SizedBox(
            height: AppSpacing.objetivoTactil,
            child: OutlinedButton.icon(
              onPressed: _abrir,
              icon: const Icon(Icons.fact_check_outlined),
              label: Text(censo == null ? 'Hacer el censo de la caja' : 'Ver el censo'),
            ),
          ),
        ],
      ]),
    );
  }
}

/// La pantalla del censo: anotar, consultar, ver y usar un puerto libre.
class CensoDeCajaPantalla extends StatefulWidget {
  const CensoDeCajaPantalla({super.key, required this.ordenId, this.api = const ApiDelCenso(),
      this.inicial, this.espera = esperaEntreConsultas, this.alUsarPuerto});

  final String ordenId;
  final ApiDelCenso api;
  final VoidCallback? alUsarPuerto;
  final Map<String, dynamic>? inicial;
  final Duration espera;

  @override
  State<CensoDeCajaPantalla> createState() => _EstadoCensoDeCajaPantalla();
}

class _EstadoCensoDeCajaPantalla extends State<CensoDeCajaPantalla> {
  final TextEditingController _caja = TextEditingController();
  final TextEditingController _precinto = TextEditingController();
  final List<String> _precintos = <String>[];
  /// «La caja no tiene marca» (03/12/2026). El usuario: «pide número de la
  /// caja obligatorio y si pongo sin marca puede buscar por caja sin marca y
  /// fallar». Con la casilla no se escribe nada: viaja [cajaSinMarca], y el
  /// servidor dice por qué un precinto así va a la oficina.
  bool _sinMarca = false;
  Map<String, dynamic>? _censo;
  bool _consultando = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _censo = widget.inicial;
  }

  @override
  void dispose() {
    _caja.dispose();
    _precinto.dispose();
    super.dispose();
  }

  /// Tal cual se anotó: el cero de adelante cuenta («0123» no es «123»).
  void _agregar(String valor) {
    final String p = valor.trim();
    if (p.isEmpty) return;
    setState(() {
      if (!_precintos.contains(p)) _precintos.add(p);
      _precinto.clear();
      _error = null;
    });
  }

  Future<void> _escanear(TextEditingController destino, {bool esPrecinto = false}) async {
    final String? leido = await LectorDeCodigo.abrir(context,
        titulo: esPrecinto ? 'Escanea el precinto' : 'Escanea la caja',
        ayuda: esPrecinto ? 'El precinto del puerto ocupado.' : 'La marca de la caja.');
    if (leido == null || !mounted) return;
    if (esPrecinto) {
      _agregar(leido);
    } else {
      setState(() => destino.text = leido.trim());
    }
  }

  Future<void> _consultar() async {
    if (_precinto.text.trim().isNotEmpty) _agregar(_precinto.text);
    final String caja = _sinMarca ? cajaSinMarca : _caja.text.trim();
    if (caja.isEmpty) {
      setState(() => _error = 'Anota la caja, o marca «La caja no tiene marca».');
      return;
    }
    if (_precintos.isEmpty) {
      setState(() => _error = 'Anota al menos un precinto.');
      return;
    }
    setState(() {
      _consultando = true;
      _error = null;
    });
    Map<String, dynamic> r = await widget.api.pedir(widget.ordenId, caja, List<String>.from(_precintos));
    //  El servidor consulta en segundo plano: se pregunta hasta que termine.
    for (int i = 0; r['error'] == null && _estadoDe(r) == 'consultando' && i < vueltasDeConsulta; i++) {
      await Future<void>.delayed(widget.espera);
      if (!mounted) return;
      r = await widget.api.leer(widget.ordenId);
    }
    if (!mounted) return;
    setState(() {
      _consultando = false;
      if (r['error'] != null) {
        _error = r['error'].toString();
      } else {
        _censo = r['censo'] is Map ? Map<String, dynamic>.from(r['censo'] as Map) : _censo;
        final String estado = _estadoDe(r);
        if (estado == 'consultando') {
          _error = 'Sigue consultando. Vuelve a abrir el censo en un momento.';
        } else if (estado != 'listo') {
          _error = (_censo?['estado_etiqueta'] ?? 'No se pudo consultar.').toString();
        }
      }
    });
  }

  String _estadoDe(Map<String, dynamic> r) =>
      (r['censo'] is Map ? (r['censo'] as Map)['estado'] : null)?.toString() ?? '';

  Future<void> _usar(Map<String, dynamic> p) async {
    setState(() => _consultando = true);
    final Map<String, dynamic> r = await widget.api.usar(widget.ordenId, p['id'].toString());
    if (!mounted) return;
    setState(() {
      _consultando = false;
      if (r['error'] != null) {
        _error = r['error'].toString();
      } else {
        //  En el censo guardado, no en la copia que arma `build`: si no, la
        //  marca se pierde en el próximo dibujo.
        _censo = <String, dynamic>{
          ...?_censo,
          'precintos': <dynamic>[
            for (final dynamic x in (_censo?['precintos'] as List?) ?? const <dynamic>[])
              x is Map && x['id'] == p['id'] ? <String, dynamic>{...Map<String, dynamic>.from(x), 'usada': true} : x,
          ],
        };
        _error = null;
      }
    });
    //  Solo con el puerto CONFIRMADO por el servidor: un error no contesta
    //  nada en el formulario.
    if (r['error'] == null) widget.alUsarPuerto?.call();
  }

  Color _color(String veredicto) => switch (veredicto) {
        'libre' => AppColors.secondary,
        'ocupado' => AppColors.onSurfaceVariant,
        _ => AppColors.precaucion,
      };

  @override
  Widget build(BuildContext context) {
    final List<Map<String, dynamic>> resultado = ((_censo?['precintos'] as List?) ?? const <dynamic>[])
        .whereType<Map<dynamic, dynamic>>()
        .map((Map<dynamic, dynamic> p) => Map<String, dynamic>.from(p))
        .toList();
    final bool yaUso = resultado.any((Map<String, dynamic> p) => p['usada'] == true);
    return Scaffold(
      appBar: AppBar(title: const Text('Censo de la caja')),
      body: ListView(padding: const EdgeInsets.all(AppSpacing.md), children: <Widget>[
        Text('Anota la caja y el precinto de cada puerto ocupado, tal como están escritos.',
            style: AppTypography.cuerpoChico.copyWith(color: AppColors.onSurfaceVariant)),
        const SizedBox(height: AppSpacing.sm),
        TextField(
          controller: _caja,
          enabled: !_sinMarca,
          decoration: InputDecoration(
            labelText: 'Caja',
            suffixIcon: IconButton(
                tooltip: 'Escanear la caja',
                icon: const Icon(Icons.qr_code_scanner),
                onPressed: _sinMarca ? null : () => _escanear(_caja)),
          ),
        ),
        CheckboxListTile(
          key: const Key('caja-sin-marca'),
          contentPadding: EdgeInsets.zero,
          controlAffinity: ListTileControlAffinity.leading,
          value: _sinMarca,
          onChanged: (bool? v) => setState(() {
            _sinMarca = v ?? false;
            _error = null;
          }),
          title: const Text('La caja no tiene marca'),
          subtitle: _sinMarca
              ? Text('Si un cancelado figura en otra caja, lo revisa la oficina.',
                  style: AppTypography.cuerpoChico.copyWith(color: AppColors.onSurfaceVariant))
              : null,
        ),
        const SizedBox(height: AppSpacing.sm),
        Row(children: <Widget>[
          Expanded(
            child: TextField(
              controller: _precinto,
              decoration: const InputDecoration(labelText: 'Precinto'),
              onSubmitted: _agregar,
            ),
          ),
          IconButton(
              tooltip: 'Escanear el precinto',
              icon: const Icon(Icons.qr_code_scanner),
              onPressed: () => _escanear(_precinto, esPrecinto: true)),
          TextButton(onPressed: () => _agregar(_precinto.text), child: const Text('Agregar')),
        ]),
        Wrap(spacing: AppSpacing.xs, runSpacing: AppSpacing.xs, children: <Widget>[
          for (final String p in _precintos)
            InputChip(label: Text(p), onDeleted: () => setState(() => _precintos.remove(p))),
        ]),
        if (_error != null)
          Padding(
            padding: const EdgeInsets.only(top: AppSpacing.sm),
            child: Text(_error!, style: AppTypography.cuerpoChico.copyWith(color: AppColors.error)),
          ),
        const SizedBox(height: AppSpacing.sm),
        SizedBox(
          height: AppSpacing.objetivoTactil,
          child: FilledButton.icon(
            style: FilledButton.styleFrom(backgroundColor: AppColors.azulAccion),
            onPressed: _consultando ? null : _consultar,
            icon: _consultando
                ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                : const Icon(Icons.search),
            label: Text(_consultando ? 'Consultando…' : 'Consultar los precintos'),
          ),
        ),
        if (resultado.isNotEmpty) ...<Widget>[
          const SizedBox(height: AppSpacing.md),
          Text('Caja ${_censo?['caja'] ?? ''}', style: AppTypography.tituloChico),
          //  En qué puerto PON está la caja (03/12/2026): lo saca el
          //  servidor de los clientes activos y suspendidos.
          if ((_censo?['pon_de_la_caja'] ?? '').toString().isNotEmpty)
            Text(_censo!['pon_de_la_caja'].toString(),
                style: AppTypography.cuerpoChico.copyWith(color: AppColors.onSurfaceVariant)),
          for (final Map<String, dynamic> p in resultado)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: AppSpacing.xs),
              child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: <Widget>[
                Icon(Icons.circle, size: 12, color: _color(p['veredicto'].toString())),
                const SizedBox(width: AppSpacing.xs),
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: <Widget>[
                    Text('Precinto ${p['precinto']} · ${p['veredicto_etiqueta']}',
                        style: AppTypography.etiquetaGrande),
                    Text(p['motivo'].toString(),
                        style: AppTypography.cuerpoChico.copyWith(color: AppColors.onSurfaceVariant)),
                    //  El precinto que no cuadra (03/12/2026): otro PON, u
                    //  otra zona. Avisa; el veredicto no cambia.
                    if ((p['aviso'] ?? '').toString().isNotEmpty)
                      Text(p['aviso'].toString(),
                          style: AppTypography.cuerpoChico.copyWith(color: AppColors.precaucion)),
                    if (p['usada'] == true)
                      Text('Usaste este puerto.',
                          style: AppTypography.cuerpoChico.copyWith(color: AppColors.secondary)),
                  ]),
                ),
                if (p['veredicto'] == 'libre' && !yaUso)
                  TextButton(
                    onPressed: _consultando ? null : () => _usar(p),
                    child: const Text('Usar este puerto'),
                  ),
              ]),
            ),
        ],
      ]),
    );
  }
}
