#!/usr/bin/env bash
# Owner: Milon. Deploys the committed origin/main to the team VPS.
# Run from the repo root (Git Bash / Linux / macOS), with SSH key access to the VPS:
#   bash deploy/vps/deploy.sh            # deploys origin/main
#   REF=origin/milon/observe bash deploy/vps/deploy.sh
#
# The VPS hosts many other production apps. This script touches ONLY:
#   /srv/sardar-ops-ai/**, sardar-api@8001/8002, sardar-worker.
# It never edits other nginx sites, never installs system packages and never deletes data/ or .env.
set -euo pipefail

HOST="${HOST:-root@82.112.237.249}"
REF="${REF:-origin/main}"
APP=/srv/sardar-ops-ai/app

git fetch -q origin
SHA="$(git rev-parse --short "$REF")"
TMP="$(mktemp -d)"
git archive --format=tar.gz -o "$TMP/sardar.tgz" "$REF"
scp -q "$TMP/sardar.tgz" "$HOST:/tmp/sardar.tgz"
rm -rf "$TMP"

ssh "$HOST" "SHA=$SHA APP=$APP bash -s" <<'REMOTE'
set -euo pipefail
mkdir -p "$APP" && cd "$APP"
tar xzf /tmp/sardar.tgz && rm /tmp/sardar.tgz
echo "$SHA" > DEPLOYED_COMMIT
[ -d pset_final ] || git clone -q --depth 1 https://github.com/LotifurShabbir/pset_final.git pset_final
[ -f .env ] || cp .env.example .env
mkdir -p data
[ -x backend/.venv/bin/python ] || python3 -m venv backend/.venv
backend/.venv/bin/pip install -q --upgrade pip
backend/.venv/bin/pip install -q -e backend
rm -rf fixtures && cp -r pset_final/fixtures fixtures
PYTHONPATH=backend/src backend/.venv/bin/python -m sardar.adapters.store.migrate --db data/sardar.db
(cd frontend && npm ci --no-audit --no-fund --silent && npm run build >/dev/null)
systemctl restart sardar-api@8001 sardar-api@8002 sardar-worker
sleep 3
systemctl is-active sardar-api@8001 sardar-api@8002 sardar-worker
# 8220 sits behind the sign-in page (401 without a session), so check each instance directly.
for p in 8001 8002; do curl -fsS "localhost:$p/api/ready"; echo; done
echo "deployed $SHA"
REMOTE
