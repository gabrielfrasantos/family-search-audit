from pathlib import Path

import pytest

from fsaudit import names as nm
from fsaudit.audit import Options, run_audit
from fsaudit.dates import parse_text, parse_formal, written_years
from fsaudit.report import render_html, render_markdown

from .fake import domingos_family


# ---------------------------------------------------------------- names
@pytest.mark.parametrize("a,b", [
    ("Bento Ferra Moreyra", "Bento Ferreira Moreira"),
    ("Gertes Inca Silvra", "Gertrudes Ignacia Silveira"),
    ("Gertrudes Ignacia", "Gertrudes Inácia de Jesus"),
    ("Manuel Roiz dos Stos", "Manoel Rodrigues dos Santos"),
    ("Franco. Pera. Da Silvra.", "Francisco Pereira da Silveira"),
    ("Benedita Luiza do Rozario", "Benedita Luísa do Rosário"),
    ("Thereza de Souza", "Teresa de Sousa"),
    ("Joaquim José", "José Joaquim"),
])
def test_variants_match(a, b):
    assert nm.compare(a, b).level in ("exact", "variant"), nm.compare(a, b)


@pytest.mark.parametrize("a,b", [
    ("Maria da Silva", "Joana da Silva"),
    ("Antonio Bandeira", "Francisco Laranjeira"),
])
def test_mismatch(a, b):
    assert nm.compare(a, b).level == "mismatch"


def test_single_name_is_flagged_weak():
    m = nm.compare("Domingos", "Bento Ferreira Moreira")
    assert m.level == "single" and m.score < 0.8


def test_baptismal_given_name():
    assert nm.compare_given("Ritta Silvra Ferra Moreyra", "Rita Clemência de Cássia").ok


def test_search_variants_include_abbreviations():
    v = nm.search_variants("Bento Ferreira Moreira")
    assert "Bento Ferra Moreyra" in v


def test_ocr_name_search():
    toks = "filha legitima de Bento Ferra Moreyra e de Gertes Inca Silvra".split()
    assert nm.ocr_tokens_contain("Bento Ferreira Moreira", toks)[0]
    assert nm.ocr_tokens_contain("Gertrudes Ignacia Silveira", toks)[0]
    assert not nm.ocr_tokens_contain("Joaquim Silva", toks)[0]


# ---------------------------------------------------------------- dates
def test_dates():
    d = parse_text("26 de setembro de 1802")
    assert (d.year, d.month, d.day) == (1802, 9, 26)
    assert parse_text("Aos nove de 8bro de 1808").month == 10
    assert parse_text("about 1800").approx
    assert parse_text("antes de 1700").qualifier == "before"
    assert parse_formal("A+1780").approx
    assert parse_formal("+1795/+1800").qualifier == "range"
    assert parse_formal("/+1800").qualifier == "before"


def test_written_years():
    assert written_years("Aos vinte e seis de Setbro de mil Oito centos e dois anos") == [1802]
    assert written_years("mil setecentos e noventa e nove") == [1799]
    assert written_years("mil e oitocentos e oito") == [1808]


# ---------------------------------------------------------------- end to end
@pytest.fixture(scope="module")
def result():
    return run_audit(domingos_family(), "DEMO-001", Options(hints=False), log=lambda *_: None)


def codes(res, pid=None):
    return {i.code for i in res.issues if pid is None or i.person_id == pid}


def test_parent_too_young(result):
    assert "parent-too-young" in codes(result, "XXXX-001")


def test_spouses_siblings(result):
    assert "spouses-are-siblings" in codes(result, "DEMO-001")


def test_child_after_father_death(result):
    assert "born-after-parent-death" in codes(result, "LATE-001")


def test_duplicate_child(result):
    assert "possible-duplicate" in codes(result)


def test_wrong_source(result):
    msgs = [i for i in result.issues if i.code == "source-other-person"]
    assert msgs and msgs[0].person_id == "DEMO-001"


def test_record_documents_child_link(result):
    # baptism attached to the father documents Ana Gertrudes' parentage
    assert result.scores["DEMO-011"].link == 2
    ev = [e for e in result.evals["DEMO-001"] if e.source.id == "DMSR-001"][0]
    assert ev.role == "parent" and ev.supports_child == "DEMO-011"
    ev = [e for e in result.evals["DEMO-001"] if e.source.id == "DMSR-002"][0]
    assert ev.match.level == "variant"   # "Bento Ferra Moreyra"


def test_scores_are_bounded(result):
    for s in result.scores.values():
        assert 0 <= s.total <= 10
    assert result.scores["DEMO-003"].document == 1   # tree-only source
    assert result.scores["LATE-001"].document == 0


def test_leads_have_variant_links(result):
    titles = [l.title for l in result.leads]
    assert any("marriage" in t.lower() for t in titles)
    urls = " ".join(u for l in result.leads for _, u in l.links)
    assert "Domos" in urls


def test_report_renders(result, tmp_path: Path):
    html = render_html(result)
    assert "Bento Ferreira Moreira" in html and "spouses-are-siblings" in html
    assert render_markdown(result).startswith("# Tree audit")
