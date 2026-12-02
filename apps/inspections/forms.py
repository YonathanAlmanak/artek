"""Formulaires métier du parcours Visite & BSI (Cycle 3.3C)."""

from django import forms

from apps.core.models import VisibilityLevel
from apps.inspections.models import ObservationSeverity, VisitType
from apps.properties.models import Component, Equipment, Property, Space

INPUT_CLS = (
    "w-full rounded-xl border border-sand bg-white px-3.5 py-2.5 text-sm text-graphite "
    "focus:border-forest focus:outline-none"
)
TEXTAREA_CLS = (
    "w-full rounded-xl border border-sand bg-white px-3.5 py-2.5 text-sm text-graphite "
    "focus:border-forest focus:outline-none"
)
INTERNAL_TEXTAREA_CLS = (
    "w-full rounded-xl border border-graphite/30 bg-ivory px-3.5 py-2.5 text-sm text-graphite "
    "focus:border-graphite focus:outline-none"
)

OBSERVATION_VISIBILITY_CHOICES = [
    (VisibilityLevel.OWNER_VISIBLE, "Visible propriétaire (après publication)"),
    (VisibilityLevel.INTERNAL_ONLY, "Interne Artefact uniquement 🔒"),
]

ADHOC_SEVERITY_CHOICES = [
    (ObservationSeverity.RAS, "RAS"),
    (ObservationSeverity.INDICE, "Indice"),
    (ObservationSeverity.DEFECT, "Défectuosité"),
    (ObservationSeverity.SAFETY, "Sécurité"),
]


class VisitCreateForm(forms.Form):
    """Formulaire mobile-first de création / démarrage immédiat d'une visite terrain."""

    visit_type = forms.ChoiceField(
        label="Type de visite",
        choices=VisitType.choices,
        widget=forms.Select(attrs={"class": INPUT_CLS}),
    )
    visit_code = forms.CharField(
        label="Code de visite",
        max_length=32,
        required=False,
        help_text="Laissez vide pour attribuer automatiquement le prochain code séquentiel.",
        widget=forms.TextInput(attrs={"class": INPUT_CLS, "placeholder": "Ex. V-0001"}),
    )
    weather_conditions = forms.CharField(
        label="Conditions météo (optionnel)",
        max_length=120,
        required=False,
        widget=forms.TextInput(
            attrs={"class": INPUT_CLS, "placeholder": "Ex. Ensoleillé, -2 °C, sol sec"}
        ),
    )
    start_immediately = forms.BooleanField(
        label="Démarrer la visite immédiatement sur le terrain",
        required=False,
        initial=True,
        widget=forms.CheckboxInput(attrs={"class": "h-4 w-4 rounded accent-forest"}),
    )

    def clean_visit_code(self) -> str:
        return (self.cleaned_data.get("visit_code") or "").strip()

    def clean_weather_conditions(self) -> str:
        return (self.cleaned_data.get("weather_conditions") or "").strip()


