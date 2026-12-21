from __future__ import annotations

import ctypes
import os
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol


class EditPageControlError(RuntimeError):
    pass


@dataclass(frozen=True)
class ScreenRect:
    left: int
    top: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height


@dataclass(frozen=True)
class PixelImage:
    width: int
    height: int
    bgra: bytes

    def brightness(self, x: int, y: int) -> float:
        if not (0 <= x < self.width and 0 <= y < self.height):
            raise EditPageControlError(f"pixel outside screenshot: {x},{y}")
        offset = (y * self.width + x) * 4
        blue, green, red = self.bgra[offset : offset + 3]
        return (int(red) + int(green) + int(blue)) / 3


@dataclass(frozen=True)
class TrackControlLayout:
    solo_x: int
    mute_x: int
    row_centers: tuple[int, ...]
    dpi_scale: float


@dataclass(frozen=True)
class MonitoringTarget:
    track_index: int
    solo: bool | None = None
    muted: bool | None = None


@dataclass(frozen=True)
class MonitoringForegroundSession:
    hwnd: int
    original_foreground: int
    original_cursor: tuple[int, int]


class EditPageBackend(Protocol):
    def find_resolve_window(self) -> int: ...

    def validate_resolve_window(self, hwnd: int) -> None: ...

    def prepare_resolve_window(self, hwnd: int) -> None: ...

    def window_rect(self, hwnd: int) -> ScreenRect: ...

    def dpi_scale(self, hwnd: int) -> float: ...

    def foreground_window(self) -> int: ...

    def focus_window(self, hwnd: int) -> None: ...

    def cursor_position(self) -> tuple[int, int]: ...

    def set_cursor_position(self, x: int, y: int) -> None: ...

    def capture(self, rect: ScreenRect) -> PixelImage: ...

    def click(self, x: int, y: int) -> None: ...

    def scroll_audio_tracks(
        self,
        direction: str,
        anchor: tuple[int, int] | None = None,
        hwnd: int | None = None,
    ) -> None: ...


def _mean_region(image: PixelImage, center_x: int, center_y: int, radius_x: int, radius_y: int) -> float:
    total = 0.0
    count = 0
    for y in range(center_y - radius_y, center_y + radius_y + 1):
        for x in range(center_x - radius_x, center_x + radius_x + 1):
            total += image.brightness(x, y)
            count += 1
    return total / count


def _boundary_starts(image: PixelImage, dpi_scale: float) -> tuple[int, ...]:
    search_start = round(100 * dpi_scale)
    search_end = min(
        image.width - round(100 * dpi_scale),
        image.width - 1,
    )
    y_start = round(image.height * 0.10)
    y_end = round(image.height * 0.98)
    boundary_y_start = round(image.height * 0.40)
    boundary_y_end = round(image.height * 0.90)
    sample_step = max(1, round(2 * dpi_scale))
    sample_rows = tuple(range(boundary_y_start, boundary_y_end, sample_step))
    minimum_dark = round(len(sample_rows) * 0.70)
    boundary_candidates: list[int] = []
    for x in range(search_start, search_end + 1):
        dark = sum(1 for y in sample_rows if image.brightness(x, y) < 18)
        if dark >= minimum_dark:
            boundary_candidates.append(x)
    if not boundary_candidates:
        raise EditPageControlError("cannot locate the Edit-page track-header boundary")
    starts = [boundary_candidates[0]]
    starts.extend(
        current
        for previous, current in zip(boundary_candidates, boundary_candidates[1:])
        if current > previous + 1
    )
    return tuple(starts)


def _layout_at_boundary(
    image: PixelImage,
    dpi_scale: float,
    boundary_x: int,
) -> TrackControlLayout | None:
    solo_x = boundary_x - round(91.33 * dpi_scale)
    mute_x = boundary_x - round(62.67 * dpi_scale)
    if solo_x <= 0 or mute_x >= image.width:
        return None
    sample_radius = max(4, round(7 * dpi_scale))
    hit_ranges: list[tuple[int, int]] = []
    run_start: int | None = None
    y_start = round(image.height * 0.10)
    y_end = round(image.height * 0.98)
    for y in range(y_start, y_end):
        solo_mean = _mean_region(image, solo_x, y, sample_radius, 0)
        mute_mean = _mean_region(image, mute_x, y, sample_radius, 0)
        hit = solo_mean >= 45 and mute_mean >= 45
        if hit and run_start is None:
            run_start = y
        elif not hit and run_start is not None:
            if y - run_start >= round(8 * dpi_scale):
                hit_ranges.append((run_start, y - 1))
            run_start = None
    if run_start is not None and y_end - run_start >= round(8 * dpi_scale):
        hit_ranges.append((run_start, y_end - 1))
    if not hit_ranges:
        return None

    # Ignore isolated subtitle/header controls and keep the regular audio block.
    groups: list[list[tuple[int, int]]] = []
    current: list[tuple[int, int]] = [hit_ranges[0]]
    for item in hit_ranges[1:]:
        previous_center = sum(current[-1]) / 2
        current_center = sum(item) / 2
        spacing = current_center - previous_center
        if 12 * dpi_scale <= spacing <= 180 * dpi_scale:
            current.append(item)
        else:
            groups.append(current)
            current = [item]
    groups.append(current)
    audio_ranges = max(groups, key=len)
    centers = tuple(round((start + end) / 2) for start, end in audio_ranges)
    if len(centers) > 1:
        spacings = [right - left for left, right in zip(centers, centers[1:])]
        expected_spacing = sum(spacings) / len(spacings)
        if any(
            abs(spacing - expected_spacing) > max(6, round(expected_spacing * 0.20))
            for spacing in spacings
        ):
            return None
    return TrackControlLayout(solo_x, mute_x, centers, dpi_scale)


