import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as insuranceApi from "./api";
import { InsuranceSetupWorkspace } from "./InsuranceSetupWorkspace";
import type { InsurerMaster } from "./types";

const insurer: InsurerMaster = {
  id: "insurer-1",
  insurer_code: "TEST",
  name: "Test Insurer",
  insurer_type: "private_insurer",
  payer_category: "INSURANCE",
  irdai_registration_no: "",
  supports_cashless: true,
  contact_email: "",
  helpline_number: "",
  is_active: true,
};

describe("InsuranceSetupWorkspace idempotency lifecycle", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(insuranceApi, "listInsurers").mockResolvedValue([]);
  });

  function renderInsurerForm() {
    render(<InsuranceSetupWorkspace activeTab="Insurers" />);
    return screen.findByLabelText("Insurer code");
  }

  async function fillInsurerForm(code: string) {
    fireEvent.change(await screen.findByLabelText("Insurer code"), {
      target: { value: code },
    });
    fireEvent.change(screen.getByLabelText("Insurer name"), {
      target: { value: "Test Insurer" },
    });
  }

  it("reuses the key on retry, changes it when payload changes, and creates a new key after success", async () => {
    const create = vi.spyOn(insuranceApi, "createInsurer");
    create
      .mockRejectedValueOnce(new Error("Temporary network failure"))
      .mockRejectedValueOnce(new Error("Temporary network failure"))
      .mockResolvedValueOnce(insurer)
      .mockResolvedValueOnce(insurer);
    await renderInsurerForm();

    await fillInsurerForm("RETRY");
    fireEvent.click(screen.getByRole("button", { name: "Save record" }));
    await screen.findByText("Temporary network failure");
    fireEvent.click(screen.getByRole("button", { name: "Save record" }));
    await waitFor(() => expect(create).toHaveBeenCalledTimes(2));

    const firstKey = create.mock.calls[0][1];
    expect(firstKey).toBeTruthy();
    expect(create.mock.calls[1][1]).toBe(firstKey);

    await fillInsurerForm("CHANGED");
    fireEvent.click(screen.getByRole("button", { name: "Save record" }));
    await waitFor(() => expect(create).toHaveBeenCalledTimes(3));
    const changedKey = create.mock.calls[2][1];
    expect(changedKey).not.toBe(firstKey);

    await fillInsurerForm("AFTER-SUCCESS");
    fireEvent.click(screen.getByRole("button", { name: "Save record" }));
    await waitFor(() => expect(create).toHaveBeenCalledTimes(4));
    expect(create.mock.calls[3][1]).not.toBe(changedKey);
  });

  it("ignores duplicate submit events while one request is pending", async () => {
    let finishRequest: ((value: InsurerMaster) => void) | undefined;
    const create = vi.spyOn(insuranceApi, "createInsurer").mockImplementation(
      () =>
        new Promise((resolve) => {
          finishRequest = resolve;
        }),
    );
    await renderInsurerForm();
    await fillInsurerForm("ONCE");
    const save = screen.getByRole("button", { name: "Save record" });

    fireEvent.click(save);
    fireEvent.click(save);

    await waitFor(() => expect(create).toHaveBeenCalledTimes(1));
    finishRequest?.(insurer);
    await waitFor(() => expect(screen.getByRole("status")).toBeInTheDocument());
  });

  it("allows an insurer master to be edited or safely deactivated", async () => {
    vi.spyOn(insuranceApi, "listInsurers").mockResolvedValue([insurer]);
    const update = vi
      .spyOn(insuranceApi, "createInsurer")
      .mockResolvedValue(insurer);
    render(<InsuranceSetupWorkspace activeTab="Insurers" />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    expect(
      ((await screen.findByLabelText("Insurer name")) as HTMLInputElement)
        .value,
    ).toBe("Test Insurer");
    fireEvent.click(screen.getByRole("button", { name: "Save record" }));
    await waitFor(() =>
      expect(update).toHaveBeenCalledWith(
        expect.objectContaining({ insurer_code: "TEST", is_active: true }),
        expect.any(String),
      ),
    );

    fireEvent.click(await screen.findByRole("button", { name: "Deactivate" }));
    await waitFor(() =>
      expect(update).toHaveBeenLastCalledWith(
        expect.objectContaining({ insurer_code: "TEST", is_active: false }),
        expect.any(String),
      ),
    );
    expect(
      await screen.findByText(
        "Record deactivated. Historical links have been preserved.",
      ),
    ).toBeInTheDocument();
  });

  it("filters insurer masters by code or name and active status", async () => {
    vi.spyOn(insuranceApi, "listInsurers").mockResolvedValue([insurer]);
    render(<InsuranceSetupWorkspace activeTab="Insurers" />);

    await screen.findByText("Test Insurer");
    fireEvent.change(screen.getByLabelText("Search code or name"), {
      target: { value: "missing" },
    });
    await screen.findByText("No insurers records");

    fireEvent.change(screen.getByLabelText("Search code or name"), {
      target: { value: "TEST" },
    });
    await screen.findByText("Test Insurer");
    fireEvent.change(screen.getByLabelText("Master status"), {
      target: { value: "false" },
    });
    await screen.findByText("No insurers records");
  });
});
