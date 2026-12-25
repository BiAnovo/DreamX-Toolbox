from __future__ import annotations

from pathlib import Path

from resolve_multiversion.compress_service import (
    CompressOptions,
    MediaItemMeta,
    build_ffmpeg_command,
    parse_fps,
    resolve_effective_plan,
    resolve_output_path,
)


def _sample_meta(**overrides) -> MediaItemMeta:
    base = dict(
        path="D:/clips/drama/ep01.mp4",
        file_name="ep01.mp4",
        relative_path="drama/ep01.mp4",
        root_dir="D:/clips",
        size_bytes=500_000_000,
        width=1080,
        height=1920,
        short_edge=1080,
        fps=50.0,
        fps_raw="50/1",
        video_codec="h264",
        audio_codec="aac",
        has_audio=True,
        has_data_streams=True,
        duration_sec=100.0,
        video_bitrate_kbps=40000.0,
        total_bitrate_kbps=40320.0,
    )
    base.update(overrides)
    return MediaItemMeta(**base)


def test_never_upscales_resolution_when_source_is_smaller():
    meta = _sample_meta(width=720, height=1280, short_edge=720, total_bitrate_kbps=15000.0)
    opts = CompressOptions(max_short_edge=1080, max_fps=None)
    plan = resolve_effective_plan(meta, opts)

    assert plan.action == "compress"
    assert plan.target_width == 720
    assert plan.target_height == 1280
    assert plan.will_scale is False
    assert plan.clamped_resolution is True


def test_never_raises_fps_when_source_fps_is_lower():
    meta = _sample_meta(fps=25.0, fps_raw="25/1")
    opts = CompressOptions(max_short_edge=720, max_fps=50.0)
    plan = resolve_effective_plan(meta, opts)

    assert plan.target_fps == 25.0
    assert plan.will_change_fps is False
    assert plan.clamped_fps is True


def test_downscales_portrait_and_landscape_by_short_edge():
    portrait = _sample_meta(width=1080, height=1920, short_edge=1080, fps=50.0)
    p_plan = resolve_effective_plan(portrait, CompressOptions(max_short_edge=720, max_fps=None))
    assert (p_plan.target_width, p_plan.target_height) == (720, 1280)
    assert p_plan.target_fps == 50.0
    assert p_plan.will_scale is True
    assert p_plan.will_change_fps is False

    landscape = _sample_meta(width=1920, height=1080, short_edge=1080, fps=25.0)
    l_plan = resolve_effective_plan(landscape, CompressOptions(max_short_edge=720, max_fps=None))
    assert (l_plan.target_width, l_plan.target_height) == (1280, 720)
    assert l_plan.target_fps == 25.0
    assert l_plan.will_scale is True


def test_custom_odd_resolution_and_fractional_fps_cap():
    meta = _sample_meta(width=1920, height=1080, short_edge=1080, fps=60.0)
    opts = CompressOptions(max_short_edge=641, max_fps=23.976)
    plan = resolve_effective_plan(meta, opts)

    assert plan.target_height == 640
    assert plan.target_width % 2 == 0
    assert plan.target_fps == 23.976
    assert plan.will_change_fps is True
    assert len(plan.warnings) == 1  # non-integer ratio 60 / 23.976


def test_skips_already_compliant_low_bitrate_clip_unless_forced():
    meta = _sample_meta(
        width=720,
        height=1280,
        short_edge=720,
        fps=30.0,
        total_bitrate_kbps=1400.0,
    )
    opts = CompressOptions(max_short_edge=720, max_fps=None, skip_if_compliant=True, skip_bitrate_kbps=4200.0)
    skipped = resolve_effective_plan(meta, opts)
    assert skipped.action == "skip"
    assert skipped.skip_reason

    forced = resolve_effective_plan(meta, opts, force_compress=True)
    assert forced.action == "compress"


def test_ffmpeg_command_omits_scale_and_r_when_native():
    meta = _sample_meta(width=720, height=1280, short_edge=720, fps=50.0, total_bitrate_kbps=25000.0)
    opts = CompressOptions(max_short_edge=1080, max_fps=None, strip_data_streams=True, faststart=True)
    plan = resolve_effective_plan(meta, opts)
    cmd = build_ffmpeg_command("ffmpeg", Path("in.mp4"), Path("out.mp4"), meta, plan, opts)

    assert "-vf" not in cmd
    assert "-r" not in cmd
    assert "-movflags" in cmd
    assert "+faststart" in cmd
    assert "0:v:0" in cmd
    assert "0:a:0?" in cmd


def test_parse_fps_handles_rational_strings():
    assert parse_fps("50/1") == 50.0
    assert parse_fps("24000/1001") == 23.976
    assert parse_fps("30000/1001") == 29.97


def test_resolve_output_path_preserves_structure(tmp_path: Path):
    src = tmp_path / "src" / "drama" / "01.mp4"
    src.parent.mkdir(parents=True)
    src.write_bytes(b"123")
    out_dir = tmp_path / "out"
    opts = CompressOptions(output_mode="directory", output_dir=str(out_dir), preserve_structure=True)
    dst, skip = resolve_output_path(src, "drama/01.mp4", opts)

    assert skip is False
    assert dst == out_dir / "drama" / "01.mp4"
