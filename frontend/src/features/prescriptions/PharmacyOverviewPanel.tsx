import { useCallback, useEffect, useState, type CSSProperties } from "react";
import { FileText, Pill, RefreshCw } from "lucide-react";

import { DataTable } from "@/components/shared/DataTable";
import { ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { PortalArt } from "@/features/iam/PortalArt";
import type { V4PortalMeta } from "@/features/iam/portals";
import {
  getPortalDisplayName,
  getPortalDisplayTagline,
  useI18n,
  type UiLanguage,
} from "@/lib/i18n/translations";

import {
  extractRxApiError,
  getPharmacyStockApi,
  listMedicinesApi,
  listPharmacyQueueApi,
  type PharmacyStockResponse,
} from "./api";
import type { PrescriptionRecord } from "./types";

const TEXT = {
  en: {
    eyebrow: "CONNECTED CARE • PHARMACY WORKSPACE",
    refresh: "Refresh",
    loading: "Loading pharmacy queue, formulary, and store stock...",
    finalizedRx: "Eligible Queue Prescriptions",
    formularyCount: "Active Formulary Medicines",
    stockTitle: "Pharmacy dispensing & store stock",
    stockReadyBadge: "Live FEFO workflow",
    stockUnconfiguredBadge: "Store setup required",
    stockReadyDesc:
      "FEFO batch reservation, partial dispensing, issue history, guarded returns, and billing event handoffs are active in the Stock & Dispensing workspace.",
    stockUnconfiguredDesc:
      "No active pharmacy store is assigned to this department yet. Store assignment and inventory receipts are managed by Supply Chain / Inventory.",
    openQueue: "Open dispensing & stock",
    openRxBtn: "Open Finalized Prescriptions",
    recentRx: "Recent Eligible Queue Prescriptions",
    rxNum: "Rx Number",
    patient: "Patient / UHID",
    status: "Status",
    noRx: "No valid finalized prescriptions in department scope.",
  },
  te: {
    eyebrow: "సమన్వయ సేవ • ఫార్మసీ విభాగం",
    refresh: "రిఫ్రెష్",
    loading: "ఫార్మసీ క్యూ, మందుల జాబితా మరియు స్టాక్ లోడ్ అవుతోంది...",
    finalizedRx: "అర్హమైన ప్రిస్క్రిప్షన్ క్యూ",
    formularyCount: "క్రియాశీల మందుల జాబితా",
    stockTitle: "ఫార్మసీ పంపిణీ & స్టాక్",
    stockReadyBadge: "లైవ్ FEFO వర్క్‌ఫ్లో",
    stockUnconfiguredBadge: "స్టోర్ సెటప్ అవసరం",
    stockReadyDesc:
      "FEFO బ్యాచ్ పంపిణీ, పాక్షిక పంపిణీ, జారీ చరిత్ర, రిటర్న్ నమోదు మరియు బిల్లింగ్ హ్యాండ్‌ఆఫ్ స్టాక్ విభాగంలో అందుబాటులో ఉన్నాయి.",
    stockUnconfiguredDesc:
      "ఈ విభాగానికి ఇంకా క్రియాశీల ఫార్మసీ స్టోర్ కేటాయించబడలేదు.",
    openQueue: "ఫార్మసీ క్యూ తెరవండి",
    openRxBtn: "ప్రిస్క్రిప్షన్లు తెరవండి",
    recentRx: "ఇటీవలి అర్హమైన ప్రిస్క్రిప్షన్లు",
    rxNum: "Rx సంఖ్య",
    patient: "రోగి / UHID",
    status: "స్థితి",
    noRx: "అర్హమైన ప్రిస్క్రిప్షన్లు ఇంకా లేవు.",
  },
};

export function PharmacyOverviewPanel({
  portal,
  language,
  onNavigateTab,
}: {
  portal: V4PortalMeta;
  language?: UiLanguage;
  onNavigateTab: (tab: string) => void;
}) {
  const { language: ctxLang } = useI18n();
  const lang = language ?? ctxLang;
  const t = TEXT[lang];

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [stockError, setStockError] = useState<string | null>(null);
  const [rxTotal, setRxTotal] = useState(0);
  const [medTotal, setMedTotal] = useState(0);
  const [recentRx, setRecentRx] = useState<PrescriptionRecord[]>([]);
  const [stockSummary, setStockSummary] = useState<PharmacyStockResponse | null>(null);

  const loadSummary = useCallback(async () => {
    setLoading(true);
    setError(null);
    setStockError(null);
    try {
      const [rxRes, medRes, stockRes] = await Promise.all([
        listPharmacyQueueApi({ page_size: "10" }),
        listMedicinesApi({ page_size: "10" }),
        getPharmacyStockApi().catch((err) => {
          setStockError(extractRxApiError(err, "Could not verify pharmacy store stock."));
          return null;
        }),
      ]);
      setRxTotal(rxRes.totalCount);
      setMedTotal(medRes.totalCount);
      setRecentRx(rxRes.items.slice(0, 6));
      setStockSummary(stockRes);
    } catch (err) {
      setError(extractRxApiError(err, "Failed to load pharmacy summary."));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSummary();
  }, [loadSummary]);

  const storeConfigured = stockSummary ? stockSummary.store_configured : false;

  return (
    <div className="space-y-5">
      <section
        className="v4-hero flex flex-wrap items-center justify-between gap-6 overflow-hidden rounded-3xl p-6 text-white"
        style={{ "--nc-accent": portal.accent } as CSSProperties}
      >
        <div>
          <small className="text-xs font-semibold uppercase tracking-wider text-emerald-100">
            {t.eyebrow}
          </small>
          <h2 className="mt-1 text-2xl font-bold">
            {getPortalDisplayName(portal.slug, portal.name, lang)}
          </h2>
          <p className="mt-1 text-sm text-emerald-50">
            {getPortalDisplayTagline(portal.slug, portal.tagline, lang)}
          </p>
          <div className="mt-4 flex flex-wrap gap-2">
            <Button type="button" variant="secondary" onClick={() => void loadSummary()}>
              <RefreshCw className="mr-1.5 h-4 w-4" aria-hidden="true" />
              {t.refresh}
            </Button>
            <Button type="button" onClick={() => onNavigateTab("Prescriptions")}>
              <FileText className="mr-1.5 h-4 w-4" aria-hidden="true" />
              {t.openRxBtn}
            </Button>
          </div>
        </div>
        <PortalArt portal={portal} />
      </section>

      {error && <ErrorState message={error} onRetry={() => void loadSummary()} />}

      {loading ? (
        <LoadingState message={t.loading} />
      ) : (
        <>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Card className="space-y-1">
              <p className="text-xs uppercase tracking-wide text-muted">{t.finalizedRx}</p>
              <p className="text-2xl font-bold text-ink">{rxTotal}</p>
            </Card>
            <Card className="space-y-1">
              <p className="text-xs uppercase tracking-wide text-muted">{t.formularyCount}</p>
              <p className="text-2xl font-bold text-ink">{medTotal}</p>
            </Card>
            <Card className="space-y-1">
              <p className="text-xs uppercase tracking-wide text-muted">Available Store Batches</p>
              <p className="text-2xl font-bold text-ink">
                {stockSummary ? stockSummary.summary.available_batches : "—"}
              </p>
            </Card>
            <Card className="space-y-1">
              <p className="text-xs uppercase tracking-wide text-muted">Near Expiry / Low Stock</p>
              <p className="text-2xl font-bold text-ink">
                {stockSummary
                  ? `${stockSummary.summary.near_expiry_batches} / ${stockSummary.summary.low_stock_items}`
                  : "—"}
              </p>
            </Card>
          </div>

          <Card className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-base font-semibold text-ink flex items-center gap-2">
                <Pill className="h-4 w-4 text-primary" aria-hidden="true" />
                {t.stockTitle}
              </h3>
              <StatusBadge
                label={
                  stockError
                    ? "Stock status unavailable"
                    : storeConfigured
                      ? t.stockReadyBadge
                      : t.stockUnconfiguredBadge
                }
                tone={stockError ? "error" : storeConfigured ? "ok" : "warn"}
              />
            </div>
            <p className="text-sm text-muted">
              {stockError
                ? stockError
                : storeConfigured
                  ? t.stockReadyDesc
                  : t.stockUnconfiguredDesc}
            </p>
            <Button type="button" variant="secondary" onClick={() => onNavigateTab("Stock")}>
              {t.openQueue}
            </Button>
          </Card>

          <Card className="space-y-3">
            <h3 className="text-base font-semibold text-ink">{t.recentRx}</h3>
            {recentRx.length === 0 ? (
              <p className="text-sm text-muted">{t.noRx}</p>
            ) : (
              <DataTable
                columns={[
                  { key: "rx", header: t.rxNum, render: (r) => <code>{r.prescription_number}</code> },
                  {
                    key: "patient",
                    header: t.patient,
                    render: (r) => `${r.patient_name || "—"} (${r.patient_uhid || "—"})`,
                  },
                  {
                    key: "status",
                    header: t.status,
                    render: (r) => <StatusBadge label={r.status} tone="ok" />,
                  },
                ]}
                rows={recentRx}
                rowKey={(r) => r.id}
              />
            )}
          </Card>
        </>
      )}
    </div>
  );
}
