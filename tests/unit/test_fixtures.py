"""Unit test for reproducible deterministic synthetic fixture generation (A24)."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.storage import sha256_file
from fixtures.synthetic.generator import generate_synthetic_corpus


@pytest.mark.unit
def test_fixture_generation_is_reproducible(tmp_path: Path) -> None:
    d1 = tmp_path / "run1"
    d2 = tmp_path / "run2"
    c1 = generate_synthetic_corpus(d1)
    c2 = generate_synthetic_corpus(d2)

    assert sha256_file(c1.basic_pdf) == sha256_file(c2.basic_pdf)
    assert sha256_file(c1.rotated_cropped_pdf) == sha256_file(c2.rotated_cropped_pdf)
    assert sha256_file(c1.scanned_pdf) == sha256_file(c2.scanned_pdf)
    assert c1.encrypted_pdf.exists() and c2.encrypted_pdf.exists()
    assert sha256_file(c1.canary_png) == sha256_file(c2.canary_png)
