"""Offline fake of the FamilySearch API, shaped like the real GEDCOM X answers."""
from __future__ import annotations


def gx_date(original: str, formal: str = "") -> dict:
    d = {"original": original}
    if formal:
        d["formal"] = formal
    return d


def gx_fact(t: str, original: str = "", formal: str = "", place: str = "") -> dict:
    f = {"type": f"http://gedcomx.org/{t}"}
    if original or formal:
        f["date"] = gx_date(original, formal)
    if place:
        f["place"] = {"original": place}
    return f


def gx_person(pid: str, name: str, gender: str, facts=(), alt_names=(), living=False) -> dict:
    names = [{"nameForms": [{"fullText": name}]}] + [{"nameForms": [{"fullText": n}]} for n in alt_names]
    return {"id": pid, "living": living, "gender": {"type": f"http://gedcomx.org/{gender}"},
            "names": names, "facts": list(facts), "display": {"name": name, "gender": gender}}


def persona(principal: tuple, others=(), rels=(), collection="Brasil, Minas Gerais, Registros da Igreja Católica, 1706-2018",
            image_ark="3:1:DMIM-TEST-IMG1") -> dict:
    """principal = (local_id, name, gender, [facts]); others = [(local_id, name, gender)];
    rels = [("ParentChild", parent, child) | ("Couple", a, b)]"""
    lid, name, g, facts = principal
    persons = [{"id": lid, "principal": True, "gender": {"type": f"http://gedcomx.org/{g}"},
                "names": [{"nameForms": [{"fullText": name}]}], "facts": list(facts)}]
    for o in others:
        persons.append({"id": o[0], "principal": False, "gender": {"type": f"http://gedcomx.org/{o[2]}"},
                        "names": [{"nameForms": [{"fullText": o[1]}]}], "facts": []})
    return {
        "persons": persons,
        "relationships": [{"type": f"http://gedcomx.org/{t}", "person1": {"resource": f"#{a}"},
                           "person2": {"resource": f"#{b}"}} for t, a, b in rels],
        "sourceDescriptions": [
            {"resourceType": "http://gedcomx.org/Collection", "titles": [{"value": collection}],
             "about": "https://www.familysearch.org/platform/records/collections/2177275"},
            {"resourceType": "http://gedcomx.org/DigitalArtifact",
             "about": f"https://www.familysearch.org/ark:/61903/{image_ark}"},
        ],
    }


class FakeClient:
    def __init__(self):
        self.persons: dict[str, dict] = {}
        self.parent_rels: list[tuple[str, list[str]]] = []      # (child, [parents])
        self.couples: list[tuple[str, str, dict | None]] = []   # (a, b, marriage fact)
        self.sources_: dict[str, list[tuple[str, str, str, list[str]]]] = {}  # pid -> [(id,title,about,tags)]
        self.notes_: dict[str, str] = {}
        self.reasons_: dict[tuple[str, str], str] = {}          # (pid, source id) -> attach reason
        self.personas: dict[str, dict] = {}
        self.texts: dict[str, str] = {}
        self.blobs: dict[str, bytes] = {}
        self.preferred: dict[str, list[str]] = {}               # child -> preferred parents
        self.merged: dict[str, str] = {}                        # old id -> surviving id
        self.calls = 0
        self.cache_hits = 0

    # builder helpers
    def add(self, p: dict):
        self.persons[p["id"]] = p

    def child_of(self, child: str, *parents: str):
        self.parent_rels.append((child, list(parents)))

    def marry(self, a: str, b: str, marriage: dict | None = None):
        self.couples.append((a, b, marriage))

    def source(self, pid: str, sid: str, title: str, about: str = "", tags=(), note: str = "",
               reason: str = ""):
        self.sources_.setdefault(pid, []).append((sid, title, about, list(tags)))
        if note:
            self.notes_[sid] = note
        if reason:
            self.reasons_[(pid, sid)] = reason

    # API surface used by fsaudit
    def person(self, pid):
        self.calls += 1
        pid = self.merged.get(pid, pid)          # FamilySearch redirects a merged ID
        return {"persons": [self.persons[pid]]} if pid in self.persons else None

    def _cap(self, rels):
        return [{"id": "R-" + c + "-" + "-".join(ps), "child": {"resourceId": c},
                 **{f"parent{i + 1}": {"resourceId": p} for i, p in enumerate(ps)}} for c, ps in rels]

    def _id(self, x):
        return self.merged.get(x, x)

    def parents(self, pid):
        rels = [(c, ps) for c, ps in self.parent_rels if self._id(c) == self._id(pid)]
        return {"childAndParentsRelationships": self._cap(rels)} if rels else None

    def children(self, pid):
        rels = [(c, ps) for c, ps in self.parent_rels if self._id(pid) in map(self._id, ps)]
        return {"childAndParentsRelationships": self._cap(rels)} if rels else None

    def spouses(self, pid):
        rels = []
        for a, b, m in self.couples:
            if pid in (a, b):
                r = {"type": "http://gedcomx.org/Couple", "person1": {"resourceId": a},
                     "person2": {"resourceId": b}}
                if m:
                    r["facts"] = [m]
                rels.append(r)
        return {"relationships": rels} if rels else None

    def sources(self, pid):
        lst = self.sources_.get(pid, [])
        if not lst:
            return None
        return {"persons": [{"id": pid, "sources": [
            {"descriptionId": sid, "tags": [{"resource": f"http://gedcomx.org/{t}"} for t in tags],
             **({"attribution": {"changeMessage": self.reasons_[(pid, sid)]}}
                if (pid, sid) in self.reasons_ else {})}
            for sid, _, _, tags in lst]}],
            "sourceDescriptions": [{"id": sid, "titles": [{"value": title}], "about": about,
                                    "notes": [{"text": self.notes_[sid]}] if sid in self.notes_ else []}
                                   for sid, title, about, _ in lst]}

    def preferred_parents_rel(self, pid):
        ps = self.preferred.get(pid)
        return "R-" + pid + "-" + "-".join(ps) if ps else None

    def persona(self, ark_id):
        return self.personas.get(ark_id)

    def record_hints(self, pid):
        return None

    def get_text(self, url, accept=""):
        for k, v in self.texts.items():
            if url.endswith(k):
                return v
        return None

    def get_bytes(self, url, accept=""):
        for k, v in self.blobs.items():
            if url.endswith(k):
                return v
        return None


