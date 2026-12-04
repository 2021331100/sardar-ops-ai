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
| `Button` | `variant`: primary (solid সবুজ, page-এর মূল কাজ) · secondary (tonal: হালকা সবুজ fill + সবুজ edge, বাকি সব কাজ) · danger (solid লাল) · ghost (ধূসর fill, তালিকায় বারবার আসা কাজ যেমন Mark read; hover-এ সবুজ); `size`: sm 36px · md 44px (default) · lg 48px (page-এর একটা মূল কাজ); `icon` (lucide); `loading`; `disabledReason` (বাটন বন্ধ + hover/focus-এ কারণ); `hint` (hover/focus-এ বাটনটা কী করবে — label যথেষ্ট না হলে দাও)। প্রতিটা button-এর বিশ্রামেও fill আর edge থাকে; hover-এ fill গাঢ় হয়, ১px ওপরে ওঠে আর shadow পায়, চাপলে নামে আর আরো গাঢ় হয়। বন্ধ button ধূসর হয়ে যায় (ফিকে রঙিন নয়) |
| `IconButton` | শুধু icon; `label` বাধ্যতামূলক (aria-label + tooltip) |
| `Badge` | `tone`: neutral · accent · sev1 · sev2 · sev3 · ok · info; `variant`: soft (tinted + edge) · solid · outline · dot (tinted + dot, status-এর জন্য); `color` (section family): কোনো state নয়, একটা জিনিসের *ধরন* বোঝালে |
| `Keyword`, `ActionKindBadge`, `GuardBadge` | mono keyword chip, রং দিয়ে ধরন বোঝায়: action kind (retry/refresh sky · circuit_break/fall_back teal · roll_back/open_revert_pr indigo · quarantine/load_shed ochre · escalate/ask_operator plum), guard (মানুষ-সংক্রান্ত plum · GitOps controller sky · idempotency teal · blast_radius ochre · autonomy/budget indigo)। অচেনা শব্দ slate। Verdict-এর রং (allow/হেল্ড/refuse) আলাদা, meaning tone-এ থাকে |
| `SeverityBadge` | `SEV-1` · `SEV-2` · `SEV-3` · `UNATTRIBUTED` (অচেনা মান হুবহু দেখায়, বদলায় না) |
| `StatusBadge` | §9-এর ১০টা status, sentence case লেবেল, hover-এ আসল enum |
| `SafetyBadge` | `idempotencyClass` + `reversible` (✓/✗) + `note` (reversibility_note) |
| `AutonomyBadge`, `ApprovalBadge` | L0 slate · L1 sky · L2 ochre · L3 tea green, প্রতিটা level আলাদা রঙে; not_required · pending · approved · rejected · timed_out |
| `Table` | `columns` (`numeric` → ডানে + tabular-nums, `sortValue` → sortable, `mono`), `rowKey`, `onRowClick`, `empty`, `maxHeight` (sticky header), `renderExpanded` (row-এর নিচে detail, যেমন guard chain), `selectedKey` |
| `Panel` | card: `title`, `description`, `actions`, `flush` (ভেতরে Table হলে), `color` (section রঙ: header tinted, title আর icon সেই রঙে — page-এর প্রতিটা block আলাদা family নেবে), `icon` (lucide, title-এর পাশে), `tone` (ওপরে ৪px দাগ, শুধু অর্থ থাকলে: refusal/firing হলে sev1, recovered হলে ok, মানুষের কাজ লাগলে accent; `color`-এর দাগের ওপরে জেতে)। Hover-এ shadow বাড়ে |
| `PageHeader` | প্রতিটা page-এর মাথায়: `title`, `description` (এক বাক্যে page-টা কী জন্য), `color`, `icon`, `actions`, `meta`। `PAGES` থেকে নাও: `const page = PAGES.find((p) => p.path === "/slo")!` → `<PageHeader title={page.title} color={page.color} description={page.purpose} icon={…} />` |
| `KeyValue` | `items: {label, value, mono?, hint?}[]`; খালি মান `—` |
| `Stat` | ছোট card-এ সংখ্যা (২৬px পর্যন্ত): `label`, `value`, `unit`, `delta` + `deltaTone`, `tone` (অবস্থাটাই মূল কথা হলে সংখ্যা আর card-এর বাম কিনারা সেই রঙে: breach হলে sev1, target-এর ভেতরে হলে ok), `hint`, `color` (section রঙে tinted card), `icon`, `plain` (card ছাড়া, পুরনো চেহারা)। Grid-এ রাখো: `grid grid-cols-2 gap-3 lg:grid-cols-4` |
| `Tabs` | `tabs: {id, label, count?, color?, icon?, content}[]`; প্রতিটা tab-এর বিশ্রামে হালকা fill, hover-এ তার `color` (section family, default accent), select হলে সেই রঙে fill + underline + bold; `syncHash` দিলে `#plan` URL-এ থাকে (পাতায় একটাই top-level tab set-এ দাও) |
| `Banner` | `tone`: info · warning · danger · degraded (read-only mode, AI down) |
| `Timeline` | history: `{id, ts, actor, role, type, note, before, after, tone}`; `now` = sim clock |
| `EvidenceLink` | `kind` (metric · log · span · change · query) + mono `id`; `onOpen` দিলে clickable (সাধারণত `Drawer` খোলে) |
| `DiffValue` | `200 → 20`; পুরনো মান ধূসর, strike-through নয় |
| `Timestamp` | পর্দায় BST `03 Dec 02:01:00 BST`, hover-এ UTC + "22 min ago"। **`now`-এ sim clock (`ScenarioRun.sim_now`) দাও**, browser-এর ঘড়ি নয় |
| `Mono` | ID, commit, field path, query |
| `Tooltip` | portal-এ render হয়, scroll করা table-এ কাটা পড়ে না। `side`: top (default) · bottom · right · left। right/left trigger-এর পাশে, vertically centered (icon-only navigation-এর জন্য)। যে দিকেই হোক, জায়গা না থাকলে উল্টো দিকে যায় |
| `Dialog`, `ConfirmDialog`, `Drawer` | Esc, focus trap, focus ফেরত। `ConfirmDialog`-এ কারণ লেখা বাধ্যতামূলক (default), `onConfirm(reason)` |
| `Field`, `Input`, `Textarea`, `Select` | `Field` label/hint/error দেয় আর control-কে id ও aria যুক্ত করে। Control 44px, focus-এ accent ring। `Select size="sm"` (36px) table row-এ ছোট বাটনের পাশে; `className`-এ width (`w-36`) দিলে সেটাই মানে |
| `Checkbox` | native checkbox আর তার label (accent রঙে), পুরো সারিটা hover-এ হালকা সবুজ: `label`, `onChange(checked)`, `hint`, `mono` (rule id-র জন্য)। নিজে `<input type="checkbox">` লিখবে না |
| `Empty` | এক লাইনে কী হয়নি (`title`) + পরের কাজ (`hint`) |
| `Skeleton` | `variant`: text · rows |
| `BurnChart` | `{t, long, short}[]`, `threshold`, `longLabel`, `shortLabel`, `note` (যেমন long-window assumption) |
| `Sparkline` | `values` (null = gap), `threshold`, `label` বাধ্যতামূলক |

