"""Command line: python -m fsaudit PERSON_ID [options]"""
from __future__ import annotations

import argparse
import getpass
import sys
import webbrowser
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from . import export
from .audit import Options, run_audit
from .client import AuthError, FamilySearchClient, load_token
from .model import PersonNotFound
from .ocr import available_engines
from .report import write_family_page, write_reports, write_tree_reports
from .tree import Stopped, TreeOptions, run_tree_audit


def make_logger(log_file: Path | None = None) -> Callable[[str], None]:
    """Timestamped progress lines on the console (and in a log file, if given), flushed at
    once so a long run never looks stuck."""
    fh = None
    if log_file:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        fh = open(log_file, "a", encoding="utf-8")

    def log(msg: str) -> None:
        line = f"{datetime.now():%H:%M:%S} {msg}"
        try:
            print(line, flush=True)
        except OSError:
            pass       # console gone (closed window, broken pipe): keep going, the file has it
        if fh:
            fh.write(f"{datetime.now():%Y-%m-%d} {line}\n")
            fh.flush()
    return log


def ask_token() -> str | None:
    """Ask for a fresh token when the old one expires mid-run (interactive terminals only)."""
    if not sys.stdin or not sys.stdin.isatty():
        return None
    print("\nThe FamilySearch token expired. Log in again in your browser, copy a fresh "
          "'fssessionid' cookie and paste it here (input is hidden).\nPress Enter without "
          "a token to stop; progress is saved and you can continue later with --resume.",
          flush=True)
    try:
        return getpass.getpass("New token: ").strip() or None
    except (EOFError, KeyboardInterrupt):
        return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="fsaudit",
        description="Audit a FamilySearch person and their direct relatives: documentation, "
                    "date consistency, suspicious links, name variants and research leads. "
                    "Read-only: nothing is changed in your tree.")
    ap.add_argument("person_id", help="FamilySearch ID, e.g. DEMO-001")
    tg = ap.add_argument_group(
        "whole ancestor tree",
        "Generation 1 is PERSON_ID, 2 the parents, 3 the grandparents... Every ancestor in "
        "the chosen generations is audited with their family group. Long runs are saved as "
        "they go: if stopped, rerun the same command with --resume.")
    tg.add_argument("--tree", action="store_true",
                    help="audit the whole ancestor tree instead of one family group")
    tg.add_argument("--from-gen", type=int, default=1, metavar="N",
                    help="first generation to audit (default 1 = the person)")
    tg.add_argument("--to-gen", type=int, default=None, metavar="M",
                    help="last generation to audit (default: until the end of the tree)")
    tg.add_argument("--resume", action="store_true",
                    help="continue an interrupted --tree run, skipping ancestors already audited")
    ap.add_argument("--token", help="fssessionid from your browser (or set FS_TOKEN / .fstoken)")
    ap.add_argument("--out", default="reports", help="output folder (default: reports)")
    ap.add_argument("--ocr", action="store_true", help="download record images and run OCR")
    ap.add_argument("--ocr-engine", default="auto", choices=["auto", "tesseract", "easyocr"])
    ap.add_argument("--ocr-max", type=int, default=15, help="max images to OCR (default 15)")
    ap.add_argument("--ocr-width", type=int, default=2600, help="image width for OCR in px")
    ap.add_argument("--no-siblings", action="store_true", help="skip the siblings of the person")
    ap.add_argument("--sibling-sources", action="store_true",
                    help="also read the sources of siblings (more API calls)")
    ap.add_argument("--no-hints", action="store_true", help="skip FamilySearch record hints")
    ap.add_argument("--cache", default=".fscache", help="cache folder (default .fscache)")
    ap.add_argument("--refresh", action="store_true", help="ignore cached API answers")
    ap.add_argument("--refresh-ids", default="", metavar="ID,ID",
                    help="fetch these people again (e.g. just edited); the cache serves the rest")
    ap.add_argument("--max-age", type=float, default=24.0, metavar="HOURS",
                    help="reuse cached API answers younger than this (default 24)")
    ap.add_argument("--offline", action="store_true", help="use only the cache (no network)")
    ap.add_argument("--delay", type=float, default=0.4, help="seconds between API calls")
    ap.add_argument("--open", action="store_true", help="open the HTML report when done")
    ap.add_argument("--export-site", metavar="FILE",
                    help="also write scores, problems and leads as JSON for a family-history site "
                         "(contains real names: keep it out of git)")
    a = ap.parse_args(argv)
    if (a.from_gen != 1 or a.to_gen is not None or a.resume) and not a.tree:
        a.tree = True          # choosing generations only makes sense for a tree run
    if a.from_gen < 1:
        ap.error("--from-gen must be 1 or more")
    if a.to_gen is not None and a.to_gen < a.from_gen:
        ap.error("--to-gen must be at least --from-gen")
    for stream in (sys.stdout, sys.stderr):   # Windows consoles and accented names
        try:
            stream.reconfigure(errors="replace")  # type: ignore[union-attr]
        except Exception:
            pass

    token = load_token(a.token)
    if not token and not a.offline:
        print("No token found. Log in at familysearch.org, copy the 'fssessionid' cookie and run\n"
              "  set FS_TOKEN=...      (Windows cmd)   or   $env:FS_TOKEN='...' (PowerShell)\n"
              "  export FS_TOKEN=...   (macOS/Linux)\nSee README.md.", file=sys.stderr)
        return 2
    pid = a.person_id.strip().upper()
    out = Path(a.out)
    log = make_logger(out / f"tree_{pid}" / "audit.log" if a.tree else None)
    client = FamilySearchClient(token or "offline", a.cache, delay=a.delay, offline=a.offline,
                                refresh=a.refresh, log=log, max_age_hours=a.max_age,
                                refresh_ids=a.refresh_ids.split(","))
    if a.ocr:
        eng = available_engines()
        log("OCR engines available: " + (", ".join(f"{k} ({v})" for k, v in eng.items()) or "none"))
    opt = Options(siblings=not a.no_siblings, sibling_sources=a.sibling_sources, ocr=a.ocr,
                  ocr_engine=a.ocr_engine, ocr_max=a.ocr_max, ocr_width=a.ocr_width,
                  image_dir=out / "images", hints=not a.no_hints)
    try:
        if not a.offline:
            me = client.current_user()
            if me:
                u = (me.get("users") or [{}])[0]
                log(f"Logged in as {u.get('displayName') or u.get('contactName') or 'user'}")
        if a.tree:
            return _run_tree(a, client, pid, opt, out, log, argv)
        res = run_audit(client, pid, opt, log=log)
    except AuthError as e:
        print(f"Authentication problem: {e}", file=sys.stderr)
        return 3
    except PersonNotFound as e:
        print(str(e), file=sys.stderr)
        return 4
    html_p, md_p = write_reports(res, out)
    if a.export_site:
        log(f"Site export: {export.write(export.from_result(res), a.export_site).resolve()}")
    print(f"\nFamily score {res.family_score}/10 · {sum(i.severity == 'error' for i in res.issues)} "
          f"problems · {len(res.leads)} leads")
    print(f"Report: {html_p.resolve()}\nMarkdown: {md_p.resolve()}")
    print(f"API calls: {client.calls}, cache hits: {client.cache_hits}")
    if a.open:
        webbrowser.open(html_p.resolve().as_uri())
    return 0


