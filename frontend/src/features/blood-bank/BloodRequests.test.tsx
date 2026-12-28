import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { apiRequest, type ApiSuccessEnvelope } from "@/lib/api/client";
import { BloodRequests } from "./BloodRequests";

vi.mock("@/lib/api/client", () => ({ apiRequest: vi.fn() }));

beforeEach(() => {
  vi.resetAllMocks();
});

it("loads the staff queue with review-only controls", async () => {
  vi.mocked(apiRequest).mockResolvedValue({
    data: [],
    meta: { request_id: null, timestamp: "", pagination: null },
    links: null,
  });

  render(<BloodRequests language="en" />);
  expect(await screen.findByText("No requests to display.")).toBeInTheDocument();
  expect(apiRequest).toHaveBeenCalledWith("/blood-bank/requests/?page=1", expect.anything());
  expect(screen.queryByRole("button", { name: /issue|submit request/i })).toBeNull();
});

it("displays total counts, search/priority filtering, pagination, and request details", async () => {
  vi.mocked(apiRequest)
    .mockResolvedValueOnce({
      data: [
        {
          id: "req-1",
          patient_uhid: "LKSH-10021",
          encounter_number: "ENC-1001",
          clinician: "Dr. K. Sharma",
          component: "Packed red cells",
          quantity: 2,
          indication: "Acute surgical anemia",
          priority: "urgent",
          status: "pending_review",
          created_at: "2026-12-13T09:34:00+05:30",
        },
      ],
      meta: {
        request_id: null,
        timestamp: "",
        pagination: {
          page: 1,
          page_size: 20,
          count: 24,
          total_pages: 2,
          next: "/blood-bank/requests/?page=2",
          previous: null,
        },
      },
      links: null,
    })
    .mockResolvedValue({
      data: [],
      meta: {
        request_id: null,
        timestamp: "",
        pagination: { page: 1, page_size: 20, count: 0, total_pages: 1, next: null, previous: null },
      },
      links: null,
    });

  render(<BloodRequests language="en" />);
  expect(await screen.findByText(/Packed red cells × 2/)).toBeInTheDocument();
  expect(screen.getByText(/Total requests:/)).toBeInTheDocument();
  expect(screen.getByText("24")).toBeInTheDocument();
  expect(screen.getByText(/Urgent · Pending review \(intake only\)/)).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "View details" }));
  expect(screen.getByText("Request details")).toBeInTheDocument();
  expect(screen.getByText(/req-1/)).toBeInTheDocument();

  fireEvent.change(screen.getByLabelText("Priority filter"), { target: { value: "urgent" } });
  await waitFor(() =>
    expect(apiRequest).toHaveBeenCalledWith("/blood-bank/requests/?page=1&priority=urgent", expect.anything()),
  );
  expect(
    await screen.findByText("No matching blood requests found. Clear or adjust your search and priority filters."),
  ).toBeInTheDocument();
});

it("surfaces backend permission errors cleanly with retry", async () => {
  vi.mocked(apiRequest)
    .mockRejectedValueOnce({
      error: { code: "PERMISSION_DENIED", message: "Hospital-scoped blood request review permission is required." },
    })
    .mockResolvedValueOnce({
      data: [],
      meta: { request_id: null, timestamp: "", pagination: null },
      links: null,
    });

  render(<BloodRequests language="en" />);
  expect(
    await screen.findByText("Hospital-scoped blood request review permission is required."),
  ).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /try again/i }));
  expect(await screen.findByText("No requests to display.")).toBeInTheDocument();
});

