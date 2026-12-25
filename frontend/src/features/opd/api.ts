import { apiRequest, type ApiSuccessEnvelope } from "@/lib/api/client";

import type {
  OpdEncounterItem,
  OpdEncounterStatus,
  OpdEncounterUpdatePayload,
  OpdVisitType,
} from "./types";

function extractCount(res: ApiSuccessEnvelope<unknown[]>): number {
  const pag = res.meta?.pagination;
  if (pag && typeof pag.count === "number") return pag.count;
  return res.data.length;
}

export interface OpdEncounterQueryParams {
  status?: OpdEncounterStatus | "";
  visit_type?: OpdVisitType | "";
  patient_id?: string;
  date?: string;
  search?: string;
  ordering?: string;
  include_completed?: boolean;
  page?: number;
  page_size?: number;
}

function buildEncounterQuery(params: OpdEncounterQueryParams): string {
  const query = new URLSearchParams();
  if (params.status) query.set("status", params.status);
  if (params.visit_type) query.set("visit_type", params.visit_type);
  if (params.patient_id) query.set("patient_id", params.patient_id);
  if (params.date) query.set("date", params.date);
  if (params.search) query.set("search", params.search);
  if (params.ordering) query.set("ordering", params.ordering);
  if (params.include_completed) query.set("include_completed", "true");
  if (params.page) query.set("page", String(params.page));
  if (params.page_size) query.set("page_size", String(params.page_size));
  return query.toString();
}

export async function listOpdWorklistApi(
  params: OpdEncounterQueryParams = {},
): Promise<{ items: OpdEncounterItem[]; totalCount: number }> {
  const qs = buildEncounterQuery(params);
  const res = await apiRequest<OpdEncounterItem[]>(
    qs ? `/opd/worklist/?${qs}` : "/opd/worklist/",
  );
  return { items: res.data, totalCount: extractCount(res) };
}

export async function listOpdEncountersApi(
  params: OpdEncounterQueryParams = {},
): Promise<{ items: OpdEncounterItem[]; totalCount: number }> {
  const qs = buildEncounterQuery(params);
  const res = await apiRequest<OpdEncounterItem[]>(
    qs ? `/opd/encounters/?${qs}` : "/opd/encounters/",
  );
  return { items: res.data, totalCount: extractCount(res) };
}

export async function getOpdEncounterDetailApi(
  encounterId: string,
): Promise<ApiSuccessEnvelope<OpdEncounterItem>> {
  return apiRequest<OpdEncounterItem>(
    `/opd/encounters/${encodeURIComponent(encounterId)}/`,
  );
}

export async function updateOpdEncounterApi(
  encounterId: string,
  payload: OpdEncounterUpdatePayload,
): Promise<ApiSuccessEnvelope<OpdEncounterItem>> {
  return apiRequest<OpdEncounterItem>(
    `/opd/encounters/${encodeURIComponent(encounterId)}/`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
}

export async function startOpdEncounterApi(
  encounterId: string,
): Promise<ApiSuccessEnvelope<OpdEncounterItem>> {
  return apiRequest<OpdEncounterItem>(
    `/opd/encounters/${encodeURIComponent(encounterId)}/start/`,
    {
      method: "POST",
      body: JSON.stringify({}),
    },
  );
}

export async function completeOpdEncounterApi(
  encounterId: string,
): Promise<ApiSuccessEnvelope<OpdEncounterItem>> {
  return apiRequest<OpdEncounterItem>(
    `/opd/encounters/${encodeURIComponent(encounterId)}/complete/`,
    {
      method: "POST",
      body: JSON.stringify({}),
    },
  );
}
