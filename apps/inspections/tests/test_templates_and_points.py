"""Tests TDD Cycle 3.1 — InspectionTemplate, InspectionPoint (23 pts + 6 MVP / 7 Vague 2) et aiguillage."""

import pytest
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError

from apps.inspections.models import (
    ImplementationWave,
    InspectionPoint,
    InspectionPointSection,
    InspectionTemplate,
)
from apps.inspections.services import active_points_for_property, seed_artec_standard_template
from apps.properties.models import Property


@pytest.mark.django_db
def test_seed_artec_standard_template_loads_23_core_and_13_modules_with_6_active_mvp():
    template = seed_artec_standard_template()
    # Second appel idempotent (ne crée aucun doublon)
    template_again = seed_artec_standard_template()

    assert template.id == template_again.id
    assert template.code == "ARTEFACT_STANDARD"
    assert template.version == 1
    assert template.is_default is True
    assert template.is_active is True

    core_points = list(
        template.points.filter(section=InspectionPointSection.CORE).order_by("sort_order")
    )
    assert len(core_points) == 23
    assert [p.code for p in core_points] == [f"C{i:02d}" for i in range(1, 24)]
    assert all(p.is_active for p in core_points)
    assert all(p.implementation_wave == ImplementationWave.MVP_WAVE_1 for p in core_points)
    assert all(p.activation_feature_code == "" for p in core_points)

    # 13 modules versionnés : 6 actifs MVP (Vague 1) + 7 documentés planifiés (Vague 2)
    module_points = list(
        template.points.filter(section=InspectionPointSection.MODULE).order_by("sort_order")
    )
    assert len(module_points) == 13
    assert [p.code for p in module_points] == [f"D{i:02d}" for i in range(1, 14)]

    mvp_modules = [p for p in module_points if p.implementation_wave == ImplementationWave.MVP_WAVE_1]
    wave2_modules = [
        p for p in module_points if p.implementation_wave == ImplementationWave.WAVE_2_PLANNED
    ]
    assert [p.code for p in mvp_modules] == ["D01", "D02", "D03", "D07", "D10", "D13"]
    assert all(p.is_active is True for p in mvp_modules)
    assert [p.code for p in wave2_modules] == ["D04", "D05", "D06", "D08", "D09", "D11", "D12"]
    assert all(p.is_active is False for p in wave2_modules)
    assert all(p.activation_feature_code == p.code for p in module_points)


@pytest.mark.django_db
def test_active_points_for_property_filters_modules_by_property_profile_and_wave():
    template = seed_artec_standard_template()
    prop = Property.objects.create(
        reference_code="P-TEST-INSP-31",
        name="Chalet Hiverné",
        address_line1="15 chemin du Nord",
        municipality="Sainte-Émélie-de-l'Énergie",
        # D01, D07, D10 sont MVP actifs ; D06 (thermopompe) est Vague 2 planifiée (inactif au MVP)
        active_feature_codes=["D01", "D06", "D07", "D10"],
    )

    points = list(active_points_for_property(template=template, prop=prop))
    codes = [p.code for p in points]

    assert len(codes) == 26  # 23 CORE + 3 modules MVP actifs (D01, D07, D10)
    assert codes[:23] == [f"C{i:02d}" for i in range(1, 24)]
    assert codes[23:] == ["D01", "D07", "D10"]
    assert "D06" not in codes  # Vague 2 non active tant qu'elle n'est pas activée dans le template
    assert "D02" not in codes  # Non cochée sur la propriété


@pytest.mark.django_db
def test_template_versioning_unique_constraints_and_protect_in_postgres():
    t_v1 = seed_artec_standard_template()

    # Une v2 du même code est autorisée sans altérer la v1
    t_v2 = InspectionTemplate.objects.create(
        code="ARTEFACT_STANDARD",
        name="Grille Artefact Standard v2",
        version=2,
        is_default=False,
        is_active=True,
    )
    assert t_v2.version == 2

    # Doublon (code, version) interdit par PostgreSQL
    with pytest.raises(IntegrityError), transaction.atomic():
        InspectionTemplate.objects.create(
            code="ARTEFACT_STANDARD",
            name="Doublon v1",
            version=1,
        )

    # Doublon (template, code) sur InspectionPoint interdit par PostgreSQL
    with pytest.raises(IntegrityError), transaction.atomic():
        InspectionPoint.objects.create(
            template=t_v1,
            code="C01",
            section=InspectionPointSection.CORE,
            title="Doublon C01",
            sort_order=99,
        )

    # Suppression d'un template possédant des points bloquée par PROTECT
    with pytest.raises(ProtectedError):
        t_v1.delete()


@pytest.mark.django_db
def test_management_command_seed_artec_template_runs_cleanly():
    call_command("seed_artec_template")
    assert InspectionTemplate.objects.filter(code="ARTEFACT_STANDARD", version=1).exists()
    assert InspectionPoint.objects.filter(template__code="ARTEFACT_STANDARD").count() == 36