def locate_visible_track_controls(image: PixelImage, dpi_scale: float) -> TrackControlLayout:
    """Locate the stable audio-row sequence visible in the Edit-page viewport."""
    if not 0.75 <= dpi_scale <= 4.0:
        raise EditPageControlError(f"invalid Resolve DPI scale: {dpi_scale}")
    layouts = tuple(
        layout
        for boundary_x in _boundary_starts(image, dpi_scale)
        if (layout := _layout_at_boundary(image, dpi_scale, boundary_x)) is not None
    )
    if not layouts:
        raise EditPageControlError("no visible Edit-page audio track-control rows found")
    largest_count = max(len(layout.row_centers) for layout in layouts)
    best = tuple(layout for layout in layouts if len(layout.row_centers) == largest_count)
    if len(best) != 1:
        raise EditPageControlError("multiple Edit-page track-header boundaries matched the visible audio rows")
    return best[0]


def locate_track_controls(
    image: PixelImage,
    expected_audio_tracks: int,
    dpi_scale: float,
) -> TrackControlLayout:
    if not 1 <= expected_audio_tracks <= 128:
        raise EditPageControlError(f"invalid audio track count: {expected_audio_tracks}")
    if image.width < round(900 * dpi_scale) or image.height < round(600 * dpi_scale):
        raise EditPageControlError("Resolve window is too small for verified Edit-page track controls")
    layout = locate_visible_track_controls(image, dpi_scale)
    if len(layout.row_centers) < expected_audio_tracks:
        raise EditPageControlError(
            f"only {len(layout.row_centers)} track-control rows are visible; expected {expected_audio_tracks} audio tracks"
        )
    return TrackControlLayout(
        layout.solo_x,
        layout.mute_x,
        layout.row_centers[-expected_audio_tracks:],
        dpi_scale,
    )


def read_button_state(image: PixelImage, x: int, y: int, dpi_scale: float) -> bool:
    mean = _mean_region(image, x, y, max(5, round(8 * dpi_scale)), max(5, round(8 * dpi_scale)))
    if mean <= 80:
        return False
    if mean >= 95:
        return True
    raise EditPageControlError(f"ambiguous S/M visual state at {x},{y}: brightness={mean:.2f}")


