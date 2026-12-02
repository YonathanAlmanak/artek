"""Routes HTTP du module inspections (3.3B upload/streaming + 3.3C parcours mobile Visite & BSI)."""

from django.urls import path

from apps.inspections.api_views import (
    media_asset_stream_view,
    media_upload_chunk_view,
    media_upload_finalize_view,
    media_upload_init_view,
    media_upload_status_view,
)
from apps.inspections.views import (
    visit_create_view,
    visit_detail_view,
    visit_list_view,
    visit_start_view,
)

app_name = "inspections"

urlpatterns = [
    path(
        "visits/",
        visit_list_view,
        name="visit-list",
    ),
    path(
        "properties/<uuid:property_id>/visits/new/",
        visit_create_view,
        name="visit-create",
    ),
    path(
        "visits/<uuid:visit_id>/",
        visit_detail_view,
        name="visit-detail",
    ),
    path(
        "visits/<uuid:visit_id>/start/",
        visit_start_view,
        name="visit-start",
    ),
    path(
        "api/media/uploads/init/",
        media_upload_init_view,
        name="media-upload-init",
    ),
    path(
        "api/media/uploads/<uuid:session_id>/",
        media_upload_status_view,
        name="media-upload-status",
    ),
    path(
        "api/media/uploads/<uuid:session_id>/chunks/",
        media_upload_chunk_view,
        name="media-upload-chunk",
    ),
    path(
        "api/media/uploads/<uuid:session_id>/finalize/",
        media_upload_finalize_view,
        name="media-upload-finalize",
    ),
    path(
        "media/<uuid:media_asset_id>/stream/",
        media_asset_stream_view,
        name="media-stream",
    ),
]
