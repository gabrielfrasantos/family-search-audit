"""Regressions from the review of the generation 3–30 run (5 Dec 2026)."""
from fsaudit import names as nm
from fsaudit.audit import Options, run_audit
from fsaudit.model import Persona, SourceRef, classify_source

from .fake import FakeClient, gx_fact, gx_person, persona


def run(c, pid):
    return run_audit(c, pid, Options(hints=False), log=lambda *_: None)


def codes(r, pid):
    return [i.code for i in r.issues if i.person_id == pid]


# ------------------------------------------------------------- records outside a lifetime
def _person_with_record(birth, rec_name, rec_fact, parents=()):
    c = FakeClient()
    c.add(gx_person("A", "Antonio dos Santos Quintano", "Male",
                    [gx_fact("Birth", f"about {birth}", f"A+{birth}")]))
    c.add(gx_person("F", "Manuel da Silva", "Male", []))
    c.add(gx_person("M", "Ana Ramos", "Female", []))
    c.child_of("A", "F", "M")
    others = [(f"p{i}", n, "Male" if i == 0 else "Female") for i, n in enumerate(parents)]
    c.personas["R"] = persona(("c", rec_name, "Male", [rec_fact]), others,
                              [("ParentChild", o[0], "c") for o in others])
    c.source("A", "S1", "Record", "https://familysearch.org/ark:/61903/1:1:R")
    return c


def test_namesake_born_136_years_earlier_is_wrong_record_not_wrong_parents():
    r = run(_person_with_record(1856, "Antonio dos Santos Quintano",
                                gx_fact("Birth", "1720", "+1720"),
                                ["Joaquim da Silva Quintana", "Adelia Varelli"]), "A")
    assert "source-wrong-time" in codes(r, "A")
    assert "parents-conflict" not in codes(r, "A")
    assert "date-conflict" not in codes(r, "A")
    assert r.scores["A"].document == 0           # the wrong record is not evidence


def test_same_record_within_lifetime_still_counts():
    r = run(_person_with_record(1856, "Antonio dos Santos Quintano",
                                gx_fact("Birth", "1857", "+1857"), ["Manuel da Silva", "Ana Ramos"]), "A")
    assert "source-wrong-time" not in codes(r, "A")
    assert r.scores["A"].link == 2


def test_father_with_full_name_match_on_sons_baptism():
    """Francisco Garcia Duarte (b. ~1783) with his son's 1821 baptism indexed as
    'Francisco Garcia': the father is a parent in that record, not its main person."""
    c = FakeClient()
    c.add(gx_person("F", "Francisco Garcia Duarte", "Male", [gx_fact("Birth", "about 1783", "A+1783")]))
    c.add(gx_person("S", "Francisco Garcia Duarte", "Male", [gx_fact("Birth", "1821", "+1821")]))
    c.child_of("S", "F")
    c.personas["B"] = persona(("c", "Francisco Garcia", "Male", [gx_fact("Christening", "1821", "+1821")]),
                              [("f", "Francisco Garcia Duarte", "Male")], [("ParentChild", "f", "c")])
    c.source("F", "S1", "Batismo 1821", "https://familysearch.org/ark:/61903/1:1:B")
    r = run(c, "F")
    ev = r.evals["F"][0]
    assert ev.role == "parent" and ev.supports_child == "S"
    assert not {"date-conflict", "parents-conflict", "source-wrong-time"} & set(codes(r, "F"))


def test_19th_century_notice_attached_to_medieval_earl():
    c = FakeClient()
    c.add(gx_person("H", 'Henry l Sinclair "Earl of Orkney,"', "Male",
                    [gx_fact("Birth", "1342", "+1342"), gx_fact("Death", "1408", "+1408")]))
    c.personas["N"] = persona(("p", "Henry Sinclair", "Male", [gx_fact("Marriage", "1851", "+1851")]),
                              collection="British Newspaper Archive, Family Notices")
    c.source("H", "S1", 'John Mathewson, "British Newspaper Archive, Family Notices"',
             "https://familysearch.org/ark:/61903/1:1:N")
    r = run(c, "H")
    assert "source-wrong-time" in codes(r, "H")
    assert r.scores["H"].document == 0


# ------------------------------------------------------------- what counts as primary
def _src(title, collection=None, about=""):
    s = SourceRef(id="x", title=title, about=about)
    if collection is not None:
        s.persona = Persona(ark="1:1:X", collection=collection)
    return s


def test_compiled_collections_are_not_primary():
    assert classify_source(_src("Rudolf I", "United States, Wikipedia, Prominent Persons Index, 1500-2022")) == "tree"
    assert classify_source(_src("The Scots peerage :", about="https://www.familysearch.org/ark:/61903/3:1:3QS7-L9C5")) == "tree"
    assert classify_source(_src("Batismo", "Brasil, Minas Gerais, Registros da Igreja Católica, 1706-2018")) == "record"
    assert classify_source(_src("Taufe", "Deutschland, Baden, Erzbistum Freiburg, katholische Kirchenbücher, 1463-1931")) == "record"
    assert classify_source(_src("Óbito", "Brazil, Minas Gerais, Religious Records")) == "record"   # no 'igi' false hit


