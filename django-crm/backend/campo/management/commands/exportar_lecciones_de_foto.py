# -*- coding: utf-8 -*-
"""Saca en un paquete las lecciones vigentes de las fotos de una empresa, para
cargarlas en otro Dexter con `importar_lecciones_de_foto`.

    python manage.py exportar_lecciones_de_foto --org rapilink
    python manage.py exportar_lecciones_de_foto --org rapilink --salida lecciones.json
    python manage.py exportar_lecciones_de_foto --org rapilink --tipo traslado_servicio

Ver `campo/paquete_de_lecciones.py`: viaja la regla (de que foto de la
plantilla, hacia donde empuja y la frase) y ningun identificador. SOLO LEE.

EL PAQUETE VA A LA SALIDA NORMAL Y LO DEMAS A LA DE ERRORES: asi se puede
redirigir a un archivo, o a otro comando, sin que se cuele un renglon suelto.
"""
import json

from django.core.management.base import BaseCommand, CommandError


def empresa(nombre):
    """La empresa por nombre o por id, como en los demas comandos de campo."""
    from django.core.exceptions import ValidationError

    from common.models import Org

    org = Org.objects.filter(name__iexact=nombre).first()
    if org is None:
        try:
            org = Org.objects.filter(id=nombre).first()
        except (ValidationError, ValueError):
            org = None
    if org is None:
        raise CommandError(f"No existe la empresa '{nombre}'.")
    return org


class Command(BaseCommand):
    help = "Exporta las lecciones vigentes de las fotos de una empresa. Solo lee."

    def add_arguments(self, parser):
        parser.add_argument("--org", required=True, help="Nombre o id de la empresa.")
        parser.add_argument("--tipo", default="",
                            help="Codigo del tipo de trabajo. Vacio: todos.")
        parser.add_argument("--salida", default="",
                            help="Archivo donde dejar el paquete. Vacio: lo imprime.")

    def handle(self, *args, **o):
        from campo import paquete_de_lecciones as PL

        paquete = PL.exportar(empresa(o["org"]), o["tipo"])
        texto = json.dumps(paquete, ensure_ascii=False, indent=1)
        if o["salida"]:
            with open(o["salida"], "w", encoding="utf-8", newline="\n") as f:
                f.write(texto + "\n")
        else:
            self.stdout.write(texto)
        por_foto: dict = {}
        for leccion in paquete["lecciones"]:
            clave = f"{leccion['tipo']} / {leccion['requisito_id']}"
            por_foto[clave] = por_foto.get(clave, 0) + 1
        for clave, cuantas in sorted(por_foto.items()):
            self.stderr.write(f"  {clave}: {cuantas}")
        self.stderr.write(f"Lecciones en el paquete: {len(paquete['lecciones'])}")
