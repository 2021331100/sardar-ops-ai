// Owner: Ebratul. Time left on an approval request. Approval timeouts run on the wall clock (the worker
// escalates expired requests), so this one counts down against the browser's clock.
import { useEffect, useState } from "react";
import { Mono, Tooltip, formatBst, toDate } from "../../ui";

export function Countdown({ until }: { until: string }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, []);
  const left = toDate(until).getTime() - now;
  const label =
    left <= 0
      ? "Expired, escalating"
      : `${Math.floor(left / 60000)}:${String(Math.floor((left % 60000) / 1000)).padStart(2, "0")} left`;
  return (
    <Tooltip content={`Escalates at ${formatBst(until)} if nobody decides`}>
      <Mono className={left <= 0 ? "text-sev1" : left < 120000 ? "text-sev2" : undefined}>{label}</Mono>
    </Tooltip>
  );
}
