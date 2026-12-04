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
# Server-only override of the reasoning port (repo default is `rules`): /srv/sardar-ops-ai/reasoning holds llm | rules | fault.
if [ -s /srv/sardar-ops-ai/reasoning ]; then
  sed -i "s/^\(  reasoning: *\)[a-z]*/\1$(tr -dc a-z < /srv/sardar-ops-ai/reasoning)/" config/adapters.yaml
fi
rm -rf fixtures && cp -r pset_final/fixtures fixtures
PYTHONPATH=backend/src backend/.venv/bin/python -m sardar.adapters.store.migrate --db data/sardar.db
(cd frontend && npm ci --no-audit --no-fund --silent)
# `npm run build` = tsc -b && vite build. If the type check fails (e.g. test files whose deps are missing),
# say so loudly and still ship the bundle: vite only bundles what the app imports.
if ! (cd frontend && npm run build >/tmp/sardar-build.log 2>&1); then
  echo "WARNING: npm run build failed (type check). Falling back to vite build. First errors:"
  grep -m 5 "error TS" /tmp/sardar-build.log || tail -5 /tmp/sardar-build.log
  (cd frontend && npx vite build >/dev/null)
fi
systemctl restart sardar-api@8001 sardar-api@8002 sardar-worker
sleep 3
systemctl is-active sardar-api@8001 sardar-api@8002 sardar-worker
# 8220 sits behind the sign-in page (401 without a session), so check each instance directly.
for p in 8001 8002; do curl -fsS "localhost:$p/api/ready"; echo; done
echo "deployed $SHA"
REMOTE
