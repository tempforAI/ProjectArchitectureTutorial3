#!/usr/bin/env python3
"""Reproducible checks for Arch Notes renders, not a human listening certificate.

Requires Python 3.10+, numpy, Pillow, ffmpeg and ffprobe. No network access.
A successful exit means only the explicitly measured checks passed. Pronunciation,
naturalness, pedagogical completeness, visual taste and absence of music are not
certified by waveform or container checks.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFont


def command(args: list[str], *, timeout: int = 240) -> bytes:
    result = subprocess.run(
        args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, timeout=timeout, check=False,
    )
    if result.returncode:
        raise RuntimeError(
            f"{args[0]} exited {result.returncode}: "
            + result.stderr.decode("utf-8", errors="replace")[-1800:]
        )
    return result.stdout


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def fraction(value: str) -> float:
    numerator, slash, denominator = value.partition("/")
    return float(numerator) / float(denominator) if slash else float(numerator)


def parse_stamp(text: str) -> int:
    match = re.fullmatch(r"(\d{2,}):(\d{2}):(\d{2}),(\d{3})", text)
    if not match:
        raise ValueError("invalid SRT timestamp")
    hours, minutes, seconds, millis = map(int, match.groups())
    if minutes >= 60 or seconds >= 60:
        raise ValueError("invalid SRT minutes/seconds")
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + millis


def read_srt(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n").strip()
    if not text:
        raise ValueError("empty SRT")
    captions = []
    for expected, block in enumerate(re.split(r"\n[ \t]*\n", text), 1):
        parts = block.splitlines()
        if len(parts) < 3 or parts[0].strip() != str(expected):
            raise ValueError("SRT cue order or text invalid")
        stamps = parts[1].split(" --> ")
        if len(stamps) != 2:
            raise ValueError("invalid SRT arrow")
        caption = "\n".join(parts[2:])
        if not caption.strip():
            raise ValueError("empty SRT caption")
        captions.append({
            "start_ms": parse_stamp(stamps[0]),
            "end_ms": parse_stamp(stamps[1]),
            "caption": caption,
        })
    return captions


def integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def measure_audio(signal: np.ndarray) -> dict:
    if not len(signal):
        return {"samples": 0, "finite": False}
    finite = bool(np.isfinite(signal).all())
    safe = np.nan_to_num(signal, nan=0.0, posinf=0.0, neginf=0.0)
    absolute = np.abs(safe)
    rms = float(np.sqrt(np.mean(safe.astype(np.float64) ** 2)))
    return {
        "samples": int(len(signal)),
        "finite": finite,
        "peak": round(float(np.max(absolute)), 6),
        "rms_dbfs": round(20 * math.log10(max(rms, 1e-12)), 3),
        "near_full_scale_fraction": round(float(np.mean(absolute >= .999)), 9),
        "active_fraction_above_006": round(float(np.mean(absolute > .006)), 6),
    }


def check_render(out: Path, lesson_id: str, source_seconds: float, report: dict) -> None:
    checks = report["checks"]
    warnings = report["warnings"]
    def check(name: str, condition: object) -> None:
        checks[name] = bool(condition)
    def require(name: str, condition: object) -> None:
        check(name, condition)
        if not checks[name]:
            raise ValueError(name)

    files = {
        "video": out / (lesson_id + ".mp4"),
        "srt": out / (lesson_id + ".srt"),
        "wav": out / "speech.wav",
        "timing": out / "timing.json",
    }
    require("inputs_are_regular_non_symlink_files",
            all(path.is_file() and not path.is_symlink() for path in files.values()))
    report["inputs"] = {
        key: {"name": path.name, "bytes": path.stat().st_size, "sha256": sha256(path)}
        for key, path in files.items()
    }
    timing = json.loads(files["timing"].read_text(encoding="utf-8"))
    require("timing_identity", timing.get("id") == lesson_id)
    rate = timing.get("sample_rate")
    total = timing.get("total_samples")
    lines = timing.get("lines")
    require("timing_clock", rate == 24000 and integer(total) and total > 0)
    require("timing_has_utterances", isinstance(lines, list) and bool(lines))
    require("real_continuous_acoustic_alignment_basis", isinstance(timing.get("alignment_basis"), str) and len(timing["alignment_basis"])>10)
    expected_seconds = total / rate
    require("source_duration_is_positive", math.isfinite(source_seconds) and source_seconds > 0)
    report["timing"] = {
        "sample_rate": rate, "total_samples": total, "seconds": round(expected_seconds, 6),
        "utterances": len(lines), "model": timing.get("model"), "speaker": timing.get("speaker"),
        "alignment_basis": timing.get("alignment_basis"),
    }

    previous = 0
    for cue in lines:
        require("timing_integer_fields", all(integer(cue.get(k)) for k in
                ("start_sample", "end_sample", "next_sample", "scene", "beat", "focus")))
        require("timing_contiguous_and_monotonic",
                cue["start_sample"] == previous
                and cue["start_sample"] < cue["end_sample"] <= cue["next_sample"] <= total)
        require("timing_nonempty_caption_and_speech",
                isinstance(cue.get("caption"), str) and bool(cue["caption"].strip())
                and isinstance(cue.get("speech"), str) and bool(cue["speech"].strip()))
        require("timing_nonnegative_scene_indices",
                min(cue["scene"], cue["beat"], cue["focus"]) >= 0)
        previous = cue["next_sample"]
    require("timing_covers_entire_wav", previous == total)

    with wave.open(str(files["wav"]), "rb") as sound:
        require("source_pcm_format",
                sound.getnchannels() == 1 and sound.getsampwidth() == 2
                and sound.getframerate() == rate and sound.getcomptype() == "NONE")
        require("source_pcm_sample_count", sound.getnframes() == total)
        pcm = np.frombuffer(sound.readframes(total), dtype="<i2").astype(np.float32) / 32768.0
    report["source_audio"] = measure_audio(pcm)
    check("source_audio_is_finite_and_non_silent",
          report["source_audio"]["finite"] and report["source_audio"]["rms_dbfs"] > -45)
    check("source_audio_not_obviously_clipped",
          report["source_audio"]["near_full_scale_fraction"] < .001)
    cue_metrics = []
    for number, cue in enumerate(lines, 1):
        start, end, following = (cue[k] for k in ("start_sample", "end_sample", "next_sample"))
        duration = (end - start) / rate
        gap = pcm[end:following]
        stats = measure_audio(pcm[start:end])
        han = len(re.findall(r"[\u3400-\u9fff]", cue["caption"]))
        cue_metrics.append({
            "cue": number, "seconds": round(duration, 6),
            "explicit_gap_seconds": round((following - end) / rate, 6),
            "gap_peak": round(float(np.max(np.abs(gap))) if len(gap) else 0.0, 8),
            "han_characters_per_second": round(han / duration, 3),
            "nonspace_characters_per_second": round(
                len(re.sub(r"\s", "", cue["caption"])) / duration, 3),
            "rms_dbfs": stats.get("rms_dbfs"),
            "active_fraction": stats.get("active_fraction_above_006"),
        })
    report["utterance_measurements"] = cue_metrics
    check("every_utterance_has_audio",
          all(c["seconds"] >= .15 and c["rms_dbfs"] > -50
              and c["active_fraction"] > .02 for c in cue_metrics))
    check("explicit_between_paragraph_silence_is_silent",
          all(c["gap_peak"] <= 1 / 32768 for c in cue_metrics))
    check("no_inserted_gap_longer_than_1_5_seconds",
          all(c["explicit_gap_seconds"] <= 1.5 for c in cue_metrics))
    fast = [c["cue"] for c in cue_metrics if
            c["han_characters_per_second"] > 8 or c["nonspace_characters_per_second"] > 18]
    if fast:
        warnings.append({"kind": "review_readability_and_speaking_speed", "cues": fast})

    captions = read_srt(files["srt"])
    require("srt_cue_count", len(captions) == len(lines))
    deltas = []
    for subtitle, cue in zip(captions, lines):
        deltas.extend((
            abs(subtitle["start_ms"] / 1000 - cue["start_sample"] / rate),
            abs(subtitle["end_ms"] / 1000 - cue["end_sample"] / rate),
        ))
    check("srt_text_matches_synthesized_segment_captions",
          all(s["caption"] == c["caption"] for s, c in zip(captions, lines)))
    check("srt_boundaries_match_audio_clock", max(deltas) <= .0011)
    check("srt_non_overlapping",
          all(c["start_ms"] < c["end_ms"] for c in captions)
          and all(a["end_ms"] <= b["start_ms"] for a, b in zip(captions, captions[1:])))
    report["subtitles"] = {
        "cues": len(captions), "max_boundary_delta_ms": round(max(deltas) * 1000, 6),
    }

    probe = json.loads(command([
        "ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(files["video"]),
    ]))
    videos = [s for s in probe["streams"] if s["codec_type"] == "video"]
    audios = [s for s in probe["streams"] if s["codec_type"] == "audio"]
    require("exactly_one_video_and_one_audio_stream", len(videos) == len(audios) == 1)
    video, audio = videos[0], audios[0]
    fps = fraction(video["avg_frame_rate"])
    check("video_format", video["codec_name"] == "h264" and video["width"] == 1280
          and video["height"] == 720 and video["pix_fmt"] == "yuv420p" and abs(fps - 24) < .01)
    check("audio_format", audio["codec_name"] == "aac"
          and int(audio["sample_rate"]) == 48000 and audio.get("channels") == 1)
    durations = {
        "format": float(probe["format"]["duration"]),
        "video": float(video["duration"]), "audio": float(audio["duration"]),
    }
    tolerance = max(.12, 2 / max(fps, 1))
    check("container_and_stream_durations_match_source",
          all(abs(value - expected_seconds) <= tolerance for value in durations.values()))
    ratio = durations["format"] / source_seconds
    check("duration_not_shorter_than_original", ratio >= 1.0)
    if ratio < 1.0:
        warnings.append({
            "kind": "substantially_shorter_requires_content_review",
            "duration_ratio": round(ratio, 4),
            "note": "No automatic judgement about completeness; review the full explanation.",
        })
    report["media"] = {
        "container": probe["format"].get("format_name"),
        "video_codec": video["codec_name"], "width": video["width"], "height": video["height"],
        "pixel_format": video["pix_fmt"], "fps": fps,
        "audio_codec": audio["codec_name"], "audio_rate": audio["sample_rate"],
        "audio_channels": audio.get("channels"), "durations_seconds": durations,
        "original_seconds": source_seconds, "duration_ratio": round(ratio, 6),
        "allowed_clock_tolerance_seconds": tolerance,
    }

    decoded = command([
        "ffmpeg", "-v", "error", "-nostdin", "-xerror", "-i", str(files["video"]),
        "-map", "0:v:0", "-map", "0:a:0", "-progress", "pipe:1", "-nostats", "-f", "null", "-",
    ], timeout=360).decode("utf-8")
    records = dict(re.findall(r"^([a-zA-Z0-9_]+)=(.*)$", decoded, re.MULTILINE))
    count = int(records.get("frame", "0").strip())
    check("complete_media_decode", records.get("progress") == "end" and count > 0)
    check("actual_decoded_frame_count_matches_clock",
          abs(count - math.ceil(expected_seconds * fps)) <= 1)
    report["decode"] = {"frames": count, "finished": records.get("progress") == "end"}

    raw = command([
        "ffmpeg", "-v", "error", "-nostdin", "-xerror", "-i", str(files["video"]),
        "-map", "0:a:0", "-ac", "1", "-ar", "48000", "-f", "f32le", "pipe:1",
    ])
    mix = np.frombuffer(raw, dtype="<f4")
    report["decoded_audio"] = measure_audio(mix)
    check("decoded_audio_is_finite_and_non_silent",
          report["decoded_audio"]["finite"] and report["decoded_audio"]["rms_dbfs"] > -45)
    check("decoded_audio_not_obviously_clipped",
          report["decoded_audio"]["near_full_scale_fraction"] < .001)
    check("decoded_audio_duration_matches",
          abs(len(mix) / 48000 - expected_seconds) <= .12)

    chosen = {}
    for cue in lines:
        chosen.setdefault(cue["scene"], (cue["start_sample"] + cue["end_sample"]) / (2 * rate))
    times = list(chosen.values())
    times.extend(expected_seconds * value for value in (.1, .3, .5, .7, .9))
    times = sorted(set(round(min(max(0, value), max(0, expected_seconds - .08)), 4)
                       for value in times))[:16]
    images, metrics = [], []
    for moment in times:
        data = command([
            "ffmpeg", "-v", "error", "-nostdin", "-ss", str(moment), "-i", str(files["video"]),
            "-map", "0:v:0", "-frames:v", "1", "-vf", "scale=384:216",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
        ], timeout=60)
        require("decoded_visual_sample_size", len(data) == 384 * 216 * 3)
        array = np.frombuffer(data, dtype=np.uint8).reshape(216, 384, 3)
        image = Image.fromarray(array)
        luminance = np.asarray(image.convert("L"))
        metrics.append({
            "time_seconds": moment, "rgb_sha256": hashlib.sha256(data).hexdigest(),
            "mean_luma": round(float(luminance.mean()), 4),
            "luma_standard_deviation": round(float(luminance.std()), 4),
        })
        images.append(image)
    distinct = len({m["rgb_sha256"] for m in metrics})
    differences = [
        float(np.abs(np.asarray(a, dtype=np.int16) - np.asarray(b, dtype=np.int16)).mean())
        for a, b in zip(images, images[1:])
    ]
    check("sampled_frames_not_blank",
          all(2 < m["mean_luma"] < 253 and m["luma_standard_deviation"] > 3 for m in metrics))
    check("actual_decoded_picture_changes", distinct >= min(2, len(images))
          and (not differences or max(differences) > .2))
    report["visual_samples"] = {
        "method": "Actual decoded video frames, not thumbnails supplied separately.",
        "samples": metrics, "distinct_rgb_samples": distinct,
        "consecutive_mean_absolute_pixel_differences": [round(d, 5) for d in differences],
        "limitations": "Motion and blank-frame checks do not establish beauty or conceptual correctness.",
    }

    tile_w, tile_h = 384, 240
    sheet = Image.new("RGB", (tile_w * 3, tile_h * math.ceil(len(images) / 3)), "#F8F5EC")
    draw = ImageDraw.Draw(sheet)
    try:
        label_font = ImageFont.truetype("DejaVuSans.ttf", 13)
    except OSError:
        label_font = ImageFont.load_default()
    for index, (image, metric) in enumerate(zip(images, metrics)):
        x, y = (index % 3) * tile_w, (index // 3) * tile_h
        sheet.paste(image, (x, y))
        draw.text((x + 8, y + 219), f"decoded {metric['time_seconds']:.2f}s", font=label_font, fill="#172E34")
    contact = out / (lesson_id + ".contact.png")
    sheet.save(contact)
    report["contact_sheet"] = {"name": contact.name, "sha256": sha256(contact)}
    check("inputs_unchanged_after_measurements",
          all(path.stat().st_size == report["inputs"][key]["bytes"]
              and sha256(path) == report["inputs"][key]["sha256"]
              for key, path in files.items()))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--id", required=True)
    parser.add_argument("--source-seconds", type=float, required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", args.id):
        parser.error("--id must be a simple lowercase lesson id")
    out = args.out.resolve(strict=True)
    if not out.is_dir():
        parser.error("--out must be an existing render directory")
    report = {
        "schema": 1, "id": args.id, "checks": {}, "warnings": [], "passed": False,
        "unverified": [
            "Human listening, pronunciation and naturalness.",
            "Human review of pedagogy, accuracy and completeness.",
            "Visual design quality and correctness of on-screen explanation.",
            "No-music provenance: only production records can establish this.",
        ],
    }
    try:
        check_render(out, args.id, args.source_seconds, report)
    except Exception as error:
        report["error"] = {"type": type(error).__name__, "message": str(error)}
        report["checks"]["completed_all_measurements"] = False
    else:
        report["checks"]["completed_all_measurements"] = True
    report["passed"] = bool(report["checks"]) and all(report["checks"].values())
    target = out / (args.id + ".qa.json")
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=out, delete=False) as stream:
        temporary = stream.name
        json.dump(report, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
    os.replace(temporary, target)
    failures = [key for key, value in report["checks"].items() if not value]
    print(json.dumps({
        "id": args.id, "passed_measured_checks": report["passed"],
        "failed_checks": failures, "warnings": report["warnings"],
        "report": target.name,
        "human_listening_verified": False,
    }, ensure_ascii=False, separators=(",", ":")))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
