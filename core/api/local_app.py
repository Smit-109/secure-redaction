"""Local loopback FastAPI service with per-session auth, strict Origin/Host checks, and XSS/CSRF defense."""

from __future__ import annotations

import hmac
import json
import os
import secrets
import shutil
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlsplit

from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from core.detect import detect_sensitive_regions
from core.errors import ErrorCode, RedactionError
from core.ingest import DocumentInspection, inspect_document
from core.jobs import execute_redaction_job
from core.limits import DEFAULT_LIMITS, ResourceLimits
from core.plan import PlanRegion, RedactionPlan, validate_plan_schema
from core.policy import default_policy
from core.render import render_document_pages


@dataclass
class SessionWorkspace:
    session_id: str
    created_at: float
    workdir: Path
    source_path: Path
    source_format: str
    inspection: DocumentInspection
    preview_dpi: int
    preview_pages: dict[int, Path] = field(default_factory=dict)
    findings_payload: dict[str, Any] | None = None
    coverage: dict[str, int] | None = None
    latest_plan: RedactionPlan | None = None
    verified_output_path: Path | None = None
    verified_output_pages: dict[int, Path] = field(default_factory=dict)
    receipt: dict[str, Any] | None = None
    verification_checks: list[dict[str, Any]] = field(default_factory=list)


class PlanUpdateRequest(BaseModel):
    regions: list[PlanRegion]
    render_dpi: int = 200


class RedactExecuteRequest(BaseModel):
    regions: list[PlanRegion]
    render_dpi: int = Field(default=200, ge=72, le=300)
    pad_px: int = Field(default=1, ge=0, le=64)


class LocalWorkbenchState:
    """In-memory non-persistent session registry with strict temp directory lifecycle."""

    def __init__(
        self,
        *,
        session_token: str | None = None,
        limits: ResourceLimits = DEFAULT_LIMITS,
        retention_seconds: int = 3600,
        allow_test_host: bool = False,
        allowed_origins: set[str] | None = None,
    ) -> None:
        self.session_token = session_token or secrets.token_urlsafe(32)
        self.limits = limits
        self.retention_seconds = retention_seconds
        self.allow_test_host = allow_test_host
        self.allowed_origins = allowed_origins or set()
        self.root_tmpdir = Path(tempfile.mkdtemp(prefix="sredact_ui_"))
        os.chmod(self.root_tmpdir, 0o700)
        self.sessions: dict[str, SessionWorkspace] = {}

    def prune_expired(self) -> int:
        now = time.time()
        expired = [
            sid for sid, sess in self.sessions.items() if (now - sess.created_at) > self.retention_seconds
        ]
        for sid in expired:
            self.delete_session(sid)
        return len(expired)

    def delete_session(self, session_id: str) -> bool:
        sess = self.sessions.pop(session_id, None)
        if sess is None:
            return False
        shutil.rmtree(sess.workdir, ignore_errors=True)
        return True

    def cleanup_all(self) -> None:
        for sid in list(self.sessions.keys()):
            self.delete_session(sid)
        shutil.rmtree(self.root_tmpdir, ignore_errors=True)


def _is_loopback_origin(origin: str, extra_allowed: set[str]) -> bool:
    if origin in extra_allowed:
        return True
    parsed = urlparse(origin)
    if parsed.scheme not in ("http", "https"):
        return False
    return parsed.hostname in ("127.0.0.1", "localhost", "::1")


def _is_allowed_host(host_header: str, allow_test_host: bool) -> bool:
    try:
        hostname = (urlsplit(f"http://{host_header}").hostname or "").lower()
    except ValueError:
        return False
    if hostname in ("127.0.0.1", "localhost", "::1"):
        return True
    return allow_test_host and hostname == "testserver"


