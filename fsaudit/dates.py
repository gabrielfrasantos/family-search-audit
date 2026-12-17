"""Parse genealogical dates (GEDCOM X formal dates and free text in PT/EN/NL).

Old Portuguese parish books abbreviate months ("Setbro", "8bro" = October),
so the parser accepts those forms too.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

MONTHS = {
    # Portuguese
    "janeiro": 1, "jan": 1, "fevereiro": 2, "fev": 2, "fevro": 2, "marco": 3, "mar": 3, "mco": 3,
    "abril": 4, "abr": 4, "maio": 5, "mai": 5, "junho": 6, "jun": 6, "julho": 7, "jul": 7,
    "agosto": 8, "ago": 8, "setembro": 9, "set": 9, "setbro": 9, "7bro": 9, "outubro": 10,
    "out": 10, "outbro": 10, "8bro": 10, "novembro": 11, "nov": 11, "novbro": 11, "9bro": 11,
    "dezembro": 12, "dez": 12, "dezbro": 12, "10bro": 12, "xbro": 12,
    # English
    "january": 1, "february": 2, "feb": 2, "march": 3, "april": 4, "apr": 4, "may": 5,
    "june": 6, "july": 7, "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10, "november": 11, "december": 12, "dec": 12,
    # Dutch
    "januari": 1, "februari": 2, "maart": 3, "mei": 5, "juni": 6, "juli": 7, "augustus": 8,
    "oktober": 10, "okt": 10,
}

APPROX_WORDS = ("about", "abt", "circa", "ca", "c", "cerca", "aprox", "aproximadamente",
                "ongeveer", "omstreeks", "~", "est", "estimated")
BEFORE_WORDS = ("before", "bef", "antes", "voor", "ate")
AFTER_WORDS = ("after", "aft", "depois", "apos")


def _strip(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


@dataclass(frozen=True)
class FuzzyDate:
    year: int
    month: int | None = None
    day: int | None = None
    approx: bool = False
    qualifier: str = ""  # "", "before", "after", "range"
    text: str = ""
    # for qualifier "range": the earliest and latest decimal year the range covers
    range_lo: float | None = None
    range_hi: float | None = None

    @property
    def exact(self) -> bool:
        return not self.approx and not self.qualifier

    def ordinal(self) -> float:
        """Decimal year; month/day default to mid-year/mid-month."""
        m = self.month or 7
        d = self.day or (15 if self.month else 1)
        return self.year + (m - 1) / 12 + (d - 1) / 365

    def __str__(self) -> str:
        if self.text:
            return " ".join(self.text.split())   # index text sometimes carries padding
        parts = [str(self.year)]
        if self.month:
            parts.insert(0, f"{self.month:02d}")
        if self.day:
            parts.insert(0, f"{self.day:02d}")
        s = "/".join(parts)
        if self.approx:
            s = "~" + s
        if self.qualifier in ("before", "after"):
            s = f"{self.qualifier} {s}"
        return s


_FORMAL_RE = re.compile(r"^(A)?([+-]\d{4})(?:-(\d{2}))?(?:-(\d{2}))?")


def parse_formal(formal: str, text: str = "") -> FuzzyDate | None:
    """GEDCOM X formal date: +1802-09-26, A+1800, +1795/+1800, /+1800, +1800/."""
    if not formal:
        return None
    f = formal.strip()
    if "/" in f:
        left, right = f.split("/", 1)
        a = parse_formal(left, text) if left else None
        b = parse_formal(right, text) if right else None
        if a and b:
            if b.year < a.year:
                a, b = b, a
            lo, hi = bounds(a)[0], bounds(b)[1]
            mid = (a.year + b.year) // 2
            return FuzzyDate(mid, approx=True, qualifier="range", text=text or f,
                             range_lo=lo, range_hi=hi)
        if b and not a:
            return FuzzyDate(b.year, b.month, b.day, approx=True, qualifier="before", text=text or f)
        if a and not b:
            return FuzzyDate(a.year, a.month, a.day, approx=True, qualifier="after", text=text or f)
        return None
    m = _FORMAL_RE.match(f)
    if not m:
        return None
    year = int(m.group(2))
    month = int(m.group(3)) if m.group(3) else None
    day = int(m.group(4)) if m.group(4) else None
    return FuzzyDate(year, month, day, approx=bool(m.group(1)), text=text)


_YEAR_RE = re.compile(r"\b(1[0-9]{3}|20[0-9]{2})\b")


def parse_text(text: str) -> FuzzyDate | None:
    """Free text: '26 de setembro de 1802', '9 Mar 1808', 'about 1800', 'antes de 1700'."""
    if not text:
        return None
    t = _strip(text)
    ym = _YEAR_RE.search(t)
    if not ym:
        return None
    year = int(ym.group(1))
    words = re.findall(r"[a-z0-9~]+", t)
    approx = any(w in APPROX_WORDS for w in words) or "~" in t
    qualifier = ""
    if any(w in BEFORE_WORDS for w in words[:3]):
        qualifier, approx = "before", True
    elif any(w in AFTER_WORDS for w in words[:3]) and not re.search(r"\b\d{1,2}\b", t[: ym.start()]):
        qualifier, approx = "after", True
    month = None
    for w in words:
        if w in MONTHS:
            month = MONTHS[w]
            break
    day = None
    dm = re.search(r"\b(\d{1,2})\b", t[: ym.start()])
    if dm and month:
        d = int(dm.group(1))
        if 1 <= d <= 31:
            day = d
    if month is None:
        # numeric 26/09/1802 or 1802-09-26
        nm = re.search(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](1[0-9]{3})\b", t)
        if nm:
            day, month = int(nm.group(1)), int(nm.group(2))
            if month > 12:
                day, month = month, day
        nm = re.search(r"\b(1[0-9]{3})-(\d{2})-(\d{2})\b", t)
        if nm:
            month, day = int(nm.group(2)), int(nm.group(3))
    return FuzzyDate(year, month, day, approx=approx, qualifier=qualifier, text=text.strip())


def parse_gx_date(date: dict | None) -> FuzzyDate | None:
    """Parse a GEDCOM X date object {'original':..., 'formal':...}."""
    if not date:
        return None
    original = date.get("original") or ""
    d = parse_formal(date.get("formal") or "", original)
    return d or parse_text(original)


def years_between(a: FuzzyDate, b: FuzzyDate) -> float:
    return b.ordinal() - a.ordinal()


APPROX_YEARS = 2.0   # "about 1800" may be 1798-1802


def bounds(d: FuzzyDate) -> tuple[float, float]:
    """Earliest and latest decimal year the date can stand for, at its own precision.

    '1692' covers the whole year (1692.0-1693.0), so a baptism on 1 April 1692 is NOT
    before a birth recorded only as '1692'.
    """
    if d.qualifier == "range" and d.range_lo is not None and d.range_hi is not None:
        return d.range_lo, d.range_hi     # "between 1700 and 1750" covers all of it
    if d.day and d.month:
        lo = d.year + (d.month - 1) / 12 + (d.day - 1) / 365
        hi = lo + 1 / 365
    elif d.month:
        lo = d.year + (d.month - 1) / 12
        hi = lo + 1 / 12
    else:
        lo, hi = float(d.year), d.year + 1.0
    if d.approx and d.qualifier not in ("before", "after"):
        lo, hi = lo - APPROX_YEARS, hi + APPROX_YEARS
    if d.qualifier == "before":
        lo = float("-inf")
    elif d.qualifier == "after":
        hi = float("inf")
    return lo, hi


def span(a: FuzzyDate, b: FuzzyDate) -> tuple[float, float]:
    """(smallest, largest) possible value of b - a in years, honouring each date's precision."""
    alo, ahi = bounds(a)
    blo, bhi = bounds(b)
    return blo - ahi, bhi - alo


