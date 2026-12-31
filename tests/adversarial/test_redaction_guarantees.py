"""Adversarial security tests (A03-A08, A11-A15, A22) plus mutation tests on mask/verifier."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pikepdf
import pytest
from PIL import Image
from pypdf import PdfReader

from core.errors import ErrorCode, RedactionError
from core.ingest import inspect_document
from core.jobs import execute_redaction_job
from core.limits import ResourceLimits
from core.plan import PlanRegion, RedactionPlan
from core.sanitize import SanitizedPageRecord
from core.storage import sha256_file
from core.verify import verify_sanitized_pdf
from fixtures.synthetic.generator import (
    CANARY_ANNOT,
    CANARY_ATTACH,
    CANARY_FORM,
    CANARY_HIST,
    CANARY_JS,
    CANARY_META,
    CANARY_TEXT,
    SyntheticCorpus,
)


@pytest.mark.adversarial
def test_hostile_pdf_strips_streams_attachments_metadata_history(
    corpus: SyntheticCorpus, tmp_path: Path
) -> None:
    """A03, A04, A05, A06: All hostile structures and old revisions eliminated."""
    info = inspect_document(corpus.hostile_pdf)
    assert info.has_attachments is True
    assert info.has_annotations is True
    assert info.has_forms is True
    assert info.has_javascript is True
    assert info.has_metadata is True

    plan = RedactionPlan.create_for_document(
        info,
        [
            PlanRegion(
                region_id="r1",
                page_index=0,
                coord_space="pdf_points_media",
                bbox=[68.0, 640.0, 460.0, 720.0],
                source_type="manual",
                status="accepted",
            )
        ],
        render_dpi=150,
    )
    out_pdf = tmp_path / "hostile_sanitized.pdf"
    res = execute_redaction_job(
        corpus.hostile_pdf,
        plan,
        out_pdf,
        canaries=[
            CANARY_TEXT,
            CANARY_META,
            CANARY_ATTACH,
            CANARY_ANNOT,
            CANARY_FORM,
            CANARY_JS,
            CANARY_HIST,
        ],
    )
    assert res.verification.passed is True

    # Independent raw check
    raw = out_pdf.read_bytes()
    assert raw.count(b"%%EOF") == 1
    for secret in (
        CANARY_TEXT,
        CANARY_META,
        CANARY_ATTACH,
        CANARY_ANNOT,
        CANARY_FORM,
        CANARY_JS,
        CANARY_HIST,
    ):
        assert secret.encode("utf-8") not in raw

    reader = PdfReader(str(out_pdf))
    assert "/Info" not in reader.trailer
    root = reader.trailer["/Root"].get_object()
    for forbidden in ("/AcroForm", "/Names", "/OpenAction", "/Metadata", "/OCProperties", "/AA"):
        assert forbidden not in root

    # Independent Poppler text extraction returns empty
    proc = subprocess.run(["pdftotext", str(out_pdf), "-"], capture_output=True, text=True, check=True)
    assert proc.stdout.strip() == ""


@pytest.mark.adversarial
def test_rotated_and_cropped_pages_redact_exact_visual_region(
    corpus: SyntheticCorpus, tmp_path: Path
) -> None:
    """A07, A08: All 4 rotations (0, 90, 180, 270) + non-zero CropBox map cleanly."""
    info = inspect_document(corpus.rotated_cropped_pdf)
    assert info.page_count == 4
    assert [p.rotation for p in info.pages] == [0, 90, 180, 270]

    # Canary on all 4 pages is at PDF user space [185, 355, 460, 388]
    regions = [
        PlanRegion(
            region_id=f"rot-{idx}",
            page_index=idx,
            coord_space="pdf_points_media",
            bbox=[185.0, 355.0, 460.0, 388.0],
            source_type="manual",
            status="accepted",
        )
        for idx in range(4)
    ]
    plan = RedactionPlan.create_for_document(info, regions, render_dpi=150)
    out_pdf = tmp_path / "rotated_redacted.pdf"
    res = execute_redaction_job(
        corpus.rotated_cropped_pdf,
        plan,
        out_pdf,
        canaries=[CANARY_TEXT],
    )
    assert res.verification.passed is True

    # Verify via Poppler rasterization that public text on each page remains visible (not all black)
    # while the canary region itself is black.
    png_prefix = tmp_path / "check"
    subprocess.run(["pdftoppm", "-r", "150", "-png", str(out_pdf), str(png_prefix)], check=True)
    rendered = sorted(tmp_path.glob("check-*.png"))
    assert len(rendered) == 4
    for p in rendered:
        with Image.open(p) as im:
            extrema = im.convert("RGB").getextrema()
            # Page must contain white background (255) AND black mask/text (0)
            assert all(lo == 0 and hi == 255 for lo, hi in extrema)


@pytest.mark.adversarial
def test_overlapping_and_edge_pixel_masks(corpus: SyntheticCorpus, tmp_path: Path) -> None:
    """A08: Overlapping masks and page-edge regions clamp cleanly without error or leakage."""
    info = inspect_document(corpus.basic_pdf)
    plan = RedactionPlan.create_for_document(
        info,
        [
            PlanRegion(
                region_id="edge-tl",
                page_index=0,
                coord_space="normalized_top_left",
                bbox=[0.0, 0.0, 0.25, 0.2],
                source_type="manual",
                status="accepted",
            ),
            PlanRegion(
                region_id="overlap-canary",
                page_index=0,
                coord_space="normalized_top_left",
                bbox=[0.1, 0.08, 0.75, 0.16],
                source_type="manual",
                status="accepted",
            ),
            PlanRegion(
                region_id="edge-br",
                page_index=0,
                coord_space="normalized_top_left",
                bbox=[0.85, 0.85, 1.0, 1.0],
                source_type="manual",
                status="accepted",
            ),
        ],
        render_dpi=150,
    )
    out_pdf = tmp_path / "overlap_out.pdf"
    res = execute_redaction_job(corpus.basic_pdf, plan, out_pdf)
    assert res.verification.passed is True


@pytest.mark.adversarial
def test_malformed_encrypted_and_bad_header_rejected(corpus: SyntheticCorpus) -> None:
    """A11: Malformed, encrypted, and bad-header files rejected safely."""
    with pytest.raises(RedactionError) as e1:
        inspect_document(corpus.malformed_pdf)
    assert e1.value.code == ErrorCode.MALFORMED_PDF

    with pytest.raises(RedactionError) as e2:
        inspect_document(corpus.bad_header_file)
    assert e2.value.code == ErrorCode.UNSUPPORTED_FORMAT

    with pytest.raises(RedactionError) as e3:
        inspect_document(corpus.encrypted_pdf)
    assert e3.value.code == ErrorCode.ENCRYPTED_PDF_UNSUPPORTED


@pytest.mark.adversarial
def test_resource_limits_enforced(corpus: SyntheticCorpus) -> None:
    """A12: Resource exhaustion bounds reject oversized/high-pixel jobs."""
    tight = ResourceLimits(max_file_bytes=100)  # basic_pdf > 100 bytes
    with pytest.raises(RedactionError) as exc:
        inspect_document(corpus.basic_pdf, limits=tight)
    assert exc.value.code == ErrorCode.RESOURCE_LIMIT_EXCEEDED

    tight_pixels = ResourceLimits(max_page_pixels=50_000)
    info = inspect_document(corpus.basic_pdf)
    plan = RedactionPlan.create_for_document(info, [], render_dpi=200)
    with pytest.raises(RedactionError) as exc2:
        execute_redaction_job(
            corpus.basic_pdf, plan, corpus.basic_pdf.parent / "never.pdf", limits=tight_pixels
        )
    assert exc2.value.code == ErrorCode.RESOURCE_LIMIT_EXCEEDED


@pytest.mark.adversarial
def test_hostile_filenames_and_symlink_rejection(corpus: SyntheticCorpus, tmp_path: Path) -> None:
    """A22: Hostile filenames work safely (no shell interpolation); symlinks rejected."""
    hostile_name = tmp_path / "evil; $(touch pwned) `id` 'quoted'.pdf"
    hostile_name.write_bytes(corpus.basic_pdf.read_bytes())
    info = inspect_document(hostile_name)
    assert info.source_sha256 == sha256_file(corpus.basic_pdf)
    assert not (tmp_path / "pwned").exists()

    link_path = tmp_path / "link.pdf"
    os.symlink(corpus.basic_pdf, link_path)
    with pytest.raises(RedactionError) as exc:
        inspect_document(link_path)
    assert exc.value.code == ErrorCode.SYMLINK_REJECTED


@pytest.mark.adversarial
def test_mutation_broken_mask_fails_verification_and_leaves_no_output(
    corpus: SyntheticCorpus, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A13, A15 & mutation: Broken mask burning must fail verification and leave no output."""
    info = inspect_document(corpus.basic_pdf)
    x0, y0, x1, y1 = corpus.basic_canary_pdf_rect
    plan = RedactionPlan.create_for_document(
        info,
        [
            PlanRegion(
                region_id="r1",
                page_index=0,
                coord_space="pdf_points_media",
                bbox=[x0, y0, x1, y1],
                source_type="manual",
                status="accepted",
            )
        ],
        render_dpi=150,
    )

    # Mutate burn_masks_on_image to NOT paste black (simulating broken redaction)
    import core.sanitize as sanitize_mod

    orig_burn = sanitize_mod.burn_masks_on_image

    def broken_burn(
        image_path: Path, norm_masks: list[tuple[float, float, float, float]], *, pad_px: int = 1
    ):
        with Image.open(image_path) as src:
            img = src.convert("RGB")
        # Return rects WITHOUT burning black pixels!
        _, rects = orig_burn(image_path, norm_masks, pad_px=pad_px)
        return img, rects

    monkeypatch.setattr(sanitize_mod, "burn_masks_on_image", broken_burn)

    out_pdf = tmp_path / "must_not_exist.pdf"
    with pytest.raises(RedactionError) as exc:
        execute_redaction_job(corpus.basic_pdf, plan, out_pdf)
    assert exc.value.code in (ErrorCode.VERIFICATION_FAILED, ErrorCode.VERIFIER_DISAGREEMENT)
    assert not out_pdf.exists()


