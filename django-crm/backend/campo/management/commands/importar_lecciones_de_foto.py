# -*- coding: utf-8 -*-
"""Carga en una empresa las lecciones de un paquete hecho con
`exportar_lecciones_de_foto`. SIMULA POR DEFECTO.

    python manage.py importar_lecciones_de_foto --org rapilink lecciones.json
    python manage.py importar_lecciones_de_foto --org rapilink lecciones.json --aplicar
    python manage.py importar_lecciones_de_foto --org rapilink - < lecciones.json

Ver `campo/paquete_de_lecciones.py`. Cada leccion pasa por las puertas de una
leccion nueva que no necesitan la foto; la que ya esta se saltea, asi que
correrlo dos veces no duplica; y una rechazada no frena a las demas.

NO HAY EXAMEN EN EL DESTINO: la leccion llega marcada como importada y la
pantalla lo dice. Se quita desde «Entrenar a Dexter con estas fotos».

DICE A QUE BASE SE CONECTO antes de escribir: este comando se corre contra
mas de un Dexter, y cargar las lecciones en el equivocado no da ningun error.
No imprime la frase de ninguna leccion: es texto libre de una persona.
"""
import sys

from django.core.management.base import BaseCommand, CommandError

from campo.management.commands.exportar_lecciones_de_foto import empresa

_COMO = {"guardada": "guardada", "se_guardaria": "se guardaría",
         "ya_estaba": "ya estaba", "rechazada": "RECHAZADA"}


class Command(BaseCommand):
    help = "Importa lecciones de fotos desde un paquete. Simula por defecto."

    def add_arguments(self, parser):
        parser.add_argument("archivo", help="El paquete. «-» lo lee de la entrada.")
        parser.add_argument("--org", required=True, help="Nombre o id de la empresa.")
        parser.add_argument("--aplicar", action="store_true",
                            help="Sin esto solo simula y no escribe nada.")

    def handle(self, *args, **o):
        from django.db import connection

        from campo import paquete_de_lecciones as PL
        from campo.leccion_de_foto import LeccionDeFoto

        if o["archivo"] == "-":
            entrada = getattr(sys.stdin, "buffer", sys.stdin)
            crudo = entrada.read()
        else:
            try:
                with open(o["archivo"], "rb") as f:
                    crudo = f.read()
            except OSError as e:
                raise CommandError(f"No se pudo leer '{o['archivo']}'.") from e
        try:
            lecciones = PL.leer(crudo)
        except PL.PaqueteInvalido as e:
            raise CommandError(str(e)) from e

        org = empresa(o["org"])
        self.stdout.write(f"Base: {connection.settings_dict.get('NAME')} | empresa: {org.name} "
                          f"| lecciones en el paquete: {len(lecciones)}")
        antes = LeccionDeFoto.objects.filter(org=org, activa=True).count()

        informe = PL.importar(org, lecciones, aplicar=o["aplicar"])
        cuentas: dict = {}
        for fila in informe:
            cuentas[fila["resultado"]] = cuentas.get(fila["resultado"], 0) + 1
            linea = (f"  {fila['tipo']} / {fila['requisito_id']} ({fila['veredicto']}): "
                     f"{_COMO[fila['resultado']]}")
            if fila["resultado"] == PL.RECHAZADA:
                linea += f" — {fila['motivo']}: {fila['detalle']}"
                self.stdout.write(self.style.ERROR(linea))
            else:
                self.stdout.write(linea)

        despues = LeccionDeFoto.objects.filter(org=org, activa=True).count()
        self.stdout.write(f"Vigentes de la empresa: {antes} antes, {despues} después.")
        resumen = ", ".join(f"{_COMO[k]}: {v}" for k, v in sorted(cuentas.items())) or "nada"
        if o["aplicar"]:
            self.stdout.write(self.style.SUCCESS(f"Listo — {resumen}."))
        else:
            self.stdout.write(self.style.WARNING(
                f"SIMULACRO — {resumen}. No se escribió nada: volvé a correrlo con --aplicar."))
