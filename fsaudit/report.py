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
              "record-citation": "Citation without record", "other": "Other"}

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


def render_html(r: AuditResult) -> str:
    fam = r.family
    P = fam.people
    focus = fam.focus
    order = sorted(r.scores, key=lambda x: (ROLE_ORDER.get(P[x].role, 9), P[x].birth.year if P[x].birth else 9999))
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
        s = r.scores.get(x)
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
                    h.append(f"<tr><td>{_a(src.url, src.title or src.id)}</td>"
                             f"<td>{KIND_LABEL.get(src.kind, src.kind)}{('<br><small>' + escape(e.event) + '</small>') if e.event else ''}</td>"
                             f"<td>{escape(e.role)}</td><td>{mt}</td><td><small>{escape('; '.join(notes))}</small></td></tr>")
                h.append("</table>")
        for sid, o in r.ocr.get(x, []):
            bad = "" if o.readable else " ocrbad"
            found = ", ".join(f"{k} → “{v}”" for k, v in o.names_found.items())
            h.append(f"<div class='ocr{bad}'><b>OCR</b> {_a(ARK_URL.format(o.image_ark), o.image_ark)}: "
                     f"<b>{escape(o.status.upper())}</b>"
                     + (f" (confidence {o.mean_conf:.0f}, {o.good_words} clear words)" if o.engine else "")
                     + (f"<br>Names found: {escape(found)}" if found else "")
                     + (f"<br>Not found: {escape(', '.join(o.names_missing[:6]))}" if o.names_missing and o.readable else "")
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
· 5–6.9 Probable · 3–4.9 Hypothesis · below 3 Weak. People with only trees or compilations as sources are capped at Hypothesis.</li>
<li><b>Name check</b>: exact / variant (abbreviation or spelling, e.g. “Domos Pera dos Stos”) / weak / single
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
        for sid, o in lst:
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
    folder = tr.tree_dir.name
    rng = f"generations {tr.from_gen}–{tr.to_gen or 'end'}"
    in_range = tr.in_range
    S = tr.summaries
    scores = [s["score"]["total"] for s in S.values() if s.get("score")]
    avg = round(sum(scores) / len(scores), 1) if scores else 0.0
    issues = _tree_issues(tr)
    n_err = sum(i["severity"] == "error" for i, _ in issues)
    n_warn = sum(i["severity"] == "warning" for i, _ in issues)
    start = next((a for a in tr.ancestors if a.generation == 1), None)
    h = [f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
         f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
         f"<title>Tree audit – {escape(start.name if start else tr.start_id)}</title>"
         f"<style>{CSS}</style></head><body><main>"]
    h.append(f"<h1>Ancestor tree audit: {_a(start.url, start.name) if start else escape(tr.start_id)}</h1>")
    h.append(f"<div class='muted'>{escape(tr.start_id)} · {rng} · generated {tr.created} · "
             f"{len(S)} of {len(in_range)} ancestors audited"
             + (f" · <b class='error'>{len(tr.failed)} failed</b>" if tr.failed else "")
             + (f" · <b class='warning'>{len(tr.pending)} not yet audited (run with --resume)</b>"
                if tr.pending else "") + "</div>")
    h.append("<div class='kpis'>")
    h.append(f"<div class='kpi'><b><span class='badge {_cls(avg)}' style='font-size:20px'>{avg}/10</span>"
             "</b><span>Average ancestor score</span></div>")
    h.append(f"<div class='kpi'><b>{len(S)}</b><span>Ancestors audited</span></div>")
    h.append(f"<div class='kpi'><b class='error'>{n_err}</b><span>Problems</span></div>")
    h.append(f"<div class='kpi'><b class='warning'>{n_warn}</b><span>Things to check</span></div>")
    h.append(f"<div class='kpi'><b>{sum(len(s['leads']) for s in S.values())}</b><span>Research leads</span></div>")
    h.append("</div>")

    # per generation
    gens = sorted({a.generation for a in in_range})
    h.append("<h2>Generations</h2><table><tr><th>Gen</th><th>In tree</th><th>Possible</th>"
             "<th>Completeness</th><th>Audited</th><th>Average score</th><th>Problems</th></tr>")
    for g in gens:
        ids = [a.id for a in in_range if a.generation == g]
        sc = [S[x]["score"]["total"] for x in ids if x in S and S[x].get("score")]
        pr = sum(1 for i, _ in issues if i["severity"] == "error" and i["person_id"] in ids)
        a = round(sum(sc) / len(sc), 1) if sc else None
        badge = f"<span class='badge {_cls(a)}'>{a}</span>" if a is not None else "–"
        possible = 2 ** (g - 1)
        h.append(f"<tr><td>{g}</td><td>{len(ids)}</td><td>{possible}</td>"
                 f"<td>{100 * len(ids) / possible:.0f}%</td><td>{sum(x in S for x in ids)}</td>"
                 f"<td>{badge}</td><td>{pr}</td></tr>")
    h.append("</table>")

    # ancestors
    h.append("<h2>Ancestors</h2><p class='muted'># is the Ahnentafel number (father = 2n, "
             "mother = 2n+1). Several numbers mean the same person is reached through several "
             "lines (pedigree collapse). Only the preferred parents are followed when someone "
             "has more than one set. “Family audit” opens the full audit of that person "
             "with parents, spouses and children.</p>")
    for g in gens:
        h.append(f"<h3 style='margin-top:18px'>Generation {g}</h3><table><tr><th>#</th><th>Person</th>"
                 "<th>Score</th><th>Doc / Cons / Link</th><th>Problems</th><th>Checks</th>"
                 "<th>Family group</th></tr>")
        for a in [x for x in in_range if x.generation == g]:
            s = S.get(a.id)
            nums = ", ".join(map(str, a.ahnen)) or "–"
            if a.lines > len(a.ahnen):
                nums += f" …<br><small>{a.lines} lines</small>"
            extra = "".join(f"<br><small class='warning'>{escape(n)}</small>" for n in a.notes)
            if not s:
                why = tr.failed.get(a.id)
                h.append(f"<tr><td>{nums}</td><td>{_a(a.url, a.label)}{extra}</td><td colspan='5'>"
                         + (f"<span class='error'>failed: {escape(why)}</span>" if why
                            else "<span class='warning'>not audited yet</span>") + "</td></tr>")
                continue
            sc = s.get("score") or {}
            fam_label = f"Family audit ({s['family_score']}/10)"
            mine = [i for i in s["issues"] if i["person_id"] == a.id]
            h.append(f"<tr><td>{nums}</td><td>{_a(s['url'], s['label'])}{extra}</td>"
                     f"<td><span class='badge {_cls(sc.get('total', 0))}'>{sc.get('total', 0):g} · "
                     f"{escape(sc.get('label', ''))}</span></td>"
                     f"<td>{sc.get('document', 0):g} / {sc.get('consistency', 0):g} / {sc.get('link', 0):g}"
                     f"<br><small>{escape('; '.join(sc.get('reasons', [])))}</small></td>"
                     f"<td class='error'>{sum(i['severity'] == 'error' for i in mine) or ''}</td>"
                     f"<td class='warning'>{sum(i['severity'] == 'warning' for i in mine) or ''}</td>"
                     f"<td>{_a(folder + '/' + s['page'], fam_label)}</td></tr>")
        h.append("</table>")

    # problems
    h.append("<h2>Problems and checks across the tree</h2><p class='muted'>Findings about the "
             "ancestors in the chosen generations, each listed once even when it shows up in "
             "several family groups. Findings about their other children, siblings and spouses "
             "are in each family audit.</p>")
    if not issues:
        h.append("<p>No inconsistencies found.</p>")
    for sev in ("error", "warning", "info"):
        lst = [(i, pages) for i, pages in issues if i["severity"] == sev]
        if not lst:
            continue
        h.append(f"<h3 class='{sev}'>{SEV_LABEL[sev]}s ({len(lst)})</h3><ul>")
        for i, pages in lst:
            h.append(f"<li><b>{escape(i['person_name'])}</b>: {escape(i['message'])} "
                     f"<small>[{escape(i['code'])}] · {_a(folder + '/' + pages[0], 'family audit')}</small></li>")
        h.append("</ul>")

    # leads
    h.append("<h2>Research leads for the ancestors</h2><p class='muted'>Leads about each ancestor "
             "themselves, by generation. Leads for their children and spouses are in each family "
             "audit.</p>")
    for g in gens:
        rows = [(a, l) for a in in_range if a.generation == g and a.id in S for l in S[a.id]["leads"]]
        if not rows:
            continue
        h.append(f"<h3 style='margin-top:18px'>Generation {g}</h3>")
        for a, l in sorted(rows, key=lambda x: x[1]["priority"]):
            links = " ".join(_a(u, t) for t, u in l["links"])
            h.append(f"<div class='lead'><b>{escape(l['title'])}</b> <small>priority {l['priority']}"
                     f"</small><div class='muted'>{escape(l['why'])}</div><div class='links'>{links}</div></div>")
    h.append("</main></body></html>")
    return "\n".join(h)


def render_tree_markdown(tr) -> str:
    S = tr.summaries
    out = [f"# Ancestor tree audit: {tr.start_id}", "",
           f"Generations {tr.from_gen}–{tr.to_gen or 'end'} · generated {tr.created} · "
           f"{len(S)} of {len(tr.in_range)} ancestors audited"
           + (f" · {len(tr.failed)} failed" if tr.failed else "")
           + (f" · {len(tr.pending)} not yet audited" if tr.pending else ""), "",
           "| Gen | # | Person | Score | Problems |", "|---|---|---|---|---|"]
    for a in tr.in_range:
        s = S.get(a.id)
        if s:
            sc = s.get("score") or {}
            errs = sum(i["severity"] == "error" and i["person_id"] == a.id for i in s["issues"])
            out.append(f"| {a.generation} | {', '.join(map(str, a.ahnen))} | {s['label']} | "
                       f"**{sc.get('total', 0):g}** {sc.get('label', '')} | {errs} |")
        else:
            out.append(f"| {a.generation} | {', '.join(map(str, a.ahnen))} | {a.label} | "
                       f"{'failed' if a.id in tr.failed else 'not audited'} | |")
    out += ["", "## Problems and checks", ""]
    for i, _ in _tree_issues(tr):
        out.append(f"- **{SEV_LABEL[i['severity']]}** – {i['person_name']}: {i['message']}")
    out += ["", "## Research leads", ""]
    for a in tr.in_range:
        for l in S.get(a.id, {}).get("leads", []):
            out.append(f"- Gen {a.generation} · **{l['title']}** (priority {l['priority']}). {l['why']}")
            for t, u in l["links"][:3]:
                out.append(f"  - [{t}]({u})")
    return "\n".join(out) + "\n"


def write_tree_reports(tr) -> tuple[Path, Path]:
    base = tr.tree_dir.parent / f"tree_{tr.start_id}"
    html_p, md_p = Path(f"{base}.html"), Path(f"{base}.md")
    html_p.write_text(render_tree_html(tr), encoding="utf-8")
    md_p.write_text(render_tree_markdown(tr), encoding="utf-8")
    return html_p, md_p
