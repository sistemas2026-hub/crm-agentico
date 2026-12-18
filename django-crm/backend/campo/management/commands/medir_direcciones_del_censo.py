# -*- coding: utf-8 -*-
"""
================================================================================
 MEDIR LAS DIRECCIONES DEL CENSO  --  solo lectura  --  03/12/2026
================================================================================

    python manage.py medir_direcciones_del_censo
    python manage.py medir_direcciones_del_censo --org <id>

POR QUE EXISTE. El aviso «la dirección no se parece a las de esta caja» sale
APAGADO: el umbral que lo decide no tiene valor por defecto (CLAUDE.md §10:
medir antes de decidir). Cada censo guarda, por precinto, cuanto se parece la
direccion de su cliente a las demas de la caja (0 a 1). Esto cuenta cuantos
quedarian marcados con cada umbral posible.

LA REFERENCIA SANA son los precintos que se USARON: el tecnico conecto ahi al
cliente nuevo, asi que ese puerto era de esa caja. Si con un umbral muchos de
esos quedan marcados, el umbral es demasiado alto y el aviso haria ruido.

NO IMPRIME NINGUNA DIRECCION, ni precinto, ni cliente: solo conteos. La
direccion nunca llega a la plataforma; lo que se guardo es un numero.
================================================================================
"""
from django.core.management.base import BaseCommand

CORTES = (0.20, 0.25, 0.30)


class Command(BaseCommand):
    help = "Cuantos precintos marcaria cada umbral de direccion del censo. Solo lectura."

    def add_arguments(self, parser):
        parser.add_argument("--org", default="", help="id (UUID) de una empresa")

    def handle(self, *args, **opciones):
        from campo.censo_de_caja import LineaDeCenso

        lineas = LineaDeCenso.objects.filter(similitud_de_direccion__isnull=False)
        if opciones["org"]:
            lineas = lineas.filter(censo__org_id=opciones["org"])
        grupos = {"usados": [], "resto": []}
        for usada, valor in lineas.values_list("usada", "similitud_de_direccion"):
            grupos["usados" if usada else "resto"].append(valor)
        if not any(grupos.values()):
            self.stdout.write("sin censos con dirección todavía: no hay nada que medir.")
            return
        self.stdout.write("Precintos que quedarían marcados «no se parece», por umbral:")
        for nombre, valores in grupos.items():
            self.stdout.write(f"\n  {nombre} ({len(valores)} con dirección)")
            for corte in CORTES:
                debajo = sum(1 for v in valores if v < corte)
                parte = f"{100 * debajo / len(valores):.0f} %" if valores else "-"
                self.stdout.write(f"    umbral {corte:.2f}: {debajo} ({parte})")
        self.stdout.write(
            "\n  «usados» es la referencia sana: si con un umbral muchos de ellos "
            "quedan marcados, el aviso haría ruido.")