def test_wikipedia_index_does_not_make_a_medieval_king_proven():
    c = FakeClient()
    c.add(gx_person("R", "Rudolf I. von Habsburg römisch-deutscher König", "Male",
                    [gx_fact("Birth", "1218", "+1218"), gx_fact("Death", "1291", "+1291")]))
    c.personas["W"] = persona(("p", "Rudolf I", "Male", [gx_fact("Death", "1291", "+1291")]),
                              collection="United States, Wikipedia, Prominent Persons Index, 1500-2022")
    c.source("R", "S1", 'Rudolf I, "United States, Wikipedia, Prominent Persons Index, 1500-2022"',
             "https://familysearch.org/ark:/61903/1:1:W")
    s = run(c, "R").scores["R"]
    assert s.document <= 1 and s.total < 5


# ------------------------------------------------------------- medieval names
def test_titles_numbers_and_nicknames_are_ignored():
    assert nm.compare('Henry l Sinclair "Earl of Orkney,"', "Henry Sinclair").ok
    assert nm.compare("Vasco II Martins da Cunha , O Velho", "Vasco Martins da Cunha").level == "exact"
    assert nm.compare("Rey Alfonso VI de León", "Alfonso VI").ok
    assert nm.compare("Capitão Antônio do Valle Ribeiro", "Antonio do Valle Ribeiro").level == "exact"
    assert nm.compare("Marquesa Cubas", "Marquesa Cubas").level == "exact"     # a name, not a title


def test_one_letter_slip_in_given_name():
    assert nm.compare("Amedee de Montfaucon III", "Amadee De Montfaucon").ok
    assert not nm.compare("Maria Silva", "Marta Silva").ok


def test_medieval_records_match_on_given_name():
    c = FakeClient()
    c.add(gx_person("X", "Alix de France Comtesse consort De Blois", "Female",
                    [gx_fact("Birth", "1150", "+1150"), gx_fact("Death", "1197", "+1197")]))
    c.personas["D"] = persona(("p", "Alix Capet", "Female", [gx_fact("Death", "1197", "+1197")]),
                              collection="France, Registres Paroissiaux")
    c.source("X", "S1", "Alix Capet", "https://familysearch.org/ark:/61903/1:1:D")
    r = run(c, "X")
    assert "source-other-person" not in codes(r, "X")


def test_unrelated_medieval_record_still_flagged():
    c = FakeClient()
    c.add(gx_person("X", "Adelheid van Leuven", "Female",
                    [gx_fact("Birth", "1103", "+1103"), gx_fact("Death", "1151", "+1151")]))
    c.personas["D"] = persona(("p", "Cecilia Bigod d'Aubigny", "Female", [gx_fact("Death", "1151", "+1151")]),
                              collection="England, Registers")
    c.source("X", "S1", "Cecilia", "https://familysearch.org/ark:/61903/1:1:D")
    assert "source-other-person" in codes(run(c, "X"), "X")


# ------------------------------------------------------------- line confidence
def test_line_confidence_multiplies_links():
    from types import SimpleNamespace as NS
    from fsaudit.tree_report import compute_chains
    anc = [NS(id=f"P{n}", ahnen=[n], generation=n.bit_length()) for n in (1, 2, 3, 4, 5)]
    link = {"P1": 2.0, "P2": 1.0, "P3": 0.5}
    summaries = {k: {"score": {"link": v}} for k, v in link.items()}
    tr = NS(ancestors=anc, summaries=summaries)
    ch, _ = compute_chains(tr)
    assert ch["P2"] == 0.95 and ch["P3"] == 0.95
    assert round(ch["P4"], 3) == round(0.95 * 0.6, 3)      # through P2 (link 1)


# ------------------------------------------------------------- tree fixes, 5 Dec 2026
def test_index_with_impossible_internal_dates_is_not_judged():
    """Quintano: grandchild's civil birth indexed with 'Birth 1720' and 'Marriage 1918'."""
    r = run(_person_with_record(1856, "Antonio dos Santos Quintano",
                                gx_fact("Birth", "1720", "+1720"), ["Manuel da Silva", "Ana Ramos"]), "A")
    c = _person_with_record(1856, "Antonio dos Santos Quintano", gx_fact("Birth", "1720", "+1720"))
    c.personas["R"]["persons"][0]["facts"].append(gx_fact("Marriage", "26 de novembro de 1918", "+1918-11-26"))
    r = run(c, "A")
    assert "source-wrong-time" not in codes(r, "A")


