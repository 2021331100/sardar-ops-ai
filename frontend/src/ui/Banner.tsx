import type { ReactNode } from "react";
import { DatabaseZap, Info, OctagonAlert, TriangleAlert, type LucideIcon } from "lucide-react";
import { cx } from "./lib/cx";

export type BannerTone = "info" | "warning" | "danger" | "degraded";

export interface BannerProps {
  tone?: BannerTone;
  title: ReactNode;
  children?: ReactNode;
  /** Button or link on the right. */
  action?: ReactNode;
  className?: string;
}

const styles: Record<BannerTone, { box: string; icon: string; Icon: LucideIcon }> = {
  info: { box: "bg-info-soft border-l-info", icon: "text-info", Icon: Info },
  warning: { box: "bg-sev2-soft border-l-sev2", icon: "text-sev2", Icon: TriangleAlert },
  danger: { box: "bg-sev1-soft border-l-sev1", icon: "text-sev1", Icon: OctagonAlert },
  // Platform running without its store, LLM or a telemetry path: read-only, clearly labelled.
  degraded: { box: "bg-sev3-soft border-l-sev3", icon: "text-sev3", Icon: DatabaseZap },
};

export function Banner({ tone = "info", title, children, action, className }: BannerProps) {
  const s = styles[tone];
  return (
    <div
      role={tone === "danger" || tone === "degraded" ? "alert" : "status"}
      className={cx("flex items-start gap-2.5 rounded-sm border-l-[3px] px-3 py-2", s.box, className)}
    >
      <s.Icon size={16} className={cx("mt-0.5 shrink-0", s.icon)} aria-hidden />
      <div className="min-w-0 flex-1">
        <div className="font-medium text-text">{title}</div>
        {children && <div className="text-text-2">{children}</div>}
      </div>
      {action && <div className="shrink-0 self-center">{action}</div>}
    </div>
  );
}
