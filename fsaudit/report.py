"""Readable HTML report (plus a Markdown copy for GitHub/notes)."""
from __future__ import annotations

from html import escape
from pathlib import Path

from .audit import AuditResult
from .model import ARK_URL

ROLE_ORDER = {"focus": 0, "parent": 1, "spouse": 2, "child": 3, "sibling": 4}
ROLE_LABEL = {"focus": "Focus person", "parent": "Parent", "spouse": "Spouse", "child": "Child",
              "sibling": "Sibling", "grandparent": "Grandparent", "spouse-parent": "Spouse's parent"}
SEV_LABEL = {"error": "Problem", "warning": "Check", "info": "Note"}
KIND_LABEL = {"record": "Indexed record", "image": "Image (not indexed)", "tree": "Tree / compilation",
              "record-citation": "Citation without record",
              "cited-record": "Archive document (cited, not read)", "unread": "Indexed record (not readable)",
              "other": "Other"}

CSS = """
:root{--ink:#1f2328;--muted:#656d76;--line:#d8dee4;--bg:#f6f8fa;--ok:#1a7f37;--warn:#9a6700;
--bad:#cf222e;--info:#0969da;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
body{margin:0;color:var(--ink);background:#fff;line-height:1.5}
main{max-width:1000px;margin:0 auto;padding:32px 24px 64px}
h1{font-size:26px;margin:0 0 4px}h2{font-size:20px;margin:40px 0 12px;padding-bottom:6px;
border-bottom:1px solid var(--line)}h3{font-size:16px;margin:0}
.muted{color:var(--muted);font-size:14px}a{color:var(--info)}
.kpis{display:flex;gap:12px;flex-wrap:wrap;margin:20px 0}
.kpi{border:1px solid var(--line);border-radius:10px;padding:12px 16px;min-width:140px}
.kpi b{display:block;font-size:24px}.kpi span{font-size:13px;color:var(--muted)}
table{border-collapse:collapse;width:100%;font-size:14px}
th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{background:var(--bg);font-weight:600}
.badge{display:inline-block;border-radius:999px;padding:1px 9px;font-size:12px;font-weight:600;
white-space:nowrap}
.s9{background:#dafbe1;color:var(--ok)}.s7{background:#e6f4ea;color:var(--ok)}
.s5{background:#fff8c5;color:var(--warn)}.s3{background:#ffebe9;color:var(--bad)}
.s0{background:#ffebe9;color:var(--bad)}
.error{color:var(--bad)}.warning{color:var(--warn)}.info{color:var(--info)}
.card{border:1px solid var(--line);border-radius:10px;padding:16px 18px;margin:14px 0}
.card header{display:flex;justify-content:space-between;gap:12px;align-items:baseline;flex-wrap:wrap}
ul{margin:6px 0 0 0;padding-left:20px}li{margin:3px 0}
.issue{padding:6px 0;border-bottom:1px dashed var(--line)}.issue:last-child{border:0}
.lead{border-left:3px solid var(--info);padding:6px 12px;margin:10px 0;background:var(--bg)}
.lead .links a{margin-right:12px;font-size:13px}
.ocr{font-size:13px;background:var(--bg);padding:8px 10px;border-radius:6px;margin-top:6px}
.ocrbad{border-left:3px solid var(--bad)}
small{color:var(--muted)}
@media print{a{color:inherit}.card{break-inside:avoid}}
"""


def _cls(total: float) -> str:
    return "s9" if total >= 9 else "s7" if total >= 7 else "s5" if total >= 5 else "s3" if total >= 3 else "s0"


def _a(url: str, text: str) -> str:
    return f'<a href="{escape(url)}" target="_blank" rel="noopener">{escape(text)}</a>' if url else escape(text)


def _birth_year(p) -> int:
    b = p.birth
    return b.year if b is not None and b.year else 9999


