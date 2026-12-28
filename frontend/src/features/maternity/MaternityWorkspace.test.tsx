import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { EffectivePermission } from "@/features/modules/moduleRegistry";
import * as apiClient from "@/lib/api/client";
import { MaternityWorkspace } from "./MaternityWorkspace";

const FULL_MAT_PERMISSIONS: EffectivePermission[] = [
  { module_code: "FR-MAT", resource_code: "admission", action: "view", scope_type: "hospital" },
  { module_code: "FR-MAT", resource_code: "admission", action: "create", scope_type: "hospital" },
  { module_code: "FR-MAT", resource_code: "admission", action: "update", scope_type: "hospital" },
  { module_code: "FR-MAT", resource_code: "labour", action: "view", scope_type: "hospital" },
  { module_code: "FR-MAT", resource_code: "labour", action: "create", scope_type: "hospital" },
  { module_code: "FR-MAT", resource_code: "labour", action: "update", scope_type: "hospital" },
  { module_code: "FR-MAT", resource_code: "newborn", action: "view", scope_type: "hospital" },
  { module_code: "FR-MAT", resource_code: "newborn", action: "create", scope_type: "hospital" },
  { module_code: "FR-MAT", resource_code: "newborn", action: "update", scope_type: "hospital" },
  { module_code: "FR-MAT", resource_code: "postnatal", action: "view", scope_type: "hospital" },
  { module_code: "FR-MAT", resource_code: "postnatal", action: "create", scope_type: "hospital" },
  { module_code: "FR-MAT", resource_code: "postnatal", action: "release", scope_type: "hospital" },
  { module_code: "FR-MAT", resource_code: "blood_request", action: "view", scope_type: "hospital" },
  { module_code: "FR-MAT", resource_code: "blood_request", action: "create", scope_type: "hospital" },
  { module_code: "FR-MAT", resource_code: "charge", action: "create", scope_type: "hospital" },
];

const SAMPLE_DASHBOARD = {
  active_episodes_count: 3,
  antenatal_admitted_count: 1,
  in_labour_count: 1,
  delivered_postnatal_count: 1,
  discharged_count: 4,
  high_risk_active_count: 2,
  total_newborns_count: 5,
  rooming_in_newborns_count: 3,
  nicu_admitted_newborns_count: 1,
  postnatal_escalations_count: 1,
  blood_requests_count: 2,
  bbk_fulfillment_available: false,
};

const SAMPLE_EPISODE = {
  id: "ep-1",
  hospital: "hosp-1",
  department: "dept-1",
  department_name: "Obstetrics & Gynaecology",
  admission: "adm-1",
  admission_number: "IPD-2026-001",
  mother_patient: "pat-1",
  mother_uhid: "UHID-MAT-100",
  mother_name: "Sita Devi",
  attending_obstetrician: "doc-1",
  obstetrician_name: "Dr. Ananya Rao",
  current_bed: "bed-1",
  current_bed_code: "MAT-B01",
  episode_number: "MAT-2026-001",
  status: "in_labour",
  risk_category: "high_risk",
  gravida: 2,
  para: 1,
  living_children: 1,
  abortions: 0,
  gestational_age_weeks: 39,
  gestational_age_days: 3,
  edd_date: "2026-12-20",
  fetus_count_expected: 1,
  presentation: "Cephalic",
  maternal_blood_group: "O+",
  rh_status: "positive",
  admission_indication: "Active phase of labour",
  high_risk_factors: "Previous LSCS",
  antenatal_notes: "Monitor CTG closely",
  discharged_at: null,
  discharge_notes: "",
  version: 1,
  newborn_count: 1,
  created_at: "2026-12-14T08:00:00Z",
  updated_at: "2026-12-14T09:00:00Z",
};

