"""Convert PDFs and images, with OCR, with a backend: :mod:`nutcracker.pdf_mupdf` or :mod:`nutcracker.pdf_pdfium`."""

import functools
import hashlib
import importlib
import json
import os
import re
from pathlib import Path

from nutcracker.exceptions import ConversionError
from nutcracker.util import IMAGES, WORD_RE, file_digest, run, unavailable, words

# A text layer under this many characters counts as none.
MIN_PAGE_CHARS = 40
# A page covered by one image whose text layer is under this many characters is a scan under a stamp (an e-signature
# box, a filing number), so it is OCR'd too, and the text with more words is kept.
THIN_LAYER_CHARS = 400
# OCR output with fewer words than this is from a blank page or a photo.
MIN_OCR_WORDS = 3
# Pages larger than A3 (1191 pt) are drawings or maps, which aren't worth OCR.
DRAWING_POINTS = 1300
# A word box taller than this many times its font size isn't checked for strikes. In Polish tender documents, word
# boxes are 0.9 to 1.5 times their font size, and lines that cross taller boxes aren't strikes.
TALL_WORD = 1.5
# Or, without a font size, than this many times the page's median word height, which headings make vary more.
TALL_WORD_MEDIAN = 3
# Part of the OCR store's key, with the tools' versions: bump it when the resolution or the steps change.
# 1: Tesseract with the Polish model, 300 dpi greyscale, both readings when orientation detection suggests a rotation.
OCR_VERSION = 1

#: The PDF backends, by name. pypdfium2 is the default; PyMuPDF must be chosen.
BACKENDS = {"pypdfium2": "nutcracker.pdf_pdfium", "pymupdf": "nutcracker.pdf_mupdf"}
#: The Python packages that each backend needs, and how to install them.
REQUIREMENTS = {
    "pypdfium2": ({"pypdfium2", "PIL"}, "pip install pypdfium2 pillow"),
    "pymupdf": ({"pymupdf"}, "pip install opencontracting-nutcracker[pymupdf]"),
}


@functools.cache
def backend(name=None):
    """
    Return a PDF backend's module, by name (default: pypdfium2).

    :raises ConversionError: if the backend is unknown or isn't installed
    """
    name = name or "pypdfium2"
    if name not in BACKENDS:
        raise ConversionError(f"Unknown PDF backend {name!r}: choose from {', '.join(BACKENDS)}")
    try:
        return importlib.import_module(BACKENDS[name])
    except ModuleNotFoundError as e:
        packages, command = REQUIREMENTS[name]
        if e.name not in packages:
            raise
        raise unavailable(f"The {name} PDF backend isn't installed: {command}") from e


def pdf_text(source, max_pages=None, pdf_backend=None):
    """
    Return the text layer of each of a PDF's pages, without OCR or the markers that :func:`nutcracker.render` adds.

    :param source: the PDF's path or bytes
    :param max_pages: the number of pages to read (default: all)
    :param pdf_backend: the PDF backend's name (default: pypdfium2)
    :raises ConversionError: if the PDF can't be read, or the backend isn't installed
    """
    module = backend(pdf_backend)
    try:
        with module.open_pdf(source) as doc:
            count = len(doc) if max_pages is None else min(len(doc), max_pages)
            return [doc[i].text() for i in range(count)]
    except module.ERRORS as e:
        raise ConversionError(f"{type(e).__name__}: {e}") from e


def open_document(module, path):
    """Open a PDF or an image with a backend."""
    return module.open_image(path) if Path(path).suffix.lower() in IMAGES else module.open_pdf(path)


# Tesseract built with OpenMP (like Debian's and Ubuntu's) runs threads that compete with parallel OCR processes.
TESSERACT_ENV = {**os.environ, "OMP_THREAD_LIMIT": os.environ.get("OMP_THREAD_LIMIT", "1")}

#: Tesseract's models that OCR needs: Polish, and orientation detection.
MODELS = ("pol", "osd")


def tessdata():
    """Return the folder that Tesseract reads its models from."""
    return Path(re.search(r'"(.+?)"', run(["tesseract", "--list-langs"]).stdout.decode())[1])


