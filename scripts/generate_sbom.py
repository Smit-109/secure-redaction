"""Generate a CycloneDX 1.5 JSON SBOM from installed Python packages and web lockfile."""

from __future__ import annotations

import argparse
import importlib.metadata as md
import json
import runpy
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def generate_sbom(web_lockfile: Path | None = None) -> dict[str, Any]:
    components: list[dict[str, Any]] = []
    for dist in sorted(md.distributions(), key=lambda d: d.metadata["Name"].lower()):
        name = dist.metadata["Name"]
        # The root application is already described in metadata. An editable
        # install may still have stale distribution metadata after a bump.
        if name.lower().replace("_", "-") == "secure-redaction":
            continue
        ver = dist.metadata["Version"]
        lic = dist.metadata.get("License-Expression") or dist.metadata.get("License") or "UNKNOWN"
        components.append(
            {
                "type": "library",
                "name": name,
                "version": ver,
                "purl": f"pkg:pypi/{name.lower()}@{ver}",
                "licenses": [{"license": {"name": str(lic)[:120]}}],
            }
        )

    if web_lockfile and web_lockfile.exists():
        lock = json.loads(web_lockfile.read_text(encoding="utf-8"))
        for pkg_path, info in sorted(lock.get("packages", {}).items()):
            if not pkg_path.startswith("node_modules/"):
                continue
            name = pkg_path.removeprefix("node_modules/")
            ver = info.get("version", "0.0.0")
            lic = info.get("license", "UNKNOWN")
            components.append(
                {
                    "type": "library",
                    "name": name,
                    "version": ver,
                    "purl": f"pkg:npm/{name}@{ver}",
                    "licenses": [{"license": {"name": str(lic)}}],
                }
            )

    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": f"urn:uuid:{uuid.uuid4()}",
        "version": 1,
        "metadata": {
            "timestamp": datetime.now(UTC).isoformat(),
            "component": {
                "type": "application",
                "name": "secure-redaction",
                "version": runpy.run_path(str(Path(__file__).resolve().parents[1] / "core/_version.py"))[
                    "VERSION"
                ],
            },
        },
        "components": components,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate CycloneDX SBOM JSON.")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--web-lock", type=Path, default=Path("apps/web/package-lock.json"))
    args = parser.parse_args()
    sbom = generate_sbom(args.web_lock)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(sbom, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
