# family-search-audit

> Read-only FamilySearch tree auditor that scores how well each ancestor is documented, flags impossible dates and suspicious links, matches old Portuguese name spellings, and suggests where to search next.

Read-only audit of a person in your **FamilySearch** Family Tree and their direct relatives
(parents, spouses, children, siblings), or of a **whole ancestor tree**, generation by
generation (see [Whole tree](#whole-ancestor-tree)). It produces a readable HTML report with:

- **Score 0–10 per person**: Document (0–4) + Consistency (0–4) + Parent link (0–2)
- **Date consistency**: parent too young/old (e.g. a father aged 5), child born after a
  parent's death, death before birth, marriage before age 12 or after death, lifespans over 105
- **Suspicious relationships**: spouses who share a parent (siblings married), spouse who is
  also parent/child/sibling, duplicate children, births too close together
- **Source checks**: reads every attached indexed record and compares names (with variants),
  dates and parents with the tree; flags records that seem to belong to someone else and the
  same record attached to two relatives
- **Name variants**: understands parish-clerk abbreviations and old spelling
  (`Domos Pera dos Stos` = Domingos Pereira dos Santos, `Anna Inca` = Anna Ignacia,
  Souza/Sousa, Conceiçam/Conceição, Thereza/Teresa) and flags single-name entries
- **Research leads**: what is missing (baptism, marriage, death, proof of parents) with
  ready-made FamilySearch searches using those name variants, plus Full-Text search links
- **OCR (optional)**: downloads the record images and checks whether the expected names and
  years appear on the page. If a page cannot be read, the report says **NOT READABLE** and
  gives the link so you can read it yourself.

The script never edits your tree.

## 1. Install

Python 3.10 or newer.

```bash
git clone https://github.com/gabrielfrasantos/family-search-audit.git
cd family-search-audit
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # macOS/Linux
pip install -r requirements.txt
```

### OCR (optional)

1. Install **Tesseract**:
   - Windows: installer from <https://github.com/UB-Mannheim/tesseract/wiki>. During setup tick
     the extra languages **Portuguese** (and Latin if you want). Add
     `C:\Program Files\Tesseract-OCR` to your PATH.
   - macOS: `brew install tesseract tesseract-lang`
   - Linux: `sudo apt install tesseract-ocr tesseract-ocr-por`
2. `pip install -r requirements-ocr.txt`
3. Optional second engine, heavier (≈1 GB, uses PyTorch): `pip install easyocr`, then
   `--ocr-engine easyocr`.

Each page is read once: the words found are saved next to the image in `reports/images/`, so a
page that appears again (another relative, or another family group in a tree run) is not
downloaded or read again, and does not count towards `--ocr-max`. The name check is still done
for each person.

**Be realistic about OCR:** colonial and 19th-century parish books are handwritten. Tesseract
and EasyOCR are trained mainly on printed text, so most of those pages will come back as
NOT READABLE. Typed and printed records (20th-century civil registration, certificates,
newspapers) usually work. The report never treats an unreadable page as an error in your tree.

## 2. Log in (token)

The script does **not** take your password. You log in on the website and lend the script
your session token:

1. Log in at <https://www.familysearch.org> in Chrome/Edge/Firefox.
2. Press **F12** → **Application** (Firefox: **Storage**) → **Cookies** →
   `https://www.familysearch.org`.
3. Copy the value of **`fssessionid`**.
4. Give it to the script in one of these ways:
   ```bash
   set FS_TOKEN=paste-here            # Windows cmd
   $env:FS_TOKEN="paste-here"         # Windows PowerShell
   export FS_TOKEN=paste-here         # macOS/Linux
   ```
   or put it in a file named `.fstoken` in the project folder (it is git-ignored), or pass
   `--token paste-here`.

The token expires after a few hours or when you log out. If you get an authentication
error, copy a fresh one. **Never commit the token or share it**: it gives access to your
account.

## 3. Run

```bash
python -m fsaudit L27G-L7Y --open
python -m fsaudit L27G-L7Y --ocr --ocr-max 10 --open
```

| Option | What it does |
|---|---|
| `--ocr` | download attached record images and OCR them |
| `--ocr-engine tesseract\|easyocr` | choose the OCR engine (default: auto) |
| `--ocr-max N` | at most N images (default 15) |
| `--no-siblings` | skip siblings |
| `--sibling-sources` | also read siblings' sources (they are always checked for dates/duplicates) |
| `--out DIR` | report folder (default `reports/`) |
| `--ocr-width PX` | image width used for OCR (default 2600) |
| `--no-hints` | skip FamilySearch record hints |
| `--cache DIR` | API cache folder (default `.fscache/`) |
| `--refresh` | ignore answers cached before this run and fetch everything again |
| `--offline` | use only cached answers (no network) |
| `--delay S` | pause between API calls (default 0.4 s; be polite) |
| `--open` | open the HTML report in your browser |
| `--tree` | audit the whole ancestor tree (see below) |
| `--from-gen N` / `--to-gen M` | generations to audit in a tree run |
| `--resume` | continue a stopped tree run |

Output: `reports/audit_<ID>_<date>.html` (main report), a Markdown copy, and the downloaded
images in `reports/images/`. API answers are cached in `.fscache/` for 24 hours.

### Whole ancestor tree

Generation 1 is the person you give, 2 their parents, 3 the grandparents, and so on.
Every ancestor in the chosen generations is audited as the focus of their own family group
(with their parents, spouses, children and siblings), exactly like the single-person audit.

```bash
python -m fsaudit L27G-L7Y --tree                         # everything, to the end of the tree
python -m fsaudit L27G-L7Y --tree --to-gen 6              # the person up to the 4x-great-grandparents
python -m fsaudit L27G-L7Y --tree --from-gen 4            # great-grandparents and everyone above
python -m fsaudit L27G-L7Y --tree --from-gen 3 --to-gen 5 # only generations 3, 4 and 5
```

(`--from-gen`, `--to-gen` and `--resume` imply `--tree`.)

When someone has more than one set of parents, only the set you marked as **preferred** on
FamilySearch is followed. If none is marked, the first set is followed and the report says so
next to that person, so you can mark the right one and run again.

- **Progress** is printed with a timestamp as it goes: the pedigree walk per generation, then
  `[12/85 · gen 5 · #18] auditing …` for each ancestor, each step of its audit, the time it took,
  and an estimate of the time left. Waits (rate limits, network retries) are announced too, so a
  quiet console never means a stuck run. Everything is also written to
  `reports/tree_<ID>/audit.log`.
- **It can take hours.** That is fine: each finished ancestor is saved right away in
  `reports/tree_<ID>/` and the overall report is refreshed every 5 ancestors.
- **Token expiry:** if FamilySearch rejects the token mid-run, the script asks you to paste a
  fresh one and carries on. If you press Enter (or it is not running in a terminal), it stops,
  writes the report so far and prints the command to continue, which is the same command plus
  `--resume`. Ctrl+C also stops cleanly and can be resumed.
- **One broken ancestor** (unreadable, deleted, unexpected answer) is reported as failed and the
  run continues; `--resume` retries the failed ones.

Output, split by generation so that large trees stay readable:

- `reports/tree_<ID>.html` (and `.md`) — the index: average score, the **deepest generation
  with a documented line**, one row per generation (ancestors, average score, documented
  lines, problems, medieval or not) linking to its page, and **Fix first**: the problems on
  lines that are at least 20% reliable, strongest first.
- `reports/tree_<ID>/gen_NN.html` (and `.md`) — one page per generation: each ancestor with
  Ahnentafel number (father 2n, mother 2n+1; several numbers = pedigree collapse), score,
  **line confidence**, problems; then that generation's problems/checks and research leads.
  Routine "no sources / unsourced fact" checks are counted, not listed.
- `reports/tree_<ID>/family_<PID>.html` — the full family audit of each ancestor.

**Line confidence** multiplies the parent–child links from you up to the ancestor: a record
naming the parents counts 95%, parents linked without such a record 60%, only trees or
compilations 30%. One weak link weakens every generation above it, so a famous medieval
pedigree reached through an undocumented 17th-century link shows a low line confidence no
matter how many compilations describe it.

#### Full example: the whole tree, start to finish

Audit Domingos (`L27G-L7Y`) and every ancestor above him, in a terminal (so the script can ask
for a fresh token if the session expires during the run):

```bash
export FS_TOKEN=paste-your-fssessionid-here       # Windows PowerShell: $env:FS_TOKEN="..."
python -m fsaudit L27G-L7Y --tree --open
```

What the console shows (shortened; your names, numbers and times will differ):

```text
14:02:11 Logged in as Your Name
14:02:11 Tree audit of L27G-L7Y: generations 1 to the end of the tree
14:02:11 Walking the pedigree of Domingos Pereira dos Santos (1773–1840) [L27G-L7Y]
14:02:12   generation 2: 2 ancestors in the tree (of 2 possible) · 3 people so far
14:02:14   generation 3: 4 ancestors in the tree (of 4 possible) · 7 people so far
14:02:17   generation 4: 6 ancestors in the tree (of 8 possible) · 13 people so far
14:02:18   Bento Rodrigues: 2 parent sets in the tree and none marked as preferred; followed the first one. ...
14:02:21   generation 5: 7 ancestors in the tree (of 16 possible) · 20 people so far
14:02:23   generation 6: 3 ancestors in the tree (of 32 possible) · 23 people so far
14:02:23 To audit: gen 1: 1, gen 2: 2, gen 3: 4, gen 4: 6, gen 5: 7, gen 6: 3 · total 23
14:02:23 [1/23 · gen 1 · #1] auditing Domingos Pereira dos Santos (1773–1840) [L27G-L7Y] · elapsed 0s
14:02:24     Focus: Domingos Pereira dos Santos (1773–1840) [L27G-L7Y]
14:02:31     Loaded 2 parents, 1 spouses, 5 children, 3 siblings
14:02:31     sources 1/9: Domingos Pereira dos Santos
14:02:44     sources 2/9: Manoel Pereira dos Santos
...
14:03:52     record hints...
14:04:01     done in 1m38s: score 7.0/10 · 1 problems · 9 leads · API calls so far 212
14:04:01 [2/23 · gen 2 · #2] auditing Manoel Pereira dos Santos (1745–1801) [XXXX-001] · elapsed 1m38s · ~1m38s per person, ~35m56s left
...
15:21:40 Authentication problem: FamilySearch rejected the token (401). It has probably expired: ...

The FamilySearch token expired. Log in again in your browser, copy a fresh 'fssessionid' cookie
and paste it here (input is hidden).
Press Enter without a token to stop; progress is saved and you can continue later with --resume.
New token:
15:22:05 New token set; continuing where we stopped.
...
15:48:12 Tree audit finished in 1h45m: 23 audited, 0 failed, 3874 API calls
15:48:12 Tree report: /home/you/family-search-audit/reports/tree_L27G-L7Y.html
15:48:12 Markdown:    /home/you/family-search-audit/reports/tree_L27G-L7Y.md
15:48:12 Family pages and log: /home/you/family-search-audit/reports/tree_L27G-L7Y
```

If you stopped it (Enter at the token prompt, Ctrl+C, closed laptop), the last lines print the
command to continue. Ancestors already done are skipped:

```bash
python -m fsaudit L27G-L7Y --tree --open --resume
```

What you get:

```text
reports/
├── tree_L27G-L7Y.html        overview: scores per generation, every ancestor, problems, leads
├── tree_L27G-L7Y.md          the same as Markdown
├── tree_L27G-L7Y/
│   ├── family_L27G-L7Y.html  full family audit of each ancestor (linked from the overview)
│   ├── family_XXXX-001.html
│   ├── ...
│   ├── audit.log             everything printed on the console, with dates
│   ├── state.json            progress, used by --resume
│   └── people/               one saved result per finished ancestor
└── images/                   record images and saved OCR results (with --ocr)
```

Tips for a long run: start with `--to-gen 4` to see how long one generation takes (the ETA in
the console tells you), keep the default `--delay 0.4` (FamilySearch slows down clients that
go faster), and add `--ocr` only if your records are typed or printed. API answers are cached
for 24 hours, so a rerun the same day is much faster.

## 4. How the score works

| Part | Points |
|---|---|
| **Document** | 4 = two or more primary records, one with the person as main person · 3 = two or more records in other roles (parent, spouse…), or one as main person + another source · 2 = one primary record · 1 = only trees/compilations/citations · 0 = nothing |
| **Consistency** | starts at 4, minus a penalty per *kind* of problem (counted once): impossible ages −2, record of another person −2, siblings married −2, date conflict with a record −1, unsourced birth/death −0.5 each … It only counts in full when there is evidence: ×0.5 with Document 1, ×0.25 with Document 0 |
| **Parent link** | 2 = a record names the tree parents (the person's own baptism/marriage, or their baptism attached to one of the parents) · 1 = parents linked without proof (0.5 without any primary record) · 0 = no parents |
| **Ceiling** | Document 0–1 can never be above Hypothesis (4.9); Document 2 can never be Proven (8.9) |

9–10 Proven · 7–8.9 Probable (strong) · 5–6.9 Probable · 3–4.9 Hypothesis · <3 Weak.
Only archive series count as primary records (church, civil, notarial, census, court,
passenger and newspaper records, in Portuguese, Spanish, Italian, French, German, Dutch and
English). Wikipedia/"Prominent Persons" indexes, peerages, nobiliários, printed genealogies and
other trees are compilations (Document 1 at most). A record whose date does not fit the
person's lifetime (a namesake born a century earlier, a 19th-century newspaper notice on a
14th-century earl) is reported as someone else's record and is not counted.

Names: titles and ranks (Rey, Dom, Comtesse, Capitão, Earl of…), regnal numbers (VIII) and
quoted nicknames are ignored; before 1550, when surnames were not fixed, a record can match on
the given name alone.

Dates are compared at their own precision: a birth recorded as "1692" covers the whole year,
"about 1800" covers 1798–1802, and a rule fires only if it is broken for every reading.
Family score = weighted mean (focus ×3, parents and spouses ×2, children ×1).

## 5. Name variants

`fsaudit/names.py` holds the abbreviation table (`ABBREV`) and spelling rules (`canon`).
Add the abbreviations you meet in your parishes there; the tests show the expected behaviour:

```bash
pip install pytest
python -m pytest -q
```

## Limits

- Uses FamilySearch's web API with your own session, at a slow pace, for your own tree.
  Respect FamilySearch's terms of use; do not use it for bulk harvesting.
- Restricted images ("Image Restricted") cannot be downloaded; the report says so.
- Merged people: an ID that FamilySearch merged into another one is replaced by the surviving
  ID (also when you give the old ID on the command line); the report notes each merge.
- Indexes are themselves transcriptions with errors; a "mismatch" is a lead to check on
  the image, not a verdict.
- Thresholds (ages, gaps) are in `fsaudit/checks.py` and easy to adjust.
