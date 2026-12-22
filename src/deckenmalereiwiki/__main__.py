"""CLI entry point: python -m deckenmalereiwiki [parse|import]"""

import csv
import sys
from collections import Counter
from pathlib import Path

from deckenmalereiwiki.generator import ArticleGenerator, title_to_filename
from deckenmalereiwiki.image_downloader import ImageDownloader
from deckenmalereiwiki.importer import MediaWikiImporter
from deckenmalereiwiki.jats_generator import JatsArticleGenerator
from deckenmalereiwiki.loader import DataLoader


def parse_command(replace_non_cc_images: bool = False):
    """Parse data and save articles as .wiki files.

    When *replace_non_cc_images* is ``True``, images whose license is not a
    Creative Commons license are rendered as ``{{ExternesBild}}`` links to
    their source instead of being embedded as an uploaded ``File:``.
    """
    loader = DataLoader()
    loader.load_data()
    generator = ArticleGenerator(loader, replace_non_cc_images=replace_non_cc_images)
    generator.save_articles_to_files()
    print("\nDone!")


def list_deletable_images_command(output_file: str = "deletable_images.txt"):
    """Write the list of wiki files made redundant by ``{{ExternesBild}}``.

    Runs the same parse-time policy as ``parse --replace-non-cc-images``: every
    non-CC image is rendered as an ``{{ExternesBild}}`` link, so the file
    previously uploaded for it is unreferenced and can be deleted from the wiki
    to reclaim disk space. Writes one ``File:`` name per line to *output_file*
    (consumed by ``delete_wiki_images.py``) plus a ``.csv`` sidecar with the
    provider/license behind each decision.
    """
    loader = DataLoader()
    loader.load_data()
    generator = ArticleGenerator(loader, replace_non_cc_images=True)

    print("\n=== Collecting images replaced by {{ExternesBild}} ===")
    entries = generator.deletable_uploaded_images()

    out = Path(output_file)
    out.write_text("".join(f"{e['filename']}\n" for e in entries), encoding="utf-8")

    csv_path = out.with_suffix(".csv")
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["filename", "entity_id", "resource_id", "provider", "license"],
        )
        writer.writeheader()
        writer.writerows(entries)

    print(f"\n{len(entries)} file(s) can be deleted from the wiki.")
    by_license = Counter(e["license"] or "(none)" for e in entries)
    for license_value, count in by_license.most_common(10):
        print(f"  {count:>6}  {license_value}")
    print(f"\nWrote {out} and {csv_path}")
    print(f"Next: python delete_wiki_images.py {out}   (dry run; add --execute)")


def parse_jats_command(output_dir: str = "output_jats"):
    """Parse data and save articles as JATS .xml files in *output_dir*.

    Same pipeline as :func:`parse_command`, but emits JATS XML instead of
    MediaWiki wikitext and writes to ``output_jats/`` by default.
    """
    loader = DataLoader()
    loader.load_data()
    JatsArticleGenerator(loader).save_articles_to_files(output_dir=output_dir)
    print("\nDone!")


def import_command(move_renamed: bool = False):
    """Upload pre-generated .wiki files from output/ to MediaWiki.

    With *move_renamed*, wiki pages of articles whose title changed in the
    source data are first moved to the new title (matched by article ID).
    """
    importer = MediaWikiImporter()
    if importer.login():
        importer.import_from_output_folder(move_renamed=move_renamed)
        print("\n✓ Import complete!")
    else:
        print("\n✗ Import failed - could not login")


def import_templates_command():
    """Upload/update only the templates from ``templates/`` to MediaWiki."""
    importer = MediaWikiImporter()
    if not importer.login():
        print("\n✗ Import failed - could not login")
        return

    importer.import_templates()
    print("\n✓ Template import complete!")


def import_categories_command():
    """Create the category pages needed by the {{Artikel-modern}} template.

    Creates the static ``CbDD`` category plus one category per author, per
    location (the title part before the first comma), per federal state
    (``Bundesland``) and per module (``Modul N``) across all articles, mirroring
    the categories the template files each article under. Existing category
    pages are left untouched.
    """
    loader = DataLoader()
    loader.load_data()

    importer = MediaWikiImporter()
    if not importer.login():
        print("\n✗ Import failed - could not login")
        return

    importer.import_categories(loader)
    print("\n✓ Category import complete!")


