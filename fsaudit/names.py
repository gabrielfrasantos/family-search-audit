"""Name normalisation and variant matching for Luso-Brazilian records.

Parish clerks abbreviated freely ("Bento Ferra Moreyra" = Bento Ferreira Moreira,
"Gertes Inca" = Gertrudes Ignacia) and spelling was not fixed (Souza/Sousa, Ignacia/Inacia,
Conceiçam/Conceição). This module turns every name into canonical tokens so that
variants compare as equal, while still telling you *how* close two names are.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher

try:  # optional, faster and slightly better
    from rapidfuzz.fuzz import ratio as _rf_ratio  # type: ignore
except Exception:  # pragma: no cover
    _rf_ratio = None

PARTICLES = {"de", "da", "do", "das", "dos", "e", "d", "y", "van", "der", "den", "la", "le"}

# Devotional "surnames" that women in particular changed freely; weigh them less.
DEVOTIONAL = {"jesus", "conceicao", "rosario", "nascimento", "assumpcao", "assuncao", "espirito",
              "santo", "luz", "paixao", "piedade", "gloria", "anunciacao", "purificacao",
              "encarnacao", "natividade", "penha", "guia", "graca", "gracas", "dores",
              "candelaria", "sucesso", "trindade", "cruz", "anjos", "ressurreicao", "deus",
              "nossa", "senhora", "sacramento", "boaventura", "neves", "aparecida", "jezus"}

# Abbreviation -> expansion(s). Keys are accent-free, lower-case, without dots.
ABBREV: dict[str, tuple[str, ...]] = {
    "domos": ("domingos",), "doms": ("domingos",), "dom": ("domingos",), "dos.": ("domingos",),
    "pera": ("pereira",), "pra": ("pereira",), "perra": ("pereira",), "pr": ("pereira",),
    "inca": ("ignacia",), "igna": ("ignacia",), "ignca": ("ignacia",), "ign": ("ignacia",),
    "inaca": ("ignacia",), "ignco": ("ignacio",), "inco": ("ignacio",),
    "anto": ("antonio",), "ant": ("antonio",), "anta": ("antonia",),
    "franco": ("francisco",), "frco": ("francisco",), "fr": ("francisco",), "fran": ("francisco",),
    "frca": ("francisca",), "franca": ("francisca", "franca"),
    "joze": ("jose",), "jo": ("jose", "joao"), "joaqm": ("joaquim",), "joaqa": ("joaquina",),
    "mel": ("manoel",), "manl": ("manoel",), "mal": ("manoel",), "mnel": ("manoel",),
    "ma": ("maria",), "mª": ("maria",), "mar": ("maria",),
    "stos": ("santos",), "sto": ("santo",), "sta": ("santa",), "s": ("sao", "santa"),
    "roiz": ("rodrigues",), "rodz": ("rodrigues",), "rz": ("rodrigues",), "roz": ("rodrigues",),
    "glz": ("goncalves",), "glz.": ("goncalves",), "gls": ("goncalves",), "gonz": ("goncalves",),
    "frz": ("fernandes",), "fernz": ("fernandes",), "fz": ("fernandes",),
    "mz": ("martins",), "mrz": ("martins",), "mns": ("martins",),
    "alz": ("alvares", "alves"), "alvz": ("alvares",), "alvs": ("alves",),
    "lopz": ("lopes",), "lz": ("lopes", "luiz"), "dias": ("dias",),
    "conceicam": ("conceicao",), "concam": ("conceicao",), "concm": ("conceicao",),
    "conceicm": ("conceicao",), "concao": ("conceicao",), "concª": ("conceicao",),
    "nasco": ("nascimento",), "nascto": ("nascimento",), "nascimto": ("nascimento",),
    "assumpcam": ("assumpcao",), "assumpm": ("assumpcao",),
    "silvra": ("silveira",), "carvo": ("carvalho",), "carvalo": ("carvalho",),
    "olivra": ("oliveira",), "olra": ("oliveira",), "teixra": ("teixeira",),
    "ferra": ("ferreira",), "ferrª": ("ferreira",), "ribro": ("ribeiro",), "moreyra": ("moreira",),
    "marga": ("margarida",), "margda": ("margarida",), "gertes": ("gertrudes",),
    "thereza": ("teresa",), "tereza": ("teresa",), "luis": ("luiz",), "luz": ("luz",),
    "bento": ("bento",), "bernardo": ("bernardo",), "bernardino": ("bernardino",),
    "xer": ("xavier",), "xavr": ("xavier",), "victe": ("vicente",), "vte": ("vicente",),
    "pedo": ("pedro",), "migl": ("miguel",), "gabl": ("gabriel",), "bapta": ("baptista",),
    "batta": ("baptista",), "bata": ("baptista",), "anna": ("ana",),
}

# Reverse map used to *generate* abbreviated variants for searching.
_REVERSE: dict[str, list[str]] = {}
for _k, _vals in ABBREV.items():
    for _v in _vals:
        if _k != _v and len(_k) >= 2 and not _k.endswith("."):
            _REVERSE.setdefault(_v, []).append(_k)


def strip_accents(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c))


def _raw_tokens(name: str) -> list[str]:
    s = strip_accents(name or "").lower()
    s = s.replace("ª", "a").replace("º", "o")
    s = re.sub(r"[^a-z\s.]", " ", s)
    return [t.strip(".") for t in s.split() if t.strip(".")]


def canon(token: str) -> str:
    """Spelling-insensitive form of one token (phonetic-ish, Portuguese rules)."""
    t = token
    if t.endswith("am") and len(t) > 4:         # Conceiçam -> conceicao
        t = t[:-2] + "ao"
    t = t.replace("y", "i").replace("ph", "f").replace("th", "t")
    t = t.replace("gn", "n")                    # Ignacia -> Inacia
    t = re.sub(r"c(?=[ei])", "s", t)            # Cecilia / Sesilia
    t = t.replace("ç", "s").replace("z", "s")   # Souza -> Sousa
    t = re.sub(r"g(?=[ei])", "j", t)            # Geronimo -> Jeronimo
    t = t.replace("ei", "e").replace("ou", "o")  # Pereira/Perera, Souza/Soza
    t = re.sub(r"^h", "", t)                    # Hieronimo
    t = re.sub(r"(.)\1+", r"\1", t)             # Anna -> Ana, Mattos -> Matos
    t = re.sub(r"(?<=.)[ou]$", "o", t)          # final o/u
    return t


def expand(token: str) -> tuple[str, ...]:
    return ABBREV.get(token, (token,))


@dataclass
class ParsedName:
    original: str
    tokens: list[str] = field(default_factory=list)           # canonical, particles removed
    alt_tokens: list[tuple[str, ...]] = field(default_factory=list)  # alternatives per token

    @property
    def given(self) -> str:
        return self.tokens[0] if self.tokens else ""

    @property
    def single(self) -> bool:
        return len(self.tokens) <= 1


def parse(name: str) -> ParsedName:
    p = ParsedName(original=name or "")
    for raw in _raw_tokens(name):
        if raw in PARTICLES:
            continue
        alts = tuple(dict.fromkeys(canon(x) for x in expand(raw)))
        p.alt_tokens.append(alts)
        p.tokens.append(alts[0])
    return p


def _sim(a: str, b: str) -> float:
    if a == b:
        return 1.0
    if not a or not b:
        return 0.0
    if _rf_ratio:
        return _rf_ratio(a, b) / 100.0
    return SequenceMatcher(None, a, b).ratio()


def _alt_sim(a: tuple[str, ...], b: tuple[str, ...]) -> float:
    best = max(_sim(x, y) for x in a for y in b)
    # abbreviation prefix: "joaq" vs "joaquim"
    for x in a:
        for y in b:
            short, long_ = sorted((x, y), key=len)
            if len(short) >= 3 and long_.startswith(short):
                best = max(best, 0.85)
    return best


@dataclass
class NameMatch:
    score: float          # 0..1
    level: str            # exact | variant | weak | single | mismatch
    note: str = ""

    @property
    def ok(self) -> bool:
        return self.level in ("exact", "variant", "single", "weak")


def compare(a: str, b: str) -> NameMatch:
    """Compare two personal names, tolerant to abbreviations and spelling."""
    pa, pb = parse(a), parse(b)
    if not pa.tokens or not pb.tokens:
        return NameMatch(0.0, "mismatch", "empty name")
    if [canon(t) for t in _raw_tokens(a)] == [canon(t) for t in _raw_tokens(b)]:
        return NameMatch(1.0, "exact")
    if sorted(pa.tokens) == sorted(pb.tokens):
        return NameMatch(0.9, "variant", "same names in a different order")
    g = _alt_sim(pa.alt_tokens[0], pb.alt_tokens[0])
    if pa.single or pb.single:
        if g >= 0.85:
            return NameMatch(0.6, "single", "only a given name to compare")
        return NameMatch(g * 0.5, "mismatch", "given names differ")
    if g < 0.75:
        # given name may be compound: "Anna Ignacia" vs "Ignacia"
        rest_hit = any(_alt_sim(pa.alt_tokens[0], t) >= 0.85 for t in pb.alt_tokens[1:]) or \
            any(_alt_sim(pb.alt_tokens[0], t) >= 0.85 for t in pa.alt_tokens[1:])
        if not rest_hit:
            return NameMatch(g * 0.5, "mismatch", "given names differ")
        g = 0.8
    short, long_ = sorted((pa.alt_tokens[1:], pb.alt_tokens[1:]), key=len)
    total = weight = 0.0
    for tok in short:
        w = 0.35 if any(x in DEVOTIONAL for x in tok) else 1.0
        total += w * max((_alt_sim(tok, other) for other in long_), default=0.0)
        weight += w
    rest = total / weight if weight else 0.5
    missing = len(long_) - len(short)
    score = 0.45 * g + 0.55 * rest - 0.03 * max(0, missing - 1)
    if score >= 0.9:
        return NameMatch(round(score, 2), "variant", "spelling/abbreviation variant")
    if score >= 0.72:
        return NameMatch(round(score, 2), "weak", "partly matching name")
    return NameMatch(round(score, 2), "mismatch", "surnames differ")


def compare_given(a: str, b: str) -> NameMatch:
    """Given names only (baptism entries usually record just the child's given name)."""
    pa, pb = parse(a), parse(b)
    if not pa.tokens or not pb.tokens:
        return NameMatch(0.0, "mismatch", "empty name")
    g = _alt_sim(pa.alt_tokens[0], pb.alt_tokens[0])
    if g >= 0.85:
        return NameMatch(round(0.8 * g, 2), "single", "given name matches (baptismal name)")
    return NameMatch(round(g * 0.5, 2), "mismatch", "given names differ")


def best_match(name: str, candidates: list[str]) -> NameMatch:
    best = NameMatch(0.0, "mismatch", "no names")
    for c in candidates:
        m = compare(name, c)
        if m.score > best.score:
            best = m
    return best


def search_variants(name: str, limit: int = 6) -> list[str]:
    """Spellings worth trying in record searches: abbreviations, shorter forms."""
    raw = [t for t in _raw_tokens(name)]
    if not raw:
        return []
    out: list[str] = [" ".join(raw)]
    abbr = [(_REVERSE.get(t) or [t])[0] for t in raw]
    out.append(" ".join(abbr))
    core = [t for t in raw if t not in PARTICLES and t not in DEVOTIONAL]
    if len(core) >= 2:
        out.append(f"{core[0]} {core[-1]}")
        out.append(f"{core[0]} {core[1]}")
    spelled = []
    for t in raw:
        s = t
        s = s.replace("ss", "s") if "ss" in s else s
        s = re.sub(r"(?<=[aeiou])s(?=[aeiou])", "z", s)  # Sousa -> Souza
        s = s.replace("inacia", "ignacia").replace("ana", "anna") if s in ("inacia", "ana") else s
        spelled.append(s)
    out.append(" ".join(spelled))
    seen, res = set(), []
    for v in out:
        v = re.sub(r"\s+", " ", v).strip()
        if v and v not in seen:
            seen.add(v)
            res.append(v.title().replace(" Dos ", " dos ").replace(" Da ", " da ")
                       .replace(" De ", " de ").replace(" Do ", " do ").replace(" Das ", " das "))
    return res[:limit]


def ocr_tokens_contain(name: str, ocr_tokens: list[str], window: int = 7) -> tuple[bool, str]:
    """Look for a name inside OCR text: given name + one surname token nearby."""
    p = parse(name)
    if not p.tokens:
        return False, ""
    can: list[tuple[str, ...]] = []
    for t in ocr_tokens:
        raw = strip_accents(t.lower()).strip(".,;:()")
        can.append(tuple(dict.fromkeys(canon(x) for x in expand(raw))) if raw else ("",))
    for i, tok in enumerate(can):
        if _alt_sim(p.alt_tokens[0], tok) < 0.8:
            continue
        if p.single:
            return True, ocr_tokens[i]
        for j in range(i + 1, min(len(can), i + window)):
            for alts in p.alt_tokens[1:]:
                if not any(a in DEVOTIONAL for a in alts) and _alt_sim(alts, can[j]) >= 0.8:
                    return True, " ".join(ocr_tokens[i:j + 1])
    return False, ""
