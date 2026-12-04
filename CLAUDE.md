# CLAUDE.md — যেকোনো Claude session আগে এটা পড়বে

**ব্যবহারকারীর সাথে সবসময় বাংলায় কথা বলবে।** কোড, identifier আর technical term ইংরেজিতে থাকবে।

## প্রজেক্ট
SARDAR OPS AI: AI Builders Hackathon 2026-এর "CHA-BAGAN OPS AI" challenge (MU, Sylhet, 4–5 Dec 2026, ২৪ ঘণ্টা)।
Kolapata Pay (কাল্পনিক) service mesh-এর জন্য একটা bounded AI incident commander:
Collect → Observe → Correlate → Attribute → Decide → Remediate → Verify → Learn। Requirement R1–R17, scenario A–R।

## কোন ফাইল কী
| ফাইল | কী আছে |
|---|---|
| `PLAN.md` | পুরো টিম প্ল্যান, সময়সূচি, UI নিয়ম, demo script |
| `CONTRACTS.md` | **shared types, ports, events, errors, API routes, DB tables, ফাইল ownership — একমাত্র source of truth** |
| `sagor.md` | Platform core, lifecycle, store, worker, R13, R17, app shell UI |
| `milon.md` | SLO/SLI, burn, budget, impact/severity, telemetry ingest, R7, R8, sim telemetry, SLO UI |
| `omi.md` | Correlate, attribution, Claude agent, guardrails (input/output/budget), learn, cause UI |
| `ebratul.md` | Safety chain, ladder, execute/idempotency, Git saga, verify/closure, autonomy, **design system** |
| `pset_final/` | Organizer pack (statement PDF, fixtures, starter, stack, tests)। **Read-only**, এডিট করবে না |

## কাজ শুরুর নিয়ম (session-এর শুরুতে)
1. ব্যবহারকারীকে জিজ্ঞেস করো তিনি কে (Sagor / Milon / Omi / Ebratul), যদি না বলে থাকেন। তারপর তার `<নাম>.md` পুরো পড়ো।
2. `CONTRACTS.md` পুরো পড়ো। Type, port, event আর route-এর নাম হুবহু সেখান থেকে নাও।
3. শুধু সেই ব্যক্তির ownership-এর ফাইল এডিট করো (CONTRACTS.md §২)। অন্যের ফাইলে পরিবর্তন লাগলে কোড না বদলে ব্যবহারকারীকে বলো কাকে কী জানাতে হবে।
4. নিজের branch-এ কাজ (`sagor/core`, `milon/observe`, `omi/agent`, `ebratul/remediate`)। Commit ছোট ও অর্থবহ। **Commit message বা PR description-এ Claude-এর নাম, `Co-Authored-By` লাইন বা "Generated with Claude Code" জাতীয় কিছু দেবে না।** `main`-এ সরাসরি push নয়।
5. Record ID বা scenario letter-এর ওপর ভিত্তি করে কোনো ফলাফল **hard-code করবে না**। Judges অন্য seed দিয়ে fixture বানাবে।
6. `sardar/domain/**` শুধু standard library import করবে।
7. UI: শুধু `frontend/src/ui` component। Gradient, emoji, glassmorphism, "AI ✨" ব্যাজ বা বানানো confidence % নয় (PLAN.md §৫)।
8. প্রতিটা feature-এ লাগবে: backend + UI + test + acceptance case মেলানো (`pset_final/tests/acceptance/cases-part1.json`, `cases-part2.json`)।

## চালানো (Sagor skeleton বানানোর পর)
```bash
make setup      # venv + npm install + migrations + fixtures কপি
make api        # দুটো instance: 8001, 8002
make worker
make lb         # nginx :8080
make web        # vite :5173
make test       # ruff + pytest (architecture, unit, acceptance)
```
Secrets: `.env` (commit নিষেধ), টেমপ্লেট `.env.example` — `ANTHROPIC_API_KEY=...`।
