"""Tests TDD comportementaux — Sous-cycle 3.3B : Upload binaire résumable & Synchronisation multimédia."""

import hashlib
import importlib
import json
import uuid
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.apps import apps as django_apps
from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection
from django.test import Client
from django.utils import timezone

from apps.accounts.models import PropertyMembership, User
from apps.accounts.services import seed_default_roles
from apps.core.models import GlobalRole, RoleCode, VisibilityLevel
from apps.inspections.capture_services import (
    CaptureKind,
    MediaKind,
    MediaUploadStatus,
    create_capture,
    delete_media_asset,
    set_media_asset_visibility,
)
from apps.inspections.media_storage import LocalFilesystemMediaStorage
from apps.inspections.models import (
    MediaAsset,
    SyncEntityType,
    SyncOperationReceipt,
    SyncOperationType,
    VisitType,
)
from apps.inspections.services import (
    archive_visit,
    create_visit,
    reopen_visit_for_correction,
    seed_artec_standard_template,
    start_visit,
    submit_visit_for_review,
    validate_and_publish_visit,
)
from apps.properties.models import Property
from apps.timeline.models import ActivityEventType, ActivityLog

# Octets valides par signature binaire (magic bytes), suffisamment longs pour découpage multi-blocs
JPEG_PAYLOAD = (
    b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    + (b"ARTEC-PHOTO-DATA-" * 60)
    + b"\xff\xd9"
)
WEBM_AUDIO_PAYLOAD = b"\x1a\x45\xdf\xa3" + (b"ARTEC-AUDIO-STREAM-" * 50)
MP4_VIDEO_PAYLOAD = (
    b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2mp41" + (b"ARTEC-VIDEO-FRAMES-" * 80)
)
FORGED_HTML_PAYLOAD = b"<!DOCTYPE html><script>alert('xss')</script>" + b"A" * 128

UPLOAD_INIT_URL = "/api/media/uploads/init/"


def _upload_status_url(session_id) -> str:
    return f"/api/media/uploads/{session_id}/"


def _upload_chunk_url(session_id) -> str:
    return f"/api/media/uploads/{session_id}/chunks/"


def _upload_finalize_url(session_id) -> str:
    return f"/api/media/uploads/{session_id}/finalize/"


def _media_stream_url(media_asset_id) -> str:
    return f"/media/{media_asset_id}/stream/"


def _require_upload_session_model():
    """Résout le modèle MediaUploadSession sans ImportError en phase RED."""
    try:
        return django_apps.get_model("inspections", "MediaUploadSession")
    except LookupError as exc:
        pytest.fail(
            f"Le modèle MediaUploadSession n'est pas encore enregistré dans apps.inspections : {exc}"
        )


def _require_upload_services_module():
    """Résout le module apps.inspections.media_upload_services sans ImportError en phase RED."""
    try:
        return importlib.import_module("apps.inspections.media_upload_services")
    except ModuleNotFoundError as exc:
        pytest.fail(
            f"Le module apps.inspections.media_upload_services n'est pas encore implémenté : {exc}"
        )


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _split_chunks(data: bytes, chunk_size: int) -> list[tuple[int, bytes]]:
    return [(offset, data[offset : offset + chunk_size]) for offset in range(0, len(data), chunk_size)]


def _json_post(client: Client, url: str, payload: dict):
    return client.post(url, data=json.dumps(payload), content_type="application/json")


def _put_chunk(client: Client, session_id, *, offset: int, chunk: bytes, chunk_sha256: str | None = None):
    headers = {"HTTP_X_UPLOAD_OFFSET": str(offset)}
    if chunk_sha256 is not None:
        headers["HTTP_X_CHUNK_SHA256"] = chunk_sha256
    return client.put(
        _upload_chunk_url(session_id),
        data=chunk,
        content_type="application/octet-stream",
        **headers,
    )


