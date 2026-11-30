"""Convert PDFs and images, with OCR, with a backend: :mod:`nutcracker.pdf_mupdf` or :mod:`nutcracker.pdf_pdfium`."""

import functools
import hashlib
import importlib
import json
import re
from pathlib import Path

from nutcracker.exceptions import ConversionError
from nutcracker.util import IMAGES, WORD_RE, file_digest, run, words

# A text layer under this many characters counts as none.
MIN_PAGE_CHARS = 40
# A page covered by one image whose text layer is under this many characters is a scan under a stamp (an e-signature
# box, a filing number), so it is OCR'd too, and the text with more words is kept.
THIN_LAYER_CHARS = 400
# OCR output with fewer words than this is from a blank page or a photo.
MIN_OCR_WORDS = 3
# Pages larger than A3 (1191 pt) are drawings or maps, which aren't worth OCR.
DRAWING_POINTS = 1300
# Part of the OCR store's key, with the tools' versions: bump it when the resolution or the steps change.
# 1: Tesseract with the Polish model, 300 dpi greyscale, both readings when orientation detection suggests a rotation.
OCR_VERSION = 1

#: The PDF backends, by name, in the order of preference when none is chosen.
BACKENDS = {"pymupdf": "nutcracker.pdf_mupdf", "pypdfium2": "nutcracker.pdf_pdfium"}
#: The Python packages that each backend needs.
REQUIREMENTS = {"pymupdf": {"pymupdf"}, "pypdfium2": {"pypdfium2", "PIL"}}


@functools.cache
def backend(name=None):
    """
    Return a PDF backend's module, by name, or the first one installed.

    :raises ConversionError: if the named backend, or every backend, isn't installed
    """
    for candidate in [name] if name else BACKENDS:
        if candidate not in BACKENDS:
            raise ConversionError(f"Unknown PDF backend {candidate!r}: choose from {', '.join(BACKENDS)}")
        try:
            return importlib.import_module(BACKENDS[candidate])
        except ModuleNotFoundError as e:
            if e.name not in REQUIREMENTS[candidate]:
                raise
    if name:
        raise ConversionError(f"The {name} PDF backend isn't installed: pip install {name}")
    raise ConversionError("pypdfium2 or PyMuPDF is needed to convert PDFs and images: pip install pypdfium2 pillow")


def open_document(module, path):
    """Open a PDF or an image with a backend."""
    return module.open_image(path) if Path(path).suffix.lower() in IMAGES else module.open_pdf(path)


@functools.cache
def ocr_tools(module):
    """
    Return the OCR store's folder name and the tools that shape OCR output.

    The folder name is OCR_VERSION and a digest of the tools: Tesseract and Leptonica (by version), the Polish and
    orientation models (by content) and the renderer of the pages. Other versions give other text.

    The folder name must stay the same for the same tools, so that existing OCR stores remain valid.
    """
    version = run(["tesseract", "--version"]).stdout.decode().splitlines()[:2]
    tessdata = re.search(r'"(.+?)"', run(["tesseract", "--list-langs"]).stdout.decode())[1]
    models = [file_digest(Path(tessdata) / f"{lang}.traineddata") for lang in ("pol", "osd")]
    tools = {"tesseract": [line.strip() for line in version], "models": models, **module.renderer()}
    return f"v{OCR_VERSION}-{hashlib.sha256(json.dumps(tools).encode()).hexdigest()[:12]}", tools


def render_page(page, png, rotate=0):
    """Render a page at 300 dpi in greyscale (at most 6,000 pixels long, for large images), rotated clockwise."""
    page.render(png, min(300 / 72, 6000 / max(page.size)), rotate)


def rotation(png):
    """Return the clockwise rotation, in degrees, that Tesseract's orientation detection gives a rendered page."""
    osd = run(["tesseract", str(png), "-", "--psm", "0"], timeout=300).stdout.decode("utf-8", "replace")
    rotate = re.search(r"Rotate: (\d+)", osd)
    confidence = re.search(r"Orientation confidence: ([\d.]+)", osd)
    return int(rotate[1]) if rotate and confidence and float(confidence[1]) > 2 else 0


def tesseract(png, tmp):
    """Return a rendered page's text and its confidence: the sum of the confidences (0-1) of its words."""
    run(["tesseract", str(png), str(tmp / "ocr"), "-l", "pol", "txt", "tsv"], timeout=300)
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
    flags = [not rotated and struck(*box) and wordlike(word) for *box, word, _, rotated in page_words]
    if not any(flags):
        return None
    out, line, open_ = [], None, False
    for (*_, word, key, _), flag in zip(page_words, flags, strict=True):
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
