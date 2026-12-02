"""Administration Django strictement en lecture seule pour ActivityLog."""

from django.contrib import admin

from apps.timeline.models import ActivityLog


@admin.register(ActivityLog)
class ActivityLogAdmin(admin.ModelAdmin):
    list_display = ("occurred_at", "property", "event_type", "visibility", "actor", "summary")
    list_filter = ("event_type", "visibility")
    search_fields = ("summary", "property__reference_code", "target_model")
    readonly_fields = (
        "id",
        "property",
        "actor",
        "event_type",
        "target_model",
        "target_object_id",
        "summary",
        "payload",
        "visibility",
        "occurred_at",
        "created_at",
        "updated_at",
    )
    actions = None

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
