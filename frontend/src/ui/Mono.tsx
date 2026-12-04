import type { ReactNode } from "react";
import { cx } from "./lib/cx";

export interface MonoProps {
  children: ReactNode;
  /** "sm" is the 13px mono used for IDs in body text; "inherit" keeps the surrounding size (e.g. a page title). */
  size?: "sm" | "inherit";
  muted?: boolean;
  title?: string;
  className?: string;
}

/** IDs, commit SHAs, field paths, numbers and queries. */
export function Mono({ children, size = "sm", muted, title, className }: MonoProps) {
  return (
    <span
      title={title}
      className={cx(
        "font-mono tabular-nums",
        size === "sm" && "text-sm",
        muted ? "text-text-2" : "text-text",
        className,
      )}
    >
      {children}
    </span>
  );
}