@pytest.fixture
def env_33b(db, tmp_path, settings):
    """Environnement isolé 3.3B : 2 propriétés, 5 profils, stockage temporaire hors base pilote."""
    storage_root = tmp_path / "artec_media_33b"
    settings.ARTEC_MEDIA_STORAGE_ROOT = storage_root
    settings.ARTEC_MEDIA_UPLOAD_CHUNK_SIZE_BYTES = 512

    roles = seed_default_roles()
    template = seed_artec_standard_template()

    steward_lead_a = User.objects.create_user(
        email="lead.a.33b@test.local",
        password="Password33B!Strong",
        first_name="Lead",
        last_name="Alpha",
        global_role=GlobalRole.STEWARD,
    )
    steward_support_a = User.objects.create_user(
        email="support.a.33b@test.local",
        password="Password33B!Strong",
        first_name="Support",
        last_name="Alpha",
        global_role=GlobalRole.STEWARD,
    )
    owner_a = User.objects.create_user(
        email="owner.a.33b@test.local",
        password="Password33B!Strong",
        first_name="Owner",
        last_name="Alpha",
        global_role=GlobalRole.OWNER,
    )
    occupant_a = User.objects.create_user(
        email="occupant.a.33b@test.local",
        password="Password33B!Strong",
        first_name="Occupant",
        last_name="Alpha",
        global_role=GlobalRole.OWNER,
    )
    contractor_a = User.objects.create_user(
        email="contractor.a.33b@test.local",
        password="Password33B!Strong",
        first_name="Contractor",
        last_name="Alpha",
        global_role=GlobalRole.CONTRACTOR,
    )
    steward_lead_b = User.objects.create_user(
        email="lead.b.33b@test.local",
        password="Password33B!Strong",
        first_name="Lead",
        last_name="Beta",
        global_role=GlobalRole.STEWARD,
    )

    prop_a = Property.objects.create(
        reference_code="P-33B-ALPHA",
        name="Chalet Alpha 33B",
        municipality="Rawdon",
        address_line1="10 chemin Alpha",
    )
    prop_b = Property.objects.create(
        reference_code="P-33B-BETA",
        name="Chalet Beta 33B",
        municipality="Sutton",
        address_line1="20 chemin Beta",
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

    visit_a = create_visit(
        actor=steward_lead_a,
        prop=prop_a,
        visit_code="V-33B-001",
        template=template,
        visit_type=VisitType.BSI,
    )
    visit_a = start_visit(actor=steward_lead_a, visit=visit_a)

    capture_a = create_capture(
        actor=steward_lead_a,
        prop=prop_a,
        visit=visit_a,
        capture_kind=CaptureKind.PHOTO,
        client_sync_id=uuid.uuid4(),
    )

    def _client_for(user: User | None) -> Client:
        client = Client()
        if user is not None:
            client.force_login(user)
        return client

    return {
        "storage_root": storage_root,
        "storage": LocalFilesystemMediaStorage(storage_root),
        "template": template,
        "prop_a": prop_a,
        "prop_b": prop_b,
        "visit_a": visit_a,
        "capture_a": capture_a,
        "steward_lead_a": steward_lead_a,
        "steward_support_a": steward_support_a,
        "owner_a": owner_a,
        "occupant_a": occupant_a,
        "contractor_a": contractor_a,
        "steward_lead_b": steward_lead_b,
        "client_for": _client_for,
    }


@pytest.mark.django_db
def test_resumable_photo_upload_3_phases_http_and_pg_immutability_triggers(env_33b):
    """
    Cycle complet 3 phases HTTP (INIT -> CHUNKS -> FINALIZE) pour une photo JPEG :
    - Crée MediaUploadSession + MediaAsset (INTERNAL_ONLY) -> finalise en UPLOADED_VERIFIED.
    - Enregistre atomiquement SyncOperationReceipt(MEDIA_PHOTO) et ActivityLog(MEDIA_UPLOADED).
    - Nettoie .staging et protège l'original vérifié par les triggers PostgreSQL 3.3A.
    """
    session_model = _require_upload_session_model()
    client = env_33b["client_for"](env_33b["steward_lead_a"])
    capture = env_33b["capture_a"]
    storage = env_33b["storage"]

    init_op_id = uuid.uuid4()
    finalize_op_id = uuid.uuid4()
    media_client_sync_id = uuid.uuid4()
    captured_at = timezone.now() - timedelta(minutes=12)
    expected_sha = _sha256_hex(JPEG_PAYLOAD)

    # Phase 1 : INIT
    init_resp = _json_post(
        client,
        UPLOAD_INIT_URL,
        {
            "property_id": str(env_33b["prop_a"].id),
            "capture_id": str(capture.id),
            "operation_id": str(init_op_id),
            "client_sync_id": str(media_client_sync_id),
            "media_kind": MediaKind.PHOTO,
            "original_filename": "facade_nord.jpg",
            "mime_type": "image/jpeg",
            "file_size_bytes": len(JPEG_PAYLOAD),
            "expected_sha256": expected_sha,
            "client_captured_at": captured_at.isoformat(),
        },
    )
    assert init_resp.status_code == 201, f"INIT attendu 201, reçu {init_resp.status_code}: {init_resp.content}"
    init_data = init_resp.json()
    session_id = init_data["session_id"]
    media_asset_id = init_data["media_asset_id"]
    assert init_data["expected_offset"] == 0
    assert init_data["resumed"] is False
    assert init_data["already_verified"] is False
    assert init_data["chunk_size_bytes"] == 512

    asset = MediaAsset.objects.get(pk=media_asset_id)
    assert asset.upload_status == MediaUploadStatus.INITIATED
    assert asset.visibility == VisibilityLevel.INTERNAL_ONLY

    # Phase 2 : CHUNKS séquentiels (512 octets)
    chunks = _split_chunks(JPEG_PAYLOAD, 512)
    assert len(chunks) >= 3
    for offset, chunk in chunks:
        chunk_resp = _put_chunk(
            client, session_id, offset=offset, chunk=chunk, chunk_sha256=_sha256_hex(chunk)
        )
        assert chunk_resp.status_code == 200, chunk_resp.content
        body = chunk_resp.json()
        assert body["bytes_received"] == offset + len(chunk)
        assert body["duplicate_chunk"] is False

    # Phase 3 : FINALIZE
    finalize_resp = _json_post(
        client,
        _upload_finalize_url(session_id),
        {
            "operation_id": str(finalize_op_id),
            "metadata": {"sync_channel": "mobile_pwa", "device_platform": "ios"},
        },
    )
    assert finalize_resp.status_code == 200, finalize_resp.content
    fin_data = finalize_resp.json()
    assert fin_data["status"] == "CREATED"
    assert fin_data["verified_sha256"] == expected_sha
    assert fin_data["media_asset"]["id"] == media_asset_id
    assert fin_data["media_asset"]["visibility"] == VisibilityLevel.INTERNAL_ONLY
    assert "original_storage_key" not in fin_data["media_asset"]
    assert "storage_backend" not in fin_data["media_asset"]
    assert fin_data["stream_url"] == _media_stream_url(media_asset_id)

    asset.refresh_from_db()
    assert asset.upload_status == MediaUploadStatus.UPLOADED_VERIFIED
    assert asset.sha256 == expected_sha
    assert asset.file_size_bytes == len(JPEG_PAYLOAD)
    assert storage.exists(asset.original_storage_key)
    assert storage.list_staged_keys() == []

    session = session_model.objects.get(pk=session_id)
    assert session.status == "COMPLETED"
    assert session.bytes_received == len(JPEG_PAYLOAD)

    receipt = SyncOperationReceipt.objects.get(operation_id=finalize_op_id)
    assert receipt.entity_type == SyncEntityType.MEDIA_PHOTO
    assert receipt.operation_type == SyncOperationType.CREATE
    assert receipt.target_object_id == asset.id
    assert receipt.client_sync_id == media_client_sync_id
    assert receipt.resulting_revision == 1
    assert receipt.metadata["media_kind"] == MediaKind.PHOTO
    assert receipt.metadata["mime_type"] == "image/jpeg"

    activity = ActivityLog.objects.filter(
        property=env_33b["prop_a"],
        event_type=ActivityEventType.MEDIA_UPLOADED,
        target_object_id=asset.id,
    ).get()
    assert activity.visibility == VisibilityLevel.INTERNAL_ONLY

    # Les triggers PostgreSQL 3.3A protègent immédiatement l'original vérifié
    with pytest.raises(DatabaseError):
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE inspections_mediaasset SET sha256 = %s WHERE id = %s",
                ["0" * 64, str(asset.id)],
            )
    with pytest.raises(DatabaseError):
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM inspections_mediaasset WHERE id = %s", [str(asset.id)])


@pytest.mark.django_db
def test_audio_and_video_uploads_sync_entity_types_and_http_range_streaming(env_33b):
    """
    Téléversement résumable AUDIO (WebM) et VIDEO (MP4) avec reçus MEDIA_AUDIO / MEDIA_VIDEO,
    puis streaming HTTP sécurisé avec prise en charge complète de Range (206 / 416 / nosniff).
    """
    client = env_33b["client_for"](env_33b["steward_lead_a"])
    capture = env_33b["capture_a"]

    cases = [
        (
            MediaKind.AUDIO,
            SyncEntityType.MEDIA_AUDIO,
            "dictee_chauffe_eau.webm",
            "audio/webm",
            WEBM_AUDIO_PAYLOAD,
            {"duration_ms": 18400},
        ),
        (
            MediaKind.VIDEO,
            SyncEntityType.MEDIA_VIDEO,
            "video_pompe.mp4",
            "video/mp4",
            MP4_VIDEO_PAYLOAD,
            {"duration_ms": 12200, "width": 1920, "height": 1080},
        ),
    ]

    for media_kind, expected_entity_type, filename, mime_type, payload, extra_meta in cases:
        init_resp = _json_post(
            client,
            UPLOAD_INIT_URL,
            {
                "property_id": str(env_33b["prop_a"].id),
                "capture_id": str(capture.id),
                "operation_id": str(uuid.uuid4()),
                "client_sync_id": str(uuid.uuid4()),
                "media_kind": media_kind,
                "original_filename": filename,
                "mime_type": mime_type,
                "file_size_bytes": len(payload),
                "expected_sha256": _sha256_hex(payload),
                **extra_meta,
            },
        )
        assert init_resp.status_code == 201, init_resp.content
        session_id = init_resp.json()["session_id"]
        media_asset_id = init_resp.json()["media_asset_id"]

        for offset, chunk in _split_chunks(payload, 512):
            resp = _put_chunk(client, session_id, offset=offset, chunk=chunk)
            assert resp.status_code == 200, resp.content

        fin_op = uuid.uuid4()
        fin_resp = _json_post(client, _upload_finalize_url(session_id), {"operation_id": str(fin_op)})
        assert fin_resp.status_code == 200, fin_resp.content

        receipt = SyncOperationReceipt.objects.get(operation_id=fin_op)
        assert receipt.entity_type == expected_entity_type

        # Streaming complet (200)
        full_resp = client.get(_media_stream_url(media_asset_id))
        assert full_resp.status_code == 200
        assert b"".join(full_resp.streaming_content) == payload
        assert full_resp["Accept-Ranges"] == "bytes"
        assert full_resp["X-Content-Type-Options"] == "nosniff"
        assert full_resp["Cache-Control"] == "private, no-store"

        # Streaming partiel HTTP Range (206 Partial Content)
        range_resp = client.get(_media_stream_url(media_asset_id), HTTP_RANGE="bytes=0-31")
        assert range_resp.status_code == 206
        assert range_resp["Content-Range"] == f"bytes 0-31/{len(payload)}"
        assert range_resp["Content-Length"] == "32"
        assert b"".join(range_resp.streaming_content) == payload[:32]

        # Range hors bornes (416)
        oob_resp = client.get(
            _media_stream_url(media_asset_id), HTTP_RANGE=f"bytes={len(payload) + 10}-{len(payload) + 50}"
        )
        assert oob_resp.status_code == 416
        assert oob_resp["Content-Range"] == f"bytes */{len(payload)}"


