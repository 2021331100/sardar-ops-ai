#!/usr/bin/env bash
# PreToolUse (Bash, git commit / gh pr create): team rule from CONTRIBUTING.md - commit messages and PR descriptions
# carry no AI attribution, and nothing is pushed straight to main.
. "$(dirname "$0")/_input.sh"
cmd=$(hook_field tool_input.command)
# Only a commit or a PR text is checked; writing a file that mentions the pattern is fine.
if printf '%s' "$cmd" | grep -Eq 'git( -C [^ ]+)? commit|gh pr (create|edit)' \
  && printf '%s' "$cmd" | grep -Eiq 'Co-Authored-By:|Generated with \[?Claude|noreply@anthropic\.com'; then
  echo "Blocked: commit messages and PR descriptions must not carry AI attribution lines (CONTRIBUTING.md rule 3). Remove the trailer and retry." >&2
  exit 2
fi
# Look only at the arguments of each `git push` (up to ; & | or a newline), not at other text in the command.
if printf '%s' "$cmd" | grep -Eo 'git push[^;&|]*' | grep -Eq ' (origin )?([^ ]*:)?main( |$)'; then
  echo "Blocked: no direct push to main (CONTRIBUTING.md rule 2). Push your branch and open a pull request." >&2
  exit 2
fi
exit 0
