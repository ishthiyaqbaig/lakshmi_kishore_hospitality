import { useCallback, useEffect, useState, type FormEvent } from "react";
import { ArrowLeft, Download, FileUp, ShieldCheck, UserCheck } from "lucide-react";

import {
  ConfirmDialog,
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiRequest } from "@/lib/api/client";

import {
  approveLeaveRecord,
  createCredential,
  createEmergencyContact,
  createLeaveRecord,
  createPerformanceReview,
  createQualification,
  createTrainingRecord,
  downloadEmployeeDocument,
  extractHrError,
  fetchCredentials,
  fetchEmergencyContacts,
  fetchEmployeeDetail,
  fetchEmployeeDocuments,
  fetchLeaveRecords,
  fetchLifecycleEvents,
  fetchPerformanceReviews,
  fetchQualifications,
  fetchTrainingRecords,
  transitionLifecycle,
  rejectLeaveRecord,
  updateEmployee,
  uploadEmployeeDocument,
  verifyCredential,
} from "./api";
import {
  HR_INPUT_CLASS,
  type HrCredential,
  HrDepartment,
  HrDesignation,
  HrEmergencyContact,
  HrEmployeeDetail,
  HrEmployeeDocument,
  HrEmploymentType,
  HrLeaveRecord,
  HrLifecycleEvent,
  HrPerformanceReview,
  HrQualification,
  HrTrainingRecord,
} from "./types";

type ProfileSection =
  | "profile"
  | "lifecycle"
  | "documents"
  | "credentials"
  | "leave"
  | "training"
  | "contacts";

