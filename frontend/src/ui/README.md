# `src/ui` — SARDAR OPS AI design system

মালিক: **Ebratul**। এই ফোল্ডার শুধু Ebratul এডিট করবে। নতুন component বা variant লাগলে Ebratul-কে বলো, নিজের feature-এ আলাদা style বানাবে না।

লক্ষ্য (PLAN.md §৫): রাত ২টায় on-call engineer যে tool ব্যবহার করবে — শান্ত, ঘন, পেশাদার। AI-generated চেহারা নয়।

## ব্যবহার

```tsx
import { Panel, Table, SeverityBadge, StatusBadge, Timestamp, Button } from "../../ui"; // অথবা alias থাকলে "@/ui"
```

সব কিছু `index.ts` থেকে import করো, ভেতরের ফাইল থেকে নয়। Dev mode-এ `/__ui` route-এ সব component-এর live preview আছে (`preview/UiPreview.tsx`)।

### Components

| Component | কখন |
|---|---|
| `Button` | `variant`: primary · secondary · danger · ghost; `size`: sm · md; `icon` (lucide); `loading`; `disabledReason` (বাটন বন্ধ + hover/focus-এ কারণ) |
| `IconButton` | শুধু icon; `label` বাধ্যতামূলক (aria-label + tooltip) |
| `Badge` | `tone`: neutral · accent · sev1 · sev2 · sev3 · ok · info; `variant`: soft (tinted + edge) · solid · outline · dot (tinted + dot, status-এর জন্য) |
| `SeverityBadge` | `SEV-1` · `SEV-2` · `SEV-3` · `UNATTRIBUTED` (অচেনা মান হুবহু দেখায়, বদলায় না) |
| `StatusBadge` | §9-এর ১০টা status, sentence case লেবেল, hover-এ আসল enum |
| `SafetyBadge` | `idempotencyClass` + `reversible` (✓/✗) + `note` (reversibility_note) |
| `AutonomyBadge`, `ApprovalBadge` | L0–L3; not_required · pending · approved · rejected · timed_out |
| `Table` | `columns` (`numeric` → ডানে + tabular-nums, `sortValue` → sortable, `mono`), `rowKey`, `onRowClick`, `empty`, `maxHeight` (sticky header), `renderExpanded` (row-এর নিচে detail, যেমন guard chain), `selectedKey` |
| `Panel` | `title`, `description`, `actions`, `flush` (ভেতরে Table হলে), `tone` (ওপরে ৩px রঙের দাগ, শুধু অর্থ থাকলে: refusal/firing হলে sev1, recovered হলে ok, মানুষের কাজ লাগলে accent) |
| `KeyValue` | `items: {label, value, mono?, hint?}[]`; খালি মান `—` |
| `Stat` | সংখ্যা (২২px পর্যন্ত): `label`, `value`, `unit`, `delta` + `deltaTone`, `tone` (অবস্থাটাই মূল কথা হলে সংখ্যার রঙ: breach হলে sev1, target-এর ভেতরে হলে ok), `hint`। বড় KPI card নয় |
| `Tabs` | `tabs: {id, label, count?, content}[]`; `syncHash` দিলে `#plan` URL-এ থাকে (পাতায় একটাই top-level tab set-এ দাও) |
| `Banner` | `tone`: info · warning · danger · degraded (read-only mode, AI down) |
| `Timeline` | history: `{id, ts, actor, role, type, note, before, after, tone}`; `now` = sim clock |
| `EvidenceLink` | `kind` (metric · log · span · change · query) + mono `id`; `onOpen` দিলে clickable (সাধারণত `Drawer` খোলে) |
| `DiffValue` | `200 → 20`; পুরনো মান ধূসর, strike-through নয় |
| `Timestamp` | পর্দায় BST `03 Dec 02:01:00 BST`, hover-এ UTC + "22 min ago"। **`now`-এ sim clock (`ScenarioRun.sim_now`) দাও**, browser-এর ঘড়ি নয় |
| `Mono` | ID, commit, field path, query |
| `Tooltip` | portal-এ render হয়, scroll করা table-এ কাটা পড়ে না। `side`: top (default) · bottom · right · left। right/left trigger-এর পাশে, vertically centered (icon-only navigation-এর জন্য)। যে দিকেই হোক, জায়গা না থাকলে উল্টো দিকে যায় |
| `Dialog`, `ConfirmDialog`, `Drawer` | Esc, focus trap, focus ফেরত। `ConfirmDialog`-এ কারণ লেখা বাধ্যতামূলক (default), `onConfirm(reason)` |
| `Field`, `Input`, `Textarea`, `Select` | `Field` label/hint/error দেয় আর control-কে id ও aria যুক্ত করে |
| `Checkbox` | native checkbox আর তার label (accent রঙে): `label`, `onChange(checked)`, `hint`, `mono` (rule id-র জন্য)। নিজে `<input type="checkbox">` লিখবে না |
| `Empty` | এক লাইনে কী হয়নি (`title`) + পরের কাজ (`hint`) |
| `Skeleton` | `variant`: text · rows (34px) |
| `BurnChart` | `{t, long, short}[]`, `threshold`, `longLabel`, `shortLabel`, `note` (যেমন long-window assumption) |
| `Sparkline` | `values` (null = gap), `threshold`, `label` বাধ্যতামূলক |

