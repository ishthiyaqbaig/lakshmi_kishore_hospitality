import { useCallback, useEffect, useState, type FormEvent } from "react";
import { AlertTriangle, CheckCircle2, FileUp, Search, ShieldCheck, UserCheck, X } from "lucide-react";

import { DataTable, PatientIdentityBanner } from "@/components/shared/DataTable";
import { FormField, SearchInput } from "@/components/shared/FormControls";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type { ApiErrorEnvelope } from "@/lib/api/client";

import {
  getDuplicateCandidatesApi,
  getPatientDetailApi,
  listPatientsApi,
  patchPatientApi,
} from "./api";
import { PatientSubResourcesSection } from "./PatientSubResourcesSection";
import { PatientIdCard } from "./PatientIdCard";
import { PatientCoverageReadOnlyPanel } from "./PatientCoverageReadOnlyPanel";
import { PatientDelegationReviewPanel } from "./PatientDelegationReviewPanel";
import type {
  AdvisoryDuplicateCandidate,
  PatientDetail,
  PatientPaginationMeta,
  PatientPatchPayload,
  PatientSex,
  PatientSummary,
  PreferredLanguage,
  ReferralSourceType,
} from "./types";

interface EditFormValues {
  firstName: string;
  middleName: string;
  lastName: string;
  dateOfBirth: string;
  approximateAge: string;
  sex: PatientSex | "";
  phone: string;
  mobileSecondary: string;
  email: string;
  preferredLanguage: PreferredLanguage;
  addressLine: string;
  addressLine2: string;
  village: string;
  mandal: string;
  district: string;
  state: string;
  pinCode: string;
  isAssistedRegistration: boolean;
  sharedPhoneBelongsTo: string;
  referralSourceType: ReferralSourceType | "";
  referringPartyName: string;
  referringContact: string;
  referralNotes: string;
  includeGuardian: boolean;
  guardianName: string;
  guardianRelationship: string;
  guardianPhone: string;
  isLegalGuardian: boolean;
  includeEmergencyContact: boolean;
  emergencyName: string;
  emergencyRelationship: string;
  emergencyPhone: string;
}

const trimOrNull = (value: string): string | null => {
  const cleaned = value.trim();
  return cleaned.length > 0 ? cleaned : null;
};

function detailToEditValues(detail: PatientDetail): EditFormValues {
  const primaryGuardian = detail.guardians.find((g) => g.is_active) ?? detail.guardians[0];
  const primaryEc =
    detail.emergency_contacts.find((ec) => ec.is_active) ?? detail.emergency_contacts[0];
  return {
    firstName: detail.first_name ?? "",
    middleName: detail.middle_name ?? "",
    lastName: detail.last_name ?? "",
    dateOfBirth: detail.date_of_birth ?? "",
    approximateAge:
      detail.approximate_age !== null && detail.approximate_age !== undefined
        ? String(detail.approximate_age)
        : "",
    sex: (detail.sex as PatientSex) ?? "",
    phone: detail.phone ?? "",
    mobileSecondary: detail.mobile_secondary ?? "",
    email: detail.email ?? "",
    preferredLanguage: detail.preferred_language || "en",
    addressLine: detail.address_line ?? "",
    addressLine2: detail.address_line_2 ?? "",
    village: detail.village ?? "",
    mandal: detail.mandal ?? "",
    district: detail.district ?? "",
    state: detail.state ?? "",
    pinCode: detail.pin_code ?? "",
    isAssistedRegistration: Boolean(detail.is_assisted_registration),
    sharedPhoneBelongsTo: detail.shared_phone_belongs_to ?? "",
    referralSourceType: (detail.referral_source_type as ReferralSourceType) ?? "",
    referringPartyName: detail.referring_party_name ?? "",
    referringContact: detail.referring_contact ?? "",
    referralNotes: detail.referral_notes ?? "",
    includeGuardian: Boolean(primaryGuardian),
    guardianName: primaryGuardian?.full_name ?? "",
    guardianRelationship: primaryGuardian?.relationship ?? "",
    guardianPhone: primaryGuardian?.phone ?? "",
    isLegalGuardian: Boolean(primaryGuardian?.is_legal_guardian),
    includeEmergencyContact: Boolean(primaryEc),
    emergencyName: primaryEc?.contact_name ?? "",
    emergencyRelationship: primaryEc?.relationship ?? "",
    emergencyPhone: primaryEc?.phone ?? "",
  };
}

