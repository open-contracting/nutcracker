"""Pages of PDFs and images, with PyMuPDF (AGPL or commercial licence). This module requires the ``pymupdf`` extra."""

import importlib.metadata
import warnings

# PyMuPDF warns on import (its SWIG bindings crash if the warning is an error, as with -W error).
with warnings.catch_warnings():
    warnings.simplefilter("ignore", DeprecationWarning)
    import pymupdf

NAME = "pymupdf"
# The errors from reading a file that's missing or isn't a PDF. PyMuPDF's own errors subclass RuntimeError.
ERRORS = (RuntimeError, OSError)


def version():
    """Return the version of PyMuPDF, for cache keys."""
    return importlib.metadata.version("pymupdf")


def renderer():
    """Return the version of the renderer, for the OCR store's key."""
    return {"mupdf": pymupdf.VersionFitz}


class Document:
    """A PDF or an image, from its path or bytes, whose pages are :class:`Page`."""

    def __init__(self, path):
        self._doc = pymupdf.open(stream=path) if isinstance(path, bytes) else pymupdf.open(path)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self._doc.close()

    def __len__(self):
        return len(self._doc)

    def __getitem__(self, index):
        return Page(self._doc[index])


open_pdf = open_image = Document


class Page:
    """A page, with what :mod:`nutcracker.pdf` needs of it."""

    def __init__(self, page):
        self._page = page

    @property
    def size(self):
        """Return the page's width and height, in points."""
        return self._page.rect.width, self._page.rect.height

    def text(self):
        """Return the page's text layer."""
        return self._page.get_text()

    def words(self):
        """Return (x0, y0, x1, y1, word, (block, line), rotated, font size) for each word, with y down."""
        lines = [line for block in self._page.get_text("dict")["blocks"] for line in block.get("lines", [])]
        # Rotated text (e.g. levels on a drawing) is crossed by the drawing's horizontal lines, not struck through.
        rotated = [pymupdf.Rect(line["bbox"]) for line in lines if abs(line["dir"][1]) > 0.1]
        spans = [(pymupdf.Rect(span["bbox"]), span["size"]) for line in lines for span in line["spans"]]
        out = []
        for w in self._page.get_text("words", sort=False):
            centre = pymupdf.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2)
            size = next((size for rect, size in spans if centre in rect), 0)
            out.append((*w[:5], (w[5], w[6]), any(centre in r for r in rotated), size))
        return out

    def strike_lines(self):
        """Return (x0, x1, y) of each horizontal line or hairline drawn, and of each strike-out annotation."""
        lines = []
        for drawing in self._page.get_drawings():
            for item in drawing["items"]:
                if item[0] == "l":
                    p, q = item[1], item[2]
                    if abs(p.y - q.y) < 1 and abs(q.x - p.x) > 2:
                        lines.append((min(p.x, q.x), max(p.x, q.x), (p.y + q.y) / 2))
                elif item[0] == "re" and item[1].height < 2 and item[1].width > 2:
                    lines.append((item[1].x0, item[1].x1, (item[1].y0 + item[1].y1) / 2))
        lines.extend(
            # Filter by type, as loading each annotation walks the page's list, and drawings can have thousands.
            (rect.x0, rect.x1, (rect.y0 + rect.y1) / 2)
            for a in self._page.annots(types=[pymupdf.PDF_ANNOT_STRIKE_OUT]) or []
            # PyMuPDF 2.3 adds `bounds`, and warns if `rect` is used on a strike-out annotation.
            for rect in [a.bounds if hasattr(a, "bounds") else a.rect]
        )
        return lines

    def covered_by_image(self):
        """Return whether one image covers over 85% of the page."""
        rect = self._page.rect
        area = rect.width * rect.height
        return any(abs(pymupdf.Rect(info["bbox"]) & rect) > 0.85 * area for info in self._page.get_image_info())

    def render(self, png, scale, rotate=0):
        """Render the page in greyscale to a PNG file, scaled and rotated clockwise."""
        matrix = pymupdf.Matrix(scale, scale).prerotate(rotate)
        self._page.get_pixmap(matrix=matrix, colorspace=pymupdf.csGRAY).save(png)
