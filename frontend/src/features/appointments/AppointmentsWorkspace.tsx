import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import {
  Calendar,
  CheckCircle2,
  Clock,
  RefreshCw,
} from "lucide-react";

import { DataTable } from "@/components/shared/DataTable";
import { FormField, SearchInput } from "@/components/shared/FormControls";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type { ApiErrorEnvelope } from "@/lib/api/client";

import { listPatientsApi } from "@/features/patients/api";
import { PatientRegistrationForm } from "@/features/patients/PatientRegistrationForm";
import type { PatientRegistrationResult } from "@/features/patients/types";
import type { PatientSummary, PreferredLanguage } from "@/features/patients/types";

import {
  approveAppointmentApi,
  bookAppointmentApi,
  cancelAppointmentApi,
  checkInAppointmentApi,
  createAppointmentIdempotencyKey,
  decideAppointmentRescheduleRequestApi,
  getAppointmentHistoryApi,
  getFirstVisitVerificationStatusApi,
  getDoctorAvailabilityApi,
  listAppointmentDoctorsApi,
  listAppointmentsApi,
  listReceptionRescheduleRequestsApi,
  markAppointmentNoShowApi,
  queueAppointmentReminderApi,
  rejectAppointmentApi,
  requestFirstVisitVerificationApi,
  rescheduleAppointmentApi,
} from "./api";
import { DoctorScheduleManager } from "./DoctorScheduleManager";
import type {
  AppointmentHistoryResponse,
  AppointmentItem,
  AppointmentRescheduleRequest,
  AppointmentStatus,
  FirstVisitVerificationStatus,
  AvailabilitySlot,
  BookingSource,
  DoctorProfileItem,
  VisitType,
} from "./types";

const LABELS = {
  en: {
    heading: "Appointment Management",
    subtitle:
      "Book scheduled or walk-in OPD appointments, inspect doctor IST availability, reschedule atomically, or cancel slots cleanly.",
    bookSection: "Book appointment or walk-in",
    patientSearch: "Search patient (UHID / name / phone)",
    patientSelect: "Patient",
    doctorSelect: "Doctor & department",
    dateIst: "Appointment date (IST)",
    bookingSource: "Booking source",
    visitType: "Visit type",
    serviceCode: "Configured consultation service",
    remarks: "Remarks",
    slotsHeading: "Available IST slots",
    walkInTime: "Walk-in start time (IST HH:MM)",
    submitBook: "Book appointment",
    submittingBook: "Booking...",
    listHeading: "Scheduled & active appointments",
    searchAppts: "Search appointment number, UHID, patient or doctor",
    statusFilter: "Status",
    approveAction: "Approve",
    rejectAction: "Reject",
    rescheduleAction: "Reschedule",
    cancelAction: "Cancel",
    checkInAction: "Check in",
    noShowAction: "No-show",
    remindAction: "Remind",
    historyAction: "History",
    firstVisitAction: "First-visit verification",
    firstVisitHeading: "First-visit identity verification",
    firstVisitSearch: "Search existing Patients by UHID, name or phone",
    firstVisitCandidate: "Candidate clinical Patient",
    firstVisitStart: "Submit verification request",
    firstVisitPending: "Request recorded; separate verifier review is required.",
    firstVisitLinkBlocked: "Clinical identity linkage is awaiting hospital policy approval.",
    tabBooking: "Booking & Queue",
    tabPending: "Pending Patient Requests",
    tabSchedules: "Doctors & Schedules",
    b3Boundary:
      "Pending patient requests require reception approval before check-in. Check-in atomically allocates one Encounter and Queue Token.",
  },
  te: {
    heading: "అపాయింట్‌మెంట్ నిర్వహణ (Appointment Management)",
    subtitle:
      "షెడ్యూల్డ్ లేదా వాక్-ఇన్ OPD అపాయింట్‌మెంట్లను నమోదు చేయండి, డాక్టర్ సమయాలను చూడండి, మార్చండి లేదా రద్దు చేయండి.",
    bookSection: "అపాయింట్‌మెంట్ / వాక్-ఇన్ నమోదు",
    patientSearch: "రోగి శోధన (UHID / పేరు / ఫోన్)",
    patientSelect: "రోగి (Patient)",
    doctorSelect: "వైద్యుడు & విభాగం",
    dateIst: "అపాయింట్‌మెంట్ తేదీ (IST)",
    bookingSource: "నమోదు విధానం",
    visitType: "సందర్శన రకం",
    serviceCode: "సేవా కోడ్",
    remarks: "వ్యాఖ్యలు (Remarks)",
    slotsHeading: "అందుబాటులో ఉన్న IST సమయాలు",
    walkInTime: "వాక్-ఇన్ ప్రారంభ సమయం (HH:MM IST)",
    submitBook: "అపాయింట్‌మెంట్ బుక్ చేయండి",
    submittingBook: "బుక్ అవుతోంది...",
    listHeading: "అపాయింట్‌మెంట్ల జాబితా",
    searchAppts: "అపాయింట్‌మెంట్ నంబర్, UHID లేదా పేరు వెతకండి",
    statusFilter: "స్థితి (Status)",
    approveAction: "ఆమోదించు",
    rejectAction: "తిరస్కరించు",
    rescheduleAction: "సమయం మార్చు",
    cancelAction: "రద్దు చేయి",
    checkInAction: "చెక్-ఇన్",
    noShowAction: "రాని రోగి",
    remindAction: "రిమైండర్",
    historyAction: "చరిత్ర",
    firstVisitAction: "మొదటి సందర్శన గుర్తింపు ధృవీకరణ",
    firstVisitHeading: "మొదటి సందర్శన గుర్తింపు ధృవీకరణ",
    firstVisitSearch: "UHID, పేరు లేదా ఫోన్‌తో ఇప్పటికే ఉన్న రోగిని వెతకండి",
    firstVisitCandidate: "సంభావ్య వైద్య రోగి",
    firstVisitStart: "ధృవీకరణ అభ్యర్థన పంపండి",
    firstVisitPending: "అభ్యర్థన నమోదు అయింది; వేరే అధీకృత ధృవీకర్త సమీక్ష అవసరం.",
    firstVisitLinkBlocked: "ఆమోదిత విధానం కాన్ఫిగర్ అయ్యే వరకు Patient Portal లింక్ నిలిపివేయబడుతుంది.",
    tabBooking: "బుకింగ్ & క్యూ",
    tabPending: "పెండింగ్ అభ్యర్థనలు",
    tabSchedules: "వైద్యులు & షెడ్యూల్స్",
    b3Boundary:
      "రోగుల అభ్యర్థనలు చెక్-ఇన్‌కు ముందు రిసెప్షన్ ఆమోదం పొందాలి. చెక్-ఇన్ ద్వారా Encounter మరియు క్యూ టోకెన్ జారీ అవుతుంది.",
  },
};

function todayIstIso(): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
}

