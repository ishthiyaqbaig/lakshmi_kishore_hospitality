import { describe, expect, it } from "vitest";
import { periodRange, qualityTabSearch, scopeFromSearch, scopeQuery, validateScope } from "./qualityFilters";

describe("Quality filter navigation", () => {
  it("uses inclusive IST presets across a UTC day boundary", () => {
    expect(periodRange("7", new Date("2026-12-31T20:00:00Z"))).toEqual({ date_from: "2026-12-26", date_to: "2027-01-01" });
    expect(periodRange("year", new Date("2026-12-31T20:00:00Z"))).toEqual({ date_from: "2027-01-01", date_to: "2027-01-01" });
  });
  it("preserves applied scope through sidebar tabs and discards obsolete drill-down", () => {
    const original = "q_period=custom&q_from=2026-12-01&q_to=2026-12-20&q_department=dept&q_resource=incidents&q_record=old&q_page=2";
    const next = new URLSearchParams(qualityTabSearch(original, "Incidents"));
    expect(scopeFromSearch(next)).toEqual(scopeFromSearch(new URLSearchParams(original)));
    expect(next.get("tab")).toBe("Incidents");
    expect(next.has("q_record")).toBe(false);
    expect(next.get("q_resource")).toBe("incidents");
    expect(next.get("q_query")).toContain("department_id=dept");
    const overview = new URLSearchParams(qualityTabSearch(next.toString(), "Overview"));
    expect(overview.has("q_resource")).toBe(false);
    expect(scopeFromSearch(overview)).toEqual(scopeFromSearch(next));
  });
  it("keeps current-state and closure queries independent of occurrence dates", () => {
    const scope = { period: "custom", date_from: "2026-12-01", date_to: "2026-12-20", department_id: "dept" };
    expect(Object.fromEntries(scopeQuery(scope, "current"))).toEqual({ department_id: "dept" });
    expect(Object.fromEntries(scopeQuery(scope, "closed"))).toEqual({ department_id: "dept", closed_from: "2026-12-01", closed_to: "2026-12-20" });
    expect(validateScope({ ...scope, date_from: "2026-02-30" })).not.toBe("");
    expect(validateScope({ ...scope, date_from: "2026-12-31" })).not.toBe("");
  });
});
