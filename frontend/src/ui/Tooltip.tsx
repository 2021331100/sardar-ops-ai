import { useCallback, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { cx } from "./lib/cx";

export interface TooltipProps {
  content: ReactNode;
  children: ReactNode;
  /** Preferred side; top/bottom flip when there is no room. "right" is for icon-only navigation. */
  side?: "top" | "bottom" | "right";
  /** Lets a caller point aria-describedby at the tooltip text. */
  id?: string;
  className?: string;
}

interface Position {
  left: number;
  top: number;
  side: "top" | "bottom" | "right";
}

const GAP = 6;

/**
 * Hover/focus tooltip rendered in a portal, so it is never clipped by a
 * scrolling table or panel. Plain text only; no arrow, no animation.
 */
export function Tooltip({ content, children, side = "top", id, className }: TooltipProps) {
  const anchor = useRef<HTMLSpanElement>(null);
  const [pos, setPos] = useState<Position | null>(null);

  const show = useCallback(() => {
    const el = anchor.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    if (side === "right") {
      setPos({ left: r.right + GAP, top: r.top + r.height / 2, side: "right" });
      return;
    }
    const roomAbove = r.top > 40;
    const actual = side === "top" ? (roomAbove ? "top" : "bottom") : window.innerHeight - r.bottom > 40 ? "bottom" : "top";
    setPos({
      left: r.left + r.width / 2,
      top: actual === "top" ? r.top - GAP : r.bottom + GAP,
      side: actual,
    });
  }, [side]);

  const hide = useCallback(() => setPos(null), []);

  // Close when the page scrolls; a fixed tooltip would otherwise drift.
  useLayoutEffect(() => {
    if (!pos) return;
    window.addEventListener("scroll", hide, true);
    return () => window.removeEventListener("scroll", hide, true);
  }, [pos, hide]);

  const empty = content === null || content === undefined || content === "";

  return (
    <span
      ref={anchor}
      className={cx("inline-flex", className)}
      // The wrapper always renders, so toggling content never remounts the child (and never drops its focus).
      onMouseEnter={empty ? undefined : show}
      onMouseLeave={empty ? undefined : hide}
      onFocus={empty ? undefined : show}
      onBlur={empty ? undefined : hide}
    >
      {children}
      {/* Kept in the DOM (visually hidden) so aria-describedby always resolves. */}
      {id && !empty && !pos && (
        <span id={id} className="sr-only">
          {content}
        </span>
      )}
      {pos &&
        !empty &&
        createPortal(
          <span
            id={id}
            role="tooltip"
            style={{
              position: "fixed",
              left: pos.left,
              top: pos.top,
              transform:
                pos.side === "top" ? "translate(-50%, -100%)" : pos.side === "right" ? "translate(0, -50%)" : "translate(-50%, 0)",
            }}
            className="pointer-events-none z-[60] w-max max-w-[320px] rounded-sm bg-text px-2 py-1 text-sm text-on-accent"
          >
            {content}
          </span>,
          document.body,
        )}
    </span>
  );
}
