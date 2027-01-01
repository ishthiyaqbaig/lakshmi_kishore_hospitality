import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  PackagePlus,
  RotateCcw,
  Search,
  ShieldCheck,
  XCircle,
} from "lucide-react";

import {
  ConfirmDialog,
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { fetchAdminDepartments } from "@/features/hr/api";
import type { HrDepartment } from "@/features/hr/types";
import type { V4PortalMeta } from "@/features/iam/portals";

import {
  acknowledgeCssdDistribution,
  advanceCssdBatch,
  advanceCssdRecall,
  advanceDecontamination,
  createCssdBatch,
  createCssdCategory,
  createCssdDistribution,
  createCssdEquipment,
  createCssdInstrument,
  createCssdPackage,
  createCssdRecall,
  createCssdReceipt,
  createCssdReturn,
  createCssdSet,
  downloadCssdCsv,
  expireCssdPackage,
  extractCssdError,
  fetchCssdBatches,
  fetchCssdCategories,
  fetchCssdDistributions,
  fetchCssdEquipment,
  fetchCssdInstruments,
  fetchCssdOverview,
  fetchCssdPackages,
  fetchCssdRecalls,
  fetchCssdReceipts,
  fetchCssdReturns,
  fetchCssdSets,
  fetchCssdTraceability,
  fetchDecontaminationOrders,
  releaseCssdBatch,
  updateCssdEquipment,
  updateCssdInstrument,
  updateCssdSet,
} from "./api";
import {
  CSSD_INPUT_CLASS,
  type CssdBatch,
  type CssdCategory,
  type CssdDecontaminationOrder,
  type CssdDistribution,
  type CssdEquipment,
  type CssdInstrument,
  type CssdInstrumentSet,
  type CssdOverviewMetrics,
  type CssdPackage,
  type CssdRecall,
  type CssdReceipt,
  type CssdReturn,
  type CssdTraceabilityRow,
} from "./types";

type CssdTab =
  | "overview"
  | "receiving"
  | "packaging"
  | "sterilization"
  | "storage"
  | "masters"
  | "traceability";

const DEFAULT_EXPIRY_DATE = () => {
  const d = new Date();
  d.setDate(d.getDate() + 30);
  return d.toISOString().slice(0, 10);
};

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

export function CssdWorkspace({ portal }: { portal: V4PortalMeta }) {
  const [tab, setTab] = useState<CssdTab>("overview");
  const [overview, setOverview] = useState<CssdOverviewMetrics | null>(null);
  const [departments, setDepartments] = useState<HrDepartment[]>([]);
  const [categories, setCategories] = useState<CssdCategory[]>([]);
  const [instruments, setInstruments] = useState<CssdInstrument[]>([]);
  const [sets, setSets] = useState<CssdInstrumentSet[]>([]);
  const [equipment, setEquipment] = useState<CssdEquipment[]>([]);
  const [receipts, setReceipts] = useState<CssdReceipt[]>([]);
  const [deconOrders, setDeconOrders] = useState<CssdDecontaminationOrder[]>([]);
  const [packages, setPackages] = useState<CssdPackage[]>([]);
  const [batches, setBatches] = useState<CssdBatch[]>([]);
  const [distributions, setDistributions] = useState<CssdDistribution[]>([]);
  const [returnsList, setReturnsList] = useState<CssdReturn[]>([]);
  const [recalls, setRecalls] = useState<CssdRecall[]>([]);
  const [traceRows, setTraceRows] = useState<CssdTraceabilityRow[]>([]);
  const [traceQuery, setTraceQuery] = useState("");

  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  // Receipt form
  const [recDeptId, setRecDeptId] = useState("");
  const [recSetId, setRecSetId] = useState("");
  const [recLocation, setRecLocation] = useState("");
  const [recCondition, setRecCondition] = useState("soiled");
  const [recExpectedQty, setRecExpectedQty] = useState(1);
  const [recReceivedQty, setRecReceivedQty] = useState(1);
  const [deconFailTarget, setDeconFailTarget] = useState<CssdDecontaminationOrder | null>(null);
  const [deconFailReason, setDeconFailReason] = useState("");

  // Packaging form
  const [pkgDeconId, setPkgDeconId] = useState("");
  const [pkgSetId, setPkgSetId] = useState("");
  const [pkgType, setPkgType] = useState("rigid_container");
  const [pkgExpiryDate, setPkgExpiryDate] = useState(DEFAULT_EXPIRY_DATE);
  const [pkgIndicatorCode, setPkgIndicatorCode] = useState("");
  const [pkgVerifiedIds, setPkgVerifiedIds] = useState<string[]>([]);
  const [pkgAllowException, setPkgAllowException] = useState(false);
  const [pkgMissingNotes, setPkgMissingNotes] = useState("");

  // Sterilization & monitoring
  const [batchEqId, setBatchEqId] = useState("");
  const [batchPkgId, setBatchPkgId] = useState("");
  const [monitorTargetId, setMonitorTargetId] = useState<string | null>(null);
  const [monPhysicalOk, setMonPhysicalOk] = useState(true);
  const [monChemResult, setMonChemResult] = useState("pass");
  const [monBioResult, setMonBioResult] = useState("pass");
  const [monNotes, setMonNotes] = useState("");

  // Distribution & Return
  const [distPkgId, setDistPkgId] = useState("");
  const [distBatchId, setDistBatchId] = useState("");
  const [distDeptId, setDistDeptId] = useState("");
  const [distLocation, setDistLocation] = useState("");
  const [retPkgId, setRetPkgId] = useState("");
  const [retDeptId, setRetDeptId] = useState("");
  const [retCondition, setRetCondition] = useState("soiled");
  const [retReason, setRetReason] = useState("");
  const [retReprocess, setRetReprocess] = useState(true);

  // Masters forms
  const [catCode, setCatCode] = useState("");
  const [catName, setCatName] = useState("");
  const [instCode, setInstCode] = useState("");
  const [instName, setInstName] = useState("");
  const [instCatId, setInstCatId] = useState("");
  const [setCode, setSetCode] = useState("");
  const [setName, setSetName] = useState("");
  const [setCatId, setSetCatId] = useState("");
  const [setMethod, setSetMethod] = useState("steam");
  const [setItemInstId, setSetItemInstId] = useState("");
  const [eqCode, setEqCode] = useState("");
  const [eqName, setEqName] = useState("");
  const [eqMethod, setEqMethod] = useState("steam");

  // Confirmation dialogs
  const [releaseTarget, setReleaseTarget] = useState<CssdBatch | null>(null);
  const [rejectTarget, setRejectTarget] = useState<CssdBatch | null>(null);
  const [rejectReason, setRejectReason] = useState("");
  const [recallTarget, setRecallTarget] = useState<CssdBatch | null>(null);
  const [recallReason, setRecallReason] = useState("");
  const [closeRecallTarget, setCloseRecallTarget] = useState<CssdRecall | null>(null);
  const [recallDisposition, setRecallDisposition] = useState("");

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [
        ov,
        depts,
        cats,
        insts,
        sList,
        eqList,
        recs,
        decs,
        pkgs,
        bts,
        dists,
        rets,
        rcls,
        traces,
      ] = await Promise.all([
        fetchCssdOverview(),
        safeFetchList(fetchAdminDepartments),
        safeFetchList(fetchCssdCategories),
        safeFetchList(fetchCssdInstruments),
        safeFetchList(fetchCssdSets),
        safeFetchList(fetchCssdEquipment),
        safeFetchList(fetchCssdReceipts),
        safeFetchList(fetchDecontaminationOrders),
        safeFetchList(fetchCssdPackages),
        safeFetchList(fetchCssdBatches),
        safeFetchList(fetchCssdDistributions),
        safeFetchList(fetchCssdReturns),
        safeFetchList(fetchCssdRecalls),
        safeFetchList(() => fetchCssdTraceability("")),
      ]);
      setOverview(ov);
      setDepartments(depts);
      setCategories(cats);
      setInstruments(insts);
      setSets(sList);
      setEquipment(eqList);
      setReceipts(recs);
      setDeconOrders(decs);
      setPackages(pkgs);
      setBatches(bts);
      setDistributions(dists);
      setReturnsList(rets);
      setRecalls(rcls);
      setTraceRows(traces);

      setRecDeptId((p) => p || depts[0]?.id || "");
      setRecSetId((p) => p || sList.find((s) => s.is_active !== false)?.id || sList[0]?.id || "");
      setPkgSetId((p) => p || sList.find((s) => s.is_active !== false)?.id || sList[0]?.id || "");
      setBatchEqId((p) => p || eqList.find((e) => e.operational_status === "available")?.id || eqList[0]?.id || "");
      setDistDeptId((p) => p || depts[0]?.id || "");
      setRetDeptId((p) => p || depts[0]?.id || "");
      setInstCatId((p) => p || cats[0]?.id || "");
      setSetCatId((p) => p || cats[0]?.id || "");
    } catch (err) {
      setError(extractCssdError(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const runAction = async (fn: () => Promise<void>) => {
    setError(null);
    setFeedback(null);
    setSubmitting(true);
    try {
      await fn();
    } catch (err) {
      setError(extractCssdError(err));
    } finally {
      setSubmitting(false);
    }
  };

  const selectedPkgSet = sets.find((s) => s.id === pkgSetId);
  useEffect(() => {
    const items = selectedPkgSet?.items ?? [];
    setPkgVerifiedIds(items.map((it) => it.instrument));
  }, [pkgSetId, selectedPkgSet]);

  const handleSelectPkgDecon = (deconId: string) => {
    setPkgDeconId(deconId);
    const match = deconOrders.find((d) => d.id === deconId);
    if (match?.instrument_set) {
      setPkgSetId(match.instrument_set);
    }
  };

  const handleSelectDistPkg = (pkgId: string) => {
    setDistPkgId(pkgId);
    const pkg = packages.find((p) => p.id === pkgId);
    if (pkg?.latest_batch_id) {
      setDistBatchId(pkg.latest_batch_id);
    } else {
      const matchingBatch = batches.find(
        (b) => b.cycle_status === "released" && pkg && b.package_codes.includes(pkg.package_code),
      );
      setDistBatchId(matchingBatch?.id || "");
    }
  };

  const handleReceiveDirty = async (e: FormEvent) => {
    e.preventDefault();
    await runAction(async () => {
      const r = await createCssdReceipt({
        source_department: recDeptId,
        source_location: recLocation.trim(),
        instrument_set: recSetId,
        condition_on_receipt: recCondition,
        received_at: new Date().toISOString(),
        expected_quantity: recExpectedQty,
        received_quantity: recReceivedQty,
      });
      setRecLocation("");
      setFeedback(`Dirty receipt ${r.receipt_code} logged and queued for decontamination.`);
      await loadAll();
    });
  };

  const handlePackageSet = async (e: FormEvent) => {
    e.preventDefault();
    if (!pkgDeconId) {
      setError("Select an inspection-passed decontamination work order before packaging.");
      return;
    }
    await runAction(async () => {
      const payload: Record<string, unknown> = {
        instrument_set: pkgSetId,
        decontamination_order: pkgDeconId,
        packaging_type: pkgType,
        packaged_at: new Date().toISOString(),
        expiry_date: pkgExpiryDate || null,
        indicator_strip_code: pkgIndicatorCode.trim(),
        allow_incomplete_exception: pkgAllowException,
        missing_items_notes: pkgMissingNotes.trim(),
      };
      if (selectedPkgSet?.items && selectedPkgSet.items.length > 0) {
        payload.verified_item_ids = pkgVerifiedIds;
      }
      const p = await createCssdPackage(payload);
      setPkgDeconId("");
      setPkgIndicatorCode("");
      setPkgMissingNotes("");
      setPkgAllowException(false);
      setFeedback(`Packaged set ${p.package_code} (${p.assembly_status}).`);
      await loadAll();
    });
  };

  const handleCreateBatch = async (e: FormEvent) => {
    e.preventDefault();
    if (!batchPkgId) {
      setError("Select a packaged set to load into the sterilization batch.");
      return;
    }
    const eq = equipment.find((item) => item.id === batchEqId);
    await runAction(async () => {
      const b = await createCssdBatch({
        equipment: batchEqId,
        sterilization_method: eq?.sterilization_method || "steam",
        package_ids: [batchPkgId],
      });
      setBatchPkgId("");
      setFeedback(`Created sterilization batch ${b.batch_code}.`);
      await loadAll();
    });
  };

  const handleSubmitMonitoring = async (
    batchId: string,
    targetStatus: "monitoring_pending" | "passed" | "failed",
  ) => {
    await runAction(async () => {
      const b = await advanceCssdBatch(batchId, {
        cycle_status: targetStatus,
        physical_params_ok: monPhysicalOk,
        chemical_indicator_result: monChemResult,
        biological_indicator_result: monBioResult,
        monitoring_notes: monNotes.trim(),
      });
      setMonitorTargetId(null);
      setMonNotes("");
      setFeedback(`Updated batch ${b.batch_code} to '${b.cycle_status}'.`);
      await loadAll();
    });
  };

  const handleConfirmRelease = async () => {
    if (!releaseTarget) return;
    await runAction(async () => {
      await releaseCssdBatch(releaseTarget.id, {
        decision: "released",
        remarks: "Verified and released via CSSD workspace",
      });
      setFeedback(`Batch ${releaseTarget.batch_code} released to sterile storage.`);
      setReleaseTarget(null);
      await loadAll();
    });
  };

  const handleConfirmReject = async () => {
    if (!rejectTarget) return;
    if (!rejectReason.trim()) {
      setError("Rejection reason is required.");
      return;
    }
    await runAction(async () => {
      await releaseCssdBatch(rejectTarget.id, {
        decision: "rejected",
        rejection_reason: rejectReason.trim(),
      });
      setFeedback(`Batch ${rejectTarget.batch_code} rejected and packages quarantined.`);
      setRejectTarget(null);
      setRejectReason("");
      await loadAll();
    });
  };

  const handleConfirmRecall = async () => {
    if (!recallTarget) return;
    if (!recallReason.trim()) {
      setError("Recall reason is required.");
      return;
    }
    await runAction(async () => {
      const r = await createCssdRecall({
        batch: recallTarget.id,
        reason: recallReason.trim(),
      });
      setFeedback(`Recall ${r.recall_code} initiated for batch ${recallTarget.batch_code}.`);
      setRecallTarget(null);
      setRecallReason("");
      await loadAll();
    });
  };

  const handleCloseRecall = async () => {
    if (!closeRecallTarget) return;
    if (!recallDisposition.trim()) {
      setError("Disposition notes are required before closing a recall.");
      return;
    }
    await runAction(async () => {
      const updated = await advanceCssdRecall(closeRecallTarget.id, {
        status: "closed",
        disposition_notes: recallDisposition.trim(),
      });
      setFeedback(`Recall ${updated.recall_code} closed.`);
      setCloseRecallTarget(null);
      setRecallDisposition("");
      await loadAll();
    });
  };

  const handleDistribute = async (e: FormEvent) => {
    e.preventDefault();
    await runAction(async () => {
      const d = await createCssdDistribution({
        package: distPkgId,
        batch: distBatchId,
        destination_department: distDeptId,
        destination_location: distLocation.trim(),
        issued_at: new Date().toISOString(),
      });
      setDistPkgId("");
      setDistBatchId("");
      setDistLocation("");
      setFeedback(`Issued sterile package (${d.distribution_code}). Awaiting department acknowledgement.`);
      await loadAll();
    });
  };

  const handleRecordReturn = async (e: FormEvent) => {
    e.preventDefault();
    await runAction(async () => {
      const ret = await createCssdReturn({
        package: retPkgId,
        returning_department: retDeptId,
        return_condition: retCondition,
        reason: retReason.trim(),
        returned_at: new Date().toISOString(),
        reprocessing_triggered: retReprocess,
      });
      setRetPkgId("");
      setRetReason("");
      setFeedback(
        `Return ${ret.return_code} recorded (package quarantined${ret.reprocessing_triggered ? " & queued for reprocessing" : ""}).`,
      );
      await loadAll();
    });
  };

  const handleSearchTraceability = async (e: FormEvent) => {
    e.preventDefault();
    await runAction(async () => {
      const rows = await fetchCssdTraceability(traceQuery.trim());
      setTraceRows(rows);
    });
  };

  if (loading && !overview) return <LoadingState message="Loading CSSD operations..." />;

  const passedDeconOrders = deconOrders.filter((d) => d.status === "inspection_passed");
  const returnablePackages = packages.filter((p) =>
    ["issued", "recalled", "expired", "sterile_stored"].includes(p.assembly_status),
  );

  return (
    <div className="space-y-4">
      <Card className="v4-hero text-white" style={{ background: portal.accent }}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-bold">
              Central Sterile Services Department (FR-CSSD)
            </h1>
            <p className="text-sm opacity-90">
              End-to-end instrument traceability: receipt, decontamination, packaging, sterilization release &amp; recall.
            </p>
          </div>
          <Button
            type="button"
            variant="secondary"
            disabled={submitting}
            onClick={() =>
              void downloadCssdCsv().catch((err) => setError(extractCssdError(err)))
            }
          >
            <Download className="mr-1.5 h-4 w-4" aria-hidden="true" />
            Export Batches CSV
          </Button>
        </div>
      </Card>

      <div className="flex flex-wrap gap-2">
        {(
          [
            ["overview", "Dashboard"],
            ["receiving", `Receipt & Decon (${receipts.length})`],
            ["packaging", `Assembly & Packaging (${packages.length})`],
            ["sterilization", `Sterilization (${batches.length})`],
            ["storage", "Storage & Distribution"],
            ["masters", "Masters & Equipment"],
            ["traceability", "Traceability"],
          ] as Array<[CssdTab, string]>
        ).map(([id, label]) => (
          <Button
            key={id}
            type="button"
            variant={tab === id ? "default" : "secondary"}
            onClick={() => setTab(id)}
          >
            {label}
          </Button>
        ))}
      </div>

      {error && <ErrorState message={error} onRetry={loadAll} />}
      {feedback && (
        <Card className="border-emerald-300 bg-emerald-50 text-sm text-emerald-900">
          {feedback}
        </Card>
      )}

      {tab === "overview" && overview && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
          <Card>
            <div className="text-xs text-muted">Dirty Receipts</div>
            <div className="text-2xl font-bold">{overview.dirty_receipts}</div>
          </Card>
          <Card>
            <div className="text-xs text-muted">Pending Decon</div>
            <div className="text-2xl font-bold text-amber-700">
              {overview.pending_decontamination}
            </div>
          </Card>
          <Card>
            <div className="text-xs text-muted">Packaged Awaiting Cycle</div>
            <div className="text-2xl font-bold">{overview.packaged_awaiting_cycle}</div>
          </Card>
          <Card>
            <div className="text-xs text-muted">Active Cycles</div>
            <div className="text-2xl font-bold">{overview.active_cycles}</div>
          </Card>
          <Card>
            <div className="text-xs text-muted">Awaiting Release</div>
            <div className="text-2xl font-bold">{overview.batches_awaiting_release}</div>
          </Card>
          <Card>
            <div className="text-xs text-muted">Available Sterile</div>
            <div className="text-2xl font-bold text-emerald-700">
              {overview.available_sterile_packages}
            </div>
          </Card>
          <Card>
            <div className="text-xs text-muted">Issued Packages</div>
            <div className="text-2xl font-bold">{overview.issued_packages}</div>
          </Card>
          <Card>
            <div className="text-xs text-muted">Failed / Rejected Batches</div>
            <div className="text-2xl font-bold text-red-700">{overview.failed_batches}</div>
          </Card>
          <Card>
            <div className="text-xs text-muted">Recalled / Quarantined</div>
            <div className="text-2xl font-bold text-red-700">
              {overview.recalled_or_quarantined}
            </div>
          </Card>
          <Card>
            <div className="text-xs text-muted">Open Recalls</div>
            <div className="text-2xl font-bold text-red-700">{overview.open_recalls}</div>
          </Card>
        </div>
      )}

      {tab === "receiving" && (
        <div className="space-y-4">
          <Card className="space-y-3">
            <h2 className="text-sm font-semibold text-ink">Receive Dirty Instrument Set</h2>
            <form onSubmit={handleReceiveDirty} className="grid grid-cols-1 gap-2 md:grid-cols-6">
              <select
                className={CSSD_INPUT_CLASS}
                aria-label="Source Department"
                value={recDeptId}
                onChange={(e) => setRecDeptId(e.target.value)}
                required
              >
                {departments.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name}
                  </option>
                ))}
              </select>
              <select
                className={CSSD_INPUT_CLASS}
                aria-label="Instrument Set"
                value={recSetId}
                onChange={(e) => setRecSetId(e.target.value)}
                required
              >
                {sets
                  .filter((s) => s.is_active !== false)
                  .map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.set_code} - {s.name}
                    </option>
                  ))}
              </select>
              <input
                className={CSSD_INPUT_CLASS}
                aria-label="Source Location"
                placeholder="e.g. OT-1"
                value={recLocation}
                onChange={(e) => setRecLocation(e.target.value)}
              />
              <select
                className={CSSD_INPUT_CLASS}
                aria-label="Condition on Receipt"
                value={recCondition}
                onChange={(e) => setRecCondition(e.target.value)}
              >
                <option value="soiled">Heavily Soiled</option>
                <option value="good">Intact / Expected</option>
                <option value="damaged">Damaged</option>
                <option value="incomplete">Missing Items</option>
              </select>
              <div className="flex gap-1">
                <input
                  type="number"
                  min={1}
                  className={CSSD_INPUT_CLASS}
                  aria-label="Expected Quantity"
                  title="Expected Qty"
                  value={recExpectedQty}
                  onChange={(e) => setRecExpectedQty(Number(e.target.value))}
                />
                <input
                  type="number"
                  min={1}
                  className={CSSD_INPUT_CLASS}
                  aria-label="Received Quantity"
                  title="Received Qty"
                  value={recReceivedQty}
                  onChange={(e) => setRecReceivedQty(Number(e.target.value))}
                />
              </div>
              <Button type="submit" disabled={submitting}>
                <PackagePlus className="mr-1.5 h-4 w-4" aria-hidden="true" />
                Log Dirty Receipt
              </Button>
            </form>
          </Card>

          <Card className="space-y-2">
            <h2 className="text-sm font-semibold text-ink">Decontamination Queue</h2>
            {deconOrders.length === 0 ? (
              <EmptyState title="No decontamination orders" description="Receive dirty instruments above." />
            ) : (
              <ul className="divide-y divide-line text-sm">
                {deconOrders.map((d) => (
                  <li key={d.id} className="space-y-2 py-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <div className="font-medium">
                          {d.order_code} (Receipt: {d.receipt_code}
                          {d.instrument_set_name ? ` • ${d.instrument_set_name}` : ""})
                        </div>
                        <div className="text-xs text-muted">
                          {d.workstation} • {d.cleaning_method}
                          {d.rejection_reason ? ` • Rejection: ${d.rejection_reason}` : ""}
                        </div>
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        <StatusBadge
                          label={d.status}
                          tone={
                            d.status === "inspection_passed"
                              ? "ok"
                              : d.status === "inspection_failed" || d.status === "reprocessing_required"
                                ? "error"
                                : "warn"
                          }
                        />
                        {d.status === "pending" && (
                          <Button
                            type="button"
                            variant="secondary"
                            disabled={submitting}
                            onClick={() =>
                              void runAction(async () => {
                                await advanceDecontamination(d.id, { status: "in_progress" });
                                await loadAll();
                              })
                            }
                          >
                            Start Decon
                          </Button>
                        )}
                        {d.status === "in_progress" && (
                          <Button
                            type="button"
                            variant="secondary"
                            disabled={submitting}
                            onClick={() =>
                              void runAction(async () => {
                                await advanceDecontamination(d.id, { status: "completed" });
                                await loadAll();
                              })
                            }
                          >
                            Complete Decon
                          </Button>
                        )}
                        {d.status === "completed" && (
                          <>
                            <Button
                              type="button"
                              disabled={submitting}
                              onClick={() =>
                                void runAction(async () => {
                                  await advanceDecontamination(d.id, {
                                    status: "inspection_passed",
                                  });
                                  await loadAll();
                                })
                              }
                            >
                              Pass Inspection
                            </Button>
                            <Button
                              type="button"
                              variant="danger"
                              disabled={submitting}
                              onClick={() => {
                                setDeconFailTarget(d);
                                setDeconFailReason("");
                              }}
                            >
                              Fail Inspection
                            </Button>
                          </>
                        )}
                        {d.status === "inspection_failed" && (
                          <Button
                            type="button"
                            variant="secondary"
                            disabled={submitting}
                            onClick={() =>
                              void runAction(async () => {
                                await advanceDecontamination(d.id, {
                                  status: "reprocessing_required",
                                });
                                await loadAll();
                              })
                            }
                          >
                            Queue Reprocessing
                          </Button>
                        )}
                        {d.status === "reprocessing_required" && (
                          <Button
                            type="button"
                            variant="secondary"
                            disabled={submitting}
                            onClick={() =>
                              void runAction(async () => {
                                await advanceDecontamination(d.id, { status: "in_progress" });
                                await loadAll();
                              })
                            }
                          >
                            Restart Decon
                          </Button>
                        )}
                      </div>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card className="space-y-2">
            <h2 className="text-sm font-semibold text-ink">Recent Dirty Receipts</h2>
            {receipts.length === 0 ? (
              <EmptyState title="No receipts logged" description="Log a dirty instrument set above." />
            ) : (
              <ul className="divide-y divide-line text-sm">
                {receipts.map((r) => (
                  <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 py-1.5">
                    <div>
                      <span className="font-medium">{r.receipt_code}</span> —{" "}
                      {r.instrument_set_name ?? r.instrument_name ?? "Instrument"} from{" "}
                      {r.source_department_name} ({r.source_location || "Dept"}) • Qty{" "}
                      {r.received_quantity}/{r.expected_quantity ?? r.received_quantity} (
                      {r.condition_on_receipt})
                    </div>
                    <StatusBadge
                      label={r.status}
                      tone={r.status === "discrepancy" ? "warn" : "neutral"}
                    />
                  </li>
                ))}
              </ul>
            )}
          </Card>

          {deconFailTarget && (
            <Card className="space-y-2 border-red-300 bg-red-50/40">
              <div className="text-sm font-semibold text-ink">
                Fail Decontamination Inspection — {deconFailTarget.order_code}
              </div>
              <input
                className={CSSD_INPUT_CLASS}
                aria-label="Decontamination Rejection Reason"
                placeholder="Enter contamination or damage reason..."
                value={deconFailReason}
                onChange={(e) => setDeconFailReason(e.target.value)}
              />
              <div className="flex gap-2">
                <Button
                  type="button"
                  variant="danger"
                  disabled={submitting}
                  onClick={() => {
                    if (!deconFailReason.trim()) {
                      setError("Rejection reason is required to fail decontamination inspection.");
                      return;
                    }
                    void runAction(async () => {
                      await advanceDecontamination(deconFailTarget.id, {
                        status: "inspection_failed",
                        rejection_reason: deconFailReason.trim(),
                      });
                      setDeconFailTarget(null);
                      setDeconFailReason("");
                      await loadAll();
                    });
                  }}
                >
                  Confirm Fail Inspection
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => {
                    setDeconFailTarget(null);
                    setDeconFailReason("");
                  }}
                >
                  Cancel
                </Button>
              </div>
            </Card>
          )}
        </div>
      )}

      {tab === "packaging" && (
        <div className="space-y-4">
          <Card className="space-y-3">
            <h2 className="text-sm font-semibold text-ink">Assemble &amp; Package Instrument Set</h2>
            <form onSubmit={handlePackageSet} className="space-y-3">
              <div className="grid grid-cols-1 gap-2 md:grid-cols-5">
                <select
                  className={CSSD_INPUT_CLASS}
                  aria-label="Decontamination Order"
                  value={pkgDeconId}
                  onChange={(e) => handleSelectPkgDecon(e.target.value)}
                  required
                >
                  <option value="">Select passed decon order...</option>
                  {passedDeconOrders.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.order_code} ({d.receipt_code})
                    </option>
                  ))}
                </select>
                <select
                  className={CSSD_INPUT_CLASS}
                  aria-label="Set to Package"
                  value={pkgSetId}
                  onChange={(e) => setPkgSetId(e.target.value)}
                  required
                >
                  {sets
                    .filter((s) => s.is_active !== false)
                    .map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name}
                      </option>
                    ))}
                </select>
                <select
                  className={CSSD_INPUT_CLASS}
                  aria-label="Packaging Type"
                  value={pkgType}
                  onChange={(e) => setPkgType(e.target.value)}
                >
                  <option value="rigid_container">Rigid Container</option>
                  <option value="wrap">CSR Wrap</option>
                  <option value="pouch">Sterilization Pouch</option>
                  <option value="tray">Wrapped Tray</option>
                </select>
                <input
                  type="date"
                  className={CSSD_INPUT_CLASS}
                  aria-label="Package Expiry Date"
                  value={pkgExpiryDate}
                  onChange={(e) => setPkgExpiryDate(e.target.value)}
                  required
                />
                <input
                  className={CSSD_INPUT_CLASS}
                  aria-label="Indicator Strip Code"
                  placeholder="Internal strip code"
                  value={pkgIndicatorCode}
                  onChange={(e) => setPkgIndicatorCode(e.target.value)}
                />
              </div>

              {selectedPkgSet?.items && selectedPkgSet.items.length > 0 && (
                <div className="rounded-lg border border-line p-2.5 text-xs">
                  <div className="mb-1.5 font-medium text-ink">Verify Set Instruments Present:</div>
                  <div className="flex flex-wrap gap-3">
                    {selectedPkgSet.items.map((item) => {
                      const checked = pkgVerifiedIds.includes(item.instrument);
                      return (
                        <label key={item.instrument} className="flex items-center gap-1.5">
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={(e) => {
                              setPkgVerifiedIds((prev) =>
                                e.target.checked
                                  ? [...prev, item.instrument]
                                  : prev.filter((id) => id !== item.instrument),
                              );
                            }}
                          />
                          <span>
                            {item.instrument_code} — {item.instrument_name} (x{item.required_quantity}
                            {item.is_mandatory ? ", Mandatory" : ""})
                          </span>
                        </label>
                      );
                    })}
                  </div>
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    <label className="flex items-center gap-1.5">
                      <input
                        type="checkbox"
                        checked={pkgAllowException}
                        onChange={(e) => setPkgAllowException(e.target.checked)}
                      />
                      <span>Approved incomplete-set exception</span>
                    </label>
                    {pkgAllowException && (
                      <input
                        className={`${CSSD_INPUT_CLASS} max-w-sm`}
                        placeholder="Exception reason / missing item notes"
                        value={pkgMissingNotes}
                        onChange={(e) => setPkgMissingNotes(e.target.value)}
                      />
                    )}
                  </div>
                </div>
              )}

              <Button type="submit" disabled={submitting}>
                Create Package
              </Button>
            </form>
          </Card>
          <Card>
            <h2 className="mb-2 text-sm font-semibold text-ink">Packaged &amp; Sterile Stock Inventory</h2>
            {packages.length === 0 ? (
              <EmptyState title="No packages created" description="Assemble and package a cleaned set above." />
            ) : (
              <ul className="divide-y divide-line text-sm">
                {packages.map((p) => (
                  <li key={p.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                    <div>
                      <div className="font-medium">
                        {p.package_code} — {p.instrument_set_name}
                      </div>
                      <div className="text-xs text-muted">
                        Type: {p.packaging_type} • Expiry: {p.expiry_date ?? "Not recorded"}
                        {p.latest_batch_code ? ` • Batch: ${p.latest_batch_code}` : ""}
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <StatusBadge
                        label={p.assembly_status}
                        tone={
                          p.assembly_status === "sterile_stored"
                            ? "ok"
                            : p.assembly_status === "recalled" ||
                                p.assembly_status === "quarantined" ||
                                p.assembly_status === "expired"
                              ? "error"
                              : "neutral"
                        }
                      />
                      {["packaged", "sterile_stored", "issued"].includes(p.assembly_status) && (
                        <Button
                          type="button"
                          variant="secondary"
                          disabled={submitting}
                          onClick={() =>
                            void runAction(async () => {
                              await expireCssdPackage(p.id);
                              setFeedback(`Package ${p.package_code} marked expired.`);
                              await loadAll();
                            })
                          }
                        >
                          Mark Expired
                        </Button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      )}

      {tab === "sterilization" && (
        <div className="space-y-4">
          <Card className="space-y-3">
            <h2 className="text-sm font-semibold text-ink">Load Sterilization Batch</h2>
            <form onSubmit={handleCreateBatch} className="grid grid-cols-1 gap-2 md:grid-cols-3">
              <select
                className={CSSD_INPUT_CLASS}
                aria-label="Equipment"
                value={batchEqId}
                onChange={(e) => setBatchEqId(e.target.value)}
                required
              >
                {equipment
                  .filter((eq) => eq.is_active !== false)
                  .map((eq) => (
                    <option key={eq.id} value={eq.id}>
                      {eq.name} [{eq.sterilization_method}] ({eq.operational_status})
                    </option>
                  ))}
              </select>
              <select
                className={CSSD_INPUT_CLASS}
                aria-label="Packaged Set"
                value={batchPkgId}
                onChange={(e) => setBatchPkgId(e.target.value)}
                required
              >
                <option value="">Select packaged set...</option>
                {packages
                  .filter((p) => p.assembly_status === "packaged")
                  .map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.package_code} — {p.instrument_set_name}
                    </option>
                  ))}
              </select>
              <Button type="submit" disabled={submitting}>
                Load Batch
              </Button>
            </form>
          </Card>

          <Card>
            <ul className="divide-y divide-line text-sm">
              {batches.map((b) => (
                <li key={b.id} className="space-y-2 py-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <div className="font-medium">
                        {b.batch_code} — {b.equipment_name} ({b.sterilization_method})
                      </div>
                      <div className="text-xs text-muted">
                        Packages: {b.package_codes.join(", ")} • Phys:{" "}
                        {b.physical_params_ok ? "OK" : "Pending"} • Chem:{" "}
                        {b.chemical_indicator_result} • Bio: {b.biological_indicator_result}
                      </div>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <StatusBadge
                        label={b.cycle_status}
                        tone={
                          b.cycle_status === "released"
                            ? "ok"
                            : b.cycle_status === "recalled" ||
                                b.cycle_status === "rejected" ||
                                b.cycle_status === "failed"
                              ? "error"
                              : "warn"
                        }
                      />
                      {b.cycle_status === "loaded" && (
                        <Button
                          type="button"
                          variant="secondary"
                          disabled={submitting}
                          onClick={() =>
                            void runAction(async () => {
                              await advanceCssdBatch(b.id, { cycle_status: "running" });
                              await loadAll();
                            })
                          }
                        >
                          Start Cycle
                        </Button>
                      )}
                      {["running", "completed", "monitoring_pending"].includes(b.cycle_status) && (
                        <Button
                          type="button"
                          variant="secondary"
                          disabled={submitting}
                          onClick={() => {
                            setMonitorTargetId(monitorTargetId === b.id ? null : b.id);
                            setMonPhysicalOk(true);
                            setMonChemResult("pass");
                            setMonBioResult("pass");
                            setMonNotes(b.monitoring_notes || "");
                          }}
                        >
                          Record Monitoring
                        </Button>
                      )}
                      {b.cycle_status === "passed" && (
                        <Button type="button" disabled={submitting} onClick={() => setReleaseTarget(b)}>
                          <ShieldCheck className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                          Release Batch
                        </Button>
                      )}
                      {["loaded", "running", "completed", "monitoring_pending", "passed", "failed"].includes(
                        b.cycle_status,
                      ) && (
                        <Button
                          type="button"
                          variant="danger"
                          disabled={submitting}
                          onClick={() => {
                            setRejectTarget(b);
                            setRejectReason("");
                          }}
                        >
                          <XCircle className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                          Reject
                        </Button>
                      )}
                      {b.cycle_status === "released" && (
                        <Button
                          type="button"
                          variant="danger"
                          disabled={submitting}
                          onClick={() => {
                            setRecallTarget(b);
                            setRecallReason("");
                          }}
                        >
                          <AlertTriangle className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                          Recall
                        </Button>
                      )}
                    </div>
                  </div>

                  {monitorTargetId === b.id && (
                    <div className="rounded-lg border border-line bg-canvas p-3 text-xs">
                      <div className="grid grid-cols-1 gap-2 md:grid-cols-4">
                        <label className="flex items-center gap-1.5">
                          <input
                            type="checkbox"
                            checked={monPhysicalOk}
                            onChange={(e) => setMonPhysicalOk(e.target.checked)}
                          />
                          <span>Physical Params Verified OK</span>
                        </label>
                        <select
                          className={CSSD_INPUT_CLASS}
                          aria-label="Chemical Indicator"
                          value={monChemResult}
                          onChange={(e) => setMonChemResult(e.target.value)}
                        >
                          <option value="pass">Chemical: Pass</option>
                          <option value="fail">Chemical: Fail</option>
                          <option value="pending">Chemical: Pending</option>
                        </select>
                        <select
                          className={CSSD_INPUT_CLASS}
                          aria-label="Biological Indicator"
                          value={monBioResult}
                          onChange={(e) => setMonBioResult(e.target.value)}
                        >
                          <option value="pass">Biological: Pass</option>
                          <option value="fail">Biological: Fail</option>
                          <option value="pending">Biological: Pending</option>
                          <option value="not_required">Biological: Not Required</option>
                        </select>
                        <input
                          className={CSSD_INPUT_CLASS}
                          placeholder="Monitoring notes"
                          value={monNotes}
                          onChange={(e) => setMonNotes(e.target.value)}
                        />
                      </div>
                      <div className="mt-2 flex flex-wrap gap-2">
                        <Button
                          type="button"
                          disabled={submitting}
                          onClick={() => void handleSubmitMonitoring(b.id, "passed")}
                        >
                          Mark Cycle Passed
                        </Button>
                        <Button
                          type="button"
                          variant="secondary"
                          disabled={submitting}
                          onClick={() => void handleSubmitMonitoring(b.id, "monitoring_pending")}
                        >
                          Save Monitoring Pending
                        </Button>
                        <Button
                          type="button"
                          variant="danger"
                          disabled={submitting}
                          onClick={() => void handleSubmitMonitoring(b.id, "failed")}
                        >
                          Fail Cycle
                        </Button>
                      </div>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          </Card>

          <ConfirmDialog
            open={Boolean(releaseTarget)}
            title="Confirm Batch Release"
            message={
              releaseTarget
                ? `Release sterilization batch ${releaseTarget.batch_code} to sterile storage? All indicators must have passed.`
                : ""
            }
            confirmLabel="Release Batch"
            onConfirm={handleConfirmRelease}
            onCancel={() => setReleaseTarget(null)}
          />
          {rejectTarget && (
            <Card className="space-y-2 border-red-300 bg-red-50/40">
              <div className="text-sm font-semibold text-ink">
                Reject Sterilization Batch — {rejectTarget.batch_code}
              </div>
              <input
                className={CSSD_INPUT_CLASS}
                aria-label="Batch Rejection Reason"
                placeholder="Enter mandatory rejection reason..."
                value={rejectReason}
                onChange={(e) => setRejectReason(e.target.value)}
              />
              <div className="flex gap-2">
                <Button
                  type="button"
                  variant="danger"
                  disabled={submitting}
                  onClick={() => void handleConfirmReject()}
                >
                  Confirm Reject Batch
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => {
                    setRejectTarget(null);
                    setRejectReason("");
                  }}
                >
                  Cancel
                </Button>
              </div>
            </Card>
          )}
          {recallTarget && (
            <Card className="space-y-2 border-red-300 bg-red-50/40">
              <div className="text-sm font-semibold text-ink">
                Initiate Batch Recall — {recallTarget.batch_code}
              </div>
              <input
                className={CSSD_INPUT_CLASS}
                aria-label="Batch Recall Reason"
                placeholder="Enter recall reason..."
                value={recallReason}
                onChange={(e) => setRecallReason(e.target.value)}
              />
              <div className="flex gap-2">
                <Button
                  type="button"
                  variant="danger"
                  disabled={submitting}
                  onClick={() => void handleConfirmRecall()}
                >
                  Confirm Initiate Recall
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => {
                    setRecallTarget(null);
                    setRecallReason("");
                  }}
                >
                  Cancel
                </Button>
              </div>
            </Card>
          )}
        </div>
      )}

      {tab === "storage" && (
        <div className="space-y-4">
          <Card className="space-y-3">
            <h2 className="text-sm font-semibold text-ink">Issue Sterile Package to Department</h2>
            <form onSubmit={handleDistribute} className="grid grid-cols-1 gap-2 md:grid-cols-5">
              <select
                className={CSSD_INPUT_CLASS}
                aria-label="Sterile Package"
                value={distPkgId}
                onChange={(e) => handleSelectDistPkg(e.target.value)}
                required
              >
                <option value="">Select sterile package...</option>
                {packages
                  .filter((p) => p.assembly_status === "sterile_stored")
                  .map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.package_code} — {p.instrument_set_name}
                    </option>
                  ))}
              </select>
              <select
                className={CSSD_INPUT_CLASS}
                aria-label="Released Batch"
                value={distBatchId}
                onChange={(e) => setDistBatchId(e.target.value)}
                required
              >
                <option value="">Select released batch...</option>
                {batches
                  .filter((b) => b.cycle_status === "released")
                  .map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.batch_code}
                    </option>
                  ))}
              </select>
              <select
                className={CSSD_INPUT_CLASS}
                aria-label="Destination Department"
                value={distDeptId}
                onChange={(e) => setDistDeptId(e.target.value)}
                required
              >
                {departments.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name}
                  </option>
                ))}
              </select>
              <input
                className={CSSD_INPUT_CLASS}
                aria-label="Destination Location"
                placeholder="e.g. OT-1 Theatre Store"
                value={distLocation}
                onChange={(e) => setDistLocation(e.target.value)}
              />
              <Button type="submit" disabled={submitting}>
                <CheckCircle2 className="mr-1.5 h-4 w-4" aria-hidden="true" />
                Issue Sterile Set
              </Button>
            </form>
          </Card>

          <Card className="space-y-3">
            <h2 className="text-sm font-semibold text-ink">Record Instrument Return &amp; Reprocessing</h2>
            <form onSubmit={handleRecordReturn} className="grid grid-cols-1 gap-2 md:grid-cols-6">
              <select
                className={CSSD_INPUT_CLASS}
                aria-label="Return Package"
                value={retPkgId}
                onChange={(e) => setRetPkgId(e.target.value)}
                required
              >
                <option value="">Select package to return...</option>
                {returnablePackages.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.package_code} — {p.instrument_set_name} ({p.assembly_status})
                  </option>
                ))}
              </select>
              <select
                className={CSSD_INPUT_CLASS}
                aria-label="Returning Department"
                value={retDeptId}
                onChange={(e) => setRetDeptId(e.target.value)}
                required
              >
                {departments.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name}
                  </option>
                ))}
              </select>
              <select
                className={CSSD_INPUT_CLASS}
                aria-label="Return Condition"
                value={retCondition}
                onChange={(e) => setRetCondition(e.target.value)}
              >
                <option value="soiled">Used / Soiled</option>
                <option value="good">Unused / Intact</option>
                <option value="damaged">Damaged</option>
                <option value="incomplete">Missing Items</option>
              </select>
              <input
                className={CSSD_INPUT_CLASS}
                aria-label="Return Reason"
                placeholder="Reason for return..."
                value={retReason}
                onChange={(e) => setRetReason(e.target.value)}
                required
              />
              <label className="flex items-center gap-1.5 text-xs">
                <input
                  type="checkbox"
                  checked={retReprocess}
                  onChange={(e) => setRetReprocess(e.target.checked)}
                />
                <span>Trigger Reprocessing</span>
              </label>
              <Button type="submit" disabled={submitting}>
                <RotateCcw className="mr-1.5 h-4 w-4" aria-hidden="true" />
                Record Return
              </Button>
            </form>
          </Card>

          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            <Card className="space-y-2">
              <h2 className="text-sm font-semibold text-ink">Recent Distributions</h2>
              {distributions.length === 0 ? (
                <EmptyState title="No distributions" description="Issue a sterile package above." />
              ) : (
                <ul className="divide-y divide-line text-sm">
                  {distributions.map((d) => (
                    <li key={d.id} className="space-y-1 py-1.5">
                      <div className="font-medium">
                        {d.distribution_code}: {d.package_code} ({d.batch_code})
                      </div>
                      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
                        <span>→ {d.destination_department_name}</span>
                        {d.acknowledged_at ? (
                          <StatusBadge label="Acknowledged" tone="ok" />
                        ) : (
                          <Button
                            type="button"
                            variant="secondary"
                            disabled={submitting}
                            onClick={() =>
                              void runAction(async () => {
                                await acknowledgeCssdDistribution(d.id);
                                setFeedback(`Delivery ${d.distribution_code} acknowledged.`);
                                await loadAll();
                              })
                            }
                          >
                            Acknowledge Delivery
                          </Button>
                        )}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </Card>

            <Card className="space-y-2">
              <h2 className="text-sm font-semibold text-ink">Returns &amp; Reprocessing</h2>
              {returnsList.length === 0 ? (
                <EmptyState title="No returns" description="Returned packages appear here." />
              ) : (
                <ul className="divide-y divide-line text-sm">
                  {returnsList.map((r) => (
                    <li key={r.id} className="py-1.5">
                      <div className="font-medium">
                        {r.return_code}: {r.package_code} ({r.return_condition})
                      </div>
                      <div className="text-xs text-muted">
                        {r.returning_department_name} — {r.reason}
                        {r.reprocessing_triggered ? " • Reprocessing queued" : ""}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </Card>

            <Card className="space-y-2">
              <h2 className="text-sm font-semibold text-ink">Recalls</h2>
              {recalls.length === 0 ? (
                <EmptyState title="No recalls" description="No sterilization batch recalls." />
              ) : (
                <ul className="divide-y divide-line text-sm">
                  {recalls.map((r) => (
                    <li key={r.id} className="space-y-1 py-1.5">
                      <div className="flex items-center justify-between gap-2">
                        <strong>
                          {r.recall_code} ({r.batch_code})
                        </strong>
                        <StatusBadge
                          label={r.status}
                          tone={r.status === "closed" ? "ok" : "error"}
                        />
                      </div>
                      <div className="text-xs text-muted">
                        {r.reason}
                        {r.affected_departments.length > 0
                          ? ` • Depts: ${r.affected_departments.join(", ")}`
                          : ""}
                      </div>
                      {r.status !== "closed" && (
                        <div className="flex gap-1.5 pt-1">
                          {r.status !== "quarantined" && (
                            <Button
                              type="button"
                              variant="secondary"
                              disabled={submitting}
                              onClick={() =>
                                void runAction(async () => {
                                  await advanceCssdRecall(r.id, { status: "quarantined" });
                                  await loadAll();
                                })
                              }
                            >
                              Mark Quarantined
                            </Button>
                          )}
                          <Button
                            type="button"
                            disabled={submitting}
                            onClick={() => {
                              setCloseRecallTarget(r);
                              setRecallDisposition("");
                            }}
                          >
                            Close Recall
                          </Button>
                        </div>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>

          {closeRecallTarget && (
            <Card className="space-y-2 border-amber-300 bg-amber-50/40">
              <div className="text-sm font-semibold text-ink">
                Close Batch Recall — {closeRecallTarget.recall_code}
              </div>
              <input
                className={CSSD_INPUT_CLASS}
                aria-label="Recall Disposition Notes"
                placeholder="Enter mandatory recall disposition notes..."
                value={recallDisposition}
                onChange={(e) => setRecallDisposition(e.target.value)}
              />
              <div className="flex gap-2">
                <Button
                  type="button"
                  disabled={submitting}
                  onClick={() => void handleCloseRecall()}
                >
                  Confirm Close Recall
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => {
                    setCloseRecallTarget(null);
                    setRecallDisposition("");
                  }}
                >
                  Cancel
                </Button>
              </div>
            </Card>
          )}
        </div>
      )}

      {tab === "masters" && (
        <div className="space-y-4">
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <Card className="space-y-3">
              <h2 className="text-sm font-semibold text-ink">Instrument Categories &amp; Sets</h2>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  void runAction(async () => {
                    await createCssdCategory({ code: catCode.toUpperCase(), name: catName });
                    setCatCode("");
                    setCatName("");
                    setFeedback("Instrument category added.");
                    await loadAll();
                  });
                }}
                className="flex gap-2"
              >
                <input
                  className={CSSD_INPUT_CLASS}
                  placeholder="Cat Code"
                  value={catCode}
                  onChange={(e) => setCatCode(e.target.value)}
                  required
                />
                <input
                  className={CSSD_INPUT_CLASS}
                  placeholder="Category Name"
                  value={catName}
                  onChange={(e) => setCatName(e.target.value)}
                  required
                />
                <Button type="submit" disabled={submitting}>
                  Add
                </Button>
              </form>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  const catId = setCatId || categories[0]?.id;
                  if (!catId) {
                    setError("Create a category first.");
                    return;
                  }
                  void runAction(async () => {
                    await createCssdSet({
                      set_code: setCode.toUpperCase(),
                      name: setName,
                      category: catId,
                      default_sterilization_method: setMethod,
                      items: setItemInstId
                        ? [{ instrument: setItemInstId, required_quantity: 1, is_mandatory: true }]
                        : [],
                    });
                    setSetCode("");
                    setSetName("");
                    setSetItemInstId("");
                    setFeedback("Instrument set added.");
                    await loadAll();
                  });
                }}
                className="grid grid-cols-1 gap-2 md:grid-cols-2"
              >
                <input
                  className={CSSD_INPUT_CLASS}
                  placeholder="Set Code"
                  value={setCode}
                  onChange={(e) => setSetCode(e.target.value)}
                  required
                />
                <input
                  className={CSSD_INPUT_CLASS}
                  placeholder="Set Name"
                  value={setName}
                  onChange={(e) => setSetName(e.target.value)}
                  required
                />
                <select
                  className={CSSD_INPUT_CLASS}
                  aria-label="Set Category"
                  value={setCatId}
                  onChange={(e) => setSetCatId(e.target.value)}
                >
                  {categories.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
                <select
                  className={CSSD_INPUT_CLASS}
                  aria-label="Default Sterilization Method"
                  value={setMethod}
                  onChange={(e) => setSetMethod(e.target.value)}
                >
                  <option value="steam">Steam</option>
                  <option value="eto">EtO</option>
                  <option value="plasma_h2o2">Plasma H2O2</option>
                  <option value="dry_heat">Dry Heat</option>
                  <option value="chemical">Chemical</option>
                </select>
                <select
                  className={CSSD_INPUT_CLASS}
                  aria-label="Initial Set Instrument"
                  value={setItemInstId}
                  onChange={(e) => setSetItemInstId(e.target.value)}
                >
                  <option value="">Optional: Initial instrument...</option>
                  {instruments
                    .filter((i) => i.is_active !== false)
                    .map((i) => (
                      <option key={i.id} value={i.id}>
                        {i.instrument_code} — {i.name}
                      </option>
                    ))}
                </select>
                <Button type="submit" disabled={submitting}>
                  Add Set
                </Button>
              </form>
            </Card>

            <Card className="space-y-3">
              <h2 className="text-sm font-semibold text-ink">Instruments &amp; Equipment</h2>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  const catId = instCatId || categories[0]?.id;
                  if (!catId) {
                    setError("Create a category first.");
                    return;
                  }
                  void runAction(async () => {
                    await createCssdInstrument({
                      instrument_code: instCode.toUpperCase(),
                      name: instName,
                      category: catId,
                    });
                    setInstCode("");
                    setInstName("");
                    setFeedback("Instrument registered.");
                    await loadAll();
                  });
                }}
                className="grid grid-cols-1 gap-2 md:grid-cols-4"
              >
                <input
                  className={CSSD_INPUT_CLASS}
                  placeholder="Inst Code"
                  value={instCode}
                  onChange={(e) => setInstCode(e.target.value)}
                  required
                />
                <input
                  className={CSSD_INPUT_CLASS}
                  placeholder="Instrument Name"
                  value={instName}
                  onChange={(e) => setInstName(e.target.value)}
                  required
                />
                <select
                  className={CSSD_INPUT_CLASS}
                  aria-label="Instrument Category"
                  value={instCatId}
                  onChange={(e) => setInstCatId(e.target.value)}
                >
                  {categories.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
                <Button type="submit" disabled={submitting}>
                  Add
                </Button>
              </form>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  void runAction(async () => {
                    await createCssdEquipment({
                      equipment_code: eqCode.toUpperCase(),
                      name: eqName,
                      sterilization_method: eqMethod,
                    });
                    setEqCode("");
                    setEqName("");
                    setFeedback("Sterilization equipment registered.");
                    await loadAll();
                  });
                }}
                className="grid grid-cols-1 gap-2 md:grid-cols-4"
              >
                <input
                  className={CSSD_INPUT_CLASS}
                  placeholder="Autoclave Code"
                  value={eqCode}
                  onChange={(e) => setEqCode(e.target.value)}
                  required
                />
                <input
                  className={CSSD_INPUT_CLASS}
                  placeholder="Equipment Name"
                  value={eqName}
                  onChange={(e) => setEqName(e.target.value)}
                  required
                />
                <select
                  className={CSSD_INPUT_CLASS}
                  aria-label="Equipment Sterilization Method"
                  value={eqMethod}
                  onChange={(e) => setEqMethod(e.target.value)}
                >
                  <option value="steam">Steam</option>
                  <option value="eto">EtO</option>
                  <option value="plasma_h2o2">Plasma H2O2</option>
                  <option value="dry_heat">Dry Heat</option>
                  <option value="chemical">Chemical</option>
                </select>
                <Button type="submit" disabled={submitting}>
                  Add Eq
                </Button>
              </form>
              <div className="text-xs text-muted">
                {instruments.length} instruments • {sets.length} sets • {equipment.length} sterilizers
              </div>
            </Card>
          </div>

          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            <Card className="space-y-2">
              <h3 className="text-sm font-semibold text-ink">Instrument Sets</h3>
              <ul className="divide-y divide-line text-xs">
                {sets.map((s) => (
                  <li key={s.id} className="flex items-center justify-between gap-2 py-1.5">
                    <div>
                      <div className="font-medium">
                        {s.set_code} — {s.name}
                      </div>
                      <div className="text-muted">
                        {s.category_name} • {s.default_sterilization_method} • {s.items?.length ?? 0}{" "}
                        items
                      </div>
                    </div>
                    <Button
                      type="button"
                      variant="secondary"
                      disabled={submitting}
                      onClick={() =>
                        void runAction(async () => {
                          await updateCssdSet(s.id, { is_active: !(s.is_active !== false) });
                          await loadAll();
                        })
                      }
                    >
                      {s.is_active === false ? "Activate" : "Deactivate"}
                    </Button>
                  </li>
                ))}
              </ul>
            </Card>

            <Card className="space-y-2">
              <h3 className="text-sm font-semibold text-ink">Individual Instruments</h3>
              <ul className="divide-y divide-line text-xs">
                {instruments.map((inst) => (
                  <li key={inst.id} className="flex items-center justify-between gap-2 py-1.5">
                    <div>
                      <div className="font-medium">
                        {inst.instrument_code} — {inst.name}
                      </div>
                      <div className="text-muted">
                        {inst.processing_status} • {inst.current_location}
                      </div>
                    </div>
                    <div className="flex gap-1">
                      {inst.processing_status !== "damaged" && (
                        <Button
                          type="button"
                          variant="danger"
                          disabled={submitting}
                          onClick={() =>
                            void runAction(async () => {
                              await updateCssdInstrument(inst.id, { processing_status: "damaged" });
                              await loadAll();
                            })
                          }
                        >
                          Damaged
                        </Button>
                      )}
                      <Button
                        type="button"
                        variant="secondary"
                        disabled={submitting}
                        onClick={() =>
                          void runAction(async () => {
                            await updateCssdInstrument(inst.id, {
                              is_active: !(inst.is_active !== false),
                            });
                            await loadAll();
                          })
                        }
                      >
                        {inst.is_active === false ? "Enable" : "Disable"}
                      </Button>
                    </div>
                  </li>
                ))}
              </ul>
            </Card>

            <Card className="space-y-2">
              <h3 className="text-sm font-semibold text-ink">Sterilization Equipment</h3>
              <ul className="divide-y divide-line text-xs">
                {equipment.map((eq) => (
                  <li key={eq.id} className="flex items-center justify-between gap-2 py-1.5">
                    <div>
                      <div className="font-medium">
                        {eq.equipment_code} — {eq.name}
                      </div>
                      <div className="text-muted">
                        {eq.sterilization_method} • {eq.operational_status}
                      </div>
                    </div>
                    <div className="flex gap-1">
                      {eq.operational_status !== "maintenance" && eq.operational_status !== "in_use" && (
                        <Button
                          type="button"
                          variant="secondary"
                          disabled={submitting}
                          onClick={() =>
                            void runAction(async () => {
                              await updateCssdEquipment(eq.id, { operational_status: "maintenance" });
                              await loadAll();
                            })
                          }
                        >
                          Maintenance
                        </Button>
                      )}
                      {eq.operational_status === "maintenance" && (
                        <Button
                          type="button"
                          disabled={submitting}
                          onClick={() =>
                            void runAction(async () => {
                              await updateCssdEquipment(eq.id, { operational_status: "available" });
                              await loadAll();
                            })
                          }
                        >
                          Set Available
                        </Button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            </Card>
          </div>
        </div>
      )}

      {tab === "traceability" && (
        <Card className="space-y-3">
          <form onSubmit={handleSearchTraceability} className="flex gap-2">
            <input
              className={CSSD_INPUT_CLASS}
              aria-label="Traceability search"
              placeholder="Search by Package code, Batch code, Receipt code, or Set code..."
              value={traceQuery}
              onChange={(e) => setTraceQuery(e.target.value)}
            />
            <Button type="submit" disabled={submitting}>
              <Search className="mr-1.5 h-4 w-4" aria-hidden="true" />
              Trace
            </Button>
          </form>
          {traceRows.length === 0 ? (
            <EmptyState
              title="No traceability matches"
              description="Enter a package, batch, or set code to inspect full sterilization lineage."
            />
          ) : (
            <ul className="divide-y divide-line text-sm">
              {traceRows.map((row) => (
                <li key={row.package_code} className="space-y-1 py-2.5">
                  <div className="font-medium">
                    {row.package_code} — {row.instrument_set} ({row.assembly_status})
                  </div>
                  <div className="text-xs text-muted">
                    Receipt: {row.receipt_code ?? "N/A"}
                    {row.decontamination_order
                      ? ` • Decon: ${row.decontamination_order.order_code} (${row.decontamination_order.status})`
                      : ""}
                    {row.expiry_date ? ` • Expiry: ${row.expiry_date}` : ""}
                  </div>
                  <div className="text-xs text-muted">
                    Batches:{" "}
                    {row.batches.map((b) => `${b.batch_code} (${b.cycle_status})`).join(", ") || "None"}
                    {row.distributions.length > 0
                      ? ` • Distributions: ${row.distributions
                          .map(
                            (d) =>
                              `${d.distribution_code} → ${d.destination_department__name}${d.acknowledged_at ? " (Ack)" : " (Pending Ack)"}`,
                          )
                          .join(", ")}`
                      : ""}
                    {row.returns && row.returns.length > 0
                      ? ` • Returns: ${row.returns.map((r) => `${r.return_code} (${r.return_condition})`).join(", ")}`
                      : ""}
                    {row.recalls && row.recalls.length > 0
                      ? ` • Recalls: ${row.recalls.map((rc) => `${rc.recall_code} (${rc.status})`).join(", ")}`
                      : ""}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}
    </div>
  );
}
