import { useCallback, useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { cx } from "./lib/cx";

export interface TabItem {
  id: string;
  label: ReactNode;
  /** Small count after the label, e.g. pending approvals. */
  count?: number;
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
      <div role="tablist" aria-orientation="horizontal" onKeyDown={onKeyDown} className="flex gap-1 overflow-x-auto border-b border-border">
        {tabs.map((t) => {
          const selected = t.id === active;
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
                "-mb-px inline-flex h-10 shrink-0 items-center gap-1.5 border-b-2 px-3 text-base whitespace-nowrap",
                selected ? "border-accent font-semibold text-accent" : "border-transparent text-text-2 hover:border-border-strong hover:text-text",
                t.disabled && "cursor-not-allowed opacity-50",
              )}
            >
              {t.label}
              {t.count !== undefined && (
                <span
                  className={cx(
                    "inline-flex h-4 min-w-4 items-center justify-center rounded-full px-1 font-mono text-sm leading-none tabular-nums",
                    selected ? "bg-accent text-on-accent" : "bg-surface-3 text-text-2",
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
          className="pt-4 focus-visible:outline-none"
        >
          {current.content}
        </div>
      )}
    </div>
  );
}
