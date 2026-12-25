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
        pagination: { page: 1, page_size: 20, count: 24, total_pages: 2, next: "/blood-bank/requests/?page=2", previous: null },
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

it("submits search queries, avoids infinite loading on repeated search or clear, and resets active filters", async () => {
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
  vi.mocked(apiRequest).mockResolvedValue({
    data: [sampleRow],
    meta: {
      request_id: null,
      timestamp: "",
      pagination: { page: 1, page_size: 20, count: 1, total_pages: 1, next: null, previous: null },
    },
    links: null,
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

  // Clicking Clear when filter is active resets to page=1 default query
  fireEvent.click(screen.getByRole("button", { name: "Clear" }));
  await waitFor(() =>
    expect(apiRequest).toHaveBeenLastCalledWith("/blood-bank/requests/?page=1", expect.anything()),
  );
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
          pagination: { page: 2, page_size: 20, count: 25, total_pages: 2, next: null, previous: "/blood-bank/requests/?page=1" },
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
        pagination: { page: 1, page_size: 20, count: 25, total_pages: 2, next: "/blood-bank/requests/?page=2", previous: null },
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

  // Blank input validation
  fireEvent.change(componentInput, { target: { value: "   " } });
  fireEvent.change(quantityInput, { target: { value: "2" } });
  fireEvent.change(indicationInput, { target: { value: "Valid note" } });
  fireEvent.submit(form);
  expect(
    await screen.findByText("Enter a non-blank component, indication, and quantity between 1 and 32767."),
  ).toBeInTheDocument();

  // Invalid quantity validation (0)
  fireEvent.change(componentInput, { target: { value: "Platelets" } });
  fireEvent.change(quantityInput, { target: { value: "0" } });
  fireEvent.submit(form);
  expect(
    await screen.findByText("Enter a non-blank component, indication, and quantity between 1 and 32767."),
  ).toBeInTheDocument();
  expect(vi.mocked(apiRequest).mock.calls.some(([, o]) => o?.method === "POST")).toBe(false);

  // Submit valid request -> fails -> edit indication -> retry generates new submission_id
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
