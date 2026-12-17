"""Tree report split by generation.

Output:
  tree_<ID>.html / .md          index: summary, where the documented lines end, one row per
                                generation, and the problems worth fixing first
  tree_<ID>/gen_NN.html / .md   one page per generation: ancestors, line confidence,
                                problems, checks and research leads of that generation

Line confidence ("chain") multiplies the strength of each parent–child link from the
start person up to the ancestor. A link is as strong as the evidence that the child's
parent is who the tree says, judged per parent: a primary record naming that parent (0.95),
the child documented by records that do not name that parent (0.6), or nothing but
trees/compilations (0.3). A baptism naming only the mother strengthens the mother's line,
not the father's.
Every generation above an undocumented link inherits its uncertainty, however famous.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from html import escape
from pathlib import Path

from .report import CSS, SEV_LABEL, _a, _cls
from .scoring import LINK_DOCUMENTED, LINK_NAMED, LINK_UNDOCUMENTED

LINK_P = {2.0: LINK_NAMED, 1.5: LINK_DOCUMENTED, 1.0: LINK_DOCUMENTED, 0.5: LINK_UNDOCUMENTED}
QUIET_CODES = {"no-sources", "facts-unsourced", "name-variant"}   # counted, not listed
DOCUMENTED = 0.5


def _link_p(summary: dict | None, parent_id: str = "") -> float | None:
    """Strength of the link from an audited child to one of its parents."""
    if not summary or not summary.get("score"):
        return None
    sc = summary["score"]
    if "parents_named" in sc and parent_id:
        if parent_id in sc["parents_named"]:
            return LINK_NAMED
        return LINK_DOCUMENTED if float(sc.get("document", 0)) >= 2 else LINK_UNDOCUMENTED
    # summaries written before per-parent links (resumed runs): the child's overall link
    return LINK_P.get(float(sc["link"]), 0.3)


def compute_chains(tr) -> tuple[dict[str, float], dict[str, list[str]]]:
    """Best line confidence per ancestor id, plus notes about assumptions."""
    by_num: dict[int, str] = {}
    for a in tr.ancestors:
        for n in a.ahnen:
            by_num[n] = a.id
    S = tr.summaries
    memo: dict[int, float] = {1: 1.0}
    assumed: set[int] = set()

    def chain(n: int) -> float:
        if n in memo:
            return memo[n]
        child = n // 2
        p = _link_p(S.get(by_num.get(child, "")), by_num.get(n, ""))
        if p is None:          # child not audited (e.g. generations below --from-gen)
            p = 1.0
            assumed.add(child)
        memo[n] = chain(child) * p
        return memo[n]

    best: dict[str, float] = {}
    for a in tr.ancestors:
        vals = [chain(n) for n in a.ahnen] or [0.0]
        best[a.id] = max(vals)
    notes = defaultdict(list)
    if assumed:
        who = "person" if len(assumed) == 1 else "people"
        notes["_"].append(f"Links from {len(assumed)} {who} who were not audited (generations "
                          "below the chosen range) are assumed to be correct.")
    return best, notes


def _gen_issues(tr, gen: int, issues) -> list:
    ids = {a.id for a in tr.in_range if a.generation == gen}
    return [(i, pages) for i, pages in issues if i["person_id"] in ids]


def _pct(x: float) -> str:
    return f"{100 * x:.0f}%"


def _chain_badge(x: float) -> str:
    cls = "s9" if x >= 0.8 else "s7" if x >= DOCUMENTED else "s5" if x >= 0.2 else "s0"
    return f"<span class='badge {cls}'>{_pct(x)}</span>"


def _head(title: str) -> str:
    return (f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
            f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{escape(title)}</title><style>{CSS}</style></head><body><main>")


def _medieval_gen(tr, gen: int) -> bool:
    yrs = []
    for a in tr.in_range:
        if a.generation == gen and a.id in tr.summaries:
            lab = tr.summaries[a.id].get("label", "")
            m = re.search(r"\((\d{3,4})", lab)
            if m:
                yrs.append(int(m.group(1)))
    yrs.sort()
    return bool(yrs) and yrs[len(yrs) // 2] < 1550


# ------------------------------------------------------------------------------- index
def render_index_html(tr, issues, chains, notes) -> str:
    S = tr.summaries
    folder = tr.tree_dir.name
    in_range = tr.in_range
    gens = sorted({a.generation for a in in_range})
    start = next((a for a in tr.ancestors if a.generation == 1), None)
    scores = [s["score"]["total"] for s in S.values() if s.get("score")]
    avg = round(sum(scores) / len(scores), 1) if scores else 0.0
    errs = [x for x in issues if x[0]["severity"] == "error"]
    documented_gens = [g for g in gens if any(chains.get(a.id, 0) >= DOCUMENTED
                                              for a in in_range if a.generation == g)]
    frontier = max(documented_gens) if documented_gens else None
    h = [_head(f"Tree audit – {start.name if start else tr.start_id}")]
    h.append(f"<h1>Ancestor tree audit: {_a(start.url, start.name) if start else escape(tr.start_id)}</h1>")
    h.append(f"<div class='muted'>{escape(tr.start_id)} · generations {tr.from_gen}–{tr.to_gen or 'end'}"
             f" · generated {tr.created} · {len(S)} of {len(in_range)} ancestors audited"
             + (f" · <b class='error'>{len(tr.failed)} failed</b>" if tr.failed else "")
             + (f" · <b class='warning'>{len(tr.pending)} not yet audited (run with --resume)</b>"
                if tr.pending else "") + "</div>")
    h.append("<div class='kpis'>")
    h.append(f"<div class='kpi'><b><span class='badge {_cls(avg)}' style='font-size:20px'>{avg}/10"
             "</span></b><span>Average ancestor score</span></div>")
    h.append(f"<div class='kpi'><b>{frontier or '–'}</b><span>Deepest generation with a "
             f"documented line (≥{_pct(DOCUMENTED)})</span></div>")
    h.append(f"<div class='kpi'><b>{sum(chains.get(a.id, 0) >= DOCUMENTED for a in in_range)}</b>"
             "<span>Ancestors on documented lines</span></div>")
    h.append(f"<div class='kpi'><b class='error'>{len(errs)}</b><span>Problems</span></div>")
    h.append("</div>")

    h.append("<h2>Generations</h2><p class='muted'>Open a generation to see its ancestors, "
             "problems and leads. <b>Documented lines</b> = ancestors reached through parent–child "
             f"links whose combined confidence is at least {_pct(DOCUMENTED)}. Above the last "
             "generation with documented lines, the tree rests on compilations and other "
             "people's trees.</p>")
    h.append("<table><tr><th>Gen</th><th>Ancestors</th><th>Average score</th><th>Documented lines</th>"
             "<th>Best line</th><th>Problems</th><th>Checks</th><th>Era</th></tr>")
    for g in gens:
        ids = [a.id for a in in_range if a.generation == g]
        sc = [S[x]["score"]["total"] for x in ids if x in S and S[x].get("score")]
        a = round(sum(sc) / len(sc), 1) if sc else None
        gi = _gen_issues(tr, g, issues)
        pr = sum(1 for i, _ in gi if i["severity"] == "error")
        ck = sum(1 for i, _ in gi if i["severity"] == "warning" and i["code"] not in QUIET_CODES)
        docs = sum(chains.get(x, 0) >= DOCUMENTED for x in ids)
        bestc = max((chains.get(x, 0) for x in ids), default=0)
        badge = f"<span class='badge {_cls(a)}'>{a}</span>" if a is not None else "–"
        era = "medieval" if _medieval_gen(tr, g) else ""
        h.append(f"<tr><td>{_a(f'{folder}/gen_{g:02d}.html', f'Generation {g}')}</td><td>{len(ids)}</td>"
                 f"<td>{badge}</td><td>{docs}</td><td>{_chain_badge(bestc)}</td>"
                 f"<td class='error'>{pr or ''}</td><td class='warning'>{ck or ''}</td>"
                 f"<td><small>{era}</small></td></tr>")
    h.append("</table>")

    # what to fix first: problems on documented or nearly documented lines
    near = [(i, p) for i, p in errs if chains.get(i["person_id"], 0) >= 0.2]
    h.append("<h2>Fix first</h2><p class='muted'>Problems about ancestors on lines with at least "
             "20% confidence, strongest lines first. These are the errors that matter for your "
             "real, documented ancestry. The rest are on each generation page.</p>")
    if not near:
        h.append("<p>None.</p>")
    gen_of = {a.id: a.generation for a in in_range}
    near.sort(key=lambda x: (-chains.get(x[0]["person_id"], 0), gen_of.get(x[0]["person_id"], 99)))
    h.append("<ul>")
    for i, pages in near[:80]:
        g = gen_of.get(i["person_id"], 0)
        h.append(f"<li><b>{escape(i['person_name'])}</b> <small>gen {g} · line "
                 f"{_pct(chains.get(i['person_id'], 0))}</small>: {escape(i['message'])} "
                 f"<small>{_a(folder + '/' + pages[0], 'family audit')}</small></li>")
    h.append("</ul>")
    for n in notes.get("_", []):
        h.append(f"<p class='muted'>{escape(n)}</p>")
    h.append("""<h2>How to read this</h2><ul class='muted'>
