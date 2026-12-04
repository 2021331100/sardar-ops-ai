import type { ReactNode } from "react";
import { cx } from "./lib/cx";
import type { Tone } from "./Badge";

export interface PanelProps {
  title?: ReactNode;
  /** One line under or beside the title: scope, window, source. */
  description?: ReactNode;
  /** Buttons or filters on the right of the header. */
  actions?: ReactNode;
  children?: ReactNode;
  /** Remove body padding, e.g. when the body is a Table. */
  flush?: boolean;
  /**
   * What the panel's content means, as a 3px strip on its top edge: sev1 for a refusal or a firing alert,
   * ok for a recovered state, accent for the step that needs the reader. Leave it out for ordinary panels:
   * colour only where it carries meaning.
   */
  tone?: Tone;
  className?: string;
  id?: string;
}

const strip: Record<Tone, string> = {
  neutral: "border-t-border-strong",
  accent: "border-t-accent",
  sev1: "border-t-sev1",
  sev2: "border-t-sev2",
  sev3: "border-t-sev3",
  ok: "border-t-ok",
  info: "border-t-info",
};

/** The standard container: 1px border, 6px radius, hairline depth. */
export function Panel({ title, description, actions, children, flush, tone, className, id }: PanelProps) {
  const hasHeader = title !== undefined || actions !== undefined;
  return (
    <section
      id={id}
      className={cx(
        "min-w-0 rounded-md border border-border bg-surface shadow-panel",
        tone && cx("border-t-[3px]", strip[tone]),
        className,
      )}
    >
      {hasHeader && (
        <header className="flex min-h-11 items-center justify-between gap-3 border-b border-border px-4 py-2">
          <div className="flex min-w-0 items-baseline gap-2">
            {title !== undefined && <h2 className="m-0 truncate text-md font-semibold tracking-[-0.005em] text-text">{title}</h2>}
            {description && <p className="m-0 truncate text-sm text-text-3">{description}</p>}
          </div>
          {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={cx(!flush && "p-4")}>{children}</div>
    </section>
  );
}
