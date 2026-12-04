"""OCR pipeline: Deep Zoom stitching + Tesseract on a synthetic page."""
import io
import math

import pytest

from fsaudit import ocr

from .fake import FakeClient

PIL = pytest.importorskip("PIL")
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

TEXT = [
    "Aos vinte e seis de Setembro de mil oitocentos e dois anos na capela",
    "de Santa Anna do Garambeo filial desta Matriz de Tiradentes baptizei",
    "a Anna inocente filha legitima de Bento Ferreira Moreira e de",
    "Gertrudes Ignacia Silveira foi padrinho Manoel Rodrigues dos Santos de que",
    "mandei fazer este assento que assigno o vigario 1802",
]


def _page() -> Image.Image:
    img = Image.new("RGB", (1500, 520), "white")
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 34)
    except OSError:
        font = ImageFont.load_default()
    for i, line in enumerate(TEXT):
        d.text((40, 40 + i * 90), line, fill="black", font=font)
    return img


def _deepzoom(client: FakeClient, ark: str, img: Image.Image, ts=256, ov=1):
    W, H = img.size
    max_level = math.ceil(math.log2(max(W, H)))
    client.texts[f"{ark}/image.xml"] = (
        '<?xml version="1.0"?><Image TileSize="%d" Overlap="%d" Format="png" '
        'xmlns="http://schemas.microsoft.com/deepzoom/2009"><Size Width="%d" Height="%d"/></Image>'
        % (ts, ov, W, H))
    for c in range(math.ceil(W / ts)):
        for r in range(math.ceil(H / ts)):
            box = (c * ts - (ov if c else 0), r * ts - (ov if r else 0),
                   min(W, (c + 1) * ts + ov), min(H, (r + 1) * ts + ov))
            b = io.BytesIO()
            img.crop(box).save(b, "PNG")
            client.blobs[f"{ark}/image_files/{max_level}/{c}_{r}.png"] = b.getvalue()


def test_stitch(tmp_path):
    c = FakeClient()
    page = _page()
    _deepzoom(c, "3:1:TEST-0001", page)
    img, msg = ocr.download_image(c, "3:1:TEST-0001", 2600, tmp_path)
    assert img is not None and img.size == page.size, msg


def test_restricted(tmp_path):
    img, msg = ocr.download_image(FakeClient(), "3:1:NOPE", 2600, tmp_path)
    assert img is None and "restricted" in msg


@pytest.mark.skipif("tesseract" not in ocr.available_engines(), reason="tesseract not installed")
def test_ocr_reads_names(tmp_path):
    c = FakeClient()
    _deepzoom(c, "3:1:TEST-0002", _page())
    res = ocr.ocr_image(c, "3:1:TEST-0002", ["Bento Ferreira Moreira", "Gertrudes Ignacia Silveira",
                                             "Joaquim Barbosa Lima"], out_dir=tmp_path)
    assert res.status in ("readable", "partial"), res
    assert "Bento Ferreira Moreira" in res.names_found
    assert "Joaquim Barbosa Lima" in res.names_missing
    assert 1802 in res.years


@pytest.mark.skipif("tesseract" not in ocr.available_engines(), reason="tesseract not installed")
def test_noise_is_unreadable(tmp_path):
    import random
    random.seed(1)
    img = Image.new("L", (1200, 800), 255)
    d = ImageDraw.Draw(img)
    for _ in range(4000):   # scribbles, like faded handwriting
        x, y = random.randint(0, 1199), random.randint(0, 799)
        d.line((x, y, x + random.randint(-15, 15), y + random.randint(-6, 6)), fill=random.randint(0, 120))
    c = FakeClient()
    _deepzoom(c, "3:1:TEST-0003", img.convert("RGB"))
    res = ocr.ocr_image(c, "3:1:TEST-0003", ["Bento Ferreira Moreira"], out_dir=tmp_path)
    assert res.status == "unreadable"
    assert "NOT READABLE" in res.message


@pytest.mark.skipif("tesseract" not in ocr.available_engines(), reason="tesseract not installed")
def test_page_read_once_names_checked_per_person(tmp_path):
    c = FakeClient()
    _deepzoom(c, "3:1:TEST-0004", _page())
    first = ocr.ocr_image(c, "3:1:TEST-0004", ["Bento Ferreira Moreira"], out_dir=tmp_path)
    c.texts.clear()
    c.blobs.clear()                     # the page can no longer be downloaded...
    again = ocr.ocr_image(c, "3:1:TEST-0004", ["Gertrudes Ignacia Silveira", "Joaquim Barbosa Lima"],
                          out_dir=tmp_path)
    assert not first.from_saved and again.from_saved          # ...so it was not read again
    assert "Gertrudes Ignacia Silveira" in again.names_found          # names checked for the new person
    assert "Joaquim Barbosa Lima" in again.names_missing
    assert again.status == first.status and again.years == first.years


def test_tree_run_reads_each_image_once(tmp_path, monkeypatch):
    """The baptism image is attached to the child and both parents, who appear in several
    family groups of a tree run: it must be OCRed once, not once per family."""
    from pathlib import Path

    from fsaudit.audit import Options
    from fsaudit.tree import TreeOptions, run_tree_audit

    from .fake import domingos_family

    reads = []
    words = [(w, 90.0) for w in ("filha legitima de Bento Ferreira Moreira e de Anna "
                                 "Ignacia Silveira " * 6).split()]
    monkeypatch.setattr(ocr, "available_engines", lambda: {"tesseract": "por"})
    monkeypatch.setattr(ocr, "download_image", lambda *a, **k: (object(), "stub"))
    monkeypatch.setattr(ocr, "run_ocr", lambda img, e, l: (reads.append(1), (words, " ".join(w for w, _ in words)))[1])
    opt = Options(hints=False, ocr=True, image_dir=Path(tmp_path) / "images")
    tr = run_tree_audit(domingos_family(), "DEMO-011", opt, TreeOptions(to_gen=2), tmp_path,
                        log=lambda m: None)
    assert len(tr.summaries) == 3 and not tr.failed
    arks = {"3:1:DMIM-0001-001", "3:1:DMIM-0001-002", "3:1:WRNG-IMG"}   # images in the family
    assert len(reads) == len(arks)        # each read once, though met in 3 family groups