it("submits search queries, renders empty search results clearly, avoids infinite loading on repeated search or clear, and restores full queue on clear", async () => {
  const sampleRow = {
    id: "req-search-1",
    patient_uhid: "LKSH-10021",
    encounter_number: "ENC-1001",
    clinician: "Dr. K. Sharma",
    component: "Platelets",
    quantity: 1,
    indication: "Routine check",
    priority: "routine" as const,
    status: "pending_review",
    created_at: "2026-12-13T09:34:00+05:30",
  };
  vi.mocked(apiRequest).mockImplementation(async (path: string) => {
    if (path.includes("search=NoSuchComponent")) {
      return {
        data: [],
        meta: {
          request_id: null,
          timestamp: "",
          pagination: { page: 1, page_size: 20, count: 0, total_pages: 1, next: null, previous: null },
        },
        links: null,
      };
    }
    return {
      data: [sampleRow],
      meta: {
        request_id: null,
        timestamp: "",
        pagination: { page: 1, page_size: 20, count: 1, total_pages: 1, next: null, previous: null },
      },
      links: null,
    };
  });

  render(<BloodRequests language="en" />);
  expect(await screen.findByText(/Platelets × 1/)).toBeInTheDocument();
  expect(apiRequest).toHaveBeenCalledTimes(1);

  // Typing unsubmitted text and clicking Clear when filters are still default must not reload or hang
  const searchBox = screen.getByLabelText("Search UHID, encounter, component, clinician");
  fireEvent.change(searchBox, { target: { value: "unsubmitted" } });
  fireEvent.click(screen.getByRole("button", { name: "Clear" }));
  expect(searchBox).toHaveValue("");
  expect(screen.getByText(/Platelets × 1/)).toBeInTheDocument();
  expect(screen.queryByText(/loading/i)).toBeNull();
  expect(apiRequest).toHaveBeenCalledTimes(1);

  // Submit search query
  fireEvent.change(searchBox, { target: { value: "Platelets" } });
  fireEvent.click(screen.getByRole("button", { name: "Search" }));
  await waitFor(() =>
    expect(apiRequest).toHaveBeenCalledWith("/blood-bank/requests/?page=1&search=Platelets", expect.anything()),
  );
  expect(await screen.findByText(/Platelets × 1/)).toBeInTheDocument();

  // Submitting the exact same search on page 1 must not enter infinite LoadingState or fire duplicate call
  const callsAfterSearch = vi.mocked(apiRequest).mock.calls.length;
  fireEvent.click(screen.getByRole("button", { name: "Search" }));
  expect(screen.getByText(/Platelets × 1/)).toBeInTheDocument();
  expect(apiRequest).toHaveBeenCalledTimes(callsAfterSearch);

  // Empty search results show distinct empty message
  fireEvent.change(searchBox, { target: { value: "NoSuchComponent" } });
  fireEvent.click(screen.getByRole("button", { name: "Search" }));
  await waitFor(() =>
    expect(apiRequest).toHaveBeenCalledWith(
      "/blood-bank/requests/?page=1&search=NoSuchComponent",
      expect.anything(),
    ),
  );
  expect(
    await screen.findByText("No matching blood requests found. Clear or adjust your search and priority filters."),
  ).toBeInTheDocument();

  // Clicking Clear when filter is active resets to page=1 default query and restores the queue
  fireEvent.click(screen.getByRole("button", { name: "Clear" }));
  await waitFor(() =>
    expect(apiRequest).toHaveBeenLastCalledWith("/blood-bank/requests/?page=1", expect.anything()),
  );
  expect(await screen.findByText(/Platelets × 1/)).toBeInTheDocument();
});

it("navigates between Next and Previous pages cleanly", async () => {
  vi.mocked(apiRequest).mockImplementation(async (path: string) => {
    if (path.includes("page=2")) {
      return {
        data: [
          {
            id: "req-p2",
            patient_uhid: "LKSH-10025",
            encounter_number: "ENC-1005",
            clinician: "Dr. M. Rao",
            component: "Cryoprecipitate",
            quantity: 1,
            indication: "Page 2 row",
            priority: "routine",
            status: "pending_review",
            created_at: "2026-12-13T11:00:00+05:30",
          },
        ],
        meta: {
          request_id: null,
          timestamp: "",
          pagination: {
            page: 2,
            page_size: 20,
            count: 25,
            total_pages: 2,
            next: null,
            previous: "/blood-bank/requests/?page=1",
          },
        },
        links: null,
      };
    }
    return {
      data: [
        {
          id: "req-p1",
          patient_uhid: "LKSH-10021",
          encounter_number: "ENC-1001",
          clinician: "Dr. K. Sharma",
          component: "Packed red cells",
          quantity: 1,
          indication: "Page 1 row",
          priority: "urgent",
          status: "pending_review",
          created_at: "2026-12-13T09:34:00+05:30",
        },
      ],
      meta: {
        request_id: null,
        timestamp: "",
        pagination: {
          page: 1,
          page_size: 20,
          count: 25,
          total_pages: 2,
          next: "/blood-bank/requests/?page=2",
          previous: null,
        },
      },
      links: null,
    };
  });

  render(<BloodRequests language="en" />);
  expect(await screen.findByText(/Packed red cells × 1/)).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Next" }));
  await waitFor(() =>
    expect(apiRequest).toHaveBeenCalledWith("/blood-bank/requests/?page=2", expect.anything()),
  );
  expect(await screen.findByText(/Cryoprecipitate × 1/)).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Previous" }));
  await waitFor(() =>
    expect(apiRequest).toHaveBeenCalledWith("/blood-bank/requests/?page=1", expect.anything()),
  );
  expect(await screen.findByText(/Packed red cells × 1/)).toBeInTheDocument();
});

