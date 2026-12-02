"""Modèles du moteur d'inspections terrain (grilles, visites, observations, transitions et snapshots)."""

from typing import Any
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.core.models import TimeStampedModel, VisibilityLevel


class ImmutableInspectionAuditError(PermissionError):
    """Levée lors de toute tentative de modification ou suppression d'une entrée d'audit append-only."""


class SyncConflictError(ValidationError):
    """Erreur structurée levée lors d'un conflit de révision ou de synchronisation (aucun écrasement silencieux)."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "SYNC_CONFLICT",
        entity_type: str = "",
        entity_id: str | None = None,
        client_sync_id: UUID | str | None = None,
        expected_revision: int | None = None,
        current_revision: int | None = None,
        server_state: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, code=code)
        self.conflict_code = code
        self.entity_type = entity_type
        self.entity_id = entity_id
        self.client_sync_id = str(client_sync_id) if client_sync_id else None
        self.expected_revision = expected_revision
        self.current_revision = current_revision
        self.server_state = server_state or {}


class AppendOnlyAuditQuerySet(models.QuerySet):
    """QuerySet verrouillant toute mutation ou suppression en masse sur les tables d'audit."""

    def update(self, **kwargs):
        raise ImmutableInspectionAuditError(
            "Cette table d'audit d'inspection est en ajout seul (append-only) : update() est interdit."
        )

    def delete(self):
        raise ImmutableInspectionAuditError(
            "Cette table d'audit d'inspection est en ajout seul (append-only) : delete() est interdit."
        )


class AppendOnlyAuditManager(models.Manager.from_queryset(AppendOnlyAuditQuerySet)):
    """Manager interdisant également bulk_update sur les tables d'audit append-only."""

    def bulk_update(self, objs, fields, batch_size=None):
        raise ImmutableInspectionAuditError(
            "Cette table d'audit d'inspection est en ajout seul (append-only) : bulk_update() est interdit."
        )


class InspectionPointSection(models.TextChoices):
    CORE = "CORE", "Noyau obligatoire (23 points)"
    MODULE = "MODULE", "Module spécifique conditionnel"


class ImplementationWave(models.TextChoices):
    MVP_WAVE_1 = "MVP_WAVE_1", "Vague 1 — Socle MVP actif"
    WAVE_2_PLANNED = "WAVE_2_PLANNED", "Vague 2 — Planifié et documenté"


class InspectionTemplate(TimeStampedModel):
    """Référentiel versionné de grille d'inspection (réutilisable sans altérer les visites passées)."""

    code = models.CharField(max_length=40, verbose_name="Code technique")
    name = models.CharField(max_length=120, verbose_name="Nom du modèle")
    version = models.PositiveSmallIntegerField(default=1, verbose_name="Version")
    description = models.TextField(blank=True, verbose_name="Description")
    is_default = models.BooleanField(default=False, verbose_name="Modèle par défaut")
    is_active = models.BooleanField(default=True, verbose_name="Modèle actif")

    class Meta:
        verbose_name = "Modèle de grille d'inspection"
        verbose_name_plural = "Modèles de grilles d'inspection"
        ordering = ["code", "-version"]
        constraints = [
            models.UniqueConstraint(
                fields=["code", "version"],
                name="uniq_inspection_template_code_version",
            ),
            models.CheckConstraint(
                condition=Q(version__gte=1),
                name="inspection_template_version_gte_1",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.code} v{self.version})"


