import { apiRequest, type ApiErrorEnvelope } from "@/lib/api/client";

export interface AdminSpecialization {
  id: string;
  code: string;
  name: string;
  is_active: boolean;
}

export interface AdminDepartment {
  id: string;
  code: string;
  name: string;
  is_clinical: boolean;
  allows_appointments: boolean;
  specializations: AdminSpecialization[];
  is_active: boolean;
}

export interface AdminServiceCatalogItem {
  id: string;
  service_code: string;
  name: string;
  service_category: string;
  department_id: string | null;
  department_name?: string | null;
  department_ids?: string[];
  department_names?: string[];
  tax_code: string;
  is_active: boolean;
}

export interface AdminTariff {
  id: string;
  service_id: string;
  service_code: string;
  service_name?: string;
  payer_category: string;
  unit_price: string;
  currency: string;
  effective_from: string;
  effective_to: string | null;
  is_active: boolean;
}

export interface ResolvedTariff {
  tariff_id: string;
  service_id: string;
  service_code: string;
  payer_category: string;
  unit_price: string;
  currency: string;
  effective_from: string;
  effective_to: string | null;
}

export interface AdminDocumentSequence {
  id: string;
  document_type: string;
  prefix: string;
  financial_year: string;
  current_value: number;
  padding_length: number;
}

export interface HospitalProfile {
  id: string;
  hospital_code: string;
  hospital_name: string;
  registration_number: string;
  address_line: string;
  district: string;
  state: string;
  pin_code: string;
  contact_number: string;
  emergency_number: string;
  email: string;
  website: string;
  tax_registration: string;
  currency_code: string;
  timezone_name: string;
}

export type HospitalProfilePatch = Partial<Pick<HospitalProfile,
  "hospital_name" | "registration_number" | "address_line" | "district" | "state" |
  "pin_code" | "contact_number" | "emergency_number" | "email" | "website" | "tax_registration" | "timezone_name"
>>;

export async function getHospitalProfile(): Promise<HospitalProfile> {
  const res = await apiRequest<HospitalProfile>("/admin/hospital-profile/");
  return res.data;
}

