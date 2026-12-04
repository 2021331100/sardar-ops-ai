// Owner: Omi. Post-incident review (GET /incidents/{id}/review): the markdown the platform writes from the
// incident's history and trajectory, shown as written and downloadable as a .md file.
import { useQuery } from "@tanstack/react-query";
import { Banner, Button, Drawer, Skeleton } from "../../ui";

async function fetchReview(id: string): Promise<string> {
  const res = await fetch(`/api/incidents/${encodeURIComponent(id)}/review`);
  const text = await res.text();
  if (!res.ok) {
    let message = `HTTP ${res.status}`;
    try {
      message = JSON.parse(text).message ?? message;
    } catch {
      /* plain-text error body */
    }
    throw new Error(message);
  }
  return text;
}

function download(id: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/markdown" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = `${id}-review.md`;
  a.click();
  URL.revokeObjectURL(url);
}

export function ReviewDrawer({ incidentId, onClose }: { incidentId: string | null; onClose: () => void }) {
  const q = useQuery({
    queryKey: ["review", incidentId],
    queryFn: () => fetchReview(incidentId!),
    enabled: incidentId !== null,
    refetchInterval: false,
  });
  return (
    <Drawer
      open={incidentId !== null}
      onClose={onClose}
      title="Post-incident review"
      subtitle={incidentId ?? undefined}
      width={720}
      footer={
        q.data && incidentId ? (
          <Button variant="secondary" onClick={() => download(incidentId, q.data)}>
            Download .md
          </Button>
        ) : undefined
      }
    >
      {q.isLoading && <Skeleton variant="rows" count={8} label="Writing the review" />}
      {q.error && (
        <Banner tone="danger" title="Review not available">
          {(q.error as Error).message}
        </Banner>
      )}
      {q.data && (
        <pre className="overflow-auto whitespace-pre-wrap rounded-sm border border-border bg-surface-2 p-3 font-mono text-sm text-text">
          {q.data}
        </pre>
      )}
    </Drawer>
  );
}
