"""Interface d'administration Django pour les grilles et points d'inspection."""

from django.contrib import admin

from apps.inspections.models import (
    Capture,
    InspectionPoint,
    InspectionTemplate,
    MediaAsset,
    MediaUploadSession,
    Observation,
    SyncOperationReceipt,
    Visit,
    VisitPublishedSnapshot,
    VisitStatusTransition,
)


class InspectionPointInline(admin.TabularInline):
    model = InspectionPoint
    extra = 0
    fields = ("sort_order", "code", "section", "title", "implementation_wave", "is_active")
    ordering = ("sort_order", "code")


@admin.register(InspectionTemplate)
class InspectionTemplateAdmin(admin.ModelAdmin):
    list_display = ("code", "version", "name", "is_default", "is_active", "updated_at")
    list_filter = ("is_default", "is_active")
    search_fields = ("code", "name")
    readonly_fields = ("created_at", "updated_at")
    inlines = [InspectionPointInline]


@admin.register(InspectionPoint)
class InspectionPointAdmin(admin.ModelAdmin):
    list_display = (
        "code",
        "title",
        "template",
        "section",
        "activation_feature_code",
        "implementation_wave",
        "is_active",
        "sort_order",
    )
    list_filter = ("template", "section", "implementation_wave", "is_active")
    search_fields = ("code", "title", "guidance")
    ordering = ("template", "sort_order", "code")
    readonly_fields = ("created_at", "updated_at")


@admin.register(Visit)
class VisitAdmin(admin.ModelAdmin):
    list_display = ("visit_code", "property", "visit_type", "status", "inspector", "visited_at", "published_to_owner_at")
    list_filter = ("visit_type", "status")
    search_fields = ("visit_code", "property__reference_code", "property__name")
    readonly_fields = ("created_at", "updated_at")


@admin.register(Observation)
class ObservationAdmin(admin.ModelAdmin):
    list_display = ("title", "property", "visit", "inspection_point", "severity", "visibility", "observed_at")
    list_filter = ("severity", "visibility")
    search_fields = ("title", "note", "property__reference_code")
    readonly_fields = ("created_at", "updated_at")


class AppendOnlyAdminMixin:
    """Admin strictement en lecture seule pour les tables d'audit append-only."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(VisitStatusTransition)
class VisitStatusTransitionAdmin(AppendOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("visit", "from_status", "to_status", "actor", "visit_revision", "transitioned_at")
    list_filter = ("from_status", "to_status")
    search_fields = ("visit__visit_code", "reason")
    readonly_fields = (
        "visit",
        "from_status",
        "to_status",
        "actor",
        "reason",
        "visit_revision",
        "metadata",
        "transitioned_at",
        "created_at",
        "updated_at",
    )


@admin.register(VisitPublishedSnapshot)
class VisitPublishedSnapshotAdmin(AppendOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("visit", "version_number", "visit_revision", "published_by", "published_at")
    search_fields = ("visit__visit_code", "reason")
    readonly_fields = (
        "visit",
        "version_number",
        "visit_revision",
        "published_by",
        "published_at",
        "reason",
        "visit_payload",
        "observations_payload",
        "created_at",
        "updated_at",
    )


@admin.register(SyncOperationReceipt)
class SyncOperationReceiptAdmin(AppendOnlyAdminMixin, admin.ModelAdmin):
    list_display = (
        "operation_id",
        "entity_type",
        "operation_type",
        "property",
        "actor",
        "expected_revision",
        "resulting_revision",
        "server_received_at",
    )
    list_filter = ("entity_type", "operation_type")
    search_fields = ("operation_id", "client_sync_id", "target_object_id", "property__reference_code")
    readonly_fields = (
        "operation_id",
        "client_sync_id",
        "entity_type",
        "operation_type",
        "property",
        "target_object_id",
        "actor",
        "payload_sha256",
        "expected_revision",
        "resulting_revision",
        "client_captured_at",
        "server_received_at",
        "clock_skew_seconds",
        "metadata",
        "created_at",
        "updated_at",
    )


@admin.register(Capture)
class CaptureAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "property",
        "visit",
        "capture_kind",
        "status",
        "visibility",
        "captured_by",
        "client_captured_at",
    )
    list_filter = ("capture_kind", "status", "visibility")
    search_fields = ("property__reference_code", "visit__visit_code")
    readonly_fields = ("created_at", "updated_at")


@admin.register(MediaAsset)
class MediaAssetAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "property",
        "capture",
        "media_kind",
        "upload_status",
        "visibility",
        "file_size_bytes",
        "sort_order",
        "client_captured_at",
    )
    list_filter = ("media_kind", "upload_status", "visibility", "storage_backend")
    search_fields = ("original_filename", "sha256", "property__reference_code")
    readonly_fields = (
        "original_storage_key",
        "storage_backend",
        "sha256",
        "file_size_bytes",
        "upload_status",
        "created_at",
        "updated_at",
    )

    def has_delete_permission(self, request, obj=None):
        """La suppression d'un MediaAsset passe exclusivement par delete_media_asset()."""
        return False


@admin.register(MediaUploadSession)
class MediaUploadSessionAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "property",
        "media_asset",
        "status",
        "bytes_received",
        "expected_size_bytes",
        "chunks_received",
        "expires_at",
    )
    list_filter = ("status",)
    search_fields = ("id", "staging_key", "expected_sha256", "property__reference_code")
    readonly_fields = (
        "init_operation_id",
        "finalize_operation_id",
        "client_sync_id",
        "expected_size_bytes",
        "expected_sha256",
        "chunk_size_bytes",
        "bytes_received",
        "chunks_received",
        "staging_key",
        "completed_at",
        "failure_code",
        "failure_reason",
        "client_captured_at",
        "clock_skew_seconds",
        "created_at",
        "updated_at",
    )
