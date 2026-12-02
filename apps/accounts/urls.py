from django.urls import path

from apps.accounts.views import (
    ArtecLoginView,
    ArtecLogoutView,
    home_view,
    participants_directory_stub,
)

app_name = "accounts"

urlpatterns = [
    path("", home_view, name="home"),
    path("connexion/", ArtecLoginView.as_view(), name="login"),
    path("deconnexion/", ArtecLogoutView.as_view(), name="logout"),
    path(
        "properties/<uuid:property_id>/participants/",
        participants_directory_stub,
        name="participants-directory",
    ),
]
