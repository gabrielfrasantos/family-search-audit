"""0–10 robustness score per person: Document (0–4) + Consistency (0–4) + Parent link (0–2).

Same method used in the manual reviews:
  Document     4 = two independent primary records about the person (at least one as main person)
               3 = one primary record as main person + another source
               2 = one primary record only (any role)
               1 = only derived sources (trees, compilations, citations without record)
               0 = no sources
  Consistency  starts at 4; each issue carries a penalty (date conflicts, impossible ages,
               records that belong to someone else, unsourced key facts...). Minimum 0.
  Parent link  2 = a record names the tree parents; 1 = parents in the tree, link not
               documented; 0 = no parents in the tree.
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
    def total(self) -> float:
        return round(self.document + self.consistency + self.link, 1)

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
    if len(distinct) >= 2 and principal:
        doc = 4.0
        reasons.append(f"{len(distinct)} primary records, {len(principal)} as main person")
    elif principal and (len(distinct) + len(derived)) >= 2:
        doc = 3.0
        reasons.append("1 primary record as main person + other sources")
    elif distinct:
        doc = 2.0
        reasons.append("1 primary record" + (" (not as main person)" if not principal else ""))
    elif derived:
        doc = 1.0
        reasons.append("only derived sources (trees, citations, notes)")
    else:
        doc = 0.0
        reasons.append("no sources")

    pen = sum(i.penalty for i in issues if i.person_id == person.id)
    cons = max(0.0, 4.0 - min(pen, 4.0))

    parents = fam.parents_of.get(person.id, [])
    if not parents:
        link = 0.0
        reasons.append("no parents in tree")
    elif any(e.names_parents for e in evals) or person.id in child_link_docs:
        link = 2.0
        reasons.append("a record names the parents")
    else:
        link = 1.0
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
