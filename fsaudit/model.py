"""Turn FamilySearch GEDCOM X JSON into simple Python objects and gather a family."""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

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
    date: FuzzyDate | None
    date_text: str = ""
    place: str = ""

    @classmethod
    def from_gx(cls, f: dict) -> Fact:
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
        # Death and marriage records often also carry an (estimated) Birth fact, so the
        # rarer event types win over Birth whatever their order in the record.
        types = {f.type for f in self.principal_facts}
        for t in ("Death", "Burial", "Marriage", "Christening", "Baptism", "Birth"):
            if t in types:
                return t
        coll = self.collection.lower()
        for key, t in (("bapt", "Baptism"), ("batis", "Baptism"), ("christ", "Christening"),
                       ("birth", "Birth"), ("nasc", "Birth"), ("marri", "Marriage"),
                       ("casam", "Marriage"), ("matrim", "Marriage"), ("death", "Death"),
                       ("obit", "Death"), ("óbit", "Death"), ("burial", "Burial")):
            if key in coll:
                return t
        return ""

    def role_of(self, local_id: str) -> str:
        pid = self.principal_id
        if local_id == pid:
            return "principal"
        parents = self.parents_of.get(pid, [])
        if local_id in parents:
            return "parent"
        spouses = [b if a == pid else a for a, b in self.couples if pid in (a, b)]
        if local_id in spouses:
            return "spouse"
        if any(local_id in self.parents_of.get(p, []) for p in parents):
            return "grandparent"          # baptisms in Portugal name both sets of grandparents
        if any(local_id in self.parents_of.get(s, []) for s in spouses):
            return "parent-of-spouse"     # marriage records name the bride's/groom's parents
        return "other"

    def children_of(self, local_id: str) -> list[str]:
        """Local ids the record gives as children of local_id."""
        return [c for c, ps in self.parents_of.items() if local_id in ps]

    def parents_names(self, local_id: str | None = None) -> list[str]:
        lid = local_id or self.principal_id
        return [self.names[p] for p in self.parents_of.get(lid, []) if p in self.names]

    def spouse_names(self, local_id: str | None = None) -> list[str]:
        lid = local_id or self.principal_id
        out = []
        for a, b in self.couples:
            if lid == a and b in self.names:
                out.append(self.names[b])
            elif lid == b and a in self.names:
                out.append(self.names[a])
        return out

    @classmethod
    def from_gx(cls, ark: str, data: dict) -> Persona:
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
                # civil marriage indexes keep the marriage on the couple, not on the people
                for f in r.get("facts", []) or []:
                    fact = Fact.from_gx(f)
                    if fact.type in ("Marriage", "MarriageRegistration") and fact.date:
                        fact.type = "Marriage"
                        for who in (a, b):
                            lst = p.facts.setdefault(who, [])
                            if not any(x.type == "Marriage" for x in lst):
                                lst.append(fact)
        return p


@dataclass
class SourceRef:
    id: str
    title: str = ""
    about: str = ""
    citation: str = ""
    tags: list[str] = field(default_factory=list)
    persona: Persona | None = None
    notes: str = ""              # researcher's note text on the source
    reason: str = ""             # why it was attached ("reason" typed when attaching it)
    kind: str = "other"          # record | image | unread | cited-record | tree | record-citation | other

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


# Compiled or derived material: other people's research, indexes of indexes, printed
# genealogies. Useful leads, never primary evidence.
TREE_WORDS = ("family tree", "árvore", "arvore", "genealogies", "genealogy", "genealogia",
              "genealogie", "généalogie", "geni.com", "myheritage", "wikitree", "ancestry member",
              "public member", "pedigree", "find a grave", "billiongraves", "compiled",
              "ancestral file", "family group", "wikipedia", "prominent persons", "peerage",
              "nobiliário", "nobiliario", "nobiliaire", "linhagens", "linajes", "adelslexikon",
              "stammtafel", "europäische stammtafeln", "dictionary of", "biographical",
              "biografia", "biographie", "who's who", "family histor", "história da família",
              "historia genealógica", "historia genealogica", "community trees",
              "international genealogical index", "rootsweb", "worldconnect",
              "one world tree", "family data collection", "millennium file", "u.s. and international marriage")