def test_sons_death_naming_the_father_is_parent_evidence():
    """Domingos Rodrigues Carneiro (d. after 1743) with his son's 1786 death record,
    which names him as father."""
    c = FakeClient()
    c.add(gx_person("F", "Domingos Rodrigues Carneiro", "Male",
                    [gx_fact("Birth", "antes de 1700", "/+1700"),
                     gx_fact("Death", "depois de setembro de 1743", "+1743-09/")]))
    c.add(gx_person("S", "Domingos Rodrigues Carneiro", "Male", [gx_fact("Death", "2 Mar 1786", "+1786-03-02")]))
    c.child_of("S", "F")
    c.personas["OB"] = persona(("p", "Domingos Rodrigues Carneiro", "Male",
                                [gx_fact("Death", "2 Mar 1786", "+1786-03-02")]),
                               [("f", "Domingos Rodrigues", "Male"), ("m", "Maria João", "Female")],
                               [("ParentChild", "f", "p"), ("ParentChild", "m", "p")])
    c.source("F", "S1", "Óbito 1786", "https://familysearch.org/ark:/61903/1:1:OB")
    r = run(c, "F")
    ev = r.evals["F"][0]
    assert ev.role == "parent" and ev.supports_child == "S"
    assert "date-far-from-bound" not in codes(r, "F")


# ------------------------------------------------------------- generation 3 review
def test_civil_marriage_with_couple_fact_is_not_wrong_time():
    """Zeni (b. ~1941) and the civil marriage of Vital (b. 1937): the index puts the
    groom's birth year on the main person and the marriage date on the couple."""
    c = FakeClient()
    c.add(gx_person("Z", "Zeni Francisco", "Female", [gx_fact("Birth", "about 1941", "A+1941")]))
    c.add(gx_person("V", "Vital Francisco", "Male", [gx_fact("Birth", "27 June 1937", "+1937-06-27")]))
    c.marry("Z", "V")
    rec = persona(("v", "Vital Francisco", "Male", [gx_fact("Birth", "1937", "+1937")]),
                  [("z", "Zeni de Carvalho Santos", "Female")], [("Couple", "v", "z")],
                  collection="Brasil, São Paulo, Registro Civil, 1925-2023")
    rec["relationships"][0]["facts"] = [gx_fact("Marriage", "12 de abril de 1958", "+1958-04-12")]
    c.personas["M"] = rec
    c.source("Z", "S1", "Casamento", "https://familysearch.org/ark:/61903/1:1:M")
    r = run(c, "Z")
    assert "source-wrong-time" not in codes(r, "Z")
    ev = r.evals["Z"][0]
    assert ev.role == "spouse" and "Marriage" in ev.covers
    assert not any("marriage record" in l.title.lower() for l in r.leads if l.person_id == "Z")


# ------------------------------------------------------------- generation 4 review
def test_researcher_titles_cover_events_and_index_typos_are_not_conflicts():
    c = FakeClient()
    c.add(gx_person("G", "Genesio Rodrigues Dos Santos", "Male",
                    [gx_fact("Birth", "15 June 1899", "+1899-06-15"),
                     gx_fact("Death", "23 October 1975", "+1975-10-23")]))
    c.add(gx_person("M", "Maria Aparecida De Carvalho", "Female", [gx_fact("Birth", "1913", "+1913")]))
    c.marry("G", "M")
    c.source("G", "S1", "Casamento civil de Genesio Rodrigues dos Santos e Maria de Carvalho, Bauru",
             "https://www.familysearch.org/ark:/61903/3:1:3Q9M-CSKT-4DH4")
    c.personas["OB"] = persona(("p", "Genesio Rodrigues dos Santos", "Male",
                                [gx_fact("Death", "1723", "+1723"), gx_fact("Birth", "1899", "+1899")]))
    c.source("G", "S2", "Óbito de Genesio Rodrigues dos Santos, Bauru (SP), 23 out 1975",
             "https://familysearch.org/ark:/61903/1:1:OB")
    r = run(c, "G")
    assert "date-conflict" not in codes(r, "G")
    titles = [l.title for l in r.leads if l.person_id == "G"]
    assert not any("marriage record" in t.lower() for t in titles)
    assert not any(t.startswith("Read the image") for t in titles)


def test_hint_url_comes_from_entry_id():
    from fsaudit.leads import parse_hints
    h = parse_hints({"entries": [{"title": "Brazil, Baptisms", "id": "https://familysearch.org/ark:/61903/1:1:HKWN-SYT2"}]})
    assert h == [("Brazil, Baptisms", "https://familysearch.org/ark:/61903/1:1:HKWN-SYT2")]


# ------------------------------------------------------------- generation 5 review
def test_titled_death_record_with_misread_year_is_kept():
    c = FakeClient()
    c.add(gx_person("M", "Manoel Francisco", "Male",
                    [gx_fact("Birth", "6 December 1885", "+1885-12-06"),
                     gx_fact("Death", "13 June 1979", "+1979-06-13")]))
    c.personas["OB"] = persona(("p", "Manoel Francisco", "Male",
                                [gx_fact("Death", "junho de 1900", "+1900-06"), gx_fact("Birth", "1917", "+1917")]))
    c.source("M", "S1", "Óbito de Manoel Francisco, Bauru (SP), 13 jun 1979", "https://familysearch.org/ark:/61903/1:1:OB")
    assert "source-wrong-time" not in codes(run(c, "M"), "M")