@pytest.mark.django_db
def test_network_interruption_resume_exact_offset_and_chunk_idempotence(env_33b):
    """
    Simule une coupure réseau en plein transfert :
    - Reprise exacte via re-INIT (même client_sync_id) et GET status -> renvoie l'offset exact.
    - Rejeu d'un bloc déjà reçu (ACK perdu) -> 200 duplicate_chunk=True sans corruption.
    - Envoi d'un bloc hors ordre (gap) -> 409 CHUNK_OFFSET_CONFLICT avec expected_offset.
    - Finition propre à l'offset de reprise -> SHA-256 vérifié et 0 doublon.
    """
    client = env_33b["client_for"](env_33b["steward_lead_a"])
    capture = env_33b["capture_a"]
    client_sync_id = uuid.uuid4()
    expected_sha = _sha256_hex(JPEG_PAYLOAD)
    chunks = _split_chunks(JPEG_PAYLOAD, 400)
    assert len(chunks) >= 3

    init_payload = {
        "property_id": str(env_33b["prop_a"].id),
        "capture_id": str(capture.id),
        "operation_id": str(uuid.uuid4()),
        "client_sync_id": str(client_sync_id),
        "media_kind": MediaKind.PHOTO,
        "original_filename": "toiture_pan_est.jpg",
        "mime_type": "image/jpeg",
        "file_size_bytes": len(JPEG_PAYLOAD),
        "expected_sha256": expected_sha,
    }
    init_resp = _json_post(client, UPLOAD_INIT_URL, init_payload)
    assert init_resp.status_code == 201, init_resp.content
    session_id = init_resp.json()["session_id"]

    # Envoi du bloc 0 uniquement, puis coupure réseau simulée
    offset_0, chunk_0 = chunks[0]
    r0 = _put_chunk(client, session_id, offset=offset_0, chunk=chunk_0)
    assert r0.status_code == 200
    assert r0.json()["bytes_received"] == len(chunk_0)

    # Interrogation d'état de session après reconnexion
    status_resp = client.get(_upload_status_url(session_id))
    assert status_resp.status_code == 200
    assert status_resp.json()["bytes_received"] == len(chunk_0)
    assert status_resp.json()["expected_offset"] == len(chunk_0)

    # Re-INIT avec le même client_sync_id (nouvel operation_id) -> reprise exacte sur la même session
    resume_payload = {**init_payload, "operation_id": str(uuid.uuid4())}
    resume_resp = _json_post(client, UPLOAD_INIT_URL, resume_payload)
    assert resume_resp.status_code == 200, resume_resp.content
    resume_data = resume_resp.json()
    assert resume_data["session_id"] == session_id
    assert resume_data["resumed"] is True
    assert resume_data["expected_offset"] == len(chunk_0)

    # Rejeu identique du bloc 0 (ACK perdu) -> idempotent
    dup_resp = _put_chunk(client, session_id, offset=offset_0, chunk=chunk_0)
    assert dup_resp.status_code == 200
    assert dup_resp.json()["duplicate_chunk"] is True
    assert dup_resp.json()["bytes_received"] == len(chunk_0)

    # Tentative de bloc hors ordre (saut au bloc 2 avant le bloc 1) -> 409
    offset_2, chunk_2 = chunks[2]
    gap_resp = _put_chunk(client, session_id, offset=offset_2, chunk=chunk_2)
    assert gap_resp.status_code == 409
    assert gap_resp.json()["code"] == "CHUNK_OFFSET_CONFLICT"
    assert gap_resp.json()["expected_offset"] == len(chunk_0)

    # Envoi des blocs restants à partir de l'offset exact
    for offset, chunk in chunks[1:]:
        resp = _put_chunk(client, session_id, offset=offset, chunk=chunk)
        assert resp.status_code == 200, resp.content

    fin_resp = _json_post(client, _upload_finalize_url(session_id), {"operation_id": str(uuid.uuid4())})
    assert fin_resp.status_code == 200, fin_resp.content
    assert fin_resp.json()["verified_sha256"] == expected_sha
    assert MediaAsset.objects.filter(client_sync_id=client_sync_id).count() == 1


@pytest.mark.django_db
def test_offline_association_via_capture_client_sync_id_and_cross_property_anti_idor(env_33b):
    """
    Association hors ligne par capture_client_sync_id sans connaître le UUID serveur de la Capture,
    et blocage anti-IDOR strict si capture_client_sync_id appartient à une autre propriété.
    """
    client_a = env_33b["client_for"](env_33b["steward_lead_a"])
    client_b = env_33b["client_for"](env_33b["steward_lead_b"])
    capture_a = env_33b["capture_a"]
    assert capture_a.client_sync_id is not None

    # Rattachement légitime sur Propriété A uniquement via capture_client_sync_id
    init_resp = _json_post(
        client_a,
        UPLOAD_INIT_URL,
        {
            "property_id": str(env_33b["prop_a"].id),
            "capture_client_sync_id": str(capture_a.client_sync_id),
            "operation_id": str(uuid.uuid4()),
            "client_sync_id": str(uuid.uuid4()),
            "media_kind": MediaKind.PHOTO,
            "original_filename": "offline_link.jpg",
            "mime_type": "image/jpeg",
            "file_size_bytes": len(JPEG_PAYLOAD),
            "expected_sha256": _sha256_hex(JPEG_PAYLOAD),
        },
    )
    assert init_resp.status_code == 201, init_resp.content
    assert init_resp.json()["capture_id"] == str(capture_a.id)

    # Tentative cross-propriété par Intendant B utilisant le capture_client_sync_id de Propriété A
    cross_resp = _json_post(
        client_b,
        UPLOAD_INIT_URL,
        {
            "property_id": str(env_33b["prop_b"].id),
            "capture_client_sync_id": str(capture_a.client_sync_id),
            "operation_id": str(uuid.uuid4()),
            "client_sync_id": str(uuid.uuid4()),
            "media_kind": MediaKind.PHOTO,
            "original_filename": "steal_capture.jpg",
            "mime_type": "image/jpeg",
            "file_size_bytes": len(JPEG_PAYLOAD),
            "expected_sha256": _sha256_hex(JPEG_PAYLOAD),
        },
    )
    assert cross_resp.status_code in {403, 422}
    # Anti-IDOR : aucune fuite de l'ID de capture ni de la propriété A
    assert str(capture_a.id) not in cross_resp.content.decode("utf-8")
    assert str(env_33b["prop_a"].id) not in cross_resp.content.decode("utf-8")


