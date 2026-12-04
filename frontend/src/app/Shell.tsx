// Owner: Sagor. App shell: left nav, environment bar (fixture reading, adapters, instance, role), degraded banner.
import {
  CheckSquare, FlaskConical, GaugeCircle, GraduationCap, LayoutGrid, ListTree, Server, SlidersHorizontal,
} from "lucide-react";
import { NavLink, Outlet } from "react-router-dom";
import { Banner } from "../ui";
import { usePlatformStatus } from "../features/platform/usePlatformStatus";
import { ROLES, useRole } from "./role";

const NAV = [
  { to: "/", label: "Overview", icon: LayoutGrid, end: true },
  { to: "/incidents", label: "Incidents", icon: ListTree },
  { to: "/slo", label: "SLO & budget", icon: GaugeCircle },
  { to: "/scenarios", label: "Scenarios", icon: FlaskConical },
  { to: "/approvals", label: "Approvals", icon: CheckSquare },
  { to: "/controls", label: "Controls", icon: SlidersHorizontal },
  { to: "/learn", label: "Learn", icon: GraduationCap },
  { to: "/platform", label: "Platform", icon: Server },
];

function EnvironmentBar() {
  const { role, setRole } = useRole();
  const status = usePlatformStatus();
  const s = status.data;
  return (
    <div className="flex h-10 items-center gap-4 border-b border-border bg-surface px-4 text-sm text-text-2">
      <span>
        Fixture reading <span className="font-mono text-text">{s?.fixture_reading ?? "-"}</span>
      </span>
      <span>
        Reasoning <span className="font-mono text-text">{s?.adapters.reasoning ?? "-"}</span>
      </span>
      <span>
        Metrics <span className="font-mono text-text">{s?.adapters.metrics ?? "-"}</span>
      </span>
      <span>
        Served by <span className="font-mono text-text">{s?.instance ?? "-"}</span>
      </span>
      <label className="ml-auto flex items-center gap-2">
        Acting as
        <select
          className="h-7 rounded-sm border border-border bg-surface px-2 text-text"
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
  const breakers = others.filter((d) => d !== "worker");
  return (
    <Banner tone="warning" title={worker ? "Worker not running" : "Dependency unavailable"} className="rounded-none">
      {worker && <>{data.worker?.reason ?? "No heartbeat"}: queued runs and actions wait until it is back. </>}
      {breakers.length > 0 && <>Circuit open: {breakers.join(", ")}. </>}
      Incident data stays readable.
    </Banner>
  );
}

export function Shell() {
  return (
    <div className="flex h-full">
      <nav className="flex w-52 shrink-0 flex-col border-r border-nav-border bg-nav-bg">
        <div className="flex h-10 items-center gap-2 border-b border-nav-border px-4 font-semibold text-nav-text-strong">
          <img src="/logo.svg" alt="" width={20} height={20} className="shrink-0" />
          SARDAR OPS AI
        </div>
        <ul className="py-2">
          {NAV.map(({ to, label, icon: Icon, end }) => (
            <li key={to}>
              <NavLink
                to={to}
                end={end}
                className={({ isActive }) =>
                  `flex h-8 items-center gap-2 border-l-2 pl-[14px] pr-4 ${isActive ? "border-nav-accent bg-nav-surface font-medium text-nav-text-strong" : "border-transparent text-nav-text hover:bg-nav-surface hover:text-nav-text-strong"}`
                }
              >
                <Icon size={15} aria-hidden />
                {label}
              </NavLink>
            </li>
          ))}
        </ul>
        <div className="mt-auto border-t border-nav-border px-4 py-2 text-sm text-nav-text">Times shown in BST (UTC+6)</div>
      </nav>
      <div className="flex min-w-0 flex-1 flex-col">
        <EnvironmentBar />
        <DegradedBanner />
        <main className="relative min-h-0 flex-1 overflow-auto p-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
