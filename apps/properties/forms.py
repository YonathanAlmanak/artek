"""Formulaires de l'Écran 2 — Propriété (strictement bornés au périmètre de la propriété et du rôle)."""

from django import forms

from apps.properties.catalog import PROPERTY_FEATURES_CATALOG
from apps.properties.models import (
    Building,
    BuildingType,
    ComponentCategory,
    ComponentConditionStatus,
    EquipmentCategory,
    EquipmentStatus,
    Property,
    Space,
    SpaceType,
)

INPUT_CSS = (
    "w-full rounded-lg border border-sand bg-white px-3 py-2 text-sm text-graphite "
    "focus:border-forest focus:outline-none focus:ring-2 focus:ring-forest/15"
)
TEXTAREA_CSS = f"{INPUT_CSS} min-h-[88px]"
SELECT_CSS = INPUT_CSS


class PropertyStoryStewardForm(forms.Form):
    """Édition complète du volet humain (Section A) + consignes d'accès par l'intendant."""

    story_roots = forms.CharField(
        label="Histoire de la maison et racines",
        required=False,
        widget=forms.Textarea(attrs={"class": TEXTAREA_CSS, "rows": 3}),
    )
    owner_attachment_concerns = forms.CharField(
        label="Attachements et préoccupations",
        required=False,
        widget=forms.Textarea(attrs={"class": TEXTAREA_CSS, "rows": 3}),
    )
    owner_dreams_projects = forms.CharField(
        label="Projets et rêves pour le lieu",
        required=False,
        widget=forms.Textarea(attrs={"class": TEXTAREA_CSS, "rows": 3}),
    )
    lifestyle_preferences = forms.CharField(
        label="Façon de vivre et canaux préférés",
        required=False,
        widget=forms.Textarea(attrs={"class": TEXTAREA_CSS, "rows": 2}),
    )
    access_instructions = forms.CharField(
        label="Consignes d'accès (boîte à clé, alarme — Loi 25)",
        required=False,
        widget=forms.Textarea(attrs={"class": TEXTAREA_CSS, "rows": 2}),
    )


class PropertyStoryOwnerForm(forms.Form):
    """Édition restreinte côté Propriétaire : uniquement histoire et projets rêvés (anti mass-assignment)."""

    story_roots = forms.CharField(
        label="L'histoire de votre propriété et vos racines",
        required=False,
        widget=forms.Textarea(attrs={"class": TEXTAREA_CSS, "rows": 3}),
    )
    owner_dreams_projects = forms.CharField(
        label="Vos projets et rêves pour le lieu",
        required=False,
        widget=forms.Textarea(attrs={"class": TEXTAREA_CSS, "rows": 3}),
    )


class BuildingCreateForm(forms.Form):
    name = forms.CharField(
        label="Nom du bâtiment",
        max_length=100,
        widget=forms.TextInput(attrs={"class": INPUT_CSS, "placeholder": "ex. Résidence principale"}),
    )
    building_type = forms.ChoiceField(
        label="Type",
        choices=BuildingType.choices,
        widget=forms.Select(attrs={"class": SELECT_CSS}),
    )
    year_built = forms.IntegerField(
        label="Année de construction",
        required=False,
        min_value=1600,
        max_value=2100,
        widget=forms.NumberInput(attrs={"class": INPUT_CSS, "placeholder": "ex. 1978"}),
    )
    floors_count = forms.IntegerField(
        label="Étages",
        required=False,
        min_value=1,
        max_value=20,
        widget=forms.NumberInput(attrs={"class": INPUT_CSS, "placeholder": "ex. 2"}),
    )
    footprint_sqm = forms.DecimalField(
        label="Surface au sol (m²)",
        required=False,
        min_value=1,
        max_digits=8,
        decimal_places=2,
        widget=forms.NumberInput(attrs={"class": INPUT_CSS, "step": "0.5"}),
    )
    has_basement = forms.BooleanField(label="Sous-sol", required=False)
    has_crawlspace = forms.BooleanField(label="Vide sanitaire", required=False)
    description = forms.CharField(
        label="Description",
        required=False,
        widget=forms.Textarea(attrs={"class": TEXTAREA_CSS, "rows": 2}),
    )


