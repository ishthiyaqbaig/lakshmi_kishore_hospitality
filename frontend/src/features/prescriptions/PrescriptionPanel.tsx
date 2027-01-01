import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Ban,
  CheckCircle2,
  Eye,
  FileDown,
  FileEdit,
  FileText,
  Pill,
  Plus,
  Search,
  Trash2,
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
import { listPatientAllergiesApi } from "@/features/emr/api";
import type { PatientAllergyItem } from "@/features/emr/types";
import type { PreferredLanguage } from "@/features/patients/types";
import { buildWebSocketUrl } from "@/lib/realtime/socket";

import {
  amendPrescriptionApi,
  cancelPrescriptionApi,
  createPrescriptionApi,
  createRxIdempotencyKey,
  downloadPrescriptionPdfApi,
  extractRxApiError,
  finalizePrescriptionApi,
  listMedicinesApi,
  listPrescriptionEncountersApi,
  listPrescriptionsApi,
  updatePrescriptionApi,
} from "./api";
import type {
  MedicineRecord,
  PrescriptionDurationUnit,
  PrescriptionEncounterSummary,
  PrescriptionItemInput,
  PrescriptionRecord,
  PrescriptionStatus,
} from "./types";

interface DraftItemRow {
  localId: string;
  isNonFormulary: boolean;
  medicineId: string | null;
  medicineCode: string;
  medicineLabel: string;
  genericName: string;
  brandName: string;
  strength: string;
  dosageForm: string;
  nonFormularyReason: string;
  applicableRoutes: string[];
  dose: string;
  doseUnit: string;
  route: string;
  frequency: string;
  duration: string;
  durationUnit: PrescriptionDurationUnit;
  quantity: string;
  instructions: string;
  substitutionAllowed: boolean;
}

const LABELS = {
  en: {
    title: "Clinical Prescriptions (OPD)",
    subtitle:
      "Search verified active formulary medicines, author draft orders for your assigned encounter, finalize immutably, and generate official A4 prescriptions.",
    encounterLabel: "Assigned Consultation Encounter",
    noEncountersTitle: "No assigned consultations available",
    noEncountersDesc:
      "Consultations checked in or assigned to your doctor profile appear here for prescribing.",
    patientIdentity: "Verified Patient Identity",
    medicineSearch: "Search active formulary medicines",
    medicinePlaceholder: "Generic name, brand, or code (e.g., Paracetamol, MED-PARA)...",
    routeFilterAll: "All routes",
    addMedicine: "Add to Rx",
    draftLinesTitle: "Prescription Line Items",
    noLinesYet: "Add one or more medicines from the active formulary above to compose this prescription.",
    generalInstructions: "General Clinical & Patient Instructions",
    validUntil: "Valid Until (Optional)",
    saveDraft: "Save Draft",
    updateDraft: "Update Draft",
    finalizeBtn: "Finalize Prescription",
    cancelRxBtn: "Cancel Prescription",
    amendRxBtn: "Amend Prescription",
    previewPdf: "Preview PDF",
    downloadPdf: "Download PDF",
    newDraftBtn: "New Draft Prescription",
    newDraftBadge: "NEW DRAFT",
    newDraftNotice: "Fresh prescription draft composer ready for the selected encounter.",
    discardDraftTitle: "Discard unsaved prescription changes?",
    discardDraftMessage:
      "You have unsaved line items or instructions in the current composer. Starting a new draft will clear unsaved edits.",
    discardDraftConfirm: "Discard and start new draft",
    addNonFormularyBtn: "Add Non-Formulary Medicine",
    nonFormularyTitle: "Non-Formulary Medicine Entry",
    nonFormularyDisclosure:
      "Limited automated checks: non-formulary medications are not matched against the hospital Medicine Master and will not be added to the formulary catalogue.",
    nonFormularyBadge: "Non-Formulary",
    nfGenericLabel: "Medicine / Generic Name *",
    nfBrandLabel: "Brand Name (Optional)",
    nfStrengthLabel: "Strength *",
    nfDosageFormLabel: "Dosage Form *",
    nfCustomDosageFormLabel: "Custom Dosage Form *",
    nfReasonLabel: "Mandatory Non-Formulary Clinical Reason *",
    nfAddConfirmBtn: "Add Non-Formulary to Rx",
    nfSafetyAlertTitle: "Clinician Review Required — Non-Formulary Medication",
    nfSafetyAlertBody:
      "Automated formulary route, strength, and drug-interaction checks are limited for non-formulary lines. Verify patient allergies and dosing carefully before finalizing.",
    nfFinalizeCheckbox:
      "I have verified patient allergies, dosing safety, and clinical justification for all non-formulary items (acknowledging limited automated checks).",
    activeAllergyTitle: "Active Patient Allergy Alerts",
    existingRxTitle: "Prescriptions for Selected Context",
    noRxYet: "No prescriptions recorded yet for this encounter.",
    readOnlyNote:
      "Read-only clinical view — finalized orders cannot be edited; only the assigned doctor may create drafts on open encounters.",
    completedEncounterNote:
      "This consultation encounter is completed. Creating, modifying, or finalizing prescriptions is locked.",
    cancelReasonLabel: "Mandatory Cancellation Reason",
    cancelReasonPlaceholder:
      "Provide clinical reason for cancelling this finalized prescription (min 3 chars)...",
    amendReasonLabel: "Mandatory Amendment Reason",
    amendReasonPlaceholder:
      "Provide clinical reason for amending this finalized prescription (min 3 chars)...",
  },
  te: {
    title: "క్లినికల్ ప్రిస్క్రిప్షన్లు (OPD)",
    subtitle:
      "యాక్టివ్ ఫార్ములరీ మందులను శోధించండి, కేటాయించిన కన్సల్టేషన్ కోసం డ్రాఫ్ట్ రాయండి, ఫైనలైజ్ చేయండి మరియు PDF డౌన్‌లోడ్ చేయండి.",
    encounterLabel: "కేటాయించిన కన్సల్టేషన్ ఎన్‌కౌంటర్",
    noEncountersTitle: "కేటాయించిన కన్సల్టేషన్లు లేవు",
    noEncountersDesc:
      "మీకు కేటాయించబడిన రోగుల కన్సల్టేషన్లు ప్రిస్క్రిప్షన్ కోసం ఇక్కడ కనిపిస్తాయి.",
    patientIdentity: "ధృవీకరించబడిన రోగి వివరాలు",
    medicineSearch: "యాక్టివ్ మందుల శోధన",
    medicinePlaceholder: "మందు పేరు లేదా కోడ్ (ఉదా: Paracetamol, MED-PARA)...",
    routeFilterAll: "అన్ని రూట్లు",
    addMedicine: "Rx లో చేర్చండి",
    draftLinesTitle: "ప్రిస్క్రిప్షన్ మందుల జాబితా",
    noLinesYet: "ప్రిస్క్రిప్షన్ తయారు చేయడానికి పై జాబితా నుండి మందులను ఎంచుకోండి.",
    generalInstructions: "సాధారణ క్లినికల్ సూచనలు",
    validUntil: "చెల్లుబాటు తేదీ (ఐచ్ఛికం)",
    saveDraft: "డ్రాఫ్ట్ సేవ్ చేయండి",
    updateDraft: "డ్రాఫ్ట్ అప్‌డేట్ చేయండి",
    finalizeBtn: "ప్రిస్క్రిప్షన్ ఫైనలైజ్ చేయండి",
    cancelRxBtn: "ప్రిస్క్రిప్షన్ రద్దు చేయండి",
    amendRxBtn: "ప్రిస్క్రిప్షన్ సవరించండి",
    previewPdf: "PDF ప్రివ్యూ",
    downloadPdf: "PDF డౌన్‌లోడ్",
    newDraftBtn: "కొత్త డ్రాఫ్ట్",
    newDraftBadge: "కొత్త డ్రాఫ్ట్",
    newDraftNotice: "ఎంచుకున్న ఎన్‌కౌంటర్ కోసం కొత్త ప్రిస్క్రిప్షన్ డ్రాఫ్ట్ కంపోజర్ సిద్ధంగా ఉంది.",
    discardDraftTitle: "సేవ్ చేయని ప్రిస్క్రిప్షన్ మార్పులను తొలగించాలా?",
    discardDraftMessage:
      "ప్రస్తుత కంపోజర్‌లో సేవ్ చేయని మందులు లేదా సూచనలు ఉన్నాయి. కొత్త డ్రాఫ్ట్ ప్రారంభించడం వలన సేవ్ చేయని మార్పులు తొలగించబడతాయి.",
    discardDraftConfirm: "మార్పులను తొలగించి కొత్త డ్రాఫ్ట్ తెరవండి",
    addNonFormularyBtn: "నాన్-ఫార్ములరీ మందును జోడించండి",
    nonFormularyTitle: "నాన్-ఫార్ములరీ మందు నమోదు",
    nonFormularyDisclosure:
      "పరిమిత ఆటోమేటెడ్ తనిఖీలు: నాన్-ఫార్ములరీ మందులు ఆసుపత్రి మందుల మాస్టర్‌తో సరిపోల్చబడవు మరియు కేటలాగ్‌లో చేర్చబడవు.",
    nonFormularyBadge: "నాన్-ఫార్ములరీ",
    nfGenericLabel: "మందు / జెనరిక్ పేరు *",
    nfBrandLabel: "బ్రాండ్ పేరు (ఐచ్ఛికం)",
    nfStrengthLabel: "మోతాదు బలం (Strength) *",
    nfDosageFormLabel: "మందు రూపం (Dosage Form) *",
    nfCustomDosageFormLabel: "ఇతర మందు రూపం *",
    nfReasonLabel: "నాన్-ఫార్ములరీ క్లినికల్ కారణం (తప్పనిసరి) *",
    nfAddConfirmBtn: "నాన్-ఫార్ములరీ Rx లో చేర్చండి",
    nfSafetyAlertTitle: "వైద్యుడి భద్రతా సమీక్ష అవసరం — నాన్-ఫార్ములరీ మందు",
    nfSafetyAlertBody:
      "నాన్-ఫార్ములరీ మందులకు ఆటోమేటెడ్ తనిఖీలు పరిమితంగా ఉంటాయి. ఫైనలైజ్ చేయడానికి ముందు రోగి అలర్జీలు మరియు మోతాదును తప్పనిసరిగా సరిచూడండి.",
    nfFinalizeCheckbox:
      "అన్ని నాన్-ఫార్ములరీ మందులకు రోగి అలర్జీలు, మోతాదు భద్రత మరియు క్లినికల్ కారణాన్ని నేను సమీక్షించి నిర్ధారిస్తున్నాను.",
    activeAllergyTitle: "క్రియాశీల రోగి అలర్జీ హెచ్చరికలు",
    existingRxTitle: "ఈ ఎన్‌కౌంటర్ ప్రిస్క్రిప్షన్లు",
    noRxYet: "ఈ కన్సల్టేషన్ కోసం ఇంకా ప్రిస్క్రిప్షన్లు లేవు.",
    readOnlyNote:
      "రీడ్-ఓన్లీ క్లినికల్ వీక్షణ — ఫైనలైజ్ చేసిన ఆర్డర్‌లను మార్చలేరు.",
    completedEncounterNote:
      "ఈ కన్సల్టేషన్ పూర్తయింది. కొత్త ప్రిస్క్రిప్షన్లు లేదా మార్పులు అనుమతించబడవు.",
    cancelReasonLabel: "రద్దు కారణం (తప్పనిసరి)",
    cancelReasonPlaceholder: "ప్రిస్క్రిప్షన్ రద్దు చేయడానికి క్లినికల్ కారణాన్ని నమోదు చేయండి...",
    amendReasonLabel: "సవరణ కారణం (తప్పనిసరి)",
    amendReasonPlaceholder: "ఫైనలైజ్ చేసిన ప్రిస్క్రిప్షన్ సవరించడానికి కారణం నమోదు చేయండి...",
  },
} as const;

