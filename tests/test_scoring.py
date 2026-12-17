"""The 0–10 score: its rules, its bounds, and that it does not depend on accidents of order.

Built directly from evaluations and issues, so each rule is tested on its own.
All people here are invented.
"""
from __future__ import annotations

import random

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from fsaudit.checks import Issue, SourceEval, cross_person_checks
from fsaudit.model import Family, Person, SourceRef
from fsaudit.names import NameMatch
from fsaudit.scoring import (
    LINK_DOCUMENTED,
    LINK_NAMED,
    LINK_UNDOCUMENTED,
    PersonScore,
    family_score,
    label_for,
    round1,
    score_person,
)

from .fake import FakeClient

ME, DAD, MUM = "DEMO-001", "DEMO-002", "DEMO-003"
OK = NameMatch(1.0, "exact")


def family(parents=(DAD, MUM)) -> Family:
    me = Person(ME, "Clara Ventura", gender="Female", role="focus")
    fam = Family(focus=me, people={ME: me})
    for pid, name, g in ((DAD, "Rafael Ventura", "Male"), (MUM, "Helena Quaresma", "Female")):
        if pid in parents:
            fam.people[pid] = Person(pid, name, gender=g, role="parent")
            fam.parents.append(pid)
    fam.parents_of[ME] = list(parents)
    return fam


def record(i: int, role="principal", kind="record", named=(), image=None) -> SourceEval:
    src = SourceRef(id=f"S{i}", about=f"https://www.familysearch.org/ark:/61903/1:1:TEST-{i:03d}",
                    kind=kind)
    if image:
        src.about += f" 3:1:{image}"
    return SourceEval(source=src, role=role, match=OK, parents_named=set(named))


def image(i: int, page: str) -> SourceEval:
    src = SourceRef(id=f"I{i}", about=f"https://www.familysearch.org/ark:/61903/3:1:{page}", kind="image")
    return SourceEval(source=src, role="-")


def derived(i: int) -> SourceEval:
    return SourceEval(source=SourceRef(id=f"T{i}", title="Family tree", kind="tree"), role="-")


def score(evals=(), issues=(), docs=None, fam=None) -> PersonScore:
    fam = fam or family()
    return score_person(fam, fam.people[ME], list(evals), list(issues), docs or {})


# ------------------------------------------------------------------------------ document
@pytest.mark.parametrize("evals, expected", [
    ([], 0),
    ([derived(1)], 1),
    ([record(1, role="parent")], 2),
    ([record(1)], 2),
    ([record(1), derived(2)], 3),
    ([record(1, role="parent"), record(2, role="spouse")], 3),
    ([record(1), record(2, role="parent")], 4),
])
def test_document_levels(evals, expected):
    assert score(evals).document == expected


def test_an_indexed_record_and_the_image_of_its_page_count_once():
    assert score([record(1, image="PAGE-A"), image(2, "PAGE-A")]).document == 2


def test_two_entries_on_the_same_page_count_twice():
    assert score([record(1, image="PAGE-A"), record(2, role="parent", image="PAGE-A")]).document == 4


def test_the_same_entry_attached_twice_counts_once():
    a, b = record(1), record(1)
    b.source.id = "S1-copy"
    assert score([a, b]).document == 2


def test_an_unreadable_indexed_record_counts_as_attached_evidence():
    unread = SourceEval(source=SourceRef(id="U1", about="https://www.familysearch.org/ark:/61903/1:1:TEST-900",
                                         kind="unread"), role="-")
    assert score([unread]).document == 2


def test_a_record_about_someone_else_is_not_evidence():
    wrong = record(1)
    wrong.match = NameMatch(0.9, "mismatch")
    assert score([wrong]).document == 0


# ------------------------------------------------------------------------------ parent link
def test_link_is_two_when_records_name_both_parents():
    sc = score([record(1, named=(DAD, MUM))])
    assert (sc.link, sorted(sc.parents_named)) == (2.0, sorted([DAD, MUM]))


