import { useCallback, useEffect, useState } from "react";
import { apiRequest, apiUrl } from "@/lib/api/client";
import { Button } from "@/components/ui/button";

type Doc = {
  id: string;
  original_filename: string;
  status: string;
  file_size_bytes: number;
};
type Plan = {
  version: number;
  planned_date: string | null;
  reason: string;
  created_at: string;
};
type Props = {
  invoice: {
    id: string;
    status: string;
    invoice_number: string;
    invoice_date: string;
    planned_payment_date?: string | null;
  };
  documents: boolean;
  upload: boolean;
  plans: boolean;
  edit: boolean;
  refresh: () => Promise<void>;
};

export function FinancePayableSupport({
  invoice,
  documents,
  upload,
  plans,
  edit,
  refresh,
}: Props) {
  const base = "/finance/payables/" + invoice.id + "/";
  const [files, setFiles] = useState<Doc[]>([]);
  const [history, setHistory] = useState<Plan[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [ready, setReady] = useState(false);
  const load = useCallback(async () => {
    setReady(false);
    try {
      const [docs, revisions] = await Promise.all([
        documents ? apiRequest<Doc[]>(base + "documents/") : null,
        plans ? apiRequest<Plan[]>(base + "plans/") : null,
      ]);
      setFiles(docs?.data ?? []);
      setHistory(revisions?.data ?? []);
      setReady(true);
      setError("");
    } catch {
      setError(
        "Could not load invoice support records. Reload before editing.",
      );
    }
  }, [base, documents, plans]);
  useEffect(() => {
    void load();
  }, [load]);
  async function save(path: string, body: FormData | string) {
    setBusy(true);
    try {
      await apiRequest(base + path, { method: "POST", body });
      await load();
      await refresh();
    } catch (e) {
      setError(
        e instanceof Error ? e.message : "Could not save the invoice update.",
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="space-y-3 rounded border p-4">
      <h3 className="font-semibold">
        Payment plan and evidence · {invoice.invoice_number}
      </h3>
      {error && <p role="alert">{error}</p>}
      <Button disabled={busy} variant="secondary" onClick={() => void load()}>
        Refresh support records
      </Button>
      {ready && plans && (
        <>
          <p>
            Planned date ·{" "}
            {(history.length
              ? history[0].planned_date
              : invoice.planned_payment_date) || "Unscheduled"}
          </p>
          {edit &&
            ["draft", "approved", "posted", "partial", "overdue"].includes(
              invoice.status,
            ) && (
              <form
                className="flex flex-wrap items-end gap-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  const data = new FormData(e.currentTarget);
                  void save(
                    "plans/",
                    JSON.stringify({
                      version: history[0]?.version ?? 0,
                      planned_date: data.get("planned_date") || null,
                      reason: data.get("reason"),
                    }),
                  );
                }}
              >
                <label>
                  New payment date
                  <input
                    className="block rounded border p-2"
                    type="date"
                    name="planned_date"
                    min={invoice.invoice_date}
                  />
                </label>
                <label>
                  Schedule reason
                  <input
                    className="block rounded border p-2"
                    required
                    name="reason"
                    maxLength={500}
                  />
                </label>
                <Button disabled={busy}>Save schedule</Button>
                <p className="w-full text-sm">
                  A blank date clears the plan. Scheduling never sends a
                  payment.
                </p>
              </form>
            )}
          {history.map((h) => (
            <p key={h.version}>
              Revision {h.version} · {h.planned_date ?? "Unscheduled"} ·{" "}
              {h.reason}
            </p>
          ))}
        </>
      )}
      {ready && documents && (
        <>
          {upload && invoice.status === "draft" && (
            <form
              className="flex flex-wrap gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                void save("documents/", new FormData(e.currentTarget));
              }}
            >
              <label>
                Supplier invoice file
                <input
                  required
                  name="file"
                  type="file"
                  accept=".pdf,.png,.jpg,.jpeg,.docx"
                />
              </label>
              <Button disabled={busy}>Upload evidence</Button>
            </form>
          )}
          <p className="text-sm">
            PDF, PNG, JPEG or DOCX up to 10 MiB. Downloads require a clean scan.
          </p>
          {files.map((d) => (
            <div key={d.id}>
              {d.original_filename} · {d.status} · {d.file_size_bytes} bytes{" "}
              {d.status === "safe" && (
                <a
                  download
                  className="underline"
                  href={apiUrl(base + "documents/" + d.id + "/download/")}
                >
                  Download evidence
                </a>
              )}
              {upload && d.status === "quarantined" && (
                <Button
                  disabled={busy}
                  onClick={() =>
                    void save("documents/" + d.id + "/rescan/", "{}")
                  }
                >
                  Retry scan
                </Button>
              )}
            </div>
          ))}
        </>
      )}
    </section>
  );
}
