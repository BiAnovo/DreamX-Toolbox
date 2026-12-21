from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .models import (
    DeliveryProfile,
    DeliveryProfileCreate,
    DeliveryProfileUpdate,
    VersionId,
    default_render_presets,
    normalize_render_presets,
)


PROFILE_SCHEMA_VERSION = 1
BUILTIN_PROFILE_ID = "default"


class ProfileStoreError(RuntimeError):
    pass


class ProfileStore:
    """Schema-versioned delivery profiles with atomic UTF-8 persistence."""

    def __init__(
        self,
        runtime_root: str | Path,
        default_directories: dict[VersionId, str] | None = None,
    ) -> None:
        self.runtime_root = Path(runtime_root).expanduser().resolve()
        self.path = self.runtime_root / "profiles.json"
        self._lock = threading.RLock()
        if default_directories is None:
            # Imported lazily so JobManager can integrate ProfileStore without a module cycle.
            from .job_manager import VERSION_OUTPUT_FOLDERS

            output_root = Path(r"D:\codex\定稿")
            default_directories = {
                version: str(output_root / VERSION_OUTPUT_FOLDERS[version])
                for version in VersionId
            }
        normalized = self._normalize_directories(default_directories)
        now = datetime.now(timezone.utc)
        self._default = DeliveryProfile(
            id=BUILTIN_PROFILE_ID,
            name="当前定稿目录",
            directories=normalized,
            render_presets=default_render_presets(),
            built_in=True,
            created_at=now,
            updated_at=now,
        )
        self._profiles: dict[str, DeliveryProfile] = {}
        self._load()

    @staticmethod
    def _normalize_directories(
        directories: dict[str, str],
        *,
        allow_custom: bool = False,
        required_entry_ids: set[str] | None = None,
    ) -> dict[str, str]:
        keys = set(directories)
        expected = {version.value for version in VersionId}
        if not allow_custom and keys != expected:
            missing = sorted(expected - keys)
            extra = sorted(str(key) for key in keys - expected)
            raise ProfileStoreError(f"profile directories must map every version; missing={missing}, extra={extra}")
        required = set(required_entry_ids) if required_entry_ids is not None else expected
        if allow_custom and not required.issubset(keys):
            missing = sorted(required - keys)
            raise ProfileStoreError(f"profile directories must include every built-in version; missing={missing}")
        result: dict[str, str] = {}
        for key, value in directories.items():
            raw = str(value).strip()
            if not raw:
                raise ProfileStoreError(f"profile directory is blank for {key}")
            path = Path(raw).expanduser()
            if not path.is_absolute():
                raise ProfileStoreError(f"profile directory must be absolute for {key}: {raw}")
            result[str(key)] = str(path.resolve(strict=False))
        return result

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            if not self.path.is_file():
                raise ProfileStoreError(f"profile store is not a file: {self.path}")
            document = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(document, dict) or document.get("schema_version") != PROFILE_SCHEMA_VERSION:
                raise ProfileStoreError("unsupported profile store schema version")
            raw_profiles = document.get("profiles")
            if not isinstance(raw_profiles, list):
                raise ProfileStoreError("profile store profiles must be a list")
            loaded: dict[str, DeliveryProfile] = {}
            for raw in raw_profiles:
                profile = DeliveryProfile.model_validate(raw)
                if profile.id == BUILTIN_PROFILE_ID or profile.built_in:
                    raise ProfileStoreError("persisted profiles may not replace the built-in default")
                if profile.id in loaded:
                    raise ProfileStoreError(f"duplicate profile ID: {profile.id}")
                profile.directories = self._normalize_directories(
                    profile.directories,
                    allow_custom=bool(profile.entries),
                    required_entry_ids={entry.id for entry in profile.entries},
                )
                for entry in profile.entries:
                    entry.directory = profile.directories[entry.id]
                required_render_ids = {entry.id for entry in profile.entries if entry.artifact != "srt" and entry.render_preset}
                if required_render_ids:
                    profile.render_presets = normalize_render_presets(profile.render_presets, required_render_ids)
                loaded[profile.id] = profile
            names = [profile.name.casefold() for profile in loaded.values()]
            if len(names) != len(set(names)):
                raise ProfileStoreError("profile names must be unique (case-insensitive)")
            if self._default.name.casefold() in names:
                raise ProfileStoreError("a persisted profile conflicts with the built-in profile name")
            self._profiles = loaded
        except ProfileStoreError:
            raise
        except (OSError, ValueError, TypeError) as exc:
            raise ProfileStoreError(f"failed to load profile store: {exc}") from exc

    def _write(self) -> None:
        self.runtime_root.mkdir(parents=True, exist_ok=True)
        document = {
            "schema_version": PROFILE_SCHEMA_VERSION,
            "profiles": [
                profile.model_dump(mode="json")
                for profile in sorted(self._profiles.values(), key=lambda item: item.id)
            ],
        }
        payload = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        temporary = self.path.with_name(f".{self.path.name}.{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
        except OSError as exc:
            raise ProfileStoreError(f"failed to persist profiles: {exc}") from exc
        finally:
            temporary.unlink(missing_ok=True)

    def _assert_unique_name(self, name: str, exclude_id: str | None = None) -> None:
        target = name.casefold()
        profiles = [self._default, *self._profiles.values()]
        if any(profile.id != exclude_id and profile.name.casefold() == target for profile in profiles):
            raise ProfileStoreError(f"profile name already exists: {name}")

    def list(self) -> list[DeliveryProfile]:
        with self._lock:
            custom = sorted(self._profiles.values(), key=lambda item: (item.name.casefold(), item.id))
            return [self._default.model_copy(deep=True), *(item.model_copy(deep=True) for item in custom)]

    def get(self, profile_id: str) -> DeliveryProfile:
        with self._lock:
            if profile_id == BUILTIN_PROFILE_ID:
                return self._default.model_copy(deep=True)
            try:
                return self._profiles[profile_id].model_copy(deep=True)
            except KeyError as exc:
                raise KeyError(profile_id) from exc

    def create(self, request: DeliveryProfileCreate) -> DeliveryProfile:
        with self._lock:
            self._assert_unique_name(request.name)
            now = datetime.now(timezone.utc)
            profile = DeliveryProfile(
                id=uuid.uuid4().hex,
                name=request.name,
                directories=self._normalize_directories(
                    request.directories,
                    allow_custom=bool(request.entries),
                    required_entry_ids={entry.id for entry in request.entries or ()},
                ),
                render_presets=normalize_render_presets(
                    request.render_presets,
                    {entry.id for entry in (request.entries or []) if entry.artifact != "srt" and entry.render_preset}
                    if request.entries is not None else None,
                ),
                entries=(request.entries or []),
                built_in=False,
                created_at=now,
                updated_at=now,
            )
            for entry in profile.entries:
                entry.directory = profile.directories[entry.id]
            self._profiles[profile.id] = profile
            try:
                self._write()
            except Exception:
                self._profiles.pop(profile.id, None)
                raise
            return profile.model_copy(deep=True)

    def update(self, profile_id: str, request: DeliveryProfileUpdate) -> DeliveryProfile:
        with self._lock:
            if profile_id == BUILTIN_PROFILE_ID:
                raise ProfileStoreError("the built-in default profile is immutable")
            if profile_id not in self._profiles:
                raise KeyError(profile_id)
            original = self._profiles[profile_id]
            if request.expected_revision is not None and request.expected_revision != original.revision:
                raise ProfileStoreError(
                    f"profile revision conflict: expected={request.expected_revision}, observed={original.revision}"
                )
            name = request.name if request.name is not None else original.name
            self._assert_unique_name(name, exclude_id=profile_id)
            directories = (
                self._normalize_directories(
                    request.directories,
                    allow_custom=bool(request.entries or original.entries),
                    required_entry_ids={entry.id for entry in (request.entries if request.entries is not None else original.entries)},
                )
                if request.directories is not None
                else original.directories.copy()
            )
            render_presets = (
                normalize_render_presets(
                    request.render_presets,
                    {entry.id for entry in (request.entries if request.entries is not None else original.entries) if entry.artifact != "srt" and entry.render_preset},
                )
                if request.render_presets is not None
                else original.render_presets.copy()
            )
            entries = request.entries if request.entries is not None else original.entries
            updated = original.model_copy(
                update={
                    "name": name,
                    "directories": directories,
                    "render_presets": render_presets,
                    "entries": entries,
                    "revision": original.revision + 1,
                    "updated_at": datetime.now(timezone.utc),
                },
                deep=True,
            )
            for entry in updated.entries:
                entry.directory = directories[entry.id]
            self._profiles[profile_id] = updated
            try:
                self._write()
            except Exception:
                self._profiles[profile_id] = original
                raise
            return updated.model_copy(deep=True)

    def delete(self, profile_id: str) -> DeliveryProfile:
        with self._lock:
            if profile_id == BUILTIN_PROFILE_ID:
                raise ProfileStoreError("the built-in default profile is immutable")
            try:
                removed = self._profiles.pop(profile_id)
            except KeyError as exc:
                raise KeyError(profile_id) from exc
            try:
                self._write()
            except Exception:
                self._profiles[profile_id] = removed
                raise
            return removed.model_copy(deep=True)
