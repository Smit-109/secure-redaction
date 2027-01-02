"""Run with a wheel installation from a disposable directory outside the repository."""

import json
import subprocess
import sys
from importlib.metadata import version
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory

from core import VERIFIER_VERSION, __version__
from fixtures.synthetic.generator import generate_synthetic_corpus


def main() -> None:
    cli = Path(sys.executable).with_name("secure-redaction")
    assert version("secure-redaction") == __version__ == VERIFIER_VERSION
    for name in ("findings", "manifest", "plan", "policy", "receipt"):
        json.loads((files("core") / "schemas" / f"{name}.schema.json").read_text(encoding="utf-8"))
    with TemporaryDirectory() as folder:
        root = Path(folder)
        source = generate_synthetic_corpus(root / "fixtures").basic_pdf
        plan = root / "plan.json"
        output = root / "out.pdf"
        receipt = root / "receipt.json"

        def run(*args: str | Path) -> str:
            return subprocess.check_output([cli, *args], cwd=root, text=True)

        assert run("--version").strip() == f"secure-redaction {__version__}"
        run("detect", source, "--plan-out", plan)
        data = json.loads(plan.read_text())
        assert data["regions"]
        for region in data["regions"]:
            region["status"] = "accepted"
        plan.write_text(json.dumps(data))
        run("redact", source, "--plan", plan, "--out", output, "--receipt", receipt)
        run("verify", output, "--plan", plan)
        run("receipt-verify", receipt, output)
        assert json.loads(receipt.read_text())["verifier_version"] == __version__
        output.write_bytes(output.read_bytes() + b"changed")
        assert (
            subprocess.run([cli, "receipt-verify", receipt, output], cwd=root, capture_output=True).returncode
            != 0
        )
    print(f"Package smoke test passed for {__version__}")


if __name__ == "__main__":
    main()
