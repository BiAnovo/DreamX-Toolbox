from __future__ import annotations

import os
import re
from collections import Counter
from typing import Any, Iterable, Literal

from pydantic import BaseModel, Field

AUDIO_EXTENSIONS = {".aac", ".aiff", ".flac", ".m4a", ".mp3", ".ogg", ".wav", ".wma"}


class CameraRequest(BaseModel):
    scope: Literal["root", "current"] = "root"
    pattern: str = Field(default=r"^(?P<camera>[A-Za-z])\d{3}", min_length=1)
    target_property: str = Field(default="Camera #", min_length=1)
    dedupe_by_path: bool = True
    save_project: bool = True


class CameraClipItem(BaseModel):
    file_name: str
    file_path: str
    current_value: str
    target_value: str | None = None
    status: Literal["will_change", "unchanged", "unmatched", "audio_skipped", "duplicate", "changed", "failed"]
    detail: str | None = None


class CameraScanResult(BaseModel):
    mode: Literal["mock", "resolve"]
    project: str
    scope: Literal["root", "current"]
    pattern: str
    target_property: str
    applied: bool = False
    saved: bool | None = None
    total_scanned: int
    will_change: int
    unchanged: int
    unmatched: int
    audio_skipped: int
    duplicate_skipped: int
    failed: int
    camera_distribution: dict[str, int]
    items: list[CameraClipItem]


_MOCK_CLIPS: list[dict[str, str]] = [
    {"file_name": "A003C163_260908GI.mp4", "file_path": r"D:\Footage\Day01\CamA\A003C163_260908GI.mp4", "camera": ""},
    {"file_name": "A004C012_260908GI.mp4", "file_path": r"D:\Footage\Day01\CamA\A004C012_260908GI.mp4", "camera": "A"},
    {"file_name": "B011C045_260908.mov", "file_path": r"D:\Footage\Day01\CamB\B011C045_260908.mov", "camera": ""},
    {"file_name": "B012C088_260908.mov", "file_path": r"D:\Footage\Day01\CamB\B012C088_260908.mov", "camera": "A"},
    {"file_name": "C001C009_采访主机.mp4", "file_path": r"D:\Footage\Day01\CamC\C001C009_采访主机.mp4", "camera": ""},
    {"file_name": "A003C163_260908GI.mp4", "file_path": r"D:\Footage\Day01\CamA\A003C163_260908GI.mp4", "camera": ""},
    {"file_name": "BGM_高潮情绪配乐.wav", "file_path": r"D:\Audio\BGM\BGM_高潮情绪配乐.wav", "camera": ""},
    {"file_name": "片头包装参考.mp4", "file_path": r"D:\Assets\片头包装参考.mp4", "camera": ""},
]


def _normalize_path(path: str) -> str:
    return os.path.normcase(os.path.normpath(str(path or ""))).replace("\\", "/").rstrip("/")


def _extract_camera(compiled: re.Pattern[str], file_name: str) -> str | None:
    match = compiled.search(file_name)
    if not match:
        return None
    if "camera" in match.groupdict():
        value = match.group("camera")
    elif match.groups():
        value = match.group(1)
    else:
        value = match.group(0)
    value = (value or "").strip()
    return value or None


def _iter_folder_clips(folder: Any) -> Iterable[Any]:
    if folder is None:
        return
    for clip in folder.GetClipList() or []:
        yield clip
    for sub in folder.GetSubFolderList() or []:
        yield from _iter_folder_clips(sub)


def _run_mock(req: CameraRequest, *, apply: bool) -> CameraScanResult:
    try:
        compiled = re.compile(req.pattern)
    except re.error as exc:
        raise ValueError(f"正则表达式语法错误：{exc}") from exc

    seen_paths: set[str] = set()
    dist: Counter[str] = Counter()
    items: list[CameraClipItem] = []
    will_change = unchanged = unmatched = audio_skipped = duplicate_skipped = 0

    for entry in _MOCK_CLIPS:
        file_name = entry["file_name"]
        file_path = entry["file_path"]
        current_value = entry["camera"]
        ext = os.path.splitext(file_path)[1].lower()
        if not file_path or ext in AUDIO_EXTENSIONS:
            audio_skipped += 1
            items.append(CameraClipItem(
                file_name=file_name,
                file_path=file_path,
                current_value=current_value,
                status="audio_skipped",
                detail="音频或无路径素材已忽略",
            ))
            continue

        norm = _normalize_path(file_path)
        if req.dedupe_by_path and norm in seen_paths:
            duplicate_skipped += 1
            items.append(CameraClipItem(
                file_name=file_name,
                file_path=file_path,
                current_value=current_value,
                status="duplicate",
                detail="按路径去重跳过",
            ))
            continue
        seen_paths.add(norm)

        target = _extract_camera(compiled, file_name)
        if target is None:
            unmatched += 1
            items.append(CameraClipItem(
                file_name=file_name,
                file_path=file_path,
                current_value=current_value,
                status="unmatched",
                detail="未匹配机位命名规则",
            ))
            continue

        dist[target] += 1
        if current_value == target:
            unchanged += 1
            items.append(CameraClipItem(
                file_name=file_name,
                file_path=file_path,
                current_value=current_value,
                target_value=target,
                status="unchanged",
            ))
            continue

        will_change += 1
        if apply:
            entry["camera"] = target
            items.append(CameraClipItem(
                file_name=file_name,
                file_path=file_path,
                current_value=current_value,
                target_value=target,
                status="changed",
                detail="已写入模拟媒体池",
            ))
        else:
            items.append(CameraClipItem(
                file_name=file_name,
                file_path=file_path,
                current_value=current_value,
                target_value=target,
                status="will_change",
            ))

    return CameraScanResult(
        mode="mock",
        project="Mock Project",
        scope=req.scope,
        pattern=req.pattern,
        target_property=req.target_property,
        applied=apply,
        saved=True if (apply and req.save_project) else None,
        total_scanned=len(_MOCK_CLIPS),
        will_change=will_change,
        unchanged=unchanged,
        unmatched=unmatched,
        audio_skipped=audio_skipped,
        duplicate_skipped=duplicate_skipped,
        failed=0,
        camera_distribution=dict(sorted(dist.items())),
        items=items,
    )


