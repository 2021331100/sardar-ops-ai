import { useCallback, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { cx } from "./lib/cx";

export interface TooltipProps {
  content: ReactNode;
  children: ReactNode;
  /**
   * Preferred side; each flips to the opposite side when it has no room. "right" (and "left") sit beside the
   * trigger, centred on it vertically: for icon-only navigation.
   */
  side?: Side;
  /** Lets a caller point aria-describedby at the tooltip text. */
  id?: string;
  className?: string;
}

type Side = "top" | "bottom" | "left" | "right";

interface Position {
  left: number;
  top: number;
  side: Side;
}

const GAP = 6;
/** Distance the tooltip keeps from the viewport edge before it flips. */
const EDGE = 8;

const TRANSFORM: Record<Side, string> = {
  top: "translate(-50%, -100%)",
  bottom: "translate(-50%, 0)",
  right: "translate(0, -50%)",
  left: "translate(-100%, -50%)",
};

function beside(r: DOMRect, side: "left" | "right"): Position {
  return { left: side === "right" ? r.right + GAP : r.left - GAP, top: r.top + r.height / 2, side };
}

/**
 * Hover/focus tooltip rendered in a portal, so it is never clipped by a
 * scrolling table or panel. Plain text only; no arrow, no animation.
 */
export function Tooltip({ content, children, side = "top", id, className }: TooltipProps) {
  const anchor = useRef<HTMLSpanElement>(null);
  const tip = useRef<HTMLSpanElement>(null);
  const [pos, setPos] = useState<Position | null>(null);

  const show = useCallback(() => {
    const el = anchor.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    if (side === "right" || side === "left") {
      setPos(beside(r, side));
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

  // A side tooltip's width is known only once it renders: if it does not fit on its side and fits on the
  // other, flip before the browser paints (the same rule top/bottom follow).
  useLayoutEffect(() => {
    if (!pos || (pos.side !== "left" && pos.side !== "right") || !tip.current || !anchor.current) return;
    const width = tip.current.getBoundingClientRect().width;
    const r = anchor.current.getBoundingClientRect();
    const room = { right: window.innerWidth - EDGE - (r.right + GAP), left: r.left - GAP - EDGE };
    const other = pos.side === "right" ? "left" : "right";
    if (room[pos.side] < width && room[other] >= width) setPos(beside(r, other));
  }, [pos]);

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
      className={cx("relative inline-flex", className)}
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
            ref={tip}
            id={id}
            role="tooltip"
            style={{
              position: "fixed",
              left: pos.left,
              top: pos.top,
              transform: TRANSFORM[pos.side],
            }}
            className="pointer-events-none z-[60] w-max max-w-[340px] rounded-sm bg-text px-3 py-2 text-sm text-on-accent shadow-raised"
          >
            {content}
          </span>,
          document.body,
        )}
    </span>
  );
}
