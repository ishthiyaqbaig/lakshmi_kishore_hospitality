import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { usePreferences } from "./usePreferences";
import "./public-care.css";

const rows = [
  [
    "Exceptional care. Every step of the way.",
    "మీ ఆరోగ్యానికి ప్రతి అడుగులో అండగా.",
    "हर कदम पर आपकी देखभाल।",
    "ہر قدم پر آپ کی دیکھ بھال۔",
  ],
  ["Find a doctor", "వైద్యులను కనుగొనండి", "डॉक्टर खोजें", "ڈاکٹر تلاش کریں"],
  ["Book appointment", "అపాయింట్‌మెంట్ బుక్ చేయండి", "अपॉइंटमेंट बुक करें", "وقت لیں"],
  ["Patient login", "రోగి లాగిన్", "रोगी लॉगिन", "مریض لاگ ان"],
  ["Hospital services", "ఆసుపత్రి సేవలు", "अस्पताल सेवाएँ", "ہسپتال کی خدمات"],
  ["Staff login", "సిబ్బంది లాగిన్", "कर्मचारी लॉगिन", "عملے کا لاگ ان"],
  [
    "Outpatient consultations",
    "ఔట్‌పేషెంట్ సంప్రదింపులు",
    "बाह्य रोगी परामर्श",
    "بیرونی مریضوں کا معائنہ",
  ],
  ["Laboratory reports", "ల్యాబ్ నివేదికలు", "जाँच रिपोर्ट", "لیبارٹری رپورٹس"],
  ["Prescription services", "మందుల చీటీలు", "दवा के पर्चे", "نسخے"],
  [
    "Blood bank enquiries",
    "రక్తనిధి సమాచారం",
    "ब्लड बैंक पूछताछ",
    "بلڈ بینک سے معلومات",
  ],
  [
    "Contact the hospital desk for blood availability.",
    "రక్త లభ్యత కోసం ఆసుపత్రి కౌంటర్‌ను సంప్రదించండి.",
    "रक्त की उपलब्धता के लिए अस्पताल काउंटर से संपर्क करें।",
    "خون کی دستیابی کے لیے ہسپتال کے کاؤنٹر سے رابطہ کریں۔",
  ],
  [
    "Loading doctors…",
    "వివరాలు వస్తున్నాయి…",
    "सूची लोड हो रही है…",
    "فہرست لوڈ ہو رہی ہے…",
  ],
  [
    "No doctors currently listed.",
    "ప్రస్తుతం వైద్యుల జాబితా ఖాళీగా ఉంది.",
    "अभी कोई डॉक्टर सूचीबद्ध नहीं है।",
    "فی الحال کوئی ڈاکٹر درج نہیں۔",
  ],
  [
    "Directory unavailable. Try again.",
    "జాబితా అందుబాటులో లేదు. మళ్లీ ప్రయత్నించండి.",
    "सूची उपलब्ध नहीं है। फिर प्रयास करें।",
    "فہرست دستیاب نہیں۔ دوبارہ کوشش کریں۔",
  ],
  ["Next", "తదుపరి", "आगे", "اگلا"],
  ["Previous", "మునుపటి", "पीछे", "پچھلا"],
  ["Dark mode", "చీకటి మోడ్", "डार्क मोड", "تاریک موڈ"],
  ["Light mode", "లైట్ మోడ్", "लाइट मोड", "روشن موڈ"],
  [
    "Choose a doctor, then log in to arrange your visit.",
    "వైద్యులను ఎంచుకుని లాగిన్ అవ్వండి.",
    "डॉक्टर चुनें और अपनी मुलाकात के लिए लॉगिन करें।",
    "ڈاکٹر منتخب کریں اور ملاقات کے لیے لاگ ان کریں۔",
  ],
];
type Doctor = {
  id: string;
  names: string[];
  details: string[];
  department_name: string;
  specialization_name: string | null;
};
const directoryDoctors: Doctor[] = [
  {
    id: "dr-varalakshmi-devi",
    names: [
      "Dr. M. Varalakshmi Devi",
      "డా. యం. వరలక్ష్మి దేవి",
      "डॉ. एम. वरलक्ष्मी देवी",
      "ڈاکٹر ایم۔ ورلکشمی دیوی",
    ],
    details: [
      "Maternity, fertility and infertility care · Obstetrics & Gynecology",
      "ప్రసూతి, సంతానోత్పత్తి మరియు వంధ్యత్వ చికిత్స · ప్రసూతి & స్త్రీరోగ వైద్యం",
      "मातृत्व, प्रजनन और बांझपन देखभाल · प्रसूति एवं स्त्री रोग",
      "زچگی، فرٹیلٹی اور بانجھ پن کی دیکھ بھال · شعبۂ امراضِ نسواں و زچگی",
    ],
    department_name: "Obstetrics & Gynecology",
    specialization_name: "Maternity, fertility and infertility care",
  },
  {
    id: "dr-shaila-reddy",
    names: [
      "Dr. Shaila Reddy",
      "డా. శైలా రెడ్డి",
      "डॉ. शैला रेड्डी",
      "ڈاکٹر شیلا ریڈی",
    ],
    details: [
      "Endoscopy, gynecology and infertility care · Obstetrics & Gynecology",
      "ఎండోస్కోపీ, స్త్రీరోగ మరియు వంధ్యత్వ చికిత్స · ప్రసూతి & స్త్రీరోగ వైద్యం",
      "एंडोस्कोपी, स्त्री रोग और बांझपन देखभाल · प्रसूति एवं स्त्री रोग",
      "اینڈوسکوپی، امراضِ نسواں اور بانجھ پن کی دیکھ بھال · شعبۂ امراضِ نسواں و زچگی",
    ],
    department_name: "Obstetrics & Gynecology",
    specialization_name: "Endoscopy, gynecology and infertility care",
  },
  {
    id: "dr-jk-reddy",
    names: [
      "Dr. J. K. Reddy",
      "డా. జె.కె. రెడ్డి",
      "डॉ. जे. के. रेड्डी",
      "ڈاکٹر جے۔ کے۔ ریڈی",
    ],
    details: [
      "General and laparoscopic surgery · General Surgery",
      "జనరల్ మరియు ల్యాపరోస్కోపిక్ శస్త్రచికిత్స · జనరల్ సర్జరీ",
      "जनरल और लेप्रोस्कोपिक सर्जरी · जनरल सर्जरी",
      "جنرل اور لیپروسکوپک سرجری · جنرل سرجری",
    ],
    department_name: "General Surgery",
    specialization_name: "General and laparoscopic surgery",
  },
  {
    id: "dr-jai-kishore-reddy",
    names: [
      "Dr. Jai Kishore Reddy",
      "డా. జై కిషోర్ రెడ్డి",
      "डॉ. जय किशोर रेड्डी",
      "ڈاکٹر جے کشور ریڈی",
    ],
    details: [
      "Surgical gastroenterology, laparoscopy and andrology · Gastroenterology & Diagnostics",
      "సర్జికల్ గ్యాస్ట్రోఎంటరాలజీ, ల్యాపరోస్కోపీ మరియు ఆండ్రాలజీ · గ్యాస్ట్రోఎంటరాలజీ & డయాగ్నస్టిక్స్",
      "सर्जिकल गैस्ट्रोएंटरोलॉजी, लैप्रोस्कोपी और एंड्रोलॉजी · गैस्ट्रोएंटरोलॉजी एवं डायग्नोस्टिक्स",
      "سرجیکل گیسٹرواینٹرولوجی، لیپروسکوپی اور اینڈرولوجی · گیسٹرواینٹرولوجی و تشخیص",
    ],
    department_name: "Gastroenterology & Diagnostics",
    specialization_name: "Surgical gastroenterology, laparoscopy and andrology",
  },
];
function Directory({ lang }: { lang: number }) {
  const [page, setPage] = useState(1),
    [pages, setPages] = useState(1),
    [doctors, setDoctors] = useState<Doctor[]>([]),
    [status, setStatus] = useState(11);
  useEffect(() => {
    const controller = new AbortController();
    setStatus(11);
    fetch("/api/v1/appointments/public-doctors/?page=" + page, {
      signal: controller.signal,
    })
      .then(async (res) => {
        if (!res.ok) throw Error();
        const result = await res.json();
        if (controller.signal.aborted) return;
        setDoctors(
          result.data.length
            ? result.data.map((doctor: Omit<Doctor, "names" | "details"> & { display_name: string }) => ({
                ...doctor,
                names: [doctor.display_name],
                details: [[doctor.specialization_name, doctor.department_name].filter(Boolean).join(" · ")],
              }))
            : directoryDoctors,
        );
        setPages(result.meta.pagination.total_pages);
        setStatus(0);
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setDoctors(directoryDoctors);
          setStatus(0);
        }
      });
    return () => controller.abort();
  }, [page]);
  return (
    <section id="doctors" className="section">
      <h2>{rows[1][lang]}</h2>
      <p>{rows[18][lang]}</p>
      {status ? (
        <p role="status">{rows[status][lang]}</p>
      ) : (
        doctors.map((d) => (
          <article className="doctor-row" key={d.id}>
            <div>
              <h3>{d.names[lang] ?? d.names[0]}</h3>
              <p>
                {d.details[lang] ?? d.details[0]}
              </p>
            </div>
            <a
              className="primary"
              href={"/login/patient?doctor=" + encodeURIComponent(d.id)}
            >
              {rows[2][lang]}
            </a>
          </article>
        ))
      )}
      {pages > 1 && (
        <div>
          <button disabled={page === 1} onClick={() => setPage(page - 1)}>
            {rows[15][lang]}
          </button>{" "}
          {page}/{pages}{" "}
          <button disabled={page >= pages} onClick={() => setPage(page + 1)}>
            {rows[14][lang]}
          </button>
        </div>
      )}
    </section>
  );
}
const services = [
  [
    "✚",
    "Obstetrics & Gynecology",
    "Maternity care, normal and high-risk deliveries, fertility and infertility support, and embryology services.",
  ],
  [
    "⌁",
    "General & Laparoscopic Surgery",
    "Gall bladder, hernia, gastrointestinal and abdominal procedures, with minimally invasive surgical care.",
  ],
  [
    "◫",
    "Gastroenterology & Diagnostics",
    "GI care, endoscopy and laparoscopy support, laboratory services, and imaging and scan facilities.",
  ],
  [
    "♡",
    "Other Care",
    "Pediatrics, emergency care, and general consultations for patients and families.",
  ],
];
const homepageCopy: Record<string, string[]> = {
  "Appointments & Visits": [
    "అపాయింట్‌మెంట్‌లు మరియు సందర్శనలు",
    "अपॉइंटमेंट और मुलाकातें",
    "ملاقاتیں اور دورے",
  ],
  "Book appointments, find a doctor and prepare for your visit.": [
    "అపాయింట్‌మెంట్ బుక్ చేసుకోండి, వైద్యుడిని కనుగొని సందర్శనకు సిద్ధం అవ్వండి.",
    "अपॉइंटमेंट बुक करें, डॉक्टर खोजें और मुलाकात के लिए तैयार रहें।",
    "ملاقات بُک کریں، ڈاکٹر تلاش کریں اور اپنے دورے کی تیاری کریں۔",
  ],
  "Care & Results": ["చికిత్స మరియు ఫలితాలు", "देखभाल और परिणाम", "نگہداشت اور نتائج"],
  "Access consultation updates, test reports and prescriptions.": [
    "సంప్రదింపు వివరాలు, పరీక్ష ఫలితాలు మరియు ప్రిస్క్రిప్షన్‌లను చూడండి.",
    "परामर्श अपडेट, जाँच रिपोर्ट और पर्चे देखें।",
    "مشاورت کی تازہ معلومات، ٹیسٹ رپورٹس اور نسخے دیکھیں۔",
  ],
  "Bills & Insurance": ["బిల్లులు మరియు బీమా", "बिल और बीमा", "بل اور انشورنس"],
  "Review bills, receipts and insurance information in one place.": [
    "బిల్లులు, రసీదులు మరియు బీమా సమాచారాన్ని ఒకే చోట చూడండి.",
    "बिल, रसीदें और बीमा जानकारी एक ही जगह देखें।",
    "بل، رسیدیں اور انشورنس کی معلومات ایک جگہ دیکھیں۔",
  ],
  "Patient Help & Support": [
    "రోగి సహాయం మరియు మద్దతు",
    "रोगी सहायता और समर्थन",
    "مریض کی مدد اور معاونت",
  ],
  "Get hospital contact details, guidance and patient support.": [
    "ఆసుపత్రి సంప్రదింపు వివరాలు, మార్గదర్శకం మరియు రోగి సహాయం పొందండి.",
    "अस्पताल संपर्क विवरण, मार्गदर्शन और रोगी सहायता प्राप्त करें।",
    "ہسپتال کے رابطے کی تفصیلات، رہنمائی اور مریض کی مدد حاصل کریں۔",
  ],
  "24×7 Emergency & Patient Support": [
    "24×7 అత్యవసర మరియు రోగి సహాయం",
    "24×7 आपातकालीन और रोगी सहायता",
    "چوبیس گھنٹے ہنگامی اور مریضوں کی مدد",
  ],
  "Lakshmi Kishore Super Speciality Hospital · Kurnool": [
    "లక్ష్మీ కిశోర్ సూపర్ స్పెషాలిటీ ఆసుపత్రి · కర్నూలు",
    "लक्ष्मी किशोर सुपर स्पेशलिटी अस्पताल · कुरनूल",
    "لکشمی کشور سپر اسپیشلٹی ہسپتال · کرنول",
  ],
  "Hospital Management": ["ఆసుపత్రి నిర్వహణ", "अस्पताल प्रबंधन", "ہسپتال کا انتظام"],
  Login: ["లాగిన్", "लॉगिन", "لاگ ان"],
  "CONNECTED CARE, MADE HUMAN": [
    "సమన్వయంతో వ్యక్తిగత సంరక్షణ",
    "समन्वित और संवेदनशील देखभाल",
    "مربوط اور انفرادی نگہداشت",
  ],
  "Exceptional care.": ["మెరుగైన సంరక్షణ.", "बेहतरीन देखभाल।", "بہترین نگہداشت۔"],
  "Every step of the way.": ["ప్రతి అడుగులో.", "हर कदम पर।", "ہر قدم پر۔"],
  "One hospital platform for patients, clinical teams, diagnostics and operations—with clarity, dignity and confidence.":
    [
      "రోగులు, వైద్య బృందాలు, పరీక్షలు మరియు ఆసుపత్రి సేవలకు ఒకే వేదిక.",
      "मरीज़ों, चिकित्सकों, जाँच और अस्पताल सेवाओं के लिए एक मंच।",
      "مریضوں، طبی ٹیموں، تشخیص اور ہسپتال کی خدمات کے لیے ایک پلیٹ فارم۔",
    ],
  "Access NextCare ": ["NextCare ప్రవేశం", "NextCare खोलें", "NextCare کھولیں"],
  "Explore services ↓": ["సేవలు చూడండి ↓", "सेवाएँ देखें ↓", "خدمات دیکھیں ↓"],
  "● Secure role-based access 　 ● Connected patient record": [
    "● సురక్షిత ప్రవేశం　● సమగ్ర రోగి రికార్డు",
    "● सुरक्षित पहुँच　● एकीकृत रोगी रिकॉर्ड",
    "● محفوظ رسائی　● مربوط مریض ریکارڈ",
  ],
  "Patient-first care": [
    "రోగి కేంద్రిత సంరక్షణ",
    "मरीज़ को प्राथमिकता",
    "مریض کو ترجیح",
  ],
  "Every visit, connected": [
    "ప్రతి సందర్శనలో సమన్వయం",
    "हर मुलाकात में समन्वय",
    "ہر ملاقات میں رابطہ",
  ],
  "24/7 Clinical readiness": [
    "24/7 వైద్య సన్నద్ధత",
    "चौबीसों घंटे चिकित्सा तैयारी",
    "چوبیس گھنٹے طبی تیاری",
  ],
  "Teams working as one": [
    "కలిసి పనిచేసే బృందాలు",
    "एक साथ काम करती टीमें",
    "مل کر کام کرنے والی ٹیمیں",
  ],
  "ABOUT NEXTCARE": [
    "NextCare గురించి",
    "NextCare के बारे में",
    "NextCare کے بارے میں",
  ],
  "Care is better when every service is connected.": [
    "సేవల సమన్వయంతో మెరుగైన సంరక్షణ.",
    "सेवाओं के समन्वय से बेहतर देखभाल।",
    "مربوط خدمات سے بہتر نگہداشت۔",
  ],
  "NextCare supports the whole hospital experience—from patient registration to clinical care, diagnostics, medicines and transparent billing.":
    [
      "నమోదు నుంచి చికిత్స, పరీక్షలు, మందులు మరియు బిల్లుల వరకు NextCare తోడ్పడుతుంది.",
      "पंजीकरण से लेकर इलाज, जाँच, दवा और बिल तक NextCare साथ देता है।",
      "رجسٹریشن سے علاج، ٹیسٹ، ادویات اور بل تک NextCare معاون ہے۔",
    ],
  "Authorised teams work from dependable information while patient data stays protected by role and workspace.":
    [
      "అధీకృత బృందాలకు వారి బాధ్యతలకు అనుగుణంగా రోగి సమాచారం అందుతుంది.",
      "अधिकृत टीमों को उनकी भूमिका के अनुसार रोगी की जानकारी मिलती है।",
      "مجاز ٹیموں کو ان کے کردار کے مطابق مریض کی معلومات ملتی ہیں۔",
    ],
  "Explore the platform →": [
    "వేదికను చూడండి →",
    "प्लेटफ़ॉर्म देखें →",
    "پلیٹ فارم دیکھیں ←",
  ],
  "CARE SERVICES": ["వైద్య సేవలు", "चिकित्सा सेवाएँ", "طبی خدمات"],
  "Services that work together.": [
    "కలిసి పనిచేసే సేవలు.",
    "एक साथ जुड़ी सेवाएँ।",
    "آپس میں مربوط خدمات۔",
  ],
  "Choose a service to see how it fits into the hospital experience.": [
    "వివరాల కోసం సేవను ఎంచుకోండి.",
    "जानकारी के लिए सेवा चुनें।",
    "تفصیلات کے لیے خدمت منتخب کریں۔",
  ],
  "Open secure access ": ["సురక్షిత ప్రవేశం", "सुरक्षित प्रवेश", "محفوظ رسائی"],
  "ONE CONNECTED ECOSYSTEM": [
    "ఒకే అనుసంధాన వ్యవస్థ",
    "एक जुड़ी हुई व्यवस्था",
    "ایک مربوط نظام",
  ],
  "The whole hospital, in one calm workspace.": [
    "ఆసుపత్రి సేవలన్నీ ఒకే వేదికపై.",
    "पूरे अस्पताल की सेवाएँ एक मंच पर।",
    "پورے ہسپتال کی خدمات ایک جگہ۔",
  ],
  "Explore the modules that make operational and clinical handoffs easier.": [
    "వైద్య మరియు నిర్వహణ విభాగాల సమన్వయాన్ని చూడండి.",
    "चिकित्सा और प्रबंधन विभागों का समन्वय देखें।",
    "طبی اور انتظامی شعبوں کا باہمی رابطہ دیکھیں۔",
  ],
  "VISIT & CONTACT": ["సందర్శన మరియు సంప్రదింపు", "आगमन और संपर्क", "آمد اور رابطہ"],
  "Here when you need us.": [
    "మీకు అవసరమైనప్పుడు మీతో.",
    "आपकी ज़रूरत पर आपके साथ।",
    "ضرورت کے وقت آپ کے ساتھ۔",
  ],
  "Lakshmi Kishore Super Speciality Hospital, Kurnool, Andhra Pradesh.": [
    "లక్ష్మీ కిశోర్ సూపర్ స్పెషాలిటీ ఆసుపత్రి, కర్నూలు, ఆంధ్రప్రదేశ్.",
    "लक्ष्मी किशोर सुपर स्पेशलिटी अस्पताल, कुरनूल, आंध्र प्रदेश।",
    "لکشمی کشور سپر اسپیشلٹی ہسپتال، کرنول، آندھرا پردیش۔",
  ],
  "⌖ Kurnool, Andhra Pradesh": [
    "⌖ కర్నూలు, ఆంధ్రప్రదేశ్",
    "⌖ कुरनूल, आंध्र प्रदेश",
    "⌖ کرنول، آندھرا پردیش",
  ],
  "◷ Hospital desk and authorised portals": [
    "◷ ఆసుపత్రి కౌంటర్ మరియు అధీకృత పోర్టళ్లు",
    "◷ अस्पताल काउंटर और अधिकृत पोर्टल",
    "◷ ہسپتال کاؤنٹر اور مجاز پورٹل",
  ],
  "Access NextCare": ["NextCare ప్రవేశం", "NextCare खोलें", "NextCare کھولیں"],
  "Patients and authorised hospital teams use one protected sign-in experience.":
    [
      "రోగులు మరియు అధీకృత సిబ్బందికి సురక్షిత లాగిన్.",
      "मरीज़ों और अधिकृत कर्मचारियों के लिए सुरक्षित लॉगिन।",
      "مریضوں اور مجاز عملے کے لیے محفوظ لاگ ان۔",
    ],
  "Sign in ": ["లాగిన్", "लॉगिन", "لاگ ان"],
  "Staff login": ["సిబ్బంది లాగిన్", "कर्मचारी लॉगिन", "عملے کا لاگ ان"],
  "Connected care for patients, families and hospital teams.": [
    "రోగులు, కుటుంబాలు మరియు వైద్య బృందాలకు సమన్వయ సేవలు.",
    "मरीज़ों, परिवारों और चिकित्सा टीमों के लिए समन्वित देखभाल।",
    "مریضوں، خاندانوں اور طبی ٹیموں کے لیے مربوط نگہداشت۔",
  ],
  "© 2026 Lakshmi Kishore Super Speciality Hospital": [
    "© 2026 లక్ష్మీ కిశోర్ సూపర్ స్పెషాలిటీ ఆసుపత్రి",
    "© 2026 लक्ष्मी किशोर सुपर स्पेशलिटी अस्पताल",
    "© 2026 لکشمی کشور سپر اسپیشلٹی ہسپتال",
  ],
  Home: ["హోమ్", "होम", "ہوم"],
  "About Hospital": ["ఆసుపత్రి గురించి", "अस्पताल परिचय", "ہسپتال کا تعارف"],
  Services: ["సేవలు", "सेवाएँ", "خدمات"],
  "NextCare System": ["NextCare వ్యవస్థ", "NextCare प्रणाली", "NextCare نظام"],
  Contact: ["సంప్రదింపు", "संपर्क", "رابطہ"],
  "Find a doctor": ["వైద్యులను కనుగొనండి", "डॉक्टर खोजें", "ڈاکٹر تلاش کریں"],
  "Book an appointment": ["అపాయింట్‌మెంట్ బుక్ చేయండి", "अपॉइंटमेंट बुक करें", "وقت لیں"],
  "Patient portal": ["రోగి పోర్టల్", "रोगी पोर्टल", "مریض پورٹل"],
  "Hospital services": ["ఆసుపత్రి సేవలు", "अस्पताल सेवाएँ", "ہسپتال کی خدمات"],
  "Emergency care": ["అత్యవసర సంరక్షణ", "आपातकालीन देखभाल", "ہنگامی نگہداشت"],
  "Outpatient care": [
    "బాహ్య రోగి సేవలు",
    "बाह्य रोगी सेवा",
    "بیرونی مریضوں کی نگہداشت",
  ],
  Diagnostics: ["వ్యాధి నిర్ధారణ", "निदान", "تشخیص"],
  Pharmacy: ["ఫార్మసీ", "फ़ार्मेसी", "فارمیسی"],
  "Blood bank": ["రక్తనిధి", "रक्त बैंक", "بلڈ بینک"],
  Administration: ["పరిపాలన", "प्रशासन", "انتظامیہ"],
  "Clinical care": ["వైద్య సంరక్షణ", "चिकित्सा देखभाल", "طبی نگہداشت"],
  Finance: ["ఆర్థికం", "वित्त", "مالیات"],
  Operations: ["నిర్వహణ", "संचालन", "عملیات"],
  Engagement: ["రోగి సంబంధాలు", "रोगी संपर्क", "مریض رابطہ"],
  "Consultations, clinical records and care plans.": [
    "సంప్రదింపులు, వైద్య రికార్డులు మరియు చికిత్స ప్రణాళికలు.",
    "परामर्श, चिकित्सा रिकॉर्ड और उपचार योजना।",
    "مشاورت، طبی ریکارڈ اور علاج کے منصوبے۔",
  ],
  "Laboratory and radiology linked to the encounter.": [
    "సందర్శనకు సంబంధించిన ల్యాబ్ మరియు రేడియాలజీ పరీక్షలు.",
    "मुलाकात से जुड़ी लैब और रेडियोलॉजी जाँच।",
    "ملاقات سے متعلق لیب اور ریڈیالوجی ٹیسٹ۔",
  ],
  "Prescriptions and medication support.": [
    "మందుల చీటీలు మరియు మందుల సహాయం.",
    "नुस्खे और दवा सहायता।",
    "نسخے اور ادویات کی معاونت۔",
  ],
  "Contact reception for blood bank enquiries.": [
    "రక్తనిధి సమాచారం కోసం రిసెప్షన్‌ను సంప్రదించండి.",
    "रक्त बैंक की जानकारी के लिए रिसेप्शन से संपर्क करें।",
    "بلڈ بینک کی معلومات کے لیے استقبالیہ سے رابطہ کریں۔",
  ],
  "Identity, registration, appointments and queues.": [
    "గుర్తింపు, నమోదు, అపాయింట్‌మెంట్లు మరియు క్యూలు.",
    "पहचान, पंजीकरण, अपॉइंटमेंट और कतारें।",
    "شناخت، رجسٹریشن، ملاقاتیں اور قطاریں۔",
  ],
  "OPD, nursing and patient records.": [
    "ఓపీడీ, నర్సింగ్ మరియు రోగి రికార్డులు.",
    "ओपीडी, नर्सिंग और रोगी रिकॉर्ड।",
    "او پی ڈی، نرسنگ اور مریض ریکارڈ۔",
  ],
  "Laboratory, radiology and pharmacy.": [
    "ప్రయోగశాల, రేడియాలజీ మరియు ఫార్మసీ.",
    "प्रयोगशाला, रेडियोलॉजी और फ़ार्मेसी।",
    "لیبارٹری، ریڈیالوجی اور فارمیسی۔",
  ],
  "Charges, invoices and authorised finance workflows.": [
    "ఛార్జీలు, బిల్లులు మరియు అధీకృత ఆర్థిక ప్రక్రియలు.",
    "शुल्क, बिल और अधिकृत वित्तीय प्रक्रियाएँ।",
    "فیس، بل اور مجاز مالی کارروائیاں۔",
  ],
  "People, inventory and facilities.": [
    "సిబ్బంది, నిల్వలు మరియు సౌకర్యాలు.",
    "कर्मचारी, भंडार और सुविधाएँ।",
    "عملہ، ذخیرہ اور سہولیات۔",
  ],
  "Patient portal and communication.": [
    "రోగి పోర్టల్ మరియు సమాచార మార్పిడి.",
    "रोगी पोर्टल और संवाद।",
    "مریض پورٹل اور رابطہ۔",
  ],
};
export function getPublicText(lang: number, key: string) {
  return lang ? (homepageCopy[key]?.[lang - 1] ?? key) : key;
}
export function PublicCare() {
  const { lang, controls } = usePreferences();
  const navigate = useNavigate();
  const t = (key: string) => getPublicText(lang, key);
  const openLogin = () => navigate("/login");
  const openPatientPortal = () => navigate("/login/patient");
  const jump = (id: string) => document.getElementById(id)?.scrollIntoView();
  const [selected, setSelected] = useState(0);
  return (
    <div className="public-care">
      <div className="hospital-strip">
        <span>{t("24×7 Emergency & Patient Support")}</span>
        <div className="hospital-strip__scroller" aria-label="Hospital locations">
          <span className="hospital-strip__track">
            <span>Lakshmi Kishore Super Speciality Hospital · Proddatur</span>
            <span aria-hidden="true">Lakshmi Kishore Super Speciality Hospital · Proddatur</span>
            <span aria-hidden="true">Lakshmi Kishore Super Speciality Hospital · Proddatur</span>
            <span aria-hidden="true">Lakshmi Kishore Super Speciality Hospital · Proddatur</span>
          </span>
        </div>
      </div>
      <header>
        <button className="brand" onClick={() => jump("home")}>
          <b>✚</b>
          <span>
            NextCare <small>{t("Hospital Management")}</small>
          </span>
        </button>
        <nav>
          {[
            ["Home", "home"],
            ["About Hospital", "about"],
            ["Services", "services"],
            ["Contact", "contact"],
          ].map(([name, id]) => (
            <button key={id} onClick={() => jump(id)}>
              {t(name)}
            </button>
          ))}
        </nav>
        {controls}
        <button className="outline" onClick={openLogin}>
          {t("Login")}
        </button>
      </header>
      <main id="home">
        <section className="hero">
          <div>
            <span className="eyebrow">{t("CONNECTED CARE, MADE HUMAN")}</span>
            <h1>
              {t("Exceptional care.")}
              <br />
              {t("Every step of the way.")}
            </h1>
            <p>
              {t(
                "One hospital platform for patients, clinical teams, diagnostics and operations—with clarity, dignity and confidence.",
              )}
            </p>
            <div className="row">
              <button className="primary" onClick={openPatientPortal}>
                {t("Patient portal")}
                <i>→</i>
              </button>
              <button className="text" onClick={() => jump("services")}>
                {t("Explore services ↓")}
              </button>
            </div>
            <small className="trust">
              {t("● Secure role-based access 　 ● Connected patient record")}
            </small>
          </div>
          <div className="hero-art">
            <strong>✚</strong>
            <div>
              {t("Patient-first care")}
              <small>{t("Every visit, connected")}</small>
            </div>
            <div>
              {t("24/7 Clinical readiness")}
              <small>{t("Teams working as one")}</small>
            </div>
          </div>
        </section>
        <section
          className="care-actions"
          style={{
            width: "100vw",
            maxWidth: "none",
            marginLeft: "calc(50% - 50vw)",
            marginRight: "calc(50% - 50vw)",
            borderRadius: 0,
          }}
        >
          {[
            "Find a doctor",
            "Book an appointment",
            "Patient portal",
            "Hospital services",
            "Emergency care",
          ].map((label, i) => (
            <button
              key={label}
              onClick={
                i === 2
                  ? openPatientPortal
                  : () =>
                      jump(i < 2 ? "doctors" : i === 3 ? "services" : "contact")
              }
            >
              <b>{["⌕", "□", "♡", "✚", "!"][i]}</b>
              {t(label)}
              <i>→</i>
            </button>
          ))}
        </section>
        <Directory lang={lang} />
        <section id="about" className="section about">
          <div>
            <span className="eyebrow">{t("ABOUT NEXTCARE")}</span>
            <h2>{t("Care is better when every service is connected.")}</h2>
          </div>
          <div>
            <p className="lead">
              {t(
                "NextCare supports the whole hospital experience—from patient registration to clinical care, diagnostics, medicines and transparent billing.",
              )}
            </p>
            <p>
              {t(
                "Authorised teams work from dependable information while patient data stays protected by role and workspace.",
              )}
            </p>
            <button className="text" onClick={openLogin}>
              {t("Explore the platform →")}
            </button>
          </div>
        </section>
        <section id="services" className="section">
          <span className="eyebrow">{t("KEY SPECIALTIES & SERVICES")}</span>
          <h2>{t("Key Specialties & Services")}</h2>
          <p className="intro">
            {t(
              "Explore the hospital specialties and services available to patients and families.",
            )}
          </p>
          <div className="service-layout">
            <div className="tabs">
              {services.map(([icon, name], i) => (
                <button
                  className={selected === i ? "active" : ""}
                  onClick={() => setSelected(i)}
                  key={t(name)}
                >
                  <b>{icon}</b>
                  {t(name)}
                  <i>→</i>
                </button>
              ))}
            </div>
            <article>
              <b className="symbol">{services[selected][0]}</b>
              <span className="eyebrow">
                NEXTCARE {String(selected + 1).padStart(2, "0")}
              </span>
              <h3>{t(services[selected][1])}</h3>
              <p>{t(services[selected][2])}</p>
              <button className="primary" onClick={openLogin}>
                {t("Open secure access ")}
                <i>→</i>
              </button>
            </article>
          </div>
        </section>
        <section id="contact" className="section contact">
          <div>
            <span className="eyebrow">{t("VISIT & CONTACT")}</span>
            <h2>{t("Here when you need us.")}</h2>
            <p className="lead">
              Lakshmi Kishore Super Speciality Hospital
              <br />
              5-1895, Gitashram Rd, Sri Ram Nagar, Venkateswara Pet,
              <br />
              Gandhi Road, Proddatur, Andhra Pradesh 516360
            </p>
            <p className="contact-phone"><strong>Phone:</strong> +91 90002 49144</p>
          </div>
          <aside>
            <h3>Timings</h3>
            <div className="contact-hours">
              <p><b>Mon - Thu</b><br />08:00 AM - 03:00 PM<br />05:00 PM - 10:00 PM</p>
              <p><b>Fri</b><br />12:00 AM - 10:00 PM</p>
              <p><b>Sat</b><br />12:00 AM - 08:00 PM</p>
              <p><b>Sun</b><br />12:00 AM - 07:00 PM</p>
            </div>
          </aside>
        </section>
      </main>
      <footer>
        <a href="/staff-login">{t("Staff login")}</a>
        <span className="brand">
          <b>✚</b>NextCare
        </span>
        <span>
          {t("Connected care for patients, families and hospital teams.")}
        </span>
        <span>{t("© 2026 Lakshmi Kishore Super Speciality Hospital")}</span>
      </footer>
    </div>
  );
}
