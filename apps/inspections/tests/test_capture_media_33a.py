"""Tests TDD comportementaux — Sous-cycle 3.3A : Capture, MediaAsset, Stockage, Proxy anti-IDOR & Snapshots."""

import hashlib
import os
import time
import uuid
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.db.models.deletion import ProtectedError
from django.test import RequestFactory
from django.utils import timezone

from apps.accounts.models import PropertyMembership, User
from apps.accounts.services import seed_default_roles
from apps.core.models import GlobalRole, RoleCode, VisibilityLevel
from apps.inspections.capture_services import (
    CaptureKind,
    CaptureStatus,
    MediaKind,
    MediaUploadStatus,
    create_capture,
    delete_media_asset,
    get_capture_media_assets,
    link_capture_context,
    set_media_asset_visibility,
    store_media_asset,
)
from apps.inspections.media_policies import (
    get_authorized_media_asset_or_403,
    media_asset_queryset_for_user,
    serialize_media_asset_for_user,
    serialize_visit_media_assets_for_user,
    stream_authorized_media_response,
)
from apps.inspections.media_storage import LocalFilesystemMediaStorage, MediaStorageError
from apps.inspections.models import (
    Capture,
    InspectionPoint,
    InspectionPointSection,
    InspectionTemplate,
    MediaAsset,
    ObservationSeverity,
    SyncConflictError,
    VisitPublishedSnapshot,
    VisitStatus,
    VisitType,
)
from apps.inspections.policies import serialize_visit_for_user
from apps.inspections.services import (
    compute_visit_completeness,
    create_observation,
    create_visit,
    get_visit_published_versions,
    reopen_visit_for_correction,
    seed_artec_standard_template,
    start_visit,
    submit_visit_for_review,
    validate_and_publish_visit,
)
from apps.properties.models import (
    Building,
    BuildingType,
    Component,
    ComponentCategory,
    Equipment,
    EquipmentCategory,
    Property,
    Space,
    SpaceType,
)
from apps.timeline.models import ActivityEventType, ActivityLog
from apps.timeline.policies import activity_queryset_for_user

# Octets minimaux valides par signature (magic bytes) pour les tests 3.3A
MINIMAL_JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
MINIMAL_MP4_VIDEO_BYTES = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2mp41" + b"\x00" * 32
MINIMAL_WEBM_AUDIO_BYTES = b"\x1a\x45\xdf\xa3" + b"\x00" * 48


@pytest.fixture
def isolated_33a_env(db, tmp_path):
    """Environnement de test 100 % isolé (stockage binaire dans tmp_path, zéro impact dossier pilote)."""
    roles = seed_default_roles()
    template_v1 = seed_artec_standard_template()

    template_v2 = InspectionTemplate.objects.create(
        code="ARTEFACT_STANDARD",
        name="Grille Artefact Standard v2",
        version=2,
        is_default=False,
        is_active=True,
    )
    point_v2_c01 = InspectionPoint.objects.create(
        template=template_v2,
        code="C01",
        section=InspectionPointSection.CORE,
        title="Façades v2",
        sort_order=1,
    )

    steward_lead_a = User.objects.create_user(
        email="lead.a.33a@test.local",
        first_name="Lead",
        last_name="Alpha",
        global_role=GlobalRole.STEWARD,
    )
    steward_support_a = User.objects.create_user(
        email="support.a.33a@test.local",
        first_name="Support",
        last_name="Alpha",
        global_role=GlobalRole.STEWARD,
    )
    steward_lead_b = User.objects.create_user(
        email="lead.b.33a@test.local",
        first_name="Lead",
        last_name="Beta",
        global_role=GlobalRole.STEWARD,
    )
    owner_a = User.objects.create_user(
        email="owner.a.33a@test.local",
        first_name="Owner",
        last_name="Alpha",
        global_role=GlobalRole.OWNER,
    )
    occupant_a = User.objects.create_user(
        email="occupant.a.33a@test.local",
        first_name="Occupant",
        last_name="Alpha",
        global_role=GlobalRole.OWNER,
    )
    contractor_a = User.objects.create_user(
        email="contractor.a.33a@test.local",
        first_name="Contractor",
        last_name="Alpha",
        global_role=GlobalRole.CONTRACTOR,
    )
    owner_b = User.objects.create_user(
        email="owner.b.33a@test.local",
        first_name="Owner",
        last_name="Beta",
        global_role=GlobalRole.OWNER,
    )

    prop_a = Property.objects.create(
        reference_code="P-TEST-33A-ALPHA",
        name="Chalet Capture Alpha",
        address_line1="100 chemin Capture",
        municipality="Rawdon",
        nextcloud_root_path="/ARTEC/Proprietes/P-TEST-33A-ALPHA",
    )
    prop_b = Property.objects.create(
        reference_code="P-TEST-33A-BETA",
        name="Chalet Capture Beta",
        address_line1="200 chemin Capture",
        municipality="Sutton",
        nextcloud_root_path="/ARTEC/Proprietes/P-TEST-33A-BETA",
    )

    PropertyMembership.objects.create(
        user=steward_lead_a, property=prop_a, role=roles[RoleCode.STEWARD_LEAD]
    )
    PropertyMembership.objects.create(
        user=steward_support_a, property=prop_a, role=roles[RoleCode.STEWARD_SUPPORT]
    )
    PropertyMembership.objects.create(user=owner_a, property=prop_a, role=roles[RoleCode.OWNER])
    PropertyMembership.objects.create(
        user=occupant_a, property=prop_a, role=roles[RoleCode.OCCUPANT_READONLY]
    )
    PropertyMembership.objects.create(
        user=contractor_a, property=prop_a, role=roles[RoleCode.CONTRACTOR]
    )
    PropertyMembership.objects.create(
        user=steward_lead_b, property=prop_b, role=roles[RoleCode.STEWARD_LEAD]
    )
    PropertyMembership.objects.create(user=owner_b, property=prop_b, role=roles[RoleCode.OWNER])

    building_a = Building.objects.create(
        property=prop_a, name="Maison Alpha", building_type=BuildingType.MAIN_HOUSE
    )
    space_a = Space.objects.create(
        property=prop_a,
        building=building_a,
        name="Salle mécanique Alpha",
        space_type=SpaceType.UTILITY_ROOM,
    )
    component_a = Component.objects.create(
        property=prop_a,
        building=building_a,
        category=ComponentCategory.ROOFING,
        name="Toiture Alpha",
    )
    equipment_a = Equipment.objects.create(
        property=prop_a,
        building=building_a,
        space=space_a,
        category=EquipmentCategory.WATER_HEATER,
        name="Chauffe-eau Alpha",
    )

    building_b = Building.objects.create(
        property=prop_b, name="Maison Beta", building_type=BuildingType.MAIN_HOUSE
    )
    space_b = Space.objects.create(
        property=prop_b, building=building_b, name="Sous-sol Beta", space_type=SpaceType.BASEMENT
    )

    return {
        "storage": LocalFilesystemMediaStorage(tmp_path / "media_store"),
        "storage_dir": tmp_path / "media_store",
        "rf": RequestFactory(),
        "template_v1": template_v1,
        "point_c01": template_v1.points.get(code="C01"),
        "point_c07": template_v1.points.get(code="C07"),
        "point_c15": template_v1.points.get(code="C15"),
        "point_v2_c01": point_v2_c01,
        "steward_lead_a": steward_lead_a,
        "steward_support_a": steward_support_a,
        "steward_lead_b": steward_lead_b,
        "owner_a": owner_a,
        "occupant_a": occupant_a,
        "contractor_a": contractor_a,
        "owner_b": owner_b,
        "prop_a": prop_a,
        "prop_b": prop_b,
        "building_a": building_a,
        "space_a": space_a,
        "component_a": component_a,
        "equipment_a": equipment_a,
        "building_b": building_b,
        "space_b": space_b,
    }


@pytest.mark.django_db
def test_capture_defaults_to_internal_only_and_enforces_cross_property_and_rbac_integrity(
    isolated_33a_env,
):
    """
    Une Capture démarre toujours en INTERNAL_ONLY (rev 1), vérifie RBAC (PERM_CONDUCT_VISIT)
    et rejette tout rattachement inter-propriété ou inter-version de grille.
    """
    env = isolated_33a_env
    visit_a = create_visit(
        actor=env["steward_support_a"],
        prop=env["prop_a"],
        visit_code="V-CAP-001",
        template=env["template_v1"],
        visit_type=VisitType.BSI,
    )
    visit_a = start_visit(actor=env["steward_support_a"], visit=visit_a)

    capture = create_capture(
        actor=env["steward_support_a"],
        prop=env["prop_a"],
        visit=visit_a,
        building=env["building_a"],
        space=env["space_a"],
        equipment=env["equipment_a"],
        inspection_point=env["point_c15"],
        capture_kind=CaptureKind.MIXED,
        raw_text="Léger suintement observé au bas du ballon.",
    )
    assert capture is not None
    assert capture.visibility == VisibilityLevel.INTERNAL_ONLY
    assert capture.revision == 1
    assert capture.status == CaptureStatus.CONTEXTUALIZED

    # RBAC : OWNER, OCCUPANT, CONTRACTOR et intendant d'une autre propriété -> PermissionDenied
    for forbidden in (
        env["owner_a"],
        env["occupant_a"],
        env["contractor_a"],
        env["steward_lead_b"],
    ):
        with pytest.raises(PermissionDenied):
            create_capture(
                actor=forbidden,
                prop=env["prop_a"],
                visit=visit_a,
                capture_kind=CaptureKind.PHOTO,
            )

    # Intégrité inter-propriété et inter-version de grille -> ValidationError
    with pytest.raises(ValidationError):
        create_capture(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit=visit_a,
            building=env["building_b"],
            capture_kind=CaptureKind.PHOTO,
        )
    with pytest.raises(ValidationError):
        create_capture(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit=visit_a,
            space=env["space_b"],
            capture_kind=CaptureKind.PHOTO,
        )
    with pytest.raises(ValidationError):
        create_capture(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit=visit_a,
            inspection_point=env["point_v2_c01"],
            capture_kind=CaptureKind.PHOTO,
        )


