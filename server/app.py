"""Self-hosted multi-tenant FastAPI server enforcing RBAC, reviewer separation, and tenant isolation."""

from __future__ import annotations

import json
import os
import shutil
import uuid
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from core.detect import detect_sensitive_regions
from core.errors import ErrorCode, RedactionError
from core.ingest import inspect_document
from core.jobs import execute_redaction_job
from core.limits import DEFAULT_LIMITS, ResourceLimits
from core.plan import PlanRegion, RedactionPlan
from core.policy import default_policy
from server.auth import TeamPrincipal, verify_hs256_jwt
from server.store import TeamStore, TenantQuota


class ApproveRequest(BaseModel):
    regions: list[PlanRegion]
    render_dpi: int = Field(default=200, ge=72, le=300)


def create_team_app(
    *,
    storage_root: Path,
    jwt_secret: bytes,
    limits: ResourceLimits = DEFAULT_LIMITS,
) -> FastAPI:
    """Create optional self-hosted team server (never mounted by default local mode)."""
    storage_root.mkdir(parents=True, exist_ok=True)
    os.chmod(storage_root, 0o700)
    store = TeamStore(storage_root / "team_state.sqlite3")

    app = FastAPI(title="Secure Redaction Self-Hosted Team API", docs_url=None, redoc_url=None)
    app.state.store = store
    app.state.storage_root = storage_root

    @app.middleware("http")
    async def security_headers(request: Request, call_next: Any) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response

    def current_principal(authorization: str | None = Header(default=None)) -> TeamPrincipal:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(
                status_code=401,
                detail={"error_code": ErrorCode.UNAUTHORIZED.value, "message": "Missing Bearer JWT"},
            )
        token = authorization[len("Bearer ") :].strip()
        try:
            return verify_hs256_jwt(token, secret=jwt_secret)
        except RedactionError as exc:
            code = 403 if exc.code == ErrorCode.FORBIDDEN else 401
            raise HTTPException(status_code=code, detail=exc.to_dict()) from exc

    def _tenant_dir(tenant_id: str) -> Path:
        # Strict path traversal guard: only safe characters allowed in tenant_id
        if not tenant_id.replace("-", "").replace("_", "").isalnum():
            raise HTTPException(
                status_code=403,
                detail={"error_code": ErrorCode.FORBIDDEN.value, "message": "Invalid tenant_id"},
            )
        tdir = (storage_root / "tenants" / tenant_id).resolve()
        base = (storage_root / "tenants").resolve()
        if base not in tdir.parents:
            raise HTTPException(
                status_code=403,
                detail={"error_code": ErrorCode.FORBIDDEN.value, "message": "Path traversal blocked"},
            )
        tdir.mkdir(parents=True, exist_ok=True)
        return tdir

    @app.get("/team/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "mode": "self_hosted_team"}

    @app.post("/team/tenants/{tenant_id}/quota")
    def configure_tenant(
        tenant_id: str,
        max_jobs: int = 100,
        max_storage_bytes: int = 500 * 1024 * 1024,
        principal: TeamPrincipal = Depends(current_principal),
    ) -> dict[str, Any]:
        if principal.role != "admin" or principal.tenant_id != tenant_id:
            raise HTTPException(
                status_code=403,
                detail={
                    "error_code": ErrorCode.FORBIDDEN.value,
                    "message": "Admin role in same tenant required",
                },
            )
        store.ensure_tenant(tenant_id, TenantQuota(max_jobs=max_jobs, max_storage_bytes=max_storage_bytes))
        store.append_audit(
            tenant_id=tenant_id, actor_id=principal.subject, role=principal.role, action="configure_quota"
        )
        return {"tenant_id": tenant_id, "max_jobs": max_jobs, "max_storage_bytes": max_storage_bytes}

    @app.post("/team/jobs")
    async def upload_job(
        file: UploadFile = File(...),
        principal: TeamPrincipal = Depends(current_principal),
    ) -> dict[str, Any]:
        if principal.role not in ("uploader", "admin"):
            raise HTTPException(
                status_code=403,
                detail={
                    "error_code": ErrorCode.FORBIDDEN.value,
                    "message": "Uploader or admin role required",
                },
            )
        store.ensure_tenant(principal.tenant_id)

        job_id = f"job-{uuid.uuid4().hex[:16]}"
        jdir = _tenant_dir(principal.tenant_id) / job_id
        jdir.mkdir(parents=True, exist_ok=True)
        src_path = jdir / "source.bin"

        total = 0
        try:
            store.check_quota(principal.tenant_id, 0)
            with open(src_path, "wb") as out_f:
                while True:
                    chunk = await file.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > limits.max_file_bytes:
                        raise RedactionError(
                            ErrorCode.RESOURCE_LIMIT_EXCEEDED,
                            "Uploaded file exceeds max_file_bytes limit",
                        )
                    out_f.write(chunk)
            os.chmod(src_path, 0o400)
            store.check_quota(principal.tenant_id, total)
            rep = detect_sensitive_regions(src_path, policy=default_policy(), limits=limits)
            (jdir / "plan.json").write_text(rep.suggested_plan.model_dump_json(indent=2), encoding="utf-8")
            (jdir / "coverage.json").write_text(json.dumps(rep.coverage), encoding="utf-8")
            job = store.create_job(
                job_id=job_id,
                tenant_id=principal.tenant_id,
                uploader_id=principal.subject,
                source_sha256=rep.inspection.source_sha256,
                source_format=rep.inspection.source_format,
                size_bytes=rep.inspection.size_bytes,
                page_count=rep.inspection.page_count,
            )
            store.append_audit(
                tenant_id=principal.tenant_id,
                actor_id=principal.subject,
                role=principal.role,
                action="upload_job",
                job_id=job_id,
            )
            return {
                "job": job,
                "findings": rep.findings_payload,
                "plan": json.loads(rep.suggested_plan.model_dump_json()),
            }
        except RedactionError as exc:
            shutil.rmtree(jdir, ignore_errors=True)
            code = 429 if exc.code == ErrorCode.RESOURCE_LIMIT_EXCEEDED else 400
            raise HTTPException(status_code=code, detail=exc.to_dict()) from exc
        except Exception as exc:
            shutil.rmtree(jdir, ignore_errors=True)
            raise HTTPException(
                status_code=500,
                detail={"error_code": ErrorCode.WORKER_FAILED.value, "message": "Upload failed"},
            ) from exc

    @app.get("/team/jobs")
    def list_jobs(principal: TeamPrincipal = Depends(current_principal)) -> dict[str, Any]:
        return {"jobs": store.list_jobs(principal.tenant_id)}

    @app.get("/team/jobs/{job_id}")
    def get_job(job_id: str, principal: TeamPrincipal = Depends(current_principal)) -> dict[str, Any]:
        try:
            return {"job": store.get_job(principal.tenant_id, job_id)}
        except RedactionError as exc:
            raise HTTPException(status_code=404, detail=exc.to_dict()) from exc

    @app.post("/team/jobs/{job_id}/approve-and-redact")
    def approve_and_redact(
        job_id: str,
        body: ApproveRequest,
        principal: TeamPrincipal = Depends(current_principal),
    ) -> dict[str, Any]:
        if principal.role not in ("reviewer", "admin"):
            raise HTTPException(
                status_code=403,
                detail={
                    "error_code": ErrorCode.FORBIDDEN.value,
                    "message": "Reviewer or admin role required",
                },
            )
        try:
            job = store.get_job(principal.tenant_id, job_id)
        except RedactionError as exc:
            raise HTTPException(status_code=404, detail=exc.to_dict()) from exc

        if job["status"] != "pending_review":
            raise HTTPException(
                status_code=409,
                detail={
                    "error_code": ErrorCode.FORBIDDEN.value,
                    "message": f"Job cannot be re-approved in status '{job['status']}'",
                },
            )

        if job["uploader_id"] == principal.subject:
            raise HTTPException(
                status_code=403,
                detail={
                    "error_code": ErrorCode.FORBIDDEN.value,
                    "message": "Uploader cannot self-approve job",
                },
            )

        jdir = _tenant_dir(principal.tenant_id) / job_id
        src_path = jdir / "source.bin"
        ext = "pdf" if job["source_format"] == "pdf" else job["source_format"]
        out_path = jdir / f"verified_output.{ext}"
        rcpt_path = jdir / "receipt.json"
        cov_path = jdir / "coverage.json"
        coverage = json.loads(cov_path.read_text(encoding="utf-8")) if cov_path.exists() else None

        try:
            inspection = inspect_document(src_path, limits=limits)
            plan = RedactionPlan.create_for_document(inspection, body.regions, render_dpi=body.render_dpi)
            res = execute_redaction_job(
                src_path,
                plan,
                out_path,
                receipt_path=rcpt_path,
                coverage=coverage,
                limits=limits,
            )
            updated = store.mark_approved_and_verified(
                tenant_id=principal.tenant_id,
                job_id=job_id,
                reviewer_id=principal.subject,
                output_sha256=res.receipt["output_sha256"],
            )
            store.append_audit(
                tenant_id=principal.tenant_id,
                actor_id=principal.subject,
                role=principal.role,
                action="approve_and_redact",
                job_id=job_id,
                output_sha256=res.receipt["output_sha256"],
            )
            return {"job": updated, "receipt": res.receipt}
        except RedactionError as exc:
            code = 403 if exc.code == ErrorCode.FORBIDDEN else 400
            raise HTTPException(status_code=code, detail=exc.to_dict()) from exc

    @app.get("/team/jobs/{job_id}/export")
    def export_job(job_id: str, principal: TeamPrincipal = Depends(current_principal)) -> FileResponse:
        try:
            job = store.get_job(principal.tenant_id, job_id)
        except RedactionError as exc:
            raise HTTPException(status_code=404, detail=exc.to_dict()) from exc
        if job["status"] != "verified_released":
            raise HTTPException(
                status_code=409,
                detail={"error_code": ErrorCode.VERIFICATION_FAILED.value, "message": "Job not verified"},
            )
        jdir = _tenant_dir(principal.tenant_id) / job_id
        ext = "pdf" if job["source_format"] == "pdf" else job["source_format"]
        out_path = jdir / f"verified_output.{ext}"
        if not out_path.exists():
            raise HTTPException(
                status_code=404, detail={"error_code": ErrorCode.NOT_FOUND.value, "message": "Output missing"}
            )
        return FileResponse(out_path, filename=f"{job_id}.{ext}")

    @app.get("/team/audit")
    def get_audit(principal: TeamPrincipal = Depends(current_principal)) -> JSONResponse:
        if principal.role != "admin":
            raise HTTPException(
                status_code=403,
                detail={"error_code": ErrorCode.FORBIDDEN.value, "message": "Admin role required"},
            )
        return JSONResponse(
            content={
                "tenant_id": principal.tenant_id,
                "chain_valid": store.verify_audit_chain(),
                "events": store.list_audit(principal.tenant_id),
            }
        )

    return app