# --- written-out years, as found in parish books ("mil oito centos e dois") ---------
_UNITS = {"um": 1, "uma": 1, "hum": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4,
          "cinco": 5, "seis": 6, "sete": 7, "oito": 8, "nove": 9, "dez": 10, "onze": 11,
          "doze": 12, "treze": 13, "quatorze": 14, "catorze": 14, "quinze": 15,
          "dezaseis": 16, "dezesseis": 16, "dezasete": 17, "dezessete": 17, "dezoito": 18,
          "dezanove": 19, "dezenove": 19}
_TENS = {"vinte": 20, "trinta": 30, "quarenta": 40, "cincoenta": 50, "cinquenta": 50,
         "sessenta": 60, "setenta": 70, "oitenta": 80, "noventa": 90}
_HUNDREDS = {"quinhentos": 500, "seiscentos": 600, "setecentos": 700, "oitocentos": 800,
             "novecentos": 900}


def written_years(text: str) -> list[int]:
    """Find years written in words, e.g. 'mil oito centos e dois' -> 1802."""
    t = _strip(text)
    for a, b in (("seis centos", "seiscentos"), ("sete centos", "setecentos"),
                 ("oito centos", "oitocentos"), ("nove centos", "novecentos")):
        t = re.sub(r"\b" + a + r"\b", b, t)
    words = re.findall(r"[a-z]+", t)
    years = []
    for i, w in enumerate(words):
        if w not in ("mil", "mill"):
            continue
        total, j = 1000, i + 1
        if j < len(words) and words[j] == "e":
            j += 1
        if j < len(words) and words[j] in _HUNDREDS:
            total += _HUNDREDS[words[j]]
            j += 1
        else:
            continue
        if j < len(words) and words[j] == "e":
            j += 1
        if j < len(words) and words[j] in _TENS:
            total += _TENS[words[j]]
            j += 1
            if j + 1 < len(words) and words[j] == "e" and words[j + 1] in _UNITS and _UNITS[words[j + 1]] < 10:
                total += _UNITS[words[j + 1]]
        elif j < len(words) and words[j] in _UNITS:
            total += _UNITS[words[j]]
        years.append(total)
    return years
