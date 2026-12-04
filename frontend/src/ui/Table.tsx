import { Fragment, useMemo, useState, type KeyboardEvent, type ReactNode } from "react";
import { ArrowDown, ArrowUp, ChevronRight, ChevronsUpDown } from "lucide-react";
import { cx } from "./lib/cx";
import { Empty } from "./Empty";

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
  label,
  className,
}: TableProps<T>) {
  const [sort, setSort] = useState<SortState | undefined>(defaultSort);
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set(defaultExpanded));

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
    <div className={cx("min-w-0 overflow-auto", className)} style={maxHeight !== undefined ? { maxHeight } : undefined}>
      <table aria-label={label} className="w-full border-separate border-spacing-0 text-base">
        <thead>
          <tr>
            {renderExpanded && <th aria-label="Expand" className="sticky top-0 z-[1] h-8 w-8 border-b border-border bg-surface-2" />}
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
                    "sticky top-0 z-[1] h-8 border-b border-border bg-surface-2 px-3 text-sm font-semibold uppercase tracking-[0.04em] whitespace-nowrap text-text-3",
                    alignClass[alignOf(c)],
                  )}
                >
                  {sortable ? (
                    <button
                      type="button"
                      onClick={() => toggleSort(c.id)}
                      className={cx(
                        "inline-flex items-center gap-1 font-semibold uppercase tracking-[0.04em] hover:text-text",
                        alignOf(c) === "right" && "flex-row-reverse",
                        active && "text-text",
                      )}
                    >
                      {c.header}
                      <SortIcon size={12} aria-hidden className={active ? "text-text" : "text-text-3"} />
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
                  <div className="px-4 py-6 text-center text-text-2">{empty}</div>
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
                    onClick={clickable ? () => onRowClick!(row) : undefined}
                    onKeyDown={clickable ? (e) => onRowKey(e, row) : undefined}
                    tabIndex={clickable ? 0 : undefined}
                    aria-selected={selectedKey !== undefined ? selectedKey === key : undefined}
                    className={cx(
                      "h-[34px] hover:bg-surface-2",
                      clickable && "cursor-pointer",
                      selectedKey === key && "bg-accent-soft hover:bg-accent-soft",
                    )}
                  >
                    {renderExpanded && (
                      <td className="w-8 border-b border-border pl-2">
                        {detail !== null && (
                          <button
                            type="button"
                            aria-expanded={isOpen}
                            aria-label={isOpen ? "Collapse row" : "Expand row"}
                            onClick={(e) => {
                              e.stopPropagation();
                              toggleRow(key);
                            }}
                            className="inline-flex h-6 w-6 items-center justify-center rounded-sm text-text-2 hover:bg-surface-2 hover:text-text"
                          >
                            <ChevronRight size={14} aria-hidden className={cx(isOpen && "rotate-90")} />
                          </button>
                        )}
                      </td>
                    )}
                    {columns.map((c) => (
                      <td
                        key={c.id}
                        className={cx(
                          "border-b border-border px-3 py-1.5 align-middle text-text",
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
                      <td colSpan={colCount} className="border-b border-border bg-bg px-4 py-3">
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
