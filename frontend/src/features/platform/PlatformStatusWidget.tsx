// Owner: Sagor. Overview widget: is the platform itself healthy (R13 / R17).
import { usePlatformStatus } from "./usePlatformStatus";

export default function PlatformStatusWidget() {
  const { data, isError } = usePlatformStatus();
  return (
    <section className="rounded-md border border-border bg-surface">
      <h2 className="border-b border-border px-4 py-2 text-md font-semibold">Platform</h2>
      <dl className="grid grid-cols-[max-content_1fr] gap-x-6 gap-y-1 px-4 py-3">
        <dt className="text-text-2">API</dt>
        <dd className={isError ? "text-sev1" : data?.ready ? "text-ok" : "text-sev2"}>
          {isError ? "Unreachable" : data ? (data.ready ? "Ready" : "Not ready") : "Loading"}
        </dd>
        <dt className="text-text-2">Store</dt>
        <dd className="font-mono">{data?.db ?? "-"}</dd>
        <dt className="text-text-2">Instance</dt>
        <dd className="font-mono">{data?.instance ?? "-"}</dd>
      </dl>
    </section>
  );
}