def _resume_command(argv: list[str] | None) -> str:
    """The same command line plus --resume, without the token (never print secrets)."""
    args = list(sys.argv[1:] if argv is None else argv)
    clean, skip = [], False
    for x in args:
        if skip:
            skip = False
            continue
        if x == "--token":
            skip = True
            continue
        if x.startswith("--token="):
            continue
        clean.append(x)
    if "--resume" not in clean:
        clean.append("--resume")
    return "python -m fsaudit " + " ".join(clean)


def _run_tree(a, client, pid: str, opt: Options, out: Path, log, argv) -> int:
    index: dict[str, Path] = {}

    def write_index(tr) -> None:
        index["html"], index["md"] = write_tree_reports(tr)

    resume_cmd = _resume_command(argv)
    code = 0
    try:
        tr = run_tree_audit(client, pid, opt, TreeOptions(a.from_gen, a.to_gen, a.resume), out,
                            log=log, ask_token=None if a.offline else ask_token,
                            write_family_page=write_family_page, write_index=write_index)
    except Stopped as e:
        tr = e.result
        code = 3 if e.kind == "auth" else 130
        log(f"Stopped: {e}")
        log(f"{len(tr.summaries)} ancestors done, {len(tr.pending)} to go. To continue:\n    {resume_cmd}")
    if tr.failed:
        log(f"{len(tr.failed)} ancestors failed; rerun with --resume to retry them:")
        for k, v in tr.failed.items():
            log(f"    {k}: {v}")
    if a.export_site and tr.summaries:
        log(f"Site export: {export.write(export.from_tree(tr), a.export_site).resolve()} "
            f"({len(tr.summaries)} ancestors)")
    if "html" in index:
        log(f"Tree report: {index['html'].resolve()}")
        log(f"Markdown:    {index['md'].resolve()}")
        log(f"Family pages and log: {tr.tree_dir.resolve()}")
        if a.open:
            webbrowser.open(index["html"].resolve().as_uri())
    log(f"API calls: {client.calls}, cache hits: {client.cache_hits}")
    return code
