import { useEffect, useState, type ReactNode } from "react";
import { LogOut, Moon, Sun } from "lucide-react";

import type { WorkspaceGrantSummary } from "@/features/iam/authContextHelpers";
import { useAuth } from "@/features/iam/authContextHelpers";
import type { V4PortalMeta } from "@/features/iam/portals";
import { apiRequestLive } from "@/lib/api/client";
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
  activeModuleCode?: string;
  activeTab: string;
  pageTitle?: string;
  onSelectTab: (tab: string) => void;
  additionalTabs?: string[];
  grants: WorkspaceGrantSummary[];
  activeGrantId: string;
  onSwitchGrant: (grantId: string) => void;
  children: ReactNode;
}

export function AppShell({
  portal,
  userName,
  roleCode,
  departmentId = null,
  onNavigatePath,
  activeModuleCode,
  activeTab,
  pageTitle,
  onSelectTab,
  additionalTabs,
  grants,
  activeGrantId,
  onSwitchGrant,
  children,
}: AppShellProps) {
  const { logout, user } = useAuth();
  const { lang, setLang } = usePreferences();
  const dashboardLanguage = (["en", "te", "hi", "ur"][lang] ?? "en") as DashboardLanguage;
  const portalDisplayName = getPortalDisplayName(portal.slug, portal.name, dashboardLanguage);
  const [collapsed, setCollapsed] = useState(false);
  const [dark, setDark] = useState(() => localStorage.getItem("theme") === "dark");
  const [profileOpen, setProfileOpen] = useState(false);
  const [notice, setNotice] = useState("");
  const [branding, setBranding] = useState<{ logo: string | null; accent_color: string | null } | null>(null);
  const userId = user?.id;
  useEffect(() => {
    let cancelled = false;
    setNotice("");
    setBranding(null);
    if (userId) void apiRequestLive<{logo: string | null; accent_color: string | null}>("/admin/branding/current/")
      .then(r => { if (!cancelled) setBranding(r.data); }).catch(() => {});
    if (userId) void apiRequestLive<{ notice: string }>("/audit/notice/")
      .then(r => { if (!cancelled) setNotice(r.data.notice); }).catch(() => {});
    return () => { cancelled = true; };
  }, [userId, activeGrantId]);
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
        activeModuleCode={activeModuleCode}
        language={dashboardLanguage}
        collapsed={collapsed}
        onToggleCollapsed={() => setCollapsed((value) => !value)}
      />
      <section className="min-w-0 p-6 space-y-5">
        {branding?.accent_color && <div aria-hidden="true" className="h-0.5 rounded" style={{ backgroundColor: branding.accent_color }} />}
        {notice && <div role="status" className="rounded-lg border border-line bg-surface px-4 py-3 text-sm text-ink">{notice}</div>}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-3">
            {branding?.logo && <img src={branding.logo} alt="" className="h-10 w-10 object-contain" />}
            <div><p className="text-xs font-semibold uppercase tracking-wider text-muted">
              {getCoreText(dashboardLanguage, "workspacePrefix")} / {portalDisplayName.toUpperCase()}
            </p>
            <h1 className="text-2xl font-bold text-ink">
              {activeModuleCode?.toUpperCase() === "TEL"
                ? "Telemedicine"
                : pageTitle ?? getTabDisplayLabel(activeTab, dashboardLanguage)}
            </h1></div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <label className="dashboard-language-control inline-flex h-9 items-center rounded-full border border-line bg-surface px-3 text-xs font-semibold text-ink">
              <span className="sr-only">Language</span>
              <select aria-label="Dashboard language" value={lang} onChange={(event) => setLang(Number(event.target.value))} className="dashboard-language cursor-pointer border-0 bg-transparent pr-5 text-xs font-semibold text-ink outline-none">
                <option value={0}>English</option>
                <option value={1}>తెలుగు</option>
                <option value={2}>हिन्दी</option>
                <option value={3}>اردو</option>
              </select>
            </label>
            <button type="button" aria-label={dark ? "Light mode" : "Dark mode"} title={dark ? "Light mode" : "Dark mode"} onClick={() => setDark((value) => !value)} className="inline-flex h-8 w-8 items-center justify-center rounded-full border border-line bg-surface text-ink hover:bg-canvas">
              {dark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>
            <NotificationBell
              key={String(user?.id || "") + ":" + activeGrantId}
              workspaceSlug={portal.slug}
              departmentId={departmentId}
              onNavigatePath={onNavigatePath}
              language={dashboardLanguage}
            />
            <div className="relative">
              <button type="button" aria-expanded={profileOpen} aria-haspopup="menu" onClick={() => setProfileOpen((value) => !value)} className="inline-flex items-center gap-1.5 rounded-full border border-line bg-surface px-3 py-1 text-xs font-medium text-ink hover:bg-canvas">
                <span className="h-2 w-2 rounded-full bg-success" aria-hidden="true" />
                {userName}
              </button>
              {profileOpen && <div role="menu" className="absolute right-0 z-[100] mt-2 w-56 rounded-xl border border-line bg-surface p-2 shadow-xl" style={{ backgroundColor: "var(--nc-card)" }}>
                <div className="border-b border-line px-3 py-2"><p className="text-sm font-semibold text-ink">{userName}</p><p className="text-xs text-muted">{portalDisplayName}</p></div>
                <a role="menuitem" href="/account/security" className="block px-3 py-2 text-sm text-ink">Account security</a>
                <button type="button" role="menuitem" onClick={() => { void logout(); window.location.assign("/login"); }} className="mt-1 flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-sm text-ink hover:bg-canvas"><LogOut className="h-4 w-4" />Sign out</button>
              </div>}
            </div>
          </div>
        </div>
        {children}
      </section>
    </div>
  );
}
