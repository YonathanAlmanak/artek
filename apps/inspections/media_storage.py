"""
Couche d'abstraction du stockage binaire hors PostgreSQL — Sous-cycle 3.3A.

Dev/Test : LocalFilesystemMediaStorage (hors dépôt Git / répertoire temporaire).
Prod (3.3F / Phase 5) : NextcloudWebDAVMediaStorage sous la même interface.

Stratégie anti-orphelins :
1. Écriture dans .staging/<staging_key> avec calcul SHA-256 réel.
2. Promotion atomique (os.replace) vers la clé finale immuable (refus d'écrasement).
3. Compensation (delete_key / cleanup_staged) en cas d'échec de validation, de transaction DB
   ou de journalisation ActivityLog.
4. Nettoyage périodique des fichiers temporaires orphelins (cleanup_stale_staged_files).
"""

import hashlib
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Protocol

STAGING_SUBDIR = ".staging"
HASH_CHUNK_SIZE = 64 * 1024


class MediaStorageError(RuntimeError):
    """Erreur structurée levée lors d'un échec de lecture, staging, promotion ou suppression binaire."""


@dataclass(frozen=True)
class StoredBlobInfo:
    storage_backend: str
    storage_key: str
    sha256: str
    file_size_bytes: int


class MediaStorageBackend(Protocol):
    backend_name: str

    def stage_bytes(self, staging_key: str, data: bytes) -> StoredBlobInfo: ...

    def promote_staged(self, staging_key: str, final_storage_key: str) -> StoredBlobInfo: ...

    def cleanup_staged(self, staging_key: str) -> bool: ...

    def list_staged_keys(self) -> list[str]: ...

    def cleanup_stale_staged_files(self, *, max_age_seconds: int = 3600) -> list[str]: ...

    def put_bytes(self, storage_key: str, data: bytes) -> StoredBlobInfo: ...

    def open_stream(self, storage_key: str) -> BinaryIO: ...

    def exists(self, storage_key: str) -> bool: ...

    def size(self, storage_key: str) -> int: ...

    def delete_key(self, storage_key: str) -> None: ...


