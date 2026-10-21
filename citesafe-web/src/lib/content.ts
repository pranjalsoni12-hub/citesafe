export const EYEBROW = "Built by a Litigator";

export const RESEARCH = [
  {
    value: "69%–88%",
    label: "Base Hallucination",
    caption: "General LLMs inventing answers on legal case law.",
    detail:
      "General-purpose LLMs hallucinated 69% (ChatGPT 3.5) to 88% (Llama 2) of the time on verifiable questions about US federal court cases.",
    source: "Stanford RegLab & HAI, “Large Legal Fictions” (Dahl et al., 2024)",
  },
  {
    value: "17%–34%",
    label: "The Misgrounding Trap",
    caption: "Commercial legal tools citing real cases that do not support the claim.",
    detail:
      "Commercial legal-research AI gave incorrect or misgrounded answers, including real sources that do not support the claim, in 17%+ (Lexis+ AI, Ask Practical Law AI) to 34%+ (Westlaw AI-Assisted Research) of benchmark queries.",
    source: "Stanford & Yale, “Hallucination-Free?” (Magesh et al., J. Empirical Legal Studies, 2025)",
  },
  {
    value: "Sanctions",
    label: "Judicial Sanctions",
    caption: "Active High Court & Supreme Court warnings against unverified AI citations.",
    detail:
      "Supreme Court (2026, Pooja Ramesh Singh v. J&K Bank): set aside orders built on fabricated AI judgments; citing unverified AI judgments is professional misconduct. Bombay HC (Oct 2025, KMG Wires): quashed a ₹27.91 crore assessment resting on non-existent case laws. Delhi HC (Sept 2025, Greenopolis Welfare Association): petition withdrawn after cited precedents were shown not to exist or to be misquoted.",
    source: "Bar & Bench; LiveLaw; Verdictum reports of the orders",
  },
];

export const FAILURES = [
  {
    n: "01",
    title: "Fabricated Precedent",
    tag: "Does not exist",
    text: "The citation, reporter volume, or bench was invented out of thin air. It simply does not exist in the public judicial record.",
    verdict: "FABRICATED_PRECEDENT" as const,
  },
  {
    n: "02",
    title: "Misquoted Judgment",
    tag: "Says the opposite",
    text: "The case is real, but the judgment ruled the exact opposite of what the brief claims.",
    verdict: "MISQUOTED_JUDGMENT" as const,
  },
];

/** Single source of truth for prices, limits and contact details: the Pricing grid, Terms, Refund, Contact and the upload box all read this. */
export const UPLOAD_LIMITS = { mb: 10, pages: 50, charsPerPage: 3000 } as const;

export const ENTITY = {
  name: "CiteSafe",
  location: "Jhansi, Uttar Pradesh - 284003, India",
  support: "support@citesafe.in",
  grievance: "grievance@citesafe.in",
  grievanceOfficer: "Pranjal Soni",
} as const;

/** Pre-fills the user's own mail client: recipient, subject and a template to complete. */
export const REPORT_ERROR_MAILTO =
  "mailto:support@citesafe.in?subject=CiteSafe%20Brief%20Processing%20Error&body=Hi%20CiteSafe%20Team,%0A%0AI%20am%20facing%20an%20error%20while%20processing%20my%20brief.%0A%0A-%20File%20Size/Pages:%20%0A-%20Brief%20Reference%20(if%20any):%20%0A%0A[Please%20attach%20your%20error%20screenshot%20here]";

/** One draft = up to 10 unique citations; a case cited many times in a draft counts once. */
export const DRAFT_UNIT = { uniqueCitations: 10 } as const;
export const draftsFor = (citations: number) => Math.ceil(Math.max(0, citations) / DRAFT_UNIT.uniqueCitations);

