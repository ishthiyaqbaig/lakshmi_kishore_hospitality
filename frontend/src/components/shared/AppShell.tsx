import { useEffect, useState, type ReactNode } from "react";
import { LogOut, Moon, Sun } from "lucide-react";

import type { WorkspaceGrantSummary } from "@/features/iam/authContextHelpers";
import { useAuth } from "@/features/iam/authContextHelpers";
import type { V4PortalMeta } from "@/features/iam/portals";
import { NotificationBell } from "@/features/notifications/NotificationBell";
import { usePreferences } from "@/app/usePreferences";
import {
  getCoreText,
  getPortalDisplayName,
  getTabDisplayLabel,
  type DashboardLanguage,
} from "@/lib/i18n/translations";

import { Sidebar } from "./Sidebar";

export interface AppShellProps {
  portal: V4PortalMeta;
  userName: string;
  roleCode: string;
  departmentId?: string | null;
  language?: "en" | "te";
  onNavigatePath?: (path: string) => void;
  activeTab: string;
  onSelectTab: (tab: string) => void;
  additionalTabs?: string[];
  grants: WorkspaceGrantSummary[];
  activeGrantId: string;
  onSwitchGrant: (grantId: string) => void;
  demoMode?: boolean;
  onExitDemo?: () => void;
  demoExitLabel?: string;
  children: ReactNode;
}

export function AppShell({
  portal,
  userName,
  roleCode,
  departmentId = null,
  onNavigatePath,
  activeTab,
  onSelectTab,
  additionalTabs,
  grants,
  activeGrantId,
  onSwitchGrant,
  demoMode = false,
  onExitDemo,
  demoExitLabel = "Exit Demo",
  children,
}: AppShellProps) {
  const { logout, user } = useAuth();
  const { lang, setLang } = usePreferences();
  const dashboardLanguage = (["en", "te", "hi", "ur"][lang] ?? "en") as DashboardLanguage;
  const portalDisplayName = getPortalDisplayName(portal.slug, portal.name, dashboardLanguage);
  const [collapsed, setCollapsed] = useState(false);
  const [dark, setDark] = useState(() => localStorage.getItem("theme") === "dark");
  const [profileOpen, setProfileOpen] = useState(false);
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    localStorage.setItem("theme", dark ? "dark" : "light");
  }, [dark]);
  return (
    <div className={`grid min-h-screen grid-cols-1 bg-canvas ${collapsed ? "md:grid-cols-[72px_1fr]" : "md:grid-cols-[240px_1fr]"} flex-1 transition-[grid-template-columns] duration-200`}>
      <Sidebar
        portal={portal}
        userName={userName}
        roleCode={roleCode}
        activeTab={activeTab}
        onSelectTab={onSelectTab}
        additionalTabs={additionalTabs}
        grants={grants}
        activeGrantId={activeGrantId}
        onSwitchGrant={onSwitchGrant}
        effectivePermissions={user?.effective_permissions ?? []}
        onNavigatePath={onNavigatePath}
        language={dashboardLanguage}
        collapsed={collapsed}
        onToggleCollapsed={() => setCollapsed((value) => !value)}
      />
      <section className="min-w-0 p-6 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-muted">
              {getCoreText(dashboardLanguage, "workspacePrefix")} / {portalDisplayName.toUpperCase()}
            </p>
            <h1 className="text-2xl font-bold text-ink">
              {getTabDisplayLabel(activeTab, dashboardLanguage)}
            </h1>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <label className="dashboard-language-control inline-flex h-9 items-center rounded-full border border-line bg-surface px-3 text-xs font-semibold text-ink">
              <span className="sr-only">{getCoreText(dashboardLanguage, "languageLabel")}</span>
              <select aria-label={getCoreText(dashboardLanguage, "languageLabel")} value={lang} onChange={(event) => setLang(Number(event.target.value))} className="dashboard-language cursor-pointer border-0 bg-transparent pr-5 text-xs font-semibold text-ink outline-none">
                <option value={0}>English</option>
                <option value={1}>తెలుగు</option>
                <option value={2}>हिन्दी</option>
                <option value={3}>اردو</option>
              </select>
            </label>
            <button type="button" aria-label={getCoreText(dashboardLanguage, dark ? "lightMode" : "darkMode")} title={getCoreText(dashboardLanguage, dark ? "lightMode" : "darkMode")} onClick={() => setDark((value) => !value)} className="inline-flex h-8 w-8 items-center justify-center rounded-full border border-line bg-surface text-ink hover:bg-canvas">
              {dark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>
            {!demoMode && <NotificationBell
              workspaceSlug={portal.slug}
              departmentId={departmentId}
              onNavigatePath={onNavigatePath}
              language={dashboardLanguage}
            />}
            <div className="relative">
              <button type="button" aria-expanded={profileOpen} aria-haspopup="menu" onClick={() => setProfileOpen((value) => !value)} className="inline-flex items-center gap-1.5 rounded-full border border-line bg-surface px-3 py-1 text-xs font-medium text-ink hover:bg-canvas">
                <span className="h-2 w-2 rounded-full bg-success" aria-hidden="true" />
                {userName}
              </button>
              {profileOpen && <div role="menu" className="absolute right-0 z-[100] mt-2 w-56 rounded-xl border border-line bg-surface p-2 shadow-xl" style={{ backgroundColor: "var(--nc-card)" }}>
                <div className="border-b border-line px-3 py-2"><p className="text-sm font-semibold text-ink">{userName}</p><p className="text-xs text-muted">{portalDisplayName}</p></div>
                {demoMode ? (
                  <button type="button" role="menuitem" onClick={onExitDemo} className="mt-1 flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-sm text-ink hover:bg-canvas"><LogOut className="h-4 w-4" />{demoExitLabel}</button>
                ) : (
                  <button type="button" role="menuitem" onClick={() => { void logout(); window.location.assign("/login"); }} className="mt-1 flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-sm text-ink hover:bg-canvas"><LogOut className="h-4 w-4" />{getCoreText(dashboardLanguage, "signOut")}</button>
                )}
              </div>}
            </div>
          </div>
        </div>
        {children}
      </section>
    </div>
  );
}
