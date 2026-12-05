// Owner: Sagor. App shell: left nav, environment bar (fixture reading, adapters, instance, role), degraded banner.
import {
  CheckSquare, FlaskConical, GaugeCircle, GraduationCap, LayoutGrid, ListTree, Menu, PanelLeftClose, PanelLeftOpen, Server,
  SlidersHorizontal, X, type LucideIcon,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { Banner, PAGES, Tooltip, cx, type SectionFamily } from "../ui";
import { useIncidents } from "../features/incidents/api";
import { usePendingApprovals } from "../features/plan/api";
import { usePlatformStatus } from "../features/platform/usePlatformStatus";
import { ROLES, useRole } from "./role";

const ICONS: Record<string, LucideIcon> = {
  "/": LayoutGrid, "/incidents": ListTree, "/slo": GaugeCircle, "/scenarios": FlaskConical,
  "/approvals": CheckSquare, "/controls": SlidersHorizontal, "/learn": GraduationCap, "/platform": Server,
};

/**
 * Nav colour per section family (PAGES[].color). The rail is dark, so it uses the light -border tone of each
 * family: the base tones are made for white surfaces and would vanish here. Class strings are written out in
 * full so Tailwind finds them.
 */
const NAV_TONE: Record<SectionFamily, { icon: string; strip: string }> = {
  leaf: { icon: "text-sec-leaf-border", strip: "border-l-sec-leaf-border" },
  sky: { icon: "text-sec-sky-border", strip: "border-l-sec-sky-border" },
  teal: { icon: "text-sec-teal-border", strip: "border-l-sec-teal-border" },
  ochre: { icon: "text-sec-ochre-border", strip: "border-l-sec-ochre-border" },
  plum: { icon: "text-sec-plum-border", strip: "border-l-sec-plum-border" },
  indigo: { icon: "text-sec-indigo-border", strip: "border-l-sec-indigo-border" },
  moss: { icon: "text-sec-moss-border", strip: "border-l-sec-moss-border" },
  slate: { icon: "text-sec-slate-border", strip: "border-l-sec-slate-border" },
};

const NAV = PAGES.map((p) => ({ to: p.path, label: p.title, icon: ICONS[p.path] ?? LayoutGrid, end: p.path === "/", tone: NAV_TONE[p.color] }));
type NavItem = (typeof NAV)[number];

/**
 * The nav follows the work: Overview, then the three workflow pages in the order an incident moves
 * through them (numbered), then the pages that watch and configure the system.
 */
const GROUPS: { title?: string; numbered?: boolean; paths: string[] }[] = [
  { paths: ["/"] },
  { title: "Workflow", numbered: true, paths: ["/scenarios", "/incidents", "/approvals"] },
  { title: "Monitor", paths: ["/slo", "/platform"] },
  { title: "Configure", paths: ["/controls", "/learn"] },
];
const NAV_GROUPS = GROUPS.map((g) => ({
  ...g,
  items: g.paths.map((path) => NAV.find((n) => n.to === path)).filter((n): n is NavItem => n !== undefined),
}));

/** Live counts beside the workflow pages: incidents not resolved, steps waiting for approval. */
function useNavCounts(): Record<string, number> {
  const incidents = useIncidents();
  const pending = usePendingApprovals();
  const open = (incidents.data ?? []).filter((i) => i.status !== "RESOLVED" && i.status !== "ESCALATED").length;
  return { "/incidents": open, "/approvals": pending.data?.length ?? 0 };
}

function EnvironmentBar({ onMenu }: { onMenu: () => void }) {
  const { role, setRole } = useRole();
  const status = usePlatformStatus();
  const s = status.data;
  return (
    <div className="flex h-11 min-w-0 items-center gap-3 border-b border-border bg-surface px-3 text-sm text-text-2 sm:gap-4 sm:px-4">
      <button
        type="button"
        onClick={onMenu}
        aria-label="Open navigation"
        className="-ml-1 inline-flex h-9 w-9 shrink-0 cursor-pointer items-center justify-center rounded-sm border-0 bg-transparent text-text hover:bg-surface-2 md:hidden"
      >
        <Menu size={18} aria-hidden />
      </button>
      <span className="flex min-w-0 items-center gap-2 font-semibold text-text md:hidden">
        <img src="/logo.svg" alt="" width={18} height={18} className="shrink-0" />
        <span className="truncate">SARDAR OPS AI</span>
      </span>
      <span className="hidden whitespace-nowrap md:inline">
        Fixture reading <span className="font-mono text-text">{s?.fixture_reading ?? "-"}</span>
      </span>
      <span className="hidden whitespace-nowrap lg:inline">
        Reasoning <span className="font-mono text-text">{s?.adapters.reasoning ?? "-"}</span>
      </span>
      <span className="hidden whitespace-nowrap lg:inline">
        Metrics <span className="font-mono text-text">{s?.adapters.metrics ?? "-"}</span>
      </span>
      <span className="hidden whitespace-nowrap xl:inline">
        Served by <span className="font-mono text-text">{s?.instance ?? "-"}</span>
      </span>
      <label className="ml-auto flex min-w-0 items-center gap-2">
        <span className="hidden whitespace-nowrap sm:inline">Acting as</span>
        <select
          aria-label="Acting as"
          className="h-7 min-w-0 max-w-[46vw] rounded-sm border border-border bg-surface px-2 text-text sm:max-w-none"
          value={role}
          onChange={(e) => setRole(e.target.value as typeof role)}
        >
          {ROLES.map((r) => (
            <option key={r.role} value={r.role}>
              {r.label} ({r.actor})
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}

function DegradedBanner() {
  const status = usePlatformStatus();
  if (status.isError) {
    return (
      <Banner tone="danger" title="API unreachable" className="rounded-none">
        Showing the last loaded data; actions are disabled until the platform answers.
      </Banner>
    );
  }
  const data = status.data;
  if (!data) return null;
  if (!data.ready || data.read_only) {
    return (
      <Banner tone="degraded" title="Read-only degraded mode" className="rounded-none">
        {data.db}. Analysis and history stay readable; actions, approvals and closures are refused until the store
        recovers.
      </Banner>
    );
  }
  const others = (data.degraded ?? []).filter((d) => d !== "store_read_only");
  if (others.length === 0) return null;
  const worker = others.includes("worker");
  const collector = others.includes("metrics_collector");
  const breakers = others.filter((d) => d !== "worker" && d !== "metrics_collector");
  const title = worker
    ? "Worker not running"
    : collector && breakers.length === 0
      ? "Telemetry collector unavailable"
      : "Dependency unavailable";
  return (
    <Banner tone="warning" title={title} className="rounded-none">
      {worker && <>{data.worker?.reason ?? "No heartbeat"}: queued runs and actions wait until it is back. </>}
      {collector && (
        <>
          Prometheus no longer receives metrics from the OTel Collector. SLO figures use the samples it already
          holds; newer ones appear once the Collector is back, counted once.{" "}
        </>
      )}
      {breakers.length > 0 && <>Circuit open: {breakers.join(", ")}. </>}
      Incident data stays readable.
    </Banner>
  );
}

const NAV_KEY = "sardar.nav-collapsed";

/** Collapsed rail state: remembered per browser, toggled by the button or the "[" key. */
function useNavCollapsed() {
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem(NAV_KEY) === "1");
  const toggle = useCallback(() => setCollapsed((c) => !c), []);
  useEffect(() => localStorage.setItem(NAV_KEY, collapsed ? "1" : "0"), [collapsed]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (e.key !== "[" || e.metaKey || e.ctrlKey || e.altKey) return;
      if (t && (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName))) return;
      toggle();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [toggle]);
  return { collapsed, toggle };
}

/**
 * The navigation. On md and up it is the rail beside the page (collapsible); below md it is a drawer over
 * the page, opened from the menu button in the environment bar and closed by a link, the backdrop or Escape.
 */
function NavRail({ drawer, onClose }: { drawer?: boolean; onClose?: () => void }) {
  const rail = useNavCollapsed();
  const collapsed = drawer ? false : rail.collapsed;
  const toggle = drawer ? (onClose ?? (() => {})) : rail.toggle;
  const ToggleIcon = drawer ? X : collapsed ? PanelLeftOpen : PanelLeftClose;
  const counts = useNavCounts();
  return (
    <nav
      aria-label="Main"
      className={cx(
        "flex shrink-0 flex-col border-r border-nav-border bg-nav-bg",
        drawer
          ? "h-full w-64 max-w-[85vw] shadow-raised"
          : cx("hidden transition-[width] duration-150 motion-reduce:transition-none md:flex", collapsed ? "w-14" : "w-56"),
      )}
    >
      <div className={cx("flex h-11 items-center gap-2 border-b border-nav-border font-semibold text-nav-text-strong", collapsed ? "justify-center" : "px-4")}>
        <img src="/logo.svg" alt="" width={20} height={20} className="shrink-0" />
        {!collapsed && <span className="truncate">SARDAR OPS AI</span>}
      </div>
      <div className="flex flex-col gap-1 overflow-y-auto py-2">
        {NAV_GROUPS.map((g) => (
          <div key={g.title ?? "home"} className="flex flex-col">
            {g.title &&
              (collapsed ? (
                <div aria-hidden className="mx-3 my-1.5 border-t border-nav-border" />
              ) : (
                <div className="px-4 pb-1 pt-3 text-sm font-medium text-nav-text">{g.title}</div>
              ))}
            <ul className="m-0 list-none p-0" aria-label={g.title}>
              {g.items.map((item, i) => (
                <NavEntry
                  key={item.to}
                  item={item}
                  step={g.numbered ? i + 1 : undefined}
                  count={counts[item.to]}
                  collapsed={collapsed}
                  onClick={drawer ? onClose : undefined}
                />
              ))}
            </ul>
          </div>
        ))}
      </div>
      <div className="mt-auto border-t border-nav-border">
        {!collapsed && <div className="px-4 pt-2 text-sm text-nav-text">Times shown in BST (UTC+6)</div>}
        <Tooltip content={drawer ? "Close navigation" : collapsed ? "Expand navigation  [" : "Collapse navigation  ["} side="right" className="flex w-full">
          <button
            type="button"
            onClick={toggle}
            aria-expanded={!collapsed}
            aria-label={drawer ? "Close navigation" : collapsed ? "Expand navigation" : "Collapse navigation"}
            className={cx(
              "flex h-9 w-full cursor-pointer items-center gap-2.5 border-0 bg-transparent text-nav-text hover:bg-nav-surface hover:text-nav-text-strong",
              collapsed ? "justify-center" : "px-4",
            )}
          >
            <ToggleIcon size={16} aria-hidden className="shrink-0" />
            {!collapsed && <span>{drawer ? "Close" : "Collapse"}</span>}
          </button>
        </Tooltip>
      </div>
    </nav>
  );
}

function NavEntry({
  item: { to, label, icon: Icon, end, tone },
  step,
  count,
  collapsed,
  onClick,
}: {
  item: NavItem;
  step?: number;
  count?: number;
  collapsed: boolean;
  onClick?: () => void;
}) {
  const name = step ? `Step ${step}: ${label}` : label;
  const link = (
    <NavLink
      to={to}
      end={end}
      onClick={onClick}
      aria-label={collapsed ? name : undefined}
      className={({ isActive }) =>
        cx(
          "relative flex h-9 w-full items-center gap-2.5 border-l-2",
          collapsed ? "justify-center px-0" : "pl-[14px] pr-3",
          isActive
            ? cx(tone.strip, "bg-nav-surface font-medium text-nav-text-strong")
            : "border-transparent text-nav-text hover:bg-nav-surface hover:text-nav-text-strong",
        )
      }
    >
      {step && !collapsed ? (
        <span
          aria-hidden
          className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full border border-nav-border font-mono text-sm leading-none"
        >
          {step}
        </span>
      ) : (
        <Icon size={16} aria-hidden className={cx("shrink-0", tone.icon)} />
      )}
      {!collapsed && <span className="truncate">{label}</span>}
      {!!count && (
        <span
          aria-label={`${count} waiting`}
          className={cx(
            "inline-flex h-5 min-w-5 items-center justify-center rounded-full bg-nav-accent px-1.5 font-mono text-sm leading-none text-nav-bg tabular-nums",
            collapsed ? "absolute right-1 top-0.5 h-4 min-w-4 px-1" : "ml-auto",
          )}
        >
          {count}
        </span>
      )}
    </NavLink>
  );
  return (
    <li>
      {collapsed ? (
        <Tooltip content={name} side="right" className="flex w-full">
          {link}
        </Tooltip>
      ) : (
        link
      )}
    </li>
  );
}

/** Below md: the drawer state. Closes on navigation and on Escape, and the page behind it does not scroll. */
function useDrawer() {
  const [open, setOpen] = useState(false);
  const { pathname } = useLocation();
  useEffect(() => setOpen(false), [pathname]);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", onKey);
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = overflow;
    };
  }, [open]);
  return { open, show: () => setOpen(true), hide: () => setOpen(false) };
}

export function Shell() {
  const drawer = useDrawer();
  return (
    <div className="flex h-full">
      <NavRail />
      {drawer.open && (
        <div className="fixed inset-0 z-40 flex md:hidden" role="dialog" aria-modal="true" aria-label="Navigation">
          <NavRail drawer onClose={drawer.hide} />
          <button type="button" aria-label="Close navigation" className="flex-1 cursor-pointer border-0 bg-overlay" onClick={drawer.hide} />
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <EnvironmentBar onMenu={drawer.show} />
        <DegradedBanner />
        <main className="relative min-h-0 flex-1 overflow-auto p-3 sm:p-4 lg:p-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
