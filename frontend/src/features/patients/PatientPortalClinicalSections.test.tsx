import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as paymentUtils from "@/features/payments/paymentUtils";

import * as api from "./patientPortalApi";
import { PatientPortalClinicalSections } from "./PatientPortalClinicalSections";

const clinicalRecord: api.PatientPortalClinicalRecord = {
  patient_id: "patient-1",
  uhid: "NC-TEST-01",
  has_active_allergies: true,
  allergies: [
    {
      id: "allergy-1",
      substance: "Penicillin",
      reaction: "Rash",
      severity: "moderate",
      status: "active",
    },
  ],
  completed_encounters: [
    {
      id: "encounter-1",
      encounter_number: "ENC-001",
      department_name: "General Medicine",
      doctor_name: "Dr Test",
      visit_type: "new",
      reason: "Fever",
      follow_up: "Review in one week",
      completed_at_ist: "20 Dec 2026, 10:00 AM IST",
      diagnoses: [
        {
          id: "diagnosis-1",
          diagnosis_code: "R50",
          diagnosis_text: "Fever",
          diagnosis_type: "final",
          is_primary: true,
        },
      ],
      clinical_notes: [
        {
          id: "note-1",
          note_type: "consultation",
          note_status: "final",
          current_version: 1,
          finalized_at_ist: "20 Dec 2026, 10:00 AM IST",
          content: "Final patient-visible note.",
        },
      ],
      follow_up_plan: null,
    },
  ],
  follow_up_history: [],
  referrals: [],
  certificates: [
    {
      id: "cert-1",
      certificate_number: "CERT-001",
      encounter_number: "ENC-001",
      certificate_type: "sick_leave",
      valid_from: "2026-12-20",
      valid_to: "2026-12-22",
      status: "issued",
      issued_at_ist: "20 Dec 2026",
    },
    {
      id: "cert-cancelled",
      certificate_number: "CERT-CANCELLED",
      encounter_number: "ENC-001",
      certificate_type: "sick_leave",
      valid_from: "2026-12-20",
      valid_to: null,
      status: "cancelled",
      issued_at_ist: "20 Dec 2026",
    },
  ],
};

const consultations: api.PatientPortalConsultations = {
  patient_id: "patient-1",
  uhid: "NC-TEST-01",
  opd_consultations: [],
  ipd_admissions: [
    {
      id: "admission-1",
      admission_number: "ADM-001",
      admission_category: "medical",
      department_name: "General Medicine",
      attending_doctor_name: "Dr Test",
      status: "discharged",
      admitted_at: "2026-12-18T05:00:00Z",
      discharged_at: "2026-12-19T05:00:00Z",
      discharge_summary_id: "summary-1",
    },
  ],
};

const dischargeSummary: api.PatientPortalDischargeSummary = {
  id: "summary-1",
  summary_number: "DS-001",
  admission: "admission-1",
  admission_number: "ADM-001",
  encounter: null,
  department_name: "General Medicine",
  discharge_type: "routine",
  final_diagnosis: "Fever",
  hospital_course: "Improved with treatment.",
  procedures_performed: "",
  discharge_medications_note: "As prescribed.",
  follow_up_instructions: "Return if symptoms worsen.",
  follow_up_date: "2026-12-26",
  condition_at_discharge: "stable",
  approved_at: "2026-12-19T05:00:00Z",
  approved_at_ist: "19 Dec 2026, 10:30 AM IST",
};

