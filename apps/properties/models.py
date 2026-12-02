"""Modèle socle Property (centre de gravité patrimonial d'ARTEC)."""

from django.contrib.postgres.indexes import GinIndex
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q

from apps.core.models import TimeStampedModel


class PropertyType(models.TextChoices):
    CHALET = "CHALET", "Chalet"
    RESIDENCE = "RESIDENCE", "Résidence"
    DOMAINE = "DOMAINE", "Domaine"
    IMMEUBLE = "IMMEUBLE", "Immeuble"
    TERRAIN = "TERRAIN", "Terrain"


class PropertyStatus(models.TextChoices):
    ONBOARDING = "ONBOARDING", "Prise en charge (BSI à venir)"
    ACTIVE = "ACTIVE", "Actif"
    SUSPENDED = "SUSPENDED", "Suspendu"
    ARCHIVED = "ARCHIVED", "Archivé"


class HealthStatus(models.TextChoices):
    GOOD = "GOOD", "Sain"
    WATCH = "WATCH", "À surveiller"
    ACTION_REQUIRED = "ACTION_REQUIRED", "Actions requises"
    CRITICAL = "CRITICAL", "Critique"


class Property(TimeStampedModel):
    """Objet permanent représentant une propriété et son dossier patrimonial vivant."""

    reference_code = models.CharField(
        max_length=64,
        unique=True,
        verbose_name="Code de référence",
        help_text="Code patrimonial stable (ex. P-0001-chalet-ste-emelie).",
    )
    name = models.CharField(max_length=150, verbose_name="Nom du lieu")
    property_type = models.CharField(
        max_length=30,
        choices=PropertyType.choices,
        default=PropertyType.CHALET,
        verbose_name="Type de propriété",
    )
    status = models.CharField(
        max_length=20,
        choices=PropertyStatus.choices,
        default=PropertyStatus.ONBOARDING,
        verbose_name="Statut du dossier",
    )
    address_line1 = models.CharField(max_length=200, verbose_name="Adresse civique")
    municipality = models.CharField(max_length=100, verbose_name="Municipalité / MRC")
    postal_code = models.CharField(max_length=20, blank=True, verbose_name="Code postal")
    latitude = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True, verbose_name="Latitude"
    )
    longitude = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True, verbose_name="Longitude"
    )
    construction_year = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="Année de construction"
    )

    # Profil d'aiguillage technique (codes D01..D13)
    active_feature_codes = models.JSONField(
        default=list,
        blank=True,
        verbose_name="Caractéristiques actives (D01-D13)",
    )

    # Volet humain (Section A — La Rencontre)
    story_roots = models.TextField(blank=True, verbose_name="Histoire et racines du lieu")
    owner_attachment_concerns = models.TextField(
        blank=True, verbose_name="Attachements et préoccupations"
    )
    owner_dreams_projects = models.TextField(blank=True, verbose_name="Projets et rêves")
    lifestyle_preferences = models.TextField(
        blank=True, verbose_name="Mode de vie et canaux préférés"
    )

    # Sécurité d'accès & confidentialité
    access_instructions = models.TextField(
        blank=True,
        verbose_name="Consignes d'accès (Loi 25)",
        help_text="Jamais exposé directement aux fournisseurs hors consigne de mission bornée.",
    )
    internal_notes = models.TextField(
        blank=True,
        verbose_name="Notes internes (Confidentiel Artefact)",
    )

    health_status = models.CharField(
        max_length=20,
        choices=HealthStatus.choices,
        default=HealthStatus.GOOD,
        verbose_name="État général",
    )

    # Références externes (Loi 25 : aucune coordonnée PII commerciale dupliquée)
    nextcloud_root_path = models.CharField(
        max_length=255, blank=True, verbose_name="Chemin racine Nextcloud"
    )
    twenty_deal_or_account_id = models.CharField(
        max_length=100, blank=True, verbose_name="ID dossier Twenty CRM"
    )

    class Meta:
        verbose_name = "Propriété"
        verbose_name_plural = "Propriétés"
        ordering = ["reference_code"]
        indexes = [
            GinIndex(fields=["active_feature_codes"], name="prop_feature_codes_gin"),
            models.Index(fields=["status", "health_status"], name="prop_status_health_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.reference_code} — {self.name}"


class BuildingType(models.TextChoices):
    MAIN_HOUSE = "MAIN_HOUSE", "Résidence principale"
    GUEST_HOUSE = "GUEST_HOUSE", "Maison d'invités"
    GARAGE = "GARAGE", "Garage"
    BARN = "BARN", "Grange"
    SHED = "SHED", "Cabanon / Remise"
    BOATHOUSE = "BOATHOUSE", "Hangar à bateaux"
    OTHER = "OTHER", "Autre bâtiment"


class Building(TimeStampedModel):
    """Structure physique bâtie rattachée de manière permanente à une propriété."""

    property = models.ForeignKey(
        Property,
        on_delete=models.PROTECT,
        related_name="buildings",
        verbose_name="Propriété",
    )
    name = models.CharField(max_length=100, verbose_name="Nom du bâtiment")
    building_type = models.CharField(
        max_length=30,
        choices=BuildingType.choices,
        default=BuildingType.MAIN_HOUSE,
        verbose_name="Type de bâtiment",
    )
    year_built = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="Année de construction"
    )
    floors_count = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="Nombre d'étages"
    )
    has_basement = models.BooleanField(default=False, verbose_name="Sous-sol présent")
    has_crawlspace = models.BooleanField(default=False, verbose_name="Vide sanitaire présent")
    footprint_sqm = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name="Surface au sol (m²)",
    )
    description = models.TextField(blank=True, verbose_name="Description")
    is_active = models.BooleanField(default=True, verbose_name="Bâtiment actif")

    class Meta:
        verbose_name = "Bâtiment"
        verbose_name_plural = "Bâtiments"
        ordering = ["name"]
        constraints = [
            models.CheckConstraint(
                condition=Q(footprint_sqm__isnull=True) | Q(footprint_sqm__gt=0),
                name="building_footprint_positive",
            ),
            models.CheckConstraint(
                condition=Q(floors_count__isnull=True) | Q(floors_count__gte=1),
                name="building_floors_gte_1",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.property.reference_code})"


