#!/usr/bin/env python3
"""Delete the wiki files listed by ``list-deletable-images`` to reclaim disk space.

Companion to ``python -m deckenmalereiwiki list-deletable-images``, which writes
one ``File:`` name per line for every image now rendered as an
``{{ExternesBild}}`` link instead of an uploaded ``File:`` embed.

Dry run by default — nothing is touched until ``--execute`` is passed.

ORDER MATTERS. Files still embedded in a live article are skipped, so the
re-rendered articles must reach the wiki *before* the deletions, or every
candidate is reported as ``IN USE`` and nothing is freed::

    python -m deckenmalereiwiki parse --replace-non-cc-images
    python -m deckenmalereiwiki import            # publish the {{ExternesBild}} articles
    python -m deckenmalereiwiki list-deletable-images
    python delete_wiki_images.py                  # dry run, review the summary
    python delete_wiki_images.py --execute

IMPORTANT: deleting a file through the API does NOT free disk space on its own.
MediaWiki moves the binary into ``images/deleted/`` and records it in the
``filearchive`` table so it stays undeletable-able. To actually reclaim the
bytes, run the maintenance script afterwards (see --help output).

The account used needs the ``delete`` right; ``user-config.py`` points at
``CbDDBot``, so pass ``--user Admin`` (or whichever sysop account) unless the
bot itself is a sysop.
"""

import argparse
import sys
from pathlib import Path

import pywikibot
from pywikibot.exceptions import Error as PywikibotError

DEFAULT_REASON = (
    "Nicht-CC-Bild, wird als {{ExternesBild}} verlinkt statt eingebunden "
    "(Speicherplatz freigeben)"
)

RECLAIM_HINT = """
Deleted pages do NOT free disk space yet — the binaries now sit in
images/deleted/. To actually reclaim the bytes, run inside the MediaWiki
container:

  docker compose exec mediawiki php maintenance/run.php deleteArchivedFiles --delete

Verify the reclaimed space with:

  docker compose exec mediawiki du -sh /var/www/html/images
"""


def read_filenames(list_file: Path) -> list[str]:
    """Return the ``File:`` names in *list_file* (one per line, ``#`` comments)."""
    names: list[str] = []
    for raw in list_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            names.append(line.removeprefix("File:").removeprefix("Datei:"))
    return names


def delete_file(site, filename: str, reason: str, execute: bool, force: bool) -> str:
    """Delete one file page. Returns an outcome tag for the summary counters.

    Skips anything still transcluded or embedded somewhere (unless *force*):
    the list is generated offline, so an in-use file means the wiki and the
    freshly parsed articles disagree and deleting would break a live page.
    """
    page = pywikibot.FilePage(site, f"File:{filename}")

    try:
        if not page.exists():
            print(f"  missing   {filename}")
            return "missing"

        if not force:
            in_use = list(page.using_pages(total=1))
            if in_use:
                print(f"  IN USE    {filename} — used by {in_use[0].title()}, skipping")
                return "in_use"

        if not execute:
            print(f"  would rm  {filename}")
            return "would_delete"

        page.delete(reason=reason, prompt=False, mark=False, deletetalk=True)
        print(f"  deleted   {filename}")
        return "deleted"

    except Exception as e:
        # Deliberately broad: one bad title or transient API/network error must
        # not abort a run of several thousand deletions.
        print(f"  FAILED    {filename}: {e}")
        return "failed"


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=RECLAIM_HINT,
    )
    parser.add_argument(
        "list_file",
        nargs="?",
        default="deletable_images.txt",
        type=Path,
        help="file with one File: name per line (default: deletable_images.txt)",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="actually delete; without this the script only reports what it would do",
    )
    parser.add_argument(
        "--user",
        help="override the pywikibot username (needs the 'delete' right, e.g. Admin)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        help="process at most this many files (useful for a first cautious batch)",
    )
    parser.add_argument(
        "--reason", default=DEFAULT_REASON, help="deletion summary recorded in the log"
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="delete even files still embedded in a page (dangerous; leaves red links)",
    )
    args = parser.parse_args()

    if not args.list_file.is_file():
        print(f"List file not found: {args.list_file}")
        print("Run: python -m deckenmalereiwiki list-deletable-images")
        return 1

    filenames = read_filenames(args.list_file)
    if args.limit:
        filenames = filenames[: args.limit]
    if not filenames:
        print(f"No filenames in {args.list_file} — nothing to do.")
        return 0

    if args.user:
        pywikibot.config.usernames["deckenmalerei"]["deckenmalerei"] = args.user

    site = pywikibot.Site()
    try:
        site.login()
    except PywikibotError as e:
        print(f"Login failed: {e}")
        return 1
    print(f"Logged in as {site.username()} on {site}")

    if args.execute and "delete" not in site.userinfo.get("rights", []):
        print(
            f"\n✗ {site.username()} does not have the 'delete' right. "
            "Re-run with --user <sysop account>."
        )
        return 1

    mode = "DELETING" if args.execute else "DRY RUN (nothing will be deleted)"
    print(f"\n=== {mode}: {len(filenames)} file(s) from {args.list_file} ===")

    counts: dict[str, int] = {}
    for filename in filenames:
        outcome = delete_file(site, filename, args.reason, args.execute, args.force)
        counts[outcome] = counts.get(outcome, 0) + 1

    print("\n=== Summary ===")
    for outcome, count in sorted(counts.items()):
        print(f"  {outcome:>13}: {count}")

    if args.execute and counts.get("deleted"):
        print(RECLAIM_HINT)
    elif not args.execute:
        print("\nRe-run with --execute to perform the deletions.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
