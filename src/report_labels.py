"""Section titles shared by the PDF report and the web results page (`citesafe-web/src/lib/labels.ts` carries the same strings; a test
fails on any drift), so a lawyer finds the same section under the same name in both."""
CLAIMED = "Claimed in brief"
COURT_HELD = "Court Held"
EXCERPT = "Exact excerpt from the judgment"
GOOD_LAW = "Good Law Status"
CASE_ASSIST = "Recommended authorities"
FORTIFIER = "Fortify Your Brief (Recommended Additional Grounds)"
HYGIENE = "Brief Hygiene Notes"
COMMENTARY = "Practice Notes & Articles"
# a suggested authority (Case Assist replacement, Fortifier support, better alternative) whose later-treatment check could not run
NOT_CHECKED = "Later treatment not checked: confirm this authority is still good law before relying on it."

ALL = {"CLAIMED": CLAIMED, "COURT_HELD": COURT_HELD, "EXCERPT": EXCERPT, "GOOD_LAW": GOOD_LAW, "CASE_ASSIST": CASE_ASSIST,
       "FORTIFIER": FORTIFIER, "HYGIENE": HYGIENE, "COMMENTARY": COMMENTARY,
       "NOT_CHECKED": NOT_CHECKED}
