from __future__ import annotations

import re
from collections.abc import Iterable

from .models import AudioRoleMapping, TrackInfo, VersionId


_PART = re.compile(r"^A(\d+)(?:\s*(?:~|-)\s*A?(\d+))?$")


class AudioRoleError(ValueError):
    pass


def parse_track_expression(expression: str, *, allow_empty: bool = False) -> tuple[int, ...]:
    """Parse ``A1~A4,A7`` without guessing malformed user input."""
    raw = expression.strip().upper()
    if not raw:
        if allow_empty:
            return ()
        raise AudioRoleError("track range is required")
    indices: list[int] = []
    for part in raw.split(","):
        match = _PART.fullmatch(part.strip())
        if match is None:
            raise AudioRoleError(f"invalid audio-track range: {part!r}")
        start = int(match.group(1))
        end = int(match.group(2) or start)
        if start < 1 or end < 1 or end < start:
            raise AudioRoleError(f"invalid audio-track range: {part!r}")
        indices.extend(range(start, end + 1))
    if len(set(indices)) != len(indices):
        raise AudioRoleError("a role cannot contain the same audio track more than once")
    return tuple(indices)


def resolve_mapping(mapping: AudioRoleMapping) -> dict[str, tuple[int, ...]]:
    roles = {
        "DIA": parse_track_expression(mapping.dia),
        "BGM": parse_track_expression(mapping.bgm),
        "RAW": parse_track_expression(mapping.raw, allow_empty=True),
    }
    owners: dict[int, str] = {}
    for role, indices in roles.items():
        for index in indices:
            previous = owners.setdefault(index, role)
            if previous != role:
                raise AudioRoleError(f"A{index} overlaps {previous} and {role}")
    return roles


def renamed_tracks(mapping: AudioRoleMapping) -> dict[int, str]:
    resolved = resolve_mapping(mapping)
    result: dict[int, str] = {}
    for role, indices in resolved.items():
        for ordinal, index in enumerate(indices, 1):
            result[index] = f"{role}_{ordinal:02d}"
    return result


def mapping_preview(mapping: AudioRoleMapping, tracks: Iterable[TrackInfo]) -> dict[str, list[str]]:
    audio_tracks = [track for track in tracks if track.kind == "audio"]
    audio = {track.index: track.name for track in audio_tracks}
    planned = renamed_tracks(mapping)
    missing = sorted(index for index in planned if index not in audio)
    if missing:
        raise AudioRoleError("audio tracks do not exist: " + ", ".join(f"A{index}" for index in missing))
    final_names = [planned.get(track.index, track.name) for track in audio_tracks]
    if any(not name.strip() for name in final_names) or len(set(final_names)) != len(final_names):
        raise AudioRoleError("audio track names must be unique after role rename")
    preview: dict[str, list[str]] = {"DIA": [], "BGM": [], "RAW": []}
    for index, new_name in sorted(planned.items()):
        source_name = audio[index]
        if source_name == new_name:
            continue
        preview[new_name.split("_", 1)[0]].append(f"A{index}: {source_name} -> {new_name}")
    return preview


def absolute_monitoring(mapping: AudioRoleMapping, version: VersionId, tracks: Iterable[TrackInfo]) -> dict[str, dict[str, bool]]:
    audio = [track for track in tracks if track.kind == "audio"]
    planned = renamed_tracks(mapping)
    states = {
        planned.get(track.index, track.name): {"solo": False, "muted": False}
        for track in audio
    }
    if len(states) != len(audio):
        raise AudioRoleError("audio track names must be unique after role rename")
    if version in {VersionId.V1, VersionId.V2}:
        for index, name in planned.items():
            if name.startswith("DIA_"):
                states[name]["solo"] = True
    elif version == VersionId.V4:
        for index, name in planned.items():
            if name.startswith("BGM_"):
                states[name]["muted"] = True
    return states


def absolute_track_enablement(
    mapping: AudioRoleMapping,
    version: VersionId,
    tracks: Iterable[TrackInfo],
) -> dict[str, bool]:
    """Translate the role mix contract into a complete task-timeline enable mask."""
    if version not in {VersionId.V0, VersionId.V1, VersionId.V2, VersionId.V3, VersionId.V4}:
        raise AudioRoleError(f"version {version.value} does not own a task timeline")
    audio = [track for track in tracks if track.kind == "audio"]
    if version == VersionId.V0:
        roles = {
            "DIA": (),
            "BGM": (),
            "RAW": parse_track_expression(mapping.raw, allow_empty=True),
        }
        planned: dict[int, str] = {}
    else:
        roles = resolve_mapping(mapping)
        planned = renamed_tracks(mapping)
    dialogue = set(roles["DIA"])
    bgm = set(roles["BGM"])
    raw = set(roles["RAW"])
    states: dict[str, bool] = {}
    for track in audio:
        name = planned.get(track.index, track.name)
        if name in states:
            raise AudioRoleError("audio track names must be unique after role rename")
        if track.index in raw:
            states[name] = False
        elif version == VersionId.V0:
            states[name] = track.enabled
        elif version in {VersionId.V1, VersionId.V2}:
            states[name] = track.index in dialogue
        elif version == VersionId.V4:
            states[name] = track.index not in bgm
        else:
            states[name] = True
    return states


def absolute_track_enablement_by_index(
    mapping: AudioRoleMapping,
    version: VersionId,
    tracks: Iterable[TrackInfo],
) -> dict[int, bool]:
    """Build a complete audio mask without depending on mutable track names."""
    if version not in {VersionId.V0, VersionId.V1, VersionId.V2, VersionId.V3, VersionId.V4}:
        raise AudioRoleError(f"version {version.value} does not own a task timeline")
    if version == VersionId.V0:
        roles = {
            "DIA": (),
            "BGM": (),
            "RAW": parse_track_expression(mapping.raw, allow_empty=True),
        }
    else:
        roles = resolve_mapping(mapping)
    dialogue = set(roles["DIA"])
    bgm = set(roles["BGM"])
    raw = set(roles["RAW"])
    result: dict[int, bool] = {}
    for track in tracks:
        if track.kind != "audio":
            continue
        if track.index in result:
            raise AudioRoleError(f"duplicate audio track index: A{track.index}")
        if track.index in raw:
            result[track.index] = False
        elif version == VersionId.V0:
            result[track.index] = track.enabled
        elif version in {VersionId.V1, VersionId.V2}:
            result[track.index] = track.index in dialogue
        elif version == VersionId.V4:
            result[track.index] = track.index not in bgm
        else:
            result[track.index] = True
    return result