const SAMPLE_NEWBORN = {
  id: "nb-1",
  episode: "ep-1",
  episode_number: "MAT-2026-001",
  hospital: "hosp-1",
  mother_patient: "pat-1",
  mother_uhid: "UHID-MAT-100",
  mother_name: "Sita Devi",
  newborn_patient: "pat-nb-1",
  newborn_uhid: "UHID-NB-100",
  newborn_name: "Baby of Sita Devi",
  newborn_encounter: "enc-nb-1",
  crib_bed: "crib-1",
  crib_bed_code: "CRIB-01",
  newborn_record_number: "NB-2026-001",
  birth_order: 1,
  plurality_total: 1,
  delivery_outcome: "live_birth",
  sex: "female",
  delivered_at: "2026-12-14T10:30:00Z",
  birth_weight_grams: 3120,
  birth_length_cm: "49.5",
  head_circumference_cm: "34.0",
  apgar_1_min: 8,
  apgar_5_min: 9,
  vitamin_k_given: false,
  bcg_given: false,
  opv_zero_given: false,
  hep_b_zero_given: false,
  feeding_initiated: "breastfeeding",
  care_status: "rooming_in_stable",
  resuscitation_notes: "",
  discharge_notes: "",
  follow_up_date: null,
  created_at: "2026-12-14T10:35:00Z",
  updated_at: "2026-12-14T10:35:00Z",
};

const SAMPLE_EPISODE_DETAIL = {
  ...SAMPLE_EPISODE,
  encounter: "enc-mother-1",
  labour_record: null,
  newborns: [SAMPLE_NEWBORN],
  postnatal_checks: [],
  blood_requests: [],
  billing_traces: [],
};

function okEnvelope<T>(data: T, pagination: Record<string, unknown> | null = null) {
  return {
    data,
    meta: { request_id: null, timestamp: "2026-12-14T10:00:00Z", pagination },
    links: null,
  } as never;
}

