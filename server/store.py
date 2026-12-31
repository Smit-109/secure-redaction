"""SQLite team metadata store with tenant isolation, quotas, hash-chained audit, and backup/restore."""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.errors import ErrorCode, RedactionError


@dataclass(frozen=True)
class TenantQuota:
    max_jobs: int = 100
    max_storage_bytes: int = 500 * 1024 * 1024


class TeamStore:
    """Tenant-scoped SQLite store. Stores job state and audit hashes, never raw document text."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS tenants (
                    tenant_id TEXT PRIMARY KEY,
                    max_jobs INTEGER NOT NULL,
                    max_storage_bytes INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id),
                    uploader_id TEXT NOT NULL,
                    reviewer_id TEXT,
                    status TEXT NOT NULL,
                    source_sha256 TEXT NOT NULL,
                    source_format TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    page_count INTEGER NOT NULL,
                    output_sha256 TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audit_log (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT NOT NULL UNIQUE,
                    tenant_id TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    action TEXT NOT NULL,
                    job_id TEXT,
                    output_sha256 TEXT,
                    prev_hash TEXT NOT NULL,
                    entry_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    def ensure_tenant(self, tenant_id: str, quota: TenantQuota | None = None) -> None:
        q = quota or TenantQuota()
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            if quota is None:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO tenants (tenant_id, max_jobs, max_storage_bytes, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (tenant_id, q.max_jobs, q.max_storage_bytes, now),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO tenants (tenant_id, max_jobs, max_storage_bytes, created_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(tenant_id) DO UPDATE SET
                        max_jobs=excluded.max_jobs,
                        max_storage_bytes=excluded.max_storage_bytes
                    """,
                    (tenant_id, q.max_jobs, q.max_storage_bytes, now),
                )

    def check_quota(self, tenant_id: str, incoming_bytes: int) -> None:
        with self._connect() as conn:
            t = conn.execute(
                "SELECT max_jobs, max_storage_bytes FROM tenants WHERE tenant_id = ?",
                (tenant_id,),
            ).fetchone()
            if t is None:
                raise RedactionError(ErrorCode.FORBIDDEN, "Unknown tenant")
            agg = conn.execute(
                "SELECT COUNT(*) AS cnt, COALESCE(SUM(size_bytes), 0) AS total_bytes "
                "FROM jobs WHERE tenant_id = ?",
                (tenant_id,),
            ).fetchone()
            if int(agg["cnt"]) >= int(t["max_jobs"]):
                raise RedactionError(
                    ErrorCode.RESOURCE_LIMIT_EXCEEDED,
                    "Tenant job quota exceeded",
                )
            if int(agg["total_bytes"]) + incoming_bytes > int(t["max_storage_bytes"]):
                raise RedactionError(
                    ErrorCode.RESOURCE_LIMIT_EXCEEDED,
                    "Tenant storage quota exceeded",
                )

    def create_job(
        self,
        *,
        job_id: str,
        tenant_id: str,
        uploader_id: str,
        source_sha256: str,
        source_format: str,
        size_bytes: int,
        page_count: int,
    ) -> dict[str, Any]:
        """Atomically verify tenant quota and insert job using BEGIN IMMEDIATE."""
        now = datetime.now(UTC).isoformat()
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("BEGIN IMMEDIATE;")
            t = conn.execute(
                "SELECT max_jobs, max_storage_bytes FROM tenants WHERE tenant_id = ?",
                (tenant_id,),
            ).fetchone()
            if t is None:
                raise RedactionError(ErrorCode.FORBIDDEN, "Unknown tenant")
            agg = conn.execute(
                "SELECT COUNT(*) AS cnt, COALESCE(SUM(size_bytes), 0) AS total_bytes "
                "FROM jobs WHERE tenant_id = ?",
                (tenant_id,),
            ).fetchone()
            if int(agg["cnt"]) >= int(t["max_jobs"]):
                raise RedactionError(ErrorCode.RESOURCE_LIMIT_EXCEEDED, "Tenant job quota exceeded")
            if int(agg["total_bytes"]) + size_bytes > int(t["max_storage_bytes"]):
                raise RedactionError(ErrorCode.RESOURCE_LIMIT_EXCEEDED, "Tenant storage quota exceeded")
            conn.execute(
                """
                INSERT INTO jobs (
                    job_id, tenant_id, uploader_id, reviewer_id, status,
                    source_sha256, source_format, size_bytes, page_count,
                    output_sha256, created_at, updated_at
                ) VALUES (?, ?, ?, NULL, 'pending_review', ?, ?, ?, ?, NULL, ?, ?)
                """,
                (
                    job_id,
                    tenant_id,
                    uploader_id,
                    source_sha256,
                    source_format,
                    size_bytes,
                    page_count,
                    now,
                    now,
                ),
            )
            conn.execute("COMMIT;")
        except Exception:
            conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()
        return self.get_job(tenant_id, job_id)

    def get_job(self, tenant_id: str, job_id: str) -> dict[str, Any]:
        """Strictly tenant-scoped lookup. Never leaks cross-tenant objects."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE job_id = ? AND tenant_id = ?",
                (job_id, tenant_id),
            ).fetchone()
        if row is None:
            raise RedactionError(ErrorCode.NOT_FOUND, "Job not found in tenant scope")
        return dict(row)

    def list_jobs(self, tenant_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs WHERE tenant_id = ? ORDER BY created_at DESC",
                (tenant_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def mark_approved_and_verified(
        self,
        *,
        tenant_id: str,
        job_id: str,
        reviewer_id: str,
        output_sha256: str,
    ) -> dict[str, Any]:
        now = datetime.now(UTC).isoformat()
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("BEGIN IMMEDIATE;")
            row = conn.execute(
                "SELECT * FROM jobs WHERE job_id = ? AND tenant_id = ?",
                (job_id, tenant_id),
            ).fetchone()
            if row is None:
                raise RedactionError(ErrorCode.NOT_FOUND, "Job not found in tenant scope")
            if row["status"] != "pending_review":
                raise RedactionError(
                    ErrorCode.FORBIDDEN,
                    f"Job cannot be re-approved in status '{row['status']}'",
                )
            if row["uploader_id"] == reviewer_id:
                raise RedactionError(
                    ErrorCode.FORBIDDEN,
                    "Reviewer separation policy: uploader cannot self-approve job",
                )
            conn.execute(
                """
                UPDATE jobs
                SET reviewer_id = ?, status = 'verified_released', output_sha256 = ?, updated_at = ?
                WHERE job_id = ? AND tenant_id = ?
                """,
                (reviewer_id, output_sha256, now, job_id, tenant_id),
            )
            conn.execute("COMMIT;")
        except Exception:
            conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()
        return self.get_job(tenant_id, job_id)

    def append_audit(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        role: str,
        action: str,
        job_id: str | None = None,
        output_sha256: str | None = None,
    ) -> dict[str, Any]:
        """Append tamper-evident hash-chained audit record serialized via BEGIN IMMEDIATE."""
        event_id = f"evt-{uuid.uuid4().hex[:16]}"
        now = datetime.now(UTC).isoformat()
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("BEGIN IMMEDIATE;")
            prev = conn.execute("SELECT entry_hash FROM audit_log ORDER BY seq DESC LIMIT 1").fetchone()
            prev_hash = str(prev["entry_hash"]) if prev is not None else "0" * 64
            payload = {
                "event_id": event_id,
                "tenant_id": tenant_id,
                "actor_id": actor_id,
                "role": role,
                "action": action,
                "job_id": job_id,
                "output_sha256": output_sha256,
                "prev_hash": prev_hash,
                "created_at": now,
            }
            digest = hashlib.sha256(
                json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest()
            conn.execute(
                """
                INSERT INTO audit_log (
                    event_id, tenant_id, actor_id, role, action, job_id,
                    output_sha256, prev_hash, entry_hash, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    tenant_id,
                    actor_id,
                    role,
                    action,
                    job_id,
                    output_sha256,
                    prev_hash,
                    digest,
                    now,
                ),
            )
            conn.execute("COMMIT;")
        except Exception:
            conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()
        return {**payload, "entry_hash": digest}
        return {**payload, "entry_hash": digest}

    def list_audit(self, tenant_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM audit_log WHERE tenant_id = ? ORDER BY seq ASC",
                (tenant_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def verify_audit_chain(self) -> bool:
        """Verify global tamper-evident hash chain across all audit records."""
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM audit_log ORDER BY seq ASC").fetchall()
        expected_prev = "0" * 64
        for row in rows:
            if row["prev_hash"] != expected_prev:
                return False
            payload = {
                "event_id": row["event_id"],
                "tenant_id": row["tenant_id"],
                "actor_id": row["actor_id"],
                "role": row["role"],
                "action": row["action"],
                "job_id": row["job_id"],
                "output_sha256": row["output_sha256"],
                "prev_hash": row["prev_hash"],
                "created_at": row["created_at"],
            }
            actual = hashlib.sha256(
                json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest()
            if row["entry_hash"] != actual:
                return False
            expected_prev = actual
        return True

    def backup_to(self, backup_db_path: Path) -> None:
        """Consistent SQLite online backup."""
        backup_db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as src, sqlite3.connect(str(backup_db_path)) as dst:
            src.backup(dst)

    def restore_from(self, backup_db_path: Path) -> None:
        """Restore SQLite database cleanly after integrity check."""
        with sqlite3.connect(str(backup_db_path)) as check_conn:
            res = check_conn.execute("PRAGMA integrity_check;").fetchone()
            if not res or res[0] != "ok":
                raise RedactionError(ErrorCode.MALFORMED_PDF, "Backup failed integrity_check")
        shutil.copy2(backup_db_path, self.db_path)
