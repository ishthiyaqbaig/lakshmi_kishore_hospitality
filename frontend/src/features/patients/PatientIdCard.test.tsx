import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { PatientIdCard } from "./PatientIdCard";

describe("PatientIdCard", () => {
  it("renders the approved proposed identity fields and invokes print preview", () => {
    const print = vi.spyOn(window, "print").mockImplementation(() => undefined);
    render(<PatientIdCard patient={{
      id: "p-1", hospital_name: "LK Hospital", uhid: "NC-2026-000101", full_name: "Arjun Reddy",
      date_of_birth: "1992-04-05", approximate_age: null, registered_at: "2026-12-05T10:00:00Z",
    } as never} />);
    expect(screen.getByText("LK Hospital")).toBeInTheDocument();
    expect(screen.getByText("Arjun Reddy")).toBeInTheDocument();
    expect(screen.getByText("NC-2026-000101")).toBeInTheDocument();
    expect(screen.getByText("DOB 1992-04-05")).toBeInTheDocument();
    expect(screen.getByText(/not an issued identity card/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Print draft preview/i }));
    expect(print).toHaveBeenCalledOnce();
  });
});