const ROUTE_CHOICES = ["oral", "iv", "im", "sc", "topical", "inhalation", "sublingual", "ophthalmic", "otic"];
const DOSAGE_FORM_CHOICES = [
  "tablet",
  "capsule",
  "syrup",
  "suspension",
  "injection",
  "inhaler",
  "drops",
  "ointment",
  "powder",
  "solution",
];
const DURATION_UNITS: PrescriptionDurationUnit[] = ["hours", "days", "weeks", "months", "doses"];

function todayLocalIsoDate(): string {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

function statusTone(status: PrescriptionStatus): "ok" | "warn" | "error" | "neutral" {
  if (status === "finalized") return "ok";
  if (status === "cancelled") return "error";
  return "warn";
}

function defaultDoseUnit(dosageForm: string): string {
  switch (dosageForm) {
    case "inhaler":
      return "puff";
    case "syrup":
    case "suspension":
    case "solution":
      return "ml";
    case "drops":
      return "drops";
    case "powder":
      return "sachet";
    case "capsule":
      return "capsule";
    case "injection":
      return "ml";
    default:
      return "tablet";
  }
}

function rxItemsToDraftRows(
  rx: PrescriptionRecord,
  medCatalog: MedicineRecord[],
): DraftItemRow[] {
  const medById = new Map(medCatalog.map((m) => [m.id, m]));
  return rx.items.map((item) => {
    const isNonFormulary = Boolean(item.is_non_formulary) || item.medicine_id === null;
    const matched = item.medicine_id ? medById.get(item.medicine_id) : undefined;
    const routes = isNonFormulary
      ? Array.from(new Set([...ROUTE_CHOICES, item.route]))
      : matched?.applicable_routes?.length
        ? matched.applicable_routes
        : [item.route];
    return {
      localId: item.id,
      isNonFormulary,
      medicineId: isNonFormulary ? null : item.medicine_id,
      medicineCode: isNonFormulary ? "NON-FORMULARY" : item.medicine_code_snapshot,
      medicineLabel: item.medicine_name_snapshot,
      genericName: item.generic_name_snapshot || item.medicine_name_snapshot,
      brandName: item.brand_name_snapshot || "",
      strength: item.strength_snapshot,
      dosageForm: item.dosage_form_snapshot,
      nonFormularyReason: item.non_formulary_reason || "",
      applicableRoutes: routes,
      dose: String(item.dose),
      doseUnit: item.dose_unit,
      route: item.route,
      frequency: item.frequency,
      duration: String(item.duration),
      durationUnit: item.duration_unit,
      quantity: item.quantity ?? "",
      instructions: item.instructions,
      substitutionAllowed: item.substitution_allowed,
    };
  });
}

function serializeDraftRowsForDirtyCheck(rows: DraftItemRow[]): string {
  return JSON.stringify(
    rows.map((r) => ({
      isNonFormulary: r.isNonFormulary,
      medicineId: r.medicineId,
      genericName: r.genericName.trim(),
      brandName: r.brandName.trim(),
      strength: r.strength.trim(),
      dosageForm: r.dosageForm.trim().toLowerCase(),
      nonFormularyReason: r.nonFormularyReason.trim(),
      dose: r.dose.trim(),
      doseUnit: r.doseUnit.trim(),
      route: r.route.trim(),
      frequency: r.frequency.trim(),
      duration: r.duration.trim(),
      durationUnit: r.durationUnit,
      quantity: r.quantity.trim(),
      instructions: r.instructions.trim(),
      substitutionAllowed: r.substitutionAllowed,
    })),
  );
}

function formatDateTime(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("en-IN", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "Asia/Kolkata",
  });
}

export interface PrescriptionPanelProps {
  encounterId?: string;
  encounterSummary?: PrescriptionEncounterSummary | null;
  readOnly?: boolean;
  roleCode?: string;
  language?: PreferredLanguage;
  onPrescriptionChanged?: (rx: PrescriptionRecord) => void;
}

