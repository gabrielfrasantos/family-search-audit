"""Name normalisation and variant matching for Luso-Brazilian records.

Parish clerks abbreviated freely ("Domos Pera dos Stos" = Domingos Pereira dos Santos,
"Anna Inca" = Anna Ignacia) and spelling was not fixed (Souza/Sousa, Ignacia/Inacia,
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
    # old spellings of the same given name
    "manuel": ("manoel",), "joam": ("joao",), "filipe": ("felipe",), "phelipe": ("felipe",),
    "domos": ("domingos",), "doms": ("domingos",), "dom": ("domingos",),
    "pera": ("pereira",), "pra": ("pereira",), "perra": ("pereira",), "pr": ("pereira",),
    "inca": ("ignacia",), "igna": ("ignacia",), "ignca": ("ignacia",), "ign": ("ignacia",),
    "inaca": ("ignacia",), "ignco": ("ignacio",), "inco": ("ignacio",),
    "anto": ("antonio",), "ant": ("antonio",), "anta": ("antonia",),
    "franco": ("francisco",), "frco": ("francisco",), "fr": ("francisco",), "fran": ("francisco",),
    "frca": ("francisca",), "franca": ("francisca", "franca"),
    "joze": ("jose",), "jo": ("jose", "joao"), "joaqm": ("joaquim",), "joaqa": ("joaquina",),
    "mel": ("manoel",), "manl": ("manoel",), "mal": ("manoel",), "mnel": ("manoel",),
    "ma": ("maria",), "mar": ("maria",),
    "stos": ("santos",), "sto": ("santo",), "sta": ("santa",), "s": ("sao", "santa"),
    "roiz": ("rodrigues",), "rodz": ("rodrigues",), "rz": ("rodrigues",), "roz": ("rodrigues",),
    "glz": ("goncalves",), "gls": ("goncalves",), "gonz": ("goncalves",),
    "frz": ("fernandes",), "fernz": ("fernandes",), "fz": ("fernandes",),
    "mz": ("martins",), "mrz": ("martins",), "mns": ("martins",),
    "alz": ("alvares", "alves"), "alvz": ("alvares",), "alvs": ("alves",),
    "lopz": ("lopes",), "lz": ("lopes", "luiz"), "dias": ("dias",),
    "conceicam": ("conceicao",), "concam": ("conceicao",), "concm": ("conceicao",),
    "conceicm": ("conceicao",), "concao": ("conceicao",), "conca": ("conceicao",),
    "nasco": ("nascimento",), "nascto": ("nascimento",), "nascimto": ("nascimento",),
    "assumpcam": ("assumpcao",), "assumpm": ("assumpcao",),
    "silvra": ("silveira",), "carvo": ("carvalho",), "carvalo": ("carvalho",),
    "olivra": ("oliveira",), "olra": ("oliveira",), "teixra": ("teixeira",),
    "ferra": ("ferreira",), "ribro": ("ribeiro",), "moreyra": ("moreira",),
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
        if _k != _v and len(_k) >= 2:
            _REVERSE.setdefault(_v, []).append(_k)


def strip_accents(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c))


# Titles, ranks and connectors that are not part of the name ("Rey Alfonso VIII",
# "Comtesse Alix", "Capitão Antônio", "Henry Earl of Orkney"). Real given names that look
# like titles (Marquesa, Regina, Duarte) are deliberately left out.
TITLES = {
    "rey", "rei", "roi", "re", "king", "queen", "rainha", "reina", "konig", "konigin",
    "emperor", "empress", "imperador", "imperatriz", "kaiser", "imperatoris",
    "prince", "princess", "principe", "princesa", "infante", "infanta", "furst", "furstin",
    "dom", "don", "dona", "dna", "sir", "lady", "lord", "dame", "sire", "earl", "count",
    "countess", "comte", "comtesse", "conde", "condessa", "condesa", "duke", "duchess",
    "duque", "duquesa", "duc", "duchesse", "herzog", "herzogin", "graf", "grafin", "baron",
    "baroness", "barao", "baronesa", "senhor", "senor", "seigneur", "signore", "sieur",
    "margrave", "markgraf", "landgraf", "pfalzgraf", "viscount", "visconde", "vizconde",
    "consort", "consorte", "regent", "khagan", "khan", "gaon", "nasi", "exilarch",
    "capitao", "capitan", "alferes", "sargento", "tenente", "coronel", "major", "padre",
    "frei", "fr", "rev", "reverendo", "vigario", "mestre", "dr", "doutor",
    "of", "von", "vom", "zu", "zur", "van", "der", "den", "the", "af", "ab", "ap",
}
_ROMAN = re.compile(r"^(?:x{0,3})(?:ix|iv|v?i{0,3})$")


def _raw_tokens(name: str) -> list[str]:
    s = name or ""
    s = re.sub(r"[\"“”«»][^\"“”«»]*[\"“”«»]?", " ", s)     # quoted nicknames: "El noble"
    s = re.sub(r"\([^)]*\)", " ", s)                        # (alias)
    if s.count(",") and len(s.split(",")[0].split()) >= 2:   # "Vasco Martins da Cunha, O Velho"
        s = s.split(",")[0]
    s = strip_accents(s).lower()
    s = s.replace("ª", "a").replace("º", "o")
    # superscript endings written after a dot by the indexer: "Ant.O" = Antº, "Joz.e"
    s = re.sub(r"\b([a-z]{2,})\.([a-z]{1,2})\b", r"\1\2", s)
    s = re.sub(r"[^a-z\s.]", " ", s)
    toks = [t.strip(".") for t in s.split() if t.strip(".")]
    out = [t for t in toks if t not in TITLES and not (_ROMAN.match(t) and t not in ("", "d", "e"))]
    return out or toks


def canon(token: str) -> str:
    """Spelling-insensitive form of one token (phonetic-ish, Portuguese rules)."""
    t = token
    if t.endswith("am") and len(t) > 4:         # Conceiçam -> conceicao
        t = t[:-2] + "ao"
    t = t.replace("y", "i").replace("ph", "f").replace("th", "t")
    t = t.replace("gn", "n")                    # Ignacia -> Inacia
    t = re.sub(r"c(?=[ei])", "s", t)            # Cecilia / Sesilia
    t = t.replace("z", "s")                     # Souza -> Sousa (ç is already c here)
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


# Full given names that are never abbreviations of a longer one ("Maria" is not "Mariana").
# Iberian surnames that indexes sometimes give alone, with no given name
COMMON_SURNAMES = {"correa", "correia", "fernandes", "fernandez", "goncalves", "gonzalez", "rodrigues",
                   "rodriguez", "silva", "souza", "sousa", "santos", "pereira", "oliveira", "costa",
                   "carvalho", "almeida", "ferreira", "gomes", "gomez", "martins", "martinez", "lopes",
                   "lopez", "nunes", "dias", "alves", "ribeiro", "pinto", "garcia", "machado", "teixeira",
                   "mendes", "barbosa", "moreira", "rocha", "cardoso", "araujo", "fonseca", "vieira",
                   "soares", "azevedo", "medeiros", "freitas", "andrade", "cunha", "leal", "vargas"}

COMMON_GIVEN = {"maria", "ana", "rosa", "rita", "joao", "jose", "luis", "luiz", "pedro", "paulo",
                "bento", "ines", "isabel", "clara", "julia", "marta", "joana", "maria", "tome",
                "luzia", "lusia", "lucia", "lusia", "mariana", "manoel", "manuel", "antonio",
                "antonia", "francisco", "francisca", "joaquim", "joaquina", "domingos", "felipe",
                "filipe", "miguel", "gabriel", "vicente", "bernardo", "caetano", "ignacio",
                "inacio", "ignacia", "inacia", "teresa", "tereza", "jeronimo", "gertrudes",
                "floriana", "floriano", "custodia", "custodio", "anna", "joze", "lourenco",
                "lorenso", "angela", "angelo", "catarina", "catharina", "margarida", "barbara"}


# old and modern forms of one given name (compared in canon() form)
_SAME_GIVEN = [{"brites", "beatris", "britis"}, {"isabel", "elisabet", "elisabete", "isabela"},
               {"guilherme", "wilem", "wiliam", "gilherme"}]


def _given_one(x: str, y: str) -> float:
    if x == y:
        return 1.0
    if any(x in g and y in g for g in _SAME_GIVEN):
        return 0.95
    if not x or not y:
        return 0.0
    # Antonio/Antonia, Francisco/Francisca, Joaquim/Joaquina: different people
    if len(x) > 3 and len(y) > 3 and x[:-1] == y[:-1] and {x[-1], y[-1]} <= {"a", "o"}:
        return 0.3
    if x in ("joaquim", "joakim") and y.startswith("joaquin") or y in ("joaquim",) and x.startswith("joaquin"):
        return 0.3
    short, long_ = sorted((x, y), key=len)
    if long_.startswith(short) and len(long_) - len(short) >= 2:
        # "Joaq" -> Joaquim is an abbreviation; "Maria" -> "Mariana" is another name
        if 3 <= len(short) <= 6 and short not in COMMON_GIVEN:
            return 0.88
        return 0.4
    if short in long_ and len(long_) - len(short) >= 2:
        return 0.4
    if min(len(x), len(y)) >= 5 and not (x in COMMON_GIVEN and y in COMMON_GIVEN) and _lev1(x, y):
        return 0.9                       # one-letter slip: Amedee / Amadee, Bernardo / Bernado
    return _sim(x, y)


def _lev1(a: str, b: str) -> bool:
    """True if a and b differ by at most one insertion, deletion or substitution."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = j = diff = 0
    while i < len(a) and j < len(b):
        if a[i] != b[j]:
            diff += 1
            if diff > 1:
                return False
            if len(a) == len(b):
                i += 1
            j += 1
        else:
            i += 1
            j += 1
    return diff + (len(b) - j) + (len(a) - i) <= 1