class SpaceCreateForm(forms.Form):
    name = forms.CharField(
        label="Nom de l'espace",
        max_length=100,
        widget=forms.TextInput(attrs={"class": INPUT_CSS, "placeholder": "ex. Vide sanitaire"}),
    )
    space_type = forms.ChoiceField(
        label="Type d'espace",
        choices=SpaceType.choices,
        widget=forms.Select(attrs={"class": SELECT_CSS}),
    )
    building = forms.ModelChoiceField(
        label="Bâtiment (optionnel si extérieur)",
        queryset=Building.objects.none(),
        required=False,
        widget=forms.Select(attrs={"class": SELECT_CSS}),
    )
    parent_space = forms.ModelChoiceField(
        label="Espace parent (optionnel)",
        queryset=Space.objects.none(),
        required=False,
        widget=forms.Select(attrs={"class": SELECT_CSS}),
    )
    floor_level = forms.CharField(
        label="Niveau / Étage",
        max_length=30,
        required=False,
        widget=forms.TextInput(attrs={"class": INPUT_CSS, "placeholder": "ex. SOUS-SOL, RDC"}),
    )
    notes = forms.CharField(
        label="Notes",
        required=False,
        widget=forms.Textarea(attrs={"class": TEXTAREA_CSS, "rows": 2}),
    )

    def __init__(self, *args, prop: Property, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["building"].queryset = Building.objects.filter(property=prop, is_active=True)
        self.fields["parent_space"].queryset = Space.objects.filter(property=prop)


class ComponentCreateForm(forms.Form):
    name = forms.CharField(
        label="Nom de la composante",
        max_length=120,
        widget=forms.TextInput(attrs={"class": INPUT_CSS, "placeholder": "ex. Toiture tôle versant Sud"}),
    )
    category = forms.ChoiceField(
        label="Catégorie",
        choices=ComponentCategory.choices,
        widget=forms.Select(attrs={"class": SELECT_CSS}),
    )
    building = forms.ModelChoiceField(
        label="Bâtiment",
        queryset=Building.objects.none(),
        required=False,
        widget=forms.Select(attrs={"class": SELECT_CSS}),
    )
    space = forms.ModelChoiceField(
        label="Espace",
        queryset=Space.objects.none(),
        required=False,
        widget=forms.Select(attrs={"class": SELECT_CSS}),
    )
    material_specs = forms.CharField(
        label="Matériau / Spécifications",
        max_length=200,
        required=False,
        widget=forms.TextInput(attrs={"class": INPUT_CSS, "placeholder": "ex. Tôle agrafée 26G"}),
    )
    installed_year = forms.IntegerField(
        label="Année de pose",
        required=False,
        min_value=1600,
        max_value=2100,
        widget=forms.NumberInput(attrs={"class": INPUT_CSS}),
    )
    expected_lifespan_years = forms.IntegerField(
        label="Durée de vie (ans)",
        required=False,
        min_value=1,
        max_value=200,
        widget=forms.NumberInput(attrs={"class": INPUT_CSS}),
    )
    condition_status = forms.ChoiceField(
        label="État courant",
        choices=ComponentConditionStatus.choices,
        initial=ComponentConditionStatus.UNKNOWN,
        widget=forms.Select(attrs={"class": SELECT_CSS}),
    )
    linked_point_code = forms.CharField(
        label="Code grille (ex. C07)",
        max_length=16,
        required=False,
        widget=forms.TextInput(attrs={"class": INPUT_CSS, "placeholder": "C07"}),
    )

    def __init__(self, *args, prop: Property, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["building"].queryset = Building.objects.filter(property=prop, is_active=True)
        self.fields["space"].queryset = Space.objects.filter(property=prop)


class EquipmentCreateForm(forms.Form):
    name = forms.CharField(
        label="Nom de l'équipement",
        max_length=120,
        widget=forms.TextInput(attrs={"class": INPUT_CSS, "placeholder": "ex. Chauffe-eau 60 gal"}),
    )
    category = forms.ChoiceField(
        label="Catégorie",
        choices=EquipmentCategory.choices,
        widget=forms.Select(attrs={"class": SELECT_CSS}),
    )
    building = forms.ModelChoiceField(
        label="Bâtiment",
        queryset=Building.objects.none(),
        required=False,
        widget=forms.Select(attrs={"class": SELECT_CSS}),
    )
    space = forms.ModelChoiceField(
        label="Espace",
        queryset=Space.objects.none(),
        required=False,
        widget=forms.Select(attrs={"class": SELECT_CSS}),
    )
    manufacturer = forms.CharField(
        label="Fabricant",
        max_length=80,
        required=False,
        widget=forms.TextInput(attrs={"class": INPUT_CSS}),
    )
    model_number = forms.CharField(
        label="Modèle",
        max_length=80,
        required=False,
        widget=forms.TextInput(attrs={"class": INPUT_CSS}),
    )
    serial_number = forms.CharField(
        label="Numéro de série",
        max_length=80,
        required=False,
        widget=forms.TextInput(attrs={"class": INPUT_CSS}),
    )
    manufactured_date = forms.DateField(
        label="Date de fabrication",
        required=False,
        widget=forms.DateInput(attrs={"class": INPUT_CSS, "type": "date"}),
    )
    installed_date = forms.DateField(
        label="Date d'installation",
        required=False,
        widget=forms.DateInput(attrs={"class": INPUT_CSS, "type": "date"}),
    )
    warranty_expires_at = forms.DateField(
        label="Fin de garantie",
        required=False,
        widget=forms.DateInput(attrs={"class": INPUT_CSS, "type": "date"}),
    )
    maintenance_interval_months = forms.IntegerField(
        label="Intervalle entretien (mois)",
        required=False,
        min_value=1,
        max_value=240,
        widget=forms.NumberInput(attrs={"class": INPUT_CSS, "placeholder": "12"}),
    )
    next_service_due_at = forms.DateField(
        label="Prochain entretien",
        required=False,
        widget=forms.DateInput(attrs={"class": INPUT_CSS, "type": "date"}),
    )
    operational_status = forms.ChoiceField(
        label="État opérationnel",
        choices=EquipmentStatus.choices,
        initial=EquipmentStatus.OPERATIONAL,
        widget=forms.Select(attrs={"class": SELECT_CSS}),
    )

    def __init__(self, *args, prop: Property, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["building"].queryset = Building.objects.filter(property=prop, is_active=True)
        self.fields["space"].queryset = Space.objects.filter(property=prop)


class PropertyProfileFeaturesForm(forms.Form):
    active_feature_codes = forms.MultipleChoiceField(
        label="Caractéristiques actives",
        required=False,
        choices=[(f.code, f"{f.code} — {f.label}") for f in PROPERTY_FEATURES_CATALOG],
        widget=forms.CheckboxSelectMultiple,
    )


class InternalNotesForm(forms.Form):
    internal_notes = forms.CharField(
        label="Notes internes (Confidentiel Artefact)",
        required=False,
        widget=forms.Textarea(attrs={"class": TEXTAREA_CSS, "rows": 5}),
    )
