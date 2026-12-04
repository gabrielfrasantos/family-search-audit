"""Audit a whole ancestor tree, generation by generation, in one (long) run.

Generation 1 is the starting person, 2 their parents, 3 the grandparents, and so on.
The pedigree is walked up to `to_gen` (or until no more parents are known), and every
ancestor whose generation is in [from_gen, to_gen] is audited as the focus of their own
family group (same audit as the single-person mode).

The run is checkpointed: after each ancestor a small JSON summary and the family page
are written to `<out>/tree_<ID>/`. If the token expires or the run is interrupted,
rerun the same command with --resume and finished ancestors are skipped.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from .audit import AuditResult, Options, run_audit
from .client import AuthError
from .model import Person, _rels_parents

STATE_VERSION = 1


@dataclass
class Ancestor:
    id: str
    generation: int
    ahnen: list[int] = field(default_factory=list)   # Ahnentafel numbers (several = pedigree collapse)
    name: str = ""
    gender: str = ""
    label: str = ""
    url: str = ""


@dataclass
class TreeOptions:
    from_gen: int = 1
    to_gen: Optional[int] = None      # None = until the end of the known tree
    resume: bool = False


@dataclass
class TreeResult:
    start_id: str
    from_gen: int
    to_gen: Optional[int]
    ancestors: list[Ancestor]                       # every ancestor walked (all generations)
    summaries: dict[str, dict]                      # pid -> per-ancestor summary (audited ones)
    failed: dict[str, str]                          # pid -> error message
    pending: list[str]                              # in range, not audited (stopped early)
    tree_dir: Path
    created: str = field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M"))

    @property
    def in_range(self) -> list[Ancestor]:
        return [a for a in self.ancestors if self.from_gen <= a.generation
                and (self.to_gen is None or a.generation <= self.to_gen)]


class Stopped(Exception):
    """The run stopped before the end (token expired, interrupted). Progress is saved."""

    def __init__(self, reason: str, result: TreeResult, kind: str):
        super().__init__(reason)
        self.result = result
        self.kind = kind          # "auth" | "interrupted"


# ------------------------------------------------------------------------- walking
def walk_ancestors(client, start_id: str, to_gen: Optional[int] = None,
                   log: Callable[[str], None] = print) -> list[Ancestor]:
    """Breadth-first walk up the pedigree. Each ancestor appears once (lowest generation),
    with all its Ahnentafel numbers when the same person is reached through several lines."""
    data = client.person(start_id)
    if not data:
        from .model import PersonNotFound
        raise PersonNotFound(f"Person {start_id} not found or not accessible.")
    first = Person.from_gx(data, start_id)
    found: dict[str, Ancestor] = {start_id: Ancestor(start_id, 1, [1], first.name, first.gender,
                                                     first.label, first.url)}
    current = [start_id]
    gen = 1
    log(f"Walking the pedigree of {first.label}")
    while current and (to_gen is None or gen < to_gen):
        nxt: list[str] = []
        for i, child_id in enumerate(current, 1):
            child = found[child_id]
            parents: list[str] = []
            for c, ps in _rels_parents(client.parents(child_id)):
                if c == child_id:
                    parents += [p for p in ps if p not in parents]
            slots = {"m": 2, "f": 3}     # father 2n, mother 2n+1
            for pid in parents:
                if pid in found:
                    a = found[pid]
                else:
                    pdata = client.person(pid)
                    if not pdata:
                        log(f"  could not read parent {pid} of {child.name}; skipped")
                        continue
                    p = Person.from_gx(pdata, pid)
                    a = Ancestor(pid, gen + 1, [], p.name, p.gender, p.label, p.url)
                    found[pid] = a
                    nxt.append(pid)
                g = a.gender.lower()[:1]
                key = g if g in slots else next(iter(slots), None)
                if key in slots:
                    offset = slots.pop(key)
                    for n in child.ahnen:
                        num = 2 * n + offset - 2
                        if num not in a.ahnen:
                            a.ahnen.append(num)
            if len(current) >= 20 and i % 20 == 0:
                log(f"  generation {gen + 1}: looked at {i}/{len(current)} people of generation {gen}")
        gen += 1
        if nxt:
            log(f"  generation {gen}: {len(nxt)} ancestors in the tree "
                f"(of {2 ** (gen - 1)} possible) · {len(found)} people so far")
        current = nxt
    for a in found.values():
        a.ahnen.sort()
    return sorted(found.values(), key=lambda a: (a.generation, a.ahnen[0] if a.ahnen else 1 << 60))


# ------------------------------------------------------------------------- summaries
def summarize(res: AuditResult, anc: Ancestor, page: str) -> dict:
    fam, P = res.family, res.family.people
    sc = res.scores.get(anc.id)

    def pname(x: str) -> str:
        return P[x].name if x in P else x

    return {
        "id": anc.id, "name": fam.focus.name, "label": fam.focus.label, "url": fam.focus.url,
        "generation": anc.generation, "ahnen": anc.ahnen, "page": page,
        "score": None if sc is None else {
            "document": sc.document, "consistency": sc.consistency, "link": sc.link,
            "total": sc.total, "label": sc.label, "reasons": sc.reasons},
        "family_score": res.family_score,
        "issues": [{"severity": i.severity, "code": i.code, "person_id": i.person_id,
                    "person_name": pname(i.person_id), "related_id": i.related_id,
                    "message": i.message} for i in res.issues],
        "leads": [{"title": l.title, "priority": l.priority, "why": l.why, "links": l.links}
                  for l in res.leads if l.person_id == anc.id],
        "stats": res.stats,
        "audited": res.created,
    }


# ------------------------------------------------------------------------- running
def _fmt_secs(s: float) -> str:
    s = int(s)
    if s < 90:
        return f"{s}s"
    if s < 5400:
        return f"{s // 60}m{s % 60:02d}s"
    return f"{s // 3600}h{(s % 3600) // 60:02d}m"


def run_tree_audit(client, start_id: str, opt: Options, topt: TreeOptions, out_dir: Path,
                   log: Callable[[str], None] = print,
                   ask_token: Optional[Callable[[], Optional[str]]] = None,
                   write_family_page: Optional[Callable[[AuditResult, Path], None]] = None,
                   write_index: Optional[Callable[[TreeResult], None]] = None) -> TreeResult:
    tree_dir = out_dir / f"tree_{start_id}"
    people_dir = tree_dir / "people"
    people_dir.mkdir(parents=True, exist_ok=True)
    state_p = tree_dir / "state.json"

    if not topt.resume:
        for f in people_dir.glob("*.json"):
            f.unlink()
    state = {"version": STATE_VERSION, "start": start_id, "failed": {}}
    if topt.resume and state_p.exists():
        try:
            state.update(json.loads(state_p.read_text(encoding="utf-8")))
        except ValueError:
            pass
    state.update({"start": start_id, "from_gen": topt.from_gen, "to_gen": topt.to_gen,
                  "options": {"siblings": opt.siblings, "sibling_sources": opt.sibling_sources,
                              "ocr": opt.ocr, "hints": opt.hints}})

    def save_state() -> None:
        tmp = state_p.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
        tmp.replace(state_p)

    def load_done() -> dict[str, dict]:
        out = {}
        for f in people_dir.glob("*.json"):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                out[d["id"]] = d
            except (ValueError, KeyError):
                pass       # half-written: audit again
        return out

    log(f"Tree audit of {start_id}: generations {topt.from_gen} to "
        f"{topt.to_gen if topt.to_gen else 'the end of the tree'}"
        + (" (resuming)" if topt.resume else ""))
    while True:
        try:
            ancestors = walk_ancestors(client, start_id, topt.to_gen, log)
            break
        except AuthError as e:
            if not _renew(client, e, ask_token, log):
                raise
    done = load_done()
    failed: dict[str, str] = {}
    result = TreeResult(start_id, topt.from_gen, topt.to_gen, ancestors, {}, failed, [], tree_dir)
    targets = result.in_range
    if not targets:
        deepest = max(a.generation for a in ancestors)
        log(f"No ancestors in generations {topt.from_gen}–{topt.to_gen or 'end'}: "
            f"the tree only goes up to generation {deepest}.")
    by_gen: dict[int, int] = {}
    for a in targets:
        by_gen[a.generation] = by_gen.get(a.generation, 0) + 1
    log("To audit: " + ", ".join(f"gen {g}: {n}" for g, n in sorted(by_gen.items()))
        + f" · total {len(targets)}" + (f" · {sum(a.id in done for a in targets)} already done"
                                         if done else ""))

    t0 = time.time()
    audited_now = 0
    calls0 = getattr(client, "calls", 0)

    def snapshot() -> None:
        result.summaries = {a.id: done[a.id] for a in targets if a.id in done}
        result.pending = [a.id for a in targets if a.id not in done and a.id not in failed]

    def finish() -> TreeResult:
        snapshot()
        state["failed"] = failed
        state["updated"] = datetime.now().isoformat(timespec="seconds")
        save_state()
        if write_index:
            write_index(result)
        return result

    try:
        for i, anc in enumerate(targets, 1):
            tag = f"[{i}/{len(targets)} · gen {anc.generation} · #{','.join(map(str, anc.ahnen[:3]))}]"
            if anc.id in done:
                log(f"{tag} {anc.label}: already audited, skipped")
                continue
            remaining = sum(1 for a in targets[i - 1:] if a.id not in done)
            eta = ""
            if audited_now:
                per = (time.time() - t0) / audited_now
                eta = f" · ~{_fmt_secs(per)} per person, ~{_fmt_secs(per * remaining)} left"
            log(f"{tag} auditing {anc.label} · elapsed {_fmt_secs(time.time() - t0)}{eta}")
            t1 = time.time()
            while True:
                try:
                    res = run_audit(client, anc.id, opt, log=lambda m: log("    " + m.strip()))
                    break
                except AuthError as e:
                    if not _renew(client, e, ask_token, log):
                        finish()
                        raise Stopped(str(e), result, "auth") from e
                except KeyboardInterrupt:
                    raise
                except Exception as e:        # one bad ancestor must not stop a long run
                    res = None
                    failed[anc.id] = f"{type(e).__name__}: {e}"
                    log(f"    FAILED: {failed[anc.id]} (will be retried with --resume)")
                    break
            if res is None:
                continue
            page = f"family_{anc.id}.html"
            if write_family_page:
                write_family_page(res, tree_dir / page)
            summ = summarize(res, anc, page)
            tmp = people_dir / f"{anc.id}.json.tmp"
            tmp.write_text(json.dumps(summ), encoding="utf-8")
            tmp.replace(people_dir / f"{anc.id}.json")
            done[anc.id] = summ
            failed.pop(anc.id, None)
            audited_now += 1
            sc = summ["score"]
            errs = sum(x["severity"] == "error" for x in summ["issues"])
            log(f"    done in {_fmt_secs(time.time() - t1)}: score "
                f"{sc['total'] if sc else '?'}/10 · {errs} problems · "
                f"{len(summ['leads'])} leads · API calls so far {getattr(client, 'calls', 0) - calls0}")
            if audited_now % 5 == 0:
                state["failed"] = failed
                save_state()
                if write_index:          # keep the index usable during very long runs
                    snapshot()
                    write_index(result)
    except KeyboardInterrupt as e:
        log("Interrupted. Progress is saved; rerun the same command with --resume to continue.")
        finish()
        raise Stopped("interrupted", result, "interrupted") from e
    finish()
    log(f"Tree audit finished in {_fmt_secs(time.time() - t0)}: {len(result.summaries)} audited, "
        f"{len(failed)} failed, {getattr(client, 'calls', 0) - calls0} API calls")
    return result


def _renew(client, err: Exception, ask_token, log) -> bool:
    """Token expired: ask for a fresh one if we can. Returns True to retry."""
    log(f"Authentication problem: {err}")
    if not ask_token:
        return False
    new = ask_token()
    if not new:
        return False
    client.set_token(new)
    log("New token set; continuing where we stopped.")
    return True