# Archive series: registers made at the time by a church, a state, a notary or a court.
RECORD_WORDS = ("church", "igreja", "catholic", "católica", "catolica", "católicos", "parish",
                "paroquia", "paróquia", "parroquia", "parrocchia", "paroisse", "paroissiaux",
                "kirchenbuch", "kirchenbücher", "kirche", "evangelisch", "kerk", "doop", "trouw",
                "begraaf", "dtb", "civil", "registro", "registros", "registos", "registres",
                "registri", "stato civile", "état civil", "etat civil", "standesamt",
                "burgerlijke", "registration", "baptism", "batismo", "batismos", "bautismo",
                "christening", "marriage", "casamento", "matrimonio", "matrim", "death",
                "óbito", "obito", "defunciones", "burial", "sepultamento", "census", "censo",
                "recensement", "volkszählung", "immigration", "imigração", "emigration",
                "passport", "passaporte", "passenger", "notarial", "notariais", "notary",
                "inventário", "inventario", "testamento", "probate", "wills", "court",
                "tribunal", "military", "militar", "land records", "sesmaria", "naturaliza",
                "newspaper", "jornal", "obituar",
                # vital events in the languages of the collections met so far
                "birth", "nascimento", "nascimentos", "nacimiento", "naissance", "geburt",
                "geboorte", "nascit", "assento", "assentos", "taufe", "heirat", "huwelijk",
                "matrimoni", "morti", "decess", "décès", "deces", "overlijd", "sterbe",
                "defunç", "defunc", "sepultura", "enterro", "rol de", "lista nominativa")


# An exact place in an archive: a volume or book number AND a folio or page number
# ("SAESP vol. 25 fls. 115", "livro 3, fl. 12v", "maço 4, p. 7").
ARCHIVE_REF = re.compile(
    r"\b(?:vol(?:ume)?|v|livro|liv|lv|ma[cç]o|caixa|cx|c[oó]dice|tomo|book|bd|deel)\.?\s*[nº°o.]*\s*\d+"
    r".{0,60}?\b(?:fls?|folhas?|f|folio|p|pp|pag|p[aá]gina|page|blz|seite)\.?\s*\d+",
    re.IGNORECASE)

# Archives whose online viewers show the original registers.
ARCHIVE_HOSTS = ("culturacores.azores.gov.pt", "digitarq.", "tombo.pt", "pesquisa.auc.uc.pt",
                 "arquivos.pt", "adb.uminho.pt", "archeevo", "pares.mcu.es", "arquivonacional.gov.br",
                 "siaapm.cultura.mg.gov.br", "arquivoestado.sp.gov.br")