export const TIERS = [
  {
    name: "Trial",
    price: "Free",
    period: "First 2 unique citations",
    features: [
      "Official court record matching",
      "Proposition check on the citations covered",
      "On-screen verdicts with source links",
      "No card required",
    ],
    cta: "Try a free scan",
    featured: false,
  },
  {
    name: "1 Draft Pass",
    price: "₹99",
    period: "1 draft: up to 10 unique citations",
    features: [
      "Full proposition check & existence audits",
      "Proprietary reporter resolution (ITR, SCC, MANU)",
      "Downloadable Citation Verification Report",
      "One-time charge, no auto-renewal",
    ],
    cta: "Get 1 Draft Pass",
    featured: true,
  },
  {
    name: "5 Drafts Bundle",
    price: "₹399",
    period: "Up to 5 drafts: up to 50 unique citations",
    features: [
      "Everything in a Draft Pass",
      "Multi-draft tracking and report history",
      "Citations pooled across the 5 drafts",
      "One-time charge, no auto-renewal",
    ],
    cta: "Get 5 Drafts Bundle",
    featured: false,
  },
  {
    name: "11 Drafts Pro Bundle",
    price: "₹799",
    period: "Up to 11 drafts: up to 110 unique citations",
    features: [
      "Full chamber capacity",
      "Complete proposition & misquotation checking",
      "Citations pooled across the 11 drafts",
      "One-time charge, no auto-renewal",
    ],
    cta: "Get 11 Drafts Pro Bundle",
    featured: false,
  },
];

/** What a draft with more citations consumes (rendered from the rule itself, so the copy cannot drift from the engine). */
export const DRAFT_COUNT_ROWS = [10, 20, 30].map((upTo) => ({
  range: upTo === 10 ? "1 to 10 unique citations" : `${upTo - 9} to ${upTo} unique citations`,
  drafts: draftsFor(upTo),
}));

/** Over 10 unique citations processing pauses after the 10th; the rest unlock in blocks of 5 with one of these (or by using more drafts). */
export const ADDONS = [
  { range: "1 to 5 extra citations", price: "₹49" },
  { range: "6 to 10 extra citations", price: "₹99" },
  { range: "11 to 15 extra citations", price: "₹149" },
  { range: "16 to 20 extra citations", price: "₹199" },
];

export const PRICING_RULES = [
  "1 draft is strictly defined as up to 10 unique citations.",
  "Citing the same case multiple times in one draft, on any page or paragraph, counts as ONE unique citation.",
  "A draft with 11 to 20 citations consumes 2 drafts; 21 to 30 citations consume 3 drafts.",
  "If a draft has more than 10 citations, processing pauses after the 10th citation. You can unlock the rest in blocks of 5, as priced above, or use more drafts.",
  `Each draft is limited to ${UPLOAD_LIMITS.mb} MB and ${UPLOAD_LIMITS.pages} pages.`,
  "Every purchase is a single charge. Nothing renews or auto-debits.",
];

/** The technical-failure refund rules quoted by the Refund page and the Terms. */
export const REFUND = {
  claimWindowHours: 72,
  settlement: "5 to 7 business days",
  claimEmail: ENTITY.support,
  claimItems: [
    "Transaction ID / Order Reference",
    "A clear, full screenshot showing the system error message or failure screen",
    "A brief description of what happened",
  ],
  destinations: "UPI, NetBanking or Card",
} as const;

export const METRICS = [
  { value: "100%", label: "Judicial Source Verification" },
  { value: "4,200+", label: "High Court & Supreme Court Judgments Mapped" },
  { value: "0", label: "Fake Citations Allowed Past Filing" },
  { value: "< 15s", label: "Average Verification Latency" },
];


export const VERDICT_META = {
  VERIFIED_GOOD_LAW: { label: "Verified Good Law", cls: "verified" },
  MISQUOTED_JUDGMENT: { label: "Misquoted Judgment", cls: "misquoted" },
  RATIO_UNCONFIRMED: { label: "Ratio Unconfirmed", cls: "ratio" },
  UNVERIFIED_REFERENCE: { label: "Semi-Verified Record", cls: "semi" },
  FABRICATED_PRECEDENT: { label: "Fabricated Precedent", cls: "fabricated" },
  EXISTENCE_CONFIRMED: { label: "Exists on IndianKanoon", cls: "verified" },
} as const;

/** Three tones only. Class names are spelled out so the Tailwind compiler can see every one. */
const TONE = {
  green: { bar: "border-l-emerald-600", badge: "badge-green", text: "text-[#15803D]", bg: "bg-[#DCFCE7]" },
  amber: { bar: "border-l-amber-500", badge: "badge-amber", text: "text-[#B45309]", bg: "bg-[#FEF3C7]" },
  sky: { bar: "border-l-sky-500", badge: "badge-sky", text: "text-[#075985]", bg: "bg-[#E0F2FE]" },
  ratio: { bar: "border-l-amber-300", badge: "badge-ratio", text: "text-[#D97706]", bg: "bg-[#FFFBEB]" },
  red: { bar: "border-l-red-600", badge: "badge-red", text: "text-[#B91C1C]", bg: "bg-[#FEE2E2]" },
} as const;

