export const EYEBROW = "BUILT BY A LITIGATOR TO ELIMINATE AI-HALLUCINATED CITATIONS";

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
    text: "The citation, reporter volume, or bench was invented out of thin air. It simply does not exist on IndianKanoon.",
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
  { name: "Single Brief", price: "₹49", period: "one time", features: ["Instant 1-brief vetting"], featured: false },
  { name: "Chamber Monthly", price: "₹599", period: "/ month", features: ["Up to 15 briefs", "~₹40 per brief"], featured: true },
  { name: "Senior Counsel", price: "₹999", period: "/ month", features: ["Up to 30 briefs", "Priority queue"], featured: false },
];

export const VERDICT_META = {
  VERIFIED_GOOD_LAW: { label: "Verified Good Law", cls: "verified" },
  MISQUOTED_JUDGMENT: { label: "Misquoted Judgment", cls: "misquoted" },
  FABRICATED_PRECEDENT: { label: "Fabricated Precedent", cls: "fabricated" },
} as const;

/** Tailwind class sets per verdict (spelled out so the compiler can see every class). */
export const VERDICT_STYLE = {
  VERIFIED_GOOD_LAW: {
    bar: "border-l-emerald-600",
    badge: "bg-[#DCFCE7] text-[#15803D] border-[#86EFAC]",
    text: "text-[#15803D]",
    bg: "bg-[#DCFCE7]",
  },
  MISQUOTED_JUDGMENT: {
    bar: "border-l-amber-500",
    badge: "bg-[#FEF3C7] text-[#B45309] border-[#FCD34D]",
    text: "text-[#B45309]",
    bg: "bg-[#FEF3C7]",
  },
  FABRICATED_PRECEDENT: {
    bar: "border-l-red-600",
    badge: "bg-[#FEE2E2] text-[#B91C1C] border-[#FCA5A5]",
    text: "text-[#B91C1C]",
    bg: "bg-[#FEE2E2]",
  },
} as const;
