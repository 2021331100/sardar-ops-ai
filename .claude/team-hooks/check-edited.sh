#!/usr/bin/env bash
# PostToolUse (Edit|Write|MultiEdit): check the file just edited, so a mistake is fixed in the same step.
#   backend/**/*.py   -> ruff on that file; for sardar/domain/** also the architecture test (stdlib only)
#   frontend/**/*.ts? -> TypeScript type check of the frontend
#   config/*.yaml     -> the YAML must still parse
# Exit 2 reports the error back to the editor that made the change; nothing is changed by this hook.
. "$(dirname "$0")/_input.sh"
f=$(hook_field tool_input.file_path)
[ -n "$f" ] || exit 0
root=$(git -C "$(dirname "$f")" rev-parse --show-toplevel 2>/dev/null) || exit 0
rel=${f#"$root"/}
bin="$root/backend/.venv/bin"; [ -d "$bin" ] || bin="$root/backend/.venv/Scripts"
fail() { echo "$1" >&2; exit 2; }
case "$rel" in
  backend/*.py)
    [ -x "$bin/ruff" ] || [ -x "$bin/ruff.exe" ] || exit 0
    out=$(cd "$root/backend" && "$bin/ruff" check "${rel#backend/}" 2>&1) || fail "ruff found problems in $rel:
$out"
    case "$rel" in backend/src/sardar/domain/*)
      out=$(cd "$root/backend" && "$bin/python" -m pytest -q tests/test_architecture.py 2>&1) \
        || fail "sardar/domain/** may import only the standard library (architecture test failed):
$(printf '%s' "$out" | tail -15)" ;;
    esac ;;
  frontend/src/*.ts|frontend/src/*.tsx)
    [ -d "$root/frontend/node_modules" ] || exit 0
    out=$(cd "$root/frontend" && npx --no-install tsc -b --noEmit 2>&1) || fail "TypeScript errors after editing $rel:
$(printf '%s' "$out" | head -20)" ;;
  config/*.yaml|config/*.yml)
    py="$bin/python"; [ -x "$py" ] || py=$(command -v python3 || command -v python)
    out=$("$py" -c 'import sys, yaml; yaml.safe_load(open(sys.argv[1]))' "$f" 2>&1) || fail "$rel is not valid YAML:
$out" ;;
esac
exit 0
