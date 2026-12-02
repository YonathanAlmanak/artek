"""Services métier d'initialisation des rôles, révocation, anonymisation Loi 25 et cas pilote."""

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import PropertyMembership, Role, User
from apps.accounts.policies import (
    PERM_ASSIGN_CONTRACTOR,
    PERM_CONDUCT_VISIT,
    PERM_EDIT_PROPERTY,
    PERM_MANAGE_PARTICIPANTS,
    PERM_UPLOAD_WORK_REPORT,
    PERM_VALIDATE_VISIT,
    PERM_VIEW_ACCESS_INSTRUCTIONS,
    PERM_VIEW_DOCUMENTS,
    PERM_VIEW_INTERNAL_NOTES,
    PERM_VIEW_PARTICIPANTS,
    PERM_VIEW_PROPERTY,
)
from apps.core.models import GlobalRole, RoleCode
from apps.properties.models import HealthStatus, Property, PropertyStatus, PropertyType

DEFAULT_ROLES_SPEC: list[dict] = [
    {
        "code": RoleCode.ARTEFACT_ADMIN,
        "name": "Administrateur Artefact",
        "permission_codes": [
            PERM_VIEW_PROPERTY,
            PERM_EDIT_PROPERTY,
            PERM_VIEW_INTERNAL_NOTES,
            PERM_VIEW_ACCESS_INSTRUCTIONS,
            PERM_CONDUCT_VISIT,
            PERM_VALIDATE_VISIT,
            PERM_ASSIGN_CONTRACTOR,
            PERM_UPLOAD_WORK_REPORT,
            PERM_VIEW_DOCUMENTS,
            PERM_MANAGE_PARTICIPANTS,
            PERM_VIEW_PARTICIPANTS,
        ],
    },
    {
        "code": RoleCode.STEWARD_LEAD,
        "name": "Intendant principal",
        "permission_codes": [
            PERM_VIEW_PROPERTY,
            PERM_EDIT_PROPERTY,
            PERM_VIEW_INTERNAL_NOTES,
            PERM_VIEW_ACCESS_INSTRUCTIONS,
            PERM_CONDUCT_VISIT,
            PERM_VALIDATE_VISIT,
            PERM_ASSIGN_CONTRACTOR,
            PERM_VIEW_DOCUMENTS,
            PERM_MANAGE_PARTICIPANTS,
            PERM_VIEW_PARTICIPANTS,
        ],
    },
    {
        "code": RoleCode.STEWARD_SUPPORT,
        "name": "Intendant adjoint",
        "permission_codes": [
            PERM_VIEW_PROPERTY,
            PERM_EDIT_PROPERTY,
            PERM_VIEW_INTERNAL_NOTES,
            PERM_VIEW_ACCESS_INSTRUCTIONS,
            PERM_CONDUCT_VISIT,
            PERM_VIEW_DOCUMENTS,
            PERM_VIEW_PARTICIPANTS,
        ],
    },
    {
        "code": RoleCode.OWNER,
        "name": "Propriétaire",
        "permission_codes": [
            PERM_VIEW_PROPERTY,
            PERM_VIEW_ACCESS_INSTRUCTIONS,
            PERM_VIEW_DOCUMENTS,
            PERM_VIEW_PARTICIPANTS,
        ],
    },
    {
        "code": RoleCode.OCCUPANT_READONLY,
        "name": "Occupant (lecture seule)",
        "permission_codes": [
            PERM_VIEW_PROPERTY,
            PERM_VIEW_DOCUMENTS,
            PERM_VIEW_PARTICIPANTS,
        ],
    },
    {
        "code": RoleCode.CONTRACTOR,
        "name": "Fournisseur / Sous-traitant",
        "permission_codes": [
            PERM_UPLOAD_WORK_REPORT,
            PERM_VIEW_DOCUMENTS,
        ],
    },
]


@transaction.atomic
def seed_default_roles() -> dict[str, Role]:
    """Crée ou met à jour de façon idempotente les 6 rôles du référentiel ARTEC."""
    roles: dict[str, Role] = {}
    for spec in DEFAULT_ROLES_SPEC:
        role, _ = Role.objects.update_or_create(
            code=spec["code"],
            defaults={
                "name": spec["name"],
                "permission_codes": spec["permission_codes"],
            },
        )
        roles[role.code] = role
    return roles


@transaction.atomic
def revoke_membership(membership: PropertyMembership) -> PropertyMembership:
    """
    Révoque immédiatement une habilitation sans supprimer les liens historiques.
    Utilisé notamment lors de la fin de mandat d'un fournisseur.
    """
    today = timezone.localdate()
    membership.is_active = False
    if membership.valid_until is None or membership.valid_until > today:
        membership.valid_until = today
    membership.save(update_fields=["is_active", "valid_until", "updated_at"])
    return membership