@pytest.mark.django_db
def test_store_media_asset_validates_magic_bytes_sha256_external_storage_and_immutability(
    isolated_33a_env,
):
    """
    Les binaires (photo, audio, vidéo) sont validés par magic bytes, stockés hors PostgreSQL
    avec empreinte SHA-256 vérifiée, en INTERNAL_ONLY par défaut, et l'original reste immuable.
    """
    env = isolated_33a_env
    visit = start_visit(
        actor=env["steward_lead_a"],
        visit=create_visit(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit_code="V-MED-001",
            template=env["template_v1"],
        ),
    )
    capture = create_capture(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c07"],
        capture_kind=CaptureKind.MIXED,
    )

    photo = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="toiture_nord.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES,
        storage=env["storage"],
    )
    assert photo is not None
    assert photo.upload_status == MediaUploadStatus.UPLOADED_VERIFIED
    assert photo.visibility == VisibilityLevel.INTERNAL_ONLY
    assert photo.sha256 == hashlib.sha256(MINIMAL_JPEG_BYTES).hexdigest()
    assert photo.file_size_bytes == len(MINIMAL_JPEG_BYTES)
    assert env["storage"].exists(photo.original_storage_key)

    audio = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.AUDIO,
        original_filename="dictee_toiture.webm",
        mime_type="audio/webm",
        content_bytes=MINIMAL_WEBM_AUDIO_BYTES,
        storage=env["storage"],
    )
    assert audio.upload_status == MediaUploadStatus.UPLOADED_VERIFIED

    video = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.VIDEO,
        original_filename="clip_gouttiere.mp4",
        mime_type="video/mp4",
        content_bytes=MINIMAL_MP4_VIDEO_BYTES,
        storage=env["storage"],
    )
    assert video.upload_status == MediaUploadStatus.UPLOADED_VERIFIED

    # Rejet des fichiers dangereux ou falsifiés (SVG XSS, faux JPEG, fichier vide)
    with pytest.raises(ValidationError):
        store_media_asset(
            actor=env["steward_lead_a"],
            capture=capture,
            media_kind=MediaKind.PHOTO,
            original_filename="xss.svg",
            mime_type="image/svg+xml",
            content_bytes=b"<svg onload=alert(1)></svg>",
            storage=env["storage"],
        )
    with pytest.raises(ValidationError):
        store_media_asset(
            actor=env["steward_lead_a"],
            capture=capture,
            media_kind=MediaKind.PHOTO,
            original_filename="fake.jpg",
            mime_type="image/jpeg",
            content_bytes=b"ceci n est pas un jpeg",
            storage=env["storage"],
        )
    with pytest.raises(ValidationError):
        store_media_asset(
            actor=env["steward_lead_a"],
            capture=capture,
            media_kind=MediaKind.PHOTO,
            original_filename="empty.jpg",
            mime_type="image/jpeg",
            content_bytes=b"",
            storage=env["storage"],
        )

    # Préservation de l'original : impossible d'altérer original_storage_key ou sha256 après vérification
    photo.original_storage_key = "tampered/path.jpg"
    with pytest.raises(ValidationError):
        photo.save()
    photo.refresh_from_db()

    # PROTECT empêche la suppression en cascade de la capture ou de la visite
    with pytest.raises(ProtectedError):
        capture.delete()


@pytest.mark.django_db
def test_free_capture_contextualization_requires_expected_revision_and_blocks_locked_visit(
    isolated_33a_env,
):
    """
    Une capture libre (OPEN) peut être rattachée ensuite avec contrôle optimiste expected_revision.
    Toute capture/média sur une visite VALIDATED_SHARED ou ARCHIVED est verrouillée.
    """
    env = isolated_33a_env
    visit = start_visit(
        actor=env["steward_lead_a"],
        visit=create_visit(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit_code="V-CTX-001",
            template=env["template_v1"],
        ),
    )
    obs = create_observation(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c15"],
        severity=ObservationSeverity.INDICE,
        note="Suintement soupape.",
    )

    # Capture libre prise en urgence sans point ni observation
    free_cap = create_capture(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        capture_kind=CaptureKind.PHOTO,
    )
    assert free_cap is not None
    assert free_cap.status == CaptureStatus.OPEN
    assert free_cap.revision == 1

    # Rattachement ultérieur avec expected_revision=1 -> LINKED, rev 2
    linked = link_capture_context(
        actor=env["steward_lead_a"],
        capture=free_cap,
        expected_revision=1,
        equipment=env["equipment_a"],
        inspection_point=env["point_c15"],
        observation=obs,
    )
    assert linked.status == CaptureStatus.LINKED
    assert linked.revision == 2
    assert linked.observation_id == obs.id

    # Conflit de révision optimiste sur expected_revision=1 obsolète
    with pytest.raises(SyncConflictError) as rev_exc:
        link_capture_context(
            actor=env["steward_lead_a"],
            capture=linked,
            expected_revision=1,
            inspection_point=env["point_c07"],
        )
    assert rev_exc.value.conflict_code == "REVISION_CONFLICT"

    # Après validation/publication : aucune nouvelle capture ni changement de contexte autorisé
    visit = submit_visit_for_review(actor=env["steward_lead_a"], visit=visit)
    visit = validate_and_publish_visit(actor=env["steward_lead_a"], visit=visit)

    with pytest.raises(ValidationError):
        create_capture(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit=visit,
            capture_kind=CaptureKind.PHOTO,
        )
    with pytest.raises(ValidationError):
        link_capture_context(
            actor=env["steward_lead_a"],
            capture=linked,
            expected_revision=2,
            inspection_point=env["point_c01"],
        )


@pytest.mark.django_db
def test_media_visibility_requires_explicit_opt_in_and_enforces_role_anti_idor(isolated_33a_env):
    """
    Un média reste invisible au propriétaire tant que sa visibilité n'est pas passée explicitement
    à OWNER_VISIBLE ET que la visite n'est pas validée/publiée.
    La projection n'expose jamais original_storage_key ni storage_backend.
    """
    env = isolated_33a_env
    visit = start_visit(
        actor=env["steward_lead_a"],
        visit=create_visit(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit_code="V-VIS-001",
            template=env["template_v1"],
        ),
    )
    capture = create_capture(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c01"],
        capture_kind=CaptureKind.PHOTO,
    )
    photo_shared = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="facade_sud.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES,
        storage=env["storage"],
    )
    photo_internal = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="detail_interne.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES + b"1",
        storage=env["storage"],
    )
    assert photo_shared is not None
    assert photo_internal is not None

    # Passage explicite à OWNER_VISIBLE avant publication -> toujours bloqué tant que visite non publiée !
    photo_shared = set_media_asset_visibility(
        actor=env["steward_lead_a"],
        media_asset=photo_shared,
        expected_revision=1,
        visibility=VisibilityLevel.OWNER_VISIBLE,
    )
    assert photo_shared.visibility == VisibilityLevel.OWNER_VISIBLE
    assert photo_shared.revision == 2

    with pytest.raises(PermissionDenied):
        get_authorized_media_asset_or_403(env["owner_a"], photo_shared.id)

    # Validation et publication de la visite -> owner_a et occupant_a voient photo_shared uniquement
    visit = submit_visit_for_review(actor=env["steward_lead_a"], visit=visit)
    visit = validate_and_publish_visit(actor=env["steward_lead_a"], visit=visit)

    for allowed_reader in (env["owner_a"], env["occupant_a"]):
        assert get_authorized_media_asset_or_403(allowed_reader, photo_shared.id).id == photo_shared.id
        owner_view = serialize_media_asset_for_user(allowed_reader, photo_shared)
        assert owner_view["id"] == str(photo_shared.id)
        assert "original_storage_key" not in owner_view
        assert "storage_backend" not in owner_view
        assert "P-TEST-33A-ALPHA" not in str(owner_view)
        with pytest.raises(PermissionDenied):
            get_authorized_media_asset_or_403(allowed_reader, photo_internal.id)

    # Fournisseur et propriétaire/intendant d'une autre propriété -> 403 partout
    for forbidden in (env["contractor_a"], env["owner_b"], env["steward_lead_b"]):
        assert not list(media_asset_queryset_for_user(forbidden, env["prop_a"]))
        with pytest.raises(PermissionDenied):
            get_authorized_media_asset_or_403(forbidden, photo_shared.id)


