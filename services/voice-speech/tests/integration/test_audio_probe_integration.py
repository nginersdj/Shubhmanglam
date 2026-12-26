"""Integration tests for real FfmpegAudioProcessor / ffprobe (2.3a#14)."""

from __future__ import annotations

import subprocess

from voice_speech.adapters.providers.audio_processor import FfmpegAudioProcessor


def _generate_ogg_opus_bytes(duration_sec: float = 2.5) -> bytes:
    """Generate a real OGG/Opus audio buffer in memory via ffmpeg."""
    result = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={duration_sec}",
            "-c:a",
            "libopus",
            "-b:a",
            "24k",
            "-f",
            "ogg",
            "pipe:1",
        ],
        capture_output=True,
        check=True,
        timeout=15,
    )
    assert len(result.stdout) > 0
    return result.stdout


def test_2_3a_14_ffmpeg_audio_processor_real_ogg_and_corrupt_bytes() -> None:
    """2.3a#14: Real ffprobe returns 2.3..2.7s for 2.5s OGG & None on corrupt."""
    processor = FfmpegAudioProcessor()

    ogg_bytes = _generate_ogg_opus_bytes(2.5)
    duration = processor.probe_duration_sec(ogg_bytes, "audio/ogg")
    assert duration is not None
    assert 2.3 <= duration <= 2.7

    corrupt_duration = processor.probe_duration_sec(b"not-valid-audio", "audio/ogg")
    assert corrupt_duration is None