it("rejects blank component/indication and invalid quantity without POSTing, and regenerates submission_id after editing", async () => {
  let postAttempt = 0;
  vi.mocked(apiRequest).mockImplementation(async (_path, options) => {
    if (options?.method === "POST") {
      postAttempt += 1;
      if (postAttempt === 1) {
        throw { error: { code: "TEMPORARY_FAILURE", message: "First failure." } };
      }
      return { data: {}, meta: { request_id: null, timestamp: "", pagination: null }, links: null };
    }
    return {
      data: [],
      meta: { request_id: null, timestamp: "", pagination: { count: 0, total_pages: 1, next: null, previous: null } },
      links: null,
    };
  });

  render(<BloodRequests language="en" encounterId="enc-1" canSubmit />);
  await screen.findByText("No requests to display.");

  const componentInput = screen.getByLabelText("Requested component");
  const quantityInput = screen.getByLabelText("Quantity");
  const indicationInput = screen.getByLabelText("Clinical indication");
  const form = componentInput.closest("form")!;

  fireEvent.change(componentInput, { target: { value: "   " } });
  fireEvent.change(quantityInput, { target: { value: "2" } });
  fireEvent.change(indicationInput, { target: { value: "Valid note" } });
  fireEvent.submit(form);
  expect(
    await screen.findByText("Enter a non-blank component, indication, and quantity between 1 and 32767."),
  ).toBeInTheDocument();

  fireEvent.change(componentInput, { target: { value: "Platelets" } });
  fireEvent.change(quantityInput, { target: { value: "0" } });
  fireEvent.submit(form);
  expect(
    await screen.findByText("Enter a non-blank component, indication, and quantity between 1 and 32767."),
  ).toBeInTheDocument();
  expect(vi.mocked(apiRequest).mock.calls.some(([, o]) => o?.method === "POST")).toBe(false);

  fireEvent.change(quantityInput, { target: { value: "2" } });
  fireEvent.submit(form);
  expect(await screen.findByText("First failure.")).toBeInTheDocument();

  fireEvent.change(indicationInput, { target: { value: "Updated indication" } });
  fireEvent.submit(form);
  await waitFor(() => expect(screen.getByText("Request recorded for review.")).toBeInTheDocument());

  const postBodies = vi
    .mocked(apiRequest)
    .mock.calls.filter(([, o]) => o?.method === "POST")
    .map(([, o]) => JSON.parse(String(o?.body)));
  expect(postBodies).toHaveLength(2);
  expect(postBodies[0].submission_id).toBeTruthy();
  expect(postBodies[1].submission_id).toBeTruthy();
  expect(postBodies[0].submission_id).not.toBe(postBodies[1].submission_id);
});

