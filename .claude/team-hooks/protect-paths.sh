#!/usr/bin/env bash
# PreToolUse (Edit|Write|MultiEdit|NotebookEdit): the organizer pack is read-only and secrets stay out of edits.
# CONTRIBUTING.md: "pset_final/ is read-only"; ".env is never committed or written by an agent".
. "$(dirname "$0")/_input.sh"
f=$(hook_field tool_input.file_path)
[ -z "$f" ] && f=$(hook_field tool_input.notebook_path)
case "$f" in
  */pset_final/*|pset_final/*)
    echo "Blocked: pset_final/ is the organizer pack and is read-only (CONTRIBUTING.md). Change our own code instead." >&2; exit 2 ;;
  */.env|.env|*/.env.*|.env.*)
    case "$f" in *.env.example) exit 0 ;; esac
    echo "Blocked: .env holds secrets. Edit .env.example for the template; the real key is set by hand." >&2; exit 2 ;;
esac
exit 0