class SpaceType(models.TextChoices):
    INTERIOR_ROOM = "INTERIOR_ROOM", "Pièce intérieure"
    ATTIC = "ATTIC", "Entretoit"
    BASEMENT = "BASEMENT", "Sous-sol"
    CRAWLSPACE = "CRAWLSPACE", "Vide sanitaire"
    UTILITY_ROOM = "UTILITY_ROOM", "Salle mécanique"
    EXTERIOR_ZONE = "EXTERIOR_ZONE", "Zone extérieure / Terrain"
    ROOF_ZONE = "ROOF_ZONE", "Zone toiture"


class Space(TimeStampedModel):
    """Espace intérieur, volume technique ou zone extérieure d'une propriété."""

    property = models.ForeignKey(
        Property,
        on_delete=models.PROTECT,
        related_name="spaces",
        verbose_name="Propriété",
    )
    building = models.ForeignKey(
        Building,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="spaces",
        verbose_name="Bâtiment",
    )
    parent_space = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="child_spaces",
        verbose_name="Espace parent",
    )
    name = models.CharField(max_length=100, verbose_name="Nom de l'espace")
    space_type = models.CharField(
        max_length=30,
        choices=SpaceType.choices,
        default=SpaceType.INTERIOR_ROOM,
        verbose_name="Type d'espace",
    )
    floor_level = models.CharField(max_length=30, blank=True, verbose_name="Niveau / Étage")
    notes = models.TextField(blank=True, verbose_name="Notes")

    class Meta:
        verbose_name = "Espace"
        verbose_name_plural = "Espaces"
        ordering = ["name"]
        constraints = [
            models.CheckConstraint(
                condition=Q(parent_space__isnull=True) | ~Q(parent_space=F("id")),
                name="space_no_self_parent",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.property.reference_code})"

    def _check_same_property(
        self, errors: dict[str, list[str]], field_name: str, related_obj, message: str
    ) -> None:
        if related_obj is not None and related_obj.property_id != self.property_id:
            errors.setdefault(field_name, []).append(message)

    def validate_cross_property_integrity(self) -> None:
        """Empêche tout rattachement inter-propriété, inter-bâtiment ou auto-référentiel."""
        errors: dict[str, list[str]] = {}

        if self.building_id is not None:
            self._check_same_property(
                errors,
                "building",
                self.building,
                "Le bâtiment sélectionné n'appartient pas à cette propriété.",
            )

        if self.parent_space_id is not None:
            if self.parent_space_id == self.id:
                errors.setdefault("parent_space", []).append(
                    "Un espace ne peut pas être son propre parent."
                )
            else:
                self._check_same_property(
                    errors,
                    "parent_space",
                    self.parent_space,
                    "L'espace parent sélectionné n'appartient pas à cette propriété.",
                )
                if (
                    self.parent_space.property_id == self.property_id
                    and self.parent_space.building_id != self.building_id
                ):
                    errors.setdefault("parent_space", []).append(
                        "L'espace parent doit appartenir au même bâtiment (ou à la même zone extérieure)."
                    )

        if errors:
            raise ValidationError(errors)

    def clean(self) -> None:
        super().clean()
        self.validate_cross_property_integrity()

    def save(self, *args, **kwargs):
        self.validate_cross_property_integrity()
        return super().save(*args, **kwargs)