describe("PatientPortalClinicalSections", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(api, "getPatientPortalClinicalRecords").mockResolvedValue(
      clinicalRecord,
    );
    vi.spyOn(api, "getPatientPortalConsultations").mockResolvedValue(
      consultations,
    );
    vi.spyOn(api, "listPatientPortalDischargeSummaries").mockResolvedValue({
      items: [dischargeSummary],
      totalCount: 1,
    });
    vi.spyOn(api, "listPatientPortalFollowUpReminders").mockResolvedValue([
      {
        source: "opd_follow_up",
        reference_id: "followup-1",
        reference_number: "ENC-001",
        due_date: "2026-12-26",
        department_name: "General Medicine",
        doctor_name: "Dr Test",
        status: "scheduled",
        instructions: "Return for review.",
        overdue: false,
      },
    ]);
    vi.spyOn(api, "listPatientPortalFeedback").mockResolvedValue({
      items: [],
      totalCount: 0,
    });
    vi.spyOn(api, "submitPatientPortalFeedback").mockResolvedValue({
      id: "feedback-1",
      feedback_number: "FB-001",
      patient: "patient-1",
      encounter: null,
      doctor: null,
      rating: 5,
      category: "general",
      comments: "Thank you.",
      submitted_at: "2026-12-20T05:00:00Z",
    });
    vi.spyOn(paymentUtils, "triggerBlobDownload").mockImplementation(() => {});
  });

  it("loads patient-visible clinical records and consultations", async () => {
    render(<PatientPortalClinicalSections section="Clinical History" />);
    expect(
      await screen.findByText("Final patient-visible note."),
    ).toBeInTheDocument();
    expect(screen.getByText("Penicillin")).toBeInTheDocument();
    expect(screen.getByText("ADM-001")).toBeInTheDocument();
    expect(screen.getByText("CERT-001")).toBeInTheDocument();
    expect(screen.queryByText("CERT-CANCELLED")).not.toBeInTheDocument();
    expect(api.getPatientPortalClinicalRecords).toHaveBeenCalledOnce();
    expect(api.getPatientPortalConsultations).toHaveBeenCalledOnce();
  });

  it("downloads issued patient certificates through the protected certificate endpoint", async () => {
    const certificatePdf = vi
      .spyOn(api, "downloadPatientCertificatePdf")
      .mockResolvedValue(new Blob(["certificate"]));
    render(<PatientPortalClinicalSections section="Clinical History" />);
    const certificate = await screen.findByText("CERT-001");
    const certificateRow = certificate.closest("article");
    expect(certificateRow).not.toBeNull();
    fireEvent.click(
      within(certificateRow as HTMLElement).getByRole("button", {
        name: "Download PDF",
      }),
    );
    await waitFor(() =>
      expect(certificatePdf).toHaveBeenCalledWith("cert-1", true),
    );
  });

  it("shows an empty state when there are no clinical records", async () => {
    vi.mocked(api.getPatientPortalClinicalRecords).mockResolvedValue({
      ...clinicalRecord,
      allergies: [],
      completed_encounters: [],
    });
    vi.mocked(api.getPatientPortalConsultations).mockResolvedValue({
      ...consultations,
      ipd_admissions: [],
    });
    render(<PatientPortalClinicalSections section="Clinical History" />);
    expect(
      await screen.findByText("No completed clinical history is available."),
    ).toBeInTheDocument();
  });

  it("shows API and authorization errors without exposing a success state", async () => {
    vi.mocked(api.getPatientPortalClinicalRecords).mockRejectedValue({
      error: { code: "PERMISSION_DENIED", message: "Access denied" },
    });
    render(<PatientPortalClinicalSections section="Clinical History" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Access denied");
    expect(
      screen.getByRole("button", { name: "Try again" }),
    ).toBeInTheDocument();
  });

  it("lists backend-approved discharge summaries and uses authenticated PDF view/download functions", async () => {
    const viewPdf = vi
      .spyOn(api, "downloadPatientDischargeSummaryPdf")
      .mockResolvedValue(new Blob(["pdf"]));
    const createObjectUrl = vi
      .spyOn(URL, "createObjectURL")
      .mockReturnValue("blob:patient-summary");
    const revokeObjectUrl = vi
      .spyOn(URL, "revokeObjectURL")
      .mockImplementation(() => {});
    render(<PatientPortalClinicalSections section="Discharge Summaries" />);
    expect(await screen.findByText("DS-001")).toBeInTheDocument();
    expect(screen.getByText("Fever")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "View PDF" }));
    await waitFor(() =>
      expect(viewPdf).toHaveBeenCalledWith("summary-1", false),
    );
    expect(createObjectUrl).toHaveBeenCalledOnce();
    expect(
      screen.getByRole("dialog", { name: "DS-001.pdf" }),
    ).toBeInTheDocument();
    expect(screen.getByTitle("DS-001.pdf")).toHaveAttribute(
      "src",
      "blob:patient-summary",
    );
    fireEvent.click(screen.getByRole("button", { name: "Close PDF" }));
    await waitFor(() =>
      expect(revokeObjectUrl).toHaveBeenCalledWith("blob:patient-summary"),
    );
    fireEvent.click(screen.getByRole("button", { name: "Download PDF" }));
    await waitFor(() =>
      expect(viewPdf).toHaveBeenCalledWith("summary-1", true),
    );
    expect(paymentUtils.triggerBlobDownload).toHaveBeenCalled();
  });

  it("shows an empty discharge state when the API returns no approved summaries", async () => {
    vi.mocked(api.listPatientPortalDischargeSummaries).mockResolvedValue({
      items: [],
      totalCount: 0,
    });
    render(<PatientPortalClinicalSections section="Discharge Summaries" />);
    expect(
      await screen.findByText(
        "No finalized discharge summaries are available.",
      ),
    ).toBeInTheDocument();
  });

  it("shows a loading state while clinical records are being fetched", async () => {
    let resolveRecords:
      ((value: api.PatientPortalClinicalRecord) => void) | undefined;
    vi.mocked(api.getPatientPortalClinicalRecords).mockReturnValueOnce(
      new Promise((resolve) => {
        resolveRecords = resolve;
      }),
    );
    render(<PatientPortalClinicalSections section="Clinical History" />);
    expect(screen.getByText("Loading patient records…")).toBeInTheDocument();
    resolveRecords?.(clinicalRecord);
    expect(
      await screen.findByText("Final patient-visible note."),
    ).toBeInTheDocument();
  });

  it("paginates discharge summaries through the existing list contract", async () => {
    vi.mocked(api.listPatientPortalDischargeSummaries)
      .mockResolvedValueOnce({ items: [dischargeSummary], totalCount: 26 })
      .mockResolvedValueOnce({
        items: [
          { ...dischargeSummary, id: "summary-2", summary_number: "DS-002" },
        ],
        totalCount: 26,
      });
    render(<PatientPortalClinicalSections section="Discharge Summaries" />);
    expect(await screen.findByText("DS-001")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByText("DS-002")).toBeInTheDocument();
    expect(api.listPatientPortalDischargeSummaries).toHaveBeenNthCalledWith(
      2,
      2,
    );
    expect(screen.getByText("Page 2 / 2")).toBeInTheDocument();
  });

  it("renders follow-up reminder status, due date and backend instructions", async () => {
    render(<PatientPortalClinicalSections section="Follow-up Reminders" />);
    expect(await screen.findByText("Return for review.")).toBeInTheDocument();
    expect(screen.getByText(/2026-12-26/)).toBeInTheDocument();
    expect(screen.getByText("scheduled")).toBeInTheDocument();
  });

  it("validates and submits only supported feedback fields, then shows confirmed persistence", async () => {
    render(<PatientPortalClinicalSections section="Feedback" />);
    await screen.findByRole("heading", { name: "Share feedback" });
    fireEvent.change(screen.getByLabelText("Rating"), {
      target: { value: "4" },
    });
    fireEvent.change(screen.getByLabelText("Category"), {
      target: { value: "consultation" },
    });
    fireEvent.change(screen.getByLabelText("Comments"), {
      target: { value: "Helpful visit" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Submit feedback" }));
    await waitFor(() =>
      expect(api.submitPatientPortalFeedback).toHaveBeenCalledWith(
        { rating: 4, category: "consultation", comments: "Helpful visit" },
        expect.stringMatching(/^por-feedback-/),
      ),
    );
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Feedback was saved.",
    );
  });

  it("does not show success feedback when backend submission fails", async () => {
    vi.mocked(api.submitPatientPortalFeedback).mockRejectedValue({
      error: { code: "PERMISSION_DENIED", message: "Access denied" },
    });
    render(<PatientPortalClinicalSections section="Feedback" />);
    await screen.findByRole("heading", { name: "Share feedback" });
    fireEvent.click(screen.getByRole("button", { name: "Submit feedback" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Access denied");
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("shows backend feedback history", async () => {
    vi.mocked(api.listPatientPortalFeedback).mockResolvedValue({
      items: [
        {
          id: "feedback-old",
          feedback_number: "FB-OLD",
          patient: "patient-1",
          encounter: null,
          doctor: null,
          rating: 4,
          category: "nursing",
          comments: "Staff were helpful.",
          submitted_at: "2026-12-19T05:00:00Z",
        },
      ],
      totalCount: 1,
    });
    render(<PatientPortalClinicalSections section="Feedback" />);
    expect(await screen.findByText("FB-OLD")).toBeInTheDocument();
    expect(screen.getByText("Staff were helpful.")).toBeInTheDocument();
  });

  it("validates the supported rating range before submission", async () => {
    render(<PatientPortalClinicalSections section="Feedback" />);
    await screen.findByRole("heading", { name: "Share feedback" });
    fireEvent.change(screen.getByLabelText("Rating"), {
      target: { value: "0" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Submit feedback" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Choose a rating from 1 to 5.",
    );
    expect(api.submitPatientPortalFeedback).not.toHaveBeenCalled();
  });

  it("does not use a local success fallback when connected API requests fail", async () => {
    vi.mocked(api.listPatientPortalFollowUpReminders).mockRejectedValue(
      new Error("network unavailable"),
    );
    render(<PatientPortalClinicalSections section="Follow-up Reminders" />);
    expect(await screen.findByText("network unavailable")).toBeInTheDocument();
    expect(screen.queryByText(/scheduled/)).not.toBeInTheDocument();
  });
});
