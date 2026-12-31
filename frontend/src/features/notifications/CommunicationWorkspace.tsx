import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { MessagesSquare, SlidersHorizontal } from "lucide-react";
import "./communications.css";

import { apiRequestLive } from "@/lib/api/client";
import {
  CommunicationReminderSettings,
  CommunicationConfigurationHistory,
} from "./CommunicationSettingsPanels";
import { CommunicationOverview } from "./CommunicationOverview";

type Row = Record<string, unknown>;

type Options = {
  events: string[];
  languages: string[][];
  channels: string[][];
  variables: string[];
  statuses: string[][];
  departments: { id: string; name: string }[];
  workspaces: string[];
  roles: string[];
};

type Page =
  | "Overview"
  | "Inbox"
  | "Templates"
  | "Announcements"
  | "Deliveries"
  | "Scheduled"
  | "Preferences"
  | "Providers"
  | "Reports"
  | "Staff history"
  | "Reminders"
  | "Configuration";

const pages: Page[] = [
  "Overview",
  "Inbox",
  "Templates",
  "Announcements",
  "Deliveries",
  "Scheduled",
  "Preferences",
  "Providers",
  "Reports",
];

const paths: Record<Page, string> = {
  Configuration: "",
  Overview: "overview/",
  Inbox: "",
  Templates: "templates/",
  Announcements: "announcements/",
  Deliveries: "dispatches/",
  Scheduled: "dispatches/",
  Preferences: "preferences/",
  Providers: "providers/",
  Reports: "overview/",
  "Staff history": "staff/history/",
  Reminders: "reminders/",
};

const input =
  "w-full rounded-lg border border-line bg-canvas px-3 py-2 text-ink";

const button =
  "rounded-lg bg-teal px-4 py-2 text-sm font-semibold text-white disabled:opacity-50";

function errorText(e: unknown) {
  return (
    (e as { error?: { message?: string } })?.error?.message ||
    "The request could not be completed."
  );
}

function text(v: unknown) {
  return v == null ? "—" : String(v);
}

async function apiRequest<T>(path: string, method = "GET", body?: unknown) {
  return apiRequestLive<T>("/notifications/" + path, {
    method,
    ...(body === undefined
      ? {}
      : {
          body: JSON.stringify(body),
          headers: { "Idempotency-Key": crypto.randomUUID() },
        }),
  });
}

