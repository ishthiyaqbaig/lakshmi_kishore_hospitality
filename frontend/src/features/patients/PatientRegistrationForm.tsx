import { useRef, useState, type FormEvent } from "react";
import { AlertTriangle, CheckCircle2, UserPlus } from "lucide-react";

import { FormField } from "@/components/shared/FormControls";
import { ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type { ApiErrorEnvelope } from "@/lib/api/client";

import {
  createIdempotencyKey,
  getDuplicateCandidatesApi,
  registerPatientApi,
} from "./api";
import type {
  PatientRegistrationPayload,
  PatientRegistrationResult,
  PatientSex,
  AdvisoryDuplicateCandidate,
  PreferredLanguage,
  ReferralSourceType,
  RegistrationSourceInput,
} from "./types";

interface FormValues {
  firstName: string;
  middleName: string;
  lastName: string;
  dateOfBirth: string;
  approximateAge: string;
  sex: PatientSex | "";
  bloodGroup: string;
  phone: string;
  mobileSecondary: string;
  email: string;
  preferredLanguage: PreferredLanguage;
  registrationSource: RegistrationSourceInput;
  isAssistedRegistration: boolean;
  sharedPhoneBelongsTo: string;
  addressLine: string;
  addressLine2: string;
  village: string;
  mandal: string;
  district: string;
  state: string;
  pinCode: string;
  referralSourceType: ReferralSourceType | "";
  referringPartyName: string;
  referringContact: string;
  referralNotes: string;
  includeGuardian: boolean;
  guardianName: string;
  guardianRelationship: string;
  guardianPhone: string;
  isLegalGuardian: boolean;
  includeEmergencyContact: boolean;
  emergencyName: string;
  emergencyRelationship: string;
  emergencyPhone: string;
  includeConsent: boolean;
  consentStatus: "granted" | "denied";
  consentWitness: string;
}

const INITIAL_VALUES: FormValues = {
  firstName: "",
  middleName: "",
  lastName: "",
  dateOfBirth: "",
  approximateAge: "",
  sex: "",
  bloodGroup: "",
  phone: "",
  mobileSecondary: "",
  email: "",
  preferredLanguage: "en",
  registrationSource: "counter",
  isAssistedRegistration: false,
  sharedPhoneBelongsTo: "",
  addressLine: "",
  addressLine2: "",
  village: "",
  mandal: "",
  district: "",
  state: "Andhra Pradesh",
  pinCode: "",
  referralSourceType: "",
  referringPartyName: "",
  referringContact: "",
  referralNotes: "",
  includeGuardian: false,
  guardianName: "",
  guardianRelationship: "",
  guardianPhone: "",
  isLegalGuardian: false,
  includeEmergencyContact: false,
  emergencyName: "",
  emergencyRelationship: "",
  emergencyPhone: "",
  includeConsent: false,
  consentStatus: "granted",
  consentWitness: "",
};

const LABELS = {
  en: {
    heading: "Register new patient",
    subtitle:
      "Create a patient record with a hospital ID. Phone and email are optional.",
    submit: "Register patient",
    submitting: "Registering patient...",
    reset: "Register another patient",
    firstName: "First name",
    dob: "Date of birth",
    approxAge: "Approximate age (0–130)",
    phone: "Mobile phone (optional)",
    email: "Email (optional)",
  },
  te: {
    heading: "కొత్త రోగి నమోదు (Patient Registration)",
    subtitle:
      "హాస్పిటల్ ఐడీతో రోగి రికార్డును సృష్టించండి. ఫోన్ మరియు ఇమెయిల్ ఐచ్ఛికం.",
    submit: "రోగిని నమోదు చేయండి (Register)",
    submitting: "నమోదు అవుతోంది...",
    reset: "మరొక రోగిని నమోదు చేయండి",
    firstName: "మొదటి పేరు (First name)",
    dob: "పుట్టిన తేదీ (Date of birth)",
    approxAge: "అంచనా వయస్సు (0–130)",
    phone: "ఫోన్ నంబర్ (ఐచ్ఛికం)",
    email: "ఇమెయిల్ (ఐచ్ఛికం)",
  },
};

function trimOrNull(val: string): string | null {
  const cleaned = val.trim();
  return cleaned.length > 0 ? cleaned : null;
}

function buildPayload(v: FormValues): PatientRegistrationPayload {
  const approxNum = v.approximateAge.trim() ? Number(v.approximateAge.trim()) : null;
  return {
    first_name: v.firstName.trim(),
    middle_name: trimOrNull(v.middleName),
    last_name: trimOrNull(v.lastName),
    date_of_birth: trimOrNull(v.dateOfBirth),
    approximate_age: approxNum,
    sex: (v.sex || null) as PatientSex | null,
    blood_group: trimOrNull(v.bloodGroup),
    phone: trimOrNull(v.phone),
    mobile_secondary: trimOrNull(v.mobileSecondary),
    email: trimOrNull(v.email),
    preferred_language: v.preferredLanguage,
    address_line: trimOrNull(v.addressLine),
    address_line_2: trimOrNull(v.addressLine2),
    village: trimOrNull(v.village),
    mandal: trimOrNull(v.mandal),
    district: trimOrNull(v.district),
    state: trimOrNull(v.state),
    pin_code: trimOrNull(v.pinCode),
    registration_source: v.registrationSource,
    is_assisted_registration: v.isAssistedRegistration,
    shared_phone_belongs_to: trimOrNull(v.sharedPhoneBelongsTo),
    referral_source_type: (v.referralSourceType || null) as ReferralSourceType | null,
    referring_party_name: trimOrNull(v.referringPartyName),
    referring_contact: trimOrNull(v.referringContact),
    referral_notes: trimOrNull(v.referralNotes),
    guardian: v.includeGuardian
      ? {
          full_name: v.guardianName.trim(),
          relationship: trimOrNull(v.guardianRelationship),
          phone: trimOrNull(v.guardianPhone),
          is_primary: true,
          is_legal_guardian: v.isLegalGuardian,
        }
      : null,
    emergency_contact: v.includeEmergencyContact
      ? {
          contact_name: v.emergencyName.trim(),
          relationship: trimOrNull(v.emergencyRelationship),
          phone: trimOrNull(v.emergencyPhone),
          priority_order: 1,
        }
      : null,
    consents: v.includeConsent
      ? [
          {
            consent_type: "GENERAL_REGISTRATION",
            consent_status: v.consentStatus,
            witness_name: trimOrNull(v.consentWitness),
          },
        ]
      : [],
  };
}

function validateClientValues(v: FormValues): Record<string, string> {
  const errors: Record<string, string> = {};
  if (!v.firstName.trim()) {
    errors.first_name = "First name is required.";
  }
  const hasDob = Boolean(v.dateOfBirth.trim());
  const hasAge = Boolean(v.approximateAge.trim());
  if (!hasDob && !hasAge) {
    errors.date_of_birth = "Provide date of birth or approximate age.";
  }
  if (hasAge) {
    const parsed = Number(v.approximateAge.trim());
    if (!Number.isInteger(parsed) || parsed < 0 || parsed > 130) {
      errors.approximate_age = "Approximate age must be an integer between 0 and 130.";
    }
  }
  if (v.pinCode.trim() && !/^[0-9]{6}$/.test(v.pinCode.trim())) {
    errors.pin_code = "PIN code must be exactly 6 digits.";
  }
  if (v.email.trim() && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v.email.trim())) {
    errors.email = "Enter a valid email address or leave blank.";
  }
  if (v.includeGuardian && !v.guardianName.trim()) {
    errors.guardian_name = "Guardian full name is required when guardian is included.";
  }
  if (v.includeEmergencyContact && !v.emergencyName.trim()) {
    errors.emergency_name =
      "Emergency contact name is required when emergency contact is included.";
  }
  return errors;
}

