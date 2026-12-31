"""Integration tests for local loopback API security, auth, Origin/Host checks, and lifecycle (A23, R10)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core.api.local_app import LocalWorkbenchState, create_local_app
from fixtures.synthetic.generator import SyntheticCorpus


@pytest.mark.integration
def test_api_auth_origin_host_and_full_workbench_flow(corpus: SyntheticCorpus) -> None:
    state = LocalWorkbenchState(session_token="test-secret-token-12345", allow_test_host=True)
    app = create_local_app(state)
    client = TestClient(app)

    try:
        # 1. Missing or bad bearer token -> 401
        r_noauth = client.post(
            "/api/sessions",
            files={"file": ("doc.pdf", corpus.basic_pdf.read_bytes(), "application/pdf")},
        )
        assert r_noauth.status_code == 401

        r_badauth = client.post(
            "/api/sessions",
            headers={"Authorization": "Bearer wrong-token"},
            files={"file": ("doc.pdf", corpus.basic_pdf.read_bytes(), "application/pdf")},
        )
        assert r_badauth.status_code == 401

        # 2. Cross-origin request -> 403
        r_evil_origin = client.post(
            "/api/sessions",
            headers={
                "Authorization": "Bearer test-secret-token-12345",
                "Origin": "https://evil.example",
            },
            files={"file": ("doc.pdf", corpus.basic_pdf.read_bytes(), "application/pdf")},
        )
        assert r_evil_origin.status_code == 403

        # 3. Invalid Host header -> 403
        r_evil_host = client.get(
            "/api/health",
            headers={"Host": "evil.example:8080"},
        )
        assert r_evil_host.status_code == 403

        # 4. Security headers present & IPv6 loopback Host accepted
        r_health = client.get("/api/health")
        assert r_health.status_code == 200
        assert r_health.headers["X-Frame-Options"] == "DENY"
        assert r_health.headers["X-Content-Type-Options"] == "nosniff"
        assert "Content-Security-Policy" in r_health.headers
        assert client.get("/api/health", headers={"Host": "[::1]:8765"}).status_code == 200

        auth_headers = {
            "Authorization": "Bearer test-secret-token-12345",
            "Origin": "http://127.0.0.1:8765",
        }

        # 5. Open -> preview -> detect -> review/accept -> redact -> export -> cleanup
        r_open = client.post(
            "/api/sessions",
            headers=auth_headers,
            files={"file": ("basic.pdf", corpus.basic_pdf.read_bytes(), "application/pdf")},
        )
        assert r_open.status_code == 200, r_open.text
        sid = r_open.json()["session_id"]

        # Export before redact+verify must fail closed (409)
        r_early = client.get(f"/api/sessions/{sid}/export", headers=auth_headers)
        assert r_early.status_code == 409

        r_prev = client.get(f"/api/sessions/{sid}/pages/0/preview", headers=auth_headers)
        assert r_prev.status_code == 200
        assert r_prev.headers["content-type"] == "image/png"

        r_det = client.post(f"/api/sessions/{sid}/detect", headers=auth_headers)
        assert r_det.status_code == 200
        regions = r_det.json()["plan"]["regions"]
        assert len(regions) >= 2
        for reg in regions:
            reg["status"] = "accepted"

        r_red = client.post(
            f"/api/sessions/{sid}/redact",
            headers=auth_headers,
            json={"regions": regions, "render_dpi": 150, "pad_px": 1},
        )
        assert r_red.status_code == 200, r_red.text
        assert r_red.json()["passed"] is True

        r_out_prev = client.get(f"/api/sessions/{sid}/output/pages/0/preview", headers=auth_headers)
        assert r_out_prev.status_code == 200

        r_exp = client.get(f"/api/sessions/{sid}/export", headers=auth_headers)
        assert r_exp.status_code == 200
        assert r_exp.content.startswith(b"%PDF-")

        r_rcpt = client.get(f"/api/sessions/{sid}/receipt", headers=auth_headers)
        assert r_rcpt.status_code == 200
        assert r_rcpt.json()["passed"] is True

        # 6. Cleanup removes session directory from disk
        sess_dir = Path(state.root_tmpdir) / sid
        assert sess_dir.exists()
        r_del = client.delete(f"/api/sessions/{sid}", headers=auth_headers)
        assert r_del.status_code == 200
        assert not sess_dir.exists()
    finally:
        state.cleanup_all()