def render_html(r: AuditResult) -> str:
    fam = r.family
    P = fam.people
    focus = fam.focus
    order = sorted(r.scores, key=lambda x: (ROLE_ORDER.get(P[x].role, 9), _birth_year(P[x])))
    weakest = min(r.scores.values(), key=lambda s: s.total) if r.scores else None
    errors = [i for i in r.issues if i.severity == "error"]
    warnings = [i for i in r.issues if i.severity == "warning"]
    h = []
    h.append(f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
             f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
             f"<title>Tree audit – {escape(focus.name)}</title><style>{CSS}</style></head><body><main>")
    h.append(f"<h1>Tree audit: {_a(focus.url, focus.name)}</h1>")
    h.append(f"<div class='muted'>{escape(focus.id)} · generated {r.created} · "
             f"{r.stats.get('people', 0)} people loaded, {r.stats.get('sources', 0)} sources, "
             f"{r.stats.get('records_read', 0)} indexed records read, "
             f"{r.stats.get('images_ocr', 0)} images through OCR</div>")
    h.append("<div class='kpis'>")
    h.append(f"<div class='kpi'><b><span class='badge {_cls(r.family_score)}' style='font-size:20px'>"
             f"{r.family_score}/10</span></b><span>Family group score</span></div>")
    h.append(f"<div class='kpi'><b class='error'>{len(errors)}</b><span>Problems</span></div>")
    h.append(f"<div class='kpi'><b class='warning'>{len(warnings)}</b><span>Things to check</span></div>")
    h.append(f"<div class='kpi'><b>{len(r.leads)}</b><span>Research leads</span></div>")
    if weakest:
        h.append(f"<div class='kpi'><b>{weakest.total}</b><span>Weakest: "
                 f"{escape(P[weakest.person_id].name)}</span></div>")
    h.append("</div>")

    # summary table
    h.append("<h2>Scores</h2><table><tr><th>Person</th><th>Role</th><th>Document<br><small>0–4</small></th>"
             "<th>Consistency<br><small>0–4</small></th><th>Parent link<br><small>0–2</small></th>"
             "<th>Total</th><th>Why</th></tr>")
    for x in order:
        s, p = r.scores[x], P[x]
        h.append(f"<tr><td>{_a(p.url, p.label)}</td><td>{ROLE_LABEL.get(p.role, p.role)}</td>"
                 f"<td>{s.document:g}</td><td>{s.consistency:g}</td><td>{s.link:g}</td>"
                 f"<td><span class='badge {_cls(s.total)}'>{s.total:g} · {s.label}</span></td>"
                 f"<td><small>{escape('; '.join(s.reasons))}</small></td></tr>")
    h.append("</table>")

    # top problems
    h.append("<h2>Problems and checks</h2>")
    if not r.issues:
        h.append("<p>No inconsistencies found.</p>")
    for sev in ("error", "warning", "info"):
        lst = [i for i in r.issues if i.severity == sev]
        if not lst:
            continue
        h.append(f"<h3 class='{sev}'>{SEV_LABEL[sev]}s ({len(lst)})</h3><ul>")
        for i in lst:
            who = P.get(i.person_id)
            h.append(f"<li><b>{escape(who.name if who else i.person_id)}</b>: {escape(i.message)} "
                     f"<small>[{i.code}]</small></li>")
        h.append("</ul>")

    # leads
    h.append("<h2>Research leads</h2><p class='muted'>Ordered by priority. Search links already "
             "include name variants and abbreviations used by parish clerks.</p>")
    for l in r.leads:
        links = " ".join(_a(u, t) for t, u in l.links)
        h.append(f"<div class='lead'><b>{escape(l.title)}</b> <small>priority {l.priority}</small>"
                 f"<div class='muted'>{escape(l.why)}</div><div class='links'>{links}</div></div>")

    # per person
    h.append("<h2>Person by person</h2>")
    ids = order + [s for s, _ in fam.siblings if s not in r.scores]
    for x in ids:
        p = P[x]
        s = r.scores.get(x)  # type: ignore[assignment]   # None for siblings not scored
        h.append("<div class='card'><header>")
        h.append(f"<h3>{_a(p.url, p.label)} <small>{ROLE_LABEL.get(p.role, p.role)}</small></h3>")
        if s:
            h.append(f"<span class='badge {_cls(s.total)}'>{s.total:g}/10 · {s.label}</span>")
        h.append("</header>")
        if len(p.names) > 1:
            h.append(f"<div class='muted'>Other names: {escape(', '.join(p.names[1:]))}</div>")
        facts = [f for f in p.facts if f.type in ("Birth", "Christening", "Baptism", "Marriage",
                                                   "Death", "Burial", "Residence")]
        if facts:
            h.append("<ul>" + "".join(f"<li>{escape(f.type)}: {escape(f.date_text or '?')} "
                                      f"{escape(('— ' + f.place) if f.place else '')}</li>" for f in facts) + "</ul>")
        evs = r.evals.get(x)
        if evs is not None:
            if not evs:
                h.append("<p class='error'>No sources attached.</p>")
            else:
                h.append("<table style='margin-top:8px'><tr><th>Source</th><th>Type</th><th>Role in record</th>"
                         "<th>Name check</th><th>Notes</th></tr>")
                for e in evs:
                    src = e.source
                    mt = (f"{e.match.level} ({e.match.score:.2f})<br><small>{escape(e.matched_name)}</small>"
                          if e.match else "–")
                    notes = list(e.notes)
                    if e.names_parents:
                        notes.append("names the parents ✓")
                    if e.supports_child:
                        notes.append(f"documents child {P[e.supports_child].name} ✓")
                    if e.supports_spouse:
                        notes.append("names the spouse ✓")
                    event = f"<br><small>{escape(e.event)}</small>" if e.event else ""
                    h.append(f"<tr><td>{_a(src.url, src.title or src.id)}</td>"
                             f"<td>{KIND_LABEL.get(src.kind, src.kind)}{event}</td>"
                             f"<td>{escape(e.role)}</td><td>{mt}</td>"
                             f"<td><small>{escape('; '.join(notes))}</small></td></tr>")
                h.append("</table>")
        for _sid, o in r.ocr.get(x, []):
            bad = "" if o.readable else " ocrbad"
            found = ", ".join(f"{k} → “{v}”" for k, v in o.names_found.items())
            h.append(f"<div class='ocr{bad}'><b>OCR</b> {_a(ARK_URL.format(o.image_ark), o.image_ark)}: "
                     f"<b>{escape(o.status.upper())}</b>"
                     + (f" (confidence {o.mean_conf:.0f}, {o.good_words} clear words)" if o.engine else "")
                     + (f"<br>Names found: {escape(found)}" if found else "")
                     + (f"<br>Not found: {escape(', '.join(o.names_missing[:6]))}"
                        if o.names_missing and o.readable else "")
                     + (f"<br>Years on page: {', '.join(map(str, o.years[:12]))}" if o.years else "")
                     + (f"<br><small>{escape(o.message)}</small>" if o.message else "")
                     + "</div>")
        mine = [i for i in r.issues if i.person_id == x]
        if mine:
            h.append("<div style='margin-top:8px'>" + "".join(
                f"<div class='issue'><span class='{i.severity}'>{SEV_LABEL[i.severity]}</span> "
                f"{escape(i.message)}</div>" for i in mine) + "</div>")
        h.append("</div>")

    if fam.notes:
        h.append("<h2>Notes</h2><ul>" + "".join(f"<li>{escape(n)}</li>" for n in fam.notes) + "</ul>")
    h.append("""<h2>How to read this</h2><ul class='muted'>
<li><b>Score</b> = Document (0–4) + Consistency (0–4) + Parent link (0–2). 9–10 Proven · 7–8.9 Probable (strong)
· 5–6.9 Probable · 3–4.9 Hypothesis · below 3 Weak.
People with only trees or compilations as sources are capped at Hypothesis.
Parent link: 2 when a record names every tree parent, 1.5 when it names only some, 1 when the parents are
linked without such a record (0.5 without any primary record).</li>
<li><b>Name check</b>: exact / variant (abbreviation or spelling, e.g. “Joaqm Arants”) / weak / single
(only a given name, common in baptisms) / mismatch (likely another person).</li>
<li><b>OCR</b> on handwritten parish books is unreliable. “NOT READABLE” means the page must be read by eye;
it does not mean the record is wrong.</li>
<li>The script only reads your tree. It never edits it. Every finding is a lead to verify against the
document itself.</li></ul>""")
    h.append("</main></body></html>")
    return "\n".join(h)


