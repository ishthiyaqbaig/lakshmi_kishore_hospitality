import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { Activity, AlertTriangle, CheckCircle2, Download, FlaskConical, RefreshCw, Search, type LucideIcon } from "lucide-react";

import { DataTable } from "@/components/shared/DataTable";
import { FormField, SearchInput } from "@/components/shared/FormControls";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { triggerBlobDownload } from "@/features/payments/paymentUtils";
import type { PreferredLanguage } from "@/features/patients/types";

import {
  acceptLabSample,
  approveLabResult,
  amendLabResult,
  approveLabReport,
  collectLabSample,
  createLabCategory,
  createLabResult,
  createLabTest,
  createLabTestPackage,
  correctLabReport,
  downloadLabReportPdf,
  downloadLabSampleLabel,
  getLabDashboard,
  getLabProcessingWorklistPage,
  getLabTurnaround,
  getLabWorkload,
  listCriticalLabResultsPage,
  listLabBillingServices,
  listLabCategories,
  listLabOrdersPage,
  listLabReportsPage,
  listLabResultsPage,
  listLabResultHistory,
  listLabSamplesPage,
  listLabSampleHistory,
  listLabTestsPage,
  listLabTestPackages,
  receiveLabSample,
  recollectLabSample,
  rejectLabSample,
  releaseLabReport,
  startLabProcessing,
  updateLabResult,
  updateLabTest,
  verifyLabResult,
} from "./api";

import type {
  LabBillingService,
  LabDashboardSummary,
  LabOrder,
  LabPaginationMeta,
  LabReport,
  LabResult,
  LabResultHistory,
  LabSample,
  LabSampleEvent,
  LabTest,
  LabTestCategory,
  LabTestPackage,
  LabTurnaroundRow,
  LabWorkloadRow,
} from "./types";
const COPY = {
  en: {
    heading: "Laboratory Information System",
    subtitle: "Manage investigation orders, specimen workflows, results and controlled report release.",
    refresh: "Refresh", search: "Search by UHID, order, barcode or test", loading: "Loading laboratory records...",
    retry: "Unable to load laboratory data", records: "records", page: "Page", of: "of", previous: "Previous", next: "Next", noRows: "No records found", noFlag: "No flag", revision: "Revision", noRowsDesc: "Records will appear here when laboratory activity is available.",
    totalOrders: "Total orders", pendingOrders: "Pending orders", awaitingCollection: "Awaiting collection", awaitingProcessing: "Awaiting processing", rejectedSamples: "Rejected samples", verifyPatientUHID: "Verify patient UHID before collection", verifyOrderNumber: "Verify laboratory order number", verifyQueue: "Awaiting verification", resultApprovalQueue: "Results awaiting approval", approvalQueue: "Reports awaiting approval", releasedReports: "Released reports", critical: "Critical results", averageTat: "Average turnaround (min)",
    testCatalog: "Test Catalog", orders: "Orders", samples: "Samples", processing: "Processing", results: "Results", verification: "Verification", resultApproval: "Result Approval", reports: "Reports", criticalResults: "Critical Results", amend: "Amend",
    testCode: "Test code", testName: "Test name", categoryId: "Category", serviceId: "Billing service", specimen: "Specimen type", unit: "Unit", edit: "Edit", activate: "Activate", deactivate: "Deactivate", updateTest: "Update test", cancelEdit: "Cancel edit", description: "Description", container: "Sample container", preparation: "Preparation instructions", processingInstructions: "Processing instructions", tatMinutes: "Turnaround time (minutes)", samplesRequired: "Samples required", referenceRange: "Reference range / critical thresholds (JSON)", criticalCapable: "This test can produce critical results", resultFormat: "Result format", resultOptions: "Allowed result options (comma separated)", saveTest: "Create test", catalogNote: "Catalogue changes require the laboratory configuration permission. Reference and critical ranges must be supplied by the hospital.",
    orderNumber: "Order", patient: "Patient UHID", tests: "Tests", priority: "Priority",
    packageHeading: "Test packages", packageCode: "Package code", packageName: "Package name", packageTests: "Tests included", createPackage: "Create package", package: "Package",
    categoryHeading: "Test category", categoryCode: "Category code", categoryName: "Category name", createCategory: "Create category", selectBillingService: "Select billing service", selectCategory: "Select category", format: "Format", active: "Active", inactive: "Inactive", assignedTechnician: "Assigned technician", unassigned: "Unassigned", version: "Version", history: "History", sampleHistory: "Sample tracking history", resultHistory: "Result history", close: "Close", noTrackingEvents: "No tracking events.", revisions: "Revisions", verificationDecisions: "Verification and approval decisions", noRevisions: "No revisions recorded.", noVerificationDecisions: "No verification or approval decisions recorded.", dashboardNote: "Dashboard indicators are calculated from current laboratory orders, samples, results and report records.", clinicianAcknowledgement: "Treating clinician acknowledgement",
    sample: "Sample", status: "Status", action: "Action", collect: "Collect", receive: "Receive", accept: "Accept", reject: "Reject", recollect: "Recollect", label: "Label", startProcessing: "Start processing", reason: "Reason (required for rejection)",
    orderItemId: "Order item ID", sampleId: "Sample ID", resultValue: "Result value", numericValue: "Numeric value (optional)", notes: "Processing notes", enterResult: "Submit result", editResult: "Edit result", saveEditedResult: "Save & resubmit result", amendResultTitle: "Amend released result", resultRecorded: "Result recorded", verify: "Verify", rejectResult: "Return for correction", report: "Report", approve: "Approve", release: "Release", download: "Download PDF", correct: "Create corrected version", correctionReason: "Correction reason", acknowledge: "Acknowledge", noCritical: "No critical results are awaiting attention.", noPermission: "This operation is not available to the current role.", saved: "Saved successfully.", orderCreated: "Laboratory order created.",
    allStatuses: "All statuses", turnaroundHeading: "Turnaround & Workload Reporting", workloadHeading: "Technician Workload", tatFrom: "Released from", tatTo: "Released to", tatMinutesHeader: "Turnaround (min)", releasedAtHeader: "Released at", awaitingAck: "Awaiting clinician acknowledgement", acknowledgedLabel: "Acknowledged", collectionNotes: "Collection notes (optional)", confirmCollect: "Confirm collection", confirmSubmit: "Confirm",
  },
  te: {
    heading: "ప్రయోగశాల సమాచార వ్యవస్థ", subtitle: "పరీక్షల ఆర్డర్లు, నమూనాలు, ఫలితాలు మరియు నివేదికల విడుదలను నిర్వహించండి.",
    refresh: "రిఫ్రెష్", search: "UHID, ఆర్డర్, బార్‌కోడ్ లేదా పరీక్షతో వెతకండి", loading: "ప్రయోగశాల వివరాలు లోడ్ అవుతున్నాయి...", retry: "ప్రయోగశాల వివరాలను లోడ్ చేయలేకపోయాం", records: "రికార్డులు", page: "పేజీ", of: "లో", previous: "మునుపటి", next: "తదుపరి", noRows: "రికార్డులు లేవు", noFlag: "ఫ్లాగ్ లేదు", revision: "సవరణ", noRowsDesc: "ప్రయోగశాల కార్యకలాపాలు ప్రారంభమైన తర్వాత ఇక్కడ కనిపిస్తాయి.",
    totalOrders: "మొత్తం ఆర్డర్లు", pendingOrders: "పెండింగ్ ఆర్డర్లు", awaitingCollection: "సేకరణ కోసం", awaitingProcessing: "ప్రాసెసింగ్ కోసం", rejectedSamples: "తిరస్కరించిన నమూనాలు", verifyPatientUHID: "నమూనా సేకరణకు ముందు రోగి UHID ధృవీకరించండి", verifyOrderNumber: "ల్యాబ్ ఆర్డర్ నంబర్ ధృవీకరించండి", verifyQueue: "ధృవీకరణ కోసం", resultApprovalQueue: "ఫలిత ఆమోదం కోసం", approvalQueue: "నివేదిక ఆమోదం కోసం", releasedReports: "విడుదలైన నివేదికలు", critical: "క్రిటికల్ ఫలితాలు", averageTat: "సగటు సమయం (నిమి)",
    testCatalog: "పరీక్షల జాబితా", orders: "ఆర్డర్లు", samples: "నమూనాలు", processing: "ప్రాసెసింగ్", results: "ఫలితాలు", verification: "ధృవీకరణ", resultApproval: "ఫలిత ఆమోదం", reports: "నివేదికలు", criticalResults: "క్రిటికల్ ఫలితాలు", amend: "సవరించండి",
    testCode: "పరీక్ష కోడ్", testName: "పరీక్ష పేరు", categoryId: "వర్గం", serviceId: "బిల్లింగ్ సేవ", specimen: "నమూనా రకం", unit: "యూనిట్", edit: "సవరించండి", activate: "క్రియాశీలం చేయండి", deactivate: "నిష్క్రియం చేయండి", updateTest: "పరీక్షను నవీకరించండి", cancelEdit: "సవరణ రద్దు", description: "వివరణ", container: "నమూనా కంటైనర్", preparation: "తయారీ సూచనలు", processingInstructions: "ప్రాసెసింగ్ సూచనలు", tatMinutes: "పూర్తి సమయం (నిమిషాలు)", samplesRequired: "అవసరమైన నమూనాలు", referenceRange: "రిఫరెన్స్ పరిధి / క్రిటికల్ పరిమితులు (JSON)", criticalCapable: "ఈ పరీక్షలో క్రిటికల్ ఫలితాలు రావచ్చు", resultFormat: "ఫలిత రకం", resultOptions: "అనుమతించిన ఫలితాలు (కామాతో వేరు చేయండి)", saveTest: "పరీక్ష సృష్టించండి", catalogNote: "పరీక్ష పరిధులు మరియు క్రిటికల్ పరిమితులను ఆసుపత్రి ఆమోదించిన విలువలతో మాత్రమే నమోదు చేయండి.",
    orderNumber: "ఆర్డర్", patient: "రోగి UHID", tests: "పరీక్షలు", priority: "ప్రాధాన్యత",
    packageHeading: "పరీక్షల ప్యాకేజీలు", packageCode: "ప్యాకేజీ కోడ్", packageName: "ప్యాకేజీ పేరు", packageTests: "చేర్చిన పరీక్షలు", createPackage: "ప్యాకేజీ సృష్టించండి", package: "ప్యాకేజీ",
    categoryHeading: "పరీక్షల వర్గం", categoryCode: "వర్గం కోడ్", categoryName: "వర్గం పేరు", createCategory: "వర్గం సృష్టించండి", selectBillingService: "బిల్లింగ్ సేవను ఎంచుకోండి", selectCategory: "వర్గాన్ని ఎంచుకోండి", format: "ఫలిత ఫార్మాట్", active: "క్రియాశీలం", inactive: "నిష్క్రియం", assignedTechnician: "కేటాయించిన టెక్నీషియన్", unassigned: "కేటాయించలేదు", version: "సంచిక", history: "చరిత్ర", sampleHistory: "నమూనా ట్రాకింగ్ చరిత్ర", resultHistory: "ఫలిత చరిత్ర", close: "మూసివేయండి", noTrackingEvents: "ట్రాకింగ్ ఈవెంట్లు లేవు.", revisions: "సవరణలు", verificationDecisions: "ధృవీకరణ మరియు ఆమోద నిర్ణయాలు", noRevisions: "సవరణలు నమోదు కాలేదు.", noVerificationDecisions: "ధృవీకరణ లేదా ఆమోద నిర్ణయాలు నమోదు కాలేదు.", dashboardNote: "డాష్‌బోర్డ్ గణాంకాలు ప్రస్తుత ల్యాబ్ ఆర్డర్లు, నమూనాలు, ఫలితాలు మరియు నివేదికల ఆధారంగా లెక్కించబడతాయి.", clinicianAcknowledgement: "చికిత్స వైద్యుని గుర్తింపు",
    sample: "నమూనా", status: "స్థితి", action: "చర్య", collect: "సేకరించండి", receive: "స్వీకరించండి", accept: "ఆమోదించండి", reject: "తిరస్కరించండి", recollect: "మళ్లీ సేకరించండి", label: "లేబుల్", startProcessing: "ప్రాసెసింగ్ ప్రారంభించండి", reason: "కారణం (తిరస్కరణకు తప్పనిసరి)",
    orderItemId: "ఆర్డర్ ఐటమ్ ID", sampleId: "నమూనా ID", resultValue: "ఫలితం", numericValue: "సంఖ్యా ఫలితం (ఐచ్ఛికం)", notes: "ప్రాసెసింగ్ గమనికలు", enterResult: "ఫలితం సమర్పించండి", editResult: "ఫలితాన్ని సవరించండి", saveEditedResult: "సేవ్ చేసి మళ్లీ సమర్పించండి", amendResultTitle: "విడుదలైన ఫలితాన్ని సవరించండి", resultRecorded: "ఫలితం నమోదు చేయబడింది", verify: "ధృవీకరించండి", rejectResult: "సవరణకు తిరిగి పంపండి", report: "నివేదిక", approve: "ఆమోదించండి", release: "విడుదల చేయండి", download: "PDF డౌన్‌లోడ్", correct: "సరిచేసిన సంచిక", correctionReason: "సవరణ కారణం", acknowledge: "గుర్తించండి", noCritical: "శ్రద్ధ అవసరమైన క్రిటికల్ ఫలితాలు లేవు.", noPermission: "ఈ చర్యకు ప్రస్తుత పాత్రకు అనుమతి లేదు.", saved: "విజయవంతంగా సేవ్ చేయబడింది.", orderCreated: "ప్రయోగశాల ఆర్డర్ సృష్టించబడింది.",
    allStatuses: "అన్ని స్థితులు", turnaroundHeading: "టర్న్‌అరౌండ్ & పనిభారం నివేదికలు", workloadHeading: "టెక్నీషియన్ పనిభారం", tatFrom: "నుండి", tatTo: "వరకు", tatMinutesHeader: "టర్న్‌అరౌండ్ (నిమి)", releasedAtHeader: "విడుదల సమయం", awaitingAck: "వైద్యుని గుర్తింపు పెండింగ్‌లో ఉంది", acknowledgedLabel: "గుర్తించబడింది", collectionNotes: "సేకరణ గమనికలు (ఐచ్ఛికం)", confirmCollect: "సేకరణ నిర్ధారించండి", confirmSubmit: "నిర్ధారించండి",
  },
} as const;

