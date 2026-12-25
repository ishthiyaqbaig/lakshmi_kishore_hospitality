import { useCallback, useEffect, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiRequest } from "@/lib/api/client";
import { FinancePettyCashMovementWorkspace } from "./FinancePettyCashMovementWorkspace";

type PettyCashFund = {
  id: string;
  code: string;
  name: string;
  cash_account: string | null;
  cash_account_code: string | null;
  cost_centre: string | null;
  cost_centre_code: string | null;
  is_active: boolean;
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
type Assignment = {
  id: string;
  custodian_name: string;
  custodian_username: string;
  revoked_at: string | null;
  revoke_reason: string;
};
type Page<T> = { results: T[] };

function rows<T>(data: T[] | Page<T>) {
  return Array.isArray(data) ? data : (data.results ?? []);
}

export function FinancePettyCashFundWorkspace({
  canView,
  canConfigure,
  canViewCustodian,
  canConfigureCustodian,
  canViewMovement = false,
  canCreateMovement = false,
  canSubmitMovement = false,
  canApproveMovement = false,
  canRejectMovement = false,
  canPostMovement = false,
}: {
  canView: boolean;
  canConfigure: boolean;
  canViewCustodian: boolean;
  canConfigureCustodian: boolean;
  canViewMovement?: boolean;
  canCreateMovement?: boolean;
  canSubmitMovement?: boolean;
  canApproveMovement?: boolean;
  canRejectMovement?: boolean;
  canPostMovement?: boolean;
}) {
  const [funds, setFunds] = useState<PettyCashFund[]>([]);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [costCentres, setCostCentres] = useState<CostCentre[]>([]);
  const [assignments, setAssignments] = useState<Assignment[]>([]);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [cashAccount, setCashAccount] = useState("");
  const [costCentre, setCostCentre] = useState("");
  const [editing, setEditing] = useState<PettyCashFund | null>(null);
  const [selectedFundId, setSelectedFundId] = useState("");
  const [custodianId, setCustodianId] = useState("");
  const [revokeReason, setRevokeReason] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    if (!canView) return;
    try {
      const fundResponse = await apiRequest<
        PettyCashFund[] | Page<PettyCashFund>
      >("/finance/petty-cash-funds/?page_size=100");
      setFunds(rows(fundResponse.data));
      if (canConfigure) {
        const [accountResult, centreResult] = await Promise.allSettled([
          apiRequest<Account[] | Page<Account>>(
            "/finance/accounts/?page_size=100",
          ),
          apiRequest<CostCentre[] | Page<CostCentre>>(
            "/finance/cost-centres/?page_size=100",
          ),
        ]);
        setAccounts(
          accountResult.status === "fulfilled"
            ? rows(accountResult.value.data).filter(
                (account) =>
                  account.account_type === "asset" &&
                  account.is_active &&
                  account.is_postable,
              )
            : [],
        );
        setCostCentres(
          centreResult.status === "fulfilled"
            ? rows(centreResult.value.data).filter((centre) => centre.is_active)
            : [],
        );
        if (
          accountResult.status === "rejected" ||
          centreResult.status === "rejected"
        ) {
          setError(
            "Fund records loaded. Account and cost-centre options require their Finance view permissions.",
          );
          return;
        }
      }
      setError("");
    } catch {
      setError(
        "Petty cash setup could not be loaded. Check Finance account, cost-centre and fund access.",
      );
    }
  }, [canConfigure, canView]);

  const loadAssignments = useCallback(
    async (fundId: string) => {
      if (!canViewCustodian || !fundId) return;
      try {
        const response = await apiRequest<Assignment[] | Page<Assignment>>(
          `/finance/petty-cash-funds/${fundId}/custodians/`,
        );
        setAssignments(rows(response.data));
        setError("");
      } catch {
        setError(
          "Custodian history could not be loaded. Check custodian view access.",
        );
      }
    },
    [canViewCustodian],
  );

  useEffect(() => {
    void load();
  }, [load]);

  async function createFund(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    try {
      await apiRequest<PettyCashFund>("/finance/petty-cash-funds/", {
        method: "POST",
        body: JSON.stringify({
          code,
          name,
          cash_account: cashAccount || null,
          cost_centre: costCentre || null,
        }),
      });
      setCode("");
      setName("");
      setCashAccount("");
      setCostCentre("");
      setNotice(
        "Petty cash fund setup saved. No cash movement or opening balance was recorded.",
      );
      setError("");
      await load();
    } catch {
      setError(
        "Fund could not be created. Check its code, account, cost centre and configuration access.",
      );
    }
  }

  async function saveFund(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!editing) return;
    const form = new FormData(event.currentTarget);
    try {
      await apiRequest<PettyCashFund>(
        `/finance/petty-cash-funds/${editing.id}/`,
        {
          method: "PATCH",
          body: JSON.stringify({
            code: String(form.get("code") ?? ""),
            name: String(form.get("name") ?? ""),
            cash_account: String(form.get("cash_account") ?? "") || null,
            cost_centre: String(form.get("cost_centre") ?? "") || null,
          }),
        },
      );
      setEditing(null);
      setNotice("Fund account and cost-centre associations updated.");
      setError("");
      await load();
    } catch {
      setError(
        "Fund setup could not be updated. Check active hospital account and cost-centre associations.",
      );
    }
  }

  async function assignCustodian(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    try {
      await apiRequest(
        `/finance/petty-cash-funds/${selectedFundId}/custodians/`,
        {
          method: "POST",
          body: JSON.stringify({ custodian_id: custodianId.trim() }),
        },
      );
      setCustodianId("");
      setNotice("Custodian assignment recorded.");
      setError("");
      await loadAssignments(selectedFundId);
    } catch {
      setError(
        "Custodian must be an active staff user with Finance workspace access in this hospital.",
      );
    }
  }

  async function revokeCustodian(assignmentId: string) {
    try {
      await apiRequest(
        `/finance/petty-cash-funds/${selectedFundId}/custodians/${assignmentId}/revoke/`,
        {
          method: "POST",
          body: JSON.stringify({ reason: revokeReason.trim() }),
        },
      );
      setRevokeReason("");
      setNotice("Custodian assignment revoked with reason.");
      setError("");
      await loadAssignments(selectedFundId);
    } catch {
      setError("Custodian could not be revoked. A reason is required.");
    }
  }

  return (
    <div className="space-y-4">
      <Card className="space-y-2">
        <h2 className="text-lg font-semibold">Petty Cash Funds</h2>
        <p className="text-sm text-amber-800" role="status">
          Fund-to-account and cost-centre setup plus custodian history are
          available. Cash issues, settlements, replenishment and cash counts
          still require their controlled transaction lifecycle.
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
          <h3 className="font-semibold">Create fund</h3>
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
            <label className="text-sm">
              Cash / asset account
              <select
                value={cashAccount}
                onChange={(event) => setCashAccount(event.target.value)}
                className="mt-1 w-full rounded border p-2"
              >
                <option value="">Unmapped</option>
                {accounts.map((account) => (
                  <option key={account.id} value={account.id}>
                    {account.code} · {account.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="text-sm">
              Cost centre
              <select
                value={costCentre}
                onChange={(event) => setCostCentre(event.target.value)}
                className="mt-1 w-full rounded border p-2"
              >
                <option value="">Unassigned</option>
                {costCentres.map((centre) => (
                  <option key={centre.id} value={centre.id}>
                    {centre.code} · {centre.name}
                  </option>
                ))}
              </select>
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
              <div key={fund.id} className="border-t py-3 text-sm">
                {editing?.id === fund.id ? (
                  <form
                    className="grid gap-2 sm:grid-cols-2"
                    onSubmit={saveFund}
                  >
                    <input
                      name="code"
                      aria-label={`Code for ${fund.name}`}
                      defaultValue={fund.code}
                      required
                      className="rounded border p-2"
                    />
                    <input
                      name="name"
                      aria-label={`Name for ${fund.name}`}
                      defaultValue={fund.name}
                      required
                      className="rounded border p-2"
                    />
                    <label>
                      Cash account
                      <select
                        name="cash_account"
                        defaultValue={fund.cash_account ?? ""}
                        className="ml-2 rounded border p-2"
                      >
                        <option value="">Unmapped</option>
                        {accounts.map((account) => (
                          <option key={account.id} value={account.id}>
                            {account.code} · {account.name}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      Cost centre
                      <select
                        name="cost_centre"
                        defaultValue={fund.cost_centre ?? ""}
                        className="ml-2 rounded border p-2"
                      >
                        <option value="">Unassigned</option>
                        {costCentres.map((centre) => (
                          <option key={centre.id} value={centre.id}>
                            {centre.code} · {centre.name}
                          </option>
                        ))}
                      </select>
                    </label>
                    <Button type="submit">Save changes</Button>
                    <Button type="button" onClick={() => setEditing(null)}>
                      Cancel
                    </Button>
                  </form>
                ) : (
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="min-w-48 flex-1">
                      {fund.code} · {fund.name} ·{" "}
                      {fund.is_active ? "Active" : "Inactive"}
                    </span>
                    <span>
                      {fund.cash_account_code
                        ? `Account ${fund.cash_account_code}`
                        : "Account unmapped"}
                    </span>
                    <span>
                      {fund.cost_centre_code
                        ? `Cost centre ${fund.cost_centre_code}`
                        : "No cost centre"}
                    </span>
                    {canConfigure && (
                      <>
                        <Button type="button" onClick={() => setEditing(fund)}>
                          Edit fund
                        </Button>
                        <Button
                          type="button"
                          onClick={async () => {
                            try {
                              await apiRequest(
                                `/finance/petty-cash-funds/${fund.id}/`,
                                {
                                  method: "PATCH",
                                  body: JSON.stringify({
                                    is_active: !fund.is_active,
                                  }),
                                },
                              );
                              setNotice("Fund active state updated.");
                              await load();
                            } catch {
                              setError(
                                "Fund active state could not be updated.",
                              );
                            }
                          }}
                        >
                          {fund.is_active ? "Deactivate" : "Activate"}
                        </Button>
                      </>
                    )}
                    {canViewCustodian && (
                      <Button
                        type="button"
                        onClick={() => {
                          setSelectedFundId(fund.id);
                          void loadAssignments(fund.id);
                        }}
                      >
                        Custodian history
                      </Button>
                    )}
                    {canViewMovement && <Button type="button" onClick={() => setSelectedFundId(fund.id)}>Movements</Button>}
                  </div>
                )}
              </div>
            ))
          )}
        </Card>
      )}
      {selectedFundId && canViewCustodian && (
        <Card className="space-y-3">
          <h3 className="font-semibold">Custodian assignment history</h3>
          {canConfigureCustodian && (
            <form className="flex flex-wrap gap-2" onSubmit={assignCustodian}>
              <label className="text-sm">
                Active staff user ID
                <input
                  required
                  value={custodianId}
                  onChange={(event) => setCustodianId(event.target.value)}
                  className="ml-2 rounded border p-2"
                />
              </label>
              <Button type="submit">Assign custodian</Button>
            </form>
          )}
          {assignments.map((assignment) => (
            <div
              key={assignment.id}
              className="flex flex-wrap items-center gap-2 border-t py-2 text-sm"
            >
              <span className="flex-1">
                {assignment.custodian_name} ({assignment.custodian_username}) ·{" "}
                {assignment.revoked_at
                  ? `Revoked: ${assignment.revoke_reason}`
                  : "Active"}
              </span>
              {!assignment.revoked_at && canConfigureCustodian && (
                <>
                  <input
                    aria-label="Custodian revocation reason"
                    value={revokeReason}
                    onChange={(event) => setRevokeReason(event.target.value)}
                    placeholder="Revocation reason"
                    className="rounded border p-2"
                  />
                  <Button
                    type="button"
                    disabled={!revokeReason.trim()}
                    onClick={() => void revokeCustodian(assignment.id)}
                  >
                    Revoke
                  </Button>
                </>
              )}
            </div>
          ))}
        </Card>
      )}
      {selectedFundId && canViewMovement && <FinancePettyCashMovementWorkspace
        fundId={selectedFundId}
        canView={canViewMovement}
        canCreate={canCreateMovement}
        canSubmit={canSubmitMovement}
        canApprove={canApproveMovement}
        canReject={canRejectMovement}
        canPost={canPostMovement}
      />}
    </div>
  );
}
