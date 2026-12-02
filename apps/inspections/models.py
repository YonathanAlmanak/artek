"""Modèles du moteur d'inspections terrain (grilles, visites, observations, transitions et snapshots)."""

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.core.models import TimeStampedModel, VisibilityLevel


class ImmutableInspectionAuditError(PermissionError):
    """Levée lors de toute tentative de modification ou suppression d'une entrée d'audit append-only."""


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
