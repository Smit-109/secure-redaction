"""Shared pytest fixtures generating synthetic adversarial corpus (no real sensitive data)."""

from __future__ import annotations

from pathlib import Path

import pytest

from fixtures.synthetic.generator import SyntheticCorpus, generate_synthetic_corpus


@pytest.fixture(scope="session")
def corpus(tmp_path_factory: pytest.TempPathFactory) -> SyntheticCorpus:
    base: Path = tmp_path_factory.mktemp("synthetic_corpus")
    return generate_synthetic_corpus(base)