@pytest.mark.django_db
def test_published_snapshot_freezes_media_allowlist_and_isolates_draft_media_during_correction(
    isolated_33a_env,
):
    """
    VisitPublishedSnapshot fige la liste allow-list des médias partagés :
    pendant une correction TO_REVIEW, le propriétaire garde l'accès aux médias v1
    mais reçoit 403 sur tout nouveau média brouillon tant que v2 n'est pas revalidée.
    """
    env = isolated_33a_env
    visit = start_visit(
        actor=env["steward_lead_a"],
        visit=create_visit(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit_code="V-SNAP-MED",
            template=env["template_v1"],
        ),
    )
    cap_v1 = create_capture(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c01"],
        capture_kind=CaptureKind.PHOTO,
    )
    media_v1 = store_media_asset(
        actor=env["steward_lead_a"],
        capture=cap_v1,
        media_kind=MediaKind.PHOTO,
        original_filename="v1_shared.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES,
        storage=env["storage"],
        visibility=VisibilityLevel.OWNER_VISIBLE,
    )
    media_internal = store_media_asset(
        actor=env["steward_lead_a"],
        capture=cap_v1,
        media_kind=MediaKind.PHOTO,
        original_filename="v1_secret.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES + b"2",
        storage=env["storage"],
        visibility=VisibilityLevel.INTERNAL_ONLY,
    )

    visit = submit_visit_for_review(actor=env["steward_lead_a"], visit=visit)
    visit = validate_and_publish_visit(actor=env["steward_lead_a"], visit=visit)

    # Le snapshot v1 fige media_v1 uniquement (jamais media_internal ni original_storage_key)
    v1_snap = get_visit_published_versions(visit)[0]
    assert "media_assets_payload" in v1_snap["visit_payload"]
    v1_media_ids = [m["id"] for m in v1_snap["visit_payload"]["media_assets_payload"]]
    assert v1_media_ids == [str(media_v1.id)]
    assert str(media_internal.id) not in str(v1_snap)
    assert "original_storage_key" not in str(v1_snap)

    # Réouverture pour correction + ajout d'un média brouillon OWNER_VISIBLE
    visit = reopen_visit_for_correction(
        actor=env["steward_lead_a"], visit=visit, reason="Ajout photo complémentaire façade Est."
    )
    cap_v2 = create_capture(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c01"],
        capture_kind=CaptureKind.PHOTO,
    )
    media_draft_v2 = store_media_asset(
        actor=env["steward_lead_a"],
        capture=cap_v2,
        media_kind=MediaKind.PHOTO,
        original_filename="v2_draft.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES + b"3",
        storage=env["storage"],
        visibility=VisibilityLevel.OWNER_VISIBLE,
    )

    # Pendant TO_REVIEW : propriétaire garde accès à media_v1 mais est bloqué (403) sur media_draft_v2
    assert get_authorized_media_asset_or_403(env["owner_a"], media_v1.id).id == media_v1.id
    with pytest.raises(PermissionDenied):
        get_authorized_media_asset_or_403(env["owner_a"], media_draft_v2.id)

    # L'intendant voit les 3 médias
    assert get_authorized_media_asset_or_403(env["steward_lead_a"], media_draft_v2.id).id == media_draft_v2.id

    # Revalidation v2 -> media_draft_v2 devient accessible au propriétaire
    visit = validate_and_publish_visit(
        actor=env["steward_lead_a"], visit=visit, reason="Revalidation avec photo façade Est."
    )
    assert get_authorized_media_asset_or_403(env["owner_a"], media_draft_v2.id).id == media_draft_v2.id
    with pytest.raises(PermissionDenied):
        get_authorized_media_asset_or_403(env["owner_a"], media_internal.id)


@pytest.mark.django_db
def test_secure_streaming_proxy_supports_range_nosniff_and_private_no_store(isolated_33a_env):
    """
    Le proxy streaming Django vérifie l'accès par UUID, retourne nosniff, private/no-store
    sur les médias internes et gère les requêtes HTTP Range (206 Partial Content).
    """
    env = isolated_33a_env
    visit = start_visit(
        actor=env["steward_lead_a"],
        visit=create_visit(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit_code="V-STREAM-01",
            template=env["template_v1"],
        ),
    )
    capture = create_capture(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        capture_kind=CaptureKind.VIDEO,
    )
    video = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.VIDEO,
        original_filename="pompe.mp4",
        mime_type="video/mp4",
        content_bytes=MINIMAL_MP4_VIDEO_BYTES,
        storage=env["storage"],
        visibility=VisibilityLevel.INTERNAL_ONLY,
    )
    assert video is not None

    # 1. Requête complète autorisée (intendant) -> 200 + headers sécurité stricts
    req_full = env["rf"].get(f"/media-assets/{video.id}/stream/")
    req_full.user = env["steward_lead_a"]
    resp_full = stream_authorized_media_response(req_full, video.id, storage=env["storage"])
    assert resp_full.status_code == 200
    assert b"".join(resp_full.streaming_content) == MINIMAL_MP4_VIDEO_BYTES
    assert resp_full["X-Content-Type-Options"] == "nosniff"
    assert resp_full["Accept-Ranges"] == "bytes"
    assert "private" in resp_full["Cache-Control"]
    assert "no-store" in resp_full["Cache-Control"]

    # 2. Requête HTTP Range (bytes=0-15) -> 206 Partial Content
    req_range = env["rf"].get(f"/media-assets/{video.id}/stream/", HTTP_RANGE="bytes=0-15")
    req_range.user = env["steward_lead_a"]
    resp_range = stream_authorized_media_response(req_range, video.id, storage=env["storage"])
    assert resp_range.status_code == 206
    assert resp_range["Content-Range"] == f"bytes 0-15/{len(MINIMAL_MP4_VIDEO_BYTES)}"
    assert b"".join(resp_range.streaming_content) == MINIMAL_MP4_VIDEO_BYTES[:16]

    # 3. Requête non autorisée (propriétaire sur média interne) -> PermissionDenied
    req_owner = env["rf"].get(f"/media-assets/{video.id}/stream/")
    req_owner.user = env["owner_a"]
    with pytest.raises(PermissionDenied):
        stream_authorized_media_response(req_owner, video.id, storage=env["storage"])


@pytest.mark.django_db
def test_capture_and_media_operations_record_atomic_internal_activity_logs(isolated_33a_env):
    """
    create_capture et store_media_asset journalisent dans ActivityLog (INTERNAL_ONLY)
    dans la même transaction atomique, sans exposer raw_text ni original_storage_key.
    """
    env = isolated_33a_env
    visit = start_visit(
        actor=env["steward_lead_a"],
        visit=create_visit(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit_code="V-CAP-LOG",
            template=env["template_v1"],
        ),
    )

    # Échec simulé dans ActivityLog -> rollback atomique de create_capture
    with (
        patch("apps.timeline.services.ActivityLog.objects.create", side_effect=RuntimeError("Panne log")),
        pytest.raises(RuntimeError, match="Panne log"),
    ):
        create_capture(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit=visit,
            capture_kind=CaptureKind.TEXT,
            raw_text="TEXTE CONFIDENTIEL NON PERSISTÉ",
        )

    capture = create_capture(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        capture_kind=CaptureKind.PHOTO,
        raw_text="NOTE TERRAIN CONFIDENTIELLE 33A",
    )
    photo = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="photo_sec.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES,
        storage=env["storage"],
    )

    cap_log = ActivityLog.objects.filter(
        property=env["prop_a"], target_object_id=capture.id
    ).first()
    med_log = ActivityLog.objects.filter(
        property=env["prop_a"], target_object_id=photo.id
    ).first()
    assert cap_log is not None
    assert med_log is not None
    assert cap_log.visibility == VisibilityLevel.INTERNAL_ONLY
    assert med_log.visibility == VisibilityLevel.INTERNAL_ONLY
    assert "NOTE TERRAIN CONFIDENTIELLE 33A" not in f"{cap_log.summary} {cap_log.payload}"
    assert photo.original_storage_key not in f"{med_log.summary} {med_log.payload}"
    assert not activity_queryset_for_user(env["owner_a"], env["prop_a"]).exists()


@pytest.mark.django_db
def test_mixed_capture_sequence_preserves_order_and_enforces_global_client_sync_id_uniqueness(
    isolated_33a_env,
):
    """
    Une même Capture MIXED peut regrouper une rafale de photos + un audio dans l'ordre exact,
    et client_sync_id est unique globalement (partiel) sur Capture et MediaAsset.
    """
    env = isolated_33a_env
    visit = start_visit(
        actor=env["steward_lead_a"],
        visit=create_visit(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit_code="V-BURST-01",
            template=env["template_v1"],
        ),
    )
    cap_sync_id = uuid.uuid4()
    med_sync_id = uuid.uuid4()
    captured_at = timezone.now()

    capture = create_capture(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        capture_kind=CaptureKind.MIXED,
        client_captured_at=captured_at,
        client_sync_id=cap_sync_id,
    )
    p2 = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="burst_2.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES + b"B",
        storage=env["storage"],
        sort_order=2,
    )
    p1 = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="burst_1.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES + b"A",
        storage=env["storage"],
        sort_order=1,
        client_sync_id=med_sync_id,
    )
    a3 = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.AUDIO,
        original_filename="burst_note.webm",
        mime_type="audio/webm",
        content_bytes=MINIMAL_WEBM_AUDIO_BYTES,
        storage=env["storage"],
        sort_order=3,
    )
    assert capture is not None
    assert p1 is not None
    assert p2 is not None
    assert a3 is not None

    ordered = get_capture_media_assets(capture)
    assert [m.id for m in ordered] == [p1.id, p2.id, a3.id]

    # Doublon global de client_sync_id sur Capture (même sur une autre propriété) -> bloqué
    with pytest.raises((IntegrityError, ValidationError)), transaction.atomic():
        create_capture(
            actor=env["steward_lead_b"],
            prop=env["prop_b"],
            capture_kind=CaptureKind.PHOTO,
            client_sync_id=cap_sync_id,
        )

    # Doublon global de client_sync_id sur MediaAsset -> bloqué
    with pytest.raises((IntegrityError, ValidationError)), transaction.atomic():
        store_media_asset(
            actor=env["steward_lead_a"],
            capture=capture,
            media_kind=MediaKind.PHOTO,
            original_filename="dup.jpg",
            mime_type="image/jpeg",
            content_bytes=MINIMAL_JPEG_BYTES + b"C",
            storage=env["storage"],
            client_sync_id=med_sync_id,
        )


# ---------------------------------------------------------------------------
# Tests complémentaires obligatoires 3.3A (stockage, compensation, PG trigger,
# suppression contrôlée, isolation multi-versions & rétrocompatibilité)
# ---------------------------------------------------------------------------


def _list_all_files(root_dir) -> list[str]:
    if not root_dir.exists():
        return []
    return sorted(
        p.relative_to(root_dir).as_posix() for p in root_dir.rglob("*") if p.is_file()
    )