def test_a_record_naming_only_the_mother_does_not_prove_the_father():
    sc = score([record(1, named=(MUM,))])
    assert sc.link == 1.5
    assert sc.parent_link_strength(MUM) == LINK_NAMED
    assert sc.parent_link_strength(DAD) == LINK_DOCUMENTED


def test_parents_named_by_different_records_add_up():
    assert score([record(1, named=(MUM,)), record(2, role="spouse", named=(DAD,))]).link == 2.0


def test_a_parents_own_record_of_the_child_documents_that_parent():
    sc = score([record(1)], docs={ME: {DAD}})
    assert (sc.link, sc.parents_named) == (1.5, [DAD])


def test_a_compilation_naming_the_parents_proves_nothing():
    tree = record(1, kind="tree", named=(DAD, MUM))
    sc = score([tree])
    assert sc.link == 0.5 and sc.parents_named == []
    assert sc.parent_link_strength(DAD) == LINK_UNDOCUMENTED


def test_names_of_people_who_are_not_tree_parents_are_ignored():
    assert score([record(1, named=("DEMO-999",))]).link == 1.0


def test_single_parent_in_the_tree():
    sc = score([record(1, named=(MUM,))], fam=family(parents=(MUM,)))
    assert sc.link == 2.0


def test_no_parents_in_the_tree():
    assert score([record(1)], fam=family(parents=())).link == 0.0


def test_older_callers_passing_a_set_of_documented_children_still_work():
    fam = family()
    sc = score_person(fam, fam.people[ME], [record(1)], [], {ME})
    assert sc.link == 2.0


# ------------------------------------------------------------------------------ consistency
def issue(code: str, penalty: float, who=ME) -> Issue:
    return Issue("warning", code, who, code, penalty=penalty)


def test_each_kind_of_problem_counts_once_at_its_worst():
    sc = score([record(1), record(2)], [issue("date-conflict", 1), issue("date-conflict", 1),
                                        issue("date-conflict", 0.5)])
    assert sc.consistency == 3.0


def test_consistency_never_goes_below_zero():
    issues = [issue(f"c{i}", 2) for i in range(10)]
    assert score([record(1), record(2)], issues).consistency == 0.0


def test_problems_of_other_people_do_not_count():
    assert score([record(1), record(2)], [issue("x", 2, who=DAD)]).consistency == 4.0


def test_consistency_is_weighted_by_the_evidence():
    assert score([derived(1)]).consistency == 2.0       # half
    assert score([]).consistency == 1.0                 # a quarter


# ------------------------------------------------------------------------------ total
def test_ceilings():
    assert score([derived(1)], docs={ME: {DAD, MUM}}).total <= 4.9
    assert score([record(1, named=(DAD, MUM))]).total == 8.0           # 2 + 4 + 2
    assert PersonScore(ME, 2, 4, 2).total == 8.0
    assert PersonScore(ME, 2, 4, 2.0).ceiling == 8.9
    assert PersonScore(ME, 4, 4, 2).total == 10.0


@pytest.mark.parametrize("x, expected", [(4.85, 4.9), (4.849, 4.8), (8.95, 9.0), (0.05, 0.1),
                                         (2.675, 2.7), (10.0, 10.0), (0.0, 0.0)])
def test_rounding_is_half_up(x, expected):
    assert round1(x) == expected


@pytest.mark.parametrize("total, label", [(9.0, "Proven"), (8.9, "Probable (strong)"),
                                          (7.0, "Probable (strong)"), (6.9, "Probable"),
                                          (5.0, "Probable"), (4.9, "Hypothesis"), (3.0, "Hypothesis"),
                                          (2.9, "Weak"), (0.0, "Weak")])
def test_labels(total, label):
    assert label_for(total) == label


