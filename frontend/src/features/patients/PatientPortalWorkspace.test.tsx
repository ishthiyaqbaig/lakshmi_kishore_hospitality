import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { V4_PORTALS } from "@/features/iam/portals";

import * as paymentUtils from "@/features/payments/paymentUtils";

import * as api from "./patientPortalApi";
import { PatientPortalWorkspace } from "./PatientPortalWorkspace";

const PATIENT_PORTAL = V4_PORTALS[22];

const mockProfile: api.PatientPortalProfile = {
  id: "pat-uuid-1",
  uhid: "NC-2026-009999",
  first_name: "Demo",
  middle_name: null,
  last_name: "Patient",
  full_name: "Demo Patient",
  date_of_birth: null,
  approximate_age: 30,
  sex: "female",
  blood_group: "O+",
  phone: null,
  email: null,
  preferred_language: "en",
  address_line: null,
  village: null,
  mandal: null,
  district: "Demo District",
  state: "Andhra Pradesh",
  pin_code: null,
  identity_status: "verified",
  registered_at: "2026-12-08T06:00:00Z",
  registered_at_ist: "08 Dec 2026, 11:30 AM IST",
};

const mockOverview: api.PatientPortalOverview = {
  profile: mockProfile,
  upcoming_appointments_count: 1,
  active_queue_tokens_count: 1,
  finalized_prescriptions_count: 1,
  finalized_invoices_count: 1,
  outstanding_balance_inr: "250.00",
  payments_count: 1,
  total_paid_inr: "250.00",
  latest_appointment: {
    id: "appt-1",
    appointment_number: "APT-2026-001001",
    appointment_date: "2026-12-09",
    start_at: "2026-12-09T04:00:00Z",
    end_at: "2026-12-09T04:15:00Z",
    start_at_ist: "09 Dec 2026, 09:30 AM IST",
    end_at_ist: "09 Dec 2026, 09:45 AM IST",
    visit_type: "new",
    status: "confirmed",
    department_name: "General Medicine",
    doctor_name: "Doctor Demo",
    consultation_room_label: "OPD Room 1",
  },
  active_queue_token: {
    id: "tok-1",
    token_number: "Q-001",
    sequence_number: 1,
    queue_date: "2026-12-08",
    department_name: "General Medicine",
    doctor_name: "Doctor Demo",
    counter_label: "OPD Desk 1",
    status: "waiting",
    called_at: null,
    called_at_ist: null,
    started_at: null,
    started_at_ist: null,
    completed_at: null,
    completed_at_ist: null,
  },
};

function renderTab(tab: string, lang: "en" | "te" | "hi" | "ur" = "en") {
  return render(
    <MemoryRouter>
      <PatientPortalWorkspace
        portal={PATIENT_PORTAL}
        activeTab={tab}
        language={lang}
      />
    </MemoryRouter>,
  );
}

