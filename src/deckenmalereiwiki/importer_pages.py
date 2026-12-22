"""
Page, template and article publishing for :class:`MediaWikiImporter`.
"""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import pywikibot
from pywikibot.site import APISite

from .wikitext import sanitize_wikitext

# Articles of the old corpus are tagged with this category and must never be
# overwritten by the importer.
PROTECTED_CATEGORY = "CBD"

# The deckenmalerei.eu TEXT id an article carries in its {{Artikel-modern}}
# call ("| ID = <uuid>"); it identifies an article across title changes.
_ARTICLE_ID_PATTERN = re.compile(
    r"\{\{\s*Artikel-modern\b.*?\|\s*ID\s*=\s*([^\s|}]+)", flags=re.DOTALL
)

MOVE_SUMMARY = "Titel an die aktuelle Fassung auf deckenmalerei.eu angepasst"


def article_id(wikitext: str) -> str | None:
    """Return the ``{{Artikel-modern}}`` ``ID`` of *wikitext*, or ``None``."""
    match = _ARTICLE_ID_PATTERN.search(wikitext)
    return match.group(1) if match else None


def normalize_title(title: str) -> str:
    """Normalise *title* the way MediaWiki does (spaces, first letter upper)."""
    title = " ".join(title.replace("_", " ").split())
    return title[:1].upper() + title[1:]


@dataclass
class MovePlan:
    """Result of :func:`plan_article_moves`."""

    moves: list[tuple[str, str]] = field(default_factory=list)
    """``(old_title, new_title)`` pairs to move on the wiki."""
    ambiguous: list[tuple[str, list[str]]] = field(default_factory=list)
    """``(new_title, wiki_titles)``: several wiki pages carry the article's ID."""
    orphaned: list[tuple[str, str]] = field(default_factory=list)
    """``(id, wiki_title)``: wiki articles whose ID is not in the local output."""


def plan_article_moves(
    articles: dict[str, str], wiki_ids: dict[str, list[str]]
) -> MovePlan:
    """Work out which wiki pages must move to follow renamed articles.

    *articles* maps local titles to their wikitext; *wiki_ids* maps each
    article ID found on the wiki to the titles of the pages carrying it. An
    article whose ID sits on exactly one wiki page under a different title is
    planned as a move from that title. If several wiki pages carry the ID and
    none of them already has the new title, the case is ambiguous and left
    alone. Wiki articles whose ID no longer occurs locally are reported as
    orphaned (the source dropped the article or gave it a new ID).
    """
    plan = MovePlan()
    local_ids: set[str] = set()
    for title, text in articles.items():
        aid = article_id(text)
        if not aid:
            continue
        local_ids.add(aid)
        new_title = normalize_title(title)
        wiki_titles = wiki_ids.get(aid, [])
        if not wiki_titles or new_title in map(normalize_title, wiki_titles):
            continue
        if len(wiki_titles) == 1:
            plan.moves.append((wiki_titles[0], new_title))
        else:
            plan.ambiguous.append((new_title, sorted(wiki_titles)))
    for aid, wiki_titles in sorted(wiki_ids.items()):
        if aid not in local_ids:
            plan.orphaned.extend((aid, t) for t in sorted(wiki_titles))
    return plan