type Props = { activeTab: string; roleCode: string; language: PreferredLanguage };

function errorText(error: unknown) {
  if (error && typeof error === "object" && "error" in error) {
    const payload = error as { error?: { message?: string } };
    return payload.error?.message || "Request failed.";
  }
  return error instanceof Error ? error.message : "Request failed.";
}

function tone(status: string): "ok" | "warn" | "error" | "neutral" {
  if (["released", "approved", "accepted", "completed", "verified"].includes(status)) return "ok";
  if (["rejected", "cancelled", "critical"].includes(status)) return "error";
  if (["pending_collection", "ordered", "submitted", "draft", "processing"].includes(status)) return "warn";
  return "neutral";
}

function labStatusLabel(status: string, language: PreferredLanguage) {
  const labels: Record<string, { en: string; te: string }> = {
    ordered: { en: "Ordered", te: "ఆర్డర్ చేయబడింది" },
    pending_collection: { en: "Pending collection", te: "సేకరణ పెండింగ్" },
    collected: { en: "Collected", te: "సేకరించబడింది" },
    received: { en: "Received", te: "స్వీకరించబడింది" },
    accepted: { en: "Accepted", te: "ఆమోదించబడింది" },
    rejected: { en: "Rejected", te: "తిరస్కరించబడింది" },
    processing: { en: "Processing", te: "ప్రాసెసింగ్" },
    completed: { en: "Completed", te: "పూర్తయింది" },
    result_entered: { en: "Result entered", te: "ఫలితం నమోదు చేయబడింది" },
    submitted: { en: "Submitted", te: "సమర్పించబడింది" },
    verified: { en: "Verified", te: "ధృవీకరించబడింది" },
    approved: { en: "Approved", te: "ఆమోదించబడింది" },
    released: { en: "Released", te: "విడుదల చేయబడింది" },
    amended: { en: "Amended", te: "సవరించబడింది" },
    draft: { en: "Draft", te: "డ్రాఫ్ట్" },
    corrected: { en: "Corrected", te: "సరిచేయబడింది" },
    cancelled: { en: "Cancelled", te: "రద్దు చేయబడింది" },
    critical: { en: "Critical", te: "క్రిటికల్" },
  };
  return labels[status]?.[language] ?? status.replaceAll("_", " ");
}

