import {
  ArrowRight,
  CalendarCheck,
  ClipboardCheck,
  FileText,
  Globe,
  HeartPulse,
  Hospital,
  MapPin,
  Mail,
  Phone,
  Pill,
  Receipt,
  ShieldCheck,
  Stethoscope,
  UserCheck,
} from "lucide-react";
import type { CSSProperties } from "react";
import { Link } from "react-router-dom";

import { Card } from "@/components/ui/card";
import { useI18n } from "@/lib/i18n/translations";
import { useTheme } from "@/lib/theme/ThemeProvider";

import { PortalArt } from "../iam/PortalArt";
import { V4_PORTALS } from "../iam/portals";
import { PublicDoctorDirectory } from "./PublicDoctorDirectory";

interface VerifiedHospitalContact {
  hospitalName: string;
  region: string;
  phone: string | null;
  emergencyPhone: string | null;
  email: string | null;
  address: string | null;
  consultationHours: string | null;
}

/**
 * Only verified public hospital attributes are included here.
 * Unconfigured fields remain null so missing contact details stay hidden until verified.
 */
const VERIFIED_HOSPITAL_CONTACT: VerifiedHospitalContact = {
  hospitalName: "Lakshmi Kishore Super Speciality Hospital",
  region: "Andhra Pradesh, India",
  phone: null,
  emergencyPhone: null,
  email: null,
  address: null,
  consultationHours: null,
};