def _validate_building_and_space_ownership(
    property_id,
    building: "Building | None",
    space: "Space | None",
    errors: dict[str, list[str]],
) -> None:
    """Vérifie qu'un bâtiment et/ou un espace appartiennent bien à la même propriété (et au même bâtiment)."""
    if building is not None and building.property_id != property_id:
        errors.setdefault("building", []).append(
            "Le bâtiment sélectionné n'appartient pas à cette propriété."
        )
    if space is not None:
        if space.property_id != property_id:
            errors.setdefault("space", []).append(
                "L'espace sélectionné n'appartient pas à cette propriété."
            )
        elif building is not None and space.building_id != building.id:
            errors.setdefault("space", []).append(
                "L'espace sélectionné n'appartient pas au bâtiment indiqué."
            )


class ComponentCategory(models.TextChoices):
    ROOFING = "ROOFING", "Toiture"
    SIDING = "SIDING", "Revêtement extérieur"
    FOUNDATION = "FOUNDATION", "Fondation"
    WINDOWS_DOORS = "WINDOWS_DOORS", "Portes et fenêtres"
    BALCONY_DECK = "BALCONY_DECK", "Balcons et galeries"
    DRAINAGE = "DRAINAGE", "Drainage du terrain"
    INSULATION = "INSULATION", "Isolation et ventilation"
    STRUCTURE = "STRUCTURE", "Structure"
    PLUMBING_LINES = "PLUMBING_LINES", "Tuyauterie et plomberie"
    ELECTRICAL_DISTRIBUTION = "ELECTRICAL_DISTRIBUTION", "Distribution électrique"


class ComponentConditionStatus(models.TextChoices):
    GOOD = "GOOD", "Bon état"
    FAIR = "FAIR", "État satisfaisant"
    WORN = "WORN", "Usé / À suivre"
    CRITICAL = "CRITICAL", "Critique"
    UNKNOWN = "UNKNOWN", "Non évalué"


class Component(TimeStampedModel):
    """Composante physique durable du bâtiment suivie dans le temps."""

    property = models.ForeignKey(
        Property,
        on_delete=models.PROTECT,
        related_name="components",
        verbose_name="Propriété",
    )
    building = models.ForeignKey(
        Building,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="components",
        verbose_name="Bâtiment",
    )
    space = models.ForeignKey(
        Space,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="components",
        verbose_name="Espace",
    )
    category = models.CharField(
        max_length=40,
        choices=ComponentCategory.choices,
        verbose_name="Catégorie",
    )
    name = models.CharField(max_length=120, verbose_name="Nom de la composante")
    material_specs = models.CharField(max_length=200, blank=True, verbose_name="Matériau / Spécifications")
    installed_year = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="Année de pose / réfection"
    )
    expected_lifespan_years = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="Durée de vie estimée (ans)"
    )
    condition_status = models.CharField(
        max_length=20,
        choices=ComponentConditionStatus.choices,
        default=ComponentConditionStatus.UNKNOWN,
        verbose_name="État courant",
    )
    linked_point_code = models.CharField(
        max_length=16, blank=True, verbose_name="Code grille associé"
    )
    is_active = models.BooleanField(default=True, verbose_name="Composante active")

    class Meta:
        verbose_name = "Composante"
        verbose_name_plural = "Composantes"
        ordering = ["category", "name"]
        constraints = [
            models.CheckConstraint(
                condition=Q(expected_lifespan_years__isnull=True)
                | Q(expected_lifespan_years__gte=1),
                name="component_lifespan_gte_1",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.property.reference_code})"

    def validate_cross_property_integrity(self) -> None:
        errors: dict[str, list[str]] = {}
        _validate_building_and_space_ownership(
            self.property_id,
            self.building if self.building_id is not None else None,
            self.space if self.space_id is not None else None,
            errors,
        )
        if errors:
            raise ValidationError(errors)

    def clean(self) -> None:
        super().clean()
        self.validate_cross_property_integrity()

    def save(self, *args, **kwargs):
        self.validate_cross_property_integrity()
        return super().save(*args, **kwargs)