export function DiagnosticsWorkspace({ activeTab, roleCode, language }: Props) {
  const t = COPY[language === "te" ? "te" : "en"];
  const [loading, setLoading] = useState(false);
  const [page, setPage] = useState(1);
  const [pagination, setPagination] = useState<LabPaginationMeta | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [dashboard, setDashboard] = useState<LabDashboardSummary | null>(null);
  const [tests, setTests] = useState<LabTest[]>([]);
  const [packages, setPackages] = useState<LabTestPackage[]>([]);
  const [packageForm, setPackageForm] = useState({ package_code: "", package_name: "", description: "", test_ids: [] as string[] });
  const [editingTestId, setEditingTestId] = useState<string | null>(null);
  const [categories, setCategories] = useState<LabTestCategory[]>([]);
  const [billingServices, setBillingServices] = useState<LabBillingService[]>([]);
  const [orders, setOrders] = useState<LabOrder[]>([]);
  const [samples, setSamples] = useState<LabSample[]>([]);
  const [sampleHistory, setSampleHistory] = useState<LabSampleEvent[]>([]);
  const [historySampleId, setHistorySampleId] = useState("");
  const [historyLoading, setHistoryLoading] = useState(false);
  const [results, setResults] = useState<LabResult[]>([]);
  const [resultHistory, setResultHistory] = useState<LabResultHistory | null>(null);
  const [historyResultId, setHistoryResultId] = useState("");
  const [reports, setReports] = useState<LabReport[]>([]);
  const [turnaroundRows, setTurnaroundRows] = useState<LabTurnaroundRow[]>([]);
  const [workloadRows, setWorkloadRows] = useState<LabWorkloadRow[]>([]);
  const [tatDateFrom, setTatDateFrom] = useState("");
  const [tatDateTo, setTatDateTo] = useState("");
  const [metricsDenied, setMetricsDenied] = useState(false);
  const [criticalResults, setCriticalResults] = useState<LabResult[]>([]);
  const emptyTestForm = { test_code: "", test_name: "", category: "", service: "", sample_type: "", unit: "", description: "", container_requirement: "", preparation_instructions: "", processing_instructions: "", turnaround_minutes: "", samples_required: "1", reference_range: "", is_critical_capable: false, result_type: "numeric" as "numeric" | "text" | "qualitative", result_options: "" };
  const [testForm, setTestForm] = useState(emptyTestForm);
  const [categoryForm, setCategoryForm] = useState({ code: "", name: "", description: "" });
  const [resultForm, setResultForm] = useState({ order_item_id: "", sample_id: "", result_value: "", numeric_value: "", unit: "", processing_notes: "", result_type: "numeric" as "numeric" | "text" | "qualitative", result_options: [] as string[] });
  const [resultEntrySampleId, setResultEntrySampleId] = useState("");
  const [editingResult, setEditingResult] = useState<{
    id: string;
    test_name: string;
    mode: "update" | "amend";
    result_value: string;
    numeric_value: string;
    unit: string;
    processing_notes: string;
    correction_reason: string;
    result_type: "numeric" | "text" | "qualitative";
    result_options: string[];
  } | null>(null);
  const [collectModal, setCollectModal] = useState<{
    sampleId: string;
    uhid: string;
    orderNumber: string;
    notes: string;
  } | null>(null);
  const [reasonModal, setReasonModal] = useState<{
    kind: "reject_sample" | "reject_result" | "correct_report";
    targetId: string;
    title: string;
    label: string;
    reason: string;
  } | null>(null);

  const isApprover = roleCode === "R-08";
  const isTechnician = roleCode === "R-07";

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    setNotice("");
    setPagination(null);
    try {
      if (activeTab === "Overview") setDashboard(await getLabDashboard());
      else if (activeTab === "Test Catalog") {
        const [testPage, categoryRows, serviceRows, packageRows] = await Promise.all([
          listLabTestsPage(search, page),
          listLabCategories(),
          isApprover ? listLabBillingServices() : Promise.resolve([]),
          listLabTestPackages(),
        ]);
        setTests(testPage.items); setPagination(testPage.pagination); setCategories(categoryRows); setBillingServices(serviceRows); setPackages(packageRows);
      }
      else if (activeTab === "Orders") { const resultPage = await listLabOrdersPage(search, page, statusFilter); setOrders(resultPage.items); setPagination(resultPage.pagination); }
      else if (activeTab === "Samples") { const resultPage = await listLabSamplesPage(search, statusFilter, page); setSamples(resultPage.items); setPagination(resultPage.pagination); }
      else if (activeTab === "Processing") { const resultPage = await getLabProcessingWorklistPage(page); setSamples(resultPage.items); setPagination(resultPage.pagination); }
      else if (["Results", "Verification", "Result Approval"].includes(activeTab)) {
        const status = activeTab === "Verification" ? "verification_queue" : activeTab === "Result Approval" ? "approval_queue" : "";
        const resultPage = await listLabResultsPage(status, page, search); setResults(resultPage.items); setPagination(resultPage.pagination);
      }
      else if (activeTab === "Reports") {
        const resultPage = await listLabReportsPage(search, page);
        setReports(resultPage.items);
        setPagination(resultPage.pagination);
        if (roleCode === "R-08") {
          const [tatRes, workRes] = await Promise.allSettled([
            getLabTurnaround(tatDateFrom, tatDateTo),
            getLabWorkload(),
          ]);
          if (tatRes.status === "fulfilled" && workRes.status === "fulfilled") {
            setTurnaroundRows(tatRes.value);
            setWorkloadRows(workRes.value);
            setMetricsDenied(false);
          } else {
            setMetricsDenied(true);
          }
        }
      }
      else if (activeTab === "Critical Results") { const resultPage = await listCriticalLabResultsPage(page); setCriticalResults(resultPage.items); setPagination(resultPage.pagination); }
    } catch (loadError) {
      setError(errorText(loadError));
    } finally {
      setLoading(false);
    }
  }, [activeTab, isApprover, page, roleCode, search, statusFilter, tatDateFrom, tatDateTo]);

  useEffect(() => { setStatusFilter(""); setPage(1); }, [activeTab]);
  useEffect(() => { setPage(1); }, [search, statusFilter]);
  useEffect(() => { void load(); }, [load]);

  const perform = useCallback(async (action: () => Promise<unknown>, message = t.saved) => {
    setError("");
    setNotice("");
    try {
      await action();
      setNotice(message);
      await load();
    } catch (actionError) {
      setError(errorText(actionError));
    }
  }, [load, t.saved]);

  const openResultHistory = useCallback(async (resultId: string) => {
    setHistoryResultId(resultId);
    try {
      setResultHistory(await listLabResultHistory(resultId));
    } catch (historyError) {
      setError(errorText(historyError));
      setResultHistory(null);
    }
  }, []);

  const openSampleHistory = useCallback(async (sampleId: string) => {
    setHistorySampleId(sampleId);
    setHistoryLoading(true);
    try {
      setSampleHistory(await listLabSampleHistory(sampleId));
    } catch (historyError) {
      setError(errorText(historyError));
      setSampleHistory([]);
    } finally {
      setHistoryLoading(false);
    }
  }, []);

  const testColumns = useMemo(() => [
    { key: "code", header: t.testCode, render: (row: LabTest) => <span className="font-semibold">{row.test_code}</span> },
    { key: "name", header: t.testName, render: (row: LabTest) => <div><div className="font-medium">{row.test_name}</div><div className="text-xs text-muted">{row.category_name} · {row.sample_type}<div className="text-xs text-muted">{row.service_code} · {row.service_name}</div>{row.tariff_options.length > 0 && <div className="text-xs text-muted">{row.tariff_options.map((tariff) => `${tariff.payer_category}: ₹${tariff.unit_price}`).join(" · ")}</div>}</div></div> },
    { key: "format", header: t.format, render: (row: LabTest) => row.result_type === "qualitative" ? `Qualitative (${row.result_options.join(", ")})` : row.result_type },
    { key: "tat", header: "TAT", render: (row: LabTest) => row.turnaround_minutes ? `${row.turnaround_minutes} min` : "—" },
    { key: "active", header: t.status, render: (row: LabTest) => <StatusBadge label={row.is_active ? t.active : t.inactive} tone={row.is_active ? "ok" : "neutral"} /> },
    { key: "actions", header: t.action, render: (row: LabTest) => isApprover ? <div className="flex gap-2"><Button type="button" variant="secondary" onClick={() => { setEditingTestId(row.id); setTestForm({ test_code: row.test_code, test_name: row.test_name, category: row.category, service: row.service, sample_type: row.sample_type, unit: row.unit, description: row.description, container_requirement: row.container_requirement, preparation_instructions: row.preparation_instructions, processing_instructions: row.processing_instructions, turnaround_minutes: row.turnaround_minutes ? String(row.turnaround_minutes) : "", samples_required: String(row.samples_required), reference_range: JSON.stringify(row.reference_range), is_critical_capable: row.is_critical_capable, result_type: row.result_type, result_options: row.result_options.join(", ") }); }}>{t.edit}</Button><Button type="button" variant="secondary" onClick={() => void perform(() => updateLabTest(row.id, { is_active: !row.is_active }), t.saved)}>{row.is_active ? t.deactivate : t.activate}</Button></div> : <span className="text-xs text-muted">—</span> },
  ], [isApprover, perform, t]);

  const orderColumns = useMemo(() => [
    { key: "order", header: t.orderNumber, render: (row: LabOrder) => <div><div className="font-semibold">{row.order_number}</div><div className="text-xs text-muted">{row.ordered_at ? new Date(row.ordered_at).toLocaleString() : ""}</div></div> },
    { key: "patient", header: t.patient, render: (row: LabOrder) => <div><div>{row.patient_uhid}</div><div className="text-xs text-muted">{row.patient_name}</div></div> },
    { key: "tests", header: t.tests, render: (row: LabOrder) => row.items.map((item) => item.test_name_snapshot).join(", ") },
    { key: "priority", header: t.priority, render: (row: LabOrder) => <StatusBadge label={row.priority.toUpperCase()} tone={row.priority === "stat" ? "error" : row.priority === "urgent" ? "warn" : "neutral"} /> },
    { key: "status", header: t.status, render: (row: LabOrder) => <StatusBadge label={labStatusLabel(row.status, language)} tone={tone(row.status)} /> },
  ], [language, t]);

  const sampleColumns = useMemo(() => [
    { key: "sample", header: t.sample, render: (row: LabSample) => <div><div className="font-semibold">{row.sample_number}</div><div className="text-xs text-muted">{row.barcode}</div></div> },
    { key: "order", header: t.orderNumber, render: (row: LabSample) => row.order_number },
    { key: "patient", header: t.patient, render: (row: LabSample) => row.patient_uhid },
    { key: "test", header: t.testName, render: (row: LabSample) => row.test_name },
    { key: "technician", header: t.assignedTechnician, render: (row: LabSample) => <div>{row.assigned_technician_name || t.unassigned}<div className="text-xs text-muted">{row.processing_started_at ? new Date(row.processing_started_at).toLocaleString() : ""}</div></div> },
    { key: "status", header: t.status, render: (row: LabSample) => <StatusBadge label={labStatusLabel(row.status, language)} tone={tone(row.status)} /> },
    { key: "actions", header: t.action, render: (row: LabSample) => <div className="flex flex-wrap gap-1">{isTechnician && row.status === "pending_collection" && <Button type="button" onClick={() => setCollectModal({ sampleId: row.id, uhid: row.patient_uhid, orderNumber: row.order_number, notes: "" })}>{t.collect}</Button>}{isTechnician && row.status === "collected" && <Button type="button" onClick={() => void perform(() => receiveLabSample(row.id))}>{t.receive}</Button>}{isTechnician && row.status === "received" && <Button type="button" onClick={() => void perform(() => acceptLabSample(row.id))}>{t.accept}</Button>}{isTechnician && row.status === "accepted" && <Button type="button" onClick={() => void perform(() => startLabProcessing(row.id))}>{t.startProcessing}</Button>}{isTechnician && row.status === "processing" && (row.active_result_id ? <StatusBadge label={t.resultRecorded} tone="neutral" /> : <Button type="button" variant="secondary" onClick={() => { setResultEntrySampleId(row.id); setResultForm({ order_item_id: row.order_item, sample_id: row.id, result_value: "", numeric_value: "", unit: row.unit, processing_notes: "", result_type: row.result_type, result_options: row.result_options }); }}>{t.enterResult}</Button>)}{isTechnician && ["collected", "received"].includes(row.status) && <Button type="button" variant="danger" onClick={() => setReasonModal({ kind: "reject_sample", targetId: row.id, title: t.reject, label: t.reason, reason: "" })}>{t.reject}</Button>}{isTechnician && row.status === "rejected" && <Button type="button" variant="secondary" onClick={() => void perform(() => recollectLabSample(row.id))}>{t.recollect}</Button>}<Button type="button" variant="secondary" onClick={() => void perform(async () => triggerBlobDownload(await downloadLabSampleLabel(row.id), `${row.sample_number}.pdf`))}><Download className="mr-1 h-3 w-3" />{t.label}</Button><Button type="button" variant="secondary" onClick={() => void openSampleHistory(row.id)}>{t.history}</Button></div> },
  ], [isTechnician, language, openSampleHistory, perform, t]);

  const resultColumns = useMemo(() => [
    { key: "test", header: t.testName, render: (row: LabResult) => <div><div className="font-semibold">{row.test_name}</div><div className="text-xs text-muted">{row.order_number} · {row.patient_uhid}</div></div> },
    { key: "value", header: t.resultValue, render: (row: LabResult) => <div>{row.result_value} {row.unit}<div className="text-xs text-muted">{row.abnormal_flag || t.noFlag}</div></div> },
    { key: "status", header: t.status, render: (row: LabResult) => <StatusBadge label={row.is_critical ? t.critical : labStatusLabel(row.status, language)} tone={row.is_critical ? "error" : tone(row.status)} /> },
    { key: "actions", header: t.action, render: (row: LabResult) => <div className="flex flex-wrap gap-2">{activeTab === "Results" && isTechnician && ["draft", "submitted"].includes(row.status) && <Button type="button" variant="secondary" onClick={() => setEditingResult({ id: row.id, test_name: row.test_name, mode: "update", result_value: row.result_value, numeric_value: row.numeric_value ?? "", unit: row.unit, processing_notes: row.processing_notes, correction_reason: "", result_type: row.result_type ?? "numeric", result_options: row.result_options ?? [] })}>{t.editResult}</Button>}{activeTab === "Verification" && isApprover && ["submitted", "amended"].includes(row.status) && <><Button type="button" onClick={() => void perform(() => verifyLabResult(row.id, "verified"))}>{t.verify}</Button><Button type="button" variant="secondary" onClick={() => setReasonModal({ kind: "reject_result", targetId: row.id, title: t.rejectResult, label: t.reason, reason: "" })}>{t.rejectResult}</Button></>}{activeTab === "Result Approval" && isApprover && row.status === "verified" && <Button type="button" onClick={() => void perform(() => approveLabResult(row.id))}>{t.approve}</Button>}{activeTab === "Results" && isApprover && row.status === "released" && <Button type="button" variant="secondary" onClick={() => setEditingResult({ id: row.id, test_name: row.test_name, mode: "amend", result_value: row.result_value, numeric_value: row.numeric_value ?? "", unit: row.unit, processing_notes: row.processing_notes, correction_reason: "", result_type: row.result_type ?? "numeric", result_options: row.result_options ?? [] })}>{t.amend}</Button>}<Button type="button" variant="secondary" onClick={() => void openResultHistory(row.id)}>{t.history}</Button></div> },
  ], [activeTab, isApprover, isTechnician, language, openResultHistory, perform, t]);

  const reportColumns = useMemo(() => [
    { key: "report", header: t.report, render: (row: LabReport) => <div><div className="font-semibold">{row.report_number}</div><div className="text-xs text-muted">{row.order_number} · {row.patient_uhid}</div></div> },
    { key: "version", header: t.version, render: (row: LabReport) => `v${row.current_version}` },
    { key: "status", header: t.status, render: (row: LabReport) => <StatusBadge label={labStatusLabel(row.status, language)} tone={tone(row.status)} /> },
    { key: "actions", header: t.action, render: (row: LabReport) => <div className="flex flex-wrap gap-1">{isApprover && row.status === "draft" && <Button type="button" onClick={() => void perform(() => approveLabReport(row.id))}>{t.approve}</Button>}{isApprover && row.status === "approved" && <Button type="button" onClick={() => void perform(() => releaseLabReport(row.id))}>{t.release}</Button>}{isApprover && ["released", "corrected"].includes(row.status) && <Button type="button" variant="secondary" onClick={() => setReasonModal({ kind: "correct_report", targetId: row.id, title: t.correct, label: t.correctionReason, reason: "" })}>{t.correct}</Button>}<Button type="button" variant="secondary" onClick={() => void perform(async () => triggerBlobDownload(await downloadLabReportPdf(row.id), `${row.report_number}.pdf`))}><Download className="mr-1 h-3 w-3" />{t.download}</Button></div> },
  ], [isApprover, language, perform, t]);

  async function submitCategory(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await perform(() => createLabCategory(categoryForm), t.saved);
    setCategoryForm({ code: "", name: "", description: "" });
  }

  async function submitPackage(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await perform(() => createLabTestPackage(packageForm), t.saved);
    setPackageForm({ package_code: "", package_name: "", description: "", test_ids: [] });
  }

  async function submitTest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    let referenceRange: Record<string, unknown> = {};
    try {
      const parsed = testForm.reference_range.trim() ? JSON.parse(testForm.reference_range) : {};
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("Reference range must be a JSON object.");
      referenceRange = parsed as Record<string, unknown>;
    } catch {
      setError("Reference range must be a valid JSON object using hospital-approved values.");
      return;
    }
    await perform(() => (editingTestId ? updateLabTest(editingTestId, {
      ...testForm,
      turnaround_minutes: testForm.turnaround_minutes ? Number(testForm.turnaround_minutes) : null,
      samples_required: Number(testForm.samples_required),
      result_options: testForm.result_type === "qualitative" ? testForm.result_options.split(",").map((value) => value.trim()).filter(Boolean) : [],
      reference_range: referenceRange,
    }) : createLabTest({
      ...testForm,
      turnaround_minutes: testForm.turnaround_minutes ? Number(testForm.turnaround_minutes) : null,
      samples_required: Number(testForm.samples_required),
      result_options: testForm.result_type === "qualitative" ? testForm.result_options.split(",").map((value) => value.trim()).filter(Boolean) : [],
      reference_range: referenceRange,
      is_active: true,
    })), t.saved);
    setTestForm(emptyTestForm);
    setEditingTestId(null);
  }

  async function submitResult(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await perform(() => createLabResult({
      order_item_id: resultForm.order_item_id,
      sample_id: resultForm.sample_id,
      result_value: resultForm.result_value,
      numeric_value: resultForm.numeric_value || null,
      unit: resultForm.unit,
      processing_notes: resultForm.processing_notes,
    }));
    setResultForm({ order_item_id: "", sample_id: "", result_value: "", numeric_value: "", unit: "", processing_notes: "", result_type: "numeric", result_options: [] });
    setResultEntrySampleId("");
  }

  return (
    <div className="space-y-5">
      <section className="v4-hero flex flex-wrap items-center justify-between gap-4 rounded-3xl p-6 text-white">
        <div className="flex items-center gap-3">
          <div className="rounded-2xl bg-white/15 p-3"><FlaskConical className="h-7 w-7" /></div>
          <div><p className="text-xs font-semibold uppercase tracking-wider text-white/75">FR-LAB · Diagnostics</p><h1 className="text-2xl font-bold">{t.heading}</h1><p className="mt-1 max-w-2xl text-sm text-white/85">{t.subtitle}</p></div>
        </div>
        <Button type="button" variant="secondary" onClick={() => void load()} disabled={loading}><RefreshCw className="mr-2 h-4 w-4" />{t.refresh}</Button>
      </section>

      {notice && <div role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900">{notice}</div>}
      {error && <ErrorState title={t.retry} message={error} onRetry={() => void load()} />}
      {loading && <LoadingState message={t.loading} />}

      {activeTab !== "Overview" && activeTab !== "Critical Results" && (
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex flex-1 min-w-[220px] items-center gap-2"><Search className="h-4 w-4 text-muted" /><SearchInput value={search} onChange={(value) => { setSearch(value); setPage(1); }} placeholder={t.search} /></div>
          {activeTab === "Orders" && (
            <select aria-label={t.status} value={statusFilter} onChange={(e) => { setStatusFilter(e.target.value); setPage(1); }} className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm">
              <option value="">{t.allStatuses}</option>
              {["ordered", "collected", "processing", "result_entered", "verified", "approved", "released", "rejected", "cancelled"].map((s) => (
                <option key={s} value={s}>{labStatusLabel(s, language)}</option>
              ))}
            </select>
          )}
          {activeTab === "Samples" && (
            <select aria-label={t.status} value={statusFilter} onChange={(e) => { setStatusFilter(e.target.value); setPage(1); }} className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm">
              <option value="">{t.allStatuses}</option>
              {["pending_collection", "collected", "received", "accepted", "processing", "completed", "rejected"].map((s) => (
                <option key={s} value={s}>{labStatusLabel(s, language)}</option>
              ))}
            </select>
          )}
        </div>
      )}

      {activeTab === "Overview" && dashboard && (
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
            {([
              { label: t.totalOrders, value: dashboard.total_orders, Icon: Activity },
              { label: t.pendingOrders, value: dashboard.pending_orders, Icon: Activity },
              { label: t.awaitingCollection, value: dashboard.samples_awaiting_collection, Icon: FlaskConical },
              { label: t.awaitingProcessing, value: dashboard.samples_awaiting_processing, Icon: Activity },
              { label: t.rejectedSamples, value: dashboard.samples_rejected, Icon: AlertTriangle },
              { label: t.verifyQueue, value: dashboard.results_awaiting_verification, Icon: CheckCircle2 },
              { label: t.resultApprovalQueue, value: dashboard.results_awaiting_approval, Icon: CheckCircle2 },
              { label: t.approvalQueue, value: dashboard.reports_awaiting_approval, Icon: CheckCircle2 },
              { label: t.releasedReports, value: dashboard.released_reports, Icon: CheckCircle2 },
              { label: t.critical, value: dashboard.critical_results, Icon: AlertTriangle },
              { label: t.averageTat, value: dashboard.average_turnaround_minutes ?? "—", Icon: Activity },
            ] satisfies { label: string; value: string | number; Icon: LucideIcon }[]).map(({ label, value, Icon }) => <Card key={label} className="space-y-2"><div className="flex items-center justify-between text-muted"><span className="text-xs font-medium">{label}</span><Icon className="h-4 w-4" /></div><div className="text-2xl font-bold tabular-nums">{value}</div></Card>)}
          </div>
          <Card><p className="text-sm text-muted">{t.dashboardNote}</p></Card>
        </div>
      )}

      {activeTab === "Test Catalog" && (
        <div className="space-y-4">
          {isApprover && <Card className="space-y-3"><h2 className="font-semibold">{t.categoryHeading}</h2><form className="grid gap-3 md:grid-cols-3" onSubmit={(event) => void submitCategory(event)}><FormField id="lab-category-code" label={t.categoryCode} required><input id="lab-category-code" value={categoryForm.code} onChange={(e) => setCategoryForm((p) => ({ ...p, code: e.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required /></FormField><FormField id="lab-category-name" label={t.categoryName} required><input id="lab-category-name" value={categoryForm.name} onChange={(e) => setCategoryForm((p) => ({ ...p, name: e.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required /></FormField><FormField id="lab-category-description" label={t.description}><input id="lab-category-description" value={categoryForm.description} onChange={(e) => setCategoryForm((p) => ({ ...p, description: e.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" /></FormField><div className="md:col-span-3"><Button type="submit">{t.createCategory}</Button></div></form></Card>}
          {isApprover && <Card className="space-y-3"><h2 className="font-semibold">{editingTestId ? t.updateTest : t.saveTest}</h2><p className="text-xs text-muted">{t.catalogNote}</p><form className="grid gap-3 md:grid-cols-3" onSubmit={(event) => void submitTest(event)}>
            {(["test_code", "test_name", "sample_type", "unit"] as const).map((field) => <FormField key={field} id={`lab-${field}`} label={({ test_code: t.testCode, test_name: t.testName, sample_type: t.specimen, unit: t.unit })[field]} required><input id={`lab-${field}`} value={testForm[field]} onChange={(event) => setTestForm((prev) => ({ ...prev, [field]: event.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required /></FormField>)}
            <FormField id="lab-test-service" label={t.serviceId} required><select id="lab-test-service" value={testForm.service} onChange={(event) => setTestForm((prev) => ({ ...prev, service: event.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required><option value="">{t.selectBillingService}</option>{billingServices.map((service) => <option key={service.id} value={service.id}>{service.service_code} — {service.name}{service.tariff_options.length ? ` (${service.tariff_options.map((tariff) => `${tariff.payer_category}: ₹${tariff.unit_price}`).join(", ")})` : ""}</option>)}</select></FormField>
            <FormField id="lab-test-description" label={t.description}><textarea id="lab-test-description" value={testForm.description} onChange={(event) => setTestForm((prev) => ({ ...prev, description: event.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" rows={2} /></FormField>
            <FormField id="lab-test-container" label={t.container}><input id="lab-test-container" value={testForm.container_requirement} onChange={(event) => setTestForm((prev) => ({ ...prev, container_requirement: event.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" /></FormField>
            <FormField id="lab-test-preparation" label={t.preparation}><textarea id="lab-test-preparation" value={testForm.preparation_instructions} onChange={(event) => setTestForm((prev) => ({ ...prev, preparation_instructions: event.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" rows={2} /></FormField>
            <FormField id="lab-test-processing" label={t.processingInstructions}><textarea id="lab-test-processing" value={testForm.processing_instructions} onChange={(event) => setTestForm((prev) => ({ ...prev, processing_instructions: event.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" rows={2} /></FormField>
            <FormField id="lab-test-tat" label={t.tatMinutes}><input id="lab-test-tat" type="number" min="1" value={testForm.turnaround_minutes} onChange={(event) => setTestForm((prev) => ({ ...prev, turnaround_minutes: event.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" /></FormField>
            <FormField id="lab-test-samples" label={t.samplesRequired} required><input id="lab-test-samples" type="number" min="1" value={testForm.samples_required} onChange={(event) => setTestForm((prev) => ({ ...prev, samples_required: event.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required /></FormField>
            <FormField id="lab-test-reference-range" label={t.referenceRange}><textarea id="lab-test-reference-range" value={testForm.reference_range} onChange={(event) => setTestForm((prev) => ({ ...prev, reference_range: event.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" rows={3} placeholder='{"low": 0, "high": 0, "critical_low": 0, "critical_high": 0}' /></FormField>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={testForm.is_critical_capable} onChange={(event) => setTestForm((prev) => ({ ...prev, is_critical_capable: event.target.checked }))} />{t.criticalCapable}</label>
            <FormField id="lab-test-category" label={t.categoryId} required><select id="lab-test-category" value={testForm.category} onChange={(event) => setTestForm((prev) => ({ ...prev, category: event.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required><option value="">{t.selectCategory}</option>{categories.map((category) => <option key={category.id} value={category.id}>{category.name}</option>)}</select></FormField>
            <FormField id="lab-test-result-format" label={t.resultFormat}><select id="lab-test-result-format" value={testForm.result_type} onChange={(event) => setTestForm((prev) => ({ ...prev, result_type: event.target.value as "numeric" | "text" | "qualitative" }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"><option value="numeric">Numeric</option><option value="text">Text</option><option value="qualitative">Qualitative</option></select></FormField>
            {testForm.result_type === "qualitative" && <FormField id="lab-test-result-options" label={t.resultOptions} required><input id="lab-test-result-options" value={testForm.result_options} onChange={(event) => setTestForm((prev) => ({ ...prev, result_options: event.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required /></FormField>}
            <div className="md:col-span-3 flex gap-2"><Button type="submit">{editingTestId ? t.updateTest : t.saveTest}</Button>{editingTestId && <Button type="button" variant="secondary" onClick={() => { setEditingTestId(null); setTestForm(emptyTestForm); }}>{t.cancelEdit}</Button>}</div>
          </form></Card>}
          {isApprover && <Card className="space-y-3"><h2 className="font-semibold">{t.packageHeading}</h2><form className="grid gap-3 md:grid-cols-3" onSubmit={(event) => void submitPackage(event)}><FormField id="lab-package-code" label={t.packageCode} required><input id="lab-package-code" value={packageForm.package_code} onChange={(event) => setPackageForm((prev) => ({ ...prev, package_code: event.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required /></FormField><FormField id="lab-package-name" label={t.packageName} required><input id="lab-package-name" value={packageForm.package_name} onChange={(event) => setPackageForm((prev) => ({ ...prev, package_name: event.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required /></FormField><FormField id="lab-package-description" label={t.description}><input id="lab-package-description" value={packageForm.description} onChange={(event) => setPackageForm((prev) => ({ ...prev, description: event.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" /></FormField><FormField id="lab-package-tests" label={t.packageTests} required><select id="lab-package-tests" multiple value={packageForm.test_ids} onChange={(event) => setPackageForm((prev) => ({ ...prev, test_ids: Array.from(event.target.selectedOptions, (option) => option.value) }))} className="min-h-28 w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required>{tests.filter((test) => test.is_active).map((test) => <option key={test.id} value={test.id}>{test.test_code} — {test.test_name}</option>)}</select></FormField><div className="md:col-span-3"><Button type="submit" disabled={packageForm.test_ids.length === 0}>{t.createPackage}</Button></div></form></Card>}
          {packages.length > 0 && <Card className="space-y-2"><h3 className="font-semibold">{t.packageHeading}</h3>{packages.map((pkg) => <div key={pkg.id} className="flex flex-wrap items-center justify-between gap-2 border-b border-line py-2"><div><div className="font-medium">{pkg.package_code} · {pkg.package_name}</div><div className="text-xs text-muted">{pkg.tests.map((test) => test.test_name).join(", ")}</div></div><StatusBadge label={pkg.is_active ? t.active : t.inactive} tone={pkg.is_active ? "ok" : "neutral"} /></div>)}</Card>}
          {tests.length ? <DataTable columns={testColumns} rows={tests} rowKey={(row) => row.id} /> : !loading && <EmptyState title={t.noRows} description={t.noRowsDesc} />}
        </div>
      )}

      {activeTab === "Orders" && (
        orders.length ? <DataTable columns={orderColumns} rows={orders} rowKey={(row) => row.id} /> : !loading && <EmptyState title={t.noRows} description={t.noRowsDesc} />
      )}

      {(activeTab === "Samples" || activeTab === "Processing") && (
        <div className="space-y-4">
          {samples.length ? <DataTable columns={sampleColumns} rows={samples} rowKey={(row) => row.id} /> : !loading && <EmptyState title={t.noRows} description={t.noRowsDesc} />}
          {activeTab === "Processing" && resultEntrySampleId && <Card className="space-y-3"><div className="flex items-center justify-between"><h3 className="font-semibold">{t.enterResult}</h3><Button type="button" variant="secondary" onClick={() => setResultEntrySampleId("")}>{t.close}</Button></div><form className="grid gap-3 md:grid-cols-3" onSubmit={(event) => void submitResult(event)}>
            <FormField id="lab-processing-result-order-item" label={t.orderItemId} required><input id="lab-processing-result-order-item" value={resultForm.order_item_id} readOnly className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" /></FormField>
            <FormField id="lab-processing-result-sample" label={t.sampleId} required><input id="lab-processing-result-sample" value={resultForm.sample_id} readOnly className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" /></FormField>
            <FormField id="lab-processing-result-value" label={t.resultValue} required>{resultForm.result_type === "qualitative" ? <select id="lab-processing-result-value" value={resultForm.result_value} onChange={(event) => setResultForm((previous) => ({ ...previous, result_value: event.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required><option value="">Select result</option>{resultForm.result_options.map((option) => <option key={option} value={option}>{option}</option>)}</select> : <input id="lab-processing-result-value" value={resultForm.result_value} onChange={(event) => setResultForm((previous) => ({ ...previous, result_value: event.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required />}</FormField>
            {resultForm.result_type === "numeric" && <FormField id="lab-processing-result-numeric" label={t.numericValue} required><input id="lab-processing-result-numeric" type="number" step="any" value={resultForm.numeric_value} onChange={(event) => setResultForm((previous) => ({ ...previous, numeric_value: event.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required /></FormField>}
            <FormField id="lab-processing-result-unit" label={t.unit}><input id="lab-processing-result-unit" value={resultForm.unit} onChange={(event) => setResultForm((previous) => ({ ...previous, unit: event.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" /></FormField>
            <FormField id="lab-processing-result-notes" label={t.notes}><input id="lab-processing-result-notes" value={resultForm.processing_notes} onChange={(event) => setResultForm((previous) => ({ ...previous, processing_notes: event.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" /></FormField>
            <div className="md:col-span-3"><Button type="submit">{t.enterResult}</Button></div>
          </form></Card>}
          {historySampleId && <Card className="space-y-3"><div className="flex items-center justify-between"><h3 className="font-semibold">{t.sampleHistory}</h3><Button type="button" variant="secondary" onClick={() => { setHistorySampleId(""); setSampleHistory([]); }}>{t.close}</Button></div>{historyLoading ? <LoadingState message={t.loading} /> : sampleHistory.length ? <ol className="space-y-2">{sampleHistory.map((event) => <li key={event.id} className="border-l-2 border-line pl-3"><div className="text-sm font-semibold">{labStatusLabel(event.to_status, language)}</div><div className="text-xs text-muted">{new Date(event.occurred_at).toLocaleString()} · {event.actor_name}</div>{event.reason && <div className="text-xs text-muted">{event.reason}</div>}</li>)}</ol> : <p className="text-sm text-muted">{t.noTrackingEvents}</p>}</Card>}
        </div>
      )}

      {["Results", "Verification", "Result Approval"].includes(activeTab) && (
        <div className="space-y-4">
          {activeTab === "Results" && isTechnician && <Card className="space-y-3"><h2 className="font-semibold">{t.enterResult}</h2><form className="grid gap-3 md:grid-cols-3" onSubmit={(event) => void submitResult(event)}>
            {(["order_item_id", "sample_id", "result_value", "numeric_value", "unit", "processing_notes"] as const).map((field) => <FormField key={field} id={`lab-result-${field}`} label={({ order_item_id: t.orderItemId, sample_id: t.sampleId, result_value: t.resultValue, numeric_value: t.numericValue, unit: t.unit, processing_notes: t.notes })[field]} required={field === "order_item_id" || field === "sample_id" || field === "result_value"}><input id={`lab-result-${field}`} value={resultForm[field]} onChange={(e) => setResultForm((p) => ({ ...p, [field]: e.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required={field === "order_item_id" || field === "sample_id" || field === "result_value"} /></FormField>)}
            <div className="md:col-span-3"><Button type="submit">{t.enterResult}</Button></div>
          </form></Card>}
          {results.length ? <DataTable columns={resultColumns} rows={results} rowKey={(row) => row.id} /> : !loading && <EmptyState title={t.noRows} description={t.noRowsDesc} />}
          {historyResultId && resultHistory && <Card className="space-y-3"><div className="flex items-center justify-between"><h3 className="font-semibold">{t.resultHistory}</h3><Button type="button" variant="secondary" onClick={() => { setHistoryResultId(""); setResultHistory(null); }}>{t.close}</Button></div><div><p className="text-sm font-semibold">{t.revisions}</p>{resultHistory.revisions.length ? resultHistory.revisions.map((revision) => <div key={revision.id} className="border-l-2 border-line py-2 pl-3 text-sm"><div>Revision {revision.revision_number} · {revision.changed_by_name}</div><div className="text-xs text-muted">{revision.reason} · {new Date(revision.created_at).toLocaleString()}</div></div>) : <p className="text-xs text-muted">{t.noRevisions}</p>}</div><div><p className="text-sm font-semibold">{t.verificationDecisions}</p>{resultHistory.verification_decisions.length ? resultHistory.verification_decisions.map((decision) => <div key={decision.id} className="border-l-2 border-line py-2 pl-3 text-sm"><div>{labStatusLabel(decision.decision, language)} · {decision.approver_name}</div><div className="text-xs text-muted">{decision.decision_reason} · {new Date(decision.decided_at).toLocaleString()}</div></div>) : <p className="text-xs text-muted">{t.noVerificationDecisions}</p>}</div></Card>}
        </div>
      )}

      {activeTab === "Reports" && (
        <div className="space-y-4">
          {reports.length ? <DataTable columns={reportColumns} rows={reports} rowKey={(row) => row.id} /> : !loading && <EmptyState title={t.noRows} description={t.noRowsDesc} />}
          {isApprover && !metricsDenied && (
            <Card className="space-y-3">
              <div className="flex flex-wrap items-end justify-between gap-3">
                <h3 className="font-semibold">{t.turnaroundHeading}</h3>
                <div className="flex flex-wrap items-end gap-2">
                  <FormField id="lab-tat-from" label={t.tatFrom}><input id="lab-tat-from" type="date" value={tatDateFrom} onChange={(e) => setTatDateFrom(e.target.value)} className="rounded-lg border border-line bg-canvas px-2.5 py-1.5 text-sm" /></FormField>
                  <FormField id="lab-tat-to" label={t.tatTo}><input id="lab-tat-to" type="date" value={tatDateTo} onChange={(e) => setTatDateTo(e.target.value)} className="rounded-lg border border-line bg-canvas px-2.5 py-1.5 text-sm" /></FormField>
                </div>
              </div>
              {turnaroundRows.length > 0 && (
                <DataTable
                  columns={[
                    { key: "report", header: t.report, render: (row: LabTurnaroundRow) => row.report_number },
                    { key: "order", header: t.orderNumber, render: (row: LabTurnaroundRow) => row.order_number },
                    { key: "released", header: t.releasedAtHeader, render: (row: LabTurnaroundRow) => new Date(row.released_at).toLocaleString() },
                    { key: "tat", header: t.tatMinutesHeader, render: (row: LabTurnaroundRow) => String(row.turnaround_minutes) },
                  ]}
                  rows={turnaroundRows}
                  rowKey={(row) => row.report_number}
                />
              )}
              {workloadRows.length > 0 && (
                <div className="space-y-2 border-t border-line pt-3">
                  <h4 className="text-sm font-semibold">{t.workloadHeading}</h4>
                  <DataTable
                    columns={[
                      { key: "tech", header: t.assignedTechnician, render: (row: LabWorkloadRow) => [row.assigned_technician__first_name, row.assigned_technician__last_name].filter(Boolean).join(" ") || t.unassigned },
                      { key: "total", header: t.totalOrders, render: (row: LabWorkloadRow) => String(row.total_items) },
                      { key: "pending", header: t.pendingOrders, render: (row: LabWorkloadRow) => String(row.pending_items) },
                      { key: "done", header: t.releasedReports, render: (row: LabWorkloadRow) => String(row.completed_items) },
                    ]}
                    rows={workloadRows}
                    rowKey={(row) => row.assigned_technician_id || "unassigned"}
                  />
                </div>
              )}
            </Card>
          )}
        </div>
      )}

      {activeTab === "Critical Results" && (
        criticalResults.length ? <DataTable columns={[
          { key: "test", header: t.testName, render: (row: LabResult) => <div><div className="font-semibold">{row.test_name}</div><div className="text-xs text-muted">{row.order_number} · {row.patient_uhid}</div></div> },
          { key: "value", header: t.resultValue, render: (row: LabResult) => `${row.result_value} ${row.unit}` },
          { key: "status", header: t.status, render: () => <StatusBadge label="CRITICAL" tone="error" /> },
          { key: "ack", header: t.action, render: (row: LabResult) => row.is_acknowledged ? <span className="text-xs text-emerald-700">{t.acknowledgedLabel}{row.acknowledged_by_name ? ` · ${row.acknowledged_by_name}` : ""}{row.acknowledged_at ? ` · ${new Date(row.acknowledged_at).toLocaleString()}` : ""}</span> : <span className="text-xs text-muted">{t.awaitingAck}</span> },
        ]} rows={criticalResults} rowKey={(row) => row.id} /> : !loading && <EmptyState title={t.noCritical} description={t.noRowsDesc} />
      )}

      {editingResult && (
        <div role="dialog" aria-modal="true" aria-label={editingResult.mode === "amend" ? t.amendResultTitle : t.editResult} className="fixed inset-0 z-50 grid place-items-center bg-black/50 p-4">
          <Card className="w-full max-w-lg space-y-3">
            <h3 className="font-semibold">{editingResult.mode === "amend" ? t.amendResultTitle : t.editResult}: {editingResult.test_name}</h3>
            <form
              className="space-y-3"
              onSubmit={(e) => {
                e.preventDefault();
                if (editingResult.mode === "amend") {
                  void perform(async () => {
                    await amendLabResult(editingResult.id, {
                      result_value: editingResult.result_value,
                      numeric_value: editingResult.result_type === "numeric" ? (editingResult.numeric_value || editingResult.result_value) : null,
                      unit: editingResult.unit,
                      processing_notes: editingResult.processing_notes,
                      correction_reason: editingResult.correction_reason,
                    });
                    setEditingResult(null);
                  });
                } else {
                  void perform(async () => {
                    await updateLabResult(editingResult.id, {
                      result_value: editingResult.result_value,
                      numeric_value: editingResult.result_type === "numeric" ? (editingResult.numeric_value || editingResult.result_value) : null,
                      unit: editingResult.unit,
                      processing_notes: editingResult.processing_notes,
                    });
                    setEditingResult(null);
                  });
                }
              }}
            >
              <FormField id="edit-result-value" label={t.resultValue} required>
                {editingResult.result_type === "qualitative" && editingResult.result_options.length > 0 ? (
                  <select id="edit-result-value" value={editingResult.result_value} onChange={(e) => setEditingResult((p) => p && ({ ...p, result_value: e.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required>
                    {editingResult.result_options.map((opt) => <option key={opt} value={opt}>{opt}</option>)}
                  </select>
                ) : (
                  <input id="edit-result-value" value={editingResult.result_value} onChange={(e) => setEditingResult((p) => p && ({ ...p, result_value: e.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required />
                )}
              </FormField>
              {editingResult.result_type === "numeric" && (
                <FormField id="edit-result-numeric" label={t.numericValue} required>
                  <input id="edit-result-numeric" type="number" step="any" value={editingResult.numeric_value} onChange={(e) => setEditingResult((p) => p && ({ ...p, numeric_value: e.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required />
                </FormField>
              )}
              <FormField id="edit-result-unit" label={t.unit}>
                <input id="edit-result-unit" value={editingResult.unit} onChange={(e) => setEditingResult((p) => p && ({ ...p, unit: e.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" />
              </FormField>
              <FormField id="edit-result-notes" label={t.notes}>
                <input id="edit-result-notes" value={editingResult.processing_notes} onChange={(e) => setEditingResult((p) => p && ({ ...p, processing_notes: e.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" />
              </FormField>
              {editingResult.mode === "amend" && (
                <FormField id="edit-result-reason" label={t.correctionReason} required>
                  <input id="edit-result-reason" value={editingResult.correction_reason} onChange={(e) => setEditingResult((p) => p && ({ ...p, correction_reason: e.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required />
                </FormField>
              )}
              <div className="flex justify-end gap-2">
                <Button type="button" variant="secondary" onClick={() => setEditingResult(null)}>{t.close}</Button>
                <Button type="submit">{t.saveEditedResult}</Button>
              </div>
            </form>
          </Card>
        </div>
      )}

      {collectModal && (
        <div role="dialog" aria-modal="true" aria-label={t.collect} className="fixed inset-0 z-50 grid place-items-center bg-black/50 p-4">
          <Card className="w-full max-w-md space-y-3">
            <h3 className="font-semibold">{t.collect}</h3>
            <form
              className="space-y-3"
              onSubmit={(e) => {
                e.preventDefault();
                void perform(async () => {
                  await collectLabSample(collectModal.sampleId, collectModal.uhid.trim(), collectModal.orderNumber.trim(), collectModal.notes.trim());
                  setCollectModal(null);
                });
              }}
            >
              <FormField id="collect-uhid" label={t.verifyPatientUHID} required>
                <input id="collect-uhid" value={collectModal.uhid} onChange={(e) => setCollectModal((p) => p && ({ ...p, uhid: e.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required />
              </FormField>
              <FormField id="collect-order" label={t.verifyOrderNumber} required>
                <input id="collect-order" value={collectModal.orderNumber} onChange={(e) => setCollectModal((p) => p && ({ ...p, orderNumber: e.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required />
              </FormField>
              <FormField id="collect-notes" label={t.collectionNotes}>
                <input id="collect-notes" value={collectModal.notes} onChange={(e) => setCollectModal((p) => p && ({ ...p, notes: e.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" />
              </FormField>
              <div className="flex justify-end gap-2">
                <Button type="button" variant="secondary" onClick={() => setCollectModal(null)}>{t.close}</Button>
                <Button type="submit">{t.confirmCollect}</Button>
              </div>
            </form>
          </Card>
        </div>
      )}

      {reasonModal && (
        <div role="dialog" aria-modal="true" aria-label={reasonModal.title} className="fixed inset-0 z-50 grid place-items-center bg-black/50 p-4">
          <Card className="w-full max-w-md space-y-3">
            <h3 className="font-semibold">{reasonModal.title}</h3>
            <form
              className="space-y-3"
              onSubmit={(e) => {
                e.preventDefault();
                if (!reasonModal.reason.trim()) return;
                const { kind, targetId, reason } = reasonModal;
                void perform(async () => {
                  if (kind === "reject_sample") await rejectLabSample(targetId, reason.trim());
                  else if (kind === "reject_result") await verifyLabResult(targetId, "rejected", reason.trim());
                  else if (kind === "correct_report") await correctLabReport(targetId, reason.trim());
                  setReasonModal(null);
                });
              }}
            >
              <FormField id="lab-reason-input" label={reasonModal.label} required>
                <input id="lab-reason-input" value={reasonModal.reason} onChange={(e) => setReasonModal((p) => p && ({ ...p, reason: e.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required />
              </FormField>
              <div className="flex justify-end gap-2">
                <Button type="button" variant="secondary" onClick={() => setReasonModal(null)}>{t.close}</Button>
                <Button type="submit" disabled={!reasonModal.reason.trim()}>{t.confirmSubmit}</Button>
              </div>
            </form>
          </Card>
        </div>
      )}

      {pagination && pagination.total_pages > 1 && <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line bg-surface px-4 py-3 text-sm"><span className="text-muted">{pagination.count} {t.records} · {t.page} {pagination.page} {t.of} {pagination.total_pages}</span><div className="flex gap-2"><Button type="button" variant="secondary" disabled={!pagination.previous || loading} onClick={() => setPage((current) => Math.max(1, current - 1))}>{t.previous}</Button><Button type="button" variant="secondary" disabled={!pagination.next || loading} onClick={() => setPage((current) => current + 1)}>{t.next}</Button></div></div>}
    </div>
  );
}
