"""Command line: python -m fsaudit PERSON_ID [options]"""
from __future__ import annotations

import argparse
import sys
import webbrowser
from pathlib import Path

from .audit import Options, run_audit
from .client import AuthError, FamilySearchClient, load_token
from .ocr import available_engines
from .report import write_reports


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="fsaudit",
        description="Audit a FamilySearch person and their direct relatives: documentation, "
                    "date consistency, suspicious links, name variants and research leads. "
                    "Read-only: nothing is changed in your tree.")
    ap.add_argument("person_id", help="FamilySearch ID, e.g. L27G-L7Y")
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
    ap.add_argument("--offline", action="store_true", help="use only the cache (no network)")
    ap.add_argument("--delay", type=float, default=0.4, help="seconds between API calls")
    ap.add_argument("--open", action="store_true", help="open the HTML report when done")
    a = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):   # Windows consoles and accented names
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass

    token = load_token(a.token)
    if not token and not a.offline:
        print("No token found. Log in at familysearch.org, copy the 'fssessionid' cookie and run\n"
              "  set FS_TOKEN=...      (Windows cmd)   or   $env:FS_TOKEN='...' (PowerShell)\n"
              "  export FS_TOKEN=...   (macOS/Linux)\nSee README.md.", file=sys.stderr)
        return 2
    client = FamilySearchClient(token or "offline", a.cache, delay=a.delay, offline=a.offline,
                                max_age_hours=0 if a.refresh else 24)
    if a.ocr:
        eng = available_engines()
        print("OCR engines available:", ", ".join(f"{k} ({v})" for k, v in eng.items()) or "none")
    try:
        if not a.offline:
            me = client.current_user()
            if me:
                u = (me.get("users") or [{}])[0]
                print(f"Logged in as {u.get('displayName') or u.get('contactName') or 'user'}")
        res = run_audit(client, a.person_id.upper(), Options(
            siblings=not a.no_siblings, sibling_sources=a.sibling_sources, ocr=a.ocr,
            ocr_engine=a.ocr_engine, ocr_max=a.ocr_max, ocr_width=a.ocr_width,
            image_dir=Path(a.out) / "images", hints=not a.no_hints))
    except AuthError as e:
        print(f"Authentication problem: {e}", file=sys.stderr)
        return 3
    html_p, md_p = write_reports(res, Path(a.out))
    print(f"\nFamily score {res.family_score}/10 · {sum(i.severity == 'error' for i in res.issues)} "
          f"problems · {len(res.leads)} leads")
    print(f"Report: {html_p.resolve()}\nMarkdown: {md_p.resolve()}")
    print(f"API calls: {client.calls}, cache hits: {client.cache_hits}")
    if a.open:
        webbrowser.open(html_p.resolve().as_uri())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
