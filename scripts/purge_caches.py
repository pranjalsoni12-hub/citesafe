"""Remove stale citation_aliases / precedent_cache rows.

  python3 scripts/purge_caches.py                    # dry run: list rows that fail the current matching rules
  python3 scripts/purge_caches.py --yes              # delete those rows
  python3 scripts/purge_caches.py --match Sunbeam --all --yes   # delete every row mentioning Sunbeam, valid or not
  python3 scripts/purge_caches.py --db /data/citesafe.db ...    # a specific database (default: CITESAFE_DB_PATH)

The API also does the "fails the current rules" part automatically at every start."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import cachecheck, db  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", help="path to the SQLite file (default: the API's database)")
    ap.add_argument("--all", action="store_true", help="remove every matching row, not only the invalid ones")
    ap.add_argument("--match", help="only rows whose case name, citation or title contains this text")
    ap.add_argument("--yes", action="store_true", help="actually delete (otherwise a dry run)")
    a = ap.parse_args()
    path = Path(a.db) if a.db else None
    db.init_db(path)
    removed = cachecheck.sweep(path, match=a.match, everything=a.all, dry_run=not a.yes)
    verb = "Removed" if a.yes else "Would remove"
    for table, rows in removed.items():
        print(f"{verb} {len(rows)} row(s) from {table}")
        for r in rows:
            print("   -", r)
    if not a.yes and any(removed.values()):
        print("\nRe-run with --yes to delete.")


if __name__ == "__main__":
    main()
