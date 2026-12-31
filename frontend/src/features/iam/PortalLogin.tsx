import { useEffect, useMemo, useState, type FormEvent } from "react";
import {
  Link,
  Navigate,
  useLocation,
  useNavigate,
  useParams,
} from "react-router-dom";
import { Eye, EyeOff } from "lucide-react";

import { usePreferences } from "@/app/usePreferences";
import { extractApiErrorMessage, useAuth } from "./authContextHelpers";
import { findPortalBySlug } from "./portals";
import { apiRequest, apiRequestLive } from "@/lib/api/client";

const roleLabelByIdentifier: Record<string, string> = {
  "doctor@gmail": "Doctor login",
  "nurse@gmail": "Nursing login",
  "reception@gmail": "Reception login",
  "pharmacist@gmail": "Pharmacy login",
  "labtech@gmail": "Laboratory login",
  "labapprover@gmail": "Laboratory approver login",
  "radiologist@gmail": "Radiology login",
  "bloodbank@gmail": "Blood Bank login",
  "insurance@gmail": "Insurance login",
  "billing@gmail": "Billing login",
  "accountant@gmail": "Finance login",
  "hr@gmail": "HR login",
  "inventory@gmail": "Inventory login",
  "patient@gmail": "Patient login",
  "admin@gmail": "Administration login",
  "director@gmail": "Director login",
  "auditor@gmail": "Auditor login",
  "itadmin@gmail": "IT administration login",
};
// Fixed-OTP registration is an explicitly enabled local demonstration only.
// It is excluded from normal development and production login flows.
function isDemoAuthFlowsEnabled() {
  return import.meta.env.DEV && import.meta.env.VITE_ENABLE_DEMO_AUTH_FLOWS === "true";
}

const loginCopy = [
  {
    back: "← Back to",
    secure: "Secure hospital login",
    login: "Login",
    intro: "Enter your hospital account details.",
    email: "Email or username",
    password: "Password",
    hint: "Use your email or mobile number to recover access with a one-time password.",
    forgot: "Forgot password?",
    create: "Create account",
    enrollmentGuidanceTitle: "Patient account enrollment",
    enrollmentGuidance: "Patient account activation requires identity verification through the hospital. Please contact the hospital registration desk to complete enrollment. Once your identity and account link are verified, you can sign in here.",
    close: "Close",
    mobile: "Mobile number",
    emailAddress: "Email address",
    continue: "Continue to OTP →",
    recover: "Recover access",
    choose: "Choose how you’d like to receive a one-time password.",
  },
  {
    back: "← తిరిగి వెళ్ళండి",
    secure: "సురక్షిత ఆసుపత్రి లాగిన్",
    login: "లాగిన్",
    intro: "మీ ఆసుపత్రి ఖాతా వివరాలను నమోదు చేయండి.",
    email: "ఇమెయిల్ లేదా వినియోగదారు పేరు",
    password: "పాస్‌వర్డ్",
    hint: "OTP ద్వారా ప్రాప్యతను తిరిగి పొందడానికి మీ ఇమెయిల్ లేదా మొబైల్ నంబర్ ఉపయోగించండి.",
    forgot: "పాస్‌వర్డ్ మర్చిపోయారా?",
    create: "ఖాతా సృష్టించండి",
    enrollmentGuidanceTitle: "పేషెంట్ ఖాతా నమోదు",
    enrollmentGuidance: "పేషెంట్ ఖాతా సక్రియం చేయడానికి ఆసుపత్రి ద్వారా గుర్తింపు ధృవీకరణ అవసరం. నమోదు పూర్తి చేయడానికి ఆసుపత్రి రిజిస్ట్రేషన్ డెస్క్‌ను సంప్రదించండి. మీ గుర్తింపు మరియు ఖాతా లింక్ ధృవీకరించిన తర్వాత ఇక్కడ సైన్ ఇన్ చేయవచ్చు.",
    close: "మూసివేయి",
    mobile: "మొబైల్ నంబర్",
    emailAddress: "ఇమెయిల్ చిరునామా",
    continue: "OTPకి కొనసాగండి →",
    recover: "ప్రాప్యతను తిరిగి పొందండి",
    choose: "OTPను ఎలా స్వీకరించాలనుకుంటున్నారో ఎంచుకోండి.",
  },
  {
    back: "← वापस जाएँ",
    secure: "सुरक्षित अस्पताल लॉगिन",
    login: "लॉगिन",
    intro: "अपने अस्पताल खाते का विवरण दर्ज करें।",
    email: "ईमेल या उपयोगकर्ता नाम",
    password: "पासवर्ड",
    hint: "OTP से पहुँच वापस पाने के लिए अपना ईमेल या मोबाइल नंबर इस्तेमाल करें।",
    forgot: "पासवर्ड भूल गए?",
    create: "खाता बनाएँ",
    enrollmentGuidanceTitle: "मरीज़ खाते का नामांकन",
    enrollmentGuidance: "मरीज़ खाते को सक्रिय करने के लिए अस्पताल द्वारा पहचान की पुष्टि आवश्यक है। नामांकन पूरा करने के लिए अस्पताल के पंजीकरण डेस्क से संपर्क करें। पहचान और खाते का लिंक सत्यापित होने के बाद आप यहाँ साइन इन कर सकते हैं।",
    close: "बंद करें",
    mobile: "मोबाइल नंबर",
    emailAddress: "ईमेल पता",
    continue: "OTP पर जारी रखें →",
    recover: "पहुँच वापस पाएँ",
    choose: "चुनें कि आप OTP कैसे पाना चाहते हैं।",
  },
  {
    back: "← واپس جائیں",
    secure: "محفوظ ہسپتال لاگ اِن",
    login: "لاگ اِن",
    intro: "اپنے ہسپتال اکاؤنٹ کی تفصیلات درج کریں۔",
    email: "ای میل یا صارف نام",
    password: "پاس ورڈ",
    hint: "OTP کے ذریعے رسائی بحال کرنے کے لیے اپنا ای میل یا موبائل نمبر استعمال کریں۔",
    forgot: "پاس ورڈ بھول گئے؟",
    create: "اکاؤنٹ بنائیں",
    enrollmentGuidanceTitle: "مریض کے اکاؤنٹ کا اندراج",
    enrollmentGuidance: "مریض کا اکاؤنٹ فعال کرنے کے لیے ہسپتال کے ذریعے شناخت کی تصدیق ضروری ہے۔ اندراج مکمل کرنے کے لیے ہسپتال کے رجسٹریشن ڈیسک سے رابطہ کریں۔ شناخت اور اکاؤنٹ کا تعلق تصدیق ہونے کے بعد آپ یہاں سائن اِن کر سکتے ہیں۔",
    close: "بند کریں",
    mobile: "موبائل نمبر",
    emailAddress: "ای میل پتہ",
    continue: "OTP کے لیے جاری رکھیں ←",
    recover: "رسائی بحال کریں",
    choose: "منتخب کریں کہ آپ OTP کیسے وصول کرنا چاہتے ہیں۔",
  },
];


