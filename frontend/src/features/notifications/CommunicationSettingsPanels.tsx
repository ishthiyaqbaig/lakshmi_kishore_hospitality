import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Activity, History, RefreshCw } from "lucide-react";
import { apiRequestLive } from "@/lib/api/client";
import { Card } from "@/components/ui/card";

type Settings = {
  appointment_minutes: number[];
  followup_days: number;
  maintenance_days: number;
};
type Props = { onError: (message: string) => void };
const failure = "Communication settings could not be loaded or saved.";

export function CommunicationReminderSettings({ onError }: Props) {
  const [values, setValues] = useState<Settings | null>(null);
  const [minutes, setMinutes] = useState("");
  const [notice, setNotice] = useState("");
  useEffect(() => {
    let active = true;
    apiRequestLive<Settings>("/notifications/reminders/")
      .then((r) => {
        if (active) {
          setValues(r.data);
          setMinutes(r.data.appointment_minutes.join(", "));
        }
      })
      .catch(() => {
        if (active) onError(failure);
      });
    return () => {
      active = false;
    };
  }, [onError]);
  async function save(e: FormEvent) {
    e.preventDefault();
    if (!values) return;
    const offsets = minutes.trim()
      ? minutes.split(",").map((v) => Number(v.trim()))
      : [];
    if (offsets.some((v) => !Number.isInteger(v) || v < 1 || v > 525600)) {
      onError("Enter positive whole-minute offsets separated by commas.");
      return;
    }
    try {
      const r = await apiRequestLive<Settings>("/notifications/reminders/", {
        method: "PUT",
        body: JSON.stringify({ ...values, appointment_minutes: offsets }),
      });
      setValues(r.data);
      setMinutes(r.data.appointment_minutes.join(", "));
      setNotice("Reminder settings saved.");
    } catch {
      onError(failure);
    }
  }
  if (!values) return <p role="status">Loading reminder settings…</p>;
  return (
    <Card className="space-y-4 p-5">
      <h3 className="font-semibold">Hospital reminder timing</h3>
      <p className="text-sm text-muted-foreground">
        Use approved operational timing. A value of -1 disables day-based
        reminders.
      </p>
      <form className="grid gap-3" onSubmit={save}>
        <label>
          Appointment offsets in minutes
          <input
            className="block w-full rounded-lg border border-line bg-canvas p-2"
            value={minutes}
            onChange={(e) => setMinutes(e.target.value)}
          />
        </label>
        {(["followup_days", "maintenance_days"] as const).map((key) => (
          <label key={key}>
            {key === "followup_days"
              ? "Follow-up lead days"
              : "Maintenance lead days"}
            <input
              type="number"
              min={-1}
              max={365}
              required
              className="block w-full rounded-lg border border-line bg-canvas p-2"
              value={values[key]}
              onChange={(e) =>
                setValues({ ...values, [key]: Number(e.target.value) })
              }
            />
          </label>
        ))}
        <button className="w-fit rounded-lg bg-teal px-4 py-2 text-white">
          Save reminder settings
        </button>
        {notice && <p role="status">{notice}</p>}
      </form>
    </Card>
  );
}

function readableTime(value: unknown) {
  if (!value) return "No attempts recorded";
  const date = new Date(String(value));
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString();
}

export function CommunicationConfigurationHistory({ onError }: Props) {
  const [rows, setRows] = useState<Record<string, unknown>[] | null>(null);
  const [diagnostics, setDiagnostics] = useState<Record<string, unknown> | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const load = useCallback(async () => {
    setLoading(true); setFailed(false);
    const results = await Promise.allSettled([
      apiRequestLive<Record<string, unknown>>("/notifications/configuration/diagnostics/"),
      apiRequestLive<Record<string, unknown>[]>("/notifications/configuration/history/"),
    ]);
    if (results[0].status === "fulfilled") setDiagnostics(results[0].value.data);
    if (results[1].status === "fulfilled") setRows(results[1].value.data);
    if (results.some(r => r.status === "rejected")) { setFailed(true); onError(failure); }
    setLoading(false);
  }, [onError]);
  useEffect(() => { void load(); }, [load]);
  const schedules = Array.isArray(diagnostics?.registered_schedules) ? diagnostics.registered_schedules.map(String) : null;
  const statuses = Array.isArray(diagnostics?.delivery_statuses) ? diagnostics.delivery_statuses as { status: string; count: number }[] : [];
  const health = String(diagnostics?.worker_health || "unverified");
  return <div className="com-diagnostics">
    <Card className="com-diagnostic-card">
      <div className="com-diagnostic-heading"><span className="com-diagnostic-icon"><Activity size={19} aria-hidden="true"/></span>
        <div><h3>Delivery diagnostics</h3><p>Current information reported by communication services.</p></div>
        <button type="button" className="com-refresh" disabled={loading} onClick={() => void load()}><RefreshCw size={14}/> Refresh</button>
      </div>
      {loading && !diagnostics ? <p role="status">Loading diagnostics…</p> : !diagnostics ?
        <p role="alert">Diagnostics are unavailable. Refresh to try again.</p> : <>
        <div className="com-diagnostic-stats">
          <div><span>Last delivery attempt</span><strong>{readableTime(diagnostics.last_attempt_at)}</strong></div>
          <div><span>Worker runtime health</span><strong className="com-health-label">{health.replaceAll("_", " ")}</strong></div>
        </div>
        <p className="com-diagnostic-note">Worker health is verified through System Administration monitoring. An unverified status does not confirm that workers are running.</p>
        <div className="com-diagnostic-subsection"><h4>Registered schedules</h4>
          {schedules === null ? <p>Schedule information unavailable.</p> : schedules.length ?
            <ul className="com-schedule-list">{schedules.map(s => <li key={s}>{s}</li>)}</ul> : <p>No schedules registered.</p>}
        </div>
        {statuses.length > 0 && <div className="com-diagnostic-subsection"><h4>Delivery statuses</h4>
          <div className="com-diagnostic-stats">{statuses.map(r => <div key={r.status}><span>{r.status.replaceAll("_", " ")}</span><strong>{r.count}</strong></div>)}</div>
        </div>}
      </>}
    </Card>
    <Card className="com-diagnostic-card">
      <div className="com-diagnostic-heading"><span className="com-diagnostic-icon"><History size={19} aria-hidden="true"/></span>
        <div><h3>Configuration audit history</h3><p>Recorded changes to communication settings.</p></div></div>
      {rows === null ? <p role="status">{failed ? "History unavailable. Refresh to try again." : "Loading history…"}</p> : rows.length ?
        <div className="com-history-table"><table><thead><tr><th>Action</th><th>Recorded at</th></tr></thead>
          <tbody>{rows.map((r, i) => <tr key={String(r.id || i)}><td>{String(r.action || "Configuration change")}</td>
            <td>{r.event_time ? readableTime(r.event_time) : "Unavailable"}</td></tr>)}</tbody></table></div> :
        <p className="com-diagnostic-note">No configuration changes recorded.</p>}
    </Card>
  </div>;
}
