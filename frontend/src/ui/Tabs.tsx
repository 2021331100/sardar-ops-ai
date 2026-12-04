import { useCallback, useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import type { LucideIcon } from "lucide-react";
import { cx } from "./lib/cx";
import { SECTION, type SectionFamily } from "./sections";

// The default tab colour: the brand accent, spelled the same way as a section family.
const ACCENT = {
  text: "text-accent",
  soft: "bg-accent-soft",
  underline: "border-b-accent",
  hover: "hover:bg-accent-soft",
  solid: "bg-accent text-on-accent",
};

export interface TabItem {
  id: string;
  label: ReactNode;
  /** Small count after the label, e.g. pending approvals. */
  count?: number;
  /**
   * The tab's own section colour (the same one its content's panels use), so each tab of a page reads
   * apart: tinted under the pointer, filled and underlined in that colour when selected. Default: accent.
   */
  color?: SectionFamily;
  icon?: LucideIcon;
  content: ReactNode;
  disabled?: boolean;
}

export interface TabsProps {
  tabs: TabItem[];
  /** Controlled active tab id. */
  value?: string;
  defaultValue?: string;
  onChange?: (id: string) => void;
  /**
   * Mirror the active tab in the URL hash (`#cause`), so a link or a refresh
   * opens the same tab. Use it for one top-level tab set per page.
   */
  syncHash?: boolean;
  className?: string;
}

const readHash = () => (typeof window === "undefined" ? "" : decodeURIComponent(window.location.hash.replace(/^#/, "")));

export function Tabs({ tabs, value, defaultValue, onChange, syncHash = false, className }: TabsProps) {
  const baseId = useId();
  const enabled = tabs.filter((t) => !t.disabled);
  const valid = (id: string | undefined) => (id && tabs.some((t) => t.id === id && !t.disabled) ? id : undefined);

  const [internal, setInternal] = useState<string>(
    () => valid(syncHash ? readHash() : undefined) ?? valid(defaultValue) ?? enabled[0]?.id ?? "",
  );
  const active = valid(value) ?? valid(internal) ?? enabled[0]?.id ?? "";
  const tabRefs = useRef<Record<string, HTMLButtonElement | null>>({});

  const select = useCallback(
    (id: string) => {
      setInternal(id);
      onChange?.(id);
      if (syncHash && readHash() !== id) {
        // replaceState: switching tabs should not flood the back button or scroll to an anchor.
        window.history.replaceState(window.history.state, "", `#${encodeURIComponent(id)}`);
      }
    },
    [onChange, syncHash],
  );

  useEffect(() => {
    if (!syncHash) return;
    const onHash = () => {
      const id = readHash();
      if (tabs.some((t) => t.id === id && !t.disabled)) {
        setInternal(id);
        onChange?.(id);
      }
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [syncHash, tabs, onChange]);

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const i = enabled.findIndex((t) => t.id === active);
    let next: TabItem | undefined;
    if (e.key === "ArrowRight") next = enabled[(i + 1) % enabled.length];
    else if (e.key === "ArrowLeft") next = enabled[(i - 1 + enabled.length) % enabled.length];
    else if (e.key === "Home") next = enabled[0];
    else if (e.key === "End") next = enabled[enabled.length - 1];
    if (!next) return;
    e.preventDefault();
    select(next.id);
    tabRefs.current[next.id]?.focus();
  };

  const current = tabs.find((t) => t.id === active);

  return (
    <div className={cx("min-w-0", className)}>
      <div role="tablist" aria-orientation="horizontal" onKeyDown={onKeyDown} className="flex gap-1 overflow-x-auto border-b-2 border-border">
        {tabs.map((t) => {
          const selected = t.id === active;
          const c = t.color ? SECTION[t.color] : ACCENT;
          const Icon = t.icon;
          return (
            <button
              key={t.id}
              ref={(el) => {
                tabRefs.current[t.id] = el;
              }}
              type="button"
              role="tab"
              id={`${baseId}-tab-${t.id}`}
              aria-selected={selected}
              aria-controls={`${baseId}-panel-${t.id}`}
              tabIndex={selected ? 0 : -1}
              disabled={t.disabled}
              onClick={() => select(t.id)}
              className={cx(
                // Every tab has a light fill at rest; under the pointer it takes its colour; selected, it is
                // filled, bold and underlined in that colour.
                "-mb-0.5 inline-flex h-12 shrink-0 items-center gap-2 rounded-t-sm border-b-[3px] px-4 text-base whitespace-nowrap transition-colors duration-150",
                selected
                  ? cx(c.soft, c.underline, c.text, "font-semibold")
                  : cx("border-b-transparent bg-surface-2 font-medium text-text-2", !t.disabled && cx(c.hover, "hover:text-text")),
                t.disabled && "cursor-not-allowed opacity-50",
              )}
            >
              {Icon && <Icon size={18} aria-hidden className={selected ? undefined : c.text} />}
              {t.label}
              {t.count !== undefined && (
                <span
                  className={cx(
                    "inline-flex h-6 min-w-6 items-center justify-center rounded-full px-1.5 font-mono text-sm leading-none tabular-nums",
                    selected ? c.solid : "bg-surface-3 text-text-2",
                  )}
                >
                  {t.count}
                </span>
              )}
            </button>
          );
        })}
      </div>
      {current && (
        <div
          role="tabpanel"
          id={`${baseId}-panel-${current.id}`}
          aria-labelledby={`${baseId}-tab-${current.id}`}
          tabIndex={0}
          className="pt-5 focus-visible:outline-none"
        >
          {current.content}
        </div>
      )}
    </div>
  );
}
