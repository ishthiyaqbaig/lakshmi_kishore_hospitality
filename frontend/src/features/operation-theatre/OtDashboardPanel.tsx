import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import type { OtRoomRecord, OtRoomStatusValue, OtSurgeryRecord } from "./types";

export type OtDashboardTargetView =
  | "worklist"
  | "checklists"
  | "rooms"
  | "availability"
  | "utilization";

function roomTone(status: OtRoomStatusValue): "ok" | "warn" | "error" | "neutral" {
  if (status === "available") return "ok";
  if (status === "in_use") return "neutral";
  if (status === "cleaning_required") return "warn";
  return "error";
}

export function OtDashboardPanel({
  surgeries,
  totalSurgeriesCount,
  rooms,
  loadingSurgeries,
  surgeriesError,
  loadingRooms,
  roomsError,
  canViewSurgeries,
  canViewRooms,
  canViewChecklist,
  roleCode,
  onRefresh,
  onNavigateView,
  onOpenSurgery,
}: {
  surgeries: OtSurgeryRecord[];
  totalSurgeriesCount: number | null;
  rooms: OtRoomRecord[];
  loadingSurgeries: boolean;
  surgeriesError: string;
  loadingRooms: boolean;
  roomsError: string;
  canViewSurgeries: boolean;
  canViewRooms: boolean;
  canViewChecklist: boolean;
  roleCode: string;
  onRefresh: () => void;
  onNavigateView: (view: OtDashboardTargetView) => void;
  onOpenSurgery: (surgeryId: string, view: "worklist" | "checklists") => void;
}) {
  const totalCases = totalSurgeriesCount ?? surgeries.length;
  const activeCasesCount = surgeries.filter((s) =>
    ["scheduled", "preop_ready", "in_theatre", "recovery"].includes(s.status),
  ).length;
  const checklistPendingCount = surgeries.filter(
    (s) => s.status !== "cancelled" && !s.who_checklist_completed,
  ).length;
  const availableRoomsCount = rooms.filter((r) => r.status === "available").length;
  const cleaningRoomsCount = rooms.filter((r) => r.status === "cleaning_required").length;

  return (
    <div className="space-y-4">
      <Card className="space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h2 className="text-lg font-semibold">Operation Theatre Dashboard</h2>
            <p className="text-sm text-muted">
              Live theatre capacity, surgical schedule summary, and WHO safety gate status ({roleCode}).
            </p>
          </div>
          <Button type="button" variant="secondary" onClick={onRefresh}>
            Refresh dashboard
          </Button>
        </div>

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div className="rounded-lg border border-line bg-canvas p-4">
            <p className="text-xs font-medium text-muted">Total Scheduled Surgeries</p>
            <p className="mt-1 text-2xl font-bold">
              {canViewSurgeries ? (loadingSurgeries ? "…" : totalCases) : "Restricted"}
            </p>
            <p className="mt-1 text-xs text-muted">
              {canViewSurgeries
                ? `${activeCasesCount} active on current page`
                : "Requires FR-OT surgery view"}
            </p>
          </div>

          <div className="rounded-lg border border-line bg-canvas p-4">
            <p className="text-xs font-medium text-muted">Theatre Rooms Available</p>
            <p className="mt-1 text-2xl font-bold">
              {canViewRooms
                ? loadingRooms
                  ? "…"
                  : `${availableRoomsCount} / ${rooms.length}`
                : "Restricted"}
            </p>
            <p className="mt-1 text-xs text-muted">
              {canViewRooms
                ? `${cleaningRoomsCount} cleaning required`
                : "Requires FR-OT room view"}
            </p>
          </div>

          <div className="rounded-lg border border-line bg-canvas p-4">
            <p className="text-xs font-medium text-muted">Checklists Pending Completion</p>
            <p className="mt-1 text-2xl font-bold">
              {canViewSurgeries && canViewChecklist
                ? loadingSurgeries
                  ? "…"
                  : checklistPendingCount
                : "Restricted"}
            </p>
            <p className="mt-1 text-xs text-muted">
              {canViewSurgeries && canViewChecklist
                ? "Non-cancelled cases on current page"
                : "Requires surgery & checklist view"}
            </p>
          </div>

          <div className="rounded-lg border border-line bg-canvas p-4">
            <p className="text-xs font-medium text-muted">In Theatre / Recovery</p>
            <p className="mt-1 text-2xl font-bold">
              {canViewSurgeries
                ? loadingSurgeries
                  ? "…"
                  : surgeries.filter(
                      (s) => s.status === "in_theatre" || s.status === "recovery",
                    ).length
                : "Restricted"}
            </p>
            <p className="mt-1 text-xs text-muted">
              Live intraoperative &amp; PACU count
            </p>
          </div>
        </div>

        <div className="flex flex-wrap gap-2">
          {canViewSurgeries && (
            <Button type="button" onClick={() => onNavigateView("worklist")}>
              Open Surgery Worklist
            </Button>
          )}
          {canViewChecklist && (
            <Button
              type="button"
              variant="secondary"
              onClick={() => onNavigateView("checklists")}
            >
              Open Checklists
            </Button>
          )}
          {canViewRooms && (
            <Button type="button" variant="secondary" onClick={() => onNavigateView("rooms")}>
              Theatre Rooms
            </Button>
          )}
          {canViewSurgeries && (
            <>
              <Button
                type="button"
                variant="secondary"
                onClick={() => onNavigateView("availability")}
              >
                Availability Check
              </Button>
              <Button
                type="button"
                variant="secondary"
                onClick={() => onNavigateView("utilization")}
              >
                Utilization Report
              </Button>
            </>
          )}
        </div>
      </Card>

      {canViewSurgeries && (
        <Card className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-semibold">Recent &amp; Active Surgical Cases</h3>
            <Button
              type="button"
              variant="secondary"
              className="px-2 py-1 text-xs"
              onClick={() => onNavigateView("worklist")}
            >
              Full worklist
            </Button>
          </div>
          {loadingSurgeries ? (
            <LoadingState message="Loading surgical schedule summary…" />
          ) : surgeriesError ? (
            <ErrorState message={surgeriesError} onRetry={onRefresh} />
          ) : surgeries.length === 0 ? (
            <EmptyState
              title="No surgical cases scheduled"
              description="Scheduled Operation Theatre cases will appear here once booked in Schedule."
            />
          ) : (
            <ul className="space-y-2">
              {surgeries.slice(0, 5).map((surgery) => (
                <li
                  key={surgery.id}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line p-3 text-sm"
                >
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono font-semibold">{surgery.surgery_number}</span>
                      <StatusBadge
                        label={surgery.status}
                        tone={
                          surgery.status === "cancelled"
                            ? "error"
                            : surgery.status === "completed"
                              ? "ok"
                              : "neutral"
                        }
                      />
                      <StatusBadge
                        label={
                          surgery.who_checklist_completed
                            ? "WHO Checklist Complete"
                            : "WHO Checklist Pending"
                        }
                        tone={surgery.who_checklist_completed ? "ok" : "warn"}
                      />
                    </div>
                    <p className="mt-1 text-xs text-muted">
                      {surgery.patient_name} ({surgery.patient_uhid}) · {surgery.procedure_name} ·{" "}
                      {surgery.ot_room_code} ·{" "}
                      {new Date(surgery.scheduled_start_at).toLocaleString()}
                    </p>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <Button
                      type="button"
                      variant="secondary"
                      className="px-2 py-1 text-xs"
                      onClick={() => onOpenSurgery(surgery.id, "worklist")}
                    >
                      View case
                    </Button>
                    {canViewChecklist && (
                      <Button
                        type="button"
                        variant="secondary"
                        className="px-2 py-1 text-xs"
                        onClick={() => onOpenSurgery(surgery.id, "checklists")}
                      >
                        Checklist
                      </Button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}

      {canViewRooms && (
        <Card className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-semibold">Theatre Rooms Readiness</h3>
            <Button
              type="button"
              variant="secondary"
              className="px-2 py-1 text-xs"
              onClick={() => onNavigateView("rooms")}
            >
              Manage rooms
            </Button>
          </div>
          {loadingRooms ? (
            <LoadingState message="Loading theatre rooms…" />
          ) : roomsError ? (
            <ErrorState message={roomsError} onRetry={onRefresh} />
          ) : rooms.length === 0 ? (
            <EmptyState
              title="No OT rooms configured"
              description="Configured theatre rooms appear here once added."
            />
          ) : (
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {rooms.slice(0, 6).map((room) => (
                <div
                  key={room.id}
                  className="rounded-lg border border-line bg-canvas p-3 text-sm"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono font-semibold">{room.room_code}</span>
                    <StatusBadge label={room.status} tone={roomTone(room.status)} />
                  </div>
                  <p className="mt-1 text-xs text-muted">
                    {room.name} · {room.room_type}
                  </p>
                </div>
              ))}
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
