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


# ---------------------------------------------------------------- regressions
from fsaudit.model import Person, Persona  # noqa: E402

from .fake import gx_fact, gx_person  # noqa: E402


def test_parents_of_focus_have_their_own_parents_loaded():
    c = domingos_family()
    c.add(gx_person("GP-1", "Antonio Pereira", "Male"))
    c.add(gx_person("GP-2", "Joana Maria", "Female"))
    c.child_of("XXXX-001", "GP-1", "GP-2")
    r = run_audit(c, "L27G-L7Y", Options(hints=False), log=lambda *_: None)
    assert r.scores["XXXX-001"].link == 1               # was 0: "no parents in tree"
    assert not any(l.title.startswith("Identify the parents of Manoel") for l in r.leads)
    assert r.scores["XXXX-002"].link == 0               # really has no parents


def test_child_in_two_parent_sets_is_not_its_own_duplicate():
    c = domingos_family()
    c.child_of("G9BL-NCH", "L27G-L7Y")
    r = run_audit(c, "L27G-L7Y", Options(hints=False), log=lambda *_: None)
    assert [x for x, _ in r.family.children].count("G9BL-NCH") == 1
    assert not [i for i in r.issues if i.person_id == i.related_id]


def test_place_only_death_does_not_hide_dated_burial():
    p = Person.from_gx({"persons": [gx_person("Z", "Z Z", "Male", [
        gx_fact("Death", place="Lisboa"), gx_fact("Burial", "1850", "+1850")])]}, "Z")
    assert p.death.year == 1850


def test_marriage_record_event_type_not_birth():
    from .fake import persona
    pr = Persona.from_gx("1:1:X", persona(("p", "Jose Silva", "Male", [
        gx_fact("Birth", "1800", "A+1800"), gx_fact("Marriage", "1825", "+1825")])))
    assert pr.event_type == "Marriage"


def test_marriage_lead_per_spouse():
    c = domingos_family()
    c.add(gx_person("SP-2", "Joana Rosa", "Female"))
    c.marry("L27G-L7Y", "SP-2", gx_fact("Marriage", "1830", "+1830", "Pouso Alegre"))
    r = run_audit(c, "L27G-L7Y", Options(hints=False), log=lambda *_: None)
    titles = [l.title for l in r.leads if l.person_id == "L27G-L7Y" and "marriage" in l.title]
    assert any("Joana Rosa" in t for t in titles) and any("Ana Inácia" in t for t in titles)
    sp2 = [l for l in r.leads if l.person_id == "SP-2" and "marriage" in l.title][0]
    assert "1827" in " ".join(u for _, u in sp2.links)     # her own marriage year (1830 - 3)


def test_record_of_namesake_son_is_about_the_son():
    """Baptism of Domingos Jr. names his father Domingos Pereira: still about the son."""
    from fsaudit.audit import run_audit as ra
    from .fake import FakeClient, persona
    c = FakeClient()
    c.add(gx_person("SON", "Domingos Pereira", "Male", [gx_fact("Birth", "1800", "+1800")]))
    c.add(gx_person("DAD", "Domingos Pereira", "Male", [gx_fact("Birth", "1770", "+1770")]))
    c.child_of("SON", "DAD")
    c.personas["B1"] = persona(("c", "Domingos", "Male", [gx_fact("Baptism", "1800", "+1800-02-01")]),
                               [("f", "Domingos Pereira", "Male")], [("ParentChild", "f", "c")])
    c.source("SON", "S1", "Batismo de Domingos", "https://familysearch.org/ark:/61903/1:1:B1")
    r = ra(c, "SON", Options(hints=False), log=lambda *_: None)
    ev = r.evals["SON"][0]
    assert ev.role == "principal" and "Birth" in ev.covers and ev.names_parents