def create_local_app(
    state: LocalWorkbenchState | None = None,
    *,
    static_dist_dir: Path | None = None,
) -> FastAPI:
    """Create the hardened local loopback FastAPI application."""
    wb = state or LocalWorkbenchState()
    app = FastAPI(title="Secure Redaction Local Workbench", docs_url=None, redoc_url=None)
    app.state.workbench = wb

    @app.middleware("http")
    async def security_headers_and_origin_guard(request: Request, call_next: Any) -> Response:
        host = request.headers.get("host", "")
        if not host or not _is_allowed_host(host, wb.allow_test_host):
            return JSONResponse(
                status_code=403,
                content={"error_code": ErrorCode.FORBIDDEN.value, "message": "Invalid Host header"},
            )

        origin = request.headers.get("origin")
        if origin is not None and not _is_loopback_origin(origin, wb.allowed_origins):
            return JSONResponse(
                status_code=403,
                content={"error_code": ErrorCode.FORBIDDEN.value, "message": "Cross-origin request blocked"},
            )

        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            referer = request.headers.get("referer")
            if (
                origin is None
                and referer is not None
                and not _is_loopback_origin(referer, wb.allowed_origins)
            ):
                return JSONResponse(
                    status_code=403,
                    content={
                        "error_code": ErrorCode.FORBIDDEN.value,
                        "message": "Cross-site referer blocked",
                    },
                )

        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "img-src 'self' blob: data:; "
            "style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; "
            "connect-src 'self'; "
            "frame-ancestors 'none'"
        )
        return response

    def require_token(authorization: str | None = Header(default=None)) -> None:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(
                status_code=401,
                detail={"error_code": ErrorCode.UNAUTHORIZED.value, "message": "Missing Bearer token"},
            )
        token = authorization[len("Bearer ") :].strip()
        if not hmac.compare_digest(token, wb.session_token):
            raise HTTPException(
                status_code=401,
                detail={"error_code": ErrorCode.UNAUTHORIZED.value, "message": "Invalid session token"},
            )

    def _get_session(session_id: str) -> SessionWorkspace:
        wb.prune_expired()
        sess = wb.sessions.get(session_id)
        if sess is None:
            raise HTTPException(
                status_code=404,
                detail={"error_code": ErrorCode.NOT_FOUND.value, "message": "Session not found"},
            )
        return sess

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "offline": True, "auth_required": True}

    @app.post("/api/sessions", dependencies=[Depends(require_token)])
    async def create_session(file: UploadFile = File(...)) -> dict[str, Any]:
        wb.prune_expired()
        sid = f"sess-{uuid.uuid4().hex[:16]}"
        sdir = wb.root_tmpdir / sid
        sdir.mkdir(parents=True, exist_ok=True)
        os.chmod(sdir, 0o700)

        src_file = sdir / "uploaded.bin"
        total = 0
        try:
            with open(src_file, "wb") as out_f:
                while True:
                    chunk = await file.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > wb.limits.max_file_bytes:
                        raise RedactionError(
                            ErrorCode.RESOURCE_LIMIT_EXCEEDED,
                            "Uploaded file exceeds max_file_bytes limit",
                        )
                    out_f.write(chunk)
            os.chmod(src_file, 0o400)

            inspection = inspect_document(src_file, limits=wb.limits)
            preview_dir = sdir / "previews"
            rendered = render_document_pages(
                src_file,
                inspection.source_format,
                preview_dir,
                dpi=150,
                limits=wb.limits,
            )
            preview_map = {int(r["page_index"]): Path(str(r["image_path"])) for r in rendered}
            plan = RedactionPlan.create_for_document(inspection, [], render_dpi=200)
            sess = SessionWorkspace(
                session_id=sid,
                created_at=time.time(),
                workdir=sdir,
                source_path=src_file,
                source_format=inspection.source_format,
                inspection=inspection,
                preview_dpi=150,
                preview_pages=preview_map,
                latest_plan=plan,
            )
            wb.sessions[sid] = sess
            return {
                "session_id": sid,
                "inspection": inspection.to_dict(),
                "plan": json.loads(plan.model_dump_json()),
            }
        except RedactionError as exc:
            shutil.rmtree(sdir, ignore_errors=True)
            raise HTTPException(status_code=400, detail=exc.to_dict()) from exc
        except Exception as exc:
            shutil.rmtree(sdir, ignore_errors=True)
            raise HTTPException(
                status_code=500,
                detail={"error_code": ErrorCode.WORKER_FAILED.value, "message": "Session open failed"},
            ) from exc

    @app.get("/api/sessions/{session_id}/pages/{page_index}/preview", dependencies=[Depends(require_token)])
    def get_source_preview(session_id: str, page_index: int) -> FileResponse:
        sess = _get_session(session_id)
        img_path = sess.preview_pages.get(page_index)
        if img_path is None or not img_path.exists():
            raise HTTPException(
                status_code=404,
                detail={"error_code": ErrorCode.NOT_FOUND.value, "message": "Page preview missing"},
            )
        return FileResponse(img_path, media_type="image/png")

    @app.post("/api/sessions/{session_id}/detect", dependencies=[Depends(require_token)])
    def run_detection(session_id: str) -> dict[str, Any]:
        sess = _get_session(session_id)
        try:
            rep = detect_sensitive_regions(
                sess.source_path,
                policy=default_policy(),
                limits=wb.limits,
            )
        except RedactionError as exc:
            raise HTTPException(status_code=400, detail=exc.to_dict()) from exc
        sess.findings_payload = rep.findings_payload
        sess.coverage = rep.coverage
        sess.latest_plan = rep.suggested_plan
        return {
            "findings": rep.findings_payload,
            "coverage": rep.coverage,
            "plan": json.loads(rep.suggested_plan.model_dump_json()),
        }

    @app.post("/api/sessions/{session_id}/redact", dependencies=[Depends(require_token)])
    def run_redact(session_id: str, body: RedactExecuteRequest) -> dict[str, Any]:
        sess = _get_session(session_id)
        plan = RedactionPlan.create_for_document(
            sess.inspection,
            body.regions,
            policy_id=sess.latest_plan.policy_id if sess.latest_plan else "manual-default",
            policy_version=sess.latest_plan.policy_version if sess.latest_plan else "1.0.0",
            render_dpi=body.render_dpi,
        )
        # Validate against strict schema
        validate_plan_schema(json.loads(plan.model_dump_json()))

        out_ext = "pdf" if sess.source_format == "pdf" else sess.source_format
        out_path = sess.workdir / f"verified_output.{out_ext}"
        rcpt_path = sess.workdir / "verified_receipt.json"
        # Clear previous output before attempting new export
        sess.verified_output_path = None
        sess.verified_output_pages = {}
        sess.receipt = None
        sess.verification_checks = []
        if out_path.exists():
            out_path.unlink()

        try:
            res = execute_redaction_job(
                sess.source_path,
                plan,
                out_path,
                receipt_path=rcpt_path,
                pad_px=body.pad_px,
                coverage=sess.coverage,
                limits=wb.limits,
            )
            out_preview_dir = sess.workdir / "output_previews"
            shutil.rmtree(out_preview_dir, ignore_errors=True)
            rendered_out = render_document_pages(
                out_path,
                out_ext,
                out_preview_dir,
                dpi=150,
                limits=wb.limits,
            )
        except RedactionError as exc:
            raise HTTPException(status_code=400, detail=exc.to_dict()) from exc

        sess.latest_plan = plan
        sess.verified_output_path = out_path
        sess.verified_output_pages = {int(r["page_index"]): Path(str(r["image_path"])) for r in rendered_out}
        sess.receipt = res.receipt
        sess.verification_checks = [c.to_receipt_dict() for c in res.verification.checks]
        return {
            "passed": res.verification.passed,
            "checks": sess.verification_checks,
            "receipt": res.receipt,
            "page_count": sess.inspection.page_count,
        }

    @app.get(
        "/api/sessions/{session_id}/output/pages/{page_index}/preview", dependencies=[Depends(require_token)]
    )
    def get_output_preview(session_id: str, page_index: int) -> FileResponse:
        sess = _get_session(session_id)
        if sess.verified_output_path is None:
            raise HTTPException(
                status_code=409,
                detail={"error_code": ErrorCode.VERIFICATION_FAILED.value, "message": "Output not verified"},
            )
        img_path = sess.verified_output_pages.get(page_index)
        if img_path is None or not img_path.exists():
            raise HTTPException(
                status_code=404,
                detail={"error_code": ErrorCode.NOT_FOUND.value, "message": "Output preview missing"},
            )
        return FileResponse(img_path, media_type="image/png")

    @app.get("/api/sessions/{session_id}/export", dependencies=[Depends(require_token)])
    def download_verified_output(session_id: str) -> FileResponse:
        sess = _get_session(session_id)
        if sess.verified_output_path is None or not sess.verified_output_path.exists():
            raise HTTPException(
                status_code=409,
                detail={
                    "error_code": ErrorCode.VERIFICATION_FAILED.value,
                    "message": "No verified output available for export",
                },
            )
        ext = "pdf" if sess.source_format == "pdf" else sess.source_format
        mime = "application/pdf" if ext == "pdf" else f"image/{ext}"
        return FileResponse(
            sess.verified_output_path,
            media_type=mime,
            filename=f"redacted_verified.{ext}",
        )

    @app.get("/api/sessions/{session_id}/receipt", dependencies=[Depends(require_token)])
    def download_receipt(session_id: str) -> JSONResponse:
        sess = _get_session(session_id)
        if sess.receipt is None:
            raise HTTPException(
                status_code=409,
                detail={
                    "error_code": ErrorCode.VERIFICATION_FAILED.value,
                    "message": "No verified receipt available",
                },
            )
        return JSONResponse(content=sess.receipt)

    @app.delete("/api/sessions/{session_id}", dependencies=[Depends(require_token)])
    def close_session(session_id: str) -> dict[str, Any]:
        deleted = wb.delete_session(session_id)
        if not deleted:
            raise HTTPException(
                status_code=404,
                detail={"error_code": ErrorCode.NOT_FOUND.value, "message": "Session not found"},
            )
        return {"deleted": True}

    if static_dist_dir is not None and static_dist_dir.exists():
        app.mount("/", StaticFiles(directory=str(static_dist_dir), html=True), name="web-ui")

    return app
