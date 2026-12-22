"""
Article and infobox generator for DeckenmalereiWiki.
Combines DataLoader, HtmlConverter, and citation helpers to produce
ready-to-import MediaWiki wikitext.
"""

import re
from pathlib import Path

from .artikel_modern import generate_artikel_modern
from .citations import (
    build_ref_name_mapping,
    parse_citations,
    replace_citation_refs,
)
from .converter import HtmlConverter
from .image_handler import ImageHandler
from .loader import DataLoader
from .strukturdaten import generate_strukturdaten, load_wikidata_mapping


def title_to_filename(title: str) -> str:
    """Convert an article *title* to its ``.wiki`` filename stem.

    Mirrors the sanitisation used when writing files in
    :meth:`ArticleGenerator.save_articles_to_files` so callers can map an
    output filename back to the entity that produced it.
    """
    safe_title = re.sub(r"[^\w\s,\-]", "", title).strip()
    safe_title = re.sub(r"[-\s]+", "_", safe_title)
    return safe_title


def _escape_link_text(text: str) -> str:
    """Make *text* safe as a template parameter, list item and link label."""
    text = " ".join(text.split())
    for char, entity in (
        ("{", "&#123;"),
        ("}", "&#125;"),
        ("[", "&#91;"),
        ("]", "&#93;"),
    ):
        text = text.replace(char, entity)
    return text.replace("|", "{{!}}")


def _escape_url(url: str) -> str:
    """Make *url* safe as a template parameter and external-link target."""
    return url.strip().replace(" ", "%20").replace("|", "%7C")