def import_images_command(overwrite_existing: bool = False, cc_only: bool = False):
    """Download and upload images for all articles to MediaWiki.

    When *overwrite_existing* is ``True``, images already present on the wiki
    keep their binary but have their ``{{BildMeta}}`` description page rewritten
    with freshly built metadata. When *cc_only* is ``True``, images without a
    Creative Commons license are not uploaded (use together with
    ``parse --replace-non-cc-images``, which links them instead).
    """
    loader = DataLoader()
    loader.load_data()

    importer = MediaWikiImporter()
    if not importer.login():
        print("\n✗ Import failed - could not login")
        return

    text_entities = loader.get_text_entities()[: importer.max_articles]
    print(f"\n=== Processing images for {len(text_entities)} articles ===")
    if overwrite_existing:
        print("    (overwriting existing description pages)")
    if cc_only:
        print("    (only images with a CC license)")
    importer.image_handler.load_existing_filenames()
    skipped = 0
    for entity in text_entities:
        title = entity.get("appellation", f"Untitled_{entity['ID']}")
        print(f"\nProcessing images for: {title}")
        skipped += importer._process_entity_images(
            loader, entity, overwrite_existing=overwrite_existing, cc_only=cc_only
        )
    if cc_only:
        print(f"\nSkipped {skipped} image(s) without a CC license.")
    print("\n✓ Image import complete!")


def download_images_command(output_dir: str = "output"):
    """Download (no upload) images for the articles in *output_dir*.

    Debugging aid: requires no MediaWiki connection. For every ``.wiki`` file
    in the output folder it downloads the associated images into ``downloads/``
    and writes a ``{entity_id}.json`` metadata sidecar next to each one.
    """
    output_path = Path(output_dir)
    wiki_stems = {p.stem for p in output_path.glob("*.wiki")}
    if not wiki_stems:
        print(f"No .wiki files found in {output_path}/ — run 'parse' first.")
        return

    loader = DataLoader()
    loader.load_data()

    downloads_dir = Path("downloads")
    downloads_dir.mkdir(exist_ok=True)
    downloader = ImageDownloader(loader, downloads_dir)

    entities = [
        e
        for e in loader.get_text_entities()
        if title_to_filename(e.get("appellation", f"Untitled_{e['ID']}")) in wiki_stems
    ]
    print(
        f"\n=== Downloading images for {len(entities)} article(s) from {output_path}/ ==="
    )
    for entity in entities:
        title = entity.get("appellation", f"Untitled_{entity['ID']}")
        print(f"\nDownloading images for: {title}")
        downloader.download_entity_images(entity)
    print("\n✓ Image download complete!")


def main():
    """Main entry point with subcommand support."""
    if len(sys.argv) > 1:
        command = sys.argv[1]
        if command == "parse":
            replace_non_cc = "--replace-non-cc-images" in sys.argv[2:]
            parse_command(replace_non_cc_images=replace_non_cc)
        elif command == "parse-jats":
            parse_jats_command()
        elif command == "list-deletable-images":
            rest = [a for a in sys.argv[2:] if not a.startswith("-")]
            list_deletable_images_command(rest[0] if rest else "deletable_images.txt")
        elif command == "import":
            import_command(move_renamed="--move-renamed" in sys.argv[2:])
        elif command == "import-templates":
            import_templates_command()
        elif command == "import-categories":
            import_categories_command()
        elif command == "import-images":
            overwrite = any(
                arg in ("--overwrite", "--overwrite-descriptions")
                for arg in sys.argv[2:]
            )
            import_images_command(
                overwrite_existing=overwrite, cc_only="--cc-only" in sys.argv[2:]
            )
        elif command == "download-images":
            download_images_command()
        else:
            print(f"Unknown command: {command}")
            print(
                "Usage: python -m deckenmalereiwiki "
                "[parse [--replace-non-cc-images]|parse-jats|import [--move-renamed]|"
                "import-templates|import-categories|"
                "import-images [--overwrite-descriptions] [--cc-only]|"
                "download-images|list-deletable-images [outfile]]"
            )
            sys.exit(1)
    else:
        # Default: parse only (no wiki upload). Resolving image extensions may
        # query the BADW EasyDB API for not-yet-downloaded images; bildindex
        # images and already-downloaded files resolve offline.
        parse_command()


if __name__ == "__main__":
    main()
