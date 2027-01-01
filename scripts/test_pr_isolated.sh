#!/usr/bin/env bash
set -euo pipefail

# Safely test an untrusted GitHub PR inside a disposable, network-isolated container.
# Usage: ./scripts/test_pr_isolated.sh <repo_url> <pr_number>

if [ "$#" -ne 2 ]; then
  echo "Usage: $0 <repo_url> <pr_number>" >&2
  exit 2
fi

REPO_URL="$1"
PR_NUM="$2"

if ! [[ "${PR_NUM}" =~ ^[0-9]+$ ]]; then
  echo "PR number must be numeric" >&2
  exit 2
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "Docker is required to isolate untrusted PR execution safely." >&2
  exit 1
fi

TMP_DIR="$(mktemp -d -t sredact_pr_XXXXXX)"
chmod 700 "${TMP_DIR}"
cleanup() {
  rm -rf "${TMP_DIR}"
}
trap cleanup EXIT

git clone --depth 1 "${REPO_URL}" "${TMP_DIR}/repo"
cd "${TMP_DIR}/repo"
git fetch origin "pull/${PR_NUM}/head:pr-${PR_NUM}" --no-tags
git checkout "pr-${PR_NUM}"

echo "=== Diff summary against main ==="
git diff --stat main..."pr-${PR_NUM}" || true

docker build -t "sredact-pr-${PR_NUM}" -f - "${TMP_DIR}/repo" <<'EOF'
FROM python:3.11-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends poppler-utils \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home --shell /bin/bash tester
WORKDIR /src
COPY . /src
RUN pip install --no-cache-dir -e ".[ocr,dev]"
USER tester
EOF

docker run --rm \
  --network=none \
  --cap-drop=ALL \
  --security-opt=no-new-privileges:true \
  --memory=2g \
  --cpus=2 \
  --read-only \
  --tmpfs /tmp:rw,noexec,nosuid,size=512m \
  "sredact-pr-${PR_NUM}" \
  bash -c "ruff check core cli fixtures tests benchmarks server scripts && pytest -m 'unit or integration or adversarial'"

docker rmi -f "sredact-pr-${PR_NUM}" >/dev/null 2>&1 || true
echo "Isolated PR #${PR_NUM} checks completed cleanly."