def _hash_and_measure_file(path: Path) -> tuple[str, int]:
    """Calcule l'empreinte SHA-256 hexadécimale et la taille réelle sur le fichier écrit sur disque."""
    digest = hashlib.sha256()
    total_bytes = 0
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(HASH_CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
            total_bytes += len(chunk)
    return digest.hexdigest(), total_bytes


class LocalFilesystemMediaStorage:
    """
    Stockage binaire local hors PostgreSQL avec staging atomique, garde anti-traversée
    de chemin et nettoyage des fichiers temporaires orphelins.
    """

    backend_name = "local_fs"

    def __init__(self, base_dir: Path | str) -> None:
        self.base_dir = Path(base_dir).resolve()
        self.staging_dir = (self.base_dir / STAGING_SUBDIR).resolve()

    def _resolve_under(self, root: Path, relative_key: str, *, allow_staging_prefix: bool) -> Path:
        clean_key = (relative_key or "").strip().replace("\\", "/")
        if not clean_key or clean_key.startswith("/") or clean_key.startswith("~"):
            raise MediaStorageError(f"Clé de stockage invalide : {relative_key!r}")
        parts = [p for p in clean_key.split("/") if p]
        if any(p in {".", ".."} for p in parts):
            raise MediaStorageError(f"Traversée de répertoire interdite : {relative_key!r}")
        if not allow_staging_prefix and parts[0] == STAGING_SUBDIR:
            raise MediaStorageError(
                f"Accès direct au répertoire temporaire {STAGING_SUBDIR} interdit : {relative_key!r}"
            )
        target = (root / Path(*parts)).resolve()
        if not target.is_relative_to(root):
            raise MediaStorageError(f"Chemin hors racine de stockage refusé : {relative_key!r}")
        return target

    def _resolve_final_path(self, storage_key: str) -> Path:
        return self._resolve_under(self.base_dir, storage_key, allow_staging_prefix=False)

    def _resolve_staged_path(self, staging_key: str) -> Path:
        return self._resolve_under(self.staging_dir, staging_key, allow_staging_prefix=True)

    def stage_bytes(self, staging_key: str, data: bytes) -> StoredBlobInfo:
        """Écrit les octets en zone .staging, fsync puis retourne l'empreinte réelle sur disque."""
        staged_path = self._resolve_staged_path(staging_key)
        staged_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with staged_path.open("wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            sha256_hex, total_bytes = _hash_and_measure_file(staged_path)
        except OSError as exc:
            try:
                staged_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise MediaStorageError(f"Échec d'écriture en staging ({staging_key}) : {exc}") from exc

        return StoredBlobInfo(
            storage_backend=self.backend_name,
            storage_key=staging_key,
            sha256=sha256_hex,
            file_size_bytes=total_bytes,
        )

    def promote_staged(self, staging_key: str, final_storage_key: str) -> StoredBlobInfo:
        """
        Déplace atomiquement un fichier de .staging vers sa clé finale immuable.
        Refuse d'écraser une clé finale déjà existante.
        """
        staged_path = self._resolve_staged_path(staging_key)
        final_path = self._resolve_final_path(final_storage_key)

        if not staged_path.is_file():
            raise MediaStorageError(f"Fichier temporaire introuvable en staging : {staging_key!r}")
        if final_path.exists():
            raise MediaStorageError(
                f"La clé de stockage finale existe déjà (immuabilité protégée) : {final_storage_key!r}"
            )

        final_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            sha256_hex, total_bytes = _hash_and_measure_file(staged_path)
            os.replace(staged_path, final_path)
        except OSError as exc:
            raise MediaStorageError(
                f"Échec de promotion atomique vers {final_storage_key!r} : {exc}"
            ) from exc

        return StoredBlobInfo(
            storage_backend=self.backend_name,
            storage_key=final_storage_key,
            sha256=sha256_hex,
            file_size_bytes=total_bytes,
        )

    def cleanup_staged(self, staging_key: str) -> bool:
        """Supprime un fichier temporaire de .staging s'il existe (idempotent)."""
        try:
            staged_path = self._resolve_staged_path(staging_key)
        except MediaStorageError:
            return False
        if staged_path.is_file():
            staged_path.unlink(missing_ok=True)
            return True
        return False

    def list_staged_keys(self) -> list[str]:
        """Liste les clés temporaires actuellement présentes dans .staging."""
        if not self.staging_dir.exists():
            return []
        keys: list[str] = []
        for path in self.staging_dir.rglob("*"):
            if path.is_file():
                keys.append(path.relative_to(self.staging_dir).as_posix())
        return sorted(keys)

    def cleanup_stale_staged_files(self, *, max_age_seconds: int = 3600) -> list[str]:
        """
        Nettoie les fichiers temporaires résiduels dans .staging dont l'âge dépasse max_age_seconds.
        Avec max_age_seconds <= 0, nettoie tous les résidus présents.
        """
        if not self.staging_dir.exists():
            return []
        now = time.time()
        removed: list[str] = []
        for path in sorted(self.staging_dir.rglob("*")):
            if not path.is_file():
                continue
            age = now - path.stat().st_mtime
            if max_age_seconds <= 0 or age >= max_age_seconds:
                rel_key = path.relative_to(self.staging_dir).as_posix()
                path.unlink(missing_ok=True)
                removed.append(rel_key)
        return removed

    def put_bytes(self, storage_key: str, data: bytes) -> StoredBlobInfo:
        """Écriture atomique directe via staging interne + promotion."""
        staging_key = f"direct_{hashlib.sha256(storage_key.encode()).hexdigest()[:16]}_{time.time_ns()}.part"
        try:
            self.stage_bytes(staging_key, data)
            return self.promote_staged(staging_key, storage_key)
        except BaseException:
            self.cleanup_staged(staging_key)
            raise

    def open_stream(self, storage_key: str) -> BinaryIO:
        final_path = self._resolve_final_path(storage_key)
        if not final_path.is_file():
            raise FileNotFoundError(storage_key)
        return final_path.open("rb")

    def exists(self, storage_key: str) -> bool:
        try:
            return self._resolve_final_path(storage_key).is_file()
        except MediaStorageError:
            return False

    def size(self, storage_key: str) -> int:
        final_path = self._resolve_final_path(storage_key)
        if not final_path.is_file():
            raise FileNotFoundError(storage_key)
        return final_path.stat().st_size

    def delete_key(self, storage_key: str) -> None:
        final_path = self._resolve_final_path(storage_key)
        final_path.unlink(missing_ok=True)
