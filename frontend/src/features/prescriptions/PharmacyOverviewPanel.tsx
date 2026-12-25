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

import { listMedicinesApi, listPrescriptionsApi } from "./api";
import type { PrescriptionRecord } from "./types";

const TEXT = {
  en: {
    eyebrow: "CONNECTED CARE • PHARMACY REVIEW",
    refresh: "Refresh",
    loading: "Loading finalized prescriptions and formulary...",
    finalizedRx: "Finalized Prescriptions",
    formularyCount: "Active Formulary Medicines",
    deferredTitle: "Medicine availability",
    deferredBadge: "Stock updates coming soon",
    deferredDesc:
      "Review prescriptions waiting at the pharmacy. Stock counts, dispensing and returns will appear here when they are available.",
    openQueue: "Open pharmacy queue",
    openRxBtn: "Open Finalized Prescriptions",
    recentRx: "Recent Finalized Prescriptions",
    rxNum: "Rx Number",
    patient: "Patient / UHID",
    status: "Status",
    noRx: "No finalized prescriptions visible in department scope yet.",
  },
  te: {
    eyebrow: "సమన్వయ సేవ • ఫార్మసీ సమీక్ష",
    refresh: "రిఫ్రెష్",
    loading: "ఖరారు చేసిన ప్రిస్క్రిప్షన్లు మరియు మందుల జాబితా లోడ్ అవుతోంది...",
    finalizedRx: "ఖరారైన ప్రిస్క్రిప్షన్లు",
    formularyCount: "క్రియాశీల మందుల జాబితా",
    deferredTitle: "మందుల లభ్యత",
    deferredBadge: "స్టాక్ నవీకరణలు త్వరలో వస్తాయి",
    deferredDesc:
      "ఫార్మసీలో వేచి ఉన్న ప్రిస్కిప్షన్లను సమీక్షించండి. స్టాక్, పంపిణీ మరియు రిటర్న్ వివరాలు అందుబాటులో వచ్చినప్పుడు ఇక్కడ కనిపిస్తాయి.",
    openQueue: "ఫార్మసీ క్యూ తెరవండి",
    openRxBtn: "ప్రిస్క్రిప్షన్లు తెరవండి",
    recentRx: "ఇటీవలి ఖరారైన ప్రిస్క్రిప్షన్లు",
    rxNum: "Rx సంఖ్య",
    patient: "రోగి / UHID",
    status: "స్థితి",
    noRx: "ఖరారైన ప్రిస్క్రిప్షన్లు ఇంకా లేవు.",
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
  const [rxTotal, setRxTotal] = useState(0);
  const [medTotal, setMedTotal] = useState(0);
  const [recentRx, setRecentRx] = useState<PrescriptionRecord[]>([]);

  const loadSummary = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [rxRes, medRes] = await Promise.all([
        listPrescriptionsApi({ status: "finalized", page_size: "10" }),
        listMedicinesApi({ page_size: "10" }),
      ]);
      setRxTotal(rxRes.totalCount);
      setMedTotal(medRes.totalCount);
      setRecentRx(rxRes.items.slice(0, 6));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load pharmacy summary.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSummary();
  }, [loadSummary]);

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
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <Card className="space-y-1">
              <p className="text-xs uppercase tracking-wide text-muted">{t.finalizedRx}</p>
              <p className="text-2xl font-bold text-ink">{rxTotal}</p>
            </Card>
            <Card className="space-y-1">
              <p className="text-xs uppercase tracking-wide text-muted">{t.formularyCount}</p>
              <p className="text-2xl font-bold text-ink">{medTotal}</p>
            </Card>
          </div>

          <Card className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-base font-semibold text-ink flex items-center gap-2">
                <Pill className="h-4 w-4 text-primary" aria-hidden="true" />
                {t.deferredTitle}
              </h3>
              <StatusBadge label={t.deferredBadge} tone="warn" />
            </div>
            <p className="text-sm text-muted">{t.deferredDesc}</p>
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