const COPY = {
  en: {
    brandSub: "Super Speciality Hospital",
    navHome: "Home",
    navAbout: "About Us",
    navSpecialities: "Specialities",
    navServices: "Patient Services",
    navContact: "Contact Us",
    langToggle: "తెలుగు",
    patientLogin: "Patient Login",
    staffLogin: "Staff Login",
    heroBadge: "CONNECTED PATIENT CARE",
    heroTitle: "Compassionate, Coordinated Healthcare for Every Patient",
    heroSubtitle:
      "Lakshmi Kishore Super Speciality Hospital delivers structured outpatient care, nursing support, prescription guidance, and transparent billing for urban, semi-urban, and rural families.",
    heroPrimaryCta: "Patient Portal Sign In",
    heroSecondaryCta: "Explore Patient Services",
    aboutTitle: "About the Hospital",
    aboutLead:
      "Lakshmi Kishore Super Speciality Hospital is dedicated to accessible, patient-centred care through coordinated hospital services.",
    aboutBody:
      "Our care teams work together around a single, accurate patient record—helping every visitor move smoothly from registration and outpatient consultation to nursing support, prescriptions, and clear billing without unnecessary delays.",
    pillarsTitle: "Our Care Commitments",
    pillars: [
      {
        title: "Accessible Care for All",
        body: "Assisted counter registration welcomes rural and urban patients without requiring personal smartphones or email accounts.",
      },
      {
        title: "Coordinated Clinical Teams",
        body: "Doctors, nurses, reception, and support teams collaborate seamlessly around accurate patient records.",
      },
      {
        title: "Respectful & Private Care",
        body: "Patient information is safeguarded through role-restricted hospital access separated from public pages.",
      },
    ],
    specialitiesTitle: "Medical Specialities & Care Units",
    specialitiesLead:
      "Focused outpatient care backed by nursing support, medication guidance, and transparent patient desk services.",
    specialities: [
      {
        title: "General Medicine",
        body: "Comprehensive outpatient evaluations, diagnosis, ongoing care plans, and medical follow-ups.",
      },
      {
        title: "Outpatient Nursing Care",
        body: "Vital signs monitoring, clinical nursing assessments, and coordinated clinician handovers.",
      },
      {
        title: "Pharmacy & Medication Support",
        body: "Clear prescription verification and safe medication guidance tailored to each visit.",
      },
      {
        title: "Patient Desk & Billing Care",
        body: "Guided registration, appointment scheduling, itemized billing, and clear payment receipts.",
      },
    ],
    servicesTitle: "Patient Services",
    servicesLead:
      "Everything designed to make your hospital visit clear, respectful, and well-organized.",
    patientServices: [
      {
        title: "Registration",
        body: "Simple hospital registration with a permanent health identifier for seamless future visits.",
      },
      {
        title: "Appointments",
        body: "Structured outpatient appointment booking and visit coordination at reception.",
      },
      {
        title: "Outpatient Consultations",
        body: "Dedicated consultations in General Medicine with documented treatment guidance.",
      },
      {
        title: "Nursing Care",
        body: "Attentive pre-consultation vital checks, assessments, and care coordination.",
      },
      {
        title: "Prescription Services",
        body: "Verified digital prescriptions and clear dosage instructions for safe recovery.",
      },
      {
        title: "Billing & Receipts",
        body: "Transparent service charges, clear invoices, and printed or downloadable payment receipts.",
      },
      {
        title: "Patient Portal Access",
        body: "Dedicated portal sign-in for patients enrolled with portal credentials.",
      },
    ],
    journeyTitle: "Your Hospital Visit Journey",
    journeyLead:
      "A clear, guided experience from arrival through ongoing recovery.",
    journeySteps: [
      {
        step: "01",
        title: "Registration",
        body: "Check in at reception or register for your permanent hospital health ID.",
      },
      {
        step: "02",
        title: "Consultation",
        body: "Meet your physician after nursing vitals review for thorough clinical evaluation.",
      },
      {
        step: "03",
        title: "Treatment",
        body: "Receive nursing care, verified prescriptions, and transparent billing receipts.",
      },
      {
        step: "04",
        title: "Follow-up",
        body: "Continue your care plan with scheduled follow-up visits and continuous records.",
      },
    ],
    contactTitle: "Contact & Visit Information",
    contactLead:
      "Connect with our hospital desk or sign in through our dedicated patient and staff portals.",
    locationLabel: "Location",
    phoneLabel: "Hospital Telephone",
    emergencyLabel: "Emergency Helpline",
    emailLabel: "Official Email",
    hoursLabel: "Consultation Hours",
    portalCardTitle: "Hospital Portals",
    portalCardBody:
      "Existing portal-enrolled patients and authorized hospital staff can sign in below using their separate portals.",
    footerDesc:
      "Patient-centred multi-speciality healthcare connecting urban, semi-urban, and rural communities.",
    footerLinksTitle: "Hospital Links",
    footerPortalsTitle: "Access Portals",
    copyright:
      "© 2026 Lakshmi Kishore Super Speciality Hospital. All rights reserved.",
    attribution: "Powered by NextCare",
  },
  te: {
    brandSub: "సూపర్ స్పెషాలిటీ ఆసుపత్రి",
    navHome: "హోమ్",
    navAbout: "మా గురించి",
    navSpecialities: "విభాగాలు",
    navServices: "రోగుల సేవలు",
    navContact: "సంప్రదించండి",
    langToggle: "English",
    patientLogin: "రోగి లాగిన్",
    staffLogin: "సిబ్బంది లాగిన్",
    heroBadge: "సమన్వయ ఆరోగ్య సంరక్షణ",
    heroTitle: "ప్రతి రోగికి ఆప్యాయమైన, సమగ్ర వైద్య సేవలు",
    heroSubtitle:
      "లక్ష్మీ కిషోర్ సూపర్ స్పెషాలిటీ ఆసుపత్రి పట్టణ మరియు గ్రామీణ కుటుంబాలందరికీ సమన్వయ అవుట్‌పేషెంట్ వైద్యం, నర్సింగ్ సంరక్షణ, మందుల సూచనలు మరియు పారదర్శక బిల్లింగ్ సేవలను అందిస్తుంది.",
    heroPrimaryCta: "రోగి పోర్టల్ లాగిన్",
    heroSecondaryCta: "రోగుల సేవలను చూడండి",
    aboutTitle: "ఆసుపత్రి గురించి",
    aboutLead:
      "లక్ష్మీ కిషోర్ సూపర్ స్పెషాలిటీ ఆసుపత్రి రోగుల సౌకర్యం మరియు సమన్వయ వైద్య సంరక్షణకు కట్టుబడి ఉంది.",
    aboutBody:
      "నమోదు నుండి వైద్య సంప్రదింపు, నర్సింగ్ సంరక్షణ, మందుల చీటీలు మరియు స్పష్టమైన బిల్లింగ్ వరకు ప్రతి దశ సులభంగా సాగేలా మా వైద్య బృందాలు కలిసి పనిచేస్తాయి.",
    pillarsTitle: "మా వైద్య సేవా విలువలు",
    pillars: [
      {
        title: "అందరికీ అందుబాటులో వైద్యం",
        body: "స్మార్ట్‌ఫోన్ లేదా ఇమెయిల్ లేకపోయినా గ్రామీణ మరియు పట్టణ రోగులు సులభంగా నమోదు చేసుకోవచ్చు.",
      },
      {
        title: "సమన్వయ వైద్య బృందాలు",
        body: "వైద్యులు, నర్సులు మరియు రిసెప్షన్ బృందాలు ఖచ్చితమైన రోగి రికార్డులతో కలిసి పనిచేస్తాయి.",
      },
      {
        title: "గోప్యత మరియు భద్రత",
        body: "రోగుల వ్యక్తిగత వైద్య సమాచారం సురక్షితంగా మరియు గోప్యంగా ఉంచబడుతుంది.",
      },
    ],
    specialitiesTitle: "వైద్య విభాగాలు మరియు సంరక్షణ",
    specialitiesLead:
      "అనుభవజ్ఞులైన అవుట్‌పేషెంట్ సేవలు, నర్సింగ్ సంరక్షణ మరియు సహాయక రోగుల డెస్క్.",
    specialities: [
      {
        title: "జనరల్ మెడిసిన్",
        body: "సమగ్ర అవుట్‌పేషెంట్ పరీక్షలు, వ్యాధి నిర్ధారణ, చికిత్స ప్రణాళిక మరియు ఫాలో-అప్ సేవలు.",
      },
      {
        title: "అవుట్‌పేషెంట్ నర్సింగ్ సంరక్షణ",
        body: "వైటల్స్ పర్యవేక్షణ, నర్సింగ్ అసెస్‌మెంట్ మరియు వైద్యులతో సమన్వయం.",
      },
      {
        title: "ఫార్మసీ & మందుల మార్గదర్శనం",
        body: "ఖచ్చితమైన మందుల చీటీ సమీక్ష మరియు సురక్షిత వినియోగ సూచనలు.",
      },
      {
        title: "రోగుల సహాయ డెస్క్ & బిల్లింగ్",
        body: "నమోదు సహాయం, అపాయింట్‌మెంట్ సమన్వయం, స్పష్టమైన బిల్లులు మరియు రసీదులు.",
      },
    ],
    servicesTitle: "రోగుల సేవలు",
    servicesLead: "ఆసుపత్రి సందర్శనను సులభంగా, గౌరవప్రదంగా మరియు క్రమబద్ధంగా మార్చే సేవలు.",
    patientServices: [
      {
        title: "రోగి నమోదు",
        body: "భవిష్యత్ సందర్శనలన్నింటికీ ఉపయోగపడే శాశ్వత ఆసుపత్రి గుర్తింపు సంఖ్యతో సులభ నమోదు.",
      },
      {
        title: "అపాయింట్‌మెంట్లు",
        body: "రిసెప్షన్ వద్ద క్రమబద్ధమైన అపాయింట్‌మెంట్ బుకింగ్ మరియు సందర్శన సమన్వయం.",
      },
      {
        title: "అవుట్‌పేషెంట్ సంప్రదింపులు",
        body: "జనరల్ మెడిసిన్ విభాగంలో వైద్య సంప్రదింపులు మరియు స్పష్టమైన చికిత్స సూచనలు.",
      },
      {
        title: "నర్సింగ్ సంరక్షణ",
        body: "వైద్య పరీక్షకు ముందు వైటల్స్ పరిశీలన మరియు శ్రద్ధతో కూడిన నర్సింగ్ సహాయం.",
      },
      {
        title: "ప్రిస్క్రిప్షన్ సేవలు",
        body: "సురక్షితమైన కోలుకోవడానికి స్పష్టమైన మోతాదు సూచనలతో కూడిన మందుల చీటీలు.",
      },
      {
        title: "బిల్లింగ్ & రసీదులు",
        body: "పారదర్శక సేవా ఛార్జీలు, స్పష్టమైన బిల్లులు మరియు చెల్లింపు రసీదులు.",
      },
      {
        title: "రోగి పోర్టల్ ప్రవేశం",
        body: "పోర్టల్ ఖాతా కలిగిన రోగుల కోసం ప్రత్యేక సురక్షిత లాగిన్ ప్రవేశం.",
      },
    ],
    journeyTitle: "ఆసుపత్రి సందర్శన ప్రక్రియ",
    journeyLead: "ఆసుపత్రికి వచ్చినప్పటి నుండి ఆరోగ్య కోలుకోవడం వరకు స్పష్టమైన ప్రయాణం.",
    journeySteps: [
      {
        step: "01",
        title: "నమోదు",
        body: "రిసెప్షన్ వద్ద నమోదు చేసుకోండి లేదా మీ శాశ్వత ఆసుపత్రి గుర్తింపును ఉపయోగించండి.",
      },
      {
        step: "02",
        title: "వైద్య సంప్రదింపు",
        body: "నర్సింగ్ వైటల్స్ పరిశీలన తర్వాత వైద్యుడిని కలిసి పూర్తి ఆరోగ్య పరీక్ష చేయించుకోండి.",
      },
      {
        step: "03",
        title: "చికిత్స",
        body: "నర్సింగ్ సంరక్షణ, మందుల చీటీ మరియు పారదర్శక బిల్లింగ్ రసీదులను పొందండి.",
      },
      {
        step: "04",
        title: "ఫాలో-అప్",
        body: "నిరంతర వైద్య రికార్డులతో తదుపరి ఫాలో-అప్ సంప్రదింపులను కొనసాగించండి.",
      },
    ],
    contactTitle: "సంప్రదింపు & ప్రవేశ సమాచారం",
    contactLead: "ఆసుపత్రి సేవల సమాచారం మరియు పోర్టల్ లాగిన్ లింకులు.",
    locationLabel: "ప్రాంతం",
    phoneLabel: "ఆసుపత్రి ఫోన్",
    emergencyLabel: "అత్యవసర సహాయం",
    emailLabel: "అధికారిక ఇమెయిల్",
    hoursLabel: "సంప్రదింపు వేళలు",
    portalCardTitle: "ఆసుపత్రి పోర్టల్స్",
    portalCardBody:
      "రోగులు మరియు అధికారం పొందిన ఆసుపత్రి సిబ్బంది క్రింది ప్రత్యేక లింకుల ద్వారా లాగిన్ అవ్వవచ్చు.",
    footerDesc: "పట్టణ, అర్ధ-పట్టణ మరియు గ్రామీణ ప్రజలకు నాణ్యమైన, సమన్వయ ఆరోగ్య సేవలు.",
    footerLinksTitle: "ఆసుపత్రి విభాగాలు",
    footerPortalsTitle: "పోర్టల్ ప్రవేశం",
    copyright:
      "© 2026 Lakshmi Kishore Super Speciality Hospital. సర్వ హక్కులు ప్రత్యేకించబడినవి.",
    attribution: "Powered by NextCare",
  },
};

