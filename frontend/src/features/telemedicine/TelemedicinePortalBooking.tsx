import { useContext } from "react";

import { AuthContext } from "@/features/iam/authContextHelpers";
import { TelemedicineWorkspace } from "./TelemedicineWorkspace";

type PortalAudience = "patient" | "reception";
type PortalLanguage = "en" | "te";

export function TelemedicinePortalBooking({
  audience,
  language,
}: {
  audience: PortalAudience;
  language: PortalLanguage;
}) {
  const auth = useContext(AuthContext);
  const user = auth?.user;
  const activeWorkspace = auth?.activeWorkspace;
  const expectedRole = audience === "patient" ? "R-14" : "R-05";
  const expectedSlug = audience === "patient" ? "patient" : "reception";
  const expectedIdentity = audience === "patient" ? "patient" : "staff";
  const permissions = user?.effective_permissions ?? [];
  const canCreateBooking = permissions.some(
    (permission) =>
      permission.module_code === "FR-TEL" &&
      permission.resource_code === "booking" &&
      permission.action === "create",
  );

  if (
    !user ||
    !activeWorkspace ||
    user.identity_type !== expectedIdentity ||
    activeWorkspace.slug !== expectedSlug ||
    activeWorkspace.role_code !== expectedRole ||
    !canCreateBooking
  ) {
    return null;
  }

  return (
    <TelemedicineWorkspace
      roleCode={expectedRole}
      language={language}
      effectivePermissions={permissions}
    />
  );
}
