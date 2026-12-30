import { describe, expect, it } from "vitest";

import {
  hasEffectiveModulePermission,
  FUNCTIONAL_MODULES,
  modulePermissionCode,
  moduleRouteIsAuthorized,
  modulesForPortal,
  MODULE_BY_CODE,
} from "./moduleRegistry";

describe("functional module registry", () => {
  it("registers all 44 modules once with unique module codes", () => {
    const codes = FUNCTIONAL_MODULES.map((module) => module.code);
    expect(FUNCTIONAL_MODULES).toHaveLength(44);
    expect(new Set(codes).size).toBe(44);
    expect(MODULE_BY_CODE.size).toBe(44);
  });

  it("marks the twelve previously isolated modules as live API partials", () => {
    const integratedCodes = ["ER", "IPD", "BED", "OT", "MAT", "GOV", "PRO", "INV", "TEL", "RUR", "MRD", "QLT"];
    for (const code of integratedCodes) {
      expect(MODULE_BY_CODE.get(code)?.integration).toBe("partial");
    }
    expect(FUNCTIONAL_MODULES.filter((module) => module.integration === "demo")).toHaveLength(0);
  });

  it("requires the module owner workspace grant for deep links", () => {
    expect(moduleRouteIsAuthorized("BED", "ipd", ["ipd"])).toBe(true);
    expect(moduleRouteIsAuthorized("BED", "facilities", ["facilities"])).toBe(
      false,
    );
    expect(moduleRouteIsAuthorized("BED", "ipd", [])).toBe(false);
    expect(moduleRouteIsAuthorized("UNKNOWN", "ipd", ["ipd"])).toBe(false);
  });

  it("requires backend-resolved module permissions for module routes", () => {
    const permissions = [
      { module_code: "FR-POR", resource_code: "own_records", action: "view", scope_type: "self" },
    ];
    expect(modulePermissionCode("POR")).toBe("FR-POR");
    expect(hasEffectiveModulePermission("POR", permissions)).toBe(true);
    expect(moduleRouteIsAuthorized("POR", "patient", ["patient"], permissions)).toBe(true);
    expect(moduleRouteIsAuthorized("APT", "patient", ["patient"], permissions)).toBe(false);
  });

  it("retains Mortuary in the functional inventory without exposing a frontend workspace", () => {
    expect(MODULE_BY_CODE.get("MOR")?.integration).toBe("backend-only");
    expect(modulesForPortal("facilities").some((module) => module.code === "MOR")).toBe(false);
    expect(moduleRouteIsAuthorized("MOR", "facilities", ["facilities"])).toBe(false);
  });

  it("marks Insurance as a partial canonical API workspace", () => {
    expect(MODULE_BY_CODE.get("INS")?.integration).toBe("partial");
    expect(moduleRouteIsAuthorized("INS", "insurance", ["insurance"])).toBe(true);
  });

  it("marks reporting as a partial canonical API workspace", () => {
    expect(MODULE_BY_CODE.get("RPT")?.integration).toBe("partial");
    expect(moduleRouteIsAuthorized("RPT", "management", ["management"], [
      { module_code: "FR-RPT", resource_code: "dashboard", action: "view", scope_type: "hospital" },
    ])).toBe(true);
  });

  it("authorizes canonical TEL module routes for Reception (R-05) only with grant and permission", () => {
    expect(moduleRouteIsAuthorized("TEL", "reception", ["reception"], [
      { module_code: "FR-TEL", resource_code: "booking", action: "view", scope_type: "hospital" },
    ])).toBe(true);
    expect(moduleRouteIsAuthorized("TEL", "reception", ["reception"], [])).toBe(false);
    expect(moduleRouteIsAuthorized("TEL", "reception", [])).toBe(false);
  });
});
