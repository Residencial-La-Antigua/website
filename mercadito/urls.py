from django.urls import path

from .views import AlphaPlaceholderView

urlpatterns = [
    path("", AlphaPlaceholderView.as_view(), name="mercadito-alpha"),
]
