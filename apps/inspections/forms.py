"""Formulaires métier du parcours Visite & BSI (Cycle 3.3C)."""

from django import forms

from apps.inspections.models import VisitType

INPUT_CLS = (
    "w-full rounded-xl border border-sand bg-white px-3.5 py-2.5 text-sm text-graphite "
    "focus:border-forest focus:outline-none"
)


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
