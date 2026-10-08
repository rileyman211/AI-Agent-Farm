"""Deterministic facts about Price Marketing media provenance (not subjective photo QA)."""
from __future__ import annotations

from urllib.parse import urlparse


ALLOWED_SOURCE_KINDS = {
    "official_business", "owner_provided", "licensed_stock",
    "original_photo", "generated_support",
}


def validate_media_manifest(manifest: object, prospect_ids: list[str]) -> list[str]:
    """Reject provenance contradictions and missing rights/identity declarations.

    This does NOT prove image authenticity, licensing, that URLs were fetched,
    or subjective visual quality. WATCHDOG must still inspect source evidence,
    permissions, actual photo pixels, and rendered PDFs.
    """
    errors: list[str] = []
    if not isinstance(manifest, dict) or not isinstance(manifest.get("prospects"), list):
        return ["media manifest must be an object containing prospects[]"]
    actual = {}
    for idx, prospect in enumerate(manifest["prospects"]):
        if not isinstance(prospect, dict):
            errors.append(f"prospect {idx+1} must be an object")
            continue
        pid = str(prospect.get("prospect_id") or "").strip()
        if not pid:
            errors.append(f"prospect {idx+1} missing prospect_id")
            continue
        if pid in actual:
            errors.append(f"duplicate prospect_id in media manifest: {pid}")
        actual[pid] = prospect
    for pid in prospect_ids:
        if pid not in actual:
            errors.append(f"outreach prospect missing media proof: {pid}")
            continue
        visuals = actual[pid].get("visuals")
        if not isinstance(visuals, list) or not visuals:
            errors.append(f"{pid}: missing used visual sources")
            continue
        if not any(isinstance(v, dict) and v.get("asset") == "B" for v in visuals):
            errors.append(f"{pid}: no Asset B visual declared")
        for j, v in enumerate(visuals):
            label=f"{pid} visual {j+1}"
            if not isinstance(v, dict):
                errors.append(f"{label}: must be an object")
                continue
            kind=str(v.get("source_kind") or "").strip()
            if kind not in ALLOWED_SOURCE_KINDS:
                errors.append(f"{label}: unsupported source_kind '{kind}'")
            asset=str(v.get("asset") or "").strip()
            if asset not in {"A","B","C"}:
                errors.append(f"{label}: must identify A, B, or C")
            source=str(v.get("source_url") or "").strip()
            if not source:
                errors.append(f"{label}: missing original source reference")
            elif source.startswith("http"):
                parsed=urlparse(source)
                if parsed.scheme != "https" or not parsed.netloc:
                    errors.append(f"{label}: public source must be https")
            if not str(v.get("file_path") or "").strip():
                errors.append(f"{label}: source file_path missing")
            if not str(v.get("license_or_permission") or "").strip():
                errors.append(f"{label}: permission/license status missing")
            if not isinstance(v.get("depicts_real_business"), bool):
                errors.append(f"{label}: depicts_real_business must be explicit boolean")
            if not isinstance(v.get("approved_for_client_use"), bool):
                errors.append(f"{label}: approved_for_client_use must be explicit boolean")
            if kind == "generated_support" and v.get("depicts_real_business") is True:
                errors.append(f"{label}: generated image cannot represent actual business")
            if kind == "generated_support" and v.get("approved_for_client_use") is True:
                errors.append(f"{label}: illustrative image cannot be approved for real-business publication")
            permission=str(v.get("license_or_permission") or "").lower()
            if v.get("approved_for_client_use") is True and (
                any(term in permission for term in ("pending", "unknown", "unverified", "not cleared"))
            ):
                errors.append(f"{label}: unverified rights cannot be publication-approved")
    return errors
