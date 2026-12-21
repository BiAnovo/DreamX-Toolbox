from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

from .models import ResolveContext, TrackInfo


REQUIRED_ORIGINAL_AUDIO = tuple(f"DIA_{index:02d}" for index in range(1, 6))
REQUIRED_SUPPORT_AUDIO = tuple(f"BGM_{index:02d}" for index in range(1, 4))
REIMPORTED_DIALOGUE_AUDIO = "DIA_SUM"
_SEMANTIC_AUDIO_NAME = re.compile(r"^(DIA|BGM)_(\d+)$")


@dataclass(frozen=True)
class PreflightResult:
    ok: bool
    errors: tuple[str, ...]
    warnings: tuple[str, ...]


def _named_tracks(context: ResolveContext, kind: str) -> dict[str, list[TrackInfo]]:
    result: dict[str, list[TrackInfo]] = {}
    for track in context.tracks:
        if track.kind == kind:
            result.setdefault(track.name, []).append(track)
    return result


def semantic_audio_groups(audio_names: Iterable[str]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Discover project-specific dialogue and BGM tracks by semantic name."""
    groups: dict[str, set[tuple[int, str]]] = {"DIA": set(), "BGM": set()}
    for name in audio_names:
        match = _SEMANTIC_AUDIO_NAME.fullmatch(name)
        if match:
            groups[match.group(1)].add((int(match.group(2)), name))
    dialogue = tuple(name for _, name in sorted(groups["DIA"]))
    bgm = tuple(name for _, name in sorted(groups["BGM"]))
    return dialogue, bgm


def validate_context(
    context: ResolveContext,
    required_presets: tuple[str, ...] = (),
    require_monitoring: bool = False,
) -> PreflightResult:
    errors = list(context.errors)
    warnings = list(context.warnings)

    if not context.connected:
        errors.append("Resolve 未连接")
    if not context.project:
        errors.append("未检测到当前工程")
    if not context.timeline:
        errors.append("未检测到当前时间线")
    if context.start_frame is None or context.end_frame is None:
        errors.append("无法读取时间线帧范围")
    elif context.end_frame <= context.start_frame:
        errors.append("时间线结束帧必须大于开始帧")

    audio = _named_tracks(context, "audio")
    dialogue_tracks, bgm_tracks = semantic_audio_groups(audio)
    if not dialogue_tracks:
        errors.append("未识别到 DIA_数字 格式的对白轨道")
    if not bgm_tracks:
        errors.append("未识别到 BGM_数字 格式的音乐轨道")
    for name in (*dialogue_tracks, *bgm_tracks):
        if len(audio[name]) > 1:
            errors.append(f"音频轨道名称重复: {name}")
    subtitle_tracks = [track for track in context.tracks if track.kind == "subtitle"]
    if len(subtitle_tracks) == 0:
        errors.append("缺少字幕轨道")
    elif len(subtitle_tracks) > 1:
        warnings.append(f"检测到 {len(subtitle_tracks)} 条字幕轨道；批量导出时必须明确选择一条")

    if require_monitoring and not context.monitoring_supported:
        errors.append("当前 Bridge 不支持 Fairlight 单独监听/屏蔽控制")

    for preset in required_presets:
        if not context.presets.get(preset, False):
            errors.append(f"缺少渲染预设: {preset}")

    return PreflightResult(not errors, tuple(errors), tuple(warnings))


def expected_monitoring_state(version: str, audio_names: tuple[str, ...]) -> dict[str, dict[str, bool]]:
    """Return the absolute Fairlight S/M state for a delivery version."""
    state = {name: {"solo": False, "muted": False} for name in audio_names}
    dialogue_tracks, bgm_tracks = semantic_audio_groups(audio_names)
    if version in {"1_纯净版", "2_有字幕版"}:
        dialogue_tracks = (
            (REIMPORTED_DIALOGUE_AUDIO,)
            if version == "2_有字幕版" and REIMPORTED_DIALOGUE_AUDIO in state
            else dialogue_tracks
        )
        for name in dialogue_tracks:
            if name in state:
                state[name]["solo"] = True
    elif version == "4_人声音效版":
        for name in bgm_tracks:
            if name in state:
                state[name]["muted"] = True
    elif version in {"0_成片", "3_无字幕完整版", "5_SRT"}:
        pass
    else:
        raise ValueError(f"未知版本: {version}")
    return state


def monitoring_contract(
    version: str,
    audio_names: Iterable[str] | None = None,
) -> dict[str, list[str]]:
    """Expose the user-facing S/M groups without depending on unknown tracks."""
    dialogue_tracks, bgm_tracks = (
        semantic_audio_groups(audio_names)
        if audio_names is not None
        else (REQUIRED_ORIGINAL_AUDIO, REQUIRED_SUPPORT_AUDIO)
    )
    if version == "1_纯净版":
        return {"solo": list(dialogue_tracks), "muted": []}
    if version == "2_有字幕版":
        return {"solo": [REIMPORTED_DIALOGUE_AUDIO], "muted": []}
    if version == "4_人声音效版":
        return {"solo": [], "muted": list(bgm_tracks)}
    if version in {"0_成片", "3_无字幕完整版", "5_SRT"}:
        return {"solo": [], "muted": []}
    raise ValueError(f"未知版本: {version}")
