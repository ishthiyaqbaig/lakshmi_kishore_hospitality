import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as labApi from "@/features/diagnostics/api";
import * as opdApi from "./api";
import { DoctorOpdActionsPanel } from "./DoctorOpdActionsPanel";
import type { OpdEncounterItem, OpdReferralTargets } from "./types";

vi.mock("@/services/mock/provider", async (importOriginal) => ({
  ...await importOriginal<typeof import("@/services/mock/provider")>(),
  isMockMode: false,
}));

const encounter: OpdEncounterItem = {
  id: "enc-1", encounter_number: "ENC-TEST-001", patient_id: "patient-1", uhid: "NC-TEST-001",
  patient_name: "Synthetic Patient", appointment_id: "apt-1", appointment_status: "checked_in",
  appointment_start_at: "2026-12-18T10:00:00Z", origin_queue_token_id: "queue-1", doctor_id: "doctor-1",
  doctor_name: "Dr Synthetic", department_id: "dept-1", department_code: "GEN", department_name: "General Medicine",
  consultation_service_code: "CONS-GEN", consultation_service_name: "General Consultation",
  consultation_service_snapshot_status: "captured", consultation_service_snapshot_at: "2026-12-18T10:00:00Z",
  visit_type: "new", status: "in_progress", reason: "Review", follow_up: "Existing note",
  queue_token_id: "queue-1", queue_token_number: "Q-1", queue_token_status: "in_service", started_at: "2026-12-18T10:01:00Z",
  completed_at: null, created_by_id: "reception-1", created_at: "2026-12-18T10:00:00Z", updated_at: "2026-12-18T10:01:00Z",
};

const targets: OpdReferralTargets = {
  departments: [{ id: "dept-1", code: "GEN", name: "General Medicine" }, { id: "dept-2", code: "CARD", name: "Cardiology" }],
  doctors: [{ id: "doctor-2", display_name: "Dr Peer", department_id: "dept-2", department_code: "CARD", department_name: "Cardiology", specialization_name: "Cardiology" }],
};

