"""Consistency checks for a person and their direct relatives."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from . import names as nm
from .dates import FuzzyDate, bounds, span, years_between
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


def _soft(sev: str, *dates: Optional[FuzzyDate], margin: float = 0.0) -> str:
    """Downgrade an error to a warning when one of the dates is only approximate, unless
    the rule is broken by more than the approximation can explain: 10 years for an
    estimate, 1 year for a birth taken from a baptism ('bapt. 1651' is off by months).
    A mother 'at most 2 years old' stays an error even with an estimated birth."""
    if sev != "error":
        return sev
    loose = [d for d in dates if d is not None and not d.exact]
    if not loose:
        return sev
    slack = 1.0 if all((d.text or "").startswith("bapt.") for d in loose) else 10.0
    return sev if margin >= slack else "warning"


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

    # Every date rule uses span(): the smallest and largest possible gap given each date's
    # precision. A rule fires only if it is broken for ALL readings of the dates, so a
    # year-only "1692" never conflicts with "1 April 1692".
    def fmt(x: float) -> str:
        """An age or gap in years with its unit: '24 years', '1 year', '5 months'."""
        if abs(x) < 1:
            n = round(x * 12)
            return f"{n} month" if abs(n) == 1 else f"{n} months"
        n = round(x)
        return f"{n} year" if abs(n) == 1 else f"{n} years"

    # 1. individual lifespans
    for p in P.values():
        b, d = p.birth, p.death
        if b and d:
            lo, hi = span(b, d)
            if hi < 0:
                issues.append(Issue(_soft("error", b, d), "death-before-birth", p.id,
                                    f"Death ({d}) is before birth ({b}).", penalty=2))
            elif lo > 105:
                issues.append(Issue("warning", "very-old", p.id,
                                    f"Would have lived at least {lo:.0f} years ({b} – {d}).", penalty=1))
        bf, cf = p.fact("Birth"), p.fact("Christening", "Baptism")
        if bf and cf and bf.date and cf.date and span(bf.date, cf.date)[1] < 0:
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
        mother = par.gender.lower().startswith("f")
        father = par.gender.lower().startswith("m")
        if par.birth and cb:
            amin, amax = span(par.birth, cb)        # parent's age at the child's birth
            lo_err, lo_warn = (12, 14) if mother else (13, 16)
            hi_warn, hi_err = (48, 55) if mother else (70, 80)
            role = "mother" if mother else "father" if father else "parent"
            if amax < 0:
                issues.append(Issue(_soft("error", par.birth, cb, margin=-amax), "parent-younger-than-child",
                                    par_id, f"Born after their child {child.name} ({par.birth} vs {cb}).",
                                    child_id, penalty=2))
            elif amax < lo_err:
                issues.append(Issue(_soft("error", par.birth, cb, margin=lo_err - amax), "parent-too-young", par_id,
                                    f"Would be at most {fmt(amax)} old as {role} of {child.name} "
                                    f"({cb}).", child_id, penalty=2))
            elif amax < lo_warn:
                issues.append(Issue("warning", "parent-very-young", par_id,
                                    f"At most {fmt(amax)} old as {role} of {child.name}.", child_id, penalty=0.5))
            elif amin > hi_err:
                issues.append(Issue(_soft("error", par.birth, cb, margin=amin - hi_err), "parent-too-old", par_id,
                                    f"Would be at least {fmt(amin)} old as {role} of {child.name} "
                                    f"({cb}).", child_id, penalty=2))
            elif amin > hi_warn:
                issues.append(Issue("warning", "parent-old", par_id,
                                    f"At least {fmt(amin)} old as {role} of {child.name}.",
                                    child_id, penalty=0.5))
        pd = par.death
        if pd and cb:
            gmin, _ = span(pd, cb)
            limit = 0.0 if mother else 10 / 12
            if gmin > limit + 0.05:
                issues.append(Issue(_soft("error", pd, cb, margin=gmin - limit), "born-after-parent-death", child_id,
                                    f"Born at least {fmt(gmin)} after {par.name} died ({pd}).",
                                    par_id, penalty=2))

    # 3. marriages
    for c in fam.couples:
        m = c.marriage.date if c.marriage else None
        for who in (fam.focus.id, c.spouse_id):
            p = P.get(who)
            if not p or not m:
                continue
            if p.birth:
                _, amax = span(p.birth, m)
                if amax < 12:
                    issues.append(Issue(_soft("error", p.birth, m, margin=12 - amax), "married-too-young", who,
                                        f"Would be at most {fmt(amax)} old at marriage ({m}).", penalty=2))
                elif amax < 14:
                    issues.append(Issue("warning", "married-young", who,
                                        f"At most {fmt(amax)} old at marriage ({m}).", penalty=0.5))
            if p.death and span(p.death, m)[0] > 0.05:
                issues.append(Issue(_soft("error", p.death, m), "married-after-death", who,
                                    f"Marriage ({m}) after death ({p.death}).", penalty=2))
        sp = P.get(c.spouse_id)
        if sp and fam.focus.birth and sp.birth:
            lo, hi = span(fam.focus.birth, sp.birth)
            gap = min(abs(lo), abs(hi)) if lo * hi > 0 else 0
            if gap > 30:
                issues.append(Issue("info", "age-gap", c.spouse_id,
                                    f"Age gap with {fam.focus.name} is at least {gap:.0f} years.",
                                    fam.focus.id))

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
                same_given = nm.compare(a.name, b.name).level in ("exact", "variant")
                if a.birth and b.birth:
                    gap = abs(years_between(a.birth, b.birth))
                    if same_given and gap <= 2:
                        issues.append(Issue("warning", "possible-duplicate", a.id,
                                            f"{a.label} and {b.label} share a name and were born "
                                            f"{gap:.1f} years apart: possible duplicate.", b.id, penalty=1))
                    elif 2 / 365 < gap < 0.70 and a.birth.exact and b.birth.exact \
                            and a.birth.day and b.birth.day:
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


def _reviewed_in_notes(person: Person, s) -> bool:
    """True when the person's notes cite this source by its record or description ID."""
    text = getattr(person, "notes", "") or ""
    if not text:
        return False
    ids = [s.id] if s.id else []
    if s.persona_ark:
        ids.append(s.persona_ark.split(":")[-1])
    if s.image_ark:                       # notes usually cite the image they read
        ids.append(s.image_ark.split(":")[-1])
    return any(x and x in text for x in ids)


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
        n_issues = len(issues)
        try:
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
                sp_names = [n for x in spouse_ids if x in fam.people for n in fam.people[x].names]
                other = _other_couple(person, f"{s.title} {s.notes}", sp_names)
                if other:
                    issues.append(Issue("warning", "source-other-couple", person.id,
                                        f"Source '{s.title[:70]}' names '{other[0]}' with '{other[1]}', "
                                        "who is not their spouse in the tree: probably a namesake "
                                        "couple. Check it and detach if so.", penalty=1))
                # a researcher's own title ("Casamento civil de José Garcia Duarte e Thereza…",
                # "Óbito de Maria de Carvalho…") says what the document is and whom it names
                title = s.title or ""
                if any(nm.ocr_tokens_contain(n, title.split())[0] for n in person.names):
                    low = nm.strip_accents(title).lower()
                    for words, ev_type in ((("batismo", "baptism", "nascimento", "birth", "christening",
                                             "bautismo", "taufe", "doop"), "Birth"),
                                           (("casamento", "marriage", "matrimonio", "trouw", "heirat"), "Marriage"),
                                           (("obito", "death", "sepult", "burial", "falecimento",
                                             "defuncion", "overlijden"), "Death")):
                        if any(w in low for w in words):
                            ev.covers.add(ev_type)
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
                if not m.ok and _medieval(person):
                    # before ~1550 surnames were not fixed ("Alix de France" = "Alix Capet")
                    g = nm.compare_given(rec_name, person.name)
                    if g.ok:
                        m = nm.NameMatch(min(g.score, 0.7), "single", "given name only (medieval)")
                if m.ok:
                    m = nm.NameMatch(min(1.0, m.score + 0.05 * _context_hits(fam, person, pr, lid)),
                                     m.level, m.note)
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
            # Married women appear under their maiden name (and men sometimes under another
            # surname): accept a given-name match when that person's partner in the record is
            # this person's spouse in the tree.
            if (not best or not best.ok) and spouse_ids:
                tree_sp = _tree_names(fam, spouse_ids)
                for lid, rec_name in pr.names.items():
                    if not nm.compare_given(rec_name, person.name).ok:
                        continue
                    partners = [b2 if a2 == lid else a2 for a2, b2 in pr.couples if lid in (a2, b2)]
                    partners += [p2 for ps in pr.parents_of.values() if lid in ps for p2 in ps if p2 != lid]
                    if any(nm.best_match(pr.names.get(x, ""), tree_sp).ok for x in partners):
                        best, best_id = nm.NameMatch(0.8, "weak", "given name + spouse match"), lid
                        break
            # Namesake son: the main person has this person's name, but the record names this
            # person as the main person's parent and the tree has a child of that name (a son's
            # death naming "Domingos Rodrigues" as father). The person is the parent here.
            if best and best.ok and best_id == pr.principal_id and child_ids:
                for par_id in pr.parents_of.get(pr.principal_id, []):
                    pm = nm.best_match(pr.names.get(par_id, ""), person.names)
                    if not pm.ok:
                        pm = nm.compare_given(pr.names.get(par_id, ""), person.name)
                    kid = any(nm.best_match(pr.principal_name, fam.people[c].names).ok
                              for c in child_ids if c in fam.people)
                    if pm.ok and kid:
                        ev.notes.append(f"main person '{pr.principal_name}' is this person's namesake child")
                        best, best_id = pm, par_id
                        break
            # Namesake grandchild: a parent of the main person is one of this person's children
            # in the tree (Antonio dos Santos Quintano and his grandson Antonio, son of Joaquim).
            rec_b = next((f.date for f in pr.principal_facts if f.type in BIRTH_TYPES and f.date), None)
            own_birth = bool(rec_b and person.birth and abs(years_between(person.birth, rec_b)) <= 1)
            # (not when the entry's birth is the person's own: her father and her son can share
            # a name, as Gabriel de Souza Nogueira does for Maria Garcia de Souza, b. 1868)
            if best and best.ok and best_id == pr.principal_id and child_ids and not own_birth:
                rec_par = pr.parents_names(pr.principal_id)
                kids = [n for c in child_ids if c in fam.people for n in fam.people[c].names]
                if any(n.strip() and nm.best_match(n, kids).ok for n in rec_par):
                    ev.notes.append(f"main person '{pr.principal_name}' is this person's namesake grandchild")
                    best = nm.NameMatch(best.score, "mismatch", "namesake grandchild")
                    ev.match, ev.matched_name, ev.role = best, pr.principal_name, "grandparent"
                    evals.append(ev)
                    continue
            # Lifetime check. A record can only be about this person if its date fits their
            # life. A main person decades away is a namesake (a son named after his father, or
            # simply someone else with the same name); then the person may still be one of the
            # other people in the entry (the parent), otherwise the record is not about them.
            wrong_time = ""
            if best and best.ok and best_id == pr.principal_id:
                wrong_time = _outside_lifetime(person, pr, "principal")
                if wrong_time:
                    alt, alt_id = None, ""
                    for lid, rec_name in pr.names.items():
                        if lid == pr.principal_id or not rec_name.strip():
                            continue
                        if pr.genders.get(lid) and person.gender and \
                                pr.genders[lid][:1].lower() != person.gender[:1].lower():
                            continue
                        m = nm.best_match(rec_name, person.names)
                        if not m.ok:
                            g = nm.compare_given(rec_name, person.name)
                            m = g if g.ok else m
                        if m.ok and (alt is None or m.score > alt.score) and \
                                not _outside_lifetime(person, pr, pr.role_of(lid)):
                            alt, alt_id = m, lid
                    ev.notes.append(f"main person '{pr.principal_name}' is a namesake ({wrong_time})")
                    if alt is not None:
                        best, best_id, wrong_time = alt, alt_id, ""
            elif best and best.ok:
                wrong_time = _outside_lifetime(person, pr, pr.role_of(best_id))
            if wrong_time.startswith("the collection starts") and best_id and \
                    _context_hits(fam, person, pr, best_id) > 0:
                # undated entry, but it names this person's tree spouse/parents/children
                # (Ulrich von Wuerttenberg x Elisabeth von Bayern in 'Germany, Marriages,
                # 1558-1929'): the collection reaches back further than its title says
                wrong_time = ""
            if wrong_time and any(str(d.year) in (s.title or "") for d in (person.birth, person.death) if d):
                # the researcher's title carries the person's own year ("Óbito de Manoel Francisco,
                # 13 jun 1979"): the index date is a misreading, not another person
                ev.notes.append(f"index date disagrees with the source title ({wrong_time})")
                wrong_time = ""
            if wrong_time and best_id == pr.principal_id and rec_b:
                # the main person is this person's child of the same name, born that year; the
                # parents are indexed by surname only (Domingos Candido Carneiro, 1838, son of
                # 'Carneiro' and 'de Jesus'): the person is the parent here
                for c in child_ids:
                    kid = fam.people.get(c)
                    km = nm.best_match(pr.principal_name, kid.names) if kid else None
                    if kid and kid.birth and km.ok and (
                            km.level in ("exact", "variant") and abs(years_between(kid.birth, rec_b)) <= 2
                            or abs(years_between(kid.birth, rec_b)) <= 1):   # 'Francisco', 1819
                        ev.notes.append(f"main person '{pr.principal_name}' is this person's child")
                        ev.match, ev.matched_name, ev.role = nm.NameMatch(0.8, "weak", "parent of the main person"), "", "parent"
                        wrong_time = "child"
                        break
            if wrong_time and wrong_time != "child" and best_id and spouse_ids:
                # the main person's parents in the entry are this person and their tree
                # spouse: a namesake son's marriage ('José Garcia, son of José Garcia and Maria
                # das Neves', 1819, for José Garcia Duarte, d. 1802, husband of Maria das Neves)
                tree_sp = _tree_names(fam, spouse_ids)
                rec_par = pr.parents_of.get(best_id, [])
                me = [x for x in rec_par if nm.best_match(pr.names.get(x, ""), person.names).ok]
                sp = [x for x in rec_par if x not in me and
                      nm.best_match(pr.names.get(x, ""), tree_sp).ok]
                if me and sp:
                    ev.notes.append(f"'{pr.names.get(best_id, '')}' in the entry is this person's "
                                    "namesake child")
                    ev.match = nm.NameMatch(0.9, "variant", "parent, with their spouse")
                    ev.matched_name, ev.role = pr.names.get(me[0], ""), "parent"
                    wrong_time = "child"
            if wrong_time == "child":
                evals.append(ev)
                continue
            if wrong_time:
                ev.match = nm.NameMatch(best.score, "mismatch", "name fits, dates do not")
                ev.matched_name, ev.role = pr.names.get(best_id, ""), "?"
                issues.append(Issue("error", "source-wrong-time", person.id,
                                    f"Attached record '{pr.principal_name or s.title[:50]}' "
                                    f"({ev.event or 'record'}) does not fit this person's lifetime: "
                                    f"{wrong_time}. It is about someone else with the same name; "
                                    "detach it (or move it to the right person).", penalty=2))
                evals.append(ev)
                continue
            ev.match, ev.matched_name = best, pr.names.get(best_id, "")
            ev.role = pr.role_of(best_id) if best and best.ok else "?"
            if not best or not best.ok:
                if any(nm.ocr_tokens_contain(n, (s.title or "").split())[0] for n in person.names):
                    # the index is garbled ("Regina"), but the researcher who attached it read the
                    # entry and titled it with this person's name: trust the title, flag lightly
                    ev.role = "-"
                    ev.notes.append("index garbled; the source title names this person")
                    issues.append(Issue("info", "index-garbled-titled", person.id,
                                        f"Index of '{s.title[:70]}' does not show this person's name, but "
                                        "the source title does: the index is probably garbled."))
                    evals.append(ev)
                    continue
                issues.append(_not_named_issue(fam, person, pr, ev))
                ev.notes.append("name not found in record")
                evals.append(ev)
                continue
            new_words = nm.new_words(ev.matched_name, person.names)
            if best.level in ("variant", "weak") and ev.matched_name not in person.names and new_words \
                    and nm.is_complete_name(ev.matched_name):
                issues.append(Issue("info", "name-variant", person.id,
                                    f"Record writes the name as '{ev.matched_name}' (adds "
                                    f"{', '.join(new_words)}). Consider adding it as an alternate name "
                                    "if correct."))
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
                        lo, hi = span(tf.date, f.date)       # record minus tree, at their precision
                        tol = 1.5 if (f.type in BIRTH_TYPES and tf.type != f.type) else 0.0
                        if f.type == "Birth" and not f.date.month and ev.event in DEATH_TYPES + ("Marriage",):
                            tol = 2.0     # birth year worked out from an age at death or marriage
                        if tf.date.qualifier in ("before", "after"):
                            # "after 1743" vs a record of 1786: compatible on paper, but a gap of
                            # decades usually means a namesake (a son) or a record attached by mistake
                            t_lo, t_hi = bounds(tf.date)
                            r_lo, r_hi = bounds(f.date)
                            gap = r_lo - t_lo if tf.date.qualifier == "after" else t_hi - r_hi
                            if gap > 30:
                                issues.append(Issue("warning", "date-far-from-bound", person.id,
                                                    f"{f.type} in record is {f.date}, {gap:.0f} years past "
                                                    f"the tree's '{tf.date}'. Check that the record is not "
                                                    "about a namesake (e.g. a son).", penalty=1))
                                ev.notes.append(f"date far from tree {f.type}")
                        elif (lo > tol or hi < -tol) and str(tf.date.year) in (s.title or ""):
                            ev.notes.append(f"index date {f.date} disagrees with the source title")
                        elif lo > tol or hi < -tol:
                            issues.append(Issue("warning", "date-conflict", person.id,
                                                f"{f.type} in record is {f.date} but tree has "
                                                f"{tf.type} {tf.date}.", penalty=1))
                            ev.notes.append(f"date conflict {f.type}")
                # parents in record vs tree
                rec_par = pr.parents_names(pr.principal_id)
                complete = [n for n in rec_par if nm.is_complete_name(n)]
                if rec_par:
                    tp = _tree_names(fam, tree_parents)
                    hits = [n for n in rec_par if n.strip() and tp and nm.best_match(n, tp).ok]
                    if hits:
                        ev.names_parents = True
                    elif tp and not complete:
                        ev.notes.append("parents only partly indexed: "
                                        + ", ".join(n.strip() or "(blank)" for n in rec_par))
                    elif tp:
                        partial = len(complete) < len(rec_par)
                        rec_par = complete
                        issues.append(Issue("warning" if partial else "error", "parents-conflict", person.id,
                                            f"Record names parent{'s' if len(rec_par) > 1 else ''} "
                                            f"{', '.join(rec_par)}, which do"
                                            f"{'' if len(rec_par) > 1 else 'es'} not match the tree parents "
                                            f"({', '.join(fam.people[x].name for x in tree_parents if x in fam.people)})"
                                            + (" (the other parent is not fully indexed)." if partial else "."),
                                            penalty=1 if partial else 2))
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
                if not ev.supports_child and nm.has_given_name(child_name):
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
        finally:
            if _reviewed_in_notes(person, s):
                # a researcher already read this record and wrote it up in a note on
                # the person (index with swapped parents, misread names): report, do not
                # count it against them
                for k in range(n_issues, len(issues)):
                    i = issues[k]
                    issues[k] = Issue("info", "reviewed-in-note", i.person_id,
                                      i.message + " (A note on this person discusses this record.)")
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


