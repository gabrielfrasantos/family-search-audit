from pathlib import Path

import pytest

from fsaudit import names as nm
from fsaudit.audit import Options, run_audit
from fsaudit.dates import parse_text, parse_formal, written_years
from fsaudit.report import render_html, render_markdown

from .fake import domingos_family


# ---------------------------------------------------------------- names
@pytest.mark.parametrize("a,b", [
    ("Domos Pera dos Stos", "Domingos Pereira dos Santos"),
    ("Anna Inca Franca", "Anna Ignacia Franca"),
    ("Anna Ignacia", "Ana Inácia de Jesus"),
    ("Manuel Roiz dos Stos", "Manoel Rodrigues dos Santos"),
    ("Franco. Pera. Da Silvra.", "Francisco Pereira da Silveira"),
    ("Maria Luiza do Rozario", "Maria Luísa do Rosário"),
    ("Thereza de Souza", "Teresa de Sousa"),
    ("Joaquim José", "José Joaquim"),
])
def test_variants_match(a, b):
    assert nm.compare(a, b).level in ("exact", "variant"), nm.compare(a, b)


@pytest.mark.parametrize("a,b", [
    ("Maria da Silva", "Joana da Silva"),
    ("Antonio Carneiro", "Francisco Laranjeira"),
])
def test_mismatch(a, b):
    assert nm.compare(a, b).level == "mismatch"


def test_single_name_is_flagged_weak():
    m = nm.compare("Domingos", "Domingos Pereira dos Santos")
    assert m.level == "single" and m.score < 0.8


def test_baptismal_given_name():
    assert nm.compare_given("Ritta Franca Pera dos Stos", "Rita Adriana de Cássia").ok


def test_search_variants_include_abbreviations():
    v = nm.search_variants("Domingos Pereira dos Santos")
    assert "Domos Pera dos Stos" in v


def test_ocr_name_search():
    toks = "filha legitima de Domos Pera dos Stos e de Anna Inca Franca".split()
    assert nm.ocr_tokens_contain("Domingos Pereira dos Santos", toks)[0]
    assert nm.ocr_tokens_contain("Anna Ignacia Franca", toks)[0]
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
    return run_audit(domingos_family(), "L27G-L7Y", Options(hints=False), log=lambda *_: None)


def codes(res, pid=None):
    return {i.code for i in res.issues if pid is None or i.person_id == pid}


def test_parent_too_young(result):
    assert "parent-too-young" in codes(result, "XXXX-001")


def test_spouses_siblings(result):
    assert "spouses-are-siblings" in codes(result, "L27G-L7Y")


def test_child_after_father_death(result):
    assert "born-after-parent-death" in codes(result, "LATE-001")


def test_duplicate_child(result):
    assert "possible-duplicate" in codes(result)


def test_wrong_source(result):
    msgs = [i for i in result.issues if i.code == "source-other-person"]
    assert msgs and msgs[0].person_id == "L27G-L7Y"


def test_record_documents_child_link(result):
    # baptism attached to the father documents Ana Gertrudes' parentage
    assert result.scores["G9BL-NCH"].link == 2
    ev = [e for e in result.evals["L27G-L7Y"] if e.source.id == "WV6Q-QRD"][0]
    assert ev.role == "parent" and ev.supports_child == "G9BL-NCH"
    ev = [e for e in result.evals["L27G-L7Y"] if e.source.id == "WV6Q-QTC"][0]
    assert ev.match.level == "variant"   # "Domos Pera dos Stos"


def test_scores_are_bounded(result):
    for s in result.scores.values():
        assert 0 <= s.total <= 10
    assert result.scores["GK6V-KPJ"].document == 1   # tree-only source
    assert result.scores["LATE-001"].document == 0


def test_leads_have_variant_links(result):
    titles = [l.title for l in result.leads]
    assert any("marriage" in t.lower() for t in titles)
    urls = " ".join(u for l in result.leads for _, u in l.links)
    assert "Domos" in urls


def test_report_renders(result, tmp_path: Path):
    html = render_html(result)
    assert "Domingos Pereira dos Santos" in html and "spouses-are-siblings" in html
    assert render_markdown(result).startswith("# Tree audit")
