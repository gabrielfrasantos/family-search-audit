"""Research leads: what is missing and ready-made searches (with name variants)."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from urllib.parse import urlencode

from . import names as nm
from .checks import SourceEval
from .model import ARK_URL, Family, Person

SEARCH = "https://www.familysearch.org/search/record/results?"
FULLTEXT = "https://www.familysearch.org/search/full-text/results?"


@dataclass
class Lead:
    person_id: str
    priority: int            # 1 = do first
    title: str
    why: str
    links: list[tuple[str, str]] = field(default_factory=list)   # (label, url)


def _place_root(place: str) -> str:
    """'Santana do Garambéu, Tiradentes, Minas Gerais, Brasil' -> 'Tiradentes, Minas Gerais, Brasil'."""
    parts = [p.strip() for p in (place or "").split(",") if p.strip()]
    return ", ".join(parts[-3:]) if len(parts) > 3 else ", ".join(parts)


def _search_links(person: Person, kind: str, year: int | None, place: str,
                  father: str = "", mother: str = "", spouse: str = "") -> list[tuple[str, str]]:
    links = []
    variants = nm.search_variants(person.name, limit=4)
    for v in variants:
        toks = v.split()
        q = {"q.givenName": toks[0], "q.surname": " ".join(toks[1:]) if len(toks) > 1 else ""}
        if year:
            key = {"birth": "birthLikeDate", "death": "deathLikeDate", "marriage": "marriageLikeDate"}[kind]
            q[f"q.{key}.from"], q[f"q.{key}.to"] = str(year - 3), str(year + 3)
        if place:
            key = {"birth": "birthLikePlace", "death": "deathLikePlace", "marriage": "marriageLikePlace"}[kind]
            q[f"q.{key}"] = _place_root(place)
        if father:
            q["q.fatherGivenName"] = father.split()[0]
        if mother:
            q["q.motherGivenName"] = mother.split()[0]
        if spouse:
            q["q.spouseGivenName"] = spouse.split()[0]
        q = {k: v for k, v in q.items() if v}
        links.append((f"Records: {v}", SEARCH + urlencode(q)))
    ft = f'"{person.name}"'
    if father:
        ft += f' "{nm.search_variants(father, 1)[0] if nm.search_variants(father, 1) else father}"'
    elif spouse:
        ft += f' "{spouse.split()[0]}"'
    links.append(("Full-text (handwritten books)", FULLTEXT + urlencode({"q.text": ft})))
    short = nm.search_variants(person.name, limit=2)
    if len(short) > 1:
        links.append((f"Full-text: {short[1]}", FULLTEXT + urlencode({"q.text": f'"{short[1]}"'})))
    return links


def build_leads(fam: Family, evals: dict[str, list[SourceEval]], hints: dict[str, list[tuple[str, str]]],
                parents_named: Mapping[str, Iterable[str]]) -> list[Lead]:
    """parents_named: person -> tree parents a record names (PersonScore.parents_named), so a
    lead asks to prove exactly the parents the score counts as unproven."""
    leads: list[Lead] = []
    P = fam.people
    for pid in fam.scored_ids:
        p = P[pid]
        if p.living:
            continue
        ev = evals.get(pid, [])
        covered = set()
        for e in ev:
            if e.is_about_person or e.role == "-":
                covered |= e.covers
        parents = [P[x] for x in fam.parents_of.get(pid, []) if x in P]
        father = next((x.name for x in parents if x.gender.lower().startswith("m")), "")
        mother = next((x.name for x in parents if x.gender.lower().startswith("f")), "")
        b = p.fact("Birth", "Christening", "Baptism")
        year = b.date.year if b and b.date else None
        place = b.place if b else ""
        named = set(parents_named.get(pid, ()))
        unproven = [x for x in parents if x.id not in named]
        documented_link = not unproven
        links = _search_links(p, "birth", year, place, father, mother)
        if "Birth" not in covered and parents and not documented_link:
            leads.append(Lead(pid, 1, f"Find the baptism/birth record of {p.name} (would also prove the parents)",
                              f"No record documents the birth, and the tree "
                              f"{'parent' if len(unproven) == 1 else 'parents'} "
                              f"({', '.join(x.name for x in unproven)}) {'is' if len(unproven) == 1 else 'are'} "
                              "not named in any attached "
                              "record. A baptism names the parents (in Portugal the grandparents too); "
                              "the marriage record or a parent's inventory are alternatives.", links))
        elif "Birth" not in covered:
            leads.append(Lead(pid, 1 if pid == fam.focus.id or p.role == "parent" else 2,
                              f"Find the baptism/birth record of {p.name}",
                              "No attached record documents the birth. A baptism usually names "
                              "the parents (and in Portugal the grandparents too).", links))
        elif parents and not documented_link:
            what = "parents" if len(unproven) == len(parents) else (
                "father" if unproven[0].gender.lower().startswith("m") else
                "mother" if unproven[0].gender.lower().startswith("f") else "other parent")
            leads.append(Lead(pid, 1, f"Prove the {what} of {p.name}",
                              f"{', '.join(x.name for x in unproven)} "
                              f"{'is' if len(unproven) == 1 else 'are'} in the tree but not "
                              "named in any attached record. Look for the marriage (names both sets "
                              "of parents) or a parent's inventory.", links))
        if not parents:
            leads.append(Lead(pid, 2, f"Identify the parents of {p.name}",
                              "No parents in the tree. Marriage and baptism records are the usual "
                              "way back; check the baptisms of all children too (godparents are "
                              "often relatives).", _search_links(p, "birth", year, place)))
        # one marriage lead per couple, each with its own spouse and marriage fact
        if pid == fam.focus.id:
            couples = [(c.spouse_id, c.marriage) for c in fam.couples] or [("", None)]
        elif pid in fam.spouses:
            couples = [(fam.focus.id, c.marriage) for c in fam.couples if c.spouse_id == pid]
        else:
            couples = []
        if couples and "Marriage" not in covered:
            for sp, mf in couples:
                spouse_name = P[sp].name if sp in P else ""
                leads.append(Lead(pid, 2, f"Find the marriage record of {p.name}"
                                  + (f" and {spouse_name}" if spouse_name else ""),
                                  "Marriage entries name the couple's parents and where each came "
                                  "from: often the key to the next generation.",
                                  _search_links(p, "marriage", mf.date.year if mf and mf.date else None,
                                                mf.place if mf else "", spouse=spouse_name)))
        d = p.fact("Death", "Burial")
        if not d and "Death" not in covered and (not year or year < 1930):
            leads.append(Lead(pid, 3, f"Find the death/burial of {p.name}",
                              "No death recorded. Death entries give age, spouse, sometimes "
                              "parents; an inventory may follow.", _search_links(p, "death", None, place)))
        elif d and "Death" not in covered:
            leads.append(Lead(pid, 3, f"Document the death of {p.name}",
                              f"Death ({d.date_text}) has no source.",
                              _search_links(p, "death", d.date.year if d.date else None, d.place)))
        for e in ev:
            if e.source.kind == "image" or (e.source.persona and e.match and e.match.level == "single"):
                described = any(nm.ocr_tokens_contain(n, (e.source.title or "").split())[0] for n in p.names)
                if e.source.image_ark and not described:   # a title naming the person = already read
                    leads.append(Lead(pid, 3, f"Read the image of '{e.source.title[:60]}'",
                                      "Only indexed with a single name or not indexed: read the "
                                      "entry for parents, godparents and origin.",
                                      [("Open image", ARK_URL.format(e.source.image_ark))]))
        for title, url in hints.get(pid, [])[:5]:
            leads.append(Lead(pid, 2, f"Review FamilySearch record hint: {title}",
                              "Suggested by FamilySearch; verify before attaching.", [("Open", url)]))
    leads.sort(key=lambda l: (l.priority, P[l.person_id].role != "focus"))
    return leads


def parse_hints(data: dict | None) -> list[tuple[str, str]]:
    out = []
    for e in (data or {}).get("entries", []) or []:
        title = e.get("title") or ""
        url = ""
        for p in ((e.get("content") or {}).get("gedcomx") or {}).get("persons", []) or []:
            for ident in (p.get("identifiers") or {}).values():
                for u in ident:
                    if "ark:" in u:
                        url = u
                        break
        url = url or (e.get("id", "") if "ark:" in e.get("id", "") else "")
        out.append((title or url, url or e.get("id", "")))
    return out