export function CommunicationWorkspace({
  mode = "administration",
  allowedPages = pages,
  initialPage,
  permissions,
}: {
  mode?: "administration" | "staff" | "system";
  allowedPages?: Page[];
  initialPage?: Page;
  permissions?: readonly {
    module_code: string;
    resource_code: string;
    action: string;
  }[];
}) {
  const can = (resource: string, action: string) =>
    !permissions ||
    permissions.some(
      (p) =>
        p.module_code === "FR-COM" &&
        p.resource_code === resource &&
        p.action === action,
    );
  const announcementResource =
    mode === "staff" ? "staff_announcement" : "announcement";
  const availablePages: Page[] =
    mode === "staff"
      ? ["Announcements", "Staff history"]
      : mode === "system"
        ? ["Providers"]
        : allowedPages;
  const request = <T,>(path: string, method = "GET", body?: unknown) => {
    const scoped =
      mode === "staff"
        ? path
            .replace(/^options\//, "staff/options/")
            .replace(/^announcements\//, "staff/announcements/")
        : path;
    return apiRequest<T>(scoped, method, body);
  };
  const [tab, setTab] = useState<Page>(initialPage && availablePages.includes(initialPage) ? initialPage : availablePages[0] || "Overview");

  const [rows, setRows] = useState<Row[]>([]);

  const [object, setObject] = useState<Row>({});

  const [options, setOptions] = useState<Options | null>(null);

  const [error, setError] = useState("");

  const [notice, setNotice] = useState("");

  const [loading, setLoading] = useState(false);

  const [page, setPage] = useState(1);

  const [total, setTotal] = useState(1);

  const [filter, setFilter] = useState({
    status: "",
    channel: "",
    event_type: "",
    from: "",
    through: "",
    search: "",
  });

  const [revision, refresh] = useState(0);

  const [editing, edit] = useState(false);
  const [templateEditing, setTemplateEditing] = useState(false);

  const [form, setForm] = useState<Row>({});

  const [preview, setPreview] = useState("");

  const [detail, setDetail] = useState<unknown>(null);

  useEffect(() => {
    request<Options>("options/")
      .then((r) => setOptions(r.data))
      .catch(() => setOptions(null));
  }, [mode]);

  useEffect(() => {
    let active = true;

    setLoading(true);
    setError("");
    setRows([]);
    setObject({});
    setDetail(null);

    const q = new URLSearchParams();

    if (
      [
        "Inbox",
        "Templates",
        "Announcements",
        "Deliveries",
        "Scheduled",
        "Staff history",
      ].includes(tab)
    )
      q.set("page", String(page));

    if (
      tab === "Deliveries" ||
      tab === "Overview" ||
      tab === "Inbox" ||
      tab === "Reports"
    )
      Object.entries(filter).forEach(([k, v]) => {
        if (v) q.set(k, v);
      });

    if (tab === "Scheduled") q.set("status", "scheduled");
    if (tab === "Configuration") {
      setLoading(false);
      return;
    }
    const path = paths[tab] + (q.size ? "?" + q.toString() : "");

    request<unknown>(path)
      .then((r) => {
        if (!active) return;

        if (Array.isArray(r.data)) setRows(r.data as Row[]);
        else setObject((r.data || {}) as Row);

        setTotal(Number(r.meta?.pagination?.total_pages || 1));
      })
      .catch((e) => {
        if (active) setError(errorText(e));
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [tab, page, filter, revision]);

  function changeTab(t: Page) {
    setTab(t);
    setPage(1);
    setForm({});
    edit(false);
    setPreview("");
    setNotice("");
    setDetail(null);

    setFilter({
      status: "",
      channel: "",
      event_type: "",
      from: "",
      through: "",
      search: "",
    });
  }

  async function action(path: string, method: string, data?: unknown) {
    setError("");
    setNotice("");

    try {
      const r = await request<unknown>(path, method, data);

      setNotice("Saved successfully.");
      refresh((n) => n + 1);
      return r.data;
    } catch (e) {
      setError(errorText(e));
      return undefined;
    }
  }

  function openTemplate(row?: Row) {
    setTemplateEditing(Boolean(row));
    setForm(
      row
        ? { ...row }
        : {
            template_code: "",
            event_type: "",
            language: "en",
            channel: "in_app",
            subject_template: "",
            body_template: "",
            is_active: true,
          },
    );

    edit(true);
    setPreview("");
  }

  const field = (key: string, value: unknown) => {
    setForm((f) => ({ ...f, [key]: value }));
    if (tab === "Templates") setPreview("");
  };

  const select = (key: string, values: string[][], disabled = false) => (
    <select
      className={input}
      value={text(form[key]) === "—" ? "" : text(form[key])}
      onChange={(e) => field(key, e.target.value)}
      required disabled={disabled}
    >
      <option value="">Select</option>
      {values.map(([v, l]) => (
        <option key={v} value={v}>
          {l}
        </option>
      ))}
    </select>
  );

  const formField = (label: string, control: ReactNode) => (
    <label className="com-form-field">
      <span>{label}</span>
      {control}
    </label>
  );

  const saveTemplate = async (e: FormEvent) => {
    e.preventDefault();

    const {
      template_code,
      event_type,
      language,
      channel,
      subject_template,
      body_template,
      is_active,
    } = form;

    if (
      (await action("templates/", "POST", {
        template_code,
        event_type,
        language,
        channel,
        subject_template,
        body_template,
        is_active,
      })) !== undefined
    )
      edit(false);
  };

  const vars = [
    ...new Set(
      (
        (text(form.subject_template) + " " + text(form.body_template)).match(
          /\{[A-Za-z0-9_]+\}/g,
        ) || []
      ).map((v) => v.slice(1, -1)),
    ),
  ];

  async function renderPreview() {
    try {
      const r = await request<{ subject: string; body: string }>(
        "templates/preview/",
        "POST",
        {
          channel: form.channel,
          subject_template: form.subject_template,
          body_template: form.body_template,

          context: Object.fromEntries(
            vars.map((v) => [v, form["var_" + v] || ""]),
          ),
        },
      );

      setPreview(r.data.subject + "\n" + r.data.body);
      setError("");
    } catch (e) {
      setError(errorText(e));
    }
  }

  async function exportReport() {
    try {
      const query = new URLSearchParams(
        Object.entries(filter).filter(([, value]) => !!value),
      );
      const response = await request<{ fields: string[]; rows: Row[] }>(
        "reports/export/?" + query,
        "POST",
      );
      const { fields, rows } = response.data;
      const escape = (value: unknown) => {
        const raw = value == null ? "" : String(value);
        const safe = /^[=+@\-\t\r]/.test(raw) ? "'" + raw : raw;
        return '"' + safe.replaceAll('"', '""') + '"';
      };
      const csv = [
        fields.map(escape).join(","),
        ...rows.map((row) => fields.map((key) => escape(row[key])).join(",")),
      ].join("\n");
      const url = URL.createObjectURL(
        new Blob([csv], { type: "text/csv;charset=utf-8" }),
      );
      const link = document.createElement("a");
      link.href = url;
      link.download = "communication-report.csv";
      link.click();
      URL.revokeObjectURL(url);
      setNotice("Report exported.");
    } catch (e) {
      setError(errorText(e));
    }
  }

  async function showDetail(path: string) {
    try {
      setDetail((await request(path)).data);
      setError("");
    } catch (e) {
      setError(errorText(e));
    }
  }

  return (
    <main className="com-workspace">
      <header className="com-heading">
        <span className="com-heading-icon"><MessagesSquare size={22} aria-hidden="true"/></span>
        <div><p className="com-eyebrow">Communication management</p>
          <h2>{mode === "staff" ? "Staff communications" : mode === "system" ? "Communication configuration" : "Communications"}</h2>
          <p className="com-description">{mode === "staff" ? "Manage staff announcements and scheduled reminders." :
            "Monitor delivery performance and manage communication settings."}</p>
        </div>
      </header>
      <nav className="com-navigation" aria-label="Communication sections">
        {availablePages.length > 1 && availablePages.map(t => <button key={t} type="button" onClick={() => changeTab(t)}
          aria-current={tab === t ? "page" : undefined}>{t}</button>)}
      </nav>

      {error && (
        <p role="alert" className="rounded-lg bg-red-100 p-3 text-red-900">
          {error}
        </p>
      )}

      {notice && (
        <p role="status" className="text-sm text-teal">
          {notice}
        </p>
      )}

      <section className={tab === "Overview" ? "com-overview" : "com-section"}>
        {tab !== "Overview" && <div className="com-section-heading"><h2>{tab}</h2></div>}

        {(tab === "Overview" || tab === "Deliveries" || tab === "Reports") && (
          <details className="com-filters" open={tab === "Overview" ? undefined : true} key={tab}>
            <summary><SlidersHorizontal size={16} aria-hidden="true"/> <span>Reporting filters</span>
              <small>{Object.values(filter).some(Boolean) ? "Filters active" : "All records"}</small></summary>
            <div className="com-filter-fields grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {(
                [
                  "status",
                  "channel",
                  "event_type",
                  "from",
                  "through",
                  "search",
                ] as const
              ).map((k) =>
                formField(
                  ({status: "Status", channel: "Channel", event_type: "Event type", from: "From date", through: "Through date", search: "Search"} as const)[k],
                  k === "status" || k === "channel" ? (
                    <select
                      className={input}
                      value={filter[k]}
                      onChange={(e) => {
                        setPage(1);
                        setFilter((f) => ({ ...f, [k]: e.target.value }));
                      }}
                    >
                      <option value="">All</option>
                      {(k === "status"
                        ? options?.statuses
                        : options?.channels
                      )?.map(([value, label]) => (
                        <option key={value} value={value}>
                          {label}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      className={input}
                      type={k === "from" || k === "through" ? "date" : "text"}
                      list={
                        k === "event_type" ? "communication-events" : undefined
                      }
                      value={filter[k]}
                      onChange={(e) => {
                        setPage(1);
                        setFilter((f) => ({ ...f, [k]: e.target.value }));
                      }}
                    />
                  ),
                ),
              )}
              <datalist id="communication-events">
                {options?.events.map((event) => (
                  <option key={event} value={event} />
                ))}
              </datalist>
            </div>
            <button
              className="rounded-lg border border-line px-3 py-2 text-sm text-ink hover:bg-accent"
              onClick={() => {
                setPage(1);
                setFilter({
                  status: "",
                  channel: "",
                  event_type: "",
                  from: "",
                  through: "",
                  search: "",
                });
              }}
            >
              Clear filters
            </button>
          </details>
        )}

        {tab === "Inbox" &&
          formField(
            "Search inbox",
            <input
              className={input}
              value={filter.search}
              onChange={(e) => {
                setPage(1);
                setFilter((f) => ({ ...f, search: e.target.value }));
              }}
            />,
          )}
        {tab === "Reports" && (
          <div className="space-y-3">
            <p className="text-sm text-muted">
              Scoped delivery reporting. Exports exclude message content and
              recipient destinations.
            </p>
            <p>
              Retries: {text(object.retry_count)} · Average delivery seconds:{" "}
              {text(object.average_delivery_seconds)}
            </p>
            {["attempt_outcomes", "template_usage"].map((key) => (
              <section key={key}>
                <h3 className="font-semibold capitalize">
                  {key.replaceAll("_", " ")}
                </h3>
                {(Array.isArray(object[key]) ? (object[key] as Row[]) : []).map(
                  (row, index) => (
                    <p key={index} className="text-sm text-muted">
                      {Object.entries(row)
                        .map(([k, v]) => k + ": " + text(v))
                        .join(" · ")}
                    </p>
                  ),
                )}
              </section>
            ))}
            <button className={button} onClick={exportReport}>
              Export report
            </button>
          </div>
        )}
        {loading ? (
          <p role="status">Loading…</p>
        ) : (
          <>
            {tab === "Reminders" && (
              <CommunicationReminderSettings onError={setError} />
            )}
            {(mode === "system" || tab === "Configuration") && (
              <CommunicationConfigurationHistory onError={setError} />
            )}
            {tab === "Overview" && (
              <CommunicationOverview
                report={object}
                openDeliveries={(status) => {
                  setTab("Deliveries");
                  setPage(1);
                  setFilter({
                    status: status || "",
                    channel: "",
                    event_type: "",
                    from: filter.from,
                    through: filter.through,
                    search: "",
                  });
                }}
                openInbox={() => changeTab("Inbox")}
              />
            )}

            {tab === "Announcements" &&
              !editing &&
              can(announcementResource, "create") && (
                <button
                  className={button}
                  onClick={() => {
                    setForm({
                      title: "",
                      message: "",
                      language: "en",
                      priority: "normal",
                      target_workspace_slug: mode === "staff" ? "hrms" : "",
                    });
                    edit(true);
                  }}
                >
                  Create draft
                </button>
              )}

            {tab === "Announcements" && editing && (
              <form
                className="grid gap-3"
                onSubmit={async (e) => {
                  e.preventDefault();

                  const data = {
                    title: form.title,
                    message: form.message,
                    language: form.language,
                    priority: form.priority,

                    target_workspace_slug:
                      mode === "staff"
                        ? "hrms"
                        : form.target_workspace_slug || "",
                    target_department_id: form.target_department_id || null,

                    target_role_codes: form.target_role_codes || [],
                    expires_at: form.expires_at || null,
                  };

                  if (
                    (await action(
                      form.id
                        ? "announcements/" + form.id + "/draft/"
                        : "announcements/drafts/",
                      form.id ? "PUT" : "POST",
                      data,
                    )) !== undefined
                  )
                    edit(false);
                }}
              >
                {formField(
                  "Title",
                  <input
                    required
                    className={input}
                    value={String(form.title || "")}
                    onChange={(e) => field("title", e.target.value)}
                  />,
                )}

                {formField(
                  "Message",
                  <textarea
                    required
                    className={input}
                    value={String(form.message || "")}
                    onChange={(e) => field("message", e.target.value)}
                  />,
                )}

                {formField(
                  "Language",
                  select("language", options?.languages || []),
                )}

                <p className="text-xs text-muted">Preview</p>
                <div className="rounded-lg border border-line p-3">
                  <strong>{String(form.title || "")}</strong>
                  <p>{String(form.message || "")}</p>
                </div>

                {formField(
                  "Priority",
                  select("priority", [
                    ["normal", "Normal"],
                    ["high", "High"],
                    ["urgent", "Urgent"],
                  ]),
                )}

                {mode !== "staff" &&
                  formField(
                    "Workspace",
                    <select
                      className={input}
                      value={String(form.target_workspace_slug || "")}
                      onChange={(e) =>
                        field("target_workspace_slug", e.target.value)
                      }
                    >
                      <option value="">All staff</option>
                      {options?.workspaces.map((v) => (
                        <option key={v}>{v}</option>
                      ))}
                    </select>,
                  )}
                {formField(
                  "Department",
                  <select
                    className={input}
                    value={String(form.target_department_id || "")}
                    onChange={(e) =>
                      field("target_department_id", e.target.value)
                    }
                  >
                    <option value="">All authorized departments</option>
                    {options?.departments.map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.name}
                      </option>
                    ))}
                  </select>,
                )}
                {mode !== "staff" &&
                  formField(
                    "Roles",
                    <select
                      multiple
                      className={input}
                      value={
                        Array.isArray(form.target_role_codes)
                          ? (form.target_role_codes as string[])
                          : []
                      }
                      onChange={(e) =>
                        field(
                          "target_role_codes",
                          Array.from(e.target.selectedOptions, (o) => o.value),
                        )
                      }
                    >
                      {options?.roles.map((v) => (
                        <option key={v}>{v}</option>
                      ))}
                    </select>,
                  )}
                {formField(
                  "Expiry (optional)",
                  <input
                    className={input}
                    type="datetime-local"
                    value={String(form.expires_at || "")}
                    onChange={(e) => field("expires_at", e.target.value)}
                  />,
                )}

                <div className="flex gap-3">
                  <button className={button}>Save draft</button>
                  <button type="button" onClick={() => edit(false)}>
                    Cancel
                  </button>
                </div>
              </form>
            )}

            {tab === "Scheduled" && !editing && (
              <button
                className={button}
                onClick={() => {
                  setForm({
                    channel: "email",
                    event_type: "",
                    template_code: "",
                    recipient_user_id: "",
                    scheduled_at: "",
                    event_key: crypto.randomUUID(),
                  });
                  edit(true);
                }}
              >
                Schedule external delivery
              </button>
            )}
            {tab === "Scheduled" && editing && (
              <form
                className="grid gap-3"
                onSubmit={async (e) => {
                  e.preventDefault();
                  const context = Object.fromEntries(
                    (options?.variables || [])
                      .filter((k) => form["ctx_" + k])
                      .map((k) => [k, form["ctx_" + k]]),
                  );
                  const result = await action("dispatches/", "POST", {
                    event_type: form.event_type,
                    event_key: form.event_key,
                    channel: form.channel,
                    template_code: form.template_code,
                    recipient_user_id: form.recipient_user_id,
                    scheduled_at: new Date(
                      String(form.scheduled_at),
                    ).toISOString(),
                    context,
                  });
                  if (result !== undefined) edit(false);
                }}
              >
                {formField(
                  "Event",
                  select(
                    "event_type",
                    (options?.events || []).map((v) => [v, v]),
                  ),
                )}
                {formField(
                  "Channel",
                  select("channel", [
                    ["email", "Email"],
                    ["sms", "SMS"],
                    ["whatsapp", "WhatsApp"],
                  ]),
                )}
                {formField(
                  "Recipient user ID",
                  <input
                    required
                    className={input}
                    value={String(form.recipient_user_id || "")}
                    onChange={(e) => field("recipient_user_id", e.target.value)}
                  />,
                )}
                {formField(
                  "Approved template code",
                  <input
                    required
                    className={input}
                    value={String(form.template_code || "")}
                    onChange={(e) => field("template_code", e.target.value)}
                  />,
                )}
                {formField(
                  "Send after",
                  <input
                    required
                    type="datetime-local"
                    className={input}
                    value={String(form.scheduled_at || "")}
                    onChange={(e) => field("scheduled_at", e.target.value)}
                  />,
                )}
                <details>
                  <summary>Template variables</summary>
                  {options?.variables.map((k) => (
                    <div key={k}>
                      {formField(
                        k,
                        <input
                          className={input}
                          value={String(form["ctx_" + k] || "")}
                          onChange={(e) => field("ctx_" + k, e.target.value)}
                        />,
                      )}
                    </div>
                  ))}
                </details>
                <div className="flex gap-3">
                  <button className={button}>Schedule</button>
                  <button type="button" onClick={() => edit(false)}>
                    Cancel
                  </button>
                </div>
              </form>
            )}
            {tab === "Templates" && !editing && can("template", "configure") && (
              <button className={button} onClick={() => openTemplate()}>
                Create template
              </button>
            )}

            {tab === "Templates" && editing && (
              <form onSubmit={saveTemplate} className="com-template-form">
                <div className="com-template-intro"><h3>{templateEditing ? "Edit template" : "Create template"}</h3>
                  <p>{templateEditing ? "This updates the selected language and channel version. Create a separate template for another variant." :
                    "Choose the template identity, then enter the message for the selected language."}</p></div>
                <div className="com-template-fields">
                  {formField("Template code", <input className={input} required disabled={templateEditing} maxLength={80}
                    value={String(form.template_code || "")} onChange={e => field("template_code", e.target.value.toUpperCase())}/>)}
                  {formField("Event", select("event_type", (options?.events || []).map(v => [v, v]), templateEditing))}
                  {formField("Language", select("language", options?.languages || [], templateEditing))}
                  {formField("Channel", select("channel", options?.channels || [], templateEditing))}
                </div>
                <div className="com-template-message">
                  {formField("Subject", <input className={input} required maxLength={160}
                    value={String(form.subject_template || "")} onChange={e => field("subject_template", e.target.value)}/>)}
                  {formField("Body", <textarea className={input} required maxLength={1000} rows={5}
                    value={String(form.body_template || "")} onChange={e => field("body_template", e.target.value)}/>)}
                  <p className="text-xs text-muted">Use approved placeholders only. {options?.variables.map(v => "{" + v + "}").join(" · ")}</p>
                </div>

                <label>
                  <input
                    type="checkbox"
                    checked={Boolean(form.is_active)}
                    onChange={(e) => field("is_active", e.target.checked)}
                  />{" "}
                  Active
                </label>

                {vars.map((v) =>
                  formField(
                    "Preview value for " + v,
                    <input
                      className={input}
                      value={String(form["var_" + v] || "")}
                      onChange={(e) => field("var_" + v, e.target.value)}
                    />,
                  ),
                )}

                <div className="flex flex-wrap gap-2">
                  <button className={button} type="submit">Save template</button>
                  <button type="button" onClick={renderPreview}>
                    Preview
                  </button>
                  <button type="button" onClick={() => edit(false)}>
                    Cancel
                  </button>
                </div>

                {preview && (
                  <pre className="whitespace-pre-wrap">{preview}</pre>
                )}
              </form>
            )}

            {tab === "Preferences" && (
              <form
                onSubmit={async (e) => {
                  e.preventDefault();
                  await action("preferences/", "PUT", { ...object, ...form });
                }}
                className="space-y-3"
              >
                {formField(
                  "Preferred language",
                  <select
                    className={input}
                    value={String(
                      form.preferred_language ||
                        object.preferred_language ||
                        "en",
                    )}
                    onChange={(e) =>
                      setForm({
                        ...object,
                        ...form,
                        preferred_language: e.target.value,
                      })
                    }
                  >
                    {(
                      options?.languages || [
                        ["en", "English"],
                        ["te", "Telugu"],
                        ["hi", "Hindi"],
                        ["ur", "Urdu"],
                      ]
                    ).map(([v, l]) => (
                      <option key={v} value={v}>
                        {l}
                      </option>
                    ))}
                  </select>,
                )}

                {[
                  "allow_in_app",
                  "allow_sms",
                  "allow_email",
                  "allow_whatsapp",
                  "email_opt_in",
                  "sms_opt_in",
                  "whatsapp_opt_in",
                ].map((k) => (
                  <label key={k} className="block">
                    <input
                      type="checkbox"
                      checked={Boolean(form[k] ?? object[k])}
                      onChange={(e) =>
                        setForm({ ...object, ...form, [k]: e.target.checked })
                      }
                    />{" "}
                    {k.replaceAll("_", " ")}
                  </label>
                ))}

                <button className={button}>Save preferences</button>
              </form>
            )}

            {tab === "Providers" && (
              <p className="text-sm text-muted">
                Provider credentials are managed securely through deployment
                configuration.
              </p>
            )}

            {!["Overview", "Preferences", "Reminders"].includes(tab) &&
              rows.length === 0 && (
                <p className="text-sm text-muted">No records available.</p>
              )}

            {tab !== "Overview" &&
              tab !== "Preferences" &&
              tab !== "Reminders" &&
              rows.map((r, i) => (
                <article
                  key={String(r.id || r.channel || i)}
                  className="space-y-2 rounded-xl border border-line p-4"
                >
                  <p className="font-semibold text-ink">
                    {text(
                      r.title ||
                        r.template_code ||
                        r.dispatch_number ||
                        r.provider ||
                        r.channel,
                    )}
                  </p>

                  <p className="text-sm text-muted">
                    {[r.event_type, r.status, r.language, r.channel]
                      .filter(Boolean)
                      .map(text)
                      .join(" · ")}
                  </p>

                  {tab === "Providers" && (
                    <div className="space-y-2">
                      <p>
                        {r.configured ? "Configured" : "Configuration required"}{" "}
                        · {r.enabled ? "Enabled" : "Disabled"}
                      </p>
                      <button
                        disabled={!r.configured && !r.enabled}
                        className={button}
                        onClick={() =>
                          void action("providers/", "PUT", {
                            channel: r.channel,
                            enabled: !r.enabled,
                          })
                        }
                      >
                        {r.enabled ? "Disable channel" : "Enable channel"}
                      </button>
                    </div>
                  )}

                  {tab === "Templates" && (
                    <div className="flex gap-3">
                      {can("template", "configure") && <button onClick={() => openTemplate(r)}>Edit</button>}
                      <button
                        onClick={() =>
                          showDetail("templates/" + r.id + "/history/")
                        }
                      >
                        Version history
                      </button>
                    </div>
                  )}

                  {(tab === "Deliveries" || tab === "Scheduled") && (
                    <div className="flex gap-3">
                      <button
                        onClick={() => showDetail("dispatches/" + r.id + "/")}
                      >
                        Details
                      </button>

                      {can("dispatch", "update") &&
                        ["failed", "blocked_provider_unavailable"].includes(
                          String(r.status),
                        ) && (
                          <button
                            onClick={() =>
                              action(
                                "dispatches/" + r.id + "/retry/",
                                "POST",
                                {},
                              )
                            }
                          >
                            Retry
                          </button>
                        )}

                      {can("dispatch", "update") &&
                        ["pending", "scheduled"].includes(String(r.status)) && (
                          <button
                            onClick={() =>
                              action("dispatches/" + r.id + "/", "DELETE")
                            }
                          >
                            Cancel
                          </button>
                        )}
                    </div>
                  )}

                  {tab === "Staff history" && (
                    <p className="text-sm text-muted">{text(r.message)}</p>
                  )}

                  {tab === "Inbox" && (
                    <>
                      <p>{text(r.message)}</p>
                      {!r.is_read && (
                        <button
                          onClick={() => action(r.id + "/read/", "POST", {})}
                        >
                          Mark read
                        </button>
                      )}
                    </>
                  )}

                  {tab === "Announcements" && (
                    <>
                      <p>{text(r.message)}</p>
                      <div className="flex flex-wrap gap-3">
                        <button
                          onClick={() =>
                            showDetail("announcements/" + r.id + "/history/")
                          }
                        >
                          History
                        </button>

                        {can(announcementResource, "update") &&
                          ["draft", "scheduled"].includes(String(r.status)) && (
                            <button
                              onClick={() => {
                                setForm({
                                  ...r,
                                  target_department_id: r.target_department,
                                });
                                edit(true);
                              }}
                            >
                              Edit
                            </button>
                          )}

                        {(["draft", "scheduled"].includes(String(r.status)) &&
                        can(announcementResource, "create")
                          ? ["publish"]
                          : []
                        )
                          .concat(
                            r.status === "draft" &&
                              can(announcementResource, "update")
                              ? ["schedule"]
                              : [],

                            ["scheduled", "published"].includes(
                              String(r.status),
                            ) && can(announcementResource, "update")
                              ? ["withdraw"]
                              : [],

                            ["draft", "withdrawn", "expired"].includes(
                              String(r.status),
                            ) && can(announcementResource, "update")
                              ? ["archive"]
                              : [],
                          )
                          .map((a) => (
                            <button
                              key={a}
                              onClick={() => {
                                const when =
                                  a === "schedule"
                                    ? window.prompt(
                                        "Publication time (ISO date and time)",
                                      )
                                    : undefined;

                                if (a === "schedule" && !when) return;

                                void action(
                                  "announcements/" + r.id + "/transition/",
                                  "POST",
                                  { action: a, scheduled_for: when },
                                );
                              }}
                            >
                              {a}
                            </button>
                          ))}
                      </div>
                    </>
                  )}
                </article>
              ))}

            {tab === "Inbox" && (
              <button
                className={button}
                onClick={() => action("read-all/", "POST", {})}
              >
                Mark all read
              </button>
            )}

            {[
              "Inbox",
              "Templates",
              "Announcements",
              "Deliveries",
              "Scheduled",
              "Staff history",
            ].includes(tab) && (
              <div className="flex items-center gap-4">
                <button disabled={page <= 1} onClick={() => setPage(page - 1)}>
                  Previous
                </button>
                <span>
                  {page} / {total}
                </span>
                <button
                  disabled={page >= total}
                  onClick={() => setPage(page + 1)}
                >
                  Next
                </button>
              </div>
            )}

            {detail !== null && (
              <div className="rounded-lg border border-line p-3">
                <button onClick={() => setDetail(null)}>Close details</button>
                <pre className="overflow-auto whitespace-pre-wrap text-xs">
                  {JSON.stringify(detail, null, 2)}
                </pre>
              </div>
            )}
          </>
        )}
      </section>
    </main>
  );
}
