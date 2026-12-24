import { useCallback, useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import type { DashboardLanguage } from "@/lib/i18n/translations";
import {
  downloadReportingExport,
  getReportingDashboard,
  type ReportingDashboardPayload,
  type ReportingFilters,
  type ReportingSection,
} from "./api";

const COPY: Record<
  DashboardLanguage,
  {
    title: string;
    subtitle: string;
    source: string;
    scope: string;
    aggregate: string;
    restricted: string;
    unavailable: string;
    noMetrics: string;
  }
> = {
  en: {
    title: "Live management reporting",
    subtitle: "Role-scoped operational summaries from the hospital system.",
    source: "Data status",
    scope: "Scope",
    aggregate: "Aggregate-only view. Patient records are not shown here.",
    restricted: "Sections hidden by your current role",
    unavailable: "Unavailable data sources",
    noMetrics: "No aggregate metrics are available for this section.",
  },
  te: {
    title: "ప్రత్యక్ష నిర్వహణ నివేదికలు",
    subtitle: "ఆసుపత్రి వ్యవస్థలో పాత్ర ఆధారిత కార్యకలాపాల సారాంశాలు.",
    source: "డేటా స్థితి",
    scope: "పరిధి",
    aggregate: "మొత్తాల ఆధారిత వీక్షణ. రోగి రికార్డులు ఇక్కడ చూపబడవు.",
    restricted: "మీ ప్రస్తుత పాత్రకు దాచిన విభాగాలు",
    unavailable: "అందుబాటులో లేని డేటా మూలాలు",
    noMetrics: "ఈ విభాగానికి మొత్తం గణాంకాలు అందుబాటులో లేవు.",
  },
  hi: {
    title: "लाइव प्रबंधन रिपोर्ट",
    subtitle: "अस्पताल प्रणाली से भूमिका के अनुसार संचालन सारांश।",
    source: "डेटा स्थिति",
    scope: "दायरा",
    aggregate: "केवल समेकित दृश्य। यहाँ मरीज के रिकॉर्ड नहीं दिखते।",
    restricted: "आपकी मौजूदा भूमिका से छिपे अनुभाग",
    unavailable: "अनुपलब्ध डेटा स्रोत",
    noMetrics: "इस अनुभाग के लिए समेकित आँकड़े उपलब्ध नहीं हैं।",
  },
  ur: {
    title: "براہ راست انتظامی رپورٹ",
    subtitle: "ہسپتال کے نظام سے کردار کے مطابق عملی خلاصے۔",
    source: "ڈیٹا کی حالت",
    scope: "دائرہ",
    aggregate: "صرف مجموعی جائزہ۔ مریضوں کے ریکارڈ یہاں نہیں دکھائے جاتے۔",
    restricted: "آپ کے موجودہ کردار سے پوشیدہ حصے",
    unavailable: "غیر دستیاب ڈیٹا ذرائع",
    noMetrics: "اس حصے کے لیے مجموعی اعداد و شمار دستیاب نہیں ہیں۔",
  },
};

const META_KEYS = new Set([
  "report_key",
  "hospital_id",
  "department_id",
  "department_code",
  "hospital_code",
  "timezone",
  "date_from",
  "date_to",
  "source_status",
  "includes_patient_data",
  "scope_level",
  "department_filter_note",
  "privacy_note",
]);
const SENSITIVE_KEYS =
  /^(patient|patient_id|patient_uhid|patient_name|full_name|first_name|last_name|uhid|id|.*_id|.*_uuid|.*_note)$/i;

function metricRows(
  section: ReportingSection,
): Array<[string, string | number | boolean]> {
  const rows: Array<[string, string | number | boolean]> = [];
  const visit = (value: unknown, prefix = "", depth = 0) => {
    if (depth > 4 || rows.length >= 24 || value === null || value === undefined)
      return;
    if (Array.isArray(value)) {
      value.forEach((item, index) => {
        if (!item || typeof item !== "object" || Array.isArray(item)) return;
        const record = item as Record<string, unknown>;
        const recordLabel = String(
          record.department_name ??
            record.department_code ??
            `${prefix} ${index + 1}`,
        );
        Object.entries(record).forEach(([key, child]) => {
          if (
            META_KEYS.has(key) ||
            SENSITIVE_KEYS.test(key) ||
            key === "department_name" ||
            key === "department_code"
          )
            return;
          if (["string", "number", "boolean"].includes(typeof child)) {
            rows.push([
              `${prefix} · ${recordLabel} · ${key}`,
              child as string | number | boolean,
            ]);
          }
        });
      });
      return;
    }
    if (typeof value === "object") {
      Object.entries(value as Record<string, unknown>).forEach(
        ([key, child]) => {
          if (META_KEYS.has(key) || SENSITIVE_KEYS.test(key)) return;
          visit(child, prefix ? `${prefix} · ${key}` : key, depth + 1);
        },
      );
      return;
    }
    if (["string", "number", "boolean"].includes(typeof value) && prefix) {
      rows.push([prefix, value as string | number | boolean]);
    }
  };
  visit(section);
  return rows;
}

const titleCase = (value: string) =>
  value.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
const statusTone = (status: string) =>
  status === "complete" ? "ok" : status === "unavailable" ? "error" : "warn";

export function ReportingDashboard({
  language = "en",
  sectionKeys,
}: {
  language?: DashboardLanguage;
  sectionKeys?: string[];
}) {
  const t = COPY[language];
  const [payload, setPayload] = useState<ReportingDashboardPayload | null>(
    null,
  );
  const [error, setError] = useState(false);
  const [loading, setLoading] = useState(true);
  const [filters, setFilters] = useState<ReportingFilters>({});
  const [draftFilters, setDraftFilters] = useState<ReportingFilters>({});
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const invalidDateRange = Boolean(
    draftFilters.date_from &&
    draftFilters.date_to &&
    draftFilters.date_from > draftFilters.date_to,
  );

  const load = useCallback(async () => {
    setLoading(true);
    setError(false);
    try {
      setPayload(await getReportingDashboard(filters));
    } catch {
      setError(true);
    } finally {
      setLoading(false);
    }
  }, [filters]);

  useEffect(() => {
    void load();
  }, [load]);

  async function exportReport(format: "pdf" | "xlsx") {
    setExporting(true);
    setExportError(null);
    try {
      const blob = await downloadReportingExport(filters, format);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `nextcare-management-report.${format}`;
      anchor.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch {
      setExportError("The report export was denied or could not be generated.");
    } finally {
      setExporting(false);
    }
  }

  if (loading) return <LoadingState message={t.title} />;
  if (error || !payload)
    return (
      <ErrorState
        message="Unable to load role-scoped reporting data."
        onRetry={() => void load()}
      />
    );

  return (
    <div className="space-y-4" dir={language === "ur" ? "rtl" : "ltr"}>
      <Card className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-xl font-semibold">{t.title}</h2>
            <p className="mt-1 text-sm text-muted">{t.subtitle}</p>
          </div>
          <StatusBadge
            label={`${t.source}: ${titleCase(payload.source_status)}`}
            tone={statusTone(payload.source_status)}
          />
        </div>
        <p className="text-sm text-muted">
          {t.scope}: {titleCase(payload.role_scope.scope_level)} ·{" "}
          {payload.department_code ?? payload.hospital_code} ·{" "}
          {payload.date_from} – {payload.date_to}
        </p>
        <p className="rounded-lg border border-line bg-canvas p-3 text-sm">
          {t.aggregate}
        </p>
        {payload.role_scope.restricted_sections.length > 0 && (
          <p className="text-sm text-muted">
            {t.restricted}:{" "}
            {payload.role_scope.restricted_sections.map(titleCase).join(", ")}
          </p>
        )}
      </Card>

      <Card className="space-y-3">
        <h3 className="font-semibold">Report filters and exports</h3>
        <form
          className="flex flex-wrap items-end gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            setFilters({ ...draftFilters });
          }}
        >
          <label className="flex flex-col gap-1 text-sm">
            <span>From</span>
            <input
              aria-label="Report date from"
              className="rounded-md border border-line bg-canvas px-3 py-2"
              type="date"
              value={draftFilters.date_from ?? ""}
              onChange={(event) =>
                setDraftFilters((current) => ({
                  ...current,
                  date_from: event.target.value,
                }))
              }
            />
          </label>
          <label className="flex flex-col gap-1 text-sm">
            <span>To</span>
            <input
              aria-label="Report date to"
              className="rounded-md border border-line bg-canvas px-3 py-2"
              type="date"
              value={draftFilters.date_to ?? ""}
              onChange={(event) =>
                setDraftFilters((current) => ({
                  ...current,
                  date_to: event.target.value,
                }))
              }
            />
          </label>
          <Button type="submit" disabled={invalidDateRange}>
            Apply filters
          </Button>
          <Button
            type="button"
            variant="secondary"
            disabled={exporting}
            onClick={() => void exportReport("pdf")}
          >
            {exporting ? "Preparing…" : "Export PDF"}
          </Button>
          <Button
            type="button"
            variant="secondary"
            disabled={exporting}
            onClick={() => void exportReport("xlsx")}
          >
            {exporting ? "Preparing…" : "Export Excel"}
          </Button>
        </form>
        {invalidDateRange && (
          <p className="text-sm text-danger" role="alert">
            Start date must be on or before end date.
          </p>
        )}
        {exportError && (
          <p className="text-sm text-danger" role="alert">
            {exportError}
          </p>
        )}
      </Card>

      <div className="grid gap-4 xl:grid-cols-2">
        {Object.entries(payload.sections)
          .filter(([key]) => !sectionKeys || sectionKeys.includes(key))
          .map(([key, section]) => {
            const rows = metricRows(section);
            return (
              <Card className="space-y-3" key={key}>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="font-semibold">{titleCase(key)}</h3>
                  <StatusBadge
                    label={titleCase(section.source_status ?? "complete")}
                    tone={statusTone(section.source_status ?? "complete")}
                  />
                </div>
                {rows.length ? (
                  <dl className="grid gap-2 sm:grid-cols-2">
                    {rows.map(([label, value]) => (
                      <div
                        className="rounded-lg border border-line p-3"
                        key={label}
                      >
                        <dt className="text-xs text-muted">
                          {titleCase(label)}
                        </dt>
                        <dd className="mt-1 font-medium">
                          {typeof value === "boolean"
                            ? value
                              ? "Yes"
                              : "No"
                            : value}
                        </dd>
                      </div>
                    ))}
                  </dl>
                ) : (
                  <p className="text-sm text-muted">{t.noMetrics}</p>
                )}
              </Card>
            );
          })}
      </div>

      {payload.unavailable_dependencies.length > 0 && (
        <Card>
          <h3 className="font-semibold">{t.unavailable}</h3>
          <ul className="mt-2 list-inside list-disc text-sm text-muted">
            {payload.unavailable_dependencies.map((dependency) => (
              <li key={`${dependency.module_code}-${dependency.app_label}`}>
                {dependency.module_code} · {dependency.app_label}
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}