@pytest.mark.django_db
def test_storage_failure_before_media_asset_creation_leaves_no_orphan_or_db_row(isolated_33a_env):
    """
    1. Échec de stockage (staging ou promotion) avant création du MediaAsset :
    aucune ligne DB, aucun ActivityLog MEDIA_UPLOADED et aucun fichier orphelin sur disque.
    """
    env = isolated_33a_env
    visit = start_visit(
        actor=env["steward_lead_a"],
        visit=create_visit(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit_code="V-FAIL-STG",
            template=env["template_v1"],
        ),
    )
    capture = create_capture(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        capture_kind=CaptureKind.PHOTO,
    )

    # Cas 1a : échec pendant stage_bytes
    with (
        patch.object(
            env["storage"],
            "stage_bytes",
            side_effect=MediaStorageError("Disque plein simulé pendant staging"),
        ),
        pytest.raises(MediaStorageError, match="Disque plein simulé"),
    ):
        store_media_asset(
            actor=env["steward_lead_a"],
            capture=capture,
            media_kind=MediaKind.PHOTO,
            original_filename="panne_stage.jpg",
            mime_type="image/jpeg",
            content_bytes=MINIMAL_JPEG_BYTES,
            storage=env["storage"],
        )

    assert MediaAsset.objects.filter(capture=capture).count() == 0
    assert not ActivityLog.objects.filter(
        property=env["prop_a"], event_type=ActivityEventType.MEDIA_UPLOADED
    ).exists()
    assert _list_all_files(env["storage_dir"]) == []

    # Cas 1b : stage_bytes réussit mais promote_staged échoue -> nettoyage immédiat du fichier stagé
    with (
        patch.object(
            env["storage"],
            "promote_staged",
            side_effect=MediaStorageError("Erreur I/O simulée pendant promotion"),
        ),
        pytest.raises(MediaStorageError, match="Erreur I/O simulée"),
    ):
        store_media_asset(
            actor=env["steward_lead_a"],
            capture=capture,
            media_kind=MediaKind.PHOTO,
            original_filename="panne_promote.jpg",
            mime_type="image/jpeg",
            content_bytes=MINIMAL_JPEG_BYTES,
            storage=env["storage"],
        )

    assert MediaAsset.objects.filter(capture=capture).count() == 0
    assert env["storage"].list_staged_keys() == []
    assert _list_all_files(env["storage_dir"]) == []


@pytest.mark.django_db
def test_db_transaction_failure_after_physical_write_compensates_and_deletes_file(isolated_33a_env):
    """
    2. Échec de transaction DB après écriture physique promue (panne ORM et contrainte PostgreSQL) :
    la compensation supprime immédiatement le fichier promu (zéro orphelin, zéro ligne DB).
    """
    env = isolated_33a_env
    visit = start_visit(
        actor=env["steward_lead_a"],
        visit=create_visit(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit_code="V-FAIL-DB",
            template=env["template_v1"],
        ),
    )
    capture = create_capture(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        capture_kind=CaptureKind.PHOTO,
    )

    # Cas 2a : panne simulée sur MediaAsset.save après promote_staged
    with (
        patch.object(MediaAsset, "save", side_effect=RuntimeError("Panne DB post-promotion")),
        pytest.raises(RuntimeError, match="Panne DB post-promotion"),
    ):
        store_media_asset(
            actor=env["steward_lead_a"],
            capture=capture,
            media_kind=MediaKind.PHOTO,
            original_filename="panne_db.jpg",
            mime_type="image/jpeg",
            content_bytes=MINIMAL_JPEG_BYTES,
            storage=env["storage"],
        )

    assert MediaAsset.objects.filter(capture=capture).count() == 0
    assert _list_all_files(env["storage_dir"]) == []

    # Cas 2b : contrainte PostgreSQL (client_sync_id dupliqué) après écriture physique
    shared_sync_id = uuid.uuid4()
    valid_photo = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="valide.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES,
        storage=env["storage"],
        client_sync_id=shared_sync_id,
    )
    files_before_dup = _list_all_files(env["storage_dir"])
    assert len(files_before_dup) == 1

    with pytest.raises((IntegrityError, ValidationError)):
        store_media_asset(
            actor=env["steward_lead_a"],
            capture=capture,
            media_kind=MediaKind.PHOTO,
            original_filename="doublon.jpg",
            mime_type="image/jpeg",
            content_bytes=MINIMAL_JPEG_BYTES + b"DUP",
            storage=env["storage"],
            client_sync_id=shared_sync_id,
        )

    assert MediaAsset.objects.filter(capture=capture).count() == 1
    assert MediaAsset.objects.get(capture=capture).id == valid_photo.id
    assert _list_all_files(env["storage_dir"]) == files_before_dup
    assert env["storage"].list_staged_keys() == []


@pytest.mark.django_db
def test_activity_log_failure_rolls_back_media_asset_and_cleans_up_physical_file(isolated_33a_env):
    """
    3. Échec de journalisation ActivityLog :
    - Sur store_media_asset : rollback DB complet + suppression compensatoire du fichier promu.
    - Sur delete_media_asset : rollback DB complet + fichier physique conservé intact.
    """
    env = isolated_33a_env
    visit = start_visit(
        actor=env["steward_lead_a"],
        visit=create_visit(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit_code="V-FAIL-LOG",
            template=env["template_v1"],
        ),
    )
    capture = create_capture(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        capture_kind=CaptureKind.PHOTO,
    )

    # 3a : échec ActivityLog lors de store_media_asset -> zéro MediaAsset, zéro fichier orphelin
    with (
        patch(
            "apps.timeline.services.ActivityLog.objects.create",
            side_effect=RuntimeError("Panne ActivityLog upload"),
        ),
        pytest.raises(RuntimeError, match="Panne ActivityLog upload"),
    ):
        store_media_asset(
            actor=env["steward_lead_a"],
            capture=capture,
            media_kind=MediaKind.PHOTO,
            original_filename="log_fail.jpg",
            mime_type="image/jpeg",
            content_bytes=MINIMAL_JPEG_BYTES,
            storage=env["storage"],
        )

    assert MediaAsset.objects.filter(capture=capture).count() == 0
    assert _list_all_files(env["storage_dir"]) == []

    # 3b : échec ActivityLog lors de delete_media_asset -> DB ET binaire restent intacts
    stored = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="keep_on_fail.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES,
        storage=env["storage"],
    )
    with (
        patch(
            "apps.timeline.services.ActivityLog.objects.create",
            side_effect=RuntimeError("Panne ActivityLog suppression"),
        ),
        pytest.raises(RuntimeError, match="Panne ActivityLog suppression"),
    ):
        delete_media_asset(
            actor=env["steward_lead_a"],
            media_asset=stored,
            expected_revision=1,
            reason="Photo floue remplacée",
            storage=env["storage"],
        )

    assert MediaAsset.objects.filter(pk=stored.id).exists()
    assert env["storage"].exists(stored.original_storage_key)


@pytest.mark.django_db
def test_staging_cleanup_and_recovery_handles_orphaned_temp_files_without_touching_originals(
    isolated_33a_env,
):
    """
    4. Nettoyage sélectif des fichiers temporaires orphelins (.staging) selon l'âge
    sans jamais toucher aux originaux validés, puis reprise propre d'un dépôt après panne.
    """
    env = isolated_33a_env
    visit = start_visit(
        actor=env["steward_lead_a"],
        visit=create_visit(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit_code="V-RECOVER",
            template=env["template_v1"],
        ),
    )
    capture = create_capture(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        capture_kind=CaptureKind.PHOTO,
    )

    committed = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="original_sain.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES,
        storage=env["storage"],
    )

    # Simulation d'un crash processus laissant un fichier temporaire ancien et un en cours récent
    env["storage"].stage_bytes("abandoned_old.part", b"tmp_old_data")
    env["storage"].stage_bytes("in_flight_recent.part", b"tmp_recent_data")
    old_path = env["storage"].staging_dir / "abandoned_old.part"
    two_hours_ago = time.time() - 7200
    os.utime(old_path, (two_hours_ago, two_hours_ago))

    assert env["storage"].list_staged_keys() == ["abandoned_old.part", "in_flight_recent.part"]

    # Nettoyage des résidus > 1 h : supprime uniquement l'ancien fichier, préserve le récent et l'original
    cleaned_old = env["storage"].cleanup_stale_staged_files(max_age_seconds=3600)
    assert cleaned_old == ["abandoned_old.part"]
    assert env["storage"].list_staged_keys() == ["in_flight_recent.part"]
    assert env["storage"].exists(committed.original_storage_key)

    # Purge complète des résidus (max_age_seconds=0) + reprise d'un dépôt qui avait échoué
    cleaned_rest = env["storage"].cleanup_stale_staged_files(max_age_seconds=0)
    assert cleaned_rest == ["in_flight_recent.part"]
    assert env["storage"].list_staged_keys() == []
    assert env["storage"].exists(committed.original_storage_key)

    retry_sync_id = uuid.uuid4()
    with (
        patch.object(env["storage"], "stage_bytes", side_effect=MediaStorageError("Coupure I/O")),
        pytest.raises(MediaStorageError),
    ):
        store_media_asset(
            actor=env["steward_lead_a"],
            capture=capture,
            media_kind=MediaKind.PHOTO,
            original_filename="reprise.jpg",
            mime_type="image/jpeg",
            content_bytes=MINIMAL_JPEG_BYTES + b"RETRY",
            storage=env["storage"],
            client_sync_id=retry_sync_id,
        )

    recovered = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="reprise.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES + b"RETRY",
        storage=env["storage"],
        client_sync_id=retry_sync_id,
    )
    assert recovered.upload_status == MediaUploadStatus.UPLOADED_VERIFIED
    assert env["storage"].exists(recovered.original_storage_key)
    assert env["storage"].list_staged_keys() == []


