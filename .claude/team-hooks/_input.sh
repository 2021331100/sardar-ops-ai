# Shared by the hook scripts: reads the hook's JSON from stdin and prints one field.
# Usage: field=$(hook_field tool_input.file_path)   (python, so it also works on Windows Git Bash without jq)
HOOK_JSON=$(cat)
hook_field() {
  PY=$(command -v python3 || command -v python)
  printf '%s' "$HOOK_JSON" | "$PY" -c '
import json, sys
v = json.load(sys.stdin)
for k in sys.argv[1].split("."):
    v = v.get(k) if isinstance(v, dict) else None
print(v or "")' "$1"
}
