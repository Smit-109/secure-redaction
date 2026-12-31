"""ASGI entrypoint for optional self-hosted team deployment."""

from __future__ import annotations

import os
from pathlib import Path

from server.app import create_team_app


def _load_secret() -> bytes:
    secret_file = os.environ.get("SREDACT_JWT_SECRET_FILE")
    if secret_file and Path(secret_file).exists():
        return Path(secret_file).read_bytes().strip()
    env_secret = os.environ.get("SREDACT_JWT_SECRET")
    if env_secret:
        return env_secret.encode("utf-8")
    raise RuntimeError("Team mode requires SREDACT_JWT_SECRET_FILE or SREDACT_JWT_SECRET to be configured")


app = create_team_app(
    storage_root=Path(os.environ.get("SREDACT_STORAGE_ROOT", "./team_data")),
    jwt_secret=_load_secret(),
)
