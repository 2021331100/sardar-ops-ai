# Contributing

Team rules for SARDAR OPS AI. Read [CONTRACTS.md](CONTRACTS.md) before writing code: type, port, event and route names come from there unchanged.

## Who owns what

| File | What it covers |
|---|---|
| [PLAN.md](PLAN.md) | Team plan, schedule, UI rules, demo script |
| [CONTRACTS.md](CONTRACTS.md) | Shared types, ports, events, errors, API routes, DB tables, file ownership (single source of truth) |
| [sagor.md](sagor.md) | Platform core, lifecycle, store, worker, R13, R17, app shell |
| [milon.md](milon.md) | SLO/SLI, burn, budget, impact and severity, telemetry ingest, R7, R8, SLO UI |
| [omi.md](omi.md) | Correlate, attribution, reasoning adapter, guardrails, learn, cause UI |
| [ebratul.md](ebratul.md) | Safety chain, ladder, execute and idempotency, Git saga, verify and closure, autonomy, design system |

## Rules

1. Edit files in your own area (CONTRACTS.md section 2). If someone else's file needs a change, tell its owner.
2. Work on your branch (`sagor/core`, `milon/observe`, `omi/agent`, `ebratul/remediate`) and merge through a pull request. Nothing is pushed straight to `main`.
3. Small commits with a message that says what changed and why. No tool-generated trailers in commit messages or PR descriptions.
4. Never hard-code a result by record ID or scenario letter. Judges regenerate the fixtures with another seed.
5. `sardar/domain/**` imports only the standard library (the architecture test checks it).
6. UI is built only from `frontend/src/ui` components. No gradients, emoji, glass effects or invented confidence numbers (PLAN.md section 5).
7. Every feature ships with backend, UI, a test and its acceptance case (`pset_final/tests/acceptance/cases-part1.json`, `cases-part2.json`).
8. `pset_final/` is the organizer pack and is read-only.
9. Secrets live in `.env`, which is never committed; the template is `.env.example`.

The hooks in `.claude/settings.json` and `.githooks/` (`make hooks`) enforce rules 2, 3, 5, 8 and 9.
