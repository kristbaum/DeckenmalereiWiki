"""Tests for the {{ExternesBild}} link list (generator call and template)."""

import re
from pathlib import Path

from deckenmalereiwiki.generator import ArticleGenerator
from deckenmalereiwiki.image_handler import ImageHandler

OUTPUT_DIR = Path(__file__).parent.parent / "output"
TEMPLATE = Path(__file__).parent.parent / "templates" / "ExternesBild.wiki"


def _generator() -> ArticleGenerator:
    """An ArticleGenerator with just enough state to render ExternesBild calls."""
    generator = ArticleGenerator.__new__(ArticleGenerator)
    generator.image_handler = ImageHandler(
        site=None, downloads_dir=Path("/nonexistent"), offline=True
    )
    return generator


def _resource(n: int, appellation: str = "") -> tuple[str, dict]:
    return (
        f"entity-{n}",
        {
            "ID": f"res-{n}",
            "resProvider": f"http://kk.haum-bs.de/?id=bild-{n}",
            "appellation": appellation or f"Bild {n}",
        },
    )


def test_one_call_lists_all_resources():
    generator = _generator()
    resources = [_resource(n) for n in range(1, 251)]
    call = generator._externes_bild(resources)
    lines = call.split("\n")
    # The list is passed as an explicitly named "1=" because URLs contain "=".
    assert lines[0] == "{{ExternesBild|anzahl=250|1="
    assert lines[-1] == "}}"
    for (entity_id, resource), line in zip(resources, lines[1:-1], strict=True):
        quelle = generator.image_handler.resolved_source_url(
            entity_id, resource["resProvider"], resource["ID"]
        )
        assert line == f"* [{quelle} {resource['appellation']}]"


def test_entries_without_link_or_description():
    generator = _generator()
    no_link = ("e", {"ID": "r", "resProvider": "", "appellation": "Nur Text"})
    call = generator._externes_bild([no_link, _resource(2, appellation=" ")])
    assert "\n* Nur Text\n" in call
    assert " Bild beim Anbieter ansehen]" in call


def test_descriptions_are_escaped_for_template_and_link():
    call = _generator()._externes_bild(
        [_resource(1, "Allegorie | Sommer [Detail] {{x}}")]
    )
    assert "Allegorie {{!}} Sommer &#91;Detail&#93; &#123;&#123;x&#125;&#125;]" in call


def test_template_renders_the_list_parameter():
    template = TEMPLATE.read_text(encoding="utf-8")
    includeonly = template[: template.index("</includeonly>")]
    # The list must start on its own line so "*" items become a list.
    assert "\n{{{1|}}}\n" in includeonly
    assert "{{{anzahl|1}}}" in includeonly


def test_articles_have_at_most_one_externes_bild_per_section():
    for path in OUTPUT_DIR.glob("*.wiki"):
        sections = re.split(
            r"^=+ .* =+$", path.read_text(encoding="utf-8"), flags=re.MULTILINE
        )
        for section in sections:
            assert section.count("{{ExternesBild") <= 1, path.name
