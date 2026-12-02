"""URLs principales d'ARTEC."""

from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("apps.accounts.urls")),
    path("", include("apps.properties.urls")),
    path("", include("apps.inspections.urls")),
]