def test_family_score_weights_focus_parents_and_children():
    fam = family()
    kid = Person("DEMO-004", "Bento Ventura", role="child")
    fam.people[kid.id] = kid
    scores = {ME: PersonScore(ME, 4, 4, 2), DAD: PersonScore(DAD, 2, 4, 2),
              MUM: PersonScore(MUM, 0, 1, 0), kid.id: PersonScore(kid.id, 2, 4, 0)}
    # (3*10 + 2*8 + 2*1 + 1*6) / 8 = 6.75 -> 6.8 (half-up)
    assert family_score(fam, scores) == 6.8


# ------------------------------------------------------------------------------ properties
EVALS = st.lists(st.sampled_from([
    lambda i: record(i), lambda i: record(i, role="parent"), lambda i: record(i, named=(MUM,)),
    lambda i: record(i, named=(DAD, MUM)), lambda i: record(i, kind="tree", named=(DAD,)),
    lambda i: derived(i), lambda i: image(i, f"PAGE-{i % 3}"), lambda i: record(i, image=f"PAGE-{i % 3}"),
]), max_size=8).map(lambda fs: [f(i) for i, f in enumerate(fs)])
ISSUES = st.lists(st.builds(issue, st.sampled_from(["a", "b", "c", "d"]),
                            st.sampled_from([0, 0.5, 1, 2])), max_size=8)
DOCS = st.sampled_from([{}, {ME: {DAD}}, {ME: {MUM}}, {ME: {DAD, MUM}}])


@settings(max_examples=300, deadline=None)
@given(EVALS, ISSUES, DOCS, st.randoms())
def test_score_is_bounded_and_does_not_depend_on_order(evals, issues, docs, rnd):
    sc = score(evals, issues, docs)
    assert 0 <= sc.document <= 4 and 0 <= sc.consistency <= 4 and 0 <= sc.link <= 2
    assert 0 <= sc.total <= sc.ceiling <= 10
    assert sc.total == round1(sc.total)
    shuffled_e, shuffled_i = evals[:], issues[:]
    rnd.shuffle(shuffled_e)
    rnd.shuffle(shuffled_i)
    again = score(shuffled_e, shuffled_i, docs)
    assert (again.document, again.consistency, again.link, again.total) == \
        (sc.document, sc.consistency, sc.link, sc.total)


@settings(max_examples=300, deadline=None)
@given(EVALS, ISSUES, DOCS, st.sampled_from(["a", "e"]), st.sampled_from([0.5, 1, 2]))
def test_another_problem_never_raises_the_score(evals, issues, docs, code, penalty):
    before = score(evals, issues, docs)
    after = score(evals, issues + [issue(code, penalty)], docs)
    assert after.consistency <= before.consistency
    assert after.total <= before.total


@settings(max_examples=300, deadline=None)
@given(EVALS, ISSUES, DOCS)
def test_another_record_about_the_person_never_lowers_document_or_link(evals, issues, docs):
    before = score(evals, issues, docs)
    after = score(evals + [record(99, named=(MUM,))], issues, docs)
    assert after.document >= before.document
    assert after.link >= before.link


@settings(max_examples=200, deadline=None)
@given(EVALS, DOCS)
def test_line_strength_is_per_parent_and_bounded(evals, docs):
    sc = score(evals, (), docs)
    for p in (DAD, MUM):
        s = sc.parent_link_strength(p)
        assert s in (LINK_NAMED, LINK_DOCUMENTED, LINK_UNDOCUMENTED)
        assert (s == LINK_NAMED) == (p in sc.parents_named)


# ------------------------------------------------------------------------------ cross-person
def test_a_record_attached_as_main_person_to_two_relatives_marks_both():
    fam = family()
    a, b = record(1), record(1)
    issues = cross_person_checks(fam, {ME: [a], DAD: [b]})
    assert sorted(i.person_id for i in issues) == sorted([ME, DAD])
    assert all(i.penalty == 1 for i in issues)
    again = cross_person_checks(fam, {DAD: [b], ME: [a]})
    assert sorted((i.person_id, i.related_id) for i in again) == \
        sorted((i.person_id, i.related_id) for i in issues)


