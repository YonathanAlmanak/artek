"""Interface d'administration Django pour Property, Building, Space, Component et Equipment."""

from django.contrib import admin

from apps.properties.models import Building, Component, Equipment, Property, Space


@admin.register(Property)
class PropertyAdmin(admin.ModelAdmin):
    list_display = ("reference_code", "name", "municipality", "property_type", "status", "health_status")
    list_filter = ("status", "health_status", "property_type")
    search_fields = ("reference_code", "name", "municipality")
    readonly_fields = ("created_at", "updated_at")


@admin.register(Building)
class BuildingAdmin(admin.ModelAdmin):
    list_display = ("name", "property", "building_type", "year_built", "is_active")
    list_filter = ("building_type", "is_active", "has_basement", "has_crawlspace")
    search_fields = ("name", "property__reference_code", "property__name")
    readonly_fields = ("created_at", "updated_at")


@admin.register(Space)
class SpaceAdmin(admin.ModelAdmin):
    list_display = ("name", "property", "building", "parent_space", "space_type", "floor_level")
    list_filter = ("space_type",)
    search_fields = ("name", "property__reference_code", "building__name")
    readonly_fields = ("created_at", "updated_at")


@admin.register(Component)
class ComponentAdmin(admin.ModelAdmin):
    list_display = ("name", "property", "building", "category", "condition_status", "is_active")
    list_filter = ("category", "condition_status", "is_active")
    search_fields = ("name", "property__reference_code", "linked_point_code")
    readonly_fields = ("created_at", "updated_at")


@admin.register(Equipment)
class EquipmentAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "property",
        "category",
        "operational_status",
        "next_service_due_at",
        "replaced_by",
    )
    list_filter = ("category", "operational_status")
    search_fields = ("name", "manufacturer", "model_number", "serial_number", "property__reference_code")
    readonly_fields = ("created_at", "updated_at")