describe("PatientPortalWorkspace", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(api, "getPatientPortalOverview").mockResolvedValue(mockOverview);
    vi.spyOn(api, "getPatientPortalMe").mockResolvedValue(mockProfile);
    vi.spyOn(api, "listPatientPortalDependents").mockResolvedValue([]);
    vi.spyOn(api, "listPatientPortalDelegations").mockResolvedValue({
      as_guardian: [],
      as_grantor: [],
    });
    vi.spyOn(api, "listPatientPortalAppointments").mockResolvedValue({
      items: [mockOverview.latest_appointment!],
      totalCount: 1,
    });
    vi.spyOn(api, "listPatientPortalQueueStatus").mockResolvedValue({
      items: [mockOverview.active_queue_token!],
      totalCount: 1,
    });
    vi.spyOn(api, "listPatientPortalPrescriptions").mockResolvedValue({
      items: [
        {
          id: "rx-1",
          prescription_number: "RX-2026-001001",
          status: "finalized",
          prescriber_name_snapshot: "Doctor Demo",
          department_name_snapshot: "General Medicine",
          clinical_instructions: "After food",
          valid_until: null,
          finalized_at: "2026-12-08T06:00:00Z",
          finalized_at_ist: "08 Dec 2026, 11:30 AM IST",
          items: [
            {
              id: "rxi-1",
              line_number: 1,
              medicine_name_snapshot: "Calpol Demo 500",
              generic_name_snapshot: "Paracetamol",
              strength_snapshot: "500 mg",
              dosage_form_snapshot: "tablet",
              dose: "1.000",
              dose_unit: "tablet",
              route: "oral",
              frequency: "BD",
              duration: 5,
              duration_unit: "days",
              instructions: "",
            },
          ],
        },
      ],
      totalCount: 1,
    });
    vi.spyOn(api, "listPatientPortalLabReports").mockResolvedValue({
      items: [],
      totalCount: 0,
    });
    vi.spyOn(api, "listPatientPortalRadiologyReports").mockResolvedValue({
      items: [],
      totalCount: 0,
    });
    vi.spyOn(api, "listPatientPortalInvoices").mockResolvedValue({
      items: [
        {
          id: "inv-1",
          invoice_number: "INV-2026-001001",
          invoice_type: "OPD",
          gross_amount: "500.00",
          discount_amount: "0.00",
          tax_amount: "0.00",
          net_amount: "500.00",
          balance_due: "250.00",
          currency: "INR",
          status: "part_paid",
          finalized_at: "2026-12-08T06:00:00Z",
          finalized_at_ist: "08 Dec 2026, 11:30 AM IST",
          items: [],
        },
      ],
      totalCount: 1,
    });
    vi.spyOn(api, "listPatientPortalPayments").mockResolvedValue({
      items: [
        {
          id: "pay-1",
          payment_number: "PAY-2026-001001",
          receipt_number: "RCP-2026-001001",
          invoice_id: "inv-1",
          invoice_number: "INV-2026-001001",
          payment_method: "upi",
          amount: "250.00",
          currency: "INR",
          status: "completed",
          paid_at: "2026-12-08T06:05:00Z",
          paid_at_ist: "08 Dec 2026, 11:35 AM IST",
          notes: "",
        },
      ],
      totalCount: 1,
    });
  });

  it("adds authorized access navigation and clears the previous patient's view when switching context", async () => {
    const dependent: api.PatientPortalDelegation = {
      id: "del-1",
      patient: "patient-dependent",
      patient_uhid: "NC-DEPENDENT-1",
      patient_name: "Dependent One",
      guardian_user: "guardian",
      guardian_username: "guardian",
      guardian_record: null,
      consent_record: "consent-1",
      consent_status: "granted",
      relationship: "parent",
      verification_status: "verified",
      status: "active",
      scope_clinical: true,
      scope_appointments: false,
      scope_billing: false,
      valid_from: "2026-12-19T00:00:00Z",
      valid_until: "2027-12-19T00:00:00Z",
      verified_at: "2026-12-19T00:00:00Z",
      revoked_at: null,
      revocation_reason: "",
      created_at: "2026-12-19T00:00:00Z",
    };
    vi.mocked(api.listPatientPortalDependents).mockResolvedValue([dependent]);
    vi.mocked(api.listPatientPortalDelegations).mockResolvedValue({
      as_guardian: [dependent],
      as_grantor: [],
    });
    renderTab("Overview");
    expect(await screen.findByText("NC-2026-009999")).toBeInTheDocument();
    fireEvent.click(
      screen.getByRole("button", { name: "Dependents & Authorized Access" }),
    );
    fireEvent.click(
      await screen.findByRole("button", {
        name: /View dependent: Dependent One/,
      }),
    );
    await waitFor(() =>
      expect(api.getPatientPortalMe).toHaveBeenCalledWith("patient-dependent"),
    );
    expect(screen.queryByText("NC-2026-009999")).toBeNull();
    expect(
      screen.getAllByText("Dependents & Authorized Access").length,
    ).toBeGreaterThan(0);
  });

  it("renders authenticated overview with real UHID, summary metrics, and single v4-hero", async () => {
    const { container } = renderTab("Overview");
    expect(
      await screen.findByText(/Welcome, Demo Patient/i),
    ).toBeInTheDocument();
    expect(screen.getByText("NC-2026-009999")).toBeInTheDocument();
    expect(screen.getByText("APT-2026-001001")).toBeInTheDocument();
    expect(screen.getByText("Q-001")).toBeInTheDocument();
    expect(container.querySelectorAll(".v4-hero")).toHaveLength(0);
  });

  it("keeps the existing portal and adds navigation to patient clinical sections", async () => {
    vi.spyOn(api, "getPatientPortalClinicalRecords").mockResolvedValue({
      patient_id: "pat-uuid-1",
      uhid: "NC-2026-009999",
      has_active_allergies: false,
      allergies: [],
      completed_encounters: [],
      follow_up_history: [],
      referrals: [],
      certificates: [],
    });
    vi.spyOn(api, "getPatientPortalConsultations").mockResolvedValue({
      patient_id: "pat-uuid-1",
      uhid: "NC-2026-009999",
      opd_consultations: [],
      ipd_admissions: [],
    });
    const { container } = renderTab("Overview");
    expect(
      await screen.findByText(/Welcome, Demo Patient/i),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Clinical History" }));
    expect(
      await screen.findByText("No completed clinical history is available."),
    ).toBeInTheDocument();
    expect(container.querySelectorAll(".v4-hero")).toHaveLength(0);
  });

  it("keeps all four language labels and applies RTL direction for Urdu navigation", () => {
    const cases = [
      ["en", "Clinical History", "ltr"],
      ["te", "వైద్య చరిత్ర", "ltr"],
      ["hi", "चिकित्सकीय इतिहास", "ltr"],
      ["ur", "طبی تاریخ", "rtl"],
    ] as const;
    for (const [language, label, direction] of cases) {
      const { unmount } = renderTab("Overview", language);
      expect(screen.getByRole("button", { name: label })).toBeInTheDocument();
      expect(
        screen.getByRole("navigation", { name: "Patient health records" }),
      ).toHaveAttribute("dir", direction);
      unmount();
    }
  });

  it("renders Prescriptions and Bills & Receipts tabs with PDF download handlers and no v4-hero", async () => {
    const pdfBlob = new Blob(["%PDF-1.4"], { type: "application/pdf" });
    const rxSpy = vi
      .spyOn(api, "downloadPatientPrescriptionPdf")
      .mockResolvedValue(pdfBlob);
    const invSpy = vi
      .spyOn(api, "downloadPatientInvoicePdf")
      .mockResolvedValue(pdfBlob);
    const paySpy = vi
      .spyOn(api, "downloadPatientPaymentPdf")
      .mockResolvedValue(pdfBlob);
    vi.spyOn(paymentUtils, "triggerBlobDownload").mockImplementation(() => {});

    const { container } = renderTab("Prescriptions");
    expect(await screen.findByText("RX-2026-001001")).toBeInTheDocument();
    expect(container.querySelectorAll(".v4-hero")).toHaveLength(0);

    fireEvent.click(screen.getByRole("button", { name: "Download PDF" }));
    await waitFor(() => {
      expect(rxSpy).toHaveBeenCalledWith("rx-1", true);
    });

    renderTab("Bills & Receipts");
    expect(
      (await screen.findAllByText("INV-2026-001001")).length,
    ).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("RCP-2026-001001")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Invoice PDF" }));
    await waitFor(() => {
      expect(invSpy).toHaveBeenCalledWith("inv-1", true);
    });

    fireEvent.click(screen.getByRole("button", { name: "Receipt PDF" }));
    await waitFor(() => {
      expect(paySpy).toHaveBeenCalledWith("pay-1", true);
    });
  });

  it("shows released radiology reports and downloads through the patient-scoped handler", async () => {
    vi.mocked(api.listPatientPortalRadiologyReports).mockResolvedValue({
      items: [
        {
          id: "rad-1",
          report_number: "RAD-DEMO-1001",
          order_number: "RAD-ORDER-DEMO-1001",
          procedure: "Demo chest imaging",
          modality: "X-ray",
          released_at: "2026-12-12T05:30:00Z",
          version: 1,
        },
      ],
      totalCount: 1,
    });
    const download = vi
      .spyOn(api, "downloadPatientRadiologyReportPdf")
      .mockResolvedValue(new Blob(["%PDF-1.4"], { type: "application/pdf" }));
    vi.spyOn(paymentUtils, "triggerBlobDownload").mockImplementation(() => {});

    renderTab("Radiology Reports");
    expect(await screen.findByText("RAD-DEMO-1001")).toBeInTheDocument();
    expect(screen.getByText("Demo chest imaging · X-ray")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Download PDF" }));
    await waitFor(() => expect(download).toHaveBeenCalledWith("rad-1", true));
  });

  it("loads older finalized prescriptions through the patient-scoped API", async () => {
    const list = vi.mocked(api.listPatientPortalPrescriptions);
    const first = await list(1);
    const older = {
      ...first.items[0],
      id: "older-rx",
      prescription_number: "RX-OLDER",
    };
    list.mockImplementation(async (page) => ({
      items: page === 2 ? [older] : first.items,
      totalCount: 26,
    }));
    renderTab("Prescriptions");
    const next = await screen.findByRole("button", { name: "Next" });
    fireEvent.click(next);
    expect(await screen.findByText("RX-OLDER")).toBeInTheDocument();
    expect(list).toHaveBeenCalledWith(2);
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  });

  it("hides fake zero KPI cards on API error and renders Telugu localization", async () => {
    vi.spyOn(api, "getPatientPortalOverview").mockRejectedValue({
      error: {
        code: "PERMISSION_DENIED",
        message: "No active patient profile is linked.",
      },
    });

    renderTab("Overview", "te");
    const enrollmentError = await screen.findByRole("alert");
    expect(enrollmentError).toHaveTextContent(/UHID.*ఫోన్ నంబర్/i);
    expect(enrollmentError).not.toHaveTextContent(
      /No active patient profile is linked/i,
    );
    expect(screen.queryByText("చెల్లించాల్సిన బకాయి")).not.toBeInTheDocument();
  });

  it("renders Help & Support without fabricated contact details", async () => {
    renderTab("Help & Support");
    expect(
      await screen.findByText(/Lakshmi Kishore Super Speciality Hospital/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/Andhra Pradesh, India/i)).toBeInTheDocument();
  });

  it("submits pending appointment request and allows self-cancellation on Appointments tab", async () => {
    vi.spyOn(api, "listPatientPortalDoctors").mockResolvedValue({
      items: [
        {
          id: "doc-1",
          display_name: "Dr. Arjun Sharma",
          department_id: "dept-opd",
          department_name: "General Medicine",
          specialization_name: "General Medicine",
          consultation_duration_minutes: 15,
          consultation_room_label: "OPD Room 1",
        },
      ],
      totalCount: 1,
    });
    vi.spyOn(api, "getPatientPortalAvailability").mockResolvedValue({
      doctor_id: "doc-1",
      doctor_name: "Dr. Arjun Sharma",
      department_id: "dept-opd",
      department_name: "General Medicine",
      date_ist: "2026-12-10",
      timezone: "Asia/Kolkata",
      slots: [
        {
          schedule_id: "sched-1",
          start_at: "2026-12-10T03:30:00Z",
          end_at: "2026-12-10T03:45:00Z",
          start_ist: "09:00",
          end_ist: "09:15",
          status: "available",
          remaining_capacity: 1,
        },
      ],
    });
    const reqSpy = vi
      .spyOn(api, "requestPatientPortalAppointment")
      .mockResolvedValue({
        ...mockOverview.latest_appointment!,
        id: "appt-req-9",
        appointment_number: "APT-2026-009999",
        status: "requested",
        booking_source: "portal",
      });
    const cancelSpy = vi
      .spyOn(api, "cancelPatientPortalAppointment")
      .mockResolvedValue({
        ...mockOverview.latest_appointment!,
        status: "cancelled",
        cancel_reason: "Travel postponed",
      });

    renderTab("Appointments");
    expect(
      await screen.findByText("Request an Appointment"),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole("button", { name: "09:00–09:15" }),
    ).toBeEnabled();

    fireEvent.click(
      screen.getByRole("button", { name: "Submit Appointment Request" }),
    );
    await waitFor(() => {
      expect(reqSpy).toHaveBeenCalledWith(
        expect.objectContaining({
          doctor_id: "doc-1",
          department_id: "dept-opd",
          start_at: "2026-12-10T03:30:00Z",
          visit_type: "new",
        }),
        expect.stringMatching(/^pat-request-/),
      );
    });
    expect(await screen.findByText(/status 'requested'/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    fireEvent.change(
      screen.getByLabelText(/Reason for cancelling appointment/i),
      {
        target: { value: "Travel postponed" },
      },
    );
    fireEvent.click(screen.getByRole("button", { name: "Confirm Cancel" }));
    await waitFor(() => {
      expect(cancelSpy).toHaveBeenCalledWith(
        "appt-1",
        "Travel postponed",
        expect.stringMatching(/^pat-cancel-/),
      );
    });
  });
});