<li><b>Score</b> (0–10) = Document (0–4) + Consistency (0–4) + Parent link (0–2), per person.</li>
<li><b>Line confidence</b> multiplies the parent–child links from you up to the ancestor:
each parent is counted on its own: a record naming that parent 95%, a parent linked without
such a record 60% (30% when the child has no primary record at all). One weak link weakens
every generation above it.</li>
<li><b>Medieval</b> generations (median birth before 1550) mostly come from compilations and
other people's trees; their findings are listed but rarely worth fixing before the
documented generations.</li></ul>""")
    h.append("</main></body></html>")
    return "\n".join(h)


# ------------------------------------------------------------------------------- one gen
def render_gen_html(tr, g: int, issues, chains) -> str:
    S = tr.summaries
    people = [a for a in tr.in_range if a.generation == g]
    gens = sorted({a.generation for a in tr.in_range})
    idx = gens.index(g)
    prev_g, next_g = (gens[idx - 1] if idx else None), (gens[idx + 1] if idx + 1 < len(gens) else None)
    nav = [_a(f"../tree_{tr.start_id}.html", "↑ Index")]
    if prev_g is not None:
        nav.append(_a(f"gen_{prev_g:02d}.html", f"← Generation {prev_g}"))
    if next_g is not None:
        nav.append(_a(f"gen_{next_g:02d}.html", f"Generation {next_g} →"))
    gi = _gen_issues(tr, g, issues)
    medieval = _medieval_gen(tr, g)
    h = [_head(f"Generation {g} – tree audit {tr.start_id}")]
    h.append(f"<div class='muted'>{' · '.join(nav)}</div>")
    h.append(f"<h1>Generation {g}</h1>")
    docs = sum(chains.get(a.id, 0) >= DOCUMENTED for a in people)
    h.append(f"<div class='muted'>{len(people)} ancestors (of {2 ** (g - 1)} possible) · "
             f"{docs} on documented lines · "
             f"{sum(1 for i, _ in gi if i['severity'] == 'error')} problems"
             + (" · <b>medieval generation</b>: data mostly from compilations" if medieval else "")
             + "</div>")
    h.append("<h2>Ancestors</h2><table><tr><th>#</th><th>Person</th><th>Score</th>"
             "<th>Doc / Cons / Link</th><th>Line</th><th>Problems</th><th>Family</th></tr>")
    for a in sorted(people, key=lambda x: (-chains.get(x.id, 0), x.ahnen[:1])):
        s = S.get(a.id)
        nums = ", ".join(map(str, a.ahnen[:4])) + (" …" if len(a.ahnen) > 4 or a.lines > len(a.ahnen) else "")
        extra = "".join(f"<br><small class='warning'>{escape(n)}</small>" for n in a.notes)
        if not s:
            why = tr.failed.get(a.id)
            h.append(f"<tr><td>{nums}</td><td>{_a(a.url, a.label)}{extra}</td><td colspan='5'>"
                     + (f"<span class='error'>failed: {escape(why)}</span>" if why
                        else "<span class='warning'>not audited yet</span>") + "</td></tr>")
            continue
        sc = s.get("score") or {}
        mine = [i for i in s["issues"] if i["person_id"] == a.id and i["severity"] == "error"]
        h.append(f"<tr><td>{nums}</td><td>{_a(s['url'], s['label'])}{extra}</td>"
                 f"<td><span class='badge {_cls(sc.get('total', 0))}'>{sc.get('total', 0):g} · "
                 f"{escape(sc.get('label', ''))}</span></td>"
                 f"<td>{sc.get('document', 0):g} / {sc.get('consistency', 0):g} / {sc.get('link', 0):g}"
                 f"<br><small>{escape('; '.join(sc.get('reasons', [])))}</small></td>"
                 f"<td>{_chain_badge(chains.get(a.id, 0))}</td>"
                 f"<td class='error'>{len(mine) or ''}</td>"
                 f"<td>{_a(s['page'], 'audit')}</td></tr>")
    h.append("</table>")

    h.append("<h2>Problems and checks</h2>")
    quiet = Counter(i["code"] for i, _ in gi if i["code"] in QUIET_CODES)
    if quiet:
        h.append("<p class='muted'>Not listed: " + ", ".join(
            f"{n} × {c.replace('-', ' ')}" for c, n in quiet.most_common()) + " (see each audit).</p>")
    shown = [(i, p) for i, p in gi if i["code"] not in QUIET_CODES]
    if not shown:
        h.append("<p>None.</p>")
    for sev in ("error", "warning", "info"):
        lst = sorted([(i, p) for i, p in shown if i["severity"] == sev],
                     key=lambda x: (-chains.get(x[0]["person_id"], 0), x[0]["person_name"]))
        if not lst:
            continue
        h.append(f"<h3 class='{sev}'>{SEV_LABEL[sev]}s ({len(lst)})</h3><ul>")
        for i, pages in lst:
            h.append(f"<li><b>{escape(i['person_name'])}</b>: {escape(i['message'])} "
                     f"<small>[{escape(i['code'])}] · {_a(pages[0], 'audit')}</small></li>")
        h.append("</ul>")

    rows = [(a, l) for a in people if a.id in S for l in S[a.id]["leads"]]
    h.append("<h2>Research leads</h2>")
    if not rows:
        h.append("<p>None.</p>")
    for a, l in sorted(rows, key=lambda x: (x[1]["priority"], -chains.get(x[0].id, 0)))[:200]:
        links = " ".join(_a(u, t) for t, u in l["links"])
        h.append(f"<div class='lead'><b>{escape(l['title'])}</b> <small>priority {l['priority']} · "
                 f"line {_pct(chains.get(a.id, 0))}</small><div class='muted'>{escape(l['why'])}</div>"
                 f"<div class='links'>{links}</div></div>")
    if len(rows) > 200:
        h.append(f"<p class='muted'>{len(rows) - 200} more leads in the family audits.</p>")
    h.append(f"<div class='muted' style='margin-top:30px'>{' · '.join(nav)}</div></main></body></html>")
    return "\n".join(h)


# ------------------------------------------------------------------------------- markdown
def render_index_md(tr, issues, chains) -> str:
    S = tr.summaries
    gens = sorted({a.generation for a in tr.in_range})
    out = [f"# Ancestor tree audit: {tr.start_id}", "",
           f"Generations {tr.from_gen}–{tr.to_gen or 'end'} · generated {tr.created} · "
           f"{len(S)} of {len(tr.in_range)} ancestors audited", "",
           "| Gen | Ancestors | Avg score | Documented lines | Problems | Page |",
           "|---|---|---|---|---|---|"]
    for g in gens:
        ids = [a.id for a in tr.in_range if a.generation == g]
        sc = [S[x]["score"]["total"] for x in ids if x in S and S[x].get("score")]
        avg = round(sum(sc) / len(sc), 1) if sc else "–"
        pr = sum(1 for i, _ in _gen_issues(tr, g, issues) if i["severity"] == "error")
        docs = sum(chains.get(x, 0) >= DOCUMENTED for x in ids)
        out.append(f"| {g} | {len(ids)} | {avg} | {docs} | {pr} | "
                   f"[gen_{g:02d}.md](tree_{tr.start_id}/gen_{g:02d}.md) |")
    errs = [(i, p) for i, p in issues if i["severity"] == "error" and chains.get(i["person_id"], 0) >= 0.2]
    out += ["", "## Fix first", ""]
    for i, _ in sorted(errs, key=lambda x: -chains.get(x[0]["person_id"], 0))[:80]:
        out.append(f"- **{i['person_name']}** (line {_pct(chains.get(i['person_id'], 0))}): {i['message']}")
    return "\n".join(out) + "\n"


def render_gen_md(tr, g: int, issues, chains) -> str:
    S = tr.summaries
    people = sorted([a for a in tr.in_range if a.generation == g], key=lambda x: -chains.get(x.id, 0))
    out = [f"# Generation {g}", "", "| # | Person | Score | Line | Problems |", "|---|---|---|---|---|"]
    for a in people:
        s = S.get(a.id)
        if not s:
            out.append(f"| {', '.join(map(str, a.ahnen[:4]))} | {a.label} | not audited | | |")
            continue
        sc = s.get("score") or {}
        errs = sum(i["severity"] == "error" and i["person_id"] == a.id for i in s["issues"])
        out.append(f"| {', '.join(map(str, a.ahnen[:4]))} | {s['label']} | **{sc.get('total', 0):g}** "
                   f"{sc.get('label', '')} | {_pct(chains.get(a.id, 0))} | {errs} |")
    gi = [(i, p) for i, p in _gen_issues(tr, g, issues) if i["code"] not in QUIET_CODES]
    out += ["", "## Problems and checks", ""]
    for i, _ in sorted(gi, key=lambda x: ({"error": 0, "warning": 1}.get(x[0]["severity"], 2),
                                          -chains.get(x[0]["person_id"], 0))):
        out.append(f"- **{SEV_LABEL[i['severity']]}** – {i['person_name']}: {i['message']}")
    out += ["", "## Research leads", ""]
    for a in people:
        for l in S.get(a.id, {}).get("leads", [])[:6]:
            out.append(f"- **{l['title']}** (priority {l['priority']}). {l['why']}")
            for t, u in l["links"][:2]:
                out.append(f"  - [{t}]({u})")
    return "\n".join(out) + "\n"


def write_tree_reports(tr) -> tuple[Path, Path]:
    from .report import _tree_issues
    issues = _tree_issues(tr)
    chains, notes = compute_chains(tr)
    base = tr.tree_dir.parent / f"tree_{tr.start_id}"
    tr.tree_dir.mkdir(parents=True, exist_ok=True)
    for g in sorted({a.generation for a in tr.in_range}):
        (tr.tree_dir / f"gen_{g:02d}.html").write_text(render_gen_html(tr, g, issues, chains), encoding="utf-8")
        (tr.tree_dir / f"gen_{g:02d}.md").write_text(render_gen_md(tr, g, issues, chains), encoding="utf-8")
    html_p, md_p = Path(f"{base}.html"), Path(f"{base}.md")
    html_p.write_text(render_index_html(tr, issues, chains, notes), encoding="utf-8")
    md_p.write_text(render_index_md(tr, issues, chains), encoding="utf-8")
    return html_p, md_p


def render_tree_html(tr) -> str:
    from .report import _tree_issues
    issues = _tree_issues(tr)
    chains, notes = compute_chains(tr)
    return render_index_html(tr, issues, chains, notes)
