// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import {
  ActionKindBadge,
  AutonomyBadge,
  Button,
  Checkbox,
  ConfirmDialog,
  GuardBadge,
  ROW_FLASH_MS,
  SeverityBadge,
  StatusBadge,
  Table,
  Tabs,
  Timestamp,
  Tooltip,
  actionKindColor,
  guardColor,
  type Column,
} from "../index";

afterEach(cleanup);

describe("Button", () => {
  it("does not fire onClick when a disabledReason is set, and exposes the reason", () => {
    const onClick = vi.fn();
    render(
      <Button onClick={onClick} disabledReason="Close needs a recorded verification">
        Close incident
      </Button>,
    );
    const btn = screen.getByRole("button", { name: "Close incident" });
    fireEvent.click(btn);
    expect(onClick).not.toHaveBeenCalled();
    expect(btn.getAttribute("aria-disabled")).toBe("true");
    const describedBy = btn.getAttribute("aria-describedby")!;
    expect(document.getElementById(describedBy)?.textContent).toBe("Close needs a recorded verification");
  });

  it("has a fill and an edge at rest in every variant, and a blocked one loses its colour", () => {
    render(
      <>
        <Button variant="primary">P</Button>
        <Button variant="secondary">S</Button>
        <Button variant="danger">D</Button>
        <Button variant="ghost">G</Button>
        <Button variant="secondary" disabledReason="not now">B</Button>
      </>,
    );
    for (const name of ["P", "S", "D", "G"]) {
      const cls = screen.getByRole("button", { name }).className;
      expect(cls).toMatch(/(^|\s)bg-(accent|accent-soft|sev1|surface-2)(\s|$)/);
      expect(cls).toMatch(/(^|\s)border-(accent-hover|accent-border|sev1-hover|border)(\s|$)/);
      expect(cls).toMatch(/hover:bg-/);
      expect(cls).not.toMatch(/(^|\s)bg-transparent(\s|$)/);
    }
    const blocked = screen.getByRole("button", { name: "B" }).className;
    expect(blocked).toContain("bg-surface-3");
    expect(blocked).not.toMatch(/hover:bg-/);
    expect(blocked).not.toContain("bg-accent-soft");
  });
});

describe("Keywords", () => {
  it("colours a word by what it names, and falls back to slate for an unknown one", () => {
    expect(actionKindColor("roll_back")).toBe(actionKindColor("open_revert_pr"));
    expect(actionKindColor("escalate")).toBe("plum");
    expect(actionKindColor("roll_back")).not.toBe(actionKindColor("load_shed"));
    expect(guardColor("self_heal_ownership")).toBe(guardColor("sync_window"));
    expect(guardColor("human_recency")).not.toBe(guardColor("blast_radius"));
    expect(actionKindColor("something_new")).toBe("slate");
    expect(guardColor("something_new")).toBe("slate");
    render(
      <>
        <ActionKindBadge kind="roll_back" />
        <GuardBadge guard="human_recency" />
      </>,
    );
    expect(screen.getByText("roll_back").className).toContain("bg-sec-indigo-soft");
    expect(screen.getByText("human_recency").className).toContain("text-sec-plum");
  });

  it("gives each autonomy level its own colour", () => {
    render(
      <>
        {["L0", "L1", "L2", "L3"].map((l) => (
          <AutonomyBadge key={l} level={l} />
        ))}
      </>,
    );
    const fills = ["L0", "L1", "L2", "L3"].map((l) => screen.getByText(l).parentElement!.className.match(/bg-sec-\w+-soft/)?.[0]);
    expect(new Set(fills).size).toBe(4);
  });
});

describe("ConfirmDialog", () => {
  it("refuses to confirm without a reason and passes the trimmed reason", () => {
    const onConfirm = vi.fn();
    render(<ConfirmDialog open onCancel={() => {}} onConfirm={onConfirm} title="Approve ACT-0003" confirmLabel="Approve" />);
    const approve = screen.getByRole("button", { name: "Approve" });
    fireEvent.click(approve);
    expect(onConfirm).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "  ledger team confirmed  " } });
    fireEvent.click(approve);
    expect(onConfirm).toHaveBeenCalledWith("ledger team confirmed");
  });

  it("closes on Escape", () => {
    const onCancel = vi.fn();
    render(<ConfirmDialog open onCancel={onCancel} onConfirm={() => {}} title="Kill switch" confirmLabel="Turn on" tone="danger" />);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onCancel).toHaveBeenCalled();
  });
});

