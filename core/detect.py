"""Local suggestion detector combining born-digital text extraction, OCR, and policy regexes."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Any

import jsonschema

from core.extract import TextSpan, extract_born_digital_text
from core.ingest import DocumentInspection, inspect_document
from core.limits import DEFAULT_LIMITS, ResourceLimits
from core.ocr import OcrEngine, RapidOcrEngine
from core.plan import PlanRegion, RedactionPlan
from core.policy import RedactionPolicy, default_policy
from core.render import render_document_pages
from core.storage import private_workdir, quarantine_copy, sha256_file, validate_input_file

FINDINGS_SCHEMA_PATH = files("core") / "schemas" / "findings.schema.json"


def mask_preview(value: str) -> str:
    """Return a non-sensitive masked preview string (never log or expose full secret)."""
    cleaned = value.strip()
    if len(cleaned) <= 6:
        return "*" * len(cleaned)
    return f"{cleaned[0]}***{cleaned[-1]}"


def _union_boxes(
    boxes: list[tuple[float, float, float, float] | None],
) -> tuple[float, float, float, float] | None:
    valid = [b for b in boxes if b is not None]
    if not valid:
        return None
    x0 = min(b[0] for b in valid)
    y0 = min(b[1] for b in valid)
    x1 = max(b[2] for b in valid)
    y1 = max(b[3] for b in valid)
    if x1 <= x0 or y1 <= y0:
        return None
    return (x0, y0, x1, y1)


@dataclass(frozen=True)
class DetectionReport:
    inspection: DocumentInspection
    findings_payload: dict[str, Any]
    suggested_plan: RedactionPlan
    coverage: dict[str, int]


def detect_sensitive_regions(
    input_path: Path,
    *,
    policy: RedactionPolicy | None = None,
    ocr_engine: OcrEngine | None = None,
    run_ocr_on_all_pages: bool = False,
    limits: ResourceLimits = DEFAULT_LIMITS,
    allow_symlinks: bool = False,
) -> DetectionReport:
    """Inspect document, extract born-digital text + OCR where needed, and emit policy suggestions."""
    pol = policy or default_policy()
    engine = ocr_engine or RapidOcrEngine(limits=limits)
    inspection = inspect_document(input_path, limits=limits, allow_symlinks=allow_symlinks)
    resolved = validate_input_file(input_path, max_bytes=limits.max_file_bytes, allow_symlinks=allow_symlinks)

    compiled_rules = [(r, r.compile()) for r in pol.rules if r.enabled]

    with private_workdir("sredact_detect_") as workdir:
        q_ext = "pdf" if inspection.source_format == "pdf" else inspection.source_format
        q_src = quarantine_copy(resolved, workdir, f"source.{q_ext}")
        if sha256_file(q_src) != inspection.source_sha256:
            from core.errors import ErrorCode, RedactionError

            raise RedactionError(
                ErrorCode.STALE_PLAN,
                "Source file changed between inspection and quarantine copy",
            )

        text_by_page: dict[int, list[TextSpan]] = {i: [] for i in range(inspection.page_count)}
        if inspection.source_format == "pdf":
            text_by_page = extract_born_digital_text(q_src, inspection.pages, limits=limits)

        # Determine which pages need OCR (image sources or PDF pages lacking embedded text)
        ocr_pages_needed = [
            idx for idx in range(inspection.page_count) if run_ocr_on_all_pages or not text_by_page.get(idx)
        ]
        rendered_map: dict[int, Path] = {}
        if ocr_pages_needed:
            rendered = render_document_pages(
                q_src,
                inspection.source_format,
                workdir / "ocr_pages",
                dpi=pol.render_dpi,
                page_indices=ocr_pages_needed,
                limits=limits,
            )
            for item in rendered:
                rendered_map[int(item["page_index"])] = Path(str(item["image_path"]))

        page_summaries: list[dict[str, Any]] = []
        findings: list[dict[str, Any]] = []
        plan_regions: list[PlanRegion] = []

        pages_ocr_attempted = 0
        pages_ocr_low_conf = 0
        pages_unsupported = 0

        for idx in range(inspection.page_count):
            born_spans = text_by_page.get(idx, [])
            has_text = len(born_spans) > 0
            all_spans = list(born_spans)
            ocr_attempted = False
            ocr_mean_conf: float | None = None
            ocr_low_conf = False
            warnings: list[str] = []

            if idx in rendered_map:
                ocr_res = engine.recognize_image(
                    rendered_map[idx],
                    idx,
                    min_confidence=pol.min_ocr_confidence,
                )
                ocr_attempted = ocr_res.attempted
                if ocr_attempted:
                    pages_ocr_attempted += 1
                else:
                    pages_unsupported += 1
                ocr_mean_conf = ocr_res.mean_confidence
                ocr_low_conf = ocr_res.low_confidence
                if ocr_low_conf:
                    pages_ocr_low_conf += 1
                warnings.extend(ocr_res.warnings)
                all_spans.extend(ocr_res.spans)

            page_summaries.append(
                {
                    "page_index": idx,
                    "has_embedded_text": has_text,
                    "ocr_attempted": ocr_attempted,
                    "ocr_mean_confidence": ocr_mean_conf,
                    "ocr_low_confidence": ocr_low_conf,
                    "warnings": warnings,
                }
            )

            # Match policy rules against all extracted spans on this page
            for span in all_spans:
                for rule, regex in compiled_rules:
                    for match in regex.finditer(span.text):
                        s_i, e_i = match.start(), match.end()
                        # Try exact character slice first; fallback to full span box if OCR lacks char boxes
                        bbox = _union_boxes(span.char_boxes[s_i:e_i]) or _union_boxes(span.char_boxes)
                        if bbox is None:
                            continue
                        fid = f"find-{uuid.uuid4().hex[:12]}"
                        # R03: Human review mandatory unless policy explicitly auto-accepts category
                        auto_ok = (not pol.require_human_review) and (
                            rule.category in pol.auto_accept_categories
                        )
                        status = "accepted" if auto_ok else "suggested"
                        findings.append(
                            {
                                "finding_id": fid,
                                "page_index": idx,
                                "category": rule.category,
                                "source_type": span.source_type,
                                "confidence": round(span.confidence, 4),
                                "coord_space": "normalized_top_left",
                                "bbox": [round(v, 6) for v in bbox],
                                "status": status,
                                "preview_redacted": mask_preview(match.group(0)),
                            }
                        )
                        plan_regions.append(
                            PlanRegion(
                                region_id=f"reg-{fid}",
                                page_index=idx,
                                coord_space="normalized_top_left",
                                bbox=[round(v, 6) for v in bbox],
                                source_type=span.source_type,  # type: ignore[arg-type]
                                category=rule.category,
                                confidence=round(span.confidence, 4),
                                status=status,  # type: ignore[arg-type]
                                finding_id=fid,
                            )
                        )

    findings_payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "source_sha256": inspection.source_sha256,
        "pages": page_summaries,
        "findings": findings,
    }
    schema = json.loads(FINDINGS_SCHEMA_PATH.read_text(encoding="utf-8"))
    jsonschema.validate(instance=findings_payload, schema=schema)

    plan = RedactionPlan.create_for_document(
        inspection,
        plan_regions,
        policy_id=pol.policy_id,
        policy_version=pol.policy_version,
        render_dpi=pol.render_dpi,
    )
    coverage = {
        "pages_total": inspection.page_count,
        "pages_ocr_attempted": pages_ocr_attempted,
        "pages_ocr_low_confidence": pages_ocr_low_conf,
        "pages_unsupported": pages_unsupported,
    }
    return DetectionReport(
        inspection=inspection,
        findings_payload=findings_payload,
        suggested_plan=plan,
        coverage=coverage,
    )
