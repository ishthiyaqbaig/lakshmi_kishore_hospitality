import { expect, test } from "@playwright/test";

const roleWorkspaces = [
  { role: "R-01", username: "demo.admin", workspace: "administration" },
  { role: "R-02", username: "demo.director", workspace: "management" },
  { role: "R-03", username: "demo.doctor", workspace: "doctor" },
  { role: "R-04", username: "demo.nurse", workspace: "nursing" },
  { role: "R-05", username: "demo.reception", workspace: "reception" },
  { role: "R-06", username: "demo.pharmacist", workspace: "pharmacy" },
  { role: "R-07", username: "demo.labtech", workspace: "laboratory" },
  { role: "R-08", username: "demo.labapprover", workspace: "laboratory" },
  { role: "R-09", username: "demo.radiologist", workspace: "radiology" },
  { role: "R-10", username: "demo.billing", workspace: "insurance" },
  { role: "R-11", username: "demo.finance", workspace: "finance" },
  { role: "R-12", username: "demo.hr", workspace: "hrms" },
  { role: "R-13", username: "demo.inventory", workspace: "supply-chain" },
  { role: "R-14", username: "demo.patient", workspace: "patient" },
  { role: "R-15", username: "demo.auditor", workspace: "management" },
  { role: "R-16", username: "demo.itadmin", workspace: "administration" },
  { role: "R-17", username: "demo.bloodbank", workspace: "blood-bank" },
] as const;

const useRoleApiFixture = process.env.NEXTCARE_E2E_ROLE_MOCK === "1";

async function installRoleApiFixture(page: import("@playwright/test").Page, account: (typeof roleWorkspaces)[number]) {
  let authenticated = false;
  const grantId = `fixture-${account.role}`;
  const workspaceName = account.workspace.replaceAll("-", " ");
  const workspace = {
    grant_id: grantId,
    slug: account.workspace,
    name: workspaceName,
    portal_index: 1,
    audience: account.role === "R-14" ? "patient" : "staff",
    role_code: account.role,
    role_name: account.role,
    department_id: null,
    department_name: null,
  };
  const grant = {
    grant_id: grantId,
    workspace_slug: account.workspace,
    workspace_name: workspaceName,
    portal_index: 1,
    role_code: account.role,
    department_id: null,
  };
  const user = {
    id: `fixture-user-${account.role}`,
    username: account.username,
    full_name: `Acceptance ${account.role}`,
    identity_type: account.role === "R-14" ? "patient" : "staff",
    roles: [account.role],
    last_login_at: null,
    effective_permissions: [],
  };
  const envelope = (data: unknown) => ({ data, meta: { request_id: "fixture", timestamp: new Date().toISOString(), pagination: null }, links: null });
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname.replace(/^\/api\/v1/, "");
    if (path === "/auth/portals/") return route.fulfill({ json: envelope([]) });
    if (path === "/auth/login/" && route.request().method() === "POST") {
      const body = route.request().postDataJSON() as { username?: string; workspace_slug?: string };
      if (body.username !== account.username || body.workspace_slug !== account.workspace) {
        return route.fulfill({ status: 401, json: { error: { code: "FIXTURE_LOGIN_MISMATCH", message: "Role fixture mismatch" } } });
      }
      await page.locator('input[type="password"]').fill("");
      authenticated = true;
      return route.fulfill({ json: envelope({ user, active_workspace: workspace }) });
    }
    if (path === "/auth/me/") {
      if (!authenticated) return route.fulfill({ status: 401, json: { error: { code: "UNAUTHENTICATED", message: "Fixture session required" } } });
      return route.fulfill({ json: envelope({ ...user, active_workspace: workspace }) });
    }
    if (path === "/auth/workspaces/") return route.fulfill({ json: envelope(authenticated ? [grant] : []) });
    if (path === "/auth/workspaces/select/" && route.request().method() === "POST") return route.fulfill({ json: envelope({ active_workspace: workspace }) });
    if (path === "/hr/overview/") return route.fulfill({ json: envelope({ total_employees: 0, active_employees: 0, on_probation: 0, on_leave: 0, expiring_credentials_30d: 0, pending_onboarding: 0, open_recruitments: 0, department_headcount: [] }) });
    if (path === "/reports/dashboard/") return route.fulfill({ json: envelope({
      report_key: "dashboard",
      hospital_code: "DEMO",
      department_code: null,
      date_from: "2026-12-15",
      date_to: "2026-12-15",
      source_status: "partial",
      includes_patient_data: false,
      role_scope: {
        role_code: account.role,
        workspace_slug: account.workspace,
        scope_level: "hospital",
        aggregate_only: true,
        patient_drilldown_authorized: false,
        restricted_sections: ["financial_summary"],
        privacy_note: "Aggregate-only fixture data.",
      },
      sections: {
        appointments: { source_status: "complete", appointments: { total: 0 } },
        patient_volumes: { source_status: "complete", registrations: { cumulative_active_patients: 0 } },
        department_summaries: { source_status: "complete", departments: [] },
      },
      unavailable_dependencies: [],
    }) });
    return route.fulfill({ json: envelope([]) });
  });
}

