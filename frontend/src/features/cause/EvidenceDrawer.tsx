// Owner: Omi. Opens one cited evidence record from the store, exactly as stored (R2: every claim is checkable).
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import { Banner, Drawer, KeyValue, Mono, Skeleton } from "../../ui";
import { errorText, type EvidenceRecord } from "./api";

export interface OpenRef {
  kind: string;
  id: string;
  query?: string | null;
  note?: string;
}

export function EvidenceDrawer({ open, runId, onClose }: { open: OpenRef | null; runId?: string; onClose: () => void }) {
  const servable = open !== null && ["log", "span", "change"].includes(open.kind);
  const q = useQuery({
    queryKey: ["evidence", open?.kind, open?.id, runId],
    queryFn: () =>
      api.get<EvidenceRecord>(
        `/evidence/${open!.kind}/${encodeURIComponent(open!.id)}${runId ? `?run_id=${encodeURIComponent(runId)}` : ""}`,
      ),
    enabled: servable,
    refetchInterval: false,
  });
  const err = errorText(q.error);

  return (
    <Drawer open={open !== null} onClose={onClose} title={open ? `${open.kind} ${open.id}` : ""} subtitle={open?.note}>
      {open && (
        <div className="flex flex-col gap-3">
          {open.query && (
            <KeyValue items={[{ label: "Query", value: <Mono>{open.query}</Mono> }]} />
          )}
          {open.kind === "metric" && (
            <Banner tone="info" title="Metric samples are on the Impact tab">
              The series <Mono>{open.id}</Mono> is served by the observations API with its window and query.
            </Banner>
          )}
          {open.kind === "query" && !open.query && (
            <Banner tone="info" title="A query, not a record">
              This reference names the query that was run; its results are the other cited records.
            </Banner>
          )}
          {servable && q.isLoading && <Skeleton variant="rows" count={4} label="Loading the record" />}
          {err && (
            <Banner tone="danger" title="Record not found">
              {err.message}
              {err.detail && <span className="block">{err.detail}</span>}
            </Banner>
          )}
          {q.data && (
            <>
              {q.data.query && <KeyValue items={[{ label: "Store query", value: <Mono>{q.data.query}</Mono> }]} />}
              <pre className="overflow-auto rounded-sm border border-border bg-surface-2 p-3 font-mono text-sm text-text">
                {JSON.stringify(q.data.record, null, 2)}
              </pre>
            </>
          )}
        </div>
      )}
    </Drawer>
  );
}
