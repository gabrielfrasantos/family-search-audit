"""Turn FamilySearch GEDCOM X JSON into simple Python objects and gather a family."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Optional

from .dates import FuzzyDate, parse_gx_date

BIRTH_TYPES = ("Birth", "Christening", "Baptism")
DEATH_TYPES = ("Death", "Burial")

TREE_URL = "https://www.familysearch.org/tree/person/details/{}"
ARK_URL = "https://www.familysearch.org/ark:/61903/{}"


def short_type(t: str) -> str:
    return (t or "").rstrip("/").split("/")[-1]


@dataclass
class Fact:
    type: str
    date: Optional[FuzzyDate]
    date_text: str = ""
    place: str = ""

    @classmethod
    def from_gx(cls, f: dict) -> "Fact":
        d = f.get("date") or {}
        return cls(short_type(f.get("type", "")), parse_gx_date(d), d.get("original", "") or "",
                   (f.get("place") or {}).get("original", "") or "")


@dataclass
class Persona:
    """An indexed record (1:1:XXXX) attached as a source."""
    ark: str
    collection: str = ""
    image_ark: str = ""
    principal_id: str = ""
    names: dict[str, str] = field(default_factory=dict)     # local id -> name
    genders: dict[str, str] = field(default_factory=dict)
    facts: dict[str, list[Fact]] = field(default_factory=dict)
    parents_of: dict[str, list[str]] = field(default_factory=dict)   # child -> parents
    couples: list[tuple[str, str]] = field(default_factory=list)

    @property
    def principal_name(self) -> str:
        return self.names.get(self.principal_id, "")

    @property
    def principal_facts(self) -> list[Fact]:
        return self.facts.get(self.principal_id, [])

    @property
    def event_type(self) -> str:
        for f in self.principal_facts:
            if f.type in BIRTH_TYPES + DEATH_TYPES + ("Marriage",):
                return f.type
        coll = self.collection.lower()
        for key, t in (("bapt", "Baptism"), ("batis", "Baptism"), ("christ", "Christening"),
                       ("birth", "Birth"), ("nasc", "Birth"), ("marri", "Marriage"),
                       ("casam", "Marriage"), ("matrim", "Marriage"), ("death", "Death"),
                       ("obit", "Death"), ("óbit", "Death"), ("burial", "Burial")):
            if key in coll:
                return t
        return ""

    def role_of(self, local_id: str) -> str:
        if local_id == self.principal_id:
            return "principal"
        if local_id in self.parents_of.get(self.principal_id, []):
            return "parent"
        for a, b in self.couples:
            if self.principal_id in (a, b) and local_id in (a, b):
                return "spouse"
        for child, parents in self.parents_of.items():
            if local_id in parents and child != self.principal_id:
                # parent of the spouse (marriage records)
                return "parent-of-spouse"
        return "other"

    def parents_names(self, local_id: Optional[str] = None) -> list[str]:
        lid = local_id or self.principal_id
        return [self.names[p] for p in self.parents_of.get(lid, []) if p in self.names]

    def spouse_names(self, local_id: Optional[str] = None) -> list[str]:
        lid = local_id or self.principal_id
        out = []
        for a, b in self.couples:
            if lid == a and b in self.names:
                out.append(self.names[b])
            elif lid == b and a in self.names:
                out.append(self.names[a])
        return out

    @classmethod
    def from_gx(cls, ark: str, data: dict) -> "Persona":
        p = cls(ark=ark)
        for sd in data.get("sourceDescriptions", []) or []:
            rt = short_type(sd.get("resourceType", ""))
            about = sd.get("about", "") or ""
            if rt == "Collection":
                p.collection = ((sd.get("titles") or [{}])[0].get("value", "")) or p.collection
            m = re.search(r"(3:1:[A-Z0-9-]+)", about)
            if m and not p.image_ark:
                p.image_ark = m.group(1)
        for person in data.get("persons", []) or []:
            lid = person.get("id", "")
            nf = (((person.get("names") or [{}])[0].get("nameForms") or [{}])[0])
            p.names[lid] = nf.get("fullText", "") or ""
            p.genders[lid] = short_type((person.get("gender") or {}).get("type", ""))
            p.facts[lid] = [Fact.from_gx(f) for f in person.get("facts", []) or []]
            if person.get("principal"):
                p.principal_id = lid
        if not p.principal_id and p.names:
            p.principal_id = next(iter(p.names))
        for r in data.get("relationships", []) or []:
            a = (r.get("person1") or {}).get("resource", "").lstrip("#")
            b = (r.get("person2") or {}).get("resource", "").lstrip("#")
            t = short_type(r.get("type", ""))
            if t == "ParentChild":
                p.parents_of.setdefault(b, []).append(a)
            elif t == "Couple":
                p.couples.append((a, b))
        return p


@dataclass
class SourceRef:
    id: str
    title: str = ""
    about: str = ""
    citation: str = ""
    tags: list[str] = field(default_factory=list)
    persona: Optional[Persona] = None
    kind: str = "other"          # record | image | tree | other

    @property
    def image_ark(self) -> str:
        if self.persona and self.persona.image_ark:
            return self.persona.image_ark
        m = re.search(r"(3:1:[A-Z0-9-]+)", self.about or "")
        return m.group(1) if m else ""

    @property
    def persona_ark(self) -> str:
        m = re.search(r"(1:1:[A-Z0-9-]+)", self.about or "")
        return m.group(1) if m else ""

    @property
    def url(self) -> str:
        if self.persona_ark:
            return ARK_URL.format(self.persona_ark)
        if self.image_ark:
            return ARK_URL.format(self.image_ark)
        return self.about if (self.about or "").startswith("http") else ""


TREE_WORDS = ("family tree", "árvore", "arvore", "genealogies", "geni", "myheritage",
              "wikitree", "ancestry member", "public member", "pedigree", "find a grave",
              "billiongraves", "compiled", "ancestral file", "family group")
RECORD_WORDS = ("church", "igreja", "catholic", "católica", "catolica", "parish", "paroquia",
                "paróquia", "civil", "registro", "registros", "registration", "baptism",
                "batismo", "batismos", "christening", "marriage", "casamento", "matrim",
                "death", "óbito", "obito", "burial", "census", "censo", "immigration",
                "imigração", "passport", "passaporte", "notarial", "inventário", "inventario")


def classify_source(s: SourceRef) -> str:
    text = f"{s.title} {s.citation} {s.persona.collection if s.persona else ''}".lower()
    if any(w in text for w in TREE_WORDS):
        return "tree"
    if s.persona is not None:
        return "record"
    if s.image_ark:
        return "image"
    if any(w in text for w in RECORD_WORDS):
        return "record-citation"
    return "other"


@dataclass
class Person:
    id: str
    name: str
    names: list[str] = field(default_factory=list)
    gender: str = ""
    living: bool = False
    facts: list[Fact] = field(default_factory=list)
    sources: list[SourceRef] = field(default_factory=list)
    role: str = ""            # focus | parent | spouse | child | sibling | spouse-parent
    loaded_sources: bool = False

    @property
    def url(self) -> str:
        return TREE_URL.format(self.id)

    def fact(self, *types: str) -> Optional[Fact]:
        for t in types:
            for f in self.facts:
                if f.type == t and (f.date or f.place):
                    return f
        return None

    @property
    def birth(self) -> Optional[FuzzyDate]:
        f = self.fact("Birth")
        if f and f.date:
            return f.date
        f = self.fact("Christening", "Baptism")
        if f and f.date:
            d = f.date
            return FuzzyDate(d.year, d.month, d.day, approx=True, qualifier="", text=f"bapt. {d}")
        return None

    @property
    def death(self) -> Optional[FuzzyDate]:
        f = self.fact("Death") or self.fact("Burial")
        return f.date if f else None

    @property
    def label(self) -> str:
        b = self.birth.year if self.birth else "?"
        d = self.death.year if self.death else ("Living" if self.living else "?")
        return f"{self.name} ({b}–{d}) [{self.id}]"

    @classmethod
    def from_gx(cls, data: dict, pid: str) -> "Person":
        persons = data.get("persons", []) or []
        raw = next((p for p in persons if p.get("id") == pid), persons[0] if persons else {})
        disp = raw.get("display", {}) or {}
        names = []
        for n in raw.get("names", []) or []:
            for nf in n.get("nameForms", []) or []:
                if nf.get("fullText"):
                    names.append(nf["fullText"])
        name = disp.get("name") or (names[0] if names else pid)
        if name not in names:
            names.insert(0, name)
        return cls(id=pid, name=name, names=list(dict.fromkeys(names)),
                   gender=short_type((raw.get("gender") or {}).get("type", "")) or disp.get("gender", ""),
                   living=bool(raw.get("living")),
                   facts=[Fact.from_gx(f) for f in raw.get("facts", []) or []])


@dataclass
class Couple:
    spouse_id: str
    marriage: Optional[Fact] = None


@dataclass
class Family:
    focus: Person
    people: dict[str, Person] = field(default_factory=dict)
    parents: list[str] = field(default_factory=list)
    couples: list[Couple] = field(default_factory=list)
    children: list[tuple[str, list[str]]] = field(default_factory=list)  # child, its parents
    siblings: list[tuple[str, list[str]]] = field(default_factory=list)  # sibling, its parents
    parents_of: dict[str, list[str]] = field(default_factory=dict)       # any id -> parent ids
    notes: list[str] = field(default_factory=list)

    def p(self, pid: str) -> Person:
        return self.people[pid]

    @property
    def spouses(self) -> list[str]:
        return [c.spouse_id for c in self.couples]

    @property
    def scored_ids(self) -> list[str]:
        return [self.focus.id] + self.parents + self.spouses + [c for c, _ in self.children]


# --- gathering ----------------------------------------------------------------------
def _rels_parents(data: Optional[dict]) -> list[tuple[str, list[str]]]:
    out = []
    for r in (data or {}).get("childAndParentsRelationships", []) or []:
        child = (r.get("child") or {}).get("resourceId", "")
        ps = [(r.get(k) or {}).get("resourceId", "") for k in ("parent1", "parent2")]
        out.append((child, [x for x in ps if x]))
    return out


def gather_family(client, pid: str, with_siblings: bool = True,
                  log: Callable[[str], None] = print) -> Family:
    def load(pid_: str, role: str) -> Optional[Person]:
        if pid_ in fam.people:
            return fam.people[pid_]
        data = client.person(pid_)
        if not data:
            fam.notes.append(f"Could not read person {pid_}")
            return None
        person = Person.from_gx(data, pid_)
        person.role = role
        fam.people[pid_] = person
        return person

    data = client.person(pid)
    if not data:
        raise SystemExit(f"Person {pid} not found or not accessible.")
    focus = Person.from_gx(data, pid)
    focus.role = "focus"
    fam = Family(focus=focus, people={pid: focus})
    log(f"Focus: {focus.label}")

    # parents (may be several parent sets)
    for child, ps in _rels_parents(client.parents(pid)):
        if child != pid:
            continue
        fam.parents_of[pid] = sorted(set(fam.parents_of.get(pid, []) + ps))
        for x in ps:
            if x not in fam.parents and load(x, "parent"):
                fam.parents.append(x)
    if len([r for r in _rels_parents(client.parents(pid)) if r[0] == pid]) > 1:
        fam.notes.append("The focus person has more than one set of parents in the tree.")

    # spouses + marriages
    sp = client.spouses(pid) or {}
    for r in sp.get("relationships", []) or []:
        if short_type(r.get("type", "")) != "Couple":
            continue
        a = (r.get("person1") or {}).get("resourceId", "")
        b = (r.get("person2") or {}).get("resourceId", "")
        other = b if a == pid else a
        if not other or not load(other, "spouse"):
            continue
        marriage = next((Fact.from_gx(f) for f in r.get("facts", []) or []
                         if short_type(f.get("type", "")) == "Marriage"), None)
        fam.couples.append(Couple(other, marriage))
        for child, ps in _rels_parents(client.parents(other)):
            if child == other:
                fam.parents_of[other] = sorted(set(fam.parents_of.get(other, []) + ps))

    # children
    for child, ps in _rels_parents(client.children(pid)):
        if child and child != pid and load(child, "child"):
            fam.children.append((child, ps))
            fam.parents_of[child] = sorted(set(fam.parents_of.get(child, []) + ps))

    # siblings: children of each parent
    if with_siblings and fam.parents:
        seen = {pid}
        for par in fam.parents:
            for child, ps in _rels_parents(client.children(par)):
                if child in seen or not child:
                    continue
                seen.add(child)
                if load(child, "sibling"):
                    fam.siblings.append((child, ps))
                    fam.parents_of[child] = sorted(set(fam.parents_of.get(child, []) + ps))
    log(f"Loaded {len(fam.parents)} parents, {len(fam.couples)} spouses, "
        f"{len(fam.children)} children, {len(fam.siblings)} siblings")
    return fam


def load_sources(client, person: Person, read_personas: bool = True) -> None:
    data = client.sources(person.id) or {}
    descs = {d.get("id"): d for d in data.get("sourceDescriptions", []) or []}
    refs = []
    for p in data.get("persons", []) or []:
        if p.get("id") == person.id or not refs:
            refs = p.get("sources", []) or refs
    if not refs:  # some responses only list descriptions
        refs = [{"descriptionId": k} for k in descs]
    for ref in refs:
        did = ref.get("descriptionId") or (ref.get("description", "") or "").lstrip("#")
        d = descs.get(did, {})
        s = SourceRef(
            id=did,
            title=((d.get("titles") or [{}])[0].get("value", "")) or "",
            about=d.get("about", "") or "",
            citation=((d.get("citations") or [{}])[0].get("value", "")) or "",
            tags=[short_type(t.get("resource", "")) for t in ref.get("tags", []) or []],
        )
        if read_personas and s.persona_ark:
            pdata = client.persona(s.persona_ark.split(":", 2)[-1])
            if pdata:
                s.persona = Persona.from_gx(s.persona_ark, pdata)
        s.kind = classify_source(s)
        person.sources.append(s)
    person.loaded_sources = True
