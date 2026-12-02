from django.urls import path

from apps.properties.views import (
    building_create_view,
    component_create_view,
    equipment_create_view,
    property_detail_view,
    property_internal_notes_partial,
    property_list_view,
    property_profile_update_view,
    property_story_update_view,
    property_tab_view,
    space_create_view,
)

app_name = "properties"

urlpatterns = [
    path("properties/", property_list_view, name="list"),
    path("properties/<uuid:property_id>/", property_detail_view, name="detail"),
    path("properties/<uuid:property_id>/tabs/<str:tab_name>/", property_tab_view, name="tab"),
    path("properties/<uuid:property_id>/story/", property_story_update_view, name="story-update"),
    path("properties/<uuid:property_id>/buildings/add/", building_create_view, name="building-add"),
    path("properties/<uuid:property_id>/spaces/add/", space_create_view, name="space-add"),
    path("properties/<uuid:property_id>/components/add/", component_create_view, name="component-add"),
    path("properties/<uuid:property_id>/equipments/add/", equipment_create_view, name="equipment-add"),
    path("properties/<uuid:property_id>/profile/", property_profile_update_view, name="profile-update"),
    path(
        "properties/<uuid:property_id>/internal-notes/",
        property_internal_notes_partial,
        name="internal-notes",
    ),
]
