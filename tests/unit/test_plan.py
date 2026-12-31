"""Unit tests for versioned plans and stale plan rejection (A14)."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.errors import ErrorCode, RedactionError
from core.ingest import inspect_document
from core.plan import PlanRegion, RedactionPlan, verify_plan_freshness
from fixtures.synthetic.generator import SyntheticCorpus


@pytest.mark.unit
def test_stale_plan_rejected_on_digest_change(corpus: SyntheticCorpus, tmp_path: Path) -> None:
    info = inspect_document(corpus.basic_pdf)
    plan = RedactionPlan.create_for_document(
        info,
        [
            PlanRegion(
                region_id="r1",
                page_index=0,
                coord_space="normalized_top_left",
                bbox=[0.1, 0.1, 0.5, 0.2],
                source_type="manual",
                status="accepted",
            )
        ],
    )
    # Inspect a different file (hostile_pdf) and attempt to apply plan bound to basic_pdf
    other_info = inspect_document(corpus.hostile_pdf)
    with pytest.raises(RedactionError) as exc_info:
        verify_plan_freshness(plan, other_info)
    assert exc_info.value.code == ErrorCode.STALE_PLAN


@pytest.mark.unit
def test_unreviewed_suggestions_blocked_unless_explicit(corpus: SyntheticCorpus) -> None:
    info = inspect_document(corpus.basic_pdf)
    plan = RedactionPlan.create_for_document(
        info,
        [
            PlanRegion(
                region_id="r1",
                page_index=0,
                coord_space="normalized_top_left",
                bbox=[0.1, 0.1, 0.5, 0.2],
                source_type="text_rule",
                status="suggested",
            )
        ],
    )
    with pytest.raises(RedactionError) as exc_info:
        verify_plan_freshness(plan, info)
    assert exc_info.value.code == ErrorCode.UNREVIEWED_SUGGESTIONS