@pytest.mark.django_db
def test_postgresql_trigger_blocks_mutation_of_verified_media_asset_originals(isolated_33a_env):
    """
    5. Le trigger PostgreSQL trg_mediaasset_verified_original_immutable bloque directement en SQL
    toute altération de original_storage_key, storage_backend, sha256, file_size_bytes ou
    déclassement d'upload_status une fois UPLOADED_VERIFIED, tout en autorisant les champs
    métier mutables (visibility, sort_order, revision).
    """
    env = isolated_33a_env
    visit = start_visit(
        actor=env["steward_lead_a"],
        visit=create_visit(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit_code="V-PG-TRIG",
            template=env["template_v1"],
        ),
    )
    capture = create_capture(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        capture_kind=CaptureKind.PHOTO,
    )
    photo = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="preuve.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES,
        storage=env["storage"],
    )

    forbidden_sql_updates = [
        (
            "UPDATE inspections_mediaasset SET original_storage_key = %s WHERE id = %s",
            ["tampered/key.jpg", str(photo.id)],
        ),
        (
            "UPDATE inspections_mediaasset SET storage_backend = %s WHERE id = %s",
            ["other_backend", str(photo.id)],
        ),
        (
            "UPDATE inspections_mediaasset SET sha256 = %s WHERE id = %s",
            ["0" * 64, str(photo.id)],
        ),
        (
            "UPDATE inspections_mediaasset SET file_size_bytes = %s WHERE id = %s",
            [999999, str(photo.id)],
        ),
        (
            "UPDATE inspections_mediaasset SET upload_status = %s WHERE id = %s",
            [MediaUploadStatus.INITIATED, str(photo.id)],
        ),
    ]
    for sql, params in forbidden_sql_updates:
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql, params)

    # Mise à jour légitime des métadonnées gouvernées (visibility / revision) : autorisée
    updated = set_media_asset_visibility(
        actor=env["steward_lead_a"],
        media_asset=photo,
        expected_revision=1,
        visibility=VisibilityLevel.OWNER_VISIBLE,
    )
    assert updated.visibility == VisibilityLevel.OWNER_VISIBLE
    assert updated.revision == 2


@pytest.mark.django_db
def test_controlled_media_deletion_checks_rbac_references_retention_logs_and_deletes_blob(
    isolated_33a_env,
    django_capture_on_commit_callbacks,
):
    """
    6. Suppression directe interdite via ORM ; delete_media_asset contrôle PERM_VALIDATE_VISIT,
    motif obligatoire, expected_revision, références de snapshots, politique de rétention,
    journalise MEDIA_DELETED (INTERNAL_ONLY, sans chemin interne) et supprime le fichier physique.
    """
    env = isolated_33a_env
    visit = start_visit(
        actor=env["steward_lead_a"],
        visit=create_visit(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit_code="V-DEL-CTRL",
            template=env["template_v1"],
        ),
    )
    capture = create_capture(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        capture_kind=CaptureKind.MIXED,
    )

    draft_photo = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="brouillon_a_supprimer.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES,
        storage=env["storage"],
    )
    retained_photo = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="sous_retention.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES + b"RET",
        storage=env["storage"],
        retention_until=timezone.now() + timedelta(days=30),
    )
    published_photo = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="publie_dans_snap.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES + b"PUB",
        storage=env["storage"],
        visibility=VisibilityLevel.OWNER_VISIBLE,
    )

    # 6a. Suppression directe ORM (instance ou QuerySet) strictement interdite
    with pytest.raises(PermissionError):
        draft_photo.delete()
    with pytest.raises(PermissionError):
        MediaAsset.objects.filter(pk=draft_photo.id).delete()
    assert env["storage"].exists(draft_photo.original_storage_key)

    # 6b. RBAC : PERM_VALIDATE_VISIT requis (steward_support, owner, autre propriété refusés)
    for unauthorized in (env["steward_support_a"], env["owner_a"], env["steward_lead_b"]):
        with pytest.raises(PermissionDenied):
            delete_media_asset(
                actor=unauthorized,
                media_asset=draft_photo,
                expected_revision=1,
                reason="Tentative non autorisée",
                storage=env["storage"],
            )

    # 6c. Motif vide et expected_revision obsolète rejetés
    with pytest.raises(ValidationError):
        delete_media_asset(
            actor=env["steward_lead_a"],
            media_asset=draft_photo,
            expected_revision=1,
            reason="   ",
            storage=env["storage"],
        )
    with pytest.raises(SyncConflictError) as rev_exc:
        delete_media_asset(
            actor=env["steward_lead_a"],
            media_asset=draft_photo,
            expected_revision=99,
            reason="Révision obsolète",
            storage=env["storage"],
        )
    assert rev_exc.value.conflict_code == "REVISION_CONFLICT"

    # 6d. Politique de rétention active -> suppression bloquée
    with pytest.raises(ValidationError):
        delete_media_asset(
            actor=env["steward_lead_a"],
            media_asset=retained_photo,
            expected_revision=1,
            reason="Tentative avant fin de rétention",
            storage=env["storage"],
        )
    assert MediaAsset.objects.filter(pk=retained_photo.id).exists()
    assert env["storage"].exists(retained_photo.original_storage_key)

    # 6e. Suppression autorisée d'un média brouillon non référencé -> DB + disque (au commit) + ActivityLog
    draft_id = draft_photo.id
    draft_key = draft_photo.original_storage_key
    with django_capture_on_commit_callbacks(execute=True):
        result = delete_media_asset(
            actor=env["steward_lead_a"],
            media_asset=draft_photo,
            expected_revision=1,
            reason="Cliché accidentel flou remplacé avant validation.",
            storage=env["storage"],
        )
    assert result["deleted_media_asset_id"] == str(draft_id)
    assert result["deleted_files_count"] == 1
    assert not MediaAsset.objects.filter(pk=draft_id).exists()
    assert not env["storage"].exists(draft_key)

    del_log = ActivityLog.objects.filter(
        property=env["prop_a"],
        event_type=ActivityEventType.MEDIA_DELETED,
        target_object_id=draft_id,
    ).first()
    assert del_log is not None
    assert del_log.visibility == VisibilityLevel.INTERNAL_ONLY
    assert del_log.payload["reason"] == "Cliché accidentel flou remplacé avant validation."
    assert draft_key not in f"{del_log.summary} {del_log.payload}"

    # 6f. Média référencé dans un VisitPublishedSnapshot -> suppression interdite même après réouverture
    visit = submit_visit_for_review(actor=env["steward_lead_a"], visit=visit)
    visit = validate_and_publish_visit(actor=env["steward_lead_a"], visit=visit)
    visit = reopen_visit_for_correction(
        actor=env["steward_lead_a"], visit=visit, reason="Correction mineure."
    )
    with pytest.raises(ValidationError):
        delete_media_asset(
            actor=env["steward_lead_a"],
            media_asset=published_photo,
            expected_revision=1,
            reason="Tentative suppression preuve publiée",
            storage=env["storage"],
        )
    assert MediaAsset.objects.filter(pk=published_photo.id).exists()
    assert env["storage"].exists(published_photo.original_storage_key)


@pytest.mark.django_db
def test_snapshot_version_isolation_across_revalidation_and_revocation(isolated_33a_env):
    """
    7. Isolation complète des médias entre versions de snapshots (v1 vs v2) :
    - Révocation d'un média v1 + ajout d'un média v2 pendant TO_REVIEW :
      le propriétaire garde l'accès à v1 (y compris streaming 200) et reçoit 403 sur v2.
    - Après revalidation v2 : v1 reste immuable, v2 fige uniquement media_v2,
      le propriétaire accède à media_v2 et reçoit 403 (accès + streaming) sur media_v1 révoqué.
    """
    env = isolated_33a_env
    visit = start_visit(
        actor=env["steward_lead_a"],
        visit=create_visit(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit_code="V-SNAP-ISO",
            template=env["template_v1"],
        ),
    )
    capture = create_capture(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c01"],
        capture_kind=CaptureKind.MIXED,
    )
    media_v1 = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="v1_only.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES + b"V1",
        storage=env["storage"],
        visibility=VisibilityLevel.OWNER_VISIBLE,
    )
    media_internal = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="toujours_interne.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES + b"INT",
        storage=env["storage"],
        visibility=VisibilityLevel.INTERNAL_ONLY,
    )

    visit = submit_visit_for_review(actor=env["steward_lead_a"], visit=visit)
    visit = validate_and_publish_visit(actor=env["steward_lead_a"], visit=visit)

    # Réouverture -> révocation de media_v1 + ajout de media_v2
    visit = reopen_visit_for_correction(
        actor=env["steward_lead_a"], visit=visit, reason="Remplacement photo façade Sud."
    )
    media_v1 = set_media_asset_visibility(
        actor=env["steward_lead_a"],
        media_asset=media_v1,
        expected_revision=1,
        visibility=VisibilityLevel.INTERNAL_ONLY,
    )
    media_v2 = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="v2_replacement.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES + b"V2",
        storage=env["storage"],
        visibility=VisibilityLevel.OWNER_VISIBLE,
    )

    # Pendant TO_REVIEW : le propriétaire reste isolé sur v1 (accès + streaming v1 OK, v2 -> 403)
    assert [m["id"] for m in serialize_visit_media_assets_for_user(env["owner_a"], visit)] == [
        str(media_v1.id)
    ]
    req_v1_during = env["rf"].get(f"/media-assets/{media_v1.id}/stream/")
    req_v1_during.user = env["owner_a"]
    resp_v1_during = stream_authorized_media_response(
        req_v1_during, media_v1.id, storage=env["storage"]
    )
    assert resp_v1_during.status_code == 200
    assert b"".join(resp_v1_during.streaming_content) == MINIMAL_JPEG_BYTES + b"V1"

    req_v2_during = env["rf"].get(f"/media-assets/{media_v2.id}/stream/")
    req_v2_during.user = env["owner_a"]
    with pytest.raises(PermissionDenied):
        stream_authorized_media_response(req_v2_during, media_v2.id, storage=env["storage"])

    # Revalidation v2 : v1 reste figé intact, v2 expose uniquement media_v2, v1 révoqué -> 403
    visit = validate_and_publish_visit(
        actor=env["steward_lead_a"], visit=visit, reason="Publication v2 avec nouvelle photo."
    )
    versions = get_visit_published_versions(visit)
    assert len(versions) == 2
    assert [m["id"] for m in versions[0]["visit_payload"]["media_assets_payload"]] == [
        str(media_v1.id)
    ]
    assert [m["id"] for m in versions[1]["visit_payload"]["media_assets_payload"]] == [
        str(media_v2.id)
    ]
    assert str(media_internal.id) not in str(versions)
    assert "original_storage_key" not in str(versions)

    assert [m["id"] for m in serialize_visit_media_assets_for_user(env["owner_a"], visit)] == [
        str(media_v2.id)
    ]
    assert get_authorized_media_asset_or_403(env["owner_a"], media_v2.id).id == media_v2.id
    with pytest.raises(PermissionDenied):
        get_authorized_media_asset_or_403(env["owner_a"], media_v1.id)

    req_v1_after = env["rf"].get(f"/media-assets/{media_v1.id}/stream/")
    req_v1_after.user = env["owner_a"]
    with pytest.raises(PermissionDenied):
        stream_authorized_media_response(req_v1_after, media_v1.id, storage=env["storage"])


