"""Convert tender documents, including archives and scans, to text."""

import functools
import hashlib
import importlib.metadata
import json
import os
import platform
import re
import shutil
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import openpyxl
import xlrd
from openpyxl.cell.rich_text import CellRichText, TextBlock

from nutcracker import archive, pdf, word
from nutcracker.exceptions import ConversionError, TimeoutConversionError
from nutcracker.pdf import pdf_text
from nutcracker.util import (
    ARCHIVES,
    CONVERTIBLE,
    IMAGES,
    STEPS_USED,
    UNAVAILABLE,
    file_digest,
    link,
    run,
    use,
    which,
)

__all__ = ["ARCHIVES", "CONVERTIBLE", "IMAGES", "Converter", "pdf_text", "render"]

# The version of the cache's layout. 4: records have the steps that each item and error went through.
OUTPUT_VERSION = 4
#: The steps that shape a file's text, and their versions. Increment a step's version if the same input can give
#: different output through it, to invalidate the cached conversions that went through it.
STEPS = {
    "pdf": 1,
    "ocr": 1,
    "pandoc": 2,
    "docx": 4,
    "libreoffice": 1,
    "textutil": 1,
    "office converter": 1,
    "sheet": 1,
    "openpyxl": 3,
    "xlrd": 3,
    "xml": 1,
    "text": 1,
}

# Counted after collapsing repeated rows. Sheets longer than this are data (traffic counts, address lists), and the
# marker gives the total.
MAX_SHEET_ROWS = 5000


def render(pages, flags, header=None):
    """
    Return a converted file's text, with a ``[page N]`` marker before each page if it has many, and its flag if any.

    :param pages: the text of each page
    :param flags: the flag of each page: ``"ocr"``, ``"no text"``, ``"drawing"`` or ``""``
    :param header: a first line
    """
    lines = [] if header is None else [header]
    for i, (text, flag) in enumerate(zip(pages, flags, strict=True), 1):
        if len(pages) > 1 or flag:
            lines.append(f"\n[page {i}{': ' + flag if flag else ''}]")
        lines.append(text.strip())
    return "\n".join(lines) + "\n"


def sheet_text(name, rows):
    """Return a sheet as tab-separated lines, with runs of identical rows collapsed and at most MAX_SHEET_ROWS rows."""
    lines = [f"## Sheet: {name}"]
    kept = total = repeats = 0
    last = None
    for row in rows:
        cells = ["" if v is None else str(v).strip() for v in row]
        if not any(cells):
            continue
        line = "\t".join(cells).rstrip()
        if line == last:
            repeats += 1
            continue
        if repeats and kept < MAX_SHEET_ROWS:
            lines.append(f"[previous row repeated {repeats} times]")
        repeats = 0
        last = line
        total += 1
        if kept < MAX_SHEET_ROWS:
            lines.append(line)
            kept += 1
    if repeats and kept < MAX_SHEET_ROWS:
        lines.append(f"[previous row repeated {repeats} times]")
    if total > kept:
        lines.append(f"[truncated after {kept} of {total} rows]")
    return "\n".join(lines)


def struck_text(segments):
    """Return the text of ``(text, struck)`` segments, with each run of struck text wrapped in "[skreślono: …]"."""
    parts = []
    run = []
    for text, struck in [*segments, ("", False)]:
        if struck:
            run.append(text)
            continue
        if run:
            joined = "".join(run)
            stripped = joined.strip()
            if stripped:
                start = joined.index(stripped)
                joined = f"{joined[:start]}[skreślono: {stripped}]{joined[start + len(stripped) :]}"
            parts.append(joined)
            run = []
        parts.append(text)
    return "".join(parts)


