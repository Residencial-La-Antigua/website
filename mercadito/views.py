from django.conf import settings
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.views import View
from django.views.generic import TemplateView

from .models import FotoAnuncio


class AlphaGatedMixin:
    """Applies the MERCADITO_ALPHA_ENABLED kill switch (see
    config/settings.py) to every mercadito view. Mix this in before
    LoginRequiredMixin so a disabled alpha always 404s, even for a
    logged-in resident, instead of leaking whether the route exists via a
    login redirect. Removed entirely once Mercadito leaves alpha (#89)."""

    def dispatch(self, request, *args, **kwargs):
        if not settings.MERCADITO_ALPHA_ENABLED:
            raise Http404
        response = super().dispatch(request, *args, **kwargs)
        response["X-Robots-Tag"] = "noindex, nofollow"
        return response


class AlphaPlaceholderView(AlphaGatedMixin, LoginRequiredMixin, TemplateView):
    """Landing point for the Mercadito de Vecinos alpha, only reachable via
    the coded URL in config/urls.py."""

    template_name = "mercadito/alpha_placeholder.html"


class FotoAnuncioImageView(AlphaGatedMixin, LoginRequiredMixin, View):
    """Serves an anuncio's photo file.

    Photos are deliberately not exposed under /media/ (see MEDIA_ROOT in
    config/settings.py, and MV3-b's acceptance criteria): this view is the
    only way to fetch one, gated the same way as the rest of the mercadito
    (see MV2-a). It does not restrict by the photo's anuncio's estado or
    ownership — any logged-in resident can view any anuncio's photos, same
    as the public listing/detail pages will."""

    def get(self, request, anuncio_id, pk):
        foto = get_object_or_404(FotoAnuncio, pk=pk, anuncio_id=anuncio_id)
        return FileResponse(foto.imagen.open("rb"))
