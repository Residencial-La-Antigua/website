from django.urls import path

from .views import (
    DetalleAnuncioView,
    FotoAnuncioImageView,
    ListadoAnunciosView,
    PublicarAnuncioView,
    ReportarAnuncioView,
)

urlpatterns = [
    path("", ListadoAnunciosView.as_view(), name="mercadito-listado"),
    path(
        "anuncios/<int:pk>/",
        DetalleAnuncioView.as_view(),
        name="mercadito-detalle",
    ),
    path(
        "anuncios/<int:anuncio_id>/fotos/<int:pk>/",
        FotoAnuncioImageView.as_view(),
        name="foto-anuncio-imagen",
    ),
    path(
        "anuncios/<int:pk>/reportar/",
        ReportarAnuncioView.as_view(),
        name="mercadito-reportar",
    ),
    path("publicar/", PublicarAnuncioView.as_view(), name="mercadito-publicar"),
]
