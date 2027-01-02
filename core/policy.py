"""Deterministic redaction policy schema loading and default identifier rules."""

from __future__ import annotations

import json
import re
from importlib.resources import files
from pathlib import Path
from typing import Any

import jsonschema
import yaml
from pydantic import BaseModel, Field

from core.errors import ErrorCode, RedactionError

POLICY_SCHEMA_PATH = files("core") / "schemas" / "policy.schema.json"


class PolicyRule(BaseModel):
    rule_id: str
    category: str
    pattern: str
    enabled: bool = True
    case_insensitive: bool = False

    def compile(self) -> re.Pattern[str]:
        flags = re.IGNORECASE if self.case_insensitive else 0
        try:
            return re.compile(self.pattern, flags)
        except re.error as exc:
            raise RedactionError(
                ErrorCode.INVALID_POLICY,
                f"Invalid regex in policy rule '{self.rule_id}': {exc}",
            ) from exc


class RedactionPolicy(BaseModel):
    schema_version: str = "1.0.0"
    policy_id: str = "default-pii"
    policy_version: str = "1.0.0"
    render_dpi: int = 200
    require_human_review: bool = True
    auto_accept_categories: list[str] = Field(default_factory=list)
    min_ocr_confidence: float = 0.6
    rules: list[PolicyRule] = Field(default_factory=list)


def default_policy() -> RedactionPolicy:
    """Built-in deterministic detection policy for common identifiers."""
    return RedactionPolicy(
        policy_id="default-pii",
        policy_version="1.0.0",
        render_dpi=200,
        require_human_review=True,
        auto_accept_categories=[],
        min_ocr_confidence=0.6,
        rules=[
            PolicyRule(
                rule_id="email",
                category="email",
                pattern=r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}",
                enabled=True,
            ),
            PolicyRule(
                rule_id="phone_us_intl",
                category="phone",
                pattern=(
                    r"(?:\+?\d{1,3}[\s\-.])?(?:\(\d{3}\)[\s\-.]?|\d{3}[\s\-.])"
                    r"\d{3}[\s\-.]\d{4}\b|\+?\d{1,3}[\s\-.]\d{3}[\s\-.]\d{4}\b"
                ),
                enabled=True,
            ),
            PolicyRule(
                rule_id="ssn_like",
                category="government_id",
                pattern=r"\b\d{3}-\d{2}-\d{4}\b",
                enabled=True,
            ),
            PolicyRule(
                rule_id="ipv4",
                category="ip_address",
                pattern=r"\b(?:\d{1,3}\.){3}\d{1,3}\b",
                enabled=True,
            ),
        ],
    )


def load_policy(path: Path) -> RedactionPolicy:
    """Load and validate a YAML or JSON RedactionPolicy file."""
    try:
        raw_text = path.read_text(encoding="utf-8")
        data: Any = yaml.safe_load(raw_text)
    except (OSError, yaml.YAMLError) as exc:
        raise RedactionError(ErrorCode.INVALID_POLICY, f"Failed to parse policy file: {exc}") from exc
    if not isinstance(data, dict):
        raise RedactionError(ErrorCode.INVALID_POLICY, "Policy file must be a mapping/object")

    schema = json.loads(POLICY_SCHEMA_PATH.read_text(encoding="utf-8"))
    try:
        jsonschema.validate(instance=data, schema=schema)
        policy = RedactionPolicy.model_validate(data)
    except (jsonschema.ValidationError, ValueError) as exc:
        raise RedactionError(ErrorCode.INVALID_POLICY, f"Policy schema error: {exc}") from exc

    for rule in policy.rules:
        if rule.enabled:
            rule.compile()
    return policy