Helper: `formatBst`, `formatBstTime`, `formatUtc`, `formatRelative(value, now)`, `formatDuration`, `cx`।

### Tailwind class (শুধু token)

| ধরন | Class |
|---|---|
| রং | `bg`, `surface`, `surface-2`, `surface-3`, `border`, `border-strong`, `overlay`, `text`, `text-2`, `text-3`, `on-accent`, `accent`, `accent-hover`, `accent-soft`, `accent-border`, `sev1`, `sev1-hover`, প্রতিটা অর্থের রঙ তিন মাত্রায়: `sev1/sev2/sev3/ok/info` + `-soft` (tinted পটভূমি) + `-border` (tinted কিনারা) → যেমন `bg-surface`, `text-text-2`, `border-sev1-border` |
| Navigation rail | `nav-bg`, `nav-surface`, `nav-border`, `nav-text`, `nav-text-strong`, `nav-accent` (গাঢ় tea রঙের বাম rail, শুধু app shell-এর জন্য) |
| Font size | `text-sm` 13/18 · `text-base` 14/21 · `text-md` 16/24 (section title) · `text-lg` 22/30 (page title)। Projector-এ পড়ার জন্য এক ধাপ বড় |
| Font | `font-sans` (IBM Plex Sans) · `font-mono` (IBM Plex Mono) |
| Radius | `rounded-sm` 4px (input, badge, button) · `rounded-md` 6px (panel, dialog) · `rounded-full` |
| Shadow | শুধু hairline: `shadow-control` (button), `shadow-panel` (Panel), আর `shadow-dialog`। Glow বা blur নেই |
| Spacing | Tailwind-এর scale, `rem`-এ মাপা: root 14px, তাই ১ ধাপ = 3.5px (`p-1` = 3.5px, `p-4` = 14px)। Root font বদলালে লেখার সাথে spacing-ও একই অনুপাতে বদলায় |

Tailwind-এর default palette, `rounded-lg/xl/2xl`, `shadow-sm/md/lg`, `text-xs/xl/2xl…` **তৈরিই হয় না**। ব্যবহার করলে কিছু হবে না।

### নিষিদ্ধ (test ধরবে)

`__tests__/style-guard.test.ts` পুরো `frontend/src` স্ক্যান করে fail করবে যদি থাকে: gradient (`bg-gradient-*`, `from-*`, `via-*`), `backdrop-blur`, `drop-shadow`, বড় radius/shadow/font class, emoji, "AI-powered" লেখা, আর `src/ui`-এর বাইরে hex/rgb/hsl রং। বানানো confidence %, chat bubble, typing animation-ও নিষেধ (PLAN.md §৫)।

Copy: sentence case, নির্দিষ্ট — "Rollback held: farhana.akter@… changed this object 4 min ago (rule: human change within 30 min)"।

## App-এ যুক্ত করা (Sagor-এর skeleton-এ একবার)

1. **Dependencies** (`frontend/package.json`):
   - `react@18`, `react-dom@18`, `recharts`, `lucide-react`, `@fontsource/ibm-plex-sans`, `@fontsource/ibm-plex-mono`
   - Tailwind **v4**: `tailwindcss` + `@tailwindcss/vite` (vite.config-এ `tailwindcss()` plugin)
   - Test (dev): `vitest`, `jsdom`, `@testing-library/react`, `@testing-library/dom`; script `"test": "vitest run"`
2. **Entry CSS** (`src/index.css`), এই ক্রমেই:
   ```css
   @import "tailwindcss";
   @import "./ui/theme.css";
   @import "./ui/styles.css";
   ```
   `main.tsx`-এ `import "./index.css";`
3. **Tailwind v3 হলে** (v4 না নিলে): `tailwind.config.ts`-এ `presets: [uiPreset]` (`src/ui/tailwind-preset.ts`), আর `index.css`-এ `@tailwind base; @tailwind components; @tailwind utilities;` এর **আগে** `@import "./ui/styles.css";` (postcss-import লাগবে)। Class নাম দুই version-এ একই।
4. **Preview route**: `routes.tsx`-এ dev-only `/__ui` →
   ```tsx
   const UiPreview = lazy(() => import("../ui/preview/UiPreview"));
   ...(import.meta.env.DEV ? [{ path: "/__ui", element: <UiPreview /> }] : [])
   ```

## যাচাই

`npm test` চালালে `__tests__/`-এর test-গুলো চলবে: time format (BST/UTC/relative), component আচরণ (disabledReason, ConfirmDialog-এ কারণ বাধ্যতামূলক, Table sort, Tabs hash), আর style guard।