class PageImportMixin:
    """Create/overwrite main-namespace pages, templates and articles.

    Mixed into :class:`~deckenmalereiwiki.importer.MediaWikiImporter`, which
    provides the ``self.site`` attribute these methods rely on.
    """

    site: APISite

    def _is_old_corpus(self, page: "pywikibot.Page") -> bool:
        """Whether *page* belongs to the protected old corpus.

        Old-corpus articles carry :data:`PROTECTED_CATEGORY` and must not be
        overwritten. New pages (and any page whose categories can't be read)
        are treated as not protected.
        """
        try:
            if not page.exists():
                return False
            return any(
                cat.title(with_ns=False) == PROTECTED_CATEGORY
                for cat in page.categories()
            )
        except Exception as e:
            print(f"  Could not read categories for {page.title()}: {e}")
            return False

    def create_or_update_page(
        self, title: str, content: str, summary: str = "Automatischer Import"
    ) -> bool:
        """Create or overwrite *title* with *content*. Returns ``True`` on success.

        Existing pages tagged with :data:`PROTECTED_CATEGORY` (the old corpus)
        are left untouched.
        """
        try:
            page = pywikibot.Page(self.site, title)
            if self._is_old_corpus(page):
                print(
                    f"  Skipped (old corpus, Kategorie:{PROTECTED_CATEGORY}): {title}"
                )
                return True
            page.text = sanitize_wikitext(content)
            page.save(summary=summary)
            print(f"  Updated: {title}")
            return True
        except Exception as e:
            print(f"  Failed to update {title}: {e}")
            return False

    def import_templates(self, templates_dir: str = "templates"):
        """Upload/update every ``.wiki`` template in *templates_dir*.

        Each file is published to ``Template:<title>`` where the title is the
        filename stem with underscores turned into spaces (e.g.
        ``Infobox_Deckenmalerei.wiki`` → ``Template:Infobox Deckenmalerei``).
        """
        folder = Path(templates_dir)
        if not folder.is_dir():
            print(f"Templates folder not found: {folder}")
            return

        template_files = sorted(folder.glob("*.wiki"))
        if not template_files:
            print(f"No .wiki templates found in {folder}")
            return

        print(f"\n=== Importing {len(template_files)} templates from {folder}/ ===")
        success = 0
        for tf in template_files:
            title = f"Template:{tf.stem.replace('_', ' ')}"
            content = tf.read_text(encoding="utf-8")
            if self.create_or_update_page(title, content, summary="Vorlagen-Import"):
                success += 1
        print(f"Successfully imported {success}/{len(template_files)} templates")

        self.import_pages()

    def import_pages(self, pages_dir: str = "pages"):
        """Upload/update every ``.wiki`` page in *pages_dir* (main namespace).

        Unlike :meth:`import_templates` these are published under their bare
        title (filename stem, underscores → spaces) with no ``Template:``
        prefix, e.g. ``Hauptseite.wiki`` → the main page ``Hauptseite``.
        """
        folder = Path(pages_dir)
        if not folder.is_dir():
            print(f"Pages folder not found: {folder}")
            return

        page_files = sorted(folder.glob("*.wiki"))
        if not page_files:
            print(f"No .wiki pages found in {folder}")
            return

        print(f"\n=== Importing {len(page_files)} pages from {folder}/ ===")
        success = 0
        for pf in page_files:
            title = pf.stem.replace("_", " ")
            content = pf.read_text(encoding="utf-8")
            if self.create_or_update_page(title, content, summary="Seiten-Import"):
                success += 1
        print(f"Successfully imported {success}/{len(page_files)} pages")

    def wiki_article_ids(self) -> dict[str, list[str]]:
        """Map each article ID on the wiki to the main-namespace pages carrying it.

        Reads every non-redirect page in the main namespace (content is fetched
        in batches) and extracts the ``{{Artikel-modern}}`` ``ID``.
        """
        ids: dict[str, list[str]] = defaultdict(list)
        for page in self.site.allpages(namespace=0, filterredir=False, content=True):
            aid = article_id(page.text)
            if aid:
                ids[aid].append(page.title())
        return dict(ids)

    def move_renamed_articles(self, articles: dict[str, str]) -> None:
        """Move wiki pages of renamed articles to their new titles.

        Matches articles by their ``{{Artikel-modern}}`` ``ID`` (see
        :func:`plan_article_moves`) and moves each page with its history,
        leaving a redirect at the old title. Pages of the protected old corpus
        are never moved, and a move onto an existing non-redirect page is
        skipped. Orphaned and ambiguous pages are only reported.
        """
        print("\n=== Looking for renamed articles ===")
        plan = plan_article_moves(articles, self.wiki_article_ids())
        moved = 0
        for old_title, new_title in plan.moves:
            page = pywikibot.Page(self.site, old_title)
            target = pywikibot.Page(self.site, new_title)
            try:
                if self._is_old_corpus(page):
                    print(f"  Skipped move (old corpus): {old_title}")
                    continue
                if target.exists() and not target.isRedirectPage():
                    print(f"  Skipped move, target exists: {old_title} → {new_title}")
                    continue
                page.move(new_title, reason=MOVE_SUMMARY, noredirect=False)
                print(f"  Moved: {old_title} → {new_title}")
                moved += 1
            except Exception as e:
                print(f"  Failed to move {old_title} → {new_title}: {e}")
        for new_title, wiki_titles in plan.ambiguous:
            print(f"  Ambiguous, not moved: {new_title} ← {', '.join(wiki_titles)}")
        print(f"Moved {moved}/{len(plan.moves)} renamed articles")
        if plan.orphaned:
            print(
                f"\n{len(plan.orphaned)} wiki article(s) whose ID is no longer in "
                "the source data (not changed):"
            )
            for aid, title in plan.orphaned:
                print(f"  {title}  (ID {aid})")

    def import_articles(self, articles: dict[str, str]):
        """Push *articles* dict ``{title: wikitext}`` to MediaWiki."""
        print(f"\nImporting {len(articles)} articles...")
        success = 0
        for title, content in articles.items():
            if self.create_or_update_page(title, content):
                success += 1
        print(f"\nSuccessfully imported {success}/{len(articles)} articles")