describe("Badges", () => {
  it("shows unknown values verbatim instead of mapping them to a valid one", () => {
    render(<SeverityBadge severity="SEV-9" />);
    expect(screen.getByText("SEV-9")).toBeTruthy();
  });

  it("labels statuses in sentence case and keeps the raw value", () => {
    render(<StatusBadge status="AWAITING_APPROVAL" />);
    const el = screen.getByText("Awaiting approval");
    expect(el.closest("[title]")?.getAttribute("title")).toBe("AWAITING_APPROVAL");
  });
});

describe("Table", () => {
  interface Row {
    id: string;
    burn: number | null;
  }
  const rows: Row[] = [
    { id: "a", burn: 7 },
    { id: "b", burn: null },
    { id: "c", burn: 142 },
    { id: "d", burn: 0.7 },
  ];
  const columns: Column<Row>[] = [
    { id: "id", header: "ID", cell: (r) => r.id },
    { id: "burn", header: "Burn", numeric: true, sortValue: (r) => r.burn, cell: (r) => (r.burn === null ? "—" : r.burn) },
  ];
  const order = () => screen.getAllByRole("row").slice(1).map((r) => r.querySelector("td")!.textContent);

  it("sorts numerically, keeps nulls last in both directions", () => {
    render(<Table columns={columns} rows={rows} rowKey={(r) => r.id} />);
    fireEvent.click(screen.getByRole("button", { name: /Burn/ }));
    expect(order()).toEqual(["d", "a", "c", "b"]);
    fireEvent.click(screen.getByRole("button", { name: /Burn/ }));
    expect(order()).toEqual(["c", "a", "d", "b"]);
  });

  it("calls onRowClick from mouse and keyboard", () => {
    const onRowClick = vi.fn();
    render(<Table columns={columns} rows={rows} rowKey={(r) => r.id} onRowClick={onRowClick} />);
    const firstRow = screen.getAllByRole("row")[1];
    fireEvent.click(firstRow);
    fireEvent.keyDown(firstRow, { key: "Enter" });
    expect(onRowClick).toHaveBeenCalledTimes(2);
  });

  it("renders the given empty state", () => {
    render(<Table columns={columns} rows={[]} rowKey={(r) => r.id} empty="No incidents for this run." />);
    expect(screen.getByText("No incidents for this run.")).toBeTruthy();
  });

  it("scrolls the flashed row into view and highlights it for ROW_FLASH_MS, again on each new key", () => {
    vi.useFakeTimers();
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;
    const rowOf = (id: string) => screen.getByText(id).closest("tr")!;
    const { rerender } = render(<Table columns={columns} rows={rows} rowKey={(r) => r.id} flashKey="a" />);
    expect(rowOf("a").classList.contains("row-flash")).toBe(true);
    expect(rowOf("c").classList.contains("row-flash")).toBe(false);
    expect(scroll).toHaveBeenCalledTimes(1);
    act(() => vi.advanceTimersByTime(ROW_FLASH_MS - 1));
    expect(rowOf("a").classList.contains("row-flash")).toBe(true);
    act(() => vi.advanceTimersByTime(1));
    expect(rowOf("a").classList.contains("row-flash")).toBe(false);
    rerender(<Table columns={columns} rows={rows} rowKey={(r) => r.id} flashKey="c" />);
    expect(rowOf("c").classList.contains("row-flash")).toBe(true);
    expect(scroll).toHaveBeenCalledTimes(2);
    vi.useRealTimers();
  });
});

describe("Tabs", () => {
  it("fills a tab at rest and paints the selected one in its own colour", () => {
    render(
      <Tabs
        tabs={[
          { id: "a", label: "Plan", color: "indigo", content: <p>plan</p> },
          { id: "b", label: "Verify", color: "teal", content: <p>verify</p> },
        ]}
      />,
    );
    const plan = screen.getByRole("tab", { name: "Plan" });
    const verify = screen.getByRole("tab", { name: "Verify" });
    expect(plan.className).toContain("bg-sec-indigo-soft");
    expect(plan.className).toContain("border-b-sec-indigo");
    expect(verify.className).toContain("bg-surface-2");
    expect(verify.className).toContain("hover:bg-sec-teal-soft");
    fireEvent.click(verify);
    expect(screen.getByRole("tab", { name: "Verify" }).className).toContain("border-b-sec-teal");
  });

  it("opens the tab named in the URL hash and writes the hash on change", () => {
    window.history.replaceState(null, "", "#plan");
    render(
      <Tabs
        syncHash
        tabs={[
          { id: "summary", label: "Summary", content: "summary body" },
          { id: "plan", label: "Plan", content: "plan body" },
        ]}
      />,
    );
    expect(screen.getByText("plan body")).toBeTruthy();
    act(() => {
      fireEvent.click(screen.getByRole("tab", { name: "Summary" }));
    });
    expect(window.location.hash).toBe("#summary");
    expect(screen.getByText("summary body")).toBeTruthy();
  });
});