export async function patchHospitalProfile(payload: HospitalProfilePatch): Promise<HospitalProfile> {
  const res = await apiRequest<HospitalProfile>("/admin/hospital-profile/", {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export interface IamRoleCatalogItem {
  id: string;
  code: string;
  name: string;
  description: string;
  is_active: boolean;
}

export interface IamUserSummary {
  created_at?: string;
  id: string;
  username: string;
  email: string | null;
  phone: string | null;
  first_name: string;
  last_name: string;
  identity_type: "staff" | "patient";
  account_state: string;
  is_active: boolean;
  last_login_at: string | null;
}

export interface IamWorkspaceCatalogItem {
  id: string;
  portal_index: number;
  slug: string;
  name: string;
  audience: "staff" | "patient" | "public";
  requires_grant: boolean;
}

export interface IamWorkspaceCatalogItem {
  id: string;
  portal_index: number;
  slug: string;
  name: string;
  audience: "staff" | "patient" | "public";
  requires_grant: boolean;
}

export interface IamUserRoleAssignment {
  id: string;
  role: string;
  role_code: string;
  role_name: string;
  department: string | null;
  department_name: string | null;
  valid_from: string;
  valid_until: string | null;
  is_active: boolean;
  assigned_by: string | null;
  created_at: string;
}

export interface IamWorkspaceGrant {
  id: string;
  workspace: string;
  workspace_slug: string;
  workspace_name: string;
  valid_from: string;
  valid_until: string | null;
  approved_by: string | null;
  revoked_at: string | null;
  created_at: string;
}

export interface BreakGlassEligibility {
  eligible: boolean;
  role_code: string;
  granted_at: string | null;
  revoked_at?: string | null;
}

export interface AuditEventItem {
  id: string;
  event_time: string;
  event_time_ist: string;
  actor_username: string;
  actor_role_code: string;
  module_code: string;
  action: string;
  resource_type: string;
  resource_id: string | null;
  outcome: "success" | "denied" | "failure";
}

export interface AuditEventsPage {
  items: AuditEventItem[];
  totalCount: number;
}

export interface IamPermissionCatalogItem {
  id: string;
  module_code: string;
  resource_code: string;
  action: string;
  description: string;
}

export function extractApiErrorMessage(err: unknown): string {
  if (err && typeof err === "object" && "error" in err) {
    const apiErr = err as ApiErrorEnvelope;
    const base = `${apiErr.error.code}: ${apiErr.error.message}`;
    const fields = apiErr.error.field_errors;
    if (fields && typeof fields === "object") {
      const firstField = Object.entries(fields)
        .map(([k, msgs]) => `${k}: ${Array.isArray(msgs) ? msgs.join(", ") : String(msgs)}`)
        .join("; ");
      if (firstField) {
        return `${base} (${firstField})`;
      }
    }
    return base;
  }
  if (err instanceof Error) {
    return err.message;
  }
  return "Request could not be completed.";
}

function asArray<T>(value: unknown): T[] {
  return Array.isArray(value) ? (value as T[]) : [];
}

function withQuery(path: string, params: Record<string, string | undefined>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v && v.trim() !== "") {
      sp.set(k, v.trim());
    }
  }
  const qs = sp.toString();
  return qs ? `${path}?${qs}` : path;
}

export async function listDepartments(search?: string): Promise<AdminDepartment[]> {
  const res = await apiRequest<AdminDepartment[]>(
    withQuery("/admin/departments/", { search, page_size: "100" }),
  );
  return asArray<AdminDepartment>(res.data);
}

export async function createDepartment(payload: {
  code: string;
  name: string;
  is_clinical: boolean;
  allows_appointments: boolean;
  specialization_ids?: string[];
}): Promise<AdminDepartment> {
  const res = await apiRequest<AdminDepartment>("/admin/departments/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function patchDepartment(
  id: string,
  payload: {
    name?: string;
    is_clinical?: boolean;
    allows_appointments?: boolean;
    is_active?: boolean;
    specialization_ids?: string[];
  },
): Promise<AdminDepartment> {
  const res = await apiRequest<AdminDepartment>(`/admin/departments/${id}/`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function listSpecializations(
  search?: string,
): Promise<AdminSpecialization[]> {
  const res = await apiRequest<AdminSpecialization[]>(
    withQuery("/admin/specializations/", { search, page_size: "100" }),
  );
  return asArray<AdminSpecialization>(res.data);
}

export async function createSpecialization(payload: {
  code: string;
  name: string;
}): Promise<AdminSpecialization> {
  const res = await apiRequest<AdminSpecialization>("/admin/specializations/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function updateSpecialization(
  id: string,
  payload: { name?: string; is_active?: boolean },
): Promise<AdminSpecialization> {
  const res = await apiRequest<AdminSpecialization>(`/admin/specializations/${id}/`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function listServiceCatalog(
  search?: string,
): Promise<AdminServiceCatalogItem[]> {
  const res = await apiRequest<AdminServiceCatalogItem[]>(
    withQuery("/admin/service-catalog/", { search, page_size: "100" }),
  );
  return asArray<AdminServiceCatalogItem>(res.data);
}

export async function createServiceCatalogItem(payload: {
  service_code: string;
  name: string;
  service_category: string;
  department_id?: string | null;
  department_ids?: string[];
  tax_code?: string;
}): Promise<AdminServiceCatalogItem> {
  const res = await apiRequest<AdminServiceCatalogItem>("/admin/service-catalog/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function patchServiceCatalogItem(
  id: string,
  payload: {
    name?: string;
    service_category?: string;
    tax_code?: string;
    is_active?: boolean;
  },
): Promise<AdminServiceCatalogItem> {
  const res = await apiRequest<AdminServiceCatalogItem>(`/admin/service-catalog/${id}/`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function getServiceCatalogItem(id: string): Promise<AdminServiceCatalogItem> {
  const res = await apiRequest<AdminServiceCatalogItem>(`/admin/service-catalog/${id}/`);
  return res.data;
}

export async function listTariffs(search?: string): Promise<AdminTariff[]> {
  const res = await apiRequest<AdminTariff[]>(
    withQuery("/admin/tariffs/", { search, page_size: "100" }),
  );
  return asArray<AdminTariff>(res.data);
}

export async function createTariff(payload: {
  service_id: string;
  payer_category: string;
  unit_price: string;
  effective_from: string;
}): Promise<AdminTariff> {
  const res = await apiRequest<AdminTariff>("/admin/tariffs/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function patchTariff(
  id: string,
  payload: { unit_price?: string; effective_to?: string | null; is_active?: boolean },
): Promise<AdminTariff> {
  const res = await apiRequest<AdminTariff>(`/admin/tariffs/${id}/`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function createTariffRevision(
  id: string,
  payload: { unit_price: string; effective_from: string; effective_to?: string | null; is_active?: boolean },
): Promise<AdminTariff> {
  const res = await apiRequest<AdminTariff>(`/admin/tariffs/${id}/revisions/`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function listTariffHistory(id: string): Promise<AdminTariff[]> {
  const res = await apiRequest<AdminTariff[]>(`/admin/tariffs/${id}/history/`);
  return asArray<AdminTariff>(res.data);
}

export async function resolveTariff(
  serviceCode: string,
  payerCategory = "SELF_PAY",
): Promise<ResolvedTariff> {
  const res = await apiRequest<ResolvedTariff>(
    withQuery("/admin/tariffs/resolve/", {
      service_code: serviceCode,
      payer_category: payerCategory,
    }),
  );
  return res.data;
}

export async function listDocumentSequences(): Promise<AdminDocumentSequence[]> {
  const res = await apiRequest<AdminDocumentSequence[]>(
    "/admin/document-sequences/?page_size=100",
  );
  return asArray<AdminDocumentSequence>(res.data);
}

export async function createDocumentSequence(payload: {
  document_type: string;
  prefix: string;
  financial_year: string;
  current_value?: number;
  padding_length: number;
}): Promise<AdminDocumentSequence> {
  const res = await apiRequest<AdminDocumentSequence>("/admin/document-sequences/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function patchDocumentSequence(
  id: string,
  payload: { prefix?: string; padding_length?: number },
): Promise<AdminDocumentSequence> {
  const res = await apiRequest<AdminDocumentSequence>(
    `/admin/document-sequences/${id}/`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
  return res.data;
}

export async function listIamRoles(search?: string): Promise<IamRoleCatalogItem[]> {
  const res = await apiRequest<IamRoleCatalogItem[]>(
    withQuery("/iam/roles/", { search, page_size: "100" }),
  );
  return asArray<IamRoleCatalogItem>(res.data);
}

export async function listIamUsers(search?: string): Promise<IamUserSummary[]> {
  const res = await apiRequest<IamUserSummary[]>(
    withQuery("/iam/users/", { search, page_size: "100" }),
  );
  return asArray<IamUserSummary>(res.data);
}

export async function getIamUser(userId: string): Promise<IamUserSummary> {
  const res = await apiRequest<IamUserSummary>(`/iam/users/${userId}/`);
  return res.data;
}

export async function patchIamUser(userId: string, payload: Partial<IamUserSummary>): Promise<IamUserSummary> {
  const res = await apiRequest<IamUserSummary>(`/iam/users/${userId}/`, { method: "PATCH", body: JSON.stringify(payload) });
  return res.data;
}

export async function listIamUserRoles(userId: string): Promise<IamUserRoleAssignment[]> {
  const res = await apiRequest<IamUserRoleAssignment[]>(`/iam/users/${userId}/roles/`);
  return asArray<IamUserRoleAssignment>(res.data);
}

export async function assignIamUserRole(userId: string, payload: { role_id: string; department_id?: string | null; valid_from: string }): Promise<IamUserRoleAssignment> {
  const res = await apiRequest<IamUserRoleAssignment>(`/iam/users/${userId}/roles/`, { method: "POST", body: JSON.stringify(payload) });
  return res.data;
}

export async function revokeIamUserRole(userId: string, roleId: string): Promise<IamUserRoleAssignment> {
  const res = await apiRequest<IamUserRoleAssignment>(`/iam/users/${userId}/roles/${roleId}/`, { method: "DELETE" });
  return res.data;
}

export async function listIamWorkspaceGrants(userId: string, roleId: string): Promise<IamWorkspaceGrant[]> {
  const res = await apiRequest<IamWorkspaceGrant[]>(`/iam/users/${userId}/roles/${roleId}/workspaces/`);
  return asArray<IamWorkspaceGrant>(res.data);
}

export async function grantIamWorkspace(userId: string, roleId: string, workspaceId: string): Promise<IamWorkspaceGrant> {
  const res = await apiRequest<IamWorkspaceGrant>(`/iam/users/${userId}/roles/${roleId}/workspaces/`, { method: "POST", body: JSON.stringify({ workspace_id: workspaceId, valid_from: new Date().toISOString() }) });
  return res.data;
}

export async function revokeIamWorkspace(userId: string, roleId: string, grantId: string): Promise<IamWorkspaceGrant> {
  const res = await apiRequest<IamWorkspaceGrant>(`/iam/users/${userId}/roles/${roleId}/workspaces/${grantId}/`, { method: "DELETE" });
  return res.data;
}

export async function listIamWorkspaces(): Promise<IamWorkspaceCatalogItem[]> {
  const res = await apiRequest<IamWorkspaceCatalogItem[]>(
    withQuery("/iam/workspaces/", { page_size: "100" }),
  );
  return asArray<IamWorkspaceCatalogItem>(res.data).filter(
    (workspace) => workspace.audience === "staff" && workspace.requires_grant,
  );
}

export async function provisionIamUser(payload: {
  username: string;
  first_name: string;
  last_name?: string;
  email?: string;
  phone?: string;
  initial_password: string;
  role_id: string;
  workspace_id: string;
  department_id?: string | null;
}): Promise<IamUserSummary> {
  const created = await apiRequest<IamUserSummary>("/iam/users/", {
    method: "POST",
    body: JSON.stringify({
      username: payload.username,
      first_name: payload.first_name,
      last_name: payload.last_name || "",
      email: payload.email || null,
      phone: payload.phone || null,
      initial_password: payload.initial_password,
      role_id: payload.role_id,
      workspace_id: payload.workspace_id,
      department_id: payload.department_id || null,
    }),
  });
  return created.data;
}

export async function listIamPermissions(
  moduleCode?: string,
): Promise<IamPermissionCatalogItem[]> {
  const res = await apiRequest<IamPermissionCatalogItem[]>(
    withQuery("/iam/permissions/", { module_code: moduleCode, page_size: "100" }),
  );
  return asArray<IamPermissionCatalogItem>(res.data);
}

export async function listAuditEventsPage(filters?: {
  preset?: string;
  module_code?: string;
  outcome?: string;
  actor?: string;
  resource_type?: string;
  date_from?: string;
  date_to?: string;
  search?: string;
  page?: number;
  page_size?: number;
}): Promise<AuditEventsPage> {
  const res = await apiRequest<AuditEventItem[]>(
    withQuery("/audit/events/", {
      preset: filters?.preset,
      module_code: filters?.module_code,
      outcome: filters?.outcome,
      actor: filters?.actor,
      resource_type: filters?.resource_type,
      date_from: filters?.date_from,
      date_to: filters?.date_to,
      search: filters?.search,
      page: filters?.page ? String(filters.page) : undefined,
      page_size: filters?.page_size ? String(filters.page_size) : "20",
    }),
  );
  const pagination = res.meta?.pagination as Record<string, unknown> | null;
  const totalCount =
    pagination && typeof pagination.count === "number"
      ? pagination.count
      : asArray<AuditEventItem>(res.data).length;
  return { items: asArray<AuditEventItem>(res.data), totalCount };
}


export interface BreakGlassPolicy {
  governance_approved: boolean;
  id: string;
  hospital_id: string;
  version: number;
  status: "draft" | "submitted" | "approved" | "published" | "superseded";
  enabled: boolean;
  eligible_role_codes: string[];
  duration_minutes: number;
  review_deadline_hours: number;
  allowed_record_categories: string[];
  allowed_actions: string[];
  reauthentication_mode: "password";
  notification_recipient_groups: string[];
  escalation_after_hours: number | null;
  cross_hospital_enabled: boolean;
}
export type BreakGlassPolicyInput = Pick<BreakGlassPolicy, "enabled" | "eligible_role_codes" | "duration_minutes" | "review_deadline_hours" | "allowed_record_categories" | "allowed_actions" | "reauthentication_mode" | "notification_recipient_groups" | "escalation_after_hours">;
export async function listBreakGlassPolicies(): Promise<BreakGlassPolicy[]> {
  return (await apiRequest<BreakGlassPolicy[]>("/iam/break-glass/policies/")).data;
}
export async function createBreakGlassPolicy(payload: BreakGlassPolicyInput): Promise<BreakGlassPolicy> {
  return (await apiRequest<BreakGlassPolicy>("/iam/break-glass/policies/", { method: "POST", body: JSON.stringify(payload) })).data;
}
export async function transitionBreakGlassPolicy(id: string, action: "submit" | "approve" | "publish"): Promise<BreakGlassPolicy> {
  return (await apiRequest<BreakGlassPolicy>("/iam/break-glass/policies/" + id + "/" + action + "/", { method: "POST", body: "{}" })).data;
}

export interface RoleDashboardAssignment {
  role_id: string;
  dashboards: { id: string; slug: string; name: string }[];
}

export async function listRoleDashboardAssignments(): Promise<RoleDashboardAssignment[]> {
  const response = await apiRequest<RoleDashboardAssignment[]>("/auth/role-dashboards/");
  return asArray<RoleDashboardAssignment>(response.data);
}
