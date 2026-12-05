"""
================================================================================
 ARRANCAR EL INVENTARIO EN LIMPIO  --  04/12/2026
================================================================================
Borra TODO el movimiento de material de UNA organizacion y deja el inventario
en cero, para cargar las cantidades reales el dia que se sale a produccion.

Pedido del usuario el 04/12/2026: «esas cantidades de inventario son inventadas
para prueba; una vez se lleve a produccion toca colocar las cantidades reales».
Contar encima de lo de prueba no alcanza: el historial de prueba quedaria
mezclado con el real (consumos, descuadres, actas) y las series de prueba
chocarian con las de los equipos de verdad.

QUE BORRA, Y QUE NO
-------------------
Borra lo que SON HECHOS del inventario: movimientos, equipos con serie y donde
estan, reservas, conteos, compras, actas de entrega y de devolucion,
incidencias, transferencias entre tecnicos y pedidos a bodega.

Conserva lo que es CONFIGURACION y se armo a mano: el catalogo de materiales,
las bodegas, los vehiculos y las custodias, las plantillas de kit, los
proveedores y las reglas de consumo. Despues de esto el inventario esta listo
para cargarse sin volver a crear nada.

VA CONTRA LA REGLA DEL MODULO, Y POR ESO ES UN COMANDO Y NO UN BOTON
--------------------------------------------------------------------
El inventario no borra: cada correccion es un hecho nuevo. Esto existe para
UNA ocasion --el arranque--, igual que `reiniciar_custodia` existe para una
cuenta de prueba. No tiene pantalla y por defecto NO BORRA: muestra que borraria
y que conserva. Borra solo con `--aplicar` y el nombre exacto de la
organizacion en `--confirmo`, para que no se corra contra la empresa equivocada
por copiar un id.

    python manage.py arrancar_inventario --org <id>
    python manage.py arrancar_inventario --org <id> --aplicar --confirmo "<nombre>"

COMO SE CARGA LO REAL DESPUES
-----------------------------
- Materiales y bobinas: un Conteo fisico por bodega. Sobre cero, cada numero
  anotado entra como la existencia inicial (un ajuste por material).
- Equipos con serie: «Entrada», con la lista de series de cada bodega.
- Lo que ya tienen los tecnicos: un despacho desde la bodega a cada uno, asi
  queda su acta.
================================================================================
"""

from __future__ import annotations

from collections import Counter
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Max, Min

from common.models import Org
from common.tasks import set_rls_context

BOGOTA = ZoneInfo("America/Bogota")


def _que_se_borra(org) -> list[tuple[str, object]]:
    """(nombre, queryset) en el orden en que se puede borrar.

    El orden importa por las claves que protegen: el indice de cada equipo
    (`UbicacionDeActivo`) apunta a su ultimo movimiento con PROTECT y va
    primero; los movimientos apuntan a la compra con SET_NULL, asi que la compra
    puede ir al final.
    """
    from campo.inventario import ActivoSerializado, UbicacionDeActivo
    from campo.inventario_operacion import (
        Compra,
        ConteoFisico,
        LineaDeConteo,
        ReservaDeMaterial,
    )
    from campo.models import (
        ActaDeDevolucion,
        EntregaDeKit,
        IncidenciaDeMaterial,
        ItemDeKit,
        MovimientoDeMaterial,
        TransferenciaDeMaterial,
    )
    from campo.pedidos import PedidoDeMaterial

    return [
        ("dónde está cada equipo con serie", UbicacionDeActivo.objects.filter(activo__org=org)),
        ("equipos con serie", ActivoSerializado.objects.filter(org=org)),
        ("reservas", ReservaDeMaterial.objects.filter(org=org)),
        ("líneas de conteo", LineaDeConteo.objects.filter(conteo__org=org)),
        ("conteos físicos", ConteoFisico.objects.filter(org=org)),
        ("incidencias", IncidenciaDeMaterial.objects.filter(org=org)),
        ("actas de devolución", ActaDeDevolucion.objects.filter(org=org)),
        ("líneas de acta de entrega", ItemDeKit.objects.filter(entrega__org=org)),
        ("actas de entrega", EntregaDeKit.objects.filter(org=org)),
        ("transferencias entre técnicos", TransferenciaDeMaterial.objects.filter(org=org)),
        ("pedidos a bodega", PedidoDeMaterial.objects.filter(org=org)),
        ("movimientos", MovimientoDeMaterial.objects.filter(org=org)),
        ("compras", Compra.objects.filter(org=org)),
    ]


def _que_se_conserva(org) -> list[tuple[str, int]]:
    from campo.inventario import UbicacionInventario
    from campo.inventario_operacion import PlantillaDeKit, Proveedor
    from campo.models import MaterialCatalogo, ReglaDeConsumo

    u = UbicacionInventario.objects.filter(org=org)
    return [
        ("materiales del catálogo", MaterialCatalogo.objects.filter(org=org).count()),
        ("bodegas", u.filter(tipo=UbicacionInventario.BODEGA).count()),
        ("vehículos", u.filter(tipo=UbicacionInventario.VEHICULO).count()),
        ("custodias de técnicos", u.filter(tipo=UbicacionInventario.TECNICO).count()),
        ("plantillas de kit", PlantillaDeKit.objects.filter(org=org).count()),
        ("proveedores", Proveedor.objects.filter(org=org).count()),
        ("reglas de consumo", ReglaDeConsumo.objects.filter(org=org).count()),
    ]


