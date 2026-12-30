import { useEffect, useState } from "react";
import { usePreferences } from "@/app/usePreferences";

const messages = {
  en: ["Session expiring soon", "Your session will expire shortly.", "Continue session", "Sign out", "Session expired", "Sign in again to continue."],
  te: ["సెషన్ త్వరలో ముగుస్తుంది", "మీ సెషన్ త్వరలో ముగుస్తుంది.", "సెషన్ కొనసాగించండి", "సైన్ అవుట్", "సెషన్ ముగిసింది", "కొనసాగించడానికి మళ్లీ సైన్ ఇన్ చేయండి."],
  hi: ["सत्र जल्द समाप्त होगा", "आपका सत्र जल्द समाप्त होगा।", "सत्र जारी रखें", "साइन आउट", "सत्र समाप्त", "जारी रखने के लिए फिर साइन इन करें।"],
  ur: ["سیشن جلد ختم ہوگا", "آپ کا سیشن جلد ختم ہوگا۔", "سیشن جاری رکھیں", "سائن آؤٹ", "سیشن ختم ہوگیا", "جاری رکھنے کے لیے دوبارہ سائن ان کریں۔"],
};
export function SessionExpiryNotice({ deadline, onContinue, onSignOut }: {
  deadline: string; onContinue: () => Promise<void>; onSignOut: () => Promise<void>;
}) {
  const { lang } = usePreferences();
  const t = [messages.en, messages.te, messages.hi, messages.ur][lang] ?? messages.en;
  const [now, setNow] = useState(Date.now);
  const [error, setError] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    const update = () => setNow(Date.now());
    document.addEventListener("visibilitychange", update);
    return () => { window.clearInterval(timer); document.removeEventListener("visibilitychange", update); };
  }, []);
  const remaining = Date.parse(deadline) - now;
  if (!Number.isFinite(remaining) || remaining > 60000) return null;
  const expired = remaining <= 0;
  return <aside role="alert" className="fixed bottom-4 right-4 z-50 max-w-sm rounded-xl border border-line bg-surface p-4 text-ink shadow-lg">
    <h2 className="font-semibold">{expired ? t[4] : t[0]}</h2>
    <p className="mt-1 text-sm">{expired ? t[5] : t[1] + " " + Math.ceil(remaining / 1000) + "s"}</p>
    {error && <p className="mt-2 text-sm text-red-600">{t[5]}</p>}
    <div className="mt-3 flex gap-2">
      {!expired && <button disabled={busy} className="rounded-lg bg-teal-700 px-3 py-2 text-white" onClick={async () => {
        setBusy(true); setError(false);
        try { await onContinue(); } catch { setError(true); } finally { setBusy(false); }
      }}>{t[2]}</button>}
      <button className="rounded-lg border border-line px-3 py-2" onClick={() => void onSignOut().catch(() => {})}>{t[3]}</button>
    </div>
  </aside>;
}
