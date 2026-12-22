import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as emrApi from "@/features/emr/api";
import type { PatientAllergyItem } from "@/features/emr/types";
import { DoctorPatientAllergyAlerts } from "./DoctorPatientAllergyAlerts";

const allergy: PatientAllergyItem = {
  id: "allergy-1",
  patient_id: "patient-1",
  encounter_id: "enc-1",
  substance: "Penicillin",
  reaction: "Rash",
  severity: "high",
  status: "active",
  onset_date: null,
  recorded_by_id: "doctor-1",
  recorded_by_name: "Dr Synthetic",
  verified_by_id: null,
  verified_by_name: null,
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-01T10:00:00Z",
};

describe("DoctorPatientAllergyAlerts", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("shows active allergy alerts only for the selected patient", async () => {
    const list = vi.spyOn(emrApi, "listPatientAllergiesApi").mockResolvedValue({
      items: [allergy, { ...allergy, id: "other-patient", patient_id: "patient-2" }],
      totalCount: 2,
    });

    render(<DoctorPatientAllergyAlerts patientId="patient-1" />);

    expect(await screen.findByText("Penicillin")).toBeInTheDocument();
    expect(screen.getByText("Rash")).toBeInTheDocument();
    expect(screen.getByText("high")).toBeInTheDocument();
    expect(list).toHaveBeenCalledWith("patient-1", { status: "active", page_size: 50 });
  });
});
