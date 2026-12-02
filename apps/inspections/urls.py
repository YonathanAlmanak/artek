"""Routes HTTP du module inspections (Cycle 3.3B : upload binaire résumable et proxy streaming)."""

from django.urls import path

from apps.inspections.api_views import (
    media_asset_stream_view,
    media_upload_chunk_view,
    media_upload_finalize_view,
    media_upload_init_view,
    media_upload_status_view,
)

app_name = "inspections"

urlpatterns = [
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