it("submits encounter requests with stable submission_id across retry", async () => {
  vi.mocked(apiRequest).mockImplementation(async (_path, options) => {
    if (options?.method === "POST") {
      if (vi.mocked(apiRequest).mock.calls.filter(([, o]) => o?.method === "POST").length === 1) {
        throw { error: { code: "TEMPORARY_FAILURE", message: "Temporary server failure." } };
      }
      return { data: {}, meta: { request_id: null, timestamp: "", pagination: null }, links: null };
    }
    return {
      data: [],
      meta: { request_id: null, timestamp: "", pagination: { count: 0, total_pages: 1, next: null, previous: null } },
      links: null,
    };
  });

  render(<BloodRequests language="en" encounterId="enc-1" canSubmit />);
  await screen.findByText("No requests to display.");

  fireEvent.change(screen.getByLabelText("Requested component"), { target: { value: "Platelets" } });
  fireEvent.change(screen.getByLabelText("Quantity"), { target: { value: "2" } });
  fireEvent.change(screen.getByLabelText("Clinical indication"), { target: { value: "Low platelets" } });

  fireEvent.click(screen.getByRole("button", { name: "Submit request" }));
  expect(await screen.findByText("Temporary server failure.")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Submit request" }));
  await waitFor(() => expect(screen.getByText("Request recorded for review.")).toBeInTheDocument());

  const postBodies = vi
    .mocked(apiRequest)
    .mock.calls.filter(([, o]) => o?.method === "POST")
    .map(([, o]) => JSON.parse(String(o?.body)));
  expect(postBodies).toHaveLength(2);
  expect(postBodies[0].submission_id).toBeTruthy();
  expect(postBodies[0].submission_id).toBe(postBodies[1].submission_id);
});

it("prevents duplicate concurrent submissions on double click and resets state when encounterId changes", async () => {
  let resolvePost: ((value: ApiSuccessEnvelope<unknown>) => void) | null = null;
  vi.mocked(apiRequest).mockImplementation((_path, options) => {
    if (options?.method === "POST") {
      return new Promise<ApiSuccessEnvelope<unknown>>((resolve) => {
        resolvePost = resolve;
      });
    }
    return Promise.resolve({
      data: [],
      meta: { request_id: null, timestamp: "", pagination: { count: 0, total_pages: 1, next: null, previous: null } },
      links: null,
    });
  });

  const { rerender } = render(<BloodRequests language="en" encounterId="enc-a" canSubmit />);
  await screen.findByText("No requests to display.");

  const componentInput = screen.getByLabelText("Requested component");
  const quantityInput = screen.getByLabelText("Quantity");
  const indicationInput = screen.getByLabelText("Clinical indication");
  const form = componentInput.closest("form")!;

  fireEvent.change(componentInput, { target: { value: "Platelets" } });
  fireEvent.change(quantityInput, { target: { value: "2" } });
  fireEvent.change(indicationInput, { target: { value: "   " } });
  fireEvent.submit(form);
  expect(
    await screen.findByText("Enter a non-blank component, indication, and quantity between 1 and 32767."),
  ).toBeInTheDocument();

  fireEvent.change(indicationInput, { target: { value: "Active bleed" } });
  fireEvent.change(quantityInput, { target: { value: "40000" } });
  fireEvent.submit(form);
  expect(
    await screen.findByText("Enter a non-blank component, indication, and quantity between 1 and 32767."),
  ).toBeInTheDocument();

  fireEvent.change(quantityInput, { target: { value: "2" } });
  fireEvent.submit(form);
  fireEvent.submit(form);
  expect(vi.mocked(apiRequest).mock.calls.filter(([, o]) => o?.method === "POST")).toHaveLength(1);

  resolvePost!({ data: {}, meta: { request_id: null, timestamp: "", pagination: null }, links: null });
  await waitFor(() => expect(screen.getByText("Request recorded for review.")).toBeInTheDocument());

  rerender(<BloodRequests language="en" encounterId="enc-b" canSubmit />);
  await waitFor(() =>
    expect(apiRequest).toHaveBeenCalledWith("/blood-bank/encounters/enc-b/requests/?page=1", expect.anything()),
  );
  expect(screen.queryByText("Request recorded for review.")).toBeNull();
});

it("shows role-restricted intake notice for R-17 and expands read-only form preview without enabling submission", async () => {
  vi.mocked(apiRequest).mockResolvedValue({
    data: [],
    meta: { request_id: null, timestamp: "", pagination: { count: 0, total_pages: 1, next: null, previous: null } },
    links: null,
  });

  render(<BloodRequests language="en" roleCode="R-17" />);
  expect(await screen.findByText("Clinician request creation (role-restricted intake)")).toBeInTheDocument();
  expect(screen.getByText("R-17")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /issue|submit request/i })).toBeNull();

  fireEvent.click(screen.getByRole("button", { name: "Show clinician intake form" }));
  expect(screen.getByText("Clinician consultation (R-03) required")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /issue|submit request/i })).toBeNull();
});

