from django.urls import path

from .views import (
    ArchivarAnuncioView,
    DetalleAnuncioView,
    EditarAnuncioView,
    FotoAnuncioImageView,
    ListadoAnunciosView,
    MisAnunciosView,
    PublicarAnuncioView,
    ReactivarAnuncioView,
    ReportarAnuncioView,
    VerificarAnuncioView,
)

urlpatterns = [
    path("", ListadoAnunciosView.as_view(), name="mercadito-listado"),
    path(
        "mis-anuncios/",
        MisAnunciosView.as_view(),
        name="mercadito-mis-anuncios",
    ),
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
    path(
        "anuncios/<int:pk>/editar/",
        EditarAnuncioView.as_view(),
        name="mercadito-editar",
    ),
    path(
        "anuncios/<int:pk>/archivar/",
        ArchivarAnuncioView.as_view(),
        name="mercadito-archivar",
    ),
    path(
        "anuncios/<int:pk>/reactivar/",
        ReactivarAnuncioView.as_view(),
        name="mercadito-reactivar",
    ),
    path(
        "anuncios/<int:pk>/verificar/",
        VerificarAnuncioView.as_view(),
        name="mercadito-verificar",
    ),
    path("publicar/", PublicarAnuncioView.as_view(), name="mercadito-publicar"),
]