@pytest.mark.django_db
def test_finalize_idempotent_replay_and_operation_id_reuse_conflict(env_33b):
    """
    - Rejeu de FINALIZE avec le même operation_id -> IDEMPOTENT_REPLAY (0 doublon fichier/DB/log).
    - Re-INIT avec le même client_sync_id après vérification -> already_verified=True.
    - Réutilisation du même operation_id pour une autre charge utile ou une autre propriété -> 409
      OPERATION_ID_REUSED sans fuite inter-propriété.
    """
    client_a = env_33b["client_for"](env_33b["steward_lead_a"])
    client_b = env_33b["client_for"](env_33b["steward_lead_b"])
    capture_a = env_33b["capture_a"]
    capture_b = create_capture(
        actor=env_33b["steward_lead_b"],
        prop=env_33b["prop_b"],
        capture_kind=CaptureKind.PHOTO,
    )

    client_sync_id = uuid.uuid4()
    fin_op_id = uuid.uuid4()
    expected_sha = _sha256_hex(JPEG_PAYLOAD)

    init_resp = _json_post(
        client_a,
        UPLOAD_INIT_URL,
        {
            "property_id": str(env_33b["prop_a"].id),
            "capture_id": str(capture_a.id),
            "operation_id": str(uuid.uuid4()),
            "client_sync_id": str(client_sync_id),
            "media_kind": MediaKind.PHOTO,
            "original_filename": "idempotent.jpg",
            "mime_type": "image/jpeg",
            "file_size_bytes": len(JPEG_PAYLOAD),
            "expected_sha256": expected_sha,
        },
    )
    assert init_resp.status_code == 201
    session_id = init_resp.json()["session_id"]
    media_asset_id = init_resp.json()["media_asset_id"]

    for offset, chunk in _split_chunks(JPEG_PAYLOAD, 512):
        assert _put_chunk(client_a, session_id, offset=offset, chunk=chunk).status_code == 200

    first_fin = _json_post(client_a, _upload_finalize_url(session_id), {"operation_id": str(fin_op_id)})
    assert first_fin.status_code == 200
    assert first_fin.json()["status"] == "CREATED"

    # Rejeu idempotent de FINALIZE
    replay_fin = _json_post(client_a, _upload_finalize_url(session_id), {"operation_id": str(fin_op_id)})
    assert replay_fin.status_code == 200
    assert replay_fin.json()["status"] == "IDEMPOTENT_REPLAY"
    assert replay_fin.json()["media_asset"]["id"] == media_asset_id
    assert SyncOperationReceipt.objects.filter(operation_id=fin_op_id).count() == 1
    assert (
        ActivityLog.objects.filter(
            event_type=ActivityEventType.MEDIA_UPLOADED, target_object_id=media_asset_id
        ).count()
        == 1
    )

    # Re-INIT avec le même client_sync_id déjà vérifié -> IDEMPOTENT_REPLAY / already_verified
    reinit = _json_post(
        client_a,
        UPLOAD_INIT_URL,
        {
            "property_id": str(env_33b["prop_a"].id),
            "capture_id": str(capture_a.id),
            "operation_id": str(uuid.uuid4()),
            "client_sync_id": str(client_sync_id),
            "media_kind": MediaKind.PHOTO,
            "original_filename": "idempotent.jpg",
            "mime_type": "image/jpeg",
            "file_size_bytes": len(JPEG_PAYLOAD),
            "expected_sha256": expected_sha,
        },
    )
    assert reinit.status_code == 200
    assert reinit.json()["already_verified"] is True
    assert reinit.json()["status"] == "IDEMPOTENT_REPLAY"
    assert reinit.json()["media_asset_id"] == media_asset_id

    # Réutilisation de fin_op_id sur une autre propriété (B) -> 409 OPERATION_ID_REUSED sans fuite
    init_b = _json_post(
        client_b,
        UPLOAD_INIT_URL,
        {
            "property_id": str(env_33b["prop_b"].id),
            "capture_id": str(capture_b.id),
            "operation_id": str(uuid.uuid4()),
            "client_sync_id": str(uuid.uuid4()),
            "media_kind": MediaKind.PHOTO,
            "original_filename": "other_prop.jpg",
            "mime_type": "image/jpeg",
            "file_size_bytes": len(JPEG_PAYLOAD),
            "expected_sha256": expected_sha,
        },
    )
    assert init_b.status_code == 201
    session_b_id = init_b.json()["session_id"]
    for offset, chunk in _split_chunks(JPEG_PAYLOAD, 512):
        assert _put_chunk(client_b, session_b_id, offset=offset, chunk=chunk).status_code == 200

    reused_resp = _json_post(
        client_b, _upload_finalize_url(session_b_id), {"operation_id": str(fin_op_id)}
    )
    assert reused_resp.status_code == 409
    assert reused_resp.json()["code"] == "OPERATION_ID_REUSED"
    assert reused_resp.json().get("server_state", {}) == {}
    assert str(media_asset_id) not in reused_resp.content.decode("utf-8")


@pytest.mark.django_db
def test_sha256_corruption_forged_magic_bytes_incomplete_and_forbidden_mime(env_33b):
    """
    Rejets d'intégrité et sécurité fichiers :
    1. SHA-256 corrompu -> 422 CHECKSUM_MISMATCH, session/asset FAILED, zéro fichier orphelin.
    2. Magic bytes falsifiés (HTML déguisé en JPEG) -> 422 INVALID_MAGIC_BYTES, zéro fichier promu.
    3. Finalisation incomplète -> 422 INCOMPLETE_UPLOAD sans détruire la session (reprise possible).
    4. MIME interdit (image/svg+xml) ou taille > max -> 422 dès INIT.
    """
    session_model = _require_upload_session_model()
    client = env_33b["client_for"](env_33b["steward_lead_a"])
    capture = env_33b["capture_a"]
    storage = env_33b["storage"]

    # 4. MIME interdit (SVG) dès INIT
    svg_resp = _json_post(
        client,
        UPLOAD_INIT_URL,
        {
            "property_id": str(env_33b["prop_a"].id),
            "capture_id": str(capture.id),
            "operation_id": str(uuid.uuid4()),
            "client_sync_id": str(uuid.uuid4()),
            "media_kind": MediaKind.PHOTO,
            "original_filename": "xss.svg",
            "mime_type": "image/svg+xml",
            "file_size_bytes": 128,
            "expected_sha256": "a" * 64,
        },
    )
    assert svg_resp.status_code == 422

    # 1. Corruption SHA-256 (octets altérés par rapport au SHA-256 déclaré)
    corrupted_bytes = JPEG_PAYLOAD[:-4] + b"XXXX"
    init_corrupt = _json_post(
        client,
        UPLOAD_INIT_URL,
        {
            "property_id": str(env_33b["prop_a"].id),
            "capture_id": str(capture.id),
            "operation_id": str(uuid.uuid4()),
            "client_sync_id": str(uuid.uuid4()),
            "media_kind": MediaKind.PHOTO,
            "original_filename": "corrupt.jpg",
            "mime_type": "image/jpeg",
            "file_size_bytes": len(JPEG_PAYLOAD),
            "expected_sha256": _sha256_hex(JPEG_PAYLOAD),  # SHA du bon fichier, mais envoi altéré
        },
    )
    assert init_corrupt.status_code == 201
    s_corrupt_id = init_corrupt.json()["session_id"]
    a_corrupt_id = init_corrupt.json()["media_asset_id"]
    for offset, chunk in _split_chunks(corrupted_bytes, 512):
        assert _put_chunk(client, s_corrupt_id, offset=offset, chunk=chunk).status_code == 200

    fin_corrupt = _json_post(
        client, _upload_finalize_url(s_corrupt_id), {"operation_id": str(uuid.uuid4())}
    )
    assert fin_corrupt.status_code == 422
    assert fin_corrupt.json()["code"] == "CHECKSUM_MISMATCH"
    asset_corrupt = MediaAsset.objects.get(pk=a_corrupt_id)
    assert asset_corrupt.upload_status == MediaUploadStatus.FAILED
    assert session_model.objects.get(pk=s_corrupt_id).status == "FAILED"
    assert not storage.exists(asset_corrupt.original_storage_key)
    assert storage.list_staged_keys() == []

    # 2. Magic bytes falsifiés (HTML avec bon SHA-256 déclaré comme image/jpeg)
    init_forged = _json_post(
        client,
        UPLOAD_INIT_URL,
        {
            "property_id": str(env_33b["prop_a"].id),
            "capture_id": str(capture.id),
            "operation_id": str(uuid.uuid4()),
            "client_sync_id": str(uuid.uuid4()),
            "media_kind": MediaKind.PHOTO,
            "original_filename": "fake.jpg",
            "mime_type": "image/jpeg",
            "file_size_bytes": len(FORGED_HTML_PAYLOAD),
            "expected_sha256": _sha256_hex(FORGED_HTML_PAYLOAD),
        },
    )
    assert init_forged.status_code == 201
    s_forged_id = init_forged.json()["session_id"]
    a_forged_id = init_forged.json()["media_asset_id"]
    assert _put_chunk(client, s_forged_id, offset=0, chunk=FORGED_HTML_PAYLOAD).status_code == 200
    fin_forged = _json_post(
        client, _upload_finalize_url(s_forged_id), {"operation_id": str(uuid.uuid4())}
    )
    assert fin_forged.status_code == 422
    assert fin_forged.json()["code"] == "INVALID_MAGIC_BYTES"
    asset_forged = MediaAsset.objects.get(pk=a_forged_id)
    assert asset_forged.upload_status == MediaUploadStatus.FAILED
    assert not storage.exists(asset_forged.original_storage_key)
    assert storage.list_staged_keys() == []

    # 3. Finalisation prématurée (INCOMPLETE_UPLOAD) -> session préservée et finalisable ensuite
    init_inc = _json_post(
        client,
        UPLOAD_INIT_URL,
        {
            "property_id": str(env_33b["prop_a"].id),
            "capture_id": str(capture.id),
            "operation_id": str(uuid.uuid4()),
            "client_sync_id": str(uuid.uuid4()),
            "media_kind": MediaKind.PHOTO,
            "original_filename": "incomplete_then_ok.jpg",
            "mime_type": "image/jpeg",
            "file_size_bytes": len(JPEG_PAYLOAD),
            "expected_sha256": _sha256_hex(JPEG_PAYLOAD),
        },
    )
    assert init_inc.status_code == 201
    s_inc_id = init_inc.json()["session_id"]
    chunks = _split_chunks(JPEG_PAYLOAD, 512)
    assert _put_chunk(client, s_inc_id, offset=chunks[0][0], chunk=chunks[0][1]).status_code == 200

    premature = _json_post(client, _upload_finalize_url(s_inc_id), {"operation_id": str(uuid.uuid4())})
    assert premature.status_code == 422
    assert premature.json()["code"] == "INCOMPLETE_UPLOAD"
    assert session_model.objects.get(pk=s_inc_id).status == "UPLOADING"

    for offset, chunk in chunks[1:]:
        assert _put_chunk(client, s_inc_id, offset=offset, chunk=chunk).status_code == 200
    ok_fin = _json_post(client, _upload_finalize_url(s_inc_id), {"operation_id": str(uuid.uuid4())})
    assert ok_fin.status_code == 200