def classify_source(s: SourceRef) -> str:
    """record = indexed archive entry · image = archive image without index ·
    cited-record = citation of an archive document by its exact place (volume and folio) ·
    tree = compilation/derived · record-citation = citation of a record without a link ·
    other = anything else (notes, books, web pages)."""
    text = f"{s.title} {s.citation} {s.persona.collection if s.persona else ''}".lower()
    if any(w in text for w in TREE_WORDS) or re.search(r"\b(geni|igi)\b", text):
        return "tree"
    if s.persona is not None:
        # FamilySearch's indexed collections are archive series; the compilations among them
        # (IGI, Ancestral File, Find a Grave, family histories…) were caught just above.
        return "record"
    if any(h in (s.about or "") for h in ARCHIVE_HOSTS) and any(w in text for w in RECORD_WORDS):
        return "image"      # a register read on an archive's own viewer (Culturaçores, Digitarq…)
    if s.image_ark:
        # a film image can be a parish book or a printed book: trust it only when the title
        # says it is a register (or says nothing)
        title = (s.title or "").strip().lower()
        return "image" if not title or any(w in text for w in RECORD_WORDS) or \
            "batismo" in title or "óbito" in title else "other"
    # The archive reference may be in the attach reason; the researcher's notes are left out
    # (they often discuss compilations or other documents). Compilation words veto only when
    # they name the source itself. Migrated "Legacy NFS" citations are user-supplied
    # references, mostly to compilations, so they never count as a cited document.
    full = f"{text} {s.reason}".lower()
    if any(w in full for w in RECORD_WORDS) and ARCHIVE_REF.search(full) and \
            not any(w in text for w in TREE_WORDS) and \
            not (s.title or "").lower().startswith("legacy nfs source"):
        # a document of the time, cited where it can be found: evidence, though not checked here
        return "cited-record"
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
    role: str = ""            # focus | parent | spouse | child | sibling | grandparent | spouse-parent
    loaded_sources: bool = False

    @property
    def url(self) -> str:
        return TREE_URL.format(self.id)

    def fact(self, *types: str) -> Fact | None:
        for t in types:
            for f in self.facts:
                if f.type == t and (f.date or f.place):
                    return f
        return None

    @property
    def birth(self) -> FuzzyDate | None:
        f = self.fact("Birth")
        if f and f.date:
            return f.date
        f = self.fact("Christening", "Baptism")
        if f and f.date:
            d = f.date
            return FuzzyDate(d.year, d.month, d.day, approx=True, qualifier="", text=f"bapt. {d}")
        return None

    @property
    def death(self) -> FuzzyDate | None:
        for t in DEATH_TYPES:          # a place-only Death must not hide a dated Burial
            f = self.fact(t)
            if f and f.date:
                return f.date
        return None

    @property
    def label(self) -> str:
        b = self.birth.year if self.birth else "?"
        d = self.death.year if self.death else ("Living" if self.living else "?")
        return f"{self.name} ({b}–{d}) [{self.id}]"

    @classmethod
    def from_gx(cls, data: dict, pid: str) -> Person:
        persons = data.get("persons", []) or []
        raw: dict = next((p for p in persons if p.get("id") == pid), persons[0] if persons else {})
        # A merged person is served under the surviving ID (FamilySearch redirects the old
        # one): use that ID, so the person matches the IDs used in relationships.
        pid = raw.get("id") or pid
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
    marriage: Fact | None = None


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
    merged: dict[str, str] = field(default_factory=dict)                 # old id -> surviving id

    def p(self, pid: str) -> Person:
        return self.people[pid]

    @property
    def spouses(self) -> list[str]:
        return [c.spouse_id for c in self.couples]

    @property
    def scored_ids(self) -> list[str]:
        return [self.focus.id] + self.parents + self.spouses + [c for c, _ in self.children]


# --- gathering ----------------------------------------------------------------------
class PersonNotFound(RuntimeError):
    pass


def parent_sets(data: dict | None) -> list[tuple[str, str, list[str]]]:
    """(relationship id, child, [parents]) for each child-and-parents relationship."""
    out = []
    for r in (data or {}).get("childAndParentsRelationships", []) or []:
        child = (r.get("child") or {}).get("resourceId", "")
        ps = [(r.get(k) or {}).get("resourceId", "") for k in ("parent1", "parent2")]
        out.append((r.get("id", "") or "", child, [x for x in ps if x]))
    return out


def _rels_parents(data: dict | None) -> list[tuple[str, list[str]]]:
    out = []
    for r in (data or {}).get("childAndParentsRelationships", []) or []:
        child = (r.get("child") or {}).get("resourceId", "")
        ps = [(r.get(k) or {}).get("resourceId", "") for k in ("parent1", "parent2")]
        out.append((child, [x for x in ps if x]))
    return out