Helper: `formatBst`, `formatBstTime`, `formatUtc`, `formatRelative(value, now)`, `formatDuration`, `cx`।

### Tailwind class (শুধু token)

| ধরন | Class |
|---|---|
| রং | `bg`, `surface`, `surface-2`, `surface-3`, `border`, `border-strong`, `overlay`, `text`, `text-2`, `text-3`, `on-accent`, `accent`, `accent-hover`, `accent-soft`, `accent-border`, `sev1`, `sev1-hover`, প্রতিটা অর্থের রঙ তিন মাত্রায়: `sev1/sev2/sev3/ok/info` + `-soft` (tinted পটভূমি) + `-border` (tinted কিনারা) → যেমন `bg-surface`, `text-text-2`, `border-sev1-border` |
| Navigation rail | `nav-bg`, `nav-surface`, `nav-border`, `nav-text`, `nav-text-strong`, `nav-accent` (গাঢ় tea রঙের বাম rail, শুধু app shell-এর জন্য) |
| Section রঙ | ৮টা family: `leaf` `sky` `teal` `ochre` `plum` `indigo` `moss` `slate`, প্রতিটা চার মাত্রায়: `sec-plum` (লেখা, icon, দাগ) · `-strong` (hover) · `-soft` (tinted পটভূমি) · `-border`। Class নিজে বানাবে না: `SECTION.plum.soft`, `.text`, `.border`, `.strip`, `.edge`, `.hover` ব্যবহার করো (Tailwind dynamic class দেখে না)। Section রঙ জায়গা বোঝায়, অবস্থা নয় — severity/outcome-এর জন্য `sev1/sev2/ok/info`। Page → রঙ: `PAGES` (`sections.ts`) |
| Font size | `text-sm` 14/20 · `text-base` 16/24 (body) · `text-md` 18/26 (section title) · `text-lg` 26/34 (page title)। Body 16px: HCI-এর সাধারণ ন্যূনতম, projector-এও পড়া যায় |
| Font | `font-sans` (IBM Plex Sans) · `font-mono` (IBM Plex Mono) |
| Radius | `rounded-badge` 6px (badge, pill) · `rounded-sm` 8px (input, button) · `rounded-md` 12px (panel, card, dialog) · `rounded-full` |
| Shadow | নরম, স্তরে স্তরে: `shadow-control` (button), `shadow-panel` (card), `shadow-raised` (hover, tooltip), `shadow-dialog`। রঙিন shadow, glow বা blur নেই |
| Motion | শুধু মানুষের কাজের উত্তরে: hover/press-এ `transition … duration-150/200`। OS-এ "reduce motion" চালু থাকলে `styles.css` সব transition বন্ধ করে |
| Spacing | Tailwind-এর scale, `rem`-এ মাপা: root 16px, তাই ১ ধাপ = 4px (`p-1` = 4px, `p-4` = 16px)। Root font বদলালে লেখার সাথে spacing-ও একই অনুপাতে বদলায় |

Tailwind-এর default palette, `rounded-lg/xl/2xl`, `shadow-sm/md/lg`, `text-xs/xl/2xl…` **তৈরিই হয় না**; শুধু ওপরের token-এর class আছে। ব্যবহার করলে কিছু হবে না।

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

## Link
Page-এর ভেতরের সব link (`main a[href]`) `styles.css` থেকে style পায়, তাই feature-এ আলাদা class লাগে না:
- সাধারণ link: সবুজ লেখা, hover-এ হালকা সবুজ fill আর halo (box-shadow, তাই আশেপাশের লেখা নড়ে না)।
- ID link (`font-mono` link, বা mono table cell-এর ভেতরের link, যেমন `INC-0003`): বিশ্রামেও chip, সবুজ fill আর edge।
- Panel header-এর link ("All incidents", "SLO page"): secondary button-এর মতো দেখায়।