@transaction.atomic
def revoke_contractor_access(user: User, prop: Property | None = None) -> int:
    """
    Coupe immédiatement les accès d'un fournisseur sur une propriété (ou toutes ses propriétés).
    Si le fournisseur n'a plus aucune habilitation active et a le profil CONTRACTOR,
    désactive également la connexion de son compte tout en préservant son historique.
    """
    qs = PropertyMembership.objects.filter(user=user, is_active=True)
    if prop is not None:
        qs = qs.filter(property=prop)

    revoked_count = 0
    for membership in qs:
        revoke_membership(membership)
        revoked_count += 1

    if user.global_role == GlobalRole.CONTRACTOR:
        still_has_active = PropertyMembership.objects.filter(user=user, is_active=True).exists()
        if not still_has_active and user.is_active:
            user.is_active = False
            user.save(update_fields=["is_active", "updated_at"])

    return revoked_count


@transaction.atomic
def anonymize_user(user: User) -> User:
    """
    Anonymisation Loi 25 non destructive :
    - Supprime les attributs personnels identifiants et révoque toute session/habilitation.
    - Conserve la ligne User (UUID PK) afin que les clés étrangères on_delete=PROTECT
      (visites, observations, interventions, journaux) restent 100 % intègres.
    """
    if user.anonymized_at is not None:
        return user

    for membership in PropertyMembership.objects.filter(user=user, is_active=True):
        revoke_membership(membership)

    user.email = f"anonymized-{user.id}@redacted.local"
    user.first_name = "Ancien"
    user.last_name = "Intervenant"
    user.twenty_contact_id = ""
    user.is_active = False
    user.is_staff = False
    user.is_superuser = False
    user.set_unusable_password()
    user.anonymized_at = timezone.now()
    user.save()
    return user


@transaction.atomic
def seed_pilot_dossier(
    reference_code: str = "P-0001-chalet-pilote",
    property_name: str = "Chalet Pilote",
    municipality: str = "Sainte-Émélie-de-l'Énergie",
    owner_first_name: str = "Camille",
    owner_last_name: str = "Lavoie",
    owner_email: str = "proprietaire@pilot.artec.local",
    steward_first_name: str = "Yonathan",
    steward_last_name: str = "Intendant",
    steward_email: str = "intendant@artec.local",
    contractor_email: str = "partenaire@pilot.artec.local",
    default_password: str = "ArtecPilote2026!",
) -> dict:
    """
    Prépare un dossier pilote en statut ONBOARDING (paramétrable via CLI).
    Respecte la Loi 25 : aucune donnée réelle de client codée en dur dans le dépôt Git.
    """
    roles = seed_default_roles()

    steward, created_steward = User.objects.get_or_create(
        email=steward_email,
        defaults={
            "first_name": steward_first_name,
            "last_name": steward_last_name,
            "global_role": GlobalRole.STEWARD,
            "is_staff": True,
            "is_active": True,
        },
    )
    if created_steward or not steward.password or not steward.has_usable_password():
        steward.set_password(default_password)
        steward.save(update_fields=["password"])

    owner, created_owner = User.objects.get_or_create(
        email=owner_email,
        defaults={
            "first_name": owner_first_name,
            "last_name": owner_last_name,
            "global_role": GlobalRole.OWNER,
            "is_active": True,
        },
    )
    if created_owner or not owner.password or not owner.has_usable_password():
        owner.set_password(default_password)
        owner.save(update_fields=["password"])

    contractor, created_contractor = User.objects.get_or_create(
        email=contractor_email,
        defaults={
            "first_name": "Marc",
            "last_name": "Tremblay (Plomberie)",
            "global_role": GlobalRole.CONTRACTOR,
            "is_active": True,
        },
    )
    if created_contractor or not contractor.password or not contractor.has_usable_password():
        contractor.set_password(default_password)
        contractor.save(update_fields=["password"])

    pilot_property, _ = Property.objects.get_or_create(
        reference_code=reference_code,
        defaults={
            "name": property_name,
            "property_type": PropertyType.CHALET,
            "status": PropertyStatus.ONBOARDING,
            "health_status": HealthStatus.GOOD,
            "address_line1": "À confirmer lors de la première visite BSI",
            "municipality": municipality,
            "active_feature_codes": [],
            "story_roots": "Dossier initialisé avant la première visite BSI.",
            "internal_notes": "Dossier pilote — Première visite BSI à planifier.",
            "nextcloud_root_path": f"/ARTEC/Proprietes/{reference_code}",
        },
    )

    # Habilitations contextuelles de la propriété pilote
    PropertyMembership.objects.get_or_create(
        user=steward,
        property=pilot_property,
        is_active=True,
        defaults={
            "role": roles[RoleCode.STEWARD_LEAD],
            "can_view_financials": True,
            "can_submit_requests": True,
        },
    )
    PropertyMembership.objects.get_or_create(
        user=owner,
        property=pilot_property,
        is_active=True,
        defaults={
            "role": roles[RoleCode.OWNER],
            "can_view_financials": True,
            "can_submit_requests": True,
        },
    )
    PropertyMembership.objects.get_or_create(
        user=contractor,
        property=pilot_property,
        is_active=True,
        defaults={
            "role": roles[RoleCode.CONTRACTOR],
            "can_view_financials": False,
            "can_submit_requests": False,
        },
    )

    return {
        "roles": roles,
        "steward": steward,
        "owner": owner,
        "contractor": contractor,
        "property": pilot_property,
    }
