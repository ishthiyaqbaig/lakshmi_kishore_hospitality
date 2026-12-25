import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PatientRegistrationForm } from "./PatientRegistrationForm";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("PatientRegistrationForm", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders English and Telugu registration copy and validates required demographics", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    const { rerender } = render(<PatientRegistrationForm language="en" />);

    expect(screen.getByText(/Register new patient/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/First name/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /^Register patient$/i }));
    expect(await screen.findByText(/First name is required/i)).toBeInTheDocument();
    expect(
      screen.getByText(/Provide date of birth or approximate age/i),
    ).toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();

    rerender(<PatientRegistrationForm language="te" />);
    expect(screen.getByText(/కొత్త రోగి నమోదు/i)).toBeInTheDocument();
  });

  it("submits without phone/email and omits guardian, emergency contact, and consents unless selected", async () => {
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        jsonResponse({
          success: true,
          data: [],
          meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null },
          links: null,
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse(
          {
            success: true,
            data: {
              id: "11111111-1111-4111-8111-111111111111",
              uhid: "NC-2026-000001",
              full_name: "Lakshmi Devi",
              first_name: "Lakshmi",
              middle_name: null,
              last_name: "Devi",
              date_of_birth: null,
              approximate_age: 42,
              sex: "female",
              blood_group: null,
              phone: null,
              mobile_secondary: null,
              email: null,
              preferred_language: "te",
              address_line: null,
              address_line_2: null,
              village: null,
              mandal: null,
              district: "Guntur",
              state: "Andhra Pradesh",
              pin_code: null,
              registration_source: "counter",
              registration_facility: "hospital",
              status: "active",
              identifiers: [],
              guardians: [],
              emergency_contacts: [],
              consents: [],
              duplicate_candidates: [
                {
                  patient_id: "22222222-2222-4222-8222-222222222222",
                  uhid: "NC-2026-000000",
                  full_name: "Lakshmi Devi",
                  phone_masked: "XXXXXX9999",
                  match_score: 0.9,
                  reasons: ["exact_normalized_name_and_approx_age"],
                },
              ],
              registration_fee_outbox_id: null,
              created_at: "2026-12-04T10:00:00Z",
            },
            meta: { idempotency_replayed: false },
          },
          201,
        ),
      );

    render(<PatientRegistrationForm language="en" />);

    fireEvent.change(screen.getByLabelText(/First name/i), {
      target: { value: "Lakshmi" },
    });
    fireEvent.change(screen.getByLabelText(/Last name/i), {
      target: { value: "Devi" },
    });
    fireEvent.change(screen.getByLabelText(/Approximate age/i), {
      target: { value: "42" },
    });
    fireEvent.change(screen.getByLabelText(/Sex/i), {
      target: { value: "female" },
    });
    fireEvent.change(screen.getByLabelText(/District/i), {
      target: { value: "Guntur" },
    });

    fireEvent.click(screen.getByRole("button", { name: /^Register patient$/i }));

    await waitFor(() => {
      expect(screen.getByText(/Patient registered cleanly/i)).toBeInTheDocument();
    });

    expect(screen.getAllByText(/NC-2026-000001/).length).toBeGreaterThanOrEqual(1);
    expect(
      screen.getByText(/Advisory potential duplicate records detected/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/NC-2026-000000/)).toBeInTheDocument();
    expect(screen.getByText(/Guardians recorded: 0/i)).toBeInTheDocument();
    expect(screen.getByText(/Explicit consents recorded: 0/i)).toBeInTheDocument();
    expect(
      screen.getByRole("status", { name: "Patient Portal enrollment status" }),
    ).toHaveTextContent(/does not create or link an IAM account/i);
    expect(
      screen.getByRole("status", { name: "Patient Portal enrollment status" }),
    ).toHaveTextContent(/UHID or contact number alone is not proof/i);
    expect(
      screen.getByRole("status", { name: "Patient Portal enrollment status" }),
    ).toHaveTextContent(/Account activation is not available yet/i);
    expect(
      screen.getByRole("status", { name: "Patient Portal enrollment status" }),
    ).toHaveTextContent(/No password, OTP, IAM account, or Patient Portal access has been issued/i);

    expect(fetchSpy).toHaveBeenCalledTimes(2);
    const [duplicateUrl] = fetchSpy.mock.calls[0];
    expect(String(duplicateUrl)).toContain("/api/v1/patients/duplicate-candidates/");
    const [url, init] = fetchSpy.mock.calls[1];
    expect(url).toBe("/api/v1/patients/");
    const sentHeaders = new Headers(init?.headers);
    expect(sentHeaders.get("Idempotency-Key")).toBeTruthy();

    const parsedBody = JSON.parse(String(init?.body));
    expect(parsedBody.phone).toBeNull();
    expect(parsedBody.email).toBeNull();
    expect(parsedBody.guardian).toBeNull();
    expect(parsedBody.emergency_contact).toBeNull();
    expect(parsedBody.consents).toEqual([]);
  });

  it("shows pre-registration duplicate candidates and waits for an explicit review decision", async () => {
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        jsonResponse({
          success: true,
          data: [
            {
              patient_id: "22222222-2222-4222-8222-222222222222",
              uhid: "NC-2026-000010",
              full_name: "Sita Rao",
              date_of_birth: null,
              approximate_age: 36,
              sex: "female",
              phone_masked: null,
              village: null,
              district: null,
              match_score: 40,
              matched_on: ["name_partial"],
              advisory_only: true,
            },
          ],
          meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null },
          links: null,
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse(
          {
            success: true,
            data: {
              id: "11111111-1111-4111-8111-111111111111",
              uhid: "NC-2026-000011",
              full_name: "Sita Rao",
              first_name: "Sita",
              middle_name: null,
              last_name: "Rao",
              date_of_birth: null,
              approximate_age: 36,
              sex: null,
              blood_group: null,
              phone: null,
              mobile_secondary: null,
              email: null,
              preferred_language: "en",
              address_line: null,
              address_line_2: null,
              village: null,
              mandal: null,
              district: null,
              state: null,
              pin_code: null,
              identity_status: "unverified",
              merged_into_patient_id: null,
              registration_source: "counter",
              is_assisted_registration: false,
              shared_phone_belongs_to: null,
              referral_source_type: null,
              referring_party_name: null,
              referring_contact: null,
              referral_notes: null,
              registered_at: "2026-12-17T00:00:00Z",
              guardians: [],
              emergency_contacts: [],
              consents: [],
              identifiers: [],
              duplicate_candidates: [],
            },
            meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null },
            links: null,
          },
          201,
        ),
      );

    render(<PatientRegistrationForm language="en" />);
    fireEvent.change(screen.getByLabelText(/First name/i), { target: { value: "Sita" } });
    fireEvent.change(screen.getByLabelText(/Last name/i), { target: { value: "Rao" } });
    fireEvent.change(screen.getByLabelText(/Approximate age/i), { target: { value: "36" } });

    fireEvent.click(screen.getByRole("button", { name: /^Register patient$/i }));
    expect(await screen.findByText(/Potential matching patient records found/i)).toBeInTheDocument();
    expect(screen.getByText("NC-2026-000010")).toBeInTheDocument();
    expect(fetchSpy).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: /Continue registration after review/i }));
    await waitFor(() => expect(screen.getByText(/Patient registered cleanly/i)).toBeInTheDocument());
    expect(fetchSpy).toHaveBeenCalledTimes(2);
    expect(fetchSpy.mock.calls[1][0]).toBe("/api/v1/patients/");
  });

  it("reuses Idempotency-Key on unchanged network retry and rotates key on payload edit", async () => {
    const emptyDuplicateResponse = () =>
      jsonResponse({
        success: true,
        data: [],
        meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null },
        links: null,
      });
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(emptyDuplicateResponse())
      .mockRejectedValueOnce(new TypeError("Network error"))
      .mockResolvedValueOnce(emptyDuplicateResponse())
      .mockResolvedValueOnce(
        jsonResponse(
          {
            success: false,
            error: {
              code: "SHARED_DEPENDENCY_PENDING",
              message: "Pending A-CP01",
            },
          },
          503,
        ),
      )
      .mockResolvedValueOnce(emptyDuplicateResponse())
      .mockResolvedValueOnce(
        jsonResponse(
          {
            success: false,
            error: {
              code: "PERMISSION_DENIED",
              message: "Reception scope required",
            },
          },
          403,
        ),
      );

    render(<PatientRegistrationForm language="en" />);
    fireEvent.change(screen.getByLabelText(/First name/i), {
      target: { value: "Ramesh" },
    });
    fireEvent.change(screen.getByLabelText(/Approximate age/i), {
      target: { value: "35" },
    });

    fireEvent.click(screen.getByRole("button", { name: /^Register patient$/i }));
    expect(
      await screen.findByText(/Retrying will reuse your safe Idempotency-Key/i),
    ).toBeInTheDocument();

    // Retry unchanged payload: exact same Idempotency-Key must be reused
    fireEvent.click(screen.getByRole("button", { name: /^Register patient$/i }));
    expect(
      await screen.findByText(/SHARED_DEPENDENCY_PENDING: Pending A-CP01/i),
    ).toBeInTheDocument();

    const key1 = new Headers(fetchSpy.mock.calls[1][1]?.headers).get(
      "Idempotency-Key",
    );
    const key2 = new Headers(fetchSpy.mock.calls[3][1]?.headers).get(
      "Idempotency-Key",
    );
    expect(key1).toBeTruthy();
    expect(key1).toBe(key2);

    // Edit payload -> key must rotate automatically
    fireEvent.change(screen.getByLabelText(/First name/i), {
      target: { value: "Ramesh Babu" },
    });
    fireEvent.click(screen.getByRole("button", { name: /^Register patient$/i }));
    expect(
      await screen.findByText(/PERMISSION_DENIED: Reception scope required/i),
    ).toBeInTheDocument();

    const key3 = new Headers(fetchSpy.mock.calls[5][1]?.headers).get(
      "Idempotency-Key",
    );
    expect(key3).toBeTruthy();
    expect(key3).not.toBe(key2);
  });
});
