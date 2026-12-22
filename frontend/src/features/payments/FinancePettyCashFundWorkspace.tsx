import { useCallback, useEffect, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiRequest } from "@/lib/api/client";

type Fund = {
  id: string;
  code: string;
  name: string;
  is_active: boolean;
  ledger_account: string | null;
  ledger_account_code: string | null;
  cost_centre: string | null;
  cost_centre_code: string | null;
};
type Custodian = {
  id: string;
  custodian: string;
  custodian_username: string;
  custodian_name: string;
  created_at: string;
  is_active: boolean;
  revoked_at: string | null;
  revocation_reason: string;
};
type Account = {
  id: string;
  code: string;
  name: string;
  account_type: string;
  is_active: boolean;
  is_postable: boolean;
};
type CostCentre = {
  id: string;
  code: string;
  name: string;
  is_active: boolean;
};

export function FinancePettyCashFundWorkspace({
  canView,
  canConfigure,
  canViewAccounts = false,
  canViewCostCentres = false,
  canViewCustodians = false,
  canAssignCustodians = false,
  canRevokeCustodians = false,
  accounts = [],
  costCentres = [],
}: {
  canView: boolean;
  canConfigure: boolean;
  canViewAccounts?: boolean;
  canViewCostCentres?: boolean;
  canViewCustodians?: boolean;
  canAssignCustodians?: boolean;
  canRevokeCustodians?: boolean;
  accounts?: Account[];
  costCentres?: CostCentre[];
}) {
  const [funds, setFunds] = useState<Fund[]>([]);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [ledgerAccount, setLedgerAccount] = useState("");
  const [costCentre, setCostCentre] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [editingId, setEditingId] = useState("");
  const [editingCode, setEditingCode] = useState("");
  const [editingName, setEditingName] = useState("");
  const [custodians, setCustodians] = useState<Record<string, Custodian[]>>({});
  const [custodianIds, setCustodianIds] = useState<Record<string, string>>({});
  const [revokeReasons, setRevokeReasons] = useState<Record<string, string>>(
    {},
  );

  const load = useCallback(async () => {
    if (!canView) return;
    try {
      const response = await apiRequest<Fund[]>("/finance/petty-cash-funds/");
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
      await apiRequest<Fund>("/finance/petty-cash-funds/", {
        method: "POST",
        body: JSON.stringify({
          code,
          name,
          ledger_account: ledgerAccount || null,
          cost_centre: costCentre || null,
        }),
      });
      setCode("");
      setName("");
      setLedgerAccount("");
      setCostCentre("");
      setNotice(
        "Fund configuration saved. No balance or cash movement was recorded.",
      );
      await load();
    } catch {
      setError(
        "Fund could not be created. Check code, name and configuration access.",
      );
    }
  }
  async function updateFund(fund: Fund, patch: Partial<Fund>) {
    setError("");
    try {
      await apiRequest<Fund>(`/finance/petty-cash-funds/${fund.id}/`, {
        method: "PATCH",
        body: JSON.stringify(patch),
      });
      setNotice("Petty cash fund configuration updated.");
      await load();
    } catch {
      setError(
        "Fund could not be updated. Check configuration access and selected associations.",
      );
    }
  }
  async function loadCustodians(fund: Fund) {
    try {
      const response = await apiRequest<Custodian[]>(
        `/finance/petty-cash-funds/${fund.id}/custodians/`,
      );
      setCustodians((old) => ({
        ...old,
        [fund.id]: Array.isArray(response.data) ? response.data : [],
      }));
    } catch {
      setError(
        "Custodian history could not be loaded. Check custodian view access.",
      );
    }
  }
  async function assignCustodian(
    event: FormEvent<HTMLFormElement>,
    fund: Fund,
  ) {
    event.preventDefault();
    setError("");
    try {
      await apiRequest<Custodian>(
        `/finance/petty-cash-funds/${fund.id}/custodians/`,
        {
          method: "POST",
          body: JSON.stringify({ custodian: custodianIds[fund.id] }),
        },
      );
      setNotice("Custodian assigned and recorded in history.");
      setCustodianIds((old) => ({ ...old, [fund.id]: "" }));
      await loadCustodians(fund);
    } catch {
      setError(
        "Custodian could not be assigned. Use an eligible staff account and check permission.",
      );
    }
  }
  async function revokeCustodian(fund: Fund, assignment: Custodian) {
    setError("");
    try {
      await apiRequest<Custodian>(
        `/finance/petty-cash-funds/${fund.id}/custodians/${assignment.id}/revoke/`,
        {
          method: "POST",
          body: JSON.stringify({ reason: revokeReasons[assignment.id] ?? "" }),
        },
      );
      setNotice("Custodian assignment revoked; history was retained.");
      await loadCustodians(fund);
    } catch {
      setError(
        "Custodian could not be revoked. Enter a reason and check permission.",
      );
    }
  }

  const postableAssets = accounts.filter(
    (row) => row.is_active && row.is_postable && row.account_type === "asset",
  );
  return (
    <div className="space-y-4">
      <Card className="space-y-2">
        <h2 className="text-lg font-semibold">Petty Cash Fund Register</h2>
        <p className="text-sm text-amber-800" role="status">
          Fund-to-account and cost-centre associations and custodian history are
          supported. Cash balances, issues, claims, replenishment, counts,
          variance approvals and ledger movements remain policy-dependent
          placeholders.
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
          <h3 className="font-semibold">Create fund configuration</h3>
          <form className="grid gap-3 sm:grid-cols-2" onSubmit={createFund}>
            <label className="text-sm">
              Fund code
              <input
                required
                maxLength={40}
                value={code}
                onChange={(e) => setCode(e.target.value)}
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            <label className="text-sm">
              Fund name
              <input
                required
                maxLength={120}
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            {canViewAccounts && (
              <label className="text-sm">
                Cash ledger account
                <select
                  value={ledgerAccount}
                  onChange={(e) => setLedgerAccount(e.target.value)}
                  className="mt-1 w-full rounded border p-2"
                >
                  <option value="">Not associated</option>
                  {postableAssets.map((row) => (
                    <option key={row.id} value={row.id}>
                      {row.code} · {row.name}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {canViewCostCentres && (
              <label className="text-sm">
                Cost centre
                <select
                  value={costCentre}
                  onChange={(e) => setCostCentre(e.target.value)}
                  className="mt-1 w-full rounded border p-2"
                >
                  <option value="">Not associated</option>
                  {costCentres
                    .filter((row) => row.is_active)
                    .map((row) => (
                      <option key={row.id} value={row.id}>
                        {row.code} · {row.name}
                      </option>
                    ))}
                </select>
              </label>
            )}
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
              <div key={fund.id} className="space-y-2 border-t py-3 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  {editingId === fund.id ? (
                    <>
                      <input
                        aria-label={`Code for ${fund.name}`}
                        value={editingCode}
                        onChange={(e) => setEditingCode(e.target.value)}
                        className="rounded border p-1"
                      />
                      <input
                        aria-label={`Name for ${fund.name}`}
                        value={editingName}
                        onChange={(e) => setEditingName(e.target.value)}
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
                      {fund.is_active ? "Active" : "Inactive"} · Account:{" "}
                      {fund.ledger_account_code ?? "—"} · Cost centre:{" "}
                      {fund.cost_centre_code ?? "—"}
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
                  {canViewCustodians && (
                    <Button
                      type="button"
                      onClick={() => void loadCustodians(fund)}
                    >
                      Load custodian history
                    </Button>
                  )}
                </div>
                {canAssignCustodians && fund.is_active && (
                  <form
                    className="flex flex-wrap items-end gap-2"
                    onSubmit={(e) => void assignCustodian(e, fund)}
                  >
                    <label className="text-sm">
                      Custodian user ID
                      <input
                        required
                        value={custodianIds[fund.id] ?? ""}
                        onChange={(e) =>
                          setCustodianIds((old) => ({
                            ...old,
                            [fund.id]: e.target.value,
                          }))
                        }
                        className="mt-1 rounded border p-2"
                      />
                    </label>
                    <Button type="submit">Assign custodian</Button>
                  </form>
                )}
                {(custodians[fund.id] ?? []).map((assignment) => (
                  <div
                    key={assignment.id}
                    className="flex flex-wrap items-center gap-2 pl-3"
                  >
                    <span>
                      {assignment.custodian_name} (
                      {assignment.custodian_username}) ·{" "}
                      {assignment.is_active
                        ? "Active"
                        : `Revoked ${assignment.revoked_at ?? ""}`}{" "}
                      {assignment.revocation_reason}
                    </span>
                    {assignment.is_active && canRevokeCustodians && (
                      <>
                        <input
                          aria-label={`Revocation reason for ${assignment.custodian_username}`}
                          required
                          value={revokeReasons[assignment.id] ?? ""}
                          onChange={(e) =>
                            setRevokeReasons((old) => ({
                              ...old,
                              [assignment.id]: e.target.value,
                            }))
                          }
                          placeholder="Revocation reason"
                          className="rounded border p-2"
                        />
                        <Button
                          type="button"
                          onClick={() => void revokeCustodian(fund, assignment)}
                        >
                          Revoke
                        </Button>
                      </>
                    )}
                  </div>
                ))}
              </div>
            ))
          )}
        </Card>
      )}
    </div>
  );
}
