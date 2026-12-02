"""Pages of PDFs and images, with pypdfium2 (BSD-3-Clause and Apache-2.0) and Pillow, with y down as in PyMuPDF."""

import ctypes
import importlib.metadata
import itertools
import math
import re

import PIL.Image
import pypdfium2
from pypdfium2 import raw

from nutcracker.util import words as count_words

NAME = "pypdfium2"
# The errors from reading a file that's missing or isn't a PDF.
ERRORS = (pypdfium2.PdfiumError, OSError)
# Images without a resolution are sized at 96 dpi, as by PyMuPDF.
DEFAULT_DPI = 96
# Structure elements whose text ends a line.
BLOCKS = {"P", "H", "H1", "H2", "H3", "H4", "H5", "H6", "LI", "Lbl", "LBody", "TD", "TH", "Caption", "Title"}
DOTS = re.compile(r"(\.{3,})")
# A surrogate without its pair, which UTF-8 can't encode.
SURROGATE = re.compile("[\ud800-\udfff]")


def version():
    """Return the versions of pypdfium2 and PDFium, for cache keys."""
    return f"{importlib.metadata.version('pypdfium2')} (PDFium {pypdfium2.PDFIUM_INFO})"


def renderer():
    """Return the version of the renderer, for the OCR store's key."""
    return {"pdfium": str(pypdfium2.PDFIUM_INFO)}


class Document:
    """A PDF, from its path or bytes, whose pages are :class:`Page`."""

    def __init__(self, path):
        self._pdf = pypdfium2.PdfDocument(path)
        # Without a form environment, PDFium doesn't draw form fields, like signature boxes.
        self._pdf.init_forms()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self._pdf.close()

    def __len__(self):
        return len(self._pdf)

    def __getitem__(self, index):
        return Page(self._pdf, index)


open_pdf = Document


def _apply(matrices, x, y):
    for m in reversed(matrices):
        a, b, c, d, e, f = m.get()
        x, y = a * x + c * y + e, b * x + d * y + f
    return x, y


