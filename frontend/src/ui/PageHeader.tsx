import type { ReactNode } from "react";
import type { LucideIcon } from "lucide-react";
import { cx } from "./lib/cx";
import { SECTION, type SectionFamily } from "./sections";

export interface PageHeaderProps {
  title: ReactNode;
  /** One sentence on what this page is for and what the reader does here (PAGES[].purpose). */
  description?: ReactNode;
  /** The page's section colour (PAGES[].color), the same one the nav shows. */
  color?: SectionFamily;
  icon?: LucideIcon;
  /** The page's main actions or filters, on the right. */
  actions?: ReactNode;
  /** Small facts under the description: counts, the run, the window. */
  meta?: ReactNode;
  className?: string;
}

/**
 * The top of every page: a coloured icon tile, the title, and one sentence that says what the page is for,
 * so a reader landing here knows where they are and what to do before reading any table.
 */
export function PageHeader({ title, description, color = "leaf", icon: Icon, actions, meta, className }: PageHeaderProps) {
  const sec = SECTION[color];
  return (
    <header
      className={cx(
        "flex flex-wrap items-start justify-between gap-x-6 gap-y-4 rounded-md border border-l-4 bg-surface px-4 py-4 shadow-panel sm:px-6 sm:py-5",
        sec.border,
        sec.edge,
        className,
      )}
    >
      <div className="flex min-w-0 items-start gap-3 sm:gap-4">
        {Icon && (
          <span aria-hidden className={cx("inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-sm sm:h-12 sm:w-12", sec.soft, sec.text)}>
            <Icon size={24} />
          </span>
        )}
        <div className="min-w-0 max-w-[72ch]">
          <h1 className="m-0 text-lg font-semibold text-text">{title}</h1>
          {description && <p className="m-0 mt-1 text-base text-text-2">{description}</p>}
          {meta && <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-text-3">{meta}</div>}
        </div>
      </div>
      {actions && <div className="flex min-w-0 max-w-full flex-wrap items-end gap-3">{actions}</div>}
    </header>
  );
}
