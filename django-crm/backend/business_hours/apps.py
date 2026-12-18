from django.apps import AppConfig


class BusinessHoursConfig(AppConfig):
    name = "business_hours"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        #  Si una peticion cambia el calendario o un feriado, lo que ya leyo
        #  de el en esa misma peticion se olvida (ver calendar._del_pedido).
        #  'bulk_create' no manda senales: quien lo use llama a
        #  `olvidar_calendarios` a mano (campo/horario_de_cuadrillas.py).
        from django.db.models.signals import post_delete, post_save

        from business_hours.calendar import olvidar_calendarios
        from business_hours.models import BusinessCalendar, BusinessHoliday

        for modelo in (BusinessCalendar, BusinessHoliday):
            for senal in (post_save, post_delete):
                senal.connect(olvidar_calendarios, sender=modelo,
                              dispatch_uid=f"olvidar_calendarios_{modelo.__name__}_{senal}")