class EquipmentCategory(models.TextChoices):
    WATER_HEATER = "WATER_HEATER", "Chauffe-eau"
    SUMP_PUMP = "SUMP_PUMP", "Pompe de puisard"
    HEATING = "HEATING", "Chauffage principal"
    HEAT_PUMP = "HEAT_PUMP", "Thermopompe"
    WOOD_STOVE = "WOOD_STOVE", "Poêle / Foyer au bois"
    HRV_VENTILATION = "HRV_VENTILATION", "Ventilation / VRC"
    ELECTRICAL_PANEL = "ELECTRICAL_PANEL", "Panneau électrique"
    WELL_SYSTEM = "WELL_SYSTEM", "Système de puits"
    SEPTIC_SYSTEM = "SEPTIC_SYSTEM", "Installation septique"
    POOL_SPA = "POOL_SPA", "Piscine / Spa"
    SMOKE_CO_ALARM = "SMOKE_CO_ALARM", "Avertisseurs fumée / CO"


class EquipmentStatus(models.TextChoices):
    OPERATIONAL = "OPERATIONAL", "Opérationnel"
    WATCH = "WATCH", "À surveiller"
    FAULTY = "FAULTY", "Défectueux"
    OUT_OF_SERVICE = "OUT_OF_SERVICE", "Hors service"
    REPLACED = "REPLACED", "Remplacé"


class Equipment(TimeStampedModel):
    """Système ou appareil technique doté de son propre cycle de vie et d'entretien."""

    property = models.ForeignKey(
        Property,
        on_delete=models.PROTECT,
        related_name="equipments",
        verbose_name="Propriété",
    )
    building = models.ForeignKey(
        Building,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="equipments",
        verbose_name="Bâtiment",
    )
    space = models.ForeignKey(
        Space,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="equipments",
        verbose_name="Espace",
    )
    category = models.CharField(
        max_length=40,
        choices=EquipmentCategory.choices,
        verbose_name="Catégorie",
    )
    name = models.CharField(max_length=120, verbose_name="Nom de l'équipement")
    manufacturer = models.CharField(max_length=80, blank=True, verbose_name="Fabricant")
    model_number = models.CharField(max_length=80, blank=True, verbose_name="Modèle")
    serial_number = models.CharField(max_length=80, blank=True, verbose_name="Numéro de série")
    manufactured_date = models.DateField(null=True, blank=True, verbose_name="Date de fabrication")
    installed_date = models.DateField(null=True, blank=True, verbose_name="Date d'installation")
    warranty_expires_at = models.DateField(null=True, blank=True, verbose_name="Fin de garantie")
    maintenance_interval_months = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="Intervalle d'entretien (mois)"
    )
    next_service_due_at = models.DateField(
        null=True, blank=True, verbose_name="Prochain entretien prévu"
    )
    operational_status = models.CharField(
        max_length=20,
        choices=EquipmentStatus.choices,
        default=EquipmentStatus.OPERATIONAL,
        verbose_name="État opérationnel",
    )
    replaced_by = models.OneToOneField(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="replaces",
        verbose_name="Remplacé par",
    )

    class Meta:
        verbose_name = "Équipement"
        verbose_name_plural = "Équipements"
        ordering = ["category", "name"]
        constraints = [
            models.CheckConstraint(
                condition=Q(maintenance_interval_months__isnull=True)
                | Q(maintenance_interval_months__gte=1),
                name="equipment_maintenance_interval_gte_1",
            ),
            models.CheckConstraint(
                condition=Q(replaced_by__isnull=True) | ~Q(replaced_by=F("id")),
                name="equipment_no_self_replacement",
            ),
        ]
        indexes = [
            models.Index(
                fields=["property", "next_service_due_at"],
                condition=~Q(operational_status=EquipmentStatus.REPLACED),
                name="equip_prop_next_service_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.property.reference_code})"

    def validate_cross_property_integrity(self) -> None:
        errors: dict[str, list[str]] = {}
        _validate_building_and_space_ownership(
            self.property_id,
            self.building if self.building_id is not None else None,
            self.space if self.space_id is not None else None,
            errors,
        )
        if self.replaced_by_id is not None:
            if self.replaced_by_id == self.id:
                errors.setdefault("replaced_by", []).append(
                    "Un équipement ne peut pas se remplacer lui-même."
                )
            elif self.replaced_by.property_id != self.property_id:
                errors.setdefault("replaced_by", []).append(
                    "L'équipement de remplacement doit appartenir à la même propriété."
                )
        if errors:
            raise ValidationError(errors)

    def clean(self) -> None:
        super().clean()
        self.validate_cross_property_integrity()

    def save(self, *args, **kwargs):
        self.validate_cross_property_integrity()
        return super().save(*args, **kwargs)
