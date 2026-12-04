import { Fragment, useEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent, type ReactNode } from "react";
import { ArrowDown, ArrowUp, ChevronRight, ChevronsUpDown } from "lucide-react";
import { cx } from "./lib/cx";
import { Empty } from "./Empty";

/** How long a flashed row stays highlighted; a step-by-step replay moves on at the same pace. */
export const ROW_FLASH_MS = 2000;

export type SortValue = string | number | boolean | Date | null | undefined;

export interface Column<T> {
  id: string;
  header: ReactNode;
  cell: (row: T) => ReactNode;
  /** Right-aligns the column and uses tabular figures. */
  numeric?: boolean;
  align?: "left" | "right" | "center";
  /** Providing this makes the column sortable. */
  sortValue?: (row: T) => SortValue;
  /** CSS width, e.g. 120 or "20%". */
  width?: number | string;
  /** Render the cell in IBM Plex Mono. */
  mono?: boolean;
}

export interface SortState {
  id: string;
  dir: "asc" | "desc";
}

export interface TableProps<T> {
  columns: Column<T>[];
  rows: T[];
  rowKey: (row: T) => string;
  onRowClick?: (row: T) => void;
  /** Shown when there are no rows. Defaults to a generic one-liner; pass a specific one. */
  empty?: ReactNode;
  defaultSort?: SortState;
  /** Scroll inside the table with a sticky header, e.g. 480. */
  maxHeight?: number | string;
  /** Adds an expand toggle per row; return null for rows with nothing to expand. */
  renderExpanded?: (row: T) => ReactNode | null;
  /** Row keys expanded on first render. */
  defaultExpanded?: string[];
  /** Highlights one row, e.g. the one open in a drawer. */
  selectedKey?: string;
  /** Scrolls this row into view and highlights it for ROW_FLASH_MS each time the key changes, e.g. the
   * step a replay just moved to. */
  flashKey?: string;
  /** Accessible name for the table. */
  label?: string;
  className?: string;
}

function toComparable(v: SortValue): number | string | null {
  if (v === null || v === undefined) return null;
  if (v instanceof Date) return v.getTime();
  if (typeof v === "boolean") return v ? 1 : 0;
  return v;
}

function compare(a: SortValue, b: SortValue): number {
  const x = toComparable(a);
  const y = toComparable(b);
  if (x === null && y === null) return 0;
  if (x === null) return 1; // nulls last regardless of direction
  if (y === null) return -1;
  if (typeof x === "number" && typeof y === "number") return x - y;
  return String(x).localeCompare(String(y), undefined, { numeric: true });
}

