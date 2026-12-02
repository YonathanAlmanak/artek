"""Modèles abstraits et énumérations transversales d'ARTEC."""

import uuid

from django.db import models


class UUIDModel(models.Model):
    """Modèle abstrait utilisant un UUID v4 comme clé primaire immuable."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True


class TimeStampedModel(UUIDModel):
    """Modèle abstrait doté d'horodatages automatiques de création et mise à jour."""

    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Créé le")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Mis à jour le")

    class Meta:
        abstract = True


class VisibilityLevel(models.TextChoices):
    """Niveaux de confidentialité appliqués côté serveur."""

    INTERNAL_ONLY = "INTERNAL_ONLY", "Interne Artefact uniquement"
    OWNER_VISIBLE = "OWNER_VISIBLE", "Visible propriétaire"
    CONTRACTOR_SHARED = "CONTRACTOR_SHARED", "Partagé fournisseur assigné"


class GlobalRole(models.TextChoices):
    """Profil principal d'un compte utilisateur."""

    ARTEFACT_ADMIN = "ARTEFACT_ADMIN", "Administrateur Artefact"
    STEWARD = "STEWARD", "Intendant"
    OWNER = "OWNER", "Propriétaire"
    CONTRACTOR = "CONTRACTOR", "Fournisseur / Sous-traitant"


class RoleCode(models.TextChoices):
    """Codes normalisés des rôles attribués par propriété via PropertyMembership."""

    ARTEFACT_ADMIN = "ARTEFACT_ADMIN", "Administrateur Artefact"
    STEWARD_LEAD = "STEWARD_LEAD", "Intendant principal"
    STEWARD_SUPPORT = "STEWARD_SUPPORT", "Intendant adjoint"
    OWNER = "OWNER", "Propriétaire"
    OCCUPANT_READONLY = "OCCUPANT_READONLY", "Occupant (lecture seule)"
    CONTRACTOR = "CONTRACTOR", "Fournisseur / Sous-traitant"