@pytest.mark.django_db
def test_backward_compatibility_with_legacy_snapshots_without_media_assets_payload(
    isolated_33a_env,
):
    """
    8. Compatibilité descendante avec les anciens VisitPublishedSnapshot (pré-3.3A) dépourvus
    de la clé media_assets_payload : aucune erreur KeyError, comportement fail-closed sur les
    médias non explicitement figés, puis prise en charge normale dès la revalidation v2.
    """
    env = isolated_33a_env
    visit = start_visit(
        actor=env["steward_lead_a"],
        visit=create_visit(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit_code="V-LEGACY-01",
            template=env["template_v1"],
        ),
    )
    capture = create_capture(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c01"],
        capture_kind=CaptureKind.PHOTO,
    )
    media_existing = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="pre_33a.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES,
        storage=env["storage"],
        visibility=VisibilityLevel.OWNER_VISIBLE,
    )
    visit = submit_visit_for_review(actor=env["steward_lead_a"], visit=visit)

    # Simulation d'un snapshot historique 3.2B/3.2D sans la clé media_assets_payload
    now = timezone.now()
    comp = compute_visit_completeness(visit)
    visit.status = VisitStatus.VALIDATED_SHARED
    visit.published_to_owner_at = now
    visit.validated_by = env["steward_lead_a"]
    visit.validated_at = now
    visit.completeness_snapshot = comp
    visit.owner_summary = "Résumé historique pré-3.3A."
    visit.revision += 1
    visit._save_from_workflow_transition()

    legacy_payload = {
        "id": str(visit.id),
        "visit_code": visit.visit_code,
        "property_id": str(visit.property_id),
        "template_id": str(visit.template_id),
        "template_code": visit.template.code,
        "template_version": visit.template.version,
        "visit_type": visit.visit_type,
        "scheduled_at": None,
        "visited_at": visit.visited_at.isoformat() if visit.visited_at else None,
        "weather_conditions": "",
        "positive_highlights": "",
        "owner_summary": visit.owner_summary,
        "next_visit_recommendation": "",
        "published_to_owner_at": now.isoformat(),
        "completeness": comp,
        # Volontairement SANS "media_assets_payload"
    }
    VisitPublishedSnapshot.objects.create(
        visit=visit,
        version_number=1,
        visit_revision=visit.revision,
        published_by=env["steward_lead_a"],
        published_at=now,
        reason="Snapshot historique pré-3.3A",
        visit_payload=legacy_payload,
        observations_payload=[],
    )

    # Lecture propriétaire sans aucune erreur KeyError et fail-closed côté médias
    owner_visit_view = serialize_visit_for_user(env["owner_a"], visit)
    assert owner_visit_view["owner_summary"] == "Résumé historique pré-3.3A."
    assert owner_visit_view["published_version"] == 1
    assert serialize_visit_media_assets_for_user(env["owner_a"], visit) == []
    assert list(media_asset_queryset_for_user(env["owner_a"], env["prop_a"])) == []
    with pytest.raises(PermissionDenied):
        get_authorized_media_asset_or_403(env["owner_a"], media_existing.id)

    # Réouverture + revalidation v2 -> v2 inclut media_assets_payload, v1 historique reste intact
    visit = reopen_visit_for_correction(
        actor=env["steward_lead_a"], visit=visit, reason="Mise à jour avec galerie média."
    )
    visit = validate_and_publish_visit(
        actor=env["steward_lead_a"], visit=visit, reason="Publication v2 avec médias."
    )
    versions = get_visit_published_versions(visit)
    assert "media_assets_payload" not in versions[0]["visit_payload"]
    assert [m["id"] for m in versions[1]["visit_payload"]["media_assets_payload"]] == [
        str(media_existing.id)
    ]
    assert get_authorized_media_asset_or_403(env["owner_a"], media_existing.id).id == media_existing.id


# ---------------------------------------------------------------------------
# Cycle correctif sécurité PostgreSQL 3.3A — Protection suppression originaux
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_postgresql_blocks_direct_sql_delete_truncate_and_internal_helper_on_verified_media(
    isolated_33a_env,
):
    """
    PostgreSQL bloque directement :
    - tout DELETE SQL direct sur un MediaAsset UPLOADED_VERIFIED sans contexte contrôlé ;
    - tout TRUNCATE TABLE inspections_mediaasset ;
    - tout appel Python direct à _delete_from_controlled_service() hors delete_media_asset().
    Après chaque échec, la ligne DB ET le fichier physique restent intacts.
    """
    env = isolated_33a_env
    visit = start_visit(
        actor=env["steward_lead_a"],
        visit=create_visit(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit_code="V-PG-DEL-01",
            template=env["template_v1"],
        ),
    )
    capture = create_capture(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        capture_kind=CaptureKind.PHOTO,
    )
    photo = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="original_protege.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES,
        storage=env["storage"],
    )

    # 1. DELETE SQL direct sans contexte contrôlé ni ActivityLog -> bloqué par PostgreSQL
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("DELETE FROM inspections_mediaasset WHERE id = %s", [str(photo.id)])
    assert MediaAsset.objects.filter(pk=photo.id).exists()
    assert env["storage"].exists(photo.original_storage_key)

    # 2. TRUNCATE TABLE inspections_mediaasset -> bloqué par trigger BEFORE TRUNCATE
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("TRUNCATE TABLE inspections_mediaasset")
    assert MediaAsset.objects.filter(pk=photo.id).exists()
    assert env["storage"].exists(photo.original_storage_key)

    # 3. Appel direct au helper interne _delete_from_controlled_service() -> bloqué par PostgreSQL
    with pytest.raises(DatabaseError), transaction.atomic():
        photo._delete_from_controlled_service()
    assert MediaAsset.objects.filter(pk=photo.id).exists()
    assert env["storage"].exists(photo.original_storage_key)


