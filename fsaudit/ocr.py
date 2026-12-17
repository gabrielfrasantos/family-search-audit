"""Download record images and run OCR to cross-check names and years.

Important limits:
- 18th/19th-century parish books are handwritten. General OCR engines (Tesseract,
  EasyOCR) are trained mostly on print, so on manuscripts they often return noise.
  The module measures that and reports the page as NOT READABLE instead of guessing.
- 20th-century civil records, printed forms and typed certificates usually OCR well.
- Images that FamilySearch restricts (Image Restricted) cannot be downloaded.
"""
from __future__ import annotations

import functools
import io
import json
import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from . import names as nm
from .dates import written_years

DZ_HOSTS = ("https://www.familysearch.org", "https://sg30p0.familysearch.org")
DZ_PATH = "/service/records/storage/deepzoomcloud/dz/v1/{ark}/"


@dataclass
class OcrResult:
    image_ark: str
    status: str = "skipped"       # readable | partial | unreadable | restricted | error | skipped
    engine: str = ""
    mean_conf: float = 0.0
    good_words: int = 0
    names_found: dict[str, str] = field(default_factory=dict)
    names_missing: list[str] = field(default_factory=list)
    years: list[int] = field(default_factory=list)
    excerpt: str = ""
    image_path: str = ""
    message: str = ""
    from_saved: bool = False      # reused a page already read (no download, no OCR)

    @property
    def readable(self) -> bool:
        return self.status in ("readable", "partial")


def available_engines() -> dict[str, str]:
    """Installed OCR engines (checked once per run: the check starts a subprocess)."""
    return dict(_engines())


@functools.lru_cache(maxsize=1)
def _engines() -> tuple[tuple[str, str], ...]:
    out = {}
    try:
        import pytesseract  # type: ignore
        langs = pytesseract.get_languages(config="")
        out["tesseract"] = "+".join(l for l in ("por", "lat", "eng") if l in langs) or "eng"
    except Exception:
        pass
    try:
        import easyocr  # type: ignore  # noqa: F401
        out["easyocr"] = "pt"
    except Exception:
        pass
    return tuple(out.items())


def download_image(client, image_ark: str, target_width: int = 2600,
                   out_dir: Path = Path("images")) -> tuple[object | None, str]:
    """Stitch Deep Zoom tiles into one PIL image. Returns (image, message)."""
    try:
        from PIL import Image
    except ImportError:
        return None, "Pillow not installed (pip install pillow)"
    out_dir.mkdir(parents=True, exist_ok=True)
    safe = image_ark.replace(":", "_")
    path = out_dir / f"{safe}.jpg"
    if path.exists():
        return Image.open(path), "cached"
    xml = None
    host_used = None
    for host in DZ_HOSTS:
        xml = client.get_text(host + DZ_PATH.format(ark=image_ark) + "image.xml")
        if xml and "<Image" in xml:
            host_used = host
            break
    if not xml or not host_used:
        return None, "restricted or unavailable (FamilySearch did not serve the image)"
    root = ET.fromstring(xml)
    ns = {"d": root.tag.split("}")[0].strip("{")} if "}" in root.tag else {}
    size = root.find("d:Size", ns) if ns else root.find("Size")
    if size is None:
        return None, "unexpected image description (no size)"
    W, H = int(size.get("Width", 0)), int(size.get("Height", 0))
    ts, ov = int(root.get("TileSize", 256)), int(root.get("Overlap", 1))
    fmt = root.get("Format", "jpg")
    max_level = math.ceil(math.log2(max(W, H)))
    level = max_level
    while level > 8 and math.ceil(W / 2 ** (max_level - level)) > target_width:
        level -= 1
    w = math.ceil(W / 2 ** (max_level - level))
    h = math.ceil(H / 2 ** (max_level - level))
    canvas = Image.new("RGB", (w, h), "white")
    cols, rows = math.ceil(w / ts), math.ceil(h / ts)
    missing = 0
    for c in range(cols):
        for r in range(rows):
            data = None
            for host in (host_used,) + tuple(x for x in DZ_HOSTS if x != host_used):
                url = host + DZ_PATH.format(ark=image_ark) + f"image_files/{level}/{c}_{r}.{fmt}"
                data = client.get_bytes(url)
                if data:
                    break
            if not data:
                missing += 1
                continue
            tile = Image.open(io.BytesIO(data))
            canvas.paste(tile, (c * ts - (ov if c else 0), r * ts - (ov if r else 0)))
    if missing == cols * rows:
        return None, "restricted or unavailable (no tiles served)"
    canvas.save(path, quality=90)
    msg = f"{w}x{h}px" + (f", {missing} tiles missing" if missing else "")
    return canvas, msg


def _preprocess(img):
    from PIL import ImageFilter, ImageOps
    g = ImageOps.grayscale(img)
    g = ImageOps.autocontrast(g, cutoff=1)
    g = g.filter(ImageFilter.MedianFilter(3))
    return g