@pytest.mark.django_db
def test_clock_skew_future_and_naive_rejected_past_capture_allowed(env_33b):
    """
    Gestion CLOCK_SKEW conforme à 3.2C :
    - Horodatage futur > +5 min -> 409 CLOCK_SKEW (récupérable).
    - Horodatage naïf (sans fuseau) -> 409 CLOCK_SKEW.
    - Horodatage passé (ex. -4 jours hors ligne) -> accepté avec clock_skew_seconds enregistré.
    """
    client = env_33b["client_for"](env_33b["steward_lead_a"])
    capture = env_33b["capture_a"]
    base = {
        "property_id": str(env_33b["prop_a"].id),
        "capture_id": str(capture.id),
        "media_kind": MediaKind.PHOTO,
        "original_filename": "clock.jpg",
        "mime_type": "image/jpeg",
        "file_size_bytes": len(JPEG_PAYLOAD),
        "expected_sha256": _sha256_hex(JPEG_PAYLOAD),
    }

    # Futur +10 min -> 409 CLOCK_SKEW
    future_resp = _json_post(
        client,
        UPLOAD_INIT_URL,
        {
            **base,
            "operation_id": str(uuid.uuid4()),
            "client_sync_id": str(uuid.uuid4()),
            "client_captured_at": (timezone.now() + timedelta(minutes=10)).isoformat(),
        },
    )
    assert future_resp.status_code == 409
    assert future_resp.json()["code"] == "CLOCK_SKEW"
    assert future_resp.json()["server_state"]["retryable_after_correction"] is True

    # Naïf (sans fuseau) -> 409 CLOCK_SKEW
    naive_resp = _json_post(
        client,
        UPLOAD_INIT_URL,
        {
            **base,
            "operation_id": str(uuid.uuid4()),
            "client_sync_id": str(uuid.uuid4()),
            "client_captured_at": "2026-12-01T10:00:00",
        },
    )
    assert naive_resp.status_code == 409
    assert naive_resp.json()["code"] == "CLOCK_SKEW"

    # Passé (-4 jours) -> accepté et clock_skew_seconds > 0 enregistré dans le reçu
    past_dt = timezone.now() - timedelta(days=4)
    past_resp = _json_post(
        client,
        UPLOAD_INIT_URL,
        {
            **base,
            "operation_id": str(uuid.uuid4()),
            "client_sync_id": str(uuid.uuid4()),
            "client_captured_at": past_dt.isoformat(),
        },
    )
    assert past_resp.status_code == 201
    session_id = past_resp.json()["session_id"]
    for offset, chunk in _split_chunks(JPEG_PAYLOAD, 512):
        assert _put_chunk(client, session_id, offset=offset, chunk=chunk).status_code == 200
    fin_op = uuid.uuid4()
    fin_resp = _json_post(client, _upload_finalize_url(session_id), {"operation_id": str(fin_op)})
    assert fin_resp.status_code == 200
    receipt = SyncOperationReceipt.objects.get(operation_id=fin_op)
    assert receipt.clock_skew_seconds is not None and receipt.clock_skew_seconds > 3 * 86400


