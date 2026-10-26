/** Section titles shared with the PDF report (src/report_labels.py carries the same strings; a test fails on any drift). */
export const LABELS = {
  CLAIMED: "Claimed in brief",
  COURT_HELD: "Court Held",
  EXCERPT: "Exact excerpt from the judgment",
  GOOD_LAW: "Good Law Status",
  CASE_ASSIST: "Recommended authorities",
  FORTIFIER: "Fortify Your Brief (Recommended Additional Grounds)",
  HYGIENE: "Brief Hygiene Notes",
  COMMENTARY: "Practice Notes & Articles",
  NOT_CHECKED: "Later treatment not checked: confirm this authority is still good law before relying on it.",
} as const;
