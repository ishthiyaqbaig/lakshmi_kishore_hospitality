import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PatientDirectoryPanel } from "./PatientDirectoryPanel";
import { PatientRegistrationForm } from "./PatientRegistrationForm";
import { PatientSubResourcesSection } from "./PatientSubResourcesSection";
import type { PatientDetail } from "./types";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const SAMPLE_PATIENT: PatientDetail = {
  id: "11111111-1111-4111-8111-111111111111",
  uhid: "NC-2026-000501",
  patient_type: "regular",
  first_name: "Sita",
  middle_name: null,
  last_name: "Devi",
  full_name: "Sita Devi",
  date_of_birth: null,
  approximate_age: 35,
  sex: "female",
  gender_identity: null,
  blood_group: null,
  phone: "9876504444",
  mobile_secondary: null,
  email: null,
  preferred_language: "te",
  address_line: "Main Road",
  address_line_2: null,
  village: "Tadepalli",
  mandal: "Tadepalli",
  district: "Guntur",
  state: "Andhra Pradesh",
  pin_code: "522501",
  identity_status: "unverified",
  registration_source: "rural",
  is_assisted_registration: true,
  shared_phone_belongs_to: "Spouse",
  referral_source_type: "outreach_camp",
  referring_party_name: "Rural Camp",
  referring_contact: null,
  referral_notes: null,
  registered_at: "2026-12-10T10:00:00Z",
  guardians: [
    {
      id: "g-1",
      full_name: "Raju",
      relationship: "Spouse",
      phone: "9876504444",
      email: null,
      address: null,
      is_primary: true,
      is_legal_guardian: false,
      is_active: true,
    },
  ],
  emergency_contacts: [
    {
      id: "ec-1",
      contact_name: "Brother",
      relationship: "Brother",
      phone: "9000011111",
      priority_order: 2,
      is_active: true,
    },
  ],
  consents: [
    {
      id: "c-1",
      consent_type: "TREATMENT_GENERAL",
      consent_status: "granted",
      captured_at: "2026-12-10T10:00:00Z",
      witness_name: "Nurse",
    },
  ],
  identifiers: [
    {
      id: "id-1",
      identifier_type: "abha_number",
      identifier_value: "12-3456-7890-1234",
      issuing_authority: "ABDM",
      is_verified: false,
    },
  ],
};

