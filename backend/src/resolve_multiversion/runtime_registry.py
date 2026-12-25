from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass(frozen=True)
class RuntimeRecord:
    url: str
    port: int
    pid: int
    instance_id: str
    build_id: str | None = None
    started_at: str = ""


def runtime_registry_path() -> Path:
    override = os.environ.get("DREAMX_RUNTIME_REGISTRY_PATH", "").strip()
    if override:
        return Path(override).expanduser().resolve(strict=False)
    appdata = os.environ.get("APPDATA") or str(Path.home())
    return Path(appdata) / "DreamX-Toolbox" / "runtime.json"


def register_runtime(
    *,
    port: int,
    instance_id: str,
    host: str = "127.0.0.1",
    build_id: str | None = None,
    path: Path | None = None,
) -> Path:
    target = path or runtime_registry_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    record = RuntimeRecord(
        url=f"http://{host}:{port}",
        port=int(port),
        pid=os.getpid(),
        instance_id=instance_id,
        build_id=(build_id or "").strip() or None,
        started_at=datetime.now(timezone.utc).isoformat(),
    )
    payload = json.dumps(asdict(record), ensure_ascii=False, indent=2)

    fd, tmp_name = tempfile.mkstemp(prefix=".runtime-", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return target


def read_runtime(path: Path | None = None) -> RuntimeRecord | None:
    target = path or runtime_registry_path()
    if not target.is_file():
        return None
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(raw, dict):
        return None
    url = str(raw.get("url") or "").strip().rstrip("/")
    instance_id = str(raw.get("instance_id") or "").strip()
    try:
        port = int(raw.get("port") or 0)
        pid = int(raw.get("pid") or 0)
    except (TypeError, ValueError):
        return None
    if not url or not instance_id or not (1 <= port <= 65535) or pid < 1:
        return None
    build_id = raw.get("build_id")
    started_at = str(raw.get("started_at") or "")
    return RuntimeRecord(
        url=url,
        port=port,
        pid=pid,
        instance_id=instance_id,
        build_id=str(build_id).strip() if build_id else None,
        started_at=started_at,
    )


def unregister_runtime(*, instance_id: str, path: Path | None = None) -> bool:
    target = path or runtime_registry_path()
    existing = read_runtime(target)
    if existing is None or existing.instance_id != instance_id:
        return False
    try:
        target.unlink()
        return True
    except OSError:
        return False