_NAME = r"[A-ZÀ-Ý][a-zà-ÿ]+(?:\s+(?:d[aeo]s?\s+)?[A-ZÀ-Ý][a-zà-ÿ]+)*"
_COUPLE = re.compile(rf"({_NAME})\s+e\s+(?:de\s+)?(?:sua\s+(?:mulher|molher|esposa)\s+)?({_NAME})")


_FEMALE_NOT_A = {"ines", "ignes", "ignez", "inez", "beatriz", "brites", "isabel", "izabel", "ysabel",
                 "elisabeth", "guiomar", "leonor", "raquel", "ester", "lourdes", "carmen",
                 "mercedes", "dolores", "pilar", "consuelo", "luz", "flor", "ruth", "abigail"}
_MALE_A = {"garcia", "luca", "jona", "nicola", "andrea", "bonaventura"}


def _given_sex(name: str) -> str:
    """'F' or 'M' from the first given name (Iberian usage), '' when unsure."""
    import unicodedata
    w = (name or "").split()
    if not w:
        return ""
    g = unicodedata.normalize("NFD", w[0]).encode("ascii", "ignore").decode().lower().strip(".")
    if g in _FEMALE_NOT_A:
        return "F"
    if g in _MALE_A:
        return "M"
    if g.endswith("a"):
        return "F"
    if len(g) > 2:
        return "M"
    return ""