export function PrescriptionPanel({
  encounterId: propEncounterId,
  encounterSummary: propEncounterSummary = null,
  readOnly = false,
  roleCode = "R-03",
  language = "en",
  onPrescriptionChanged,
}: PrescriptionPanelProps) {
  const t = LABELS[language];
  const isDoctorWriter = !readOnly && roleCode === "R-03";

  const [encounters, setEncounters] = useState<PrescriptionEncounterSummary[]>([]);
  const [selectedEncounterId, setSelectedEncounterId] = useState<string>(
    propEncounterId ?? "",
  );
  const [loadingContext, setLoadingContext] = useState<boolean>(true);
  const [contextError, setContextError] = useState<string | null>(null);

  const [medicines, setMedicines] = useState<MedicineRecord[]>([]);
  const [medSearch, setMedSearch] = useState<string>("");
  const [medRouteFilter, setMedRouteFilter] = useState<string>("");
  const [loadingMeds, setLoadingMeds] = useState<boolean>(false);

  const [prescriptions, setPrescriptions] = useState<PrescriptionRecord[]>([]);
  const [selectedRxId, setSelectedRxId] = useState<string | null>(null);
  const [rxSearchInput, setRxSearchInput] = useState<string>("");
  const [committedRxSearch, setCommittedRxSearch] = useState<string>("");
  const [rxStatusFilter, setRxStatusFilter] = useState<string>("");
  const [rxPage, setRxPage] = useState<number>(1);
  const [rxTotalCount, setRxTotalCount] = useState<number>(0);
  const [rxTotalPages, setRxTotalPages] = useState<number>(1);
  const [rxHasNext, setRxHasNext] = useState<boolean>(false);
  const [rxHasPrevious, setRxHasPrevious] = useState<boolean>(false);
  const [loadingRxList, setLoadingRxList] = useState<boolean>(false);

  // Compose / draft editor state
  const [draftItems, setDraftItems] = useState<DraftItemRow[]>([]);
  const [clinicalInstructions, setClinicalInstructions] = useState<string>("");
  const [validUntil, setValidUntil] = useState<string>("");

  // Non-formulary inline entry state
  const [nfFormOpen, setNfFormOpen] = useState<boolean>(false);
  const [nfGenericName, setNfGenericName] = useState<string>("");
  const [nfBrandName, setNfBrandName] = useState<string>("");
  const [nfStrength, setNfStrength] = useState<string>("");
  const [nfDosageFormChoice, setNfDosageFormChoice] = useState<string>("tablet");
  const [nfCustomDosageForm, setNfCustomDosageForm] = useState<string>("");
  const [nfDose, setNfDose] = useState<string>("1");
  const [nfDoseUnit, setNfDoseUnit] = useState<string>("tablet");
  const [nfRoute, setNfRoute] = useState<string>("oral");
  const [nfFrequency, setNfFrequency] = useState<string>("TID");
  const [nfDuration, setNfDuration] = useState<string>("5");
  const [nfDurationUnit, setNfDurationUnit] =
    useState<PrescriptionDurationUnit>("days");
  const [nfQuantity, setNfQuantity] = useState<string>("");
  const [nfInstructions, setNfInstructions] = useState<string>("");
  const [nfReason, setNfReason] = useState<string>("");
  const [nfSubstitutionAllowed, setNfSubstitutionAllowed] =
    useState<boolean>(false);

  const [activeAllergies, setActiveAllergies] = useState<PatientAllergyItem[]>([]);

  const [submitting, setSubmitting] = useState<boolean>(false);
  const [downloadingPdfId, setDownloadingPdfId] = useState<string | null>(null);
  const [previewingPdfId, setPreviewingPdfId] = useState<string | null>(null);
  const [previewPdf, setPreviewPdf] = useState<{ rx: PrescriptionRecord; url: string } | null>(null);
  const previewBlobUrlRef = useRef<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);

  const [finalizeConfirmOpen, setFinalizeConfirmOpen] = useState<boolean>(false);
  const [finalizeSafetyConfirmed, setFinalizeSafetyConfirmed] =
    useState<boolean>(false);
  const [discardConfirmOpen, setDiscardConfirmOpen] = useState<boolean>(false);
  const [cancelModalRx, setCancelModalRx] = useState<PrescriptionRecord | null>(null);
  const [cancelReason, setCancelReason] = useState<string>("");
  const [amendModalRx, setAmendModalRx] = useState<PrescriptionRecord | null>(null);
  const [amendReason, setAmendReason] = useState<string>("");

  const composerSectionRef = useRef<HTMLDivElement | null>(null);
  const medSearchInputRef = useRef<HTMLInputElement | null>(null);
  const saveIdempRef = useRef<{ sig: string; key: string }>({
    sig: "",
    key: createRxIdempotencyKey("rx-save"),
  });
  const finalizeIdempRef = useRef<{ sig: string; key: string }>({
    sig: "",
    key: createRxIdempotencyKey("rx-finalize"),
  });
  const cancelIdempRef = useRef<{ sig: string; key: string }>({
    sig: "",
    key: createRxIdempotencyKey("rx-cancel"),
  });
  const amendIdempRef = useRef<{ sig: string; key: string }>({
    sig: "",
    key: createRxIdempotencyKey("rx-amend"),
  });

  useEffect(() => {
    return () => {
      if (
        previewBlobUrlRef.current &&
        typeof URL !== "undefined" &&
        typeof URL.revokeObjectURL === "function"
      ) {
        URL.revokeObjectURL(previewBlobUrlRef.current);
        previewBlobUrlRef.current = null;
      }
    };
  }, []);

  const effectiveEncounterId = propEncounterId ?? selectedEncounterId;

  const activeEncounter = useMemo(() => {
    if (propEncounterSummary) return propEncounterSummary;
    return encounters.find((e) => e.encounter_id === effectiveEncounterId) ?? null;
  }, [propEncounterSummary, encounters, effectiveEncounterId]);

  const selectedRx = useMemo(
    () => prescriptions.find((rx) => rx.id === selectedRxId) ?? null,
    [prescriptions, selectedRxId],
  );

  const encounterCompleted = activeEncounter?.encounter_status === "completed";
  const canEditDraft =
    isDoctorWriter &&
    !encounterCompleted &&
    (selectedRx === null || selectedRx.status === "draft");
  const hasNonFormularyInDraft = draftItems.some((row) => row.isNonFormulary);

  const resetNfForm = useCallback(() => {
    setNfFormOpen(false);
    setNfGenericName("");
    setNfBrandName("");
    setNfStrength("");
    setNfDosageFormChoice("tablet");
    setNfCustomDosageForm("");
    setNfDose("1");
    setNfDoseUnit("tablet");
    setNfRoute("oral");
    setNfFrequency("TID");
    setNfDuration("5");
    setNfDurationUnit("days");
    setNfQuantity("");
    setNfInstructions("");
    setNfReason("");
    setNfSubstitutionAllowed(false);
  }, []);

  const hydrateComposerFromRx = useCallback(
    (rx: PrescriptionRecord | null, medList: MedicineRecord[]) => {
      resetNfForm();
      if (!rx) {
        setDraftItems([]);
        setClinicalInstructions("");
        setValidUntil("");
        return;
      }
      setDraftItems(rxItemsToDraftRows(rx, medList));
      setClinicalInstructions(rx.clinical_instructions || "");
      setValidUntil(rx.valid_until || "");
    },
    [resetNfForm],
  );

  const isComposerDirty = useMemo(() => {
    if (!canEditDraft) return false;
    const nfHasUnsavedInput =
      nfFormOpen &&
      Boolean(
        nfGenericName.trim() ||
          nfBrandName.trim() ||
          nfStrength.trim() ||
          nfReason.trim() ||
          nfCustomDosageForm.trim(),
      );
    if (selectedRx === null) {
      return (
        draftItems.length > 0 ||
        clinicalInstructions.trim() !== "" ||
        validUntil.trim() !== "" ||
        nfHasUnsavedInput
      );
    }
    const baselineRows = serializeDraftRowsForDirtyCheck(
      rxItemsToDraftRows(selectedRx, medicines),
    );
    const currentRows = serializeDraftRowsForDirtyCheck(draftItems);
    return (
      baselineRows !== currentRows ||
      (selectedRx.clinical_instructions || "").trim() !== clinicalInstructions.trim() ||
      (selectedRx.valid_until || "").trim() !== validUntil.trim() ||
      nfHasUnsavedInput
    );
  }, [
    canEditDraft,
    clinicalInstructions,
    draftItems,
    medicines,
    nfBrandName,
    nfCustomDosageForm,
    nfFormOpen,
    nfGenericName,
    nfReason,
    nfStrength,
    selectedRx,
    validUntil,
  ]);

  const loadPrescriptions = useCallback(
    async (
      encId: string,
      medList: MedicineRecord[],
      keepSelection = true,
      searchTerm = committedRxSearch,
      statusFilter = rxStatusFilter,
      pageNum = rxPage,
    ) => {
      const filters: {
        encounter_id?: string;
        search?: string;
        status?: string;
        page?: number;
        page_size: string;
      } = {
        page_size: "50",
      };
      if (encId) {
        filters.encounter_id = encId;
      }
      if (searchTerm.trim()) {
        filters.search = searchTerm.trim();
      }
      if (statusFilter) {
        filters.status = statusFilter;
      }
      if (pageNum > 1) {
        filters.page = pageNum;
      }
      const res = await listPrescriptionsApi(filters);
      const { items } = res;
      setPrescriptions(items);
      setRxTotalCount(res.totalCount);
      setRxPage(res.page ?? pageNum);
      setRxTotalPages(res.totalPages ?? 1);
      setRxHasNext(Boolean(res.hasNext));
      setRxHasPrevious(Boolean(res.hasPrevious));
      if (items.length === 0) {
        setSelectedRxId(null);
        hydrateComposerFromRx(null, medList);
        return;
      }
      const existing = keepSelection
        ? items.find((r) => r.id === selectedRxId)
        : undefined;
      const target = existing ?? items[0];
      setSelectedRxId(target.id);
      hydrateComposerFromRx(target, medList);
    },
    [committedRxSearch, hydrateComposerFromRx, rxPage, rxStatusFilter, selectedRxId],
  );

  const handleFilterPrescriptions = async (
    nextSearch: string,
    nextStatus: string,
    nextPage = 1,
  ) => {
    const trimmed = nextSearch.trim();
    setCommittedRxSearch(trimmed);
    setRxStatusFilter(nextStatus);
    setRxPage(nextPage);
    setLoadingRxList(true);
    setActionError(null);
    try {
      await loadPrescriptions(
        isDoctorWriter ? effectiveEncounterId : "",
        medicines,
        false,
        trimmed,
        nextStatus,
        nextPage,
      );
    } catch (err) {
      setActionError(extractRxApiError(err));
    } finally {
      setLoadingRxList(false);
    }
  };

  const loadInitialContext = useCallback(async () => {
    setLoadingContext(true);
    setContextError(null);
    try {
      const medsResult = await listMedicinesApi({ page_size: "50" });
      setMedicines(medsResult.items);

      let chosenEncounterId = propEncounterId ?? "";
      if (!propEncounterId && isDoctorWriter) {
        const encList = await listPrescriptionEncountersApi();
        setEncounters(encList);
        if (encList.length > 0) {
          const openFirst =
            encList.find((e) => e.encounter_status !== "completed") ?? encList[0];
          chosenEncounterId = openFirst.encounter_id;
          setSelectedEncounterId(chosenEncounterId);
        } else {
          setSelectedEncounterId("");
        }
      }

      if (chosenEncounterId || !isDoctorWriter) {
        await loadPrescriptions(chosenEncounterId, medsResult.items, false);
      } else {
        setPrescriptions([]);
        setSelectedRxId(null);
        hydrateComposerFromRx(null, medsResult.items);
      }
    } catch (err) {
      setContextError(extractRxApiError(err));
    } finally {
      setLoadingContext(false);
    }
  }, [hydrateComposerFromRx, isDoctorWriter, loadPrescriptions, propEncounterId]);

  useEffect(() => {
    void loadInitialContext();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [propEncounterId]);

  useEffect(() => {
    let active = true;
    const patientId = activeEncounter?.patient_id;
    if (!isDoctorWriter || !patientId) {
      setActiveAllergies([]);
      return;
    }
    listPatientAllergiesApi(patientId)
      .then((res) => {
        if (!active) return;
        setActiveAllergies(
          (res.items || []).filter((item) => item.status === "active"),
        );
      })
      .catch(() => {
        if (active) setActiveAllergies([]);
      });
    return () => {
      active = false;
    };
  }, [activeEncounter?.patient_id, isDoctorWriter]);

  const handleSearchMedicines = useCallback(
    async (searchText: string, routeVal: string) => {
      setLoadingMeds(true);
      try {
        const { items } = await listMedicinesApi({
          search: searchText || undefined,
          route: routeVal || undefined,
          page_size: "50",
        });
        setMedicines(items);
      } catch (err) {
        setActionError(extractRxApiError(err));
      } finally {
        setLoadingMeds(false);
      }
    },
    [],
  );

  useEffect(() => {
    if (!effectiveEncounterId && isDoctorWriter) return;
    if (typeof window === "undefined" || typeof WebSocket === "undefined") {
      return;
    }
    const wsPath =
      roleCode === "R-06" ? "/workspace/pharmacy/" : "/workspace/doctor/";
    let ws: WebSocket | null = null;
    try {
      ws = new WebSocket(buildWebSocketUrl(wsPath));
      ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(String(event.data || "{}"));
          if (
            typeof msg.event_type === "string" &&
            msg.event_type.startsWith("prescription.")
          ) {
            void loadPrescriptions(effectiveEncounterId, medicines, true);
          }
        } catch {
          // Ignore malformed frame
        }
      };
    } catch {
      // Non-fatal in test/disconnected environments
    }
    return () => {
      try {
        ws?.close();
      } catch {
        // Ignore close error
      }
    };
  }, [effectiveEncounterId, isDoctorWriter, loadPrescriptions, medicines, roleCode]);

  const handleSelectEncounter = async (nextEncId: string) => {
    setSelectedEncounterId(nextEncId);
    setActionError(null);
    setActionNotice(null);
    if (!nextEncId) {
      setPrescriptions([]);
      setSelectedRxId(null);
      hydrateComposerFromRx(null, medicines);
      return;
    }
    try {
      await loadPrescriptions(nextEncId, medicines, false);
    } catch (err) {
      setActionError(extractRxApiError(err));
    }
  };

  const applyNewDraftReset = useCallback(() => {
    setSelectedRxId(null);
    hydrateComposerFromRx(null, medicines);
    saveIdempRef.current.sig = "";
    setFinalizeConfirmOpen(false);
    setFinalizeSafetyConfirmed(false);
    setActionError(null);
    setActionNotice(t.newDraftNotice);
    setTimeout(() => {
      medSearchInputRef.current?.focus();
      if (typeof composerSectionRef.current?.scrollIntoView === "function") {
        composerSectionRef.current.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    }, 0);
  }, [hydrateComposerFromRx, medicines, t.newDraftNotice]);

  const handleNewDraftClick = () => {
    if (isComposerDirty) {
      setDiscardConfirmOpen(true);
      return;
    }
    applyNewDraftReset();
  };

  const handleAddMedicine = (med: MedicineRecord) => {
    setActionError(null);
    setActionNotice(null);
    const defaultRoute =
      med.default_route || med.applicable_routes[0] || "oral";
    const row: DraftItemRow = {
      localId: `tmp-${med.id}-${Date.now()}-${Math.random().toString(16).slice(2, 6)}`,
      isNonFormulary: false,
      medicineId: med.id,
      medicineCode: med.medicine_code,
      medicineLabel: med.brand_name
        ? `${med.generic_name} (${med.brand_name})`
        : med.generic_name,
      genericName: med.generic_name,
      brandName: med.brand_name,
      strength: med.strength,
      dosageForm: med.dosage_form,
      nonFormularyReason: "",
      applicableRoutes: med.applicable_routes.length
        ? med.applicable_routes
        : ROUTE_CHOICES,
      dose: "1",
      doseUnit: defaultDoseUnit(med.dosage_form),
      route: defaultRoute,
      frequency: "TID",
      duration: "5",
      durationUnit: "days",
      quantity: "",
      instructions: "",
      substitutionAllowed: false,
    };
    setDraftItems((prev) => [...prev, row]);
  };

  const handleAddNonFormularyItem = () => {
    setActionError(null);
    setActionNotice(null);
    const genericName = nfGenericName.trim();
    const brandName = nfBrandName.trim();
    const strength = nfStrength.trim();
    const dosageForm = (
      nfDosageFormChoice === "other" ? nfCustomDosageForm : nfDosageFormChoice
    )
      .trim()
      .toLowerCase();
    const reason = nfReason.trim();
    if (!genericName) {
      setActionError("Medicine / generic name is required for non-formulary entry.");
      return;
    }
    if (!strength) {
      setActionError("Strength is required for non-formulary entry.");
      return;
    }
    if (!dosageForm) {
      setActionError("Dosage form is required for non-formulary entry.");
      return;
    }
    if (reason.length < 3) {
      setActionError(
        "Mandatory non-formulary clinical reason must be at least 3 characters.",
      );
      return;
    }
    const doseNum = Number(nfDose);
    if (!Number.isFinite(doseNum) || doseNum <= 0) {
      setActionError(`Dose must be greater than zero for ${genericName}.`);
      return;
    }
    const durInt = Number.parseInt(nfDuration, 10);
    if (
      !Number.isFinite(durInt) ||
      durInt < 1 ||
      durInt > 365 ||
      String(durInt) !== nfDuration.trim()
    ) {
      setActionError(
        `Duration must be a whole number (1–365) for ${genericName}.`,
      );
      return;
    }
    if (!nfDoseUnit.trim() || !nfRoute.trim() || !nfFrequency.trim()) {
      setActionError(
        `Dose unit, route, and frequency are required for ${genericName}.`,
      );
      return;
    }
    if (nfQuantity.trim()) {
      const qNum = Number(nfQuantity.trim());
      if (!Number.isFinite(qNum) || qNum <= 0) {
        setActionError(`Quantity must be positive for ${genericName}.`);
        return;
      }
    }

    const row: DraftItemRow = {
      localId: `tmp-nf-${Date.now()}-${Math.random().toString(16).slice(2, 6)}`,
      isNonFormulary: true,
      medicineId: null,
      medicineCode: "NON-FORMULARY",
      medicineLabel: brandName ? `${genericName} (${brandName})` : genericName,
      genericName,
      brandName,
      strength,
      dosageForm,
      nonFormularyReason: reason,
      applicableRoutes: ROUTE_CHOICES,
      dose: nfDose.trim(),
      doseUnit: nfDoseUnit.trim(),
      route: nfRoute.trim(),
      frequency: nfFrequency.trim(),
      duration: String(durInt),
      durationUnit: nfDurationUnit,
      quantity: nfQuantity.trim(),
      instructions: nfInstructions.trim(),
      substitutionAllowed: nfSubstitutionAllowed,
    };
    setDraftItems((prev) => [...prev, row]);
    resetNfForm();
  };

  const updateDraftItem = (
    localId: string,
    patch: Partial<DraftItemRow>,
  ) => {
    setDraftItems((prev) =>
      prev.map((row) => (row.localId === localId ? { ...row, ...patch } : row)),
    );
  };

  const removeDraftItem = (localId: string) => {
    setDraftItems((prev) => prev.filter((row) => row.localId !== localId));
  };

  const buildValidatedItemsPayload = (
    requireNonEmpty: boolean,
  ): PrescriptionItemInput[] | null => {
    if (requireNonEmpty && draftItems.length === 0) {
      setActionError("Add at least one medicine line item before finalizing.");
      return null;
    }
    const items: PrescriptionItemInput[] = [];
    for (const row of draftItems) {
      const doseNum = Number(row.dose);
      if (!Number.isFinite(doseNum) || doseNum <= 0) {
        setActionError(`Dose must be greater than zero for ${row.medicineLabel}.`);
        return null;
      }
      const durInt = Number.parseInt(row.duration, 10);
      if (!Number.isFinite(durInt) || durInt < 1 || durInt > 365 || String(durInt) !== row.duration.trim()) {
        setActionError(
          `Duration must be a whole number (1–365) for ${row.medicineLabel}.`,
        );
        return null;
      }
      if (!row.doseUnit.trim() || !row.route.trim() || !row.frequency.trim()) {
        setActionError(
          `Dose unit, route, and frequency are required for ${row.medicineLabel}.`,
        );
        return null;
      }
      if (row.isNonFormulary) {
        if (
          !row.genericName.trim() ||
          !row.strength.trim() ||
          !row.dosageForm.trim() ||
          row.nonFormularyReason.trim().length < 3
        ) {
          setActionError(
            `Non-formulary generic name, strength, dosage form, and reason (min 3 chars) are required for ${row.medicineLabel}.`,
          );
          return null;
        }
      }
      let qtyVal: string | null = null;
      if (row.quantity.trim()) {
        const qNum = Number(row.quantity.trim());
        if (!Number.isFinite(qNum) || qNum <= 0) {
          setActionError(`Quantity must be positive for ${row.medicineLabel}.`);
          return null;
        }
        qtyVal = row.quantity.trim();
      }
      if (row.isNonFormulary) {
        items.push({
          is_non_formulary: true,
          generic_name: row.genericName.trim(),
          brand_name: row.brandName.trim(),
          strength: row.strength.trim(),
          dosage_form: row.dosageForm.trim().toLowerCase(),
          non_formulary_reason: row.nonFormularyReason.trim(),
          dose: row.dose.trim(),
          dose_unit: row.doseUnit.trim(),
          route: row.route.trim(),
          frequency: row.frequency.trim(),
          duration: durInt,
          duration_unit: row.durationUnit,
          quantity: qtyVal,
          instructions: row.instructions.trim(),
          substitution_allowed: row.substitutionAllowed,
        });
      } else {
        items.push({
          is_non_formulary: false,
          medicine_id: row.medicineId,
          dose: row.dose.trim(),
          dose_unit: row.doseUnit.trim(),
          route: row.route.trim(),
          frequency: row.frequency.trim(),
          duration: durInt,
          duration_unit: row.durationUnit,
          quantity: qtyVal,
          instructions: row.instructions.trim(),
          substitution_allowed: row.substitutionAllowed,
        });
      }
    }
    return items;
  };

  const getStableKeyForRef = (
    ref: { current: { sig: string; key: string } },
    prefix: string,
    payloadObj: unknown,
  ): string => {
    const sig = `${prefix}:${JSON.stringify(payloadObj)}`;
    if (ref.current.sig !== sig) {
      ref.current = {
        sig,
        key: createRxIdempotencyKey(prefix),
      };
    }
    return ref.current.key;
  };

  const getStableIdempKey = (prefix: string, payloadObj: unknown): string =>
    getStableKeyForRef(saveIdempRef, prefix, payloadObj);

  const upsertLocalPrescription = (record: PrescriptionRecord) => {
    setPrescriptions((prev) => {
      const exists = prev.some((r) => r.id === record.id);
      return exists
        ? prev.map((r) => (r.id === record.id ? record : r))
        : [record, ...prev];
    });
  };

  const handleSaveOrUpdateDraft = async () => {
    if (!effectiveEncounterId) {
      setActionError("Select an assigned encounter first.");
      return;
    }
    setActionError(null);
    setActionNotice(null);
    const items = buildValidatedItemsPayload(false);
    if (items === null) return;

    setSubmitting(true);
    try {
      let saved: PrescriptionRecord;
      if (selectedRx && selectedRx.status === "draft") {
        const payload = {
          clinical_instructions: clinicalInstructions.trim(),
          valid_until: validUntil.trim() || null,
          items,
          expected_version: selectedRx.version,
        };
        const key = getStableIdempKey("rx-upd", { rxId: selectedRx.id, ...payload });
        saved = await updatePrescriptionApi(selectedRx.id, payload, key);
        setActionNotice(`Draft ${saved.prescription_number} updated.`);
      } else {
        const payload = {
          encounter_id: effectiveEncounterId,
          clinical_instructions: clinicalInstructions.trim(),
          valid_until: validUntil.trim() || null,
          items,
        };
        const key = getStableIdempKey("rx-new", payload);
        saved = await createPrescriptionApi(payload, key);
        setActionNotice(`Draft ${saved.prescription_number} saved.`);
      }
      saveIdempRef.current.sig = "";
      onPrescriptionChanged?.(saved);
      upsertLocalPrescription(saved);
      setSelectedRxId(saved.id);
      hydrateComposerFromRx(saved, medicines);
    } catch (err) {
      setActionError(extractRxApiError(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleFinalizeConfirm = async () => {
    setFinalizeConfirmOpen(false);
    if (!effectiveEncounterId) return;
    setActionError(null);
    setActionNotice(null);

    const items = buildValidatedItemsPayload(true);
    if (items === null) return;
    if (!clinicalInstructions.trim()) {
      setActionError(
        "General clinical instructions are required before finalizing this prescription.",
      );
      return;
    }

    if (hasNonFormularyInDraft && !finalizeSafetyConfirmed) {
      setActionError(
        "Confirm non-formulary safety and allergy review before finalizing.",
      );
      return;
    }
    setSubmitting(true);
    let savedDraft: PrescriptionRecord | null =
      selectedRx && selectedRx.status === "draft" ? selectedRx : null;
    try {
      let targetRx: PrescriptionRecord;
      if (savedDraft) {
        if (isComposerDirty) {
          const updPayload = {
            clinical_instructions: clinicalInstructions.trim(),
            valid_until: validUntil.trim() || null,
            items,
            expected_version: savedDraft.version,
          };
          const updKey = getStableIdempKey("rx-prefin-upd", {
            rxId: savedDraft.id,
            ...updPayload,
          });
          targetRx = await updatePrescriptionApi(savedDraft.id, updPayload, updKey);
          saveIdempRef.current.sig = "";
          savedDraft = targetRx;
          upsertLocalPrescription(targetRx);
          setSelectedRxId(targetRx.id);
          hydrateComposerFromRx(targetRx, medicines);
        } else {
          targetRx = savedDraft;
        }
      } else {
        const createPayload = {
          encounter_id: effectiveEncounterId,
          clinical_instructions: clinicalInstructions.trim(),
          valid_until: validUntil.trim() || null,
          items,
        };
        const createKey = getStableIdempKey("rx-prefin-new", createPayload);
        targetRx = await createPrescriptionApi(createPayload, createKey);
        saveIdempRef.current.sig = "";
        savedDraft = targetRx;
        // Persist newly created draft into state immediately so finalization retries never create a duplicate draft
        upsertLocalPrescription(targetRx);
        setSelectedRxId(targetRx.id);
        hydrateComposerFromRx(targetRx, medicines);
        onPrescriptionChanged?.(targetRx);
      }

      const finPayload = {
        rxId: targetRx.id,
        expectedVersion: targetRx.version,
        nonFormularyReviewed: hasNonFormularyInDraft,
      };
      const finKey = getStableKeyForRef(finalizeIdempRef, "rx-finalize", finPayload);
      const finalized = await finalizePrescriptionApi(
        targetRx.id,
        targetRx.version,
        finKey,
        hasNonFormularyInDraft ? { nonFormularyReviewed: true } : undefined,
      );
      finalizeIdempRef.current.sig = "";
      setFinalizeSafetyConfirmed(false);
      onPrescriptionChanged?.(finalized);
      upsertLocalPrescription(finalized);
      setSelectedRxId(finalized.id);
      hydrateComposerFromRx(finalized, medicines);
      setActionNotice(
        `Prescription ${finalized.prescription_number} finalized and locked.`,
      );
    } catch (err) {
      const baseErr = extractRxApiError(err);
      if (savedDraft) {
        setActionError(
          `Draft ${savedDraft.prescription_number} is saved, but finalization did not complete (${baseErr}). Retry Finalize Prescription without re-creating the draft.`,
        );
      } else {
        setActionError(baseErr);
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleConfirmCancelRx = async () => {
    if (!cancelModalRx) return;
    const reason = cancelReason.trim();
    if (reason.length < 3) {
      setActionError("Cancellation reason must be at least 3 characters.");
      return;
    }
    setSubmitting(true);
    setActionError(null);
    setActionNotice(null);
    try {
      const payload = {
        cancellation_reason: reason,
        expected_version: cancelModalRx.version,
      };
      const cancelKey = getStableKeyForRef(cancelIdempRef, "rx-cancel", {
        rxId: cancelModalRx.id,
        ...payload,
      });
      const cancelled = await cancelPrescriptionApi(cancelModalRx.id, payload, cancelKey);
      cancelIdempRef.current.sig = "";
      onPrescriptionChanged?.(cancelled);
      upsertLocalPrescription(cancelled);
      setSelectedRxId(cancelled.id);
      hydrateComposerFromRx(cancelled, medicines);
      setCancelModalRx(null);
      setCancelReason("");
      setActionNotice(
        `Prescription ${cancelled.prescription_number} cancelled with audit trail.`,
      );
    } catch (err) {
      setActionError(extractRxApiError(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleConfirmAmendRx = async () => {
    if (!amendModalRx) return;
    const reason = amendReason.trim();
    if (reason.length < 3) {
      setActionError("Amendment reason must be at least 3 characters.");
      return;
    }
    setSubmitting(true);
    setActionError(null);
    setActionNotice(null);
    try {
      const payload = {
        amendment_reason: reason,
        expected_version: amendModalRx.version,
      };
      const amendKey = getStableKeyForRef(amendIdempRef, "rx-amend", {
        rxId: amendModalRx.id,
        ...payload,
      });
      const replacementDraft = await amendPrescriptionApi(
        amendModalRx.id,
        payload,
        amendKey,
      );
      amendIdempRef.current.sig = "";
      await loadPrescriptions(effectiveEncounterId, medicines, false);
      setSelectedRxId(replacementDraft.id);
      hydrateComposerFromRx(replacementDraft, medicines);
      onPrescriptionChanged?.(replacementDraft);
      setAmendModalRx(null);
      setAmendReason("");
      setActionNotice(
        `Amendment draft ${replacementDraft.prescription_number} created from ${replacementDraft.amended_from_number ?? amendModalRx.prescription_number}. Review and finalize when ready.`,
      );
    } catch (err) {
      setActionError(extractRxApiError(err));
    } finally {
      setSubmitting(false);
    }
  };

  const closePdfPreview = () => {
    if (
      previewBlobUrlRef.current &&
      typeof URL !== "undefined" &&
      typeof URL.revokeObjectURL === "function"
    ) {
      URL.revokeObjectURL(previewBlobUrlRef.current);
      previewBlobUrlRef.current = null;
    }
    setPreviewPdf(null);
  };

  const handlePreviewPdf = async (rx: PrescriptionRecord) => {
    setPreviewingPdfId(rx.id);
    setActionError(null);
    try {
      const blob = await downloadPrescriptionPdfApi(rx.id, false);
      if (
        previewBlobUrlRef.current &&
        typeof URL !== "undefined" &&
        typeof URL.revokeObjectURL === "function"
      ) {
        URL.revokeObjectURL(previewBlobUrlRef.current);
        previewBlobUrlRef.current = null;
      }
      const objectUrl =
        typeof URL !== "undefined" && typeof URL.createObjectURL === "function"
          ? URL.createObjectURL(blob)
          : "";
      previewBlobUrlRef.current = objectUrl || null;
      setPreviewPdf({ rx, url: objectUrl });
    } catch (err) {
      setActionError(extractRxApiError(err));
    } finally {
      setPreviewingPdfId(null);
    }
  };

  const handleDownloadPdf = async (rx: PrescriptionRecord) => {
    setDownloadingPdfId(rx.id);
    setActionError(null);
    try {
      const blob = await (language === "en" ? downloadPrescriptionPdfApi(rx.id, true) : downloadPrescriptionPdfApi(rx.id, true, language));
      if (
        typeof URL !== "undefined" &&
        typeof URL.createObjectURL === "function"
      ) {
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `${rx.prescription_number}.pdf`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        if (typeof URL.revokeObjectURL === "function") {
          window.setTimeout(() => URL.revokeObjectURL(url), 1000);
        }
      }
      setActionNotice(`Downloaded ${rx.prescription_number}.pdf.`);
    } catch (err) {
      setActionError(extractRxApiError(err));
    } finally {
      setDownloadingPdfId(null);
    }
  };

  if (loadingContext) {
    return <LoadingState message="Loading prescription formulary and context..." />;
  }

  if (contextError) {
    return <ErrorState message={contextError} onRetry={loadInitialContext} />;
  }

  return (
    <div className="space-y-5">
      <Card className="space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold text-ink flex items-center gap-2">
              <Pill className="h-5 w-5 text-primary" aria-hidden="true" />
              <span>{t.title}</span>
            </h2>
            <p className="mt-1 text-sm text-muted">{t.subtitle}</p>
          </div>
          {isDoctorWriter && activeEncounter && !encounterCompleted && (
            <Button
              type="button"
              variant="secondary"
              onClick={handleNewDraftClick}
            >
              <Plus className="mr-1.5 h-4 w-4" aria-hidden="true" />
              {t.newDraftBtn}
            </Button>
          )}
        </div>

        {!propEncounterId && isDoctorWriter && (
          <div className="space-y-1.5">
            <label
              htmlFor="rx-encounter-select"
              className="block text-xs font-semibold uppercase tracking-wide text-muted"
            >
              {t.encounterLabel}
            </label>
            {encounters.length === 0 ? (
              <EmptyState title={t.noEncountersTitle} description={t.noEncountersDesc} />
            ) : (
              <select
                id="rx-encounter-select"
                value={selectedEncounterId}
                onChange={(e) => void handleSelectEncounter(e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink focus:border-primary focus:outline-none"
              >
                {encounters.map((enc) => (
                  <option key={enc.encounter_id} value={enc.encounter_id}>
                    {enc.encounter_number} • {enc.patient_name} ({enc.patient_uhid}) •{" "}
                    {enc.department_code} • {enc.encounter_status}
                  </option>
                ))}
              </select>
            )}
          </div>
        )}

        {activeEncounter && (
          <div className="rounded-lg border border-line bg-canvas/70 p-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-line">
              <span className="text-xs font-semibold uppercase tracking-wide text-muted">
                {t.patientIdentity}
              </span>
              <div className="flex flex-wrap items-center gap-2">
                <StatusBadge label={`UHID: ${activeEncounter.patient_uhid}`} tone="ok" />
                <StatusBadge
                  label={`${activeEncounter.encounter_number} (${activeEncounter.encounter_status})`}
                  tone={activeEncounter.encounter_status === "completed" ? "neutral" : "warn"}
                />
              </div>
            </div>
            <dl className="mt-2.5 grid grid-cols-2 sm:grid-cols-4 gap-3 text-sm">
              <div>
                <dt className="text-xs text-muted">Patient Name</dt>
                <dd className="font-semibold text-ink">{activeEncounter.patient_name}</dd>
              </div>
              <div>
                <dt className="text-xs text-muted">DOB / Age / Sex</dt>
                <dd className="text-ink">
                  {activeEncounter.patient_date_of_birth ??
                    (activeEncounter.patient_approximate_age !== null
                      ? `~${activeEncounter.patient_approximate_age} yrs`
                      : "—")}{" "}
                  {activeEncounter.patient_sex ? `• ${activeEncounter.patient_sex}` : ""}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-muted">Department</dt>
                <dd className="text-ink">
                  {activeEncounter.department_name} ({activeEncounter.department_code})
                </dd>
              </div>
              <div>
                <dt className="text-xs text-muted">Assigned Doctor</dt>
                <dd className="text-ink">{activeEncounter.doctor_name || "Assigned prescriber"}</dd>
              </div>
            </dl>
          </div>
        )}

        {activeEncounter && isDoctorWriter && activeAllergies.length > 0 && (
          <div
            role="alert"
            className="rounded-lg border border-red-300 bg-red-50/80 dark:bg-red-950/30 p-3 text-xs text-red-900 dark:text-red-200 space-y-1"
          >
            <div className="flex items-center gap-1.5 font-semibold">
              <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{t.activeAllergyTitle}</span>
            </div>
            <ul className="list-disc pl-5 space-y-0.5">
              {activeAllergies.map((alg) => (
                <li key={alg.id}>
                  <span className="font-semibold">{alg.substance}</span>
                  {alg.severity ? ` (${alg.severity})` : ""}
                  {alg.reaction ? ` — ${alg.reaction}` : ""}
                </li>
              ))}
            </ul>
          </div>
        )}

        {!isDoctorWriter && (
          <p className="rounded-lg border border-line bg-canvas px-3 py-2 text-xs text-muted">
            {t.readOnlyNote}
          </p>
        )}

        {isDoctorWriter && encounterCompleted && (
          <p className="rounded-lg border border-amber-300 bg-amber-50/70 dark:bg-amber-950/30 px-3 py-2 text-xs text-amber-900 dark:text-amber-200">
            {t.completedEncounterNote}
          </p>
        )}
      </Card>

      {actionError && (
        <ErrorState title="Prescription action blocked" message={actionError} />
      )}

      {actionNotice && (
        <Card className="border-emerald-300 bg-emerald-50/70 dark:bg-emerald-950/30 text-sm text-emerald-900 dark:text-emerald-200 flex items-center gap-2">
          <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{actionNotice}</span>
        </Card>
      )}

      {canEditDraft && activeEncounter && (
        <div ref={composerSectionRef} className="space-y-5">
          <Card className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-base font-semibold text-ink flex items-center gap-2">
                <Search className="h-4 w-4 text-primary" aria-hidden="true" />
                <span>{t.medicineSearch}</span>
              </h3>
              <Button
                type="button"
                variant="secondary"
                onClick={() => setNfFormOpen((prev) => !prev)}
              >
                <Plus className="mr-1.5 h-4 w-4" aria-hidden="true" />
                {t.addNonFormularyBtn}
              </Button>
            </div>
            <div className="flex flex-col sm:flex-row gap-2">
              <input
                ref={medSearchInputRef}
                type="search"
                aria-label={t.medicineSearch}
                placeholder={t.medicinePlaceholder}
                value={medSearch}
                onChange={(e) => {
                  const val = e.target.value;
                  setMedSearch(val);
                  void handleSearchMedicines(val, medRouteFilter);
                }}
                className="flex-1 rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink focus:border-primary focus:outline-none"
              />
              <select
                aria-label="Filter medicine by route"
                value={medRouteFilter}
                onChange={(e) => {
                  const nextRoute = e.target.value;
                  setMedRouteFilter(nextRoute);
                  void handleSearchMedicines(medSearch, nextRoute);
                }}
                className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink focus:border-primary focus:outline-none"
              >
                <option value="">{t.routeFilterAll}</option>
                {ROUTE_CHOICES.map((rt) => (
                  <option key={rt} value={rt}>
                    {rt.toUpperCase()}
                  </option>
                ))}
              </select>
            </div>

            {loadingMeds ? (
              <LoadingState message="Searching medicine master..." />
            ) : medicines.length === 0 ? (
              <EmptyState
                title="No active medicines match search"
                description="Try another generic name, brand name, or route filter."
              />
            ) : (
              <div className="divide-y divide-line rounded-lg border border-line overflow-hidden">
                {medicines.map((med) => (
                  <div
                    key={med.id}
                    className="flex flex-wrap items-center justify-between gap-3 px-3.5 py-2.5 bg-canvas/50"
                  >
                    <div className="space-y-0.5">
                      <div className="text-sm font-semibold text-ink">
                        {med.generic_name}
                        {med.brand_name ? ` (${med.brand_name})` : ""}
                        {med.strength ? ` • ${med.strength}` : ""}
                      </div>
                      <div className="text-xs text-muted flex flex-wrap gap-2">
                        <span className="font-mono">{med.medicine_code}</span>
                        <span>• {med.dosage_form}</span>
                        {med.applicable_routes.length > 0 && (
                          <span>
                            • Routes: {med.applicable_routes.join(", ").toUpperCase()}
                          </span>
                        )}
                      </div>
                    </div>
                    <Button
                      type="button"
                      variant="secondary"
                      onClick={() => handleAddMedicine(med)}
                    >
                      <Plus className="mr-1 h-4 w-4" aria-hidden="true" />
                      {t.addMedicine}
                    </Button>
                  </div>
                ))}
              </div>
            )}

            {nfFormOpen && (
              <div
                aria-label={t.nonFormularyTitle}
                className="rounded-lg border border-amber-300 bg-amber-50/40 dark:bg-amber-950/20 p-4 space-y-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h4 className="text-sm font-semibold text-ink">
                    {t.nonFormularyTitle}
                  </h4>
                  <StatusBadge label={t.nonFormularyBadge} tone="warn" />
                </div>
                <p className="text-xs text-muted">{t.nonFormularyDisclosure}</p>

                <div className="grid grid-cols-1 sm:grid-cols-4 gap-2.5">
                  <div>
                    <label
                      htmlFor="nf-generic-name"
                      className="block text-xs text-muted mb-1"
                    >
                      {t.nfGenericLabel}
                    </label>
                    <input
                      id="nf-generic-name"
                      type="text"
                      maxLength={180}
                      value={nfGenericName}
                      onChange={(e) => setNfGenericName(e.target.value)}
                      placeholder="e.g., Montelukast"
                      className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-sm text-ink"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="nf-brand-name"
                      className="block text-xs text-muted mb-1"
                    >
                      {t.nfBrandLabel}
                    </label>
                    <input
                      id="nf-brand-name"
                      type="text"
                      maxLength={180}
                      value={nfBrandName}
                      onChange={(e) => setNfBrandName(e.target.value)}
                      placeholder="e.g., Montair"
                      className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-sm text-ink"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="nf-strength"
                      className="block text-xs text-muted mb-1"
                    >
                      {t.nfStrengthLabel}
                    </label>
                    <input
                      id="nf-strength"
                      type="text"
                      maxLength={80}
                      value={nfStrength}
                      onChange={(e) => setNfStrength(e.target.value)}
                      placeholder="e.g., 10 mg"
                      className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-sm text-ink"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="nf-dosage-form"
                      className="block text-xs text-muted mb-1"
                    >
                      {t.nfDosageFormLabel}
                    </label>
                    <select
                      id="nf-dosage-form"
                      value={nfDosageFormChoice}
                      onChange={(e) => {
                        const nextForm = e.target.value;
                        setNfDosageFormChoice(nextForm);
                        if (nextForm !== "other") {
                          setNfDoseUnit(defaultDoseUnit(nextForm));
                        }
                      }}
                      className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-sm text-ink"
                    >
                      {DOSAGE_FORM_CHOICES.map((form) => (
                        <option key={form} value={form}>
                          {form}
                        </option>
                      ))}
                      <option value="other">other (custom)</option>
                    </select>
                  </div>
                </div>

                {nfDosageFormChoice === "other" && (
                  <div>
                    <label
                      htmlFor="nf-custom-dosage-form"
                      className="block text-xs text-muted mb-1"
                    >
                      {t.nfCustomDosageFormLabel}
                    </label>
                    <input
                      id="nf-custom-dosage-form"
                      type="text"
                      maxLength={60}
                      value={nfCustomDosageForm}
                      onChange={(e) => setNfCustomDosageForm(e.target.value)}
                      placeholder="e.g., transdermal patch, lozenge"
                      className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-sm text-ink"
                    />
                  </div>
                )}

                <div className="grid grid-cols-2 sm:grid-cols-6 gap-2.5">
                  <div>
                    <label htmlFor="nf-dose" className="block text-xs text-muted mb-1">
                      Dose *
                    </label>
                    <input
                      id="nf-dose"
                      type="number"
                      step="0.001"
                      min="0.001"
                      value={nfDose}
                      onChange={(e) => setNfDose(e.target.value)}
                      className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-sm text-ink"
                    />
                  </div>
                  <div>
                    <label htmlFor="nf-dose-unit" className="block text-xs text-muted mb-1">
                      Unit *
                    </label>
                    <input
                      id="nf-dose-unit"
                      type="text"
                      value={nfDoseUnit}
                      onChange={(e) => setNfDoseUnit(e.target.value)}
                      className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-sm text-ink"
                    />
                  </div>
                  <div>
                    <label htmlFor="nf-route" className="block text-xs text-muted mb-1">
                      Route *
                    </label>
                    <select
                      id="nf-route"
                      value={nfRoute}
                      onChange={(e) => setNfRoute(e.target.value)}
                      className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-sm text-ink"
                    >
                      {ROUTE_CHOICES.map((rt) => (
                        <option key={rt} value={rt}>
                          {rt}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label htmlFor="nf-frequency" className="block text-xs text-muted mb-1">
                      Frequency *
                    </label>
                    <input
                      id="nf-frequency"
                      type="text"
                      value={nfFrequency}
                      onChange={(e) => setNfFrequency(e.target.value)}
                      placeholder="TID / 0-0-1"
                      className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-sm text-ink"
                    />
                  </div>
                  <div>
                    <label htmlFor="nf-duration" className="block text-xs text-muted mb-1">
                      Duration *
                    </label>
                    <input
                      id="nf-duration"
                      type="number"
                      min="1"
                      max="365"
                      step="1"
                      value={nfDuration}
                      onChange={(e) => setNfDuration(e.target.value)}
                      className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-sm text-ink"
                    />
                  </div>
                  <div>
                    <label htmlFor="nf-duration-unit" className="block text-xs text-muted mb-1">
                      Unit *
                    </label>
                    <select
                      id="nf-duration-unit"
                      value={nfDurationUnit}
                      onChange={(e) =>
                        setNfDurationUnit(e.target.value as PrescriptionDurationUnit)
                      }
                      className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-sm text-ink"
                    >
                      {DURATION_UNITS.map((u) => (
                        <option key={u} value={u}>
                          {u}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 items-end">
                  <div>
                    <label htmlFor="nf-quantity" className="block text-xs text-muted mb-1">
                      Total Quantity (Optional)
                    </label>
                    <input
                      id="nf-quantity"
                      type="number"
                      step="0.001"
                      min="0.001"
                      value={nfQuantity}
                      onChange={(e) => setNfQuantity(e.target.value)}
                      placeholder="e.g., 10"
                      className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-sm text-ink"
                    />
                  </div>
                  <div>
                    <label htmlFor="nf-instructions" className="block text-xs text-muted mb-1">
                      Item Instructions
                    </label>
                    <input
                      id="nf-instructions"
                      type="text"
                      value={nfInstructions}
                      onChange={(e) => setNfInstructions(e.target.value)}
                      placeholder="e.g., Bedtime"
                      className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-sm text-ink"
                    />
                  </div>
                  <label className="flex items-center gap-2 text-xs text-ink pb-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={nfSubstitutionAllowed}
                      onChange={(e) => setNfSubstitutionAllowed(e.target.checked)}
                    />
                    <span>Generic substitution allowed</span>
                  </label>
                </div>

                <div>
                  <label htmlFor="nf-reason" className="block text-xs font-medium text-ink mb-1">
                    {t.nfReasonLabel}
                  </label>
                  <input
                    id="nf-reason"
                    type="text"
                    maxLength={1000}
                    value={nfReason}
                    onChange={(e) => setNfReason(e.target.value)}
                    placeholder="e.g., Strength/formulation unavailable in active hospital formulary"
                    className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-sm text-ink"
                  />
                </div>

                <div className="flex flex-wrap gap-2">
                  <Button type="button" onClick={handleAddNonFormularyItem}>
                    <Plus className="mr-1.5 h-4 w-4" aria-hidden="true" />
                    {t.nfAddConfirmBtn}
                  </Button>
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={resetNfForm}
                  >
                    Cancel
                  </Button>
                </div>
              </div>
            )}
          </Card>

          <Card className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-base font-semibold text-ink">{t.draftLinesTitle}</h3>
              {selectedRx ? (
                <StatusBadge
                  label={`${selectedRx.prescription_number} • ${selectedRx.status.toUpperCase()} (v${selectedRx.version})`}
                  tone={statusTone(selectedRx.status)}
                />
              ) : (
                <StatusBadge label={t.newDraftBadge} tone="warn" />
              )}
            </div>

            {selectedRx?.amended_from_number && (
              <div
                role="note"
                className="rounded-lg border border-primary/30 bg-primary/5 p-3 text-xs text-ink"
              >
                <strong>Amendment draft</strong> derived from finalized prescription{" "}
                <span className="font-mono font-semibold">{selectedRx.amended_from_number}</span>
                {selectedRx.amendment_reason ? ` — Reason: ${selectedRx.amendment_reason}` : ""}
              </div>
            )}

            <p role="note" className="rounded-lg border border-line bg-canvas p-2.5 text-xs text-muted">
              <strong>Pharmacy handoff:</strong>{" "}
              {selectedRx
                ? "Draft saved locally & in FR-RX — finalize this prescription to hand it off to the Pharmacy dispensing queue."
                : "Unsaved draft — save or finalize to create the persistent order."}
            </p>

            {hasNonFormularyInDraft && (
              <div
                role="note"
                className="rounded-lg border border-amber-300 bg-amber-50/70 dark:bg-amber-950/30 p-3 text-xs text-amber-950 dark:text-amber-200 space-y-1"
              >
                <div className="flex items-center gap-1.5 font-semibold">
                  <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
                  <span>{t.nfSafetyAlertTitle}</span>
                </div>
                <p>{t.nfSafetyAlertBody}</p>
              </div>
            )}

            {draftItems.length === 0 ? (
              <p className="rounded-lg border border-dashed border-line p-4 text-sm text-muted">
                {t.noLinesYet}
              </p>
            ) : (
              <div className="space-y-3">
                {draftItems.map((item, idx) => (
                  <div
                    key={item.localId}
                    className="rounded-lg border border-line bg-canvas/60 p-3.5 space-y-3"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-xs font-mono text-muted">
                            #{idx + 1} • {item.medicineCode}
                          </span>
                          {item.isNonFormulary && (
                            <StatusBadge label={t.nonFormularyBadge} tone="warn" />
                          )}
                        </div>
                        <h4 className="text-sm font-semibold text-ink">
                          {item.medicineLabel}
                          {item.strength ? ` (${item.strength})` : ""} —{" "}
                          {item.dosageForm}
                        </h4>
                      </div>
                      <Button
                        type="button"
                        variant="secondary"
                        aria-label={`Remove line ${idx + 1}`}
                        onClick={() => removeDraftItem(item.localId)}
                      >
                        <Trash2 className="h-4 w-4 text-danger" aria-hidden="true" />
                      </Button>
                    </div>

                    <div className="grid grid-cols-2 sm:grid-cols-6 gap-2.5">
                      <div>
                        <label className="block text-xs text-muted mb-1">Dose *</label>
                        <input
                          type="number"
                          step="0.001"
                          min="0.001"
                          aria-label={`Dose ${idx + 1}`}
                          value={item.dose}
                          onChange={(e) =>
                            updateDraftItem(item.localId, { dose: e.target.value })
                          }
                          className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-sm text-ink"
                        />
                      </div>
                      <div>
                        <label className="block text-xs text-muted mb-1">Unit *</label>
                        <input
                          type="text"
                          aria-label={`Dose unit ${idx + 1}`}
                          value={item.doseUnit}
                          onChange={(e) =>
                            updateDraftItem(item.localId, { doseUnit: e.target.value })
                          }
                          className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-sm text-ink"
                        />
                      </div>
                      <div>
                        <label className="block text-xs text-muted mb-1">Route *</label>
                        <select
                          aria-label={`Route ${idx + 1}`}
                          value={item.route}
                          onChange={(e) =>
                            updateDraftItem(item.localId, { route: e.target.value })
                          }
                          className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-sm text-ink"
                        >
                          {item.applicableRoutes.map((rt) => (
                            <option key={rt} value={rt}>
                              {rt}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label className="block text-xs text-muted mb-1">Frequency *</label>
                        <input
                          type="text"
                          aria-label={`Frequency ${idx + 1}`}
                          placeholder="TID / 1-0-1"
                          value={item.frequency}
                          onChange={(e) =>
                            updateDraftItem(item.localId, { frequency: e.target.value })
                          }
                          className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-sm text-ink"
                        />
                      </div>
                      <div>
                        <label className="block text-xs text-muted mb-1">Duration *</label>
                        <input
                          type="number"
                          min="1"
                          max="365"
                          step="1"
                          aria-label={`Duration ${idx + 1}`}
                          value={item.duration}
                          onChange={(e) =>
                            updateDraftItem(item.localId, { duration: e.target.value })
                          }
                          className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-sm text-ink"
                        />
                      </div>
                      <div>
                        <label className="block text-xs text-muted mb-1">Unit *</label>
                        <select
                          aria-label={`Duration unit ${idx + 1}`}
                          value={item.durationUnit}
                          onChange={(e) =>
                            updateDraftItem(item.localId, {
                              durationUnit: e.target.value as PrescriptionDurationUnit,
                            })
                          }
                          className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-sm text-ink"
                        >
                          {DURATION_UNITS.map((u) => (
                            <option key={u} value={u}>
                              {u}
                            </option>
                          ))}
                        </select>
                      </div>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 items-end">
                      <div>
                        <label className="block text-xs text-muted mb-1">
                          Total Quantity (Optional)
                        </label>
                        <input
                          type="number"
                          step="0.001"
                          min="0.001"
                          aria-label={`Quantity ${idx + 1}`}
                          placeholder="e.g., 15"
                          value={item.quantity}
                          onChange={(e) =>
                            updateDraftItem(item.localId, { quantity: e.target.value })
                          }
                          className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-sm text-ink"
                        />
                      </div>
                      <div>
                        <label className="block text-xs text-muted mb-1">
                          Item Instructions
                        </label>
                        <input
                          type="text"
                          aria-label={`Instructions ${idx + 1}`}
                          placeholder="e.g., After meals"
                          value={item.instructions}
                          onChange={(e) =>
                            updateDraftItem(item.localId, { instructions: e.target.value })
                          }
                          className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-sm text-ink"
                        />
                      </div>
                      <label className="flex items-center gap-2 text-xs text-ink pb-2 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={item.substitutionAllowed}
                          onChange={(e) =>
                            updateDraftItem(item.localId, {
                              substitutionAllowed: e.target.checked,
                            })
                          }
                        />
                        <span>Generic substitution allowed</span>
                      </label>
                    </div>

                    {item.isNonFormulary && (
                      <div>
                        <label className="block text-xs text-muted mb-1">
                          {t.nfReasonLabel}
                        </label>
                        <input
                          type="text"
                          aria-label={`Non-formulary reason ${idx + 1}`}
                          value={item.nonFormularyReason}
                          onChange={(e) =>
                            updateDraftItem(item.localId, {
                              nonFormularyReason: e.target.value,
                            })
                          }
                          className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-sm text-ink"
                        />
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <div className="sm:col-span-2">
                <label
                  htmlFor="rx-clinical-instructions"
                  className="block text-xs font-semibold text-muted mb-1"
                >
                  {t.generalInstructions}
                </label>
                <textarea
                  id="rx-clinical-instructions"
                  rows={2}
                  value={clinicalInstructions}
                  onChange={(e) => setClinicalInstructions(e.target.value)}
                  placeholder="Take medicines as prescribed; follow up if symptoms persist."
                  className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink focus:border-primary focus:outline-none"
                />
              </div>
              <div>
                <label
                  htmlFor="rx-valid-until"
                  className="block text-xs font-semibold text-muted mb-1"
                >
                  {t.validUntil}
                </label>
                <input
                  id="rx-valid-until"
                  type="date"
                  value={validUntil}
                  onChange={(e) => setValidUntil(e.target.value)}
                  className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink focus:border-primary focus:outline-none"
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2.5 pt-1">
              <Button
                type="button"
                variant="secondary"
                disabled={submitting}
                onClick={() => void handleSaveOrUpdateDraft()}
              >
                {selectedRx?.status === "draft" ? t.updateDraft : t.saveDraft}
              </Button>
              <Button
                type="button"
                disabled={submitting || draftItems.length === 0}
                onClick={() => {
                  setFinalizeSafetyConfirmed(false);
                  setFinalizeConfirmOpen(true);
                }}
              >
                {t.finalizeBtn}
              </Button>
              {selectedRx && (
                <>
                  <Button
                    type="button"
                    variant="secondary"
                    disabled={previewingPdfId === selectedRx.id}
                    onClick={() => void handlePreviewPdf(selectedRx)}
                  >
                    <Eye className="mr-1.5 h-4 w-4" aria-hidden="true" />
                    {previewingPdfId === selectedRx.id ? "Loading preview…" : t.previewPdf}
                  </Button>
                  <Button
                    type="button"
                    variant="secondary"
                    disabled={downloadingPdfId === selectedRx.id}
                    onClick={() => void handleDownloadPdf(selectedRx)}
                  >
                    <FileDown className="mr-1.5 h-4 w-4" aria-hidden="true" />
                    {t.downloadPdf}
                  </Button>
                </>
              )}
            </div>
          </Card>
        </div>
      )}

      {selectedRx && selectedRx.status !== "draft" && (
        <Card className="space-y-4 border-primary/40">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="flex items-center gap-2">
                <FileText className="h-4 w-4 text-primary" aria-hidden="true" />
                <h3 className="text-base font-semibold text-ink font-mono">
                  {selectedRx.prescription_number}
                </h3>
                <StatusBadge
                  label={selectedRx.status.toUpperCase()}
                  tone={statusTone(selectedRx.status)}
                />
              </div>
              <p className="mt-1 text-xs text-muted">
                Prescriber: {selectedRx.prescriber_name_snapshot}{" "}
                {selectedRx.prescriber_registration_number_snapshot
                  ? `(Reg #${selectedRx.prescriber_registration_number_snapshot})`
                  : ""}{" "}
                • Dept: {selectedRx.department_name_snapshot} • Issued:{" "}
                {formatDateTime(selectedRx.finalized_at || selectedRx.created_at)}
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                variant="secondary"
                disabled={previewingPdfId === selectedRx.id}
                onClick={() => void handlePreviewPdf(selectedRx)}
              >
                <Eye className="mr-1.5 h-4 w-4" aria-hidden="true" />
                {previewingPdfId === selectedRx.id ? "Loading preview…" : t.previewPdf}
              </Button>
              <Button
                type="button"
                variant="secondary"
                disabled={downloadingPdfId === selectedRx.id}
                onClick={() => void handleDownloadPdf(selectedRx)}
              >
                <FileDown className="mr-1.5 h-4 w-4" aria-hidden="true" />
                {t.downloadPdf}
              </Button>
              {isDoctorWriter &&
                selectedRx.status === "finalized" &&
                !selectedRx.superseded_by_id &&
                !encounterCompleted && (
                  <Button
                    type="button"
                    variant="secondary"
                    disabled={submitting}
                    onClick={() => {
                      setAmendReason("");
                      setActionError(null);
                      setAmendModalRx(selectedRx);
                    }}
                  >
                    <FileEdit className="mr-1.5 h-4 w-4" aria-hidden="true" />
                    {t.amendRxBtn}
                  </Button>
                )}
              {isDoctorWriter && selectedRx.status === "finalized" && (
                <Button
                  type="button"
                  variant="danger"
                  disabled={submitting}
                  onClick={() => {
                    setCancelReason("");
                    setActionError(null);
                    setCancelModalRx(selectedRx);
                  }}
                >
                  <Ban className="mr-1.5 h-4 w-4" aria-hidden="true" />
                  {t.cancelRxBtn}
                </Button>
              )}
            </div>
          </div>

          {(() => {
            if (selectedRx.status === "cancelled") {
              return (
                <p
                  role="note"
                  className="rounded-lg border border-red-200 bg-red-50/60 dark:bg-red-950/20 p-3 text-xs text-red-900 dark:text-red-200"
                >
                  <strong>Pharmacy handoff:</strong> Cancelled — excluded from active Pharmacy queue dispensing.
                </p>
              );
            }
            const todayIso = todayLocalIsoDate();
            const isExpired = Boolean(selectedRx.valid_until && selectedRx.valid_until < todayIso);
            if (isExpired) {
              return (
                <p
                  role="alert"
                  className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950"
                >
                  <strong>Pharmacy handoff expired:</strong> Validity date {selectedRx.valid_until} has passed; this prescription is excluded from active Pharmacy dispensing.
                </p>
              );
            }
            return (
              <p
                role="status"
                className="rounded-lg border border-emerald-300 bg-emerald-50/80 p-3 text-xs text-emerald-950"
              >
                <strong>Pharmacy handoff:</strong> Finalized and eligible for Pharmacy Queue
                {selectedRx.valid_until ? ` (valid until ${selectedRx.valid_until})` : ""}. Authorized pharmacists can view and dispense against inventory.
              </p>
            );
          })()}

          {(selectedRx.amended_from_number ||
            selectedRx.superseded_by_number ||
            (selectedRx.amendment_history?.length ?? 0) > 0) && (
            <div
              aria-label="Amendment history"
              className="rounded-lg border border-line bg-canvas p-3 text-xs space-y-1.5"
            >
              <p className="font-semibold text-ink">
                Amendment Lineage &amp; Traceability
                {selectedRx.amended_from_number && (
                  <> · Original: <span className="font-mono">{selectedRx.amended_from_number}</span></>
                )}
                {selectedRx.superseded_by_number && (
                  <> · Replacement: <span className="font-mono">{selectedRx.superseded_by_number}</span> ({selectedRx.superseded_by_status?.toUpperCase()})</>
                )}
              </p>
              {selectedRx.amendment_reason && (
                <p className="text-muted">Amendment reason: {selectedRx.amendment_reason}</p>
              )}
              {selectedRx.amendment_history && selectedRx.amendment_history.length > 0 && (
                <ul className="space-y-1 pt-1 text-muted">
                  {selectedRx.amendment_history.map((entry) => (
                    <li key={entry.id}>
                      <span className="font-mono font-semibold text-ink">{entry.prescription_number}</span>{" "}
                      ({entry.status.toUpperCase()} v{entry.version})
                      {entry.amendment_reason ? ` — Reason: ${entry.amendment_reason}` : ""}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {selectedRx.status === "cancelled" && (
            <div className="rounded-lg border border-red-300 bg-red-50/70 dark:bg-red-950/30 p-3 text-sm text-red-900 dark:text-red-200">
              <strong>Cancelled ({formatDateTime(selectedRx.cancelled_at)}):</strong>{" "}
              {selectedRx.cancellation_reason}
            </div>
          )}

          <div className="overflow-x-auto rounded-lg border border-line">
            <table className="w-full text-left text-sm">
              <thead className="bg-canvas text-xs uppercase text-muted border-b border-line">
                <tr>
                  <th className="px-3 py-2">#</th>
                  <th className="px-3 py-2">Medicine (Snapshot)</th>
                  <th className="px-3 py-2">Dose</th>
                  <th className="px-3 py-2">Route / Freq</th>
                  <th className="px-3 py-2">Duration / Qty</th>
                  <th className="px-3 py-2">Instructions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {selectedRx.items.map((item) => (
                  <tr key={item.id}>
                    <td className="px-3 py-2 font-mono text-xs">{item.line_number}</td>
                    <td className="px-3 py-2">
                      <div className="flex flex-wrap items-center gap-1.5 font-medium text-ink">
                        <span>
                          {item.medicine_name_snapshot}
                          {item.strength_snapshot ? ` (${item.strength_snapshot})` : ""}
                        </span>
                        {item.is_non_formulary && (
                          <StatusBadge label={t.nonFormularyBadge} tone="warn" />
                        )}
                      </div>
                      <div className="text-xs text-muted font-mono">
                        {item.medicine_code_snapshot} • {item.dosage_form_snapshot}
                      </div>
                      {item.is_non_formulary && item.non_formulary_reason && (
                        <div className="text-xs text-muted mt-0.5">
                          Reason: {item.non_formulary_reason}
                        </div>
                      )}
                    </td>
                    <td className="px-3 py-2">
                      {item.dose} {item.dose_unit}
                    </td>
                    <td className="px-3 py-2">
                      {item.route} • {item.frequency}
                    </td>
                    <td className="px-3 py-2">
                      {item.duration} {item.duration_unit}
                      {item.quantity ? ` (Qty: ${item.quantity})` : ""}
                    </td>
                    <td className="px-3 py-2 text-muted">
                      {item.instructions || "As directed"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

        </Card>
      )}

      <Card className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-base font-semibold text-ink">{t.existingRxTitle}</h3>
          <span className="text-xs text-muted">
            {rxTotalCount || prescriptions.length} prescription
            {(rxTotalCount || prescriptions.length) === 1 ? "" : "s"}
          </span>
        </div>

        <form
          className="flex flex-col sm:flex-row sm:items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            void handleFilterPrescriptions(rxSearchInput, rxStatusFilter, 1);
          }}
        >
          <input
            id="rx-list-search"
            name="rxSearch"
            type="text"
            aria-label="Search prescriptions"
            placeholder="Search prescription number or patient"
            value={rxSearchInput}
            onChange={(e) => setRxSearchInput(e.target.value)}
            className="min-w-0 flex-1 rounded-lg border border-line bg-surface px-3 py-2 text-sm text-ink placeholder:text-muted focus:border-primary focus:outline-none"
          />
          <select
            id="rx-list-status"
            name="rxStatus"
            aria-label="Filter prescriptions by status"
            value={rxStatusFilter}
            onChange={(e) => {
              void handleFilterPrescriptions(rxSearchInput, e.target.value, 1);
            }}
            className="rounded-lg border border-line bg-surface px-3 py-2 text-sm text-ink focus:border-primary focus:outline-none sm:w-44"
          >
            <option value="">All statuses</option>
            {isDoctorWriter && <option value="draft">Draft</option>}
            <option value="finalized">Finalized</option>
            <option value="cancelled">Cancelled</option>
          </select>
          <div className="flex items-center gap-2 shrink-0">
            <Button type="submit" variant="secondary" disabled={loadingRxList}>
              Search
            </Button>
            {(rxSearchInput.trim() || committedRxSearch || rxStatusFilter) && (
              <Button
                type="button"
                variant="secondary"
                disabled={loadingRxList}
                onClick={() => {
                  setRxSearchInput("");
                  void handleFilterPrescriptions("", "", 1);
                }}
              >
                Clear
              </Button>
            )}
          </div>
        </form>

        {loadingRxList ? (
          <LoadingState message="Searching prescriptions..." />
        ) : prescriptions.length === 0 ? (
          <EmptyState
            title={
              committedRxSearch || rxStatusFilter
                ? "No prescriptions match your search or status filter."
                : t.noRxYet
            }
            description={
              committedRxSearch || rxStatusFilter
                ? "Try clearing filters or searching by prescription number, UHID, encounter, or patient name."
                : t.subtitle
            }
          />
        ) : (
          <div className="space-y-2">
            {prescriptions.map((rx) => {
              const active = rx.id === selectedRxId;
              return (
                <div
                  key={rx.id}
                  className={`flex flex-wrap items-center justify-between gap-2 rounded-lg border p-3 transition-colors ${
                    active ? "border-primary bg-primary/5" : "border-line bg-canvas/50"
                  }`}
                >
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedRxId(rx.id);
                      hydrateComposerFromRx(rx, medicines);
                      setActionError(null);
                      setActionNotice(null);
                    }}
                    className="text-left flex-1 min-w-[200px]"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-sm font-semibold text-ink">
                        {rx.prescription_number}
                      </span>
                      <StatusBadge
                        label={rx.status.toUpperCase()}
                        tone={statusTone(rx.status)}
                      />
                      <span className="text-xs text-muted">
                        {rx.items.length} item(s) • v{rx.version}
                      </span>
                    </div>
                    <p className="mt-1 text-xs text-muted">
                      {rx.patient_name} ({rx.patient_uhid}) • {rx.encounter_number} •{" "}
                      {formatDateTime(rx.finalized_at || rx.created_at)}
                    </p>
                  </button>
                  <Button
                    type="button"
                    variant="secondary"
                    disabled={downloadingPdfId === rx.id}
                    onClick={() => void handleDownloadPdf(rx)}
                  >
                    <FileDown className="mr-1 h-4 w-4" aria-hidden="true" />
                    PDF
                  </Button>
                </div>
              );
            })}
            {rxTotalPages > 1 && (
              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line pt-3 text-xs text-muted">
                <span>
                  Page {rxPage} of {rxTotalPages} ({rxTotalCount} prescription{rxTotalCount === 1 ? "" : "s"})
                </span>
                <div className="flex gap-2">
                  <Button
                    type="button"
                    variant="secondary"
                    disabled={!rxHasPrevious || loadingRxList}
                    onClick={() =>
                      void handleFilterPrescriptions(
                        committedRxSearch,
                        rxStatusFilter,
                        Math.max(1, rxPage - 1),
                      )
                    }
                  >
                    Previous
                  </Button>
                  <Button
                    type="button"
                    variant="secondary"
                    disabled={!rxHasNext || loadingRxList}
                    onClick={() =>
                      void handleFilterPrescriptions(
                        committedRxSearch,
                        rxStatusFilter,
                        rxPage + 1,
                      )
                    }
                  >
                    Next
                  </Button>
                </div>
              </div>
            )}
          </div>
        )}
      </Card>

      {finalizeConfirmOpen && !hasNonFormularyInDraft && (
        <ConfirmDialog
          open={finalizeConfirmOpen}
          title="Finalize and lock prescription?"
          message="Finalizing creates an immutable clinical order visible to Pharmacy and locks line items against further edits."
          confirmLabel="Finalize now"
          onConfirm={() => void handleFinalizeConfirm()}
          onCancel={() => setFinalizeConfirmOpen(false)}
        />
      )}

      {finalizeConfirmOpen && hasNonFormularyInDraft && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="finalize-nf-dialog-title"
          className="fixed inset-0 z-50 grid place-items-center bg-black/50 p-4"
        >
          <Card className="max-w-lg w-full space-y-4">
            <h2 id="finalize-nf-dialog-title" className="text-lg font-semibold text-ink">
              Finalize and lock non-formulary prescription?
            </h2>
            <p className="text-sm text-muted">
              This prescription includes non-formulary medications with limited automated checks.
              Finalizing locks all medication snapshots and transmits the read-only order to Pharmacy.
            </p>
            <label className="flex items-start gap-2.5 rounded-lg border border-amber-300 bg-amber-50/60 dark:bg-amber-950/25 p-3 text-xs text-ink cursor-pointer">
              <input
                type="checkbox"
                checked={finalizeSafetyConfirmed}
                onChange={(e) => setFinalizeSafetyConfirmed(e.target.checked)}
                className="mt-0.5"
              />
              <span>{t.nfFinalizeCheckbox}</span>
            </label>
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="secondary"
                onClick={() => {
                  setFinalizeSafetyConfirmed(false);
                  setFinalizeConfirmOpen(false);
                }}
              >
                Cancel
              </Button>
              <Button
                type="button"
                disabled={!finalizeSafetyConfirmed}
                onClick={() => void handleFinalizeConfirm()}
              >
                Finalize now
              </Button>
            </div>
          </Card>
        </div>
      )}

      <ConfirmDialog
        open={discardConfirmOpen}
        title={t.discardDraftTitle}
        message={t.discardDraftMessage}
        confirmLabel={t.discardDraftConfirm}
        onConfirm={() => {
          setDiscardConfirmOpen(false);
          applyNewDraftReset();
        }}
        onCancel={() => setDiscardConfirmOpen(false)}
      />

      {cancelModalRx && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="cancel-rx-dialog-title"
          className="fixed inset-0 z-50 grid place-items-center bg-black/50 p-4"
        >
          <Card className="max-w-md w-full space-y-4">
            <h2 id="cancel-rx-dialog-title" className="text-lg font-semibold text-ink">
              Cancel {cancelModalRx.prescription_number}
            </h2>
            <p className="text-sm text-muted">
              Prescriptions cannot be deleted. Cancelling marks this order as cancelled
              while preserving snapshots and updating the printable PDF watermark.
            </p>
            <div>
              <label
                htmlFor="rx-cancel-reason"
                className="block text-xs font-semibold text-muted mb-1"
              >
                {t.cancelReasonLabel}
              </label>
              <textarea
                id="rx-cancel-reason"
                rows={3}
                value={cancelReason}
                onChange={(e) => setCancelReason(e.target.value)}
                placeholder={t.cancelReasonPlaceholder}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink focus:border-primary focus:outline-none"
              />
            </div>
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="secondary"
                disabled={submitting}
                onClick={() => {
                  setCancelModalRx(null);
                  setCancelReason("");
                }}
              >
                Keep prescription
              </Button>
              <Button
                type="button"
                variant="danger"
                disabled={submitting || cancelReason.trim().length < 3}
                onClick={() => void handleConfirmCancelRx()}
              >
                Confirm cancellation
              </Button>
            </div>
          </Card>
        </div>
      )}

      {amendModalRx && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="amend-rx-dialog-title"
          className="fixed inset-0 z-50 grid place-items-center bg-black/50 p-4"
        >
          <Card className="max-w-md w-full space-y-4">
            <h2 id="amend-rx-dialog-title" className="text-lg font-semibold text-ink">
              Amend {amendModalRx.prescription_number}
            </h2>
            <p className="text-sm text-muted">
              Amending preserves the original prescription in audit history, marks it cancelled as superseded, and opens a linked replacement draft preserving its line snapshots for clinician review and approval.
            </p>
            <div>
              <label
                htmlFor="rx-amend-reason"
                className="block text-xs font-semibold text-muted mb-1"
              >
                {t.amendReasonLabel}
              </label>
              <textarea
                id="rx-amend-reason"
                rows={3}
                value={amendReason}
                onChange={(e) => setAmendReason(e.target.value)}
                placeholder={t.amendReasonPlaceholder}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink focus:border-primary focus:outline-none"
              />
            </div>
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="secondary"
                disabled={submitting}
                onClick={() => {
                  setAmendModalRx(null);
                  setAmendReason("");
                }}
              >
                Keep finalized order
              </Button>
              <Button
                type="button"
                disabled={submitting || amendReason.trim().length < 3}
                onClick={() => void handleConfirmAmendRx()}
              >
                Confirm amendment
              </Button>
            </div>
          </Card>
        </div>
      )}

      {previewPdf && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Prescription PDF preview"
          className="fixed inset-0 z-50 grid place-items-center bg-black/50 p-4"
        >
          <Card className="max-w-4xl w-full space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-lg font-semibold text-ink font-mono">
                PDF Preview — {previewPdf.rx.prescription_number}
              </h2>
              <div className="flex gap-2">
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => void handleDownloadPdf(previewPdf.rx)}
                >
                  <FileDown className="mr-1.5 h-4 w-4" aria-hidden="true" />
                  {t.downloadPdf}
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  onClick={closePdfPreview}
                >
                  Close preview
                </Button>
              </div>
            </div>
            {previewPdf.url ? (
              <iframe
                src={previewPdf.url}
                title={`PDF preview for ${previewPdf.rx.prescription_number}`}
                className="h-[70vh] w-full rounded border border-line bg-white"
              />
            ) : (
              <p className="rounded border border-line bg-canvas p-4 text-sm text-muted">
                Inline browser PDF object preview is unavailable in this environment. Use Download PDF above.
              </p>
            )}
          </Card>
        </div>
      )}
    </div>
  );
}
