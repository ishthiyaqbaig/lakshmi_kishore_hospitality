import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { FinanceSubledgerPanel } from "./FinanceSubledgerPanel";

const apiMock = vi.hoisted(() => ({ apiRequest: vi.fn() }));
vi.mock("@/lib/api/client", () => ({ apiRequest: apiMock.apiRequest }));

const debtor = { id: "debtor-1", code: "D-1", name: "Synthetic Customer" };
const supplier = {
  id: "supplier-1",
  supplier_code: "S-1",
  name: "Synthetic Supplier",
};

describe("FinanceSubledgerPanel", () => {
  beforeEach(() => {
    apiMock.apiRequest.mockReset();
    apiMock.apiRequest.mockImplementation(async (path: string) => {
      if (path.includes("/invoices/"))
        return { data: [], meta: { pagination: { page: 1, total_pages: 1 } } };
      if (path.includes("/accounts/")) return { data: [debtor] };
      if (path === `/finance/subledger/ap/suppliers/${supplier.id}/`)
        return {
          data: {
            ...supplier,
            email: "supplier@example.invalid",
            payment_terms_days: 30,
          },
        };
      if (path.includes("/suppliers/")) return { data: [supplier] };
      if (path.includes("/reports/"))
        return {
          data: [], meta: { summary: { side: "receivable", total_outstanding: "0.00" } },
        };
      if (path.includes("/ageing/"))
        return { data: [], meta: { pagination: { page: 1, total_pages: 1 } } };
      return { data: {} };
    });
  });

  it("renders paginated ageing rows with the full server total", async () => {
    apiMock.apiRequest.mockImplementation(async (path: string) => path.includes("/reports/")
      ? { data: [{ invoice_id: "1", party: "Fixture", invoice_number: "AR1", outstanding: "2.00",
          age_bucket: "current" }], meta: { summary: {total_outstanding: "95.00"} } }
      : { data: [], meta: {pagination: null} });
    render(<FinanceSubledgerPanel side="ar" canCreate={false} canApprove={false} canReport />);
    expect(await screen.findByText(/outstanding 95.00 INR/)).toBeInTheDocument();
    expect(screen.getByText(/Fixture · AR1/)).toBeInTheDocument();
  });

  it("submits the supplier reference, plan date and exact rounded amount", async () => {
    render(<FinanceSubledgerPanel side="ap" canCreate canApprove={false} canReport={false} />);
    await screen.findAllByRole("option", { name: /Synthetic Supplier/ });
    for (const [name, value] of Object.entries({
      "Customer or supplier": supplier.id, "Invoice number": "FIX",
      "Invoice date": "2026-12-01", "Due date": "2026-12-31",
      "Evidence reference": "DOC-1", "Planned payment date": "2026-12-20",
      Description: "Fixture", "Line 1 description": "Item",
      "Line 1 quantity": "1.005", "Line 1 unit price": "1.00",
    })) fireEvent.change(screen.getByLabelText(name), { target: { value } });
    fireEvent.click(screen.getByText("Register supplier invoice"));
    await waitFor(() => expect(apiMock.apiRequest).toHaveBeenCalledWith(
      "/finance/subledger/ap/invoices/", expect.objectContaining({ method: "POST" })));
    const call = apiMock.apiRequest.mock.calls.find(([, options]) => options?.method === "POST");
    expect(JSON.parse(call![1].body)).toMatchObject({
      source_reference: "DOC-1", planned_payment_date: "2026-12-20", amount: "1.01",
    });
  });

  it("submits validated invoice lines and a calculated total to the Finance API", async () => {
    render(<FinanceSubledgerPanel side="ar" canCreate canApprove canReport />);
    await screen.findAllByRole("option", { name: /Synthetic Customer/ });
    fireEvent.change(screen.getByLabelText("Customer or supplier"), {
      target: { value: debtor.id },
    });
    fireEvent.change(screen.getByLabelText("Invoice number"), {
      target: { value: "SYN-LINE-001" },
    });
    fireEvent.change(screen.getByLabelText("Invoice date"), {
      target: { value: "2026-12-17" },
    });
    fireEvent.change(screen.getByLabelText("Due date"), {
      target: { value: "2026-12-31" },
    });
    fireEvent.change(screen.getByLabelText("Description"), {
      target: { value: "Synthetic line test" },
    });
    fireEvent.change(screen.getByLabelText("Line 1 description"), {
      target: { value: "Synthetic consult" },
    });
    fireEvent.change(screen.getByLabelText("Line 1 quantity"), {
      target: { value: "2" },
    });
    fireEvent.change(screen.getByLabelText("Line 1 unit price"), {
      target: { value: "50.25" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add invoice line" }));
    fireEvent.change(screen.getByLabelText("Line 2 description"), {
      target: { value: "Synthetic supply" },
    });
    fireEvent.change(screen.getByLabelText("Line 2 quantity"), {
      target: { value: "1" },
    });
    fireEvent.change(screen.getByLabelText("Line 2 unit price"), {
      target: { value: "10.00" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create receivable" }));

    await waitFor(() =>
      expect(apiMock.apiRequest).toHaveBeenCalledWith(
        expect.stringContaining("/finance/subledger/ar/invoices/"),
        expect.objectContaining({ method: "POST" }),
      ),
    );
    const request = apiMock.apiRequest.mock.calls.find(
      ([path, options]) =>
        path === "/finance/subledger/ar/invoices/" &&
        options?.method === "POST",
    );
    expect(request).toBeDefined();
    if (!request) throw new Error("Invoice creation request was not captured");
    expect(JSON.parse(request[1].body as string)).toMatchObject({
      amount: "110.50",
      lines: [
        {
          description: "Synthetic consult",
          quantity: "2",
          unit_price: "50.25",
        },
        { description: "Synthetic supply", quantity: "1", unit_price: "10.00" },
      ],
    });
  });

  it("requests a party statement through the persisted Finance reporting API", async () => {
    render(
      <FinanceSubledgerPanel
        side="ar"
        canCreate={false}
        canApprove={false}
        canReport
      />,
    );
    await screen.findByText(/Ageing/);
    fireEvent.change(screen.getByLabelText("Finance report"), {
      target: { value: "statement" },
    });
    fireEvent.change(screen.getByLabelText("Report party"), {
      target: { value: debtor.id },
    });
    fireEvent.click(screen.getByRole("button", { name: "Run report" }));
    await waitFor(() =>
      expect(apiMock.apiRequest).toHaveBeenCalledWith(
        expect.stringContaining(
          `/finance/subledger/ar/statements/${debtor.id}/`,
        ),
      ),
    );
  });

  it("loads the selected supplier account detail from the Finance API", async () => {
    render(
      <FinanceSubledgerPanel
        side="ap"
        canCreate={false}
        canApprove={false}
        canReport
      />,
    );
    await screen.findAllByRole("option", { name: /Synthetic Supplier/ });
    fireEvent.change(screen.getByLabelText("Invoice party filter"), {
      target: { value: supplier.id },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "View supplier account" }),
    );

    expect(
      await screen.findByText("supplier@example.invalid"),
    ).toBeInTheDocument();
    expect(apiMock.apiRequest).toHaveBeenCalledWith(
      `/finance/subledger/ap/suppliers/${supplier.id}/`,
    );
  });
});
