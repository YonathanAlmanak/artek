"""Services d'enregistrement sécurisé dans le journal patrimonial immuable."""

from datetime import datetime
from typing import Any

from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.core.models import VisibilityLevel
from apps.properties.models import Property
from apps.timeline.models import ActivityEventType, ActivityLog


def _validate_target_belongs_to_property(prop: Property, target_object: models.Model) -> None:
    """Empêche de journaliser sur prop un objet appartenant à une autre propriété."""
    if isinstance(target_object, Property):
        if target_object.pk != prop.pk:
            raise ValidationError(
                "Impossible d'associer un événement de cette propriété à une autre propriété."
            )
        return

    if hasattr(target_object, "property_id"):
        if target_object.property_id != prop.pk:
            raise ValidationError(
                "L'objet cible de l'événement n'appartient pas à cette propriété."
            )


@transaction.atomic
def record_activity(
    *,
    prop: Property,
    event_type: str | ActivityEventType,
    target_object: models.Model,
    summary: str,
    actor: User | None = None,
    visibility: str = VisibilityLevel.OWNER_VISIBLE,
    payload: dict[str, Any] | None = None,
    occurred_at: datetime | None = None,
) -> ActivityLog:
    """Ajoute une nouvelle entrée immuable au journal de la propriété."""
    _validate_target_belongs_to_property(prop, target_object)
    return ActivityLog.objects.create(
        property=prop,
        actor=actor,
        event_type=event_type,
        target_model=target_object.__class__.__name__,
        target_object_id=target_object.pk,
        summary=summary,
        payload=payload or {},
        visibility=visibility,
        occurred_at=occurred_at or timezone.now(),
    )