def run_ocr(img, engine: str, lang: str) -> tuple[list[tuple[str, float]], str]:
    """Return [(word, confidence 0-100)], full text."""
    if engine == "tesseract":
        import pytesseract  # type: ignore
        g = _preprocess(img)
        data = pytesseract.image_to_data(g, lang=lang, config="--psm 3",
                                         output_type=pytesseract.Output.DICT)
        words = [(w, float(c)) for w, c in zip(data["text"], data["conf"]) if w.strip() and float(c) >= 0]
        return words, " ".join(w for w, _ in words)
    if engine == "easyocr":
        import numpy as np  # type: ignore
        reader = _easy_reader(lang)
        res = reader.readtext(np.array(img.convert("RGB")), detail=1, paragraph=False)
        words = []
        for _box, text, conf in res:
            for w in text.split():
                words.append((w, float(conf) * 100))
        return words, " ".join(w for w, _ in words)
    raise ValueError(engine)


_READERS: dict = {}


def _easy_reader(lang: str):
    if lang not in _READERS:
        import easyocr  # type: ignore
        _READERS[lang] = easyocr.Reader([lang, "en"], gpu=False, verbose=False)
    return _READERS[lang]


def assess(words: list[tuple[str, float]]) -> tuple[str, float, int]:
    real = [(w, c) for w, c in words if re.fullmatch(r"[A-Za-zÀ-ÿ]{3,}[.,;:]?", w)]
    good = [w for w, c in real if c >= 60]
    mean = sum(c for _, c in real) / len(real) if real else 0.0
    if len(good) >= 40 and mean >= 60:
        return "readable", mean, len(good)
    if len(good) >= 15 and mean >= 40:
        return "partial", mean, len(good)
    return "unreadable", mean, len(good)


def _resolve_engine(engine: str) -> tuple[str, dict[str, str], str]:
    """(engine to use, available engines, error message or "")."""
    engines = available_engines()
    if not engines:
        return "", engines, ("no OCR engine installed (see README: Tesseract + pytesseract, "
                             "or easyocr)")
    if engine == "auto":
        engine = "tesseract" if "tesseract" in engines else "easyocr"
    if engine not in engines:
        return engine, engines, f"OCR engine '{engine}' not installed"
    return engine, engines, ""


def _saved_path(out_dir: Path, image_ark: str, engine: str, width: int) -> Path:
    return out_dir / f"{image_ark.replace(':', '_')}.ocr-{engine}-{width}.json"


def ocr_saved(image_ark: str, engine: str = "auto", target_width: int = 2600,
              out_dir: Path = Path("images")) -> bool:
    """True when this image was already read with these settings (reusing it costs nothing)."""
    eng, _, err = _resolve_engine(engine)
    return not err and _saved_path(out_dir, image_ark, eng, target_width).exists()


def ocr_image(client, image_ark: str, expected_names: list[str], engine: str = "auto",
              target_width: int = 2600, out_dir: Path = Path("images")) -> OcrResult:
    """OCR one record image and look for the expected names on it.

    The words read are saved next to the image, so the same page met again (in another
    family group of a tree run, or for another relative) is not downloaded or read again:
    only the name search, which depends on who is expected, is redone."""
    res = OcrResult(image_ark=image_ark)
    engine, engines, err = _resolve_engine(engine)
    if err:
        res.status, res.message = "skipped", err
        return res
    saved = _saved_path(out_dir, image_ark, engine, target_width)
    words = None
    if saved.exists():
        try:
            d = json.loads(saved.read_text(encoding="utf-8"))
            words, text, msg = [(w, float(c)) for w, c in d["words"]], d["text"], d.get("msg", "")
            res.image_path, res.from_saved = d.get("image_path", ""), True
        except (OSError, ValueError, KeyError, TypeError):
            words = None
    if words is None:
        img, msg = download_image(client, image_ark, target_width, out_dir)
        if img is None:
            res.status, res.message = "restricted", msg
            return res
        res.image_path = str(out_dir / f"{image_ark.replace(':', '_')}.jpg")
        try:
            words, text = run_ocr(img, engine, engines[engine])
        except Exception as e:  # pragma: no cover
            res.status, res.message = "error", f"OCR failed: {e}"
            return res
        saved.parent.mkdir(parents=True, exist_ok=True)
        tmp = saved.with_suffix(".tmp")
        tmp.write_text(json.dumps({"words": words, "text": text, "msg": msg,
                                   "image_path": res.image_path}), encoding="utf-8")
        tmp.replace(saved)
    res.engine = engine
    res.status, res.mean_conf, res.good_words = assess(words)
    tokens = [w for w, c in words if c >= 30]
    for name in dict.fromkeys(n for n in expected_names if n):
        found, snippet = nm.ocr_tokens_contain(name, tokens)
        if found:
            res.names_found[name] = snippet
        else:
            res.names_missing.append(name)
    years = [int(y) for y in re.findall(r"\b(1[5-9]\d\d)\b", text)] + written_years(text)
    res.years = sorted(set(years))
    res.excerpt = re.sub(r"\s+", " ", text)[:400]
    if res.status == "unreadable":
        res.message = ("NOT READABLE by OCR (handwriting or poor image). Read it manually: "
                       f"https://www.familysearch.org/ark:/61903/{image_ark}")
    else:
        res.message = msg
    return res