def missing_models(folder):
    """Return the models in MODELS that a Tesseract folder lacks."""
    return [lang for lang in MODELS if not (folder / f"{lang}.traineddata").is_file()]


def require_models():
    """Raise :class:`~nutcracker.exceptions.UnavailableError` if Tesseract or its models aren't installed."""
    folder = tessdata()
    if missing := missing_models(folder):
        raise unavailable(f"Tesseract has no {' or '.join(missing)} model in {folder} (see nutcracker --check)")


@functools.cache
def ocr_tools(module):
    """
    Return the OCR store's folder name and the tools that shape OCR output.

    The folder name is OCR_VERSION and a digest of the tools: Tesseract and Leptonica (by version), the Polish and
    orientation models (by content) and the renderer of the pages. Other versions give other text.

    The folder name must stay the same for the same tools, so that existing OCR stores remain valid.
    """
    version = run(["tesseract", "--version"]).stdout.decode().splitlines()[:2]
    folder = tessdata()
    models = [file_digest(folder / f"{lang}.traineddata") for lang in MODELS]
    tools = {"tesseract": [line.strip() for line in version], "models": models, **module.renderer()}
    return f"v{OCR_VERSION}-{hashlib.sha256(json.dumps(tools).encode()).hexdigest()[:12]}", tools


def render_page(page, png, rotate=0):
    """Render a page at 300 dpi in greyscale (at most 6,000 pixels long, for large images), rotated clockwise."""
    page.render(png, min(300 / 72, 6000 / max(page.size)), rotate)


def rotation(png):
    """Return the clockwise rotation, in degrees, that Tesseract's orientation detection gives a rendered page."""
    result = run(["tesseract", str(png), "-", "--psm", "0"], timeout=300, env=TESSERACT_ENV)
    osd = result.stdout.decode("utf-8", "replace")
    rotate = re.search(r"Rotate: (\d+)", osd)
    confidence = re.search(r"Orientation confidence: ([\d.]+)", osd)
    return int(rotate[1]) if rotate and confidence and float(confidence[1]) > 2 else 0


def tesseract(png, tmp):
    """Return a rendered page's text and its confidence: the sum of the confidences (0-1) of its words."""
    # Variables, not the txt and tsv config files, which a TESSDATA_PREFIX folder might lack.
    outputs = ["-c", "tessedit_create_txt=1", "-c", "tessedit_create_tsv=1"]
    result = run(["tesseract", str(png), str(tmp / "ocr"), "-l", "pol", *outputs], timeout=300, env=TESSERACT_ENV)
    if result.returncode:
        raise ConversionError(f"Tesseract: {result.stderr.decode('utf-8', 'replace')[:200]}")
    confidence = 0.0
    for line in (tmp / "ocr.tsv").read_text(encoding="utf-8", errors="replace").splitlines()[1:]:
        fields = line.split("\t")
        if len(fields) == 12 and float(fields[10]) > 0 and WORD_RE.search(fields[11]):
            confidence += float(fields[10]) / 100
    return (tmp / "ocr.txt").read_text(encoding="utf-8", errors="replace"), confidence


def ocr_page(page, tmp):
    """Return the OCR text of a page."""
    png = tmp / "page.png"
    render_page(page, png)
    text, confidence = tesseract(png, tmp)
    # Tesseract reads a rotated page as garbage (7 of 60 sampled pages without a text layer were rotated), but its
    # orientation detection also turns upright pages, so the reading Tesseract is more confident of is kept.
    if rotate := rotation(png):
        render_page(page, png, rotate)
        rotated, rotated_confidence = tesseract(png, tmp)
        if rotated_confidence > confidence:
            text = rotated
    return text


def ocr_pages(module, path, indexes, tmp):
    """Return ``{page index: OCR text}`` for pages of a PDF or image."""
    require_models()
    with open_document(module, path) as doc:
        return {i: ocr_page(doc[i], tmp) for i in indexes}


def wordlike(word):
    """Return whether a word can be struck through: not punctuation, a formula (with fraction bars) or a footer."""
    if word == "Page" or not any(ch.isalnum() for ch in word):
        return False
    # Mathematical alphanumerics, and the asterisk operator, summation and square root.
    return not any(0x1D400 <= ord(ch) <= 0x1D7FF or ord(ch) in {0x2217, 0x2211, 0x221A} for ch in word)