describe("Timestamp", () => {
  it("shows BST and puts UTC plus the sim-clock age in the title", () => {
    render(<Timestamp value="2026-12-03T02:01:00+06:00" now="2026-12-03T02:23:00+06:00" />);
    const el = screen.getByText("03 Dec 02:01:00 BST");
    expect(el.getAttribute("title")).toBe("2026-12-02 20:01:00 UTC · 22 min ago");
  });
});

describe("Checkbox", () => {
  it("toggles from its label and reports the new state", () => {
    const onChange = vi.fn();
    render(<Checkbox label="canary-route" hint="Exclude canary requests" onChange={onChange} />);
    const box = screen.getByRole("checkbox", { name: "canary-route" });
    fireEvent.click(screen.getByText("canary-route"));
    expect(onChange).toHaveBeenLastCalledWith(true);
    expect(box.getAttribute("aria-describedby")).toBeTruthy();
    expect(screen.getByText("Exclude canary requests").id).toBe(box.getAttribute("aria-describedby"));
  });
});

describe("Tooltip", () => {
  it("opens to the right of its anchor, centred on it, for icon-only navigation", () => {
    render(
      <Tooltip content="Incidents" side="right">
        <button type="button">i</button>
      </Tooltip>,
    );
    const anchor = screen.getByRole("button").parentElement!;
    anchor.getBoundingClientRect = () => ({ left: 10, right: 50, top: 100, bottom: 120, width: 40, height: 20 }) as DOMRect;
    fireEvent.mouseEnter(anchor);
    const tip = screen.getByText("Incidents");
    expect(tip.style.left).toBe("56px");
    expect(tip.style.top).toBe("110px");
    expect(tip.style.transform).toBe("translate(0, -50%)");
    fireEvent.mouseLeave(anchor);
    expect(screen.queryByText("Incidents")).toBeNull();
  });

  // jsdom has no layout: the anchor and the tooltip get a fixed box, the viewport is 1024px wide.
  function sized(anchorBox: Partial<DOMRect>, tipWidth: number) {
    return vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
      const box = this.getAttribute("role") === "tooltip" ? { left: 0, right: tipWidth, width: tipWidth } : anchorBox;
      return { top: 100, bottom: 120, height: 20, ...box } as DOMRect;
    });
  }

  it("opens to the left, centred on the anchor", () => {
    const spy = sized({ left: 500, right: 540, width: 40 }, 80);
    render(
      <Tooltip content="Plan" side="left">
        <button type="button">p</button>
      </Tooltip>,
    );
    fireEvent.mouseEnter(screen.getByRole("button").parentElement!);
    const tip = screen.getByText("Plan");
    expect(tip.style.left).toBe("494px");
    expect(tip.style.top).toBe("110px");
    expect(tip.style.transform).toBe("translate(-100%, -50%)");
    spy.mockRestore();
  });

  it("flips a side tooltip that has no room to the other side, and keeps it when neither side fits", () => {
    const spy = sized({ left: 900, right: 1000, width: 100 }, 120);
    render(
      <Tooltip content="Controls" side="right">
        <button type="button">c</button>
      </Tooltip>,
    );
    const anchor = screen.getByRole("button").parentElement!;
    fireEvent.mouseEnter(anchor);
    expect(screen.getByText("Controls").style.transform).toBe("translate(-100%, -50%)");
    expect(screen.getByText("Controls").style.left).toBe("894px");
    fireEvent.mouseLeave(anchor);
    spy.mockRestore();

    const wide = sized({ left: 900, right: 1000, width: 100 }, 2000);
    fireEvent.mouseEnter(anchor);
    expect(screen.getByText("Controls").style.transform).toBe("translate(0, -50%)");
    wide.mockRestore();
  });
});
