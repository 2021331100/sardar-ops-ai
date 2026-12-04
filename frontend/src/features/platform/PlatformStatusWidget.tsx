// Owner: Sagor. Overview widget: is the platform itself healthy (R13 / R17).
import { Link } from "react-router-dom";
import { Badge, KeyValue, Panel } from "../../ui";
import { usePlatformStatus } from "./usePlatformStatus";

export default function PlatformStatusWidget() {
  const { data, isError } = usePlatformStatus();
  const firing = (data?.alerts ?? []).filter((a) => a.state === "firing");
  const instances = data?.instances ?? [];
  return (
    <Panel
      title="Platform"
      actions={
        <Link to="/platform" className="text-sm text-accent hover:underline">
          Details
        </Link>
      }
    >
      <KeyValue
        items={[
          {
            label: "API",
            value: isError ? (
              <Badge tone="sev1">Unreachable</Badge>
            ) : !data ? (
              "Loading"
            ) : data.read_only ? (
              <Badge tone="sev2">Read-only</Badge>
            ) : data.ready ? (
              <Badge tone="ok">Ready</Badge>
            ) : (
              <Badge tone="sev1">Not ready</Badge>
            ),
          },
          {
            label: "Instances up",
            value: instances.length ? `${instances.filter((i) => i.up).length} of ${instances.length}` : "—",
          },
          {
            label: "Worker",
            value: data?.worker ? (data.worker.alive ? <Badge tone="ok">Alive</Badge> : <Badge tone="sev2">Not running</Badge>) : "—",
          },
          {
            label: "Alerts firing",
            value: firing.length ? (
              <span className="flex flex-wrap gap-1">
                {firing.map((a) => (
                  <Badge key={a.name} tone="sev1" mono>
                    {a.name}
                  </Badge>
                ))}
              </span>
            ) : (
              "None"
            ),
          },
        ]}
      />
    </Panel>
  );
}
