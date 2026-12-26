"""Real ffmpeg/ffprobe audio processor adapter."""

from __future__ import annotations

import json
import math
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from voice_speech.ports.providers import ConcatAudioResult


def _parse_positive_float(raw: Any) -> float | None:
    if raw is None:
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value <= 0.0:
        return None
    return value


def _parse_non_negative_float(raw: Any) -> float | None:
    if raw is None:
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value < 0.0:
        return None
    return value


def _run_ffprobe(audio_bytes: bytes, extra_args: list[str]) -> dict[str, Any] | None:
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", *extra_args, "-of", "json", "pipe:0"],
            input=audio_bytes,
            capture_output=True,
            timeout=15,
            check=False,
        )
    except (subprocess.SubprocessError, OSError):
        return None

    if result.returncode != 0 or not result.stdout:
        return None

    try:
        payload = json.loads(result.stdout.decode("utf-8", errors="ignore"))
    except ValueError:
        return None

    return payload if isinstance(payload, dict) else None


def _duration_from_packets(packets: list[Any]) -> float | None:
    max_end = 0.0
    total_dur = 0.0
    saw_packet = False

    for pkt in packets:
        if not isinstance(pkt, dict):
            continue
        pts = _parse_non_negative_float(pkt.get("pts_time"))
        dur = _parse_non_negative_float(pkt.get("duration_time"))
        if pts is not None or dur is not None:
            saw_packet = True
        if dur is not None:
            total_dur += dur
        if pts is not None:
            end = pts + (dur or 0.0)
            if end > max_end:
                max_end = end

    if not saw_packet:
        return None
    best = max(max_end, total_dur)
    return best if best > 0.0 else None


class FfmpegAudioProcessor:
    """Audio duration prober and segment stitcher backed by ffprobe/ffmpeg."""

    def probe_duration_sec(
        self,
        audio_bytes: bytes,
        mime_type: str,
    ) -> float | None:
        """Probe audio duration in seconds from memory via ffprobe stdin pipe."""
        if not audio_bytes:
            return None

        payload = _run_ffprobe(
            audio_bytes,
            ["-show_entries", "format=duration:stream=duration"],
        )
        if payload is not None:
            fmt = payload.get("format")
            if isinstance(fmt, dict):
                dur = _parse_positive_float(fmt.get("duration"))
                if dur is not None:
                    return dur

            streams = payload.get("streams")
            if isinstance(streams, list):
                for stream in streams:
                    if isinstance(stream, dict):
                        dur = _parse_positive_float(stream.get("duration"))
                        if dur is not None:
                            return dur

        # Non-seekable containers (e.g., OGG/Opus over pipe:0) omit header duration;
        # fall back to packet timestamps/durations while keeping audio strictly in RAM.
        pkt_payload = _run_ffprobe(
            audio_bytes,
            [
                "-select_streams",
                "a:0",
                "-show_entries",
                "packet=pts_time,duration_time",
            ],
        )
        if pkt_payload is None:
            return None
        packets = pkt_payload.get("packets")
        if not isinstance(packets, list):
            return None
        return _duration_from_packets(packets)

    def concat_with_pauses(
        self,
        segments: list[tuple[bytes, float]],
    ) -> ConcatAudioResult:
        """Concatenate audio segments with persona silence pauses into mono OGG/Opus."""
        if not segments:
            raise ValueError("concat_with_pauses requires at least one audio segment")

        with tempfile.TemporaryDirectory(prefix="voice_concat_") as tmpdir:
            tmp_path = Path(tmpdir)
            input_args: list[str] = []
            filter_labels: list[str] = []
            idx = 0

            for seg_idx, (audio_bytes, pause_sec) in enumerate(segments):
                seg_file = tmp_path / f"seg_{seg_idx}.bin"
                seg_file.write_bytes(audio_bytes)
                input_args.extend(["-i", str(seg_file)])
                filter_labels.append(f"[{idx}:a]")
                idx += 1

                if pause_sec > 0.0:
                    input_args.extend(
                        [
                            "-f",
                            "lavfi",
                            "-t",
                            f"{pause_sec:.3f}",
                            "-i",
                            "anullsrc=channel_layout=mono:sample_rate=16000",
                        ]
                    )
                    filter_labels.append(f"[{idx}:a]")
                    idx += 1

            concat_filter = (
                f"{''.join(filter_labels)}concat=n={idx}:v=0:a=1,"
                "aresample=16000,aformat=channel_layouts=mono[out]"
            )
            out_file = tmp_path / "output.ogg"
            cmd = [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                *input_args,
                "-filter_complex",
                concat_filter,
                "-map",
                "[out]",
                "-c:a",
                "libopus",
                "-b:a",
                "24k",
                "-ar",
                "16000",
                "-ac",
                "1",
                "-f",
                "ogg",
                str(out_file),
            ]
            result = subprocess.run(
                cmd,
                capture_output=True,
                timeout=60,
                check=False,
            )
            if result.returncode != 0 or not out_file.exists():
                stderr = result.stderr.decode("utf-8", errors="ignore").strip()
                raise RuntimeError(f"ffmpeg concat failed: {stderr}")

            audio_bytes = out_file.read_bytes()

        mime_type = "audio/ogg; codecs=opus"
        probed = self.probe_duration_sec(audio_bytes, mime_type)
        fallback_dur = sum(max(0.0, p) for _, p in segments)
        duration = probed if probed is not None else fallback_dur
        return ConcatAudioResult(
            audio_bytes=audio_bytes,
            mime_type=mime_type,
            audio_duration_sec=duration,
        )
