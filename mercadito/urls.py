from django.urls import path

from .views import (
    AlphaPlaceholderView,
    FotoAnuncioImageView,
    PublicarAnuncioView,
)

urlpatterns = [
    path("", AlphaPlaceholderView.as_view(), name="mercadito-alpha"),
    path(
        "anuncios/<int:anuncio_id>/fotos/<int:pk>/",
        FotoAnuncioImageView.as_view(),
        name="foto-anuncio-imagen",
    ),
    path("publicar/", PublicarAnuncioView.as_view(), name="mercadito-publicar"),
]
