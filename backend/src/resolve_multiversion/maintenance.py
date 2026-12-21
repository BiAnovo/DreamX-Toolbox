from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass


BlockerSupplier = Callable[[], tuple[str, ...]]


class InvalidQuiesceToken(RuntimeError):
    """Raised when a resume request cannot prove ownership of quiesce state."""


@dataclass(frozen=True)
class MaintenanceSnapshot:
    accepting_mutations: bool
    inflight_mutations: int
    quiesce_id_present: bool
    quiesced: bool
    ready_for_restart: bool
    blockers: tuple[str, ...]


class MaintenanceController:
    """Atomically controls HTTP mutation admission during process rollback."""

    def __init__(self) -> None:
        self._condition = threading.Condition(threading.RLock())
        self._transition_lock = threading.Lock()
        self._accepting_mutations = True
        self._inflight_mutations = 0
        self._quiesce_id: str | None = None
        self._quiesced = False

    def admit_mutation(self) -> bool:
        with self._condition:
            if not self._accepting_mutations:
                return False
            self._inflight_mutations += 1
            return True

    def release_mutation(self) -> None:
        with self._condition:
            if self._inflight_mutations <= 0:
                raise RuntimeError("maintenance mutation admission counter underflow")
            self._inflight_mutations -= 1
            self._condition.notify_all()

    def snapshot(self, external_blockers: tuple[str, ...] = ()) -> MaintenanceSnapshot:
        with self._condition:
            blockers: list[str] = []
            if self._inflight_mutations:
                blockers.append("admitted_mutations")
            blockers.extend(external_blockers)
            unique_blockers = tuple(dict.fromkeys(blockers))
            ready = (
                not self._accepting_mutations
                and self._quiesced
                and self._inflight_mutations == 0
                and not unique_blockers
            )
            return MaintenanceSnapshot(
                accepting_mutations=self._accepting_mutations,
                inflight_mutations=self._inflight_mutations,
                quiesce_id_present=self._quiesce_id is not None,
                quiesced=self._quiesced,
                ready_for_restart=ready,
                blockers=unique_blockers,
            )

    def quiesce(
        self,
        blocker_supplier: BlockerSupplier,
        operation_lock: threading.RLock,
        timeout_seconds: float,
    ) -> tuple[str, MaintenanceSnapshot]:
        deadline = time.monotonic() + timeout_seconds
        with self._transition_lock:
            with self._condition:
                if self._accepting_mutations:
                    self._accepting_mutations = False
                    self._quiesce_id = secrets.token_urlsafe(32)
                    self._quiesced = False
                if self._quiesce_id is None:
                    raise RuntimeError("closed mutation admission has no quiesce ID")
                quiesce_id = self._quiesce_id
                if self._quiesced:
                    return quiesce_id, self.snapshot(blocker_supplier())
                while self._inflight_mutations:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return quiesce_id, self.snapshot(blocker_supplier())
                    self._condition.wait(timeout=remaining)

            blockers = blocker_supplier()
            if blockers:
                self._set_quiesced(False)
                return quiesce_id, self.snapshot(blockers)

            remaining = max(0.0, deadline - time.monotonic())
            acquired = operation_lock.acquire(timeout=remaining)
            if not acquired:
                self._set_quiesced(False)
                return quiesce_id, self.snapshot(("operation_lock",))
            try:
                blockers = blocker_supplier()
                if blockers:
                    self._set_quiesced(False)
                    return quiesce_id, self.snapshot(blockers)
                self._set_quiesced(True)
                return quiesce_id, self.snapshot()
            finally:
                operation_lock.release()

    def resume(self, quiesce_id: str, external_blockers: tuple[str, ...] = ()) -> MaintenanceSnapshot:
        with self._transition_lock:
            with self._condition:
                if self._quiesce_id is None or not secrets.compare_digest(self._quiesce_id, quiesce_id):
                    raise InvalidQuiesceToken("maintenance resume requires the matching quiesce ID")
                self._accepting_mutations = True
                self._quiesce_id = None
                self._quiesced = False
                self._condition.notify_all()
            return self.snapshot(external_blockers)

    def _set_quiesced(self, value: bool) -> None:
        with self._condition:
            self._quiesced = value