def gather_family(client, pid: str, with_siblings: bool = True,
                  log: Callable[[str], None] = print) -> Family:
    merged: dict[str, str] = {}

    def canon(x: str) -> str:
        return merged.get(x, x)

    def canon_all(ids: list[str]) -> list[str]:
        return list(dict.fromkeys(canon(x) for x in ids if x))

    def load(pid_: str, role: str) -> Person | None:
        pid_ = canon(pid_)
        if pid_ in fam.people:
            return fam.people[pid_]
        data = client.person(pid_)
        if not data:
            fam.notes.append(f"Could not read person {pid_}")
            return None
        person = Person.from_gx(data, pid_)
        if person.id != pid_:
            merged[pid_] = person.id
            fam.notes.append(f"{pid_} was merged into {person.id}; the surviving person is used.")
            if person.id in fam.people:
                return fam.people[person.id]
        person.role = role
        fam.people[person.id] = person
        return person

    data = client.person(pid)
    if not data:
        raise PersonNotFound(f"Person {pid} not found or not accessible.")
    focus = Person.from_gx(data, pid)
    focus.role = "focus"
    fam = Family(focus=focus, people={focus.id: focus}, merged=merged)
    if focus.id != pid:
        merged[pid] = focus.id
        fam.notes.append(f"{pid} was merged into {focus.id}; the surviving person is audited.")
        log(f"{pid} was merged into {focus.id} on FamilySearch; auditing {focus.id}")
        pid = focus.id
    log(f"Focus: {focus.label}")

    def rels(data_: dict | None) -> list[tuple[str, list[str]]]:
        """Relationships with every loaded ID replaced by its surviving ID."""
        out = []
        for child, ps in _rels_parents(data_):
            for x in [child] + ps:
                resolve(x)
            out.append((canon(child), canon_all(ps)))
        return out

    def resolve(x: str) -> None:
        """Learn the surviving ID of an ID seen in a relationship (one cached read)."""
        if not x or x in fam.people or x in merged or x in checked:
            return
        checked.add(x)
        d = client.person(x)
        real = Person.from_gx(d, x).id if d else x
        if real != x:
            merged[x] = real
            fam.notes.append(f"{x} was merged into {real}; the surviving person is used.")

    checked: set[str] = set()

    def add_parents_of(child_id: str, role: str) -> list[str]:
        """Record (and load) the tree parents of child_id. Returns the parent ids."""
        sets = [ps for c, ps in rels(client.parents(child_id)) if c == child_id]
        found: list[str] = []
        for ps in sets:
            for x in ps:
                p = load(x, role)
                if p and p.id not in found:
                    found.append(p.id)
        if found:
            fam.parents_of[child_id] = sorted(set(fam.parents_of.get(child_id, []) + found))
        return found

    # parents (may be several parent sets)
    sets = [ps for c, ps in rels(client.parents(pid)) if c == pid]
    for ps in sets:
        for x in ps:
            p = load(x, "parent")
            if p and p.id not in fam.parents:
                fam.parents.append(p.id)
        fam.parents_of[pid] = sorted(set(fam.parents_of.get(pid, []) + canon_all(ps)))
    if len(sets) > 1:
        fam.notes.append("The focus person has more than one set of parents in the tree.")
    # grandparents: needed to judge the parents' own parent link and records
    for par in fam.parents:
        add_parents_of(par, "grandparent")

    # spouses + marriages
    sp = client.spouses(pid) or {}
    for r in sp.get("relationships", []) or []:
        if short_type(r.get("type", "")) != "Couple":
            continue
        a = canon((r.get("person1") or {}).get("resourceId", ""))
        b = canon((r.get("person2") or {}).get("resourceId", ""))
        other = b if a == pid else a
        p = load(other, "spouse") if other else None
        if not p or p.id == pid:
            continue
        other = p.id
        marriage = next((Fact.from_gx(f) for f in r.get("facts", []) or []
                         if short_type(f.get("type", "")) == "Marriage"), None)
        if any(c.spouse_id == other for c in fam.couples):
            continue
        fam.couples.append(Couple(other, marriage))
        add_parents_of(other, "spouse-parent")

    # children
    child_index: dict[str, int] = {}
    for child, ps in rels(client.children(pid)):
        p = load(child, "child") if child and child != pid else None
        if not p or p.id == pid:
            continue
        child, ps = p.id, canon_all(ps)
        if child in child_index:   # same child in several parent sets: merge, do not repeat
            i = child_index[child]
            fam.children[i] = (child, sorted(set(fam.children[i][1] + ps)))
        else:
            child_index[child] = len(fam.children)
            fam.children.append((child, ps))
        fam.parents_of[child] = sorted(set(fam.parents_of.get(child, []) + ps))

    # siblings: children of each parent
    if with_siblings and fam.parents:
        sib_index: dict[str, int] = {}
        for par in fam.parents:
            for child, ps in rels(client.children(par)):
                if not child or child == pid:
                    continue
                if child in sib_index:
                    i = sib_index[child]
                    fam.siblings[i] = (child, sorted(set(fam.siblings[i][1] + ps)))
                else:
                    p = load(child, "sibling")
                    if not p or p.id == pid:
                        continue
                    child, ps = p.id, canon_all(ps)
                    if child in sib_index:
                        i = sib_index[child]
                        fam.siblings[i] = (child, sorted(set(fam.siblings[i][1] + ps)))
                    else:
                        sib_index[child] = len(fam.siblings)
                        fam.siblings.append((child, ps))
                fam.parents_of[child] = sorted(set(fam.parents_of.get(child, []) + ps))
    # IDs seen before a merge was discovered: rewrite them to the surviving IDs
    if merged:
        fam.parents_of = {canon(k): canon_all(v) for k, v in fam.parents_of.items()}
        fam.children = [(canon(c), canon_all(ps)) for c, ps in fam.children]
        fam.siblings = [(canon(c), canon_all(ps)) for c, ps in fam.siblings]
    log(f"Loaded {len(fam.parents)} parents, {len(fam.couples)} spouses, "
        f"{len(fam.children)} children, {len(fam.siblings)} siblings")
    return fam