def _scroll_audio_tracks(
    backend: EditPageBackend,
    direction: str,
    hwnd: int,
    rect: ScreenRect | None = None,
    layout: TrackControlLayout | None = None,
) -> None:
    method = getattr(backend, "scroll_audio_tracks", None)
    if method is not None:
        anchor = None
        if rect is not None and layout is not None and layout.row_centers:
            anchor = (
                rect.left + max(1, layout.solo_x // 2),
                rect.top + layout.row_centers[len(layout.row_centers) // 2],
            )
        method(direction, anchor, hwnd)


def _capture_without_hover(backend: EditPageBackend, rect: ScreenRect) -> PixelImage:
    backend.set_cursor_position(rect.left + rect.width // 2, rect.top + round(rect.height * 0.30))
    return backend.capture(rect)


def _prepare_resolve_window(backend: EditPageBackend, hwnd: int) -> None:
    method = getattr(backend, "prepare_resolve_window", None)
    if method is not None:
        method(hwnd)


def _validate_resolve_window(backend: EditPageBackend, hwnd: int) -> None:
    method = getattr(backend, "validate_resolve_window", None)
    if method is not None:
        method(hwnd)


_IDENTITY_VERTICAL_SHIFTS = (-2, -1, 0, 1, 2)
# Resolve alternates track-header shading. An odd-row scroll therefore changes
# a small fraction of quantized background pixels even for the same track.
_IDENTITY_MATCH_MAX_MEAN_DELTA = 0.25
_MIN_SCROLL_IDENTITY_OVERLAP = 3


def _row_identity_signatures(
    image: PixelImage,
    layout: TrackControlLayout,
) -> tuple[tuple[bytes, ...], ...]:
    if not layout.row_centers:
        raise EditPageControlError("Edit-page track scrolling produced no rows")
    x_start = max(0, layout.solo_x - round(132 * layout.dpi_scale))
    x_end = min(image.width, layout.solo_x - round(12 * layout.dpi_scale))
    radius_y = max(4, round(8 * layout.dpi_scale))
    if x_end <= x_start:
        raise EditPageControlError("Edit-page track identity region is unavailable")
    signatures: list[tuple[bytes, ...]] = []
    for center_y in layout.row_centers:
        shifted: list[bytes] = []
        for vertical_shift in _IDENTITY_VERTICAL_SHIFTS:
            y_start = center_y - radius_y + vertical_shift
            y_end = center_y + radius_y + vertical_shift + 1
            if y_start < 0 or y_end > image.height:
                raise EditPageControlError("Edit-page track identity region is outside the window")
            values = bytearray()
            for y in range(y_start, y_end):
                start = (y * image.width + x_start) * 4
                end = (y * image.width + x_end) * 4
                row = image.bgra[start:end]
                for offset in range(0, len(row), 4):
                    # Quantization makes matching tolerant of Resolve's
                    # sub-pixel text repaint while retaining names and colors.
                    values.append((int(row[offset]) + int(row[offset + 1]) + int(row[offset + 2])) // 48)
            shifted.append(bytes(values))
        signatures.append(tuple(shifted))
    return tuple(signatures)


def _identity_signatures_match(
    previous: tuple[bytes, ...],
    current: tuple[bytes, ...],
) -> bool:
    reference = previous[_IDENTITY_VERTICAL_SHIFTS.index(0)]
    if not reference or any(len(candidate) != len(reference) for candidate in current):
        return False
    best_delta = min(
        sum(abs(left - right) for left, right in zip(reference, candidate, strict=True)) / len(reference)
        for candidate in current
    )
    return best_delta <= _IDENTITY_MATCH_MAX_MEAN_DELTA


def _track_views_match(
    previous_layout: TrackControlLayout,
    previous_image: PixelImage,
    current_layout: TrackControlLayout,
    current_image: PixelImage,
) -> bool:
    if len(previous_layout.row_centers) != len(current_layout.row_centers):
        return False
    previous = _row_identity_signatures(previous_image, previous_layout)
    current = _row_identity_signatures(current_image, current_layout)
    return all(
        _identity_signatures_match(previous[offset], current[offset])
        for offset in range(len(previous))
    )


def _scroll_row_delta(
    previous_layout: TrackControlLayout,
    previous_image: PixelImage,
    current_layout: TrackControlLayout,
    current_image: PixelImage,
) -> int:
    previous = _row_identity_signatures(previous_image, previous_layout)
    current = _row_identity_signatures(current_image, current_layout)
    if _track_views_match(previous_layout, previous_image, current_layout, current_image):
        raise EditPageControlError("Edit-page track scrolling did not advance")
    candidates: list[tuple[int, int]] = []
    for delta in range(1, len(previous)):
        overlap = min(len(previous) - delta, len(current))
        if overlap >= _MIN_SCROLL_IDENTITY_OVERLAP and all(
            _identity_signatures_match(previous[delta + offset], current[offset])
            for offset in range(overlap)
        ):
            candidates.append((overlap, delta))
    if not candidates:
        raise EditPageControlError("Edit-page track scrolling did not produce a provable overlapping view")
    if len(candidates) != 1:
        raise EditPageControlError("Edit-page track scrolling produced an ambiguous row offset")
    return candidates[0][1]


def _verified_top_view(
    backend: EditPageBackend,
    hwnd: int,
    rect: ScreenRect,
    scale: float,
    expected_audio_tracks: int,
) -> tuple[TrackControlLayout, PixelImage]:
    image = _capture_without_hover(backend, rect)
    layout = locate_visible_track_controls(image, scale)
    if len(layout.row_centers) >= expected_audio_tracks:
        return layout, image

    converged_layout: TrackControlLayout | None = None
    converged_image: PixelImage | None = None
    max_attempts = max(3, (expected_audio_tracks + 47) // 48 + 2)
    for _ in range(max_attempts):
        _scroll_audio_tracks(backend, "top", hwnd, rect, layout)
        current_image = _capture_without_hover(backend, rect)
        current_layout = locate_visible_track_controls(current_image, scale)
        if _track_views_match(layout, image, current_layout, current_image):
            converged_layout = current_layout
            converged_image = current_image
            break
        layout, image = current_layout, current_image
    if converged_layout is None or converged_image is None:
        raise EditPageControlError("Edit-page audio tracks did not converge at the top boundary")

    # A stationary upward wheel can also mean input missed the track list. Move
    # down once and require a verified return to the same top view.
    _scroll_audio_tracks(backend, "next", hwnd, rect, converged_layout)
    probe_image = _capture_without_hover(backend, rect)
    probe_layout = locate_visible_track_controls(probe_image, scale)
    try:
        _scroll_row_delta(converged_layout, converged_image, probe_layout, probe_image)
    except EditPageControlError as exc:
        raise EditPageControlError(
            f"Edit-page audio-track top boundary could not be verified: {exc}"
        ) from exc
    _scroll_audio_tracks(backend, "top", hwnd, rect, probe_layout)
    returned_image = _capture_without_hover(backend, rect)
    returned_layout = locate_visible_track_controls(returned_image, scale)
    if not _track_views_match(
        converged_layout,
        converged_image,
        returned_layout,
        returned_image,
    ):
        raise EditPageControlError("Edit-page audio-track top boundary could not be verified")
    return returned_layout, returned_image


def _iter_visible_track_views(
    backend: EditPageBackend,
    hwnd: int,
    rect: ScreenRect,
    scale: float,
    expected_audio_tracks: int,
):
    top_layout, top_image = _verified_top_view(
        backend,
        hwnd,
        rect,
        scale,
        expected_audio_tracks,
    )
    if len(top_layout.row_centers) >= expected_audio_tracks:
        yield 1, top_layout, top_image
        return

    previous_layout: TrackControlLayout | None = None
    previous_image: PixelImage | None = None
    start_index = 1
    for _ in range(expected_audio_tracks + 2):
        image = _capture_without_hover(backend, rect)
        layout = locate_visible_track_controls(image, scale)
        if previous_layout is not None and previous_image is not None:
            start_index += _scroll_row_delta(previous_layout, previous_image, layout, image)
        yield start_index, layout, image
        if start_index + len(layout.row_centers) - 1 >= expected_audio_tracks:
            return
        previous_layout = layout
        previous_image = image
        _scroll_audio_tracks(backend, "next", hwnd, rect, layout)
    raise EditPageControlError(
        f"Edit-page scrolling exposed only the first {start_index + len(layout.row_centers) - 1} "
        f"of {expected_audio_tracks} audio tracks"
    )


class EditPageMonitoringController:
    def __init__(self, backend: EditPageBackend | None = None) -> None:
        self.backend = backend or Win32EditPageBackend()

    def read(
        self,
        expected_audio_tracks: int,
        identity_guard: Callable[[], None],
    ) -> tuple[MonitoringTarget, ...]:
        backend = self.backend
        hwnd = backend.find_resolve_window()
        original_foreground = backend.foreground_window()
        original_cursor = backend.cursor_position()
        try:
            _validate_resolve_window(backend, hwnd)
            _prepare_resolve_window(backend, hwnd)
            backend.focus_window(hwnd)
            if backend.foreground_window() != hwnd:
                raise EditPageControlError("Resolve did not become the foreground window")
            identity_guard()
            rect = backend.window_rect(hwnd)
            scale = backend.dpi_scale(hwnd)
            states_by_index: dict[int, MonitoringTarget] = {}
            for start_index, layout, image in _iter_visible_track_views(
                backend, hwnd, rect, scale, expected_audio_tracks
            ):
                for offset, row_y in enumerate(layout.row_centers):
                    index = start_index + offset
                    if 1 <= index <= expected_audio_tracks:
                        states_by_index[index] = MonitoringTarget(
                            index,
                            read_button_state(image, layout.solo_x, row_y, scale),
                            read_button_state(image, layout.mute_x, row_y, scale),
                        )
            if len(states_by_index) != expected_audio_tracks:
                raise EditPageControlError(
                    f"Edit-page scrolling exposed only {len(states_by_index)} of {expected_audio_tracks} audio tracks"
                )
            states = tuple(states_by_index[index] for index in range(1, expected_audio_tracks + 1))
            identity_guard()
            return states
        finally:
            try:
                backend.set_cursor_position(*original_cursor)
            finally:
                if original_foreground and original_foreground != hwnd:
                    backend.focus_window(original_foreground)

    def begin_foreground_session(self) -> MonitoringForegroundSession:
        """Acquire Resolve once; callers must always close the returned session."""
        backend = self.backend
        hwnd = backend.find_resolve_window()
        original_foreground = backend.foreground_window()
        original_cursor = backend.cursor_position()
        _validate_resolve_window(backend, hwnd)
        _prepare_resolve_window(backend, hwnd)
        backend.focus_window(hwnd)
        if backend.foreground_window() != hwnd:
            raise EditPageControlError("Resolve did not become the foreground window")
        return MonitoringForegroundSession(hwnd, original_foreground, original_cursor)

    def end_foreground_session(self, session: MonitoringForegroundSession) -> None:
        backend = self.backend
        try:
            backend.set_cursor_position(*session.original_cursor)
        finally:
            if session.original_foreground and session.original_foreground != session.hwnd:
                backend.focus_window(session.original_foreground)

    def apply(
        self,
        expected_audio_tracks: int,
        targets: tuple[MonitoringTarget, ...],
        identity_guard: Callable[[], None],
        session: MonitoringForegroundSession | None = None,
    ) -> None:
        if not targets:
            return
        seen: set[int] = set()
        for target in targets:
            if target.track_index in seen:
                raise EditPageControlError(f"duplicate monitoring target: A{target.track_index}")
            seen.add(target.track_index)
            if not 1 <= target.track_index <= expected_audio_tracks:
                raise EditPageControlError(f"monitoring target outside audio tracks: A{target.track_index}")
            if target.solo is None and target.muted is None:
                raise EditPageControlError(f"monitoring target has no requested control: A{target.track_index}")

        backend = self.backend
        owns_session = session is None
        active_session = session or self.begin_foreground_session()
        hwnd = active_session.hwnd
        changed: list[tuple[int, str, bool]] = []
        primary_error: Exception | None = None
        try:
            _validate_resolve_window(backend, hwnd)
            if backend.foreground_window() != hwnd:
                raise EditPageControlError("Resolve lost the foreground monitoring session")
            rect = backend.window_rect(hwnd)
            scale = backend.dpi_scale(hwnd)
            visited: set[int] = set()
            for start_index, layout, image in _iter_visible_track_views(
                backend, hwnd, rect, scale, expected_audio_tracks
            ):
                for target in targets:
                    offset = target.track_index - start_index
                    if not 0 <= offset < len(layout.row_centers):
                        continue
                    visited.add(target.track_index)
                    row_y = layout.row_centers[offset]
                    for control, desired, control_x in (
                        ("solo", target.solo, layout.solo_x),
                        ("muted", target.muted, layout.mute_x),
                    ):
                        if desired is None:
                            continue
                        observed = read_button_state(image, control_x, row_y, scale)
                        if observed == desired:
                            continue
                        identity_guard()
                        changed.append((target.track_index, control, observed))
                        _validate_resolve_window(backend, hwnd)
                        backend.click(rect.left + control_x, rect.top + row_y)
                        updated = _capture_without_hover(backend, rect)
                        updated_layout = locate_visible_track_controls(updated, scale)
                        if updated_layout != layout:
                            raise EditPageControlError("Edit-page track geometry changed during monitoring update")
                        updated_state = read_button_state(updated, control_x, row_y, scale)
                        if updated_state != desired:
                            raise EditPageControlError(
                                f"Edit-page {control} readback failed for A{target.track_index}: {updated_state}"
                            )
                        image = updated
            missing_targets = sorted(seen - visited)
            if missing_targets:
                raise EditPageControlError(
                    f"Edit-page scan did not expose requested audio tracks: {missing_targets}"
                )
        except Exception as exc:
            primary_error = exc
            restore_errors: list[str] = []
            pending = {
                (track_index, control): original
                for track_index, control, original in reversed(changed)
            }
            try:
                rect = backend.window_rect(hwnd)
                scale = backend.dpi_scale(hwnd)
                for start_index, layout, image in _iter_visible_track_views(
                    backend, hwnd, rect, scale, expected_audio_tracks
                ):
                    for (track_index, control), original in tuple(pending.items()):
                        offset = track_index - start_index
                        if not 0 <= offset < len(layout.row_centers):
                            continue
                        x = layout.solo_x if control == "solo" else layout.mute_x
                        y = layout.row_centers[offset]
                        current = read_button_state(image, x, y, scale)
                        if current != original:
                            identity_guard()
                            _validate_resolve_window(backend, hwnd)
                            backend.click(rect.left + x, rect.top + y)
                            image = _capture_without_hover(backend, rect)
                            restored_layout = locate_visible_track_controls(image, scale)
                            if restored_layout != layout:
                                raise EditPageControlError(
                                    "Edit-page track geometry changed during monitoring restoration"
                                )
                            if read_button_state(image, x, y, scale) != original:
                                raise EditPageControlError("visual restoration readback failed")
                        del pending[(track_index, control)]
                if pending:
                    raise EditPageControlError(
                        f"changed controls were not visible during restoration: {sorted(pending)}"
                    )
            except Exception as restore_exc:
                restore_errors.append(str(restore_exc))
            if restore_errors:
                raise EditPageControlError(
                    f"monitoring update failed: {primary_error}; restoration failed: {'; '.join(restore_errors)}"
                ) from primary_error
            raise EditPageControlError(f"monitoring update failed and was restored: {primary_error}") from primary_error
        finally:
            if owns_session:
                try:
                    self.end_foreground_session(active_session)
                except Exception:
                    if primary_error is None:
                        raise EditPageControlError("monitoring state applied but the original foreground window was not restored")


class Win32EditPageBackend:
    SRCCOPY = 0x00CC0020
    DIB_RGB_COLORS = 0
    BI_RGB = 0

    def __init__(self) -> None:
        if os.name != "nt":
            raise EditPageControlError("Edit-page UI automation is only available on Windows")
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._bound_window: tuple[int, int, str] | None = None
        handle = ctypes.c_void_p
        self.user32.IsWindow.argtypes = [handle]
        self.user32.IsWindowVisible.argtypes = [handle]
        self.user32.IsZoomed.argtypes = [handle]
        self.user32.ShowWindow.argtypes = [handle, ctypes.c_int]
        self.user32.GetClassNameW.argtypes = [handle, ctypes.c_wchar_p, ctypes.c_int]
        self.user32.GetWindowTextW.argtypes = [handle, ctypes.c_wchar_p, ctypes.c_int]
        self.user32.GetForegroundWindow.restype = handle
        self.user32.GetDC.argtypes = [handle]
        self.user32.GetDC.restype = handle
        self.user32.ReleaseDC.argtypes = [handle, handle]
        self.user32.GetWindowThreadProcessId.argtypes = [handle, ctypes.c_void_p]
        self.user32.GetWindowThreadProcessId.restype = ctypes.c_uint32
        self.user32.AttachThreadInput.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_bool]
        self.user32.SetForegroundWindow.argtypes = [handle]
        self.user32.SetFocus.argtypes = [handle]
        self.user32.SetFocus.restype = handle
        self.user32.BringWindowToTop.argtypes = [handle]
        self.user32.GetWindowRect.argtypes = [handle, ctypes.c_void_p]
        self.user32.GetDpiForWindow.argtypes = [handle]
        self.user32.GetDpiForWindow.restype = ctypes.c_uint32
        self.gdi32.CreateCompatibleDC.argtypes = [handle]
        self.gdi32.CreateCompatibleDC.restype = handle
        self.gdi32.CreateDIBSection.argtypes = [handle, ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, handle, ctypes.c_uint]
        self.gdi32.CreateDIBSection.restype = handle
        self.gdi32.SelectObject.argtypes = [handle, handle]
        self.gdi32.SelectObject.restype = handle
        self.gdi32.BitBlt.argtypes = [handle, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, handle, ctypes.c_int, ctypes.c_int, ctypes.c_uint32]
        self.gdi32.DeleteObject.argtypes = [handle]
        self.gdi32.DeleteDC.argtypes = [handle]
        self.kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_bool, ctypes.c_uint32]
        self.kernel32.OpenProcess.restype = handle
        self.kernel32.QueryFullProcessImageNameW.argtypes = [
            handle,
            ctypes.c_uint32,
            ctypes.c_wchar_p,
            ctypes.POINTER(ctypes.c_uint32),
        ]
        self.kernel32.QueryFullProcessImageNameW.restype = ctypes.c_bool
        self.kernel32.CloseHandle.argtypes = [handle]
        try:
            self.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except AttributeError:
            pass

    def _window_process_identity(self, hwnd: int) -> tuple[int, str]:
        process_id = ctypes.c_uint32()
        if not self.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process_id)) or not process_id.value:
            raise EditPageControlError("Resolve window process ID is unavailable")
        process = self.kernel32.OpenProcess(0x1000, False, process_id.value)
        if not process:
            raise EditPageControlError("Resolve window process could not be opened for identity verification")
        try:
            path = ctypes.create_unicode_buffer(32768)
            size = ctypes.c_uint32(len(path))
            if not self.kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size)):
                raise EditPageControlError("Resolve window executable path could not be verified")
            executable = os.path.normcase(os.path.realpath(path.value))
        finally:
            self.kernel32.CloseHandle(process)
        if os.path.basename(executable).casefold() != "resolve.exe":
            raise EditPageControlError(f"matched Resolve window is owned by another executable: {executable}")
        return int(process_id.value), executable

    def find_resolve_window(self) -> int:
        matches: list[tuple[int, int, str]] = []
        callback_type = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)

        @callback_type
        def callback(hwnd, _lparam):
            if not self.user32.IsWindowVisible(hwnd):
                return 1
            class_name = ctypes.create_unicode_buffer(256)
            title = ctypes.create_unicode_buffer(512)
            self.user32.GetClassNameW(hwnd, class_name, len(class_name))
            self.user32.GetWindowTextW(hwnd, title, len(title))
            if class_name.value.startswith("Qt") and title.value.startswith("DaVinci Resolve by Blackmagic Design"):
                window = int(ctypes.cast(hwnd, ctypes.c_void_p).value or 0)
                try:
                    process_id, executable = self._window_process_identity(window)
                except EditPageControlError:
                    return 1
                matches.append((window, process_id, executable))
            return 1

        self.user32.EnumWindows(callback, 0)
        if len(matches) != 1:
            raise EditPageControlError(f"expected one visible Resolve main window, found {len(matches)}")
        self._bound_window = matches[0]
        return matches[0][0]

    def validate_resolve_window(self, hwnd: int) -> None:
        if not self.user32.IsWindow(hwnd) or not self.user32.IsWindowVisible(hwnd):
            raise EditPageControlError("bound Resolve main window is no longer visible")
        if self._bound_window is None or self._bound_window[0] != hwnd:
            raise EditPageControlError("Resolve main window is not bound to this control session")
        process_id, executable = self._window_process_identity(hwnd)
        if (process_id, executable) != self._bound_window[1:]:
            raise EditPageControlError("Resolve main window process identity changed during control")

    def _ensure_bound_foreground(self, hwnd: int | None = None) -> int:
        if self._bound_window is None:
            raise EditPageControlError("Resolve main window is not bound to this control session")
        bound_hwnd = self._bound_window[0]
        if hwnd is not None and hwnd != bound_hwnd:
            raise EditPageControlError("pointer input target does not match the bound Resolve main window")
        self.validate_resolve_window(bound_hwnd)
        if self.foreground_window() != bound_hwnd:
            self.focus_window(bound_hwnd)
        self.validate_resolve_window(bound_hwnd)
        if self.foreground_window() != bound_hwnd:
            raise EditPageControlError("bound Resolve main window is not foreground for pointer input")
        return bound_hwnd

    def window_rect(self, hwnd: int) -> ScreenRect:
        class RECT(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

        rect = RECT()
        if not self.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            raise EditPageControlError("GetWindowRect failed")
        return ScreenRect(rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)

    def prepare_resolve_window(self, hwnd: int) -> None:
        if not self.user32.IsZoomed(hwnd):
            self.user32.ShowWindow(hwnd, 3)
            time.sleep(0.5)
        if not self.user32.IsZoomed(hwnd):
            raise EditPageControlError("Resolve main window could not be maximized")

    def dpi_scale(self, hwnd: int) -> float:
        try:
            dpi = int(self.user32.GetDpiForWindow(hwnd))
        except AttributeError:
            dpi = 96
        if dpi <= 0:
            raise EditPageControlError("GetDpiForWindow returned an invalid DPI")
        return dpi / 96

    def foreground_window(self) -> int:
        return int(self.user32.GetForegroundWindow() or 0)

    def focus_window(self, hwnd: int) -> None:
        foreground = self.foreground_window()
        foreground_thread = self.user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
        caller_thread = self.kernel32.GetCurrentThreadId()
        attached = bool(foreground_thread and caller_thread != foreground_thread)
        if attached:
            self.user32.AttachThreadInput(caller_thread, foreground_thread, True)
        try:
            self.user32.BringWindowToTop(hwnd)
            self.user32.SetForegroundWindow(hwnd)
            self.user32.SetFocus(hwnd)
        finally:
            if attached:
                self.user32.AttachThreadInput(caller_thread, foreground_thread, False)
        time.sleep(0.35)
        if self.foreground_window() != hwnd:
            raise EditPageControlError(f"failed to focus window {hwnd}")

    def cursor_position(self) -> tuple[int, int]:
        class POINT(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

        point = POINT()
        if not self.user32.GetCursorPos(ctypes.byref(point)):
            raise EditPageControlError("GetCursorPos failed")
        return point.x, point.y

    def set_cursor_position(self, x: int, y: int) -> None:
        if not self.user32.SetCursorPos(int(x), int(y)):
            raise EditPageControlError("SetCursorPos failed")
        time.sleep(0.08)

    def capture(self, rect: ScreenRect) -> PixelImage:
        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", ctypes.c_uint32),
                ("biWidth", ctypes.c_long),
                ("biHeight", ctypes.c_long),
                ("biPlanes", ctypes.c_uint16),
                ("biBitCount", ctypes.c_uint16),
                ("biCompression", ctypes.c_uint32),
                ("biSizeImage", ctypes.c_uint32),
                ("biXPelsPerMeter", ctypes.c_long),
                ("biYPelsPerMeter", ctypes.c_long),
                ("biClrUsed", ctypes.c_uint32),
                ("biClrImportant", ctypes.c_uint32),
            ]

        class BITMAPINFO(ctypes.Structure):
            _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", ctypes.c_uint32 * 3)]

        screen_dc = self.user32.GetDC(0)
        memory_dc = self.gdi32.CreateCompatibleDC(screen_dc)
        bits = ctypes.c_void_p()
        info = BITMAPINFO()
        info.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        info.bmiHeader.biWidth = rect.width
        info.bmiHeader.biHeight = -rect.height
        info.bmiHeader.biPlanes = 1
        info.bmiHeader.biBitCount = 32
        info.bmiHeader.biCompression = self.BI_RGB
        bitmap = self.gdi32.CreateDIBSection(screen_dc, ctypes.byref(info), self.DIB_RGB_COLORS, ctypes.byref(bits), 0, 0)
        if not screen_dc or not memory_dc or not bitmap or not bits.value:
            if bitmap:
                self.gdi32.DeleteObject(bitmap)
            if memory_dc:
                self.gdi32.DeleteDC(memory_dc)
            if screen_dc:
                self.user32.ReleaseDC(0, screen_dc)
            raise EditPageControlError("failed to allocate screenshot buffer")
        previous = self.gdi32.SelectObject(memory_dc, bitmap)
        try:
            if not self.gdi32.BitBlt(memory_dc, 0, 0, rect.width, rect.height, screen_dc, rect.left, rect.top, self.SRCCOPY):
                raise EditPageControlError("BitBlt screenshot failed")
            return PixelImage(rect.width, rect.height, ctypes.string_at(bits, rect.width * rect.height * 4))
        finally:
            self.gdi32.SelectObject(memory_dc, previous)
            self.gdi32.DeleteObject(bitmap)
            self.gdi32.DeleteDC(memory_dc)
            self.user32.ReleaseDC(0, screen_dc)

    def click(self, x: int, y: int) -> None:
        hwnd = self._ensure_bound_foreground()
        self.set_cursor_position(x, y)
        self._ensure_bound_foreground(hwnd)
        self.user32.mouse_event(0x0002, 0, 0, 0, 0)
        try:
            time.sleep(0.08)
            self._ensure_bound_foreground(hwnd)
        finally:
            self.user32.mouse_event(0x0004, 0, 0, 0, 0)
        time.sleep(0.25)

    def scroll_audio_tracks(
        self,
        direction: str,
        anchor: tuple[int, int] | None = None,
        hwnd: int | None = None,
    ) -> None:
        if direction not in {"top", "bottom", "next"}:
            raise EditPageControlError(f"invalid audio-track scroll direction: {direction}")
        if hwnd is None:
            hwnd = self.find_resolve_window()
        self._ensure_bound_foreground(hwnd)
        rect = self.window_rect(hwnd)
        scale = self.dpi_scale(hwnd)
        if anchor is None:
            anchor = (rect.left + round(200 * scale), rect.top + round(rect.height * 0.70))
        self.set_cursor_position(*anchor)
        delta = 120 if direction == "top" else -120
        count = 48 if direction in {"top", "bottom"} else 1
        for _ in range(count):
            self._ensure_bound_foreground(hwnd)
            self.user32.mouse_event(0x0800, 0, 0, delta, 0)
            time.sleep(0.025)
        if direction == "next":
            time.sleep(0.15)
        self.set_cursor_position(rect.left + rect.width // 2, rect.top + round(rect.height * 0.30))


def targets_from_mapping(
    track_indices: Mapping[str, int],
    states: Mapping[str, Mapping[str, bool]],
) -> tuple[MonitoringTarget, ...]:
    targets: list[MonitoringTarget] = []
    for name, controls in states.items():
        if name not in track_indices:
            raise EditPageControlError(f"audio track not found: {name}")
        unknown = set(controls) - {"solo", "muted"}
        if unknown:
            raise EditPageControlError(f"unknown monitoring controls for {name}: {sorted(unknown)}")
        solo = controls.get("solo")
        muted = controls.get("muted")
        if solo is not None and type(solo) is not bool:
            raise EditPageControlError(f"solo must be boolean for {name}")
        if muted is not None and type(muted) is not bool:
            raise EditPageControlError(f"muted must be boolean for {name}")
        targets.append(MonitoringTarget(track_indices[name], solo, muted))
    return tuple(sorted(targets, key=lambda target: target.track_index))
