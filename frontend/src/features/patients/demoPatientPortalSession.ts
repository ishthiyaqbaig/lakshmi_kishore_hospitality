let displayName: string | null = null;

export function startDemoPatientPortal(name: string) {
  displayName = name.trim() || null;
}

export function getDemoPatientDisplayName() {
  return displayName;
}

export function clearDemoPatientPortal() {
  displayName = null;
}