def xlsx_cell_text(cell):
    """Return a cell's value as text, with struck-through text marked."""
    value = getattr(cell, "value", None)
    if value is None:
        return ""
    strike = bool(cell.font.strike)
    if isinstance(value, CellRichText):
        # A run without its own font has the cell's font.
        return struck_text(
            (block.text, bool(block.font.strike)) if isinstance(block, TextBlock) else (block, strike)
            for block in value
        )
    return struck_text([(str(value), strike)])


def convert_xlsx(path):
    use("openpyxl", "sheet")
    # Read-only mode reads rich text from shared strings (as Excel writes), not inline strings (as openpyxl writes).
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True, rich_text=True)
    try:
        sheets = [
            sheet_text(ws.title, ([xlsx_cell_text(c) for c in row] for row in ws.iter_rows())) for ws in wb.worksheets
        ]
        return sheets, [""] * len(sheets)
    finally:
        wb.close()


def xls_cell_text(wb, sh, r, c):
    """Return a cell's value as text, with struck-through text marked."""
    value = sh.cell_value(r, c)
    if value == "":
        return ""
    text = str(value)
    strike = wb.font_list[wb.xf_list[sh.cell_xf_index(r, c)].font_index].struck_out
    # Each run is (character offset, font index); text before the first run has the cell's font.
    runs = [(0, None), *sh.rich_text_runlist_map.get((r, c), [])]
    return struck_text(
        (text[start:end], strike if font is None else wb.font_list[font].struck_out)
        for (start, font), (end, _) in zip(runs, [*runs[1:], (len(text), None)], strict=True)
    )


def convert_xls(path, tmp):
    use("xlrd", "sheet")
    try:
        wb = xlrd.open_workbook(path, formatting_info=True)
    except Exception:  # noqa: BLE001 # xlrd fails on some files' strings, with assertions; LibreOffice reads them
        return convert_xlsx(word.convert_libreoffice(path, tmp, "xlsx"))
    sheets = [
        sheet_text(sh.name, ([xls_cell_text(wb, sh, r, c) for c in range(sh.ncols)] for r in range(sh.nrows)))
        for sh in wb.sheets()
    ]
    return sheets, [""] * len(sheets)


def convert_ods(path, tmp, converter, *, retry_with_textutil=False):
    if converter != "textutil":
        try:
            return convert_xlsx(word.convert_libreoffice(path, tmp, "xlsx"))
        except TimeoutConversionError:
            if not (retry_with_textutil and which("textutil")):
                raise
    return word.convert_textutil(path)


def convert_xml(path):
    use("xml")
    root = ET.parse(path).getroot()  # noqa: S314 # stdlib parser doesn't expand external entities
    return [" ".join(t.strip() for t in root.itertext() if t.strip())], [""]


def convert_txt(path):
    use("text")
    raw = path.read_bytes()
    for encoding in ("utf-8", "cp1250"):
        try:
            return [raw.decode(encoding)], [""]
        except UnicodeDecodeError:
            continue
    return [raw.decode("latin-1")], [""]


def sniff(path):
    """Return the real type of files whose extension doesn't match their content."""
    head = path.read_bytes()[:8]
    if head.startswith(b"%PDF"):
        return ".pdf"
    if head.startswith(b"PK\x03\x04"):
        return None  # zip container: docx, xlsx, odt or zip; trust the extension
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        return ".doc" if path.suffix.lower() not in {".xls", ".doc"} else None
    if head.startswith(b"{\\rtf"):
        return ".rtf"
    return None


def first_line(args):
    """Return the first non-empty line of a command's output, or ``None`` if the command isn't installed."""
    # A missing tool's version doesn't stop a conversion being cached.
    token = UNAVAILABLE.set(False)
    try:
        result = run(args, timeout=60)
    except ConversionError:
        return None
    finally:
        UNAVAILABLE.reset(token)
    return next((line.strip() for line in result.stdout.decode("utf-8", "replace").splitlines() if line.strip()), None)


