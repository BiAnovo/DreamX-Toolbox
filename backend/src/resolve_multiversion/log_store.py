from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

from .models import BatchEvent


class JsonlLogStore:
    """Append-only UTF-8 JSONL batch logs with bounded, ID-safe reads."""

    _ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,128}\Z")

    def __init__(self, runtime_root: str | Path) -> None:
        self.root = Path(runtime_root).expanduser().resolve() / "logs"
        self._lock = threading.RLock()

    @classmethod
    def _validate_id(cls, batch_id: str) -> str:
        if not cls._ID_PATTERN.fullmatch(batch_id):
            raise ValueError("batch ID contains invalid path characters")
        return batch_id

    def path(self, batch_id: str) -> Path:
        safe_id = self._validate_id(batch_id)
        candidate = (self.root / f"{safe_id}.jsonl").resolve()
        if candidate.parent != self.root:
            raise ValueError("batch log path escaped the log root")
        return candidate

    def append(self, event: BatchEvent) -> None:
        path = self.path(event.batch_id)
        payload = json.dumps(event.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        with self._lock:
            self.root.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(payload)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())

    def read(self, batch_id: str, after_seq: int = 0, limit: int = 200) -> list[BatchEvent]:
        if after_seq < 0:
            raise ValueError("after_seq must be non-negative")
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        path = self.path(batch_id)
        if not path.exists():
            return []
        if not path.is_file():
            raise OSError(f"batch log is not a file: {path}")
        result: list[BatchEvent] = []
        with self._lock, path.open("r", encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, 1):
                if not line.strip():
                    continue
                try:
                    event = BatchEvent.model_validate_json(line)
                except ValueError as exc:
                    raise ValueError(f"invalid JSONL event at line {line_number}: {exc}") from exc
                if event.batch_id != batch_id:
                    raise ValueError(f"batch log contains a foreign event at line {line_number}")
                if event.seq > after_seq:
                    result.append(event)
                    if len(result) >= limit:
                        break
        return result