def test_birth_year_from_age_at_death_is_tolerated():
    c = FakeClient()
    c.add(gx_person("C", "Conceição Da Graça", "Female",
                    [gx_fact("Birth", "4 April 1873", "+1873-04-04"), gx_fact("Death", "23 June 1941", "+1941-06-23")]))
    c.personas["OB"] = persona(("p", "Conceição Da Graça", "Female",
                                [gx_fact("Birth", "1874", "+1874"), gx_fact("Death", "23 June 1941", "+1941-06-23")]))
    c.source("C", "S1", "Registro", "https://familysearch.org/ark:/61903/1:1:OB")
    assert "date-conflict" not in codes(run(c, "C"), "C")


# ------------------------------------------------------------- generation 6 review
def test_misread_year_outside_collection_years_is_ignored():
    """A daughter's civil birth (collection 1925-2023) indexed as '1 de janeiro de 1721'."""
    c = FakeClient()
    c.add(gx_person("G", "Gabriel de Souza Nogueira", "Male", [gx_fact("Birth", "about 1843", "A+1843")]))
    c.add(gx_person("E", "Etelvina Garcia Dos Santos", "Female", []))
    c.child_of("E", "G")
    c.personas["R"] = persona(("e", "Etelvina Garcia Dos Santos", "Female",
                               [gx_fact("Birth", "1 de janeiro de 1721", "+1721-01-01")]),
                              [("g", "Gabriel de Souza Nogueira", "Male")], [("ParentChild", "g", "e")],
                              collection="Brasil, São Paulo, Registro Civil, 1925-2023")
    c.source("G", "S1", "Registro", "https://familysearch.org/ark:/61903/1:1:R")
    assert "source-wrong-time" not in codes(run(c, "G"), "G")


def test_namesake_grandchild():
    c = FakeClient()
    c.add(gx_person("A", "Antonio dos Santos Quintano", "Male", [gx_fact("Birth", "about 1856", "A+1856")]))
    c.add(gx_person("J", "Joaquim da Silva Quintana", "Male", []))
    c.add(gx_person("F", "Manuel da Silva", "Male", []))
    c.child_of("J", "A")
    c.child_of("A", "F")
    c.personas["R"] = persona(("c", "Antonio Quintan", "Male", [gx_fact("Birth", "1920", "+1920")]),
                              [("f", "Joaquim Da Silva Quintana", "Male"), ("m", "Adelia Varelli", "Female")],
                              [("ParentChild", "f", "c"), ("ParentChild", "m", "c")])
    c.source("A", "S1", "Nascimento de Antonio, neto", "https://familysearch.org/ark:/61903/1:1:R")
    r = run(c, "A")
    assert "parents-conflict" not in codes(r, "A") and "source-wrong-time" not in codes(r, "A")
    assert r.evals["A"][0].role == "grandparent"


def test_siblings_with_different_second_names_are_not_duplicates():
    c = FakeClient()
    c.add(gx_person("P", "Francisco Antonio de Macedo", "Male", []))
    c.add(gx_person("A", "Anna Gertrudes Carneiro", "Female", [gx_fact("Birth", "1836", "+1836")]))
    c.add(gx_person("B", "Anna Candida de Jesus", "Female", [gx_fact("Birth", "1838", "+1838")]))
    c.child_of("A", "P")
    c.child_of("B", "P")
    assert "possible-duplicate" not in codes(run(c, "A"), "A")


# ------------------------------------------------------------- generation 7 review
def test_two_people_with_the_persons_name_context_decides():
    """Son José's marriage names his mother Floriana Candida de Jesus and his bride,
    a niece also named Floriana Candida de Jesus (daughter of Thomaz and Gertrudes)."""
    c = FakeClient()
    c.add(gx_person("F", "Floriana Candida de Jesus", "Female", [gx_fact("Birth", "1815", "+1815")]))
    c.add(gx_person("C", "Candido Alcebíades Carneiro", "Male", []))
    c.add(gx_person("J", "José Carneiro", "Male", []))
    c.add(gx_person("D", "Domingos Pereira dos Santos", "Male", []))
    c.marry("F", "C")
    c.child_of("J", "C", "F")
    c.child_of("F", "D")
    c.personas["M"] = persona(("g", "José Cameiro", "Male", [gx_fact("Marriage", "1862", "+1862")]),
                              [("gf", "Candida Alcibiades Carneiro", "Male"), ("gm", "Florinna Candida de Jesus", "Female"),
                               ("b", "Florianna Candida de Jesus", "Female"), ("bf", "Thoma Carneiro", "Male"),
                               ("bm", "Gertindes Emerencianna de Jesus", "Female")],
                              [("ParentChild", "gf", "g"), ("ParentChild", "gm", "g"), ("Couple", "g", "b"),
                               ("ParentChild", "bf", "b"), ("ParentChild", "bm", "b")])
    c.source("F", "S1", "Casamento de José", "https://familysearch.org/ark:/61903/1:1:M")
    r = run(c, "F")
    assert "parents-conflict" not in codes(r, "F")
    assert r.evals["F"][0].role == "parent"