export function EmployeeProfilePanel({
  employeeId,
  departments,
  designations,
  employmentTypes,
  onBack,
  onUpdated,
}: {
  employeeId: string;
  departments: HrDepartment[];
  designations: HrDesignation[];
  employmentTypes: HrEmploymentType[];
  onBack: () => void;
  onUpdated: () => void;
}) {
  const [section, setSection] = useState<ProfileSection>("profile");
  const [employee, setEmployee] = useState<HrEmployeeDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  const [lifecycleEvents, setLifecycleEvents] = useState<HrLifecycleEvent[]>([]);
  const [documents, setDocuments] = useState<HrEmployeeDocument[]>([]);
  const [qualifications, setQualifications] = useState<HrQualification[]>([]);
  const [credentials, setCredentials] = useState<HrCredential[]>([]);
  const [leaveRecords, setLeaveRecords] = useState<HrLeaveRecord[]>([]);
  const [trainings, setTrainings] = useState<HrTrainingRecord[]>([]);
  const [reviews, setReviews] = useState<HrPerformanceReview[]>([]);
  const [contacts, setContacts] = useState<HrEmergencyContact[]>([]);

  // Edit profile state
  const [editPhone, setEditPhone] = useState("");
  const [editEmail, setEditEmail] = useState("");
  const [editUserId, setEditUserId] = useState("");
  const [editDoctorId, setEditDoctorId] = useState("");
  const [savingProfile, setSavingProfile] = useState(false);

  // Lifecycle transition state
  const [lcEventType, setLcEventType] = useState("department_transfer");
  const [lcEffectiveDate, setLcEffectiveDate] = useState(
    new Date().toISOString().slice(0, 10),
  );
  const [lcDepartment, setLcDepartment] = useState("");
  const [lcDesignation, setLcDesignation] = useState("");
  const [lcReason, setLcReason] = useState("");
  const [confirmLifecycleOpen, setConfirmLifecycleOpen] = useState(false);

  // Document upload state
  const [docTitle, setDocTitle] = useState("");
  const [docType, setDocType] = useState("identity");
  const [docConfidential, setDocConfidential] = useState(true);
  const [docReplacesId, setDocReplacesId] = useState("");
  const [docFile, setDocFile] = useState<File | null>(null);

  // Qualification / Credential state
  const [qualDegree, setQualDegree] = useState("");
  const [qualInstitution, setQualInstitution] = useState("");
  const [qualYear, setQualYear] = useState("");
  const [credName, setCredName] = useState("");
  const [credRegNo, setCredRegNo] = useState("");
  const [credAuthority, setCredAuthority] = useState("");
  const [credExpiry, setCredExpiry] = useState("");

  // Leave / Training / Performance / Contact states
  const [leaveType, setLeaveType] = useState("casual");
  const [leaveStart, setLeaveStart] = useState("");
  const [leaveEnd, setLeaveEnd] = useState("");
  const [leaveDays, setLeaveDays] = useState("1.0");
  const [leaveReason, setLeaveReason] = useState("");
  const [doctorOptions, setDoctorOptions] = useState<Array<{ id: string; full_name?: string; registration_number?: string }>>([]);

  const [trProgram, setTrProgram] = useState("");
  const [trStart, setTrStart] = useState("");
  const [trStatus, setTrStatus] = useState("completed");

  const [perfPeriod, setPerfPeriod] = useState("");
  const [perfDate, setPerfDate] = useState("");
  const [perfRating, setPerfRating] = useState("4");
  const [perfSummary, setPerfSummary] = useState("");

  const [ecName, setEcName] = useState("");
  const [ecRelation, setEcRelation] = useState("");
  const [ecPhone, setEcPhone] = useState("");
  const [ecPrimary, setEcPrimary] = useState(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [emp, lc, docs, quals, creds, leaves, trs, revs, ecs] = await Promise.all([
        fetchEmployeeDetail(employeeId),
        fetchLifecycleEvents(employeeId),
        fetchEmployeeDocuments(employeeId),
        fetchQualifications(employeeId),
        fetchCredentials(employeeId),
        fetchLeaveRecords(employeeId),
        fetchTrainingRecords(employeeId),
        fetchPerformanceReviews(employeeId),
        fetchEmergencyContacts(employeeId),
      ]);
      setEmployee(emp);
      setEditPhone(emp.phone || "");
      setEditEmail(emp.work_email || "");
      setEditUserId(emp.user || "");
      setEditDoctorId(emp.doctor_profile_id || "");
      setLcDepartment(emp.department);
      setLcDesignation(emp.designation);
      setLifecycleEvents(lc);
      setDocuments(docs);
      setQualifications(quals);
      setCredentials(creds);
      setLeaveRecords(leaves);
      setTrainings(trs);
      setReviews(revs);
      setContacts(ecs);
      apiRequest<Array<{ id: string; full_name?: string; registration_number?: string }>>(
        "/appointments/doctors/?page_size=100",
      )
        .then((res: { data?: Array<{ id: string; full_name?: string; registration_number?: string }> }) =>
          setDoctorOptions(Array.isArray(res.data) ? res.data : []),
        )
        .catch(() => setDoctorOptions([]));
    } catch (err) {
      setError(extractHrError(err));
    } finally {
      setLoading(false);
    }
  }, [employeeId]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleSaveProfile = async (e: FormEvent) => {
    e.preventDefault();
    if (!employee) return;
    setSavingProfile(true);
    setError(null);
    setFeedback(null);
    try {
      await updateEmployee(employee.id, {
        phone: editPhone.trim(),
        work_email: editEmail.trim(),
        user: editUserId.trim() || null,
        doctor_profile_id: editDoctorId.trim() || null,
      });
      setFeedback("Employee profile updated.");
      await loadAll();
      onUpdated();
    } catch (err) {
      setError(extractHrError(err));
    } finally {
      setSavingProfile(false);
    }
  };

  const handleLifecycleSubmit = async () => {
    if (!employee) return;
    setConfirmLifecycleOpen(false);
    setError(null);
    setFeedback(null);
    try {
      await transitionLifecycle(employee.id, {
        event_type: lcEventType,
        effective_date: lcEffectiveDate,
        to_department: lcEventType === "department_transfer" ? lcDepartment : undefined,
        to_designation: lcEventType === "designation_change" ? lcDesignation : undefined,
        reason: lcReason.trim(),
      });
      setLcReason("");
      setFeedback("Lifecycle event recorded.");
      await loadAll();
      onUpdated();
    } catch (err) {
      setError(extractHrError(err));
    }
  };

  const handleUploadDocument = async (e: FormEvent) => {
    e.preventDefault();
    if (!employee || !docFile) {
      setError("Please select a document file to upload.");
      return;
    }
    setError(null);
    setFeedback(null);
    try {
      const formData = new FormData();
      formData.append("file", docFile);
      formData.append("document_type", docType);
      formData.append("title", docTitle.trim() || docFile.name);
      formData.append("is_confidential", String(docConfidential));
      if (docReplacesId) formData.append("replaces_document", docReplacesId);
      await uploadEmployeeDocument(employee.id, formData);
      setDocTitle("");
      setDocFile(null);
      setDocReplacesId("");
      setFeedback("Document uploaded securely.");
      await loadAll();
    } catch (err) {
      setError(extractHrError(err));
    }
  };

  const handleAddQualification = async (e: FormEvent) => {
    e.preventDefault();
    if (!employee) return;
    setError(null);
    try {
      await createQualification(employee.id, {
        qualification_type: "educational",
        degree_or_certificate: qualDegree.trim(),
        institution: qualInstitution.trim(),
        year_completed: qualYear ? Number(qualYear) : null,
      });
      setQualDegree("");
      setQualInstitution("");
      setQualYear("");
      setFeedback("Qualification added.");
      await loadAll();
    } catch (err) {
      setError(extractHrError(err));
    }
  };

  const handleAddCredential = async (e: FormEvent) => {
    e.preventDefault();
    if (!employee) return;
    setError(null);
    try {
      await createCredential(employee.id, {
        credential_name: credName.trim(),
        registration_number: credRegNo.trim(),
        issuing_authority: credAuthority.trim(),
        expiry_date: credExpiry || null,
      });
      setCredName("");
      setCredRegNo("");
      setCredAuthority("");
      setCredExpiry("");
      setFeedback("Professional credential added.");
      await loadAll();
    } catch (err) {
      setError(extractHrError(err));
    }
  };

  const handleVerifyCredential = async (credId: string, status: string) => {
    setError(null);
    try {
      await verifyCredential(credId, status);
      setFeedback(`Credential marked ${status}.`);
      await loadAll();
      onUpdated();
    } catch (err) {
      setError(extractHrError(err));
    }
  };

  const handleAddLeave = async (e: FormEvent) => {
    e.preventDefault();
    if (!employee) return;
    setError(null);
    try {
      await createLeaveRecord(employee.id, {
        leave_type: leaveType,
        start_date: leaveStart,
        end_date: leaveEnd,
        days_count: leaveDays,
        reason: leaveReason.trim(),
      });
      setLeaveStart("");
      setLeaveEnd("");
      setLeaveReason("");
      setFeedback("Leave record saved.");
      await loadAll();
    } catch (err) {
      setError(extractHrError(err));
    }
  };

  const handleAddTraining = async (e: FormEvent) => {
    e.preventDefault();
    if (!employee) return;
    setError(null);
    try {
      await createTrainingRecord(employee.id, {
        program_name: trProgram.trim(),
        start_date: trStart,
        status: trStatus,
      });
      setTrProgram("");
      setTrStart("");
      setFeedback("Training record added.");
      await loadAll();
    } catch (err) {
      setError(extractHrError(err));
    }
  };

  const handleAddReview = async (e: FormEvent) => {
    e.preventDefault();
    if (!employee) return;
    setError(null);
    try {
      await createPerformanceReview(employee.id, {
        review_period: perfPeriod.trim(),
        review_date: perfDate,
        rating: Number(perfRating),
        summary: perfSummary.trim(),
      });
      setPerfPeriod("");
      setPerfDate("");
      setPerfSummary("");
      setFeedback("Performance review recorded.");
      await loadAll();
    } catch (err) {
      setError(extractHrError(err));
    }
  };

  const handleAddContact = async (e: FormEvent) => {
    e.preventDefault();
    if (!employee) return;
    setError(null);
    try {
      await createEmergencyContact(employee.id, {
        contact_name: ecName.trim(),
        relationship: ecRelation.trim(),
        phone: ecPhone.trim(),
        is_primary: ecPrimary,
      });
      setEcName("");
      setEcRelation("");
      setEcPhone("");
      setEcPrimary(false);
      setFeedback("Emergency contact saved.");
      await loadAll();
    } catch (err) {
      setError(extractHrError(err));
    }
  };

  if (loading) return <LoadingState message="Loading employee profile..." />;
  if (error && !employee) return <ErrorState message={error} onRetry={loadAll} />;
  if (!employee) return null;

  const sections: Array<{ id: ProfileSection; label: string }> = [
    { id: "profile", label: "Profile & IAM" },
    { id: "lifecycle", label: `Lifecycle (${lifecycleEvents.length})` },
    { id: "documents", label: `Documents (${documents.length})` },
    { id: "credentials", label: `Credentials (${credentials.length})` },
    { id: "leave", label: `Leave (${leaveRecords.length})` },
    { id: "training", label: `Training & Perf` },
    { id: "contacts", label: `Emergency (${contacts.length})` },
  ];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <Button type="button" variant="secondary" onClick={onBack}>
            <ArrowLeft className="mr-1.5 h-4 w-4" aria-hidden="true" />
            Back to Directory
          </Button>
          <div>
            <h2 className="text-lg font-semibold text-ink">
              {employee.full_name} ({employee.employee_code})
            </h2>
            <p className="text-xs text-muted">
              {employee.designation_name} • {employee.department_name} •{" "}
              {employee.employment_type_name}
            </p>
          </div>
        </div>
        <StatusBadge
          label={employee.employment_status}
          tone={employee.is_active ? "ok" : "warn"}
        />
      </div>

      {error && <ErrorState message={error} />}
      {feedback && (
        <Card className="border-emerald-300 bg-emerald-50 text-sm text-emerald-900">
          {feedback}
        </Card>
      )}

      <div className="flex flex-wrap gap-2">
        {sections.map((s) => (
          <Button
            key={s.id}
            type="button"
            variant={section === s.id ? "default" : "secondary"}
            onClick={() => setSection(s.id)}
          >
            {s.label}
          </Button>
        ))}
      </div>

      {section === "profile" && (
        <Card className="space-y-4">
          <div className="grid grid-cols-1 gap-4 text-sm md:grid-cols-3">
            <div>
              <span className="text-muted">Joining Date:</span>{" "}
              <strong>{employee.joining_date}</strong>
            </div>
            <div>
              <span className="text-muted">IAM User:</span>{" "}
              <strong>{employee.user_username ?? "Not linked"}</strong>
            </div>
            <div>
              <span className="text-muted">Employment Type:</span>{" "}
              <strong>
                {employmentTypes.find((t) => t.id === employee.employment_type)?.name ??
                  employee.employment_type_name}
              </strong>
            </div>
            {employee.pan_number && (
              <div>
                <span className="text-muted">PAN (Confidential):</span>{" "}
                <strong>{employee.pan_number}</strong>
              </div>
            )}
          </div>

          <form onSubmit={handleSaveProfile} className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium text-muted" htmlFor="hr-edit-phone">
                Phone
              </label>
              <input
                className={HR_INPUT_CLASS}
                id="hr-edit-phone"
                value={editPhone}
                onChange={(e) => setEditPhone(e.target.value)}
                required
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-muted" htmlFor="hr-edit-email">
                Work Email
              </label>
              <input
                className={HR_INPUT_CLASS}
                id="hr-edit-email"
                type="email"
                value={editEmail}
                onChange={(e) => setEditEmail(e.target.value)}
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-muted" htmlFor="hr-edit-user">
                Linked IAM User UUID (optional)
              </label>
              <input
                className={HR_INPUT_CLASS}
                id="hr-edit-user"
                value={editUserId}
                onChange={(e) => setEditUserId(e.target.value)}
                placeholder="UUID of existing iam.User"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-muted" htmlFor="hr-edit-doctor">
                Linked DoctorProfile (optional)
              </label>
              {doctorOptions.length > 0 && (
                <select
                  className={`${HR_INPUT_CLASS} mb-1`}
                  aria-label="Select DoctorProfile"
                  value={editDoctorId}
                  onChange={(e) => setEditDoctorId(e.target.value)}
                >
                  <option value="">-- Unlinked / Custom UUID --</option>
                  {doctorOptions.map((doc) => (
                    <option key={doc.id} value={doc.id}>
                      {doc.full_name || doc.id} {doc.registration_number ? `(${doc.registration_number})` : ""}
                    </option>
                  ))}
                </select>
              )}
              <input
                className={HR_INPUT_CLASS}
                id="hr-edit-doctor"
                value={editDoctorId}
                onChange={(e) => setEditDoctorId(e.target.value)}
                placeholder="UUID of appointments.DoctorProfile"
              />
            </div>
            <div className="md:col-span-2">
              <Button type="submit" disabled={savingProfile}>
                <UserCheck className="mr-1.5 h-4 w-4" aria-hidden="true" />
                {savingProfile ? "Saving..." : "Save Profile Changes"}
              </Button>
            </div>
          </form>
        </Card>
      )}

      {section === "lifecycle" && (
        <div className="space-y-4">
          <Card className="space-y-3">
            <h3 className="text-sm font-semibold text-ink">Record Lifecycle Transition</h3>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
              <select
                className={HR_INPUT_CLASS}
                aria-label="Lifecycle Event Type"
                value={lcEventType}
                onChange={(e) => setLcEventType(e.target.value)}
              >
                <option value="department_transfer">Department Transfer</option>
                <option value="designation_change">Designation Change</option>
                <option value="resignation">Resignation</option>
                <option value="termination">Termination</option>
                <option value="retirement">Retirement</option>
                <option value="deactivation">Deactivate</option>
                <option value="reactivation">Reactivate</option>
              </select>
              <input
                className={HR_INPUT_CLASS}
                aria-label="Effective Date"
                type="date"
                value={lcEffectiveDate}
                onChange={(e) => setLcEffectiveDate(e.target.value)}
              />
              {lcEventType === "department_transfer" && (
                <select
                  className={HR_INPUT_CLASS}
                  aria-label="Target Department"
                  value={lcDepartment}
                  onChange={(e) => setLcDepartment(e.target.value)}
                >
                  {departments.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.code} - {d.name}
                    </option>
                  ))}
                </select>
              )}
              {lcEventType === "designation_change" && (
                <select
                  className={HR_INPUT_CLASS}
                  aria-label="Target Designation"
                  value={lcDesignation}
                  onChange={(e) => setLcDesignation(e.target.value)}
                >
                  {designations.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.code} - {d.name}
                    </option>
                  ))}
                </select>
              )}
              <input
                className={HR_INPUT_CLASS}
                aria-label="Reason"
                placeholder="Reason / remarks"
                value={lcReason}
                onChange={(e) => setLcReason(e.target.value)}
              />
            </div>
            <Button type="button" onClick={() => setConfirmLifecycleOpen(true)}>
              Apply Lifecycle Change
            </Button>
          </Card>

          <ConfirmDialog
            open={confirmLifecycleOpen}
            title="Confirm Employee Lifecycle Change"
            message={`Apply ${lcEventType.replace("_", " ")} effective ${lcEffectiveDate}? This is audited and preserved in lifecycle history.`}
            confirmLabel="Confirm Transition"
            onConfirm={handleLifecycleSubmit}
            onCancel={() => setConfirmLifecycleOpen(false)}
          />

          <Card className="space-y-2">
            <h3 className="text-sm font-semibold text-ink">Immutable Lifecycle History</h3>
            {lifecycleEvents.length === 0 ? (
              <EmptyState title="No history" description="No lifecycle events recorded yet." />
            ) : (
              <ul className="divide-y divide-border text-sm">
                {lifecycleEvents.map((ev) => (
                  <li key={ev.id} className="flex flex-wrap items-center justify-between py-2">
                    <div>
                      <span className="font-medium capitalize">
                        {ev.event_type.replaceAll("_", " ")}
                      </span>{" "}
                      <span className="text-xs text-muted">({ev.effective_date})</span>
                      {ev.reason && <p className="text-xs text-muted">{ev.reason}</p>}
                    </div>
                    <div className="text-xs text-muted">
                      {ev.from_department_name && ev.to_department_name
                        ? `${ev.from_department_name} → ${ev.to_department_name}`
                        : ev.to_status || ev.from_status}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      )}

      {section === "documents" && (
        <div className="space-y-4">
          <Card>
            <form onSubmit={handleUploadDocument} className="grid grid-cols-1 gap-3 md:grid-cols-4">
              <input
                className={HR_INPUT_CLASS}
                aria-label="Document Title"
                placeholder="Document title"
                value={docTitle}
                onChange={(e) => setDocTitle(e.target.value)}
                required
              />
              <select
                className={HR_INPUT_CLASS}
                aria-label="Document Classification"
                value={docType}
                onChange={(e) => setDocType(e.target.value)}
              >
                <option value="identity">Identity Proof</option>
                <option value="qualification">Qualification</option>
                <option value="registration_license">Registration / License</option>
                <option value="offer_letter">Offer Letter</option>
                <option value="contract">Contract</option>
                <option value="other">Other</option>
              </select>
              <select
                className={HR_INPUT_CLASS}
                aria-label="Replace Existing Document"
                value={docReplacesId}
                onChange={(e) => setDocReplacesId(e.target.value)}
              >
                <option value="">New document (v1)</option>
                {documents
                  .filter((d) => d.is_latest)
                  .map((d) => (
                    <option key={d.id} value={d.id}>
                      Replace: {d.title} (v{d.version})
                    </option>
                  ))}
              </select>
              <input
                aria-label="Document File"
                type="file"
                accept=".pdf,.png,.jpg,.jpeg,.docx"
                onChange={(e) => setDocFile(e.target.files?.[0] ?? null)}
                className="text-xs"
              />
              <label className="flex items-center gap-2 text-xs text-ink">
                <input
                  type="checkbox"
                  checked={docConfidential}
                  onChange={(e) => setDocConfidential(e.target.checked)}
                />
                Confidential (restricted access)
              </label>
              <div>
                <Button type="submit">
                  <FileUp className="mr-1.5 h-4 w-4" aria-hidden="true" />
                  Upload Document
                </Button>
              </div>
            </form>
          </Card>

          <Card>
            {documents.length === 0 ? (
              <EmptyState title="No documents" description="No documents uploaded for this employee." />
            ) : (
              <ul className="divide-y divide-border text-sm">
                {documents.map((doc) => (
                  <li key={doc.id} className="flex flex-wrap items-center justify-between py-2">
                    <div>
                      <span className="font-medium">{doc.title}</span>{" "}
                      <span className="text-xs text-muted">
                        (v{doc.version} • {doc.document_type} • {doc.original_filename})
                      </span>
                    </div>
                    <div className="flex items-center gap-2">
                      <StatusBadge
                        label={doc.is_latest ? "Latest" : "Archived"}
                        tone={doc.is_latest ? "ok" : "neutral"}
                      />
                      <Button
                        type="button"
                        variant="secondary"
                        onClick={() => downloadEmployeeDocument(doc.id, doc.original_filename)}
                      >
                        <Download className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                        Download
                      </Button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      )}

      {section === "credentials" && (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <Card className="space-y-3">
            <h3 className="text-sm font-semibold text-ink">Qualifications</h3>
            <form onSubmit={handleAddQualification} className="space-y-2">
              <input
                className={HR_INPUT_CLASS}
                placeholder="Degree / Certificate (e.g. MBBS, B.Sc Nursing)"
                value={qualDegree}
                onChange={(e) => setQualDegree(e.target.value)}
                required
              />
              <div className="flex gap-2">
                <input
                  className={HR_INPUT_CLASS}
                  placeholder="Institution"
                  value={qualInstitution}
                  onChange={(e) => setQualInstitution(e.target.value)}
                  required
                />
                <input
                  type="number"
                  placeholder="Year"
                  value={qualYear}
                  onChange={(e) => setQualYear(e.target.value)}
                  className={`${HR_INPUT_CLASS} w-24`}
                />
              </div>
              <Button type="submit">Add Qualification</Button>
            </form>
            <ul className="divide-y divide-border text-sm">
              {qualifications.map((q) => (
                <li key={q.id} className="py-2">
                  <div className="font-medium">{q.degree_or_certificate}</div>
                  <div className="text-xs text-muted">
                    {q.institution} {q.year_completed ? `(${q.year_completed})` : ""}
                  </div>
                </li>
              ))}
            </ul>
          </Card>

          <Card className="space-y-3">
            <h3 className="text-sm font-semibold text-ink">Professional Registrations</h3>
            <form onSubmit={handleAddCredential} className="space-y-2">
              <input
                className={HR_INPUT_CLASS}
                placeholder="Registration Name (e.g. APMC Registration)"
                value={credName}
                onChange={(e) => setCredName(e.target.value)}
                required
              />
              <div className="grid grid-cols-2 gap-2">
                <input
                  className={HR_INPUT_CLASS}
                  placeholder="Registration Number"
                  value={credRegNo}
                  onChange={(e) => setCredRegNo(e.target.value)}
                  required
                />
                <input
                  className={HR_INPUT_CLASS}
                  placeholder="Issuing Authority"
                  value={credAuthority}
                  onChange={(e) => setCredAuthority(e.target.value)}
                  required
                />
              </div>
              <input
                className={HR_INPUT_CLASS}
                aria-label="Credential Expiry Date"
                type="date"
                value={credExpiry}
                onChange={(e) => setCredExpiry(e.target.value)}
              />
              <Button type="submit">Add Credential</Button>
            </form>
            <ul className="divide-y divide-border text-sm">
              {credentials.map((c) => (
                <li key={c.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                  <div>
                    <div className="font-medium">
                      {c.credential_name} ({c.registration_number})
                    </div>
                    <div className="text-xs text-muted">
                      {c.issuing_authority} • Expiry: {c.expiry_date ?? "N/A"}
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <StatusBadge
                      label={c.verification_status}
                      tone={c.verification_status === "verified" ? "ok" : "warn"}
                    />
                    {c.verification_status !== "verified" && (
                      <Button
                        type="button"
                        variant="secondary"
                        onClick={() => handleVerifyCredential(c.id, "verified")}
                      >
                        <ShieldCheck className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                        Verify
                      </Button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          </Card>
        </div>
      )}

      {section === "leave" && (
        <Card className="space-y-4">
          <p className="text-xs text-muted">
            HR Leave Records coordinate with Attendance &amp; Shift (FR-ATT) without duplicating leave approval workflows.
          </p>
          <form onSubmit={handleAddLeave} className="grid grid-cols-1 gap-2 md:grid-cols-5">
            <select
              className={HR_INPUT_CLASS}
              value={leaveType}
              onChange={(e) => setLeaveType(e.target.value)}
            >
              <option value="casual">Casual Leave</option>
              <option value="sick">Sick Leave</option>
              <option value="earned">Earned Leave</option>
              <option value="unpaid">Unpaid</option>
            </select>
            <input
              className={HR_INPUT_CLASS}
              aria-label="Leave Start Date"
              type="date"
              value={leaveStart}
              onChange={(e) => setLeaveStart(e.target.value)}
              required
            />
            <input
              className={HR_INPUT_CLASS}
              aria-label="Leave End Date"
              type="date"
              value={leaveEnd}
              onChange={(e) => setLeaveEnd(e.target.value)}
              required
            />
            <input
              className={HR_INPUT_CLASS}
              aria-label="Days Count"
              type="number"
              step="0.5"
              value={leaveDays}
              onChange={(e) => setLeaveDays(e.target.value)}
              required
            />
            <input
              className={HR_INPUT_CLASS}
              aria-label="Leave Reason"
              placeholder="Reason"
              value={leaveReason}
              onChange={(e) => setLeaveReason(e.target.value)}
            />
            <Button type="submit">Record Leave</Button>
          </form>
          {leaveRecords.length === 0 ? (
            <EmptyState title="No leave records" description="No leave history recorded." />
          ) : (
            <ul className="divide-y divide-border text-sm">
              {leaveRecords.map((l) => (
                <li key={l.id} className="flex items-center justify-between py-2">
                  <div>
                    <span className="font-medium capitalize">{l.leave_type}</span> ({l.start_date} to{" "}
                    {l.end_date} • {l.days_count}d)
                    {l.reason && <span className="ml-2 text-xs text-muted">{l.reason}</span>}
                  </div>
                  <div className="flex items-center gap-2">
                    <StatusBadge label={l.status} />
                    {l.status === "recorded" && (
                      <>
                        {l.can_approve && <Button
                          type="button"
                          variant="secondary"
                          className="px-2 py-0.5 text-xs"
                          onClick={async () => {
                            try {
                              await approveLeaveRecord(l.id);
                              setFeedback("Leave record approved.");
                              await loadAll();
                            } catch (err) {
                              setError(extractHrError(err));
                            }
                          }}
                        >
                          Approve
                        </Button>}
                        {l.can_reject && <Button
                          type="button"
                          variant="secondary"
                          className="px-2 py-0.5 text-xs"
                          onClick={async () => {
                            try {
                              const reason = window.prompt("Reason for rejecting this leave request")?.trim();
                              if (!reason) return;
                              await rejectLeaveRecord(l.id, reason);
                              setFeedback("Leave record rejected.");
                              await loadAll();
                            } catch (err) {
                              setError(extractHrError(err));
                            }
                          }}
                        >
                          Reject
                        </Button>}
                      </>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}

      {section === "training" && (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <Card className="space-y-3">
            <h3 className="text-sm font-semibold text-ink">Training Records</h3>
            <form onSubmit={handleAddTraining} className="space-y-2">
              <input
                className={HR_INPUT_CLASS}
                placeholder="Training Program Name"
                value={trProgram}
                onChange={(e) => setTrProgram(e.target.value)}
                required
              />
              <div className="flex gap-2">
                <input
                  className={HR_INPUT_CLASS}
                  type="date"
                  value={trStart}
                  onChange={(e) => setTrStart(e.target.value)}
                  required
                />
                <select
                  className={HR_INPUT_CLASS}
                  value={trStatus}
                  onChange={(e) => setTrStatus(e.target.value)}
                >
                  <option value="scheduled">Scheduled</option>
                  <option value="in_progress">In Progress</option>
                  <option value="completed">Completed</option>
                </select>
              </div>
              <Button type="submit">Add Training</Button>
            </form>
            <ul className="divide-y divide-border text-sm">
              {trainings.map((tr) => (
                <li key={tr.id} className="flex items-center justify-between py-2">
                  <div>
                    <div className="font-medium">{tr.program_name}</div>
                    <div className="text-xs text-muted">{tr.start_date}</div>
                  </div>
                  <StatusBadge label={tr.status} />
                </li>
              ))}
            </ul>
          </Card>

          <Card className="space-y-3">
            <h3 className="text-sm font-semibold text-ink">Performance Reviews</h3>
            <form onSubmit={handleAddReview} className="space-y-2">
              <div className="grid grid-cols-3 gap-2">
                <input
                  className={HR_INPUT_CLASS}
                  placeholder="Period (e.g. 2026-H1)"
                  value={perfPeriod}
                  onChange={(e) => setPerfPeriod(e.target.value)}
                  required
                />
                <input
                  className={HR_INPUT_CLASS}
                  type="date"
                  value={perfDate}
                  onChange={(e) => setPerfDate(e.target.value)}
                  required
                />
                <select
                  className={HR_INPUT_CLASS}
                  value={perfRating}
                  onChange={(e) => setPerfRating(e.target.value)}
                >
                  <option value="5">5 - Outstanding</option>
                  <option value="4">4 - Exceeds</option>
                  <option value="3">3 - Meets</option>
                  <option value="2">2 - Needs Dev</option>
                  <option value="1">1 - Unsatisfactory</option>
                </select>
              </div>
              <input
                className={HR_INPUT_CLASS}
                placeholder="Review summary"
                value={perfSummary}
                onChange={(e) => setPerfSummary(e.target.value)}
                required
              />
              <Button type="submit">Add Review</Button>
            </form>
            <ul className="divide-y divide-border text-sm">
              {reviews.map((r) => (
                <li key={r.id} className="py-2">
                  <div className="flex items-center justify-between font-medium">
                    <span>
                      {r.review_period} ({r.review_date})
                    </span>
                    <span>Rating: {r.rating ?? "N/A"}/5</span>
                  </div>
                  <p className="text-xs text-muted">{r.summary}</p>
                </li>
              ))}
            </ul>
          </Card>
        </div>
      )}

      {section === "contacts" && (
        <Card className="space-y-3">
          <form onSubmit={handleAddContact} className="grid grid-cols-1 gap-2 md:grid-cols-4">
            <input
              className={HR_INPUT_CLASS}
              placeholder="Contact Name"
              value={ecName}
              onChange={(e) => setEcName(e.target.value)}
              required
            />
            <input
              className={HR_INPUT_CLASS}
              placeholder="Relationship"
              value={ecRelation}
              onChange={(e) => setEcRelation(e.target.value)}
              required
            />
            <input
              className={HR_INPUT_CLASS}
              placeholder="Phone"
              value={ecPhone}
              onChange={(e) => setEcPhone(e.target.value)}
              required
            />
            <div className="flex items-center gap-2">
              <label className="flex items-center gap-1.5 text-xs">
                <input
                  type="checkbox"
                  checked={ecPrimary}
                  onChange={(e) => setEcPrimary(e.target.checked)}
                />
                Primary
              </label>
              <Button type="submit">Add Contact</Button>
            </div>
          </form>
          {contacts.length === 0 ? (
            <EmptyState title="No emergency contacts" description="Add at least one emergency contact." />
          ) : (
            <ul className="divide-y divide-border text-sm">
              {contacts.map((c) => (
                <li key={c.id} className="flex items-center justify-between py-2">
                  <div>
                    <span className="font-medium">{c.contact_name}</span> ({c.relationship}) —{" "}
                    {c.phone}
                  </div>
                  {c.is_primary && <StatusBadge label="Primary" tone="ok" />}
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}
    </div>
  );
}