describe("DoctorOpdActionsPanel", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(opdApi, "getOpdReferralTargetsApi").mockResolvedValue(targets);
    vi.spyOn(opdApi, "listOpdEncounterReferralsApi").mockResolvedValue([]);
    vi.spyOn(opdApi, "listOpdDoctorReferralsApi").mockResolvedValue([]);
    vi.spyOn(opdApi, "listOpdAdmissionRecommendationsApi").mockResolvedValue([]);
    vi.spyOn(opdApi, "listOpdCertificatesApi").mockResolvedValue([]);
    vi.spyOn(opdApi, "getOpdFollowUpPlanApi").mockResolvedValue(null);
    vi.spyOn(labApi, "listLabTests").mockResolvedValue([]);
    vi.spyOn(labApi, "listLabTestPackages").mockResolvedValue([]);
    vi.spyOn(labApi, "listLabOrders").mockResolvedValue([]);
  });

  it("loads the persisted OPD action contracts and shows empty states", async () => {
    render(<DoctorOpdActionsPanel encounter={encounter} language="en" />);
    expect(await screen.findByText("No referrals for this encounter.")).toBeInTheDocument();
    expect(screen.getByText("No incoming referrals.")).toBeInTheDocument();
    expect(screen.getByText("No admission recommendation for this encounter.")).toBeInTheDocument();
    expect(screen.getByText("No certificates for this encounter.")).toBeInTheDocument();
    expect(opdApi.listOpdEncounterReferralsApi).toHaveBeenCalledWith(encounter.id);
    expect(opdApi.listOpdAdmissionRecommendationsApi).toHaveBeenCalledWith(encounter.id);
    expect(opdApi.listOpdCertificatesApi).toHaveBeenCalledWith(encounter.id);
    expect(screen.getByLabelText("Laboratory investigation order")).toBeInTheDocument();
  });

  it("localizes OPD actions and status copy in Hindi and Urdu while keeping API values unchanged", async () => {
    const { rerender } = render(<DoctorOpdActionsPanel encounter={encounter} language="hi" />);
    expect(await screen.findByText("इस मुलाक़ात के लिए कोई रेफ़रल नहीं।")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "विशेषज्ञ रेफ़रल" })).toBeInTheDocument();
    expect(document.querySelector('[lang="hi"][dir="ltr"]')).toBeInTheDocument();
    expect(screen.getByLabelText("प्राप्तकर्ता क्लिनिकल विभाग")).toBeInTheDocument();

    rerender(<DoctorOpdActionsPanel encounter={encounter} language="ur" />);
    expect(await screen.findByText("اس دورے کے لیے کوئی ریفرل نہیں۔")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "ماہر کو ریفرل" })).toBeInTheDocument();
    expect(document.querySelector('[lang="ur"][dir="rtl"]')).toBeInTheDocument();
    expect(screen.getByLabelText("وصول کنندہ طبی شعبہ")).toBeInTheDocument();

    rerender(<DoctorOpdActionsPanel encounter={encounter} language="te" />);
    expect(screen.getByLabelText("స్వీకరించే క్లినికల్ విభాగం")).toBeInTheDocument();
  });

  it("submits an encounter-linked referral through the live OPD contract and refreshes", async () => {
    const create = vi.spyOn(opdApi, "createOpdReferralApi").mockResolvedValue({} as never);
    const updated = vi.fn();
    render(<DoctorOpdActionsPanel encounter={encounter} language="en" onUpdated={updated} />);
    await screen.findByText("No referrals for this encounter.");
    fireEvent.change(screen.getByLabelText("Target department"), { target: { value: "dept-2" } });
    fireEvent.change(screen.getByLabelText(/Referral reason/), { target: { value: "Specialist review requested" } });
    fireEvent.click(screen.getByRole("button", { name: "Create referral" }));
    await waitFor(() => expect(create).toHaveBeenCalledTimes(1));
    expect(create).toHaveBeenCalledWith(encounter.id, expect.objectContaining({
      referral_type: "internal_department", target_department_id: "dept-2", reason: "Specialist review requested",
    }), expect.any(String));
    expect(updated).toHaveBeenCalledTimes(1);
  });

  it("submits and reloads a structured follow-up plan while preserving the displayed free text", async () => {
    const save = vi.spyOn(opdApi, "saveOpdFollowUpPlanApi").mockResolvedValue({
      id: "follow-1", encounter_id: encounter.id, patient_id: encounter.patient_id, doctor_id: "doctor-1",
      department_id: encounter.department_id, follow_up_date: "2026-12-22", follow_up_department_id: "dept-1",
      follow_up_department_name: "General Medicine", instructions: "Review in four days", warning_signs: "Fever",
      status: "scheduled", created_at: "", updated_at: "",
    });
    render(<DoctorOpdActionsPanel encounter={encounter} language="en" />);
    await screen.findByText("Existing free-text follow-up");
    expect(screen.getByText("Existing note")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/Instructions/), { target: { value: "Review in four days" } });
    fireEvent.click(screen.getByRole("button", { name: "Save follow-up plan" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith(encounter.id, expect.objectContaining({
      instructions: "Review in four days", follow_up_date: expect.any(String),
    })));
  });

  it("shows an API error instead of fabricating a successful referral load", async () => {
    vi.spyOn(opdApi, "listOpdEncounterReferralsApi").mockRejectedValueOnce(new Error("Unauthorized"));
    render(<DoctorOpdActionsPanel encounter={encounter} language="en" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Unauthorized");
  });

  it("acknowledges a referral returned by the doctor's authorized incoming-referrals API", async () => {
    vi.spyOn(opdApi, "listOpdDoctorReferralsApi").mockResolvedValue([{
      id: "ref-in-1", referral_number: "REF-1", encounter_id: "enc-old", encounter_number: "ENC-OLD",
      patient_id: "patient-2", uhid: "NC-2", patient_name: "Incoming Patient", referring_doctor_id: "doctor-3",
      referring_doctor_name: "Dr Referrer", referring_department_id: "dept-2", referring_department_name: "Cardiology",
      referral_type: "internal_doctor", target_department_id: "dept-1", target_department_name: "General Medicine",
      target_doctor_id: "doctor-1", target_doctor_name: "Dr Synthetic", external_specialist_name: "", external_facility_name: "",
      urgency: "urgent", reason: "Specialist review", clinical_summary: "", status: "active", acknowledged_at: null,
      acknowledgement_note: "", cancel_reason: "", cancelled_at: null, created_at: "", updated_at: "",
    }]);
    const acknowledge = vi.spyOn(opdApi, "acknowledgeOpdReferralApi").mockResolvedValue({} as never);
    render(<DoctorOpdActionsPanel encounter={encounter} language="en" />);
    expect(await screen.findByText(/REF-1 · Incoming Patient/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Accept referral" }));
    await waitFor(() => expect(acknowledge).toHaveBeenCalledWith("ref-in-1", "accepted", ""));
  });

  it("creates an admission recommendation through the OPD handoff contract", async () => {
    const recommendation = {
      id: "adm-rec-1", recommendation_number: "ADMREC-000001", encounter_id: encounter.id,
      encounter_number: encounter.encounter_number, patient_id: encounter.patient_id, uhid: encounter.uhid,
      patient_name: encounter.patient_name, recommended_by_doctor_id: "doctor-1",
      recommended_by_doctor_name: "Dr Synthetic", originating_department_id: encounter.department_id,
      originating_department_name: encounter.department_name, recommended_department_id: "dept-2",
      recommended_department_name: "Cardiology", admission_type: "elective", preferred_ward_type: "general",
      provisional_diagnosis: "Synthetic diagnosis", clinical_indication: "Synthetic admission indication",
      estimated_length_of_stay_days: null, isolation_required: false, status: "recommended",
      cancel_reason: "", cancelled_at: null, created_at: "", updated_at: "",
    } as const;
    vi.spyOn(opdApi, "listOpdAdmissionRecommendationsApi")
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([recommendation]);
    const create = vi.spyOn(opdApi, "createOpdAdmissionRecommendationApi").mockResolvedValue(recommendation);
    render(<DoctorOpdActionsPanel encounter={encounter} language="en" />);
    await screen.findByText("No admission recommendation for this encounter.");
    fireEvent.change(screen.getByLabelText("Receiving clinical department"), { target: { value: "dept-2" } });
    fireEvent.change(screen.getByLabelText(/Provisional diagnosis/), { target: { value: "Synthetic diagnosis" } });
    fireEvent.change(screen.getByLabelText(/Clinical indication/), { target: { value: "Synthetic admission indication" } });
    fireEvent.click(screen.getByRole("button", { name: "Recommend admission" }));
    await waitFor(() => expect(create).toHaveBeenCalledWith(encounter.id, expect.objectContaining({
      recommended_department_id: "dept-2", provisional_diagnosis: "Synthetic diagnosis",
      clinical_indication: "Synthetic admission indication", admission_type: "elective",
    }), expect.any(String)));
    expect(await screen.findByText("ADMREC-000001")).toBeInTheDocument();
    expect(screen.getByText("recommended")).toBeInTheDocument();
    expect(screen.getByText("Synthetic diagnosis · Cardiology")).toBeInTheDocument();
  });

  it("creates a medical certificate using the approved certificate payload", async () => {
    const create = vi.spyOn(opdApi, "createOpdCertificateApi").mockResolvedValue({} as never);
    render(<DoctorOpdActionsPanel encounter={encounter} language="en" />);
    await screen.findByText("No certificates for this encounter.");
    fireEvent.change(screen.getByLabelText(/Clinical remarks/), { target: { value: "Synthetic certificate reason" } });
    fireEvent.click(screen.getByRole("button", { name: "Issue certificate" }));
    await waitFor(() => expect(create).toHaveBeenCalledWith(encounter.id, expect.objectContaining({
      certificate_type: "sick_leave", valid_from: expect.any(String), clinical_remarks: "Synthetic certificate reason",
    }), expect.any(String)));
  });

  it("passes the canonical patient, encounter and department to the existing LAB order panel", async () => {
    vi.spyOn(labApi, "listLabTests").mockResolvedValue([{
      id: "lab-test-1", test_code: "CBC", test_name: "Complete blood count", is_active: true,
      category: "cat-1", category_name: "Hematology", service: "svc-1", service_code: "LAB-CBC", service_name: "CBC",
      tariff_options: [], description: "", sample_type: "blood", container_requirement: "EDTA", preparation_instructions: "",
      processing_instructions: "", unit: "", result_type: "numeric", result_options: [], reference_range: {},
      is_critical_capable: false, turnaround_minutes: null, samples_required: 1,
    }] as never);
    const create = vi.spyOn(labApi, "createLabOrder").mockResolvedValue({ id: "lab-order-1", order_number: "LAB-1", items: [], priority: "routine", status: "ordered" } as never);
    render(<DoctorOpdActionsPanel encounter={encounter} language="en" />);
    const label = await screen.findByText("Complete blood count");
    const checkbox = label.closest("label")?.querySelector("input[type=checkbox]");
    expect(checkbox).not.toBeNull();
    fireEvent.click(checkbox!);
    fireEvent.click(screen.getByRole("button", { name: "Place laboratory order" }));
    await waitFor(() => expect(create).toHaveBeenCalledWith(expect.objectContaining({
      patient_id: encounter.patient_id, encounter_id: encounter.id, ordering_department_id: encounter.department_id,
      test_ids: ["lab-test-1"],
    }), expect.any(String)));
  });
});
