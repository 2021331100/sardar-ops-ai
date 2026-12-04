// Owner: Sagor. On-call single screen: what is burning, what is broken, what is waiting, platform state.
import ActiveCausesWidget from "../cause/ActiveCausesWidget";
import PendingApprovalsWidget from "../approvals/PendingApprovalsWidget";
import PlatformStatusWidget from "../platform/PlatformStatusWidget";
import BurnSummaryWidget from "../slo/BurnSummaryWidget";

export default function OverviewPage() {
  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-lg font-semibold">Overview</h1>
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <BurnSummaryWidget />
        <ActiveCausesWidget />
        <PendingApprovalsWidget />
        <PlatformStatusWidget />
      </div>
    </div>
  );
}
