"""Modèles d'authentification, rôles et habilitations contextuelles par propriété."""

from datetime import date

from django.contrib.auth.base_user import BaseUserManager
from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.core.models import GlobalRole, RoleCode, TimeStampedModel


class UserManager(BaseUserManager):
    """Gestionnaire personnalisé utilisant le courriel comme identifiant unique."""

    use_in_migrations = True

    def _create_user(self, email: str, password: str | None, **extra_fields):
        if not email:
            raise ValueError("L'adresse courriel est obligatoire.")
        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_user(self, email: str, password: str | None = None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email: str, password: str | None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("global_role", GlobalRole.ARTEFACT_ADMIN)
        if extra_fields.get("is_staff") is not True:
            raise ValueError("Un superutilisateur doit avoir is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Un superutilisateur doit avoir is_superuser=True.")
        return self._create_user(email, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin, TimeStampedModel):
    """Compte utilisateur ARTEC avec support de l'anonymisation Loi 25."""

    email = models.EmailField(unique=True, verbose_name="Courriel de connexion")
    first_name = models.CharField(max_length=100, verbose_name="Prénom")
    last_name = models.CharField(max_length=100, verbose_name="Nom")
    global_role = models.CharField(
        max_length=20,
        choices=GlobalRole.choices,
        default=GlobalRole.OWNER,
        verbose_name="Profil principal",
    )
    twenty_contact_id = models.CharField(
        max_length=100,
        blank=True,
        verbose_name="ID contact Twenty CRM",
    )
    is_active = models.BooleanField(default=True, verbose_name="Compte actif")
    is_staff = models.BooleanField(default=False, verbose_name="Accès administration Django")
    anonymized_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Date d'anonymisation Loi 25",
    )

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["first_name", "last_name"]

    class Meta:
        verbose_name = "Utilisateur"
        verbose_name_plural = "Utilisateurs"
        ordering = ["last_name", "first_name"]

    def __str__(self) -> str:
        return f"{self.get_full_name()} ({self.email})"

    def get_full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()

    def get_short_name(self) -> str:
        return self.first_name

    @property
    def is_anonymized(self) -> bool:
        return self.anonymized_at is not None


class Role(TimeStampedModel):
    """Référentiel des rôles attribuables sur une propriété."""

    code = models.CharField(
        max_length=30,
        choices=RoleCode.choices,
        unique=True,
        verbose_name="Code du rôle",
    )
    name = models.CharField(max_length=80, verbose_name="Libellé")
    permission_codes = models.JSONField(
        default=list,
        blank=True,
        verbose_name="Capacités atomiques",
    )

    class Meta:
        verbose_name = "Rôle"
        verbose_name_plural = "Rôles"
        ordering = ["code"]

    def __str__(self) -> str:
        return f"{self.name} ({self.code})"

    def has_permission(self, permission_code: str) -> bool:
        return permission_code in (self.permission_codes or [])


class PropertyMembership(TimeStampedModel):
    """Lien d'habilitation contextuel entre un User, une Property et un Role."""

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="property_memberships",
        verbose_name="Utilisateur",
    )
    property = models.ForeignKey(
        "properties.Property",
        on_delete=models.CASCADE,
        related_name="memberships",
        verbose_name="Propriété",
    )
    role = models.ForeignKey(
        Role,
        on_delete=models.PROTECT,
        related_name="memberships",
        verbose_name="Rôle sur la propriété",
    )
    can_view_financials = models.BooleanField(
        default=False,
        verbose_name="Accès aux factures et budgets",
    )
    can_submit_requests = models.BooleanField(
        default=False,
        verbose_name="Peut soumettre des demandes",
    )
    valid_from = models.DateField(null=True, blank=True, verbose_name="Valide à partir du")
    valid_until = models.DateField(null=True, blank=True, verbose_name="Valide jusqu'au")
    is_active = models.BooleanField(default=True, verbose_name="Habilitation active")

    class Meta:
        verbose_name = "Habilitation propriété"
        verbose_name_plural = "Habilitations propriétés"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "property"],
                condition=Q(is_active=True),
                name="uniq_active_membership_per_user_property",
            ),
            models.CheckConstraint(
                condition=Q(valid_until__isnull=True)
                | Q(valid_from__isnull=True)
                | Q(valid_until__gte=F("valid_from")),
                name="membership_valid_dates_order",
            ),
        ]
        indexes = [
            models.Index(fields=["user", "is_active"], name="membership_user_active_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.user.email} → {self.property.reference_code} [{self.role.code}]"

    def is_currently_valid(self, today: date | None = None) -> bool:
        """Vérifie si l'habilitation est active et dans sa fenêtre temporelle."""
        if not self.is_active or not self.user.is_active:
            return False
        ref_date = today or timezone.localdate()
        if self.valid_from and ref_date < self.valid_from:
            return False
        if self.valid_until and ref_date > self.valid_until:
            return False
        return True
