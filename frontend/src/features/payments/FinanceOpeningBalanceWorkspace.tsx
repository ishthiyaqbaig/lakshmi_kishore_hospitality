import { useEffect, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiRequest } from "@/lib/api/client";

type Account = {
  id: string;
  code: string;
  name: string;
  account_type: string;
  is_active: boolean;
  is_postable: boolean;
};
type Period = {
  id: string;
  name: string;
  starts_on: string;
  ends_on: string;
  status: string;
};
type Line = {
  account_id: string;
  debit: string;
  credit: string;
  description: string;
};
type Page<T> = T[] | { results?: T[] };
const rows = <T,>(value: Page<T>) =>
  Array.isArray(value) ? value : (value.results ?? []);

export function FinanceOpeningBalanceWorkspace({
  canCreate,
}: {
  canCreate: boolean;
}) {
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [periods, setPeriods] = useState<Period[]>([]);
  const [periodId, setPeriodId] = useState("");
  const [entryNumber, setEntryNumber] = useState("");
  const [description, setDescription] = useState("Opening balances");
  const [lines, setLines] = useState<Line[]>([
    { account_id: "", debit: "", credit: "", description: "" },
    { account_id: "", debit: "", credit: "", description: "" },
  ]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    void Promise.all([
      apiRequest<Page<Account>>(
        "/finance/accounts/?is_active=true&page_size=500",
      ),
      apiRequest<Page<Period>>("/finance/periods/?status=open&page_size=100"),
    ])
      .then(([accountResponse, periodResponse]) => {
        if (!active) return;
        setAccounts(
          rows(accountResponse.data).filter(
            (a) => a.is_active && a.is_postable,
          ),
        );
        const openPeriods = rows(periodResponse.data).filter(
          (p) => p.status === "open",
        );
        setPeriods(openPeriods);
        if (openPeriods[0]) setPeriodId(openPeriods[0].id);
      })
      .catch(() => {
        if (active)
          setError(
            "Could not load Finance accounts and open periods. Check view permissions.",
          );
      });
    return () => {
      active = false;
    };
  }, []);

  function updateLine(index: number, key: keyof Line, value: string) {
    setLines((current) =>
      current.map((line, i) =>
        i === index ? { ...line, [key]: value } : line,
      ),
    );
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const response = await apiRequest<{
        entry_number: string;
        status: string;
      }>("/finance/opening-balances/submit/", {
        method: "POST",
        body: JSON.stringify({
          period_id: periodId,
          entry_number: entryNumber.trim(),
          description: description.trim(),
          lines: lines.map((line) => ({
            ...line,
            debit: line.debit || "0.00",
            credit: line.credit || "0.00",
          })),
        }),
      });
      setMessage(
        `Opening balance journal ${response.data.entry_number} submitted for independent approval (${response.data.status}).`,
      );
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : "Opening balance submission failed.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="space-y-4">
      <div>
        <h3 className="font-semibold">Opening balances</h3>
        <p className="mt-1 text-sm text-muted">
          Enter the approved opening balances as one balanced journal. Select
          the opening equity or retained earnings account explicitly. Submission
          uses the standard independent journal approval and posting workflow.
        </p>
      </div>
      {!canCreate && (
        <p className="text-sm text-amber-800">
          Journal create permission is required to submit opening balances.
        </p>
      )}
      {error && (
        <p role="alert" className="text-sm text-red-700">
          {error}
        </p>
      )}
      {message && (
        <p role="status" className="text-sm text-green-800">
          {message}
        </p>
      )}
      {canCreate && (
        <form className="space-y-3" onSubmit={(event) => void submit(event)}>
          <div className="grid gap-3 md:grid-cols-3">
            <label className="text-sm">
              Open period
              <select
                className="mt-1 w-full rounded border p-2"
                value={periodId}
                onChange={(e) => setPeriodId(e.target.value)}
                required
              >
                <option value="">Select period</option>
                {periods.map((period) => (
                  <option key={period.id} value={period.id}>
                    {period.name} · {period.starts_on}
                  </option>
                ))}
              </select>
            </label>
            <label className="text-sm">
              Journal number
              <input
                className="mt-1 w-full rounded border p-2"
                value={entryNumber}
                onChange={(e) => setEntryNumber(e.target.value)}
                maxLength={80}
                required
              />
            </label>
            <label className="text-sm">
              Description
              <input
                className="mt-1 w-full rounded border p-2"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                maxLength={500}
                required
              />
            </label>
          </div>
          {lines.map((line, index) => (
            <div
              key={index}
              className="grid gap-2 rounded border p-3 md:grid-cols-[2fr_1fr_1fr_2fr_auto]"
            >
              <label className="text-sm">
                Account
                <select
                  className="mt-1 w-full rounded border p-2"
                  value={line.account_id}
                  onChange={(e) =>
                    updateLine(index, "account_id", e.target.value)
                  }
                  required
                >
                  <option value="">Select account</option>
                  {accounts.map((account) => (
                    <option key={account.id} value={account.id}>
                      {account.code} · {account.name} ({account.account_type})
                    </option>
                  ))}
                </select>
              </label>
              <label className="text-sm">
                Debit
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  className="mt-1 w-full rounded border p-2"
                  value={line.debit}
                  onChange={(e) => updateLine(index, "debit", e.target.value)}
                />
              </label>
              <label className="text-sm">
                Credit
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  className="mt-1 w-full rounded border p-2"
                  value={line.credit}
                  onChange={(e) => updateLine(index, "credit", e.target.value)}
                />
              </label>
              <label className="text-sm">
                Line description
                <input
                  className="mt-1 w-full rounded border p-2"
                  value={line.description}
                  onChange={(e) =>
                    updateLine(index, "description", e.target.value)
                  }
                  maxLength={300}
                />
              </label>
              <Button
                type="button"
                variant="secondary"
                onClick={() =>
                  setLines((current) =>
                    current.length > 2
                      ? current.filter((_, i) => i !== index)
                      : current,
                  )
                }
              >
                Remove
              </Button>
            </div>
          ))}
          <div className="flex flex-wrap gap-2">
            <Button
              type="button"
              variant="secondary"
              onClick={() =>
                setLines((current) => [
                  ...current,
                  { account_id: "", debit: "", credit: "", description: "" },
                ])
              }
            >
              Add line
            </Button>
            <Button type="submit" disabled={busy || !periodId}>
              {busy ? "Submitting…" : "Submit opening balance journal"}
            </Button>
          </div>
        </form>
      )}
    </Card>
  );
}