/** Amber for notices and pending states (Misquoted is red now). */
export const AMBER_TONE = TONE.amber;

export const VERDICT_STYLE = {
  VERIFIED_GOOD_LAW: TONE.green,
  EXISTENCE_CONFIRMED: TONE.green,
  MISQUOTED_JUDGMENT: TONE.red,   // a contrary ruling is red (rose); Ratio Unconfirmed keeps the light amber
  RATIO_UNCONFIRMED: TONE.ratio,
  UNVERIFIED_REFERENCE: TONE.sky,
  FABRICATED_PRECEDENT: TONE.red,
} as const;

/** Plain-language definitions shown in the ⓘ tooltips next to every taxonomy term. */
export const GLOSSARY: Record<string, string> = {
  "Verified Good Law": "The judgment was found and read, and it supports the proposition counsel asserted.",
  "Ratio Unconfirmed": "The citation exists in official records, but the asserted legal proposition could not be located in the court's holding. Check the pinpoint paragraph. Earns half credit.",
  "Misquoted Judgment": "The judgment exists, but it holds the opposite of what the brief says, or the brief attributes to it something it never discusses.",
  "Fabricated Precedent": "No record of this citation was found in IndianKanoon, court portals or legal digests.",
  "Semi-Verified Record": "The authority is real, but its judgment text was not read, so the proposition was not compared.",
  Verbatim: "The quoted words match the judgment word for word (95% or more).",
  Paraphrased: "Counsel's own words, and the judgment supports the substance.",
  Altered: "The quoted words differ from the judgment (under 95% similar); the redline shows exactly where.",
  Distorted: "The quotation or holding misstates the rule the court actually laid down.",
  "Verification Audit":
    "Why this citation passed or failed: whether any paragraph of the judgment (ratio or obiter) adopts the claimed principle, or whether it appears only as counsel's submission, was rejected or distinguished, or is absent.",
  "Ratio Decidendi": "The legal principle the court actually decided, the part of a judgment that binds later courts.",
  "Good Law Status":
    "Whether the proposition is still the law: checked against the Static Legislative Registry (Arbitration Amendment 2015, Specific Relief Amendment 2018) and a sample of later judgments on IndianKanoon. A clean result covers only what was checked.",
  "Quotation Accuracy": "How closely the words in the brief match the judgment: Verbatim, Paraphrased, Altered or Distorted.",
};

/** Style / label for a verdict string that may be missing or unknown (an older saved run, a half-hydrated card): never undefined. */
export function verdictStyle(verdict?: string | null) {
  return VERDICT_STYLE[(verdict ?? "") as keyof typeof VERDICT_STYLE] ?? TONE.sky;
}

export function verdictMeta(verdict?: string | null): { label: string; cls: string } {
  return VERDICT_META[(verdict ?? "") as keyof typeof VERDICT_META] ?? { label: "Semi-Verified Record", cls: "semi" };
}

/** Product tour shown to guests: real screenshots of the real app on a real verified sample brief. */
export const SHOWCASE = [
  {
    src: "/showcase/slide-1.png",
    title: "Automated Table of Authorities",
    text: "Every citation in your brief, checked against public judicial records and scored. Most serious findings come first.",
  },
  {
    src: "/showcase/slide-2.png",
    title: "Misquoted Judgment Detection",
    text: "The case is real, but does it say what your brief says? See your claim beside what the judgment actually held.",
  },
  {
    src: "/showcase/slide-3.png",
    title: "Fabricated Precedent Detection",
    text: "Citations that do not exist in the judicial record are flagged before a judge finds them for you.",
  },
  {
    src: "/showcase/slide-4.png",
    title: "Court-Ready “Seal of Trust” PDF",
    text: "A formal, indexed report with source links and an honest verification record, ready to keep on file.",
  },
];

export const JOURNEY = [
  { n: "01", title: "Sign in with Google", text: "One click. Your first draft is on us." },
  { n: "02", title: "Upload or paste", text: "PDF, DOCX or TXT. Briefs are stored encrypted, visible only to you." },
  { n: "03", title: "Watch it work", text: "Live progress, with each verdict appearing as soon as it is checked." },
  { n: "04", title: "Review and recheck", text: "Spot a typo? Correct it and verify that citation again." },
  { n: "05", title: "Export the report", text: "A formal PDF with a Table of Authorities and source links." },
];
