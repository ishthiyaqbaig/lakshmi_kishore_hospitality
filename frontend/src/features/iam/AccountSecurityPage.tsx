import { useEffect, useState, type FormEvent } from "react";
import { Link, Navigate } from "react-router-dom";
import { ArrowLeft, KeyRound, Mail, ShieldCheck, Smartphone } from "lucide-react";
import "./accountSecurity.css";
import { apiRequest } from "@/lib/api/client";
import { Button } from "@/components/ui/button";
import { useAuth, extractApiErrorMessage } from "./authContextHelpers";

export function AccountSecurityPage() {
  const { user, loading, activeWorkspace } = useAuth();
  const [status, setStatus] = useState<{ enabled: boolean; configured: boolean } | null>(null);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [device, setDevice] = useState<{ device_id: string; secret: string } | null>(null);
  const [codes, setCodes] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [contacts, setContacts] = useState<Record<string, boolean>>({});
  const [channel, setChannel] = useState<"email" | "mobile">("email");
  const [contactPassword, setContactPassword] = useState("");
  const [contactChallenge, setContactChallenge] = useState("");
  const [contactCode, setContactCode] = useState("");
  async function startContact(e: FormEvent) {
    e.preventDefault(); setBusy(true); setError("");
    try {
      const r = await apiRequest<{challenge_id: string}>("/auth/recovery/contact/", {
        method: "POST", body: JSON.stringify({ channel, password: contactPassword }),
      });
      setContactChallenge(r.data.challenge_id); setContactPassword("");
    } catch (e) { setError(extractApiErrorMessage(e)); } finally { setBusy(false); }
  }
  async function verifyContact(e: FormEvent) {
    e.preventDefault(); setBusy(true); setError("");
    try {
      await apiRequest("/auth/recovery/contact/verify/", { method: "POST",
        body: JSON.stringify({ challenge_id: contactChallenge, code: contactCode }) });
      setContactChallenge(""); setContactCode("");
      setContacts((await apiRequest<Record<string, boolean>>("/auth/recovery/contact/")).data);
    } catch (e) { setError(extractApiErrorMessage(e)); } finally { setBusy(false); }
  }
  useEffect(() => {
    if (user) void apiRequest<Record<string, boolean>>("/auth/recovery/contact/")
      .then(r => setContacts(r.data)).catch(e => setError(extractApiErrorMessage(e)));
    if (user) void apiRequest<{enabled: boolean; configured: boolean}>("/auth/mfa/device/")
      .then(r => setStatus(r.data)).catch(e => setError(extractApiErrorMessage(e)));
  }, [user]);
  async function enroll(e: FormEvent) {
    e.preventDefault(); setBusy(true); setError("");
    try {
      const r = await apiRequest<{device_id: string; secret: string}>("/auth/mfa/device/", {
        method: "POST", body: JSON.stringify({ password }),
      });
      setDevice(r.data); setPassword("");
    } catch (e) { setError(extractApiErrorMessage(e)); } finally { setBusy(false); }
  }
  async function verify(e: FormEvent) {
    e.preventDefault(); if (!device) return; setBusy(true); setError("");
    try {
      const r = await apiRequest<{recovery_codes: string[]}>("/auth/mfa/enrollment/verify/", {
        method: "POST", body: JSON.stringify({ device_id: device.device_id, code }),
      });
      setCodes(r.data.recovery_codes); setDevice(null); setCode("");
      setStatus({ enabled: true, configured: true });
    } catch (e) { setError(extractApiErrorMessage(e)); } finally { setBusy(false); }
  }
  async function changePassword(e: FormEvent) {
    e.preventDefault(); setBusy(true); setError("");
    try {
      await apiRequest("/auth/password/change/", {method: "POST", body: JSON.stringify({current_password: currentPassword, new_password: newPassword})});
      setCurrentPassword(""); setNewPassword(""); window.location.assign("/login");
    } catch (e) { setError(extractApiErrorMessage(e)); } finally { setBusy(false); }
  }
  if (loading) return <p>Loading account security...</p>;
  if (!user) return <Navigate to="/login" replace />;
  const workspacePath = activeWorkspace ? "/portal/" + encodeURIComponent(activeWorkspace.slug) : "/login";
  return <main className="account-security">
    <Link to={workspacePath} className="security-back"><ArrowLeft size={16} aria-hidden="true" />
      {activeWorkspace ? "Back to " + activeWorkspace.name : "Back to sign in"}</Link>
    <header className="security-header">
      <span className="security-header-icon"><ShieldCheck size={26} strokeWidth={1.7} aria-hidden="true" /></span>
      <div><p className="security-eyebrow">Identity &amp; access</p><h1>Account security</h1>
        <p className="security-intro">Manage your password, authenticator and recovery channels.</p></div>
    </header>
    {error && <p role="alert" className="security-alert">{error}</p>}
    <div className="security-grid">
      <section className="security-card" aria-labelledby="security-password-title">
        <div className="security-card-heading"><span className="security-icon"><KeyRound size={19} aria-hidden="true" /></span>
          <div><h2 id="security-password-title">Change password</h2><p>Update the password used to sign in.</p></div></div>
        <form onSubmit={changePassword}>
          <label>Current password<input type="password" autoComplete="current-password" required value={currentPassword} onChange={e => setCurrentPassword(e.target.value)} /></label>
          <label>New password<input type="password" autoComplete="new-password" required value={newPassword} onChange={e => setNewPassword(e.target.value)} /></label>
          <p className="security-note">Changing your password signs out all sessions.</p>
          <Button disabled={busy}>Change password</Button>
        </form>
      </section>
      <section className="security-card" aria-labelledby="security-mfa-title">
        <div className="security-card-heading"><span className="security-icon"><Smartphone size={19} aria-hidden="true" /></span>
          <div><h2 id="security-mfa-title">Authenticator</h2><p>Manage multifactor authentication.</p></div></div>
        {status && <p className="security-status">{!status.configured ? "Unavailable" : status.enabled ? "Enabled" : "Not enabled"}</p>}
        {status && !status.configured && <p className="security-note">Authenticator encryption has not been configured.</p>}
        {status?.enabled ? <p className="security-note">Multifactor authentication is enabled.</p> : device ?
          <form onSubmit={verify}>
            <p className="security-note">Add this secret to your authenticator. Keep it private.</p>
            <code className="security-secret">{device.secret}</code>
            <label>Authenticator code<input value={code} onChange={e => setCode(e.target.value)} autoComplete="one-time-code" required /></label>
            <Button disabled={busy}>Verify enrollment</Button>
          </form> :
          <form onSubmit={enroll}>
            <label>Current password<input type="password" value={password} onChange={e => setPassword(e.target.value)} autoComplete="current-password" required /></label>
            <Button disabled={busy || !status?.configured}>Set up authenticator</Button>
          </form>}
        {codes.length > 0 && <div role="status" className="security-recovery-codes"><p>Save these single-use recovery codes securely. They are shown once.</p>
          <pre>{codes.join("\n")}</pre><Button onClick={() => setCodes([])}>Hide codes</Button></div>}
      </section>
      <section className="security-card security-channels" aria-labelledby="security-channels-title">
        <div className="security-card-heading"><span className="security-icon"><Mail size={19} aria-hidden="true" /></span>
          <div><h2 id="security-channels-title">Recovery channels</h2><p>Verify contact methods for account recovery.</p></div></div>
        <div className="security-channel-status">
          <span>Email · {contacts.email ? "Verified" : "Unverified"}</span>
          <span>Mobile · {contacts.mobile ? "Verified" : "Unverified"}</span>
        </div>
        {contactChallenge ? <form onSubmit={verifyContact}>
          <label>Verification code<input value={contactCode} onChange={e => setContactCode(e.target.value)} autoComplete="one-time-code" required /></label>
          <Button disabled={busy}>Verify channel</Button>
        </form> : <form onSubmit={startContact}>
          <label>Channel<select value={channel} onChange={e => setChannel(e.target.value as "email" | "mobile")}>
            <option value="email">Email</option><option value="mobile">Mobile</option></select></label>
          <label>Current password<input type="password" value={contactPassword} onChange={e => setContactPassword(e.target.value)} autoComplete="current-password" required /></label>
          <Button disabled={busy}>Send verification code</Button>
        </form>}
      </section>
    </div>
  </main>;
}
