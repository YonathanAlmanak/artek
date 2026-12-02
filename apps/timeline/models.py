"""Modèle ActivityLog strictement immuable (append-only) pour l'historique patrimonial."""

from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel, VisibilityLevel


class ImmutableActivityLogError(PermissionError):
    """Levée lors de toute tentative de modification ou suppression d'un ActivityLog."""


class ActivityEventType(models.TextChoices):
    PROPERTY_CREATED = "PROPERTY_CREATED", "Propriété initialisée"
    BUILDING_ADDED = "BUILDING_ADDED", "Bâtiment ajouté"
    COMPONENT_ADDED = "COMPONENT_ADDED", "Composante ajoutée"
    EQUIPMENT_ADDED = "EQUIPMENT_ADDED", "Équipement ajouté"
    EQUIPMENT_REPLACED = "EQUIPMENT_REPLACED", "Équipement remplacé"
    VISIT_VALIDATED = "VISIT_VALIDATED", "Visite validée et partagée"
    OBSERVATION_FLAGGED = "OBSERVATION_FLAGGED", "Observation signalée"
    INTERVENTION_CREATED = "INTERVENTION_CREATED", "Intervention créée"
    INTERVENTION_STATUS_CHANGED = "INTERVENTION_STATUS_CHANGED", "Statut d'intervention modifié"
    PROJECT_UPDATED = "PROJECT_UPDATED", "Projet mis à jour"
    DOCUMENT_SHARED = "DOCUMENT_SHARED", "Document partagé"
    OWNER_REQUEST_SUBMITTED = "OWNER_REQUEST_SUBMITTED", "Demande propriétaire soumise"


class ActivityLogQuerySet(models.QuerySet):
    """QuerySet verrouillant toute mutation ou suppression en masse."""

    def update(self, **kwargs):
        raise ImmutableActivityLogError(
            "ActivityLog est en ajout seul (append-only) : update() est interdit."
        )

    def delete(self):
        raise ImmutableActivityLogError(
            "ActivityLog est en ajout seul (append-only) : delete() est interdit."
        )


class ActivityLogManager(models.Manager.from_queryset(ActivityLogQuerySet)):
    """Manager interdisant également bulk_update sur ActivityLog."""

    def bulk_update(self, objs, fields, batch_size=None):
        raise ImmutableActivityLogError(
            "ActivityLog est en ajout seul (append-only) : bulk_update() est interdit."
        )


class ActivityLog(TimeStampedModel):
    """Journal chronologique immuable des événements d'une propriété."""

    property = models.ForeignKey(
        "properties.Property",
        on_delete=models.PROTECT,
        related_name="activity_logs",
        verbose_name="Propriété",
    )
    actor = models.ForeignKey(
        "accounts.User",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="activity_logs",
        verbose_name="Auteur",
    )
    event_type = models.CharField(
        max_length=50,
        choices=ActivityEventType.choices,
        verbose_name="Type d'événement",
    )
    target_model = models.CharField(max_length=50, verbose_name="Modèle cible")
    target_object_id = models.UUIDField(verbose_name="Identifiant cible")
    summary = models.CharField(max_length=255, verbose_name="Résumé")
    payload = models.JSONField(default=dict, blank=True, verbose_name="Détails structurés")
    visibility = models.CharField(
        max_length=25,
        choices=VisibilityLevel.choices,
        default=VisibilityLevel.OWNER_VISIBLE,
        verbose_name="Visibilité",
    )
    occurred_at = models.DateTimeField(default=timezone.now, verbose_name="Survenu le")

    objects = ActivityLogManager()

    class Meta:
        verbose_name = "Événement patrimonial"
        verbose_name_plural = "Journal patrimonial"
        ordering = ["-occurred_at", "-created_at"]
        indexes = [
            models.Index(
                fields=["property", "visibility", "-occurred_at"],
                name="activity_prop_vis_time_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"[{self.event_type}] {self.summary}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ImmutableActivityLogError(
                "ActivityLog est immuable : impossible de modifier une entrée existante."
            )
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ImmutableActivityLogError(
            "ActivityLog est immuable : impossible de supprimer une entrée existante."
        )
