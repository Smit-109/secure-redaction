"""Integration tests for PNG/JPEG redaction, batch CLI manifests, and SDK (R09, M3)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from core.sdk import (
    PlanRegion,
    RedactionPlan,
    detect_sensitive_regions,
    execute_redaction_job,
    inspect_document,
)
from fixtures.synthetic.generator import CANARY_EMAIL, CANARY_META, CANARY_TEXT, SyntheticCorpus


@pytest.mark.integration
def test_png_and_jpeg_redaction_strips_metadata_and_burns_pixels(
    corpus: SyntheticCorpus, tmp_path: Path
) -> None:
    # 1. PNG redaction + OCR detection
    det = detect_sensitive_regions(corpus.canary_png)
    assert len(det.findings_payload["findings"]) >= 1

    approved = det.suggested_plan.model_copy(
        update={"regions": [r.model_copy(update={"status": "accepted"}) for r in det.suggested_plan.regions]}
    )
    out_png = tmp_path / "sanitized.png"
    res = execute_redaction_job(corpus.canary_png, approved, out_png)
    assert res.verification.passed is True
    raw_png = out_png.read_bytes()
    assert CANARY_META.encode("utf-8") not in raw_png
    assert CANARY_TEXT.encode("utf-8") not in raw_png

    # 2. JPEG export from PNG/JPEG source
    src_jpg = tmp_path / "src.jpg"
    with Image.open(corpus.canary_png) as im:
        im.convert("RGB").save(src_jpg, format="JPEG", quality=92)

    jpg_info = inspect_document(src_jpg)
    jpg_plan = RedactionPlan.create_for_document(
        jpg_info,
        [
            PlanRegion(
                region_id="r1",
                page_index=0,
                coord_space="normalized_top_left",
                bbox=[0.05, 0.35, 0.85, 0.55],
                source_type="manual",
                status="accepted",
            )
        ],
    )
    out_jpg = tmp_path / "sanitized.jpg"
    jpg_res = execute_redaction_job(src_jpg, jpg_plan, out_jpg, output_format="jpeg")
    assert jpg_res.verification.passed is True
    assert out_jpg.exists()

    # 3. EXIF Orientation=6 JPEG preserves transposed dimensions in inspect_document -> PDF export
    exif_jpg = tmp_path / "exif_rot.jpg"
    im_raw = Image.new("RGB", (400, 200), (255, 255, 255))
    exif = im_raw.getexif()
    exif[274] = 6  # Rotate 90 CW -> displayed as 200x400
    im_raw.save(exif_jpg, format="JPEG", exif=exif)
    exif_info = inspect_document(exif_jpg)
    assert exif_info.pages[0].display_width_pt < exif_info.pages[0].display_height_pt
    exif_plan = RedactionPlan.create_for_document(
        exif_info,
        [
            PlanRegion(
                region_id="r-exif",
                page_index=0,
                coord_space="normalized_top_left",
                bbox=[0.1, 0.1, 0.5, 0.3],
                source_type="manual",
                status="accepted",
            )
        ],
    )
    out_exif_pdf = tmp_path / "exif_out.pdf"
    exif_res = execute_redaction_job(exif_jpg, exif_plan, out_exif_pdf, output_format="pdf")
    assert exif_res.verification.passed is True


@pytest.mark.integration
def test_cli_batch_prepare_review_and_apply(corpus: SyntheticCorpus, tmp_path: Path) -> None:
    in_dir = tmp_path / "inputs"
    in_dir.mkdir()
    (in_dir / "doc1.pdf").write_bytes(corpus.basic_pdf.read_bytes())
    (in_dir / "img1.png").write_bytes(corpus.canary_png.read_bytes())

    work_dir = tmp_path / "batch_work"
    out_dir = tmp_path / "batch_out"

    p_prep = subprocess.run(
        [
            sys.executable,
            "-m",
            "cli.main",
            "batch-prepare",
            str(in_dir),
            "--work-dir",
            str(work_dir),
            "--out-dir",
            str(out_dir),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_prep.returncode == 0, p_prep.stderr
    prep_json = json.loads(p_prep.stdout)
    assert prep_json["item_count"] == 2
    manifest_path = Path(prep_json["manifest_path"])

    # Applying before human approval MUST fail nonzero (R09 + R03)
    p_blocked = subprocess.run(
        [sys.executable, "-m", "cli.main", "batch-apply", str(manifest_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_blocked.returncode != 0

    # Approve each plan & manifest item
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for item in manifest["items"]:
        pp = Path(item["plan_path"])
        pdata = json.loads(pp.read_text(encoding="utf-8"))
        for reg in pdata["regions"]:
            reg["status"] = "accepted"
        pp.write_text(json.dumps(pdata, indent=2), encoding="utf-8")
        item["review_status"] = "approved"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    # Dry run succeeds without writing outputs
    p_dry = subprocess.run(
        [sys.executable, "-m", "cli.main", "batch-apply", str(manifest_path), "--dry-run"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_dry.returncode == 0, p_dry.stderr
    assert not (out_dir / "doc1.redacted.pdf").exists()

    # Apply succeeds and exports verified files + receipts
    p_apply = subprocess.run(
        [sys.executable, "-m", "cli.main", "batch-apply", str(manifest_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_apply.returncode == 0, p_apply.stderr
    summary = json.loads(p_apply.stdout)
    assert len(summary["succeeded"]) == 2
    out_paths = [Path(s["output_path"]) for s in summary["succeeded"]]
    assert all(p.exists() for p in out_paths)
    pdf_outs = [p for p in out_paths if p.suffix == ".pdf"]
    assert len(pdf_outs) == 1
    assert CANARY_EMAIL.encode("utf-8") not in pdf_outs[0].read_bytes()
