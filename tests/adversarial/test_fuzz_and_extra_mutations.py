"""Fuzzing under resource limits, negative MediaBox, image-in-PDF canary, Ghostscript, and extra mutations."""

from __future__ import annotations

import shutil
import subprocess
import zlib
from pathlib import Path

import pikepdf
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image, ImageDraw, ImageFont

from core.detect import detect_sensitive_regions
from core.errors import ErrorCode, RedactionError
from core.ingest import inspect_document
from core.jobs import execute_redaction_job
from core.limits import ResourceLimits
from core.sanitize import SanitizedPageRecord
from core.verify import verify_sanitized_pdf, verify_standalone_pdf


@pytest.mark.adversarial
@given(payload=st.binary(min_size=1, max_size=2048))
@settings(max_examples=40, deadline=None)
def test_fuzz_random_bytes_rejected_cleanly(tmp_path_factory: pytest.TempPathFactory, payload: bytes) -> None:
    """Fuzzing: random byte payloads and fake %PDF- headers never crash unhandled."""
    d = tmp_path_factory.mktemp("fuzz")
    f = d / "fuzz.pdf"
    f.write_bytes(payload)
    with pytest.raises(RedactionError):
        inspect_document(f, limits=ResourceLimits(max_file_bytes=4096, worker_timeout_sec=10))

    f2 = d / "fuzz_hdr.pdf"
    f2.write_bytes(b"%PDF-1.7\n" + payload)
    with pytest.raises(RedactionError):
        inspect_document(f2, limits=ResourceLimits(max_file_bytes=4096, worker_timeout_sec=10))


@pytest.mark.adversarial
def test_negative_mediabox_origin_and_rotation_end_to_end(tmp_path: Path) -> None:
    """Unusual PDF geometry: negative MediaBox/CropBox origins with /Rotate 90."""
    src_pdf = tmp_path / "neg_origin.pdf"
    font_dict = pikepdf.Dictionary(
        {
            "/Type": pikepdf.Name("/Font"),
            "/Subtype": pikepdf.Name("/Type1"),
            "/BaseFont": pikepdf.Name("/Helvetica"),
        }
    )
    with pikepdf.Pdf.new() as pdf:
        ops = "BT\n/F1 14 Tf 1 0 0 1 -50 100 Tm (neg.origin@example.invalid) Tj\nET\n"
        c = pikepdf.Stream(pdf, ops.encode("latin-1"))
        pdf.pages.append(
            pikepdf.Page(
                pikepdf.Dictionary(
                    {
                        "/Type": pikepdf.Name("/Page"),
                        "/MediaBox": pikepdf.Array([-100, -100, 500, 700]),
                        "/CropBox": pikepdf.Array([-80, -80, 450, 650]),
                        "/Rotate": 90,
                        "/Resources": pikepdf.Dictionary({"/Font": pikepdf.Dictionary({"/F1": font_dict})}),
                        "/Contents": c,
                    }
                )
            )
        )
        pdf.save(src_pdf, deterministic_id=True)

    rep = detect_sensitive_regions(src_pdf)
    assert len(rep.findings_payload["findings"]) == 1
    approved = rep.suggested_plan.model_copy(
        update={"regions": [r.model_copy(update={"status": "accepted"}) for r in rep.suggested_plan.regions]}
    )
    out_pdf = tmp_path / "neg_origin_out.pdf"
    res = execute_redaction_job(src_pdf, approved, out_pdf, canaries=["neg.origin@example.invalid"])
    assert res.verification.passed is True
    out_det = detect_sensitive_regions(out_pdf, run_ocr_on_all_pages=True)
    assert len(out_det.findings_payload["findings"]) == 0


