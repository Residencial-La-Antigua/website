from django.conf import settings
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404
from django.views.generic import TemplateView


class AlphaPlaceholderView(LoginRequiredMixin, TemplateView):
    """Landing point for the Mercadito de Vecinos alpha.

    Only reachable via the coded URL in config/urls.py. Checking the
    MERCADITO_ALPHA_ENABLED kill switch before the login check means a
    disabled alpha always 404s, even for a logged-in resident who has the
    link, instead of leaking whether the route exists via a login redirect.
    """

    template_name = "mercadito/alpha_placeholder.html"

    def dispatch(self, request, *args, **kwargs):
        if not settings.MERCADITO_ALPHA_ENABLED:
            raise Http404
        response = super().dispatch(request, *args, **kwargs)
        response["X-Robots-Tag"] = "noindex, nofollow"
        return response