def _other_couple(person: Person, text: str, spouse_names: list[str]) -> tuple[str, str] | None:
    """('Domingos Francisco', 'Maria Ferreira') when a researcher's title or note on the
    person's source pairs them with someone who is not their tree spouse: Itaipu baptisms
    'neto de Domingos Francisco e Maria Ferreira' attached to a Domingos Francisco whose
    wife was Maria Antônia. Needs a spouse in the tree and two-word names on both sides."""
    if not spouse_names or not text:
        return None
    my_sex = (person.gender or "")[:1].upper()
    for m in _COUPLE.finditer(text):
        a, b = m.group(1), m.group(2)
        for me, other in ((a, b), (b, a)):
            if len(me.split()) < 2 or len(other.split()) < 2:
                continue
            if my_sex in ("M", "F") and _given_sex(other) == my_sex:
                continue    # 'Salvador Pires e Manoel Pires': father and son, not a couple
            if nm.best_match(me, person.names).level in ("exact", "variant") and \
                    not nm.best_match(other, spouse_names).ok:
                # the other must not be the person themselves or a parent/child pair
                if nm.best_match(other, person.names).ok:
                    continue
                return me, other
    return None


_EVENT_KINDS = (BIRTH_TYPES, DEATH_TYPES, ("Marriage",))


