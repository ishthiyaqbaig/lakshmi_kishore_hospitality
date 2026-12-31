export function measurementAvailabilityMessage(status?: string): string {
  switch (status) {
    case "available":
      return "Measurements and configurable targets are available. Open Measurements to review values, target versions and approval status.";
    case "range_not_supported":
      return "Open Measurements and select a reporting range of up to 367 days.";
    case "restricted":
      return "Your current role does not have access to quality measurements.";
    case "unavailable":
      return "Quality measurement capability is not yet available.";
    case "unconfigured":
      return "No quality measurements have been configured.";
    default:
      return "Quality measurement availability could not be determined.";
  }
}
