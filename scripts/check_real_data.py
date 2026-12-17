#!/usr/bin/env python3
"""Blocks commits that contain real family data.

The repository is public: code, docs and tests use fictional people only (Bento Ferreira
Moreira and relatives, IDs DEMO-001…). Real data lives only in git-ignored places:
.fscache/ (API answers), reports/ (audits) and the files listed in .realdata-sources.

Three rules:
  paths  never commit .fscache/, reports/, images/, tokens or .env files
  ids    FamilySearch-shaped IDs (L2AB-C3D, record 1:1:ABCD-1234, image 3:1:…) must use a
         fictional prefix (DEMO, DM…, XXXX, TEST, FAKE, …)
  names  full names of people found in your local data (the cache, your reports and any
         file listed in .realdata-sources, e.g. a family site's data.json) must not appear

  python scripts/check_real_data.py           # staged files (the pre-commit hook)
  python scripts/check_real_data.py --all     # every tracked file (CI runs this)

Install the hook once per clone:  git config core.hooksPath .githooks
Names you do want in git (e.g. your own as the author) go one per line in .realdata-allow
(git-ignored). Output shows file:line and counts, never the matched names.
"""
from __future__ import annotations

import glob
import json
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FORBIDDEN_PATHS = [re.compile(p) for p in (
    r"^\.fscache/", r"^reports/", r"^images/", r"(^|/)\.fstoken$", r"(^|/)\.env$", r"(^|/)\.realdata-",
)]
# FamilySearch IDs: person L2AB-C3D, record/persona ABCD-1234, image ABCD-1234-XYZ.
FS_ID = re.compile(r"(?<![A-Za-z0-9])([A-Z0-9]{4})-([A-Z0-9]{3,4})(?:-([A-Z0-9]{3,4}))?(?![A-Za-z0-9])")
FICTIONAL_PREFIXES = ("DEMO", "DM", "XXXX", "TEST", "FAKE", "DUPL", "LATE", "WRNG", "TREE")
TOKEN = re.compile(r"(fssessionid|FS_TOKEN)\s*[=:]\s*[\"']?([A-Za-z0-9-]{20,})")
SELF = {"scripts/check_real_data.py", "tests/test_realdata_guard.py"}   # hold look-alike examples
TEXT_SUFFIXES = {".py", ".md", ".txt", ".toml", ".cfg", ".ini", ".yml", ".yaml", ".json", ".html", ".csv", ""}


def normalize(s: str) -> str:
    s = unicodedata.normalize("NFD", s)
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return " ".join(re.sub(r"[^\w\s-]", " ", s).split())


def is_real_id(m: re.Match) -> bool:
    a, b, c = m.group(1), m.group(2), m.group(3)
    token = m.group(0)
    if not re.search(r"[A-Z]", token) or not re.search(r"\d", token):
        return False             # 1925-2023 (years), ABCD-EFG (words)
    if a.isdigit() and b.isdigit() and (c is None or c.isdigit()):
        return False
    return not a.startswith(FICTIONAL_PREFIXES)


def deny_terms(names: set[str]) -> set[str]:
    out: set[str] = set()
    for name in names:
        words = normalize(name).split()
        if len(words) < 2:
            continue             # a lone given name is too common to block
        out.add(" ".join(words))
        out.add(f"{words[0]} {words[-1]}")
    return out


def _walk(obj, names: set[str], ids: set[str]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, str):
                if k in ("name", "fullText", "displayName", "full_name"):
                    names.add(v)
                elif k in ("id", "pid", "person_id") and FS_ID.fullmatch(v):
                    ids.add(v)
            else:
                _walk(v, names, ids)
    elif isinstance(obj, list):
        # family-site data.json: people are positional arrays [id, name, ...]
        if len(obj) >= 2 and isinstance(obj[0], str) and isinstance(obj[1], str) and FS_ID.fullmatch(obj[0]):
            ids.add(obj[0])
            names.add(obj[1])
        for v in obj:
            _walk(v, names, ids)


def local_sources() -> list[Path]:
    files = [p for p in (ROOT / ".fscache").glob("*.json")] if (ROOT / ".fscache").is_dir() else []
    files += [p for p in (ROOT / "reports").rglob("*.json")] if (ROOT / "reports").is_dir() else []
    extra = ROOT / ".realdata-sources"
    if extra.exists():
        for line in extra.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                files += [Path(p) for p in glob.glob(str((ROOT / line).expanduser()), recursive=True)]
    return files


def load_deny() -> tuple[set[str], set[str], int]:
    names: set[str] = set()
    ids: set[str] = set()
    files = local_sources()
    for f in files:
        try:
            _walk(json.loads(f.read_text(encoding="utf-8")), names, ids)
        except (OSError, ValueError):
            continue
    terms = deny_terms(names)
    allow = ROOT / ".realdata-allow"
    if allow.exists():
        for line in allow.read_text(encoding="utf-8").splitlines():
            terms.discard(normalize(line))
    return terms, {i.upper() for i in ids}, len(files)


def scan_text(text: str, terms: set[str], real_ids: set[str]) -> list[tuple[int, str]]:
    """(line, rule) for each hit; never returns the matched text."""
    hits = []
    for n, line in enumerate(text.splitlines(), 1):
        for m in FS_ID.finditer(line):
            if is_real_id(m) or m.group(0).upper() in real_ids:
                hits.append((n, "id"))
        if TOKEN.search(line) and "paste" not in line.lower():
            hits.append((n, "token"))
        if terms:
            norm = f" {normalize(line)} "
            for t in terms:
                if f" {t} " in norm:
                    hits.append((n, "name"))
    return hits


def git_files(all_files: bool) -> list[str]:
    cmd = ["git", "ls-files"] if all_files else ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"]
    out = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [f for f in out.splitlines() if f]


def read_file(path: str, staged: bool) -> str | None:
    if Path(path).suffix.lower() not in TEXT_SUFFIXES:
        return None
    if staged:
        r = subprocess.run(["git", "show", f":{path}"], cwd=ROOT, capture_output=True)
        data = r.stdout if r.returncode == 0 else b""
    else:
        try:
            data = (ROOT / path).read_bytes()
        except OSError:
            return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def main(argv: list[str]) -> int:
    all_files = "--all" in argv
    terms, real_ids, nsrc = load_deny()
    if not nsrc:
        print("real-data check: no local data found (.fscache/, reports/, .realdata-sources); "
              "checking paths, IDs and tokens only")
    bad = 0
    for f in git_files(all_files):
        if f in SELF:
            continue
        if any(p.search(f) for p in FORBIDDEN_PATHS):
            print(f"  {f}: path must not be committed")
            bad += 1
            continue
        text = read_file(f, staged=not all_files)
        if text is None:
            continue
        for line, rule in scan_text(text, terms, real_ids):
            print(f"  {f}:{line}: real {rule}")
            bad += 1
    if bad:
        print(f"real-data check: {bad} problem(s) in {'tracked' if all_files else 'staged'} files "
              f"({len(terms)} names, {len(real_ids)} IDs from {nsrc} local files). Replace them with "
              "fictional data (see tests/fake.py); never commit with --no-verify.")
        return 1
    print(f"real-data check: ok ({len(terms)} names, {len(real_ids)} IDs from {nsrc} local files)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