def given_sim(a: tuple[str, ...], b: tuple[str, ...]) -> float:
    """Similarity of two GIVEN names: strict, because given names are distinct names."""
    return max(_given_one(x, y) for x in a for y in b)


@dataclass
class NameMatch:
    score: float          # 0..1
    level: str            # exact | variant | weak | single | mismatch
    note: str = ""

    @property
    def ok(self) -> bool:
        return self.level in ("exact", "variant", "single", "weak")


def _initial_sim(a: list[str], b: list[str]) -> float:
    """A surname written as its initial ('Sabasthiam F' for Sebastiam Fernandes): 0.9 when
    the letter starts the other surname, else 0 (fall back to the normal comparison)."""
    for x, y in ((a, b), (b, a)):
        if len(x) == 1 and len(x[0]) == 1 and any(t.startswith(x[0]) for t in y):
            return 0.9
    return 0.0


def compare(a: str, b: str) -> NameMatch:
    """Compare two personal names, tolerant to abbreviations and spelling."""
    pa, pb = parse(a), parse(b)
    if not pa.tokens or not pb.tokens:
        return NameMatch(0.0, "mismatch", "empty name")
    if [canon(t) for t in _raw_tokens(a)] == [canon(t) for t in _raw_tokens(b)]:
        return NameMatch(1.0, "exact")
    if sorted(pa.tokens) == sorted(pb.tokens):
        return NameMatch(0.9, "variant", "same names in a different order")
    g = given_sim(pa.alt_tokens[0], pb.alt_tokens[0])
    if g < 0.88:
        g = min(g, 0.6)      # different given names: do not let surnames rescue the match
    if pa.single or pb.single:
        if g >= 0.88:
            return NameMatch(0.6, "single", "only a given name to compare")
        return NameMatch(g * 0.5, "mismatch", "given names differ")
    if g < 0.75:
        # given name may be compound: "Anna Ignacia" vs "Ignacia"
        rest_hit = any(given_sim(pa.alt_tokens[0], t) >= 0.88 for t in pb.alt_tokens[1:2]) or \
            any(given_sim(pb.alt_tokens[0], t) >= 0.88 for t in pa.alt_tokens[1:2])
        if not rest_hit:
            return NameMatch(g * 0.5, "mismatch", "given names differ")
        g = 0.8
    short, long_ = sorted((pa.alt_tokens[1:], pb.alt_tokens[1:]), key=len)
    total = weight = 0.0
    for tok in short:
        w = 0.35 if any(x in DEVOTIONAL for x in tok) else 1.0
        total += w * max((_initial_sim(tok, other) or _alt_sim(tok, other) for other in long_),
                         default=0.0)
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
    g = given_sim(pa.alt_tokens[0], pb.alt_tokens[0])
    if g >= 0.88:
        return NameMatch(round(0.8 * g, 2), "single", "given name matches (baptismal name)")
    # baptismal name may be the second of a compound given name: "Antonia" ~ "Anna Antonia"
    for alt in (pb.alt_tokens[1:2] if pa.single else []) + (pa.alt_tokens[1:2] if pb.single else []):
        if not any(t in DEVOTIONAL for t in alt):
            g2 = given_sim(pa.alt_tokens[0] if pa.single else pb.alt_tokens[0], alt)
            if g2 >= 0.88:
                return NameMatch(0.66, "single", "matches the second given name")
    return NameMatch(round(g * 0.5, 2), "mismatch", "given names differ")


