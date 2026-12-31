"""Integration tests for M4 team mode: tenant isolation (A25), RBAC, separation, audit, backup."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fixtures.synthetic.generator import SyntheticCorpus
from server.app import create_team_app
from server.auth import issue_hs256_jwt
from server.store import TeamStore


@pytest.mark.integration
def test_tenant_isolation_rbac_reviewer_separation_quotas_and_audit(
    corpus: SyntheticCorpus, tmp_path: Path
) -> None:
    secret = b"synthetic-test-jwt-secret-key-32b"
    app = create_team_app(storage_root=tmp_path / "team_data", jwt_secret=secret)
    client = TestClient(app)

    tok_a_up = issue_hs256_jwt(subject="alice", tenant_id="tenant-a", role="uploader", secret=secret)
    tok_a_rev = issue_hs256_jwt(subject="bob", tenant_id="tenant-a", role="reviewer", secret=secret)
    tok_a_admin = issue_hs256_jwt(subject="carol", tenant_id="tenant-a", role="admin", secret=secret)
    tok_b_admin = issue_hs256_jwt(subject="mallory", tenant_id="tenant-b", role="admin", secret=secret)

    # 1. Quota enforcement in tenant-a
    r_q = client.post(
        "/team/tenants/tenant-a/quota?max_jobs=1&max_storage_bytes=1000000",
        headers={"Authorization": f"Bearer {tok_a_admin}"},
    )
    assert r_q.status_code == 200

    # 2. Upload job in tenant-a
    r_up = client.post(
        "/team/jobs",
        headers={"Authorization": f"Bearer {tok_a_up}"},
        files={"file": ("doc.pdf", corpus.basic_pdf.read_bytes(), "application/pdf")},
    )
    assert r_up.status_code == 200, r_up.text
    job_id = r_up.json()["job"]["job_id"]
    regions = r_up.json()["plan"]["regions"]
    for reg in regions:
        reg["status"] = "accepted"

    # Second upload hits max_jobs=1 quota
    r_q_hit = client.post(
        "/team/jobs",
        headers={"Authorization": f"Bearer {tok_a_up}"},
        files={"file": ("doc2.pdf", corpus.basic_pdf.read_bytes(), "application/pdf")},
    )
    assert r_q_hit.status_code == 429

    # 3. A25: Cross-tenant access (tenant-b admin tries to read/approve/export tenant-a job) -> 404
    assert (
        client.get(f"/team/jobs/{job_id}", headers={"Authorization": f"Bearer {tok_b_admin}"}).status_code
        == 404
    )
    assert (
        client.post(
            f"/team/jobs/{job_id}/approve-and-redact",
            headers={"Authorization": f"Bearer {tok_b_admin}"},
            json={"regions": regions, "render_dpi": 150},
        ).status_code
        == 404
    )

    # 4. Uploader cannot approve own job (RBAC + reviewer separation)
    tok_a_up_admin = issue_hs256_jwt(subject="alice", tenant_id="tenant-a", role="admin", secret=secret)
    r_self = client.post(
        f"/team/jobs/{job_id}/approve-and-redact",
        headers={"Authorization": f"Bearer {tok_a_up_admin}"},
        json={"regions": regions, "render_dpi": 150},
    )
    assert r_self.status_code == 403

    # 5. Distinct reviewer bob approves and redacts
    r_rev = client.post(
        f"/team/jobs/{job_id}/approve-and-redact",
        headers={"Authorization": f"Bearer {tok_a_rev}"},
        json={"regions": regions, "render_dpi": 150},
    )
    assert r_rev.status_code == 200, r_rev.text
    assert r_rev.json()["job"]["status"] == "verified_released"

    # 6. Export succeeds for tenant-a, blocked for tenant-b, and re-approval blocked (409)
    assert r_rev.headers["X-Content-Type-Options"] == "nosniff"
    assert r_rev.headers["X-Frame-Options"] == "DENY"
    assert (
        client.post(
            f"/team/jobs/{job_id}/approve-and-redact",
            headers={"Authorization": f"Bearer {tok_a_rev}"},
            json={"regions": regions, "render_dpi": 150},
        ).status_code
        == 409
    )
    assert (
        client.get(
            f"/team/jobs/{job_id}/export", headers={"Authorization": f"Bearer {tok_a_rev}"}
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"/team/jobs/{job_id}/export", headers={"Authorization": f"Bearer {tok_b_admin}"}
        ).status_code
        == 404
    )

    # 7. Audit hash chain valid and tenant-scoped
    r_aud = client.get("/team/audit", headers={"Authorization": f"Bearer {tok_a_admin}"})
    assert r_aud.status_code == 200
    assert r_aud.json()["chain_valid"] is True
    assert len(r_aud.json()["events"]) >= 3

    # 8. Backup and restore integrity
    store: TeamStore = app.state.store
    backup_file = tmp_path / "backup.sqlite3"
    store.backup_to(backup_file)
    store.restore_from(backup_file)
    assert store.verify_audit_chain() is True
