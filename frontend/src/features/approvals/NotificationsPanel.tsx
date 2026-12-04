// Owner: Ebratul. In-app notifications: what a human should act on or know about, read from the incident
// history by the notification relay (GET /notifications). Unread notices are marked; reading is recorded
// with the reader's name and role. `useNotifications()` is also what a header bell would use.
import { useState } from "react";
import { Link } from "react-router-dom";
import { Bell } from "lucide-react";
import { api } from "../../api/client";
import { useRole } from "../../app/role";
import { Badge, Button, Empty, Mono, Panel, Select, Skeleton, Timestamp, cx, type Tone } from "../../ui";
import { useNotifications, useWrite, type Notice } from "../plan/api";
import { ErrorBanner } from "../plan/parts";

const LEVEL: Record<Notice["level"], { tone: Tone; label: string }> = {
  action: { tone: "sev2", label: "Action needed" },
  warning: { tone: "sev1", label: "Warning" },
  info: { tone: "neutral", label: "Info" },
};

export default function NotificationsPanel() {
  const { role } = useRole();
  const [only, setOnly] = useState<"unread" | "all">("unread");
  const inbox = useNotifications(only === "unread");
  const markRead = useWrite((ids: number[] | null) => api.post("/notifications/read", ids ? { ids } : {}));
  const unread = inbox.data?.unread.total ?? 0;
  const human = ["sre", "platform", "service_owner", "manager"].includes(role);

  return (
    <Panel
      color="sky"
      icon={Bell}
      title="Notifications"
      description={
        inbox.data
          ? `${unread} unread · from the incident history · delivered ${inbox.data.mode === "log" ? "to the log only" : "here and to the log"}`
          : undefined
      }
      actions={
        <>
          <Select
            aria-label="Show"
            className="w-36"
            value={only}
            onChange={(e) => setOnly(e.target.value as "unread" | "all")}
            options={[
              { value: "unread", label: "Unread" },
              { value: "all", label: "All" },
            ]}
          />
          <Button
            size="sm"
            onClick={() => markRead.mutate(null)}
            loading={markRead.isPending}
            disabledReason={!unread ? "Nothing unread" : human ? undefined : "Reading is recorded for a person"}
          >
            Mark all read
          </Button>
        </>
      }
      flush
    >
      <ErrorBanner title="Could not load notifications" error={inbox.error} />
      {inbox.isLoading ? (
        <Skeleton variant="rows" count={3} label="Loading notifications" />
      ) : !inbox.data?.items.length ? (
        <Empty
          title={only === "unread" ? "Nothing unread" : "No notifications yet"}
          hint="Approvals, refusals, escalations and verification results appear here as they happen."
        />
      ) : (
        <ol className="m-0 list-none divide-y divide-border p-0">
          {inbox.data.items.map((n) => (
            <NoticeRow key={n.id} n={n} canRead={human} onRead={() => markRead.mutate([n.id])} />
          ))}
        </ol>
      )}
    </Panel>
  );
}

function NoticeRow({ n, canRead, onRead }: { n: Notice; canRead: boolean; onRead: () => void }) {
  const level = LEVEL[n.level] ?? LEVEL.info;
  const unread = !n.read_at;
  return (
    <li className={cx("grid grid-cols-[minmax(0,1fr)_auto] items-start gap-x-3 gap-y-1.5 px-4 py-2.5 sm:grid-cols-[120px_minmax(0,1fr)_auto]", unread && "bg-surface")}>
      <div className="col-span-2 flex flex-col items-start gap-1 pt-0.5 sm:col-span-1">
        <Badge tone={level.tone} variant={unread ? "soft" : "outline"}>
          {level.label}
        </Badge>
      </div>
      <div className="min-w-0">
        <div className="flex flex-wrap items-baseline gap-x-2">
          {n.link ? (
            <Link
              to={n.link}
              className={cx("text-text underline-offset-2 hover:underline", unread ? "font-semibold" : "font-medium")}
            >
              {n.title}
            </Link>
          ) : (
            <span className={unread ? "font-semibold" : "font-medium"}>{n.title}</span>
          )}
          {n.incident_id && <Mono muted>{n.incident_id}</Mono>}
        </div>
        {n.body && (
          <div className="line-clamp-2 break-words text-text-2" title={n.body}>
            {n.body}
          </div>
        )}
        <div className="mt-0.5 text-sm text-text-3">
          {n.actor} · <Timestamp value={n.at} />
          {n.read_at && <> · read by {n.read_by}</>}
        </div>
      </div>
      <div className="pt-0.5">
        {unread && (
          <Button size="sm" variant="ghost" onClick={onRead} disabledReason={canRead ? undefined : "Reading is recorded for a person"}>
            Mark read
          </Button>
        )}
      </div>
    </li>
  );
}
