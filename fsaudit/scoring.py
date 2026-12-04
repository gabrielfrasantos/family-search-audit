"""0–10 robustness score per person: Document (0–4) + Consistency (0–4) + Parent link (0–2).

Same method used in the manual reviews:
  Document     4 = two or more primary records, at least one with the person as main person
               3 = two or more primary records in other roles (parent, spouse…), or one as
                   main person plus another source
               2 = one primary record
               1 = only derived sources (trees, compilations, citations without record)
               0 = no sources
  Consistency  starts at 4; each KIND of problem costs its penalty once (ten records hit by
               the same index quirk are one problem, not ten). Consistency is only worth as
               much as the evidence behind it: with Document 1 it counts half, with
               Document 0 a quarter (no contradictions in an undocumented person proves little).
  Parent link  2 = a record names the tree parents; 1 = parents in the tree without proof
               (0.5 when the person has no primary record either); 0 = no parents in the tree.
  Ceiling      Document 0–1 cannot be above Hypothesis (4.9); Document 2 cannot be Proven (8.9).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .checks import Issue, SourceEval
from .model import Family, Person

LABELS = [(9, "Proven"), (7, "Probable (strong)"), (5, "Probable"), (3, "Hypothesis"), (0, "Weak")]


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

    @property
    def ceiling(self) -> float:
        return 4.9 if self.document <= 1 else 8.9 if self.document <= 2 else 10.0

    @property
    def total(self) -> float:
        return round(min(self.document + self.consistency + self.link, self.ceiling), 1)

    @property
    def label(self) -> str:
        return label_for(self.total)


def score_person(fam: Family, person: Person, evals: list[SourceEval],
                 issues: list[Issue], child_link_docs: set[str]) -> PersonScore:
    about = [e for e in evals if e.is_about_person and e.is_primary]
    principal = [e for e in about if e.role == "principal"]
    image_only = [e for e in evals if e.source.kind == "image"]
    derived = [e for e in evals if e.source.kind in ("tree", "other", "record-citation")]
    reasons = []
    distinct = {e.source.persona_ark or e.source.id for e in about} | {e.source.id for e in image_only}
    n = len(distinct)
    if n >= 2 and principal:
        doc = 4.0
        reasons.append(f"{n} primary records, {len(principal)} as main person")
    elif n >= 2:
        doc = 3.0
        reasons.append(f"{n} primary records, none as main person")
    elif principal and derived:
        doc = 3.0
        reasons.append("1 primary record as main person + other sources")
    elif n == 1:
        doc = 2.0
        reasons.append("1 primary record" + (" (not as main person)" if not principal else ""))
    elif derived:
        doc = 1.0
        reasons.append("only derived sources (trees, citations, notes)")
    else:
        doc = 0.0
        reasons.append("no sources")

    by_code: dict[str, float] = {}
    for i in issues:
        if i.person_id == person.id and i.penalty:
            by_code[i.code] = max(by_code.get(i.code, 0.0), i.penalty)
    cons = max(0.0, 4.0 - min(sum(by_code.values()), 4.0))
    weight = 1.0 if doc >= 2 else 0.5 if doc == 1 else 0.25
    if weight < 1:
        reasons.append("consistency counted at " + ("half" if weight == 0.5 else "a quarter")
                       + " (little evidence to check against)")
    cons = round(cons * weight, 2)

    parents = fam.parents_of.get(person.id, [])
    if not parents:
        link = 0.0
        reasons.append("no parents in tree")
    elif any(e.names_parents for e in evals) or person.id in child_link_docs:
        link = 2.0
        reasons.append("a record names the parents")
    else:
        link = 1.0 if doc >= 2 else 0.5
        reasons.append("parents linked without a record naming them")
    return PersonScore(person.id, doc, cons, link, reasons)


def family_score(fam: Family, scores: dict[str, PersonScore]) -> float:
    """Weighted mean: focus 3, parents and spouses 2, children 1."""
    tot = w = 0.0
    for pid, sc in scores.items():
        role = fam.people[pid].role
        weight = 3 if role == "focus" else 2 if role in ("parent", "spouse") else 1
        tot += weight * sc.total
        w += weight
    return round(tot / w, 1) if w else 0.0