describe("PatientSubResourcesSection & Rural/Referral FR-PAT", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("adds guardian, verifies identifier, and withdraws consent with mandatory reason", async () => {
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        jsonResponse(
          {
            data: {
              id: "g-2",
              full_name: "Lakshmi",
              relationship: "Mother",
              phone: null,
              email: null,
              address: null,
              is_primary: false,
              is_legal_guardian: true,
              is_active: true,
            },
          },
          201,
        ),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          data: {
            ...SAMPLE_PATIENT.identifiers[0],
            is_verified: true,
          },
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          data: {
            ...SAMPLE_PATIENT.consents[0],
            consent_status: "withdrawn",
            withdrawal_reason: "Revoked by patient",
          },
        }),
      );

    const onUpdated = vi.fn().mockResolvedValue(undefined);
    render(
      <PatientSubResourcesSection
        patient={SAMPLE_PATIENT}
        language="en"
        onUpdated={onUpdated}
      />,
    );

    // Add guardian
    fireEvent.click(screen.getByRole("button", { name: /\+ Add guardian/i }));
    fireEvent.change(screen.getByLabelText(/New guardian name/i), {
      target: { value: "Lakshmi" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Save guardian/i }));
    expect(await screen.findByText(/Guardian added to patient record/i)).toBeInTheDocument();

    // Verify identifier
    fireEvent.click(screen.getByRole("button", { name: /Verify identifier/i }));
    expect(await screen.findByText(/Identifier verified locally/i)).toBeInTheDocument();

    // Withdraw granted consent via inline confirmation dialog
    fireEvent.click(screen.getByRole("button", { name: /Withdraw consent/i }));
    fireEvent.change(screen.getByLabelText(/Withdrawal reason/i), {
      target: { value: "Revoked by patient" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Confirm withdrawal/i }));
    expect(await screen.findByText(/Consent withdrawn and audited/i)).toBeInTheDocument();

    expect(fetchSpy).toHaveBeenCalledTimes(3);
    expect(onUpdated).toHaveBeenCalledTimes(3);
  });

  it("hides write actions when patient is merged", () => {
    render(
      <PatientSubResourcesSection
        patient={{ ...SAMPLE_PATIENT, identity_status: "merged" }}
        language="en"
        onUpdated={vi.fn()}
      />,
    );

    expect(screen.queryByRole("button", { name: /\+ Add guardian/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Withdraw consent/i })).not.toBeInTheDocument();
  });

  it("submits rural, assisted registration, shared phone owner, and referral fields", async () => {
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(jsonResponse({ data: [] }))
      .mockResolvedValueOnce(
      jsonResponse(
        {
          data: {
            ...SAMPLE_PATIENT,
            id: "22222222-2222-4222-8222-222222222222",
            uhid: "NC-2026-000502",
            guardians: [],
            emergency_contacts: [],
            consents: [],
            identifiers: [],
            duplicate_candidates: [],
          },
        },
        201,
      ),
      );

    render(<PatientRegistrationForm language="en" />);

    fireEvent.change(screen.getByLabelText(/First name/i), { target: { value: "Sita" } });
    fireEvent.change(screen.getByLabelText(/Approximate age/i), { target: { value: "35" } });
    fireEvent.change(screen.getByLabelText(/Registration channel/i), {
      target: { value: "rural" },
    });
    fireEvent.change(screen.getByLabelText(/Mandal \/ Taluk/i), {
      target: { value: "Tadepalli" },
    });
    fireEvent.change(screen.getByLabelText(/Shared family phone belongs to/i), {
      target: { value: "Spouse" },
    });
    fireEvent.click(screen.getByLabelText(/Assisted registration/i));
    fireEvent.change(screen.getByLabelText(/Referral source/i), {
      target: { value: "outreach_camp" },
    });
    fireEvent.change(screen.getByLabelText(/Referring doctor \/ clinic \/ camp/i), {
      target: { value: "Rural Camp" },
    });

    fireEvent.click(screen.getByRole("button", { name: /^Register patient$/i }));

    await waitFor(() => {
      expect(screen.getByText(/Patient registered cleanly/i)).toBeInTheDocument();
    });

    const body = JSON.parse(String(fetchSpy.mock.calls[1][1]?.body));
    expect(body.registration_source).toBe("rural");
    expect(body.is_assisted_registration).toBe(true);
    expect(body.shared_phone_belongs_to).toBe("Spouse");
    expect(body.mandal).toBe("Tadepalli");
    expect(body.referral_source_type).toBe("outreach_camp");
    expect(body.referring_party_name).toBe("Rural Camp");
  });

  it("reuses Idempotency-Key across consent retry, sends IST valid_until, and rotates key on change", async () => {
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockRejectedValueOnce(new TypeError("Network error"))
      .mockResolvedValueOnce(
        jsonResponse(
          {
            data: {
              id: "c-2",
              consent_type: "TELEMED",
              consent_status: "granted",
              captured_at: "2026-12-10T10:00:00Z",
              witness_name: null,
              valid_until: "2026-12-31T18:29:59Z",
            },
          },
          201,
        ),
      )
      .mockResolvedValueOnce(
        jsonResponse(
          {
            data: {
              id: "c-3",
              consent_type: "PROCEDURE",
              consent_status: "denied",
              captured_at: "2026-12-10T10:05:00Z",
              witness_name: null,
            },
          },
          201,
        ),
      );

    const onUpdated = vi.fn().mockResolvedValue(undefined);
    render(
      <PatientSubResourcesSection
        patient={SAMPLE_PATIENT}
        language="en"
        onUpdated={onUpdated}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /\+ Capture consent/i }));
    fireEvent.change(screen.getByLabelText(/Consent type/i), {
      target: { value: "TELEMED" },
    });
    fireEvent.change(screen.getByLabelText(/Valid until \(IST, optional\)/i), {
      target: { value: "2026-12-31" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Record consent/i }));

    expect(await screen.findByText(/Sub-resource action failed/i)).toBeInTheDocument();

    // Exact retry must reuse same Idempotency-Key and encode IST offset
    fireEvent.click(screen.getByRole("button", { name: /Record consent/i }));
    expect(await screen.findByText(/Consent captured cleanly/i)).toBeInTheDocument();

    const firstKey = new Headers(fetchSpy.mock.calls[0][1]?.headers).get("Idempotency-Key");
    const retryKey = new Headers(fetchSpy.mock.calls[1][1]?.headers).get("Idempotency-Key");
    expect(firstKey).toBeTruthy();
    expect(retryKey).toBe(firstKey);
    const body1 = JSON.parse(String(fetchSpy.mock.calls[0][1]?.body));
    expect(body1.valid_until).toBe("2026-12-31T23:59:59+05:30");

    // Different consent payload rotates Idempotency-Key
    fireEvent.click(screen.getByRole("button", { name: /\+ Capture consent/i }));
    fireEvent.change(screen.getByLabelText(/Consent type/i), {
      target: { value: "PROCEDURE" },
    });
    fireEvent.change(screen.getByLabelText(/Explicit consent decision/i), {
      target: { value: "denied" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Record consent/i }));
    expect(await screen.findByText(/Consent captured cleanly/i)).toBeInTheDocument();

    const rotatedKey = new Headers(fetchSpy.mock.calls[2][1]?.headers).get("Idempotency-Key");
    expect(rotatedKey).toBeTruthy();
    expect(rotatedKey).not.toBe(firstKey);
  });

  it("renders merged patient target notice cleanly and disables saves in PatientDirectoryPanel", async () => {
    const mergedDetail = {
      ...SAMPLE_PATIENT,
      identity_status: "merged",
      merged_into_patient_id: "99999999-9999-4999-8999-999999999999",
    };
    vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        jsonResponse({
          data: [
            {
              id: SAMPLE_PATIENT.id,
              uhid: SAMPLE_PATIENT.uhid,
              patient_type: SAMPLE_PATIENT.patient_type,
              first_name: SAMPLE_PATIENT.first_name,
              last_name: SAMPLE_PATIENT.last_name,
              full_name: SAMPLE_PATIENT.full_name,
              date_of_birth: SAMPLE_PATIENT.date_of_birth,
              approximate_age: SAMPLE_PATIENT.approximate_age,
              sex: SAMPLE_PATIENT.sex,
              phone: SAMPLE_PATIENT.phone,
              email: SAMPLE_PATIENT.email,
              village: SAMPLE_PATIENT.village,
              district: SAMPLE_PATIENT.district,
              identity_status: "merged",
              merged_into_patient_id: "99999999-9999-4999-8999-999999999999",
              registered_at: SAMPLE_PATIENT.registered_at,
            },
          ],
          meta: { pagination: { page: 1, page_size: 10, count: 1, total_pages: 1 } },
        }),
      )
      .mockResolvedValueOnce(jsonResponse({ data: mergedDetail }));

    render(<PatientDirectoryPanel language="te" />);
    fireEvent.click(await screen.findByRole("button", { name: /View \/ Edit/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /99999999-9999-4999-8999-999999999999/,
    );
    expect(screen.getByLabelText(/రిఫరల్ గమనికలు/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/సహాయక నమోదు/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /మార్పులను సేవ్ చేయండి/i })).toBeDisabled();
  });
});