def load_sources(client, person: Person, read_personas: bool = True,
                 log: Callable[[str], None] = lambda _m: None) -> None:
    data = client.sources(person.id) or {}
    descs = {d.get("id"): d for d in data.get("sourceDescriptions", []) or []}
    refs: list[dict] = []
    for p in data.get("persons", []) or []:
        if p.get("id") == person.id or not refs:
            refs = p.get("sources", []) or refs
    if not refs:  # some responses only list descriptions
        refs = [{"descriptionId": k} for k in descs]
    n_rec = sum(1 for r in refs if "1:1:" in (descs.get(r.get("descriptionId") or (
        r.get("description", "") or "").lstrip("#"), {}).get("about", "") or ""))
    read = 0
    for ref in refs:
        did = ref.get("descriptionId") or (ref.get("description", "") or "").lstrip("#")
        d = descs.get(did, {})
        s = SourceRef(
            id=did,
            title=((d.get("titles") or [{}])[0].get("value", "")) or "",
            about=d.get("about", "") or "",
            citation=((d.get("citations") or [{}])[0].get("value", "")) or "",
            tags=[short_type(t.get("resource", "")) for t in ref.get("tags", []) or []],
            notes=" ".join(n.get("text", "") or "" for n in d.get("notes", []) or []),
            reason=((ref.get("attribution") or {}).get("changeMessage", "") or ""),
        )
        unread = False
        if read_personas and s.persona_ark:
            pdata = client.persona(s.persona_ark.split(":", 2)[-1])
            read += 1
            if n_rec >= 10 and read % 10 == 0:
                log(f"      read {read}/{n_rec} indexed records of {person.name}")
            if pdata:
                s.persona = Persona.from_gx(s.persona_ark, pdata)
            else:
                unread = True
        s.kind = classify_source(s)
        if unread and s.kind != "tree":
            # an indexed record we could not open (restricted, removed): still an attached
            # record, but nothing in it can be checked
            s.kind = "unread"
        person.sources.append(s)
    person.loaded_sources = True
