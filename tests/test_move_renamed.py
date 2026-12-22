"""Tests for matching renamed articles to their wiki pages (import --move-renamed)."""

from deckenmalereiwiki.importer_pages import article_id, plan_article_moves


def _article(aid: str) -> str:
    return (
        f"{{{{Artikel-modern\n| AutorIn1 = X\n| Titel = T\n| ID = {aid}\n}}}}\n\nText"
    )


def test_article_id_reads_the_artikel_modern_id():
    assert article_id(_article("7dce69d1-c0d0")) == "7dce69d1-c0d0"
    assert article_id("{{Strukturdaten|entity_id=abc}}\n| ID = nope") is None


def test_renamed_article_is_moved_from_its_old_title():
    articles = {"Lüneburg, ehem Haus Am Berge 18": _article("a")}
    wiki = {"a": ["Lüneburg, Haus Am Berge 18"]}
    plan = plan_article_moves(articles, wiki)
    assert plan.moves == [
        ("Lüneburg, Haus Am Berge 18", "Lüneburg, ehem Haus Am Berge 18")
    ]
    assert plan.orphaned == []


def test_unchanged_and_new_articles_are_not_moved():
    articles = {
        "Kronwinkl, Schloss": _article("a"),
        "Passau, Schustergasse 4": _article("b"),
    }
    wiki = {"a": ["Kronwinkl, Schloss"]}
    assert plan_article_moves(articles, wiki).moves == []


def test_titles_are_compared_like_mediawiki():
    articles = {"kronwinkl,_Schloss": _article("a")}
    wiki = {"a": ["Kronwinkl, Schloss"]}
    assert plan_article_moves(articles, wiki).moves == []


def test_id_on_several_pages_is_ambiguous_unless_one_has_the_new_title():
    articles = {"Neu": _article("a")}
    plan = plan_article_moves(articles, {"a": ["Alt 1", "Alt 2"]})
    assert plan.moves == []
    assert plan.ambiguous == [("Neu", ["Alt 1", "Alt 2"])]
    assert plan_article_moves(articles, {"a": ["Alt 1", "Neu"]}).ambiguous == []


def test_wiki_articles_missing_locally_are_orphaned():
    plan = plan_article_moves({"A": _article("a")}, {"a": ["A"], "gone": ["Weg"]})
    assert plan.orphaned == [("gone", "Weg")]