def _same_day_relative(fam: Family, person: Person, pr) -> str:
    """'the death of Luzia Correia de Souza (3 Apr 1736)' when the record's main event falls on
    the very day of the same kind of event of a tree relative (or of the person): a burial
    indexed 'Luisa, wife of José de Alves' on the day the wife Luzia died, husband Joam de
    Almeida. Only full dates count; a bare year matches too many people."""
    rel_ids = [person.id] + _tree_relatives(fam, person.id)
    for f in pr.principal_facts:
        d = f.date
        if not (d and d.day and d.month and not d.approx and not d.qualifier):
            continue
        kind = next((k for k in _EVENT_KINDS if f.type in k), None)
        if not kind:
            continue
        for rid in rel_ids:
            for tf in fam.people[rid].facts:
                td = tf.date
                if tf.type in kind and td and (td.year, td.month, td.day) == (d.year, d.month, d.day):
                    return f"the {tf.type.lower()} of {fam.people[rid].name} ({d})"
    return ""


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
    same_day = _same_day_relative(fam, person, pr)
    if same_day:
        return Issue("warning", "source-name-not-indexed", person.id,
                     f"Attached record {what} has the same full date as {same_day} in the tree: "
                     "it is most likely their entry with the names misread in the index. Check "
                     "the image.", penalty=0.5)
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
    # parents and godparents indexed by surname only ("Ribeiro do Valles", "Sasa"): the
    # person may well be one of them, so it cannot be judged
    surname_only = any(not nm.has_given_name(v) or len(nm.parse(v).tokens) == 1 and
                       nm.parse(v).tokens[0] not in nm.COMMON_GIVEN
                       for k, v in pr.names.items() if k != pr.principal_id and v.strip())
    if blank_any or surname_only or not nm.has_given_name(pr.principal_name):
        return Issue("warning", "source-index-incomplete", person.id,
                     f"Attached record {what} cannot be checked: the index has blank or partial "
                     "names. Read the image to confirm it is about this person.", penalty=0.5)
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
    missing = []
    for label, types in (("Birth", BIRTH_TYPES), ("Death", DEATH_TYPES)):
        f = person.fact(*types)
        if f and label not in covered:
            missing.append(f"{label.lower()} ({f.date_text or f.place})")
    if missing:   # one line per person, not one per fact
        issues.append(Issue("warning", "facts-unsourced", person.id,
                            f"No source documents the {' or the '.join(missing)}.",
                            penalty=0.5 * len(missing)))
    return issues


