"""Secure Redaction CLI entrypoint (inspect, plan-init, redact, verify, receipt-verify, keygen)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import typer

from core import __version__
from core.batch import execute_batch_manifest, prepare_batch_manifest
from core.detect import detect_sensitive_regions
from core.errors import ErrorCode, RedactionError
from core.ingest import inspect_document
from core.jobs import execute_redaction_job
from core.plan import PlanRegion, RedactionPlan, load_plan
from core.policy import default_policy, load_policy
from core.receipt import generate_ed25519_keypair, verify_receipt
from core.storage import atomic_write_bytes
from core.verify import verify_standalone_pdf

app = typer.Typer(
    name="secure-redaction",
    help="Offline-capable, verifiable high-assurance PDF and image redaction CLI.",
    no_args_is_help=True,
)


@app.callback(invoke_without_command=True)
def root(version: bool = typer.Option(False, "--version", is_eager=True)) -> None:
    """Offline document redaction and verification."""
    if version:
        typer.echo(f"secure-redaction {__version__}")
        raise typer.Exit()


def _emit_error(exc: RedactionError, json_output: bool) -> None:
    if json_output:
        sys.stderr.write(json.dumps(exc.to_dict()) + "\n")
    else:
        typer.secho(f"[{exc.code.value}] {exc.message}", fg=typer.colors.RED, err=True)


@app.command("inspect")
def cmd_inspect(
    input_file: Path = typer.Argument(..., help="Path to PDF, PNG, or JPEG file"),
    json_output: bool = typer.Option(True, "--json/--no-json", help="Emit machine-readable JSON"),
) -> None:
    """Safely inspect an untrusted document without modifying it."""
    try:
        info = inspect_document(input_file)
        if json_output:
            typer.echo(json.dumps(info.to_dict(), indent=2))
        else:
            typer.echo(
                f"Format: {info.source_format}, Pages: {info.page_count}, SHA256: {info.source_sha256}"
            )
    except RedactionError as exc:
        _emit_error(exc, json_output)
        raise typer.Exit(code=exc.exit_code) from exc


@app.command("plan-init")
def cmd_plan_init(
    input_file: Path = typer.Argument(..., help="Path to source document"),
    plan_out: Path = typer.Option(..., "--out", "-o", help="Output plan JSON path"),
    region: list[str] = typer.Option(
        [],
        "--region",
        help="Region spec: page:coord_space:x0,y0,x1,y1 (coord_space=norm|pdf; page is 0-indexed)",
    ),
    dpi: int = typer.Option(200, "--dpi", help="Raster export DPI (72-300)"),
    json_output: bool = typer.Option(True, "--json/--no-json"),
) -> None:
    """Create a versioned source-bound RedactionPlan JSON file."""
    try:
        info = inspect_document(input_file)
        regions: list[PlanRegion] = []
        for idx, spec in enumerate(region):
            parts = spec.split(":")
            if len(parts) != 3:
                raise RedactionError(
                    ErrorCode.INVALID_PLAN,
                    f"Invalid --region spec '{spec}'; expected page:norm|pdf:x0,y0,x1,y1",
                )
            page_idx = int(parts[0])
            cs_raw = parts[1]
            coord_space = (
                "normalized_top_left"
                if cs_raw == "norm"
                else "pdf_points_media"
                if cs_raw == "pdf"
                else cs_raw
            )
            coords = [float(c) for c in parts[2].split(",")]
            if len(coords) != 4:
                raise RedactionError(ErrorCode.INVALID_PLAN, f"Expected 4 coordinates in '{spec}'")
            regions.append(
                PlanRegion(
                    region_id=f"reg-{idx + 1:04d}",
                    page_index=page_idx,
                    coord_space=coord_space,  # type: ignore[arg-type]
                    bbox=coords,
                    source_type="manual",
                    category="manual",
                    confidence=1.0,
                    status="accepted",
                )
            )
        plan = RedactionPlan.create_for_document(info, regions, render_dpi=dpi)
        atomic_write_bytes(plan_out, plan.model_dump_json(indent=2).encode("utf-8"))
        if json_output:
            typer.echo(
                json.dumps({"plan_id": plan.plan_id, "plan_path": str(plan_out), "regions": len(regions)})
            )
    except RedactionError as exc:
        _emit_error(exc, json_output)
        raise typer.Exit(code=exc.exit_code) from exc


@app.command("redact")
def cmd_redact(
    input_file: Path = typer.Argument(..., help="Source PDF or image"),
    plan_file: Path = typer.Option(..., "--plan", "-p", help="Source-bound plan JSON"),
    output_file: Path = typer.Option(..., "--out", "-o", help="Sanitized output path"),
    receipt_file: Path | None = typer.Option(None, "--receipt", "-r", help="Public receipt JSON path"),
    signing_key: Path | None = typer.Option(None, "--sign-key", help="Optional Ed25519 private key PEM"),
    pad_px: int = typer.Option(1, "--pad-px", min=0, max=64, help="Outward pixel bleed pad (0-64)"),
    allow_degraded_verifier: bool = typer.Option(
        False,
        "--allow-degraded-verifier",
        help="Allow export without Poppler third-stack tools if unavailable",
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Validate plan and report counts without exporting"
    ),
    json_output: bool = typer.Option(True, "--json/--no-json"),
) -> None:
    """Execute high-assurance redaction, independent verification, and atomic export."""
    try:
        plan = load_plan(plan_file)
        res = execute_redaction_job(
            input_file,
            plan,
            output_file,
            receipt_path=receipt_file,
            pad_px=pad_px,
            signing_private_key_path=signing_key,
            dry_run=dry_run,
            allow_degraded_verifier=allow_degraded_verifier,
        )
        payload = {
            "status": "dry_run_ok" if dry_run else "verified_exported",
            "output_path": str(res.output_path),
            "receipt_path": str(res.receipt_path) if res.receipt_path else None,
            "receipt": res.receipt,
        }
        if json_output:
            typer.echo(json.dumps(payload, indent=2))
        else:
            typer.echo(f"Exported verified artifact to {res.output_path}")
    except RedactionError as exc:
        _emit_error(exc, json_output)
        raise typer.Exit(code=exc.exit_code) from exc


@app.command("verify")
def cmd_verify(
    output_file: Path = typer.Argument(..., help="Sanitized PDF to verify independently"),
    plan_file: Path | None = typer.Option(None, "--plan", "-p", help="Original plan for page count/geometry"),
    canary: list[str] = typer.Option(
        [], "--canary", help="Optional synthetic canary string to assert absent"
    ),
    allow_degraded_verifier: bool = typer.Option(
        False,
        "--allow-degraded-verifier",
        help="Allow verification without Poppler third-stack tools if unavailable",
    ),
    json_output: bool = typer.Option(True, "--json/--no-json"),
) -> None:
    """Independently verify structural hygiene and text absence on a sanitized PDF."""
    try:
        from core.geometry import PageGeometry, region_bbox_to_normalized

        info = inspect_document(output_file)
        expected_pages = info.pages
        accepted_masks: dict[int, list[tuple[float, float, float, float]]] | None = None
        verify_dpi = 150
        if plan_file is not None:
            plan = load_plan(plan_file)
            if len(plan.pages) != len(info.pages):
                raise RedactionError(
                    ErrorCode.VERIFICATION_FAILED,
                    f"Output page count {len(info.pages)} != plan {len(plan.pages)}",
                )
            verify_dpi = plan.render_dpi
            accepted_masks = {i: [] for i in range(len(plan.pages))}
            for reg in plan.regions:
                if reg.status == "accepted" and 0 <= reg.page_index < len(plan.pages):
                    p = plan.pages[reg.page_index]
                    # Use original plan page geometry if pdf_points_media, else output page geometry
                    geom = (
                        PageGeometry(
                            page_index=p.page_index,
                            media_box=(0.0, 0.0, p.width_pt, p.height_pt),
                            crop_box=tuple(p.crop_box) if p.crop_box else (0.0, 0.0, p.width_pt, p.height_pt),  # type: ignore[arg-type]
                            rotation=p.rotation,
                        )
                        if reg.coord_space == "pdf_points_media"
                        else info.pages[reg.page_index]
                    )
                    accepted_masks[reg.page_index].append(
                        region_bbox_to_normalized(
                            (reg.bbox[0], reg.bbox[1], reg.bbox[2], reg.bbox[3]),
                            reg.coord_space,
                            geom,
                        )
                    )
        report = verify_standalone_pdf(
            output_file,
            expected_pages,
            accepted_masks=accepted_masks,
            dpi=verify_dpi,
            canaries=canary or None,
            allow_degraded_verifier=allow_degraded_verifier,
        )
        report.require_passed()
        if json_output:
            typer.echo(
                json.dumps(
                    {"passed": report.passed, "checks": [c.to_receipt_dict() for c in report.checks]},
                    indent=2,
                )
            )
    except RedactionError as exc:
        _emit_error(exc, json_output)
        raise typer.Exit(code=exc.exit_code) from exc


@app.command("receipt-verify")
def cmd_receipt_verify(
    receipt_file: Path = typer.Argument(..., help="Path to receipt JSON"),
    artifact_file: Path = typer.Argument(..., help="Path to redacted output file"),
    public_key: Path | None = typer.Option(None, "--pub-key", help="Optional Ed25519 public key PEM"),
    json_output: bool = typer.Option(True, "--json/--no-json"),
) -> None:
    """Verify a receipt against a redacted output artifact and optional Ed25519 public key."""
    try:
        res = verify_receipt(receipt_file, artifact_file, public_key_path=public_key)
        if json_output:
            typer.echo(json.dumps(res, indent=2))
    except RedactionError as exc:
        _emit_error(exc, json_output)
        raise typer.Exit(code=exc.exit_code) from exc


@app.command("keygen")
def cmd_keygen(
    private_out: Path = typer.Option(..., "--priv", help="Private key PEM output path"),
    public_out: Path = typer.Option(..., "--pub", help="Public key PEM output path"),
) -> None:
    """Generate a local Ed25519 keypair for signing verification receipts."""
    key_id = generate_ed25519_keypair(private_out, public_out)
    typer.echo(json.dumps({"key_id": key_id, "private_key": str(private_out), "public_key": str(public_out)}))


@app.command("detect")
def cmd_detect(
    input_file: Path = typer.Argument(..., help="Source PDF or image"),
    plan_out: Path = typer.Option(..., "--plan-out", "-o", help="Output suggested RedactionPlan JSON"),
    findings_out: Path | None = typer.Option(None, "--findings-out", help="Optional findings JSON"),
    policy_file: Path | None = typer.Option(None, "--policy", help="Optional YAML/JSON policy file"),
    run_ocr_all: bool = typer.Option(False, "--ocr-all", help="Run OCR even on born-digital pages"),
    json_output: bool = typer.Option(True, "--json/--no-json"),
) -> None:
    """Detect sensitive regions locally using text extraction, offline OCR, and policy regexes."""
    try:
        pol = load_policy(policy_file) if policy_file is not None else default_policy()
        rep = detect_sensitive_regions(
            input_file,
            policy=pol,
            run_ocr_on_all_pages=run_ocr_all,
        )
        atomic_write_bytes(plan_out, rep.suggested_plan.model_dump_json(indent=2).encode("utf-8"))
        if findings_out is not None:
            atomic_write_bytes(
                findings_out,
                json.dumps(rep.findings_payload, indent=2).encode("utf-8"),
            )
        if json_output:
            typer.echo(
                json.dumps(
                    {
                        "plan_id": rep.suggested_plan.plan_id,
                        "plan_out": str(plan_out),
                        "findings_count": len(rep.findings_payload["findings"]),
                        "coverage": rep.coverage,
                    },
                    indent=2,
                )
            )
    except RedactionError as exc:
        _emit_error(exc, json_output)
        raise typer.Exit(code=exc.exit_code) from exc


@app.command("serve")
def cmd_serve(
    port: int = typer.Option(8765, "--port", help="Loopback TCP port on 127.0.0.1"),
    ui_dist: Path | None = typer.Option(
        None,
        "--ui-dist",
        help="Optional path to built React web UI dist/ directory",
    ),
) -> None:
    """Run local loopback workbench API (127.0.0.1 only) with per-session bearer token."""
    import uvicorn

    from core.api.local_app import LocalWorkbenchState, create_local_app

    default_dist = Path(__file__).resolve().parent.parent / "apps" / "web" / "dist"
    dist_dir = ui_dist if ui_dist is not None else default_dist
    state = LocalWorkbenchState()
    local_app = create_local_app(state, static_dist_dir=dist_dir if dist_dir.exists() else None)
    typer.echo(f"Local workbench listening on http://127.0.0.1:{port}")
    typer.echo(f"Session token: {state.session_token}")
    if dist_dir.exists():
        typer.echo(f"Open UI: http://127.0.0.1:{port}/#token={state.session_token}")
    try:
        uvicorn.run(local_app, host="127.0.0.1", port=port, log_level="warning")
    finally:
        state.cleanup_all()


@app.command("batch-prepare")
def cmd_batch_prepare(
    input_dir: Path = typer.Argument(..., help="Directory of PDF/PNG/JPEG files"),
    work_dir: Path = typer.Option(..., "--work-dir", help="Directory for generated plans and manifest"),
    out_dir: Path = typer.Option(..., "--out-dir", help="Target directory for future verified outputs"),
    policy_file: Path | None = typer.Option(None, "--policy", help="YAML/JSON policy file"),
    json_output: bool = typer.Option(True, "--json/--no-json"),
) -> None:
    """Detect across a batch of documents and write a review manifest."""
    try:
        if not input_dir.is_dir():
            raise RedactionError(ErrorCode.INVALID_INPUT_PATH, "input_dir must be a directory")
        files = [
            p
            for p in sorted(input_dir.iterdir())
            if p.is_file() and p.suffix.lower() in (".pdf", ".png", ".jpg", ".jpeg")
        ]
        pol = load_policy(policy_file) if policy_file is not None else default_policy()
        res = prepare_batch_manifest(files, work_dir, out_dir, pol)
        manifest_path = work_dir / "review_manifest.json"
        atomic_write_bytes(manifest_path, json.dumps(res["manifest"], indent=2).encode("utf-8"))
        out_payload = {
            "manifest_path": str(manifest_path),
            "item_count": len(res["manifest"]["items"]),
            "error_count": len(res["errors"]),
            "errors": res["errors"],
        }
        if json_output:
            typer.echo(json.dumps(out_payload, indent=2))
        if res["errors"]:
            raise typer.Exit(code=4)
    except RedactionError as exc:
        _emit_error(exc, json_output)
        raise typer.Exit(code=exc.exit_code) from exc


@app.command("batch-apply")
def cmd_batch_apply(
    manifest_file: Path = typer.Argument(..., help="Path to reviewed manifest JSON"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Validate plans without exporting"),
    json_output: bool = typer.Option(True, "--json/--no-json"),
) -> None:
    """Execute an approved batch manifest and exit nonzero if any item fails."""
    try:
        summary = execute_batch_manifest(manifest_file, dry_run=dry_run)
        if json_output:
            typer.echo(json.dumps(summary, indent=2))
        if summary["failed"]:
            raise typer.Exit(code=10)
    except RedactionError as exc:
        _emit_error(exc, json_output)
        raise typer.Exit(code=exc.exit_code) from exc


def main() -> None:
    app()


if __name__ == "__main__":
    main()
