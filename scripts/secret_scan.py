"""Deterministic repository hygiene & secret scanner for pre-commit and CI."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

FORBIDDEN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("private_key_header", re.compile(r"-----BEGIN (?:RSA|OPENSSH|EC|PGP|PRIVATE) KEY-----")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("openai_anthropic_key", re.compile(r"\b(?:sk-[A-Za-z0-9]{20,}|sk-ant-[A-Za-z0-9\-]{20,})\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("machine_home_path", re.compile(r"/(?:home|Users)/[A-Za-z0-9._\-]+/")),
]

FORBIDDEN_EXTENSIONS = {".sqlite", ".sqlite3", ".db", ".pem", ".key", ".p12"}


def tracked_files() -> list[Path]:
    git_bin = shutil.which("git")
    if not git_bin:
        raise RuntimeError("git executable not found on PATH")
    res = subprocess.run(
        [git_bin, "ls-files", "-z"],
        capture_output=True,
        check=True,
    )
    items = [p.decode("utf-8") for p in res.stdout.split(b"\x00") if p]
    return [Path(p) for p in items]


def scan_repo() -> list[str]:
    findings: list[str] = []
    for path in tracked_files():
        if path.suffix.lower() in FORBIDDEN_EXTENSIONS:
            findings.append(f"Forbidden tracked file extension: {path}")
            continue
        if path.name.startswith(".env") and path.name != ".env.example":
            findings.append(f"Forbidden tracked env file: {path}")
            continue
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for label, pat in FORBIDDEN_PATTERNS:
            if path.as_posix() == "scripts/secret_scan.py":
                continue
            if pat.search(text):
                findings.append(f"{label} matched in {path}")
    return findings


def main() -> int:
    issues = scan_repo()
    if issues:
        for issue in issues:
            sys.stderr.write(f"[SECRET_SCAN_FAIL] {issue}\n")
        return 1
    print("Secret & hygiene scan passed (0 issues across tracked files).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
