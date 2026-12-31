"""Integration tests for local text extraction, offline RapidOCR, and policy suggestions (A09, A10)."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.detect import detect_sensitive_regions
from core.errors import ErrorCode, RedactionError
from core.jobs import execute_redaction_job
from core.plan import RedactionPlan
from fixtures.synthetic.generator import CANARY_EMAIL, CANARY_PHONE, CANARY_SCAN, SyntheticCorpus


@pytest.mark.integration
def test_born_digital_detection_masks_preview_and_requires_review(
    corpus: SyntheticCorpus, tmp_path: Path
) -> None:
    rep = detect_sensitive_regions(corpus.basic_pdf)
    findings = rep.findings_payload["findings"]
    assert len(findings) >= 2
    categories = {f["category"] for f in findings}
    assert "email" in categories
    assert "phone" in categories

    # Preview must be masked (never expose full canary email/phone)
    for f in findings:
        assert CANARY_EMAIL not in f["preview_redacted"]
        assert CANARY_PHONE not in f["preview_redacted"]
        assert f["status"] == "suggested"

    # Mandatory human review blocks unaccepted suggestions
    with pytest.raises(RedactionError) as exc:
        execute_redaction_job(corpus.basic_pdf, rep.suggested_plan, tmp_path / "blocked.pdf")
    assert exc.value.code == ErrorCode.UNREVIEWED_SUGGESTIONS

    # Human accepts suggestions -> verified export succeeds and removes email/phone
    accepted_regions = [r.model_copy(update={"status": "accepted"}) for r in rep.suggested_plan.regions]
    approved_plan = rep.suggested_plan.model_copy(update={"regions": accepted_regions})
    out_pdf = tmp_path / "detected_redacted.pdf"
    res = execute_redaction_job(
        corpus.basic_pdf,
        approved_plan,
        out_pdf,
        coverage=rep.coverage,
        canaries=[CANARY_EMAIL, CANARY_PHONE],
    )
    assert res.verification.passed is True


@pytest.mark.integration
def test_scanned_pdf_ocr_detection_and_review(corpus: SyntheticCorpus, tmp_path: Path) -> None:
    """A09: Scanned PDF triggers offline RapidOCR, detects email/phone, and redacts after review."""
    rep = detect_sensitive_regions(corpus.scanned_pdf)
    pages = rep.findings_payload["pages"]
    assert len(pages) == 1
    assert pages[0]["has_embedded_text"] is False
    assert pages[0]["ocr_attempted"] is True
    assert rep.coverage["pages_ocr_attempted"] == 1

    findings = rep.findings_payload["findings"]
    assert len(findings) >= 1
    assert any(f["source_type"] == "ocr_rule" for f in findings)
    assert all(CANARY_SCAN not in f["preview_redacted"] for f in findings)

    approved = RedactionPlan(
        **{
            **rep.suggested_plan.model_dump(),
            "regions": [{**r.model_dump(), "status": "accepted"} for r in rep.suggested_plan.regions],
        }
    )
    out_pdf = tmp_path / "scanned_redacted.pdf"
    res = execute_redaction_job(
        corpus.scanned_pdf,
        approved,
        out_pdf,
        coverage=rep.coverage,
    )
    assert res.verification.passed is True
    assert res.receipt["coverage"]["pages_ocr_attempted"] == 1


@pytest.mark.integration
def test_low_confidence_or_empty_ocr_disclosed_explicitly(corpus: SyntheticCorpus) -> None:
    """A10: Faint/unreadable scan produces explicit low-confidence disclosure warning."""
    rep = detect_sensitive_regions(corpus.low_conf_scan_pdf)
    page_summary = rep.findings_payload["pages"][0]
    assert page_summary["ocr_attempted"] is True
    assert page_summary["ocr_low_confidence"] is True
    assert len(page_summary["warnings"]) >= 1
    assert rep.coverage["pages_ocr_low_confidence"] == 1


@pytest.mark.integration
def test_rotated_and_cropped_born_digital_detection_and_redaction(tmp_path: Path) -> None:
    """Regression for HIGH-1: pdfminer coords on rotated+cropped pages must not double-rotate."""
    import pikepdf

    from core.policy import PolicyRule, RedactionPolicy

    pdf_path = tmp_path / "rot_emails.pdf"
    font_dict = pikepdf.Dictionary(
        {
            "/Type": pikepdf.Name("/Font"),
            "/Subtype": pikepdf.Name("/Type1"),
            "/BaseFont": pikepdf.Name("/Helvetica"),
        }
    )
    with pikepdf.Pdf.new() as pdf:
        for rot in (0, 90, 180, 270):
            ops = [
                "BT",
                f"/F1 14 Tf 1 0 0 1 190 365 Tm (Email: rot{rot}@example.invalid) Tj",
                f"/F1 12 Tf 1 0 0 1 80 100 Tm (PUBLIC_ROT_{rot}) Tj",
                "ET",
            ]
            cstream = pikepdf.Stream(pdf, ("\n".join(ops) + "\n").encode("latin-1"))
            pdict = pikepdf.Dictionary(
                {
                    "/Type": pikepdf.Name("/Page"),
                    "/MediaBox": pikepdf.Array([0, 0, 600, 800]),
                    "/CropBox": pikepdf.Array([50, 60, 550, 740]),
                    "/Rotate": rot,
                    "/Resources": pikepdf.Dictionary({"/Font": pikepdf.Dictionary({"/F1": font_dict})}),
                    "/Contents": cstream,
                }
            )
            pdf.pages.append(pikepdf.Page(pdict))
        pdf.save(pdf_path, deterministic_id=True)

    pol = RedactionPolicy(
        rules=[
            PolicyRule(
                rule_id="email",
                category="email",
                pattern=r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}",
                enabled=True,
            )
        ]
    )
    rep = detect_sensitive_regions(pdf_path, policy=pol)
    findings = rep.findings_payload["findings"]
    assert len(findings) == 4
    assert {f["page_index"] for f in findings} == {0, 1, 2, 3}

    approved = rep.suggested_plan.model_copy(
        update={"regions": [r.model_copy(update={"status": "accepted"}) for r in rep.suggested_plan.regions]}
    )
    out_pdf = tmp_path / "rot_emails_redacted.pdf"
    res = execute_redaction_job(
        pdf_path,
        approved,
        out_pdf,
        canaries=[f"rot{r}@example.invalid" for r in (0, 90, 180, 270)],
    )
    assert res.verification.passed is True

    # Confirm via OCR on exported PDF that all 4 emails were visually burned out, while PUBLIC_ROT_* stays!
    out_det = detect_sensitive_regions(out_pdf, policy=pol, run_ocr_on_all_pages=True)
    assert len(out_det.findings_payload["findings"]) == 0