@pytest.mark.adversarial
def test_embedded_image_canary_in_pdf_and_ghostscript_fourth_check(tmp_path: Path) -> None:
    """Embedded raster canary inside PDF is zeroed out and Ghostscript extracts zero text."""
    img = Image.new("RGB", (800, 400), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    font_path = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    font = ImageFont.truetype(str(font_path), 28) if font_path.exists() else ImageFont.load_default()
    draw.text((60, 160), "IMG_SECRET: img.canary@example.invalid", fill=(0, 0, 0), font=font)

    src_pdf = tmp_path / "img_canary.pdf"
    with pikepdf.Pdf.new() as pdf:
        stream = pikepdf.Stream(pdf, zlib.compress(img.tobytes(), level=6))
        stream["/Type"] = pikepdf.Name("/XObject")
        stream["/Subtype"] = pikepdf.Name("/Image")
        stream["/Width"] = img.width
        stream["/Height"] = img.height
        stream["/ColorSpace"] = pikepdf.Name("/DeviceRGB")
        stream["/BitsPerComponent"] = 8
        stream["/Filter"] = pikepdf.Name("/FlateDecode")
        cstream = pikepdf.Stream(pdf, b"q 600 0 0 300 0 0 cm /Im0 Do Q\n")
        pdf.pages.append(
            pikepdf.Page(
                pikepdf.Dictionary(
                    {
                        "/Type": pikepdf.Name("/Page"),
                        "/MediaBox": pikepdf.Array([0, 0, 600, 300]),
                        "/Resources": pikepdf.Dictionary({"/XObject": pikepdf.Dictionary({"/Im0": stream})}),
                        "/Contents": cstream,
                    }
                )
            )
        )
        pdf.save(src_pdf, deterministic_id=True)

    rep = detect_sensitive_regions(src_pdf)
    assert len(rep.findings_payload["findings"]) >= 1
    approved = rep.suggested_plan.model_copy(
        update={"regions": [r.model_copy(update={"status": "accepted"}) for r in rep.suggested_plan.regions]}
    )
    out_pdf = tmp_path / "img_canary_redacted.pdf"
    res = execute_redaction_job(src_pdf, approved, out_pdf)
    assert res.verification.passed is True

    # Standalone verifier with accepted_masks also passes
    info = inspect_document(out_pdf)
    sa_rep = verify_standalone_pdf(
        out_pdf,
        info.pages,
        accepted_masks={0: [tuple(r.bbox) for r in approved.regions]},  # type: ignore[misc]
        dpi=approved.render_dpi,
    )
    assert sa_rep.passed is True

    # Ghostscript 4th-stack text extraction check if installed
    gs_bin = shutil.which("gs")
    if gs_bin:
        proc = subprocess.run(
            [gs_bin, "-q", "-dNOPAUSE", "-dBATCH", "-sDEVICE=txtwrite", "-sOutputFile=-", str(out_pdf)],
            capture_output=True,
            text=True,
            check=True,
        )
        assert proc.stdout.strip() == ""


@pytest.mark.adversarial
def test_mutation_forbidden_resources_extgstate_and_standalone_pixel_leak_fail(tmp_path: Path) -> None:
    """Mutation: /ExtGState in /Resources and unmasked pixel region in standalone verify fail closed."""
    white_img = Image.new("RGB", (200, 200), (255, 255, 255))
    mut_pdf = tmp_path / "extgstate.pdf"
    with pikepdf.Pdf.new() as pdf:
        stream = pikepdf.Stream(pdf, zlib.compress(white_img.tobytes(), level=6))
        stream["/Type"] = pikepdf.Name("/XObject")
        stream["/Subtype"] = pikepdf.Name("/Image")
        stream["/Width"] = 200
        stream["/Height"] = 200
        stream["/ColorSpace"] = pikepdf.Name("/DeviceRGB")
        stream["/BitsPerComponent"] = 8
        stream["/Filter"] = pikepdf.Name("/FlateDecode")
        cstream = pikepdf.Stream(pdf, b"q 200 0 0 200 0 0 cm /Im0 Do Q\n")
        pdf.pages.append(
            pikepdf.Page(
                pikepdf.Dictionary(
                    {
                        "/Type": pikepdf.Name("/Page"),
                        "/MediaBox": pikepdf.Array([0, 0, 200, 200]),
                        "/Resources": pikepdf.Dictionary(
                            {
                                "/XObject": pikepdf.Dictionary({"/Im0": stream}),
                                "/ExtGState": pikepdf.Dictionary({"/GS1": pikepdf.Dictionary({"/ca": 0.5})}),
                            }
                        ),
                        "/Contents": cstream,
                    }
                )
            )
        )
        pdf.save(mut_pdf, deterministic_id=True)

    info = inspect_document(mut_pdf)
    rec = SanitizedPageRecord(0, 200, 200, 200.0, 200.0, [(10, 10, 50, 50)])
    rep = verify_sanitized_pdf(mut_pdf, info.pages, [rec], dpi=72)
    assert rep.passed is False
    with pytest.raises(RedactionError) as exc:
        rep.require_passed()
    assert exc.value.code in (ErrorCode.VERIFICATION_FAILED, ErrorCode.VERIFIER_DISAGREEMENT)

    sa_rep = verify_standalone_pdf(mut_pdf, info.pages, accepted_masks={0: [(0.1, 0.1, 0.5, 0.5)]}, dpi=72)
    assert sa_rep.passed is False