def run_camera_operation(bridge: Any, req: CameraRequest, *, apply: bool) -> CameraScanResult:
    if getattr(bridge, "mode", "mock") == "mock":
        return _run_mock(req, apply=apply)

    try:
        compiled = re.compile(req.pattern)
    except re.error as exc:
        raise ValueError(f"正则表达式语法错误：{exc}") from exc

    resolve = bridge._connect()  # type: ignore[attr-defined]
    if resolve is None:
        raise RuntimeError("无法连接 DaVinci Resolve，请确认 Resolve 已打开并允许外部脚本。")

    project_manager = resolve.GetProjectManager()
    project = project_manager.GetCurrentProject() if project_manager else None
    if project is None:
        raise RuntimeError("DaVinci Resolve 当前没有打开工程。")

    project_name = str(project.GetName() or "未命名工程")
    pool = project.GetMediaPool()
    if pool is None:
        raise RuntimeError("无法读取当前工程媒体池。")

    folder = pool.GetCurrentFolder() if req.scope == "current" else pool.GetRootFolder()
    if folder is None:
        raise RuntimeError("找不到目标媒体池文件夹。")

    clips = list(_iter_folder_clips(folder))
    seen_paths: set[str] = set()
    dist: Counter[str] = Counter()
    items: list[CameraClipItem] = []
    will_change = unchanged = unmatched = audio_skipped = duplicate_skipped = failed = 0

    for clip in clips:
        try:
            props = clip.GetClipProperty() or {}
            file_name = str(props.get("File Name") or clip.GetName() or "").strip()
            file_path = str(props.get("File Path") or "").strip()
            current_value = str(props.get(req.target_property) or "").strip()
        except Exception as exc:
            failed += 1
            items.append(CameraClipItem(
                file_name="<读取失败>",
                file_path="",
                current_value="",
                status="failed",
                detail=str(exc),
            ))
            continue

        if not file_name:
            continue

        ext = os.path.splitext(file_path)[1].lower()
        if not file_path or ext in AUDIO_EXTENSIONS:
            audio_skipped += 1
            items.append(CameraClipItem(
                file_name=file_name,
                file_path=file_path,
                current_value=current_value,
                status="audio_skipped",
                detail="音频或无路径素材",
            ))
            continue

        norm = _normalize_path(file_path)
        if req.dedupe_by_path and norm in seen_paths:
            duplicate_skipped += 1
            items.append(CameraClipItem(
                file_name=file_name,
                file_path=file_path,
                current_value=current_value,
                status="duplicate",
                detail="按路径去重跳过",
            ))
            continue
        seen_paths.add(norm)

        target = _extract_camera(compiled, file_name)
        if target is None:
            unmatched += 1
            items.append(CameraClipItem(
                file_name=file_name,
                file_path=file_path,
                current_value=current_value,
                status="unmatched",
                detail="未匹配机位命名规则",
            ))
            continue

        dist[target] += 1
        if current_value == target:
            unchanged += 1
            items.append(CameraClipItem(
                file_name=file_name,
                file_path=file_path,
                current_value=current_value,
                target_value=target,
                status="unchanged",
            ))
            continue

        if not apply:
            will_change += 1
            items.append(CameraClipItem(
                file_name=file_name,
                file_path=file_path,
                current_value=current_value,
                target_value=target,
                status="will_change",
            ))
            continue

        try:
            ok = clip.SetMetadata(req.target_property, target)
            if ok is False:
                failed += 1
                items.append(CameraClipItem(
                    file_name=file_name,
                    file_path=file_path,
                    current_value=current_value,
                    target_value=target,
                    status="failed",
                    detail="SetMetadata 返回 False",
                ))
            else:
                will_change += 1
                items.append(CameraClipItem(
                    file_name=file_name,
                    file_path=file_path,
                    current_value=current_value,
                    target_value=target,
                    status="changed",
                ))
        except Exception as exc:
            failed += 1
            items.append(CameraClipItem(
                file_name=file_name,
                file_path=file_path,
                current_value=current_value,
                target_value=target,
                status="failed",
                detail=str(exc),
            ))

    saved: bool | None = None
    if apply and req.save_project:
        try:
            saved = bool(project_manager.SaveProject())
        except Exception:
            saved = False

    return CameraScanResult(
        mode="resolve",
        project=project_name,
        scope=req.scope,
        pattern=req.pattern,
        target_property=req.target_property,
        applied=apply,
        saved=saved,
        total_scanned=len(clips),
        will_change=will_change,
        unchanged=unchanged,
        unmatched=unmatched,
        audio_skipped=audio_skipped,
        duplicate_skipped=duplicate_skipped,
        failed=failed,
        camera_distribution=dict(sorted(dist.items())),
        items=items,
    )