@pytest.mark.adversarial
def test_mutation_metadata_or_text_injection_fails_verifier(corpus: SyntheticCorpus, tmp_path: Path) -> None:
    """Mutation test: Injecting metadata or hidden text into a candidate PDF fails verify_sanitized_pdf."""
    info = inspect_document(corpus.basic_pdf)
    bad_pdf = tmp_path / "mutated.pdf"
    # Build a PDF containing a forbidden /Metadata stream and text
    with pikepdf.open(corpus.basic_pdf) as src_pdf, pikepdf.Pdf.new() as pdf:
        pdf.pages.append(src_pdf.pages[0])
        pdf.docinfo["/Author"] = "LeakedAuthor"
        pdf.save(bad_pdf)

    rec = SanitizedPageRecord(0, 1275, 1650, 612.0, 792.0, [])
    report = verify_sanitized_pdf(bad_pdf, info.pages, [rec], dpi=150)
    assert report.passed is False
    with pytest.raises(RedactionError):
        report.require_passed()


@pytest.mark.adversarial
def test_missing_poppler_fails_closed_by_default_and_negative_pad_blocked(
    corpus: SyntheticCorpus, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression for HIGH-2 & HIGH-3: Missing Poppler fails closed unless explicit degraded opt-in."""
    info = inspect_document(corpus.basic_pdf)
    x0, y0, x1, y1 = corpus.basic_canary_pdf_rect
    plan = RedactionPlan.create_for_document(
        info,
        [
            PlanRegion(
                region_id="r1",
                page_index=0,
                coord_space="pdf_points_media",
                bbox=[x0, y0, x1, y1],
                source_type="manual",
                status="accepted",
            )
        ],
        render_dpi=150,
    )

    # Negative pad_px rejected
    with pytest.raises(RedactionError) as e_pad:
        execute_redaction_job(corpus.basic_pdf, plan, tmp_path / "bad_pad.pdf", pad_px=-10)
    assert e_pad.value.code == ErrorCode.INVALID_PLAN

    # Missing Poppler fails closed by default
    monkeypatch.setenv("PATH", "/nonexistent")
    out_blocked = tmp_path / "no_poppler.pdf"
    with pytest.raises(RedactionError) as e_pop:
        execute_redaction_job(corpus.basic_pdf, plan, out_blocked)
    assert e_pop.value.code == ErrorCode.VERIFICATION_FAILED
    assert not out_blocked.exists()

    # Explicit degraded verifier opt-in succeeds
    out_ok = tmp_path / "degraded_ok.pdf"
    res = execute_redaction_job(corpus.basic_pdf, plan, out_ok, allow_degraded_verifier=True)
    assert res.verification.passed is True
    assert out_ok.exists()