def test_year_only_siblings_are_not_too_close():
    c = FakeClient()
    c.add(gx_person("P", "Antonio Rodrigues Carneiro", "Male", []))
    c.add(gx_person("T", "Thomas Garcia Carneiro", "Male", [gx_fact("Birth", "2 de março de 1812", "+1812-03-02")]))
    c.add(gx_person("J", "Joseph Rodrigues Carneiro", "Male", [gx_fact("Birth", "1812", "+1812")]))
    c.child_of("T", "P")
    c.child_of("J", "P")
    assert "births-too-close" not in codes(run(c, "T"), "T")


# ------------------------------------------------------------- generation 8 review
def test_parents_indexed_by_surname_only_is_a_check():
    """Luisa's 1804 baptism, parents indexed as 'Ribeiro do Valles', 'Sasa'."""
    c = FakeClient()
    c.add(gx_person("M", "Manuel Joaquim Ribeiro do Valle", "Male", [gx_fact("Birth", "1770", "+1770")]))
    c.personas["B"] = persona(("c", "Luisa", "Female", [gx_fact("Christening", "26 August 1804", "+1804-08-26")]),
                              [("a", "Ribeiro do Valles", "Male"), ("b", "Sasa", "Female")],
                              [("ParentChild", "a", "c"), ("ParentChild", "b", "c")])
    c.source("M", "S1", "Batismo", "https://familysearch.org/ark:/61903/1:1:B")
    r = run(c, "M")
    assert "source-other-person" not in codes(r, "M") and "source-index-incomplete" in codes(r, "M")


# ------------------------------------------------------------- generation 9 review
def test_garbled_index_with_researcher_title_is_not_another_person():
    c = FakeClient()
    c.add(gx_person("J", "Joaquim José Ribeiro do Vale", "Male", [gx_fact("Birth", "1751", "+1751")]))
    c.personas["B"] = persona(("c", "Regina", "Female", [gx_fact("Christening", "1770", "+1770")]),
                              [("a", "Martins Bahia", "Male")])
    c.source("J", "S1", "Batismo de Joaquina, fª de Joaquim José Ribeiro do Valle e Antônia Maria",
             "https://familysearch.org/ark:/61903/1:1:B")
    r = run(c, "J")
    assert "source-other-person" not in codes(r, "J") and "index-garbled-titled" in codes(r, "J")


# ------------------------------------------------------------- generation 10 review
def test_culturacores_register_is_primary():
    s = _src("Registro de casamento de Pascoal Rodrigues e Maria da Paixão",
             about="https://culturacores.azores.gov.pt/biblioteca_digital/HRT-ANGUSTIAS-C-1716-1784_item1/index.html")
    assert classify_source(s) == "image"


# ------------------------------------------------------------- generation 11 review
def test_record_on_the_day_of_the_wifes_death_is_her_entry_misread():
    """Burial indexed 'Luisa', wife of 'José de Alves', on 3 Apr 1736: the day the tree's
    Luzia Correia died; the image names her husband Joam de Almeida."""
    c = FakeClient()
    c.add(gx_person("J", "João de Almeida Silva", "Male", [gx_fact("Birth", "1688", "+1688")]))
    c.add(gx_person("L", "Luzia Correia de Souza", "Female",
                    [gx_fact("Death", "3 de abril de 1736", "+1736-04-03")]))
    c.marry("J", "L")
    c.personas["B"] = persona(("c", "Luisa", "Female", [gx_fact("Burial", "3 Apr 1736", "+1736-04-03")]),
                              [("h", "José de Alves", "Male")], [("Couple", "c", "h")],
                              collection="Brasil, Rio de Janeiro, Registros da Igreja Católica, 1616-1980")
    c.source("J", "S1", "Luisa", "https://familysearch.org/ark:/61903/1:1:B")
    r = run(c, "J")
    assert "source-other-person" not in codes(r, "J") and "source-name-not-indexed" in codes(r, "J")


def test_unrelated_record_with_a_different_day_is_still_flagged():
    c = FakeClient()
    c.add(gx_person("J", "João de Almeida Silva", "Male", [gx_fact("Birth", "1688", "+1688")]))
    c.add(gx_person("L", "Luzia Correia de Souza", "Female",
                    [gx_fact("Death", "3 de abril de 1736", "+1736-04-03")]))
    c.marry("J", "L")
    c.personas["B"] = persona(("c", "Luisa", "Female", [gx_fact("Burial", "9 Jun 1736", "+1736-06-09")]),
                              [("h", "José de Alves", "Male")], [("Couple", "c", "h")],
                              collection="Brasil, Rio de Janeiro, Registros da Igreja Católica, 1616-1980")
    c.source("J", "S1", "Luisa", "https://familysearch.org/ark:/61903/1:1:B")
    assert "source-other-person" in codes(run(c, "J"), "J")