class InspectionPoint(TimeStampedModel):
    """Point de contrôle configurable (Noyau C01-C23 et Modules D01-D13)."""

    template = models.ForeignKey(
        InspectionTemplate,
        on_delete=models.PROTECT,
        related_name="points",
        verbose_name="Modèle de grille",
    )
    code = models.CharField(max_length=16, verbose_name="Code du point")
    section = models.CharField(
        max_length=20,
        choices=InspectionPointSection.choices,
        default=InspectionPointSection.CORE,
        verbose_name="Section",
    )
    activation_feature_code = models.CharField(
        max_length=16,
        blank=True,
        verbose_name="Code caractéristique d'activation",
        help_text="Correspond à Property.active_feature_codes (vide pour le Noyau CORE).",
    )
    title = models.CharField(max_length=120, verbose_name="Libellé")
    guidance = models.TextField(blank=True, verbose_name="Aide-mémoire terrain")
    default_component_category = models.CharField(
        max_length=40,
        blank=True,
        verbose_name="Catégorie de composante par défaut",
    )
    sort_order = models.PositiveSmallIntegerField(verbose_name="Ordre d'affichage")
    implementation_wave = models.CharField(
        max_length=25,
        choices=ImplementationWave.choices,
        default=ImplementationWave.MVP_WAVE_1,
        verbose_name="Vague d'implémentation",
    )
    is_active = models.BooleanField(default=True, verbose_name="Point actif")

    class Meta:
        verbose_name = "Point d'inspection"
        verbose_name_plural = "Points d'inspection"
        ordering = ["sort_order", "code"]
        constraints = [
            models.UniqueConstraint(
                fields=["template", "code"],
                name="uniq_inspection_point_template_code",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.code} — {self.title}"


class VisitType(models.TextChoices):
    BSI = "BSI", "BSI (Bilan de Santé Initial)"
    REGULAR_MAINTENANCE = "REGULAR_MAINTENANCE", "Entretien régulier"
    SEASONAL_WINTERIZING = "SEASONAL_WINTERIZING", "Fermeture / Hivernage"
    EMERGENCY = "EMERGENCY", "Urgence"
    FOLLOW_UP = "FOLLOW_UP", "Visite de suivi"


class VisitStatus(models.TextChoices):
    PLANNED = "PLANNED", "Planifiée"
    IN_PROGRESS = "IN_PROGRESS", "En cours"
    TO_REVIEW = "TO_REVIEW", "À relire"
    VALIDATED_SHARED = "VALIDATED_SHARED", "Validée et partagée"
    ARCHIVED = "ARCHIVED", "Archivée"


class ObservationSeverity(models.TextChoices):
    RAS = "RAS", "RAS"
    INDICE = "INDICE", "Indice"
    DEFECT = "DEFECT", "Défectuosité"
    SAFETY = "SAFETY", "Sécurité"
    NOT_INSPECTED = "NOT_INSPECTED", "Non inspecté"


class Visit(TimeStampedModel):
    """
    Événement daté de visite terrain rattaché à une propriété et une version de grille.

    Note architecturale (Option B) : Visit.save() verrouille les modifications directes sur une
    visite VALIDATED_SHARED ou ARCHIVED ainsi que les changements de statut hors services contrôlés.
    Les écritures bas niveau (QuerySet.update(), bulk_update(), bulk_create(), SQL brut) contournent
    toutefois save() côté Python ; ce garde-fou applicatif n'est pas une garantie absolue PostgreSQL.
    """

    visit_code = models.CharField(max_length=30, verbose_name="Code visite")
    property = models.ForeignKey(
        "properties.Property",
        on_delete=models.PROTECT,
        related_name="visits",
        verbose_name="Propriété",
    )
    template = models.ForeignKey(
        InspectionTemplate,
        on_delete=models.PROTECT,
        related_name="visits",
        verbose_name="Modèle de grille",
    )
    inspector = models.ForeignKey(
        "accounts.User",
        on_delete=models.PROTECT,
        related_name="conducted_visits",
        verbose_name="Intendant",
    )
    visit_type = models.CharField(
        max_length=25,
        choices=VisitType.choices,
        default=VisitType.BSI,
        verbose_name="Type de visite",
    )
    status = models.CharField(
        max_length=20,
        choices=VisitStatus.choices,
        default=VisitStatus.PLANNED,
        verbose_name="Statut",
    )
    scheduled_at = models.DateTimeField(null=True, blank=True, verbose_name="Planifiée le")
    visited_at = models.DateTimeField(null=True, blank=True, verbose_name="Réalisée le")
    weather_conditions = models.CharField(max_length=200, blank=True, verbose_name="Météo")
    positive_highlights = models.TextField(blank=True, verbose_name="Ce qui va bien")
    owner_summary = models.TextField(blank=True, verbose_name="Résumé propriétaire")
    next_visit_recommendation = models.CharField(
        max_length=255, blank=True, verbose_name="Prochaine visite recommandée"
    )
    internal_notes = models.TextField(blank=True, verbose_name="Notes internes (Confidentiel)")
    published_to_owner_at = models.DateTimeField(
        null=True, blank=True, verbose_name="Publiée au propriétaire le"
    )
    validated_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="validated_visits",
        verbose_name="Validée par",
    )
    validated_at = models.DateTimeField(
        null=True, blank=True, verbose_name="Dernière validation le"
    )
    completeness_snapshot = models.JSONField(
        default=dict, blank=True, verbose_name="Bilan de complétude figé"
    )
    client_sync_id = models.UUIDField(null=True, blank=True, verbose_name="ID synchro client")
    revision = models.PositiveIntegerField(default=1, verbose_name="Révision")

    class Meta:
        verbose_name = "Visite"
        verbose_name_plural = "Visites"
        ordering = ["-visited_at", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["property", "visit_code"],
                name="uniq_visit_property_code",
            ),
            models.UniqueConstraint(
                fields=["client_sync_id"],
                condition=Q(client_sync_id__isnull=False),
                name="uniq_visit_client_sync_id",
            ),
            models.CheckConstraint(
                condition=Q(revision__gte=1),
                name="visit_revision_gte_1",
            ),
            models.CheckConstraint(
                condition=~Q(status=VisitStatus.VALIDATED_SHARED)
                | Q(published_to_owner_at__isnull=False),
                name="visit_validated_requires_published_at",
            ),
            models.CheckConstraint(
                condition=~Q(status__in=[VisitStatus.PLANNED, VisitStatus.IN_PROGRESS])
                | Q(published_to_owner_at__isnull=True),
                name="visit_draft_states_forbid_published_at",
            ),
        ]
        indexes = [
            models.Index(fields=["property", "-visited_at"], name="visit_prop_visited_desc_idx"),
            models.Index(fields=["property", "status"], name="visit_prop_status_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.visit_code} ({self.property.reference_code})"

    def is_published_to_owner(self) -> bool:
        """Une visite n'est visible au propriétaire que si elle a été explicitement publiée."""
        if self.published_to_owner_at is None:
            return False
        if self.status in {VisitStatus.VALIDATED_SHARED, VisitStatus.ARCHIVED}:
            return True
        if self.status == VisitStatus.TO_REVIEW:
            return self.published_snapshots.exists()
        return False

    def _save_from_workflow_transition(self, *args, **kwargs):
        """Point de sauvegarde interne réservé exclusivement aux services de workflow contrôlés."""
        self._workflow_transition_authorized = True
        try:
            return self.save(*args, **kwargs)
        finally:
            self._workflow_transition_authorized = False

    def save(self, *args, **kwargs):
        if not self._state.adding:
            authorized = getattr(self, "_workflow_transition_authorized", False)
            persisted = (
                Visit.objects.filter(pk=self.pk)
                .values("status", "published_to_owner_at")
                .first()
            )
            if persisted is not None:
                current_status = persisted["status"]
                if current_status == VisitStatus.ARCHIVED:
                    raise ValidationError(
                        "Une visite archivée est verrouillée et ne peut plus être modifiée."
                    )
                if current_status == VisitStatus.VALIDATED_SHARED and not authorized:
                    raise ValidationError(
                        "Une visite validée et partagée ne peut pas être modifiée directement : "
                        "utilisez reopen_visit_for_correction()."
                    )
                if current_status != self.status and not authorized:
                    raise ValidationError(
                        "Le statut d'une visite ne peut pas être modifié directement via save() : "
                        "utilisez les services de workflow contrôlés."
                    )
        return super().save(*args, **kwargs)


class Observation(TimeStampedModel):
    """
    Constat horodaté immuable par visite (jamais écrasé par les visites ultérieures).

    Deux catégories distinctes :
    1. Évaluation d'un point de grille (inspection_point renseigné) : autorise NOT_INSPECTED et fige title.
    2. Observation ponctuelle (inspection_point NULL) : interdit NOT_INSPECTED et exige component/equipment/space.

    Note architecturale : les invariants inter-tables (property, template) sont vérifiés dans clean()/save()
    et dans les services dédiés ; les chemins ORM directs bulk_create()/update() ou SQL brut les contournent.
    """

    property = models.ForeignKey(
        "properties.Property",
        on_delete=models.PROTECT,
        related_name="observations",
        verbose_name="Propriété",
    )
    visit = models.ForeignKey(
        Visit,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="observations",
        verbose_name="Visite",
    )
    inspection_point = models.ForeignKey(
        InspectionPoint,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="observations",
        verbose_name="Point de grille",
    )
    component = models.ForeignKey(
        "properties.Component",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="observations",
        verbose_name="Composante",
    )
    equipment = models.ForeignKey(
        "properties.Equipment",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="observations",
        verbose_name="Équipement",
    )
    space = models.ForeignKey(
        "properties.Space",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="observations",
        verbose_name="Espace",
    )
    severity = models.CharField(
        max_length=20,
        choices=ObservationSeverity.choices,
        default=ObservationSeverity.NOT_INSPECTED,
        verbose_name="Constat",
    )
    title = models.CharField(max_length=150, blank=True, verbose_name="Titre")
    note = models.TextField(blank=True, verbose_name="Constat factuel")
    recommendation = models.TextField(blank=True, verbose_name="Recommandation")
    internal_note = models.TextField(blank=True, verbose_name="Note interne (Confidentiel)")
    visibility = models.CharField(
        max_length=25,
        choices=VisibilityLevel.choices,
        default=VisibilityLevel.OWNER_VISIBLE,
        verbose_name="Visibilité",
    )
    observed_at = models.DateTimeField(default=timezone.now, verbose_name="Constaté le")
    author = models.ForeignKey(
        "accounts.User",
        on_delete=models.PROTECT,
        related_name="authored_observations",
        verbose_name="Auteur",
    )
    client_sync_id = models.UUIDField(null=True, blank=True, verbose_name="ID synchro client")
    revision = models.PositiveIntegerField(default=1, verbose_name="Révision")

    class Meta:
        verbose_name = "Observation"
        verbose_name_plural = "Observations"
        ordering = ["-observed_at", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["visit", "inspection_point"],
                condition=Q(
                    visit__isnull=False,
                    inspection_point__isnull=False,
                    component__isnull=True,
                    equipment__isnull=True,
                ),
                name="uniq_grid_observation_per_visit_point",
            ),
            models.UniqueConstraint(
                fields=["client_sync_id"],
                condition=Q(client_sync_id__isnull=False),
                name="uniq_observation_client_sync_id",
            ),
            models.CheckConstraint(
                condition=Q(revision__gte=1),
                name="observation_revision_gte_1",
            ),
            models.CheckConstraint(
                condition=Q(inspection_point__isnull=False)
                | ~Q(severity=ObservationSeverity.NOT_INSPECTED),
                name="obs_adhoc_cannot_be_not_inspected",
            ),
            models.CheckConstraint(
                condition=Q(inspection_point__isnull=False)
                | Q(component__isnull=False)
                | Q(equipment__isnull=False)
                | Q(space__isnull=False),
                name="obs_requires_point_or_target",
            ),
        ]
        indexes = [
            models.Index(
                fields=["property", "inspection_point", "-observed_at"],
                name="obs_prop_point_time_idx",
            ),
            models.Index(
                fields=["property", "severity"],
                condition=Q(
                    severity__in=[ObservationSeverity.DEFECT, ObservationSeverity.SAFETY]
                ),
                name="obs_prop_critical_sev_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"[{self.severity}] {self.title or self.id}"

    def validate_integrity(self) -> None:
        """Valide la catégorie d'observation ainsi que la cohérence inter-propriété et inter-grille."""
        errors: dict[str, list[str]] = {}

        if self.inspection_point_id is None:
            if self.severity == ObservationSeverity.NOT_INSPECTED:
                errors.setdefault("severity", []).append(
                    "Une observation ponctuelle (hors point de grille) ne peut pas avoir le statut Non inspecté."
                )
            if (
                self.component_id is None
                and self.equipment_id is None
                and self.space_id is None
            ):
                errors.setdefault("__all__", []).append(
                    "Une observation ponctuelle doit cibler une composante, un équipement ou un espace."
                )

        if self.visit_id is not None:
            if self.visit.property_id != self.property_id:
                errors.setdefault("visit", []).append(
                    "La visite sélectionnée n'appartient pas à cette propriété."
                )
            if (
                self.inspection_point_id is not None
                and self.inspection_point.template_id != self.visit.template_id
            ):
                errors.setdefault("inspection_point", []).append(
                    "Le point d'inspection n'appartient pas à la version de grille de cette visite."
                )

        if self.component_id is not None and self.component.property_id != self.property_id:
            errors.setdefault("component", []).append(
                "La composante sélectionnée n'appartient pas à cette propriété."
            )
        if self.equipment_id is not None and self.equipment.property_id != self.property_id:
            errors.setdefault("equipment", []).append(
                "L'équipement sélectionné n'appartient pas à cette propriété."
            )
        if self.space_id is not None and self.space.property_id != self.property_id:
            errors.setdefault("space", []).append(
                "L'espace sélectionné n'appartient pas à cette propriété."
            )

        # Verrouillage post-publication / archivage (Option B, applicatif : contournable par update/SQL brut)
        locked_statuses = {VisitStatus.VALIDATED_SHARED, VisitStatus.ARCHIVED}
        if self.visit_id is not None:
            target_visit_status = (
                Visit.objects.filter(pk=self.visit_id)
                .values_list("status", flat=True)
                .first()
            )
            if target_visit_status in locked_statuses:
                errors.setdefault("visit", []).append(
                    "Impossible d'ajouter ou de modifier une observation sur une visite validée ou archivée."
                )

        if not self._state.adding:
            previous_visit_id = (
                Observation.objects.filter(pk=self.pk)
                .values_list("visit_id", flat=True)
                .first()
            )
            if previous_visit_id is not None and previous_visit_id != self.visit_id:
                previous_status = (
                    Visit.objects.filter(pk=previous_visit_id)
                    .values_list("status", flat=True)
                    .first()
                )
                if previous_status in locked_statuses:
                    errors.setdefault("visit", []).append(
                        "Impossible de détacher ou déplacer une observation d'une visite validée ou archivée."
                    )

        if errors:
            raise ValidationError(errors)

    def clean(self) -> None:
        super().clean()
        self.validate_integrity()

    def save(self, *args, **kwargs):
        # Fige le libellé historique uniquement à la création lorsque le titre est vide
        if self._state.adding and not self.title and self.inspection_point_id is not None:
            self.title = self.inspection_point.title
        self.validate_integrity()
        return super().save(*args, **kwargs)


class VisitStatusTransition(TimeStampedModel):
    """
    Journal append-only des transitions de statut d'une visite.
    Immuable côté Django ET côté PostgreSQL (trigger BEFORE UPDATE OR DELETE).
    """

    visit = models.ForeignKey(
        Visit,
        on_delete=models.PROTECT,
        related_name="status_transitions",
        verbose_name="Visite",
    )
    from_status = models.CharField(
        max_length=20,
        choices=VisitStatus.choices,
        verbose_name="Statut précédent",
    )
    to_status = models.CharField(
        max_length=20,
        choices=VisitStatus.choices,
        verbose_name="Nouveau statut",
    )
    actor = models.ForeignKey(
        "accounts.User",
        on_delete=models.PROTECT,
        related_name="visit_transitions",
        verbose_name="Acteur",
    )
    reason = models.TextField(blank=True, verbose_name="Motif")
    visit_revision = models.PositiveIntegerField(verbose_name="Révision visite")
    metadata = models.JSONField(default=dict, blank=True, verbose_name="Métadonnées structurées")
    transitioned_at = models.DateTimeField(default=timezone.now, verbose_name="Transition le")

    objects = AppendOnlyAuditManager()

    class Meta:
        verbose_name = "Transition de statut de visite"
        verbose_name_plural = "Transitions de statut de visites"
        ordering = ["transitioned_at", "created_at"]
        indexes = [
            models.Index(fields=["visit", "-transitioned_at"], name="vtrans_visit_time_desc_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=~Q(from_status=F("to_status")),
                name="vtrans_distinct_statuses",
            ),
            models.CheckConstraint(
                condition=Q(visit_revision__gte=1),
                name="vtrans_revision_gte_1",
            ),
            models.CheckConstraint(
                condition=~Q(
                    from_status=VisitStatus.VALIDATED_SHARED,
                    to_status=VisitStatus.TO_REVIEW,
                )
                | ~Q(reason=""),
                name="vtrans_reopen_requires_reason",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.visit.visit_code}: {self.from_status} -> {self.to_status} (rev {self.visit_revision})"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ImmutableInspectionAuditError(
                "VisitStatusTransition est immuable : impossible de modifier une transition existante."
            )
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ImmutableInspectionAuditError(
            "VisitStatusTransition est immuable : impossible de supprimer une transition existante."
        )


class VisitPublishedSnapshot(TimeStampedModel):
    """
    Instantané immuable d'une version validée et partagée d'une visite.
    Contient exclusivement des champs allow-list partageables (jamais de notes internes)
    et permet au propriétaire de consulter la dernière version publiée pendant toute correction.
    Immuable côté Django ET côté PostgreSQL (trigger BEFORE UPDATE OR DELETE).
    """

    visit = models.ForeignKey(
        Visit,
        on_delete=models.PROTECT,
        related_name="published_snapshots",
        verbose_name="Visite",
    )
    version_number = models.PositiveIntegerField(verbose_name="Version publiée")
    visit_revision = models.PositiveIntegerField(verbose_name="Révision visite")
    published_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.PROTECT,
        related_name="published_visit_snapshots",
        verbose_name="Publiée par",
    )
    published_at = models.DateTimeField(default=timezone.now, verbose_name="Publiée le")
    reason = models.TextField(blank=True, verbose_name="Note / motif de publication")
    visit_payload = models.JSONField(default=dict, verbose_name="Données visite publiées")
    observations_payload = models.JSONField(
        default=list, verbose_name="Observations publiées ordonnées"
    )

    objects = AppendOnlyAuditManager()

    class Meta:
        verbose_name = "Snapshot de visite publiée"
        verbose_name_plural = "Snapshots de visites publiées"
        ordering = ["version_number"]
        indexes = [
            models.Index(fields=["visit", "-version_number"], name="vsnap_visit_ver_desc_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["visit", "version_number"],
                name="uniq_visit_published_snapshot_version",
            ),
            models.CheckConstraint(
                condition=Q(version_number__gte=1),
                name="vsnap_version_gte_1",
            ),
            models.CheckConstraint(
                condition=Q(visit_revision__gte=1),
                name="vsnap_revision_gte_1",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.visit.visit_code} — Snapshot v{self.version_number}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ImmutableInspectionAuditError(
                "VisitPublishedSnapshot est immuable : impossible de modifier un snapshot existant."
            )
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ImmutableInspectionAuditError(
            "VisitPublishedSnapshot est immuable : impossible de supprimer un snapshot existant."
        )


class SyncEntityType(models.TextChoices):
    """Types d'entités pris en charge par l'enveloppe de synchronisation (extensible médias Phase 5)."""

    VISIT = "VISIT", "Visite"
    OBSERVATION = "OBSERVATION", "Observation"
    MEDIA_PHOTO = "MEDIA_PHOTO", "Média — Photo"
    MEDIA_AUDIO = "MEDIA_AUDIO", "Média — Audio"
    MEDIA_VIDEO = "MEDIA_VIDEO", "Média — Vidéo"


class SyncOperationType(models.TextChoices):
    CREATE = "CREATE", "Création"
    UPDATE = "UPDATE", "Mise à jour"


ALLOWED_SYNC_RECEIPT_METADATA_KEYS = frozenset(
    {
        "batch_id",
        "sync_channel",
        "device_platform",
        "media_kind",
        "mime_type",
        "file_size_bytes",
        "source",
    }
)
MAX_SYNC_RECEIPT_METADATA_STR_LENGTH = 120


class SyncOperationReceipt(TimeStampedModel):
    """
    Journal append-only des opérations de synchronisation appliquées (idempotence & audit).
    Immuable côté Django ET côté PostgreSQL (trigger BEFORE UPDATE OR DELETE).
    Conçu pour accueillir les entités texte (Visit, Observation) puis médias (photo, audio, vidéo).

    Règle stricte de confidentialité :
    - `metadata` ne doit contenir que des métadonnées techniques explicitement autorisées
      (ALLOWED_SYNC_RECEIPT_METADATA_KEYS).
    - Il est strictement interdit d'y enregistrer : notes d'inspection, notes internes,
      renseignements personnels, instructions d'accès à une propriété, contenu de photos,
      audio ou vidéo, ou tout contenu métier confidentiel.
    - `payload_sha256` porte sur une représentation canonique de la charge utile sans jamais
      conserver cette charge utile dans le reçu.
    """

    operation_id = models.UUIDField(unique=True, verbose_name="ID d'opération unique")
    client_sync_id = models.UUIDField(
        null=True, blank=True, verbose_name="ID d'entité cliente"
    )
    entity_type = models.CharField(
        max_length=25,
        choices=SyncEntityType.choices,
        verbose_name="Type d'entité",
    )
    operation_type = models.CharField(
        max_length=15,
        choices=SyncOperationType.choices,
        verbose_name="Type d'opération",
    )
    property = models.ForeignKey(
        "properties.Property",
        on_delete=models.PROTECT,
        related_name="sync_operation_receipts",
        verbose_name="Propriété",
    )
    target_object_id = models.UUIDField(verbose_name="Identifiant cible")
    actor = models.ForeignKey(
        "accounts.User",
        on_delete=models.PROTECT,
        related_name="sync_operation_receipts",
        verbose_name="Acteur",
    )
    payload_sha256 = models.CharField(max_length=64, verbose_name="Empreinte SHA-256 canonique")
    expected_revision = models.PositiveIntegerField(
        null=True, blank=True, verbose_name="Révision attendue"
    )
    resulting_revision = models.PositiveIntegerField(verbose_name="Révision résultante")
    client_captured_at = models.DateTimeField(
        null=True, blank=True, verbose_name="Horodatage capture client"
    )
    server_received_at = models.DateTimeField(
        default=timezone.now, verbose_name="Horodatage réception serveur"
    )
    clock_skew_seconds = models.FloatField(
        null=True, blank=True, verbose_name="Écart horloge serveur-client (s)"
    )
    metadata = models.JSONField(default=dict, blank=True, verbose_name="Métadonnées structurées")

    objects = AppendOnlyAuditManager()

    class Meta:
        verbose_name = "Reçu d'opération de synchronisation"
        verbose_name_plural = "Reçus d'opérations de synchronisation"
        ordering = ["-server_received_at", "-created_at"]
        indexes = [
            models.Index(
                fields=["property", "entity_type", "-server_received_at"],
                name="syncrec_prop_ent_time_idx",
            ),
            models.Index(
                fields=["entity_type", "client_sync_id"],
                condition=Q(client_sync_id__isnull=False),
                name="syncrec_ent_client_sync_idx",
            ),
            models.Index(
                fields=["target_object_id", "-server_received_at"],
                name="syncrec_target_time_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(resulting_revision__gte=1),
                name="syncrec_resulting_rev_gte_1",
            ),
            models.CheckConstraint(
                condition=Q(expected_revision__isnull=True) | Q(expected_revision__gte=1),
                name="syncrec_expected_rev_gte_1",
            ),
            models.CheckConstraint(
                condition=Q(payload_sha256__regex=r"^[0-9a-f]{64}$"),
                name="syncrec_payload_sha256_hex64",
            ),
        ]

    def __str__(self) -> str:
        return f"[{self.entity_type}/{self.operation_type}] op={self.operation_id} rev={self.resulting_revision}"

    def validate_metadata(self) -> None:
        """Applique la liste blanche stricte des métadonnées techniques autorisées."""
        if not isinstance(self.metadata, dict):
            raise ValidationError({"metadata": "metadata doit être un dictionnaire JSON."})

        disallowed_keys = set(self.metadata.keys()) - ALLOWED_SYNC_RECEIPT_METADATA_KEYS
        if disallowed_keys:
            raise ValidationError(
                {
                    "metadata": (
                        "Clés metadata interdites dans SyncOperationReceipt "
                        "(seules les métadonnées techniques autorisées sont permises) : "
                        f"{', '.join(sorted(disallowed_keys))}."
                    )
                }
            )

        for key, value in self.metadata.items():
            if value is not None and not isinstance(value, (str, int, float, bool)):
                raise ValidationError(
                    {"metadata": f"La métadonnée technique '{key}' doit être une valeur scalaire."}
                )
            if isinstance(value, str) and len(value) > MAX_SYNC_RECEIPT_METADATA_STR_LENGTH:
                raise ValidationError(
                    {
                        "metadata": (
                            f"La métadonnée technique '{key}' dépasse la longueur maximale autorisée "
                            f"({MAX_SYNC_RECEIPT_METADATA_STR_LENGTH} caractères)."
                        )
                    }
                )

    def clean(self) -> None:
        super().clean()
        self.validate_metadata()

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ImmutableInspectionAuditError(
                "SyncOperationReceipt est immuable : impossible de modifier un reçu existant."
            )
        self.validate_metadata()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ImmutableInspectionAuditError(
            "SyncOperationReceipt est immuable : impossible de supprimer un reçu existant."
        )


class CaptureKind(models.TextChoices):
    PHOTO = "PHOTO", "Photo"
    AUDIO = "AUDIO", "Audio"
    VIDEO = "VIDEO", "Vidéo"
    TEXT = "TEXT", "Texte / Dictée"
    MIXED = "MIXED", "Séquence mixte"


class CaptureStatus(models.TextChoices):
    OPEN = "OPEN", "Libre (à trier)"
    CONTEXTUALIZED = "CONTEXTUALIZED", "Contextualisée"
    LINKED = "LINKED", "Rattachée à une observation"
    ARCHIVED = "ARCHIVED", "Archivée"


class MediaKind(models.TextChoices):
    PHOTO = "PHOTO", "Photo"
    AUDIO = "AUDIO", "Audio"
    VIDEO = "VIDEO", "Vidéo"


class MediaUploadStatus(models.TextChoices):
    INITIATED = "INITIATED", "Initialisé"
    UPLOADING = "UPLOADING", "Transfert en cours"
    UPLOADED_VERIFIED = "UPLOADED_VERIFIED", "Vérifié et archivé"
    FAILED = "FAILED", "Échoué"


class Capture(TimeStampedModel):
    """
    Séquence de capture terrain brute (photo simple/rafale, audio, vidéo, texte ou mixte).

    - Visibilité par défaut strictement INTERNAL_ONLY.
    - Toutes les clés étrangères utilisent on_delete=PROTECT (zéro perte en cascade).
    - Note architecturale : les invariants inter-propriété, inter-version de grille et de
      verrouillage de visite (Option B) sont contrôlés dans validate_integrity()/save() et les
      services ; les contraintes PostgreSQL couvrent PROTECT, client_sync_id unique partiel et
      revision >= 1.
    """

    property = models.ForeignKey(
        "properties.Property",
        on_delete=models.PROTECT,
        related_name="captures",
        verbose_name="Propriété",
    )
    visit = models.ForeignKey(
        Visit,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="captures",
        verbose_name="Visite",
    )
    building = models.ForeignKey(
        "properties.Building",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="captures",
        verbose_name="Bâtiment",
    )
    space = models.ForeignKey(
        "properties.Space",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="captures",
        verbose_name="Espace",
    )
    component = models.ForeignKey(
        "properties.Component",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="captures",
        verbose_name="Composante",
    )
    equipment = models.ForeignKey(
        "properties.Equipment",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="captures",
        verbose_name="Équipement",
    )
    inspection_point = models.ForeignKey(
        InspectionPoint,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="captures",
        verbose_name="Point de grille",
    )
    observation = models.ForeignKey(
        Observation,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="captures",
        verbose_name="Observation",
    )
    captured_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.PROTECT,
        related_name="captures",
        verbose_name="Capturé par",
    )
    capture_kind = models.CharField(
        max_length=15,
        choices=CaptureKind.choices,
        default=CaptureKind.PHOTO,
        verbose_name="Type de capture",
    )
    status = models.CharField(
        max_length=20,
        choices=CaptureStatus.choices,
        default=CaptureStatus.OPEN,
        verbose_name="Statut",
    )
    raw_text = models.TextField(blank=True, verbose_name="Note terrain brute (Confidentiel)")
    visibility = models.CharField(
        max_length=25,
        choices=VisibilityLevel.choices,
        default=VisibilityLevel.INTERNAL_ONLY,
        verbose_name="Visibilité",
    )
    client_captured_at = models.DateTimeField(
        default=timezone.now, verbose_name="Horodatage capture client"
    )
    client_sync_id = models.UUIDField(
        null=True, blank=True, verbose_name="ID synchro client"
    )
    revision = models.PositiveIntegerField(default=1, verbose_name="Révision")

    class Meta:
        verbose_name = "Capture terrain"
        verbose_name_plural = "Captures terrain"
        ordering = ["-client_captured_at", "-created_at"]
        indexes = [
            models.Index(
                fields=["property", "visit", "-client_captured_at"],
                name="cap_prop_visit_time_idx",
            ),
            models.Index(
                fields=["property", "status", "-client_captured_at"],
                name="cap_prop_status_time_idx",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["client_sync_id"],
                condition=Q(client_sync_id__isnull=False),
                name="uniq_capture_client_sync_id",
            ),
            models.CheckConstraint(
                condition=Q(revision__gte=1),
                name="capture_revision_gte_1",
            ),
        ]

    def __str__(self) -> str:
        return f"Capture [{self.capture_kind}/{self.status}] {self.id}"

    def validate_integrity(self) -> None:
        """Valide la cohérence inter-propriété, inter-grille et le verrouillage de visite."""
        errors: dict[str, list[str]] = {}

        if self.visit_id is not None:
            if self.visit.property_id != self.property_id:
                errors.setdefault("visit", []).append(
                    "La visite sélectionnée n'appartient pas à cette propriété."
                )
            if (
                self.inspection_point_id is not None
                and self.inspection_point.template_id != self.visit.template_id
            ):
                errors.setdefault("inspection_point", []).append(
                    "Le point d'inspection n'appartient pas à la version de grille de cette visite."
                )

        if self.building_id is not None and self.building.property_id != self.property_id:
            errors.setdefault("building", []).append(
                "Le bâtiment sélectionné n'appartient pas à cette propriété."
            )
        if self.space_id is not None:
            if self.space.property_id != self.property_id:
                errors.setdefault("space", []).append(
                    "L'espace sélectionné n'appartient pas à cette propriété."
                )
            elif (
                self.building_id is not None
                and self.space.building_id is not None
                and self.space.building_id != self.building_id
            ):
                errors.setdefault("space", []).append(
                    "L'espace sélectionné n'appartient pas au bâtiment indiqué."
                )
        if self.component_id is not None and self.component.property_id != self.property_id:
            errors.setdefault("component", []).append(
                "La composante sélectionnée n'appartient pas à cette propriété."
            )
        if self.equipment_id is not None and self.equipment.property_id != self.property_id:
            errors.setdefault("equipment", []).append(
                "L'équipement sélectionné n'appartient pas à cette propriété."
            )
        if self.observation_id is not None:
            if self.observation.property_id != self.property_id:
                errors.setdefault("observation", []).append(
                    "L'observation sélectionnée n'appartient pas à cette propriété."
                )
            elif (
                self.visit_id is not None
                and self.observation.visit_id is not None
                and self.observation.visit_id != self.visit_id
            ):
                errors.setdefault("observation", []).append(
                    "L'observation sélectionnée appartient à une autre visite."
                )

        # Verrouillage post-publication / archivage (Option B)
        locked_statuses = {VisitStatus.VALIDATED_SHARED, VisitStatus.ARCHIVED}
        if self.visit_id is not None:
            target_visit_status = (
                Visit.objects.filter(pk=self.visit_id)
                .values_list("status", flat=True)
                .first()
            )
            if target_visit_status in locked_statuses:
                errors.setdefault("visit", []).append(
                    "Impossible de créer ou modifier une capture sur une visite validée ou archivée."
                )

        if not self._state.adding:
            previous_visit_id = (
                Capture.objects.filter(pk=self.pk)
                .values_list("visit_id", flat=True)
                .first()
            )
            if previous_visit_id is not None and previous_visit_id != self.visit_id:
                previous_status = (
                    Visit.objects.filter(pk=previous_visit_id)
                    .values_list("status", flat=True)
                    .first()
                )
                if previous_status in locked_statuses:
                    errors.setdefault("visit", []).append(
                        "Impossible de détacher ou déplacer une capture d'une visite validée ou archivée."
                    )

        if errors:
            raise ValidationError(errors)

    def clean(self) -> None:
        super().clean()
        self.validate_integrity()

    def save(self, *args, **kwargs):
        self.validate_integrity()
        return super().save(*args, **kwargs)


class MediaAssetQuerySet(models.QuerySet):
    """QuerySet empêchant la suppression en masse non contrôlée de MediaAsset."""

    def delete(self):
        raise PermissionError(
            "La suppression directe en masse de MediaAsset est interdite : "
            "utilisez le service métier contrôlé delete_media_asset()."
        )


class MediaAssetManager(models.Manager.from_queryset(MediaAssetQuerySet)):
    """Manager dédié aux actifs multimédias."""


class MediaAsset(TimeStampedModel):
    """
    Métadonnées d'un actif binaire terrain stocké hors PostgreSQL (photo, audio, vidéo).

    - Visibilité par défaut strictement INTERNAL_ONLY (opt-in humain explicite requis).
    - Une fois upload_status == UPLOADED_VERIFIED, les champs originaux (original_storage_key,
      storage_backend, sha256, file_size_bytes, upload_status) sont immuables côté Django ET
      côté PostgreSQL (trigger BEFORE UPDATE trg_mediaasset_verified_original_immutable, qui
      empêche également d'effacer ou de raccourcir une période retention_until active).
    - La suppression directe via ORM est interdite, et PostgreSQL applique les triggers
      BEFORE DELETE (trg_mediaasset_verified_controlled_delete) et BEFORE TRUNCATE
      (trg_mediaasset_no_truncate). Le Niveau 1 (GUC SET LOCAL + vérification ActivityLog +
      invariants visite/snapshot/rétention) protège contre les suppressions SQL ordinaires mais
      ne constitue pas une preuve d'identité contre un rôle SQL disposant déjà de privilèges
      étendus ; le cloisonnement des rôles PostgreSQL (Niveau 2) est requis en staging/prod.
    - Les lignes non vérifiées (INITIATED/UPLOADING/FAILED) conservent un traitement distinct
      côté trigger BEFORE DELETE afin de permettre le futur nettoyage d'uploads avortés (3.3B).
    """

    property = models.ForeignKey(
        "properties.Property",
        on_delete=models.PROTECT,
        related_name="media_assets",
        verbose_name="Propriété",
    )
    capture = models.ForeignKey(
        Capture,
        on_delete=models.PROTECT,
        related_name="media_assets",
        verbose_name="Capture",
    )
    uploaded_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.PROTECT,
        related_name="uploaded_media_assets",
        verbose_name="Déposé par",
    )
    media_kind = models.CharField(
        max_length=15,
        choices=MediaKind.choices,
        verbose_name="Type de média",
    )
    upload_status = models.CharField(
        max_length=25,
        choices=MediaUploadStatus.choices,
        default=MediaUploadStatus.INITIATED,
        verbose_name="Statut de transfert",
    )
    visibility = models.CharField(
        max_length=25,
        choices=VisibilityLevel.choices,
        default=VisibilityLevel.INTERNAL_ONLY,
        verbose_name="Visibilité",
    )
    sort_order = models.PositiveIntegerField(default=0, verbose_name="Ordre d'affichage")
    original_filename = models.CharField(max_length=255, verbose_name="Nom de fichier original")
    mime_type = models.CharField(max_length=100, verbose_name="Type MIME validé")
    file_size_bytes = models.PositiveBigIntegerField(verbose_name="Taille (octets)")
    sha256 = models.CharField(
        max_length=64, blank=True, default="", verbose_name="Empreinte SHA-256"
    )
    storage_backend = models.CharField(max_length=50, verbose_name="Backend de stockage")
    original_storage_key = models.CharField(
        max_length=512, verbose_name="Clé interne stockage original"
    )
    thumbnail_storage_key = models.CharField(
        max_length=512, blank=True, default="", verbose_name="Clé interne miniature"
    )
    optimized_storage_key = models.CharField(
        max_length=512, blank=True, default="", verbose_name="Clé interne version web"
    )
    duration_ms = models.PositiveIntegerField(
        null=True, blank=True, verbose_name="Durée (ms)"
    )
    width = models.PositiveIntegerField(null=True, blank=True, verbose_name="Largeur (px)")
    height = models.PositiveIntegerField(null=True, blank=True, verbose_name="Hauteur (px)")
    exif_sanitized = models.BooleanField(default=False, verbose_name="EXIF nettoyé (dérivés)")
    retention_until = models.DateTimeField(
        null=True, blank=True, verbose_name="Rétention minimale jusqu'au"
    )
    client_captured_at = models.DateTimeField(
        default=timezone.now, verbose_name="Horodatage capture client"
    )
    client_sync_id = models.UUIDField(
        null=True, blank=True, verbose_name="ID synchro client"
    )
    revision = models.PositiveIntegerField(default=1, verbose_name="Révision")

    objects = MediaAssetManager()

    class Meta:
        verbose_name = "Actif multimédia"
        verbose_name_plural = "Actifs multimédias"
        ordering = ["sort_order", "created_at", "id"]
        indexes = [
            models.Index(
                fields=["capture", "sort_order", "created_at"],
                name="med_cap_sort_time_idx",
            ),
            models.Index(
                fields=["property", "visibility", "-client_captured_at"],
                name="med_prop_vis_time_idx",
            ),
            models.Index(
                fields=["property", "upload_status"],
                name="med_prop_status_idx",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["client_sync_id"],
                condition=Q(client_sync_id__isnull=False),
                name="uniq_mediaasset_client_sync_id",
            ),
            models.CheckConstraint(
                condition=Q(revision__gte=1),
                name="mediaasset_revision_gte_1",
            ),
            models.CheckConstraint(
                condition=Q(file_size_bytes__gt=0),
                name="mediaasset_file_size_gt_0",
            ),
            models.CheckConstraint(
                condition=~Q(upload_status=MediaUploadStatus.UPLOADED_VERIFIED)
                | Q(sha256__regex=r"^[0-9a-f]{64}$"),
                name="mediaasset_verified_sha256_hex64",
            ),
            models.CheckConstraint(
                condition=~Q(upload_status=MediaUploadStatus.UPLOADED_VERIFIED)
                | ~Q(original_storage_key=""),
                name="mediaasset_verified_requires_storage_key",
            ),
        ]

    def __str__(self) -> str:
        return f"MediaAsset [{self.media_kind}/{self.upload_status}] {self.id}"

    def validate_integrity(self) -> None:
        """Valide la cohérence propriété/capture, le verrouillage de visite et l'immuabilité original."""
        errors: dict[str, list[str]] = {}

        if self.capture_id is not None and self.capture.property_id != self.property_id:
            errors.setdefault("capture", []).append(
                "La capture sélectionnée n'appartient pas à cette propriété."
            )

        if self.file_size_bytes is None or self.file_size_bytes <= 0:
            errors.setdefault("file_size_bytes", []).append(
                "La taille du média doit être strictement positive."
            )

        if self.upload_status == MediaUploadStatus.UPLOADED_VERIFIED:
            if not self.original_storage_key:
                errors.setdefault("original_storage_key", []).append(
                    "Un média vérifié doit référencer une clé de stockage originale."
                )
            if not self.sha256 or len(self.sha256) != 64:
                errors.setdefault("sha256", []).append(
                    "Un média vérifié doit porter une empreinte SHA-256 hexadécimale de 64 caractères."
                )

        # Verrouillage post-publication / archivage (Option B)
        if self.capture_id is not None and self.capture.visit_id is not None:
            target_visit_status = (
                Visit.objects.filter(pk=self.capture.visit_id)
                .values_list("status", flat=True)
                .first()
            )
            if target_visit_status in {VisitStatus.VALIDATED_SHARED, VisitStatus.ARCHIVED}:
                errors.setdefault("capture", []).append(
                    "Impossible d'ajouter ou de modifier un média sur une visite validée ou archivée."
                )

        if not self._state.adding:
            persisted = (
                MediaAsset.objects.filter(pk=self.pk)
                .values(
                    "property_id",
                    "capture_id",
                    "upload_status",
                    "original_storage_key",
                    "storage_backend",
                    "sha256",
                    "file_size_bytes",
                    "retention_until",
                )
                .first()
            )
            if persisted is not None:
                if persisted["property_id"] != self.property_id:
                    errors.setdefault("property", []).append(
                        "Impossible de transférer un MediaAsset vers une autre propriété."
                    )
                if persisted["capture_id"] != self.capture_id:
                    errors.setdefault("capture", []).append(
                        "Impossible de déplacer un MediaAsset existant vers une autre capture."
                    )
                prev_retention = persisted["retention_until"]
                if prev_retention is not None and prev_retention > timezone.now():
                    if self.retention_until is None or self.retention_until < prev_retention:
                        errors.setdefault("retention_until", []).append(
                            "Impossible d'effacer ou de raccourcir retention_until avant son expiration."
                        )
                if persisted["upload_status"] == MediaUploadStatus.UPLOADED_VERIFIED:
                    immutable_fields = (
                        "original_storage_key",
                        "storage_backend",
                        "sha256",
                        "file_size_bytes",
                        "upload_status",
                    )
                    for field_name in immutable_fields:
                        if getattr(self, field_name) != persisted[field_name]:
                            errors.setdefault(field_name, []).append(
                                f"Le champ '{field_name}' est immuable une fois le média vérifié (UPLOADED_VERIFIED)."
                            )

        if errors:
            raise ValidationError(errors)

    def clean(self) -> None:
        super().clean()
        self.validate_integrity()

    def save(self, *args, **kwargs):
        self.validate_integrity()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if not getattr(self, "_authorized_controlled_delete", False):
            raise PermissionError(
                "La suppression directe d'un MediaAsset est interdite : "
                "utilisez le service métier contrôlé delete_media_asset()."
            )
        return super().delete(*args, **kwargs)

    def _delete_from_controlled_service(self):
        """Point d'entrée interne réservé au service delete_media_asset()."""
        self._authorized_controlled_delete = True
        try:
            return super().delete()
        finally:
            self._authorized_controlled_delete = False


class MediaUploadSessionStatus(models.TextChoices):
    INITIATED = "INITIATED", "Initialisée"
    UPLOADING = "UPLOADING", "Transfert en cours"
    COMPLETED = "COMPLETED", "Finalisée et vérifiée"
    FAILED = "FAILED", "Échouée"
    EXPIRED = "EXPIRED", "Expirée"
    ABORTED = "ABORTED", "Annulée"


class MediaUploadSession(TimeStampedModel):
    """
    Session de téléversement binaire résumable en 3 phases (Sous-cycle 3.3B).

    - Suit l'offset exact reçu (bytes_received), la clé temporaire .staging et le SHA-256 attendu.
    - Une seule session active (INITIATED ou UPLOADING) par MediaAsset (contrainte unique partielle).
    - Toutes les relations métier utilisent on_delete=PROTECT.
    """

    property = models.ForeignKey(
        "properties.Property",
        on_delete=models.PROTECT,
        related_name="media_upload_sessions",
        verbose_name="Propriété",
    )
    capture = models.ForeignKey(
        Capture,
        on_delete=models.PROTECT,
        related_name="media_upload_sessions",
        verbose_name="Capture",
    )
    media_asset = models.ForeignKey(
        MediaAsset,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="upload_sessions",
        verbose_name="Actif multimédia",
    )
    initiated_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.PROTECT,
        related_name="media_upload_sessions",
        verbose_name="Initié par",
    )
    status = models.CharField(
        max_length=20,
        choices=MediaUploadSessionStatus.choices,
        default=MediaUploadSessionStatus.INITIATED,
        verbose_name="Statut de session",
    )
    init_operation_id = models.UUIDField(
        unique=True,
        verbose_name="ID d'opération d'initialisation",
    )
    finalize_operation_id = models.UUIDField(
        null=True,
        blank=True,
        unique=True,
        verbose_name="ID d'opération de finalisation",
    )
    client_sync_id = models.UUIDField(
        null=True,
        blank=True,
        verbose_name="ID synchro média client",
    )
    expected_size_bytes = models.PositiveBigIntegerField(verbose_name="Taille attendue (octets)")
    expected_sha256 = models.CharField(max_length=64, verbose_name="SHA-256 attendu")
    chunk_size_bytes = models.PositiveIntegerField(
        default=1024 * 1024, verbose_name="Taille maximale de bloc (octets)"
    )
    bytes_received = models.PositiveBigIntegerField(default=0, verbose_name="Octets reçus")
    chunks_received = models.PositiveIntegerField(default=0, verbose_name="Blocs reçus")
    staging_key = models.CharField(
        max_length=255,
        unique=True,
        verbose_name="Clé temporaire en zone .staging",
    )
    expires_at = models.DateTimeField(verbose_name="Expire le")
    completed_at = models.DateTimeField(null=True, blank=True, verbose_name="Finalisée le")
    failure_code = models.CharField(
        max_length=64, blank=True, default="", verbose_name="Code d'échec"
    )
    failure_reason = models.CharField(
        max_length=255, blank=True, default="", verbose_name="Motif d'échec"
    )
    client_captured_at = models.DateTimeField(
        null=True, blank=True, verbose_name="Horodatage capture client"
    )
    clock_skew_seconds = models.FloatField(
        null=True, blank=True, verbose_name="Écart horloge serveur-client (s)"
    )

    class Meta:
        verbose_name = "Session de téléversement média"
        verbose_name_plural = "Sessions de téléversement média"
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["property", "status", "expires_at"],
                name="mus_prop_status_exp_idx",
            ),
            models.Index(
                fields=["client_sync_id", "status"],
                condition=Q(client_sync_id__isnull=False),
                name="mus_client_sync_status_idx",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["media_asset"],
                condition=Q(
                    media_asset__isnull=False,
                    status__in=[
                        MediaUploadSessionStatus.INITIATED,
                        MediaUploadSessionStatus.UPLOADING,
                    ],
                ),
                name="uniq_active_upload_session_per_media",
            ),
            models.CheckConstraint(
                condition=Q(expected_size_bytes__gt=0),
                name="mus_expected_size_gt_0",
            ),
            models.CheckConstraint(
                condition=Q(chunk_size_bytes__gt=0),
                name="mus_chunk_size_gt_0",
            ),
            models.CheckConstraint(
                condition=Q(bytes_received__lte=models.F("expected_size_bytes")),
                name="mus_bytes_lte_expected",
            ),
            models.CheckConstraint(
                condition=Q(expected_sha256__regex=r"^[0-9a-f]{64}$"),
                name="mus_expected_sha256_hex64",
            ),
        ]

    def __str__(self) -> str:
        return (
            f"MediaUploadSession [{self.status}] {self.id} "
            f"({self.bytes_received}/{self.expected_size_bytes} o)"
        )

    def validate_integrity(self) -> None:
        errors: dict[str, list[str]] = {}

        if self.capture_id is not None and self.capture.property_id != self.property_id:
            errors.setdefault("capture", []).append(
                "La capture de la session n'appartient pas à cette propriété."
            )
        if self.media_asset_id is not None:
            if self.media_asset.property_id != self.property_id:
                errors.setdefault("media_asset", []).append(
                    "Le média de la session n'appartient pas à cette propriété."
                )
            if self.capture_id is not None and self.media_asset.capture_id != self.capture_id:
                errors.setdefault("media_asset", []).append(
                    "Le média de la session n'appartient pas à la capture indiquée."
                )
        if self.expected_size_bytes is None or self.expected_size_bytes <= 0:
            errors.setdefault("expected_size_bytes", []).append(
                "La taille attendue doit être strictement positive."
            )
        if self.bytes_received is not None and self.expected_size_bytes is not None:
            if self.bytes_received > self.expected_size_bytes:
                errors.setdefault("bytes_received", []).append(
                    "bytes_received ne peut pas dépasser expected_size_bytes."
                )
        if not self.expected_sha256 or len(self.expected_sha256) != 64:
            errors.setdefault("expected_sha256", []).append(
                "expected_sha256 doit être une empreinte hexadécimale de 64 caractères."
            )

        if self.status in {
            MediaUploadSessionStatus.INITIATED,
            MediaUploadSessionStatus.UPLOADING,
        }:
            if self.media_asset_id is None:
                errors.setdefault("media_asset", []).append(
                    "Une session de téléversement active doit référencer un MediaAsset."
                )
            if self.capture_id is not None and self.capture.visit_id is not None:
                visit_status = (
                    Visit.objects.filter(pk=self.capture.visit_id)
                    .values_list("status", flat=True)
                    .first()
                )
                if visit_status in {VisitStatus.VALIDATED_SHARED, VisitStatus.ARCHIVED}:
                    errors.setdefault("capture", []).append(
                        "Impossible d'ouvrir ou de poursuivre un téléversement sur une visite validée ou archivée."
                    )

        if errors:
            raise ValidationError(errors)

    def clean(self) -> None:
        super().clean()
        self.validate_integrity()

    def save(self, *args, **kwargs):
        self.validate_integrity()
        return super().save(*args, **kwargs)