const SPECIALITY_ICONS = [Stethoscope, HeartPulse, Pill, Receipt];
const SERVICE_ICONS = [
  UserCheck,
  CalendarCheck,
  Stethoscope,
  HeartPulse,
  Pill,
  Receipt,
  ShieldCheck,
];
const JOURNEY_ICONS = [ClipboardCheck, Stethoscope, Pill, CalendarCheck];

export function PublicWebsitePage() {
  const { language, toggleLanguage } = useI18n();
  const { preference, setPreference } = useTheme();
  const t = COPY[language];
  const publicPortal = V4_PORTALS[23];
  const contact = VERIFIED_HOSPITAL_CONTACT;
  const hasDirectContact = Boolean(
    contact.phone ||
    contact.emergencyPhone ||
    contact.email ||
    contact.address ||
    contact.consultationHours,
  );

  return (
    <div id="home" className="flex-1 bg-canvas text-ink">
      <header className="sticky top-0 z-20 border-b border-line bg-surface/95 backdrop-blur">
        <div className="mx-auto flex max-w-[1300px] flex-wrap items-center justify-between gap-4 px-4 py-3.5 sm:px-6">
          <a
            href="#home"
            className="flex items-center gap-3 text-ink no-underline"
          >
            <span
              className="grid h-10 w-10 place-items-center rounded-xl text-white shadow-sm"
              style={{ backgroundColor: publicPortal.accent }}
              aria-hidden="true"
            >
              <Hospital className="h-5 w-5" />
            </span>
            <span>
              <span className="block text-sm font-bold leading-tight sm:text-base">
                {contact.hospitalName}
              </span>
              <span className="block text-xs text-muted">{t.brandSub}</span>
            </span>
          </a>

          <nav
            aria-label="Hospital navigation"
            className="flex flex-wrap items-center gap-4 text-sm font-medium text-ink"
          >
            <a href="#home" className="hover:text-primary transition-colors">
              {t.navHome}
            </a>
            <a href="#about" className="hover:text-primary transition-colors">
              {t.navAbout}
            </a>
            <a
              href="#specialities"
              className="hover:text-primary transition-colors"
            >
              {t.navSpecialities}
            </a>
            <a href="#doctors" className="hover:text-primary transition-colors">
              Find a Doctor
            </a>
            <a
              href="#patient-services"
              className="hover:text-primary transition-colors"
            >
              {t.navServices}
            </a>
            <a href="#contact" className="hover:text-primary transition-colors">
              {t.navContact}
            </a>
          </nav>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={toggleLanguage}
              className="inline-flex items-center gap-1.5 rounded-lg border border-line bg-canvas px-3 py-1.5 text-xs font-medium text-ink hover:border-primary transition-colors"
            >
              <Globe className="h-3.5 w-3.5 text-primary" aria-hidden="true" />
              {t.langToggle}
            </button>
            <select
              aria-label="Theme"
              value={preference}
              onChange={(event) =>
                setPreference(event.target.value as "light" | "dark" | "system")
              }
              className="rounded-lg border border-line bg-canvas px-2 py-1.5 text-xs font-medium text-ink"
            >
              <option value="light">Light</option>
              <option value="dark">Dark</option>
              <option value="system">System</option>
            </select>
            <Link
              to="/login/patient"
              className="inline-flex items-center rounded-lg bg-primary px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm hover:opacity-90 transition-opacity"
            >
              {t.patientLogin}
            </Link>
            <Link
              to="/"
              className="inline-flex items-center rounded-lg border border-line bg-surface px-3 py-1.5 text-xs font-medium text-muted hover:text-ink hover:border-primary/50 transition-colors"
            >
              {t.staffLogin}
            </Link>
          </div>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1300px] space-y-12 px-4 py-8 sm:px-6">
        <section
          className="v4-hero flex flex-wrap items-center justify-between gap-8 overflow-hidden rounded-3xl p-7 text-white shadow-lg md:p-11"
          style={{ "--nc-accent": publicPortal.accent } as CSSProperties}
        >
          <div className="max-w-2xl space-y-4">
            <span className="inline-block rounded-full bg-white/15 px-3 py-1 text-xs font-semibold uppercase tracking-wider text-[#b7f2ee]">
              {t.heroBadge}
            </span>
            <h1 className="text-3xl font-bold tracking-tight md:text-4xl lg:text-[2.65rem] lg:leading-tight">
              {t.heroTitle}
            </h1>
            <p className="text-sm leading-relaxed text-[#e1f6f6] md:text-base">
              {t.heroSubtitle}
            </p>
            <div className="flex flex-wrap gap-3 pt-1">
              <Link
                to="/login/patient"
                className="inline-flex items-center gap-2 rounded-xl bg-white px-5 py-2.5 text-sm font-semibold text-secondary shadow-sm hover:bg-teal-50 transition-colors"
              >
                {t.heroPrimaryCta}
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
              <a
                href="#patient-services"
                className="inline-flex items-center rounded-xl border border-white/40 px-5 py-2.5 text-sm font-medium text-white hover:bg-white/10 transition-colors"
              >
                {t.heroSecondaryCta}
              </a>
            </div>
          </div>
          <PortalArt portal={publicPortal} />
        </section>

        <section id="about" className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          <Card className="space-y-4 p-6 lg:col-span-6">
            <div className="flex items-center gap-2 text-primary">
              <Hospital className="h-5 w-5" aria-hidden="true" />
              <h2 className="text-xl font-bold text-ink">{t.aboutTitle}</h2>
            </div>
            <p className="text-base font-medium leading-relaxed text-ink">
              {t.aboutLead}
            </p>
            <p className="text-sm leading-relaxed text-muted">{t.aboutBody}</p>
            <div className="inline-flex items-center gap-2 rounded-lg border border-line bg-canvas px-3 py-2 text-xs font-medium text-muted">
              <MapPin className="h-4 w-4 text-primary" aria-hidden="true" />
              <span>{contact.region}</span>
            </div>
          </Card>

          <Card className="space-y-4 p-6 lg:col-span-6">
            <h2 className="text-xl font-bold text-ink">{t.pillarsTitle}</h2>
            <div className="space-y-3">
              {t.pillars.map((pillar) => (
                <div
                  key={pillar.title}
                  className="rounded-xl border border-line bg-canvas p-4 transition-colors hover:border-primary/40"
                >
                  <h3 className="text-sm font-semibold text-ink">
                    {pillar.title}
                  </h3>
                  <p className="mt-1 text-xs leading-relaxed text-muted">
                    {pillar.body}
                  </p>
                </div>
              ))}
            </div>
          </Card>
        </section>

        <section id="specialities" className="space-y-5">
          <div className="max-w-2xl space-y-1.5">
            <h2 className="text-2xl font-bold tracking-tight text-ink">
              {t.specialitiesTitle}
            </h2>
            <p className="text-sm text-muted">{t.specialitiesLead}</p>
          </div>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {t.specialities.map((item, idx) => {
              const Icon = SPECIALITY_ICONS[idx] ?? Stethoscope;
              return (
                <Card
                  key={item.title}
                  className="group space-y-3 p-5 transition-all duration-200 hover:-translate-y-0.5 hover:border-primary/50 hover:shadow-md"
                >
                  <span className="inline-flex h-11 w-11 items-center justify-center rounded-xl bg-teal-50 text-primary dark:bg-teal-950/60">
                    <Icon className="h-5 w-5" aria-hidden="true" />
                  </span>
                  <h3 className="text-base font-semibold text-ink">
                    {item.title}
                  </h3>
                  <p className="text-sm leading-relaxed text-muted">
                    {item.body}
                  </p>
                </Card>
              );
            })}
          </div>
        </section>

        <PublicDoctorDirectory />

        <section id="patient-services" className="space-y-5">
          <div className="max-w-2xl space-y-1.5">
            <h2 className="text-2xl font-bold tracking-tight text-ink">
              {t.servicesTitle}
            </h2>
            <p className="text-sm text-muted">{t.servicesLead}</p>
          </div>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {t.patientServices.map((svc, idx) => {
              const Icon = SERVICE_ICONS[idx] ?? FileText;
              return (
                <Card
                  key={svc.title}
                  className="flex items-start gap-3.5 p-5 transition-all duration-200 hover:-translate-y-0.5 hover:border-primary/50 hover:shadow-md"
                >
                  <span className="mt-0.5 inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-canvas border border-line text-primary">
                    <Icon className="h-5 w-5" aria-hidden="true" />
                  </span>
                  <div className="space-y-1">
                    <h3 className="text-sm font-semibold text-ink">
                      {svc.title}
                    </h3>
                    <p className="text-xs leading-relaxed text-muted">
                      {svc.body}
                    </p>
                  </div>
                </Card>
              );
            })}
          </div>
        </section>

        <section className="space-y-5">
          <div className="max-w-2xl space-y-1.5">
            <h2 className="text-2xl font-bold tracking-tight text-ink">
              {t.journeyTitle}
            </h2>
            <p className="text-sm text-muted">{t.journeyLead}</p>
          </div>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {t.journeySteps.map((stage, idx) => {
              const Icon = JOURNEY_ICONS[idx] ?? ClipboardCheck;
              return (
                <Card
                  key={stage.step}
                  className="relative space-y-3 border-t-4 p-5 transition-all duration-200 hover:-translate-y-0.5 hover:shadow-md"
                  style={{ borderTopColor: publicPortal.accent }}
                >
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-bold tracking-widest text-primary">
                      {stage.step}
                    </span>
                    <Icon className="h-5 w-5 text-primary" aria-hidden="true" />
                  </div>
                  <h3 className="text-base font-semibold text-ink">
                    {stage.title}
                  </h3>
                  <p className="text-xs leading-relaxed text-muted">
                    {stage.body}
                  </p>
                </Card>
              );
            })}
          </div>
        </section>

        <section id="contact" className="grid grid-cols-1 gap-6 md:grid-cols-2">
          <Card className="space-y-4 p-6">
            <div className="space-y-1">
              <h2 className="text-xl font-bold text-ink">{t.contactTitle}</h2>
              <p className="text-sm text-muted">{t.contactLead}</p>
            </div>
            <div className="space-y-3 text-sm">
              <div className="flex items-start gap-2.5">
                <MapPin
                  className="mt-0.5 h-4 w-4 shrink-0 text-primary"
                  aria-hidden="true"
                />
                <div>
                  <div className="text-xs font-semibold uppercase tracking-wide text-muted">
                    {t.locationLabel}
                  </div>
                  <div className="font-medium text-ink">
                    {contact.address
                      ? `${contact.address}, ${contact.region}`
                      : contact.region}
                  </div>
                </div>
              </div>

              {contact.phone && (
                <div className="flex items-start gap-2.5">
                  <Phone
                    className="mt-0.5 h-4 w-4 shrink-0 text-primary"
                    aria-hidden="true"
                  />
                  <div>
                    <div className="text-xs font-semibold uppercase tracking-wide text-muted">
                      {t.phoneLabel}
                    </div>
                    <a
                      href={`tel:${contact.phone}`}
                      className="font-medium text-primary hover:underline"
                    >
                      {contact.phone}
                    </a>
                  </div>
                </div>
              )}

              {contact.emergencyPhone && (
                <div className="flex items-start gap-2.5">
                  <Phone
                    className="mt-0.5 h-4 w-4 shrink-0 text-primary"
                    aria-hidden="true"
                  />
                  <div>
                    <div className="text-xs font-semibold uppercase tracking-wide text-muted">
                      {t.emergencyLabel}
                    </div>
                    <a
                      href={`tel:${contact.emergencyPhone}`}
                      className="font-medium text-primary hover:underline"
                    >
                      {contact.emergencyPhone}
                    </a>
                  </div>
                </div>
              )}

              {contact.email && (
                <div className="flex items-start gap-2.5">
                  <Mail
                    className="mt-0.5 h-4 w-4 shrink-0 text-primary"
                    aria-hidden="true"
                  />
                  <div>
                    <div className="text-xs font-semibold uppercase tracking-wide text-muted">
                      {t.emailLabel}
                    </div>
                    <a
                      href={`mailto:${contact.email}`}
                      className="font-medium text-primary hover:underline"
                    >
                      {contact.email}
                    </a>
                  </div>
                </div>
              )}

              {hasDirectContact && contact.consultationHours && (
                <div className="rounded-lg border border-line bg-canvas p-3 text-xs text-ink">
                  <span className="font-semibold text-muted">
                    {t.hoursLabel}:{" "}
                  </span>
                  <span>{contact.consultationHours}</span>
                </div>
              )}
            </div>
          </Card>

          <Card className="flex flex-col justify-between space-y-4 p-6">
            <div className="space-y-2">
              <h2 className="text-xl font-bold text-ink">
                {t.portalCardTitle}
              </h2>
              <p className="text-sm leading-relaxed text-muted">
                {t.portalCardBody}
              </p>
            </div>
            <div className="flex flex-wrap gap-3 pt-2">
              <Link
                to="/login/patient"
                className="inline-flex items-center gap-2 rounded-xl bg-primary px-4 py-2.5 text-sm font-semibold text-white hover:opacity-90 transition-opacity"
              >
                {t.patientLogin}
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
              <Link
                to="/"
                className="inline-flex items-center rounded-xl border border-line bg-canvas px-4 py-2.5 text-sm font-medium text-ink hover:border-primary transition-colors"
              >
                {t.staffLogin}
              </Link>
            </div>
          </Card>
        </section>
      </main>

      <footer className="border-t border-line bg-surface">
        <div className="mx-auto grid max-w-[1300px] grid-cols-1 gap-8 px-4 py-8 sm:px-6 md:grid-cols-3">
          <div className="space-y-2">
            <div className="flex items-center gap-2.5">
              <span
                className="grid h-8 w-8 place-items-center rounded-lg text-white"
                style={{ backgroundColor: publicPortal.accent }}
                aria-hidden="true"
              >
                <Hospital className="h-4 w-4" />
              </span>
              <span className="text-sm font-bold text-ink">
                {contact.hospitalName}
              </span>
            </div>
            <p className="text-xs leading-relaxed text-muted">{t.footerDesc}</p>
            <p className="text-xs text-muted">{contact.region}</p>
          </div>

          <div className="space-y-2">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-muted">
              {t.footerLinksTitle}
            </h3>
            <ul className="space-y-1.5 text-xs font-medium text-ink">
              <li>
                <a href="#about" className="hover:text-primary">
                  {t.navAbout}
                </a>
              </li>
              <li>
                <a href="#specialities" className="hover:text-primary">
                  {t.navSpecialities}
                </a>
              </li>
              <li>
                <a href="#patient-services" className="hover:text-primary">
                  {t.navServices}
                </a>
              </li>
              <li>
                <a href="#contact" className="hover:text-primary">
                  {t.navContact}
                </a>
              </li>
            </ul>
          </div>

          <div className="space-y-2">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-muted">
              {t.footerPortalsTitle}
            </h3>
            <ul className="space-y-1.5 text-xs font-medium text-ink">
              <li>
                <Link
                  to="/login/patient"
                  className="text-primary hover:underline"
                >
                  {t.patientLogin}
                </Link>
              </li>
              <li>
                <Link to="/" className="text-muted hover:text-ink">
                  {t.staffLogin}
                </Link>
              </li>
              {contact.phone && (
                <li>
                  <a
                    href={`tel:${contact.phone}`}
                    className="text-primary hover:underline"
                  >
                    {contact.phone}
                  </a>
                </li>
              )}
              {contact.email && (
                <li>
                  <a
                    href={`mailto:${contact.email}`}
                    className="text-primary hover:underline"
                  >
                    {contact.email}
                  </a>
                </li>
              )}
            </ul>
          </div>
        </div>
        <div className="border-t border-line bg-canvas/60">
          <div className="mx-auto flex max-w-[1300px] flex-wrap items-center justify-between gap-2 px-4 py-3 text-xs text-muted sm:px-6">
            <span>{t.copyright}</span>
            <span>{t.attribution}</span>
          </div>
        </div>
      </footer>
    </div>
  );
}
