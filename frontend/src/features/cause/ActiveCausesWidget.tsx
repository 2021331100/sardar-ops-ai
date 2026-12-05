// Owner: Omi. Overview widget: open incidents and what attribution decided for each, unreviewed first.
import { Link } from "react-router-dom";
import { Badge, Empty, Mono, Panel, Skeleton, Table } from "../../ui";
import { useIncidents, verdictLabel, verdictTone, type IncidentLite } from "./api";

const order = (i: IncidentLite) => (i.attribution?.review_state === "unconfirmed" ? 0 : 1);

export default function ActiveCausesWidget() {
  const incidents = useIncidents();
  const open = (incidents.data ?? [])
    .filter((i) => i.status !== "RESOLVED" && i.attribution)
    .sort((a, b) => order(a) - order(b))
    .slice(0, 5);

  return (
    <Panel title="Active causes" description="What the evidence names for each open incident" flush>
      {incidents.isLoading ? (
        <Skeleton variant="rows" count={3} label="Loading causes" />
      ) : open.length === 0 ? (
        <Empty title="No open incident has an attribution" hint="Replay a scenario to see one." />
      ) : (
        <Table
          label="Active causes"
          rows={open}
          rowKey={(i) => i.id}
          columns={[
            {
              id: "id",
              header: "Incident",
              mono: true,
              // review state sits under the ID, so the cause column keeps the width it needs
              cell: (i) => (
                <span className="flex flex-col items-start gap-1">
                  <Link className="text-accent underline" to={`/incidents/${i.id}#cause`}>
                    {i.id}
                  </Link>
                  <Badge tone={i.attribution!.review_state === "unconfirmed" ? "sev2" : "ok"}>
                    {i.attribution!.review_state}
                  </Badge>
                </span>
              ),
            },
            {
              id: "verdict",
              header: "Verdict",
              cell: (i) => <Badge tone={verdictTone[i.attribution!.verdict]}>{verdictLabel[i.attribution!.verdict]}</Badge>,
            },
            {
              id: "cause",
              header: "Cause",
              cell: (i) =>
                i.attribution!.cause ? (
                  // object on one line, field below; a long path breaks only when it is wider than the column
                  <span className="flex min-w-32 flex-col whitespace-normal [overflow-wrap:anywhere]">
                    <Mono>{i.attribution!.cause.object_ref}</Mono>
                    {i.attribution!.cause.field && (
                      <Mono muted title={i.attribution!.cause.field}>
                        {i.attribution!.cause.field}
                      </Mono>
                    )}
                  </span>
                ) : (
                  <span className="text-text-3">none proven</span>
                ),
            },
          ]}
        />
      )}
    </Panel>
  );
}