@pytest.mark.django_db
def test_http_anti_idor_uploads_streaming_and_published_snapshot_protection(env_33b):
    """
    Garde-fous sécurité & anti-IDOR sur tous les endpoints HTTP 3.3B :
    - Anonyme / Owner / Occupant / Contractor / Steward B bloqués sur init/status/chunk/finalize.
    - Média vérifié interne (défaut) inaccessible en streaming au Owner / Contractor / Steward B (403).
    - Média opt-in OWNER_VISIBLE accessible au Owner UNIQUEMENT après publication (snapshot).
    - Pendant réouverture TO_REVIEW : média publié reste accessible, nouveau média brouillon -> 403.
    - Impossible d'uploader sur une visite VALIDATED_SHARED ou ARCHIVED.
    - Média référencé dans un snapshot publié protégé contre suppression.
    """
    lead_a_client = env_33b["client_for"](env_33b["steward_lead_a"])
    owner_a_client = env_33b["client_for"](env_33b["owner_a"])
    occupant_a_client = env_33b["client_for"](env_33b["occupant_a"])
    contractor_a_client = env_33b["client_for"](env_33b["contractor_a"])
    lead_b_client = env_33b["client_for"](env_33b["steward_lead_b"])
    anon_client = env_33b["client_for"](None)

    capture_a = env_33b["capture_a"]
    visit_a = env_33b["visit_a"]
    base_init = {
        "property_id": str(env_33b["prop_a"].id),
        "capture_id": str(capture_a.id),
        "media_kind": MediaKind.PHOTO,
        "original_filename": "secu.jpg",
        "mime_type": "image/jpeg",
        "file_size_bytes": len(JPEG_PAYLOAD),
        "expected_sha256": _sha256_hex(JPEG_PAYLOAD),
    }

    # Anonyme -> 401/403
    assert _json_post(
        anon_client,
        UPLOAD_INIT_URL,
        {**base_init, "operation_id": str(uuid.uuid4()), "client_sync_id": str(uuid.uuid4())},
    ).status_code in {401, 403}

    # Owner, Occupant, Contractor, Steward B -> 403 sur INIT
    for forbidden_client in (owner_a_client, occupant_a_client, contractor_a_client, lead_b_client):
        resp = _json_post(
            forbidden_client,
            UPLOAD_INIT_URL,
            {**base_init, "operation_id": str(uuid.uuid4()), "client_sync_id": str(uuid.uuid4())},
        )
        assert resp.status_code == 403, f"Attendu 403, reçu {resp.status_code}"

    # Intendant A crée une session ; tous les profils non habilités sont bloqués sur status/chunk/finalize
    init_ok = _json_post(
        lead_a_client,
        UPLOAD_INIT_URL,
        {**base_init, "operation_id": str(uuid.uuid4()), "client_sync_id": str(uuid.uuid4())},
    )
    assert init_ok.status_code == 201
    session_id = init_ok.json()["session_id"]
    media_id = init_ok.json()["media_asset_id"]

    for forbidden_client in (owner_a_client, contractor_a_client, lead_b_client):
        assert forbidden_client.get(_upload_status_url(session_id)).status_code == 403
        assert _put_chunk(forbidden_client, session_id, offset=0, chunk=JPEG_PAYLOAD[:100]).status_code == 403
        assert (
            _json_post(
                forbidden_client, _upload_finalize_url(session_id), {"operation_id": str(uuid.uuid4())}
            ).status_code
            == 403
        )

    # Média encore INITIATED -> streaming refusé même pour Intendant A (403)
    assert lead_a_client.get(_media_stream_url(media_id)).status_code == 403

    # Finalisation par Intendant A
    for offset, chunk in _split_chunks(JPEG_PAYLOAD, 512):
        assert _put_chunk(lead_a_client, session_id, offset=offset, chunk=chunk).status_code == 200
    assert (
        _json_post(
            lead_a_client, _upload_finalize_url(session_id), {"operation_id": str(uuid.uuid4())}
        ).status_code
        == 200
    )

    # Streaming : Intendant A = 200, Owner/Contractor/Steward B/Anonyme = 403 (interne + brouillon)
    assert lead_a_client.get(_media_stream_url(media_id)).status_code == 200
    for forbidden_client in (anon_client, owner_a_client, contractor_a_client, lead_b_client):
        assert forbidden_client.get(_media_stream_url(media_id)).status_code in {401, 403}

    # Opt-in explicite OWNER_VISIBLE + publication visite -> Owner A obtient 200 & 206 Range
    asset = MediaAsset.objects.get(pk=media_id)
    set_media_asset_visibility(
        actor=env_33b["steward_lead_a"],
        media_asset=asset,
        expected_revision=asset.revision,
        visibility=VisibilityLevel.OWNER_VISIBLE,
    )
    # Toujours IN_PROGRESS -> Owner A encore bloqué (403)
    assert owner_a_client.get(_media_stream_url(media_id)).status_code == 403

    visit_a = submit_visit_for_review(actor=env_33b["steward_lead_a"], visit=visit_a)
    visit_a = validate_and_publish_visit(actor=env_33b["steward_lead_a"], visit=visit_a)

    owner_stream = owner_a_client.get(_media_stream_url(media_id), HTTP_RANGE="bytes=0-19")
    assert owner_stream.status_code == 206
    assert b"".join(owner_stream.streaming_content) == JPEG_PAYLOAD[:20]
    assert contractor_a_client.get(_media_stream_url(media_id)).status_code == 403
    assert lead_b_client.get(_media_stream_url(media_id)).status_code == 403

    # Upload interdit sur une visite VALIDATED_SHARED
    locked_resp = _json_post(
        lead_a_client,
        UPLOAD_INIT_URL,
        {**base_init, "operation_id": str(uuid.uuid4()), "client_sync_id": str(uuid.uuid4())},
    )
    assert locked_resp.status_code == 422

    # Réouverture en TO_REVIEW : nouveau média brouillon OWNER_VISIBLE reste bloqué (403) pour Owner A
    visit_a = reopen_visit_for_correction(
        actor=env_33b["steward_lead_a"], visit=visit_a, reason="Ajout photo complémentaire"
    )
    draft_init = _json_post(
        lead_a_client,
        UPLOAD_INIT_URL,
        {**base_init, "operation_id": str(uuid.uuid4()), "client_sync_id": str(uuid.uuid4())},
    )
    assert draft_init.status_code == 201
    draft_session_id = draft_init.json()["session_id"]
    draft_media_id = draft_init.json()["media_asset_id"]
    for offset, chunk in _split_chunks(JPEG_PAYLOAD, 512):
        assert _put_chunk(lead_a_client, draft_session_id, offset=offset, chunk=chunk).status_code == 200
    assert (
        _json_post(
            lead_a_client, _upload_finalize_url(draft_session_id), {"operation_id": str(uuid.uuid4())}
        ).status_code
        == 200
    )
    draft_asset = MediaAsset.objects.get(pk=draft_media_id)
    set_media_asset_visibility(
        actor=env_33b["steward_lead_a"],
        media_asset=draft_asset,
        expected_revision=draft_asset.revision,
        visibility=VisibilityLevel.OWNER_VISIBLE,
    )
    # Photo publiée toujours accessible, photo brouillon bloquée 403
    assert owner_a_client.get(_media_stream_url(media_id)).status_code == 200
    assert owner_a_client.get(_media_stream_url(draft_media_id)).status_code == 403

    # Photo publiée toujours protégée contre suppression (snapshot publié)
    asset.refresh_from_db()
    with pytest.raises(ValidationError):
        delete_media_asset(
            actor=env_33b["steward_lead_a"],
            media_asset=asset,
            expected_revision=asset.revision,
            reason="Tentative suppression snapshot",
            storage=env_33b["storage"],
        )

    # Revalidation puis archivage -> upload également bloqué sur ARCHIVED
    visit_a = validate_and_publish_visit(actor=env_33b["steward_lead_a"], visit=visit_a)
    archive_visit(actor=env_33b["steward_lead_a"], visit=visit_a, reason="Clôture")
    archived_resp = _json_post(
        lead_a_client,
        UPLOAD_INIT_URL,
        {**base_init, "operation_id": str(uuid.uuid4()), "client_sync_id": str(uuid.uuid4())},
    )
    assert archived_resp.status_code == 422


@pytest.mark.django_db
def test_expired_session_cleanup_and_atomic_rollback_compensation(env_33b):
    """
    - Session expirée rejetée et nettoyée sans toucher aux MediaAsset UPLOADED_VERIFIED.
    - Échec DB pendant finalize_media_upload -> compensation physique immédiate (0 fichier orphelin).
    """
    session_model = _require_upload_session_model()
    upload_mod = _require_upload_services_module()
    client = env_33b["client_for"](env_33b["steward_lead_a"])
    capture = env_33b["capture_a"]
    storage = env_33b["storage"]

    # 1. Média vérifié existant (doit rester intact après nettoyage)
    ok_init = _json_post(
        client,
        UPLOAD_INIT_URL,
        {
            "property_id": str(env_33b["prop_a"].id),
            "capture_id": str(capture.id),
            "operation_id": str(uuid.uuid4()),
            "client_sync_id": str(uuid.uuid4()),
            "media_kind": MediaKind.PHOTO,
            "original_filename": "intact.jpg",
            "mime_type": "image/jpeg",
            "file_size_bytes": len(JPEG_PAYLOAD),
            "expected_sha256": _sha256_hex(JPEG_PAYLOAD),
        },
    )
    assert ok_init.status_code == 201
    ok_sid = ok_init.json()["session_id"]
    ok_mid = ok_init.json()["media_asset_id"]
    for offset, chunk in _split_chunks(JPEG_PAYLOAD, 512):
        assert _put_chunk(client, ok_sid, offset=offset, chunk=chunk).status_code == 200
    assert _json_post(client, _upload_finalize_url(ok_sid), {"operation_id": str(uuid.uuid4())}).status_code == 200

    # 2. Session expirée avec bloc partiel en staging
    exp_init = _json_post(
        client,
        UPLOAD_INIT_URL,
        {
            "property_id": str(env_33b["prop_a"].id),
            "capture_id": str(capture.id),
            "operation_id": str(uuid.uuid4()),
            "client_sync_id": str(uuid.uuid4()),
            "media_kind": MediaKind.PHOTO,
            "original_filename": "expired.jpg",
            "mime_type": "image/jpeg",
            "file_size_bytes": len(JPEG_PAYLOAD),
            "expected_sha256": _sha256_hex(JPEG_PAYLOAD),
        },
    )
    assert exp_init.status_code == 201
    exp_sid = exp_init.json()["session_id"]
    exp_mid = exp_init.json()["media_asset_id"]
    assert _put_chunk(client, exp_sid, offset=0, chunk=JPEG_PAYLOAD[:512]).status_code == 200

    session_model.objects.filter(pk=exp_sid).update(expires_at=timezone.now() - timedelta(minutes=5))
    # Upload de bloc sur session expirée -> 422 SESSION_EXPIRED
    expired_chunk = _put_chunk(client, exp_sid, offset=512, chunk=JPEG_PAYLOAD[512:1024])
    assert expired_chunk.status_code == 422
    assert expired_chunk.json()["code"] == "SESSION_EXPIRED"

    # Nettoyage des sessions expirées
    summary = upload_mod.cleanup_expired_upload_sessions(storage=storage)
    assert summary["expired_sessions"] >= 0
    assert MediaAsset.objects.get(pk=exp_mid).upload_status == MediaUploadStatus.FAILED
    assert storage.list_staged_keys() == []
    # Le média déjà vérifié reste 100 % intact
    ok_asset = MediaAsset.objects.get(pk=ok_mid)
    assert ok_asset.upload_status == MediaUploadStatus.UPLOADED_VERIFIED
    assert storage.exists(ok_asset.original_storage_key)

    # 3. Panne DB pendant finalize -> rollback DB + suppression physique du fichier promu (0 orphelin)
    rb_init = _json_post(
        client,
        UPLOAD_INIT_URL,
        {
            "property_id": str(env_33b["prop_a"].id),
            "capture_id": str(capture.id),
            "operation_id": str(uuid.uuid4()),
            "client_sync_id": str(uuid.uuid4()),
            "media_kind": MediaKind.PHOTO,
            "original_filename": "rollback.jpg",
            "mime_type": "image/jpeg",
            "file_size_bytes": len(JPEG_PAYLOAD),
            "expected_sha256": _sha256_hex(JPEG_PAYLOAD),
        },
    )
    assert rb_init.status_code == 201
    rb_sid = rb_init.json()["session_id"]
    rb_mid = rb_init.json()["media_asset_id"]
    for offset, chunk in _split_chunks(JPEG_PAYLOAD, 512):
        assert _put_chunk(client, rb_sid, offset=offset, chunk=chunk).status_code == 200

    rb_asset = MediaAsset.objects.get(pk=rb_mid)
    rb_op_id = uuid.uuid4()
    with patch(
        "apps.inspections.media_upload_services.record_activity",
        side_effect=RuntimeError("Panne DB simulée après promotion"),
    ):
        with pytest.raises(RuntimeError, match="Panne DB simulée"):
            upload_mod.finalize_media_upload(
                actor=env_33b["steward_lead_a"],
                session_id=uuid.UUID(rb_sid),
                operation_id=rb_op_id,
                storage=storage,
            )

    rb_asset.refresh_from_db()
    assert rb_asset.upload_status != MediaUploadStatus.UPLOADED_VERIFIED
    assert not storage.exists(rb_asset.original_storage_key)
    assert not SyncOperationReceipt.objects.filter(operation_id=rb_op_id).exists()


