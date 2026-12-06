from django.urls import path

from .views import (
    FotoAnuncioImageView,
    ListadoAnunciosView,
    PublicarAnuncioView,
)

urlpatterns = [
    path("", ListadoAnunciosView.as_view(), name="mercadito-listado"),
    path(
        "anuncios/<int:anuncio_id>/fotos/<int:pk>/",
        FotoAnuncioImageView.as_view(),
        name="foto-anuncio-imagen",
    ),
    path("publicar/", PublicarAnuncioView.as_view(), name="mercadito-publicar"),
]
