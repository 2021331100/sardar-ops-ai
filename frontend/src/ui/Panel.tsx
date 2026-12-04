import type { ReactNode } from "react";
import { cx } from "./lib/cx";

export interface PanelProps {
  title?: ReactNode;
  /** One line under or beside the title: scope, window, source. */
  description?: ReactNode;
  /** Buttons or filters on the right of the header. */
  actions?: ReactNode;
  children?: ReactNode;
  /** Remove body padding, e.g. when the body is a Table. */
  flush?: boolean;
  className?: string;
  id?: string;
}

/** The standard container: 1px border, 6px radius, no shadow. */
export function Panel({ title, description, actions, children, flush, className, id }: PanelProps) {
  const hasHeader = title !== undefined || actions !== undefined;
  return (
    <section id={id} className={cx("min-w-0 rounded-md border border-border bg-surface", className)}>
      {hasHeader && (
        <header className="flex min-h-10 items-center justify-between gap-3 border-b border-border px-4 py-2">
          <div className="flex min-w-0 items-baseline gap-2">
            {title !== undefined && <h2 className="truncate text-md font-semibold text-text">{title}</h2>}
            {description && <p className="truncate text-sm text-text-3">{description}</p>}
          </div>
          {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={cx(!flush && "p-4")}>{children}</div>
    </section>
  );
}