def package_version(name):
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def pdf_backend(name=None):
    """Return a PDF backend's module, by name (default: pypdfium2), or ``None`` if it isn't installed."""
    try:
        return pdf.backend(name)
    except ConversionError:
        return None


def ocr_version(pdf_backend_name=None):
    """Return the OCR store's folder name, or ``None`` if OCR is unavailable."""
    module = pdf_backend(pdf_backend_name)
    try:
        return pdf.ocr_tools(module)[0] if module else None
    except (ConversionError, OSError, TypeError):  # Tesseract or its models aren't installed
        return None


def textutil_version():
    """Return macOS's version, as textutil has no version option, or ``None`` if textutil isn't installed."""
    return platform.mac_ver()[0] if which("textutil") else None


def format_tools(suffix):
    """Return the keys of :func:`tools` that were in a format's cache key with output version 3, by its suffix."""
    if suffix == ".pdf" or suffix in IMAGES:
        return {"pdf", "ocr"}
    if suffix in {".docx", ".docm", ".pptx", ".html", ".htm"}:
        return {"pandoc"}
    if suffix in {".doc", ".rtf", ".odt"}:
        return {"office converter", "pandoc"}
    if suffix == ".ods":
        return {"office converter", "openpyxl"}
    if suffix in {".xlsx", ".xlsm"}:
        return {"openpyxl"}
    if suffix == ".xls":
        return {"xlrd"}
    return set()


def archive_tools():
    """Return the versions of the tools that extract archives, or ``None`` for those not installed."""
    return {
        "7-zip": first_line([archive.seven_zip()]),
        "unrar": first_line(["unrar"]) if which("unrar") else None,
        "unar": first_line(["unar", "-v"]),
    }


def libreoffice_version():
    """Return LibreOffice's version, or ``None`` if it isn't installed."""
    return first_line([which("soffice", "libreoffice") or "soffice", "--version"])


def office_converter_version(name=None):
    """Return the name and version of the office converter that's used (default: as chosen by default), or ``None``."""
    try:
        converter = word.office_converter(name)
    except ConversionError:
        return None
    if converter == "libreoffice":
        return libreoffice_version()
    if converter == "textutil":
        # textutil has no version option. Its version is macOS's.
        return f"textutil {textutil_version()}"
    return None


@functools.cache
def tools(ocr, pdf_backend_name=None, office_converter_name=None):
    """
    Return the versions of the tools and libraries that shape the output.

    :param ocr: whether pages are OCR'd
    :param pdf_backend_name: the PDF backend's name (default: pypdfium2)
    :param office_converter_name: the office converter's name (default: LibreOffice if installed, else textutil)
    """
    # The archive tools aren't listed: their versions don't change the extracted files, and a conversion that failed
    # for lack of one isn't cached. The keys' order is that of cache keys with output version 3.
    module = pdf_backend(pdf_backend_name)
    return {
        "ocr": ocr_version(pdf_backend_name) if ocr else None,
        "pdf": f"{module.NAME} {module.version()}" if module else None,
        "pandoc": first_line(["pandoc", "--version"]),
        # Only the office converter that's used, so that installing another, or a macOS update (textutil's version is
        # macOS's), doesn't change the key.
        "office converter": office_converter_version(office_converter_name),
        "openpyxl": package_version("openpyxl"),
        "xlrd": package_version("xlrd"),
    }


@functools.cache
def step_version(step, pdf_backend_name=None, office_converter_name=None):
    """Return a step's version and its tool's, as recorded in the cache, or ``None`` for an unknown step."""
    if step not in STEPS:
        return None
    if step == "ocr":
        tool = ocr_version(pdf_backend_name)
    elif step in {"pdf", "pandoc", "openpyxl", "xlrd"}:
        tool = tools(ocr=False, pdf_backend_name=pdf_backend_name)[step]
    elif step == "libreoffice":
        tool = libreoffice_version()
    elif step == "textutil":
        tool = textutil_version()
    elif step == "office converter":
        tool = word.office_converter(office_converter_name)
    else:
        tool = None
    return [STEPS[step], tool]


