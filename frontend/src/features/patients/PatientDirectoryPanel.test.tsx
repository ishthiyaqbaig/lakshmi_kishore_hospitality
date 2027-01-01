import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PatientDirectoryPanel } from "./PatientDirectoryPanel";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const SAMPLE_SUMMARY = {
  id: "11111111-1111-4111-8111-111111111111",
  uhid: "NC-2026-000101",
  patient_type: "regular",
  first_name: "Arjun",
  last_name: "Reddy",
  full_name: "Arjun Reddy",
  date_of_birth: null,
  approximate_age: 34,
  sex: "male",
  phone: "9876501111",
  email: null,
  village: "Tadepalli",
  district: "Guntur",
  identity_status: "unverified",
  portal_account_linked: false,
  registered_at: "2026-12-05T10:00:00Z",
};

const SAMPLE_DETAIL = {
  ...SAMPLE_SUMMARY,
  middle_name: null,
  gender_identity: null,
  blood_group: null,
  mobile_secondary: null,
  preferred_language: "en",
  address_line: "Main Road",
  address_line_2: null,
  mandal: null,
  state: "Andhra Pradesh",
  pin_code: "522501",
  registration_source: "counter",
  guardians: [
    {
      id: "g-1",
      full_name: "Srinivas Reddy",
      relationship: "Father",
      phone: "9876509999",
      email: null,
      address: null,
      is_primary: true,
      is_legal_guardian: false,
      is_active: true,
    },
  ],
  emergency_contacts: [],
  consents: [],
  identifiers: [],
};

describe("PatientDirectoryPanel (P01-B-CP02)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("handles 403/network error retry, empty state, and search/pagination queries", async () => {
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        jsonResponse(
          {
            error: {
              code: "AUTH_PERMISSION_DENIED",
              message: "Reception scope required",
            },
          },
          403,
        ),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          data: [SAMPLE_SUMMARY],
          meta: {
            pagination: {
              page: 1,
              page_size: 10,
              count: 1,
              total_pages: 1,
              next: null,
              previous: null,
            },
          },
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          data: [],
          meta: {
            pagination: {
              page: 1,
              page_size: 10,
              count: 0,
              total_pages: 1,
              next: null,
              previous: null,
            },
          },
        }),
      );

    render(<PatientDirectoryPanel language="en" />);

    expect(
      await screen.findByText(/AUTH_PERMISSION_DENIED: Reception scope required/i),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Try again/i }));
    expect(await screen.findByText("NC-2026-000101")).toBeInTheDocument();
    expect(screen.getByText("Arjun Reddy")).toBeInTheDocument();

    // Trigger search filter yielding empty state
    fireEvent.change(screen.getByLabelText(/Search patients by UHID, name, or phone/i), {
      target: { value: "NoSuchPatient" },
    });
    fireEvent.click(screen.getByRole("button", { name: /^Search patients$/i }));

    expect(await screen.findByText(/No matching patients found/i)).toBeInTheDocument();
    expect(fetchSpy.mock.calls[2][0]).toContain("search=NoSuchPatient");
  });

  it("opens patient detail, validates edits, submits PATCH without immutable fields, and persists update", async () => {
    const updatedDetail = {
      ...SAMPLE_DETAIL,
      first_name: "Arjun Rao",
      full_name: "Arjun Rao Reddy",
      district: "Krishna",
      phone: null,
    };

    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        jsonResponse({
          data: [SAMPLE_SUMMARY],
          meta: {
            pagination: {
              page: 1,
              page_size: 10,
              count: 1,
              total_pages: 1,
              next: null,
              previous: null,
            },
          },
        }),
      )
      .mockResolvedValueOnce(jsonResponse({ data: SAMPLE_DETAIL }))
      .mockResolvedValueOnce(jsonResponse({ data: updatedDetail }))
      .mockResolvedValueOnce(
        jsonResponse({
          data: [{ ...SAMPLE_SUMMARY, first_name: "Arjun Rao", full_name: "Arjun Rao Reddy", district: "Krishna", phone: null }],
          meta: {
            pagination: {
              page: 1,
              page_size: 10,
              count: 1,
              total_pages: 1,
              next: null,
              previous: null,
            },
          },
        }),
      );

    render(<PatientDirectoryPanel language="en" />);

    fireEvent.click(await screen.findByRole("button", { name: /View \/ Edit/i }));
    expect(await screen.findByDisplayValue("Arjun")).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Patient Portal account link status" })).toHaveTextContent(
      "No IAM account is linked to this Patient record.",
    );
    expect(
      screen.getByRole("button", { name: "Verify Patient identity first" }),
    ).toBeDisabled();

    // Validation blocks blank first name before network call
    fireEvent.change(screen.getByLabelText(/First name/i), { target: { value: "   " } });
    fireEvent.click(screen.getByRole("button", { name: /Save changes/i }));
    expect(await screen.findByText(/First name is required/i)).toBeInTheDocument();
    expect(fetchSpy).toHaveBeenCalledTimes(2);

    // Valid edit clears optional phone & updates first name and district
    fireEvent.change(screen.getByLabelText(/First name/i), { target: { value: "Arjun Rao" } });
    fireEvent.change(screen.getByLabelText(/Mobile phone/i), { target: { value: "" } });
    fireEvent.change(screen.getByLabelText(/District/i), { target: { value: "Krishna" } });
    fireEvent.click(screen.getByRole("button", { name: /Save changes/i }));

    await waitFor(() => {
      expect(
        screen.getByText(/Saved demographic updates for NC-2026-000101/i),
      ).toBeInTheDocument();
    });

    const [patchUrl, patchInit] = fetchSpy.mock.calls[2];
    expect(patchUrl).toBe(`/api/v1/patients/${SAMPLE_SUMMARY.id}/`);
    expect(patchInit?.method).toBe("PATCH");
    const patchBody = JSON.parse(String(patchInit?.body));
    expect(patchBody.first_name).toBe("Arjun Rao");
    expect(patchBody.phone).toBeNull();
    expect(patchBody.uhid).toBeUndefined();
    expect(patchBody.id).toBeUndefined();
    expect(patchBody.identity_status).toBeUndefined();
  });

  it("validates duplicate lookup filters and renders advisory masked matches", async () => {
    vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        jsonResponse({
          data: [],
          meta: { pagination: { page: 1, page_size: 10, count: 0, total_pages: 1, next: null, previous: null } },
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          data: [
            {
              patient_id: "22222222-2222-4222-8222-222222222222",
              uhid: "NC-2026-000202",
              full_name: "Kiran Rao",
              date_of_birth: null,
              approximate_age: 40,
              sex: "male",
              phone_masked: "******3210",
              village: "Mangalagiri",
              district: "Guntur",
              match_score: 50,
              matched_on: ["phone"],
              advisory_only: true,
            },
          ],
        }),
      );

    render(<PatientDirectoryPanel language="en" />);
    await screen.findByText(/No matching patients found/i);

    fireEvent.click(screen.getByRole("button", { name: /Check duplicates/i }));
    expect(await screen.findByText(/Provide at least one filter/i)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/Patient name/i), { target: { value: "Kiran" } });
    fireEvent.click(screen.getByRole("button", { name: /Check duplicates/i }));

    expect(await screen.findByText("NC-2026-000202")).toBeInTheDocument();
    expect(screen.getByText(/\(\*\*\*\*\*\*3210\)/)).toBeInTheDocument();
  });
});