# ------------------------------------------------------------- generation 12 review
def test_superscript_ending_after_a_dot_is_an_abbreviation():
    """Lisbon index 'Ant.O Vieira' for Antônio Vieira Dourado."""
    assert nm.compare("Ant.O Vieira", "Antônio Vieira Dourado").level in ("exact", "variant")


# ------------------------------------------------------------- generation 13 review
def _grandmother_case(year):
    c = FakeClient()
    c.add(gx_person("B", "Bárbara Garcia", "Female",
                    [gx_fact("Birth", "1650", "+1650"), gx_fact("Death", "2 de junho de 1710", "+1710-06-02")]))
    c.personas["R"] = persona(("c", "Mathias Gomez Fonseca", "Male", [gx_fact("Christening", f"1 Mar {year}", f"+{year}-03-01")]),
                              [("f", "Serapio Gomez", "Male"), ("m", "Theresa Fonseca", "Female"),
                               ("gf", "Francisco Fonseca", "Male"), ("gm", "Barbara Garcia", "Female")],
                              [("ParentChild", "f", "c"), ("ParentChild", "m", "c"),
                               ("ParentChild", "gf", "m"), ("ParentChild", "gm", "m")],
                              collection="España, bautismos, 1502-1940")
    c.source("B", "S1", "Barbara Garcia", "https://familysearch.org/ark:/61903/1:1:R")
    return run(c, "B")


def test_grandmother_namesake_a_century_later_is_wrong_record():
    assert "source-wrong-time" in codes(_grandmother_case(1766), "B")


def test_grandmother_at_a_plausible_grandchilds_baptism_is_kept():
    assert "source-wrong-time" not in codes(_grandmother_case(1712), "B")


def test_burial_indexed_by_surname_only_is_a_check_not_another_person():
    """Rio de Janeiro 1702 burial indexed only as 'Correa' for Catarina Correa."""
    c = FakeClient()
    c.add(gx_person("C", "Catarina Correa", "Female",
                    [gx_fact("Birth", "about 1635", "A+1635"), gx_fact("Death", "1702", "+1702")]))
    c.personas["R"] = persona(("c", "Correa", "Female", [gx_fact("Burial", "1702", "+1702")]),
                              collection="Brasil, Rio de Janeiro, Registros da Igreja Católica, 1616-1980")
    c.source("C", "S1", "Correa", "https://familysearch.org/ark:/61903/1:1:R")
    r = run(c, "C")
    assert "source-other-person" not in codes(r, "C")


# ------------------------------------------------------------- generation 14 review
def _domingos(note):
    c = FakeClient()
    c.add(gx_person("D", "Domingos Francisco do Vale", "Male",
                    [gx_fact("Birth", "about 1565", "A+1565"), gx_fact("Death", "22 de junho de 1647", "+1647-06-22")]))
    c.add(gx_person("M", "Maria Antônia", "Female", []))
    c.marry("D", "M")
    c.source("D", "S1", "Itaipu. Batismo de Manuel, filho de Antonio Francisco dos Santos e Theodora Maria",
             "https://www.familysearch.org/photos/artifacts/165728698", note=note)
    return codes(run(c, "D"), "D")


def test_researcher_note_naming_another_wife_is_flagged():
    assert "source-other-couple" in _domingos(
        "Neto paterno de Domingos Francisco e Maria Ferreira. Neto materno de Antonio Pereira Cordovil")


def test_researcher_note_naming_the_tree_wife_is_fine():
    assert "source-other-couple" not in _domingos("Filho de Domingos Francisco e de sua mulher Maria Antonia")


# ------------------------------------------------------------- re-run of gens 3-14
def test_own_baptism_when_father_and_son_share_a_name():
    """Maria Garcia de Souza (b. 25 Jul 1868): her father and her son are both Gabriel de
    Souza Nogueira. Her own baptism is not a grandchild's."""
    c = FakeClient()
    c.add(gx_person("M", "Maria Garcia de Souza", "Female",
                    [gx_fact("Birth", "25 de julho de 1868", "+1868-07-25")]))
    c.add(gx_person("G", "Gabriel de Souza Nogueira", "Male", [gx_fact("Birth", "1896", "+1896")]))
    c.child_of("G", "M")
    c.personas["R"] = persona(("c", "Maria de Souza Nogueira", "Female",
                               [gx_fact("Christening", "6 de setembro de 1868", "+1868-09-06"),
                                gx_fact("Birth", "25 de julho de 1868", "+1868-07-25")]),
                              [("f", "Gabriel de Souza Nogueira", "Male"), ("m", "Maria Luiza do Rozario", "Female")],
                              [("ParentChild", "f", "c"), ("ParentChild", "m", "c")])
    c.source("M", "S1", "Maria de Souza Nogueira", "https://familysearch.org/ark:/61903/1:1:R")
    r = run(c, "M")
    assert "source-wrong-time" not in codes(r, "M")
    assert r.evals["M"][0].role == "principal"


