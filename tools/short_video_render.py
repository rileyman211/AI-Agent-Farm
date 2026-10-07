#!/usr/bin/env python3
"""Local, approval-gated short-video renderer.

Consumes ULTRON's short-video render manifest and can:
- validate the manifest without external tools;
- materialize vertical PNG scene cards;
- emit an ffmpeg render plan;
- optionally render MP4s when ffmpeg is installed locally.

It never publishes, uploads, creates accounts, spends money, or claims a video
exists unless ffmpeg returns success and the output file is present.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import textwrap
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont


class RenderManifestError(ValueError):
    pass


@dataclass(frozen=True)
class Scene:
    duration_seconds: float
    text: str
    voiceover: str
    asset_path: str | None = None


@dataclass(frozen=True)
class Video:
    video_id: str
    title: str
    width: int
    height: int
    fps: int
    scenes: tuple[Scene, ...]


def _simple_id(value: str) -> str:
    value = str(value or "").strip()
    if not value or len(value) > 100:
        raise RenderManifestError("video id must contain 1-100 characters")
    allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")
    if any(ch not in allowed for ch in value):
        raise RenderManifestError(f"unsafe video id: {value}")
    return value


def _bounded_text(value: Any, name: str, max_length: int) -> str:
    text = str(value or "").strip()
    if not text:
        raise RenderManifestError(f"{name} is required")
    if len(text) > max_length:
        raise RenderManifestError(f"{name} exceeds {max_length} characters")
    return text


def load_manifest(path: Path) -> list[Video]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise RenderManifestError(f"manifest not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise RenderManifestError(f"invalid JSON: {exc}") from exc

    if not isinstance(raw, dict) or raw.get("version") != 1:
        raise RenderManifestError("render manifest version must be 1")
    videos = raw.get("videos")
    if not isinstance(videos, list) or not videos:
        raise RenderManifestError("render manifest requires a non-empty videos list")
    if len(videos) > 30:
        raise RenderManifestError("render manifest may contain at most 30 videos")

    parsed: list[Video] = []
    seen: set[str] = set()
    for index, row in enumerate(videos, start=1):
        if not isinstance(row, dict):
            raise RenderManifestError(f"video {index} must be an object")
        video_id = _simple_id(row.get("id"))
        if video_id in seen:
            raise RenderManifestError(f"duplicate video id: {video_id}")
        seen.add(video_id)
        title = _bounded_text(row.get("title"), f"video {video_id} title", 200)
        width = int(row.get("width", 1080))
        height = int(row.get("height", 1920))
        fps = int(row.get("fps", 30))
        if width < 360 or width > 2160 or height < 640 or height > 3840:
            raise RenderManifestError(f"video {video_id} has unsupported dimensions")
        if height <= width:
            raise RenderManifestError(f"video {video_id} must be vertical (height > width)")
        if fps not in {24, 25, 30, 50, 60}:
            raise RenderManifestError(f"video {video_id} fps must be 24, 25, 30, 50, or 60")

        scenes_raw = row.get("scenes")
        if not isinstance(scenes_raw, list) or not scenes_raw:
            raise RenderManifestError(f"video {video_id} requires scenes")
        if len(scenes_raw) > 40:
            raise RenderManifestError(f"video {video_id} has too many scenes")

        scenes: list[Scene] = []
        total = 0.0
        for scene_index, scene in enumerate(scenes_raw, start=1):
            if not isinstance(scene, dict):
                raise RenderManifestError(f"video {video_id} scene {scene_index} must be an object")
            try:
                duration = float(scene.get("duration_seconds"))
            except (TypeError, ValueError) as exc:
                raise RenderManifestError(
                    f"video {video_id} scene {scene_index} duration_seconds must be numeric"
                ) from exc
            if duration < 0.5 or duration > 30:
                raise RenderManifestError(
                    f"video {video_id} scene {scene_index} duration must be 0.5-30 seconds"
                )
            text = _bounded_text(scene.get("text"), f"video {video_id} scene {scene_index} text", 800)
            voiceover = str(scene.get("voiceover") or "").strip()
            if len(voiceover) > 1800:
                raise RenderManifestError(
                    f"video {video_id} scene {scene_index} voiceover exceeds 1800 characters"
                )
            asset_path = str(scene.get("asset_path") or "").strip() or None
            if asset_path:
                p = Path(asset_path)
                if p.is_absolute() or ".." in p.parts:
                    raise RenderManifestError(
                        f"video {video_id} scene {scene_index} asset_path must be relative and stay inside the workspace"
                    )
            total += duration
            scenes.append(Scene(duration, text, voiceover, asset_path))

        if total > 180:
            raise RenderManifestError(f"video {video_id} exceeds 180 seconds")
        parsed.append(Video(video_id, title, width, height, fps, tuple(scenes)))
    return parsed


def _font(size: int):
    for name in ("DejaVuSans-Bold.ttf", "Arial.ttf"):
        try:
            return ImageFont.truetype(name, size=size)
        except OSError:
            pass
    return ImageFont.load_default()


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    words = text.split()
    if not words:
        return [""]
    lines: list[str] = []
    line = words[0]
    for word in words[1:]:
        candidate = line + " " + word
        box = draw.textbbox((0, 0), candidate, font=font)
        if box[2] - box[0] <= max_width:
            line = candidate
        else:
            lines.append(line)
            line = word
    lines.append(line)
    return lines[:12]


def _render_card(video: Video, scene: Scene, scene_index: int, target: Path) -> None:
    image = Image.new("RGB", (video.width, video.height), "#0F172A")
    draw = ImageDraw.Draw(image)
    margin = max(48, int(video.width * 0.07))
    title_font = _font(max(32, int(video.width * 0.045)))
    body_font = _font(max(42, int(video.width * 0.065)))
    meta_font = _font(max(22, int(video.width * 0.028)))

    draw.text((margin, margin), video.title, font=title_font, fill="#7DD3FC")
    max_width = video.width - (2 * margin)
    lines = _wrap(draw, scene.text, body_font, max_width)
    line_height = max(54, int(video.height * 0.055))
    block_height = len(lines) * line_height
    y = max(margin * 3, (video.height - block_height) // 2)
    for line in lines:
        draw.text((margin, y), line, font=body_font, fill="#FFFFFF")
        y += line_height

    footer = f"Scene {scene_index + 1}/{len(video.scenes)}  •  {scene.duration_seconds:g}s"
    draw.text((margin, video.height - margin * 2), footer, font=meta_font, fill="#CBD5E1")
    image.save(target, "PNG")


def materialize(video: Video, root: Path) -> dict[str, Any]:
    video_dir = root / video.video_id
    frames_dir = video_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    concat_path = video_dir / "scenes.ffconcat"

    concat_lines = ["ffconcat version 1.0"]
    frame_paths: list[Path] = []
    for index, scene in enumerate(video.scenes):
        frame_path = frames_dir / f"scene_{index + 1:03d}.png"
        _render_card(video, scene, index, frame_path)
        frame_paths.append(frame_path)
        concat_lines.append(f"file '{frame_path.relative_to(video_dir).as_posix()}'")
        concat_lines.append(f"duration {scene.duration_seconds:.3f}")
    concat_lines.append(f"file '{frame_paths[-1].relative_to(video_dir).as_posix()}'")
    concat_path.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

    voiceover_path = video_dir / "voiceover.txt"
    voiceover_text = "\n\n".join(s.voiceover for s in video.scenes if s.voiceover).strip()
    voiceover_path.write_text((voiceover_text + "\n") if voiceover_text else "", encoding="utf-8")

    output_path = video_dir / f"{video.video_id}.mp4"
    command = [
        "ffmpeg", "-y",
        "-f", "concat", "-safe", "0", "-i", str(concat_path),
        "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
        "-shortest",
        "-vf", f"fps={video.fps},format=yuv420p",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-c:a", "aac", "-b:a", "128k",
        "-movflags", "+faststart",
        str(output_path),
    ]
    plan = {
        "video_id": video.video_id,
        "title": video.title,
        "fps": video.fps,
        "output_path": str(output_path),
        "concat_path": str(concat_path),
        "voiceover_path": str(voiceover_path),
        "frame_count": len(frame_paths),
        "duration_seconds": round(sum(s.duration_seconds for s in video.scenes), 3),
        "ffmpeg_command": command,
        "rendered": False,
    }
    (video_dir / "render_plan.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    return plan


def _windows_sapi_audio(plan: dict[str, Any]) -> Path:
    if sys.platform != "win32":
        raise RenderManifestError("windows-sapi narration is only available on Windows")
    powershell = shutil.which("powershell.exe") or shutil.which("powershell")
    if not powershell:
        raise RenderManifestError("PowerShell is required for windows-sapi narration")
    helper = Path(__file__).with_name("short_video_sapi.ps1")
    if not helper.exists():
        raise RenderManifestError(f"missing Windows narration helper: {helper}")
    text_path = Path(plan["voiceover_path"]).resolve()
    if not text_path.read_text(encoding="utf-8").strip():
        raise RenderManifestError(f"no voiceover text available for {plan['video_id']}")
    wav_path = text_path.with_name("narration.wav")
    proc = subprocess.run(
        [
            powershell, "-NoLogo", "-NoProfile", "-NonInteractive",
            "-ExecutionPolicy", "Bypass", "-File", str(helper),
            "-TextFile", str(text_path), "-OutputWav", str(wav_path),
        ],
        capture_output=True, text=True,
    )
    if proc.returncode != 0 or not wav_path.exists() or wav_path.stat().st_size == 0:
        tail = (proc.stderr or proc.stdout or "")[-4000:]
        raise RenderManifestError(f"Windows SAPI narration failed for {plan['video_id']}: {tail}")
    return wav_path


def render(plan: dict[str, Any], narration: str = "none") -> dict[str, Any]:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RenderManifestError(
            "ffmpeg is not installed or is not on PATH; validation/materialization succeeded but MP4 rendering is blocked"
        )
    if narration == "windows-sapi":
        audio_path = _windows_sapi_audio(plan)
        command = [
            ffmpeg, "-y",
            "-f", "concat", "-safe", "0", "-i", str(Path(plan["concat_path"]).resolve()),
            "-i", str(audio_path),
            "-shortest",
            "-af", "apad",
            "-vf", f"fps={int(plan['fps'])},format=yuv420p",
            "-c:v", "libx264", "-preset", "medium", "-crf", "20",
            "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart",
            str(Path(plan["output_path"]).resolve()),
        ]
    else:
        command = list(plan["ffmpeg_command"])
        command[0] = ffmpeg
    proc = subprocess.run(command, capture_output=True, text=True)
    output_path = Path(plan["output_path"])
    if proc.returncode != 0 or not output_path.exists() or output_path.stat().st_size == 0:
        tail = (proc.stderr or proc.stdout or "")[-4000:]
        raise RenderManifestError(f"ffmpeg render failed for {plan['video_id']}: {tail}")
    result = dict(plan)
    result["rendered"] = True
    result["bytes"] = output_path.stat().st_size
    result["ffmpeg_returncode"] = proc.returncode
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate/materialize/render ULTRON short-video manifests")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--output-dir", type=Path, default=Path("data/short_video_renders"))
    parser.add_argument("--mode", choices=("validate", "materialize", "render"), default="validate")
    parser.add_argument("--video-id", default=None, help="Optional single video id")
    parser.add_argument("--narration", choices=("none", "windows-sapi"), default="none")
    args = parser.parse_args(argv)

    try:
        videos = load_manifest(args.manifest)
        if args.video_id:
            videos = [v for v in videos if v.video_id == args.video_id]
            if not videos:
                raise RenderManifestError(f"video id not found: {args.video_id}")

        summary: dict[str, Any] = {
            "ok": True,
            "mode": args.mode,
            "manifest": str(args.manifest),
            "video_count": len(videos),
            "videos": [],
            "truth_boundary": "rendered=true only after ffmpeg success and a non-empty MP4 exists; nothing is published",
        }
        if args.mode == "validate":
            summary["videos"] = [
                {
                    "video_id": v.video_id,
                    "title": v.title,
                    "scene_count": len(v.scenes),
                    "duration_seconds": round(sum(s.duration_seconds for s in v.scenes), 3),
                }
                for v in videos
            ]
        else:
            for video in videos:
                plan = materialize(video, args.output_dir)
                summary["videos"].append(render(plan, args.narration) if args.mode == "render" else plan)

        print(json.dumps(summary, indent=2))
        return 0
    except RenderManifestError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