def test_grandparent_in_baptism_documents_their_childs_parentage():
    """Portuguese baptism of a grandchild, attached to the grandfather: it names the
    grandfather's son as the child's father, which proves the son's parentage."""
    from .fake import FakeClient, persona
    c = FakeClient()
    c.add(gx_person("SON", "Domingos Pereira dos Santos", "Male", [gx_fact("Birth", "1773", "+1773")]))
    c.add(gx_person("GF", "Manoel Pereira dos Santos", "Male", [gx_fact("Birth", "1740", "+1740")]))
    c.child_of("SON", "GF")
    c.personas["GB"] = persona(
        ("c", "Anna", "Female", [gx_fact("Baptism", "1802", "+1802-09-26")]),
        [("f", "Domos Pera dos Stos", "Male"), ("gf", "Manoel Pera dos Stos", "Male")],
        [("ParentChild", "f", "c"), ("ParentChild", "gf", "f")])
    c.source("GF", "S1", "Batismo de Anna (neta)", "https://familysearch.org/ark:/61903/1:1:GB")
    r = run_audit(c, "SON", Options(hints=False), log=lambda *_: None)
    ev = r.evals["GF"][0]
    assert ev.role == "grandparent" and ev.supports_child == "SON"
    assert r.scores["SON"].link == 2


def test_merged_ids_resolve_to_the_surviving_person():
    """Children list the mother under her old (merged) ID, the spouse list under the new one:
    she must be one person, not two, and the old focus ID must still work."""
    c = domingos_family()
    c.merged["OLD-ANA"] = "L27G-LHN"
    c.merged["OLD-DOM"] = "L27G-L7Y"
    c.parent_rels = [(ch, ["OLD-ANA" if p == "L27G-LHN" else p for p in ps]) for ch, ps in c.parent_rels]
    r = run_audit(c, "OLD-DOM", Options(hints=False), log=lambda *_: None)
    fam = r.family
    assert fam.focus.id == "L27G-L7Y" and "OLD-ANA" not in fam.people and "OLD-DOM" not in fam.people
    assert all("L27G-LHN" in ps for _, ps in fam.children)
    assert fam.merged == {"OLD-DOM": "L27G-L7Y", "OLD-ANA": "L27G-LHN"}
    assert any("merged" in n for n in fam.notes)
    assert "born-after-parent-death" in codes(r, "LATE-001")      # checks still work


def test_misindexed_name_with_relatives_is_a_warning_not_another_person():
    """Son's baptism indexes the mother as 'Sedica Cancida Carneiro' but names her husband:
    an indexing error to check, not a record of someone else."""
    from .fake import FakeClient, persona
    c = FakeClient()
    c.add(gx_person("MOM", "Luiza Candida Carneiro", "Female", [gx_fact("Birth", "1870", "+1870")]))
    c.add(gx_person("DAD", "Esaú Augusto de Macedo", "Male"))
    c.add(gx_person("KID", "Francisco de Macedo", "Male", [gx_fact("Birth", "1895", "+1895")]))
    c.marry("MOM", "DAD")
    c.child_of("KID", "DAD", "MOM")
    c.personas["B"] = persona(("c", "Francisco", "Male", [gx_fact("Christening", "1895", "+1895-04-28")]),
                              [("f", "Esaú Augusto de Macedo", "Male"), ("m", "Sedica Cancida Carneiro", "Female")],
                              [("ParentChild", "f", "c"), ("ParentChild", "m", "c"), ("Couple", "f", "m")])
    c.source("MOM", "S1", "Batismo do filho Francisco", "https://familysearch.org/ark:/61903/1:1:B")
    r = run_audit(c, "MOM", Options(hints=False), log=lambda *_: None)
    got = [i for i in r.issues if i.person_id == "MOM" and i.code.startswith("source-")]
    assert [i.code for i in got] == ["source-name-not-indexed"]
    assert "Sedica Cancida Carneiro" in got[0].message and got[0].severity == "warning"


def test_record_without_person_or_relatives_is_still_another_person():
    r = run_audit(domingos_family(), "L27G-L7Y", Options(hints=False), log=lambda *_: None)
    assert any(i.code == "source-other-person" and i.person_id == "L27G-L7Y" for i in r.issues)


def test_godparent_entry_is_a_note():
    c = domingos_family()
    c.sources_["L27G-L7Y"] = [(sid, "Batismo do afilhado Joaquim (padrinho)" if sid == "WRNG-SRC" else t, a, tg)
                              for sid, t, a, tg in c.sources_["L27G-L7Y"]]
    r = run_audit(c, "L27G-L7Y", Options(hints=False), log=lambda *_: None)
    assert "source-as-godparent" in codes(r, "L27G-L7Y")
    assert "source-other-person" not in codes(r, "L27G-L7Y")