describe("MaternityWorkspace", () => {
  afterEach(() => vi.restoreAllMocks());

  it("loads live overview summary metrics and renders fail-closed BBK 424 policy gate", async () => {
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => {
      if (path === "/maternity/dashboard/") return okEnvelope(SAMPLE_DASHBOARD);
      return okEnvelope([]);
    });

    render(<MaternityWorkspace effectivePermissions={FULL_MAT_PERMISSIONS} roleCode="R-03" />);

    await screen.findByText("Maternity & Newborn Operational Census");
    expect(screen.getByText("Blood Bank fulfillment policy gate:")).toBeInTheDocument();
    expect(screen.getByText(/Rooming-in: 3 · NICU: 1/)).toBeInTheDocument();
    expect(screen.getByText("1 / 2")).toBeInTheDocument();
  });

  it("surfaces external lookup permission failures with retry and reuses Idempotency-Key across episode creation retries", async () => {
    let epCreateAttempts = 0;
    const epKeys: string[] = [];

    const apiSpy = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path, options) => {
      if (path === "/maternity/dashboard/") return okEnvelope(SAMPLE_DASHBOARD);
      if (path.startsWith("/patients/")) {
        throw {
          error: {
            code: "PERMISSION_DENIED",
            message: "Patients endpoint requires reception, doctor, or emergency workspace.",
            field_errors: null,
          },
        };
      }
      if (path.startsWith("/beds/")) {
        throw {
          error: {
            code: "PERMISSION_DENIED",
            message: "Beds endpoint does not grant maternity workspace.",
            field_errors: null,
          },
        };
      }
      if (path.startsWith("/admin/departments/")) {
        return okEnvelope([{ id: "dept-1", name: "Obstetrics", code: "OBG" }]);
      }
      if (path.startsWith("/appointments/doctors/")) {
        return okEnvelope([{ id: "doc-1", display_name: "Dr. Ananya Rao" }]);
      }
      if (path.startsWith("/ipd/admissions/")) {
        return okEnvelope([]);
      }
      if (path.startsWith("/maternity/episodes/?")) {
        return okEnvelope([SAMPLE_EPISODE], {
          page: 1,
          page_size: 20,
          total_count: 1,
          total_pages: 1,
          has_next: false,
          has_previous: false,
        });
      }
      if (path === "/maternity/episodes/" && options?.method === "POST") {
        epCreateAttempts += 1;
        epKeys.push(new Headers(options.headers).get("Idempotency-Key") || "");
        if (epCreateAttempts === 1) {
          throw {
            error: { code: "TEMPORARY_FAILURE", message: "Transient gateway timeout.", field_errors: null },
          };
        }
        return okEnvelope({ ...SAMPLE_EPISODE_DETAIL, episode_number: "MAT-2026-002" });
      }
      if (path === `/maternity/episodes/${SAMPLE_EPISODE.id}/` || path === "/maternity/episodes/ep-1/") {
        return okEnvelope(SAMPLE_EPISODE_DETAIL);
      }
      if (path.includes("/charges/")) return okEnvelope({ items: [] });
      if (path.includes("/labour-delivery/")) return okEnvelope(null);
      return okEnvelope([]);
    });

    render(<MaternityWorkspace effectivePermissions={FULL_MAT_PERMISSIONS} roleCode="R-04" />);

    fireEvent.click(await screen.findByRole("button", { name: "Maternity Episodes" }));
    await screen.findByText("MAT-2026-001");

    // Server-side search and filters
    fireEvent.change(screen.getByLabelText("Search maternity episodes"), { target: { value: "Sita" } });
    fireEvent.change(screen.getByLabelText("Episode status filter"), { target: { value: "in_labour" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() =>
      expect(apiSpy).toHaveBeenCalledWith(
        expect.stringContaining("/maternity/episodes/?page=1&page_size=20&search=Sita&status=in_labour"),
      ),
    );

    // Open episode form & verify explicit external selector errors + retry
    fireEvent.click(screen.getByRole("button", { name: "Open maternity episode" }));
    expect(await screen.findByText(/Patients \(`\/patients\/`\): \[PERMISSION_DENIED\]/)).toBeInTheDocument();
    expect(screen.getByText(/Beds \(`\/beds\/`\): \[PERMISSION_DENIED\]/)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Mother patient UUID"), { target: { value: "pat-uuid-1" } });
    fireEvent.change(screen.getByLabelText("Admission indication"), { target: { value: "Term pregnancy" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm maternity episode" }));
    expect(await screen.findByText(/Transient gateway timeout/)).toBeInTheDocument();

    // Retry with identical payload must reuse the exact same Idempotency-Key
    fireEvent.click(screen.getByRole("button", { name: "Confirm maternity episode" }));
    await screen.findByText("Opened maternity episode MAT-2026-002.");
    expect(epKeys).toHaveLength(2);
    expect(epKeys[0]).toBeTruthy();
    expect(epKeys[0]).toBe(epKeys[1]);
  });

  it("enforces un-auto-checked clinical defaults in labour and postnatal forms and routes newborns via dropdown", async () => {
    const postCalls: Array<{ path: string; body: Record<string, unknown>; headers?: Headers }> = [];
    const newbornKeys: string[] = [];
    let newbornAttempts = 0;

    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path, options) => {
      if (path === "/maternity/dashboard/") return okEnvelope(SAMPLE_DASHBOARD);
      if (path.startsWith("/maternity/episodes/?")) {
        return okEnvelope([SAMPLE_EPISODE], {
          page: 1,
          page_size: 20,
          total_count: 1,
          total_pages: 1,
          has_next: false,
          has_previous: false,
        });
      }
      if (path === "/maternity/episodes/ep-1/") return okEnvelope(SAMPLE_EPISODE_DETAIL);
      if (path === "/maternity/episodes/ep-1/labour-delivery/" && (!options?.method || options.method === "GET")) {
        return okEnvelope(null);
      }
      if (path === "/maternity/episodes/ep-1/charges/" && (!options?.method || options.method === "GET")) {
        return okEnvelope({ items: [] });
      }
      if (path === "/maternity/episodes/ep-1/newborns/" && options?.method === "POST") {
        newbornAttempts += 1;
        newbornKeys.push(new Headers(options.headers).get("Idempotency-Key") || "");
        if (newbornAttempts === 1) {
          throw { error: { code: "CONFLICT", message: "Retry test", field_errors: null } };
        }
        return okEnvelope(SAMPLE_NEWBORN);
      }
      if (path === "/maternity/episodes/ep-1/postnatal-checks/" && options?.method === "POST") {
        const parsed = JSON.parse(String(options.body));
        postCalls.push({ path, body: parsed });
        return okEnvelope({
          id: "pn-1",
          check_number: "PNC-001",
          episode: "ep-1",
          hospital: "hosp-1",
          subject_type: "newborn",
          newborn: "nb-1",
          newborn_record_number: "NB-2026-001",
          recorded_by: "user-1",
          recorded_at: "2026-12-14T11:00:00Z",
          temperature_c: "36.8",
          pulse_bpm: 132,
          respiratory_rate: 42,
          systolic_bp_mmhg: null,
          diastolic_bp_mmhg: null,
          spo2_percent: "98.0",
          fundus_status: "",
          lochia_status: "",
          wound_status: "",
          newborn_jaundice_checked: false,
          newborn_cord_clean: parsed.newborn_cord_clean,
          feeding_adequacy_notes: "",
          clinical_observations: "Routine check",
          escalation_needed: false,
          nursing_assessment: null,
          created_at: "2026-12-14T11:00:00Z",
          updated_at: "2026-12-14T11:00:00Z",
        });
      }
      return okEnvelope([]);
    });

    render(<MaternityWorkspace effectivePermissions={FULL_MAT_PERMISSIONS} roleCode="R-03" />);
    fireEvent.click(await screen.findByRole("button", { name: "Maternity Episodes" }));
    fireEvent.click(await screen.findByRole("button", { name: "Open episode" }));
    await screen.findByText(/Mother UHID:/i);

    // Labour tab refuses save until placenta status is deliberately selected
    fireEvent.click(screen.getByRole("button", { name: "Labour & Delivery" }));
    const placentaSelect = screen.getByLabelText("Placenta delivered complete") as HTMLSelectElement;
    expect(placentaSelect.value).toBe("");
    expect(placentaSelect.checkValidity()).toBe(false);
    fireEvent.submit(placentaSelect.closest("form")!);
    expect(
      await screen.findByText("Deliberately select whether placenta delivery is complete before saving."),
    ).toBeInTheDocument();

    // Newborn registration reuses Idempotency-Key across retry and keeps immunizations unchecked by default
    fireEvent.click(screen.getByRole("button", { name: "Newborns (1)" }));
    fireEvent.click(screen.getByRole("button", { name: "Register newborn UHID" }));
    await screen.findByText(/Retry test/);
    fireEvent.click(screen.getByRole("button", { name: "Register newborn UHID" }));
    await screen.findByText("Registered newborn NB-2026-001 (UHID UHID-NB-100).");
    expect(newbornKeys).toEqual([newbornKeys[0], newbornKeys[0]]);

    // Postnatal check requires deliberate newborn dropdown, cord status, and nursing sync choice
    fireEvent.click(screen.getByRole("button", { name: "Postnatal Checks (0)" }));
    fireEvent.change(screen.getByLabelText("Postnatal subject"), { target: { value: "newborn" } });
    fireEvent.change(screen.getByLabelText("Postnatal newborn selector"), { target: { value: "nb-1" } });
    fireEvent.change(screen.getByLabelText("Newborn cord clean status"), { target: { value: "true" } });
    fireEvent.change(screen.getByLabelText("Sync postnatal check to nursing"), { target: { value: "false" } });
    fireEvent.click(screen.getByRole("button", { name: "Record postnatal check" }));

    await screen.findByText("Recorded postnatal check PNC-001.");
    expect(postCalls[0].body).toMatchObject({
      subject_type: "newborn",
      newborn_id: "nb-1",
      newborn_cord_clean: true,
      sync_to_nursing: false,
    });
  });

  it("handles 2-step BBK intake -> MAT link, surfaces Doctor-workspace 403 guidance, charges & discharge idempotency", async () => {
    let bbkIntakeCalledWithSubId = "";
    let chargeKey = "";
    let dischargeKey = "";
    let blockBbk = true;

    const apiSpy = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path, options) => {
      if (path === "/maternity/dashboard/") return okEnvelope(SAMPLE_DASHBOARD);
      if (path.startsWith("/maternity/episodes/?")) {
        return okEnvelope([SAMPLE_EPISODE], {
          page: 1,
          page_size: 20,
          total_count: 1,
          total_pages: 1,
          has_next: false,
          has_previous: false,
        });
      }
      if (path === "/maternity/episodes/ep-1/") return okEnvelope(SAMPLE_EPISODE_DETAIL);
      if (path === "/maternity/episodes/ep-1/labour-delivery/") return okEnvelope(null);
      if (path === "/maternity/episodes/ep-1/charges/" && (!options?.method || options.method === "GET")) {
        return okEnvelope({ items: [] });
      }
      if (path === "/blood-bank/encounters/enc-mother-1/requests/" && options?.method === "POST") {
        if (blockBbk) {
          throw {
            error: {
              code: "PERMISSION_DENIED",
              message: "Blood request intake requires doctor workspace.",
              field_errors: null,
            },
          };
        }
        const body = JSON.parse(String(options.body));
        bbkIntakeCalledWithSubId = body.submission_id;
        return okEnvelope({ id: "bbk-req-1", submission_id: body.submission_id, status: "pending_review" });
      }
      if (path === "/maternity/episodes/ep-1/blood-requests/" && options?.method === "POST") {
        const body = JSON.parse(String(options.body));
        expect(new Headers(options.headers).get("Idempotency-Key")).toBeTruthy();
        return okEnvelope({
          id: "mat-br-1",
          episode: "ep-1",
          blood_request: "bbk-req-1",
          component: body.component,
          quantity: body.quantity,
          indication_category: body.indication_category,
          indication: body.indication,
          priority: body.priority,
          submission_id: body.submission_id,
          status: "pending_review",
          notes: body.notes || "",
          created_at: "2026-12-14T11:00:00Z",
        });
      }
      if (path === "/maternity/episodes/ep-1/charges/" && options?.method === "POST") {
        chargeKey = new Headers(options.headers).get("Idempotency-Key") || "";
        return okEnvelope({
          id: "chg-1",
          episode: "ep-1",
          newborn: null,
          charge_key: "MAT-DEL-001",
          service_code: "SVC-DEL",
          quantity: "1.000",
          description: "Delivery room tariff",
          outbox_event_id: "outbox-1",
          created_at: "2026-12-14T11:05:00Z",
        });
      }
      if (path === "/maternity/episodes/ep-1/discharge/" && options?.method === "POST") {
        dischargeKey = new Headers(options.headers).get("Idempotency-Key") || "";
        return okEnvelope({ ...SAMPLE_EPISODE_DETAIL, status: "discharged" });
      }
      return okEnvelope([]);
    });

    render(<MaternityWorkspace effectivePermissions={FULL_MAT_PERMISSIONS} roleCode="R-03" />);
    fireEvent.click(await screen.findByRole("button", { name: "Maternity Episodes" }));
    fireEvent.click(await screen.findByRole("button", { name: "Open episode" }));
    await screen.findByText(/Mother UHID:/i);

    // Blood tab: first attempt gets 403 Doctor-workspace message without calling MAT link prematurely
    fireEvent.click(screen.getByRole("button", { name: "Blood Requests (0)" }));
    fireEvent.change(screen.getByLabelText("Blood clinical indication"), { target: { value: "Surgical standby" } });
    fireEvent.click(screen.getByRole("button", { name: "Submit to BBK & link to episode" }));
    expect(
      await screen.findByText(/Blood Bank intake step requires Doctor workspace/),
    ).toBeInTheDocument();
    expect(apiSpy).not.toHaveBeenCalledWith("/maternity/episodes/ep-1/blood-requests/", expect.anything());

    // Succeed 2-step intake -> MAT link with identical submission_id
    blockBbk = false;
    fireEvent.click(screen.getByRole("button", { name: "Submit to BBK & link to episode" }));
    await screen.findByText(/Submitted to Blood Bank intake and linked/);
    expect(bbkIntakeCalledWithSubId).toBeTruthy();

    // Billing trace POST attaches Idempotency-Key
    fireEvent.click(screen.getByRole("button", { name: "Billing Trace (0)" }));
    fireEvent.change(screen.getByLabelText("Billing service code"), { target: { value: "SVC-DEL" } });
    fireEvent.change(screen.getByLabelText("Unique charge key"), { target: { value: "MAT-DEL-001" } });
    fireEvent.change(screen.getByLabelText("Charge description"), { target: { value: "Delivery room tariff" } });
    fireEvent.click(screen.getByRole("button", { name: "Post approved charge" }));
    await screen.findByText("Posted charge MAT-DEL-001 (SVC-DEL).");
    expect(chargeKey).toBeTruthy();

    // Discharge POST attaches Idempotency-Key
    fireEvent.click(screen.getByRole("button", { name: "Discharge" }));
    fireEvent.change(screen.getByLabelText("Final diagnosis"), { target: { value: "Postnatal recovery" } });
    fireEvent.change(screen.getByLabelText("Hospital course"), { target: { value: "Uncomplicated delivery" } });
    fireEvent.click(screen.getByRole("button", { name: "Finalize maternal & newborn discharge" }));
    await screen.findByText(/Discharged maternity episode/);
    expect(dischargeKey).toBeTruthy();
  });

  it("opens Newborn Register, renders terminal newborn lock notice, and updates active newborn records", async () => {
    const apiSpy = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path, options) => {
      if (path === "/maternity/dashboard/") return okEnvelope(SAMPLE_DASHBOARD);
      if (path.startsWith("/maternity/newborns/?")) {
        return okEnvelope(
          [
            SAMPLE_NEWBORN,
            { ...SAMPLE_NEWBORN, id: "nb-term", newborn_record_number: "NB-2026-099", care_status: "discharged" },
          ],
          { page: 1, page_size: 20, total_count: 2, total_pages: 1, has_next: false, has_previous: false },
        );
      }
      if (path === "/maternity/newborns/nb-term/") {
        return okEnvelope({ ...SAMPLE_NEWBORN, id: "nb-term", newborn_record_number: "NB-2026-099", care_status: "discharged" });
      }
      if (path === "/maternity/newborns/nb-1/" && (!options?.method || options.method === "GET")) {
        return okEnvelope(SAMPLE_NEWBORN);
      }
      if (path === "/maternity/newborns/nb-1/" && options?.method === "PATCH") {
        return okEnvelope({ ...SAMPLE_NEWBORN, vitamin_k_given: true });
      }
      return okEnvelope([]);
    });

    render(<MaternityWorkspace effectivePermissions={FULL_MAT_PERMISSIONS} roleCode="R-04" />);
    fireEvent.click(await screen.findByRole("button", { name: "Newborn Register" }));
    await screen.findByText("NB-2026-001");

    const openButtons = screen.getAllByRole("button", { name: "Open newborn detail" });
    // Open terminal newborn -> update form locked
    fireEvent.click(openButtons[1]);
    expect(
      await screen.findByText(/This newborn record is in terminal status/),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save newborn care" })).not.toBeInTheDocument();

    // Open active newborn -> save Vitamin K via PATCH
    fireEvent.click(openButtons[0]);
    await screen.findByText("Update Newborn Care, Feeding & Immunizations");
    fireEvent.click(screen.getByLabelText("Vitamin K given"));
    fireEvent.click(screen.getByRole("button", { name: "Save newborn care" }));
    await screen.findByText("Updated newborn record NB-2026-001.");
    expect(apiSpy).toHaveBeenCalledWith(
      "/maternity/newborns/nb-1/",
      expect.objectContaining({ method: "PATCH", body: expect.stringContaining('"vitamin_k_given":true') }),
    );
  });
});
