"""Regressions from the review of the full-tree report (DEMO-004, 4 Dec 2026)."""
from fsaudit import names as nm
from fsaudit.audit import Options, run_audit
from fsaudit.dates import parse_text, span

from .fake import FakeClient, gx_fact, gx_person, persona


def run(c, pid):
    return run_audit(c, pid, Options(hints=False), log=lambda *_: None)


def codes(r, pid=None):
    return [i.code for i in r.issues if pid is None or i.person_id == pid]


# ---------------------------------------------------------------- dates at their precision
def test_year_only_birth_is_not_after_a_dated_baptism():
    c = FakeClient()
    c.add(gx_person("A", "Antonio Prates Prates", "Male",
                    [gx_fact("Birth", "1692", "+1692"), gx_fact("Baptism", "1 de abril de 1692", "+1692-04-01")]))
    assert "baptism-before-birth" not in codes(run(c, "A"))


def test_baptism_a_year_before_birth_is_still_caught():
    c = FakeClient()
    c.add(gx_person("A", "Antonio Prates Prates", "Male",
                    [gx_fact("Birth", "1693", "+1693"), gx_fact("Baptism", "1 de abril de 1692", "+1692-04-01")]))
    assert "baptism-before-birth" in codes(run(c, "A"))


def test_span_uses_precision():
    lo, hi = span(parse_text("1692"), parse_text("1 de abril de 1692"))
    assert lo < 0 < hi


def test_padded_index_date_text_is_cleaned():
    assert str(parse_text("       1622")) == "1622"


# ---------------------------------------------------------------- given names are names
def test_maria_is_not_mariana():
    assert nm.compare("Maria Bandeira", "Marianna Pereira dos Santos").level == "mismatch"
    assert not nm.compare_given("Maria", "Mariana").ok
    assert not nm.compare_given("Antonio", "Antonia").ok
    assert not nm.compare_given("Francisco", "Francisca").ok


def test_real_variants_still_match():
    assert nm.compare("Manuel Roiz dos Stos", "Manoel Rodrigues dos Santos").ok
    assert nm.compare("Joaq. Silva", "Joaquim Silva").ok
    assert nm.compare_given("Ritta", "Rita Clemência de Cássia").ok
    assert nm.compare_given("Antonia", "Anna Antonia de Meireles").ok   # second given name


# ---------------------------------------------------------------- namesakes
def _father_with_sons_baptism():
    c = FakeClient()
    c.add(gx_person("F", "Francisco Godinho Prates", "Male", [gx_fact("Birth", "about 1783", "A+1783")]))
    c.add(gx_person("M", "Luiza Joaquina Tavora", "Female", [gx_fact("Birth", "1804", "+1804")]))
    c.add(gx_person("GF", "Jose Godinho Prates", "Male", []))
    c.add(gx_person("GM", "Maria das Neves Lobo", "Female", []))
    c.child_of("F", "GF", "GM")
    c.marry("F", "M")
    c.add(gx_person("S", "Francisco Godinho Prates", "Male", [gx_fact("Christening", "1819", "+1819")]))
    c.child_of("S", "F", "M")
    c.personas["BAP"] = persona(
        ("c", "Francisco", "Male", [gx_fact("Christening", "1819", "+1819")]),
        [("f", "Francisco Godinho Prades", "Male"), ("m", "Luiza Joaquina Taveira", "Female")],
        [("ParentChild", "f", "c"), ("ParentChild", "m", "c")])
    c.source("F", "S1", "Batismo de Francisco 1819", "https://familysearch.org/ark:/61903/1:1:BAP")
    return c


def test_son_named_after_father_is_not_the_father():
    r = run(_father_with_sons_baptism(), "F")
    ev = r.evals["F"][0]
    assert ev.role == "parent", ev
    assert ev.supports_child == "S"
    assert "parents-conflict" not in codes(r, "F")
    assert "date-conflict" not in codes(r, "F")


def test_after_date_far_from_record_is_flagged_as_possible_namesake():
    c = FakeClient()
    c.add(gx_person("D", "Caetano Rodrigues Bandeira", "Male",
                    [gx_fact("Birth", "antes de 1700", "/+1700"),
                     gx_fact("Death", "depois de setembro de 1743", "+1743-09/")]))
    c.personas["OB"] = persona(("p", "Caetano Rodrigues Bandeira", "Male",
                                [gx_fact("Death", "2 Mar 1786", "+1786-03-02")]))
    c.source("D", "S1", "Óbito de Caetano Rodrigues", "https://familysearch.org/ark:/61903/1:1:OB")
    r = run(c, "D")
    assert "date-far-from-bound" in codes(r, "D")