@pytest.mark.django_db
def test_client_sync_id_conflict_retry_after_failure_and_chunk_limits(env_33b):
    """
    - Conflit CLIENT_SYNC_ID_CONFLICT (payload divergent ou autre propriété sans fuite).
    - Reprise propre depuis offset 0 après un échec CHECKSUM_MISMATCH sur le même client_sync_id.
    - Rejet taille maximale dépassée (> 25 Mio PHOTO), bloc > chunk_size_bytes, et X-Chunk-SHA256 invalide.
    """
    client_a = env_33b["client_for"](env_33b["steward_lead_a"])
    client_b = env_33b["client_for"](env_33b["steward_lead_b"])
    capture_a = env_33b["capture_a"]
    capture_b = create_capture(
        actor=env_33b["steward_lead_b"],
        prop=env_33b["prop_b"],
        capture_kind=CaptureKind.PHOTO,
    )

    # Taille > 25 Mio pour PHOTO -> 422 dès INIT
    oversize_resp = _json_post(
        client_a,
        UPLOAD_INIT_URL,
        {
            "property_id": str(env_33b["prop_a"].id),
            "capture_id": str(capture_a.id),
            "operation_id": str(uuid.uuid4()),
            "client_sync_id": str(uuid.uuid4()),
            "media_kind": MediaKind.PHOTO,
            "original_filename": "huge.jpg",
            "mime_type": "image/jpeg",
            "file_size_bytes": 26 * 1024 * 1024,
            "expected_sha256": "b" * 64,
        },
    )
    assert oversize_resp.status_code == 422

    # Session initiale puis tentatives invalides de bloc (checksum bloc invalide + bloc trop gros)
    shared_sync_id = uuid.uuid4()
    good_sha = _sha256_hex(JPEG_PAYLOAD)
    init_resp = _json_post(
        client_a,
        UPLOAD_INIT_URL,
        {
            "property_id": str(env_33b["prop_a"].id),
            "capture_id": str(capture_a.id),
            "operation_id": str(uuid.uuid4()),
            "client_sync_id": str(shared_sync_id),
            "media_kind": MediaKind.PHOTO,
            "original_filename": "retry.jpg",
            "mime_type": "image/jpeg",
            "file_size_bytes": len(JPEG_PAYLOAD),
            "expected_sha256": good_sha,
        },
    )
    assert init_resp.status_code == 201
    sid_1 = init_resp.json()["session_id"]

    # Bloc > chunk_size_bytes (512) -> 422
    too_big_chunk = _put_chunk(client_a, sid_1, offset=0, chunk=JPEG_PAYLOAD[:700])
    assert too_big_chunk.status_code == 422

    # X-Chunk-SHA256 erroné -> 422 CHUNK_CHECKSUM_MISMATCH
    bad_chunk_sha = _put_chunk(
        client_a, sid_1, offset=0, chunk=JPEG_PAYLOAD[:512], chunk_sha256="0" * 64
    )
    assert bad_chunk_sha.status_code == 422
    assert bad_chunk_sha.json()["code"] == "CHUNK_CHECKSUM_MISMATCH"

    # Conflit client_sync_id avec SHA différent sur même propriété -> 409 CLIENT_SYNC_ID_CONFLICT
    div_resp = _json_post(
        client_a,
        UPLOAD_INIT_URL,
        {
            "property_id": str(env_33b["prop_a"].id),
            "capture_id": str(capture_a.id),
            "operation_id": str(uuid.uuid4()),
            "client_sync_id": str(shared_sync_id),
            "media_kind": MediaKind.PHOTO,
            "original_filename": "retry.jpg",
            "mime_type": "image/jpeg",
            "file_size_bytes": len(JPEG_PAYLOAD),
            "expected_sha256": "c" * 64,
        },
    )
    assert div_resp.status_code == 409
    assert div_resp.json()["code"] == "CLIENT_SYNC_ID_CONFLICT"

    # Conflit cross-propriété sur client_sync_id -> 409 sans fuite
    cross_sync = _json_post(
        client_b,
        UPLOAD_INIT_URL,
        {
            "property_id": str(env_33b["prop_b"].id),
            "capture_id": str(capture_b.id),
            "operation_id": str(uuid.uuid4()),
            "client_sync_id": str(shared_sync_id),
            "media_kind": MediaKind.PHOTO,
            "original_filename": "steal.jpg",
            "mime_type": "image/jpeg",
            "file_size_bytes": len(JPEG_PAYLOAD),
            "expected_sha256": good_sha,
        },
    )
    assert cross_sync.status_code == 409
    assert cross_sync.json()["code"] == "CLIENT_SYNC_ID_CONFLICT"
    assert cross_sync.json().get("server_state", {}) == {}
    assert sid_1 not in cross_sync.content.decode("utf-8")

    # Simule un premier transfert corrompu (FAILED), puis nouvelle tentative propre sur le même client_sync_id
    bad_payload = JPEG_PAYLOAD[:-4] + b"ZZZZ"
    for offset, chunk in _split_chunks(bad_payload, 512):
        assert _put_chunk(client_a, sid_1, offset=offset, chunk=chunk).status_code == 200
    assert _json_post(client_a, _upload_finalize_url(sid_1), {"operation_id": str(uuid.uuid4())}).status_code == 422

    retry_init = _json_post(
        client_a,
        UPLOAD_INIT_URL,
        {
            "property_id": str(env_33b["prop_a"].id),
            "capture_id": str(capture_a.id),
            "operation_id": str(uuid.uuid4()),
            "client_sync_id": str(shared_sync_id),
            "media_kind": MediaKind.PHOTO,
            "original_filename": "retry.jpg",
            "mime_type": "image/jpeg",
            "file_size_bytes": len(JPEG_PAYLOAD),
            "expected_sha256": good_sha,
        },
    )
    assert retry_init.status_code == 201, retry_init.content
    sid_2 = retry_init.json()["session_id"]
    assert sid_2 != sid_1
    assert retry_init.json()["expected_offset"] == 0
    for offset, chunk in _split_chunks(JPEG_PAYLOAD, 512):
        assert _put_chunk(client_a, sid_2, offset=offset, chunk=chunk).status_code == 200
    ok_fin = _json_post(client_a, _upload_finalize_url(sid_2), {"operation_id": str(uuid.uuid4())})
    assert ok_fin.status_code == 200
    assert ok_fin.json()["verified_sha256"] == good_sha


