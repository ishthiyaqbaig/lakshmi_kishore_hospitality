import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, useLocation, useNavigate } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { QualityWorkspace } from "./QualityWorkspace";
vi.mock("./QualityOverview", () => ({ QualityOverview: () => <div>Quality content</div> }));
afterEach(cleanup);
function Location() {
  const location = useLocation();
  const navigate = useNavigate();
  return <><output aria-label="Current query">{location.search}</output><button onClick={() => navigate(-1)}>Browser back</button></>;
}
it("shows section links and preserves applied scope through navigation, history and remount", () => {
  const initial = "/portal/quality?q_period=90&q_from=2026-09-30&q_to=2026-12-28&q_department=dept";
  const mount = (url: string) => render(<MemoryRouter initialEntries={[url]}><QualityWorkspace /><Location /></MemoryRouter>);
  const view = mount(initial);
  expect(screen.getByRole("navigation", { name: "Quality sections" })).toBeVisible();
  for (const label of ["Incidents", "Grievances", "Infections", "Actions"]) {
    fireEvent.click(screen.getByRole("link", { name: label }));
    expect(screen.getByRole("link", { name: label })).toHaveAttribute("aria-current", "page");
    const query = new URLSearchParams(screen.getByLabelText("Current query").textContent!);
    expect(query.get("q_department")).toBe("dept");
    expect(query.get("q_from")).toBe("2026-09-30");
    expect(query.get("q_query")).toContain("department_id=dept");
  }
  fireEvent.click(screen.getByRole("button", { name: "Browser back" }));
  expect(screen.getByRole("link", { name: "Infections" })).toHaveAttribute("aria-current", "page");
  const persisted = screen.getByLabelText("Current query").textContent!;
  view.unmount();
  mount("/portal/quality" + persisted);
  expect(screen.getByRole("link", { name: "Infections" })).toHaveAttribute("aria-current", "page");
  fireEvent.click(screen.getByRole("link", { name: "Overview" }));
  const query = new URLSearchParams(screen.getByLabelText("Current query").textContent!);
  expect(query.has("q_resource")).toBe(false);
  expect(query.get("q_department")).toBe("dept");
  expect(query.get("q_period")).toBe("90");
});