def test_random_family_scores_are_reproducible():
    rnd = random.Random(7)
    fam = family()
    evals = [record(i, named=rnd.choice([(), (MUM,), (DAD, MUM)])) for i in range(5)]
    first = score_person(fam, fam.people[ME], evals, [], {})
    for _ in range(20):
        rnd.shuffle(evals)
        assert score_person(fam, fam.people[ME], evals, [], {}).total == first.total


# ------------------------------------------------------------------------------ end to end
def _baptism_naming(names: dict[str, str]) -> FakeClient:
    """Clara (invented) with a baptism record whose index names the given parents."""
    from .fake import FakeClient, gx_fact, gx_person, persona
    c = FakeClient()
    c.add(gx_person("C", "Clara Ventura", "Female", [gx_fact("Birth", "3 May 1850", "+1850-05-03")]))
    c.add(gx_person("F", "Rafael Ventura", "Male", [gx_fact("Birth", "1820", "+1820")]))
    c.add(gx_person("M", "Helena Quaresma", "Female", [gx_fact("Birth", "1825", "+1825")]))
    c.child_of("C", "F", "M")
    c.marry("F", "M")
    others = [(lid, n, "Male" if lid == "f" else "Female") for lid, n in names.items()]
    c.personas["BAP"] = persona(("p", "Clara", "Female", [gx_fact("Christening", "10 May 1850", "+1850-05-10")]),
                                others=others, rels=[("ParentChild", lid, "p") for lid in names])
    c.source("C", "S1", "Batismo de Clara", "https://www.familysearch.org/ark:/61903/1:1:BAP")
    return c


def _tree_line_confidence(client) -> dict[str, float]:
    from types import SimpleNamespace as NS

    from fsaudit.audit import Options, run_audit
    from fsaudit.tree import Ancestor, summarize
    from fsaudit.tree_report import compute_chains
    res = run_audit(client, "C", Options(hints=False), log=lambda _m: None)
    anc = [Ancestor("C", 1, [1]), Ancestor("F", 2, [2]), Ancestor("M", 2, [3])]
    summaries = {"C": summarize(res, anc[0], "family_C.html")}
    chains, _ = compute_chains(NS(ancestors=anc, summaries=summaries))
    return chains


def test_end_to_end_a_baptism_naming_both_parents_documents_both_lines():
    ch = _tree_line_confidence(_baptism_naming({"f": "Rafael Ventura", "m": "Helena Quaresma"}))
    assert ch["F"] == LINK_NAMED and ch["M"] == LINK_NAMED


def test_end_to_end_a_baptism_naming_only_the_mother_leaves_the_father_line_weaker():
    ch = _tree_line_confidence(_baptism_naming({"m": "Helena Quaresma"}))
    assert ch["M"] == LINK_NAMED
    assert ch["F"] == LINK_DOCUMENTED


def _leads_for_clara(names: dict[str, str]) -> list[str]:
    from fsaudit.audit import Options, run_audit
    res = run_audit(_baptism_naming(names), "C", Options(hints=False), log=lambda _m: None)
    return [l.title for l in res.leads if l.person_id == "C"]


def test_leads_ask_to_prove_only_the_parent_the_score_counts_as_unproven():
    assert not [t for t in _leads_for_clara({"f": "Rafael Ventura", "m": "Helena Quaresma"}) if "Prove" in t]
    assert "Prove the father of Clara Ventura" in _leads_for_clara({"m": "Helena Quaresma"})
    assert "Prove the mother of Clara Ventura" in _leads_for_clara({"f": "Rafael Ventura"})
    assert "Prove the parents of Clara Ventura" in _leads_for_clara({"f": "Joaquim Lima"})


