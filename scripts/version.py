"""Validate a release or prepare a local, reviewable version and changelog diff."""

import argparse
import json
import re
import runpy
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION_FILE = ROOT / "core/_version.py"
WEB = ROOT / "apps/web"


def semver(value: str) -> str:
    if not re.fullmatch(r"(?:0|[1-9]\d*)(?:\.(?:0|[1-9]\d*)){2}(?:rc[1-9]\d*)?", value):
        raise ValueError(f"Unsupported version {value}")
    return value.replace("rc", "-rc.")


def next_version(current: str, kind: str, subjects: list[str]) -> str:
    base, _, rc = current.partition("rc")
    if kind == "auto":
        if rc:
            kind = "rc"
        elif any(re.match(r"^\w+(?:\(.+?\))?!:", s) or "BREAKING CHANGE:" in s for s in subjects):
            kind = "major"
        elif any(re.match(r"^feat(?:\(.+?\))?:", s) for s in subjects):
            kind = "minor"
        else:
            kind = "patch"
    if kind == "stable":
        if not rc:
            raise ValueError("Already stable")
        return base
    if kind == "rc":
        if not rc:
            raise ValueError("Start a new candidate with patch-rc, minor-rc or major-rc")
        return f"{base}rc{int(rc) + 1}"
    parts = list(map(int, base.split(".")))
    index = ["major", "minor", "patch"].index(kind.removesuffix("-rc"))
    parts[index] += 1
    parts[index + 1 :] = [0] * (2 - index)
    return ".".join(map(str, parts)) + ("rc1" if kind.endswith("-rc") else "")


def git(*args: str) -> str:
    binary = shutil.which("git")
    if not binary:
        raise RuntimeError("Git required")
    return subprocess.check_output([binary, *args], cwd=ROOT, text=True).strip()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag")
    parser.add_argument(
        "--prepare",
        choices=["auto", "stable", "rc", "patch", "minor", "major", "patch-rc", "minor-rc", "major-rc"],
    )
    args = parser.parse_args()
    current = runpy.run_path(str(VERSION_FILE))["VERSION"]
    web = semver(current)
    tag = f"v{web}"
    pkg = WEB / "package.json"
    lock = WEB / "package-lock.json"
    manifest = json.loads(pkg.read_text())
    npm = json.loads(lock.read_text())
    log = ROOT / "CHANGELOG.md"
    if any(obj["version"] != web for obj in (manifest, npm, npm["packages"][""])):
        raise SystemExit("Web package and lockfile must match " + tag)
    if not log.read_text().startswith(f"# Changelog\n\n## [{web}]"):
        raise SystemExit("Changelog must start with " + tag)
    if args.tag is not None and args.tag != tag:
        raise SystemExit(f"Expected {tag}, got {args.tag}")
    if args.prepare:
        if git("status", "--porcelain"):
            raise SystemExit("Commit or stash local changes before preparing a release")
        if not git("tag", "--merged", "HEAD", "--list", tag):
            raise SystemExit(f"Current version {tag} has no reachable tag. Fetch tags or finish it first.")
        subjects = git("log", "--no-merges", "--format=%s", f"{tag}..HEAD").splitlines()
        if not subjects and args.prepare != "stable":
            raise SystemExit("No commits since " + tag)
        bodies = git("log", "--format=%b", f"{tag}..HEAD").splitlines()
        new = next_version(
            current, args.prepare, subjects + [line for line in bodies if line.startswith("BREAKING CHANGE:")]
        )
        web = semver(new)
        tag = "v" + web
        if git("tag", "--list", tag):
            raise SystemExit(f"{tag} already exists")
        notes = "\n".join(f"- {s}" for s in subjects) or f"- Promote {current} to stable."
        previous = log.read_text().removeprefix("# Changelog\n\n")
        log.write_text(f"# Changelog\n\n## [{web}]\n\n{notes}\n\n{previous}")
        VERSION_FILE.write_text(f'VERSION = "{new}"\n')
        manifest["version"] = npm["version"] = npm["packages"][""]["version"] = web
        for path, data in ((pkg, manifest), (lock, npm)):
            path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    print(tag)


if __name__ == "__main__":
    main()