def _context_hits(fam: Family, person: Person, pr, lid: str) -> int:
    """How many of this record person's relatives match the tree person's relatives.
    Breaks ties between two people of the same name in one entry (a mother and the
    niece named after her, both 'Floriana Candida de Jesus', in her son's marriage)."""
    P = fam.people
    tree_par = [n for x in fam.parents_of.get(person.id, []) if x in P for n in P[x].names]
    tree_kids = [n for c, ps in fam.children + fam.siblings if person.id in ps and c in P for n in P[c].names]
    if person.id in fam.parents:
        tree_kids += fam.focus.names
    sp_ids = fam.spouses if person.id == fam.focus.id else ([fam.focus.id] if person.id in fam.spouses else [])
    tree_sp = [n for x in sp_ids if x in P for n in P[x].names]
    hits = 0
    for par in pr.parents_of.get(lid, []):
        if tree_par and nm.best_match(pr.names.get(par, ""), tree_par).ok:
            hits += 1
    for child, pars in pr.parents_of.items():
        if lid in pars and tree_kids and nm.best_match(pr.names.get(child, ""), tree_kids).ok:
            hits += 1
    for a2, b2 in pr.couples:
        if lid in (a2, b2) and tree_sp:
            other = b2 if a2 == lid else a2
            if nm.best_match(pr.names.get(other, ""), tree_sp).ok:
                hits += 1
    return hits


