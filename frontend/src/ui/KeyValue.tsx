import type { ReactNode } from "react";
import { cx } from "./lib/cx";
import { Mono } from "./Mono";

export interface KeyValueItem {
  label: ReactNode;
  value: ReactNode;
  /** Render the value in IBM Plex Mono (IDs, paths, numbers). */
  mono?: boolean;
  /** Small grey text after the value, e.g. a unit or a source. */
  hint?: ReactNode;
}

export interface KeyValueProps {
  items: KeyValueItem[];
  className?: string;
}

const isBlank = (v: ReactNode) => v === null || v === undefined || v === "";

/** Label on the left, value on the right. Missing values show as an em dash. */
export function KeyValue({ items, className }: KeyValueProps) {
  return (
    <dl className={cx("grid grid-cols-[max-content_minmax(0,1fr)] gap-x-4 gap-y-2.5 sm:gap-x-8", className)}>
      {items.map((item, i) => (
        <div key={i} className="contents">
          <dt className="text-text-2">{item.label}</dt>
          <dd className="m-0 min-w-0 break-words text-text">
            {isBlank(item.value) ? (
              <span className="text-text-3">—</span>
            ) : item.mono ? (
              <Mono>{item.value}</Mono>
            ) : (
              item.value
            )}
            {item.hint && <span className="ml-1.5 text-sm text-text-3">{item.hint}</span>}
          </dd>
        </div>
      ))}
    </dl>
  );
}