function extractErrorMessage(err: unknown): string {
  if (err && typeof err === "object" && "error" in err) {
    const apiErr = err as ApiErrorEnvelope;
    return apiErr.error?.message || "Request failed.";
  }
  return "Unable to communicate with NextCare API.";
}

function statusTone(status: AppointmentStatus): "ok" | "warn" | "error" | "neutral" {
  switch (status) {
    case "confirmed":
    case "completed":
      return "ok";
    case "requested":
    case "checked_in":
    case "waiting":
    case "in_consultation":
      return "warn";
    case "cancelled":
    case "rejected":
    case "no_show":
      return "error";
    default:
      return "neutral";
  }
}

export function AppointmentsWorkspace({
  language = "en",
  readOnly = false,
}: {
  language?: PreferredLanguage;
  readOnly?: boolean;
}) {
  const t = LABELS[language];

  const [doctors, setDoctors] = useState<DoctorProfileItem[]>([]);
  const [patients, setPatients] = useState<PatientSummary[]>([]);
  const [patientQuery, setPatientQuery] = useState("");
  const [selectedPatientId, setSelectedPatientId] = useState("");
  const [selectedDoctorId, setSelectedDoctorId] = useState("");
  const [bookingDate, setBookingDate] = useState(todayIstIso);
  const [bookingSource, setBookingSource] = useState<BookingSource>("counter");
  const [visitType, setVisitType] = useState<VisitType>("new");
  const [serviceCode, setServiceCode] = useState("CONS-OPD-GEN");
  const [remarks, setRemarks] = useState("");
  const [walkInTimeIst, setWalkInTimeIst] = useState("09:00");

  const [slots, setSlots] = useState<AvailabilitySlot[]>([]);
  const [selectedSlotStartAt, setSelectedSlotStartAt] = useState("");
  const [selectedSlotEndAt, setSelectedSlotEndAt] = useState("");
  const [loadingAvailability, setLoadingAvailability] = useState(false);

  const [appointments, setAppointments] = useState<AppointmentItem[]>([]);
  const [pendingRescheduleRequests, setPendingRescheduleRequests] = useState<AppointmentRescheduleRequest[]>([]);
  const [apptTotalCount, setApptTotalCount] = useState(0);
  const [apptSearch, setApptSearch] = useState("");
  const [apptStatusFilter, setApptStatusFilter] = useState("");
  const [apptDateFilter, setApptDateFilter] = useState("");
  const [page, setPage] = useState(1);

  const [loadingInit, setLoadingInit] = useState(true);
  const [loadingList, setLoadingList] = useState(false);
  const [submittingBook, setSubmittingBook] = useState(false);

  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Active Reschedule / Cancel inline drawers
  const [rescheduleTarget, setRescheduleTarget] = useState<AppointmentItem | null>(null);
  const [rescheduleDate, setRescheduleDate] = useState(todayIstIso);
  const [rescheduleDoctorId, setRescheduleDoctorId] = useState("");
  const [rescheduleSlots, setRescheduleSlots] = useState<AvailabilitySlot[]>([]);
  const [rescheduleSlotStart, setRescheduleSlotStart] = useState("");
  const [rescheduleSlotEnd, setRescheduleSlotEnd] = useState("");
  const [rescheduleReason, setRescheduleReason] = useState("");
  const [submittingReschedule, setSubmittingReschedule] = useState(false);

  const [cancelTarget, setCancelTarget] = useState<AppointmentItem | null>(null);
  const [cancelReason, setCancelReason] = useState("");
  const [submittingCancel, setSubmittingCancel] = useState(false);

  const [subTab, setSubTab] = useState<"booking" | "pending" | "schedules">("booking");
  const [rejectTarget, setRejectTarget] = useState<AppointmentItem | null>(null);
  const [rejectReason, setRejectReason] = useState("");
  const [submittingReject, setSubmittingReject] = useState(false);
  const [historyData, setHistoryData] = useState<AppointmentHistoryResponse | null>(null);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [firstVisitTarget, setFirstVisitTarget] = useState<AppointmentItem | null>(null);
  const [firstVisitPatientQuery, setFirstVisitPatientQuery] = useState("");
  const [firstVisitCandidates, setFirstVisitCandidates] = useState<PatientSummary[]>([]);
  const [firstVisitCandidateId, setFirstVisitCandidateId] = useState("");
  const [firstVisitStatus, setFirstVisitStatus] = useState<FirstVisitVerificationStatus | null>(null);
  const [firstVisitBusy, setFirstVisitBusy] = useState(false);
  const [showFirstVisitRegistration, setShowFirstVisitRegistration] = useState(false);
  const [newFirstVisitPatient, setNewFirstVisitPatient] = useState<Pick<PatientRegistrationResult, "id" | "full_name" | "uhid" | "identity_status"> | null>(null);
  const [firstVisitSearchCompleted, setFirstVisitSearchCompleted] = useState(false);

  const bookIdempRef = useRef<{ fp: string; key: string } | null>(null);
  const checkInIdempRef = useRef<{ fp: string; key: string } | null>(null);
  const rescheduleIdempRef = useRef<{ fp: string; key: string } | null>(null);
  const cancelIdempRef = useRef<{ fp: string; key: string } | null>(null);
  const approveIdempRef = useRef<{ fp: string; key: string } | null>(null);
  const rejectIdempRef = useRef<{ fp: string; key: string } | null>(null);

  const selectedDoctor = useMemo(
    () => doctors.find((d) => d.id === selectedDoctorId) || null,
    [doctors, selectedDoctorId],
  );

  const loadDoctorsAndInitialPatients = useCallback(async () => {
    setLoadingInit(true);
    setError(null);
    try {
      const [docRes, patRes] = await Promise.all([
        listAppointmentDoctorsApi({ available_only: true, page_size: 50 }),
        listPatientsApi({ page_size: 20 }),
      ]);
      setDoctors(docRes.items);
      if (docRes.items.length > 0) {
        const firstDoc = docRes.items[0];
        setSelectedDoctorId((prev) => {
          if (prev) return prev;
          if (firstDoc.default_service_code) {
            setServiceCode(firstDoc.default_service_code);
          }
          return firstDoc.id;
        });
      }
      setPatients(patRes.data);
      if (patRes.data.length > 0) {
        const firstPatId = patRes.data[0].id;
        setSelectedPatientId((prev) => prev || firstPatId);
      }
    } catch (err) {
      setError(extractErrorMessage(err));
    } finally {
      setLoadingInit(false);
    }
  }, []);

  const loadAvailability = useCallback(async (docId: string, dateIst: string) => {
    if (!docId || !dateIst) {
      setSlots([]);
      return;
    }
    setLoadingAvailability(true);
    try {
      const res = await getDoctorAvailabilityApi({ doctor_id: docId, date: dateIst });
      setSlots(res.data.slots);
      const firstAvail = res.data.slots.find((s) => s.status === "available");
      setSelectedSlotStartAt(firstAvail ? firstAvail.start_at : "");
      setSelectedSlotEndAt(firstAvail ? firstAvail.end_at : "");
    } catch (err) {
      setError(extractErrorMessage(err));
      setSlots([]);
    } finally {
      setLoadingAvailability(false);
    }
  }, []);

  const loadAppointments = useCallback(async () => {
    setLoadingList(true);
    try {
      const res = await listAppointmentsApi({
        search: apptSearch || undefined,
        status: apptStatusFilter || undefined,
        date: apptDateFilter || undefined,
        page,
        page_size: 20,
      });
      setAppointments(res.items);
      setApptTotalCount(res.totalCount);
    } catch (err) {
      setError(extractErrorMessage(err));
    } finally {
      setLoadingList(false);
    }
  }, [apptDateFilter, apptSearch, apptStatusFilter, page]);

  useEffect(() => {
    void loadDoctorsAndInitialPatients();
  }, [loadDoctorsAndInitialPatients]);

  useEffect(() => {
    if (selectedDoctorId && bookingDate) {
      void loadAvailability(selectedDoctorId, bookingDate);
    }
  }, [bookingDate, loadAvailability, selectedDoctorId]);

  useEffect(() => {
    void loadAppointments();
  }, [loadAppointments]);

  useEffect(() => {
    if (!rescheduleTarget || !rescheduleDoctorId || !rescheduleDate) return;
    let active = true;
    void getDoctorAvailabilityApi({
      doctor_id: rescheduleDoctorId,
      date: rescheduleDate,
    })
      .then((res) => {
        if (!active) return;
        setRescheduleSlots(res.data.slots);
        const firstOpen = res.data.slots.find((s) => s.status === "available");
        setRescheduleSlotStart(firstOpen ? firstOpen.start_at : "");
        setRescheduleSlotEnd(firstOpen ? firstOpen.end_at : "");
      })
      .catch((err) => {
        if (active) setError(extractErrorMessage(err));
      });
    return () => {
      active = false;
    };
  }, [rescheduleDate, rescheduleDoctorId, rescheduleTarget]);

  const handleSearchPatients = async () => {
    try {
      const res = await listPatientsApi({ search: patientQuery.trim(), page_size: 20 });
      setPatients(res.data);
      if (res.data.length > 0) {
        setSelectedPatientId(res.data[0].id);
      }
    } catch (err) {
      setError(extractErrorMessage(err));
    }
  };

  const openFirstVisitVerification = async (appointment: AppointmentItem) => {
    setFirstVisitTarget(appointment);
    setFirstVisitStatus(null);
    setFirstVisitCandidateId("");
    setFirstVisitCandidates([]);
    setNewFirstVisitPatient(null);
    setFirstVisitSearchCompleted(false);
    setShowFirstVisitRegistration(false);
    setFirstVisitPatientQuery("");
    try {
      const status = await getFirstVisitVerificationStatusApi(appointment.id);
      setFirstVisitStatus(status);
      setFirstVisitCandidateId(status.candidate_patient_id);
    } catch (err) {
      const code = (err as ApiErrorEnvelope)?.error?.code;
      if (code !== "FIRST_VISIT_VERIFICATION_NOT_FOUND") {
        setError(extractErrorMessage(err));
      }
    }
  };

  const searchFirstVisitCandidates = async () => {
    setFirstVisitBusy(true);
    setError(null);
    try {
      const result = await listPatientsApi({
        search: firstVisitPatientQuery.trim() || undefined,
        page_size: 20,
      });
      setFirstVisitCandidates(result.data);
      setFirstVisitCandidateId("");
      setFirstVisitSearchCompleted(true);
    } catch (err) {
      setError(extractErrorMessage(err));
    } finally {
      setFirstVisitBusy(false);
    }
  };

  const submitFirstVisitVerification = async () => {
    if (!firstVisitTarget || !firstVisitCandidateId) return;
    setFirstVisitBusy(true);
    setError(null);
    setNotice(null);
    try {
      const response = await requestFirstVisitVerificationApi(
        firstVisitTarget.id,
        firstVisitCandidateId,
        createAppointmentIdempotencyKey("first-visit-verification"),
      );
      setFirstVisitStatus(response.data);
      setNotice(t.firstVisitPending);
    } catch (err) {
      setError(extractErrorMessage(err));
    } finally {
      setFirstVisitBusy(false);
    }
  };

  const handleDoctorChange = (nextDocId: string) => {
    setSelectedDoctorId(nextDocId);
    const doc = doctors.find((d) => d.id === nextDocId);
    if (doc?.default_service_code) {
      setServiceCode(doc.default_service_code);
    }
  };

  const handleBookSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setNotice(null);

    if (!selectedPatientId || !selectedDoctor) {
      setError("Patient and doctor are required to book an appointment.");
      return;
    }

    let startAt = selectedSlotStartAt;
    let endAt: string | undefined = selectedSlotEndAt || undefined;

    if (bookingSource === "walk_in" && !selectedSlotStartAt) {
      if (!/^\d{2}:\d{2}$/.test(walkInTimeIst)) {
        setError("Walk-in time must be HH:MM (24-hour IST).");
        return;
      }
      startAt = `${bookingDate}T${walkInTimeIst}:00+05:30`;
      endAt = undefined;
    }

    if (!startAt) {
      setError("Select an available IST slot (or enter walk-in start time).");
      return;
    }

    const payload = {
      patient_id: selectedPatientId,
      doctor_id: selectedDoctor.id,
      department_id: selectedDoctor.department_id,
      start_at: startAt,
      end_at: endAt,
      visit_type: visitType,
      booking_source: bookingSource,
      remarks: remarks.trim(),
      service_code: serviceCode.trim(),
    };
    const fp = JSON.stringify(payload);
    if (!bookIdempRef.current || bookIdempRef.current.fp !== fp) {
      bookIdempRef.current = {
        fp,
        key: createAppointmentIdempotencyKey("book"),
      };
    }

    setSubmittingBook(true);
    try {
      const res = await bookAppointmentApi(payload, bookIdempRef.current.key);
      bookIdempRef.current = null;
      setRemarks("");
      setNotice(
        `Appointment ${res.data.appointment_number} confirmed for ${res.data.patient_name}.`,
      );
      await Promise.all([
        loadAvailability(selectedDoctor.id, bookingDate),
        loadAppointments(),
      ]);
    } catch (err) {
      setError(extractErrorMessage(err));
    } finally {
      setSubmittingBook(false);
    }
  };

  const handleCheckIn = async (appt: AppointmentItem) => {
    setError(null);
    setNotice(null);
    const fp = appt.id;
    if (!checkInIdempRef.current || checkInIdempRef.current.fp !== fp) {
      checkInIdempRef.current = {
        fp,
        key: createAppointmentIdempotencyKey("checkin"),
      };
    }
    try {
      const res = await checkInAppointmentApi(appt.id, {}, checkInIdempRef.current.key);
      checkInIdempRef.current = null;
      setNotice(
        `Checked in ${appt.appointment_number}: Token ${res.data.display_token} (Encounter ${res.data.encounter_id.slice(0, 8)}…).`,
      );
      await Promise.all([
        selectedDoctorId ? loadAvailability(selectedDoctorId, bookingDate) : Promise.resolve(),
        loadAppointments(),
      ]);
    } catch (err) {
      setError(extractErrorMessage(err));
    }
  };

  const openReschedule = (appt: AppointmentItem) => {
    setCancelTarget(null);
    setRescheduleTarget(appt);
    setRescheduleDoctorId(appt.doctor_id);
    setRescheduleDate(appt.appointment_date || todayIstIso());
    setRescheduleReason("");
    setError(null);
    setNotice(null);
  };

  const handleConfirmReschedule = async (e: FormEvent) => {
    e.preventDefault();
    if (!rescheduleTarget || !rescheduleSlotStart) {
      setError("Select a valid new IST slot to reschedule.");
      return;
    }
    const targetDoc = doctors.find((d) => d.id === rescheduleDoctorId);
    const payload = {
      new_doctor_id: rescheduleDoctorId,
      new_department_id: targetDoc?.department_id || rescheduleTarget.department_id,
      new_start_at: rescheduleSlotStart,
      new_end_at: rescheduleSlotEnd || undefined,
      reason: rescheduleReason.trim(),
    };
    const fp = `${rescheduleTarget.id}:${JSON.stringify(payload)}`;
    if (!rescheduleIdempRef.current || rescheduleIdempRef.current.fp !== fp) {
      rescheduleIdempRef.current = {
        fp,
        key: createAppointmentIdempotencyKey("resched"),
      };
    }

    setSubmittingReschedule(true);
    setError(null);
    try {
      const res = await rescheduleAppointmentApi(
        rescheduleTarget.id,
        payload,
        rescheduleIdempRef.current.key,
      );
      rescheduleIdempRef.current = null;
      setRescheduleTarget(null);
      setNotice(`Appointment ${res.data.appointment_number} rescheduled.`);
      await Promise.all([
        selectedDoctorId ? loadAvailability(selectedDoctorId, bookingDate) : Promise.resolve(),
        loadAppointments(),
      ]);
    } catch (err) {
      setError(extractErrorMessage(err));
    } finally {
      setSubmittingReschedule(false);
    }
  };

  const openCancel = (appt: AppointmentItem) => {
    setRescheduleTarget(null);
    setCancelTarget(appt);
    setCancelReason("");
    setError(null);
    setNotice(null);
  };

  const handleConfirmCancel = async (e: FormEvent) => {
    e.preventDefault();
    if (!cancelTarget) return;
    const trimmed = cancelReason.trim();
    if (!trimmed) {
      setError("Cancellation reason is required.");
      return;
    }
    const fp = `${cancelTarget.id}:${trimmed}`;
    if (!cancelIdempRef.current || cancelIdempRef.current.fp !== fp) {
      cancelIdempRef.current = {
        fp,
        key: createAppointmentIdempotencyKey("cancel"),
      };
    }
    setSubmittingCancel(true);
    setError(null);
    try {
      const res = await cancelAppointmentApi(
        cancelTarget.id,
        { reason: trimmed },
        cancelIdempRef.current.key,
      );
      cancelIdempRef.current = null;
      setCancelTarget(null);
      setCancelReason("");
      setNotice(
        `Appointment ${res.data.appointment_number} cancelled and slot released.`,
      );
      await Promise.all([
        selectedDoctorId ? loadAvailability(selectedDoctorId, bookingDate) : Promise.resolve(),
        loadAppointments(),
      ]);
    } catch (err) {
      setError(extractErrorMessage(err));
    } finally {
      setSubmittingCancel(false);
    }
  };

  const handleApprove = async (appt: AppointmentItem) => {
    setError(null);
    setNotice(null);
    if (!approveIdempRef.current || approveIdempRef.current.fp !== appt.id) {
      approveIdempRef.current = { fp: appt.id, key: createAppointmentIdempotencyKey("approve") };
    }
    try {
      const res = await approveAppointmentApi(appt.id, {}, approveIdempRef.current.key);
      approveIdempRef.current = null;
      setNotice(`Appointment ${res.data.appointment_number} approved and confirmed.`);
      await Promise.all([
        selectedDoctorId ? loadAvailability(selectedDoctorId, bookingDate) : Promise.resolve(),
        loadAppointments(),
      ]);
    } catch (err) {
      setError(extractErrorMessage(err));
    }
  };

  const openReject = (appt: AppointmentItem) => {
    setRescheduleTarget(null);
    setCancelTarget(null);
    setRejectTarget(appt);
    setRejectReason("");
    setError(null);
    setNotice(null);
  };

  const handleConfirmReject = async (e: FormEvent) => {
    e.preventDefault();
    if (!rejectTarget) return;
    const trimmed = rejectReason.trim();
    if (!trimmed) {
      setError("Rejection reason is required.");
      return;
    }
    const fp = `${rejectTarget.id}:${trimmed}`;
    if (!rejectIdempRef.current || rejectIdempRef.current.fp !== fp) {
      rejectIdempRef.current = { fp, key: createAppointmentIdempotencyKey("reject") };
    }
    setSubmittingReject(true);
    setError(null);
    try {
      const res = await rejectAppointmentApi(
        rejectTarget.id,
        { reason: trimmed },
        rejectIdempRef.current.key,
      );
      rejectIdempRef.current = null;
      setRejectTarget(null);
      setRejectReason("");
      setNotice(`Appointment request ${res.data.appointment_number} rejected.`);
      await loadAppointments();
    } catch (err) {
      setError(extractErrorMessage(err));
    } finally {
      setSubmittingReject(false);
    }
  };

  const handleNoShow = async (appt: AppointmentItem) => {
    setError(null);
    setNotice(null);
    try {
      const res = await markAppointmentNoShowApi(
        appt.id,
        {},
        createAppointmentIdempotencyKey("noshow"),
      );
      setNotice(`Appointment ${res.data.appointment_number} marked as no-show and slot released.`);
      await Promise.all([
        selectedDoctorId ? loadAvailability(selectedDoctorId, bookingDate) : Promise.resolve(),
        loadAppointments(),
      ]);
    } catch (err) {
      setError(extractErrorMessage(err));
    }
  };

  const handleRemind = async (appt: AppointmentItem) => {
    setError(null);
    setNotice(null);
    try {
      const res = await queueAppointmentReminderApi(
        appt.id,
        { channel: "in_app" },
        createAppointmentIdempotencyKey("remind"),
      );
      setNotice(`Reminder queued via ${res.data.outbox_event_type} for ${res.data.appointment_number}.`);
    } catch (err) {
      setError(extractErrorMessage(err));
    }
  };

  const handleRescheduleRequestDecision = async (
    request: AppointmentRescheduleRequest,
    decision: "approve" | "reject",
  ) => {
    setError(null);
    setNotice(null);
    try {
      await decideAppointmentRescheduleRequestApi(
        request.id,
        { decision },
        createAppointmentIdempotencyKey(`reschedule-${decision}`),
      );
      setNotice(`Reschedule request ${request.request_number} ${decision === "approve" ? "approved" : "rejected"}.`);
      const [appointmentsResult, requestsResult] = await Promise.all([
        loadAppointments(),
        listReceptionRescheduleRequestsApi(),
      ]);
      void appointmentsResult;
      setPendingRescheduleRequests(requestsResult.items);
    } catch (err) {
      setError(extractErrorMessage(err));
    }
  };

  const handleOpenHistory = async (appt: AppointmentItem) => {
    setError(null);
    setLoadingHistory(true);
    try {
      const res = await getAppointmentHistoryApi(appt.id);
      setHistoryData(res.data);
    } catch (err) {
      setError(extractErrorMessage(err));
    } finally {
      setLoadingHistory(false);
    }
  };

  if (loadingInit) {
    return <LoadingState message="Loading doctor profiles and appointment directory..." />;
  }

  return (
    <div className="space-y-6">
      <Card className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Calendar className="h-5 w-5 text-primary" aria-hidden="true" />
            <h2 className="text-lg font-bold text-ink">{t.heading}</h2>
          </div>
          <StatusBadge label="Asia/Kolkata (IST)" tone="neutral" />
        </div>
        <p className="text-sm text-muted">{t.subtitle}</p>
        <p className="text-xs text-muted">{t.b3Boundary}</p>
        <div className="flex flex-wrap gap-2 pt-2">
          <Button
            type="button"
            variant={subTab === "booking" ? "default" : "secondary"}
            onClick={() => {
              setSubTab("booking");
              setApptStatusFilter("");
              setPage(1);
            }}
          >
            {t.tabBooking}
          </Button>
          {!readOnly && (
            <>
              <Button
                type="button"
                variant={subTab === "pending" ? "default" : "secondary"}
                onClick={() => {
                  setSubTab("pending");
                  setApptStatusFilter("requested");
                  setPage(1);
                  void listReceptionRescheduleRequestsApi()
                    .then((result) => setPendingRescheduleRequests(result.items))
                    .catch((reason) => setError(extractErrorMessage(reason)));
                }}
              >
                {t.tabPending}
              </Button>
              <Button
                type="button"
                variant={subTab === "schedules" ? "default" : "secondary"}
                onClick={() => setSubTab("schedules")}
              >
                {t.tabSchedules}
              </Button>
            </>
          )}
        </div>
      </Card>

      {error && <ErrorState message={error} />}

      {notice && (
        <Card
          role="status"
          className="flex items-center gap-2 border-emerald-300 bg-emerald-50 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200"
        >
          <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span className="text-sm font-medium">{notice}</span>
        </Card>
      )}

      {!readOnly && subTab === "schedules" && (
        <DoctorScheduleManager
          language={language}
          onChanged={() => {
            void loadDoctorsAndInitialPatients();
            if (selectedDoctorId && bookingDate) {
              void loadAvailability(selectedDoctorId, bookingDate);
            }
          }}
        />
      )}

      {!readOnly && subTab === "booking" && (
        <Card className="space-y-4">
          <h3 className="text-base font-semibold text-ink">{t.bookSection}</h3>
          <form onSubmit={(e) => void handleBookSubmit(e)} className="space-y-4">
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <FormField id="apt-patient-search" label={t.patientSearch}>
                <div className="flex gap-2">
                  <SearchInput
                    id="apt-patient-search"
                    name="patient_search"
                    value={patientQuery}
                    onChange={setPatientQuery}
                    placeholder="UHID or patient name"
                    ariaLabel={t.patientSearch}
                  />
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() => void handleSearchPatients()}
                  >
                    Find
                  </Button>
                </div>
              </FormField>

              <FormField id="apt-patient-id" label={t.patientSelect} required>
                <select
                  id="apt-patient-id"
                  name="patient_id"
                  value={selectedPatientId}
                  onChange={(e) => setSelectedPatientId(e.target.value)}
                  className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                >
                  {patients.length === 0 ? (
                    <option value="">No active patients found</option>
                  ) : (
                    patients.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.uhid} — {p.full_name}
                      </option>
                    ))
                  )}
                </select>
              </FormField>

              <FormField id="apt-doctor-id" label={t.doctorSelect} required>
                <select
                  id="apt-doctor-id"
                  name="doctor_id"
                  value={selectedDoctorId}
                  onChange={(e) => handleDoctorChange(e.target.value)}
                  className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                >
                  {doctors.length === 0 ? (
                    <option value="">No bookable doctors available</option>
                  ) : (
                    doctors.map((d) => (
                      <option key={d.id} value={d.id}>
                        {d.display_name} ({d.department_name})
                      </option>
                    ))
                  )}
                </select>
              </FormField>

              <FormField id="apt-date-ist" label={t.dateIst} required>
                <input
                  id="apt-date-ist"
                  name="booking_date"
                  type="date"
                  value={bookingDate}
                  onChange={(e) => setBookingDate(e.target.value)}
                  className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                />
              </FormField>

              <FormField id="apt-booking-source" label={t.bookingSource}>
                <select
                  id="apt-booking-source"
                  name="booking_source"
                  value={bookingSource}
                  onChange={(e) => setBookingSource(e.target.value as BookingSource)}
                  className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                >
                  <option value="counter">Counter</option>
                  <option value="phone">Phone</option>
                  <option value="walk_in">Walk-in</option>
                </select>
              </FormField>

              <FormField id="apt-visit-type" label={t.visitType}>
                <select
                  id="apt-visit-type"
                  name="visit_type"
                  value={visitType}
                  onChange={(e) => setVisitType(e.target.value as VisitType)}
                  className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                >
                  <option value="new">New Consultation</option>
                  <option value="follow_up">Follow-up</option>
                  <option value="urgent">Urgent</option>
                </select>
              </FormField>

              <FormField id="apt-service-code" label={t.serviceCode} required>
                <input
                  id="apt-service-code"
                  name="service_code"
                  type="text"
                  value={serviceCode}
                  onChange={(e) => setServiceCode(e.target.value)}
                  className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                />
              </FormField>

              <FormField id="apt-remarks" label={t.remarks}>
                <input
                  id="apt-remarks"
                  name="remarks"
                  type="text"
                  maxLength={300}
                  value={remarks}
                  onChange={(e) => setRemarks(e.target.value)}
                  placeholder="Optional visit remarks"
                  className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                />
              </FormField>
            </div>

            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-sm font-semibold text-ink flex items-center gap-1.5">
                  <Clock className="h-4 w-4 text-primary" aria-hidden="true" />
                  {t.slotsHeading}
                </span>
                {loadingAvailability && <span className="text-xs text-muted">Checking...</span>}
              </div>

              {slots.length === 0 ? (
                <p className="text-sm text-muted">
                  No active schedule slots configured on {bookingDate}.
                </p>
              ) : (
                <div className="flex flex-wrap gap-2" role="group" aria-label={t.slotsHeading}>
                  {slots.map((slot) => {
                    const isSelected = selectedSlotStartAt === slot.start_at;
                    const disabled = slot.status !== "available";
                    return (
                      <button
                        key={slot.start_at}
                        type="button"
                        disabled={disabled}
                        aria-pressed={isSelected}
                        onClick={() => {
                          setSelectedSlotStartAt(slot.start_at);
                          setSelectedSlotEndAt(slot.end_at);
                        }}
                        className={`rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors ${
                          disabled
                            ? "cursor-not-allowed border-line bg-canvas/50 text-muted line-through opacity-60"
                            : isSelected
                              ? "border-primary bg-primary text-white"
                              : "border-line bg-canvas text-ink hover:border-primary"
                        }`}
                      >
                        {slot.start_ist}–{slot.end_ist}
                      </button>
                    );
                  })}
                </div>
              )}

              {bookingSource === "walk_in" && (
                <div className="pt-2 max-w-xs">
                  <FormField id="apt-walkin-time" label={t.walkInTime}>
                    <input
                      id="apt-walkin-time"
                      name="walkin_time_ist"
                      type="text"
                      value={walkInTimeIst}
                      onChange={(e) => {
                        setWalkInTimeIst(e.target.value);
                        setSelectedSlotStartAt("");
                        setSelectedSlotEndAt("");
                      }}
                      placeholder="09:30"
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                    />
                  </FormField>
                </div>
              )}
            </div>

            <div className="flex justify-end">
              <Button type="submit" disabled={submittingBook || doctors.length === 0}>
                {submittingBook ? t.submittingBook : t.submitBook}
              </Button>
            </div>
          </form>
        </Card>
      )}

      {rescheduleTarget && (
        <Card className="space-y-4 border-primary/50">
          <div className="flex items-center justify-between">
            <h3 className="text-base font-semibold text-ink">
              Reschedule {rescheduleTarget.appointment_number} ({rescheduleTarget.patient_name})
            </h3>
            <Button
              type="button"
              variant="secondary"
              onClick={() => setRescheduleTarget(null)}
            >
              Close
            </Button>
          </div>
          <form onSubmit={(e) => void handleConfirmReschedule(e)} className="space-y-4">
            <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
              <FormField id="resched-doctor-id" label="Target doctor">
                <select
                  id="resched-doctor-id"
                  value={rescheduleDoctorId}
                  onChange={(e) => setRescheduleDoctorId(e.target.value)}
                  className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                >
                  {doctors.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.display_name} ({d.department_name})
                    </option>
                  ))}
                </select>
              </FormField>

              <FormField id="resched-date" label="New date (IST)">
                <input
                  id="resched-date"
                  type="date"
                  value={rescheduleDate}
                  onChange={(e) => setRescheduleDate(e.target.value)}
                  className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                />
              </FormField>

              <FormField id="resched-slot" label="Available new slot">
                <select
                  id="resched-slot"
                  value={rescheduleSlotStart}
                  onChange={(e) => {
                    const matched = rescheduleSlots.find(
                      (s) => s.start_at === e.target.value,
                    );
                    setRescheduleSlotStart(e.target.value);
                    setRescheduleSlotEnd(matched ? matched.end_at : "");
                  }}
                  className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                >
                  {rescheduleSlots
                    .filter((s) => s.status === "available")
                    .map((s) => (
                      <option key={s.start_at} value={s.start_at}>
                        {s.start_ist}–{s.end_ist}
                      </option>
                    ))}
                </select>
              </FormField>
            </div>
            <FormField id="resched-reason" label="Reschedule reason">
              <input
                id="resched-reason"
                type="text"
                value={rescheduleReason}
                onChange={(e) => setRescheduleReason(e.target.value)}
                placeholder="Optional reason"
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              />
            </FormField>
            <div className="flex justify-end gap-2">
              <Button
                type="submit"
                disabled={submittingReschedule || !rescheduleSlotStart}
              >
                {submittingReschedule ? "Saving..." : "Confirm reschedule"}
              </Button>
            </div>
          </form>
        </Card>
      )}

      {cancelTarget && (
        <Card className="space-y-4 border-red-300">
          <div className="flex items-center justify-between">
            <h3 className="text-base font-semibold text-ink">
              Cancel {cancelTarget.appointment_number} ({cancelTarget.patient_name})
            </h3>
            <Button
              type="button"
              variant="secondary"
              onClick={() => setCancelTarget(null)}
            >
              Close
            </Button>
          </div>
          <form onSubmit={(e) => void handleConfirmCancel(e)} className="space-y-3">
            <FormField id="cancel-reason-input" label="Cancellation reason" required>
              <input
                id="cancel-reason-input"
                type="text"
                value={cancelReason}
                onChange={(e) => setCancelReason(e.target.value)}
                placeholder="Reason for cancellation"
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              />
            </FormField>
            <div className="flex justify-end gap-2">
              <Button type="submit" disabled={submittingCancel}>
                {submittingCancel ? "Cancelling..." : "Confirm cancel"}
              </Button>
            </div>
          </form>
        </Card>
      )}

      {rejectTarget && (
        <Card className="space-y-4 border-amber-300">
          <div className="flex items-center justify-between">
            <h3 className="text-base font-semibold text-ink">
              Reject {rejectTarget.appointment_number} ({rejectTarget.patient_name})
            </h3>
            <Button
              type="button"
              variant="secondary"
              onClick={() => setRejectTarget(null)}
            >
              Close
            </Button>
          </div>
          <form onSubmit={(e) => void handleConfirmReject(e)} className="space-y-3">
            <FormField id="reject-reason-input" label="Rejection reason" required>
              <input
                id="reject-reason-input"
                type="text"
                value={rejectReason}
                onChange={(e) => setRejectReason(e.target.value)}
                placeholder="Reason for rejecting request"
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              />
            </FormField>
            <div className="flex justify-end gap-2">
              <Button type="submit" disabled={submittingReject}>
                {submittingReject ? "Rejecting..." : "Confirm reject"}
              </Button>
            </div>
          </form>
        </Card>
      )}

      {historyData && (
        <Card className="space-y-3 border-primary/40">
          <div className="flex items-center justify-between">
            <h3 className="text-base font-semibold text-ink">
              History — {historyData.appointment.appointment_number} (
              {historyData.appointment.patient_name})
            </h3>
            <Button
              type="button"
              variant="secondary"
              onClick={() => setHistoryData(null)}
            >
              Close
            </Button>
          </div>
          <div className="text-xs text-muted">
            Current status: <strong>{historyData.appointment.status}</strong> • Source:{" "}
            {historyData.appointment.booking_source}
            {historyData.appointment.reject_reason
              ? ` • Reject reason: ${historyData.appointment.reject_reason}`
              : ""}
            {historyData.appointment.cancel_reason
              ? ` • Cancel reason: ${historyData.appointment.cancel_reason}`
              : ""}
          </div>
          {historyData.events.length === 0 ? (
            <p className="text-sm text-muted">No recorded lifecycle events yet.</p>
          ) : (
            <ul className="space-y-2 text-xs">
              {historyData.events.map((ev) => (
                <li
                  key={ev.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line bg-canvas px-3 py-2"
                >
                  <div>
                    <span className="font-mono font-semibold text-ink">{ev.action}</span>
                    {ev.actor_role_code ? ` (${ev.actor_role_code})` : ""}
                    {ev.reason ? ` — ${ev.reason}` : ""}
                  </div>
                  <span className="text-muted">
                    {new Date(ev.occurred_at).toLocaleString("en-IN", {
                      timeZone: "Asia/Kolkata",
                    })}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}

      {subTab !== "schedules" && (
      <>
      <Card className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-base font-semibold text-ink">
            {t.listHeading} ({apptTotalCount})
          </h3>
          <Button
            type="button"
            variant="secondary"
            onClick={() => void loadAppointments()}
          >
            <RefreshCw className="mr-1.5 h-4 w-4" aria-hidden="true" />
            Refresh
          </Button>
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
          <FormField id="apt-list-search" label="Search">
            <SearchInput
              id="apt-list-search"
              value={apptSearch}
              onChange={(v) => {
                setApptSearch(v);
                setPage(1);
              }}
              placeholder={t.searchAppts}
              ariaLabel={t.searchAppts}
            />
          </FormField>

          <FormField id="apt-list-date" label="Date">
            <input
              id="apt-list-date"
              type="date"
              value={apptDateFilter}
              onChange={(e) => {
                setApptDateFilter(e.target.value);
                setPage(1);
              }}
              className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
            />
          </FormField>

          <FormField id="apt-list-status" label={t.statusFilter}>
            <select
              id="apt-list-status"
              value={apptStatusFilter}
              onChange={(e) => {
                setApptStatusFilter(e.target.value);
                setPage(1);
              }}
              className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
            >
              <option value="">All statuses</option>
              <option value="requested">Requested</option>
              <option value="confirmed">Confirmed</option>
              <option value="rejected">Rejected</option>
              <option value="cancelled">Cancelled</option>
              <option value="completed">Completed</option>
              <option value="no_show">No show</option>
            </select>
          </FormField>
        </div>

        {loadingList ? (
          <LoadingState message="Loading appointments..." />
        ) : appointments.length === 0 ? (
          <EmptyState
            title="No appointments matching filter"
            description="Adjust date/status search filters or book a new appointment above."
          />
        ) : (
          <DataTable
            rows={appointments}
            rowKey={(r) => r.id}
            columns={[
              {
                key: "number",
                header: "Appointment #",
                render: (r) => <span className="font-mono text-xs">{r.appointment_number}</span>,
              },
              {
                key: "patient",
                header: "Patient",
                render: (r) => (
                  <div>
                    <div className="font-medium text-ink">
                      {r.patient_id === null && r.portal_user_id
                        ? "Pre-registration account"
                        : r.patient_name ?? "—"}
                    </div>
                    <div className="text-xs text-muted">
                      {r.patient_id === null && r.portal_user_id
                        ? "No UHID assigned"
                        : r.uhid ?? "—"}
                    </div>
                  </div>
                ),
              },
              {
                key: "doctor",
                header: "Doctor",
                render: (r) => (
                  <div>
                    <div className="text-ink">{r.doctor_name}</div>
                    <div className="text-xs text-muted">{r.department_name}</div>
                  </div>
                ),
              },
              {
                key: "slot",
                header: "Slot (IST)",
                render: (r) => (
                  <span className="tabular-nums text-xs">
                    {r.appointment_date} •{" "}
                    {new Date(r.start_at).toLocaleTimeString("en-IN", {
                      timeZone: "Asia/Kolkata",
                      hour: "2-digit",
                      minute: "2-digit",
                      hour12: false,
                    })}
                  </span>
                ),
              },
              {
                key: "source",
                header: "Type / Source",
                render: (r) => (
                  <span className="text-xs capitalize">
                    {r.visit_type} • {r.booking_source.replace("_", "-")}
                  </span>
                ),
              },
              {
                key: "status",
                header: "Status",
                render: (r) => <StatusBadge label={r.status} tone={statusTone(r.status)} />,
              },
              {
                key: "actions",
                header: "Actions",
                render: (r) => (
                  <select
                    aria-label={`Actions for ${r.appointment_number}`}
                    defaultValue=""
                    disabled={loadingHistory}
                    className="min-w-[148px] rounded-lg border border-line bg-canvas px-3 py-2 text-sm font-medium text-ink"
                    onChange={(event) => {
                      const action = event.target.value;
                      event.currentTarget.value = "";
                      if (action === "approve") void handleApprove(r);
                      if (action === "reject") openReject(r);
                      if (action === "check-in") void handleCheckIn(r);
                      if (action === "no-show") void handleNoShow(r);
                      if (action === "remind") void handleRemind(r);
                      if (action === "reschedule") openReschedule(r);
                      if (action === "cancel") openCancel(r);
                      if (action === "history") void handleOpenHistory(r);
                      if (action === "first-visit") void openFirstVisitVerification(r);
                    }}
                  >
                    <option value="" disabled>Choose action</option>
                    {!readOnly && r.status === "requested" && <option value="approve">{t.approveAction}</option>}
                    {!readOnly && r.status === "requested" && <option value="reject">{t.rejectAction}</option>}
                    {!readOnly && r.status === "confirmed" && r.patient_id === null && r.portal_user_id && (
                      <option value="first-visit">{t.firstVisitAction}</option>
                    )}
                    {!readOnly && r.status === "confirmed" && <option value="check-in">{t.checkInAction}</option>}
                    {!readOnly && r.status === "confirmed" && <option value="no-show">{t.noShowAction}</option>}
                    {!readOnly && r.status === "confirmed" && <option value="remind">{t.remindAction}</option>}
                    {!readOnly && (r.status === "confirmed" || r.status === "requested") && <option value="reschedule">{t.rescheduleAction}</option>}
                    {!readOnly && (r.status === "confirmed" || r.status === "requested") && <option value="cancel">{t.cancelAction}</option>}
                    <option value="history">{t.historyAction}</option>
                  </select>
                ),
              },
            ]}
          />
        )}

        {firstVisitTarget && (
          <Card className="mt-4 space-y-4 border-primary/40">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h3 className="font-semibold text-ink">{t.firstVisitHeading}</h3>
                <p className="mt-1 text-sm text-muted">
                  {firstVisitTarget.appointment_number} · {firstVisitTarget.patient_name ?? "Pre-registration account"}
                </p>
              </div>
              <Button type="button" variant="secondary" onClick={() => setFirstVisitTarget(null)}>
                Close
              </Button>
            </div>
            {!firstVisitStatus && (
              <>
                <div className="flex flex-col gap-2 sm:flex-row">
                  <SearchInput
                    value={firstVisitPatientQuery}
                    onChange={(value) => {
                      setFirstVisitPatientQuery(value);
                      setFirstVisitSearchCompleted(false);
                    }}
                    placeholder={t.firstVisitSearch}
                    ariaLabel={t.firstVisitSearch}
                  />
                  <Button type="button" variant="secondary" disabled={firstVisitBusy} onClick={() => void searchFirstVisitCandidates()}>
                    Search Patients
                  </Button>
                </div>
                <Button
                  type="button"
                  variant="secondary"
                  disabled={firstVisitBusy || !firstVisitSearchCompleted || firstVisitCandidates.length > 0}
                  onClick={() => setShowFirstVisitRegistration((open) => !open)}
                >
                  {showFirstVisitRegistration ? "Close registration" : "Register new clinical Patient"}
                </Button>
                {!firstVisitSearchCompleted && (
                  <p className="text-sm text-muted">Search the hospital Patient directory before registering a new clinical Patient.</p>
                )}
                {firstVisitSearchCompleted && firstVisitCandidates.length > 0 && (
                  <p className="text-sm text-amber-800">Potential existing records were found. Select a candidate for verification; new registration is unavailable while candidates are listed.</p>
                )}
                {showFirstVisitRegistration && (
                  <div className="space-y-3">
                    <p role="status" className="text-sm text-amber-800">
                      Registration creates a clinical Patient and UHID only. It does not verify identity or link the Portal account.
                    </p>
                    <PatientRegistrationForm
                      language={language}
                      onRegistered={(patient) => {
                        setNewFirstVisitPatient({
                          id: patient.id,
                          full_name: patient.full_name,
                          uhid: patient.uhid,
                          identity_status: patient.identity_status,
                        });
                        setFirstVisitCandidateId(patient.id);
                        setShowFirstVisitRegistration(false);
                      }}
                    />
                  </div>
                )}
                <FormField id="first-visit-candidate" label={t.firstVisitCandidate} required>
                  <select
                    id="first-visit-candidate"
                    value={firstVisitCandidateId}
                    onChange={(event) => setFirstVisitCandidateId(event.target.value)}
                    className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                  >
                    <option value="">Select a clinical Patient record</option>
                    {firstVisitCandidates.map((patient) => (
                      <option key={patient.id} value={patient.id}>
                        {patient.full_name} · {patient.uhid} · {patient.identity_status}
                      </option>
                    ))}
                    {newFirstVisitPatient && !firstVisitCandidates.some((patient) => patient.id === newFirstVisitPatient.id) && (
                      <option key={newFirstVisitPatient.id} value={newFirstVisitPatient.id}>
                        {newFirstVisitPatient.full_name} · {newFirstVisitPatient.uhid} · {newFirstVisitPatient.identity_status}
                      </option>
                    )}
                  </select>
                </FormField>
                <Button
                  type="button"
                  disabled={firstVisitBusy || !firstVisitCandidateId}
                  onClick={() => void submitFirstVisitVerification()}
                >
                  {firstVisitBusy ? "Submitting..." : t.firstVisitStart}
                </Button>
              </>
            )}
            {firstVisitStatus && (
              <div className="space-y-2 text-sm">
                <p className="text-ink">
                  Selected clinical Patient: <span className="font-semibold">{firstVisitStatus.candidate_patient_name}</span>
                  {" · UHID "}{firstVisitStatus.candidate_patient_uhid}
                </p>
                <p className="text-muted">Patient identity status: {firstVisitStatus.candidate_identity_status}</p>
                <p className="text-ink">Verification request: <span className="font-semibold">{firstVisitStatus.state}</span></p>
                <p className="text-muted">
                  Authorized verifier review: {firstVisitStatus.reviewed_by_id ? "Decision recorded" : "Pending"}
                  {firstVisitStatus.decision_code ? ` · ${firstVisitStatus.decision_code}` : ""}
                  {firstVisitStatus.policy_version ? ` · Policy ${firstVisitStatus.policy_version}` : ""}
                </p>
                <p className="text-muted">
                  Linkage status: {firstVisitStatus.link_available ? "Available" : "Disabled pending policy approval"}
                </p>
                <p className="text-muted">{t.firstVisitPending}</p>
              </div>
            )}
            <p role="status" className="text-sm text-amber-800">{t.firstVisitLinkBlocked}</p>
          </Card>
        )}

        {apptTotalCount > 20 && (
          <div className="flex items-center justify-end gap-2">
            <Button
              type="button"
              variant="secondary"
              disabled={page <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
            >
              Previous
            </Button>
            <span className="text-xs text-muted">Page {page}</span>
            <Button
              type="button"
              variant="secondary"
              disabled={page * 20 >= apptTotalCount}
              onClick={() => setPage((p) => p + 1)}
            >
              Next
            </Button>
          </div>
        )}
      </Card>
      {!readOnly && subTab === "pending" && (
        <Card className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-base font-semibold text-ink">Patient reschedule requests</h3>
            <Button
              type="button"
              variant="secondary"
              onClick={() => void listReceptionRescheduleRequestsApi().then((result) => setPendingRescheduleRequests(result.items)).catch((reason) => setError(extractErrorMessage(reason)))}
            >
              <RefreshCw className="mr-1.5 h-4 w-4" aria-hidden="true" />
              Refresh
            </Button>
          </div>
          {pendingRescheduleRequests.length === 0 ? (
            <EmptyState title="No pending reschedule requests" description="Patient requests for a new appointment time will appear here." />
          ) : (
            <div className="space-y-3">
              {pendingRescheduleRequests.map((request) => (
                <div key={request.id} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line p-3">
                  <div className="min-w-0">
                    <p className="font-medium text-ink">{request.appointment_number} · {request.request_number}</p>
                    <p className="text-sm text-muted">
                      {new Date(request.requested_start_at).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "short" })} IST
                      {request.requested_department_name ? ` · ${request.requested_department_name}` : ""}
                    </p>
                    <p className="text-xs text-muted">{request.reason}</p>
                    {request.portal_user_id && <p className="text-xs text-muted">Pre-registration Patient Portal account</p>}
                  </div>
                  <div className="flex gap-2">
                    <Button type="button" disabled={submittingReject} onClick={() => void handleRescheduleRequestDecision(request, "approve")}>Approve</Button>
                    <Button type="button" variant="secondary" disabled={submittingReject} onClick={() => void handleRescheduleRequestDecision(request, "reject")}>Reject</Button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </Card>
      )}
      </>
      )}
    </div>
  );
}