def planear(org) -> dict:
    """Que se borraria, que se conserva y que muestra hoy el sistema. No escribe."""
    from campo.inventario import UbicacionInventario
    from campo.models import MovimientoDeMaterial
    from campo.services import inventario as inv

    movs = MovimientoDeMaterial.objects.filter(org=org)
    rango = movs.aggregate(desde=Min("ocurrido_en"), hasta=Max("ocurrido_en"))
    por_tipo = Counter(movs.values_list("tipo", flat=True))
    ordenes = sorted(set(
        movs.filter(orden__isnull=False).values_list("orden__numero", flat=True)))

    #  Lo que la pantalla de Existencias muestra hoy y va a quedar en cero.
    existencias = []
    for u in UbicacionInventario.objects.filter(org=org).order_by("tipo", "nombre"):
        saldos = {k: v for k, v in inv.saldos_de(u).items() if v != 0}
        if saldos:
            negativos = sum(1 for v in saldos.values() if v < 0)
            existencias.append({"ubicacion": u.nombre, "tipo": u.tipo,
                                "materiales": len(saldos), "negativos": negativos})

    return {
        "borra": [(nombre, qs.count()) for nombre, qs in _que_se_borra(org)],
        "conserva": _que_se_conserva(org),
        "por_tipo": dict(por_tipo),
        "desde": rango["desde"],
        "hasta": rango["hasta"],
        "ordenes": ordenes,
        "existencias": existencias,
    }


def aplicar(org) -> dict:
    """Borra todo lo de `_que_se_borra`, en orden. Llamar dentro de una transaccion."""
    borrado = {}
    for nombre, qs in _que_se_borra(org):
        n, _ = qs.delete()
        borrado[nombre] = n
    return borrado


def _fecha(dt) -> str:
    return dt.astimezone(BOGOTA).strftime("%d/%m/%Y") if dt else "—"


class Command(BaseCommand):
    help = ("Deja el inventario de UNA organizacion en cero para cargar las cantidades "
            "reales. Conserva catalogo, ubicaciones, plantillas y proveedores. Por "
            "defecto solo muestra que haria; borra con --aplicar --confirmo \"<nombre>\".")

    def add_arguments(self, parser):
        parser.add_argument("--org", required=True, help="Id de la organizacion.")
        parser.add_argument("--aplicar", action="store_true",
                            help="Borra. Sin esto, solo muestra que borraria.")
        parser.add_argument("--confirmo", default="",
                            help="El nombre exacto de la organizacion. Obligatorio con --aplicar.")

    def handle(self, *args, **options):
        try:
            org = Org.objects.get(pk=options["org"])
        except (Org.DoesNotExist, ValidationError, ValueError):
            raise CommandError("No existe una organización con ese id.")
        set_rls_context(org.id)

        plan = planear(org)
        w = self.stdout.write
        w(f"Organización: {org.name}")
        w("")
        w("SE BORRA:")
        for nombre, n in plan["borra"]:
            if n:
                w(f"  {nombre}: {n}")
        if plan["por_tipo"]:
            w("  movimientos por tipo: " + ", ".join(
                f"{t} {n}" for t, n in sorted(plan["por_tipo"].items())))
            w(f"  del {_fecha(plan['desde'])} al {_fecha(plan['hasta'])} (hora de Bogotá)")
        if plan["ordenes"]:
            muestra = ", ".join(f"#{n}" for n in plan["ordenes"][:20])
            resto = len(plan["ordenes"]) - 20
            w(f"  órdenes con material registrado ({len(plan['ordenes'])}): {muestra}"
              + (f" y {resto} más" if resto > 0 else ""))
            w("    las órdenes NO se borran: pierden solo el registro de material.")
        if plan["existencias"]:
            w("")
            w("QUEDA EN CERO (lo que hoy muestra Existencias):")
            for e in plan["existencias"]:
                neg = f", {e['negativos']} en negativo" if e["negativos"] else ""
                w(f"  {e['ubicacion']} ({e['tipo']}): {e['materiales']} material(es){neg}")
        w("")
        w("SE CONSERVA:")
        for nombre, n in plan["conserva"]:
            w(f"  {nombre}: {n}")
        w("")

        if not any(n for _, n in plan["borra"]):
            w("El inventario ya está en cero: no hay nada que borrar.")
            return
        if not options["aplicar"]:
            w("SIMULACRO: no se borró nada. Para borrar, repetir con "
              f"--aplicar --confirmo \"{org.name}\".")
            return
        if options["confirmo"].strip() != org.name:
            raise CommandError(
                f"--confirmo tiene que ser el nombre exacto de la organización "
                f"(\"{org.name}\"). No se borró nada.")

        with transaction.atomic():
            set_rls_context(org.id)
            borrado = aplicar(org)
            quedan = [(nombre, qs.count()) for nombre, qs in _que_se_borra(org)]
            if any(n for _, n in quedan):
                raise CommandError("Quedó algo sin borrar; se deshizo todo: " + ", ".join(
                    f"{nombre} {n}" for nombre, n in quedan if n))
        w("Listo: el inventario quedó en cero.")
        w("  " + ", ".join(f"{nombre} {n}" for nombre, n in borrado.items() if n))
        w("Siguiente: cargar lo real. Materiales y bobinas con un Conteo físico por bodega; "
          "equipos con serie con «Entrada»; lo de cada técnico con un despacho.")
