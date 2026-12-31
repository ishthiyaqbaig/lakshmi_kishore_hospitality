import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Download, Eye, Plus, Search, ShieldAlert, Wrench } from "lucide-react";

import {
  ConfirmDialog,
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type { V4PortalMeta } from "@/features/iam/portals";

import {
  allocateAsset,
  approveDisposal,
  closeWorkOrder,
  createAssetCategory,
  createAssetTransfer,
  createContract,
  createMaintenancePlan,
  createVerification,
  createVerificationResult,
  createWorkOrder,
  downloadAssetRegisterCsv,
  extractAssetError,
  fetchAssetCategories,
  fetchAssetDetail,
  fetchAssetOverview,
  fetchAssets,
  fetchAssetTransfers,
  fetchAstDepartments,
  fetchBreakdowns,
  fetchCalibrations,
  fetchContracts,
  fetchDisposals,
  fetchMaintenancePlans,
  fetchVerifications,
  fetchWorkOrders,
  generateDueWorkOrders,
  recordCalibration,
  registerAsset,
  rejectDisposal,
  reportBreakdown,
  requestDisposal,
  transferAction,
  transitionAssetStatus,
  updateAsset,
  updateContract,
} from "./api";
import type {
  AssetCategory,
  AssetDashboardSummary,
  AssetDetailResponse,
  AssetDisposalRecord,
  AssetTransfer,
  AssetVerification,
  AstDepartmentOption,
  BreakdownRecord,
  CalibrationRecord,
  HospitalAsset,
  MaintenancePlan,
  MaintenanceWorkOrder,
  WarrantyAmcContract,
} from "./types";

type AssetSubTab = "overview" | "register" | "maintenance" | "compliance" | "audit_disposal";

const INPUT_CLASS =
  "w-full rounded-xl border border-line bg-surface px-3 py-2 text-sm text-ink outline-none focus:border-primary";

function statusTone(status: string): "ok" | "warn" | "error" | "neutral" {
  if (
    ["operational", "available", "allocated", "passed", "active", "verified", "closed", "received", "current"].includes(
      status,
    )
  ) {
    return "ok";
  }
  if (
    ["under_maintenance", "in_progress", "requested", "open", "expiring_soon", "due_soon", "approved", "reported", "conditional"].includes(
      status,
    )
  ) {
    return "warn";
  }
  if (
    ["quarantined", "under_repair", "failed", "expired", "overdue", "disposed", "out_of_service", "temporarily_unavailable", "rejected"].includes(
      status,
    )
  ) {
    return "error";
  }
  return "neutral";
}

function isDateOverdue(dateStr: string): boolean {
  const today = new Date().toISOString().slice(0, 10);
  return Boolean(dateStr && dateStr < today);
}

async function safeFetchList<T>(fn: () => Promise<T[]>, fallback: T[] = []): Promise<T[]> {
  try {
    return await fn();
  } catch (err) {
    if (err && typeof err === "object" && "error" in err) {
      const code = (err as { error?: { code?: string } }).error?.code;
      if (
        code === "AUTH_PERMISSION_DENIED" ||
        code === "PERMISSION_DENIED" ||
        code === "FORBIDDEN" ||
        code === "permission_denied"
      ) {
        return fallback;
      }
    }
    throw err;
  }
}

function mergeDepartmentOptions(
  adminDepts: AstDepartmentOption[],
  assets: HospitalAsset[],
  transfers: AssetTransfer[],
): AstDepartmentOption[] {
  const map = new Map<string, AstDepartmentOption>();
  for (const d of adminDepts) {
    if (d.id) map.set(d.id, d);
  }
  for (const a of assets) {
    if (a.current_department && !map.has(a.current_department)) {
      map.set(a.current_department, {
        id: a.current_department,
        name: a.department_name || a.current_department,
      });
    }
  }
  for (const t of transfers) {
    if (t.source_department && !map.has(t.source_department)) {
      map.set(t.source_department, {
        id: t.source_department,
        name: t.source_department_name || t.source_department,
      });
    }
    if (t.destination_department && !map.has(t.destination_department)) {
      map.set(t.destination_department, {
        id: t.destination_department,
        name: t.destination_department_name || t.destination_department,
      });
    }
  }
  return Array.from(map.values());
}

type WoCloseFormState = {
  work_performed: string;
  spare_parts_summary: string;
  labor_cost: string;
  parts_cost: string;
  service_cost: string;
};

export function AssetWorkspace({ portal }: { portal: V4PortalMeta }) {
  const [subTab, setSubTab] = useState<AssetSubTab>("overview");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const requestSeqRef = useRef(0);

  const [overview, setOverview] = useState<AssetDashboardSummary | null>(null);
  const [departments, setDepartments] = useState<AstDepartmentOption[]>([]);
  const [categories, setCategories] = useState<AssetCategory[]>([]);
  const [assets, setAssets] = useState<HospitalAsset[]>([]);
  const [transfers, setTransfers] = useState<AssetTransfer[]>([]);
  const [plans, setPlans] = useState<MaintenancePlan[]>([]);
  const [workOrders, setWorkOrders] = useState<MaintenanceWorkOrder[]>([]);
  const [breakdowns, setBreakdowns] = useState<BreakdownRecord[]>([]);
  const [calibrations, setCalibrations] = useState<CalibrationRecord[]>([]);
  const [contracts, setContracts] = useState<WarrantyAmcContract[]>([]);
  const [verifications, setVerifications] = useState<AssetVerification[]>([]);
  const [disposals, setDisposals] = useState<AssetDisposalRecord[]>([]);

  const [search, setSearch] = useState("");
  const [catCode, setCatCode] = useState("");
  const [catName, setCatName] = useState("");

  // Asset registration fields
  const [assetName, setAssetName] = useState("");
  const [assetCategoryId, setAssetCategoryId] = useState("");
  const [assetTagNumber, setAssetTagNumber] = useState("");
  const [assetSerialNumber, setAssetSerialNumber] = useState("");
  const [assetCost, setAssetCost] = useState("0.00");
  const [assetLocation, setAssetLocation] = useState("");

  // Selected asset detail / edit / allocation / status
  const [selectedAssetId, setSelectedAssetId] = useState<string | null>(null);
  const [selectedDetail, setSelectedDetail] = useState<AssetDetailResponse | null>(null);
  const [editName, setEditName] = useState("");
  const [editLocation, setEditLocation] = useState("");
  const [editCondition, setEditCondition] = useState("good");
  const [allocDeptId, setAllocDeptId] = useState("");
  const [allocLocation, setAllocLocation] = useState("");
  const [statusNext, setStatusNext] = useState("under_maintenance");
  const [statusReason, setStatusReason] = useState("");

  // Transfer request
  const [xferAssetId, setXferAssetId] = useState("");
  const [xferDestDeptId, setXferDestDeptId] = useState("");
  const [xferDestLoc, setXferDestLoc] = useState("");
  const [xferReason, setXferReason] = useState("");

  // PM plan & WO & Breakdown
  const [pmCode, setPmCode] = useState("");
  const [pmAssetId, setPmAssetId] = useState("");
  const [pmTitle, setPmTitle] = useState("");
  const [pmFrequency, setPmFrequency] = useState("quarterly");
  const [pmDueDate, setPmDueDate] = useState("");
  const [bdAssetId, setBdAssetId] = useState("");
  const [bdDesc, setBdDesc] = useState("");
  const [bdSeverity, setBdSeverity] = useState("high");
  const [woAssetId, setWoAssetId] = useState("");
  const [woType, setWoType] = useState("corrective");
  const [woBreakdownId, setWoBreakdownId] = useState("");
  const [woDesc, setWoDesc] = useState("");
  const [woCloseForms, setWoCloseForms] = useState<Record<string, WoCloseFormState>>({});

  // Calibration & Contracts
  const [calAssetId, setCalAssetId] = useState("");
  const [calType, setCalType] = useState("");
  const [calDate, setCalDate] = useState("");
  const [calDueDate, setCalDueDate] = useState("");
  const [calProvider, setCalProvider] = useState("");
  const [calResult, setCalResult] = useState("passed");
  const [conNumber, setConNumber] = useState("");
  const [conAssetId, setConAssetId] = useState("");
  const [conType, setConType] = useState("amc");
  const [conProvider, setConProvider] = useState("");
  const [conStartDate, setConStartDate] = useState("");
  const [conEndDate, setConEndDate] = useState("");

  // Verification & Disposal
  const [verCode, setVerCode] = useState("");
  const [verPeriod, setVerPeriod] = useState("");
  const [verDate, setVerDate] = useState("");
  const [vrVerId, setVrVerId] = useState("");
  const [vrAssetId, setVrAssetId] = useState("");
  const [vrOutcome, setVrOutcome] = useState("verified");
  const [vrLocation, setVrLocation] = useState("");
  const [vrCondition, setVrCondition] = useState("good");
  const [vrRemarks, setVrRemarks] = useState("");
  const [dispAssetId, setDispAssetId] = useState("");
  const [dispMethod, setDispMethod] = useState("scrap");
  const [dispReason, setDispReason] = useState("");
  const [pendingDisposeId, setPendingDisposeId] = useState<string | null>(null);
  const [rejectDisposeTarget, setRejectDisposeTarget] = useState<AssetDisposalRecord | null>(null);
  const [rejectDisposeReason, setRejectDisposeReason] = useState("");

  const loadAll = useCallback(async () => {
    const seq = ++requestSeqRef.current;
    setError(null);
    try {
      const [ov, adminDepts, cats, astList, xfers, planList, woList, bdList, calList, conList, verList, dispList] =
        await Promise.all([
          fetchAssetOverview(),
          fetchAstDepartments(),
          safeFetchList(fetchAssetCategories),
          fetchAssets(search),
          safeFetchList(fetchAssetTransfers),
          safeFetchList(fetchMaintenancePlans),
          safeFetchList(fetchWorkOrders),
          safeFetchList(fetchBreakdowns),
          safeFetchList(fetchCalibrations),
          safeFetchList(fetchContracts),
          safeFetchList(fetchVerifications),
          safeFetchList(fetchDisposals),
        ]);
      if (seq !== requestSeqRef.current) return;
      const mergedDepts = mergeDepartmentOptions(adminDepts, astList, xfers);
      setOverview(ov);
      setDepartments(mergedDepts);
      setCategories(cats);
      setAssets(astList);
      setTransfers(xfers);
      setPlans(planList);
      setWorkOrders(woList);
      setBreakdowns(bdList);
      setCalibrations(calList);
      setContracts(conList);
      setVerifications(verList);
      setDisposals(dispList);
      if (cats.length > 0) setAssetCategoryId((prev) => prev || cats[0].id);
      if (mergedDepts.length > 0) {
        setAllocDeptId((prev) => prev || mergedDepts[0].id);
        setXferDestDeptId((prev) => prev || mergedDepts[0].id);
      }
      if (verList.length > 0) {
        setVrVerId((prev) => prev || verList[0].id);
      }
      if (astList.length > 0) {
        const firstId = astList[0].id;
        setBdAssetId((prev) => prev || firstId);
        setXferAssetId((prev) => prev || firstId);
        setPmAssetId((prev) => prev || firstId);
        setWoAssetId((prev) => prev || firstId);
        setCalAssetId((prev) => prev || firstId);
        setConAssetId((prev) => prev || firstId);
        setDispAssetId((prev) => prev || firstId);
        setVrAssetId((prev) => prev || firstId);
      }
    } catch (err) {
      if (seq !== requestSeqRef.current) return;
      setError(extractAssetError(err));
    } finally {
      if (seq === requestSeqRef.current) setLoading(false);
    }
  }, [search]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const loadDetail = useCallback(async (assetId: string) => {
    try {
      const detail = await fetchAssetDetail(assetId);
      setSelectedAssetId(assetId);
      setSelectedDetail(detail);
      setEditName(detail.name);
      setEditLocation(detail.location_label);
      setEditCondition(detail.condition);
      setAllocDeptId(detail.current_department ?? "");
      setAllocLocation(detail.location_label);
    } catch (err) {
      setError(extractAssetError(err));
    }
  }, []);

  const runAction = async (key: string, fn: () => Promise<void>) => {
    if (busyKey) return;
    setBusyKey(key);
    setError(null);
    setFeedback(null);
    try {
      await fn();
    } catch (err) {
      setError(extractAssetError(err));
    } finally {
      setBusyKey(null);
    }
  };

  const handleCreateCategory = async (e: FormEvent) => {
    e.preventDefault();
    await runAction("create-cat", async () => {
      await createAssetCategory({ code: catCode, name: catName, requires_calibration: true });
      setCatCode("");
      setCatName("");
      setFeedback("Asset category created.");
      await loadAll();
    });
  };

  const handleRegisterAsset = async (e: FormEvent) => {
    e.preventDefault();
    if (!assetCategoryId) return;
    await runAction("register-asset", async () => {
      const created = await registerAsset({
        name: assetName,
        category: assetCategoryId,
        asset_tag_number: assetTagNumber.trim() || undefined,
        serial_number: assetSerialNumber.trim() || undefined,
        acquisition_cost: assetCost,
        location_label: assetLocation,
      });
      setAssetName("");
      setAssetTagNumber("");
      setAssetSerialNumber("");
      setAssetLocation("");
      setFeedback(`Registered asset ${created.asset_code} (${created.asset_tag_number}).`);
      await loadAll();
    });
  };

  const handleSaveAssetEdit = async (e: FormEvent) => {
    e.preventDefault();
    if (!selectedAssetId) return;
    await runAction("edit-asset", async () => {
      await updateAsset(selectedAssetId, {
        name: editName,
        location_label: editLocation,
        condition: editCondition,
      });
      setFeedback("Asset details updated.");
      await Promise.all([loadAll(), loadDetail(selectedAssetId)]);
    });
  };

  const handleAllocateAsset = async (e: FormEvent) => {
    e.preventDefault();
    if (!selectedAssetId || !allocDeptId.trim()) return;
    await runAction("allocate-asset", async () => {
      await allocateAsset(selectedAssetId, {
        department_id: allocDeptId.trim(),
        location_label: allocLocation.trim() || "Assigned",
      });
      setFeedback("Asset allocated to department.");
      await Promise.all([loadAll(), loadDetail(selectedAssetId)]);
    });
  };

  const handleStatusTransition = async (e: FormEvent) => {
    e.preventDefault();
    if (!selectedAssetId) return;
    await runAction("status-asset", async () => {
      await transitionAssetStatus(selectedAssetId, {
        new_status: statusNext,
        reason: statusReason,
      });
      setStatusReason("");
      setFeedback("Asset status updated and recorded in audit history.");
      await Promise.all([loadAll(), loadDetail(selectedAssetId)]);
    });
  };

  const handleCreateTransfer = async (e: FormEvent) => {
    e.preventDefault();
    if (!xferAssetId) return;
    await runAction("create-transfer", async () => {
      const tx = await createAssetTransfer({
        asset: xferAssetId,
        destination_department: xferDestDeptId.trim(),
        destination_location: xferDestLoc,
        reason: xferReason,
      });
      setXferDestLoc("");
      setXferReason("");
      setFeedback(`Transfer ${tx.transfer_number} requested.`);
      await loadAll();
    });
  };

  const handleCreatePmPlan = async (e: FormEvent) => {
    e.preventDefault();
    if (!pmAssetId) return;
    await runAction("create-pm", async () => {
      const plan = await createMaintenancePlan({
        plan_code: pmCode,
        asset: pmAssetId,
        title: pmTitle,
        frequency: pmFrequency,
        next_due_date: pmDueDate,
      });
      setPmCode("");
      setPmTitle("");
      setFeedback(`Scheduled preventive maintenance plan ${plan.plan_code}.`);
      await loadAll();
    });
  };

  const handleReportBreakdown = async (e: FormEvent) => {
    e.preventDefault();
    if (!bdAssetId) return;
    await runAction("report-bd", async () => {
      const bd = await reportBreakdown({
        asset_id: bdAssetId,
        problem_description: bdDesc,
        severity: bdSeverity,
      });
      setBdDesc("");
      setFeedback(`Reported breakdown ${bd.breakdown_number}.`);
      await loadAll();
    });
  };

  const handleCreateWorkOrder = async (e: FormEvent) => {
    e.preventDefault();
    if (!woAssetId) return;
    await runAction("create-wo", async () => {
      const wo = await createWorkOrder({
        asset: woAssetId,
        maintenance_type: woType,
        breakdown: woBreakdownId || null,
        description: woDesc,
      });
      setWoDesc("");
      setWoBreakdownId("");
      setFeedback(`Created work order ${wo.work_order_number}.`);
      await loadAll();
    });
  };

  const handleRecordCalibration = async (e: FormEvent) => {
    e.preventDefault();
    if (!calAssetId) return;
    await runAction("record-cal", async () => {
      const cal = await recordCalibration({
        asset: calAssetId,
        calibration_type: calType,
        calibration_date: calDate,
        due_date: calDueDate,
        provider_name: calProvider,
        result: calResult,
      });
      setCalType("");
      setCalProvider("");
      setFeedback(`Recorded calibration ${cal.calibration_number}.`);
      await loadAll();
    });
  };

  const handleCreateContract = async (e: FormEvent) => {
    e.preventDefault();
    if (!conAssetId) return;
    await runAction("create-contract", async () => {
      const c = await createContract({
        contract_number: conNumber,
        asset: conAssetId,
        contract_type: conType,
        provider_name: conProvider,
        start_date: conStartDate,
        end_date: conEndDate,
      });
      setConNumber("");
      setConProvider("");
      setFeedback(`Created contract ${c.contract_number}.`);
      await loadAll();
    });
  };

  const handleCreateVerification = async (e: FormEvent) => {
    e.preventDefault();
    await runAction("create-ver", async () => {
      const v = await createVerification({
        verification_code: verCode,
        audit_period: verPeriod,
        verification_date: verDate,
      });
      setVerCode("");
      setVerPeriod("");
      setVrVerId(v.id);
      setFeedback(`Created verification ${v.verification_code}.`);
      await loadAll();
    });
  };

  const handleRecordVerificationResult = async (e: FormEvent) => {
    e.preventDefault();
    if (!vrVerId) return;
    await runAction("create-ver-res", async () => {
      await createVerificationResult({
        verification: vrVerId,
        asset: vrOutcome === "unregistered_asset" ? null : vrAssetId || null,
        observed_location: vrLocation.trim(),
        observed_condition: vrCondition || "",
        outcome: vrOutcome,
        remarks: vrRemarks.trim(),
      });
      setVrLocation("");
      setVrRemarks("");
      setFeedback("Recorded physical asset verification result.");
      await loadAll();
    });
  };

  const handleRequestDisposal = async (e: FormEvent) => {
    e.preventDefault();
    if (!dispAssetId) return;
    await runAction("request-disp", async () => {
      const d = await requestDisposal({
        asset: dispAssetId,
        disposal_method: dispMethod,
        reason: dispReason,
      });
      setDispReason("");
      setFeedback(`Requested disposal ${d.disposal_number}.`);
      await loadAll();
    });
  };

  if (loading && !overview) {
    return <LoadingState message="Loading Asset & Equipment Management (FR-AST)..." />;
  }

  return (
    <div className="space-y-4">
      <Card className="v4-hero text-white" style={{ background: portal.accent }}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-xs uppercase tracking-wider opacity-85">
              FR-AST • Asset & Equipment Management
            </div>
            <h2 className="mt-1 text-xl font-semibold">
              Biomedical, IT & Facility Asset Lifecycle
            </h2>
          </div>
          <div className="flex flex-wrap gap-2">
            {(
              [
                ["overview", "Dashboard"],
                ["register", "Asset Register & Transfers"],
                ["maintenance", "PM, Breakdowns & WOs"],
                ["compliance", "Calibration & AMC"],
                ["audit_disposal", "Verification & Disposal"],
              ] as const
            ).map(([key, label]) => (
              <Button
                key={key}
                type="button"
                variant={subTab === key ? "default" : "secondary"}
                className="px-3 py-1.5 text-xs"
                onClick={() => setSubTab(key)}
              >
                {label}
              </Button>
            ))}
          </div>
        </div>
      </Card>

      {error ? <ErrorState message={error} onRetry={() => void loadAll()} /> : null}
      {feedback ? (
        <Card className="border-emerald-200 bg-emerald-50 text-sm text-emerald-900">
          {feedback}
        </Card>
      ) : null}

      {subTab === "overview" && overview ? (
        <div className="grid gap-4 md:grid-cols-4">
          <Card>
            <div className="text-xs text-muted">Total Registered Assets</div>
            <div className="mt-1 text-2xl font-bold text-ink">{overview.total_assets}</div>
            <div className="mt-1 text-xs text-muted">
              Operational {overview.operational_assets} • Maint {overview.under_maintenance_assets} • Quarantined{" "}
              {overview.quarantined_assets}
            </div>
          </Card>
          <Card>
            <div className="text-xs text-muted">Open Work Orders / Breakdowns</div>
            <div className="mt-1 text-2xl font-bold text-ink">
              {overview.open_work_orders} / {overview.open_breakdowns}
            </div>
            <div className="mt-1 text-xs text-muted">Overdue PM plans: {overview.overdue_pm_plans}</div>
          </Card>
          <Card>
            <div className="text-xs text-muted">Overdue Calibration / Expiring AMC</div>
            <div className="mt-1 text-2xl font-bold text-ink">
              {overview.overdue_calibrations} / {overview.expiring_contracts_30d}
            </div>
            <div className="mt-1 text-xs text-muted">Disposed / Retired: {overview.disposed_assets}</div>
          </Card>
          <Card>
            <div className="text-xs text-muted">Total Net Book Value</div>
            <div className="mt-1 text-2xl font-bold text-ink">₹{overview.total_net_book_value}</div>
          </Card>
        </div>
      ) : null}

      {subTab === "register" ? (
        <div className="space-y-4">
          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold">
                <Plus className="h-4 w-4 text-primary" /> Add Asset Category
              </h3>
              <form onSubmit={handleCreateCategory} className="grid gap-2 sm:grid-cols-2">
                <input
                  className={INPUT_CLASS}
                  placeholder="Code (e.g. CAT-ICU)"
                  value={catCode}
                  onChange={(e) => setCatCode(e.target.value)}
                  required
                />
                <input
                  className={INPUT_CLASS}
                  placeholder="Category Name"
                  value={catName}
                  onChange={(e) => setCatName(e.target.value)}
                  required
                />
                <div className="sm:col-span-2">
                  <Button type="submit" disabled={Boolean(busyKey)}>
                    {busyKey === "create-cat" ? "Saving..." : "Add Category"}
                  </Button>
                </div>
              </form>
            </Card>

            <Card>
              <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold">
                <Plus className="h-4 w-4 text-primary" /> Register Hospital Asset
              </h3>
              <form onSubmit={handleRegisterAsset} className="grid gap-2 sm:grid-cols-2">
                <input
                  className={INPUT_CLASS}
                  placeholder="Asset Name"
                  value={assetName}
                  onChange={(e) => setAssetName(e.target.value)}
                  required
                />
                <select
                  className={INPUT_CLASS}
                  value={assetCategoryId}
                  onChange={(e) => setAssetCategoryId(e.target.value)}
                >
                  {categories.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
                <input
                  className={INPUT_CLASS}
                  placeholder="Tag Number (optional auto)"
                  value={assetTagNumber}
                  onChange={(e) => setAssetTagNumber(e.target.value)}
                />
                <input
                  className={INPUT_CLASS}
                  placeholder="Serial Number (optional)"
                  value={assetSerialNumber}
                  onChange={(e) => setAssetSerialNumber(e.target.value)}
                />
                <input
                  className={INPUT_CLASS}
                  placeholder="Acquisition Cost (INR)"
                  value={assetCost}
                  onChange={(e) => setAssetCost(e.target.value)}
                />
                <input
                  className={INPUT_CLASS}
                  placeholder="Location (e.g. ICU Bay 1)"
                  value={assetLocation}
                  onChange={(e) => setAssetLocation(e.target.value)}
                />
                <div className="sm:col-span-2">
                  <Button type="submit" disabled={!assetCategoryId || Boolean(busyKey)}>
                    {busyKey === "register-asset" ? "Registering..." : "Register Asset"}
                  </Button>
                </div>
              </form>
            </Card>
          </div>

          <Card>
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Search className="h-4 w-4 text-muted" />
                <input
                  className="w-64 rounded-xl border border-line bg-surface px-3 py-1.5 text-sm"
                  placeholder="Search code, tag, serial..."
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
              </div>
              <Button
                type="button"
                variant="secondary"
                className="px-3 py-1.5 text-xs"
                disabled={Boolean(busyKey)}
                onClick={() =>
                  void runAction("export-csv", async () => {
                    await downloadAssetRegisterCsv();
                  })
                }
              >
                <Download className="mr-1 h-3.5 w-3.5" /> Export CSV
              </Button>
            </div>
            {assets.length === 0 ? (
              <EmptyState
                title="No assets found"
                description="Register hospital equipment or adjust your search filter."
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead>
                    <tr className="border-b border-line text-xs text-muted">
                      <th className="py-2 pr-3">Code / Tag / Serial</th>
                      <th className="py-2 pr-3">Asset</th>
                      <th className="py-2 pr-3">Category</th>
                      <th className="py-2 pr-3">Department / Location</th>
                      <th className="py-2 pr-3">Book Value</th>
                      <th className="py-2 pr-3">Status & Calibration</th>
                      <th className="py-2">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {assets.map((a) => (
                      <tr key={a.id} className="border-b border-line/60">
                        <td className="py-2 pr-3 font-mono text-xs">
                          <div>{a.asset_code}</div>
                          <div className="text-muted">{a.asset_tag_number}</div>
                          {a.serial_number ? <div className="text-muted">SN: {a.serial_number}</div> : null}
                        </td>
                        <td className="py-2 pr-3 font-medium">{a.name}</td>
                        <td className="py-2 pr-3">{a.category_name}</td>
                        <td className="py-2 pr-3">
                          {a.department_name || "Unassigned"} • {a.location_label || "—"}
                        </td>
                        <td className="py-2 pr-3">₹{a.net_book_value}</td>
                        <td className="py-2 pr-3">
                          <div className="flex flex-wrap items-center gap-1">
                            <StatusBadge label={a.operational_status} tone={statusTone(a.operational_status)} />
                            {a.calibration_status && a.calibration_status !== "not_required" ? (
                              <StatusBadge
                                label={`Cal: ${a.calibration_status}`}
                                tone={statusTone(a.calibration_status)}
                              />
                            ) : null}
                          </div>
                        </td>
                        <td className="py-2">
                          <Button
                            type="button"
                            variant="secondary"
                            className="px-2 py-1 text-xs"
                            onClick={() => void loadDetail(a.id)}
                          >
                            <Eye className="mr-1 h-3 w-3" /> Manage
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          {selectedDetail ? (
            <Card className="border-primary/40">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-sm font-semibold">
                    {selectedDetail.asset_code} — {selectedDetail.name}
                  </h3>
                  <div className="text-xs text-muted">
                    Annual Dep: ₹{selectedDetail.depreciation_preview.annual_depreciation} • Clinical Ready:{" "}
                    {selectedDetail.is_clinically_available === false ? "Restricted" : "Available"}
                  </div>
                </div>
                <Button
                  type="button"
                  variant="secondary"
                  className="px-2 py-1 text-xs"
                  onClick={() => {
                    setSelectedAssetId(null);
                    setSelectedDetail(null);
                  }}
                >
                  Close Detail
                </Button>
              </div>
              <div className="grid gap-4 lg:grid-cols-3">
                <form onSubmit={handleSaveAssetEdit} className="space-y-2">
                  <div className="text-xs font-semibold">Edit Asset Details</div>
                  <input className={INPUT_CLASS} value={editName} onChange={(e) => setEditName(e.target.value)} required />
                  <input className={INPUT_CLASS} placeholder="Location" value={editLocation} onChange={(e) => setEditLocation(e.target.value)} />
                  <select className={INPUT_CLASS} value={editCondition} onChange={(e) => setEditCondition(e.target.value)}>
                    <option value="excellent">Excellent</option>
                    <option value="good">Good</option>
                    <option value="fair">Fair</option>
                    <option value="poor">Poor</option>
                    <option value="damaged">Damaged</option>
                    <option value="unusable">Unusable</option>
                  </select>
                  <Button type="submit" disabled={Boolean(busyKey)}>Save Changes</Button>
                </form>

                <form onSubmit={handleStatusTransition} className="space-y-2">
                  <div className="text-xs font-semibold">Change Status</div>
                  <select className={INPUT_CLASS} value={statusNext} onChange={(e) => setStatusNext(e.target.value)}>
                    <option value="available">Available</option>
                    <option value="operational">Operational</option>
                    <option value="under_maintenance">Under Maintenance</option>
                    <option value="under_repair">Under Repair</option>
                    <option value="temporarily_unavailable">Temporarily Unavailable</option>
                    <option value="out_of_service">Out of Service</option>
                    <option value="quarantined">Quarantined</option>
                    <option value="retired">Retired</option>
                  </select>
                  <input className={INPUT_CLASS} placeholder="Status change reason" value={statusReason} onChange={(e) => setStatusReason(e.target.value)} />
                  <Button type="submit" disabled={Boolean(busyKey)}>Update Status</Button>
                </form>

                <form onSubmit={handleAllocateAsset} className="space-y-2">
                  <div className="text-xs font-semibold">Allocate Department &amp; Location</div>
                  {departments.length > 0 ? (
                    <select
                      className={INPUT_CLASS}
                      aria-label="Allocation Department"
                      value={allocDeptId}
                      onChange={(e) => setAllocDeptId(e.target.value)}
                      required
                    >
                      <option value="">Select department...</option>
                      {departments.map((d) => (
                        <option key={d.id} value={d.id}>
                          {d.code ? `${d.code} — ${d.name}` : d.name}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      className={INPUT_CLASS}
                      aria-label="Allocation Department UUID"
                      placeholder="Department UUID"
                      value={allocDeptId}
                      onChange={(e) => setAllocDeptId(e.target.value)}
                      required
                    />
                  )}
                  <input className={INPUT_CLASS} placeholder="Location Label" value={allocLocation} onChange={(e) => setAllocLocation(e.target.value)} required />
                  <Button type="submit" disabled={Boolean(busyKey)}>Allocate Asset</Button>
                </form>
              </div>
              <div className="mt-4 grid gap-4 md:grid-cols-2">
                <div>
                  <div className="mb-1 text-xs font-semibold">Status & Audit History ({selectedDetail.status_history.length})</div>
                  <ul className="space-y-1 text-xs">
                    {selectedDetail.status_history.slice(0, 6).map((h) => (
                      <li key={h.id} className="border-b border-line/40 py-1">
                        {h.previous_status || "new"} → {h.new_status} ({h.reason || "—"})
                      </li>
                    ))}
                  </ul>
                </div>
                <div>
                  <div className="mb-1 text-xs font-semibold">
                    Assignments ({selectedDetail.allocations.length}) & Maintenance ({selectedDetail.work_orders.length})
                  </div>
                  <ul className="space-y-1 text-xs">
                    {selectedDetail.allocations.slice(0, 4).map((al) => (
                      <li key={al.id} className="border-b border-line/40 py-1">
                        {al.department_name} • {al.location_label} ({al.allocation_date})
                      </li>
                    ))}
                  </ul>
                </div>
              </div>
            </Card>
          ) : null}

          <Card>
            <h3 className="mb-3 text-sm font-semibold">Asset Transfers ({transfers.length})</h3>
            <form onSubmit={handleCreateTransfer} className="mb-4 grid gap-2 sm:grid-cols-4">
              <select className={INPUT_CLASS} value={xferAssetId} onChange={(e) => setXferAssetId(e.target.value)}>
                {assets.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.asset_code} — {a.name}
                  </option>
                ))}
              </select>
              {departments.length > 0 ? (
                <select
                  className={INPUT_CLASS}
                  aria-label="Destination Department"
                  value={xferDestDeptId}
                  onChange={(e) => setXferDestDeptId(e.target.value)}
                  required
                >
                  <option value="">Select destination department...</option>
                  {departments.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.code ? `${d.code} — ${d.name}` : d.name}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  className={INPUT_CLASS}
                  aria-label="Destination Department UUID"
                  placeholder="Destination Dept UUID"
                  value={xferDestDeptId}
                  onChange={(e) => setXferDestDeptId(e.target.value)}
                  required
                />
              )}
              <input className={INPUT_CLASS} placeholder="Destination Location" value={xferDestLoc} onChange={(e) => setXferDestLoc(e.target.value)} required />
              <div className="flex gap-2">
                <input className={INPUT_CLASS} placeholder="Reason" value={xferReason} onChange={(e) => setXferReason(e.target.value)} required />
                <Button type="submit" disabled={!xferAssetId || Boolean(busyKey)}>Request</Button>
              </div>
            </form>
            {transfers.length === 0 ? (
              <EmptyState title="No transfers" description="No inter-department asset transfers recorded." />
            ) : (
              <ul className="space-y-2 text-sm">
                {transfers.map((t) => (
                  <li key={t.id} className="flex flex-wrap items-center justify-between gap-2 border-b border-line/60 pb-2">
                    <div>
                      <span className="font-medium">{t.transfer_number}</span> — {t.asset_name} (
                      {t.source_department_name || "Pool"} → {t.destination_department_name})
                    </div>
                    <div className="flex items-center gap-2">
                      <StatusBadge label={t.status} tone={statusTone(t.status)} />
                      {t.status === "requested" ? (
                        <Button
                          type="button"
                          className="px-2 py-1 text-xs"
                          disabled={Boolean(busyKey)}
                          onClick={() =>
                            void runAction(`xfer-app-${t.id}`, async () => {
                              await transferAction(t.id, "approve");
                              setFeedback(`Approved transfer ${t.transfer_number}.`);
                              await loadAll();
                            })
                          }
                        >
                          Approve
                        </Button>
                      ) : null}
                      {t.status === "approved" ? (
                        <Button
                          type="button"
                          className="px-2 py-1 text-xs"
                          disabled={Boolean(busyKey)}
                          onClick={() =>
                            void runAction(`xfer-rec-${t.id}`, async () => {
                              await transferAction(t.id, "receive");
                              setFeedback(`Received transfer ${t.transfer_number}.`);
                              await loadAll();
                            })
                          }
                        >
                          Receive
                        </Button>
                      ) : null}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      ) : null}

      {subTab === "maintenance" ? (
        <div className="space-y-4">
          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <div className="mb-3 flex items-center justify-between">
                <h3 className="flex items-center gap-2 text-sm font-semibold">
                  <Wrench className="h-4 w-4 text-primary" /> Preventive Maintenance Plans ({plans.length})
                </h3>
                <Button
                  type="button"
                  disabled={Boolean(busyKey)}
                  onClick={() =>
                    void runAction("gen-due-wos", async () => {
                      const generated = await generateDueWorkOrders();
                      setFeedback(`Generated ${generated.length} preventive work order(s).`);
                      await loadAll();
                    })
                  }
                >
                  Generate Due WOs
                </Button>
              </div>
              <form onSubmit={handleCreatePmPlan} className="mb-3 grid gap-2 sm:grid-cols-2">
                <input className={INPUT_CLASS} placeholder="Plan Code (PM-01)" value={pmCode} onChange={(e) => setPmCode(e.target.value)} required />
                <select className={INPUT_CLASS} value={pmAssetId} onChange={(e) => setPmAssetId(e.target.value)}>
                  {assets.map((a) => (
                    <option key={a.id} value={a.id}>{a.asset_code} — {a.name}</option>
                  ))}
                </select>
                <input className={INPUT_CLASS} placeholder="PM Title" value={pmTitle} onChange={(e) => setPmTitle(e.target.value)} required />
                <div className="flex gap-2">
                  <select className={INPUT_CLASS} value={pmFrequency} onChange={(e) => setPmFrequency(e.target.value)}>
                    <option value="monthly">Monthly</option>
                    <option value="quarterly">Quarterly</option>
                    <option value="half_yearly">Half-Yearly</option>
                    <option value="annual">Annual</option>
                  </select>
                  <input className={INPUT_CLASS} type="date" value={pmDueDate} onChange={(e) => setPmDueDate(e.target.value)} required />
                </div>
                <div className="sm:col-span-2">
                  <Button type="submit" disabled={!pmAssetId || Boolean(busyKey)}>Schedule PM</Button>
                </div>
              </form>
              <ul className="space-y-1 text-xs">
                {plans.map((p) => (
                  <li key={p.id} className="flex items-center justify-between border-b border-line/40 py-1">
                    <span>
                      {p.plan_code} — {p.asset_name} ({p.frequency})
                    </span>
                    <span className="flex items-center gap-2">
                      <span>Due {p.next_due_date}</span>
                      {isDateOverdue(p.next_due_date) ? <StatusBadge label="overdue" tone="error" /> : null}
                    </span>
                  </li>
                ))}
              </ul>
            </Card>

            <Card>
              <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold">
                <ShieldAlert className="h-4 w-4 text-rose-600" /> Report Breakdown & Create Work Order
              </h3>
              <form onSubmit={handleReportBreakdown} className="mb-4 grid gap-2">
                <select className={INPUT_CLASS} value={bdAssetId} onChange={(e) => setBdAssetId(e.target.value)}>
                  {assets.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.asset_code} — {a.name}
                    </option>
                  ))}
                </select>
                <div className="flex gap-2">
                  <input
                    className={INPUT_CLASS}
                    placeholder="Problem description..."
                    value={bdDesc}
                    onChange={(e) => setBdDesc(e.target.value)}
                    required
                  />
                  <select className="rounded-xl border border-line bg-surface px-2 py-2 text-sm" value={bdSeverity} onChange={(e) => setBdSeverity(e.target.value)}>
                    <option value="low">Low</option>
                    <option value="medium">Medium</option>
                    <option value="high">High</option>
                    <option value="critical">Critical</option>
                  </select>
                </div>
                <Button type="submit" disabled={!bdAssetId || Boolean(busyKey)}>
                  {busyKey === "report-bd" ? "Reporting..." : "Report Breakdown"}
                </Button>
              </form>

              <form onSubmit={handleCreateWorkOrder} className="grid gap-2 border-t border-line/60 pt-3">
                <div className="text-xs font-semibold">Create Corrective / Preventive Work Order</div>
                <div className="grid gap-2 sm:grid-cols-2">
                  <select className={INPUT_CLASS} value={woAssetId} onChange={(e) => setWoAssetId(e.target.value)}>
                    {assets.map((a) => (
                      <option key={a.id} value={a.id}>{a.asset_code} — {a.name}</option>
                    ))}
                  </select>
                  <select className={INPUT_CLASS} value={woType} onChange={(e) => setWoType(e.target.value)}>
                    <option value="corrective">Corrective</option>
                    <option value="preventive">Preventive</option>
                    <option value="inspection">Inspection</option>
                  </select>
                </div>
                <select className={INPUT_CLASS} value={woBreakdownId} onChange={(e) => setWoBreakdownId(e.target.value)}>
                  <option value="">Optional linked breakdown...</option>
                  {breakdowns
                    .filter((b) => b.status !== "closed" && (!woAssetId || b.asset === woAssetId))
                    .map((b) => (
                      <option key={b.id} value={b.id}>
                        {b.breakdown_number} — {b.problem_description}
                      </option>
                    ))}
                </select>
                <div className="flex gap-2">
                  <input className={INPUT_CLASS} placeholder="Work order scope..." value={woDesc} onChange={(e) => setWoDesc(e.target.value)} required />
                  <Button type="submit" disabled={!woAssetId || Boolean(busyKey)}>Create WO</Button>
                </div>
              </form>
            </Card>
          </div>

          <Card>
            <h3 className="mb-2 text-sm font-semibold">Breakdowns ({breakdowns.length})</h3>
            {breakdowns.length === 0 ? (
              <EmptyState title="No breakdowns" description="No equipment breakdowns reported." />
            ) : (
              <ul className="space-y-2 text-sm">
                {breakdowns.map((bd) => (
                  <li key={bd.id} className="flex flex-wrap items-center justify-between gap-2 border-b border-line/60 pb-2">
                    <div>
                      <span className="font-mono text-xs">{bd.breakdown_number}</span> — {bd.asset_name} ({bd.severity})
                      <div className="text-xs text-muted">{bd.problem_description}</div>
                    </div>
                    <StatusBadge label={bd.status} tone={statusTone(bd.status)} />
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card>
            <h3 className="mb-2 text-sm font-semibold">
              Maintenance Work Orders ({workOrders.length}) & Breakdowns ({breakdowns.length})
            </h3>
            {workOrders.length === 0 ? (
              <EmptyState title="No work orders" description="Generate preventive maintenance or report a breakdown." />
            ) : (
              <ul className="space-y-2 text-sm">
                {workOrders.map((wo) => {
                  const form = woCloseForms[wo.id] ?? {
                    work_performed: "",
                    spare_parts_summary: "",
                    labor_cost: "0.00",
                    parts_cost: "0.00",
                    service_cost: "0.00",
                  };
                  const updateForm = (patch: Partial<WoCloseFormState>) =>
                    setWoCloseForms((prev) => ({
                      ...prev,
                      [wo.id]: { ...form, ...patch },
                    }));
                  return (
                    <li key={wo.id} className="space-y-2 border-b border-line/60 pb-2">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <span className="font-mono text-xs">{wo.work_order_number}</span> — {wo.asset_name} ({wo.maintenance_type})
                          <div className="text-xs text-muted">
                            {wo.description} • Total Cost ₹{wo.total_cost}
                            {wo.status === "closed"
                              ? ` (Labor ₹${wo.labor_cost ?? "0.00"}, Parts ₹${wo.parts_cost ?? "0.00"}, Service ₹${wo.service_cost ?? "0.00"})`
                              : ""}
                          </div>
                        </div>
                        <StatusBadge label={wo.status} tone={statusTone(wo.status)} />
                      </div>
                      {wo.status !== "closed" ? (
                        <div className="grid gap-2 sm:grid-cols-6">
                          <input
                            className="rounded-lg border border-line bg-surface px-2 py-1 text-xs sm:col-span-2"
                            aria-label={`Work performed ${wo.work_order_number}`}
                            placeholder="Work performed notes"
                            value={form.work_performed}
                            onChange={(e) => updateForm({ work_performed: e.target.value })}
                          />
                          <input
                            className="rounded-lg border border-line bg-surface px-2 py-1 text-xs"
                            aria-label={`Spare parts ${wo.work_order_number}`}
                            placeholder="Spare parts summary"
                            value={form.spare_parts_summary}
                            onChange={(e) => updateForm({ spare_parts_summary: e.target.value })}
                          />
                          <input
                            type="number"
                            min="0"
                            step="0.01"
                            className="rounded-lg border border-line bg-surface px-2 py-1 text-xs"
                            aria-label={`Labor cost ${wo.work_order_number}`}
                            placeholder="Labor cost"
                            value={form.labor_cost}
                            onChange={(e) => updateForm({ labor_cost: e.target.value })}
                          />
                          <input
                            type="number"
                            min="0"
                            step="0.01"
                            className="rounded-lg border border-line bg-surface px-2 py-1 text-xs"
                            aria-label={`Parts cost ${wo.work_order_number}`}
                            placeholder="Parts cost"
                            value={form.parts_cost}
                            onChange={(e) => updateForm({ parts_cost: e.target.value })}
                          />
                          <div className="flex gap-1.5">
                            <input
                              type="number"
                              min="0"
                              step="0.01"
                              className="w-full rounded-lg border border-line bg-surface px-2 py-1 text-xs"
                              aria-label={`Service cost ${wo.work_order_number}`}
                              placeholder="Service cost"
                              value={form.service_cost}
                              onChange={(e) => updateForm({ service_cost: e.target.value })}
                            />
                            <Button
                              type="button"
                              className="shrink-0 px-2 py-1 text-xs"
                              disabled={Boolean(busyKey)}
                              onClick={() =>
                                void runAction(`close-wo-${wo.id}`, async () => {
                                  await closeWorkOrder(wo.id, {
                                    work_performed:
                                      form.work_performed.trim() || "Completed inspection & repair",
                                    spare_parts_summary: form.spare_parts_summary.trim(),
                                    labor_cost: form.labor_cost.trim() || "0.00",
                                    parts_cost: form.parts_cost.trim() || "0.00",
                                    service_cost: form.service_cost.trim() || "0.00",
                                  });
                                  setFeedback(`Closed work order ${wo.work_order_number}.`);
                                  await loadAll();
                                })
                              }
                            >
                              Close WO
                            </Button>
                          </div>
                        </div>
                      ) : null}
                    </li>
                  );
                })}
              </ul>
            )}
          </Card>
        </div>
      ) : null}

      {subTab === "compliance" ? (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card>
            <h3 className="mb-3 text-sm font-semibold">Calibrations ({calibrations.length})</h3>
            <form onSubmit={handleRecordCalibration} className="mb-4 grid gap-2 sm:grid-cols-2">
              <select className={INPUT_CLASS} value={calAssetId} onChange={(e) => setCalAssetId(e.target.value)}>
                {assets.map((a) => (
                  <option key={a.id} value={a.id}>{a.asset_code} — {a.name}</option>
                ))}
              </select>
              <input className={INPUT_CLASS} placeholder="Calibration Type" value={calType} onChange={(e) => setCalType(e.target.value)} required />
              <input className={INPUT_CLASS} type="date" value={calDate} onChange={(e) => setCalDate(e.target.value)} required />
              <input className={INPUT_CLASS} type="date" value={calDueDate} onChange={(e) => setCalDueDate(e.target.value)} required />
              <input className={INPUT_CLASS} placeholder="Calibration Lab / Provider" value={calProvider} onChange={(e) => setCalProvider(e.target.value)} required />
              <select className={INPUT_CLASS} value={calResult} onChange={(e) => setCalResult(e.target.value)}>
                <option value="passed">Passed</option>
                <option value="conditional">Conditional Pass</option>
                <option value="failed">Failed (Quarantine)</option>
              </select>
              <div className="sm:col-span-2">
                <Button type="submit" disabled={!calAssetId || Boolean(busyKey)}>Record Calibration</Button>
              </div>
            </form>
            {calibrations.length === 0 ? (
              <EmptyState title="No calibration records" description="Record biomedical equipment calibrations." />
            ) : (
              <ul className="space-y-2 text-sm">
                {calibrations.map((c) => {
                  const badgeStatus = c.calibration_status || (isDateOverdue(c.due_date) ? "overdue" : c.result);
                  return (
                    <li key={c.id} className="flex justify-between border-b border-line/60 pb-2">
                      <div>
                        <div className="font-medium">{c.calibration_number} — {c.asset_name}</div>
                        <div className="text-xs text-muted">{c.calibration_type} • Due {c.due_date}</div>
                      </div>
                      <div className="flex items-center gap-1">
                        <StatusBadge label={c.result} tone={statusTone(c.result)} />
                        {badgeStatus !== c.result ? (
                          <StatusBadge label={badgeStatus} tone={statusTone(badgeStatus)} />
                        ) : null}
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </Card>

          <Card>
            <h3 className="mb-3 text-sm font-semibold">Warranty & AMC Contracts ({contracts.length})</h3>
            <form onSubmit={handleCreateContract} className="mb-4 grid gap-2 sm:grid-cols-2">
              <input className={INPUT_CLASS} placeholder="Contract No." value={conNumber} onChange={(e) => setConNumber(e.target.value)} required />
              <select className={INPUT_CLASS} value={conAssetId} onChange={(e) => setConAssetId(e.target.value)}>
                {assets.map((a) => (
                  <option key={a.id} value={a.id}>{a.asset_code} — {a.name}</option>
                ))}
              </select>
              <select className={INPUT_CLASS} value={conType} onChange={(e) => setConType(e.target.value)}>
                <option value="warranty">Warranty</option>
                <option value="amc">AMC</option>
                <option value="cmc">CMC</option>
              </select>
              <input className={INPUT_CLASS} placeholder="Provider Name" value={conProvider} onChange={(e) => setConProvider(e.target.value)} required />
              <input className={INPUT_CLASS} type="date" value={conStartDate} onChange={(e) => setConStartDate(e.target.value)} required />
              <input className={INPUT_CLASS} type="date" value={conEndDate} onChange={(e) => setConEndDate(e.target.value)} required />
              <div className="sm:col-span-2">
                <Button type="submit" disabled={!conAssetId || Boolean(busyKey)}>Add Contract</Button>
              </div>
            </form>
            {contracts.length === 0 ? (
              <EmptyState title="No contracts" description="Add manufacturer warranty or AMC coverage." />
            ) : (
              <ul className="space-y-2 text-sm">
                {contracts.map((ct) => (
                  <li key={ct.id} className="flex justify-between border-b border-line/60 pb-2">
                    <div>
                      <div className="font-medium">{ct.contract_number} — {ct.asset_name}</div>
                      <div className="text-xs text-muted">{ct.provider_name} • Ends {ct.end_date}</div>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <StatusBadge label={ct.status} tone={statusTone(ct.status)} />
                      {ct.status !== "renewed" && ct.status !== "cancelled" ? (
                        <Button
                          type="button"
                          variant="secondary"
                          className="px-2 py-1 text-xs"
                          disabled={Boolean(busyKey)}
                          onClick={() =>
                            void runAction(`renew-con-${ct.id}`, async () => {
                              await updateContract(ct.id, { status: "renewed" });
                              setFeedback(`Marked contract ${ct.contract_number} as renewed.`);
                              await loadAll();
                            })
                          }
                        >
                          Mark Renewed
                        </Button>
                      ) : null}
                      {ct.status === "active" || ct.status === "expiring_soon" ? (
                        <Button
                          type="button"
                          variant="secondary"
                          className="px-2 py-1 text-xs"
                          disabled={Boolean(busyKey)}
                          onClick={() =>
                            void runAction(`expire-con-${ct.id}`, async () => {
                              await updateContract(ct.id, { status: "expired" });
                              setFeedback(`Marked contract ${ct.contract_number} as expired.`);
                              await loadAll();
                            })
                          }
                        >
                          Mark Expired
                        </Button>
                      ) : null}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      ) : null}

      {subTab === "audit_disposal" ? (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card>
            <h3 className="mb-3 text-sm font-semibold">Physical Asset Verifications ({verifications.length})</h3>
            <form onSubmit={handleCreateVerification} className="mb-4 grid gap-2 sm:grid-cols-3">
              <input className={INPUT_CLASS} placeholder="Audit Code" value={verCode} onChange={(e) => setVerCode(e.target.value)} required />
              <input className={INPUT_CLASS} placeholder="Period (2026 Q4)" value={verPeriod} onChange={(e) => setVerPeriod(e.target.value)} required />
              <div className="flex gap-2">
                <input className={INPUT_CLASS} type="date" value={verDate} onChange={(e) => setVerDate(e.target.value)} required />
                <Button type="submit" disabled={Boolean(busyKey)}>Create</Button>
              </div>
            </form>
            {verifications.length > 0 ? (
              <form onSubmit={handleRecordVerificationResult} className="mb-4 grid gap-2 rounded-xl border border-line/60 bg-canvas p-3">
                <div className="text-xs font-semibold text-ink">Record Asset Verification Result</div>
                <div className="grid gap-2 sm:grid-cols-3">
                  <select
                    className={INPUT_CLASS}
                    aria-label="Verification Period"
                    value={vrVerId}
                    onChange={(e) => setVrVerId(e.target.value)}
                    required
                  >
                    <option value="">Select audit period...</option>
                    {verifications.map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.verification_code} — {v.audit_period}
                      </option>
                    ))}
                  </select>
                  <select
                    className={INPUT_CLASS}
                    aria-label="Verified Asset"
                    value={vrOutcome === "unregistered_asset" ? "" : vrAssetId}
                    onChange={(e) => setVrAssetId(e.target.value)}
                    disabled={vrOutcome === "unregistered_asset"}
                  >
                    <option value="">Select asset...</option>
                    {assets.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.asset_code} — {a.name}
                      </option>
                    ))}
                  </select>
                  <select
                    className={INPUT_CLASS}
                    aria-label="Verification Outcome"
                    value={vrOutcome}
                    onChange={(e) => setVrOutcome(e.target.value)}
                  >
                    <option value="verified">Verified</option>
                    <option value="location_mismatch">Location Mismatch</option>
                    <option value="condition_mismatch">Condition Mismatch</option>
                    <option value="not_found">Not Found / Missing</option>
                    <option value="damaged">Damaged</option>
                    <option value="unregistered_asset">Unregistered Asset</option>
                  </select>
                </div>
                <div className="grid gap-2 sm:grid-cols-4">
                  <input
                    className={INPUT_CLASS}
                    aria-label="Observed Location"
                    placeholder="Observed location"
                    value={vrLocation}
                    onChange={(e) => setVrLocation(e.target.value)}
                  />
                  <select
                    className={INPUT_CLASS}
                    aria-label="Observed Condition"
                    value={vrCondition}
                    onChange={(e) => setVrCondition(e.target.value)}
                  >
                    <option value="">Condition (optional)</option>
                    <option value="excellent">Excellent</option>
                    <option value="good">Good</option>
                    <option value="fair">Fair</option>
                    <option value="poor">Poor</option>
                    <option value="damaged">Damaged</option>
                    <option value="unusable">Unusable</option>
                  </select>
                  <input
                    className={INPUT_CLASS}
                    aria-label="Verification Remarks"
                    placeholder="Remarks / findings"
                    value={vrRemarks}
                    onChange={(e) => setVrRemarks(e.target.value)}
                  />
                  <Button type="submit" disabled={!vrVerId || Boolean(busyKey)}>
                    Record Check
                  </Button>
                </div>
              </form>
            ) : null}
            {verifications.length === 0 ? (
              <EmptyState title="No verifications" description="Create a physical audit verification period." />
            ) : (
              <ul className="space-y-2 text-sm">
                {verifications.map((v) => (
                  <li key={v.id} className="border-b border-line/60 pb-2">
                    <div className="font-medium">{v.verification_code} — {v.audit_period}</div>
                    <div className="text-xs text-muted">Date {v.verification_date} • {v.results.length} checked</div>
                    {v.results.length > 0 ? (
                      <ul className="mt-1 space-y-1 pl-3 text-xs text-muted">
                        {v.results.map((r) => (
                          <li key={r.id}>
                            {r.asset_code || "Unregistered"} • {r.outcome}
                            {r.observed_location ? ` • ${r.observed_location}` : ""}
                            {r.remarks ? ` (${r.remarks})` : ""}
                          </li>
                        ))}
                      </ul>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card>
            <h3 className="mb-3 text-sm font-semibold">Asset Disposals ({disposals.length})</h3>
            <form onSubmit={handleRequestDisposal} className="mb-4 grid gap-2">
              <div className="grid gap-2 sm:grid-cols-2">
                <select className={INPUT_CLASS} value={dispAssetId} onChange={(e) => setDispAssetId(e.target.value)}>
                  {assets.map((a) => (
                    <option key={a.id} value={a.id}>{a.asset_code} — {a.name}</option>
                  ))}
                </select>
                <select className={INPUT_CLASS} value={dispMethod} onChange={(e) => setDispMethod(e.target.value)}>
                  <option value="scrap">Scrap</option>
                  <option value="sale">Sale</option>
                  <option value="donation">Donation</option>
                  <option value="return_to_supplier">Return to Supplier</option>
                </select>
              </div>
              <div className="flex gap-2">
                <input className={INPUT_CLASS} placeholder="Disposal justification..." value={dispReason} onChange={(e) => setDispReason(e.target.value)} required />
                <Button type="submit" disabled={!dispAssetId || Boolean(busyKey)}>Request</Button>
              </div>
            </form>
            {disposals.length === 0 ? (
              <EmptyState title="No disposals" description="No asset disposal requests recorded." />
            ) : (
              <ul className="space-y-2 text-sm">
                {disposals.map((d) => (
                  <li key={d.id} className="flex flex-wrap items-center justify-between gap-2 border-b border-line/60 pb-2">
                    <div>
                      <div className="font-medium">{d.disposal_number} — {d.asset_name}</div>
                      <div className="text-xs text-muted">
                        {d.disposal_method} • Book ₹{d.book_value_at_disposal}
                        {d.remarks ? ` • Remarks: ${d.remarks}` : ""}
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <StatusBadge label={d.status} tone={statusTone(d.status)} />
                      {d.status === "requested" ? (
                        <>
                          <Button
                            type="button"
                            className="px-2 py-1 text-xs"
                            disabled={Boolean(busyKey)}
                            onClick={() => setPendingDisposeId(d.id)}
                          >
                            Approve
                          </Button>
                          <Button
                            type="button"
                            variant="secondary"
                            className="px-2 py-1 text-xs"
                            disabled={Boolean(busyKey)}
                            onClick={() => {
                              setRejectDisposeTarget(d);
                              setRejectDisposeReason("");
                            }}
                          >
                            Reject
                          </Button>
                        </>
                      ) : null}
                    </div>
                  </li>
                ))}
              </ul>
            )}
            {rejectDisposeTarget ? (
              <div className="mt-3 space-y-2 rounded-xl border border-rose-300 bg-rose-50/40 p-3">
                <div className="text-xs font-semibold text-ink">
                  Reject Disposal — {rejectDisposeTarget.disposal_number}
                </div>
                <input
                  className={INPUT_CLASS}
                  aria-label="Disposal Rejection Reason"
                  placeholder="Enter rejection reason (min 3 characters)..."
                  value={rejectDisposeReason}
                  onChange={(e) => setRejectDisposeReason(e.target.value)}
                />
                <div className="flex gap-2">
                  <Button
                    type="button"
                    disabled={Boolean(busyKey)}
                    onClick={() => {
                      if (rejectDisposeReason.trim().length < 3) {
                        setError("Rejection reason must be at least 3 characters.");
                        return;
                      }
                      const target = rejectDisposeTarget;
                      const reason = rejectDisposeReason.trim();
                      setRejectDisposeTarget(null);
                      setRejectDisposeReason("");
                      void runAction(`reject-disp-${target.id}`, async () => {
                        await rejectDisposal(target.id, reason);
                        setFeedback(`Rejected disposal ${target.disposal_number}.`);
                        await loadAll();
                      });
                    }}
                  >
                    Confirm Reject
                  </Button>
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() => {
                      setRejectDisposeTarget(null);
                      setRejectDisposeReason("");
                    }}
                  >
                    Cancel
                  </Button>
                </div>
              </div>
            ) : null}
          </Card>
        </div>
      ) : null}

      {pendingDisposeId ? (
        <ConfirmDialog
          open={Boolean(pendingDisposeId)}
          title="Approve Asset Disposal"
          message="Approving this disposal retires the asset permanently from active service and creates a Finance posting reference."
          confirmLabel="Approve Disposal"
          onCancel={() => setPendingDisposeId(null)}
          onConfirm={() => {
            const id = pendingDisposeId;
            setPendingDisposeId(null);
            if (id) {
              void runAction(`approve-disp-${id}`, async () => {
                await approveDisposal(id);
                setFeedback("Asset disposal approved and posted.");
                await loadAll();
              });
            }
          }}
        />
      ) : null}
    </div>
  );
}