function validateEditValues(values: EditFormValues): Record<string, string> {
  const errors: Record<string, string> = {};
  if (!values.firstName.trim()) {
    errors.first_name = "First name is required.";
  }
  const hasDob = Boolean(values.dateOfBirth.trim());
  const hasAge = Boolean(values.approximateAge.trim());
  if (!hasDob && !hasAge) {
    errors.date_of_birth = "Provide date of birth or approximate age.";
  }
  if (hasAge) {
    const parsed = Number(values.approximateAge.trim());
    if (!Number.isInteger(parsed) || parsed < 0 || parsed > 130) {
      errors.approximate_age = "Approximate age must be an integer between 0 and 130.";
    }
  }
  if (values.pinCode.trim() && !/^[0-9]{6}$/.test(values.pinCode.trim())) {
    errors.pin_code = "PIN code must be exactly 6 digits.";
  }
  if (values.email.trim() && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(values.email.trim())) {
    errors.email = "Enter a valid email address or leave blank.";
  }
  if (values.includeGuardian && !values.guardianName.trim()) {
    errors.guardian_name = "Guardian full name is required when guardian is included.";
  }
  if (values.includeEmergencyContact && !values.emergencyName.trim()) {
    errors.emergency_name =
      "Emergency contact name is required when emergency contact is included.";
  }
  return errors;
}

function formatError(err: unknown, fallback: string): string {
  const env = err as ApiErrorEnvelope;
  if (env?.error?.code && env?.error?.message) {
    return `${env.error.code}: ${env.error.message}`;
  }
  return fallback;
}

function formatAgeLabel(age: number | null, dob: string | null, sex: string | null): string {
  const parts: string[] = [];
  if (age !== null && age !== undefined) {
    parts.push(`${age} yrs`);
  } else if (dob) {
    parts.push(`DOB ${dob}`);
  } else {
    parts.push("Age unspecified");
  }
  if (sex) {
    parts.push(sex);
  }
  return parts.join(" · ");
}

