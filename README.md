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

Output: `reports/tree_<ID>.html` (and `.md`): average score, completeness per generation
(ancestors found / possible), each ancestor with Ahnentafel number (father 2n, mother 2n+1;
several numbers = pedigree collapse; with heavy collapse the first 32 numbers are shown plus the
number of lines), score and problems, all findings about those ancestors
listed once, and their research leads. Each ancestor links to their full family audit page in
`reports/tree_<ID>/`.

## 4. How the score works

| Part | Points |
|---|---|
| **Document** | 4 = two primary records about the person (one as main person) · 3 = one as main person + another source · 2 = one primary record · 1 = only trees/compilations/citations · 0 = nothing |
| **Consistency** | starts at 4, minus penalties: impossible ages −2, record of another person −2, siblings married −2, date conflict with a record −1, unsourced birth/death −0.5 each … |
| **Parent link** | 2 = a record names the tree parents (the person's own baptism/marriage, or their baptism attached to one of the parents) · 1 = parents linked without proof · 0 = no parents |

9–10 Proven · 7–8.9 Probable (strong) · 5–6.9 Probable · 3–4.9 Hypothesis · <3 Weak.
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
