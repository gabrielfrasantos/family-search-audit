"""Run the whole audit for one person and their direct relatives."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .checks import (
    Issue,
    SourceEval,
    check_family,
    cited_filiation,
    cross_person_checks,
    evaluate_sources,
    missing_fact_sources,
    sources_naming_relatives,
)
from .client import AuthError
from .leads import Lead, build_leads, parse_hints
from .model import Family, gather_family, load_sources
from .ocr import OcrResult, ocr_image, ocr_saved
from .scoring import PersonScore, family_score, score_person


@dataclass
class Options:
    siblings: bool = True
    sibling_sources: bool = False
    ocr: bool = False
    ocr_engine: str = "auto"
    ocr_max: int = 15
    ocr_width: int = 2600
    image_dir: Path = Path("reports/images")
    hints: bool = True


@dataclass
class AuditResult:
    family: Family
    evals: dict[str, list[SourceEval]]
    issues: list[Issue]
    scores: dict[str, PersonScore]
    family_score: float
    leads: list[Lead]
    ocr: dict[str, list[tuple[str, OcrResult]]] = field(default_factory=dict)  # pid -> [(source id, res)]
    created: str = field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M"))
    stats: dict[str, int] = field(default_factory=dict)


def run_audit(client, pid: str, opt: Options, log: Callable[[str], None] = print) -> AuditResult:
    fam = gather_family(client, pid, with_siblings=opt.siblings, log=log)
    to_source = list(dict.fromkeys(fam.scored_ids + (
        [s for s, _ in fam.siblings] if opt.sibling_sources else [])))
    for i, x in enumerate(to_source, 1):
        log(f"  sources {i}/{len(to_source)}: {fam.people[x].name}")
        load_sources(client, fam.people[x], log=log)

    issues = check_family(fam)
    evals: dict[str, list[SourceEval]] = {}
    for x in to_source:
        found, iss = evaluate_sources(fam, fam.people[x])
        evals[x] = found
        issues += iss
        issues += missing_fact_sources(fam.people[x], found)
    issues += cross_person_checks(fam, evals)
    for x, extra in sources_naming_relatives(fam, evals).items():
        evals[x] = evals[x] + extra
    cited_filiation(fam, evals)

    # child id -> tree parents who carry a primary record documenting that child's parentage
    child_link_docs: dict[str, set[str]] = {}
    for parent_id, lst in evals.items():
        for e in lst:
            if e.supports_child and e.is_primary:
                child_link_docs.setdefault(e.supports_child, set()).add(parent_id)

    # OCR
    ocr: dict[str, list[tuple[str, OcrResult]]] = {}
    if opt.ocr:
        done = 0            # new pages read in this audit (pages read before are free)
        for x in fam.scored_ids:
            for ev in evals.get(x, []):
                ark = ev.source.image_ark
                if not ark:
                    continue
                saved = ocr_saved(ark, opt.ocr_engine, opt.ocr_width, opt.image_dir)
                if not saved and done >= opt.ocr_max:
                    continue
                expected = [fam.people[x].name]
                if ev.source.persona:
                    expected += list(ev.source.persona.names.values())
                else:
                    expected += [fam.people[p].name for p in fam.parents_of.get(x, []) if p in fam.people]
                if not saved:
                    log(f"  OCR {done + 1}/{opt.ocr_max}: {ark}")
                res = ocr_image(client, ark, expected, opt.ocr_engine, opt.ocr_width, opt.image_dir)
                if not res.from_saved and res.engine:
                    done += 1
                ocr.setdefault(x, []).append((ev.source.id, res))
                if res.readable and fam.people[x].name in res.names_missing and \
                        not any(n in res.names_found for n in expected):
                    # a partly read page misses names more easily: a note, not a warning
                    partly = res.status == "partial"
                    issues.append(Issue("info" if partly else "warning", "ocr-name-not-found", x,
                                        f"OCR read {'part of ' if partly else ''}the page of "
                                        f"'{ev.source.title[:60]}' but found none of the "
                                        "expected names. Check manually that the image is the "
                                        "right entry."))
                elif res.status == "unreadable":
                    issues.append(Issue("info", "ocr-unreadable", x,
                                        f"Image of '{ev.source.title[:60] or ark}' is not readable "
                                        "by OCR. Manual reading needed."))

    scores = {x: score_person(fam, fam.people[x], evals.get(x, []), issues, child_link_docs)
              for x in fam.scored_ids}
    hints: dict[str, list[tuple[str, str]]] = {}
    if opt.hints:
        log("  record hints...")
        for x in fam.scored_ids:
            if not fam.people[x].living:
                try:
                    hints[x] = parse_hints(client.record_hints(x))
                except AuthError:
                    raise          # an expired token must stop the run, not hide as "no hints"
                except Exception as e:
                    log(f"  hints for {fam.people[x].name} unavailable: {e}")
                    hints[x] = []
    leads = build_leads(fam, evals, hints, {x: sc.parents_named for x, sc in scores.items()})
    issues.sort(key=lambda i: i.sort_key)
    stats = {
        "people": len(fam.people),
        "scored": len(fam.scored_ids),
        "sources": sum(len(fam.people[x].sources) for x in to_source),
        "records_read": sum(1 for x in to_source for s in fam.people[x].sources if s.persona),
        "images_ocr": sum(1 for lst in ocr.values() for _ in lst),
        "api_calls": getattr(client, "calls", 0),
    }
    return AuditResult(fam, evals, issues, scores, family_score(fam, scores), leads, ocr, stats=stats)