def domingos_family() -> FakeClient:
    """Realistic family (Bento Ferreira Moreira) with deliberate problems injected."""
    c = FakeClient()
    c.add(gx_person("DEMO-001", "Bento Ferreira Moreira", "Male",
                    [gx_fact("Birth", "21 de novembro de 1773", "+1773-11-21", "Tiradentes, Minas Gerais, Brasil"),
                     gx_fact("Death", "1840", "+1840", "Campanha, Minas Gerais, Brasil")]))
    c.add(gx_person("DEMO-002", "Gertrudes Inácia de Jesus", "Female",
                    [gx_fact("Birth", "about 1780", "A+1780", "Tiradentes, Minas Gerais, Brasil")],
                    alt_names=["Gertrudes Ignacia Silveira"]))
    # injected: father born 1768 -> only 5 years old at Domingos' birth
    c.add(gx_person("XXXX-001", "Manoel Ferreira Moreira", "Male",
                    [gx_fact("Birth", "1768", "+1768", "Portugal")]))
    c.add(gx_person("XXXX-002", "Maria da Conceição", "Female", []))
    c.child_of("DEMO-001", "XXXX-001", "XXXX-002")
    # injected: spouse shares the father -> spouses are siblings
    c.child_of("DEMO-002", "XXXX-001", "XXXX-003")
    c.add(gx_person("XXXX-003", "Josefa Benedita", "Female", []))
    c.marry("DEMO-001", "DEMO-002", gx_fact("Marriage", "about 1797", "A+1797", "Tiradentes, Minas Gerais, Brasil"))
    kids = [
        ("DEMO-011", "Ana Margarida de Jesus", "Female", "26 Sep 1802", "+1802-09-26"),
        ("DEMO-012", "Rita Clemência de Cássia", "Female", "9 Mar 1808", "+1808-03-09"),
        ("DEMO-003", "Manuel Luis dos Reis", "Male", "1800", "+1800"),
        ("DUPL-001", "Ana Margarida de Jesus", "Female", "1802", "+1802"),       # duplicate
        ("LATE-001", "Floriano Ferreira Moreira", "Male", "1845", "+1845"),     # after father's death
    ]
    for pid, name, g, orig, formal in kids:
        t = "Christening" if pid in ("DEMO-011", "DEMO-012") else "Birth"
        c.add(gx_person(pid, name, g, [gx_fact(t, orig, formal, "Tiradentes, Minas Gerais, Brasil")]))
        c.child_of(pid, "DEMO-001", "DEMO-002")
    # sources
    bapt_1802 = persona(("c", "Anna Silveira Ferra Moreira", "Female",
                         [gx_fact("Baptism", "26 Sep 1802", "+1802-09-26", "Tiradentes, Minas Gerais, Brazil")]),
                        [("f", "Bento Ferra Moreira", "Male"), ("m", "Gertrudes Ignacia Silveira", "Female")],
                        [("ParentChild", "f", "c"), ("ParentChild", "m", "c"), ("Couple", "f", "m")],
                        image_ark="3:1:DMIM-0001-001")
    c.personas["DMRC-0001"] = bapt_1802
    about = "https://familysearch.org/ark:/61903/1:1:DMRC-0001"
    for pid in ("DEMO-011", "DEMO-001", "DEMO-002"):
        c.source(pid, "DMSR-001", "Batismo de Anna, 26 set 1802, Tiradentes", about)
    bapt_1808 = persona(("c", "Ritta Silvra Ferra Moreyra", "Female",
                         [gx_fact("Baptism", "9 Mar 1808", "+1808-03-09", "Tiradentes, Minas Gerais, Brazil")]),
                        [("f", "Bento Ferra Moreyra", "Male"), ("m", "Gertes Inca Silvra", "Female")],
                        [("ParentChild", "f", "c"), ("ParentChild", "m", "c")], image_ark="3:1:DMIM-0001-002")
    c.personas["DMRC-0002"] = bapt_1808
    for pid in ("DEMO-012", "DEMO-001"):
        c.source(pid, "DMSR-002", "Batismo de Ritta, 9 mar 1808", "https://familysearch.org/ark:/61903/1:1:DMRC-0002")
    # injected: record of an unrelated man attached to Domingos
    c.personas["WRNG-001"] = persona(("p", "Joaquim José da Silva", "Male",
                                      [gx_fact("Death", "3 Jan 1840", "+1840-01-03", "Lisboa, Portugal")]),
                                     collection="Portugal, Lisboa, Registos Paroquiais", image_ark="3:1:WRNG-IMG")
    c.source("DEMO-001", "WRNG-SRC", "Óbito de Joaquim José da Silva",
             "https://familysearch.org/ark:/61903/1:1:WRNG-001", tags=["Death"])
    # a tree-only source on Manuel
    c.source("DEMO-003", "TREE-1", "Geni family tree: Manuel Luis dos Reis", "https://www.geni.com/x")
    return c