const modalCopy = [
  {
    email: "Email",
    mobile: "Mobile",
    fullName: "Full name",
    create: "Create your patient account",
    enterOtp: "Enter your OTP",
    accountHelp:
      "Enter your details and we’ll verify your mobile number before creating your account.",
    validEmail: "Enter a valid email address.",
    validMobile: "Enter a valid 10-digit mobile number.",
    validRegistration: "Enter your name and a valid 10-digit mobile number.",
    otpLabel: "One-time password",
    verify: "Verify OTP →",
    different: "Use a different detail",
  },
  {
    email: "ఇమెయిల్",
    mobile: "మొబైల్",
    fullName: "పూర్తి పేరు",
    create: "మీ పేషెంట్ ఖాతాను సృష్టించండి",
    enterOtp: "మీ OTP నమోదు చేయండి",
    accountHelp:
      "మీ వివరాలను నమోదు చేయండి. ఖాతా సృష్టించే ముందు మేము మీ మొబైల్ నంబర్‌ను ధృవీకరిస్తాము.",
    validEmail: "చెల్లుబాటు అయ్యే ఇమెయిల్ చిరునామాను నమోదు చేయండి.",
    validMobile: "చెల్లుబాటు అయ్యే 10 అంకెల మొబైల్ నంబర్‌ను నమోదు చేయండి.",
    validRegistration: "మీ పేరు మరియు చెల్లుబాటు అయ్యే 10 అంకెల మొబైల్ నంబర్‌ను నమోదు చేయండి.",
    otpLabel: "వన్-టైమ్ పాస్‌వర్డ్",
    verify: "OTPను ధృవీకరించండి →",
    different: "వేరొక వివరాన్ని ఉపయోగించండి",
  },
  {
    email: "ईमेल",
    mobile: "मोबाइल",
    fullName: "पूरा नाम",
    create: "अपना मरीज खाता बनाएँ",
    enterOtp: "अपना OTP दर्ज करें",
    accountHelp:
      "अपना विवरण दर्ज करें। खाता बनाने से पहले हम आपके मोबाइल नंबर की पुष्टि करेंगे।",
    validEmail: "मान्य ईमेल पता दर्ज करें।",
    validMobile: "मान्य 10-अंकों का मोबाइल नंबर दर्ज करें।",
    validRegistration: "अपना नाम और मान्य 10-अंकों का मोबाइल नंबर दर्ज करें।",
    otpLabel: "वन-टाइम पासवर्ड",
    verify: "OTP सत्यापित करें →",
    different: "अलग विवरण इस्तेमाल करें",
  },
  {
    email: "ای میل",
    mobile: "موبائل",
    fullName: "پورا نام",
    create: "اپنا مریض اکاؤنٹ بنائیں",
    enterOtp: "اپنا OTP درج کریں",
    accountHelp:
      "اپنی تفصیلات درج کریں۔ اکاؤنٹ بنانے سے پہلے ہم آپ کے موبائل نمبر کی تصدیق کریں گے۔",
    validEmail: "درست ای میل پتہ درج کریں۔",
    validMobile: "درست 10 ہندسوں کا موبائل نمبر درج کریں۔",
    validRegistration: "اپنا نام اور درست 10 ہندسوں کا موبائل نمبر درج کریں۔",
    otpLabel: "ون ٹائم پاس ورڈ",
    verify: "OTP کی تصدیق کریں ←",
    different: "مختلف تفصیل استعمال کریں",
  },
];

