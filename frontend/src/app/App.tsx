import { BrowserRouter, Navigate, Route, Routes, useLocation, useParams } from "react-router-dom";
import { useEffect } from "react";

import { Topbar } from "@/components/shared/Topbar";
import { AuthProvider } from "@/features/iam/AuthContext";
import { useAuth } from "@/features/iam/authContextHelpers";
import { PortalLogin } from "@/features/iam/PortalLogin";
import { WorkspaceView } from "@/features/iam/WorkspaceView";
import { AccountAccessPage } from "@/features/administration/AccountAccessPage";
import { TariffDetailPage } from "@/features/administration/TariffDetailPage";
import { BreakGlassPage } from "@/features/iam/BreakGlassPage";
import { PhoneBooking } from "@/app/PhoneBooking";
import { PublicCare } from "@/app/PublicCare";
import { PublicQueueDisplay } from "@/features/queue/PublicQueueDisplay";
import { DemoPatientPortal } from "@/features/patients/DemoPatientPortal";
import { PreferencesProvider } from "@/app/preferences";
import { usePreferences } from "@/app/usePreferences";
import type { PreferredLanguage } from "@/features/patients/types";
import { I18nProvider, useI18n } from "@/lib/i18n/translations";
import { ThemeProvider, useTheme } from "@/lib/theme/ThemeProvider";

const footerCopyByLanguage = [
  "NextCare • Lakshmi Kishore Super Speciality Hospital • Fictional demonstration only",
  "నెక్స్ట్‌కేర్ • లక్ష్మీ కిషోర్ సూపర్ స్పెషాలిటీ ఆసుపత్రి • ప్రదర్శన కోసం మాత్రమే",
  "नेक्स्टकेयर • लक्ष्मी किशोर सुपर स्पेशियलिटी अस्पताल • केवल प्रदर्शन के लिए",
  "نیکسٹ کیئر • لکشمی کشور سپر اسپیشلٹی ہسپتال • صرف مظاہرے کے لیے",
];

function RoutedApplication() {
  const { lang, setLang } = usePreferences();
  const { user, logout } = useAuth();
  const { language, setLanguage, t } = useI18n();
  const { preference, setPreference } = useTheme();
  const location = useLocation();
  const preferredLanguage: PreferredLanguage = lang === 1 ? "te" : "en";
  const isPublicRoute = location.pathname === "/" || location.pathname === "/public" || location.pathname === "/queue-display" || location.pathname === "/demo/patient-portal";
  const isWorkspaceRoute = (
    location.pathname === "/portal" ||
    location.pathname.startsWith("/portal/") ||
    location.pathname.startsWith("/workspace/")
  );
  const isLoginRoute = location.pathname === "/login" || location.pathname.startsWith("/login/") || location.pathname === "/staff-login";
  const toggleLanguage = () => {
    const nextLanguage = lang === 0 ? 1 : 0;
    setLang(nextLanguage);
    setLanguage(nextLanguage === 0 ? "en" : "te");
  };
  useEffect(() => {
    if (lang < 2) setLanguage(lang === 1 ? "te" : "en");
  }, [lang, setLanguage]);

  return (
    <div className="min-h-screen bg-canvas text-ink flex flex-col">
      {!isPublicRoute && !isWorkspaceRoute && !isLoginRoute && <Topbar
        language={language}
        onToggleLanguage={toggleLanguage}
        dark={preference === "dark"}
        onToggleTheme={() => setPreference(preference === "dark" ? "light" : "dark")}
        authenticatedUserName={user?.full_name || null}
        onLogout={logout}
      />}
      <Routes>
        <Route path="/" element={<PublicCare />} />
        <Route path="/public" element={<PublicCare />} />
        <Route path="/queue-display" element={<PublicQueueDisplay language={preferredLanguage} />} />
        <Route path="/demo/patient-portal" element={<DemoPatientPortal />} />
        <Route path="/login" element={<PortalLogin />} />
        <Route path="/login/:slug" element={<PortalLogin />} />
        <Route path="/staff-login" element={<PortalLogin />} />
        <Route path="/gateway" element={<Navigate to="/login" replace />} />
        <Route path="/phone-booking" element={<PhoneBooking />} />
        <Route path="/portal/administration/accounts/:userId" element={<AccountAccessPage />} />
        <Route path="/portal/administration/tariffs/:tariffId" element={<TariffDetailPage />} />
        <Route path="/portal/:slug/emergency-access" element={<BreakGlassPage />} />
        <Route path="/portal/:slug/modules/:moduleId" element={<WorkspaceView language={preferredLanguage} />} />
        <Route path="/portal/:slug/modules" element={<WorkspaceView language={preferredLanguage} />} />
        <Route path="/portal/:slug/consultation/:encounterId" element={<WorkspaceView language={preferredLanguage} />} />
        <Route path="/portal/:slug/patients/:patientProfileId" element={<WorkspaceView language={preferredLanguage} />} />
        <Route path="/portal/:slug" element={<WorkspaceView language={preferredLanguage} />} />
        <Route path="/workspace/:slug" element={<LegacyWorkspaceRedirect />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      {!isPublicRoute && <footer className="border-t border-line py-4 text-center text-xs text-muted">{footerCopyByLanguage[lang] ?? t("footerCopy")}</footer>}
    </div>
  );
}

function LegacyWorkspaceRedirect() {
  const { slug } = useParams();
  return <Navigate to={slug ? `/portal/${slug}` : "/login"} replace />;
}

export function App() {
  return (
    <BrowserRouter>
      <PreferencesProvider>
        <I18nProvider>
          <ThemeProvider>
            <AuthProvider>
              <RoutedApplication />
            </AuthProvider>
          </ThemeProvider>
        </I18nProvider>
      </PreferencesProvider>
    </BrowserRouter>
  );
}

export default App;
