// Owner: Sagor. Platform health page. Step 5 adds instances, worker, queue, alerts and the platform's own SLO.
import { usePlatformStatus } from "./usePlatformStatus";

export default function PlatformPage() {
  const { data } = usePlatformStatus();
  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-lg font-semibold">Platform</h1>
      <section className="rounded-md border border-border bg-surface">
        <h2 className="border-b border-border px-4 py-2 text-md font-semibold">Adapters (config/adapters.yaml)</h2>
        <table className="w-full">
          <tbody>
            {Object.entries(data?.adapters ?? {}).map(([port, adapter]) => (
              <tr key={port} className="h-8 border-b border-border last:border-0">
                <td className="px-4 text-text-2">{port}</td>
                <td className="px-4 font-mono">{adapter}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