export function Table<T>({
  columns,
  rows,
  rowKey,
  onRowClick,
  empty,
  defaultSort,
  maxHeight,
  renderExpanded,
  defaultExpanded,
  selectedKey,
  flashKey,
  label,
  className,
}: TableProps<T>) {
  const [sort, setSort] = useState<SortState | undefined>(defaultSort);
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set(defaultExpanded));
  const [flashing, setFlashing] = useState<string | undefined>();
  const rowEls = useRef(new Map<string, HTMLTableRowElement>());

  useEffect(() => {
    if (flashKey === undefined) return;
    setFlashing(flashKey);
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    rowEls.current.get(flashKey)?.scrollIntoView?.({ block: "nearest", behavior: reduced ? "auto" : "smooth" });
    const timer = window.setTimeout(() => setFlashing(undefined), ROW_FLASH_MS);
    return () => window.clearTimeout(timer);
  }, [flashKey]);

  const sorted = useMemo(() => {
    const col = sort && columns.find((c) => c.id === sort.id);
    if (!col?.sortValue) return rows;
    const get = col.sortValue;
    const dir = sort!.dir === "asc" ? 1 : -1;
    return rows
      .map((row, i) => ({ row, i }))
      .sort((a, b) => {
        const va = get(a.row);
        const vb = get(b.row);
        if (va == null || vb == null) return compare(va, vb) || a.i - b.i; // keep nulls last in both directions
        return dir * compare(va, vb) || a.i - b.i;
      })
      .map((x) => x.row);
  }, [rows, columns, sort]);

  const toggleSort = (id: string) =>
    setSort((s) => (s?.id !== id ? { id, dir: "asc" } : s.dir === "asc" ? { id, dir: "desc" } : undefined));

  const toggleRow = (key: string) =>
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });

  const alignOf = (c: Column<T>) => c.align ?? (c.numeric ? "right" : "left");
  const alignClass = { left: "text-left", right: "text-right", center: "text-center" };
  const colCount = columns.length + (renderExpanded ? 1 : 0);

  const onRowKey = (e: KeyboardEvent<HTMLTableRowElement>, row: T) => {
    if (e.target !== e.currentTarget) return;
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      onRowClick?.(row);
    }
  };

  return (
    <div className={cx("relative min-w-0 overflow-auto", className)} style={maxHeight !== undefined ? { maxHeight } : undefined}>
      <table aria-label={label} className="w-full border-separate border-spacing-0 text-base">
        <thead>
          <tr>
            {renderExpanded && <th aria-label="Expand" className="sticky top-0 z-[1] h-11 w-10 border-b border-border bg-surface-2" />}
            {columns.map((c) => {
              const sortable = Boolean(c.sortValue);
              const active = sort?.id === c.id;
              const SortIcon = !active ? ChevronsUpDown : sort!.dir === "asc" ? ArrowUp : ArrowDown;
              return (
                <th
                  key={c.id}
                  scope="col"
                  aria-sort={active ? (sort!.dir === "asc" ? "ascending" : "descending") : undefined}
                  style={c.width !== undefined ? { width: c.width } : undefined}
                  className={cx(
                    "sticky top-0 z-[1] h-11 border-b border-border bg-surface-2 px-4 text-sm font-semibold whitespace-nowrap text-text-2",
                    alignClass[alignOf(c)],
                  )}
                >
                  {sortable ? (
                    <button
                      type="button"
                      onClick={() => toggleSort(c.id)}
                      className={cx(
                        "-mx-1.5 inline-flex items-center gap-1 rounded-badge px-1.5 py-0.5 font-semibold transition-colors duration-150 hover:bg-surface-3 hover:text-text",
                        alignOf(c) === "right" && "flex-row-reverse",
                        active && "bg-surface-3 text-text",
                      )}
                    >
                      {c.header}
                      <SortIcon size={14} aria-hidden className={active ? "text-text" : "text-text-3"} />
                    </button>
                  ) : (
                    c.header
                  )}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {sorted.length === 0 ? (
            <tr>
              <td colSpan={colCount} className="p-0">
                {typeof empty === "string" ? (
                  <div className="px-5 py-8 text-center text-text-2">{empty}</div>
                ) : (
                  (empty ?? <Empty title="No rows to show." />)
                )}
              </td>
            </tr>
          ) : (
            sorted.map((row) => {
              const key = rowKey(row);
              const detail = renderExpanded ? renderExpanded(row) : null;
              const isOpen = detail !== null && expanded.has(key);
              const clickable = Boolean(onRowClick);
              return (
                <Fragment key={key}>
                  <tr
                    ref={(el) => {
                      if (el) rowEls.current.set(key, el);
                      else rowEls.current.delete(key);
                    }}
                    onClick={clickable ? () => onRowClick!(row) : undefined}
                    onKeyDown={clickable ? (e) => onRowKey(e, row) : undefined}
                    tabIndex={clickable ? 0 : undefined}
                    aria-selected={selectedKey !== undefined ? selectedKey === key : undefined}
                    className={cx(
                      "h-[var(--row-height)] transition-colors duration-150",
                      clickable ? "cursor-pointer hover:bg-accent-soft" : "hover:bg-surface-2",
                      selectedKey === key && "bg-accent-soft hover:bg-accent-soft",
                      flashing === key && "row-flash",
                    )}
                    style={flashing === key ? ({ "--row-flash-ms": `${ROW_FLASH_MS}ms` } as CSSProperties) : undefined}
                  >
                    {renderExpanded && (
                      <td className="w-10 border-b border-border pl-2">
                        {detail !== null && (
                          <button
                            type="button"
                            aria-expanded={isOpen}
                            aria-label={isOpen ? "Collapse row" : "Expand row"}
                            onClick={(e) => {
                              e.stopPropagation();
                              toggleRow(key);
                            }}
                            className="inline-flex h-8 w-8 items-center justify-center rounded-sm border border-border bg-surface-2 text-text-2 transition-colors duration-150 hover:border-accent-border hover:bg-accent-soft hover:text-accent"
                          >
                            <ChevronRight size={16} aria-hidden className={cx("transition-transform duration-150", isOpen && "rotate-90")} />
                          </button>
                        )}
                      </td>
                    )}
                    {columns.map((c) => (
                      <td
                        key={c.id}
                        className={cx(
                          "border-b border-border px-4 py-2.5 align-middle text-text",
                          alignClass[alignOf(c)],
                          (c.numeric || c.mono) && "tabular-nums",
                          c.mono && "font-mono text-sm whitespace-nowrap",
                        )}
                      >
                        {c.cell(row)}
                      </td>
                    ))}
                  </tr>
                  {isOpen && (
                    <tr>
                      <td colSpan={colCount} className="border-b border-border bg-surface-2 px-5 py-4">
                        {detail}
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })
          )}
        </tbody>
      </table>
    </div>
  );
}