def _utf16(function, *args):
    size = function(*args, None, 0)
    if size <= 2:  # an empty string's terminator
        return ""
    buffer = (ctypes.c_ushort * (size // 2))()
    function(*args, buffer, size)
    return bytes(buffer).decode("utf-16-le", "replace").rstrip("\x00")


def _has_text_annotation(page):
    """Return whether a page has an annotation whose appearance can show text: a form field, free text or a stamp."""
    for i in range(raw.FPDFPage_GetAnnotCount(page.raw)):
        annot = raw.FPDFPage_GetAnnot(page.raw, i)
        subtype = raw.FPDFAnnot_GetSubtype(annot)
        raw.FPDFPage_CloseAnnot(annot)
        if subtype in {raw.FPDF_ANNOT_WIDGET, raw.FPDF_ANNOT_FREETEXT, raw.FPDF_ANNOT_STAMP}:
            return True
    return False


class Page:
    """A page, with what :mod:`nutcracker.pdf` needs of it."""

    def __init__(self, pdf, index):
        self._page = pdf[index]
        self._lines = None
        # Annotations' appearances, like an e-signature's "Dokument podpisany przez …", are drawn but aren't in the
        # page's text, unless flattened into its content. Their borders would then cross their text, so the strike
        # lines are found first. The flattened page must be loaded again.
        if _has_text_annotation(self._page):
            self._lines = self.strike_lines()
            raw.FPDFPage_Flatten(self._page.raw, raw.FLAT_NORMALDISPLAY)
            self._page.close()
            self._page = pdf[index]

    @property
    def size(self):
        """Return the page's width and height, in points."""
        return self._page.get_size()

    def text(self):
        """Return the page's text layer, followed by its tagged ActualText if that has twice as many words."""
        textpage = self._page.get_textpage()
        # Text off the page is left out, as by PyMuPDF. PDFium ends lines with \r\n, and marks a hyphen that breaks a
        # word across lines as U+FFFE in text (U+0002 by character), joining the halves.
        text = textpage.get_text_bounded().replace("\r\n", "\n").replace("\r", "\n")
        text = text.replace("\ufffe", "-\n").replace("\x02", "-\n")
        textpage.close()
        # Some PDFs (e.g. from Word) draw text as images and keep it only as ActualText in the structure tree. Their
        # text layer still has untagged text, like headers and footers.
        actual = self._actual_text()
        if actual and count_words(actual) > 2 * count_words(text):
            text = f"{text.rstrip()}\n{actual}"
        # Lines end with a line break, as in PyMuPDF's text.
        return text if not text or text.endswith("\n") else f"{text}\n"

    def _actual_text(self):
        tree = raw.FPDF_StructTree_GetForPage(self._page.raw)
        if not tree:
            return ""
        parts = []

        def walk(element):
            if actual := _utf16(raw.FPDF_StructElement_GetActualText, element):
                parts.append(actual)
                return
            for i in range(raw.FPDF_StructElement_CountChildren(element)):
                if child := raw.FPDF_StructElement_GetChildAtIndex(element, i):
                    walk(child)
            if _utf16(raw.FPDF_StructElement_GetType, element) in BLOCKS:
                parts.append("\n")

        for i in range(raw.FPDF_StructTree_CountChildren(tree)):
            if element := raw.FPDF_StructTree_GetChildAtIndex(tree, i):
                walk(element)
        raw.FPDF_StructTree_Close(tree)
        return re.sub(r"\n\s*\n+", "\n", "".join(parts)).strip()

    def words(self):
        """Return (x0, y0, x1, y1, word, (0, line), rotated, font size) for each word, with y down."""
        _, height = self.size
        textpage = self._page.get_textpage()
        out, current, line = [], [], 0

        def flush():
            if current:
                # Dot leaders are words of their own, as by PyMuPDF.
                start = 0
                for part in DOTS.split("".join(c[0] for c in current)):
                    chars = current[start : start + len(part)]
                    start += len(part)
                    if chars:
                        out.append(
                            (
                                min(c[1] for c in chars),
                                min(c[3] for c in chars),
                                max(c[2] for c in chars),
                                max(c[4] for c in chars),
                                SURROGATE.sub("�", part),
                                (0, line),
                                any(c[5] for c in chars),
                                max(c[6] for c in chars),
                            )
                        )
                current.clear()

        for i in range(textpage.count_chars()):
            ch = chr(raw.FPDFText_GetUnicode(textpage.raw, i))
            # PDFium gives UTF-16 code units: a character outside the BMP is a high surrogate, then a low one.
            if "\udc00" <= ch <= "\udfff" and current and "\ud800" <= current[-1][0] <= "\udbff":
                high = current.pop()
                ch = (high[0] + ch).encode("utf-16-le", "surrogatepass").decode("utf-16-le")
            else:
                high = None
            if ch in "\r\n":
                flush()
                line += ch == "\n"
                continue
            if ch.isspace() or ch == "\x00":
                flush()
                continue
            box = raw.FS_RECTF()
            # The loose box spans the font's height, like PyMuPDF's word boxes; the tight box spans the glyph's.
            raw.FPDFText_GetLooseCharBox(textpage.raw, i, box)
            angle = raw.FPDFText_GetCharAngle(textpage.raw, i)
            rotated = angle >= 0 and abs(math.sin(angle)) > 0.1
            # The font size is before scaling, which some PDFs use to size text (size 1, scaled by 5).
            matrix = raw.FS_MATRIX()
            raw.FPDFText_GetMatrix(textpage.raw, i, matrix)
            size = raw.FPDFText_GetFontSize(textpage.raw, i) * math.hypot(matrix.c, matrix.d)
            char = (
                "-" if ch == "\x02" else ch,
                box.left,
                box.right,
                height - box.top,
                height - box.bottom,
                rotated,
                size,
            )
            if high:
                char = (
                    ch,
                    min(high[1], char[1]),
                    max(high[2], char[2]),
                    min(high[3], char[3]),
                    max(high[4], char[4]),
                    *char[5:],
                )
            current.append(char)
            # PDFium marks a hyphen that breaks a word across lines as U+0002, and joins the halves.
            if ch == "\x02":
                flush()
                line += 1
        flush()
        textpage.close()
        return out

    def _objects(self, kind):
        """Yield (object, enclosing forms' matrices) for page objects of a type, in forms too."""
        stack = []
        for obj in self._page.get_objects(max_depth=15):
            del stack[obj.level :]
            if obj.type == kind:
                yield obj, list(stack)
            if obj.type == raw.FPDF_PAGEOBJ_FORM:
                stack.append(obj.get_matrix())

    def strike_lines(self):
        """Return (x0, x1, y) of each horizontal line or hairline drawn, and of each strike-out annotation."""
        if self._lines is not None:
            return self._lines
        _, height = self.size
        lines = []
        x, y = ctypes.c_float(), ctypes.c_float()
        for obj, forms in self._objects(raw.FPDF_PAGEOBJ_PATH):
            chain = [*forms, obj.get_matrix()]
            points = []
            for i in range(raw.FPDFPath_CountSegments(obj.raw)):
                segment = raw.FPDFPath_GetPathSegment(obj.raw, i)
                raw.FPDFPathSegment_GetPoint(segment, x, y)
                px, py = _apply(chain, x.value, y.value)
                points.append((raw.FPDFPathSegment_GetType(segment), px, height - py))
            # A rectangle (a move and 3 or 4 lines) that is thin and wide, like PyMuPDF's "re" items.
            if (
                4 <= len(points) <= 5
                and points[0][0] == raw.FPDF_SEGMENT_MOVETO
                and all(p[0] == raw.FPDF_SEGMENT_LINETO for p in points[1:])
            ):
                xs, ys = [p[1] for p in points], [p[2] for p in points]
                if max(ys) - min(ys) < 2 and max(xs) - min(xs) > 2:
                    lines.append((min(xs), max(xs), (min(ys) + max(ys)) / 2))
                    continue
            for (_, x0, y0), (kind, x1, y1) in itertools.pairwise(points):
                if kind == raw.FPDF_SEGMENT_LINETO and abs(y0 - y1) < 1 and abs(x1 - x0) > 2:
                    lines.append((min(x0, x1), max(x0, x1), (y0 + y1) / 2))
        for i in range(raw.FPDFPage_GetAnnotCount(self._page.raw)):
            annot = raw.FPDFPage_GetAnnot(self._page.raw, i)
            if raw.FPDFAnnot_GetSubtype(annot) == raw.FPDF_ANNOT_STRIKEOUT:
                rect = raw.FS_RECTF()
                raw.FPDFAnnot_GetRect(annot, rect)
                lines.append((rect.left, rect.right, height - (rect.top + rect.bottom) / 2))
            raw.FPDFPage_CloseAnnot(annot)
        return lines

    def covered_by_image(self):
        """Return whether one image covers over 85% of the page."""
        width, height = self.size
        for obj, forms in self._objects(raw.FPDF_PAGEOBJ_IMAGE):
            corners = [_apply(forms, x, y) for x, y in obj.get_quad_points()]
            w = max(0.0, min(max(x for x, _ in corners), width) - max(min(x for x, _ in corners), 0.0))
            h = max(0.0, min(max(y for _, y in corners), height) - max(min(y for _, y in corners), 0.0))
            if w * h > 0.85 * width * height:
                return True
        return False

    def render(self, png, scale, rotate=0):
        """Render the page in greyscale to a PNG file, scaled and rotated clockwise."""
        bitmap = self._page.render(scale=scale, grayscale=True, rotation=rotate, may_draw_forms=True)
        bitmap.to_pil().save(png)


class ImageDocument:
    """An image file, whose frames are :class:`ImagePage`."""

    def __init__(self, path):
        self._image = PIL.Image.open(path)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self._image.close()

    def __len__(self):
        # An MPO (like an iPhone's JPEG) has the photo, then frames like depth maps that Pillow can't read.
        return 1 if self._image.format == "MPO" else getattr(self._image, "n_frames", 1)

    def __getitem__(self, index):
        self._image.seek(index)
        return ImagePage(self._image.copy(), self._image.info.get("dpi"))


open_image = ImageDocument


class ImagePage:
    """An image's frame, sized by its resolution, as PyMuPDF sizes it."""

    def __init__(self, image, dpi):
        self._image = image
        x, y = (round(v) or DEFAULT_DPI for v in dpi) if dpi else (DEFAULT_DPI, DEFAULT_DPI)
        self._dpi = (x, y)

    @property
    def size(self):
        """Return the frame's width and height, in points."""
        return self._image.width * 72 / self._dpi[0], self._image.height * 72 / self._dpi[1]

    def render(self, png, scale, rotate=0):
        """Render the frame in greyscale to a PNG file, scaled and rotated clockwise."""
        width, height = self.size
        image = self._image.convert("L").resize((round(width * scale), round(height * scale)), PIL.Image.LANCZOS)
        image.rotate(-rotate, expand=True).save(png)
