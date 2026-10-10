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

export const TIERS = [
  {
    name: "Single Draft",
    price: "Pay-as-you-go",
    period: "1 brief (maximum 8 citations per brief)",
    features: [
      "Official court record matching",
      "Proprietary reporter resolution (ITR, SCC, MANU)",
      "Downloadable Citation Verification Report",
      "Instant turnaround",
    ],
    cta: "Verify Single Draft",
    featured: false,
  },
  {
    name: "15 Drafts",
    price: "₹599",
    period: "15 briefs (maximum 8 citations per brief)",
    features: [
      "Full proposition check & existence audits",
      "Multi-draft tracking",
      "Downloadable PDF audit reports",
      "Priority verification queue",
    ],
    cta: "Get 15 Drafts Pack",
    featured: true,
  },
  {
    name: "Chamber Pack",
    price: "₹999",
    period: "Up to 30 briefs (maximum 8 citations per brief)",
    features: [
      "Full chamber capacity",
      "Complete proposition & misquotation checking",
      "Comprehensive report history",
      "Priority queue processing",
    ],
    cta: "Get 30 Briefs Pack",
    featured: false,
  },
];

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

export const VERDICT_STYLE = {
  VERIFIED_GOOD_LAW: TONE.green,
  EXISTENCE_CONFIRMED: TONE.green,
  MISQUOTED_JUDGMENT: TONE.amber,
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
  "Ratio Decidendi": "The legal principle the court actually decided, the part of a judgment that binds later courts.",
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
