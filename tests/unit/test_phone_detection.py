
"""Tests for the existing default phone detection rule."""

from __future__ import annotations

import pytest

from core.policy import default_policy


def get_phone_rule():
    return next(
        rule
        for rule in default_policy().rules
        if rule.rule_id == "phone_us_intl"
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    "phone_number",
    [
        "202 555 0101",
        "(202) 555-0102",
        "202.555.0103",
        "+1 202 555 0104",
    ],
)
def test_default_phone_rule_matches_synthetic_numbers(
    phone_number: str,
) -> None:
    """The existing phone rule should match fictional phone examples."""
    assert get_phone_rule().compile().search(phone_number) is not None


@pytest.mark.unit
@pytest.mark.parametrize(
    "date",
    [
        "2025-01-02",
        "12/31/2025",
        "2026.05.20",
    ],
)
def test_default_phone_rule_does_not_match_dates(date: str) -> None:
    """Dates should not be detected as phone numbers."""
    assert get_phone_rule().compile().search(date) is None


# Limitation: These examples do not establish support for every
# international phone-number format. The existing rule is unchanged.
