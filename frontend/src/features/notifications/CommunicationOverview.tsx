import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { Card } from "@/components/ui/card";
import { Activity, Send, Bell, Clock, CircleAlert, CheckCircle2 } from "lucide-react";

type Row = Record<string, unknown>;
type Props = {
  report: Row;
  openDeliveries: (status?: string) => void;
  openInbox: () => void;
};

const labels: Record<string, string> = {
  total: "Total deliveries",
  notifications: "In-app notifications",
  unread: "Unread notifications",
  scheduled: "Scheduled deliveries",
  pending: "Pending deliveries",
  sent: "Accepted by provider",
  delivered: "Delivered",
  failed: "Failed deliveries",
  configuration_required: "Configuration required",
};
const display = (value: unknown) =>
  value == null ? "Unavailable" : String(value).replaceAll("_", " ");
const rows = (value: unknown): Row[] =>
  Array.isArray(value) ? (value as Row[]) : [];

export function CommunicationOverview({
  report,
  openDeliveries,
  openInbox,
}: Props) {
  const channels = rows(report.by_channel).map((row) => ({
    name: display(row.channel),
    count: Number(row.count),
  }));
  const trend = rows(report.trend).map((row) => ({
    day: String(row.day),
    count: Number(row.count),
  }));
  const metrics = [
    "total",
    "notifications",
    "unread",
    "scheduled",
    "pending",
    "sent",
    "delivered",
    "failed",
  ];
  const priorities = [
    { key: "failed", status: "failed" },
    { key: "configuration_required", status: "blocked_provider_unavailable" },
    { key: "pending", status: "pending" },
    { key: "scheduled", status: "scheduled" },
  ];
  const empty = (
    <p className="flex min-h-40 items-center justify-center rounded-lg border border-dashed p-5 text-center text-sm text-muted-foreground">
      No deliveries in this reporting scope.
    </p>
  );
  return (
    <div className="com-overview-content">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {metrics.map((key, index) => (
          <Card key={key} className="com-metric">
            <div className="com-metric-top"><p>{labels[key]}</p>
              <span>{index === 0 ? <Activity size={17}/> : index < 3 ? <Bell size={17}/> : index < 5 ? <Clock size={17}/> :
                index === 5 ? <Send size={17}/> : index === 6 ? <CheckCircle2 size={17}/> : <CircleAlert size={17}/>}</span></div>
            <strong>
              {report[key] == null ? "—" : String(report[key])}
            </strong>
          </Card>
        ))}
      </div>
      <div className="grid gap-4 xl:grid-cols-2">
        <Card className="com-chart space-y-3 p-5">
          <h3 className="font-semibold">Delivery trend</h3>
          <p className="text-sm text-muted-foreground">
            Deliveries created during the selected reporting period.
          </p>
          {trend.length ? (
            <>
              <ResponsiveContainer width="100%" height={240}>
                <LineChart data={trend}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="day" tick={{ fontSize: 11 }} />
                  <YAxis allowDecimals={false} />
                  <Tooltip />
                  <Line
                    dataKey="count"
                    name="Deliveries"
                    stroke="#0f766e"
                    strokeWidth={2}
                  />
                </LineChart>
              </ResponsiveContainer>
              <details>
                <summary className="cursor-pointer text-sm underline">
                  View daily values
                </summary>
                {trend.map((row) => (
                  <p key={row.day} className="text-sm">
                    {row.day} · {row.count}
                  </p>
                ))}
              </details>
            </>
          ) : (
            empty
          )}
        </Card>
        <Card className="com-chart space-y-3 p-5">
          <h3 className="font-semibold">Deliveries by channel</h3>
          {channels.length ? (
            <>
              <ResponsiveContainer width="100%" height={240}>
                <BarChart data={channels} layout="vertical">
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis type="number" allowDecimals={false} />
                  <YAxis type="category" dataKey="name" width={80} />
                  <Tooltip />
                  <Bar dataKey="count" fill="#0f766e" />
                </BarChart>
              </ResponsiveContainer>
              <details>
                <summary className="cursor-pointer text-sm underline">
                  View channel values
                </summary>
                {channels.map((row) => (
                  <p key={row.name} className="text-sm">
                    {row.name} · {row.count}
                  </p>
                ))}
              </details>
            </>
          ) : (
            empty
          )}
        </Card>
        <Card className="com-chart space-y-3 p-5">
          <h3 className="font-semibold">Priority attention</h3>
          <p className="text-sm text-muted-foreground">
            Open matching delivery records for the selected scope.
          </p>
          {priorities.map(({ key, status }) => (
            <button
              key={key}
              onClick={() => openDeliveries(status)}
              className="flex w-full justify-between gap-3 rounded-lg border p-3 text-left text-sm hover:bg-accent focus-visible:ring-2"
            >
              <span>{labels[key]}</span>
              <strong>{report[key] == null ? "—" : String(report[key])}</strong>
            </button>
          ))}
        </Card>
        <Card className="com-chart space-y-3 p-5">
          <h3 className="font-semibold">Delivery outcomes</h3>
          {rows(report.by_status).length
            ? rows(report.by_status).map((row) => (
                <button
                  key={String(row.status)}
                  onClick={() => openDeliveries(String(row.status))}
                  className="flex w-full justify-between rounded-lg border p-3 text-left text-sm hover:bg-accent focus-visible:ring-2"
                >
                  <span className="capitalize">{display(row.status)}</span>
                  <strong>{String(row.count)}</strong>
                </button>
              ))
            : empty}
          <button className="text-sm underline" onClick={openInbox}>
            Open notification inbox
          </button>
        </Card>
      </div>
      <Card className="com-chart space-y-3 p-5">
        <h3 className="font-semibold">Events by category</h3>
        {rows(report.by_event).length ? (
          <ul className="grid gap-2 sm:grid-cols-2">
            {rows(report.by_event).map((row) => (
              <li
                key={String(row.event_type)}
                className="flex justify-between gap-3 rounded-lg border p-3 text-sm"
              >
                <span>{display(row.event_type)}</span>
                <strong>{String(row.count)}</strong>
              </li>
            ))}
          </ul>
        ) : (
          empty
        )}
      </Card>
    </div>
  );
}