def render_markdown(r: AuditResult) -> str:
    fam, P = r.family, r.family.people
    out = [f"# Tree audit: {fam.focus.name} ({fam.focus.id})", "",
           f"Generated {r.created}. Family group score **{r.family_score}/10**.", "",
           "| Person | Role | Doc | Cons | Link | Total |", "|---|---|---|---|---|---|"]
    for x, s in r.scores.items():
        out.append(f"| {P[x].label} | {P[x].role} | {s.document:g} | {s.consistency:g} | "
                   f"{s.link:g} | **{s.total:g}** {s.label} |")
    out += ["", "## Problems and checks", ""]
    for i in r.issues:
        out.append(f"- **{SEV_LABEL[i.severity]}** – {P[i.person_id].name if i.person_id in P else i.person_id}: "
                   f"{i.message}")
    out += ["", "## Research leads", ""]
    for l in r.leads:
        out.append(f"- **{l.title}** (priority {l.priority}). {l.why}")
        for t, u in l.links[:3]:
            out.append(f"  - [{t}]({u})")
    for x, lst in r.ocr.items():
        for _sid, o in lst:
            out.append(f"- OCR {o.image_ark} ({P[x].name}): {o.status} {o.message}")
    return "\n".join(out) + "\n"


def write_reports(r: AuditResult, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    base = f"audit_{r.family.focus.id}_{r.created[:10]}"
    html_p, md_p = out_dir / f"{base}.html", out_dir / f"{base}.md"
    html_p.write_text(render_html(r), encoding="utf-8")
    md_p.write_text(render_markdown(r), encoding="utf-8")
    return html_p, md_p


# ------------------------------------------------------------------------- tree report
def write_family_page(r: AuditResult, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_html(r), encoding="utf-8")


def _tree_issues(tr) -> list[tuple[dict, list[str]]]:
    """All issues of all audited families, without the repeats caused by overlapping
    family groups (a parent's problem shows up in their own audit and in their child's).
    Findings about an audited ancestor come from that ancestor's own audit. Only findings
    that involve an ancestor in the chosen generations are kept; the others
    (about children, siblings or out-of-range parents) stay in the family pages.
    Returns (issue, [family pages where it appears])."""
    in_range = {a.id for a in tr.in_range}
    seen: dict[tuple, tuple[dict, list[str]]] = {}
    for s in tr.summaries.values():
        for i in s["issues"]:
            if i["person_id"] not in in_range and i["related_id"] not in in_range:
                continue
            # A finding about an audited ancestor is taken from their own family audit, which
            # knows all their parents, spouses and children; other groups see less of them
            # and can judge the same record differently.
            if i["person_id"] in tr.summaries and i["person_id"] != s["id"]:
                continue
            key = (i["code"], i["person_id"], i["related_id"], i["message"])
            if key not in seen:
                seen[key] = (i, [])
            if s["page"] not in seen[key][1]:
                seen[key][1].append(s["page"])
    order = {"error": 0, "warning": 1, "info": 2}
    return sorted(seen.values(), key=lambda x: (order.get(x[0]["severity"], 9), x[0]["person_name"]))


def render_tree_html(tr) -> str:
    """Index page of the tree report (see tree_report.py)."""
    from .tree_report import render_tree_html as _r
    return _r(tr)


def write_tree_reports(tr) -> tuple[Path, Path]:
    """Index (tree_<ID>.html/.md) plus one page per generation (tree_<ID>/gen_NN.*)."""
    from .tree_report import write_tree_reports as _w
    return _w(tr)
