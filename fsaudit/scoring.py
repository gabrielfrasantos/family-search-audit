"""0–10 robustness score per person: Document (0–4) + Consistency (0–4) + Parent link (0–2).

  Document     4 = two or more primary records, at least one with the person as main person
               3 = two or more primary records in other roles (parent, spouse…), or one as
                   main person plus another source
               2 = one primary record
               1 = only derived sources (trees, compilations, citations without record)
               0 = no sources
               Primary records are indexed archive entries about the person, archive images
               attached to them, indexed records that could not be opened (restricted), and
               archive documents cited by their exact place (volume and folio), including
               those attached to a relative that name this person.
               Several sources pointing at the same indexed entry count once.
  Consistency  starts at 4; each KIND of problem costs its penalty once (ten records hit by
               the same index quirk are one problem, not ten). Consistency is only worth as
               much as the evidence behind it: with Document 1 it counts half, with
               Document 0 a quarter (no contradictions in an undocumented person proves little).
  Parent link  2   = primary records name every tree parent
               1.5 = they name some of the tree parents (e.g. only the mother)
               1   = parents in the tree without a record naming them (0.5 when the person has
                     no primary record either)
               0   = no parents in the tree
               A parent counts as named when one of the person's own primary records names
               them, or when that parent has a primary record documenting this child.
               A record read here can name a parent; so can a cited archive document whose
               title, citation or attach reason lists the person as a child and gives the
               parent's full name (trusted, not read). An unreadable indexed record never does.
  Ceiling      Document 0–1 cannot be above Hypothesis (4.9); Document 2 cannot be Proven (8.9).

The score is a pure function of its inputs: the same evaluations and issues give the same
score whatever their order. Totals are rounded half-up to one decimal.
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from .checks import Issue, SourceEval
from .model import Family, Person

LABELS = [(9, "Proven"), (7, "Probable (strong)"), (5, "Probable"), (3, "Hypothesis"), (0, "Weak")]

# Strength of one parent–child link for the line confidence (see tree_report).
LINK_NAMED = 0.95          # a primary record names this parent
LINK_DOCUMENTED = 0.6      # not named, but the child has primary records
LINK_UNDOCUMENTED = 0.3    # nothing but trees and compilations


def round1(x: float) -> float:
    """Round half-up to one decimal, without binary floating-point surprises (4.85 -> 4.9)."""
    return math.floor(x * 10 + 0.5 + 1e-9) / 10


def label_for(total: float) -> str:
    for lim, lab in LABELS:
        if total >= lim:
            return lab
    return "Weak"


@dataclass
class PersonScore:
    person_id: str
    document: float
    consistency: float
    link: float
    reasons: list[str] = field(default_factory=list)
    parents: list[str] = field(default_factory=list)            # tree parents
    parents_named: list[str] = field(default_factory=list)      # of those, named by a record

    @property
    def ceiling(self) -> float:
        return 4.9 if self.document <= 1 else 8.9 if self.document <= 2 else 10.0

    @property
    def total(self) -> float:
        return round1(min(self.document + self.consistency + self.link, self.ceiling))

    @property
    def label(self) -> str:
        return label_for(self.total)

    def parent_link_strength(self, parent_id: str) -> float:
        """How strongly the evidence ties this person to one tree parent (0.3–0.95)."""
        if parent_id in self.parents_named:
            return LINK_NAMED
        return LINK_DOCUMENTED if self.document >= 2 else LINK_UNDOCUMENTED


def _document(evals: list[SourceEval]) -> tuple[float, str]:
    about = [e for e in evals if e.is_about_person and e.is_primary]
    principal = [e for e in about if e.role == "principal"]
    unverified = [e for e in evals if e.source.kind in ("image", "unread", "cited-record")]
    derived = [e for e in evals if e.source.kind in ("tree", "other", "record-citation")]
    # One entry counts once: an indexed record and the image of its page attached as a second
    # source are the same evidence. Two entries on one page (two baptisms) stay two.
    keys = {e.source.persona_ark or e.source.id for e in about}
    pages = {e.source.image_ark for e in about if e.source.image_ark}
    for e in unverified:
        if e in about:
            continue
        img = e.source.image_ark
        if img and img in pages:
            continue
        keys.add(e.source.persona_ark or img or e.source.id)
        if img:
            pages.add(img)
    n = len(keys)
    cited = len({e.source.id for e in evals if e.source.kind == "cited-record" and e not in about})
    if cited:
        s, why = _document_tier(n, principal, derived)
        return s, f"{why} (incl. {cited} cited archive document{'s' if cited > 1 else ''}, not read)"
    return _document_tier(n, principal, derived)


def _document_tier(n: int, principal: list, derived: list) -> tuple[float, str]:
    if n >= 2 and principal:
        return 4.0, f"{n} primary records, {len(principal)} as main person"
    if n >= 2:
        return 3.0, f"{n} primary records, none as main person"
    if principal and derived:
        return 3.0, "1 primary record as main person + other sources"
    if n == 1:
        return 2.0, "1 primary record" + ("" if principal else " (not as main person)")
    if derived:
        return 1.0, "only derived sources (trees, citations, notes)"
    return 0.0, "no sources"


def score_person(fam: Family, person: Person, evals: list[SourceEval],
                 issues: Iterable[Issue],
                 child_link_docs: Mapping[str, set[str]] | set[str]) -> PersonScore:
    doc, why = _document(evals)
    reasons = [why]

    by_code: dict[str, float] = {}
    for i in issues:
        if i.person_id == person.id and i.penalty > 0:
            by_code[i.code] = max(by_code.get(i.code, 0.0), i.penalty)
    cons = 4.0 - min(sum(by_code.values()), 4.0)
    weight = 1.0 if doc >= 2 else 0.5 if doc == 1 else 0.25
    if weight < 1:
        reasons.append("consistency counted at " + ("half" if weight == 0.5 else "a quarter")
                       + " (little evidence to check against)")
    cons = round(cons * weight, 2)

    parents = [p for p in dict.fromkeys(fam.parents_of.get(person.id, []))]
    named: set[str] = set()
    for e in evals:
        if e.is_primary and (e.is_about_person or e.source.kind == "cited-record"):
            named |= e.parents_named
    if isinstance(child_link_docs, Mapping):
        named |= child_link_docs.get(person.id, set())
    elif person.id in child_link_docs:          # older callers: a set of documented children
        named |= set(parents)
    named &= set(parents)

    if not parents:
        link = 0.0
        reasons.append("no parents in tree")
    elif named == set(parents):
        link = 2.0
        reasons.append("a record names the parents" if len(parents) > 1 else "a record names the parent")
    elif named:
        link = 1.5
        missing = [fam.people[p].name if p in fam.people else p for p in parents if p not in named]
        reasons.append(f"a record names only some parents (not {', '.join(missing)})")
    else:
        link = 1.0 if doc >= 2 else 0.5
        reasons.append("parents linked without a record naming them")
    return PersonScore(person.id, doc, cons, link, reasons, parents,
                       [p for p in parents if p in named])


def family_score(fam: Family, scores: dict[str, PersonScore]) -> float:
    """Weighted mean: focus 3, parents and spouses 2, children 1."""
    tot = w = 0.0
    for pid, sc in scores.items():
        role = fam.people[pid].role
        weight = 3 if role == "focus" else 2 if role in ("parent", "spouse") else 1
        tot += weight * sc.total
        w += weight
    return round1(tot / w) if w else 0.0
