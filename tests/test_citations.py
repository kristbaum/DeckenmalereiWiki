"""Unit tests for citation parsing and reference replacement."""

from deckenmalereiwiki.citations import parse_citations, replace_citation_refs


def test_bare_bracket_definitions():
    text = (
        "<p>Body text.[1]</p>"
        "<p>[1] Vollmer, Restaurierungsgeschichte, 1997, S. 108.</p>"
        "<p>[2] Steichele, Augsburg, 1864, S. 654f.</p>"
    )
    cleaned, citations = parse_citations(text, "part")
    assert citations == {
        "part_1": "Vollmer, Restaurierungsgeschichte, 1997, S. 108.",
        "part_2": "Steichele, Augsburg, 1864, S. 654f.",
    }
    assert cleaned == "<p>Body text.[1]</p>"


def test_anchored_footnote_definitions():
    """Markers wrapped in #_ftnref / #_ftn anchors are captured too."""
    base = "http://www.deckenmalerei.eu/edit/abc"
    text = (
        f'<p>Body text.<a href="{base}#_ftn1">[1]</a></p>'
        f'<p><a href="{base}#_ftnref1">[1]</a>Gross 2018b.</p>'
        f'<p><a href="{base}#_ftnref2">[2]</a>Dazu ausführlich: Hinterkeuser 2018.</p>'
    )
    cleaned, citations = parse_citations(text, "part")
    assert citations == {
        "part_1": "Gross 2018b.",
        "part_2": "Dazu ausführlich: Hinterkeuser 2018.",
    }
    # The inline anchor in the body is normalized to a bare "[1]" marker so the
    # replacement pass can turn it into a <ref> tag, and no anchor markup leaks.
    assert cleaned == "<p>Body text.[1]</p>"
    assert "#_ftn" not in cleaned


def test_anchored_refs_become_ref_tags():
    base = "http://www.deckenmalerei.eu/edit/abc"
    text = (
        f'<p>Body text.<a href="{base}#_ftn1">[1]</a></p>'
        f'<p><a href="{base}#_ftnref1">[1]</a>Gross 2018b.</p>'
    )
    cleaned, citations = parse_citations(text, "part")

    used_refs = {}
    result = replace_citation_refs(cleaned, "part", citations, used_refs)
    assert result == '<p>Body text.<ref name="part_1">Gross 2018b.</ref></p>'


def test_page_local_cbdd_anchors():
    """The 2026_12 dump uses "#cbdd-fn-<id>-<n>" / "#cbdd-fnref-<id>-<n>" anchors."""
    fn = "#cbdd-fn-abc-1"
    fnref = "#cbdd-fnref-abc-1"
    text = (
        f'<p>Body text.<a href="{fn}" id="cbdd-fnref-abc-1">[1]</a> More.'
        f'<a href="#cbdd-fn-abc-2_2" id="cbdd-fnref-abc-2_2">[2]</a></p>'
        f'<p><a href="{fnref}" id="cbdd-fn-abc-1">[1]</a>Gross 2018b.</p>'
        f'<p><a href="#cbdd-fnref-abc-2_2" id="cbdd-fn-abc-2_2">[2]</a>Hinterkeuser 2018.</p>'
    )
    cleaned, citations = parse_citations(text, "part")
    assert citations == {"part_1": "Gross 2018b.", "part_2": "Hinterkeuser 2018."}
    assert cleaned == "<p>Body text.[1] More.[2]</p>"


def test_malformed_footnote_anchors():
    """Bare "<a>" anchors and brackets split across anchors still form markers."""
    text = (
        "<p>A<a>[1]</a> B"
        '<a href="#cbdd-fn-x-2" id="cbdd-fnref-x-2">[2</a>] C'
        '[<a href="#cbdd-fn-x-3" id="cbdd-fnref-x-3">3]</a> D'
        '<a href="#cbdd-fn-x-4">[</a><a href="#cbdd-fn-x-4">4]</a> E'
        "[5<a>]</a></p>"
    )
    cleaned, _ = parse_citations(text, "part")
    assert cleaned == "<p>A[1] B[2] C[3] D[4] E[5]</p>"


def test_text_without_citations_is_untouched():
    text = "<p>Just some prose with no references.</p>"
    cleaned, citations = parse_citations(text, "part")
    assert citations == {}
    assert cleaned == text
