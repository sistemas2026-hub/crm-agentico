# -*- coding: utf-8 -*-
"""
================================================================================
 LA CEDULA Y EL NUMERO DEL CLIENTE: VERIFICADO EN UN PASO  --  01/12/2026
================================================================================
    py -3.13 tests/test_verificacion_por_numero.py

Corre sin base y sin red, con datos INVENTADOS. La cedula identifica pero NO
autentica (es publica: factura, contrato). Hasta hoy el segundo paso era que
el cliente dijera «si» al nombre que se le leia: una ida y vuelta mas, en 98
de cada 135 conversaciones de soporte. Si el numero desde el que escribe es
UNO DE LOS SUYOS en el ISP, ya hay posesion (Autenticacion): se verifica sin
preguntar.

Lo que no puede pasar, y por eso se prueba:
  * que un numero ajeno verifique (sigue pidiendo confirmar el nombre);
  * que sin indicativo o sin patron se verifique por accidente;
  * que con dos clientes con esa cedula se elija uno;
  * que el embudo de identidad cuente esto como un fallo.
================================================================================
"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from nucleo.config.schema import Autenticacion                      # noqa: E402
from nucleo.modelo import motor                                     # noqa: E402
from nucleo.seguridad.verificacion import Sesion                     # noqa: E402

fallos: list[str] = []


def comprobar(condicion: bool, que: str, detalle="") -> None:
    print(f"  {'[ok]  ' if condicion else '[FALLA]'} {que}")
    if not condicion:
        fallos.append(f"{que} {detalle}")


#  Todo inventado: ninguna cedula, nombre ni telefono de un cliente real.
CEDULA = "1000000001"
NOMBRE = "CLIENTE DE PRUEBA"
SUYO_1, SUYO_2 = "3000000001", "3000000002"
AJENO = "3000000099"

AUT = Autenticacion(campo_identidad="telefono", indicativo_pais="57")
HERR = SimpleNamespace(nombre="verificar_identidad_por_cedula", campo_busqueda="cedula",
                       verifica_identidad=True, confirma_identidad=False)
FILAS: list = []
real = motor.ejecutor_http.ejecutar
motor.ejecutor_http.ejecutar = lambda h, args, tenant=None, **k: {"results": [dict(f) for f in FILAS]}


def fila(telefono, id_servicio="9001"):
    return {"id_servicio": id_servicio, "cedula": CEDULA, "nombre": NOMBRE,
            "telefono": telefono, "sn_onu": "SNPRUEBA01", "interfaz_lan": "ether2"}


def verificar(numero, aut=AUT):
    s = Sesion(identificador_canal=numero)
    r = motor._ejecutar_verificacion(HERR, s, {"cedula": CEDULA}, "prueba", aut)
    return s, r


try:
    print("\n" + "=" * 78 + "\n  LA CEDULA Y EL NUMERO DEL CLIENTE\n" + "=" * 78)
    FILAS[:] = [fila(f"{SUYO_1}, {SUYO_2}")]

    s, r = verificar("57" + SUYO_2)
    comprobar(r.get("verificado") is True and r.get("por_numero") is True,
              "escribe desde uno de SUS numeros (el segundo del campo): verificado en un paso", str(r))
    comprobar(s.verificado and s.id_cliente == "9001" and s.sn_onu == "SNPRUEBA01" and s.interfaz_lan == "ether2",
              "la sesion queda como despues de confirmar: cliente, serial e interfaz")
    comprobar(not s.id_cliente_pendiente and not s.nombre_pendiente, "sin nada pendiente")
    comprobar("nombre_a_confirmar" not in r and r.get("nombre_del_cliente") == NOMBRE,
              "no se le pide confirmar el nombre; el nombre viaja para saludarlo")

    s, r = verificar("57" + AJENO)
    comprobar(r.get("verificado") is False and r.get("nombre_a_confirmar") == NOMBRE,
              "UN NUMERO AJENO: como siempre, se le lee el nombre para que confirme")
    comprobar(not s.verificado and s.id_cliente_pendiente == "9001", "y queda pendiente, sin verificar")

    s, r = verificar("57" + SUYO_1, aut=Autenticacion(campo_identidad="telefono"))
    comprobar(r.get("verificado") is False and "nombre_a_confirmar" in r,
              "sin indicativo declarado no se compara: camino de siempre")
    s, r = verificar("57" + SUYO_1, aut=None)
    comprobar(r.get("verificado") is False and "nombre_a_confirmar" in r, "sin autenticacion: camino de siempre")
    s, r = verificar("simulado-abc")
    comprobar(r.get("verificado") is False and not s.verificado,
              "un identificador que no es un numero: camino de siempre")

    FILAS[:] = [fila(SUYO_1, id_servicio="1"), fila(SUYO_1, id_servicio="2")]
    s, r = verificar("57" + SUYO_1)
    comprobar(r.get("verificado") is False and r.get("motivo") == "ambiguo" and not s.verificado,
              "dos clientes con esa cedula: ambiguo, aunque el numero sea de los dos", str(r.get("motivo")))

    FILAS[:] = [fila("")]
    s, r = verificar("57" + SUYO_1)
    comprobar(r.get("verificado") is False and "nombre_a_confirmar" in r,
              "el cliente no tiene telefono cargado: camino de siempre")

    print("\n" + "=" * 78 + "\n  EL EMBUDO DE IDENTIDAD\n" + "=" * 78)
    FILAS[:] = [fila(SUYO_1)]
    s, r = verificar("57" + SUYO_1)
    e = motor.evento_identidad(HERR, r, None, s)
    comprobar(e is not None and e["etapa"] == "confirmacion_ok" and e["motivo"] == "numero_del_cliente"
              and e["siguiente_paso"] == "ninguno",
              "se registra como una confirmacion (valores que la tabla acepta), no como un fallo", str(e))
finally:
    motor.ejecutor_http.ejecutar = real

print()
if fallos:
    print(f"FALLAN {len(fallos)}:")
    for f in fallos:
        print("  -", f)
    sys.exit(1)
print("TODO OK")