def test_end_to_end_an_unreadable_indexed_record_is_reported_and_counted():
    from fsaudit.audit import Options, run_audit
    c = _baptism_naming({"m": "Helena Quaresma"})
    del c.personas["BAP"]                         # restricted: the API answers 403
    res = run_audit(c, "C", Options(hints=False), log=lambda _m: None)
    assert res.scores["C"].document == 2
    assert "record-unread" in {i.code for i in res.issues if i.person_id == "C"}


# ------------------------------------------------------------------------------ source kinds
@pytest.mark.parametrize("collection", [
    "Itália, Nápoles, Nascimentos, 1809-1865", "Netherlands, Births, 1600-1960",
    "Deutschland, Geburten und Taufen", "France, Naissances, 1700-1900", "Nederland, Geboorten",
    "Italia, Morti, 1809-1910", "Portugal, Assentos Paroquiais, 1600-1910", "Some Archive, 1700-1800",
])
def test_indexed_archive_collections_are_records(collection):
    from fsaudit.model import Persona, classify_source
    assert classify_source(SourceRef(id="x", persona=Persona(ark="1:1:X", collection=collection))) == "record"


@pytest.mark.parametrize("collection", [
    "International Genealogical Index (IGI)", "Find a Grave Index", "Ancestral File",
    "Community Trees", "Millennium File",
])
def test_indexed_compilations_are_not_records(collection):
    from fsaudit.model import Persona, classify_source
    assert classify_source(SourceRef(id="x", persona=Persona(ark="1:1:X", collection=collection))) == "tree"


@pytest.mark.parametrize("citation, kind", [
    ("Assento de nascimento, Cartório de Vila Serena, livro 3", "record-citation"),
    ("Geboorteakte, gemeente Leiden", "record-citation"),
    ("Book: A história da família Ventura", "tree"),
    ("Personal notes", "other"),
    ("Inventário de Rosa Quaresma, Arquivo Público, vol. 25 fls. 115", "cited-record"),
    ("Livro 2 de batismos, folha 14, paróquia de Vila Serena", "cited-record"),
    ("Genealogia paulistana, vol. 3, p. 112", "tree"),
])
def test_unindexed_citations(citation, kind):
    from fsaudit.model import classify_source
    assert classify_source(SourceRef(id="x", citation=citation)) == kind


def test_attach_reason_can_make_a_cited_record():
    """The archive reference is often only in the reason typed when attaching the source."""
    from fsaudit.model import classify_source
    s = SourceRef(id="x", title="Inventário de Rosa Quaresma",
                  reason="Arquivo Público, vol. 25 fls. 115; o viúvo declara os bens")
    assert classify_source(s) == "cited-record"
    assert classify_source(SourceRef(id="y", title="Inventário de Rosa Quaresma")) == "record-citation"


def test_a_note_about_compilations_does_not_veto_a_cited_record():
    from fsaudit.model import classify_source
    s = SourceRef(id="x", title="Inventário de Rosa Quaresma",
                  citation="Arquivo Público, Inventários, vol. 25, fls. 115",
                  notes="A genealogia e o nobiliário dão outra data; a árvore deve ser revista.")
    assert classify_source(s) == "cited-record"


def test_legacy_migrated_citations_are_not_cited_records():
    from fsaudit.model import classify_source
    s = SourceRef(id="x", title="Legacy NFS Source: Rosa Quaresma - death: ",
                  citation="volume 11, pag. 293")
    assert classify_source(s) != "cited-record"


def test_a_cited_record_is_primary_and_names_no_parent_by_itself():
    cited = SourceEval(source=SourceRef(id="INV", kind="cited-record"), role="named")
    sc = score([cited, derived(1)])
    assert sc.document == 2
    assert "cited archive document" in " ".join(sc.reasons)
    assert sc.link == 1.0 and not sc.parents_named   # documented, but no record read names a parent
