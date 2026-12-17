"""Machine-readable export of an audit, for a family-history site (genealogy-site-engine).

One JSON object, keyed by FamilySearch person ID, with each person's score, what it is made
of, the problems found and the research leads. The site matches it against its own people by
ID and shows the score and leads next to each person.

    {"version": 1, "tool": "fsaudit 0.3.0", "created": "2026-12-17T14:02:11", "mode": "tree",
     "root": "DEMO-001",
     "people": {"DEMO-001": {"score": 7.5, "label": "Probable (strong)", "document": 3.0,
                             "consistency": 3.5, "link": 1.0, "line": 0.57, "generation": 1,
                             "parentsNamed": ["XXXX-002"], "partial": false,
                             "problems": [{"severity": "error", "code": "…", "message": "…"}],
                             "leads": [{"title": "…", "why": "…", "priority": 1, "url": "…"}]}}}

`line` (tree runs only) is the line confidence from the root person up to this ancestor.
`partial` is true for relatives scored inside someone else's family audit: they did not get
every check (their own relatives were not loaded), so their score is a first look.
The file holds real names inside messages and leads: keep it out of git (it is meant for the
site's private storage, not for the repository).
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from . import __version__

VERSION = 1
MAX_LEADS = 5
SHOWN = ("error", "warning")


def _problems(issues: list[dict[str, Any]], pid: str) -> list[dict[str, str]]:
    seen: set[tuple[str, str]] = set()
    out = []
    for i in issues:
        if i["person_id"] != pid or i["severity"] not in SHOWN:
            continue
        key = (i["code"], i["message"])
        if key in seen:
            continue
        seen.add(key)
        out.append({"severity": i["severity"], "code": i["code"], "message": i["message"]})
    out.sort(key=lambda x: (SHOWN.index(x["severity"]), x["code"]))
    return out


def _leads(leads: list[dict[str, Any]], pid: str | None = None) -> list[dict[str, Any]]:
    mine = [l for l in leads if pid is None or l.get("person_id", pid) == pid]
    mine.sort(key=lambda l: l["priority"])
    out = []
    for l in mine[:MAX_LEADS]:
        links = l.get("links") or []
        out.append({"title": l["title"], "why": l["why"], "priority": l["priority"],
                    "url": links[0][1] if links else ""})
    return out


def _entry(score: dict[str, Any], *, partial: bool, problems: list, leads: list,
           generation: int | None = None, line: float | None = None) -> dict[str, Any]:
    e: dict[str, Any] = {
        "score": score["total"], "label": score["label"], "document": score["document"],
        "consistency": score["consistency"], "link": score["link"],
        "parentsNamed": sorted(score.get("parents_named") or []),
        "partial": partial, "problems": problems, "leads": leads,
    }
    if generation is not None:
        e["generation"] = generation
    if line is not None:
        e["line"] = round(line, 3)
    return e


def _header(mode: str, root: str) -> dict[str, Any]:
    return {"version": VERSION, "tool": f"fsaudit {__version__}",
            "created": datetime.now().isoformat(timespec="seconds"), "mode": mode, "root": root}


def from_result(res) -> dict[str, Any]:
    """Export of a single family audit: the focus in full, relatives marked partial."""
    fam = res.family
    issues = [{"severity": i.severity, "code": i.code, "person_id": i.person_id, "message": i.message}
              for i in res.issues]
    leads = [{"person_id": l.person_id, "title": l.title, "why": l.why, "priority": l.priority,
              "links": l.links} for l in res.leads]
    people = {}
    for pid, sc in res.scores.items():
        d = {"total": sc.total, "label": sc.label, "document": sc.document,
             "consistency": sc.consistency, "link": sc.link, "parents_named": sc.parents_named}
        people[pid] = _entry(d, partial=pid != fam.focus.id, problems=_problems(issues, pid),
                             leads=_leads(leads, pid))
    return {**_header("family", fam.focus.id), "people": dict(sorted(people.items()))}


def from_tree(tr) -> dict[str, Any]:
    """Export of a tree run: every audited ancestor, with line confidence."""
    from .tree_report import compute_chains
    best, _ = compute_chains(tr)
    gen = {a.id: a.generation for a in tr.ancestors}
    people = {}
    for pid, s in tr.summaries.items():
        if not s.get("score"):
            continue
        people[pid] = _entry(s["score"], partial=False, problems=_problems(s.get("issues", []), pid),
                             leads=_leads(s.get("leads", [])), generation=gen.get(pid),
                             line=best.get(pid))
    return {**_header("tree", tr.start_id), "people": dict(sorted(people.items()))}


def write(data: dict[str, Any], path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(p)
    return p
