import { useCallback, useEffect, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import {
  createOtRoom,
  extractOtErrorMessage,
  fetchOtRoomHistory,
  fetchOtRooms,
  markOtRoomCleaned,
  tryFetchDepartmentsLookup,
  updateOtRoom,
} from "./api";
import { useAttemptIdempotency } from "./idempotency";
import type {
  LinkedOptionItem,
  OtRoomRecord,
  OtRoomStatusHistoryRecord,
  OtRoomStatusValue,
  OtRoomTypeValue,
  PaginationMeta,
} from "./types";

const ROOM_TYPE_OPTIONS: Array<{ value: OtRoomTypeValue; label: string }> = [
  { value: "major_ot", label: "Major OT" },
  { value: "minor_ot", label: "Minor OT" },
  { value: "modular_laminar", label: "Modular / Laminar Air Flow OT" },
  { value: "emergency_ot", label: "Emergency / Trauma OT" },
  { value: "day_care_ot", label: "Day-Care OT" },
  { value: "endoscopy_suite", label: "Endoscopy / Cath Suite" },
];

function roomTone(status: OtRoomStatusValue): "ok" | "warn" | "error" | "neutral" {
  if (status === "available") return "ok";
  if (status === "in_use") return "neutral";
  if (status === "cleaning_required") return "warn";
  return "error";
}

export function OtRoomsPanel({
  canView,
  canConfigure,
  canClean,
  roleCode,
  onRoomsChanged,
}: {
  canView: boolean;
  canConfigure: boolean;
  canClean: boolean;
  roleCode: string;
  onRoomsChanged?: () => void;
}) {
  const [rooms, setRooms] = useState<OtRoomRecord[]>([]);
  const [pagination, setPagination] = useState<PaginationMeta | null>(null);
  const [page, setPage] = useState(1);
  const [statusFilter, setStatusFilter] = useState("");
  const [roomTypeFilter, setRoomTypeFilter] = useState("");
  const [activeFilter, setActiveFilter] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [actionMsg, setActionMsg] = useState("");
  const [actionErr, setActionErr] = useState("");
  const [busyId, setBusyId] = useState<string | null>(null);

  const [departments, setDepartments] = useState<LinkedOptionItem[]>([]);
  const [deptLookupUnavailable, setDeptLookupUnavailable] = useState(false);
  const [deptLookupError, setDeptLookupError] = useState<string | null>(null);

  const [historyRoom, setHistoryRoom] = useState<OtRoomRecord | null>(null);
  const [historyItems, setHistoryItems] = useState<OtRoomStatusHistoryRecord[]>([]);
  const [historyPagination, setHistoryPagination] = useState<PaginationMeta | null>(null);
  const [historyPage, setHistoryPage] = useState(1);
  const [historyDateFrom, setHistoryDateFrom] = useState("");
  const [historyDateTo, setHistoryDateTo] = useState("");
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState("");
  const [historyValidationError, setHistoryValidationError] = useState("");

  const { getKey, resetKey } = useAttemptIdempotency();

  const [showCreate, setShowCreate] = useState(false);
  const [newRoomCode, setNewRoomCode] = useState("");
  const [newRoomName, setNewRoomName] = useState("");
  const [newRoomType, setNewRoomType] = useState<OtRoomTypeValue>("major_ot");
  const [newFloor, setNewFloor] = useState("");
  const [newDeptId, setNewDeptId] = useState("");
  const [newCertified, setNewCertified] = useState(true);
  const [creating, setCreating] = useState(false);

  const [editingRoom, setEditingRoom] = useState<OtRoomRecord | null>(null);
  const [editName, setEditName] = useState("");
  const [editType, setEditType] = useState<OtRoomTypeValue>("major_ot");
  const [editFloor, setEditFloor] = useState("");
  const [editCertified, setEditCertified] = useState(true);
  const [editStatus, setEditStatus] = useState<OtRoomStatusValue>("available");
  const [editReason, setEditReason] = useState("");
  const [editActive, setEditActive] = useState(true);
  const [savingEdit, setSavingEdit] = useState(false);

  const loadRooms = useCallback(async () => {
    if (!canView) return;
    setLoading(true);
    setError("");
    try {
      const res = await fetchOtRooms({
        page,
        page_size: 20,
        status: statusFilter,
        room_type: roomTypeFilter,
        is_active: activeFilter,
      });
      setRooms(res.items);
      setPagination(res.pagination);
    } catch (err) {
      setError(extractOtErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [activeFilter, canView, page, roomTypeFilter, statusFilter]);

  useEffect(() => {
    void loadRooms();
  }, [loadRooms]);

  const loadHistory = useCallback(async () => {
    if (!canView || !historyRoom) return;
    if (historyDateFrom && historyDateTo && historyDateTo < historyDateFrom) {
      setHistoryValidationError("History end date must be on or after start date.");
      return;
    }
    setHistoryValidationError("");
    setHistoryLoading(true);
    setHistoryError("");
    try {
      const res = await fetchOtRoomHistory(historyRoom.id, {
        page: historyPage,
        page_size: 10,
        date_from: historyDateFrom || undefined,
        date_to: historyDateTo || undefined,
      });
      setHistoryItems(res.items);
      setHistoryPagination(res.pagination);
    } catch (err) {
      setHistoryError(extractOtErrorMessage(err));
    } finally {
      setHistoryLoading(false);
    }
  }, [canView, historyDateFrom, historyDateTo, historyPage, historyRoom]);

  useEffect(() => {
    void loadHistory();
  }, [loadHistory]);

  useEffect(() => {
    if (!canConfigure || roleCode !== "R-01") return;
    void tryFetchDepartmentsLookup().then((res) => {
      setDepartments(res.items);
      setDeptLookupUnavailable(res.unavailable);
      setDeptLookupError(res.errorMessage);
    });
  }, [canConfigure, roleCode]);

  async function handleCreate(e: FormEvent) {
    e.preventDefault();
    setActionErr("");
    setActionMsg("");
    if (!newRoomCode.trim() || !newRoomName.trim()) {
      setActionErr("Room code and room name are required.");
      return;
    }
    setCreating(true);
    try {
      const payload: Record<string, unknown> = {
        room_code: newRoomCode.trim(),
        name: newRoomName.trim(),
        room_type: newRoomType,
        floor_label: newFloor.trim(),
        sterile_zone_certified: newCertified,
      };
      if (newDeptId.trim()) payload.department_id = newDeptId.trim();
      const created = await createOtRoom(payload);
      setActionMsg(`OT room ${created.room_code} created.`);
      setNewRoomCode("");
      setNewRoomName("");
      setNewFloor("");
      setShowCreate(false);
      await loadRooms();
      onRoomsChanged?.();
    } catch (err) {
      setActionErr(extractOtErrorMessage(err));
    } finally {
      setCreating(false);
    }
  }

  function startEdit(room: OtRoomRecord) {
    setEditingRoom(room);
    setEditName(room.name);
    setEditType(room.room_type);
    setEditFloor(room.floor_label);
    setEditCertified(room.sterile_zone_certified);
    setEditStatus(room.status);
    setEditReason(room.status_reason);
    setEditActive(room.is_active);
    setActionErr("");
    setActionMsg("");
  }

  async function handleSaveEdit(e: FormEvent) {
    e.preventDefault();
    if (!editingRoom) return;
    setActionErr("");
    setActionMsg("");

    if (editStatus === "available") {
      if (!editCertified) {
        setActionErr("An uncertified theatre room cannot be set to available.");
        return;
      }
      if (editingRoom.status === "cleaning_required") {
        setActionErr("Rooms requiring cleaning must be released via Mark Cleaned.");
        return;
      }
    }
    if (
      editStatus !== editingRoom.status &&
      (editStatus === "cleaning_required" || editStatus === "out_of_service") &&
      !editReason.trim()
    ) {
      setActionErr("A status reason is required for Cleaning Required or Out of Service.");
      return;
    }

    setSavingEdit(true);
    const editScope = `room_edit_${editingRoom.id}`;
    try {
      const payload: Record<string, unknown> = {
        status_reason: editReason.trim(),
      };
      if (roleCode === "R-01") {
        payload.name = editName.trim();
        payload.room_type = editType;
        payload.floor_label = editFloor.trim();
        payload.sterile_zone_certified = editCertified;
        payload.is_active = editActive;
      }
      if (editStatus !== editingRoom.status && editStatus !== "in_use") {
        payload.status = editStatus;
      }
      const updated = await updateOtRoom(editingRoom.id, payload, getKey(editScope, payload));
      resetKey(editScope);
      setActionMsg(`Updated OT room ${updated.room_code}.`);
      setEditingRoom(null);
      await loadRooms();
      if (historyRoom?.id === updated.id) {
        await loadHistory();
      }
      onRoomsChanged?.();
    } catch (err) {
      setActionErr(extractOtErrorMessage(err));
    } finally {
      setSavingEdit(false);
    }
  }

  async function handleMarkCleaned(room: OtRoomRecord) {
    setActionErr("");
    setActionMsg("");
    setBusyId(room.id);
    const cleanScope = `room_clean_${room.id}`;
    try {
      const updated = await markOtRoomCleaned(
        room.id,
        getKey(cleanScope, { room_id: room.id, action: "mark_cleaned" }),
      );
      resetKey(cleanScope);
      setActionMsg(`OT room ${updated.room_code} certified cleaned and available.`);
      await loadRooms();
      if (historyRoom?.id === updated.id) {
        await loadHistory();
      }
      onRoomsChanged?.();
    } catch (err) {
      setActionErr(extractOtErrorMessage(err));
    } finally {
      setBusyId(null);
    }
  }

  if (!canView) {
    return (
      <EmptyState
        title="Theatre room view restricted"
        description="Your active FR-OT grant does not include room view permission."
      />
    );
  }

  return (
    <div className="space-y-4">
      <Card className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-lg font-semibold">Operating Theatre Rooms</h3>
            <p className="text-sm text-muted">
              Live room readiness, sterile-zone certification, and turnover cleaning control.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            {canConfigure && roleCode === "R-01" && (
              <Button type="button" onClick={() => setShowCreate((v) => !v)}>
                {showCreate ? "Close new room" : "Add OT room"}
              </Button>
            )}
            <Button type="button" variant="secondary" onClick={() => void loadRooms()}>
              Refresh rooms
            </Button>
          </div>
        </div>

        <div className="grid gap-3 sm:grid-cols-3">
          <label className="text-sm">
            Status filter
            <select
              aria-label="Room status filter"
              className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setPage(1);
              }}
            >
              <option value="">All statuses</option>
              <option value="available">Available</option>
              <option value="in_use">In Use</option>
              <option value="cleaning_required">Cleaning Required</option>
              <option value="out_of_service">Out of Service</option>
            </select>
          </label>
          <label className="text-sm">
            Room type filter
            <select
              aria-label="Room type filter"
              className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
              value={roomTypeFilter}
              onChange={(e) => {
                setRoomTypeFilter(e.target.value);
                setPage(1);
              }}
            >
              <option value="">All types</option>
              {ROOM_TYPE_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </label>
          <label className="text-sm">
            Active filter
            <select
              aria-label="Room active filter"
              className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
              value={activeFilter}
              onChange={(e) => {
                setActiveFilter(e.target.value);
                setPage(1);
              }}
            >
              <option value="">All</option>
              <option value="true">Active only</option>
              <option value="false">Inactive only</option>
            </select>
          </label>
        </div>

        {actionMsg && (
          <p role="status" className="text-sm text-emerald-700">
            {actionMsg}
          </p>
        )}
        {actionErr && (
          <p role="alert" className="rounded-lg border border-red-300 bg-red-50 p-2 text-sm text-red-900">
            {actionErr}
          </p>
        )}
      </Card>

      {showCreate && canConfigure && roleCode === "R-01" && (
        <Card>
          <form className="space-y-3" onSubmit={handleCreate}>
            <h4 className="font-semibold">Create Operating Theatre Room</h4>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="text-sm">
                Room code *
                <input
                  className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                  value={newRoomCode}
                  onChange={(e) => setNewRoomCode(e.target.value)}
                  required
                />
              </label>
              <label className="text-sm">
                Room name *
                <input
                  className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                  value={newRoomName}
                  onChange={(e) => setNewRoomName(e.target.value)}
                  required
                />
              </label>
              <label className="text-sm">
                Room type
                <select
                  className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                  value={newRoomType}
                  onChange={(e) => setNewRoomType(e.target.value as OtRoomTypeValue)}
                >
                  {ROOM_TYPE_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="text-sm">
                Floor label
                <input
                  className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                  value={newFloor}
                  onChange={(e) => setNewFloor(e.target.value)}
                />
              </label>
              <label className="text-sm">
                Department
                {!deptLookupUnavailable && departments.length > 0 ? (
                  <select
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={newDeptId}
                    onChange={(e) => setNewDeptId(e.target.value)}
                  >
                    <option value="">Default clinical department</option>
                    {departments.map((d) => (
                      <option key={d.id} value={d.id}>
                        {d.label}
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    placeholder="Department UUID Fallback (optional)"
                    value={newDeptId}
                    onChange={(e) => setNewDeptId(e.target.value)}
                  />
                )}
                {deptLookupUnavailable && deptLookupError && (
                  <span className="mt-1 block text-xs text-amber-800">
                    Department directory lookup unavailable ({deptLookupError}). Enter a valid UUID fallback if needed.
                  </span>
                )}
              </label>
              <label className="flex items-center gap-2 text-sm pt-6">
                <input
                  type="checkbox"
                  checked={newCertified}
                  onChange={(e) => setNewCertified(e.target.checked)}
                />
                Sterile zone certified
              </label>
            </div>
            <Button type="submit" disabled={creating}>
              {creating ? "Creating room…" : "Create OT room"}
            </Button>
          </form>
        </Card>
      )}

      {editingRoom && (
        <Card className="border-amber-300 bg-amber-50/40">
          <form className="space-y-3" onSubmit={handleSaveEdit}>
            <div className="flex items-center justify-between">
              <h4 className="font-semibold">Edit OT Room: {editingRoom.room_code}</h4>
              <Button type="button" variant="secondary" onClick={() => setEditingRoom(null)}>
                Cancel
              </Button>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              {roleCode === "R-01" && (
                <>
                  <label className="text-sm">
                    Room name
                    <input
                      className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                      value={editName}
                      onChange={(e) => setEditName(e.target.value)}
                      required
                    />
                  </label>
                  <label className="text-sm">
                    Room type
                    <select
                      className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                      value={editType}
                      onChange={(e) => setEditType(e.target.value as OtRoomTypeValue)}
                    >
                      {ROOM_TYPE_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="text-sm">
                    Floor label
                    <input
                      className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                      value={editFloor}
                      onChange={(e) => setEditFloor(e.target.value)}
                    />
                  </label>
                  <div className="flex flex-wrap gap-4 pt-6 text-sm">
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={editCertified}
                        onChange={(e) => setEditCertified(e.target.checked)}
                      />
                      Sterile zone certified
                    </label>
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={editActive}
                        onChange={(e) => setEditActive(e.target.checked)}
                      />
                      Room active
                    </label>
                  </div>
                </>
              )}
              <label className="text-sm">
                Room status
                <select
                  className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                  value={editStatus}
                  disabled={editingRoom.status === "in_use"}
                  onChange={(e) => setEditStatus(e.target.value as OtRoomStatusValue)}
                >
                  {editingRoom.status === "in_use" ? (
                    <option value="in_use">In Use (active procedure)</option>
                  ) : (
                    <>
                      <option
                        value="available"
                        disabled={!editCertified || editingRoom.status === "cleaning_required"}
                      >
                        Available (requires certification & clean state)
                      </option>
                      <option value="cleaning_required">Cleaning Required</option>
                      <option value="out_of_service">Out of Service</option>
                    </>
                  )}
                </select>
              </label>
              <label className="text-sm">
                Status / maintenance reason
                <input
                  className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                  value={editReason}
                  onChange={(e) => setEditReason(e.target.value)}
                />
              </label>
            </div>
            <Button type="submit" disabled={savingEdit}>
              {savingEdit ? "Saving room…" : "Save room changes"}
            </Button>
          </form>
        </Card>
      )}

      {loading ? (
        <LoadingState message="Loading OT rooms…" />
      ) : error ? (
        <ErrorState message={error} onRetry={() => void loadRooms()} />
      ) : rooms.length === 0 ? (
        <EmptyState
          title="No OT rooms found"
          description="No Operating Theatre rooms match the selected filters."
        />
      ) : (
        <Card className="space-y-3">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-left text-sm">
              <thead>
                <tr className="border-b border-line text-xs uppercase text-muted">
                  <th className="p-2">Room Code</th>
                  <th className="p-2">Name</th>
                  <th className="p-2">Type</th>
                  <th className="p-2">Department</th>
                  <th className="p-2">Sterile</th>
                  <th className="p-2">Status</th>
                  <th className="p-2">Last Cleaned</th>
                  <th className="p-2">Actions</th>
                </tr>
              </thead>
              <tbody>
                {rooms.map((room) => (
                  <tr key={room.id} className="border-b border-line/70">
                    <td className="p-2 font-mono font-semibold">{room.room_code}</td>
                    <td className="p-2">
                      {room.name}
                      {!room.is_active && (
                        <span className="ml-2 text-xs text-red-700">(Inactive)</span>
                      )}
                    </td>
                    <td className="p-2">{room.room_type}</td>
                    <td className="p-2">{room.department_code}</td>
                    <td className="p-2">
                      {room.sterile_zone_certified ? "Certified" : "Not certified"}
                    </td>
                    <td className="p-2">
                      <StatusBadge label={room.status} tone={roomTone(room.status)} />
                    </td>
                    <td className="p-2 text-xs text-muted">
                      {room.last_cleaned_at
                        ? new Date(room.last_cleaned_at).toLocaleString()
                        : "—"}
                    </td>
                    <td className="p-2">
                      <div className="flex flex-wrap gap-2">
                        {canClean && room.status !== "in_use" && (
                          <Button
                            type="button"
                            variant="secondary"
                            className="px-2 py-1 text-xs"
                            disabled={busyId === room.id || !room.sterile_zone_certified}
                            onClick={() => void handleMarkCleaned(room)}
                          >
                            {busyId === room.id ? "Certifying…" : "Mark cleaned"}
                          </Button>
                        )}
                        {canConfigure && (
                          <Button
                            type="button"
                            variant="secondary"
                            className="px-2 py-1 text-xs"
                            onClick={() => startEdit(room)}
                          >
                            Edit room
                          </Button>
                        )}
                        <Button
                          type="button"
                          variant="secondary"
                          className="px-2 py-1 text-xs"
                          onClick={() => {
                            setHistoryRoom(room);
                            setHistoryPage(1);
                          }}
                        >
                          {historyRoom?.id === room.id ? "Viewing history" : "View history"}
                        </Button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {pagination && (
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
              <span>
                Page {pagination.page} of {pagination.total_pages} ({pagination.total_count} rooms)
              </span>
              <div className="flex gap-2">
                <Button
                  type="button"
                  variant="secondary"
                  className="px-2 py-1 text-xs"
                  disabled={!pagination.has_previous}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                >
                  Previous
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  className="px-2 py-1 text-xs"
                  disabled={!pagination.has_next}
                  onClick={() => setPage((p) => p + 1)}
                >
                  Next
                </Button>
              </div>
            </div>
          )}
        </Card>
      )}

      {historyRoom && (
        <Card className="space-y-3 border-slate-300">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h4 className="font-semibold">
                Status History: {historyRoom.room_code} · {historyRoom.name}
              </h4>
              <p className="text-xs text-muted">
                Immutable chronological audit trail of operational status transitions.
              </p>
            </div>
            <Button type="button" variant="secondary" onClick={() => setHistoryRoom(null)}>
              Close history
            </Button>
          </div>

          <div className="grid gap-3 sm:grid-cols-3 sm:items-end">
            <label className="text-sm">
              History from date
              <input
                aria-label="Room history date from"
                type="date"
                className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                value={historyDateFrom}
                onChange={(e) => {
                  setHistoryDateFrom(e.target.value);
                  setHistoryPage(1);
                }}
              />
            </label>
            <label className="text-sm">
              History to date
              <input
                aria-label="Room history date to"
                type="date"
                className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                value={historyDateTo}
                onChange={(e) => {
                  setHistoryDateTo(e.target.value);
                  setHistoryPage(1);
                }}
              />
            </label>
            <Button
              type="button"
              variant="secondary"
              onClick={() => {
                setHistoryDateFrom("");
                setHistoryDateTo("");
                setHistoryPage(1);
              }}
            >
              Reset dates
            </Button>
          </div>

          {historyValidationError && (
            <p role="alert" className="text-sm text-red-700">
              {historyValidationError}
            </p>
          )}

          {historyLoading ? (
            <LoadingState message="Loading OT room status history…" />
          ) : historyError ? (
            <ErrorState message={historyError} onRetry={() => void loadHistory()} />
          ) : historyItems.length === 0 ? (
            <EmptyState
              title="No room status history recorded"
              description="No persisted room status transitions exist in the selected range."
            />
          ) : (
            <>
              <div className="overflow-x-auto">
                <table className="w-full min-w-[680px] text-left text-sm">
                  <thead>
                    <tr className="border-b border-line text-xs uppercase text-muted">
                      <th className="p-2">Recorded At</th>
                      <th className="p-2">Transition</th>
                      <th className="p-2">Action</th>
                      <th className="p-2">Reason</th>
                      <th className="p-2">Surgery #</th>
                      <th className="p-2">Actor</th>
                    </tr>
                  </thead>
                  <tbody>
                    {historyItems.map((h) => (
                      <tr key={h.id} className="border-b border-line/70">
                        <td className="p-2 text-xs">{new Date(h.recorded_at).toLocaleString()}</td>
                        <td className="p-2">
                          <span className="text-xs text-muted">{h.previous_status ?? "initial"}</span>
                          {" -> "}
                          <StatusBadge label={h.new_status} tone={roomTone(h.new_status)} />
                        </td>
                        <td className="p-2 font-mono text-xs">{h.source_action}</td>
                        <td className="p-2 text-xs">{h.reason || "—"}</td>
                        <td className="p-2 font-mono text-xs">{h.surgery_number || "—"}</td>
                        <td className="p-2 text-xs">{h.changed_by_name}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {historyPagination && (
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
                  <span>
                    History page {historyPagination.page} of {historyPagination.total_pages} ({historyPagination.total_count} transitions)
                  </span>
                  <div className="flex gap-2">
                    <Button
                      type="button"
                      variant="secondary"
                      className="px-2 py-1 text-xs"
                      disabled={!historyPagination.has_previous}
                      onClick={() => setHistoryPage((p) => Math.max(1, p - 1))}
                    >
                      Previous history
                    </Button>
                    <Button
                      type="button"
                      variant="secondary"
                      className="px-2 py-1 text-xs"
                      disabled={!historyPagination.has_next}
                      onClick={() => setHistoryPage((p) => p + 1)}
                    >
                      Next history
                    </Button>
                  </div>
                </div>
              )}
            </>
          )}
        </Card>
      )}
    </div>
  );
}
