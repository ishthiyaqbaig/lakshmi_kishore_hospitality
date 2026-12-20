import type { WorkspaceGrantSummary } from "@/features/iam/authContextHelpers";
import { useLocation, useNavigate } from "react-router-dom";
import { PanelLeftClose, PanelLeftOpen, Video } from "lucide-react";
import { moduleRouteIsAuthorized, type EffectivePermission } from "@/features/modules/moduleRegistry";
import type { V4PortalMeta } from "@/features/iam/portals";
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
  grants: WorkspaceGrantSummary[];
  activeGrantId: string;
  onSwitchGrant: (grantId: string) => void;
  effectivePermissions?: readonly EffectivePermission[];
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
  grants,
  activeGrantId,
  onSwitchGrant,
  effectivePermissions = [],
  language,
  collapsed = false,
  onToggleCollapsed,
}: SidebarProps) {
  const { language: ctxLanguage } = useI18n();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const lang = language ?? ctxLanguage;
  const portalName = getPortalDisplayName(portal.slug, portal.name, lang);
  const canOpenTelemedicine = moduleRouteIsAuthorized(
    "TEL",
    portal.slug,
    grants.map((grant) => grant.workspace_slug),
    effectivePermissions,
  );
  const telemedicineActive = pathname.replace(/\/+$/, "") === "/portal/doctor/modules/TEL";

  return (
    <aside
      className={`workspace-sidebar border-b md:border-b-0 md:border-r border-line bg-surface p-5 md:min-h-[80vh] ${collapsed ? "workspace-sidebar--collapsed" : ""}`}
      style={{
        background: `linear-gradient(160deg, var(--nc-card) 65%, color-mix(in srgb, ${portal.accent} 8%, var(--nc-card)))`,
      }}
    >
      <div className="mb-3 flex items-center justify-between">
        {!collapsed && <div className="inline-grid h-11 w-11 place-items-center rounded-xl border border-line text-2xl" style={{ backgroundColor: "var(--nc-secondary)", color: "var(--nc-primary)" }} aria-hidden="true">{portal.symbol}</div>}
        {onToggleCollapsed && <button type="button" aria-label={getCoreText(lang, collapsed ? "expandNavigation" : "collapseNavigation")} title={getCoreText(lang, collapsed ? "expandNavigation" : "collapseNavigation")} onClick={onToggleCollapsed} className="rounded-lg p-2 text-muted hover:bg-canvas hover:text-ink">{collapsed ? <PanelLeftOpen className="h-5 w-5" /> : <PanelLeftClose className="h-5 w-5" />}</button>}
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
        {portal.tabs.map((tab) => {
          const active = tab === activeTab;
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
        {canOpenTelemedicine && (
          <button
            type="button"
            aria-current={telemedicineActive ? "page" : undefined}
            onClick={() => navigate("/portal/doctor/modules/TEL")}
            style={telemedicineActive ? { backgroundColor: portal.accent } : undefined}
            className={`flex items-center gap-2 rounded-lg px-3 py-2 text-left text-sm font-medium whitespace-nowrap transition-colors ${
              telemedicineActive ? "text-white" : "text-ink hover:bg-canvas"
            }`}
          >
            <Video className="h-4 w-4 shrink-0" aria-hidden="true" />
            {getTabDisplayLabel("Telemedicine", lang)}
          </button>
        )}
      </nav>}
    </aside>
  );
}
