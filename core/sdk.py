"""Clean Python SDK surface wrapping core document inspection, detection, redaction, and verification."""

from __future__ import annotations

from core.detect import DetectionReport, detect_sensitive_regions
from core.ingest import DocumentInspection, inspect_document
from core.jobs import RedactionJobResult, execute_redaction_job
from core.limits import DEFAULT_LIMITS, ResourceLimits
from core.plan import PlanRegion, RedactionPlan
from core.policy import RedactionPolicy, default_policy, load_policy
from core.receipt import verify_receipt

__all__ = [
    "DEFAULT_LIMITS",
    "DetectionReport",
    "DocumentInspection",
    "PlanRegion",
    "RedactionJobResult",
    "RedactionPlan",
    "RedactionPolicy",
    "ResourceLimits",
    "default_policy",
    "detect_sensitive_regions",
    "execute_redaction_job",
    "inspect_document",
    "load_policy",
    "verify_receipt",
]