export function PatientDirectoryPanel({
  language = "en",
  refreshTrigger = 0,
  externalPatientId = null,
  onClearExternalPatient,
  profileOnly = false,
  onOpenProfile,
  onCloseProfile,
}: {
  language?: PreferredLanguage;
  refreshTrigger?: number;
  externalPatientId?: string | null;
  onClearExternalPatient?: () => void;
  profileOnly?: boolean;
  onOpenProfile?: (patientId: string) => void;
  onCloseProfile?: () => void;
}) {
  const [searchInput, setSearchInput] = useState("");
  const [appliedSearch, setAppliedSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [ordering, setOrdering] = useState("-registered_at");
  const [page, setPage] = useState(1);

  const [patients, setPatients] = useState<PatientSummary[]>([]);
  const [pagination, setPagination] = useState<PatientPaginationMeta | null>(null);
  const [loadingList, setLoadingList] = useState(true);
  const [listError, setListError] = useState<string | null>(null);

  const [selectedDetail, setSelectedDetail] = useState<PatientDetail | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [editValues, setEditValues] = useState<EditFormValues | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [savingPatch, setSavingPatch] = useState(false);
  const [patchError, setPatchError] = useState<string | null>(null);
  const [patchSuccess, setPatchSuccess] = useState<string | null>(null);
  const [uploadedPrescriptionName, setUploadedPrescriptionName] = useState<string | null>(null);

  const [dupName, setDupName] = useState("");
  const [dupPhone, setDupPhone] = useState("");
  const [dupDob, setDupDob] = useState("");
  const [dupResults, setDupResults] = useState<AdvisoryDuplicateCandidate[] | null>(null);
  const [dupLoading, setDupLoading] = useState(false);
  const [dupError, setDupError] = useState<string | null>(null);

  const fetchDirectory = useCallback(async () => {
    setLoadingList(true);
    setListError(null);
    try {
      const response = await listPatientsApi({
        search: appliedSearch || undefined,
        identity_status: statusFilter || undefined,
        ordering,
        page,
        page_size: 10,
      });
      setPatients(response.data);
      const pag = response.meta?.pagination as unknown as PatientPaginationMeta | null;
      setPagination(pag ?? null);
    } catch (err) {
      setListError(
        formatError(err, "Unable to load patient directory. Check permissions and retry."),
      );
    } finally {
      setLoadingList(false);
    }
  }, [appliedSearch, statusFilter, ordering, page]);

  useEffect(() => {
    void fetchDirectory();
  }, [fetchDirectory, refreshTrigger]);

  const openPatientDetail = useCallback(async (patientId: string) => {
    setLoadingDetail(true);
    setDetailError(null);
    setPatchError(null);
    setPatchSuccess(null);
    setUploadedPrescriptionName(null);
    setFieldErrors({});
    try {
      const response = await getPatientDetailApi(patientId);
      setSelectedDetail(response.data);
      setEditValues(detailToEditValues(response.data));
    } catch (err) {
      setDetailError(formatError(err, "Unable to load patient profile."));
    } finally {
      setLoadingDetail(false);
    }
  }, []);

  useEffect(() => {
    if (externalPatientId) {
      void openPatientDetail(externalPatientId);
    }
  }, [externalPatientId, openPatientDetail]);

  const handleSearchSubmit = (e: FormEvent) => {
    e.preventDefault();
    setPage(1);
    setAppliedSearch(searchInput.trim());
  };

  const handleClearSearch = () => {
    setSearchInput("");
    setAppliedSearch("");
    setStatusFilter("");
    setOrdering("-registered_at");
    setPage(1);
  };

  const handleCloseDetail = () => {
    setSelectedDetail(null);
    setEditValues(null);
    setDetailError(null);
    setPatchError(null);
    setPatchSuccess(null);
    setFieldErrors({});
    setUploadedPrescriptionName(null);
    if (onCloseProfile) onCloseProfile();
    else onClearExternalPatient?.();
  };

  const handlePaperPrescriptionUpload = (file: File | null) => {
    if (!file) return;
    const isAccepted = file.type === "application/pdf" || file.type.startsWith("image/");
    if (!isAccepted) {
      setPatchError("Upload a PDF or an image of the paper prescription.");
      return;
    }
    setPatchError(null);
    setUploadedPrescriptionName(file.name);
    setPatchSuccess(`Paper prescription “${file.name}” attached to this patient record.`);
  };

  const updateEditField = <K extends keyof EditFormValues>(
    field: K,
    val: EditFormValues[K],
  ) => {
    setEditValues((prev) => (prev ? { ...prev, [field]: val } : prev));
    setPatchError(null);
    setPatchSuccess(null);
  };

  const handleSavePatch = async (e: FormEvent) => {
    e.preventDefault();
    if (!selectedDetail || !editValues || savingPatch) return;

    setPatchError(null);
    setPatchSuccess(null);
    const localErrors = validateEditValues(editValues);
    setFieldErrors(localErrors);
    if (Object.keys(localErrors).length > 0) {
      return;
    }

    const approxNum = editValues.approximateAge.trim()
      ? Number(editValues.approximateAge.trim())
      : null;

    const payload: PatientPatchPayload = {
      first_name: editValues.firstName.trim(),
      middle_name: trimOrNull(editValues.middleName),
      last_name: trimOrNull(editValues.lastName),
      date_of_birth: trimOrNull(editValues.dateOfBirth),
      approximate_age: approxNum,
      sex: (editValues.sex || null) as PatientSex | null,
      phone: trimOrNull(editValues.phone),
      mobile_secondary: trimOrNull(editValues.mobileSecondary),
      email: trimOrNull(editValues.email),
      preferred_language: editValues.preferredLanguage,
      address_line: trimOrNull(editValues.addressLine),
      address_line_2: trimOrNull(editValues.addressLine2),
      village: trimOrNull(editValues.village),
      mandal: trimOrNull(editValues.mandal),
      district: trimOrNull(editValues.district),
      state: trimOrNull(editValues.state),
      pin_code: trimOrNull(editValues.pinCode),
      is_assisted_registration: editValues.isAssistedRegistration,
      shared_phone_belongs_to: trimOrNull(editValues.sharedPhoneBelongsTo),
      referral_source_type: (editValues.referralSourceType || null) as ReferralSourceType | null,
      referring_party_name: trimOrNull(editValues.referringPartyName),
      referring_contact: trimOrNull(editValues.referringContact),
      referral_notes: trimOrNull(editValues.referralNotes),
      guardian: editValues.includeGuardian
        ? {
            full_name: editValues.guardianName.trim(),
            relationship: trimOrNull(editValues.guardianRelationship),
            phone: trimOrNull(editValues.guardianPhone),
            is_primary: true,
            is_legal_guardian: editValues.isLegalGuardian,
          }
        : null,
      emergency_contact: editValues.includeEmergencyContact
        ? {
            contact_name: editValues.emergencyName.trim(),
            relationship: trimOrNull(editValues.emergencyRelationship),
            phone: trimOrNull(editValues.emergencyPhone),
            priority_order: 1,
          }
        : null,
    };

    setSavingPatch(true);
    try {
      const response = await patchPatientApi(selectedDetail.id, payload);
      setSelectedDetail(response.data);
      setEditValues(detailToEditValues(response.data));
      setPatchSuccess(
        `Saved demographic updates for ${response.data.uhid} (${response.data.full_name}).`,
      );
      await fetchDirectory();
    } catch (err) {
      const env = err as ApiErrorEnvelope;
      if (env?.error?.field_errors) {
        const mapped: Record<string, string> = {};
        for (const [k, msgs] of Object.entries(env.error.field_errors)) {
          if (Array.isArray(msgs) && msgs.length > 0) {
            mapped[k] = msgs[0];
          }
        }
        setFieldErrors(mapped);
      }
      setPatchError(formatError(err, "Unable to update patient profile."));
    } finally {
      setSavingPatch(false);
    }
  };

  const handleDuplicateLookup = async (e: FormEvent) => {
    e.preventDefault();
    if (!dupName.trim() && !dupPhone.trim() && !dupDob.trim()) {
      setDupError("Provide at least one filter (name, phone, or date of birth).");
      return;
    }
    setDupLoading(true);
    setDupError(null);
    try {
      const res = await getDuplicateCandidatesApi({
        name: dupName,
        phone: dupPhone,
        date_of_birth: dupDob,
      });
      setDupResults(res.data);
    } catch (err) {
      setDupError(formatError(err, "Duplicate candidate lookup failed."));
    } finally {
      setDupLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      {!profileOnly && <Card className="space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-2 border-b border-line pb-3">
          <div>
            <h2 className="text-lg font-bold text-ink flex items-center gap-2">
              <Search className="h-5 w-5 text-primary" aria-hidden="true" />
              <span>
                {language === "te"
                  ? "రోగి డైరెక్టరీ & శోధన (Patient Directory)"
                  : "Patient directory & management"}
              </span>
            </h2>
            <p className="text-sm text-muted">
              Search patients by UHID, name, or optional phone. Open any record to view contacts or update permitted demographics.
            </p>
          </div>
        </div>

        <form onSubmit={handleSearchSubmit} className="grid grid-cols-1 md:grid-cols-4 gap-3 items-end">
          <div className="md:col-span-2 space-y-1">
            <label htmlFor="pat-dir-search" className="block text-xs font-semibold text-ink">
              Search by UHID, name, or phone
            </label>
            <SearchInput
              value={searchInput}
              onChange={setSearchInput}
              placeholder="e.g. NC-2026-000001, Lakshmi, or 98765..."
              ariaLabel="Search patients by UHID, name, or phone"
            />
          </div>
          <div className="space-y-1">
            <label htmlFor="pat-dir-status" className="block text-xs font-semibold text-ink">
              Identity status
            </label>
            <select
              id="pat-dir-status"
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setPage(1);
              }}
              className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
            >
              <option value="">All statuses</option>
              <option value="unverified">Unverified</option>
              <option value="verified">Verified</option>
              <option value="merged">Merged</option>
            </select>
          </div>
          <div className="space-y-1">
            <label htmlFor="pat-dir-ordering" className="block text-xs font-semibold text-ink">
              Sort order
            </label>
            <select
              id="pat-dir-ordering"
              value={ordering}
              onChange={(e) => {
                setOrdering(e.target.value);
                setPage(1);
              }}
              className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
            >
              <option value="-registered_at">Newest registered</option>
              <option value="uhid">UHID (A–Z)</option>
              <option value="first_name">First name (A–Z)</option>
            </select>
          </div>
          <div className="md:col-span-4 flex flex-wrap gap-2">
            <Button type="submit">Search patients</Button>
            <Button type="button" variant="secondary" onClick={handleClearSearch}>
              Reset filters
            </Button>
          </div>
        </form>

        {loadingList ? (
          <LoadingState message="Loading patient directory..." />
        ) : listError ? (
          <ErrorState
            title="Could not load patients"
            message={listError}
            onRetry={() => void fetchDirectory()}
          />
        ) : patients.length === 0 ? (
          <EmptyState
            title="No matching patients found"
            description={
              appliedSearch || statusFilter
                ? "Try broadening your search term or resetting the identity status filter."
                : "Register a patient above to create the first permanent hospital UHID."
            }
          />
        ) : (
          <div className="space-y-3">
            <DataTable
              columns={[
                {
                  key: "uhid",
                  header: "UHID",
                  render: (row) => (
                    <span className="font-mono font-semibold text-ink">{row.uhid}</span>
                  ),
                },
                {
                  key: "name",
                  header: "Patient name",
                  render: (row) => <span className="font-medium">{row.full_name}</span>,
                },
                {
                  key: "age_sex",
                  header: "Age / Sex",
                  render: (row) =>
                    formatAgeLabel(row.approximate_age, row.date_of_birth, row.sex),
                },
                {
                  key: "phone",
                  header: "Phone",
                  render: (row) => row.phone || <span className="text-muted">Not provided</span>,
                },
                {
                  key: "location",
                  header: "Location",
                  render: (row) =>
                    [row.village, row.district].filter(Boolean).join(", ") || "—",
                },
                {
                  key: "status",
                  header: "Status",
                  render: (row) => (
                    <StatusBadge
                      label={row.identity_status}
                      tone={row.identity_status === "verified" ? "ok" : "neutral"}
                    />
                  ),
                },
                {
                  key: "actions",
                  header: "Actions",
                  render: (row) => (
                    <Button
                      type="button"
                      variant="secondary"
                      onClick={() => onOpenProfile ? onOpenProfile(row.id) : void openPatientDetail(row.id)}
                    >
                      View / Edit
                    </Button>
                  ),
                },
              ]}
              rows={patients}
              rowKey={(row) => row.id}
            />

            {pagination && (
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted pt-1">
                <span>
                  Page {pagination.page} of {Math.max(pagination.total_pages, 1)} •{" "}
                  {pagination.count} total patients
                </span>
                <div className="flex items-center gap-2">
                  <Button
                    type="button"
                    variant="secondary"
                    disabled={page <= 1}
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                  >
                    Previous
                  </Button>
                  <Button
                    type="button"
                    variant="secondary"
                    disabled={page >= pagination.total_pages}
                    onClick={() => setPage((p) => p + 1)}
                  >
                    Next
                  </Button>
                </div>
              </div>
            )}
          </div>
        )}
      </Card>}

      {(loadingDetail || detailError || (selectedDetail && editValues)) && (
        <Card className="space-y-4 border-primary/40">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-3">
            <div className="flex items-center gap-2">
              <UserCheck className="h-5 w-5 text-primary" aria-hidden="true" />
              <h3 className="text-base font-bold text-ink">
                {language === "te"
                  ? "రోగి ప్రొఫైల్ & అనుమతించబడిన మార్పులు (Patient profile & updates)"
                  : "Patient profile & permitted demographic updates"}
              </h3>
            </div>
            <Button type="button" variant="secondary" onClick={handleCloseDetail}>
              <X className="h-4 w-4 mr-1" aria-hidden="true" />
              {language === "te" ? "మూసివేయండి (Close)" : "Close profile"}
            </Button>
          </div>

          {loadingDetail ? (
            <LoadingState message="Loading patient profile..." />
          ) : detailError ? (
            <ErrorState title="Could not open profile" message={detailError} />
          ) : (
            selectedDetail &&
            editValues && (
              <div className="space-y-4">
                <PatientIdCard patient={selectedDetail} />
                {selectedDetail.identity_status === "merged" && (
                  <div
                    role="alert"
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-400 bg-amber-50/80 px-4 py-3 text-xs text-amber-950 dark:bg-amber-950/30 dark:text-amber-200"
                  >
                    <span>
                      {language === "te"
                        ? "విలీనం చేయబడిన రికార్డు (చదవడానికి మాత్రమే):"
                        : "Merged patient record (read-only):"}
                      {selectedDetail.merged_into_patient_id
                        ? ` Canonical Patient ID ${selectedDetail.merged_into_patient_id}`
                        : " Linked to surviving canonical patient record."}
                    </span>
                    <StatusBadge label="Merged (read-only)" tone="warn" />
                  </div>
                )}
                <PatientIdentityBanner
                  uhid={selectedDetail.uhid}
                  name={selectedDetail.full_name}
                  ageLabel={formatAgeLabel(
                    selectedDetail.approximate_age,
                    selectedDetail.date_of_birth,
                    selectedDetail.sex,
                  )}
                  allergyNotice="Permanent UHID & UUID are locked server-side. Clinical encounters remain restricted to authorized care team."
                />

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 rounded-lg bg-canvas p-3 text-xs border border-line">
                  <div>
                    <span className="text-muted block">Permanent UHID (immutable)</span>
                    <strong className="font-mono text-sm text-ink">{selectedDetail.uhid}</strong>
                  </div>
                  <div>
                    <span className="text-muted block">Identity status (read-only)</span>
                    <StatusBadge
                      label={selectedDetail.identity_status}
                      tone={selectedDetail.identity_status === "verified" ? "ok" : "neutral"}
                    />
                  </div>
                  <div>
                    <span className="text-muted block">Recorded explicit consents</span>
                    <strong className="text-ink">
                      {selectedDetail.consents.length} recorded
                    </strong>
                  </div>
                </div>

                <section className="rounded-xl border border-line bg-canvas p-4" aria-label="Paper prescription upload">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <h4 className="font-semibold text-ink">Paper prescription</h4>
                      <p className="mt-1 text-sm text-muted">
                        On a later visit, scan or photograph the prescription and attach it to this patient’s previous record.
                      </p>
                    </div>
                    <label className="inline-flex cursor-pointer items-center justify-center rounded-md bg-primary px-4 py-2.5 text-sm font-medium text-primary-foreground hover:opacity-90">
                      <FileUp className="mr-1.5 h-4 w-4" aria-hidden="true" />
                      Upload prescription
                      <input
                        type="file"
                        accept="application/pdf,image/*"
                        className="sr-only"
                        onChange={(event) => handlePaperPrescriptionUpload(event.target.files?.[0] ?? null)}
                      />
                    </label>
                  </div>
                  <p className="mt-3 text-xs text-muted">
                    {uploadedPrescriptionName
                      ? `Attached: ${uploadedPrescriptionName}`
                      : "No paper prescription is attached yet."}
                  </p>
                </section>

                {patchSuccess && (
                  <div
                    role="status"
                    className="flex items-center gap-2 rounded-lg border border-emerald-300 bg-emerald-50 px-4 py-3 text-sm text-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-200"
                  >
                    <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>{patchSuccess}</span>
                  </div>
                )}
                {patchError && <ErrorState title="Update failed" message={patchError} />}

                <form onSubmit={handleSavePatch} className="space-y-4" noValidate>
                  <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                    <FormField
                      id="edit-first-name"
                      label="First name"
                      required
                      error={fieldErrors.first_name}
                    >
                      <input
                        id="edit-first-name"
                        type="text"
                        maxLength={100}
                        value={editValues.firstName}
                        onChange={(e) => updateEditField("firstName", e.target.value)}
                        className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                      />
                    </FormField>
                    <FormField id="edit-middle-name" label="Middle name">
                      <input
                        id="edit-middle-name"
                        type="text"
                        maxLength={100}
                        value={editValues.middleName}
                        onChange={(e) => updateEditField("middleName", e.target.value)}
                        className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                      />
                    </FormField>
                    <FormField id="edit-last-name" label="Last name">
                      <input
                        id="edit-last-name"
                        type="text"
                        maxLength={100}
                        value={editValues.lastName}
                        onChange={(e) => updateEditField("lastName", e.target.value)}
                        className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                      />
                    </FormField>

                    <FormField
                      id="edit-dob"
                      label="Date of birth"
                      error={fieldErrors.date_of_birth}
                    >
                      <input
                        id="edit-dob"
                        type="date"
                        value={editValues.dateOfBirth}
                        onChange={(e) => updateEditField("dateOfBirth", e.target.value)}
                        className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                      />
                    </FormField>
                    <FormField
                      id="edit-approx-age"
                      label="Approximate age (0–130)"
                      error={fieldErrors.approximate_age}
                    >
                      <input
                        id="edit-approx-age"
                        type="number"
                        min={0}
                        max={130}
                        value={editValues.approximateAge}
                        onChange={(e) => updateEditField("approximateAge", e.target.value)}
                        className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                      />
                    </FormField>
                    <FormField id="edit-sex" label="Sex">
                      <select
                        id="edit-sex"
                        value={editValues.sex}
                        onChange={(e) => updateEditField("sex", e.target.value as PatientSex | "")}
                        className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                      >
                        <option value="">Unspecified</option>
                        <option value="female">Female</option>
                        <option value="male">Male</option>
                        <option value="other">Other</option>
                        <option value="unspecified">Prefer not to say</option>
                      </select>
                    </FormField>

                    <FormField
                      id="edit-phone"
                      label="Mobile phone (optional)"
                      error={fieldErrors.phone}
                    >
                      <input
                        id="edit-phone"
                        type="tel"
                        maxLength={20}
                        value={editValues.phone}
                        onChange={(e) => updateEditField("phone", e.target.value)}
                        className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                      />
                    </FormField>
                    <FormField id="edit-email" label="Email (optional)" error={fieldErrors.email}>
                      <input
                        id="edit-email"
                        type="email"
                        maxLength={254}
                        value={editValues.email}
                        onChange={(e) => updateEditField("email", e.target.value)}
                        className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                      />
                    </FormField>
                    <FormField id="edit-lang" label="Preferred language">
                      <select
                        id="edit-lang"
                        value={editValues.preferredLanguage}
                        onChange={(e) =>
                          updateEditField("preferredLanguage", e.target.value as PreferredLanguage)
                        }
                        className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                      >
                        <option value="en">English</option>
                        <option value="te">Telugu (తెలుగు)</option>
                      </select>
                    </FormField>

                    <FormField id="edit-village" label="Village / Locality">
                      <input
                        id="edit-village"
                        type="text"
                        maxLength={120}
                        value={editValues.village}
                        onChange={(e) => updateEditField("village", e.target.value)}
                        className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                      />
                    </FormField>
                    <FormField id="edit-district" label="District">
                      <input
                        id="edit-district"
                        type="text"
                        maxLength={100}
                        value={editValues.district}
                        onChange={(e) => updateEditField("district", e.target.value)}
                        className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                      />
                    </FormField>
                    <FormField id="edit-pin" label="PIN code" error={fieldErrors.pin_code}>
                      <input
                        id="edit-pin"
                        type="text"
                        maxLength={6}
                        value={editValues.pinCode}
                        onChange={(e) => updateEditField("pinCode", e.target.value)}
                        className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                      />
                    </FormField>
                    <FormField id="edit-mandal" label="Mandal / Taluk">
                      <input
                        id="edit-mandal"
                        type="text"
                        maxLength={120}
                        value={editValues.mandal}
                        onChange={(e) => updateEditField("mandal", e.target.value)}
                        className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                      />
                    </FormField>
                    <FormField id="edit-state" label="State">
                      <input
                        id="edit-state"
                        type="text"
                        maxLength={100}
                        value={editValues.state}
                        onChange={(e) => updateEditField("state", e.target.value)}
                        className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                      />
                    </FormField>
                    <FormField id="edit-shared-owner" label="Shared phone owner (optional)">
                      <input
                        id="edit-shared-owner"
                        type="text"
                        maxLength={80}
                        value={editValues.sharedPhoneBelongsTo}
                        onChange={(e) =>
                          updateEditField("sharedPhoneBelongsTo", e.target.value)
                        }
                        className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                      />
                    </FormField>
                    <FormField id="edit-ref-type" label="Referral source">
                      <select
                        id="edit-ref-type"
                        value={editValues.referralSourceType}
                        onChange={(e) =>
                          updateEditField(
                            "referralSourceType",
                            e.target.value as ReferralSourceType | "",
                          )
                        }
                        className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                      >
                        <option value="">Not specified</option>
                        <option value="self">Self / Walk-in</option>
                        <option value="doctor">Referring Doctor</option>
                        <option value="clinic_hospital">Referring Clinic / Hospital</option>
                        <option value="outreach_camp">Rural / Health Camp</option>
                        <option value="government_scheme">Government Scheme / Programme</option>
                        <option value="other">Other</option>
                      </select>
                    </FormField>
                    <FormField id="edit-ref-party" label="Referring doctor / facility">
                      <input
                        id="edit-ref-party"
                        type="text"
                        maxLength={160}
                        value={editValues.referringPartyName}
                        onChange={(e) => updateEditField("referringPartyName", e.target.value)}
                        className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                      />
                    </FormField>
                    <FormField
                      id="edit-ref-contact"
                      label={
                        language === "te"
                          ? "రిఫరల్ ఫోన్ (Referring contact)"
                          : "Referring contact"
                      }
                      error={fieldErrors.referring_contact}
                    >
                      <input
                        id="edit-ref-contact"
                        type="tel"
                        maxLength={20}
                        value={editValues.referringContact}
                        onChange={(e) => updateEditField("referringContact", e.target.value)}
                        className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                      />
                    </FormField>
                    <FormField
                      id="edit-ref-notes"
                      label={
                        language === "te" ? "రిఫరల్ గమనికలు (Referral notes)" : "Referral notes"
                      }
                    >
                      <input
                        id="edit-ref-notes"
                        type="text"
                        maxLength={300}
                        value={editValues.referralNotes}
                        onChange={(e) => updateEditField("referralNotes", e.target.value)}
                        className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                      />
                    </FormField>
                    <div className="md:col-span-3">
                      <label className="grid w-full cursor-pointer grid-cols-[1.25rem_minmax(0,1fr)] items-start gap-3 rounded-xl border border-line bg-canvas px-4 py-3.5 text-sm font-medium text-ink">
                        <input
                          id="edit-assisted-reg"
                          type="checkbox"
                          className="mt-0.5 h-5 w-5 shrink-0 accent-primary"
                          checked={editValues.isAssistedRegistration}
                          onChange={(e) =>
                            updateEditField("isAssistedRegistration", e.target.checked)
                          }
                        />
                        <span className="min-w-0 break-words leading-6">
                          {language === "te"
                            ? "సహాయక నమోదు (స్మార్ట్‌ఫోన్ / ఇమెయిల్ లేదు)"
                            : "Assisted registration (patient has no mobile/smartphone/email)"}
                        </span>
                      </label>
                    </div>
                  </div>

                  <div className="space-y-3 border-t border-line pt-4">
                    <label className="grid w-full cursor-pointer grid-cols-[1.25rem_minmax(0,1fr)] items-start gap-3 rounded-xl border border-line bg-canvas px-4 py-3.5 text-sm font-semibold text-ink">
                      <input
                        type="checkbox"
                        className="mt-0.5 h-5 w-5 shrink-0 accent-primary"
                        checked={editValues.includeGuardian}
                        onChange={(e) => updateEditField("includeGuardian", e.target.checked)}
                      />
                      <span className="min-w-0 break-words leading-6">Active guardian / attendant details</span>
                    </label>
                    {editValues.includeGuardian && (
                      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
                        <FormField
                          id="edit-guardian-name"
                          label="Guardian full name"
                          required
                          error={fieldErrors.guardian_name}
                        >
                          <input
                            id="edit-guardian-name"
                            type="text"
                            maxLength={160}
                            value={editValues.guardianName}
                            onChange={(e) => updateEditField("guardianName", e.target.value)}
                            className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                          />
                        </FormField>
                        <FormField id="edit-guardian-rel" label="Relationship (optional)">
                          <input
                            id="edit-guardian-rel"
                            type="text"
                            maxLength={40}
                            value={editValues.guardianRelationship}
                            onChange={(e) =>
                              updateEditField("guardianRelationship", e.target.value)
                            }
                            className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                          />
                        </FormField>
                        <FormField id="edit-guardian-phone" label="Guardian phone (optional)">
                          <input
                            id="edit-guardian-phone"
                            type="tel"
                            maxLength={20}
                            value={editValues.guardianPhone}
                            onChange={(e) => updateEditField("guardianPhone", e.target.value)}
                            className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                          />
                        </FormField>
                      </div>
                    )}

                    <label className="grid w-full cursor-pointer grid-cols-[1.25rem_minmax(0,1fr)] items-start gap-3 rounded-xl border border-line bg-canvas px-4 py-3.5 text-sm font-semibold text-ink">
                      <input
                        type="checkbox"
                        className="mt-0.5 h-5 w-5 shrink-0 accent-primary"
                        checked={editValues.includeEmergencyContact}
                        onChange={(e) =>
                          updateEditField("includeEmergencyContact", e.target.checked)
                        }
                      />
                      <span className="min-w-0 break-words leading-6">
                        Emergency contact (notification only, never grants consent)
                      </span>
                    </label>
                    {editValues.includeEmergencyContact && (
                      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
                        <FormField
                          id="edit-ec-name"
                          label="Emergency contact name"
                          required
                          error={fieldErrors.emergency_name}
                        >
                          <input
                            id="edit-ec-name"
                            type="text"
                            maxLength={160}
                            value={editValues.emergencyName}
                            onChange={(e) => updateEditField("emergencyName", e.target.value)}
                            className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                          />
                        </FormField>
                        <FormField id="edit-ec-rel" label="Relationship (optional)">
                          <input
                            id="edit-ec-rel"
                            type="text"
                            maxLength={40}
                            value={editValues.emergencyRelationship}
                            onChange={(e) =>
                              updateEditField("emergencyRelationship", e.target.value)
                            }
                            className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                          />
                        </FormField>
                        <FormField id="edit-ec-phone" label="Emergency phone (optional)">
                          <input
                            id="edit-ec-phone"
                            type="tel"
                            maxLength={20}
                            value={editValues.emergencyPhone}
                            onChange={(e) => updateEditField("emergencyPhone", e.target.value)}
                            className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                          />
                        </FormField>
                      </div>
                    )}
                  </div>

                  <div className="flex items-center gap-3 border-t border-line pt-3">
                    <Button
                      type="submit"
                      disabled={savingPatch || selectedDetail.identity_status === "merged"}
                    >
                      {savingPatch
                        ? "Saving changes..."
                        : language === "te"
                          ? "మార్పులను సేవ్ చేయండి (Save changes)"
                          : "Save changes"}
                    </Button>
                    <Button
                      type="button"
                      variant="secondary"
                      onClick={() => {
                        setEditValues(detailToEditValues(selectedDetail));
                        setFieldErrors({});
                        setPatchError(null);
                      }}
                    >
                      Revert edits
                    </Button>
                  </div>
                </form>

                <PatientSubResourcesSection
                  patient={selectedDetail}
                  language={language}
                  onUpdated={() => openPatientDetail(selectedDetail.id)}
                />
                {selectedDetail.identity_status !== "merged" && (
                  <PatientDelegationReviewPanel
                    key={selectedDetail.id}
                    patientId={selectedDetail.id}
                    guardians={selectedDetail.guardians}
                    onUpdated={() => openPatientDetail(selectedDetail.id)}
                  />
                )}
                <PatientCoverageReadOnlyPanel key={selectedDetail.id} patientId={selectedDetail.id} />
              </div>
            )
          )}
        </Card>
      )}

      {!profileOnly && <Card className="hidden space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-3">
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-5 w-5 text-primary" aria-hidden="true" />
            <div>
              <h3 className="text-base font-bold text-ink">
                Advisory duplicate candidate lookup
              </h3>
              <p className="text-xs text-muted">
                Check potential matching records before registration or update. Advisory only — never performs automatic merges.
              </p>
            </div>
          </div>
          <StatusBadge label="Advisory only" tone="warn" />
        </div>

        <form onSubmit={handleDuplicateLookup} className="grid grid-cols-1 md:grid-cols-4 gap-3 items-end">
          <FormField id="dup-name" label="Patient name">
            <input
              id="dup-name"
              type="text"
              value={dupName}
              onChange={(e) => setDupName(e.target.value)}
              placeholder="e.g. Kiran Rao"
              className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
            />
          </FormField>
          <FormField id="dup-phone" label="Phone">
            <input
              id="dup-phone"
              type="tel"
              value={dupPhone}
              onChange={(e) => setDupPhone(e.target.value)}
              placeholder="e.g. 9876543210"
              className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
            />
          </FormField>
          <FormField id="dup-dob" label="Date of birth">
            <input
              id="dup-dob"
              type="date"
              value={dupDob}
              onChange={(e) => setDupDob(e.target.value)}
              className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
            />
          </FormField>
          <div className="pb-0.5">
            <Button type="submit" variant="secondary" disabled={dupLoading}>
              {dupLoading ? "Checking..." : "Check duplicates"}
            </Button>
          </div>
        </form>

        {dupError && <ErrorState title="Duplicate lookup failed" message={dupError} />}
        {dupLoading && <LoadingState message="Checking potential duplicate candidates..." />}
        {dupResults && dupResults.length === 0 && !dupLoading && (
          <EmptyState
            title="No advisory duplicates found"
            description="No active patient records matched the supplied duplicate criteria."
          />
        )}
        {dupResults && dupResults.length > 0 && !dupLoading && (
          <div className="space-y-2">
            <div className="flex items-center gap-2 text-xs font-semibold text-amber-800 dark:text-amber-300">
              <AlertTriangle className="h-4 w-4" aria-hidden="true" />
              <span>Advisory potential matches (manual verification required)</span>
            </div>
            <ul className="space-y-2 text-sm">
              {dupResults.map((cand) => (
                <li
                  key={cand.patient_id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line bg-canvas px-3 py-2"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono font-semibold text-ink">{cand.uhid}</span>
                    <span className="font-medium text-ink">{cand.full_name}</span>
                    {cand.phone_masked && (
                      <span className="text-xs text-muted">({cand.phone_masked})</span>
                    )}
                    <StatusBadge label={`Score ${cand.match_score}`} tone="warn" />
                  </div>
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() => void openPatientDetail(cand.patient_id)}
                  >
                    Inspect record
                  </Button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </Card>}
    </div>
  );
}
