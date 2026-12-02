"""Tests automatisés anti-IDOR, cloisonnement par rôle et protection des notes internes."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import PropertyMembership, User
from apps.accounts.services import (
    anonymize_user,
    revoke_contractor_access,
    seed_pilot_dossier,
)
from apps.core.models import GlobalRole, RoleCode
from apps.properties.models import Property

PILOT_PASSWORD = "ArtecPilote2026!"


@pytest.fixture
def pilot_env(db):
    """Prépare un dossier pilote fictif (P-0001), un intendant, un fournisseur et un bien isolé (P-0002)."""
    pilot = seed_pilot_dossier(default_password=PILOT_PASSWORD)
    roles = pilot["roles"]

    other_owner = User.objects.create_user(
        email="autre.client@test.local",
        password=PILOT_PASSWORD,
        first_name="Luc",
        last_name="Bouchard",
        global_role=GlobalRole.OWNER,
    )
    other_property = Property.objects.create(
        reference_code="P-0002-sutton-confidentiel",
        name="Domaine de Sutton",
        address_line1="99 chemin Secret",
        municipality="Sutton",
        access_instructions="Alarme 9876",
        internal_notes="NOTE INTERNE CONFIDENTIELLE P-0002",
    )
    PropertyMembership.objects.create(
        user=other_owner,
        property=other_property,
        role=roles[RoleCode.OWNER],
        can_view_financials=True,
        can_submit_requests=True,
    )

    pilot["property"].access_instructions = "Boîte à clé 4821 derrière le cabanon"
    pilot["property"].internal_notes = "SECRET ARTEFACT P-0001 — NE JAMAIS EXPOSER"
    pilot["property"].save()

    return {
        **pilot,
        "other_owner": other_owner,
        "other_property": other_property,
    }


def test_anonymous_user_redirected_from_protected_urls(client, pilot_env):
    prop = pilot_env["property"]
    for url in [
        reverse("accounts:home"),
        reverse("properties:list"),
        reverse("properties:detail", args=[prop.id]),
        reverse("properties:internal-notes", args=[prop.id]),
        reverse("accounts:participants-directory", args=[prop.id]),
    ]:
        response = client.get(url)
        assert response.status_code == 302
        assert reverse("accounts:login") in response.url


def test_steward_can_access_pilot_property_and_internal_notes(client, pilot_env):
    prop = pilot_env["property"]
    assert client.login(email=pilot_env["steward"].email, password=PILOT_PASSWORD)

    detail_resp = client.get(reverse("properties:detail", args=[prop.id]))
    assert detail_resp.status_code == 200
    assert "SECRET ARTEFACT P-0001" in detail_resp.content.decode()
    assert "Boîte à clé 4821" in detail_resp.content.decode()

    htmx_resp = client.get(
        reverse("properties:internal-notes", args=[prop.id]),
        HTTP_HX_REQUEST="true",
    )
    assert htmx_resp.status_code == 200
    assert "SECRET ARTEFACT P-0001" in htmx_resp.content.decode()


def test_owner_sees_own_property_without_internal_notes_and_cannot_hit_htmx_notes(client, pilot_env):
    prop = pilot_env["property"]
    assert client.login(email=pilot_env["owner"].email, password=PILOT_PASSWORD)

    # Accès légitime à sa propre propriété (propriétaire pilote)
    detail_resp = client.get(reverse("properties:detail", args=[prop.id]))
    body = detail_resp.content.decode()
    assert detail_resp.status_code == 200
    assert "Chalet Pilote" in body
    assert "SECRET ARTEFACT P-0001" not in body

    # Accès direct à l'endpoint HTMX des notes internes -> bloqué 403
    htmx_resp = client.get(
        reverse("properties:internal-notes", args=[prop.id]),
        HTTP_HX_REQUEST="true",
    )
    assert htmx_resp.status_code == 403
    assert "SECRET ARTEFACT P-0001" not in htmx_resp.content.decode()


def test_owner_blocked_from_other_client_property_direct_url_idor(client, pilot_env):
    other_prop = pilot_env["other_property"]
    assert client.login(email=pilot_env["owner"].email, password=PILOT_PASSWORD)

    # Liste des propriétés ne contient que son propre dossier
    list_resp = client.get(reverse("properties:list"))
    list_body = list_resp.content.decode()
    assert list_resp.status_code == 200
    assert "P-0001-chalet-pilote" in list_body
    assert "P-0002-sutton-confidentiel" not in list_body

    # Tentatives d'accès direct par UUID (anti-IDOR)
    assert client.get(reverse("properties:detail", args=[other_prop.id])).status_code == 403
    assert client.get(reverse("properties:internal-notes", args=[other_prop.id])).status_code == 403
    assert client.get(reverse("accounts:participants-directory", args=[other_prop.id])).status_code == 403


def test_contractor_blocked_from_property_directory_detail_notes_and_participants(client, pilot_env):
    prop = pilot_env["property"]
    assert client.login(email=pilot_env["contractor"].email, password=PILOT_PASSWORD)

    # Accueil partenaire autorisé sans fuite d'informations patrimoniales
    home_resp = client.get(reverse("accounts:home"))
    home_body = home_resp.content.decode()
    assert home_resp.status_code == 200
    assert "Portail partenaire restreint" in home_body
    assert "SECRET ARTEFACT P-0001" not in home_body
    assert "Boîte à clé 4821" not in home_body

    # Tous les accès directs URL sur les écrans interdits renvoient 403
    assert client.get(reverse("properties:list")).status_code == 403
    assert client.get(reverse("properties:detail", args=[prop.id])).status_code == 403
    assert client.get(reverse("properties:internal-notes", args=[prop.id])).status_code == 403
    assert client.get(reverse("accounts:participants-directory", args=[prop.id])).status_code == 403


def test_expired_membership_loses_access_immediately(client, pilot_env):
    prop = pilot_env["property"]
    owner = pilot_env["owner"]
    membership = PropertyMembership.objects.get(user=owner, property=prop, is_active=True)
    membership.valid_until = timezone.localdate() - timedelta(days=1)
    membership.save(update_fields=["valid_until"])

    assert client.login(email=owner.email, password=PILOT_PASSWORD)
    assert client.get(reverse("properties:detail", args=[prop.id])).status_code == 403


def test_revoked_and_anonymized_contractor_cannot_login_while_owner_keeps_access(client, pilot_env):
    prop = pilot_env["property"]
    contractor = pilot_env["contractor"]

    # Révocation immédiate
    revoke_contractor_access(contractor, prop)
    assert client.login(email=contractor.email, password=PILOT_PASSWORD) is False

    # Anonymisation Loi 25
    anonymize_user(contractor)
    assert client.login(email=contractor.email, password=PILOT_PASSWORD) is False

    # Le propriétaire et l'intendant gardent un accès intact au dossier
    assert client.login(email=pilot_env["owner"].email, password=PILOT_PASSWORD)
    assert client.get(reverse("properties:detail", args=[prop.id])).status_code == 200

    client.logout()
    assert client.login(email=pilot_env["steward"].email, password=PILOT_PASSWORD)
    assert client.get(reverse("properties:detail", args=[prop.id])).status_code == 200


def test_login_form_post_authenticates_pilot_owner(client, pilot_env):
    resp = client.post(
        reverse("accounts:login"),
        {
            "username": pilot_env["owner"].email,
            "password": PILOT_PASSWORD,
        },
    )
    assert resp.status_code == 302
    assert resp.url == reverse("accounts:home")

    home_resp = client.get(reverse("accounts:home"))
    assert home_resp.status_code == 200
    assert "Camille Lavoie" in home_resp.content.decode()
    assert "Chalet Pilote" in home_resp.content.decode()