def is_complete_name(name: str) -> bool:
    """A name usable for comparison: a given name plus at least one more word.

    Index entries like '', '<Unknown>', 'Carneiro', 'de Jesus', 'dos Santos, “Brasil…”'
    (surname only) cannot confirm or contradict anything.
    """
    raw = _raw_tokens((name or "").split(",")[0].split("“")[0].split('"')[0])
    if not raw or "unknown" in raw:
        return False
    if raw[0] in PARTICLES:
        return False
    core = [t for t in raw if t not in PARTICLES]
    return len(core) >= 2


def new_words(name: str, known: list[str]) -> list[str]:
    """Full words of `name` not found (even as a variant) in any of the known names.
    Abbreviations ('Ign', 'Ca') and shorter forms add nothing worth recording."""
    have = [t for k in known for t in parse(k).alt_tokens]
    out = []
    for raw, alts in zip([t for t in _raw_tokens(name) if t not in PARTICLES], parse(name).alt_tokens):
        if len(raw) < 4 or any(x in DEVOTIONAL for x in alts):
            continue
        if not any(_alt_sim(alts, h) >= 0.85 for h in have):
            out.append(raw.capitalize())
    return out


def has_given_name(name: str) -> bool:
    """False for blank, '<Unknown>' or surname-only index entries ('de Araújo Vigra').
    A lone given name ('Luiza') is normal in baptisms and counts as having one."""
    raw = _raw_tokens((name or "").split(",")[0].split("“")[0].split('"')[0])
    if len(raw) == 1 and raw[0] in COMMON_SURNAMES:
        return False     # burial indexed just 'Correa'
    return bool(raw) and "unknown" not in raw and raw[0] not in PARTICLES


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
        if given_sim(p.alt_tokens[0], tok) < 0.88:
            continue
        if p.single:
            return True, ocr_tokens[i]
        for j in range(i + 1, min(len(can), i + window)):
            for alts in p.alt_tokens[1:]:
                if not any(a in DEVOTIONAL for a in alts) and _alt_sim(alts, can[j]) >= 0.8:
                    return True, " ".join(ocr_tokens[i:j + 1])
    return False, ""