export function PatientRegistrationForm({
  language = "en",
  onRegistered,
  onOpenPatient,
}: {
  language?: PreferredLanguage;
  onRegistered?: (patient: PatientRegistrationResult) => void;
  onOpenPatient?: (patientId: string) => void;
}) {
  const t = LABELS[language];
  const [values, setValues] = useState<FormValues>(INITIAL_VALUES);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [submitting, setSubmitting] = useState(false);
  const [apiError, setApiError] = useState<string | null>(null);
  const [registered, setRegistered] = useState<PatientRegistrationResult | null>(null);
  const [duplicateReview, setDuplicateReview] = useState<{
    signature: string;
    candidates: AdvisoryDuplicateCandidate[];
  } | null>(null);

  // Preserve the same Idempotency-Key across unchanged retries; rotate only when payload changes.
  const idempotencyRef = useRef<{ key: string; payloadSignature: string | null }>({
    key: createIdempotencyKey(),
    payloadSignature: null,
  });

  const updateField = <K extends keyof FormValues>(field: K, val: FormValues[K]) => {
    setValues((prev) => ({ ...prev, [field]: val }));
    setApiError(null);
    setDuplicateReview(null);
  };

  const handleReset = () => {
    setValues(INITIAL_VALUES);
    setFieldErrors({});
    setApiError(null);
    setRegistered(null);
    setDuplicateReview(null);
    idempotencyRef.current = {
      key: createIdempotencyKey(),
      payloadSignature: null,
    };
  };

  const submitRegistration = async (
    payload: PatientRegistrationPayload,
    signature: string,
  ) => {
    if (
      idempotencyRef.current.payloadSignature !== null &&
      idempotencyRef.current.payloadSignature !== signature
    ) {
      idempotencyRef.current = {
        key: createIdempotencyKey(),
        payloadSignature: signature,
      };
    } else {
      idempotencyRef.current.payloadSignature = signature;
    }

    setSubmitting(true);
    try {
      const response = await registerPatientApi(payload, idempotencyRef.current.key);
      setRegistered(response.data);
      setDuplicateReview(null);
      onRegistered?.(response.data);
    } catch (err) {
      const env = err as ApiErrorEnvelope;
      if (env?.error) {
        if (env.error.field_errors) {
          const mapped: Record<string, string> = {};
          for (const [k, msgs] of Object.entries(env.error.field_errors)) {
            if (Array.isArray(msgs) && msgs.length > 0) {
              mapped[k] = msgs[0];
            }
          }
          setFieldErrors(mapped);
        }
        setApiError(`${env.error.code}: ${env.error.message}`);
      } else {
        setApiError("Network or server error. Retrying will reuse your safe Idempotency-Key.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (submitting) return;

    setApiError(null);
    const localErrs = validateClientValues(values);
    setFieldErrors(localErrs);
    if (Object.keys(localErrs).length > 0) {
      return;
    }

    const payload = buildPayload(values);
    const signature = JSON.stringify(payload);
    if (duplicateReview?.signature === signature) {
      await submitRegistration(payload, signature);
      return;
    }

    setSubmitting(true);
    try {
      const duplicateResponse = await getDuplicateCandidatesApi({
        name: [values.firstName, values.middleName, values.lastName]
          .map((part) => part.trim())
          .filter(Boolean)
          .join(" "),
        phone: values.phone,
        date_of_birth: values.dateOfBirth,
      });
      if (duplicateResponse.data.length > 0) {
        setDuplicateReview({ signature, candidates: duplicateResponse.data });
        return;
      }
      await submitRegistration(payload, signature);
    } catch (err) {
      const env = err as ApiErrorEnvelope;
      setApiError(
        env?.error
          ? `${env.error.code}: ${env.error.message}`
          : "Could not check for possible duplicate patients. Retry before registering.",
      );
    } finally {
      setSubmitting(false);
    }
  };

  const handleContinueAfterDuplicateReview = async () => {
    if (!duplicateReview || submitting) return;
    const payload = buildPayload(values);
    const signature = JSON.stringify(payload);
    if (duplicateReview.signature !== signature) {
      setDuplicateReview(null);
      setApiError("Registration details changed. Check for possible duplicates again.");
      return;
    }
    await submitRegistration(payload, signature);
  };

  if (registered) {
    return (
      <div className="space-y-4">
        <Card className="border-emerald-300 bg-emerald-50/70 dark:bg-emerald-950/30 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-emerald-900 dark:text-emerald-200 font-semibold">
              <CheckCircle2 className="h-5 w-5" aria-hidden="true" />
              <span>Patient registered cleanly</span>
            </div>
            <StatusBadge label={`UHID: ${registered.uhid}`} tone="ok" />
          </div>
          <dl className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-sm">
            <div>
              <dt className="text-xs text-muted">Full name</dt>
              <dd className="font-semibold text-ink">{registered.full_name}</dd>
            </div>
            <div>
              <dt className="text-xs text-muted">Permanent UHID</dt>
              <dd className="font-mono font-bold text-ink">{registered.uhid}</dd>
            </div>
            <div>
              <dt className="text-xs text-muted">Patient UUID</dt>
              <dd className="font-mono text-xs text-muted break-all">{registered.id}</dd>
            </div>
          </dl>
          <div className="flex flex-wrap gap-2 text-xs text-muted">
            <span>Guardians recorded: {registered.guardians.length}</span>
            <span>•</span>
            <span>Emergency contacts recorded: {registered.emergency_contacts.length}</span>
            <span>•</span>
            <span>Explicit consents recorded: {registered.consents.length}</span>
          </div>
          <div
            role="status"
            aria-label="Patient Portal enrollment status"
            className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-950 dark:bg-amber-950/30 dark:text-amber-100"
          >
            <strong>Patient Portal enrollment is not active.</strong>
            <p className="mt-1">
              Reception registration creates the patient record only. It does not
              create or link an IAM account. Portal access requires the hospital-approved
              identity and account-ownership verification process; a UHID or contact
              number alone is not proof.
            </p>
            <p className="mt-1 font-medium">
              Account activation is not available yet. No password, OTP, IAM account,
              or Patient Portal access has been issued from this registration.
            </p>
          </div>
          <div className="pt-1 flex flex-wrap gap-2">
            {onOpenPatient && (
              <Button
                type="button"
                variant="secondary"
                onClick={() => onOpenPatient(registered.id)}
              >
                Open patient record
              </Button>
            )}
            <Button type="button" onClick={handleReset}>
              {t.reset}
            </Button>
          </div>
        </Card>

        {registered.duplicate_candidates.length > 0 && (
          <Card className="border-amber-300 bg-amber-50/70 dark:bg-amber-950/30 space-y-2">
            <div className="flex items-center gap-2 font-semibold text-amber-900 dark:text-amber-200">
              <AlertTriangle className="h-4 w-4" aria-hidden="true" />
              <span>Advisory potential duplicate records detected (no auto-merge)</span>
            </div>
            <ul className="space-y-1 text-sm text-ink">
              {registered.duplicate_candidates.map((cand) => (
                <li key={cand.patient_id} className="flex flex-wrap gap-2">
                  <span className="font-mono font-semibold">{cand.uhid}</span>
                  <span>{cand.full_name}</span>
                  {cand.phone_masked && (
                    <span className="text-muted">({cand.phone_masked})</span>
                  )}
                  <StatusBadge label={`Score ${cand.match_score}`} tone="warn" />
                </li>
              ))}
            </ul>
          </Card>
        )}
      </div>
    );
  }

  return (
    <Card className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-line pb-3">
        <div>
          <h2 className="text-lg font-bold text-ink flex items-center gap-2">
            <UserPlus className="h-5 w-5 text-primary" aria-hidden="true" />
            <span>{t.heading}</span>
          </h2>
          <p className="text-sm text-muted">{t.subtitle}</p>
        </div>
      </div>

      {submitting && <LoadingState message={t.submitting} />}
      {apiError && <ErrorState title="Registration rejected" message={apiError} />}

      {duplicateReview && (
        <Card role="alert" className="space-y-3 border-amber-300 bg-amber-50/70 dark:bg-amber-950/30">
          <div>
            <h3 className="font-semibold text-amber-950 dark:text-amber-100">
              Potential matching patient records found
            </h3>
            <p className="text-sm text-muted">
              Review these records before continuing. This advisory check does not confirm identity or merge records.
            </p>
          </div>
          <ul className="space-y-2 text-sm">
            {duplicateReview.candidates.map((candidate) => (
              <li key={candidate.patient_id} className="flex flex-wrap items-center gap-2">
                <span className="font-mono font-semibold">{candidate.uhid}</span>
                <span>{candidate.full_name}</span>
                {candidate.phone_masked && <span className="text-muted">({candidate.phone_masked})</span>}
                {onOpenPatient && (
                  <Button
                    type="button"
                    variant="secondary"
                    disabled={submitting}
                    onClick={() => onOpenPatient(candidate.patient_id)}
                  >
                    Inspect record
                  </Button>
                )}
              </li>
            ))}
          </ul>
          <div className="flex flex-wrap gap-2">
            <Button
              type="button"
              disabled={submitting}
              onClick={() => void handleContinueAfterDuplicateReview()}
            >
              Continue registration after review
            </Button>
            <Button
              type="button"
              variant="secondary"
              disabled={submitting}
              onClick={() => setDuplicateReview(null)}
            >
              Cancel registration
            </Button>
          </div>
        </Card>
      )}

      <form onSubmit={handleSubmit} className="space-y-5" noValidate>
        <section className="space-y-3">
          <h3 className="text-sm font-semibold uppercase tracking-wide text-muted">
            Identity & demographics
          </h3>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <FormField
              id="pat-first-name"
              label={t.firstName}
              required
              error={fieldErrors.first_name}
            >
              <input
                id="pat-first-name"
                type="text"
                maxLength={100}
                value={values.firstName}
                onChange={(e) => updateField("firstName", e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              />
            </FormField>

            <FormField id="pat-middle-name" label="Middle name">
              <input
                id="pat-middle-name"
                type="text"
                maxLength={100}
                value={values.middleName}
                onChange={(e) => updateField("middleName", e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              />
            </FormField>

            <FormField id="pat-last-name" label="Last name">
              <input
                id="pat-last-name"
                type="text"
                maxLength={100}
                value={values.lastName}
                onChange={(e) => updateField("lastName", e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              />
            </FormField>

            <FormField
              id="pat-dob"
              label={t.dob}
              help="Required unless approximate age is provided"
              error={fieldErrors.date_of_birth}
            >
              <input
                id="pat-dob"
                type="date"
                value={values.dateOfBirth}
                onChange={(e) => updateField("dateOfBirth", e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              />
            </FormField>

            <FormField
              id="pat-approx-age"
              label={t.approxAge}
              error={fieldErrors.approximate_age}
            >
              <input
                id="pat-approx-age"
                type="number"
                min={0}
                max={130}
                value={values.approximateAge}
                onChange={(e) => updateField("approximateAge", e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              />
            </FormField>

            <FormField id="pat-sex" label="Sex">
              <select
                id="pat-sex"
                value={values.sex}
                onChange={(e) => updateField("sex", e.target.value as PatientSex | "")}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              >
                <option value="">Select (optional)</option>
                <option value="male">Male</option>
                <option value="female">Female</option>
                <option value="other">Other</option>
                <option value="unspecified">Unspecified</option>
              </select>
            </FormField>

            <FormField id="pat-blood-group" label="Blood group">
              <select
                id="pat-blood-group"
                value={values.bloodGroup}
                onChange={(e) => updateField("bloodGroup", e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              >
                <option value="">Unknown / Optional</option>
                {["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"].map((bg) => (
                  <option key={bg} value={bg}>
                    {bg}
                  </option>
                ))}
              </select>
            </FormField>

            <FormField id="pat-pref-lang" label="Preferred language">
              <select
                id="pat-pref-lang"
                value={values.preferredLanguage}
                onChange={(e) =>
                  updateField("preferredLanguage", e.target.value as PreferredLanguage)
                }
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              >
                <option value="en">English</option>
                <option value="te">Telugu (తెలుగు)</option>
              </select>
            </FormField>
          </div>
        </section>

        <section className="space-y-3 border-t border-line pt-4">
          <h3 className="text-sm font-semibold uppercase tracking-wide text-muted">
            Contact & address (phone/email optional)
          </h3>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <FormField id="pat-phone" label={t.phone} error={fieldErrors.phone}>
              <input
                id="pat-phone"
                type="tel"
                maxLength={20}
                value={values.phone}
                onChange={(e) => updateField("phone", e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              />
            </FormField>

            <FormField id="pat-email" label={t.email} error={fieldErrors.email}>
              <input
                id="pat-email"
                type="email"
                maxLength={254}
                value={values.email}
                onChange={(e) => updateField("email", e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              />
            </FormField>

            <FormField id="pat-pin" label="PIN code (6 digits)" error={fieldErrors.pin_code}>
              <input
                id="pat-pin"
                type="text"
                maxLength={6}
                value={values.pinCode}
                onChange={(e) => updateField("pinCode", e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              />
            </FormField>

            <FormField id="pat-address" label="Address line">
              <input
                id="pat-address"
                type="text"
                maxLength={200}
                value={values.addressLine}
                onChange={(e) => updateField("addressLine", e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              />
            </FormField>

            <FormField id="pat-village" label="Village / Locality">
              <input
                id="pat-village"
                type="text"
                maxLength={120}
                value={values.village}
                onChange={(e) => updateField("village", e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              />
            </FormField>

            <FormField id="pat-district" label="District">
              <input
                id="pat-district"
                type="text"
                maxLength={100}
                value={values.district}
                onChange={(e) => updateField("district", e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              />
            </FormField>

            <FormField
              id="pat-mandal"
              label={language === "te" ? "మండలం / తాలూకా (Mandal / Taluk)" : "Mandal / Taluk"}
            >
              <input
                id="pat-mandal"
                type="text"
                maxLength={120}
                value={values.mandal}
                onChange={(e) => updateField("mandal", e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              />
            </FormField>

            <FormField
              id="pat-state"
              label={language === "te" ? "రాష్ట్రం (State)" : "State"}
            >
              <input
                id="pat-state"
                type="text"
                maxLength={100}
                value={values.state}
                onChange={(e) => updateField("state", e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              />
            </FormField>

            <FormField
              id="pat-reg-source"
              label={language === "te" ? "నమోదు విధానం (Registration channel)" : "Registration channel"}
            >
              <select
                id="pat-reg-source"
                value={values.registrationSource}
                onChange={(e) =>
                  updateField("registrationSource", e.target.value as RegistrationSourceInput)
                }
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              >
                <option value="counter">Hospital Counter</option>
                <option value="rural">Rural Outreach / Assisted</option>
              </select>
            </FormField>

            <FormField
              id="pat-shared-phone-owner"
              label={
                language === "te"
                  ? "కుటుంబ ఫోన్ యజమాని (ఐచ్ఛికం)"
                  : "Shared family phone belongs to (optional)"
              }
            >
              <input
                id="pat-shared-phone-owner"
                type="text"
                maxLength={80}
                value={values.sharedPhoneBelongsTo}
                onChange={(e) => updateField("sharedPhoneBelongsTo", e.target.value)}
                placeholder="e.g. Spouse / Father / ASHA worker"
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              />
            </FormField>

            <div className="md:col-span-3">
              <label className="checkbox-card cursor-pointer rounded-xl border border-line bg-canvas px-4 py-3.5 text-sm font-medium text-ink">
                <input
                  type="checkbox"
                  className="mt-0.5 h-5 w-5 shrink-0 accent-primary"
                  checked={values.isAssistedRegistration}
                  onChange={(e) => updateField("isAssistedRegistration", e.target.checked)}
                />
                <span className="min-w-0 break-words leading-6">
                  {language === "te"
                    ? "సహాయక నమోదు (స్మార్ట్‌ఫోన్ / ఇమెయిల్ లేదు)"
                    : "Assisted registration (patient has no mobile/smartphone/email)"}
                </span>
              </label>
            </div>
          </div>
        </section>

        <section className="space-y-3 border-t border-line pt-4">
          <h3 className="text-sm font-semibold uppercase tracking-wide text-muted">
            {language === "te"
              ? "రిఫరల్ వివరాలు (Referral information — optional)"
              : "Referral information (optional)"}
          </h3>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <FormField id="pat-ref-type" label="Referral source">
              <select
                id="pat-ref-type"
                value={values.referralSourceType}
                onChange={(e) =>
                  updateField("referralSourceType", e.target.value as ReferralSourceType | "")
                }
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              >
                <option value="">Not specified</option>
                <option value="self">Self / Walk-in</option>
                <option value="doctor">Referring Doctor</option>
                <option value="clinic_hospital">Referring Clinic / Hospital</option>
                <option value="outreach_camp">Rural / Health Camp</option>
                <option value="government_scheme">Government Scheme / Programme</option>
                <option value="other">Other</option>
              </select>
            </FormField>
            <FormField id="pat-ref-party" label="Referring doctor / clinic / camp">
              <input
                id="pat-ref-party"
                type="text"
                maxLength={160}
                value={values.referringPartyName}
                onChange={(e) => updateField("referringPartyName", e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              />
            </FormField>
            <FormField
              id="pat-ref-contact"
              label="Referring contact (optional)"
              error={fieldErrors.referring_contact}
            >
              <input
                id="pat-ref-contact"
                type="tel"
                maxLength={20}
                value={values.referringContact}
                onChange={(e) => updateField("referringContact", e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              />
            </FormField>
            <div className="md:col-span-3">
              <FormField id="pat-ref-notes" label="Referral notes (optional)">
                <input
                  id="pat-ref-notes"
                  type="text"
                  maxLength={300}
                  value={values.referralNotes}
                  onChange={(e) => updateField("referralNotes", e.target.value)}
                  className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                />
              </FormField>
            </div>
          </div>
        </section>

        <section className="space-y-3 border-t border-line pt-4">
          <label className="checkbox-card cursor-pointer rounded-xl border border-line bg-canvas px-4 py-3.5 text-sm font-semibold leading-6 text-ink">
            <input
              type="checkbox"
              className="mt-0.5 h-5 w-5 shrink-0 accent-primary"
              checked={values.includeGuardian}
              onChange={(e) => updateField("includeGuardian", e.target.checked)}
            />
            <span>Add guardian / attendant (optional — created only if supplied)</span>
          </label>
          {values.includeGuardian && (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
              <FormField
                id="pat-guardian-name"
                label="Guardian full name"
                required
                error={fieldErrors.guardian_name}
              >
                <input
                  id="pat-guardian-name"
                  type="text"
                  maxLength={160}
                  value={values.guardianName}
                  onChange={(e) => updateField("guardianName", e.target.value)}
                  className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                />
              </FormField>
              <FormField
                id="pat-guardian-rel"
                label="Relationship (nullable if unknown)"
              >
                <input
                  id="pat-guardian-rel"
                  type="text"
                  maxLength={40}
                  value={values.guardianRelationship}
                  onChange={(e) => updateField("guardianRelationship", e.target.value)}
                  className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                />
              </FormField>
              <FormField id="pat-guardian-phone" label="Guardian phone (optional)">
                <input
                  id="pat-guardian-phone"
                  type="tel"
                  maxLength={20}
                  value={values.guardianPhone}
                  onChange={(e) => updateField("guardianPhone", e.target.value)}
                  className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                />
              </FormField>
              <label className="flex w-full cursor-pointer items-start gap-3 rounded-lg border border-line bg-canvas px-3 py-3 text-sm text-ink sm:col-span-2 xl:col-span-3">
                <input
                  type="checkbox"
                  className="mt-0.5 h-4 w-4 shrink-0 accent-primary"
                  checked={values.isLegalGuardian}
                  onChange={(e) => updateField("isLegalGuardian", e.target.checked)}
                />
                <span>Explicitly verified legal guardian (never inferred by default)</span>
              </label>
            </div>
          )}

          <label className="checkbox-card cursor-pointer rounded-xl border border-line bg-canvas px-4 py-3.5 text-sm font-semibold leading-6 text-ink">
            <input
              type="checkbox"
              className="mt-0.5 h-5 w-5 shrink-0 accent-primary"
              checked={values.includeEmergencyContact}
              onChange={(e) => updateField("includeEmergencyContact", e.target.checked)}
            />
            <span>
              Add emergency contact (optional — notification only, never grants consent)
            </span>
          </label>
          {values.includeEmergencyContact && (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
              <FormField
                id="pat-ec-name"
                label="Emergency contact name"
                required
                error={fieldErrors.emergency_name}
              >
                <input
                  id="pat-ec-name"
                  type="text"
                  maxLength={160}
                  value={values.emergencyName}
                  onChange={(e) => updateField("emergencyName", e.target.value)}
                  className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                />
              </FormField>
              <FormField id="pat-ec-rel" label="Relationship (optional)">
                <input
                  id="pat-ec-rel"
                  type="text"
                  maxLength={40}
                  value={values.emergencyRelationship}
                  onChange={(e) => updateField("emergencyRelationship", e.target.value)}
                  className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                />
              </FormField>
              <FormField id="pat-ec-phone" label="Emergency phone (optional)">
                <input
                  id="pat-ec-phone"
                  type="tel"
                  maxLength={20}
                  value={values.emergencyPhone}
                  onChange={(e) => updateField("emergencyPhone", e.target.value)}
                  className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                />
              </FormField>
            </div>
          )}

          <label className="checkbox-card cursor-pointer rounded-xl border border-line bg-canvas px-4 py-3.5 text-sm font-semibold leading-6 text-ink">
            <input
              type="checkbox"
              className="mt-0.5 h-5 w-5 shrink-0 accent-primary"
              checked={values.includeConsent}
              onChange={(e) => updateField("includeConsent", e.target.checked)}
            />
            <span>Record explicit registration consent (optional — never preselected)</span>
          </label>
          {values.includeConsent && (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pl-6">
              <FormField id="pat-consent-status" label="Consent status">
                <select
                  id="pat-consent-status"
                  value={values.consentStatus}
                  onChange={(e) =>
                    updateField("consentStatus", e.target.value as "granted" | "denied")
                  }
                  className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                >
                  <option value="granted">Granted</option>
                  <option value="denied">Denied</option>
                </select>
              </FormField>
              <FormField id="pat-consent-witness" label="Witness name (optional)">
                <input
                  id="pat-consent-witness"
                  type="text"
                  maxLength={160}
                  value={values.consentWitness}
                  onChange={(e) => updateField("consentWitness", e.target.value)}
                  className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                />
              </FormField>
            </div>
          )}
        </section>

        <div className="flex items-center gap-3 border-t border-line pt-4">
          <Button type="submit" disabled={submitting}>
            {submitting ? t.submitting : t.submit}
          </Button>
          <Button type="button" variant="secondary" onClick={handleReset} disabled={submitting}>
            Clear form
          </Button>
        </div>
      </form>
    </Card>
  );
}