it("renders detailed tracking stages, department metadata, status filter, and refresh action", async () => {
  vi.mocked(apiRequest).mockResolvedValue({
    data: [
      {
        id: "req-track-1",
        encounter_id: "11111111-1111-4111-8111-111111111111",
        patient_uhid: "LKSH-20045",
        encounter_number: "ENC-2045",
        encounter_status: "in_progress",
        department_code: "OPD-GEN",
        department_name: "General OPD",
        clinician: "Dr. M. Nair",
        component: "Fresh Frozen Plasma (FFP)",
        quantity: 2,
        indication: "Coagulopathy review",
        priority: "urgent",
        status: "pending_review",
        tracking: {
          current_stage: "intake_recorded",
          intake_recorded_at: "2026-12-28T07:00:00+05:30",
          fulfillment_blocked: true,
          next_gate: "clinical_governance_and_lab_screening",
          blocked_gates: [
            "inventory_custody_unavailable",
            "fr_lab_screening_contract_unavailable",
            "transfusion_release_policy_pending",
          ],
        },
        created_at: "2026-12-28T07:00:00+05:30",
        updated_at: "2026-12-28T07:00:00+05:30",
      },
    ],
    meta: { request_id: null, timestamp: "", pagination: { count: 1, total_pages: 1, next: null, previous: null } },
    links: null,
  });

  render(<BloodRequests language="en" roleCode="R-17" />);
  expect(await screen.findByText(/Fresh Frozen Plasma \(FFP\) × 2/)).toBeInTheDocument();
  expect(screen.getByText(/OPD-GEN/)).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "View details" }));
  expect(screen.getByText("Request tracking & governance gates")).toBeInTheDocument();
  expect(screen.getByText("1. Clinical intake recorded")).toBeInTheDocument();
  expect(screen.getByText("2. Blood bank hospital queue review")).toBeInTheDocument();
  expect(screen.getByText("3. FR-LAB screening & compatibility verification")).toBeInTheDocument();
  expect(screen.getByText("4. Inventory custody, reservation & blood issue")).toBeInTheDocument();
  expect(screen.getByText(/General OPD \(OPD-GEN\)/)).toBeInTheDocument();
  expect(screen.getByText(/FR-LAB infectious screening & compatibility contract unavailable/)).toBeInTheDocument();

  fireEvent.change(screen.getByLabelText("Status filter"), { target: { value: "pending_review" } });
  await waitFor(() =>
    expect(apiRequest).toHaveBeenCalledWith(
      "/blood-bank/requests/?page=1&status=pending_review",
      expect.anything(),
    ),
  );

  const callsBeforeRefresh = vi.mocked(apiRequest).mock.calls.length;
  fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
  await waitFor(() => expect(vi.mocked(apiRequest).mock.calls.length).toBeGreaterThan(callsBeforeRefresh));
});

it("validates explicit encounter UUID when canSubmit is enabled without prebound encounter and locks completed consultations", async () => {
  const validEncounterId = "22222222-2222-4222-8222-222222222222";
  vi.mocked(apiRequest).mockImplementation(async (_path, options) => {
    if (options?.method === "POST") {
      return {
        data: {
          id: "req-created-1",
          patient_uhid: "LKSH-30001",
          encounter_number: "ENC-3001",
          clinician: "Dr. R. Rao",
          component: "Platelets",
          quantity: 1,
          indication: "Post-op standby",
          priority: "urgent",
          status: "pending_review",
          created_at: "2026-12-28T07:10:00+05:30",
        },
        meta: { request_id: null, timestamp: "", pagination: null },
        links: null,
      };
    }
    return {
      data: [],
      meta: { request_id: null, timestamp: "", pagination: { count: 0, total_pages: 1, next: null, previous: null } },
      links: null,
    };
  });

  const { rerender } = render(<BloodRequests language="en" canSubmit />);
  await screen.findByText("No requests to display.");

  const encounterInput = screen.getByLabelText("Encounter UUID");
  fireEvent.change(encounterInput, { target: { value: "invalid-id" } });
  fireEvent.change(screen.getByLabelText("Requested component"), { target: { value: "Platelets" } });
  fireEvent.change(screen.getByLabelText("Quantity"), { target: { value: "1" } });
  fireEvent.change(screen.getByLabelText("Clinical indication"), { target: { value: "Post-op standby" } });
  fireEvent.submit(encounterInput.closest("form")!);

  expect(await screen.findByText("Enter a valid active OPD encounter UUID before submitting.")).toBeInTheDocument();
  expect(vi.mocked(apiRequest).mock.calls.some(([, o]) => o?.method === "POST")).toBe(false);

  fireEvent.change(encounterInput, { target: { value: validEncounterId } });
  fireEvent.change(screen.getByLabelText("Priority"), { target: { value: "urgent" } });
  fireEvent.submit(encounterInput.closest("form")!);

  await waitFor(() =>
    expect(apiRequest).toHaveBeenCalledWith(
      `/blood-bank/encounters/${validEncounterId}/requests/`,
      expect.objectContaining({ method: "POST" }),
    ),
  );
  expect(await screen.findByText(/req-created-1/)).toBeInTheDocument();

  rerender(<BloodRequests language="en" encounterId="enc-closed" canSubmit={false} />);
  expect(
    await screen.findByText("Consultation is not in progress; blood component request submission is locked."),
  ).toBeInTheDocument();
});