for (const account of roleWorkspaces) {
  test(`${account.role} ${account.workspace} workspace login and dashboard`, async ({ page }) => {
    const password = useRoleApiFixture ? "role-acceptance-fixture" : process.env.NEXTCARE_E2E_ROLE_PASSWORD;
    test.skip(!useRoleApiFixture && !password, "Provide a live isolated synthetic account password or enable the isolated role API fixture.");
    if (useRoleApiFixture) await installRoleApiFixture(page, account);
    else await page.route("**/api/v1/auth/login/", async (route) => {
      const input = page.locator('input[type="password"]');
      if (await input.count()) await input.fill("");
      await route.continue();
    });

    const loginResponsePromise = page.waitForResponse((response) =>
      response.url().includes("/auth/login/") && response.request().method() === "POST",
    );
    const identityResponsePromise = page.waitForResponse((response) =>
      response.url().includes("/auth/me/") && response.status() === 200,
    );
    await page.goto(`/login/${account.workspace}`);
    await page.getByLabel("Email or username").fill(account.username);
    await page.locator('input[autocomplete="current-password"]').fill(password!);
    await page.getByRole("button", { name: /^Login/i }).click();

    const loginResponse = await loginResponsePromise;
    expect(loginResponse.ok(), `${account.role} login returned ${loginResponse.status()}`).toBeTruthy();
    const loginBody = await loginResponse.json();
    expect(loginBody.data.active_workspace.slug).toBe(account.workspace);
    expect(loginBody.data.active_workspace.role_code).toBe(account.role);

    const identity = await identityResponsePromise;
    const session = (await identity.json()).data;
    expect(session.active_workspace.slug).toBe(account.workspace);
    expect(session.roles).toContain(account.role);
    expect(Array.isArray(session.effective_permissions)).toBeTruthy();
    await expect(page).toHaveURL(new RegExp(`/portal/${account.workspace}(?:$|[/?#])`));
    await expect(page.locator("h1, h2").first()).toBeVisible();
  });
}

test("patient role is redirected from an unauthorized OT workspace", async ({ page }) => {
  const account = roleWorkspaces.find((item) => item.role === "R-14")!;
  const password = useRoleApiFixture ? "role-acceptance-fixture" : process.env.NEXTCARE_E2E_ROLE_PASSWORD;
  test.skip(!useRoleApiFixture && !password, "Provide a live isolated synthetic account password or enable the isolated role API fixture.");
  if (useRoleApiFixture) await installRoleApiFixture(page, account);

  await page.goto("/login/patient");
  await page.getByLabel("Email or username").fill("demo.patient");
  await page.locator('input[autocomplete="current-password"]').fill(password!);
  await page.getByRole("button", { name: /^Login/i }).click();
  await expect(page).toHaveURL(/\/portal\/patient(?:$|[/?#])/);
  await page.goto("/portal/operation-theatre/modules/OT");
  await expect(page).toHaveURL(/\/login\/operation-theatre$/);
});
