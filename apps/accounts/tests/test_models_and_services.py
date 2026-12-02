"""Tests des modèles accounts/properties, contraintes PostgreSQL, révocation et Loi 25."""

from datetime import timedelta

import pytest
from django.db import IntegrityError
from django.utils import timezone

from apps.accounts.models import PropertyMembership, Role, User
from apps.accounts.services import (
    anonymize_user,
    revoke_contractor_access,
    seed_default_roles,
    seed_pilot_dossier,
)
from apps.core.models import GlobalRole, RoleCode
from apps.properties.models import Property, PropertyStatus


@pytest.mark.django_db
def test_seed_default_roles_is_idempotent():
    roles_first = seed_default_roles()
    roles_second = seed_default_roles()

    assert len(roles_first) == 6
    assert len(roles_second) == 6
    assert Role.objects.count() == 6
    assert roles_first[RoleCode.STEWARD_LEAD].has_permission("view_internal_notes")
    assert not roles_first[RoleCode.OWNER].has_permission("view_internal_notes")
    assert not roles_first[RoleCode.CONTRACTOR].has_permission("view_property")


@pytest.mark.django_db
def test_seed_pilot_dossier_prepares_onboarding_dossier():
    pilot = seed_pilot_dossier()
    # Second appel idempotent (ne crée aucun doublon)
    pilot_again = seed_pilot_dossier()

    assert pilot["property"].id == pilot_again["property"].id
    assert pilot["property"].reference_code == "P-0001-chalet-pilote"
    assert pilot["property"].status == PropertyStatus.ONBOARDING
    assert pilot["owner"].first_name == "Camille"
    assert pilot["owner"].last_name == "Lavoie"
    assert pilot["steward"].first_name == "Yonathan"
    assert PropertyMembership.objects.filter(property=pilot["property"], is_active=True).count() == 3


@pytest.mark.django_db
def test_unique_active_membership_constraint_enforced_in_postgres():
    roles = seed_default_roles()
    user = User.objects.create_user(
        email="owner@test.local", first_name="Test", last_name="Owner", global_role=GlobalRole.OWNER
    )
    prop = Property.objects.create(
        reference_code="P-TEST-UNIQ",
        name="Chalet Test",
        address_line1="10 chemin du Lac",
        municipality="Rawdon",
    )
    PropertyMembership.objects.create(user=user, property=prop, role=roles[RoleCode.OWNER])

    with pytest.raises(IntegrityError):
        PropertyMembership.objects.create(
            user=user, property=prop, role=roles[RoleCode.OCCUPANT_READONLY], is_active=True
        )


@pytest.mark.django_db
def test_membership_date_order_check_constraint():
    roles = seed_default_roles()
    user = User.objects.create_user(
        email="dates@test.local", first_name="Date", last_name="Test", global_role=GlobalRole.CONTRACTOR
    )
    prop = Property.objects.create(
        reference_code="P-TEST-DATE",
        name="Chalet Dates",
        address_line1="20 chemin du Lac",
        municipality="Rawdon",
    )
    today = timezone.localdate()

    with pytest.raises(IntegrityError):
        PropertyMembership.objects.create(
            user=user,
            property=prop,
            role=roles[RoleCode.CONTRACTOR],
            valid_from=today,
            valid_until=today - timedelta(days=1),
        )


@pytest.mark.django_db
def test_revoke_contractor_access_disables_access_without_deleting_records():
    pilot = seed_pilot_dossier()
    contractor = pilot["contractor"]
    prop = pilot["property"]

    revoked_count = revoke_contractor_access(contractor, prop)
    contractor.refresh_from_db()
    membership = PropertyMembership.objects.get(user=contractor, property=prop)

    assert revoked_count == 1
    assert not membership.is_active
    assert membership.valid_until == timezone.localdate()
    assert not contractor.is_active
    # La propriété et les enregistrements historiques restent intacts
    assert Property.objects.filter(pk=prop.pk).exists()
    assert PropertyMembership.objects.filter(user=contractor, property=prop).exists()


@pytest.mark.django_db
def test_anonymize_user_loi25_is_non_destructive_and_preserves_uuid_pk():
    pilot = seed_pilot_dossier()
    contractor = pilot["contractor"]
    original_uuid = contractor.id

    anonymized = anonymize_user(contractor)
    anonymized.refresh_from_db()

    assert anonymized.id == original_uuid
    assert anonymized.is_anonymized is True
    assert anonymized.anonymized_at is not None
    assert anonymized.is_active is False
    assert anonymized.email == f"anonymized-{original_uuid}@redacted.local"
    assert anonymized.first_name == "Ancien"
    assert anonymized.last_name == "Intervenant"
    assert anonymized.twenty_contact_id == ""
    assert not anonymized.has_usable_password()
    assert not PropertyMembership.objects.filter(user=anonymized, is_active=True).exists()
    # L'historique de la propriété reste pleinement accessible à l'intendant et au propriétaire
    assert PropertyMembership.objects.filter(
        property=pilot["property"], user=pilot["owner"], is_active=True
    ).exists()
