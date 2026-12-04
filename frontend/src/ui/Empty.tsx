import type { ReactNode } from "react";
import type { LucideIcon } from "lucide-react";
import { cx } from "./lib/cx";

export interface EmptyProps {
  /** What has not happened, in one line: "No incidents for this run." */
  title: ReactNode;
  /** What to do next: "Replay a scenario from Scenarios to generate one." */
  hint?: ReactNode;
  action?: ReactNode;
  icon?: LucideIcon;
  className?: string;
}

export function Empty({ title, hint, action, icon: Icon, className }: EmptyProps) {
  return (
    <div className={cx("flex items-start gap-2.5 px-4 py-6", className)}>
      {Icon && <Icon size={16} aria-hidden className="mt-0.5 shrink-0 text-text-3" />}
      <div className="min-w-0">
        <p className="m-0 text-text-2">{title}</p>
        {hint && <p className="m-0 text-sm text-text-3">{hint}</p>}
        {action && <div className="mt-2">{action}</div>}
      </div>
    </div>
  );
}
