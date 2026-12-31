import { useEffect, useState } from "react";
import { apiRequestLive } from "@/lib/api/client";
import type { NotificationItem } from "./types";

export function PatientNotifications() {
  const [items, setItems] = useState<NotificationItem[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    let active = true;
    setLoading(true);
    apiRequestLive<NotificationItem[]>("/notifications/?page_size=10")
      .then((r) => {
        if (active) {
          setItems(r.data);
          setError("");
        }
      })
      .catch(() => {
        if (active) setError("Unable to load your notifications.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [revision]);
  async function read(id: string) {
    try {
      await apiRequestLive("/notifications/" + id + "/read/", {
        method: "POST",
        body: "{}",
      });
      setRevision((n) => n + 1);
    } catch {
      setError("Unable to mark notification as read.");
    }
  }
  return (
    <section className="space-y-3 rounded-xl border border-line bg-surface p-4">
      <h2 className="text-lg font-semibold">My notifications</h2>
      {loading && <p role="status">Loading…</p>}
      {error && <p role="alert">{error}</p>}
      {!loading && !error && items.length === 0 && (
        <p className="text-sm text-muted">No notifications yet.</p>
      )}
      <PatientCommunicationPreferences />
      {items.map((item) => (
        <article key={item.id} className="rounded-lg border border-line p-3">
          <strong>{item.title}</strong>
          <p>{item.message}</p>
          {!item.is_read && (
            <button onClick={() => void read(item.id)}>Mark as read</button>
          )}
        </article>
      ))}
    </section>
  );
}

type Preferences = {
  preferred_language: string;
  allow_in_app: boolean;
  email_opt_in: boolean;
  sms_opt_in: boolean;
  whatsapp_opt_in: boolean;
};
function PatientCommunicationPreferences() {
  const [prefs, setPrefs] = useState<Preferences | null>(null);
  const [message, setMessage] = useState("");
  useEffect(() => {
    let active = true;
    apiRequestLive<Preferences>("/notifications/preferences/")
      .then((r) => {
        if (active) setPrefs(r.data);
      })
      .catch(() => {
        if (active) setMessage("Unable to load communication preferences.");
      });
    return () => {
      active = false;
    };
  }, []);
  async function save() {
    if (!prefs) return;
    try {
      const r = await apiRequestLive<Preferences>(
        "/notifications/preferences/",
        { method: "PUT", body: JSON.stringify(prefs) },
      );
      setPrefs(r.data);
      setMessage("Preferences saved.");
    } catch {
      setMessage("Unable to save preferences.");
    }
  }
  return (
    <details className="rounded-lg border border-line p-3">
      <summary className="cursor-pointer font-semibold">
        Communication preferences
      </summary>
      {message && <p role="status">{message}</p>}
      {prefs && (
        <div className="space-y-2 pt-3">
          <label className="block">
            Language{" "}
            <select
              value={prefs.preferred_language}
              onChange={(e) =>
                setPrefs({ ...prefs, preferred_language: e.target.value })
              }
            >
              {[
                ["en", "English"],
                ["te", "Telugu"],
                ["hi", "Hindi"],
                ["ur", "Urdu"],
              ].map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </select>
          </label>
          {(
            [
              "allow_in_app",
              "email_opt_in",
              "sms_opt_in",
              "whatsapp_opt_in",
            ] as const
          ).map((k) => (
            <label key={k} className="block">
              <input
                type="checkbox"
                checked={prefs[k]}
                onChange={(e) => setPrefs({ ...prefs, [k]: e.target.checked })}
              />{" "}
              {k.replaceAll("_", " ")}
            </label>
          ))}
          <button onClick={() => void save()}>Save preferences</button>
        </div>
      )}
    </details>
  );
}