class GridObservationForm(forms.Form):
    """Formulaire mobile-first de saisie/modification d'un point de grille BSI."""

    severity = forms.ChoiceField(
        label="Qualification",
        choices=ObservationSeverity.choices,
    )
    space = forms.ModelChoiceField(
        label="Espace concerné (optionnel)",
        queryset=Space.objects.none(),
        required=False,
        empty_label="— Aucun espace précis —",
        widget=forms.Select(attrs={"class": INPUT_CLS}),
    )
    note = forms.CharField(
        label="Constat factuel (destiné au rapport client)",
        required=False,
        widget=forms.Textarea(
            attrs={
                "class": TEXTAREA_CLS,
                "rows": 3,
                "placeholder": "Décrivez factuellement ce que vous constatez sur place...",
            }
        ),
    )
    recommendation = forms.CharField(
        label="Recommandation (destinée au rapport client)",
        required=False,
        widget=forms.Textarea(
            attrs={
                "class": TEXTAREA_CLS,
                "rows": 2,
                "placeholder": "Action recommandée ou point de suivi (optionnel)...",
            }
        ),
    )
    internal_note = forms.CharField(
        label="Note interne confidentielle Artefact 🔒",
        required=False,
        widget=forms.Textarea(
            attrs={
                "class": INTERNAL_TEXTAREA_CLS,
                "rows": 2,
                "placeholder": "Notes internes jamais visibles du propriétaire ni des fournisseurs...",
            }
        ),
    )
    visibility = forms.ChoiceField(
        label="Visibilité du constat",
        choices=OBSERVATION_VISIBILITY_CHOICES,
        initial=VisibilityLevel.OWNER_VISIBLE,
        required=False,
        widget=forms.Select(attrs={"class": INPUT_CLS}),
    )
    expected_revision = forms.IntegerField(
        required=False,
        min_value=1,
        widget=forms.HiddenInput(),
    )

    def __init__(self, *args, prop: Property, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["space"].queryset = prop.spaces.select_related("building").order_by(
            "building__name", "name"
        )
        self.fields["space"].label_from_instance = (
            lambda s: f"{s.building.name} — {s.name}" if s.building_id else f"Extérieur — {s.name}"
        )

    def clean_visibility(self) -> str:
        return self.cleaned_data.get("visibility") or VisibilityLevel.OWNER_VISIBLE


class AdhocObservationForm(forms.Form):
    """Formulaire d'observation ponctuelle hors code de grille BSI."""

    title = forms.CharField(
        label="Intitulé du constat",
        max_length=150,
        widget=forms.TextInput(
            attrs={"class": INPUT_CLS, "placeholder": "Ex. Suintement sous la soupape du chauffe-eau"}
        ),
    )
    severity = forms.ChoiceField(
        label="Qualification",
        choices=ADHOC_SEVERITY_CHOICES,
        widget=forms.Select(attrs={"class": INPUT_CLS}),
    )
    space = forms.ModelChoiceField(
        label="Espace",
        queryset=Space.objects.none(),
        required=False,
        empty_label="— Choisir un espace —",
        widget=forms.Select(attrs={"class": INPUT_CLS}),
    )
    component = forms.ModelChoiceField(
        label="Composante",
        queryset=Component.objects.none(),
        required=False,
        empty_label="— Choisir une composante —",
        widget=forms.Select(attrs={"class": INPUT_CLS}),
    )
    equipment = forms.ModelChoiceField(
        label="Équipement",
        queryset=Equipment.objects.none(),
        required=False,
        empty_label="— Choisir un équipement —",
        widget=forms.Select(attrs={"class": INPUT_CLS}),
    )
    note = forms.CharField(
        label="Constat factuel (destiné au rapport client)",
        required=False,
        widget=forms.Textarea(
            attrs={
                "class": TEXTAREA_CLS,
                "rows": 3,
                "placeholder": "Décrivez le constat observé...",
            }
        ),
    )
    recommendation = forms.CharField(
        label="Recommandation (destinée au rapport client)",
        required=False,
        widget=forms.Textarea(
            attrs={"class": TEXTAREA_CLS, "rows": 2, "placeholder": "Action recommandée (optionnel)..."}
        ),
    )
    internal_note = forms.CharField(
        label="Note interne confidentielle Artefact 🔒",
        required=False,
        widget=forms.Textarea(
            attrs={
                "class": INTERNAL_TEXTAREA_CLS,
                "rows": 2,
                "placeholder": "Confidentiel Artefact uniquement...",
            }
        ),
    )
    visibility = forms.ChoiceField(
        label="Visibilité du constat",
        choices=OBSERVATION_VISIBILITY_CHOICES,
        initial=VisibilityLevel.OWNER_VISIBLE,
        required=False,
        widget=forms.Select(attrs={"class": INPUT_CLS}),
    )
    expected_revision = forms.IntegerField(
        required=False,
        min_value=1,
        widget=forms.HiddenInput(),
    )

    def __init__(self, *args, prop: Property, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["space"].queryset = prop.spaces.select_related("building").order_by(
            "building__name", "name"
        )
        self.fields["space"].label_from_instance = (
            lambda s: f"{s.building.name} — {s.name}" if s.building_id else f"Extérieur — {s.name}"
        )
        self.fields["component"].queryset = prop.components.filter(is_active=True).order_by("name")
        self.fields["equipment"].queryset = prop.equipments.exclude(
            operational_status="REPLACED"
        ).order_by("name")

    def clean_title(self) -> str:
        value = (self.cleaned_data.get("title") or "").strip()
        if not value:
            raise forms.ValidationError("Veuillez renseigner un intitulé pour ce constat ponctuel.")
        return value

    def clean_visibility(self) -> str:
        return self.cleaned_data.get("visibility") or VisibilityLevel.OWNER_VISIBLE

    def clean(self) -> dict:
        cleaned = super().clean()
        if not any(
            cleaned.get(field_name) is not None for field_name in ("space", "component", "equipment")
        ):
            raise forms.ValidationError(
                "Une observation ponctuelle doit être rattachée à au moins un espace, une composante ou un équipement."
            )
        return cleaned