MEDIEVAL_YEAR = 1550


def _medieval(person: Person) -> bool:
    d = person.birth or person.death
    return bool(d and d.year < MEDIEVAL_YEAR)


_RANGE = re.compile(r"\b(1[0-9]{3}|20[0-9]{2})\s*[-–]\s*(1[0-9]{3}|20[0-9]{2})\b")


def _fits_life(person: Person, facts) -> bool:
    b, d = person.birth, person.death
    lo = (b.year - 1) if b else (d.year - 110 if d else None)
    hi = (d.year + 1) if d else (b.year + 110 if b else None)
    return lo is not None and all(lo <= f.date.year <= hi for f in facts)


def _outside_lifetime(person: Person, pr, role: str) -> str:
    """Why the record cannot be about this person in this role, or '' if it can."""
    b, d = person.birth, person.death
    facts = [f for f in pr.principal_facts if f.date]
    m = _RANGE.search(pr.collection or "")
    if m:   # "Registro Civil, 1925-2023" cannot hold an event of 1721: a misread year
        first, last = int(m.group(1)), int(m.group(2))
        kept = [f for f in facts if first - 5 <= f.date.year <= last + 5]
        if facts and not kept and _fits_life(person, facts):
            # every date predates the collection yet fits this life: a compiled index that
            # reaches back (Wikipedia 'Prominent Persons, 1500-2022': Philip V, d. 1322)
            return ""
        facts = kept
    years = [f.date.year for f in facts]
    if years and max(years) - min(years) > 110:
        return ""        # the index contradicts itself (birth 1720, marriage 1918): no verdict
    births = [f.date for f in facts if f.type in BIRTH_TYPES]
    if len(births) >= 2 and abs(years_between(births[0], births[-1])) > 2:
        return ""        # christening 1800, birth 1830 in one entry (really 1839): misread years
    ev = next((f for f in facts if f.type in BIRTH_TYPES + DEATH_TYPES + ("Marriage",)), None) \
        or (facts[0] if facts else None)
    if ev is None:
        # undated entry: use the collection's years ("..., 1500-2022") as a last resort
        m = _RANGE.search(pr.collection or "")
        if m and (d or b):
            first = int(m.group(1))
            last_alive = d.year if d else b.year + 100
            if first > last_alive + 150:
                return f"the collection starts in {first}, {first - last_alive} years after their lifetime"
        return ""
    when = ev.date
    if role == "principal":
        if ev.type in BIRTH_TYPES and b:
            lo, hi = span(b, when)
            if lo > 15 or hi < -15:
                return f"{ev.type} {when} vs birth {b}"
        elif ev.type in DEATH_TYPES:
            if d:
                lo, hi = span(d, when)
                if (lo > 15 or hi < -15) and d.qualifier not in ("before", "after"):
                    return f"{ev.type} {when} vs death {d}"
            if b:
                lo, hi = span(b, when)
                if hi < 0 or lo > 110:
                    return f"{ev.type} {when} vs birth {b}"
        elif ev.type == "Marriage" and b:
            lo, hi = span(b, when)
            if hi < 10 or lo > 90:
                return f"marriage {when} vs birth {b}"
        return ""
    # other roles (parent, spouse, grandparent...): judge the entry by its own event, not by
    # the main person's birth year that civil indexes add to marriage and death entries
    own = [f for f in facts if f.type in ("Christening", "Baptism", "Marriage") + DEATH_TYPES]
    if pr.event_type in BIRTH_TYPES and not own:
        own = [f for f in facts if f.type in BIRTH_TYPES]
    if not own:
        return ""
    ev = own[0]
    when = ev.date
    if role == "parent" and ev.type in BIRTH_TYPES and b:
        lo, hi = span(b, when)
        if -1.5 <= lo and hi <= 1.5 and not nm.has_given_name(pr.principal_name):
            return ""    # their own baptism, the main person left unnamed in the index
        if hi < 10:
            return f"{ev.type} {when}, before they were 10 (born {b})"
    if role == "grandparent" and ev.type in BIRTH_TYPES and b:
        # a grandchild born 100+ years after the grandparent: a namesake (Spanish 'Barbara
        # Garcia', grandmother in 1761-1783, for a Barbara Garcia of Faial born 1650)
        lo, _ = span(b, when)
        if lo > 100:
            return f"{ev.type} of a grandchild {when}, {lo:.0f} years after their birth ({b})"
    if role == "spouse" and ev.type == "Marriage" and b:
        _, hi = span(b, when)
        if hi < 10:
            return f"marriage {when}, before they were 10 (born {b})"
    if d and d.qualifier != "after":
        lo, _ = span(d, when)
        limit = 2 if (role == "parent" and ev.type in BIRTH_TYPES) else \
            0.1 if (role == "spouse" and ev.type == "Marriage") else \
            55 if (role == "grandparent" and ev.type in BIRTH_TYPES) else 90
        if lo > limit:
            return f"{ev.type} {when}, {lo:.0f} years after their death ({d})"
    return ""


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