@pytest.mark.django_db
def test_postgresql_triggers_independently_enforce_audit_retention_locked_visit_and_snapshot(
    isolated_33a_env,
    django_capture_on_commit_callbacks,
):
    """
    Même avec le contexte GUC positionné, PostgreSQL vérifie indépendamment :
    - l'existence d'un ActivityLog MEDIA_DELETED avec motif non vide ;
    - le non-raccourcissement / non-effacement de retention_until (BEFORE UPDATE) et son respect (BEFORE DELETE) ;
    - le verrouillage d'une visite VALIDATED_SHARED / ARCHIVED ;
    - l'absence de référence du média dans VisitPublishedSnapshot.visit_payload['media_assets_payload'] ;
    puis confirme le succès de delete_media_asset() et la réinitialisation immédiate du contexte GUC.
    """
    env = isolated_33a_env
    visit = start_visit(
        actor=env["steward_lead_a"],
        visit=create_visit(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit_code="V-PG-DEL-02",
            template=env["template_v1"],
        ),
    )
    capture = create_capture(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c01"],
        capture_kind=CaptureKind.MIXED,
    )

    draft_photo = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="draft_ok.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES + b"D1",
        storage=env["storage"],
    )
    other_draft = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="draft_other.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES + b"D2",
        storage=env["storage"],
    )
    future_retention = timezone.now() + timedelta(days=30)
    retained_photo = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="retained_pg.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES + b"RET",
        storage=env["storage"],
        retention_until=future_retention,
    )
    snap_photo = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="snap_pg.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES + b"SNP",
        storage=env["storage"],
        visibility=VisibilityLevel.OWNER_VISIBLE,
    )

    # 1. Avec GUC posé mais SANS ActivityLog MEDIA_DELETED -> bloqué par PostgreSQL
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            "SELECT set_config('artec.controlled_media_delete_id', %s, true)",
            [str(draft_photo.id)],
        )
        cursor.execute("DELETE FROM inspections_mediaasset WHERE id = %s", [str(draft_photo.id)])
    assert MediaAsset.objects.filter(pk=draft_photo.id).exists()
    assert env["storage"].exists(draft_photo.original_storage_key)

    # 2. Avec GUC + ActivityLog au motif vide/blanc -> bloqué par PostgreSQL
    with pytest.raises(DatabaseError), transaction.atomic():
        ActivityLog.objects.create(
            property=env["prop_a"],
            actor=env["steward_lead_a"],
            event_type=ActivityEventType.MEDIA_DELETED,
            target_model="MediaAsset",
            target_object_id=draft_photo.id,
            summary="Tentative sans motif",
            visibility=VisibilityLevel.INTERNAL_ONLY,
            payload={"reason": "   "},
        )
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT set_config('artec.controlled_media_delete_id', %s, true)",
                [str(draft_photo.id)],
            )
            cursor.execute(
                "DELETE FROM inspections_mediaasset WHERE id = %s", [str(draft_photo.id)]
            )
    assert MediaAsset.objects.filter(pk=draft_photo.id).exists()
    assert env["storage"].exists(draft_photo.original_storage_key)

    # 3. Durcissement BEFORE UPDATE sur retention_until (effacement ou raccourcissement interdit, allongement autorisé)
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            "UPDATE inspections_mediaasset SET retention_until = NULL WHERE id = %s",
            [str(retained_photo.id)],
        )
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            "UPDATE inspections_mediaasset SET retention_until = %s WHERE id = %s",
            [future_retention - timedelta(days=10), str(retained_photo.id)],
        )
    retained_photo.refresh_from_db()
    assert retained_photo.retention_until == future_retention

    extended_retention = future_retention + timedelta(days=15)
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            "UPDATE inspections_mediaasset SET retention_until = %s WHERE id = %s",
            [extended_retention, str(retained_photo.id)],
        )
    retained_photo.refresh_from_db()
    assert retained_photo.retention_until == extended_retention

    # 4. Suppression sous rétention active (même avec GUC + ActivityLog valide) -> bloquée par PostgreSQL
    with pytest.raises(DatabaseError), transaction.atomic():
        ActivityLog.objects.create(
            property=env["prop_a"],
            actor=env["steward_lead_a"],
            event_type=ActivityEventType.MEDIA_DELETED,
            target_model="MediaAsset",
            target_object_id=retained_photo.id,
            summary="Tentative sous rétention",
            visibility=VisibilityLevel.INTERNAL_ONLY,
            payload={"reason": "Contournement rétention"},
        )
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT set_config('artec.controlled_media_delete_id', %s, true)",
                [str(retained_photo.id)],
            )
            cursor.execute(
                "DELETE FROM inspections_mediaasset WHERE id = %s", [str(retained_photo.id)]
            )
    assert MediaAsset.objects.filter(pk=retained_photo.id).exists()
    assert env["storage"].exists(retained_photo.original_storage_key)

    # 5. Suppression légitime via delete_media_asset() + réinitialisation immédiate du contexte GUC
    draft_id = draft_photo.id
    draft_key = draft_photo.original_storage_key
    with django_capture_on_commit_callbacks(execute=True):
        result = delete_media_asset(
            actor=env["steward_lead_a"],
            media_asset=draft_photo,
            expected_revision=1,
            reason="Doublon retiré avant soumission.",
            storage=env["storage"],
        )
    assert result["deleted_media_asset_id"] == str(draft_id)
    assert not MediaAsset.objects.filter(pk=draft_id).exists()
    assert not env["storage"].exists(draft_key)

    with connection.cursor() as cursor:
        cursor.execute("SELECT COALESCE(current_setting('artec.controlled_media_delete_id', true), '')")
        assert cursor.fetchone()[0] == ""

    # Un DELETE direct ultérieur dans la même transaction reste bloqué
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("DELETE FROM inspections_mediaasset WHERE id = %s", [str(other_draft.id)])
    assert MediaAsset.objects.filter(pk=other_draft.id).exists()

    # 6. Visite publiée (VALIDATED_SHARED) -> suppression SQL d'un média interne bloquée même avec GUC + ActivityLog
    visit = submit_visit_for_review(actor=env["steward_lead_a"], visit=visit)
    visit = validate_and_publish_visit(actor=env["steward_lead_a"], visit=visit)

    with pytest.raises(DatabaseError), transaction.atomic():
        ActivityLog.objects.create(
            property=env["prop_a"],
            actor=env["steward_lead_a"],
            event_type=ActivityEventType.MEDIA_DELETED,
            target_model="MediaAsset",
            target_object_id=other_draft.id,
            summary="Tentative sur visite verrouillée",
            visibility=VisibilityLevel.INTERNAL_ONLY,
            payload={"reason": "Contournement visite verrouillée"},
        )
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT set_config('artec.controlled_media_delete_id', %s, true)",
                [str(other_draft.id)],
            )
            cursor.execute(
                "DELETE FROM inspections_mediaasset WHERE id = %s", [str(other_draft.id)]
            )
    assert MediaAsset.objects.filter(pk=other_draft.id).exists()
    assert env["storage"].exists(other_draft.original_storage_key)

    # 7. Visite rouverte (TO_REVIEW) : média référencé dans VisitPublishedSnapshot -> bloqué en SQL
    #    même avec GUC + ActivityLog valide (le snapshot immuable protège la preuve)
    visit = reopen_visit_for_correction(
        actor=env["steward_lead_a"], visit=visit, reason="Correction mineure."
    )
    with pytest.raises(DatabaseError), transaction.atomic():
        ActivityLog.objects.create(
            property=env["prop_a"],
            actor=env["steward_lead_a"],
            event_type=ActivityEventType.MEDIA_DELETED,
            target_model="MediaAsset",
            target_object_id=snap_photo.id,
            summary="Tentative sur preuve snapshot",
            visibility=VisibilityLevel.INTERNAL_ONLY,
            payload={"reason": "Contournement snapshot"},
        )
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT set_config('artec.controlled_media_delete_id', %s, true)",
                [str(snap_photo.id)],
            )
            cursor.execute("DELETE FROM inspections_mediaasset WHERE id = %s", [str(snap_photo.id)])
    assert MediaAsset.objects.filter(pk=snap_photo.id).exists()
    assert env["storage"].exists(snap_photo.original_storage_key)


@pytest.mark.django_db
def test_level1_security_boundary_demonstrates_guc_and_privileged_sql_role_limitation(
    isolated_33a_env,
):
    """
    Démonstration contrôlée des frontières exactes du Niveau 1 (documentée pour le Niveau 2) :
    - Un appelant SQL détenant déjà les privilèges applicatifs INSERT(timeline_activitylog) +
      DELETE(inspections_mediaasset) peut forger manuellement le GUC + un ActivityLog pour
      supprimer un média brouillon NON protégé par snapshot, rétention ni visite verrouillée
      (ce qui prouve que SET LOCAL n'est PAS une preuve d'identité ni un secret ; le cloisonnement
      des rôles / REVOKE DELETE relève du Niveau 2 avant déploiement staging/prod).
    - En revanche, ce même appelant SQL forgé reste BLOQUÉ par PostgreSQL dès qu'un invariant
      intrinsèque de la base s'applique (média référencé par snapshot publié).
    """
    env = isolated_33a_env
    visit = start_visit(
        actor=env["steward_lead_a"],
        visit=create_visit(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit_code="V-PG-BOUND",
            template=env["template_v1"],
        ),
    )
    capture = create_capture(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c01"],
        capture_kind=CaptureKind.MIXED,
    )
    unprotected_draft = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="brouillon_limite_niv1.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES + b"LIM",
        storage=env["storage"],
    )
    snapshot_bound = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="preuve_verrouillee_snap.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES + b"BND",
        storage=env["storage"],
        visibility=VisibilityLevel.OWNER_VISIBLE,
    )

    # Partie A : démonstration de la limite explicite du Niveau 1 sur un brouillon sans rétention/snapshot
    with transaction.atomic():
        ActivityLog.objects.create(
            property=env["prop_a"],
            actor=None,
            event_type=ActivityEventType.MEDIA_DELETED,
            target_model="MediaAsset",
            target_object_id=unprotected_draft.id,
            summary="Entrée forgée par rôle SQL privilégié (test de limite Niveau 1)",
            visibility=VisibilityLevel.INTERNAL_ONLY,
            payload={"reason": "Démonstration limite GUC + rôle SQL unique"},
        )
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT set_config('artec.controlled_media_delete_id', %s, true)",
                [str(unprotected_draft.id)],
            )
            cursor.execute(
                "DELETE FROM inspections_mediaasset WHERE id = %s",
                [str(unprotected_draft.id)],
            )
            cursor.execute("SELECT set_config('artec.controlled_media_delete_id', '', true)")
    assert not MediaAsset.objects.filter(pk=unprotected_draft.id).exists()
    # Remarque : le fichier physique reste orphelin car le service métier n'a pas été appelé
    assert env["storage"].exists(unprotected_draft.original_storage_key)

    # Partie B : même avec GUC + ActivityLog forgés, PostgreSQL bloque la suppression d'un média
    # référencé dans un snapshot publié (invariant intrinsèque vérifié côté DB)
    visit = submit_visit_for_review(actor=env["steward_lead_a"], visit=visit)
    visit = validate_and_publish_visit(actor=env["steward_lead_a"], visit=visit)
    visit = reopen_visit_for_correction(
        actor=env["steward_lead_a"], visit=visit, reason="Réouverture test limite Niveau 1."
    )
    with pytest.raises(DatabaseError), transaction.atomic():
        ActivityLog.objects.create(
            property=env["prop_a"],
            actor=None,
            event_type=ActivityEventType.MEDIA_DELETED,
            target_model="MediaAsset",
            target_object_id=snapshot_bound.id,
            summary="Entrée forgée sur preuve snapshot",
            visibility=VisibilityLevel.INTERNAL_ONLY,
            payload={"reason": "Tentative contournement preuve snapshot"},
        )
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT set_config('artec.controlled_media_delete_id', %s, true)",
                [str(snapshot_bound.id)],
            )
            cursor.execute(
                "DELETE FROM inspections_mediaasset WHERE id = %s",
                [str(snapshot_bound.id)],
            )
    assert MediaAsset.objects.filter(pk=snapshot_bound.id).exists()
    assert env["storage"].exists(snapshot_bound.original_storage_key)