def struck_text(page):
    """Return the page's text with struck-through words wrapped in "[skreślono: …]", or None if none are struck."""
    if max(page.size) > DRAWING_POINTS or not (lines := page.strike_lines()):
        return None

    # A strike crosses the middle of a word; an underline sits below it.
    def struck(x0, y0, x1, y1):
        h = y1 - y0
        return any(
            y0 + 0.3 * h <= y <= y1 - 0.25 * h and min(x1, lx1) - max(x0, lx0) >= 0.6 * (x1 - x0)
            for lx0, lx1, y in lines
        )

    page_words = page.words()
    # A word box much taller than its font size is wrong (PyMuPDF gives some fonts' words boxes 5 lines tall), so a
    # line crossing it can't be told from a strike. A large heading's box is as tall as its font size. Without a font
    # size (PyMuPDF's wrong boxes are outside their spans), the page's median word height stands in.
    heights = sorted(y1 - y0 for _, y0, _, y1, *_ in page_words)
    median = heights[len(heights) // 2] if heights else 0
    flags = [
        not rotated
        and y1 - y0 <= (TALL_WORD * size if size else TALL_WORD_MEDIAN * median)
        and struck(x0, y0, x1, y1)
        and wordlike(word)
        for x0, y0, x1, y1, word, _, rotated, size in page_words
    ]
    if not any(flags):
        return None
    out, line, open_ = [], None, False
    for (*_, word, key, _, _), flag in zip(page_words, flags, strict=True):
        if line is not None and key != line:
            out.append("\n\n" if key[0] != line[0] else "\n")
        elif line is not None:
            out.append(" ")
        if flag and not open_:
            out.append("[skreślono: ")
        elif not flag and open_:
            out[-1:] = ["]", out[-1]]
        out.append(word)
        open_, line = flag, key
    return "".join(out) + ("]" if open_ else "") + "\n"


def convert_pdf(module, path, tmp, ocr_texts):
    """Convert a PDF with a backend, OCR'ing pages without a text layer with ``ocr_texts``, unless it's ``None``."""
    with module.open_pdf(path) as pdf:
        pages = [pdf[i] for i in range(len(pdf))]
        layers = [page.text() for page in pages]
        big = [max(page.size) > DRAWING_POINTS for page in pages]
        # Every page without a text layer up to A3 is OCR'd, with no budget and no skip test: most such pages are scans
        # holding text, and tests for blanks and drawings also skipped faint scans and text drawn as outlines.
        wanted = [
            i
            for i, (text, page) in enumerate(zip(layers, pages, strict=True))
            if ocr_texts
            and not big[i]
            and (
                len(text.strip()) < MIN_PAGE_CHARS
                or (len(text.strip()) < THIN_LAYER_CHARS and page.covered_by_image())
            )
        ]
        ocr = ocr_texts(path, pdf, wanted, tmp) if ocr_texts else {}
        texts, flags = [], []
        for i, (layer, page) in enumerate(zip(layers, pages, strict=True)):
            text, flag = layer, ""
            if i in ocr and words(ocr[i]) >= MIN_OCR_WORDS and words(ocr[i]) > words(layer):
                text, flag = ocr[i], "ocr"
            elif len(layer.strip()) < MIN_PAGE_CHARS:
                flag = "drawing" if big[i] else "no text"
            else:
                text = struck_text(page) or layer
            texts.append(text)
            flags.append(flag)
    return texts, flags


def convert_image(module, path, tmp, ocr_texts):
    """Convert an image with a backend and ``ocr_texts``, unless it's ``None``."""
    with module.open_image(path) as doc:
        ocr = ocr_texts(path, doc, list(range(len(doc))), tmp) if ocr_texts else {}
        texts = [ocr.get(i, "") for i in range(len(doc))]
    return (
        [text if words(text) >= MIN_OCR_WORDS else "" for text in texts],
        ["ocr" if words(text) >= MIN_OCR_WORDS else "no text" for text in texts],
    )
