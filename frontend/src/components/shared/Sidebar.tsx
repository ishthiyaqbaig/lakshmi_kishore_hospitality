import { PanelLeftClose, PanelLeftOpen, Video } from "lucide-react";
import type { EffectivePermission, WorkspaceGrantSummary } from "@/features/iam/authContextHelpers";
import type { V4PortalMeta } from "@/features/iam/portals";
import { moduleRouteIsAuthorized } from "@/features/modules/moduleRegistry";
import {
  getCoreText,
  getPortalDisplayName,
  getTabDisplayLabel,
  useI18n,
  type DashboardLanguage,
} from "@/lib/i18n/translations";

export interface SidebarProps {
  portal: V4PortalMeta;
  userName: string;
  roleCode: string;
  activeTab: string;
  onSelectTab: (tab: string) => void;
  additionalTabs?: string[];
  grants: WorkspaceGrantSummary[];
  activeGrantId: string;
  onSwitchGrant: (grantId: string) => void;
  effectivePermissions?: readonly EffectivePermission[];
  onNavigatePath?: (path: string) => void;
  activeModuleCode?: string;
  language?: DashboardLanguage;
  collapsed?: boolean;
  onToggleCollapsed?: () => void;
}

export function Sidebar({
  portal,
  userName,
  roleCode,
  activeTab,
  onSelectTab,
  additionalTabs = [],
  grants,
  activeGrantId,
  onSwitchGrant,
  effectivePermissions = [],
  onNavigatePath,
  activeModuleCode,
  language,
  collapsed = false,
  onToggleCollapsed,
}: SidebarProps) {
  const { language: ctxLanguage } = useI18n();
  const lang = language ?? ctxLanguage;
  const portalName = getPortalDisplayName(portal.slug, portal.name, lang);
  const activeGrant = grants.find((grant) => grant.grant_id === activeGrantId);
  const isTelemedicineWorkspaceRole =
    (portal.slug === "doctor" &&
      roleCode === "R-03" &&
      activeGrant?.workspace_slug === "doctor" &&
      activeGrant.role_code === "R-03") ||
    (portal.slug === "reception" &&
      roleCode === "R-05" &&
      activeGrant?.workspace_slug === "reception" &&
      activeGrant.role_code === "R-05");
  const canOpenTelemedicine =
    isTelemedicineWorkspaceRole &&
    moduleRouteIsAuthorized(
      "TEL",
      portal.slug,
      grants.map((grant) => grant.workspace_slug),
      effectivePermissions,
    );
  const isTelemedicineActive = activeModuleCode?.toUpperCase() === "TEL";

  return (
    <aside
      className={`workspace-sidebar border-b md:border-b-0 md:border-r border-line bg-surface p-5 md:min-h-[80vh] ${collapsed ? "workspace-sidebar--collapsed" : ""}`}
      style={{
        background: `linear-gradient(160deg, var(--nc-card) 65%, color-mix(in srgb, ${portal.accent} 8%, var(--nc-card)))`,
      }}
    >
      <div className="mb-3 flex items-center justify-between">
        {!collapsed && <div className="inline-grid h-11 w-11 place-items-center rounded-xl border border-line text-2xl" style={{ backgroundColor: "var(--nc-secondary)", color: "var(--nc-primary)" }} aria-hidden="true">{portal.symbol}</div>}
        {onToggleCollapsed && <button type="button" aria-label={collapsed ? "Expand navigation" : "Collapse navigation"} title={collapsed ? "Expand navigation" : "Collapse navigation"} onClick={onToggleCollapsed} className="rounded-lg p-2 text-muted hover:bg-canvas hover:text-ink">{collapsed ? <PanelLeftOpen className="h-5 w-5" /> : <PanelLeftClose className="h-5 w-5" />}</button>}
      </div>
      {grants.length > 1 && (
        <div className="mb-4">
          <label
            htmlFor="workspace-switcher"
            className="block text-xs font-semibold uppercase tracking-wide text-muted mb-1"
          >
            {getCoreText(lang, "switchWorkspace")}
          </label>
          <select
            id="workspace-switcher"
            value={activeGrantId}
            onChange={(e) => onSwitchGrant(e.target.value)}
            className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink [color-scheme:light] dark:[color-scheme:dark]"
          >
            {grants.map((g) => (
              <option key={g.grant_id} value={g.grant_id} className="bg-canvas text-ink">
                {getPortalDisplayName(g.workspace_slug, g.workspace_name, lang)} ({g.role_code})
              </option>
            ))}
          </select>
        </div>
      )}

      <h2 className="text-lg font-bold text-ink">{portalName}</h2>
      <p className="text-xs text-muted mb-4">
        {userName} · {roleCode}
      </p>

      {!collapsed && <nav aria-label={`${portalName} navigation`} className="flex md:flex-col gap-1 overflow-x-auto">
        {[...portal.tabs, ...additionalTabs].map((tab) => {
          const active = tab === activeTab && !isTelemedicineActive;
          return (
            <button
              key={tab}
              type="button"
              aria-current={active ? "page" : undefined}
              aria-label={getTabDisplayLabel(tab, lang)}
              onClick={() => onSelectTab(tab)}
              style={active ? { backgroundColor: portal.accent } : undefined}
              className={`rounded-lg px-3 py-2 text-left text-sm font-medium whitespace-nowrap transition-colors ${
                active
                  ? "text-white"
                  : "text-ink hover:bg-canvas"
              }`}
            >
              {getTabDisplayLabel(tab, lang)}
            </button>
          );
        })}
        {canOpenTelemedicine && onNavigatePath && (
          <button
            type="button"
            aria-current={isTelemedicineActive ? "page" : undefined}
            onClick={() => onNavigatePath(`/portal/${portal.slug}/modules/TEL`)}
            style={isTelemedicineActive ? { backgroundColor: portal.accent } : undefined}
            className={`inline-flex items-center gap-2 rounded-lg px-3 py-2 text-left text-sm font-medium whitespace-nowrap transition-colors ${
              isTelemedicineActive ? "text-white" : "text-ink hover:bg-canvas"
            }`}
          >
            <Video className="h-4 w-4" aria-hidden="true" />
            Telemedicine
          </button>
        )}
      </nav>}
    </aside>
  );
}