# ---------------------------------------------------------------- incomplete indexes
def _child_with_record(parent_names):
    c = FakeClient()
    c.add(gx_person("K", "Candido Eusebio Bandeira", "Male", [gx_fact("Birth", "1870", "+1870")]))
    c.add(gx_person("P1", "Antonio Mendes Bandeira", "Male", []))
    c.add(gx_person("P2", "Joanna Maria de Meireles", "Female", []))
    c.child_of("K", "P1", "P2")
    others = [(f"p{i}", n, "Male" if i == 0 else "Female") for i, n in enumerate(parent_names)]
    c.personas["R"] = persona(("c", "Candido Eusebio Bandeira", "Male",
                               [gx_fact("Baptism", "1870", "+1870")]), others,
                              [("ParentChild", o[0], "c") for o in others])
    c.source("K", "S1", "Batismo de Candido", "https://familysearch.org/ark:/61903/1:1:R")
    return c


def test_partial_parent_names_are_not_a_conflict():
    r = run(_child_with_record(["Bandeira", "de Jesus"]), "K")
    assert "parents-conflict" not in codes(r, "K")
    # one blank parent: the named one still differs, but only as a check, not a problem
    r = run(_child_with_record(["", "Gervasia Bandeira"]), "K")
    sev = [i.severity for i in r.issues if i.code == "parents-conflict"]
    assert sev == ["warning"]


def test_complete_different_parents_are_still_a_conflict():
    r = run(_child_with_record(["Joaquim da Silva Quintana", "Adelia Varelli"]), "K")
    assert "parents-conflict" in codes(r, "K")


def test_surname_only_index_is_a_check_not_a_problem():
    c = FakeClient()
    c.add(gx_person("A", "Ana Teixeira", "Female", [gx_fact("Birth", "1600", "+1600")]))
    c.personas["R"] = persona(("c", "de Araújo Vigra", "Female", [gx_fact("Christening", "1600", "+1600")]))
    c.source("A", "S1", "Batismo", "https://familysearch.org/ark:/61903/1:1:R")
    r = run(c, "A")
    assert "source-other-person" not in codes(r, "A")
    assert "source-index-incomplete" in codes(r, "A")


def test_unrelated_complete_record_is_still_a_problem():
    c = FakeClient()
    c.add(gx_person("A", "Ana Teixeira", "Female", [gx_fact("Birth", "1600", "+1600")]))
    c.personas["R"] = persona(("c", "Joaquim José da Silva", "Male", [gx_fact("Death", "1840", "+1840")]))
    c.source("A", "S1", "Óbito", "https://familysearch.org/ark:/61903/1:1:R")
    assert "source-other-person" in codes(run(c, "A"), "A")


# ---------------------------------------------------------------- scoring calibration
def test_compilation_only_person_is_at_most_hypothesis():
    c = FakeClient()
    c.add(gx_person("MC", "Marquesa Leme", "Female", [gx_fact("Birth", "1580", "+1580")]))
    c.add(gx_person("AD", "Afonso Mendes", "Male", []))
    c.child_of("MC", "AD")
    c.source("MC", "T1", "Genealogia Paulistana (compiled)", "https://example.org/x")
    s = run(c, "MC").scores["MC"]
    assert s.document == 1 and s.total < 5, s


def test_records_as_parent_count_as_documentation():
    from .fake import domingos_family
    s = run(domingos_family(), "DEMO-001").scores["DEMO-001"]
    assert s.document == 3                      # two child baptisms name him
    assert "1 primary record" not in " ".join(s.reasons)


def test_one_penalty_per_kind_of_problem():
    from fsaudit.checks import Issue
    from fsaudit.model import Person
    from fsaudit.scoring import score_person
    from fsaudit.model import Family
    p = Person(id="X", name="X Y")
    fam = Family(focus=p, people={"X": p})
    issues = [Issue("warning", "date-conflict", "X", "a", penalty=1) for _ in range(5)]
    assert score_person(fam, p, [], issues, set()).consistency == 0.75   # (4-1) x 0.25


# ---------------------------------------------------------------- noise
def test_alternate_name_only_when_it_adds_a_word():
    assert nm.new_words("Maria Godinho", ["Maria Prates de Meireles"]) == []
    assert nm.new_words("Anna Ign . Ca de Jezus", ["Gertrudes Ignacia Silveira"]) == []
    assert nm.new_words("Gertrudes Ignacia Silveira", ["Gertrudes Inácia de Jesus"]) == ["Franca"]


def test_unsourced_birth_and_death_are_one_line():
    c = FakeClient()
    c.add(gx_person("A", "Ana Teixeira", "Female",
                    [gx_fact("Birth", "1600", "+1600"), gx_fact("Death", "1650", "+1650")]))
    c.source("A", "T1", "Árvore de família", "https://example.org/x")
    r = run(c, "A")
    lines = [i for i in r.issues if i.code == "facts-unsourced"]
    assert len(lines) == 1 and "birth" in lines[0].message and "death" in lines[0].message
