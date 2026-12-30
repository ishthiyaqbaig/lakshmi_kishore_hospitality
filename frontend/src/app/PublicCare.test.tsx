import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";
import { PublicCare } from "./PublicCare";

it("renders the original public landing page", () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false }));
  render(<MemoryRouter><PublicCare /></MemoryRouter>);
  expect(screen.getByRole("heading", { name: /Exceptional care/ })).toBeTruthy();
  expect(screen.getByRole("heading", { name: "Key Specialties & Services" })).toBeTruthy();
  expect(screen.getByText("Timings")).toBeTruthy();
  vi.unstubAllGlobals();
});
