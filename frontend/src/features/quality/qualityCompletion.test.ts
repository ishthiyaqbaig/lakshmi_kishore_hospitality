import { describe, expect, it } from "vitest";
import { qualityTabSearch, resources } from "./qualityFilters";
describe("Quality completion route contracts",()=>{
 it("preserves scope when opening audit executions",()=>{
  const p=new URLSearchParams(qualityTabSearch("q_period=30&q_from=2026-11-29&q_to=2026-12-28&q_department=dept","Audits"));
  expect(p.get("q_resource")).toBe("checklists/runs");
  expect(new URLSearchParams(p.get("q_query")!).get("department_id")).toBe("dept");
 });
 it("exposes canonical audit resource without inventing a measurement feed",()=>{
  expect(resources).toContain("checklists/runs");expect(resources).not.toContain("measurements");
 });
});
