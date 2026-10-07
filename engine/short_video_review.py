from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

from tools.short_video_render import RenderManifestError, load_manifest, materialize, render


class ShortVideoReviewError(RuntimeError):
    pass


def _sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _srt_time(seconds: float) -> str:
    millis = max(0, int(round(seconds * 1000)))
    hours, millis = divmod(millis, 3_600_000)
    minutes, millis = divmod(millis, 60_000)
    secs, millis = divmod(millis, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def _write_srt(video, target: Path) -> None:
    cursor = 0.0
    rows: list[str] = []
    for index, scene in enumerate(video.scenes, start=1):
        start = cursor
        end = cursor + scene.duration_seconds
        caption = (scene.voiceover or scene.text).strip()
        rows.extend([
            str(index),
            f"{_srt_time(start)} --> {_srt_time(end)}",
            caption,
            "",
        ])
        cursor = end
    target.write_text("\n".join(rows).rstrip() + "\n", encoding="utf-8")


def validate_short_video_review_for_approval(mission: dict[str, Any]) -> None:
    """Require a real local MP4 review bundle before approving this lane.

    Non-video missions are intentionally ignored.
    """
    if str((mission.get("workflow_pack") or {}).get("pack_id") or "") != "short_video_media_farm":
        return
    review = mission.get("short_video_review") or {}
    if str(review.get("status") or "") != "READY_FOR_REVIEW":
        raise RuntimeError(
            "short-video MP4 review bundle must be READY_FOR_REVIEW before Commander approval"
        )
    if bool(review.get("external_publish_authorized")):
        raise RuntimeError("short-video review bundle may not pre-authorize external publishing")


class ShortVideoReviewBuilder:
    """Host-owned local review renderer for WATCHDOG/quality-approved video missions."""

    DESTINATIONS = [
        {"id": "youtube_shorts", "label": "YouTube Shorts", "publish": False},
        {"id": "tiktok", "label": "TikTok", "publish": False},
        {"id": "instagram_reels", "label": "Instagram Reels", "publish": False},
        {"id": "facebook_reels", "label": "Facebook Reels", "publish": False},
    ]

    def __init__(self, project_root: Path):
        self.project_root = Path(project_root)
        self.review_root = self.project_root / "data" / "short_video_reviews"

    def _fingerprint(self, mission: dict[str, Any], workspace_root: Path) -> str:
        manifest = workspace_root / "output" / "render_manifest.json"
        captions = workspace_root / "output" / "platform_captions.md"
        quality = workspace_root / "meta" / "quality_report.json"
        payload = {
            "mission_id": mission.get("id"),
            "pack_id": (mission.get("workflow_pack") or {}).get("pack_id"),
            "manifest_sha256": _sha256(manifest),
            "captions_sha256": _sha256(captions),
            "quality_sha256": _sha256(quality),
            "host_quality": (mission.get("host_quality") or {}).get("decision"),
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()

    @staticmethod
    def _choose_narration() -> str:
        configured = str(os.environ.get("ULTRON_SHORT_VIDEO_NARRATION", "auto") or "auto").strip().lower()
        if configured in {"none", "silent"}:
            return "none"
        if configured == "windows-sapi":
            return "windows-sapi"
        if configured != "auto":
            raise ShortVideoReviewError("ULTRON_SHORT_VIDEO_NARRATION must be auto, none, or windows-sapi")
        return "windows-sapi" if sys.platform == "win32" else "none"

    def _existing_ready(self, target: Path, fingerprint: str) -> dict[str, Any] | None:
        receipt_path = target / "review_receipt.json"
        if not receipt_path.is_file():
            return None
        try:
            receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        except Exception:
            return None
        if receipt.get("fingerprint") != fingerprint or receipt.get("status") != "READY_FOR_REVIEW":
            return None
        videos = receipt.get("videos") or []
        if not videos:
            return None
        for row in videos:
            mp4 = target / str(row.get("folder") or "") / str(row.get("mp4") or "")
            if not mp4.is_file() or mp4.stat().st_size <= 0:
                return None
        return receipt

    def build(self, mission: dict[str, Any], workspace_root: Path) -> dict[str, Any]:
        mission_id = str(mission.get("id") or "").strip()
        if not mission_id:
            raise ShortVideoReviewError("mission id is required")
        pack_id = str((mission.get("workflow_pack") or {}).get("pack_id") or "")
        if pack_id != "short_video_media_farm":
            raise ShortVideoReviewError("review renderer only accepts short_video_media_farm missions")
        if str((mission.get("host_quality") or {}).get("decision") or "").upper() != "PASS":
            raise ShortVideoReviewError("host quality must PASS before local review rendering")

        workspace_root = Path(workspace_root)
        manifest_path = workspace_root / "output" / "render_manifest.json"
        captions_path = workspace_root / "output" / "platform_captions.md"
        if not manifest_path.is_file():
            raise ShortVideoReviewError("output/render_manifest.json is missing")
        if not captions_path.is_file():
            raise ShortVideoReviewError("output/platform_captions.md is missing")

        fingerprint = self._fingerprint(mission, workspace_root)
        target = self.review_root / mission_id
        existing = self._existing_ready(target, fingerprint)
        if existing:
            existing["reused"] = True
            return existing

        try:
            videos = load_manifest(manifest_path)
        except RenderManifestError as exc:
            raise ShortVideoReviewError(str(exc)) from exc

        self.review_root.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=f"{mission_id[:8]}-", dir=str(self.review_root)))
        render_root = staging / "_render"
        warnings: list[str] = []
        results: list[dict[str, Any]] = []
        requested_narration = self._choose_narration()
        caption_packet = captions_path.read_text(encoding="utf-8", errors="replace")

        try:
            for video in videos:
                plan = materialize(video, render_root)
                narration_used = requested_narration
                try:
                    rendered = render(plan, narration_used)
                except RenderManifestError as exc:
                    if narration_used == "windows-sapi":
                        warnings.append(
                            f"{video.video_id}: Windows narration failed; rendered silent review MP4 instead: {exc}"
                        )
                        narration_used = "none"
                        rendered = render(plan, narration_used)
                    else:
                        raise

                video_dir = staging / video.video_id
                video_dir.mkdir(parents=True, exist_ok=True)
                source_mp4 = Path(rendered["output_path"])
                mp4_name = f"{video.video_id}.mp4"
                shutil.copy2(source_mp4, video_dir / mp4_name)
                _write_srt(video, video_dir / "captions.srt")
                (video_dir / "platform_caption_packet.md").write_text(caption_packet, encoding="utf-8")
                destinations = {
                    "version": 1,
                    "video_id": video.video_id,
                    "destinations": self.DESTINATIONS,
                    "external_publish_authorized": False,
                    "policy": "Destination metadata is a review handoff only. Upload/publish remains operator-gated.",
                }
                (video_dir / "destinations.json").write_text(
                    json.dumps(destinations, indent=2) + "\n", encoding="utf-8"
                )
                duration = round(sum(s.duration_seconds for s in video.scenes), 3)
                review = {
                    "version": 1,
                    "mission_id": mission_id,
                    "video_id": video.video_id,
                    "title": video.title,
                    "duration_seconds": duration,
                    "mp4": mp4_name,
                    "captions": "captions.srt",
                    "platform_caption_packet": "platform_caption_packet.md",
                    "destinations": "destinations.json",
                    "narration": narration_used,
                    "rendered": True,
                    "published": False,
                    "monetized": False,
                    "approval_required": True,
                    "truth_boundary": "rendered review asset != published post != qualified view != sale != payout",
                }
                (video_dir / "review.json").write_text(
                    json.dumps(review, indent=2) + "\n", encoding="utf-8"
                )
                results.append({
                    "video_id": video.video_id,
                    "title": video.title,
                    "folder": video.video_id,
                    "mp4": mp4_name,
                    "captions": "captions.srt",
                    "destinations": "destinations.json",
                    "duration_seconds": duration,
                    "bytes": (video_dir / mp4_name).stat().st_size,
                    "narration": narration_used,
                })

            index_lines = [
                "# ULTRON Short-Video Review Batch",
                "",
                f"Mission: {mission_id}",
                "",
                "These are local review assets only. Nothing here proves upload, publication, views, monetization, payout, or bank arrival.",
                "",
            ]
            for row in results:
                index_lines.extend([
                    f"## {row['title']}",
                    f"- Folder: {row['folder']}",
                    f"- MP4: {row['folder']}/{row['mp4']}",
                    f"- Captions: {row['folder']}/{row['captions']}",
                    f"- Destinations: {row['folder']}/{row['destinations']}",
                    "",
                ])
            (staging / "README.md").write_text("\n".join(index_lines), encoding="utf-8")

            receipt = {
                "version": 1,
                "status": "READY_FOR_REVIEW",
                "mission_id": mission_id,
                "pack_id": pack_id,
                "fingerprint": fingerprint,
                "video_count": len(results),
                "videos": results,
                "warnings": warnings,
                "review_root": str(target),
                "external_publish_authorized": False,
                "reused": False,
                "truth_boundary": "WATCHDOG/host-quality PASS authorizes local review rendering only; publishing remains a separate human-gated action",
            }
            (staging / "review_receipt.json").write_text(
                json.dumps(receipt, indent=2) + "\n", encoding="utf-8"
            )
            shutil.rmtree(render_root, ignore_errors=True)
            if target.exists():
                shutil.rmtree(target)
            staging.replace(target)
            return receipt
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise
