"""Consistency checks for a person and their direct relatives."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from . import names as nm
from .dates import FuzzyDate, years_between
from .model import BIRTH_TYPES, DEATH_TYPES, Family, Fact, Person, SourceRef

SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}


@dataclass
class Issue:
    severity: str          # error | warning | info
    code: str
    person_id: str
    message: str
    related_id: str = ""
    penalty: float = 0.0   # consistency points this costs the person (0..4 scale)

    @property
    def sort_key(self):
        return (SEVERITY_ORDER.get(self.severity, 9), self.person_id, self.code)


@dataclass
class SourceEval:
    source: SourceRef
    role: str = ""                 # principal | parent | spouse | parent-of-spouse | other | -
    match: Optional[nm.NameMatch] = None
    matched_name: str = ""
    event: str = ""
    names_parents: bool = False    # record names this person's tree parents
    supports_child: str = ""       # tree child id whose parentage this record documents
    supports_spouse: bool = False
    covers: set = field(default_factory=set)   # 'Birth', 'Death', 'Marriage'
    notes: list[str] = field(default_factory=list)

    @property
    def is_primary(self) -> bool:
        return self.source.kind in ("record", "image")

    @property
    def is_about_person(self) -> bool:
        return self.match is not None and self.match.ok


def _soft(sev: str, *dates: Optional[FuzzyDate]) -> str:
    """Downgrade an error to a warning when one of the dates is only approximate."""
    if sev == "error" and any(d is not None and not d.exact for d in dates):
        return "warning"
    return sev


def _age(birth: Optional[FuzzyDate], at: Optional[FuzzyDate]) -> Optional[float]:
    if not birth or not at:
        return None
    if birth.qualifier in ("before", "after") or at.qualifier in ("before", "after"):
        return None
    return years_between(birth, at)


# ---------------------------------------------------------------- date / family rules
def check_family(fam: Family) -> list[Issue]:
    issues: list[Issue] = []
    P = fam.people

    # 1. individual lifespans
    for p in P.values():
        b, d = p.birth, p.death
        if b and d and b.qualifier != "before" and d.qualifier != "after":
            span = years_between(b, d)
            if span < -0.1:
                issues.append(Issue(_soft("error", b, d), "death-before-birth", p.id,
                                    f"Death ({d}) is before birth ({b}).", penalty=2))
            elif span > 105:
                issues.append(Issue("warning", "very-old", p.id,
                                    f"Would have lived {span:.0f} years ({b} – {d}).", penalty=1))
        bf, cf = p.fact("Birth"), p.fact("Christening", "Baptism")
        if bf and cf and bf.date and cf.date and years_between(bf.date, cf.date) < -0.05:
            issues.append(Issue(_soft("error", bf.date, cf.date), "baptism-before-birth", p.id,
                                f"Baptism ({cf.date}) is before birth ({bf.date}).", penalty=1))

    # 2. parent ages and posthumous births (every parent-child pair in scope)
    pairs = set()
    upward = [(x, fam.parents_of.get(x, [])) for x in [fam.focus.id] + fam.parents + fam.spouses]
    for child, ps in fam.children + fam.siblings + upward:
        for par in ps:
            if par in P and child in P:
                pairs.add((par, child))
    for par_id, child_id in sorted(pairs):
        par, child = P[par_id], P[child_id]
        cb = child.birth
        age = _age(par.birth, cb)
        mother = par.gender.lower().startswith("f")
        father = par.gender.lower().startswith("m")
        if age is not None:
            lo_err, lo_warn = (12, 14) if mother else (13, 16)
            hi_warn, hi_err = (48, 55) if mother else (70, 80)
            role = "mother" if mother else "father" if father else "parent"
            if age < 0:
                issues.append(Issue(_soft("error", par.birth, cb), "parent-younger-than-child",
                                    par_id, f"Born after their child {child.name} ({par.birth} vs {cb}).",
                                    child_id, penalty=2))
            elif age < lo_err:
                issues.append(Issue(_soft("error", par.birth, cb), "parent-too-young", par_id,
                                    f"Would be {age:.0f} years old as {role} of {child.name} "
                                    f"({cb}).", child_id, penalty=2))
            elif age < lo_warn:
                issues.append(Issue("warning", "parent-very-young", par_id,
                                    f"Only {age:.0f} as {role} of {child.name}.", child_id, penalty=0.5))
            elif age > hi_err:
                issues.append(Issue(_soft("error", par.birth, cb), "parent-too-old", par_id,
                                    f"Would be {age:.0f} years old as {role} of {child.name} "
                                    f"({cb}).", child_id, penalty=2))
            elif age > hi_warn:
                issues.append(Issue("warning", "parent-old", par_id,
                                    f"{age:.0f} years old as {role} of {child.name}.", child_id, penalty=0.5))
        pd = par.death
        if pd and cb and pd.qualifier != "after" and cb.qualifier != "before":
            gap = years_between(pd, cb)
            limit = 0.0 if mother else 10 / 12
            if gap > limit + 0.05:
                sev = _soft("error", pd, cb)
                issues.append(Issue(sev, "born-after-parent-death", child_id,
                                    f"Born {gap:.1f} years after {par.name} died ({pd}).",
                                    par_id, penalty=2))

    # 3. marriages
    for c in fam.couples:
        m = c.marriage.date if c.marriage else None
        for who in (fam.focus.id, c.spouse_id):
            p = P.get(who)
            if not p or not m:
                continue
            age = _age(p.birth, m)
            if age is not None and age < 12:
                issues.append(Issue(_soft("error", p.birth, m), "married-too-young", who,
                                    f"Would be {age:.0f} at marriage ({m}).", penalty=2))
            elif age is not None and age < 14:
                issues.append(Issue("warning", "married-young", who,
                                    f"Only {age:.0f} at marriage ({m}).", penalty=0.5))
            if p.death and p.death.qualifier != "after" and m.qualifier != "before" and \
                    years_between(p.death, m) > 0.05:
                issues.append(Issue(_soft("error", p.death, m), "married-after-death", who,
                                    f"Marriage ({m}) after death ({p.death}).", penalty=2))
        sp = P.get(c.spouse_id)
        if sp and fam.focus.birth and sp.birth:
            gap = abs(years_between(fam.focus.birth, sp.birth))
            if gap > 30:
                issues.append(Issue("info", "age-gap", c.spouse_id,
                                    f"Age gap with {fam.focus.name} is {gap:.0f} years.", fam.focus.id))

    # 4. suspicious relationships
    fp = set(fam.parents_of.get(fam.focus.id, []))
    for c in fam.couples:
        sp_par = set(fam.parents_of.get(c.spouse_id, []))
        shared = fp & sp_par
        if shared:
            names = ", ".join(P[x].name for x in shared if x in P) or ", ".join(shared)
            issues.append(Issue("error", "spouses-are-siblings", fam.focus.id,
                                f"Married to {P[c.spouse_id].name}, who shares parent(s) "
                                f"{names}. Likely a wrong link or a merge error.",
                                c.spouse_id, penalty=2))
        if c.spouse_id in fp:
            issues.append(Issue("error", "spouse-is-parent", fam.focus.id,
                                f"{P[c.spouse_id].name} is both spouse and parent.", c.spouse_id, penalty=2))
        if c.spouse_id in [x for x, _ in fam.children]:
            issues.append(Issue("error", "spouse-is-child", fam.focus.id,
                                f"{P[c.spouse_id].name} is both spouse and child.", c.spouse_id, penalty=2))
        # spouse is also a sibling via any link
        if c.spouse_id in [x for x, _ in fam.siblings] and not shared:
            issues.append(Issue("error", "spouse-is-sibling", fam.focus.id,
                                f"{P[c.spouse_id].name} is listed as both spouse and sibling.",
                                c.spouse_id, penalty=2))
        # spouse same name as a parent of the focus with same dates -> possible merge
    for par in fam.parents:
        if par in [x for x, _ in fam.children]:
            issues.append(Issue("error", "parent-is-child", fam.focus.id,
                                f"{P[par].name} is both parent and child.", par, penalty=2))

    # 5. sibling groups (children of the focus, and the focus' siblings)
    for group_name, group in (("children", [x for x, _ in fam.children]),
                              ("siblings", [fam.focus.id] + [x for x, _ in fam.siblings])):
        ppl = [P[x] for x in group if x in P]
        for i, a in enumerate(ppl):
            for b in ppl[i + 1:]:
                same_given = nm.compare_given(a.name, b.name).ok and \
                    nm.parse(a.name).given == nm.parse(b.name).given
                if a.birth and b.birth:
                    gap = abs(years_between(a.birth, b.birth))
                    if same_given and gap <= 2:
                        issues.append(Issue("warning", "possible-duplicate", a.id,
                                            f"{a.label} and {b.label} share a name and were born "
                                            f"{gap:.1f} years apart: possible duplicate.", b.id, penalty=1))
                    elif 2 / 365 < gap < 0.70 and a.birth.exact and b.birth.exact:
                        issues.append(Issue("warning", "births-too-close", a.id,
                                            f"Born only {gap * 12:.0f} months from sibling {b.name}.",
                                            b.id, penalty=0.5))
                elif same_given and a.name == b.name:
                    issues.append(Issue("info", "same-name-siblings", a.id,
                                        f"Two {group_name} named '{a.name}' without dates to tell "
                                        "them apart (may be a duplicate, or a child named after a "
                                        "sibling who died).", b.id))
    return issues


# ---------------------------------------------------------------- documentation rules
def _tree_names(fam: Family, ids: list[str]) -> list[str]:
    out = []
    for i in ids:
        if i in fam.people:
            out.extend(fam.people[i].names)
    return out


def evaluate_sources(fam: Family, person: Person) -> tuple[list[SourceEval], list[Issue]]:
    evals: list[SourceEval] = []
    issues: list[Issue] = []
    tree_parents = fam.parents_of.get(person.id, [])
    spouse_ids = fam.spouses if person.id == fam.focus.id else (
        [fam.focus.id] if person.id in fam.spouses else [])
    child_ids = [c for c, ps in fam.children if person.id in ps] if person.id in (
        [fam.focus.id] + fam.spouses) else []
    if person.id in fam.parents:   # parents: their children are focus + siblings
        child_ids = [fam.focus.id] + [s for s, ps in fam.siblings if person.id in ps]

    for s in person.sources:
        ev = SourceEval(source=s)
        for t in s.tags:
            if t in BIRTH_TYPES:
                ev.covers.add("Birth")
            elif t in DEATH_TYPES:
                ev.covers.add("Death")
            elif t in ("Marriage", "Couple"):
                ev.covers.add("Marriage")
        pr = s.persona
        if pr is None:
            ev.role = "-"
            evals.append(ev)
            continue
        ev.event = pr.event_type
        # find who in the record is this person
        best, best_id = None, ""
        for lid, rec_name in pr.names.items():
            if lid == pr.principal_id and ev.event in BIRTH_TYPES:
                m = nm.compare_given(rec_name, person.name)
                full = nm.best_match(rec_name, person.names)
                if full.score > m.score:
                    m = full
            else:
                m = nm.best_match(rec_name, person.names)
            if best is None or m.score > best.score:
                best, best_id = m, lid
        # A son named after his father (or a daughter after her mother) matches the parent's
        # full name better than the principal's given name. If the principal also matches and
        # the record's date fits the person's own birth, the record is about the person.
        if best_id != pr.principal_id and pr.principal_id in pr.names and person.birth:
            pm = nm.best_match(pr.names[pr.principal_id], person.names)
            if not pm.ok and ev.event in BIRTH_TYPES:
                pm = nm.compare_given(pr.names[pr.principal_id], person.name)
            rec_birth = next((f.date for f in pr.principal_facts
                              if f.type in BIRTH_TYPES and f.date), None)
            if pm.ok and rec_birth and abs(years_between(person.birth, rec_birth)) <= 3:
                best, best_id = pm, pr.principal_id
        ev.match, ev.matched_name = best, pr.names.get(best_id, "")
        ev.role = pr.role_of(best_id) if best and best.ok else "?"
        if not best or not best.ok:
            issues.append(_not_named_issue(fam, person, pr, ev))
            ev.notes.append("name not found in record")
            evals.append(ev)
            continue
        same_tokens = sorted(nm.parse(ev.matched_name).tokens) in [sorted(nm.parse(n).tokens) for n in person.names]
        if best.level in ("variant", "weak") and ev.matched_name not in person.names and not same_tokens:
            issues.append(Issue("info", "name-variant", person.id,
                                f"Record writes the name as '{ev.matched_name}'. Consider adding it "
                                "as an alternate name if correct."))
        if ev.role == "principal":
            if ev.event in BIRTH_TYPES:
                ev.covers.add("Birth")
            elif ev.event in DEATH_TYPES:
                ev.covers.add("Death")
            elif ev.event == "Marriage":
                ev.covers.add("Marriage")
            # dates: record vs tree
            for f in pr.principal_facts:
                if f.type not in BIRTH_TYPES + DEATH_TYPES + ("Marriage",):
                    continue   # residence, occupation... legitimately differ between records
                tf = _tree_fact_for(person, f)
                if tf and tf.date and f.date:
                    diff = abs(years_between(tf.date, f.date))
                    tol = 1.5 if (f.type in BIRTH_TYPES and tf.type != f.type) else 0.6
                    if not (tf.date.exact and f.date.exact):
                        tol += 2
                    if diff > tol:
                        issues.append(Issue("warning", "date-conflict", person.id,
                                            f"{f.type} in record is {f.date} but tree has "
                                            f"{tf.type} {tf.date}.", penalty=1))
                        ev.notes.append(f"date conflict {f.type}")
            # parents in record vs tree
            rec_par = pr.parents_names(pr.principal_id)
            if rec_par:
                tp = _tree_names(fam, tree_parents)
                hits = [n for n in rec_par if tp and nm.best_match(n, tp).ok]
                if hits:
                    ev.names_parents = True
                elif tp:
                    issues.append(Issue("error", "parents-conflict", person.id,
                                        f"Record names parents {', '.join(rec_par)}, which do not "
                                        f"match the tree parents ({', '.join(fam.people[x].name for x in tree_parents if x in fam.people)}).",
                                        penalty=2))
                    ev.notes.append("parents differ from tree")
            rec_sp = pr.spouse_names(pr.principal_id)
            if rec_sp and spouse_ids:
                if any(nm.best_match(n, _tree_names(fam, spouse_ids)).ok for n in rec_sp):
                    ev.supports_spouse = True
        elif ev.role == "parent":
            # record of a child: does the tree have that child?
            child_name = pr.principal_name
            for cid in child_ids:
                c = fam.people.get(cid)
                if c and (nm.compare_given(child_name, c.name).ok or nm.best_match(child_name, c.names).ok):
                    ev.supports_child = cid
                    break
            if not ev.supports_child:
                issues.append(Issue("info", "child-not-in-tree", person.id,
                                    f"Record shows a child '{child_name}' ({ev.event} "
                                    f"{_first_date(pr)}) who is not linked in the tree.",))
            other_parents = [n for n in pr.parents_names(pr.principal_id) if n != ev.matched_name]
            if other_parents and spouse_ids:
                if any(nm.best_match(n, _tree_names(fam, spouse_ids)).ok for n in other_parents):
                    ev.supports_spouse = True
        elif ev.role in ("grandparent", "parent-of-spouse"):
            # The record names this person's child (the parent of the baptized child, or
            # the groom/bride): it documents that child's parentage, like a baptism does.
            for kid_lid in pr.children_of(best_id):
                kid_name = pr.names.get(kid_lid, "")
                cid = next((c for c in child_ids if c in fam.people
                            and nm.best_match(kid_name, fam.people[c].names).ok), "")
                if cid:
                    ev.supports_child = cid      # shown as "documents child … ✓" in the report
                    break
        elif ev.role == "spouse":
            ev.supports_spouse = True
            if ev.event == "Marriage":
                ev.covers.add("Marriage")
            rec_par = pr.parents_names(best_id)
            tp = _tree_names(fam, tree_parents)
            if rec_par and tp and any(nm.best_match(n, tp).ok for n in rec_par):
                ev.names_parents = True
        evals.append(ev)
    return evals, issues


GODPARENT_WORDS = ("padrinho", "madrinha", "padrinhos", "afilhad", "godparent", "godmother",
                   "godfather", "testemunha", "witness", "sponsor", "peet", "getuige")


def _tree_relatives(fam: Family, pid: str) -> list[str]:
    """Tree parents, children and spouses of pid (as far as this family group knows them)."""
    out = list(fam.parents_of.get(pid, []))
    out += [c for c, ps in fam.parents_of.items() if pid in ps]
    if pid == fam.focus.id:
        out += fam.spouses
    elif pid in fam.spouses:
        out.append(fam.focus.id)
    return [x for x in dict.fromkeys(out) if x in fam.people and x != pid]


def _not_named_issue(fam: Family, person: Person, pr, ev: SourceEval) -> Issue:
    """The person's name was not found in an attached record. If the record does name their
    tree relatives, it is most likely about them and the index misread or left out their
    name: a warning to check the image, not a record of someone else."""
    what = f"'{pr.principal_name or ev.source.title[:60] or pr.ark}' ({ev.event or 'record'})"
    note = f"{ev.source.title} {ev.source.citation}".lower()
    if any(w in note for w in GODPARENT_WORDS):
        return Issue("info", "source-as-godparent", person.id,
                     f"Attached record {what} is noted as a godparent/witness entry. Indexes "
                     "usually leave godparents and witnesses out, so their name cannot be "
                     "checked automatically: read the image.")
    kin = []
    for rid in _tree_relatives(fam, person.id):
        for lid, rec_name in pr.names.items():
            if rec_name and nm.best_match(rec_name, fam.people[rid].names).level in ("exact", "variant"):
                kin.append((lid, fam.people[rid].name))
                break
    if kin:
        kin_ids = {lid for lid, _ in kin}
        linked = set()
        for child, ps in pr.parents_of.items():
            if kin_ids & set(ps) or child in kin_ids:
                linked |= set(ps) | {child}
        for a, b in pr.couples:
            if a in kin_ids or b in kin_ids:
                linked |= {a, b}
        linked -= kin_ids
        blank = [x for x in linked if not pr.names.get(x, "").strip()]
        named = [x for x in linked if pr.names.get(x, "").strip()]
        if blank:
            hint = "the entry that should be them has no name in the index"
        elif named:
            cand = max(named, key=lambda x: nm.best_match(pr.names[x], person.names).score)
            hint = f"they are probably the person indexed as '{pr.names[cand]}'"
        else:
            hint = "they may be in the entry without being indexed"
        return Issue("warning", "source-name-not-indexed", person.id,
                     f"Attached record {what} does not give this person's name, but it names "
                     f"their relative(s) {', '.join(n for _, n in kin)}: {hint}. Check the "
                     "image; the index may be wrong.", penalty=0.5)
    blank_any = any(not v.strip() for v in pr.names.values())
    return Issue("error", "source-other-person", person.id,
                 f"Attached record {what} does not mention this person by any known name, nor "
                 "any of their parents, spouses or children: may belong to someone else."
                 + (" (One person in the record has no name in the index.)" if blank_any else ""),
                 penalty=2)


def cross_person_checks(fam: Family, evals: dict[str, list[SourceEval]]) -> list[Issue]:
    issues = []
    principal_by_ark: dict[str, list[str]] = {}
    for pid, lst in evals.items():
        for ev in lst:
            if ev.role == "principal" and ev.source.persona_ark:
                principal_by_ark.setdefault(ev.source.persona_ark, []).append(pid)
    for ark, pids in principal_by_ark.items():
        if len(set(pids)) > 1:
            names = ", ".join(fam.people[p].name for p in pids)
            issues.append(Issue("error", "same-record-several-people", pids[0],
                                f"Record {ark} is attached as the main person to several "
                                f"relatives ({names}). It can only be about one of them.",
                                pids[1], penalty=2))
    return issues


def missing_fact_sources(person: Person, evals: list[SourceEval]) -> list[Issue]:
    covered = set()
    for ev in evals:
        if ev.is_about_person or ev.role == "-":
            covered |= ev.covers
    issues = []
    if not person.sources:
        issues.append(Issue("warning", "no-sources", person.id, "No sources attached.", penalty=1))
        return issues
    pen = 0.0
    for label, types in (("Birth", BIRTH_TYPES), ("Death", DEATH_TYPES)):
        f = person.fact(*types)
        if f and label not in covered and pen < 1:
            pen += 0.5
            issues.append(Issue("warning", f"{label.lower()}-unsourced", person.id,
                                f"{label} ({f.date_text or f.place}) has no source that documents it.",
                                penalty=0.5))
    return issues


def _tree_fact_for(person: Person, rec_fact: Fact) -> Optional[Fact]:
    if rec_fact.type in BIRTH_TYPES:
        return person.fact(rec_fact.type) or person.fact(*BIRTH_TYPES)
    if rec_fact.type in DEATH_TYPES:
        return person.fact(rec_fact.type) or person.fact(*DEATH_TYPES)
    return person.fact(rec_fact.type)


def _first_date(pr) -> str:
    for f in pr.principal_facts:
        if f.date:
            return str(f.date)
    return ""
