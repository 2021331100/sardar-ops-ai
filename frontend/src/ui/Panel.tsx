import type { ReactNode } from "react";
import type { LucideIcon } from "lucide-react";
import { cx } from "./lib/cx";
import type { Tone } from "./Badge";
import { SECTION, type SectionFamily } from "./sections";

export interface PanelProps {
  title?: ReactNode;
  /** One line under the title: what this block shows, its scope, window or source. */
  description?: ReactNode;
  /** Buttons or filters on the right of the header. */
  actions?: ReactNode;
  children?: ReactNode;
  /** Remove body padding, e.g. when the body is a Table. */
  flush?: boolean;
  /**
   * Section colour: tints the header and colours the title icon, so each block of a page is recognisable.
   * It names the block, not its state.
   */
  color?: SectionFamily;
  /** Icon beside the title, in the section colour. */
  icon?: LucideIcon;
  /**
   * What the panel's content means, as a 4px strip on its top edge: sev1 for a refusal or a firing alert,
   * ok for a recovered state, accent for the step that needs the reader. It wins over `color` on the strip.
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

/** The standard card: 1px border, 12px radius, soft layered depth that rises a little on hover. */
export function Panel({ title, description, actions, children, flush, color, icon: Icon, tone, className, id }: PanelProps) {
  const hasHeader = title !== undefined || actions !== undefined;
  const sec = color ? SECTION[color] : undefined;
  return (
    <section
      id={id}
      className={cx(
        "min-w-0 overflow-hidden rounded-md border border-border bg-surface shadow-panel",
        "transition-[box-shadow,border-color] duration-200 ease-out hover:border-border-strong hover:shadow-raised",
        (tone || sec) && cx("border-t-4", tone ? strip[tone] : sec?.strip),
        className,
      )}
    >
      {hasHeader && (
        <header
          className={cx(
            "flex min-h-14 flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b px-4 py-3 sm:px-5",
            // Without a section colour the header still has a light fill, so it reads apart from the body.
            sec ? cx(sec.soft, sec.border) : "border-border bg-surface-2",
          )}
        >
          <div className="flex min-w-0 items-center gap-3">
            {Icon && (
              <span
                aria-hidden
                className={cx(
                  "inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-sm",
                  sec ? cx("bg-surface", sec.text) : "bg-surface-3 text-text-2",
                )}
              >
                <Icon size={18} />
              </span>
            )}
            <div className="min-w-0">
              {title !== undefined && (
                <h2 className={cx("m-0 text-md font-semibold tracking-[-0.005em]", sec ? sec.text : "text-text")}>{title}</h2>
              )}
              {description && <p className="m-0 text-sm text-text-2">{description}</p>}
            </div>
          </div>
          {actions && <div className="flex min-w-0 max-w-full flex-wrap items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={cx(!flush && "p-4 sm:p-5")}>{children}</div>
    </section>
  );
}