def test_entry_whose_birth_and_christening_disagree_gets_no_verdict():
    """Pouso Alegre: Domingos, son of Mariana Garcia de Souza (b. 1819), baptised 13 Jul 1839;
    the index says christening 1800, birth 1830."""
    c = FakeClient()
    c.add(gx_person("M", "Mariana Garcia de Souza", "Female",
                    [gx_fact("Birth", "24 de fevereiro de 1819", "+1819-02-24")]))
    c.personas["R"] = persona(("c", "", "Male", [gx_fact("Christening", "13 July 1800", "+1800-07-13"),
                                                 gx_fact("Birth", "1 de julho de 1830", "+1830-07-01")]),
                              [("f", "dos Santos", "Male"), ("m", "Garcia de Souza", "Female")],
                              [("ParentChild", "f", "c"), ("ParentChild", "m", "c"), ("Couple", "f", "m")])
    c.source("M", "S1", "Garcia de Souza", "https://familysearch.org/ark:/61903/1:1:R")
    assert "source-wrong-time" not in codes(run(c, "M"), "M")


def test_childs_baptism_with_surname_only_parents_is_not_wrong_time():
    """Candido Alcebíades Carneiro (b. 1804): baptism of son Domingos Candido Carneiro, 1838,
    parents indexed as 'Carneiro' and 'de Jesus'."""
    c = FakeClient()
    c.add(gx_person("C", "Candido Alcebíades Carneiro", "Male", [gx_fact("Birth", "1804", "+1804")]))
    c.add(gx_person("D", "Domingos Candido Carneiro", "Male", [gx_fact("Birth", "1838", "+1838")]))
    c.child_of("D", "C")
    c.personas["R"] = persona(("c", "Domingos Candido Carneiro", "Male",
                               [gx_fact("Christening", "19 August 1838", "+1838-08-19")]),
                              [("f", "Carneiro", "Male"), ("m", "de Jesus", "Female")],
                              [("ParentChild", "f", "c"), ("ParentChild", "m", "c")])
    c.source("C", "S1", "Domingos Candido Carneiro", "https://familysearch.org/ark:/61903/1:1:R")
    r = run(c, "C")
    assert "source-wrong-time" not in codes(r, "C")


def test_sons_baptism_indexed_by_given_name_only():
    """Francisco Garcia Duarte (b. c1783): 'Francisco', christened 1819, son of 'Gariça Duarte'."""
    c = FakeClient()
    c.add(gx_person("F", "Francisco Garcia Duarte", "Male", [gx_fact("Birth", "about 1783", "A+1783")]))
    c.add(gx_person("S", "Francisco Garcia Duarte", "Male", [gx_fact("Birth", "1819", "+1819")]))
    c.child_of("S", "F")
    c.personas["R"] = persona(("c", "Francisco", "Male", [gx_fact("Christening", "1819", "+1819")]),
                              [("f", "Gariça Duarte", "Male"), ("m", "Luiza Joaquina", "Female")],
                              [("ParentChild", "f", "c"), ("ParentChild", "m", "c")])
    c.source("F", "S1", "Francisco", "https://familysearch.org/ark:/61903/1:1:R")
    assert "source-wrong-time" not in codes(run(c, "F"), "F")


def _joanna(note=""):
    """Groom's marriage, 1823: the index gives his mother Joanna Maria the bride's parents."""
    c = FakeClient()
    c.add(gx_person("J", "Joanna Maria de Souza", "Female", [gx_fact("Birth", "1785", "+1785")]))
    c.add(gx_person("F", "José Garcia Duarte", "Male", []))
    c.add(gx_person("M", "Maria das Neves Freitas", "Female", []))
    c.child_of("J", "F", "M")
    c.personas["R"] = persona(("b", "Joanna Maria", "Female", [gx_fact("Marriage", "1823", "+1823")]),
                              [("g", "Joze Vinancio Carneiro", "Male"), ("bf", "Domingos Pereira dos Santos", "Male"),
                               ("bm", "Anna Ignacia", "Female")],
                              [("Couple", "g", "b"), ("ParentChild", "bf", "b"), ("ParentChild", "bm", "b")])
    c.source("J", "766N-YVX", "Joanna Maria", "https://familysearch.org/ark:/61903/1:1:R")
    if note:
        c.person_note("J", note)
    return codes(run(c, "J"), "J")


def test_parent_conflict_is_a_problem_without_a_note():
    assert "parents-conflict" in _joanna()


def test_record_discussed_in_a_note_is_only_info():
    r = _joanna("Indice 766N-YVX: pais trocados; o indice junta Joanna Maria aos pais da noiva.")
    assert "parents-conflict" not in r and "reviewed-in-note" in r


