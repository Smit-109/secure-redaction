#!/usr/bin/env bash
# Run from a clean, current main checkout. Never tags or publishes.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
[[ $(git branch --show-current) == main && -z $(git status --porcelain) ]] || {
  echo "Start on a clean main branch." >&2; exit 1;
}
gh auth status >/dev/null
git fetch origin main --tags
[[ $(git rev-parse HEAD) == "$(git rev-parse origin/main)" ]] || {
  echo "Synchronize main first." >&2; exit 1;
}
tag=$(python3.11 scripts/version.py --prepare "${1:-auto}")
python3.11 scripts/version.py --tag "$tag"
git diff --stat
git diff -- CHANGELOG.md
read -r -p "Certify the DCO, sign off, push release/$tag and open its PR? Type yes: " answer
[[ $answer == yes ]] || { echo "Local changes retained for review."; exit 0; }
git switch -c "release/$tag"
git add core/_version.py apps/web/package.json apps/web/package-lock.json CHANGELOG.md
git commit -s -m "chore(release): prepare $tag"
git push -u origin "release/$tag"
gh pr create --base main --head "release/$tag" --title "chore(release): prepare $tag" \
  --body "Review the changelog and version diff. Require all checks and maintainer approval before tagging. See docs/MAINTAINER.md."