# ---------------------------------------------------------------------------
# Correctif final 3.3A — Anomalie #1 (snapshots détachés/déplacés) &
# Anomalie #2 (suppression physique différée via transaction.on_commit)
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_snapshot_referenced_media_stays_protected_after_capture_visit_detachment(
    isolated_33a_env,
):
    """
    Anomalie #1a : même si une visite publiée est rouverte (TO_REVIEW) et que Capture.visit_id
    est détaché (NULL), le média référencé dans VisitPublishedSnapshot reste protégé à la fois
    par delete_media_asset() et par le trigger PostgreSQL BEFORE DELETE.
    """
    env = isolated_33a_env
    visit = start_visit(
        actor=env["steward_lead_a"],
        visit=create_visit(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit_code="V-DETACH-01",
            template=env["template_v1"],
        ),
    )
    capture = create_capture(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c01"],
        capture_kind=CaptureKind.PHOTO,
    )
    snap_media = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="preuve_v1_detach.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES + b"DET",
        storage=env["storage"],
        visibility=VisibilityLevel.OWNER_VISIBLE,
    )

    visit = submit_visit_for_review(actor=env["steward_lead_a"], visit=visit)
    visit = validate_and_publish_visit(actor=env["steward_lead_a"], visit=visit)
    visit = reopen_visit_for_correction(
        actor=env["steward_lead_a"], visit=visit, reason="Réouverture test détachement capture."
    )

    # Détachement de Capture.visit_id -> NULL (simulant un contournement ORM/SQL en TO_REVIEW)
    Capture.objects.filter(pk=capture.id).update(visit=None)
    snap_media.refresh_from_db()
    assert snap_media.capture.visit_id is None

    # 1. Le service métier delete_media_asset() doit refuser la suppression
    with pytest.raises(ValidationError):
        delete_media_asset(
            actor=env["steward_lead_a"],
            media_asset=snap_media,
            expected_revision=1,
            reason="Tentative suppression après détachement capture",
            storage=env["storage"],
        )
    assert MediaAsset.objects.filter(pk=snap_media.id).exists()
    assert env["storage"].exists(snap_media.original_storage_key)

    # 2. PostgreSQL (trigger BEFORE DELETE) doit indépendamment refuser même avec GUC + ActivityLog
    with pytest.raises(DatabaseError), transaction.atomic():
        ActivityLog.objects.create(
            property=env["prop_a"],
            actor=env["steward_lead_a"],
            event_type=ActivityEventType.MEDIA_DELETED,
            target_model="MediaAsset",
            target_object_id=snap_media.id,
            summary="Tentative SQL après détachement capture",
            visibility=VisibilityLevel.INTERNAL_ONLY,
            payload={"reason": "Contournement via visit_id=NULL"},
        )
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT set_config('artec.controlled_media_delete_id', %s, true)",
                [str(snap_media.id)],
            )
            cursor.execute(
                "DELETE FROM inspections_mediaasset WHERE id = %s", [str(snap_media.id)]
            )
    assert MediaAsset.objects.filter(pk=snap_media.id).exists()
    assert env["storage"].exists(snap_media.original_storage_key)


@pytest.mark.django_db
def test_snapshot_referenced_media_stays_protected_after_capture_reassigned_to_another_visit(
    isolated_33a_env,
    django_capture_on_commit_callbacks,
):
    """
    Anomalie #1b : si une Capture contenant un média publié en snapshot v1 de visite A1 est
    déplacée vers une autre visite A2 (sans snapshot) de la même propriété, le média reste
    protégé côté service ET côté PostgreSQL. En parallèle, une propriété étrangère (prop_b)
    n'est pas affectée par les snapshots de prop_a (isolation explicite par property_id).
    """
    env = isolated_33a_env
    visit_a1 = start_visit(
        actor=env["steward_lead_a"],
        visit=create_visit(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit_code="V-MOVE-A1",
            template=env["template_v1"],
        ),
    )
    capture_a = create_capture(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit_a1,
        inspection_point=env["point_c01"],
        capture_kind=CaptureKind.PHOTO,
    )
    snap_media = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture_a,
        media_kind=MediaKind.PHOTO,
        original_filename="preuve_v1_move.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES + b"MOV",
        storage=env["storage"],
        visibility=VisibilityLevel.OWNER_VISIBLE,
    )

    visit_a1 = submit_visit_for_review(actor=env["steward_lead_a"], visit=visit_a1)
    visit_a1 = validate_and_publish_visit(actor=env["steward_lead_a"], visit=visit_a1)
    visit_a1 = reopen_visit_for_correction(
        actor=env["steward_lead_a"], visit=visit_a1, reason="Réouverture test déplacement capture."
    )

    visit_a2 = start_visit(
        actor=env["steward_lead_a"],
        visit=create_visit(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit_code="V-MOVE-A2",
            template=env["template_v1"],
        ),
    )
    # Déplacement de la capture vers visit_a2 (qui n'a aucun snapshot)
    Capture.objects.filter(pk=capture_a.id).update(visit=visit_a2)
    snap_media.refresh_from_db()
    assert snap_media.capture.visit_id == visit_a2.id

    # 1. Refus par delete_media_asset()
    with pytest.raises(ValidationError):
        delete_media_asset(
            actor=env["steward_lead_a"],
            media_asset=snap_media,
            expected_revision=1,
            reason="Tentative suppression après déplacement de capture",
            storage=env["storage"],
        )
    assert MediaAsset.objects.filter(pk=snap_media.id).exists()
    assert env["storage"].exists(snap_media.original_storage_key)

    # 2. Refus indépendant par le trigger PostgreSQL BEFORE DELETE
    with pytest.raises(DatabaseError), transaction.atomic():
        ActivityLog.objects.create(
            property=env["prop_a"],
            actor=env["steward_lead_a"],
            event_type=ActivityEventType.MEDIA_DELETED,
            target_model="MediaAsset",
            target_object_id=snap_media.id,
            summary="Tentative SQL après déplacement capture",
            visibility=VisibilityLevel.INTERNAL_ONLY,
            payload={"reason": "Contournement via déplacement visite A2"},
        )
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT set_config('artec.controlled_media_delete_id', %s, true)",
                [str(snap_media.id)],
            )
            cursor.execute(
                "DELETE FROM inspections_mediaasset WHERE id = %s", [str(snap_media.id)]
            )
    assert MediaAsset.objects.filter(pk=snap_media.id).exists()
    assert env["storage"].exists(snap_media.original_storage_key)

    # 3. Vérification de l'isolation par property_id : un brouillon sur prop_b reste supprimable
    visit_b = start_visit(
        actor=env["steward_lead_b"],
        visit=create_visit(
            actor=env["steward_lead_b"],
            prop=env["prop_b"],
            visit_code="V-MOVE-B1",
            template=env["template_v1"],
        ),
    )
    cap_b = create_capture(
        actor=env["steward_lead_b"],
        prop=env["prop_b"],
        visit=visit_b,
        capture_kind=CaptureKind.PHOTO,
    )
    draft_b = store_media_asset(
        actor=env["steward_lead_b"],
        capture=cap_b,
        media_kind=MediaKind.PHOTO,
        original_filename="draft_b.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES + b"B1",
        storage=env["storage"],
    )
    with django_capture_on_commit_callbacks(execute=True):
        delete_media_asset(
            actor=env["steward_lead_b"],
            media_asset=draft_b,
            expected_revision=1,
            reason="Nettoyage brouillon propriété Beta.",
            storage=env["storage"],
        )
    assert not MediaAsset.objects.filter(pk=draft_b.id).exists()
    assert not env["storage"].exists(draft_b.original_storage_key)


@pytest.mark.django_db
def test_delete_media_asset_defers_physical_deletion_until_outer_transaction_commits(
    isolated_33a_env,
    django_capture_on_commit_callbacks,
):
    """
    Anomalie #2 : delete_media_asset() programme la suppression physique via transaction.on_commit().
    - Si une transaction externe fait ROLLBACK après le retour réussi de delete_media_asset(),
      l'enregistrement DB ET le fichier physique restent intacts (aucune perte prématurée).
    - Si la transaction externe fait COMMIT, le fichier physique reste présent tant que le commit
      n'est pas effectif puis est supprimé au commit.
    """
    env = isolated_33a_env
    visit = start_visit(
        actor=env["steward_lead_a"],
        visit=create_visit(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit_code="V-ONCOMMIT-01",
            template=env["template_v1"],
        ),
    )
    capture = create_capture(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        capture_kind=CaptureKind.MIXED,
    )
    photo_rollback = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="rollback_ext.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES + b"RB",
        storage=env["storage"],
    )
    photo_commit = store_media_asset(
        actor=env["steward_lead_a"],
        capture=capture,
        media_kind=MediaKind.PHOTO,
        original_filename="commit_ext.jpg",
        mime_type="image/jpeg",
        content_bytes=MINIMAL_JPEG_BYTES + b"OK",
        storage=env["storage"],
    )
    key_rb = photo_rollback.original_storage_key
    key_ok = photo_commit.original_storage_key

    # Cas A : transaction externe -> delete_media_asset réussit -> rollback externe -> DB + fichier intacts
    with django_capture_on_commit_callbacks(execute=True) as callbacks_rb:
        with pytest.raises(RuntimeError, match="Rollback transaction externe"), transaction.atomic():
            delete_media_asset(
                actor=env["steward_lead_a"],
                media_asset=photo_rollback,
                expected_revision=1,
                reason="Suppression annulée par transaction englobante.",
                storage=env["storage"],
            )
            # Avant le commit de la transaction externe, le fichier physique doit encore exister
            assert env["storage"].exists(key_rb)
            raise RuntimeError("Rollback transaction externe")

    assert callbacks_rb == []
    assert MediaAsset.objects.filter(pk=photo_rollback.id).exists()
    assert env["storage"].exists(key_rb)
    assert not ActivityLog.objects.filter(
        property=env["prop_a"],
        event_type=ActivityEventType.MEDIA_DELETED,
        target_object_id=photo_rollback.id,
    ).exists()

    # Cas B : transaction externe -> delete_media_asset réussit -> commit externe -> fichier supprimé au commit
    with django_capture_on_commit_callbacks(execute=True) as callbacks_ok, transaction.atomic():
        delete_media_asset(
            actor=env["steward_lead_a"],
            media_asset=photo_commit,
            expected_revision=1,
            reason="Suppression confirmée au commit externe.",
            storage=env["storage"],
        )
        # Avant commit effectif de la transaction englobante, le fichier physique existe encore
        assert env["storage"].exists(key_ok)

    assert len(callbacks_ok) == 1
    assert not MediaAsset.objects.filter(pk=photo_commit.id).exists()
    assert not env["storage"].exists(key_ok)
    assert ActivityLog.objects.filter(
        property=env["prop_a"],
        event_type=ActivityEventType.MEDIA_DELETED,
        target_object_id=photo_commit.id,
    ).exists()