@pytest.mark.django_db
def test_staging_crash_trailing_bytes_reconciled_on_resume_and_csrf_enforced(env_33b):
    """
    - Si un crash disque laisse des octets non commités après bytes_received dans .staging,
      la reprise réconcilie proprement la taille disque et finalise un fichier intact.
    - La protection CSRF Django reste active sur les endpoints POST/PUT d'upload.
    """
    session_model = _require_upload_session_model()
    client = env_33b["client_for"](env_33b["steward_lead_a"])
    capture = env_33b["capture_a"]
    storage = env_33b["storage"]
    client_sync_id = uuid.uuid4()
    expected_sha = _sha256_hex(JPEG_PAYLOAD)
    chunks = _split_chunks(JPEG_PAYLOAD, 512)

    # Vérifie que CSRF n'est pas désactivé (@csrf_exempt interdit)
    csrf_client = Client(enforce_csrf_checks=True)
    csrf_client.force_login(env_33b["steward_lead_a"])
    csrf_resp = _json_post(
        csrf_client,
        UPLOAD_INIT_URL,
        {
            "property_id": str(env_33b["prop_a"].id),
            "capture_id": str(capture.id),
            "operation_id": str(uuid.uuid4()),
            "client_sync_id": str(uuid.uuid4()),
            "media_kind": MediaKind.PHOTO,
            "original_filename": "csrf.jpg",
            "mime_type": "image/jpeg",
            "file_size_bytes": len(JPEG_PAYLOAD),
            "expected_sha256": expected_sha,
        },
    )
    assert csrf_resp.status_code == 403

    # Upload du bloc 0, puis injection d'octets fantômes non commités dans le fichier .staging
    init_payload = {
        "property_id": str(env_33b["prop_a"].id),
        "capture_id": str(capture.id),
        "operation_id": str(uuid.uuid4()),
        "client_sync_id": str(client_sync_id),
        "media_kind": MediaKind.PHOTO,
        "original_filename": "crash_recovery.jpg",
        "mime_type": "image/jpeg",
        "file_size_bytes": len(JPEG_PAYLOAD),
        "expected_sha256": expected_sha,
    }
    init_resp = _json_post(client, UPLOAD_INIT_URL, init_payload)
    assert init_resp.status_code == 201
    sid = init_resp.json()["session_id"]
    assert _put_chunk(client, sid, offset=0, chunk=chunks[0][1]).status_code == 200

    session = session_model.objects.get(pk=sid)
    staged_file = storage._resolve_staged_path(session.staging_key)
    with staged_file.open("ab") as fh:
        fh.write(b"UNCOMMITTED-GARBAGE-BYTES")

    # Re-INIT -> réconcilie la taille disque à bytes_received (tronque les octets non commités)
    resume = _json_post(client, UPLOAD_INIT_URL, {**init_payload, "operation_id": str(uuid.uuid4())})
    assert resume.status_code == 200
    assert resume.json()["resumed"] is True
    assert resume.json()["expected_offset"] == len(chunks[0][1])

    for offset, chunk in chunks[1:]:
        assert _put_chunk(client, sid, offset=offset, chunk=chunk).status_code == 200
    fin = _json_post(client, _upload_finalize_url(sid), {"operation_id": str(uuid.uuid4())})
    assert fin.status_code == 200
    assert fin.json()["verified_sha256"] == expected_sha


@pytest.mark.django_db
def test_controlled_delete_on_33b_uploaded_media_and_anti_oracle_rbac_404(env_33b):
    """
    - La suppression contrôlée delete_media_asset() fonctionne sur un média non publié téléversé via
      3.3B (SET_NULL sur MediaUploadSession.media_asset préserve la trace de session sans ProtectedError).
    - Un propriétaire sondant un capture_id inexistant sur INIT reçoit 403 (zéro oracle d'existence).
    - Une session inconnue retourne JSON 404 propre.
    """
    session_model = _require_upload_session_model()
    lead_client = env_33b["client_for"](env_33b["steward_lead_a"])
    owner_client = env_33b["client_for"](env_33b["owner_a"])
    storage = env_33b["storage"]

    # Anti-oracle : Owner sondant un capture_id aléatoire inexistant -> 403 (jamais 422)
    probe_resp = _json_post(
        owner_client,
        UPLOAD_INIT_URL,
        {
            "property_id": str(env_33b["prop_a"].id),
            "capture_id": str(uuid.uuid4()),
            "operation_id": str(uuid.uuid4()),
            "client_sync_id": str(uuid.uuid4()),
            "media_kind": MediaKind.PHOTO,
            "original_filename": "probe.jpg",
            "mime_type": "image/jpeg",
            "file_size_bytes": len(JPEG_PAYLOAD),
            "expected_sha256": _sha256_hex(JPEG_PAYLOAD),
        },
    )
    assert probe_resp.status_code == 403

    # Session inexistante -> JSON 404 propre
    unknown_resp = lead_client.get(_upload_status_url(uuid.uuid4()))
    assert unknown_resp.status_code == 404
    assert unknown_resp.json()["code"] == "NOT_FOUND"

    # Téléversement complet 3.3B puis suppression contrôlée 3.3A (média non publié, sans rétention)
    init_resp = _json_post(
        lead_client,
        UPLOAD_INIT_URL,
        {
            "property_id": str(env_33b["prop_a"].id),
            "capture_id": str(env_33b["capture_a"].id),
            "operation_id": str(uuid.uuid4()),
            "client_sync_id": str(uuid.uuid4()),
            "media_kind": MediaKind.PHOTO,
            "original_filename": "deletable_33b.jpg",
            "mime_type": "image/jpeg",
            "file_size_bytes": len(JPEG_PAYLOAD),
            "expected_sha256": _sha256_hex(JPEG_PAYLOAD),
        },
    )
    assert init_resp.status_code == 201
    sid = init_resp.json()["session_id"]
    mid = init_resp.json()["media_asset_id"]
    for offset, chunk in _split_chunks(JPEG_PAYLOAD, 512):
        assert _put_chunk(lead_client, sid, offset=offset, chunk=chunk).status_code == 200
    assert _json_post(lead_client, _upload_finalize_url(sid), {"operation_id": str(uuid.uuid4())}).status_code == 200

    asset = MediaAsset.objects.get(pk=mid)
    storage_key = asset.original_storage_key
    result = delete_media_asset(
        actor=env_33b["steward_lead_a"],
        media_asset=asset,
        expected_revision=asset.revision,
        reason="Doublon non publié supprimé par service contrôlé",
        storage=storage,
    )
    assert result["deleted_media_asset_id"] == mid
    assert not MediaAsset.objects.filter(pk=mid).exists()
    # La session d'upload reste conservée comme trace d'audit avec media_asset=None
    session = session_model.objects.get(pk=sid)
    assert session.media_asset_id is None
    assert session.status == "COMPLETED"
    assert storage_key  # vérifié présent avant suppression


