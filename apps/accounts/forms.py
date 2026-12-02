"""Formulaires d'authentification ARTEC."""

from django import forms
from django.contrib.auth.forms import AuthenticationForm


class ArtecAuthenticationForm(AuthenticationForm):
    """Formulaire de connexion par courriel adapté au design system ARTEC."""

    username = forms.EmailField(
        label="Courriel",
        widget=forms.EmailInput(
            attrs={
                "autofocus": True,
                "autocomplete": "email",
                "placeholder": "vous@exemple.com",
                "class": "w-full rounded-lg border border-stone-300 bg-white px-3.5 py-2.5 text-sm text-graphite focus:border-forest focus:outline-none focus:ring-2 focus:ring-forest/20",
            }
        ),
    )
    password = forms.CharField(
        label="Mot de passe",
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "autocomplete": "current-password",
                "placeholder": "••••••••••••",
                "class": "w-full rounded-lg border border-stone-300 bg-white px-3.5 py-2.5 text-sm text-graphite focus:border-forest focus:outline-none focus:ring-2 focus:ring-forest/20",
            }
        ),
    )
