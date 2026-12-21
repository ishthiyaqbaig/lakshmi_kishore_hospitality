import { useCallback, useEffect, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiRequest } from "@/lib/api/client";

type PettyCashFund = {
  id: string;
  code: string;
  name: string;
  is_active: boolean;
};

export function FinancePettyCashFundWorkspace({
  canView,
  canConfigure,
}: {
  canView: boolean;
  canConfigure: boolean;
}) {
  const [funds, setFunds] = useState<PettyCashFund[]>([]);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [editingId, setEditingId] = useState("");
  const [editingCode, setEditingCode] = useState("");
  const [editingName, setEditingName] = useState("");

  const load = useCallback(async () => {
    if (!canView) return;
    try {
      const response = await apiRequest<PettyCashFund[]>(
        "/finance/petty-cash-funds/",
      );
      setFunds(Array.isArray(response.data) ? response.data : []);
    } catch {
      setError("Petty cash funds could not be loaded. Check fund view access.");
    }
  }, [canView]);

  useEffect(() => {
    void load();
  }, [load]);

  async function createFund(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    try {
      await apiRequest<PettyCashFund>("/finance/petty-cash-funds/", {
        method: "POST",
        body: JSON.stringify({ code, name }),
      });
      setCode("");
      setName("");
      setNotice(
        "Petty cash fund register created. No balance or cash movement was recorded.",
      );
      await load();
    } catch {
      setError(
        "Fund could not be created. Check the code, name and configuration access.",
      );
    }
  }

  async function updateFund(
    fund: PettyCashFund,
    patch: Partial<PettyCashFund>,
  ) {
    setError("");
    try {
      await apiRequest<PettyCashFund>(`/finance/petty-cash-funds/${fund.id}/`, {
        method: "PATCH",
        body: JSON.stringify(patch),
      });
      setNotice("Petty cash fund register updated.");
      await load();
    } catch {
      setError(
        "Fund could not be updated. Check its code and configuration access.",
      );
    }
  }

  return (
    <div className="space-y-4">
      <Card className="space-y-2">
        <h2 className="text-lg font-semibold">Petty Cash Fund Register</h2>
        <p className="text-sm text-amber-800" role="status">
          Register only. This does not record custodians, limits, opening
          balances, replenishment, cash counts, payouts or ledger movements.
        </p>
      </Card>
      {error && (
        <p role="alert" className="text-sm text-red-700">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="text-sm text-green-800">
          {notice}
        </p>
      )}
      {canConfigure && (
        <Card className="space-y-3">
          <h3 className="font-semibold">Create fund register</h3>
          <form className="grid gap-3 sm:grid-cols-2" onSubmit={createFund}>
            <label className="text-sm">
              Fund code
              <input
                required
                maxLength={40}
                value={code}
                onChange={(event) => setCode(event.target.value)}
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            <label className="text-sm">
              Fund name
              <input
                required
                maxLength={120}
                value={name}
                onChange={(event) => setName(event.target.value)}
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            <Button type="submit">Create fund</Button>
          </form>
        </Card>
      )}
      {canView && (
        <Card className="space-y-2">
          <h3 className="font-semibold">Funds</h3>
          {funds.length === 0 ? (
            <p className="text-sm text-muted">
              No fund registers are configured.
            </p>
          ) : (
            funds.map((fund) => (
              <div
                key={fund.id}
                className="flex flex-wrap items-center gap-2 border-t py-2 text-sm"
              >
                {editingId === fund.id ? (
                  <>
                    <input
                      aria-label={`Code for ${fund.name}`}
                      value={editingCode}
                      onChange={(event) => setEditingCode(event.target.value)}
                      className="rounded border p-1"
                    />
                    <input
                      aria-label={`Name for ${fund.name}`}
                      value={editingName}
                      onChange={(event) => setEditingName(event.target.value)}
                      className="rounded border p-1"
                    />
                    <Button
                      type="button"
                      onClick={() => {
                        void updateFund(fund, {
                          code: editingCode,
                          name: editingName,
                        });
                        setEditingId("");
                      }}
                    >
                      Save changes
                    </Button>
                  </>
                ) : (
                  <span className="min-w-48 flex-1">
                    {fund.code} · {fund.name} ·{" "}
                    {fund.is_active ? "Active" : "Inactive"}
                  </span>
                )}
                {canConfigure && editingId !== fund.id && (
                  <>
                    <Button
                      type="button"
                      onClick={() => {
                        setEditingId(fund.id);
                        setEditingCode(fund.code);
                        setEditingName(fund.name);
                      }}
                    >
                      Edit fund
                    </Button>
                    <Button
                      type="button"
                      onClick={() =>
                        void updateFund(fund, { is_active: !fund.is_active })
                      }
                    >
                      {fund.is_active ? "Deactivate" : "Activate"}
                    </Button>
                  </>
                )}
              </div>
            ))
          )}
        </Card>
      )}
    </div>
  );
}
