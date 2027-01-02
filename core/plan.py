"""Versioned, source-bound redaction plan loading, validation, and staleness checks."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path
from typing import Any, Literal

import jsonschema
from pydantic import BaseModel, Field

from core.errors import ErrorCode, RedactionError
from core.geometry import region_bbox_to_normalized
from core.ingest import DocumentInspection
from core.limits import DEFAULT_LIMITS, ResourceLimits

SCHEMA_PATH = files("core") / "schemas" / "plan.schema.json"


class PlanPage(BaseModel):
    page_index: int
    width_pt: float
    height_pt: float
    rotation: int
    crop_box: list[float] | None = None


class PlanRegion(BaseModel):
    region_id: str
    page_index: int
    coord_space: Literal["normalized_top_left", "pdf_points_media"]
    bbox: list[float] = Field(min_length=4, max_length=4)
    source_type: Literal["manual", "text_rule", "ocr_rule"]
    category: str = "manual"
    confidence: float = 1.0
    status: Literal["suggested", "accepted", "rejected"]
    finding_id: str | None = None


class RedactionPlan(BaseModel):
    schema_version: str = "1.0.0"
    plan_id: str
    created_at: str
    policy_id: str = "manual-default"
    policy_version: str = "1.0.0"
    source_sha256: str
    source_format: Literal["pdf", "png", "jpeg"]
    page_count: int
    render_dpi: int = 200
    pages: list[PlanPage]
    regions: list[PlanRegion]

    @classmethod
    def create_for_document(
        cls,
        inspection: DocumentInspection,
        regions: list[PlanRegion],
        *,
        policy_id: str = "manual-default",
        policy_version: str = "1.0.0",
        render_dpi: int = 200,
    ) -> RedactionPlan:
        return cls(
            plan_id=f"plan-{uuid.uuid4().hex[:16]}",
            created_at=datetime.now(UTC).isoformat(),
            policy_id=policy_id,
            policy_version=policy_version,
            source_sha256=inspection.source_sha256,
            source_format=inspection.source_format,  # type: ignore[arg-type]
            page_count=inspection.page_count,
            render_dpi=render_dpi,
            pages=[
                PlanPage(
                    page_index=p.page_index,
                    width_pt=p.display_width_pt,
                    height_pt=p.display_height_pt,
                    rotation=p.rotation,
                    crop_box=list(p.crop_box),
                )
                for p in inspection.pages
            ],
            regions=regions,
        )


def validate_plan_schema(data: dict[str, Any]) -> RedactionPlan:
    """Validate plan JSON against schemas/plan.schema.json and Pydantic types."""
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    try:
        jsonschema.validate(instance=data, schema=schema)
        return RedactionPlan.model_validate(data)
    except (jsonschema.ValidationError, ValueError) as exc:
        raise RedactionError(
            ErrorCode.INVALID_PLAN,
            f"Redaction plan failed schema validation: {exc}",
        ) from exc


def load_plan(path: Path) -> RedactionPlan:
    """Load and schema-validate a RedactionPlan JSON file."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RedactionError(ErrorCode.INVALID_PLAN, f"Failed to read plan JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise RedactionError(ErrorCode.INVALID_PLAN, "Plan JSON must be an object")
    return validate_plan_schema(raw)


def verify_plan_freshness(
    plan: RedactionPlan,
    inspection: DocumentInspection,
    *,
    allow_unreviewed_suggestions: bool = False,
    limits: ResourceLimits = DEFAULT_LIMITS,
) -> dict[int, list[tuple[float, float, float, float]]]:
    """Bind plan to inspected source document and return normalized accepted masks per page.

    Raises RedactionError(STALE_PLAN) if source digest, format, page count, or geometry changed.
    """
    if plan.source_sha256 != inspection.source_sha256:
        raise RedactionError(
            ErrorCode.STALE_PLAN,
            "Plan source_sha256 does not match input document (stale or mismatched plan)",
        )
    if plan.source_format != inspection.source_format:
        raise RedactionError(ErrorCode.STALE_PLAN, "Plan source_format does not match input")
    if plan.page_count != inspection.page_count or len(plan.pages) != inspection.page_count:
        raise RedactionError(ErrorCode.STALE_PLAN, "Plan page_count does not match input")

    for plan_page, doc_page in zip(plan.pages, inspection.pages, strict=True):
        if plan_page.page_index != doc_page.page_index:
            raise RedactionError(ErrorCode.STALE_PLAN, "Plan page ordering mismatch")
        if (
            abs(plan_page.width_pt - doc_page.display_width_pt) > 0.5
            or abs(plan_page.height_pt - doc_page.display_height_pt) > 0.5
            or plan_page.rotation != doc_page.rotation
        ):
            raise RedactionError(
                ErrorCode.STALE_PLAN,
                f"Page {doc_page.page_index + 1} geometry changed since plan creation",
            )

    accepted_by_page: dict[int, list[tuple[float, float, float, float]]] = {
        i: [] for i in range(inspection.page_count)
    }
    unreviewed_count = 0

    for reg in plan.regions:
        if reg.page_index < 0 or reg.page_index >= inspection.page_count:
            raise RedactionError(
                ErrorCode.INVALID_PLAN,
                f"Region {reg.region_id} references invalid page {reg.page_index}",
            )
        if reg.status == "suggested":
            unreviewed_count += 1
            continue
        if reg.status == "rejected":
            continue
        if reg.status == "accepted":
            geom = inspection.pages[reg.page_index]
            norm_box = region_bbox_to_normalized(
                (reg.bbox[0], reg.bbox[1], reg.bbox[2], reg.bbox[3]),
                reg.coord_space,
                geom,
            )
            accepted_by_page[reg.page_index].append(norm_box)
            if len(accepted_by_page[reg.page_index]) > limits.max_regions_per_page:
                raise RedactionError(
                    ErrorCode.RESOURCE_LIMIT_EXCEEDED,
                    f"Page {reg.page_index + 1} exceeds max_regions_per_page ({limits.max_regions_per_page})",
                )

    if unreviewed_count > 0 and not allow_unreviewed_suggestions:
        raise RedactionError(
            ErrorCode.UNREVIEWED_SUGGESTIONS,
            (
                f"Plan contains {unreviewed_count} unreviewed suggested region(s); "
                "accept or reject before export"
            ),
            details={"unreviewed_count": unreviewed_count},
        )

    return accepted_by_page