def test_namesake_sons_marriage_naming_both_parents():
    """1819: Anacleta Rosa marries José Garcia, son of José Garcia and Maria das Neves;
    José Garcia Duarte (d. 1802) was married to Maria das Neves Freitas."""
    c = FakeClient()
    c.add(gx_person("J", "José Garcia Duarte", "Male",
                    [gx_fact("Birth", "1733", "+1733"), gx_fact("Death", "22 Fevereiro 1802", "+1802-02-22")]))
    c.add(gx_person("M", "Maria das Neves Freitas", "Female", []))
    c.marry("J", "M")
    c.personas["R"] = persona(("a", "Anacleta Rosa", "Female", [gx_fact("Marriage", "17 de maio de 1819", "+1819-05-17")]),
                              [("g", "José Garcia", "Male"), ("gf", "José Garcia", "Male"), ("gm", "Maria Das Neves", "Female")],
                              [("Couple", "g", "a"), ("ParentChild", "gf", "g"), ("ParentChild", "gm", "g"),
                               ("Couple", "gf", "gm")])
    c.source("J", "S1", "Anacleta Rosa", "https://familysearch.org/ark:/61903/1:1:R")
    r = run(c, "J")
    assert "source-wrong-time" not in codes(r, "J")


def _mother_case(mother_birth, child_bapt):
    c = FakeClient()
    c.add(gx_person("A", "Appolonia André", "Female", [gx_fact("Birth", *mother_birth)]))
    c.add(gx_person("K", "Maria Marques André", "Female", [gx_fact("Christening", *child_bapt)]))
    c.child_of("K", "A")
    r = run(c, "A")
    return {i.code: i.severity for i in r.issues if i.person_id == "A"}


def test_mother_born_after_her_child_is_an_error_even_with_baptism_dates():
    sev = _mother_case(("3 de março de 1658", "+1658-03-03"), ("19 Fevereiro 1651", "+1651-02-19"))
    assert sev.get("parent-younger-than-child") == "error"


def test_mother_estimated_a_few_years_off_stays_a_warning():
    sev = _mother_case(("about 1640", "A+1640"), ("1645", "+1645"))
    assert sev.get("parent-too-young") == "warning"


# ------------------------------------------------------------- generations 15-25
def test_surname_written_as_initial():
    """Paranhos index 'Sabasthiam F' / 'Maria F' for Sebastiam Fernandes / Maria Fernandez."""
    assert nm.compare("Sabasthiam F", "Sebastiam Fernandes").ok
    assert nm.compare("Maria F", "Maria Fernandez").ok
    assert not nm.compare("Maria F", "Maria Gomes").ok


def test_other_couple_check_skips_same_sex_pairs():
    from fsaudit.checks import _other_couple
    from fsaudit.model import Person
    p = Person(id="S", name="Salvador Pires", gender="Male", names=["Salvador Pires"])
    assert _other_couple(p, "Genealogia: Salvador Pires e Manoel Pires", ["Mécia Rodrigues"]) is None
    assert _other_couple(p, "filho de Salvador Pires e Catarina Dias", ["Mécia Rodrigues"])


def test_compiled_index_with_dates_inside_the_life_is_kept():
    """'United States, Wikipedia, Prominent Persons Index, 1500-2022': Philip V, d. 1322."""
    c = FakeClient()
    c.add(gx_person("P", "Philippe V le Long", "Male",
                    [gx_fact("Birth", "1293", "+1293"), gx_fact("Death", "3 January 1322", "+1322-01-03")]))
    c.personas["R"] = persona(("p", "Philip V", "Male", [gx_fact("Death", "3 Jan 1322", "+1322-01-03")]),
                              collection="United States, Wikipedia, Prominent Persons Index, 1500-2022")
    c.source("P", "S1", "Philip V", "https://familysearch.org/ark:/61903/1:1:R")
    assert "source-wrong-time" not in codes(run(c, "P"), "P")


def test_undated_marriage_naming_the_tree_spouse_is_kept():
    c = FakeClient()
    c.add(gx_person("U", "Ulrich IV von Württemberg", "Male",
                    [gx_fact("Birth", "1340", "+1340"), gx_fact("Death", "1388", "+1388")]))
    c.add(gx_person("E", "Elisabeth von Bayern", "Female", []))
    c.marry("U", "E")
    c.personas["R"] = persona(("u", "Ulrich von Wuerttenberg", "Male", []),
                              [("e", "Elisabeth von Bayern", "Female")], [("Couple", "u", "e")],
                              collection="Germany, Marriages, 1558-1929")
    c.source("U", "S1", "Ulrich von Wuerttenberg", "https://familysearch.org/ark:/61903/1:1:R")
    assert "source-wrong-time" not in codes(run(c, "U"), "U")


def test_brites_is_beatriz():
    """Ribeira Grande 1620: 'filha de Domingos Pires e de Brites da Costa' = Beatriz da Costa."""
    assert nm.compare("Brites da Costa", "Beatriz Da Costa").ok
    assert not nm.compare("Brianda da Costa", "Beatriz da Costa").ok
