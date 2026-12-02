from django.urls import path

from apps.properties.views import (
    property_detail_view,
    property_internal_notes_partial,
    property_list_view,
)

app_name = "properties"

urlpatterns = [
    path("properties/", property_list_view, name="list"),
    path("properties/<uuid:property_id>/", property_detail_view, name="detail"),
    path(
        "properties/<uuid:property_id>/internal-notes/",
        property_internal_notes_partial,
        name="internal-notes",
    ),
]
