import { describe, expect, it } from "vitest";
import { measurementAvailabilityMessage } from "./measurementAvailability";

describe("measurement capability availability", () => {
  it("distinguishes unsupported capability from missing configuration", () => {
    expect(measurementAvailabilityMessage("unavailable")).toBe("Quality measurement capability is not yet available.");
    expect(measurementAvailabilityMessage("unconfigured")).toBe("No quality measurements have been configured.");
  });
  it("does not infer missing configuration from absent or unknown responses", () => {
    for (const status of [undefined, "unknown"]) {
      expect(measurementAvailabilityMessage(status)).toBe("Quality measurement availability could not be determined.");
    }
  });
});