def format_steps(suffix, ocr, office_converter_name):
    """Return the steps that a format's conversion can go through, by its suffix, with an office converter's name."""
    if suffix == ".pdf" or suffix in IMAGES:
        return {"pdf", "ocr"} if ocr else {"pdf"}
    if suffix in {".docx", ".docm"}:
        return {"pandoc", "docx"}
    if suffix in {".pptx", ".html", ".htm"}:
        return {"pandoc"}
    if suffix in {".doc", ".rtf", ".odt"}:
        if office_converter_name:
            return {"office converter", office_converter_name, "pandoc", "docx"}
        return {"office converter", "pandoc"}
    if suffix == ".ods":
        if office_converter_name == "libreoffice":
            return {"office converter", "libreoffice", "openpyxl", "sheet"}
        return {"office converter", "textutil"}
    if suffix in {".xlsx", ".xlsm"}:
        return {"openpyxl", "sheet"}
    if suffix == ".xls":
        return {"xlrd", "sheet"}
    if suffix == ".xml":
        return {"xml"}
    return {"text"}


def spellings(path):
    """Return the ways a path can appear in an error message: as is, and with backslashes escaped, as in a repr."""
    return sorted({str(path).replace("\\", "\\\\"), str(path)}, key=len, reverse=True)


def read_json(path):
    """Return a JSON file's data, or ``None`` if it doesn't exist, as another process can delete it at any time."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def write_atomic(path, text):
    """Write a file via a temporary file, so that parallel processes writing the same file don't interleave."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(f".{os.getpid()}.tmp")
    partial.write_text(text, encoding="utf-8")
    partial.replace(path)