export function PortalLogin() {
  const { slug } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const { loading, user, activeWorkspace, grants, loginToPortal, unifiedLogin, refreshSession } = useAuth();
  const { lang, dark, controls } = usePreferences();
  const copy = loginCopy[lang];
  const modal = modalCopy[lang];
  const demoAuthFlowsEnabled = isDemoAuthFlowsEnabled();
  const portal = findPortalBySlug(slug);
  const isUnifiedLogin = !slug;
  const isPatientBookingLogin = location.pathname === "/login/patient";
  const showsPatientAccountEntry =
    (isUnifiedLogin && location.pathname === "/login") || isPatientBookingLogin;
  // The fixed-OTP account creation path is available only when the explicitly
  // enabled local demonstration flow is active. Production keeps the existing
  // form visible but does not send OTPs or create accounts.
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [mfaRequired, setMfaRequired] = useState(false);
  const [mfaCode, setMfaCode] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [recoveryOpen, setRecoveryOpen] = useState(false);
  const [recoveryChannel, setRecoveryChannel] = useState<"email" | "mobile">(
    "email",
  );
  const [accountOpen, setAccountOpen] = useState(false);
  const [activationOpen, setActivationOpen] = useState(false);
  const [activationCredential, setActivationCredential] = useState("");
  const [activationPassword, setActivationPassword] = useState("");
  const [recoveryValue, setRecoveryValue] = useState("");
  const [registrationName, setRegistrationName] = useState("");
  const [registrationPhone, setRegistrationPhone] = useState("");
  const [registrationPassword, setRegistrationPassword] = useState("");
  const [enrollmentChallengeId, setEnrollmentChallengeId] = useState("");
  const [resendSeconds, setResendSeconds] = useState(0);
  const [enrollmentSubmitting, setEnrollmentSubmitting] = useState(false);
  const [accountCreatedNotice, setAccountCreatedNotice] = useState(() => {
    const state = location.state as { patientEnrollmentNotice?: string } | null;
    return state?.patientEnrollmentNotice ?? "";
  });
  const [otpStage, setOtpStage] = useState<"details" | "verify" | "password">("details");
  const [otpCode, setOtpCode] = useState("");
  const [otpError, setOtpError] = useState("");
  const [otpSuccess, setOtpSuccess] = useState("");
  const [recoveryChallengeId, setRecoveryChallengeId] = useState("");
  const [resetProof, setResetProof] = useState("");
  const [newPassword, setNewPassword] = useState("");

  useEffect(() => {
    if (!accountOpen || otpStage !== "verify" || resendSeconds <= 0) return;
    const timer = window.setTimeout(() => setResendSeconds((seconds) => Math.max(0, seconds - 1)), 1000);
    return () => window.clearTimeout(timer);
  }, [accountOpen, otpStage, resendSeconds]);

  useEffect(() => {
    const query = new URLSearchParams(location.search);
    const challengeId = query.get("recovery_challenge");
    const code = query.get("code");
    if (challengeId && code) {
      setRecoveryChallengeId(challengeId);
      setOtpCode(code);
      setRecoveryOpen(true);
      setOtpStage("verify");
    }
  }, [location.search]);

  const audienceLabel = useMemo(() => {
    if (!isUnifiedLogin) return `${portal?.name ?? "Hospital"} login`;
    const normalized = identifier
      .trim()
      .toLowerCase()
      .replace(/@gmail\.com$/, "@gmail");
    return roleLabelByIdentifier[normalized] ?? copy.secure;
  }, [copy.secure, identifier, isUnifiedLogin, portal?.name]);

  if (slug && !portal) return <Navigate to="/login" replace />;
  if (portal && !portal.requiresGrant) return <Navigate to="/public" replace />;
  // Session identity and grants arrive in separate requests. Wait for both
  // before redirecting, otherwise WorkspaceView sends us straight back here.
  if (portal && !loading && user && activeWorkspace?.slug === portal.slug
    && grants.some(grant => grant.workspace_slug === portal.slug && grant.grant_id === activeWorkspace.grant_id))
    return <Navigate to={`/portal/${portal.slug}`} replace />;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setErrorMsg(null);
    if (mfaRequired) {
      setSubmitting(true);
      try {
        const response = await apiRequest<{ active_workspace: { slug: string } }>("/auth/mfa/login/", {
          method: "POST", body: JSON.stringify({ code: mfaCode }),
        });
        await refreshSession();
        navigate("/portal/" + response.data.active_workspace.slug);
      } catch (error) { setErrorMsg(extractApiErrorMessage(error)); }
      finally { setSubmitting(false); }
      return;
    }
    if (!identifier.trim() || !password) {
      setErrorMsg("Enter your email or username and password.");
      return;
    }
    setSubmitting(true);
    try {
      if (isUnifiedLogin) {
        const workspace = await unifiedLogin({
          identifier: identifier.trim(),
          password,
          ...(location.pathname === "/staff-login"
            ? { audience: "staff" as const }
            : {}),
        });
        navigate(`/portal/${workspace.slug}`);
      } else {
        const workspace = await loginToPortal({
          username: identifier.trim(),
          password,
          workspace_slug: portal!.slug,
        });
        navigate(`/portal/${workspace.slug}`);
      }
    } catch (error) {
      if ((error as { error?: { code?: string } })?.error?.code === "MFA_REQUIRED") {
        setMfaRequired(true);
        setPassword("");
      } else setErrorMsg(extractApiErrorMessage(error));
    } finally {
      setSubmitting(false);
    }
  };

  const digitsOnly = (value: string) => value.replace(/\D/g, "").slice(0, 10);
  const closeModal = () => {
    setRecoveryOpen(false);
    setAccountOpen(false);
    setActivationOpen(false);
    setOtpStage("details");
    setOtpCode("");
    setOtpError("");
    setOtpSuccess("");
    setRecoveryChallengeId("");
    setResetProof("");
    setNewPassword("");
    setRegistrationPassword("");
    setActivationCredential("");
    setActivationPassword("");
    setEnrollmentChallengeId("");
    setResendSeconds(0);
  };
  const activatePatientPortalAccount = async (event: FormEvent) => {
    event.preventDefault();
    if (activationCredential.trim().length < 32 || activationPassword.length < 15) {
      setOtpError(activationCredential.trim().length < 32
        ? "Enter the one-time activation credential provided by Reception."
        : "Choose a password or passphrase of at least 15 characters.");
      return;
    }
    setEnrollmentSubmitting(true);
    setOtpError("");
    try {
      await bootstrapEnrollmentCsrf();
      const response = await apiRequestLive<{ activated: boolean; username: string }>(
        "/auth/patient/enrollment/activate/",
        {
          method: "POST",
          body: JSON.stringify({
            activation_credential: activationCredential.trim(),
            password: activationPassword,
          }),
        },
      );
      setIdentifier(response.data.username);
      setPassword("");
      setAccountCreatedNotice("Patient Portal activated. Sign in with the username provided by Reception and your new password.");
      setActivationCredential("");
      setActivationPassword("");
      setActivationOpen(false);
      setOtpStage("details");
    } catch (error) {
      setOtpError(extractApiErrorMessage(error));
    } finally {
      setEnrollmentSubmitting(false);
    }
  };
  const bootstrapEnrollmentCsrf = async () => {
    await apiRequestLive<{ csrf_token: string }>("/auth/csrf/");
  };
  const beginOtp = async (event: FormEvent) => {
    event.preventDefault();
    const validEmail = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(recoveryValue);
    const validPhone = /^[6-9]\d{9}$/.test(recoveryValue);
    const validRegistration =
      registrationName.trim().length >= 2 &&
      /^[6-9]\d{9}$/.test(registrationPhone);
    if (
      accountOpen
        ? !validRegistration
        : recoveryChannel === "email"
          ? !validEmail
          : !validPhone
    ) {
      setOtpError(
        accountOpen
          ? modal.validRegistration
          : recoveryChannel === "email"
            ? modal.validEmail
            : modal.validMobile,
      );
      return;
    }
    setOtpError("");
    setOtpSuccess("");
    if (accountOpen) {
      setEnrollmentSubmitting(true);
      try {
        await bootstrapEnrollmentCsrf();
        const response = await apiRequestLive<{ accepted: boolean; challenge_id: string; message: string }>(
          "/auth/patient/enrollment/otp/request/",
          { method: "POST", body: JSON.stringify({ phone: registrationPhone }) },
        );
        if (!response.data.accepted) {
          setOtpError("Patient enrollment verification is unavailable. Please contact the hospital registration desk.");
          return;
        }
        setEnrollmentChallengeId(response.data.challenge_id);
        setOtpCode("");
        setResendSeconds(30);
        setOtpStage("verify");
        setOtpSuccess(response.data.message);
      } catch (error) {
        setOtpError(extractApiErrorMessage(error));
      } finally {
        setEnrollmentSubmitting(false);
      }
      return;
    }
    try {
      const response = await apiRequest<{
        accepted: boolean;
        challenge_id: string;
      }>("/auth/password/reset/request/", {
        method: "POST",
        body: JSON.stringify({
          identifier: recoveryValue.trim(),
          channel: recoveryChannel,
        }),
      });
      setRecoveryChallengeId(response.data.challenge_id);
      setOtpStage("verify");
      setOtpSuccess(
        "If the account is eligible, recovery instructions have been sent.",
      );
    } catch (error) {
      setOtpError(extractApiErrorMessage(error));
    }
  };
  const validateOtp = async (event: FormEvent) => {
    event.preventDefault();
    if (accountOpen) {
      setEnrollmentSubmitting(true);
      try {
        await apiRequestLive<{ challenge_id: string; verified: boolean }>(
          "/auth/patient/enrollment/otp/verify/",
          {
            method: "POST",
            body: JSON.stringify({
              challenge_id: enrollmentChallengeId,
              phone: registrationPhone,
              otp: otpCode,
            }),
          },
        );
        setOtpError("");
        setOtpSuccess("");
        setOtpStage("password");
      } catch (error) {
        setOtpSuccess("");
        setOtpError(extractApiErrorMessage(error));
      } finally {
        setEnrollmentSubmitting(false);
      }
      return;
    }
    try {
      const response = await apiRequest<{ reset_proof: string }>(
        "/auth/password/reset/verify/",
        {
          method: "POST",
          body: JSON.stringify({
            challenge_id: recoveryChallengeId,
            code: otpCode,
          }),
        },
      );
      setResetProof(response.data.reset_proof);
      setOtpError("");
      setOtpStage("password");
    } catch (error) {
      setOtpSuccess("");
      setOtpError(extractApiErrorMessage(error));
    }
  };

  const completePatientEnrollment = async (event: FormEvent) => {
    event.preventDefault();
    const fullName = registrationName.trim().split(/\s+/);
    if (fullName[0].length < 2 || registrationPassword.length < 15) {
      setOtpError(fullName[0].length < 2
        ? "Enter your full name."
        : "Choose a password or passphrase of at least 15 characters.");
      return;
    }
    setEnrollmentSubmitting(true);
    try {
      const response = await apiRequestLive<{
        user_id: string;
        username: string;
        enrollment_status: "restricted";
        workspace_slug: "patient";
      }>("/auth/patient/enrollment/complete/", {
        method: "POST",
        body: JSON.stringify({
          challenge_id: enrollmentChallengeId,
          phone: registrationPhone,
          otp: otpCode,
          first_name: fullName[0],
          last_name: fullName.slice(1).join(" "),
          password: registrationPassword,
        }),
      });
      setAccountOpen(false);
      setIdentifier(response.data.username);
      setPassword("");
      setRegistrationPassword("");
      setAccountCreatedNotice("Account created. Sign in with your mobile number and chosen password.");
      setEnrollmentChallengeId("");
      setOtpCode("");
      setOtpStage("details");
      navigate("/login", {
        replace: true,
        state: { patientEnrollmentNotice: "Account created. Sign in with your mobile number and chosen password." },
      });
    } catch (error) {
      setOtpError(extractApiErrorMessage(error));
    } finally {
      setEnrollmentSubmitting(false);
    }
  };

  const completePasswordReset = async (event: FormEvent) => {
    event.preventDefault();
    if (newPassword.length < 15) {
      setOtpError("Use a password or passphrase of at least 15 characters.");
      return;
    }
    try {
      await apiRequest("/auth/password/reset/confirm/", {
        method: "POST",
        body: JSON.stringify({
          challenge_id: recoveryChallengeId,
          reset_proof: resetProof,
          new_password: newPassword,
        }),
      });
      setOtpError("");
      setOtpSuccess("Password updated. Sign in with your new password.");
      setRecoveryOpen(false);
    } catch (error) {
      setOtpError(extractApiErrorMessage(error));
    }
  };

  return (
    <main className={`auth-login ${dark ? "" : "auth-login--light"}`}>
      <div>
        <header className="auth-login__header">
          <Link to="/">{copy.back}</Link>
          {controls}
        </header>
        <section className="mt-10 grid overflow-hidden rounded-[24px] border border-[#20394d] bg-[#142938] shadow-2xl shadow-black/25 md:mt-14 md:grid-cols-2">
          <aside className="flex min-h-[610px] flex-col bg-[#21425e] px-10 py-16 sm:px-20">
            <div className="flex items-center gap-4 text-xl font-extrabold text-[#f3f8fc]">
              <span className="text-4xl text-[#a6ece8]">✚</span> NextCare
            </div>
            <div className="my-auto">
              <span className="inline-flex rounded-md bg-[#40617b] px-3 py-1.5 text-xs font-extrabold uppercase tracking-[0.12em] text-[#a6ece8]">
                One account. Connected care
              </span>
              <h1 className="mt-8 max-w-md text-5xl font-black leading-[1.06] tracking-[-0.045em] text-white sm:text-6xl">
                Your care.
                <br />
                One trusted platform.
              </h1>
              <p className="mt-6 max-w-sm text-lg leading-9 text-[#f3f8fc]">
                Your email or username determines your authorised dashboard.
              </p>
            </div>
            <div className="space-y-3 text-sm font-medium text-[#f3f8fc]">
              <p>Protected health information</p>
              <p>Role-based permissions</p>
            </div>
          </aside>
          <section className="flex min-h-[610px] items-center px-10 py-14 sm:px-20">
            <form
              className="w-full max-w-md space-y-6"
              noValidate
              onSubmit={submit}
            >
              <div>
                <span className="inline-flex rounded-md border border-[#1d94ff] bg-[#21425e] px-3 py-1 text-sm font-bold text-[#b8e9ff]">
                  {audienceLabel}
                </span>
                <h2 className="mt-5 text-5xl font-black tracking-[-0.04em] text-[#d4eaff]">
                  {copy.login}
                </h2>
                <p className="mt-4 text-lg text-[#c8deef]">{copy.intro}</p>
              </div>
              {showsPatientAccountEntry && (
                <section
                  className="rounded-lg border border-[#56cbd0]/60 bg-[#21425e]/70 p-4"
                  aria-label="New patient registration"
                >
                  <p className="font-extrabold text-white">
                    {isPatientBookingLogin
                      ? "New patient?"
                      : "New to NextCare?"}
                  </p>
                  <p className="mt-1 text-sm leading-6 text-[#c8deef]">
                    {isPatientBookingLogin
                      ? "Create your patient account first, then continue to book with your selected doctor."
                      : "Create your patient account to book appointments and manage your care."}
                  </p>
                  <button
                    type="button"
                    className="mt-3 font-extrabold text-[#7ce4e7] underline underline-offset-4 hover:text-white"
                    onClick={() => {
                      setAccountOpen(true);
                      setRecoveryOpen(false);
                      setOtpStage("details");
                      setOtpCode("");
                      setOtpError("");
                      setOtpSuccess("");
                    }}
                  >
                    {copy.create}
                  </button>
                  <button
                    type="button"
                    className="mt-3 ml-4 font-extrabold text-[#7ce4e7] underline underline-offset-4 hover:text-white"
                    onClick={() => {
                      setActivationOpen(true);
                      setRecoveryOpen(false);
                      setAccountOpen(false);
                      setOtpStage("details");
                      setOtpError("");
                      setOtpSuccess("");
                    }}
                  >
                    Activate an existing Patient Portal account
                  </button>
                </section>
              )}
              {mfaRequired ? <label className="block text-sm font-extrabold text-[#d4eaff]">Authenticator or recovery code
                <input autoComplete="one-time-code" value={mfaCode} onChange={(e) => setMfaCode(e.target.value)} className="mt-2 w-full rounded-lg border border-[#a8c1d4] bg-transparent px-4 py-3 text-white" />
              </label> : <>
              <label className="block text-sm font-extrabold text-[#d4eaff]">
                {copy.email}
                <input
                  type="text"
                  autoComplete="username"
                  value={identifier}
                  onChange={(event) => setIdentifier(event.target.value)}
                  className="mt-2 w-full rounded-lg border border-[#a8c1d4] bg-transparent px-4 py-3 text-base text-white outline-none focus:border-[#56cbd0]"
                />
              </label>
              <label className="block text-sm font-extrabold text-[#d4eaff]">
                {copy.password}
                <span className="relative mt-2 block">
                  <input
                    type={showPassword ? "text" : "password"}
                    autoComplete="current-password"
                    value={password}
                    onChange={(event) => setPassword(event.target.value)}
                    className="w-full rounded-lg border border-[#a8c1d4] bg-transparent px-4 py-3 pr-12 text-base text-white outline-none focus:border-[#56cbd0]"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((shown) => !shown)}
                    aria-label={
                      showPassword ? "Hide password" : "Show password"
                    }
                    className="absolute inset-y-0 right-0 flex items-center px-4 text-[#b8e9ff] hover:text-white"
                  >
                    {showPassword ? (
                      <EyeOff className="h-5 w-5" />
                    ) : (
                      <Eye className="h-5 w-5" />
                    )}
                  </button>
                </span>
              </label>
              </>}
              {errorMsg ? (
                <p role="alert" className="auth-login__error">
                  {errorMsg}
                </p>
              ) : isUnifiedLogin ? (
                <p className="auth-login__hint">
                  <span aria-hidden="true">i</span>
                  {copy.hint}
                </p>
              ) : null}
              {accountCreatedNotice && (
                <p role="status" className="auth-modal__success">{accountCreatedNotice}</p>
              )}
              <button
                type="submit"
                disabled={submitting}
                className="flex w-full items-center justify-center gap-4 rounded-lg bg-[#398b90] px-4 py-4 text-xl font-extrabold text-white transition hover:bg-[#45a0a5] disabled:opacity-60"
              >
                {submitting ? "Logging in..." : mfaRequired ? "Verify and log in" : copy.login}
                <span className="rounded-full bg-white/15 px-3 py-0.5">→</span>
              </button>
              <div className="flex justify-between text-sm font-extrabold text-[#3ca2a7]">
                <button
                  type="button"
                  onClick={() => {
                    setRecoveryOpen(true);
                    setAccountOpen(false);
                    setOtpStage("details");
                    setOtpError("");
                    setOtpSuccess("");
                  }}
                >
                  {copy.forgot}
                </button>
                {!showsPatientAccountEntry && demoAuthFlowsEnabled && (
                  <button
                    type="button"
                    onClick={() => {
                      setAccountOpen(true);
                      setRecoveryOpen(false);
                      setOtpStage("details");
                      setOtpError("");
                      setOtpSuccess("");
                    }}
                  >
                    {copy.create}
                  </button>
                )}
              </div>
            </form>
          </section>
        </section>
        {(recoveryOpen || accountOpen || activationOpen) && (
          <div
            className="auth-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="otp-modal-title"
          >
            <div className="auth-modal__backdrop" onClick={closeModal} />
            <section className="auth-modal__content" aria-live="polite">
              <button
                className="auth-modal__close"
                type="button"
                onClick={closeModal}
                aria-label="Close"
              >
                ×
              </button>
              <span className="auth-modal__eyebrow">SECURE PATIENT ACCESS</span>
              <h3 id="otp-modal-title">
                {activationOpen
                  ? "Activate Patient Portal account"
                  : accountOpen
                  ? modal.create
                  : otpStage === "verify"
                    ? modal.enterOtp
                    : otpStage === "password"
                      ? "Choose a new password"
                      : copy.recover}
              </h3>
              {activationOpen ? (
                <form onSubmit={activatePatientPortalAccount} noValidate>
                  <p>Enter the one-time credential provided to you by Reception and choose a password. The credential is single-use and expires.</p>
                  <label>
                    One-time activation credential
                    <input
                      value={activationCredential}
                      onChange={(event) => setActivationCredential(event.target.value)}
                      autoComplete="one-time-code"
                      minLength={32}
                      maxLength={128}
                    />
                  </label>
                  <label>
                    Choose password
                    <input
                      type="password"
                      value={activationPassword}
                      onChange={(event) => setActivationPassword(event.target.value)}
                      minLength={15}
                      maxLength={128}
                      autoComplete="new-password"
                    />
                  </label>
                  {otpError && <p className="auth-modal__error" role="alert">{otpError}</p>}
                  <button className="auth-modal__submit" type="submit" disabled={enrollmentSubmitting}>
                    {enrollmentSubmitting ? "Activating..." : "Activate account"}
                  </button>
                </form>
              ) : otpStage === "details" ? (
                  <form onSubmit={beginOtp} noValidate>
                  {accountOpen ? (
                    <>
                      <p>{modal.accountHelp}</p>
                      <label>
                        {modal.fullName}
                        <input
                          value={registrationName}
                          onChange={(event) =>
                            setRegistrationName(event.target.value)
                          }
                          autoComplete="name"
                        />
                      </label>
                      <label>
                        {copy.mobile}
                        <input
                          value={registrationPhone}
                          onChange={(event) =>
                            setRegistrationPhone(digitsOnly(event.target.value))
                          }
                          inputMode="numeric"
                          pattern="[6-9][0-9]{9}"
                          maxLength={10}
                          placeholder="10-digit mobile number"
                          autoComplete="tel-national"
                        />
                      </label>
                    </>
                  ) : (
                    <>
                      <p>{copy.choose}</p>
                      <div className="auth-modal__choices">
                        <button
                          type="button"
                          className={
                            recoveryChannel === "email" ? "active" : ""
                          }
                          onClick={() => {
                            setRecoveryChannel("email");
                            setRecoveryValue("");
                          }}
                        >
                          {modal.email}
                        </button>
                        <button
                          type="button"
                          className={
                            recoveryChannel === "mobile" ? "active" : ""
                          }
                          onClick={() => {
                            setRecoveryChannel("mobile");
                            setRecoveryValue("");
                          }}
                        >
                          {modal.mobile}
                        </button>
                      </div>
                      <label>
                        {recoveryChannel === "email"
                          ? copy.emailAddress
                          : copy.mobile}
                        <input
                          type={recoveryChannel === "email" ? "email" : "tel"}
                          value={recoveryValue}
                          onChange={(event) =>
                            setRecoveryValue(
                              recoveryChannel === "mobile"
                                ? digitsOnly(event.target.value)
                                : event.target.value,
                            )
                          }
                          inputMode={
                            recoveryChannel === "mobile" ? "numeric" : "email"
                          }
                          pattern={
                            recoveryChannel === "mobile"
                              ? "[6-9][0-9]{9}"
                              : undefined
                          }
                          maxLength={
                            recoveryChannel === "mobile" ? 10 : undefined
                          }
                          autoComplete={
                            recoveryChannel === "email"
                              ? "email"
                              : "tel-national"
                          }
                        />
                      </label>
                    </>
                  )}
                  {otpError && (
                    <p className="auth-modal__error" role="alert">
                      {otpError}
                    </p>
                  )}
                  <button className="auth-modal__submit" type="submit" disabled={accountOpen && enrollmentSubmitting}>
                    {accountOpen && enrollmentSubmitting ? "Requesting..." : copy.continue}
                  </button>
                  </form>
              ) : otpStage === "verify" ? (
                <form onSubmit={validateOtp} noValidate>
                  <p>
                    {accountOpen || recoveryChannel === "mobile"
                      ? "Enter the six-digit code sent to your registered mobile number."
                      : "Open the emailed link or enter the recovery code from that message."}
                  </p>
                  <label>
                    {modal.otpLabel}
                    <input
                      value={otpCode}
                      onChange={(event) =>
                        setOtpCode(
                          accountOpen || recoveryChannel === "mobile"
                            ? event.target.value.replace(/\D/g, "").slice(0, 6)
                            : event.target.value.slice(0, 128),
                        )
                      }
                      inputMode={
                        accountOpen || recoveryChannel === "mobile"
                          ? "numeric"
                          : "text"
                      }
                      pattern={
                        accountOpen || recoveryChannel === "mobile"
                          ? "[0-9]{6}"
                          : undefined
                      }
                      maxLength={
                        accountOpen || recoveryChannel === "mobile" ? 6 : 128
                      }
                      autoComplete="one-time-code"
                      placeholder="• • • • • •"
                    />
                  </label>
                  {otpError && (
                    <p className="auth-modal__error" role="alert">
                      {otpError}
                    </p>
                  )}
                  {otpSuccess && (
                    <p className="auth-modal__success" role="status">
                      {otpSuccess}
                    </p>
                  )}
                  <button className="auth-modal__submit" type="submit" disabled={accountOpen && enrollmentSubmitting}>
                    {accountOpen && enrollmentSubmitting ? "Verifying..." : modal.verify}
                  </button>
                  {accountOpen && (
                    <button
                      className="auth-modal__secondary"
                      type="button"
                          disabled={resendSeconds > 0 || enrollmentSubmitting}
                      onClick={async () => {
                        setOtpError("");
                        try {
                          const response = await apiRequestLive<{
                            accepted: boolean;
                            challenge_id: string;
                            message: string;
                          }>("/auth/patient/enrollment/otp/resend/", {
                            method: "POST",
                            body: JSON.stringify({
                              challenge_id: enrollmentChallengeId,
                              phone: registrationPhone,
                            }),
                          });
                          if (!response.data.accepted) {
                            setOtpError("The code could not be resent. Wait and try again if delivery is available.");
                            return;
                          }
                          setOtpCode("");
                          setResendSeconds(30);
                          setOtpSuccess(response.data.message);
                        } catch (error) {
                          setOtpError(extractApiErrorMessage(error));
                        }
                      }}
                    >
                      {resendSeconds > 0 ? `Resend available in ${resendSeconds}s` : "Resend code"}
                    </button>
                  )}
                  <button
                    className="auth-modal__secondary"
                    type="button"
                    onClick={() => {
                      setOtpStage("details");
                      setOtpError("");
                    }}
                  >
                    {modal.different}
                  </button>
                </form>
              ) : accountOpen ? (
                <form onSubmit={completePatientEnrollment} noValidate>
                  <p>Choose a password or passphrase of at least 15 characters.</p>
                  <label>
                    Password
                    <input
                      type="password"
                      value={registrationPassword}
                      onChange={(event) => setRegistrationPassword(event.target.value)}
                      minLength={15}
                      maxLength={128}
                      autoComplete="new-password"
                    />
                  </label>
                  {otpError && <p className="auth-modal__error" role="alert">{otpError}</p>}
                  <button className="auth-modal__submit" type="submit" disabled={enrollmentSubmitting}>{enrollmentSubmitting ? "Creating account..." : "Create patient account"}</button>
                </form>
              ) : (
                <form onSubmit={completePasswordReset} noValidate>
                  <p>
                    Choose a password or passphrase of at least 15 characters.
                    This signs out other active sessions.
                  </p>
                  <label>
                    New password
                    <input
                      type="password"
                      value={newPassword}
                      onChange={(event) => setNewPassword(event.target.value)}
                      minLength={15}
                      autoComplete="new-password"
                    />
                  </label>
                  {otpError && (
                    <p className="auth-modal__error" role="alert">
                      {otpError}
                    </p>
                  )}
                  <button className="auth-modal__submit" type="submit">
                    Update password
                  </button>
                </form>
              )}
            </section>
          </div>
        )}
      </div>
    </main>
  );
}
