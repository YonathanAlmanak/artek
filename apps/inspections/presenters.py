"""Projections UI réutilisables pour l'affichage des visites (strictement basées sur policies.py)."""

from typing import Any

from apps.accounts.models import User
from apps.inspections.models import ObservationSeverity, VisitStatus, VisitType
from apps.inspections.policies import serialize_visit_for_user, visit_queryset_for_user
from apps.properties.models import Property

VISIT_TYPE_LABELS: dict[str, str] = dict(VisitType.choices)
VISIT_STATUS_LABELS: dict[str, str] = dict(VisitStatus.choices)
SEVERITY_LABELS: dict[str, str] = dict(ObservationSeverity.choices)


def enrich_visit_for_ui(serialized: dict[str, Any], prop: Property) -> dict[str, Any]:
    """Enrichit une projection allow-list serialize_visit_for_user() avec les libellés d'affichage."""
    expected_count = serialized.get("expected_points_count", 0)
    unrecorded_count = serialized.get("unrecorded_points_count", 0)
    recorded_count = max(expected_count - unrecorded_count, 0)
    return {
        **serialized,
        "property_name": prop.name,
        "property_reference_code": prop.reference_code,
        "property_municipality": prop.municipality,
        "visit_type_display": VISIT_TYPE_LABELS.get(serialized["visit_type"], serialized["visit_type"]),
        "status_display": VISIT_STATUS_LABELS.get(serialized["status"], serialized["status"]),
        "recorded_points_count": recorded_count,
    }


def list_authorized_visit_summaries(user: User, prop: Property) -> list[dict[str, Any]]:
    """Retourne les visites autorisées d'une propriété enrichies pour l'UI (allow-list serveur)."""
    return [
        enrich_visit_for_ui(serialize_visit_for_user(user, visit), prop)
        for visit in visit_queryset_for_user(user, prop)
    ]