class Converter:
    """
    Convert files and archives to text, page by page.

    :param cache_dir: a directory in which to cache conversions, by the files' names and contents and the options,
        with the steps that each file went through (with their versions), to convert it again if a step changes
    :param ocr_dir: a directory in which to store OCR text, by the file's contents and the OCR tools' versions
    :param ocr: whether to OCR pages without a text layer, and images
    :param tmp_dir: a directory for temporary files, like extracted archive members (default: the system's)
    :param ocr_queue_dir: if set, the pages missing from the OCR store aren't OCR'd. Instead, their files are linked
        into this directory (or copied, if archive members), named by digest, and ``(path, page indexes)`` is
        appended to :attr:`ocr_queue`. A linked file must stay in place until its pages are OCR'd. Use
        :meth:`ocr_pages` and :meth:`save_ocr` to OCR them in parallel, then convert the files again. With
        ``cache_dir``, a file converted again while pages are still missing isn't converted: its pages still missing
        are queued again, and its earlier text is returned.
    :param pdf_backend: the library that reads PDFs and images: ``"pypdfium2"`` (default) or ``"pymupdf"``
    :param office_converter: the program that converts .doc, .rtf, .odt and .ods files: ``"libreoffice"`` or
        ``"textutil"`` (macOS) (default: LibreOffice if installed, else textutil)
    :param extract_threads: the number of threads with which 7-Zip extracts an archive. Each thread can take hundreds
        of megabytes of memory, and saves time only on 7z archives compressed with several threads.
    :raises ConversionError: if the chosen PDF backend or office converter is unknown or isn't installed
    """

    def __init__(
        self,
        *,
        cache_dir=None,
        ocr_dir=None,
        ocr=True,
        tmp_dir=None,
        ocr_queue_dir=None,
        pdf_backend=None,
        office_converter=None,
        extract_threads=1,
    ):
        if pdf_backend is not None:
            pdf.backend(pdf_backend)
        if office_converter is not None:
            word.office_converter(office_converter)
        self.pdf_backend = pdf_backend
        self.office_converter = office_converter
        self.extract_threads = extract_threads
        self.cache_dir = None if cache_dir is None else Path(cache_dir)
        self.ocr_dir = None if ocr_dir is None else Path(ocr_dir)
        self.ocr = ocr
        self.tmp_dir = None if tmp_dir is None else Path(tmp_dir)
        self.ocr_queue_dir = None if ocr_queue_dir is None else Path(ocr_queue_dir)
        #: ``(path, page indexes)`` for each file whose pages are missing from the OCR store
        self.ocr_queue = []

    def convert(self, path, parts=(), *, names=None, digests=None):
        """
        Convert a file, or an archive's convertible members.

        Errors don't stop the conversion: a file that fails is left out, and its error is reported.

        :param path: the file, or the entry point of a split archive (like ``.zip`` or ``.001``)
        :param parts: the other volumes of a split archive. If two parts have the same name, the first is used.
        :param names: the filename of each file (default: its own), if the files on disk are named otherwise. Split
            archives' volumes must be named alike.
        :param digests: the SHA-256 of each file, if known
        :returns: a dict with keys ``items`` (for each converted file, a dict with keys ``member`` (its path in the
            archive, or ``None``), ``pages`` (the text of each page) and ``flags`` (the flag of each page, as for
            :func:`render`)), ``errors`` and ``skipped`` (unconvertible members' paths)
        """
        path = Path(path)
        parts = [Path(p) for p in parts]
        names = {Path(k): v for k, v in (names or {}).items()}
        digests = digests or {}
        cache = self._cache_path([path, *parts], names, digests)
        record = cache and self._read_cache(cache, [path, *parts], names, digests)
        if record and self._valid(record):
            return record["data"]
        pending = cache and self.cache_dir / "pending" / cache.parent.name / cache.name
        if pending and self.ocr_queue_dir is not None and (data := self._requeue(pending)) is not None:
            return data
        # An archive's members whose items or errors are still valid aren't converted again.
        reusable = {}
        for earlier in (record, pending and read_json(pending)):
            if earlier:
                reusable |= self._reusable(earlier)
        queued = len(self.ocr_queue)
        token = UNAVAILABLE.set(False)
        try:
            data, steps = self._convert(path, parts, names, reusable)
            missing = UNAVAILABLE.get()
        finally:
            UNAVAILABLE.reset(token)
        # A conversion is cached unless a tool it needed was unavailable, or it lacks the queued pages' OCR, in which
        # case it's pending. The pending record is removed after the cache is written, so that one always exists.
        if cache and not missing:
            record = {"data": data, **steps}
            if len(self.ocr_queue) == queued:
                write_atomic(cache, json.dumps(record, ensure_ascii=False))
                pending.unlink(missing_ok=True)
            else:
                queue = [[file.name, indexes] for file, indexes in self.ocr_queue[queued:]]
                write_atomic(pending, json.dumps({**record, "queue": queue}, ensure_ascii=False))
        return data

    def stored_ocr_pages(self, digest):
        """Return the indexes of a file's pages in the OCR store, by its SHA-256."""
        if self.ocr_dir is None:
            return set()
        store = self._ocr_store(digest)
        return {int(i) for i in json.loads(store.read_text(encoding="utf-8"))} if store.exists() else set()

    def _requeue(self, pending):
        """Return a pending conversion and queue its missing pages, or ``None`` if none is left or a copy is gone."""
        record = read_json(pending)
        if record is None:
            return None
        queue = []
        for name, indexes in record["queue"]:
            file = self.ocr_queue_dir / name
            if not file.exists():
                return None
            stored = self.stored_ocr_pages(file.stem)
            if missing := [i for i in indexes if i not in stored]:
                queue.append((file, missing))
        if not queue:
            return None
        self.ocr_queue.extend(queue)
        return record["data"]

    def ocr_pages(self, path, indexes):
        """Return ``{page index: OCR text}`` for pages of a PDF or image, without using the OCR store."""
        with self._tmp() as tmp:
            return pdf.ocr_pages(self._pdf(), path, indexes, Path(tmp))

    def save_ocr(self, digest, texts):
        """Add ``{page index: OCR text}`` to the OCR store's entry for a file, by its SHA-256."""
        store = self._ocr_store(digest)
        stored = json.loads(store.read_text(encoding="utf-8")) if store.exists() else {}
        write_atomic(store, json.dumps(stored | {str(i): text for i, text in texts.items()}, ensure_ascii=False))

    def _convert(self, path, parts, names, reusable=None):
        """
        Return a conversion, and the steps that each of its items and errors went through.

        :param reusable: as from :meth:`_reusable`
        """
        reusable = reusable or {}
        state = {"errors": [], "skipped": []}
        results, item_steps, member_errors = [], [], []
        name = names.get(path, path.name)
        with self._tmp() as tmpdir:
            tmp = Path(tmpdir)
            if Path(name).suffix.lower() in ARCHIVES:
                links = tmp / "parts"
                links.mkdir()
                for p in [path, *parts]:
                    destination = links / names.get(p, p.name)
                    if not destination.exists():
                        link(p, destination)
                items = archive.expand_archive(
                    links / name, tmp, state, 1, "", split=bool(parts), threads=self.extract_threads
                )
            else:
                items = [(None, path)]
            for member, item in items:
                if member in reusable:
                    kind, value, steps = reusable[member]
                    if kind == "item":
                        results.append(value)
                        item_steps.append(steps)
                    else:
                        member_errors.append((value, {"member": member, "steps": steps}))
                    continue
                used, queued = set(), len(self.ocr_queue)
                token = STEPS_USED.set(used)
                try:
                    pages, flags = self._convert_file(item, tmp)
                except Exception as e:  # noqa: BLE001 # one bad file mustn't stop the others
                    display = member or path.name
                    message = str(e)
                    for spelling in spellings(item):
                        message = message.replace(spelling, display)
                    error = f"{display}: {type(e).__name__}: {message}"[:300]
                    member_errors.append((error, {"member": member, "steps": self._steps(used, queued)}))
                    continue
                finally:
                    STEPS_USED.reset(token)
                results.append({"member": member, "pages": pages, "flags": flags})
                item_steps.append(self._steps(used, queued))
        # Error messages mustn't vary between runs, so temporary paths are removed. Extraction errors have no steps.
        temporary = re.compile("(?:" + "|".join(map(re.escape, spellings(tmp))) + r")[^\s'\"]*")
        errors = [(error, None) for error in state["errors"]] + member_errors
        data = {
            "items": results,
            "errors": [temporary.sub("[temporary file]", error) for error, _ in errors],
            "skipped": state["skipped"],
        }
        return data, {"items": item_steps, "errors": [meta for _, meta in errors]}

    def _steps(self, used, queued):
        """Return the steps that a file's conversion went through, with their versions."""
        steps = {step: self._step(step) for step in sorted(used)}
        if len(self.ocr_queue) > queued:
            # Not a step, so that the item is converted again once its pages' OCR is saved.
            steps["ocr pending"] = None
        return steps

    def _step(self, step):
        return step_version(step, self.pdf_backend, self.office_converter)

    def _valid_steps(self, steps):
        return all(step in STEPS and value == self._step(step) for step, value in steps.items())

    def _valid(self, record):
        """Return whether every item and error of a cache record went through the current versions of its steps."""
        return all(map(self._valid_steps, record["items"])) and all(
            meta is None or self._valid_steps(meta["steps"]) for meta in record["errors"]
        )

    def _reusable(self, record):
        """Return ``{member: (kind, item or error, steps)}`` for a cache record's still valid items and errors."""
        reusable = {}
        data = record["data"]
        for item, steps in zip(data["items"], record.get("items", []), strict=False):
            if self._valid_steps(steps):
                reusable.setdefault(item["member"], ("item", item, steps))
        for error, meta in zip(data["errors"], record.get("errors", []), strict=False):
            if meta is not None and self._valid_steps(meta["steps"]):
                reusable.setdefault(meta["member"], ("error", error, meta["steps"]))
        return reusable

    def _convert_file(self, path, tmp):
        suffix = sniff(path) or path.suffix.lower()
        if suffix == ".pdf":
            return pdf.convert_pdf(self._pdf(), path, tmp, self._ocr_texts if self.ocr else None)
        if suffix in IMAGES:
            return pdf.convert_image(self._pdf(), path, tmp, self._ocr_texts if self.ocr else None)
        if suffix == ".pptx":
            return word.convert_pandoc(path, "pptx")
        if suffix in {".docx", ".docm"}:
            return word.convert_docx(path, tmp)
        if suffix == ".odt":
            return word.convert_word(
                path,
                tmp,
                self._office_converter(),
                fallback=lambda: word.convert_pandoc(path, "odt"),
                portable=lambda: word.convert_pandoc(path, "odt"),
                retry_with_textutil=self._retry_with_textutil(),
            )
        if suffix in {".html", ".htm"}:
            return word.convert_pandoc(path, "html")
        if suffix == ".rtf":
            return word.convert_word(
                path,
                tmp,
                self._office_converter(),
                portable=lambda: word.convert_pandoc(path, "rtf"),
                retry_with_textutil=self._retry_with_textutil(),
            )
        if suffix == ".doc":
            return word.convert_word(
                path, tmp, self._office_converter(), retry_with_textutil=self._retry_with_textutil()
            )
        if suffix in {".xlsx", ".xlsm"}:
            return convert_xlsx(path)
        if suffix == ".xls":
            return convert_xls(path, tmp)
        if suffix == ".ods":
            return convert_ods(path, tmp, self._office_converter(), retry_with_textutil=self._retry_with_textutil())
        if suffix == ".xml":
            return convert_xml(path)
        return convert_txt(path)

    def _ocr_texts(self, path, doc, indexes, tmp):
        """
        Return {page index: OCR text} for pages of a PDF or image, from the OCR store or by OCR'ing and storing them.

        The store is keyed by the file's bytes, so a file keeps its OCR when its archive is repacked or renamed.
        """
        if not indexes:
            return {}
        use("ocr")
        pdf.require_models()
        if self.ocr_dir is None:
            return {i: pdf.ocr_page(doc[i], tmp) for i in indexes}
        digest = file_digest(path)
        store = self._ocr_store(digest)
        stored = json.loads(store.read_text(encoding="utf-8")) if store.exists() else {}
        missing = [i for i in indexes if str(i) not in stored]
        if missing and self.ocr_queue_dir is not None:
            # An archive member is copied, as its extracted file is deleted after conversion. Another file is linked.
            queued = self.ocr_queue_dir / f"{digest}{path.suffix.lower()}"
            if not queued.exists():
                queued.parent.mkdir(parents=True, exist_ok=True)
                partial = queued.with_suffix(f".{os.getpid()}.tmp")
                partial.unlink(missing_ok=True)
                if path.resolve().is_relative_to(tmp.resolve()):
                    shutil.copyfile(path, partial)
                else:
                    link(path, partial)
                partial.replace(queued)
            self.ocr_queue.append((queued, missing))
            return {i: stored[str(i)] for i in indexes if str(i) in stored}
        for i in missing:
            stored[str(i)] = pdf.ocr_page(doc[i], tmp)
        if missing:
            # Another process can write the same file's entry, so replace it atomically.
            write_atomic(store, json.dumps(stored, ensure_ascii=False))
        return {i: stored[str(i)] for i in indexes}

    def _ocr_store(self, digest):
        name, ocr_tools = pdf.ocr_tools(self._pdf())
        folder = self.ocr_dir / name
        if not (folder / "tools.json").exists():
            write_atomic(folder / "tools.json", json.dumps(ocr_tools, indent=2))
        return folder / digest[:2] / f"{digest}.json"

    def _cache_path(self, paths, names, digests):
        if self.cache_dir is None:
            return None
        files = [[names.get(p, p.name), digests.get(p) or self._digest(p)] for p in paths]
        # The tools' versions are in the record, by the steps that each item went through.
        options = [self.ocr, self.pdf_backend or "pypdfium2", self.office_converter]
        key = json.dumps({"version": OUTPUT_VERSION, "files": files, "options": options}, ensure_ascii=False)
        key = hashlib.sha256(key.encode()).hexdigest()
        return self.cache_dir / "conversion" / key[:2] / f"{key}.json"

    def _read_cache(self, cache, paths, names, digests):
        """Return a conversion's cache record, moving it from where output version 3 cached it, or ``None``."""
        if (record := read_json(cache)) is not None:
            return record
        legacy = self._legacy_cache_path(paths, names, digests)
        if (data := read_json(legacy)) is None:
            # Another process can have moved it since.
            return read_json(cache)
        converter = word.office_converter(self.office_converter)
        name = names.get(paths[0], paths[0].name)
        items = []
        for item in data["items"]:
            suffix = Path(item["member"]).suffix.lower() if item["member"] else sniff(paths[0]) or Path(name).suffix
            steps = format_steps(suffix.lower(), self.ocr, converter)
            # Output version 3 is each step's version 1, so steps changed since are converted again.
            items.append({step: [1, self._step(step)[1]] for step in sorted(steps)})
        # An error's member and steps aren't known, so it's converted again.
        errors = [{"member": None, "steps": {"version 3": None}} for _ in data["errors"]]
        record = {"data": data, "items": items, "errors": errors}
        write_atomic(cache, json.dumps(record, ensure_ascii=False))
        legacy.unlink(missing_ok=True)
        return record

    def _legacy_cache_path(self, paths, names, digests):
        """Return where output version 3 cached a conversion."""
        files = [[names.get(p, p.name), digests.get(p) or self._digest(p)] for p in paths]
        versions = {"nutcracker": 3, **tools(self.ocr, self.pdf_backend, self.office_converter)}
        # A file's key had only the tools its format needs; an archive's had every tool.
        if Path(files[0][0]).suffix.lower() not in ARCHIVES:
            wanted = format_tools(sniff(paths[0]) or paths[0].suffix.lower())
            versions = {key: value for key, value in versions.items() if key == "nutcracker" or key in wanted}
        key = {"files": files, "ocr": self.ocr, "tools": versions}
        key = json.dumps(key, ensure_ascii=False)
        key = hashlib.sha256(key.encode()).hexdigest()
        return self.cache_dir / "conversion" / key[:2] / f"{key}.json"

    def _digest(self, path):
        """Return a file's SHA-256, remembered by its path, size and modification time."""
        stat = path.stat()
        key = hashlib.sha256(f"{path.absolute()}|{stat.st_size}|{stat.st_mtime_ns}".encode()).hexdigest()
        memo = self.cache_dir / "digest" / key[:2] / key
        if memo.exists():
            return memo.read_text(encoding="utf-8")
        digest = file_digest(path)
        write_atomic(memo, digest)
        return digest

    def _tmp(self):
        if self.tmp_dir:
            self.tmp_dir.mkdir(parents=True, exist_ok=True)
        return tempfile.TemporaryDirectory(dir=self.tmp_dir)

    def _retry_with_textutil(self):
        """Return whether to convert with textutil if LibreOffice doesn't finish in time."""
        return self.office_converter != "libreoffice"

    def _office_converter(self):
        use("office converter")
        return word.office_converter(self.office_converter)

    def _pdf(self):
        use("pdf")
        return pdf.backend(self.pdf_backend)
