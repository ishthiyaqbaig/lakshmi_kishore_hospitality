export function measurementAvailabilityMessage(status?: string): string {
  switch (status) {
    case "unavailable":
      return "Quality measurement capability is not yet available.";
    case "unconfigured":
      return "No quality measurements have been configured.";
    default:
      return "Quality measurement availability could not be determined.";
  }
}
