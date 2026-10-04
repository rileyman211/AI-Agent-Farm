from __future__ import annotations

import hashlib
import runpy
import shutil
import zipfile
from pathlib import Path
from typing import Any, Dict, List

from .digital_product import DESIGNS, validate


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _record(path: Path, workspace_root: Path, *, kind: str = "host_generated") -> Dict[str, Any]:
    return {
        "path": path.relative_to(workspace_root).as_posix(),
        "size": path.stat().st_size,
        "sha256": _sha256(path),
        "kind": kind,
    }


def _customize(text: str, product_name: str) -> str:
    return text.replace("Corporate Lunch & Catering Marketing Kit", product_name)


def build_digital_product_workspace(repo_root: Path, workspace_root: Path, mission: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Deterministically materialize the physical digital-product pilot.

    FORGE remains responsible for product reasoning/copy. The host owns binary rendering and
    packaging because model `writes` are UTF-8 text only. This closes the architecture gap where
    QA required PDF/PNG/ZIP files that a normal FORGE write could never physically create.
    """
    repo_root = Path(repo_root)
    workspace_root = Path(workspace_root)
    sample = repo_root / "digital_product_sample"
    generator = sample / "generate_kit.py"
    if not generator.is_file():
        raise RuntimeError(f"digital-product generator missing: {generator}")

    output = workspace_root / "output"
    temp = workspace_root / "temp" / "digital_product_host_build"
    output.mkdir(parents=True, exist_ok=True)
    if temp.exists():
        shutil.rmtree(temp)
    temp.mkdir(parents=True, exist_ok=True)

    # Run the version-controlled renderer from an isolated temp copy so the repo itself is not mutated.
    temp_generator = temp / "generate_kit.py"
    shutil.copy2(generator, temp_generator)
    runpy.run_path(str(temp_generator), run_name="__main__")

    records: List[Dict[str, Any]] = []
    for name in DESIGNS:
        for ext in (".svg", ".pdf"):
            src = temp / f"{name}{ext}"
            if not src.is_file() or src.stat().st_size <= 0:
                raise RuntimeError(f"digital-product renderer failed to create {src.name}")
            dst = output / src.name
            shutil.copy2(src, dst)
            records.append(_record(dst, workspace_root))

    preview_src = temp / "listing_preview.png"
    if not preview_src.is_file() or preview_src.stat().st_size <= 0:
        raise RuntimeError("digital-product renderer failed to create listing_preview.png")
    preview_dst = output / "listing_preview.png"
    shutil.copy2(preview_src, preview_dst)
    records.append(_record(preview_dst, workspace_root))

    pack = mission.get("workflow_pack") or {}
    params = pack.get("params") or {}
    product_name = str(params.get("product_name") or mission.get("title") or "Digital Product").strip()
    research_notes = str(params.get("research_notes") or "").strip()

    static_docs = {
        "listing_draft.md": sample / "listing_draft.md",
        "buyer_instructions.md": sample / "buyer_instructions.md",
        "license.md": sample / "license.md",
        "editability_check.md": sample / "editability_check.md",
    }
    for filename, src in static_docs.items():
        if not src.is_file():
            raise RuntimeError(f"digital-product support file missing: {src}")
        dst = output / filename
        # Preserve a real FORGE revision when it already created a non-empty required text file.
        if not dst.is_file() or dst.stat().st_size == 0:
            dst.write_text(_customize(src.read_text(encoding="utf-8"), product_name), encoding="utf-8")
        records.append(_record(dst, workspace_root, kind="host_seeded_or_preserved"))

    product_brief = output / "product_brief.md"
    if not product_brief.is_file() or product_brief.stat().st_size == 0:
        product_brief.write_text(
            f"# {product_name}\n\n"
            "Status: local buyer-ready production pilot; not published.\n\n"
            "## Supplied research\n"
            f"{research_notes or 'No additional research notes supplied.'}\n\n"
            "## Physical package\n"
            "- Five editable SVG source designs\n"
            "- Five separate PDF samples\n"
            "- Listing preview image\n"
            "- Buyer instructions and business-use license\n"
            "- Deterministic buyer download ZIP\n\n"
            "Demand, conversion and price are not treated as validated until observed market evidence exists.\n\n"
            "PROVENANCE: Host-generated from the mission pack plus the version-controlled digital-product renderer.\n",
            encoding="utf-8",
        )
    records.append(_record(product_brief, workspace_root, kind="host_seeded_or_preserved"))

    # Rebuild the buyer ZIP from the exact reviewed workspace files so the archive can never drift.
    archive = output / "BUYER_DOWNLOAD.zip"
    if archive.exists():
        archive.unlink()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name in DESIGNS:
            zf.write(output / f"{name}.svg", f"editable_sources/{name}.svg")
            zf.write(output / f"{name}.pdf", f"pdf_samples/{name}.pdf")
        zf.writestr("buyer_instructions.txt", (output / "buyer_instructions.md").read_bytes())
        zf.writestr("license.txt", (output / "license.md").read_bytes())

    report = validate(archive)
    if not report.get("structural_check_passed"):
        raise RuntimeError("host-built buyer ZIP failed validation: " + "; ".join(report.get("errors") or []))
    records.append(_record(archive, workspace_root))

    return records
