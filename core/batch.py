"""Batch policy detection, review manifest generation, and fail-closed batch execution (R09)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path
from typing import Any

import jsonschema

from core.detect import detect_sensitive_regions
from core.errors import ErrorCode, RedactionError
from core.jobs import execute_redaction_job
from core.limits import DEFAULT_LIMITS, ResourceLimits
from core.plan import load_plan
from core.policy import RedactionPolicy
from core.storage import atomic_write_bytes

MANIFEST_SCHEMA_PATH = files("core") / "schemas" / "manifest.schema.json"


def prepare_batch_manifest(
    input_files: list[Path],
    work_dir: Path,
    out_dir: Path,
    policy: RedactionPolicy,
    *,
    limits: ResourceLimits = DEFAULT_LIMITS,
) -> dict[str, Any]:
    """Run local inspection & policy detection across inputs and emit plans + a review manifest."""
    plans_dir = work_dir / "plans"
    plans_dir.mkdir(parents=True, exist_ok=True)
    receipts_dir = out_dir / "receipts"
    out_dir.mkdir(parents=True, exist_ok=True)
    receipts_dir.mkdir(parents=True, exist_ok=True)

    items: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    for idx, src in enumerate(sorted(input_files)):
        item_id = f"item-{idx + 1:04d}"
        try:
            rep = detect_sensitive_regions(src, policy=policy, limits=limits)
            plan_path = plans_dir / f"{item_id}_{src.stem}.plan.json"
            atomic_write_bytes(plan_path, rep.suggested_plan.model_dump_json(indent=2).encode("utf-8"))

            out_ext = "pdf" if rep.inspection.source_format == "pdf" else rep.inspection.source_format
            out_path = out_dir / f"{item_id}_{src.stem}.redacted.{out_ext}"
            rcpt_path = receipts_dir / f"{item_id}_{src.stem}.receipt.json"

            has_unreviewed = any(r.status == "suggested" for r in rep.suggested_plan.regions)
            review_status = "pending_review" if has_unreviewed else "approved"
            all_warnings = list(rep.inspection.warnings)
            for p in rep.findings_payload["pages"]:
                all_warnings.extend(p["warnings"])

            items.append(
                {
                    "item_id": item_id,
                    "input_path": str(src),
                    "source_sha256": rep.inspection.source_sha256,
                    "plan_path": str(plan_path),
                    "output_path": str(out_path),
                    "receipt_path": str(rcpt_path),
                    "review_status": review_status,
                    "findings_count": len(rep.findings_payload["findings"]),
                    "warnings": all_warnings,
                }
            )
        except RedactionError as exc:
            errors.append({"input_path": str(src), **exc.to_dict()})

    manifest: dict[str, Any] = {
        "schema_version": "1.0.0",
        "manifest_id": f"mfst-{uuid.uuid4().hex[:16]}",
        "created_at": datetime.now(UTC).isoformat(),
        "policy_id": policy.policy_id,
        "policy_version": policy.policy_version,
        "items": items,
    }
    schema = json.loads(MANIFEST_SCHEMA_PATH.read_text(encoding="utf-8"))
    jsonschema.validate(instance=manifest, schema=schema)
    return {"manifest": manifest, "errors": errors}


def execute_batch_manifest(
    manifest_path: Path,
    *,
    dry_run: bool = False,
    limits: ResourceLimits = DEFAULT_LIMITS,
) -> dict[str, Any]:
    """Execute an approved batch manifest. Never releases partial outputs on failure."""
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RedactionError(ErrorCode.INVALID_PLAN, f"Invalid manifest JSON: {exc}") from exc

    schema = json.loads(MANIFEST_SCHEMA_PATH.read_text(encoding="utf-8"))
    try:
        jsonschema.validate(instance=manifest, schema=schema)
    except jsonschema.ValidationError as exc:
        raise RedactionError(ErrorCode.INVALID_PLAN, f"Manifest schema error: {exc}") from exc

    succeeded: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    for item in manifest["items"]:
        status = item["review_status"]
        if status == "skipped":
            skipped.append({"item_id": item["item_id"], "reason": "skipped"})
            continue
        if status != "approved":
            failed.append(
                {
                    "item_id": item["item_id"],
                    "error_code": ErrorCode.UNREVIEWED_SUGGESTIONS.value,
                    "message": "Manifest item is pending_review; human approval required",
                }
            )
            continue

        try:
            plan = load_plan(Path(item["plan_path"]))
            res = execute_redaction_job(
                Path(item["input_path"]),
                plan,
                Path(item["output_path"]),
                receipt_path=Path(item["receipt_path"]),
                limits=limits,
                dry_run=dry_run,
            )
            succeeded.append(
                {
                    "item_id": item["item_id"],
                    "output_path": str(res.output_path),
                    "receipt_path": str(res.receipt_path),
                    "passed": res.verification.passed,
                }
            )
        except RedactionError as exc:
            failed.append({"item_id": item["item_id"], **exc.to_dict()})

    return {
        "manifest_id": manifest["manifest_id"],
        "dry_run": dry_run,
        "succeeded": succeeded,
        "failed": failed,
        "skipped": skipped,
    }
