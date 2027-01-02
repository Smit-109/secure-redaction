import runpy
from pathlib import Path

import pytest

module = runpy.run_path(str(Path(__file__).resolve().parents[2] / "scripts/version.py"))
next_version = module["next_version"]
semver = module["semver"]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("current", "kind", "subject", "expected"),
    [
        ("0.1.0rc1", "auto", "feat: example", "0.1.0rc2"),
        ("0.1.0rc2", "stable", "", "0.1.0"),
        ("0.1.0", "auto", "fix: example", "0.1.1"),
        ("0.1.0", "auto", "feat(ui): example", "0.2.0"),
        ("0.1.0", "auto", "fix(api)!: example", "1.0.0"),
        ("0.1.0", "minor-rc", "", "0.2.0rc1"),
    ],
)
def test_next_version(current, kind, subject, expected):
    assert next_version(current, kind, [subject]) == expected


@pytest.mark.unit
def test_invalid_versions():
    assert semver("0.1.0rc1") == "0.1.0-rc.1"
    with pytest.raises(ValueError):
        semver("0.1.0rc0")
    with pytest.raises(ValueError):
        next_version("0.1.0", "stable", [])