class ArticleGenerator:
    """Generates MediaWiki articles from loaded source data."""

    def __init__(self, loader: DataLoader, replace_non_cc_images: bool = False):
        """Initialise the generator.

        Args:
            loader: A loaded :class:`~deckenmalereiwiki.loader.DataLoader`.
            replace_non_cc_images: When ``True``, images whose ``resLicense`` is
                not a Creative Commons license are rendered via
                ``{{ExternesBild}}`` (a link to the original) instead of being
                embedded as an uploaded ``File:``, the same treatment already
                used for source-link-only providers.
        """
        self.loader = loader
        self.converter = HtmlConverter()
        self.wikidata_mapping = load_wikidata_mapping(str(loader.sources_dir))
        self.replace_non_cc_images = replace_non_cc_images
        # No MediaWiki site needed: used only to resolve image filenames so the
        # ``File:`` references match the downloaded/uploaded files' extensions.
        # ``offline`` keeps ``parse`` from querying any provider API: filenames
        # come from the local downloads and their ``{entity_id}.json`` sidecars.
        self.image_handler = ImageHandler(
            site=None, downloads_dir=Path("downloads"), offline=True
        )

    def _image_filename(self, entity_id: str, resource: dict) -> str:
        """Resolve the ``File:`` filename for *resource* (matching the upload)."""
        return self.image_handler.image_filename(
            entity_id, resource.get("resProvider", ""), resource["ID"]
        )

    def _is_external_resource(self, resource: dict) -> bool:
        """Whether *resource* is a source-link-only image (not uploaded)."""
        return self.image_handler.is_external(resource.get("resProvider", ""))

    def _use_externes_bild(self, resource: dict) -> bool:
        """Whether *resource* should be rendered via ``{{ExternesBild}}``.

        True for source-link-only providers, and — when
        :attr:`replace_non_cc_images` is enabled — also for any resource whose
        ``resLicense`` is not a Creative Commons license, so non-CC images are
        linked to their source instead of re-hosted on the wiki.
        """
        if self._is_external_resource(resource):
            return True
        if self.replace_non_cc_images:
            return not ImageHandler.is_cc_license(resource.get("resLicense", ""))
        return False

    def _externes_bild(self, resources: list[tuple[str, dict]]) -> str:
        """Render one ``{{ExternesBild}}`` call listing all *resources*.

        *resources* are ``(entity_id, resource)`` pairs referenced by link
        rather than uploaded: providers with no downloadable binary (see
        :data:`~deckenmalereiwiki.image_providers.EXTERNAL_PROVIDERS`) and,
        with :attr:`replace_non_cc_images`, non-CC-licensed images. The
        template only draws the box; the link list is written here as
        ready-made wikitext and passed as ``1=`` (explicitly named, since the
        URLs contain ``=``), so a section gets one compact list of any length.
        """
        items = []
        for entity_id, resource in resources:
            beschreibung = _escape_link_text(resource.get("appellation", ""))
            quelle = self.image_handler.resolved_source_url(
                entity_id, resource.get("resProvider", ""), resource["ID"]
            )
            if quelle:
                label = beschreibung or "Bild beim Anbieter ansehen"
                items.append(f"* [{_escape_url(quelle)} {label}]")
            elif beschreibung:
                items.append(f"* {beschreibung}")
        lines = [f"{{{{ExternesBild|anzahl={len(items)}|1=", *items, "}}"]
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Cleanup planning
    # ------------------------------------------------------------------

    def deletable_uploaded_images(
        self, max_articles: int | None = None
    ) -> list[dict[str, str]]:
        """List uploaded files that ``{{ExternesBild}}`` has made redundant.

        With :attr:`replace_non_cc_images` enabled, ``parse`` renders non-CC
        images as ``{{ExternesBild}}`` links instead of ``[[File:...]]`` embeds,
        so the binaries previously uploaded for them are no longer referenced by
        any article and can be deleted from the wiki to reclaim disk space.

        Uses the same :meth:`_use_externes_bild` decision the article body does,
        so the list cannot drift from what ``parse --replace-non-cc-images``
        actually emits. Two classes are deliberately excluded:

        * source-link-only providers (see
          :data:`~deckenmalereiwiki.image_providers.EXTERNAL_PROVIDERS`), which
          were never uploaded, so there is nothing on the wiki to delete;
        * any filename still embedded by *some* article, in case two resources
          resolve to the same ``File:`` name under different licenses.

        Returns:
            One entry per distinct filename, sorted by filename, each carrying
            ``filename``, ``entity_id``, ``resource_id``, ``provider`` and
            ``license``.
        """
        if not self.replace_non_cc_images:
            raise ValueError(
                "deletable_uploaded_images() needs a generator built with "
                "replace_non_cc_images=True; without it no uploaded image is "
                "replaced by {{ExternesBild}} and the result is always empty."
            )

        text_entities = self.loader.get_text_entities()
        if max_articles:
            text_entities = text_entities[:max_articles]

        candidates: dict[str, dict[str, str]] = {}
        still_embedded: set[str] = set()

        for entity in text_entities:
            for name_entity_id, resource in self.loader.get_entity_image_resources(
                entity["ID"]
            ):
                if not self._use_externes_bild(resource):
                    still_embedded.add(self._image_filename(name_entity_id, resource))
                    continue
                if self._is_external_resource(resource):
                    continue
                filename = self._image_filename(name_entity_id, resource)
                candidates.setdefault(
                    filename,
                    {
                        "filename": filename,
                        "entity_id": name_entity_id,
                        "resource_id": resource["ID"],
                        "provider": resource.get("resProvider", ""),
                        "license": resource.get("resLicense", ""),
                    },
                )

        return [
            candidates[name]
            for name in sorted(candidates)
            if name not in still_embedded
        ]

    # ------------------------------------------------------------------
    # Article
    # ------------------------------------------------------------------

    def generate_article(self, text_entity: dict) -> str:
        """Generate a complete MediaWiki article for *text_entity*."""
        parts_out: list[str] = []

        parts_out.append(generate_artikel_modern(self.loader, text_entity))
        parts_out.append("")
        parts_out.append(text_entity["shortText"])
        parts_out.append("")

        text_lead_entity_id, text_lead = self.loader.get_lead_resource_via_documents(
            text_entity["ID"]
        )
        if text_lead and text_lead.get("resProvider"):
            if self._use_externes_bild(text_lead):
                parts_out.append(
                    self._externes_bild([(text_lead_entity_id, text_lead)])
                )
            else:
                lead_file = self._image_filename(text_lead_entity_id, text_lead)
                parts_out.append(
                    f"[[File:{lead_file}|center|border|"
                    f"{text_lead.get('appellation', '')}]]"
                )
            parts_out.append("")

        # --- First pass: collect citations from all text parts ---
        text_parts = self.loader.get_text_parts(text_entity["ID"])
        all_citations: dict[str, str] = {}
        part_texts: dict[str, str] = {}

        for part in text_parts:
            if part.get("text"):
                cleaned, citations = parse_citations(part["text"], part["ID"])
                part_texts[part["ID"]] = cleaned
                all_citations.update(citations)
            else:
                part_texts[part["ID"]] = ""

        # Wiki style: footnotes with identical text share one <ref name>
        # (relative notes such as "Ebd." are kept separate).
        ref_name_mapping, deduplicated_citations = build_ref_name_mapping(
            all_citations, merge_duplicates=True
        )

        # --- Second pass: emit article sections ---
        used_refs: dict[str, bool] = {}

        for part in text_parts:
            # Some TEXT_PART entities are empty stubs with no appellation; skip
            # the heading for those (rather than emitting an empty "== =="),
            # while still rendering any content they happen to carry below.
            appellation = part.get("appellation", "")
            if appellation:
                eq = "=" * min(part.get("_depth", 1) + 1, 6)
                parts_out.append(f"{eq} {appellation} {eq}")
                parts_out.append("")

            documented_id = self.loader.get_documented_entity_id(part["ID"])
            if documented_id:
                qid = self.wikidata_mapping.get(documented_id)
                parts_out.append(generate_strukturdaten(documented_id, qid))
                parts_out.append("")

            # Per-part images: lead_resource first, then IMAGE resources.
            # Uploaded images go into a gallery; source-link-only providers (and,
            # with replace_non_cc_images, non-CC-licensed images) are referenced
            # in one {{ExternesBild}} link list per section instead of a File: page.
            part_lead_entity_id, part_lead = (
                self.loader.get_lead_resource_via_documents(part["ID"])
            )
            part_resources: list[tuple] = []
            if part_lead and part_lead.get("resProvider"):
                part_resources.append((part_lead_entity_id, part_lead))
            for img in self.loader.get_images(part["ID"]):
                part_resources.append((img["ID"], img))

            part_gallery: list[tuple] = []
            external_resources: list[tuple] = []
            for res_entity_id, resource in part_resources:
                if self._use_externes_bild(resource):
                    external_resources.append((res_entity_id, resource))
                else:
                    part_gallery.append(
                        (
                            self._image_filename(res_entity_id, resource),
                            resource.get("appellation", ""),
                        )
                    )

            if len(part_gallery) == 1:
                img_filename, img_caption = part_gallery[0]
                parts_out.append(f"[[File:{img_filename}|thumb|{img_caption}]]")
                parts_out.append("")
            elif part_gallery:
                parts_out.append('<gallery mode="slideshow" showthumbnails>')
                for img_filename, img_caption in part_gallery:
                    parts_out.append(f"File:{img_filename}|{img_caption}")
                parts_out.append("</gallery>")
                parts_out.append("")

            if external_resources:
                parts_out.append(self._externes_bild(external_resources))
                parts_out.append("")

            text = replace_citation_refs(
                part_texts[part["ID"]],
                part["ID"],
                deduplicated_citations,
                used_refs,
                ref_name_mapping,
            )
            parts_out.append(self.converter.convert(text))
            parts_out.append("")

        if text_entity.get("bibliography"):
            parts_out.append("== Bibliographie ==")
            bibliography_text = self.converter.convert(text_entity["bibliography"])
            # Add bullet points before each non-empty line
            lines = bibliography_text.split("\n")
            bulleted_lines = ["* " + line if line.strip() else line for line in lines]
            parts_out.append("\n".join(bulleted_lines))
            parts_out.append("")
            parts_out.append(
                "== Einzelnachweise ==\n"
            )  # Since bibliography is the last part in texts, the footnotes/einzelnachweise should come after this

        return "\n".join(parts_out)

    # ------------------------------------------------------------------
    # Batch generation
    # ------------------------------------------------------------------

    def generate_all_articles(self, max_articles: int | None = None) -> dict[str, str]:
        """Generate all (or up to *max_articles*) articles.

        Returns:
            ``{title: wikitext}`` mapping.
        """
        text_entities = self.loader.get_text_entities()
        if max_articles:
            text_entities = text_entities[:max_articles]

        print(f"\nGenerating {len(text_entities)} articles...")
        articles: dict[str, str] = {}
        for entity in text_entities:
            title = entity.get("appellation", f"Untitled_{entity['ID']}")
            articles[title] = self.generate_article(entity)
            print(f"  Generated: {title}")

        return articles

    def save_articles_to_files(
        self, output_dir: str = "output", max_articles: int | None = 500000
    ):
        """Save generated articles as individual ``.wiki`` files.

        Each article is written to disk immediately after generation so that
        progress is preserved if a later article raises an error.

        Args:
            output_dir:   Directory to write files into (created if absent).
            max_articles: Optional cap on the number of articles to process.
        """
        output_path = Path(output_dir)
        output_path.mkdir(exist_ok=True)

        text_entities = self.loader.get_text_entities()
        if max_articles:
            text_entities = text_entities[:max_articles]

        print(f"\nGenerating {len(text_entities)} articles...")
        saved = 0
        for entity in text_entities:
            title = entity.get("appellation", f"Untitled_{entity['ID']}")
            try:
                content = self.generate_article(entity)
            except Exception as e:
                print(f"  ERROR generating '{title}': {e}")
                continue
            safe_title = title_to_filename(title)
            with open(output_path / f"{safe_title}.wiki", "w", encoding="utf-8") as f:
                f.write(content)
            saved += 1
            print(f"  Generated: {title}")

        print(f"\nSaved {saved} articles to {output_dir}/")
