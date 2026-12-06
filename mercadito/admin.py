from django.contrib import admin
from django.db.models import Count

from .models import Anuncio


@admin.register(Anuncio)
class AnuncioAdmin(admin.ModelAdmin):
    """Read-only moderation list for now (MV6-a); Restaurar/Archivar/
    Eliminar actions and the estado/categoría/Reportado filters are
    MV6-b/c. Reachable only by is_staff, same as the rest of Django
    admin — no extra gating needed here."""

    list_display = (
        "titulo",
        "categoria",
        "proveedor",
        "estado",
        "fecha_vencimiento",
        "num_reportes",
    )
    search_fields = ("titulo", "proveedor__username")

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .annotate(_num_reportes=Count("reportes"))
        )

    @admin.display(description="reportes", ordering="_num_reportes")
    def num_reportes(self, obj):
        return obj._num_reportes
