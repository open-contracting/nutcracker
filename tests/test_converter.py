import json
import shutil
import subprocess
import zipfile
from pathlib import Path, PureWindowsPath

import openpyxl
import PIL.Image
import pytest
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.styles import Font

import nutcracker
from nutcracker import Converter, pdf_pdfium, render, sheet_text, sniff, spellings
from nutcracker.exceptions import ConversionError
from nutcracker.pdf_mupdf import pymupdf  # imported with its warning suppressed
from tests import requires_libreoffice, requires_ocr, requires_pandoc, write_docx

# The base-14 fonts lack Polish letters.
TEXT = "Zamawiajacy wymaga zlozenia oferty w terminie okreslonym w specyfikacji warunkow zamowienia."


def text_pdf(path, *texts):
    with pymupdf.open() as doc:
        for text in texts:
            page = doc.new_page()
            page.insert_text((72, 72), text, fontname="helv")
        doc.save(path)


def scanned_pdf(path, rotate=0):
    """Write a PDF whose only page is an image of text."""
    with pymupdf.open() as source:
        page = source.new_page()
        page.insert_textbox(pymupdf.Rect(72, 72, 540, 400), TEXT, fontsize=16, fontfile=None, fontname="helv")
        pixmap = page.get_pixmap(dpi=200)
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_image(page.rect, pixmap=pixmap, rotate=rotate)
        doc.save(path)


@pytest.mark.parametrize(
    ("pages", "flags", "header", "expected"),
    [
        (["Text\n"], [""], "# Title", "# Title\nText\n"),
        (["One", "Two"], ["", "ocr"], "# Title", "# Title\n\n[page 1]\nOne\n\n[page 2: ocr]\nTwo\n"),
        ([""], ["no text"], None, "\n[page 1: no text]\n\n"),
    ],
)
def test_render(pages, flags, header, expected):
    assert render(pages, flags, header) == expected


def test_sheet_text():
    rows = [("a", 1), (None, None), ("b", 2), ("b", 2), ("b", 2), ("c", None)]

    assert sheet_text("S", rows) == "## Sheet: S\na\t1\nb\t2\n[previous row repeated 2 times]\nc"


def test_sheet_text_truncated(monkeypatch):
    monkeypatch.setattr("nutcracker.MAX_SHEET_ROWS", 2)

    assert sheet_text("S", [(i,) for i in range(5)]) == "## Sheet: S\n0\n1\n[truncated after 2 of 5 rows]"


@pytest.mark.parametrize(
    ("content", "name", "expected"),
    [
        (b"%PDF-1.7", "a.doc", ".pdf"),
        (b"PK\x03\x04", "a.xlsx", None),
        (b"\xd0\xcf\x11\xe0\xa1\xb1", "a.rtf", ".doc"),
        (b"\xd0\xcf\x11\xe0\xa1\xb1", "a.xls", None),
        (b"{\\rtf1", "a.doc", ".rtf"),
        (b"text", "a.txt", None),
    ],
)
def test_sniff(tmp_path, content, name, expected):
    path = tmp_path / name
    path.write_bytes(content)

    assert sniff(path) == expected


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("Zażółć".encode(), "Zażółć"),
        ("Zażółć".encode("cp1250"), "Zażółć"),
        (b"\x81\x83", "\x81\x83"),
    ],
)
def test_txt(tmp_path, content, expected):
    path = tmp_path / "a.txt"
    path.write_bytes(content)

    assert Converter().convert(path)["items"][0]["pages"] == [expected]


def test_xml(tmp_path):
    path = tmp_path / "a.xml"
    path.write_text("<a> One <b>Two</b>\n<c/> Three </a>")

    assert Converter().convert(path)["items"][0]["pages"] == ["One Two Three"]


def test_xlsx(tmp_path):
    path = tmp_path / "a.xlsx"
    wb = openpyxl.Workbook()
    wb.active.title = "First"
    wb.active.append(["Pozycja", 10])
    wb.create_sheet("Second").append(["x"])
    wb.save(path)

    data = Converter().convert(path)

    assert data["items"][0] == {
        "member": None,
        "pages": ["## Sheet: First\nPozycja\t10", "## Sheet: Second\nx"],
        "flags": ["", ""],
    }


def struck_xlsx(path):
    wb = openpyxl.Workbook()
    wb.active.title = "First"
    wb.active.append(["Pozycja", 10, 20, "Opis", "  "])
    wb.active["B1"].font = Font(strike=True)
    wb.active["E1"].font = Font(strike=True)
    wb.active["D1"] = CellRichText(
        "Kept ", TextBlock(InlineFont(strike=True), "struck "), TextBlock(InlineFont(strike=True), "text"), " kept"
    )
    wb.save(path)


def test_xlsx_strikethrough(tmp_path):
    path = tmp_path / "a.xlsx"
    struck_xlsx(path)

    data = Converter().convert(path)

    # openpyxl writes rich text as inline strings, which openpyxl's read-only mode reads as plain text.
    assert data["items"][0]["pages"] == ["## Sheet: First\nPozycja\t[skreślono: 10]\t20\tKept struck text kept"]


@requires_libreoffice
@pytest.mark.parametrize(("suffix", "numbers"), [("xlsx", ("10", "20")), ("xls", ("10.0", "20.0"))])
def test_spreadsheet_strikethrough_runs(tmp_path, suffix, numbers):
    source = tmp_path / "source" / "a.xlsx"
    source.parent.mkdir()
    struck_xlsx(source)
    # LibreOffice writes rich text as shared strings in .xlsx files, like Excel.
    subprocess.run(
        ["soffice", "--headless", "--convert-to", suffix, "--outdir", str(tmp_path), str(source)],
        check=True,
        capture_output=True,
    )

    data = Converter().convert(tmp_path / f"a.{suffix}")

    assert data["items"][0]["pages"] == [
        f"## Sheet: First\nPozycja\t[skreślono: {numbers[0]}]\t{numbers[1]}\tKept [skreślono: struck text] kept"
    ]


@requires_libreoffice
def test_xls_unreadable_by_xlrd(tmp_path, monkeypatch):
    def fail(path, **kwargs):
        raise AssertionError

    path = tmp_path / "a.xlsx"
    wb = openpyxl.Workbook()
    wb.active.title = "First"
    wb.active.append(["Pozycja", 10])
    wb.save(path)
    path = path.rename(tmp_path / "a.xls")
    monkeypatch.setattr(nutcracker.xlrd, "open_workbook", fail)

    data = Converter().convert(path)

    assert data["items"][0]["pages"] == ["## Sheet: First\nPozycja\t10"]


def test_pdf_surrogates(tmp_path, monkeypatch):
    path = tmp_path / "a.pdf"
    text_pdf(path, "ab c")
    # U+1D44A (mathematical italic W) as UTF-16, then a high surrogate without its low one.
    units = {"a": 0xD835, "b": 0xDC4A, "c": 0xD835}
    get_unicode = pdf_pdfium.raw.FPDFText_GetUnicode
    monkeypatch.setattr(
        pdf_pdfium.raw,
        "FPDFText_GetUnicode",
        lambda textpage, i: units.get(chr(code := get_unicode(textpage, i)), code),
    )

    with pdf_pdfium.open_pdf(path) as doc:
        words = doc[0].words()

    assert [w[4] for w in words] == ["\U0001d44a", "�"]
    assert words[0][2] > words[0][0]


def test_image_mpo(tmp_path):
    path = tmp_path / "a.jpg"
    PIL.Image.new("L", (10, 10)).save(path, "MPO", save_all=True, append_images=[PIL.Image.new("L", (10, 10))])

    with pdf_pdfium.open_image(path) as doc:
        assert len(doc) == 1
        assert doc[0].size == (7.5, 7.5)


def test_error(tmp_path):
    path = tmp_path / "a.xml"
    path.write_text("<a>")

    data = Converter().convert(path)

    assert data["items"] == []
    assert data["errors"] == ["a.xml: ParseError: no element found: line 1, column 3"]


def test_error_name_on_disk(tmp_path):
    path = tmp_path / "001__a.pdf"
    path.write_bytes(b"")

    # PyMuPDF's error message has the path.
    data = Converter(pdf_backend="pymupdf").convert(path, names={path: "a.pdf"})

    assert data["errors"] == ["001__a.pdf: EmptyFileError: Cannot open empty file: filename='001__a.pdf'."]


def test_error_without_temporary_path(tmp_path):
    path = tmp_path / "a.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("dir/empty.pdf", b"")

    # PyMuPDF's error message has the path.
    data = Converter(tmp_dir=tmp_path / "tmp", pdf_backend="pymupdf").convert(path)

    assert data["errors"] == ["dir/empty.pdf: EmptyFileError: Cannot open empty file: filename='dir/empty.pdf'."]


def test_spellings():
    path = PureWindowsPath("C:/Temp/a.pdf")

    assert spellings(path) == [repr(str(path))[1:-1], str(path)]


def test_pdf(tmp_path, pdf_backend):
    path = tmp_path / "a.pdf"
    text_pdf(path, TEXT, "")

    data = Converter(ocr=False, pdf_backend=pdf_backend).convert(path)

    assert data["items"][0]["pages"] == [f"{TEXT}\n", ""]
    assert data["items"][0]["flags"] == ["", "no text"]


def test_pdf_hyphenation(tmp_path, pdf_backend):
    path = tmp_path / "a.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 72), "Wojewodztwa warminsko-", fontname="helv", fontsize=12)
        page.insert_text((72, 88), "mazurskiego i podlaskiego.", fontname="helv", fontsize=12)
        doc.save(path)

    data = Converter(ocr=False, pdf_backend=pdf_backend).convert(path)

    assert data["items"][0]["pages"] == ["Wojewodztwa warminsko-\nmazurskiego i podlaskiego.\n"]


def test_pdf_form_field(tmp_path, pdf_backend):
    path = tmp_path / "a.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 72), "Wykonawca dostarczy dokumenty.", fontname="helv", fontsize=12)
        widget = pymupdf.Widget()
        widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
        widget.field_name = "signature"
        widget.field_value = "Dokument podpisany przez Jan Kowalski"
        widget.rect = pymupdf.Rect(72, 200, 400, 230)
        page.add_widget(widget)
        doc.save(path)

    data = Converter(ocr=False, pdf_backend=pdf_backend).convert(path)

    assert data["items"][0]["pages"] == ["Wykonawca dostarczy dokumenty.\nDokument podpisany przez Jan Kowalski\n"]


def test_pdf_free_text(tmp_path, pdf_backend):
    path = tmp_path / "a.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 72), "Wykonawca dostarczy dokumenty.", fontname="helv", fontsize=12)
        page.add_freetext_annot(pymupdf.Rect(72, 200, 400, 230), "Dokumentacja archiwalna", fontsize=12)
        doc.save(path)

    data = Converter(ocr=False, pdf_backend=pdf_backend).convert(path)

    assert data["items"][0]["pages"] == ["Wykonawca dostarczy dokumenty.\nDokumentacja archiwalna\n"]


def test_pdf_actual_text(tmp_path):
    path = tmp_path / "a.pdf"
    # A tagged page that draws its text as a shape and keeps it as a structure element's ActualText, like Word's PDFs
    # that draw text as images.
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 72), "Strona 1", fontname="helv", fontsize=12)
        contents = page.get_contents()[0]
        doc.update_stream(contents, doc.xref_stream(contents) + b"\n/P <</MCID 0>> BDC 0 g 72 100 200 12 re f EMC\n")
        root, element, parents = doc.get_new_xref(), doc.get_new_xref(), doc.get_new_xref()
        actual = "/ActualText (Wykonawca dostarczy dokumenty.)"
        doc.update_object(element, f"<</Type/StructElem/S/P/P {root} 0 R/Pg {page.xref} 0 R/K 0{actual}>>")
        doc.update_object(parents, f"<</Nums [0 [{element} 0 R]]>>")
        doc.update_object(root, f"<</Type/StructTreeRoot/K [{element} 0 R]/ParentTree {parents} 0 R>>")
        doc.xref_set_key(doc.pdf_catalog(), "StructTreeRoot", f"{root} 0 R")
        doc.xref_set_key(doc.pdf_catalog(), "MarkInfo", "<</Marked true>>")
        doc.xref_set_key(page.xref, "StructParents", "0")
        doc.save(path)

    data = Converter(ocr=False, pdf_backend="pypdfium2").convert(path)

    assert data["items"][0]["pages"] == ["Strona 1\nWykonawca dostarczy dokumenty.\n"]


def test_pdf_drawing(tmp_path, pdf_backend):
    path = tmp_path / "a.pdf"
    with pymupdf.open() as doc:
        doc.new_page(width=2000, height=1400)
        doc.save(path)

    data = Converter(pdf_backend=pdf_backend).convert(path)

    assert data["items"][0]["flags"] == ["drawing"]


def test_pdf_struck(tmp_path, pdf_backend):
    path = tmp_path / "a.pdf"
    before = "Wykonawca dostarczy "
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 72), f"{before}removed wymagane dokumenty.", fontname="helv", fontsize=12)
        # A strike through the middle of "removed", and an underline below "Wykonawca".
        x0 = 72 + pymupdf.get_text_length(before, fontname="helv", fontsize=12)
        x1 = x0 + pymupdf.get_text_length("removed", fontname="helv", fontsize=12)
        page.draw_line((x0, 68), (x1, 68))
        page.draw_line((72, 74), (130, 74))
        doc.save(path)

    data = Converter(pdf_backend=pdf_backend).convert(path)

    assert data["items"][0]["pages"] == [f"{before}[skreślono: removed] wymagane dokumenty.\n"]


def test_pdf_struck_annotation(tmp_path, pdf_backend):
    path = tmp_path / "a.pdf"
    before = "Wykonawca dostarczy "
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 72), f"{before}removed wymagane dokumenty.", fontname="helv", fontsize=12)
        x0 = 72 + pymupdf.get_text_length(before, fontname="helv", fontsize=12)
        x1 = x0 + pymupdf.get_text_length("removed", fontname="helv", fontsize=12)
        # Other annotations, around "Wykonawca", are ignored.
        page.add_rect_annot(pymupdf.Rect(72, 60, 130, 75))
        page.add_underline_annot(pymupdf.Rect(72, 60, 130, 75))
        page.add_strikeout_annot(pymupdf.Rect(x0, 60, x1, 75))
        doc.save(path)

    data = Converter(pdf_backend=pdf_backend).convert(path)

    assert data["items"][0]["pages"] == [f"{before}[skreślono: removed] wymagane dokumenty.\n"]


@pytest.fixture
def without_backends(monkeypatch):
    def missing(name):
        raise ModuleNotFoundError(name="pymupdf" if name.endswith("mupdf") else "pypdfium2")

    nutcracker.pdf.backend.cache_clear()
    monkeypatch.setattr(nutcracker.pdf.importlib, "import_module", missing)
    yield
    nutcracker.pdf.backend.cache_clear()


def test_pdf_without_backends(tmp_path, without_backends):
    path = tmp_path / "a.pdf"
    text_pdf(path, TEXT)

    data = Converter().convert(path)

    assert data["errors"] == [
        "a.pdf: UnavailableError: The pypdfium2 PDF backend isn't installed: pip install pypdfium2 pillow"
    ]


def test_pdf_backend_not_installed(without_backends):
    message = r"^The pymupdf PDF backend isn't installed: pip install opencontracting-nutcracker\[pymupdf\]$"
    with pytest.raises(ConversionError, match=message):
        Converter(pdf_backend="pymupdf")


def test_pdf_backend_unknown():
    with pytest.raises(ConversionError, match=r"^Unknown PDF backend 'fitz': choose from pypdfium2, pymupdf$"):
        Converter(pdf_backend="fitz")


@requires_ocr
@pytest.mark.parametrize("rotate", [0, 90])
def test_ocr(tmp_path, rotate, pdf_backend):
    path = tmp_path / "scan.pdf"
    scanned_pdf(path, rotate)

    data = Converter(ocr_dir=tmp_path / "ocr", pdf_backend=pdf_backend).convert(path)

    assert data["items"][0]["flags"] == ["ocr"]
    assert "specyfikacji" in data["items"][0]["pages"][0]


@requires_ocr
def test_ocr_image(tmp_path, pdf_backend):
    pdf = tmp_path / "scan.pdf"
    scanned_pdf(pdf)
    path = tmp_path / "scan.png"
    with pymupdf.open(pdf) as doc:
        doc[0].get_pixmap(dpi=100).save(path)

    data = Converter(pdf_backend=pdf_backend).convert(path)

    assert data["items"][0]["flags"] == ["ocr"]
    assert "specyfikacji" in data["items"][0]["pages"][0]


def test_image_without_ocr(tmp_path, pdf_backend):
    path = tmp_path / "blank.png"
    pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 10, 10), 0).save(path)

    data = Converter(ocr=False, pdf_backend=pdf_backend).convert(path)

    assert data["items"][0] == {"member": None, "pages": [""], "flags": ["no text"]}


@requires_ocr
def test_ocr_store_and_queue(tmp_path, pdf_backend):
    path = tmp_path / "scan.pdf"
    scanned_pdf(path)
    converter = Converter(
        ocr_dir=tmp_path / "ocr",
        ocr_queue_dir=tmp_path / "queue",
        cache_dir=tmp_path / "cache",
        pdf_backend=pdf_backend,
    )

    deferred = converter.convert(path)

    assert deferred["items"][0]["flags"] == ["no text"]
    [(queued, indexes)] = converter.ocr_queue
    assert queued.parent == tmp_path / "queue"
    assert indexes == [0]

    converter.save_ocr(queued.stem, converter.ocr_pages(queued, indexes))
    converter.ocr_queue_dir = None
    data = converter.convert(path)

    assert data["items"][0]["flags"] == ["ocr"]
    [folder] = (tmp_path / "ocr").iterdir()
    assert json.loads((folder / "tools.json").read_text())["tesseract"][0].startswith("tesseract ")
    assert list((tmp_path / "cache" / "conversion").rglob("*.json"))


def test_cache(tmp_path, monkeypatch):
    path = tmp_path / "a.txt"
    path.write_text("Text")
    converter = Converter(cache_dir=tmp_path / "cache")

    data = converter.convert(path)
    monkeypatch.setattr(converter, "_convert", None)

    assert converter.convert(path) == data
    with pytest.raises(TypeError):  # a cache miss calls _convert
        converter.convert(path, digests={path: "0" * 64})


def test_cache_by_name(tmp_path, monkeypatch):
    first = tmp_path / "001__a.txt"
    second = tmp_path / "002__a.txt"
    first.write_text("Text")
    second.write_text("Text")
    converter = Converter(cache_dir=tmp_path / "cache")

    data = converter.convert(first, names={first: "a.txt"})
    monkeypatch.setattr(converter, "_convert", None)

    assert converter.convert(second, names={second: "a.txt"}) == data
    with pytest.raises(TypeError):
        converter.convert(second)


@pytest.mark.parametrize(
    ("soffice", "choice", "expected"),
    [
        (None, None, "textutil 26.6"),
        ("/usr/bin/soffice", None, "LibreOffice 26"),
        ("/usr/bin/soffice", "textutil", "textutil 26.6"),
        (None, "libreoffice", None),
    ],
)
def test_tools_office_converter(monkeypatch, soffice, choice, expected):
    found = {"textutil": "/usr/bin/textutil", "soffice": soffice}

    def which(*commands):
        return next(filter(None, map(found.get, commands)), None)

    monkeypatch.setattr(nutcracker, "which", which)
    monkeypatch.setattr(nutcracker.word, "which", which)
    monkeypatch.setattr(nutcracker, "first_line", lambda *_: "LibreOffice 26" if soffice else None)
    monkeypatch.setattr(nutcracker.platform, "mac_ver", lambda: ("26.6", "", ""))
    nutcracker.tools.cache_clear()

    assert nutcracker.tools(ocr=False, office_converter_name=choice)["office converter"] == expected
    nutcracker.tools.cache_clear()


def test_office_converter_unknown():
    with pytest.raises(ConversionError, match=r"^Unknown office converter 'word': choose from libreoffice, textutil$"):
        Converter(office_converter="word")


@pytest.fixture
def stepping(monkeypatch):
    """Return the steps' tool versions, which tests can change, and the names of the files converted."""
    versions = {"pandoc": "pandoc 3"}
    converted = []
    monkeypatch.setattr(nutcracker, "step_version", lambda step, *_: [1, versions.get(step)])
    convert_file = Converter._convert_file  # noqa: SLF001

    def counting(self, path, tmp):
        converted.append(path.suffix)
        return convert_file(self, path, tmp)

    monkeypatch.setattr(Converter, "_convert_file", counting)
    return versions, converted


@requires_pandoc
def test_cache_steps(tmp_path, stepping):
    versions, converted = stepping
    write_docx(tmp_path / "a.docx", "<w:p><w:r><w:t>Umowa</w:t></w:r></w:p>")
    (tmp_path / "a.txt").write_text("Text")
    with zipfile.ZipFile(tmp_path / "a.zip", "w") as z:
        z.write(tmp_path / "a.docx", "a.docx")
        z.write(tmp_path / "a.txt", "a.txt")
    converter = Converter(cache_dir=tmp_path / "cache")
    for name in ("a.txt", "a.docx", "a.zip"):
        converter.convert(tmp_path / name)
    data = converter.convert(tmp_path / "a.zip")
    converted.clear()

    versions["pandoc"] = "pandoc 4"
    for name in ("a.txt", "a.docx", "a.zip"):
        converter.convert(tmp_path / name)

    # Only the files that went through pandoc are converted again, including an archive's member.
    assert converted == [".docx", ".docx"]
    assert converter.convert(tmp_path / "a.zip") == data
    assert len(list((tmp_path / "cache" / "conversion").rglob("*.json"))) == 3


@requires_libreoffice
def test_cache_steps_fallback(tmp_path, monkeypatch, stepping):
    def fail(path):
        raise AssertionError

    path = tmp_path / "a.xlsx"
    openpyxl.Workbook().save(path)
    path = path.rename(tmp_path / "a.xls")
    monkeypatch.setattr(nutcracker.xlrd, "open_workbook", fail)
    converter = Converter(cache_dir=tmp_path / "cache")

    converter.convert(path)
    record = json.loads(next((tmp_path / "cache" / "conversion").rglob("*.json")).read_text())

    assert list(record["items"][0]) == ["libreoffice", "openpyxl", "sheet", "xlrd"]


def test_cache_version_3(tmp_path, stepping):
    _, converted = stepping
    with zipfile.ZipFile(tmp_path / "a.zip", "w") as z:
        z.writestr("a.txt", "Text")
        z.writestr("b.xml", "<b>")
    (tmp_path / "c.txt").write_text("Text")
    converter = Converter(cache_dir=tmp_path / "cache")
    archive = {
        "items": [{"member": "a.txt", "pages": ["Cached"], "flags": [""]}],
        "errors": ["b.xml: ParseError: cached"],
        "skipped": [],
    }
    single = {"items": [{"member": None, "pages": ["Cached"], "flags": [""]}], "errors": [], "skipped": []}
    legacy = {}
    for name, data in (("a.zip", archive), ("c.txt", single)):
        legacy[name] = converter._legacy_cache_path([tmp_path / name], {}, {})  # noqa: SLF001
        legacy[name].parent.mkdir(parents=True, exist_ok=True)
        legacy[name].write_text(json.dumps(data))

    # A cached conversion is moved. An archive's cached errors are converted again, but not its items.
    assert converter.convert(tmp_path / "c.txt") == single
    assert converter.convert(tmp_path / "a.zip")["items"] == archive["items"]
    assert converter.convert(tmp_path / "a.zip")["errors"][0].startswith("b.xml: ParseError: no element found")
    assert converted == [".xml"]
    assert not any(path.exists() for path in legacy.values())


def test_cache_version_3_moved_by_another_process(tmp_path, monkeypatch, stepping):
    _, converted = stepping
    path = tmp_path / "c.txt"
    path.write_text("Text")
    converter, other = Converter(cache_dir=tmp_path / "cache"), Converter(cache_dir=tmp_path / "cache")
    legacy = converter._legacy_cache_path([path], {}, {})  # noqa: SLF001
    legacy.parent.mkdir(parents=True)
    single = {"items": [{"member": None, "pages": ["Cached"], "flags": [""]}], "errors": [], "skipped": []}
    legacy.write_text(json.dumps(single))
    read_text = Path.read_text

    def race(file, *args, **kwargs):
        # The other process moves the record just before this one reads it.
        if file == legacy:
            monkeypatch.setattr(Path, "read_text", read_text)
            assert other.convert(path) == single
        return read_text(file, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", race)

    assert converter.convert(path) == single
    assert converted == []


def test_cache_version_3_changed_step(tmp_path):
    path = tmp_path / "a.xlsx"
    wb = openpyxl.Workbook()
    wb.active.title = "First"
    wb.active.append(["x"])
    wb.save(path)
    converter = Converter(cache_dir=tmp_path / "cache")
    legacy = converter._legacy_cache_path([path], {}, {})  # noqa: SLF001
    legacy.parent.mkdir(parents=True)
    legacy.write_text(json.dumps({"items": [{"member": None, "pages": ["Cached"], "flags": [""]}], "errors": []}))

    # A step whose version is over 1 changed its output since output version 3, so the file is converted again.
    assert converter.convert(path)["items"][0]["pages"] == ["## Sheet: First\nx"]
    assert not legacy.exists()


def test_cache_without_unavailable_tool(tmp_path, monkeypatch):
    monkeypatch.setattr(nutcracker.word, "which", lambda *_: None)
    path = tmp_path / "a.doc"
    path.write_bytes(b"\xd0\xcf\x11\xe0")
    converter = Converter(cache_dir=tmp_path / "cache")

    data = converter.convert(path)

    # The missing tool is reported, and the conversion is tried again once it's installed.
    assert data["errors"] == [
        "a.doc: UnavailableError: textutil (macOS) or LibreOffice is needed to convert .doc files"
    ]
    assert not list((tmp_path / "cache").glob("conversion/*/*.json"))


def test_cache_with_failure(tmp_path):
    path = tmp_path / "a.xml"
    path.write_text("<a>")
    converter = Converter(cache_dir=tmp_path / "cache")

    converter.convert(path)

    # A file that fails to convert fails every time, so its failure is cached.
    assert len(list((tmp_path / "cache").glob("conversion/*/*.json"))) == 1


def test_pdf_text(tmp_path, pdf_backend):
    path = tmp_path / "a.pdf"
    text_pdf(path, "one", "two", "three")

    assert nutcracker.pdf_text(path, pdf_backend=pdf_backend) == ["one\n", "two\n", "three\n"]
    assert nutcracker.pdf_text(path.read_bytes(), 2, pdf_backend=pdf_backend) == ["one\n", "two\n"]


@pytest.mark.parametrize("source", [b"not a pdf", "missing.pdf"])
def test_pdf_text_error(tmp_path, pdf_backend, source):
    if isinstance(source, str):
        source = tmp_path / source

    with pytest.raises(ConversionError):
        nutcracker.pdf_text(source, pdf_backend=pdf_backend)


def two_page_scan(path):
    """Write a PDF of two scanned pages."""
    scanned_pdf(path.with_suffix(".1.pdf"))
    with pymupdf.open(path.with_suffix(".1.pdf")) as one, pymupdf.open() as doc:
        doc.insert_pdf(one)
        doc.insert_pdf(one)
        doc.save(path)


@pytest.fixture
def queueing(tmp_path, monkeypatch):
    """Return a function that makes a converter with an OCR queue, and the number of conversions."""
    calls = []
    convert = Converter._convert  # noqa: SLF001

    def counted(self, *args):
        calls.append(args[0])
        return convert(self, *args)

    monkeypatch.setattr(Converter, "_convert", counted)

    def make(*, queue=True):
        return Converter(
            ocr_dir=tmp_path / "ocr",
            ocr_queue_dir=tmp_path / "queue" if queue else None,
            cache_dir=tmp_path / "cache",
        )

    return make, calls


@requires_ocr
def test_ocr_queue_pending(tmp_path, queueing):
    make, calls = queueing
    path = tmp_path / "scan.pdf"
    two_page_scan(path)

    first = make()
    deferred = first.convert(path)
    [(queued, indexes)] = first.ocr_queue

    assert indexes == [0, 1]
    assert len(calls) == 1

    # Converted again before any OCR is saved, as after a restart: the same pages are queued, without converting.
    again = make()

    assert again.convert(path) == deferred
    assert again.ocr_queue == [(queued, [0, 1])]
    assert len(calls) == 1

    # Some OCR is saved, as when a restart interrupts the OCR: only the pages still missing are queued.
    again.save_ocr(queued.stem, {0: "Pierwsza strona dokumentu przetargowego"})
    again = make()
    again.convert(path)

    assert again.stored_ocr_pages(queued.stem) == {0}
    assert again.ocr_queue == [(queued, [1])]
    assert len(calls) == 1

    # All OCR is saved: the file is converted, and cached.
    again.save_ocr(queued.stem, {1: "Druga strona dokumentu przetargowego"})
    record = next((tmp_path / "cache" / "pending").rglob("*.json"))
    saved = record.read_text()
    done = make()
    data = done.convert(path)

    assert data["items"][0]["flags"] == ["ocr", "ocr"]
    assert done.ocr_queue == []
    assert len(calls) == 2
    assert not record.exists()

    # A pending record left by an interruption after the cache was written is ignored.
    record.write_text(saved)

    assert make().convert(path) == data
    assert len(calls) == 2


@requires_ocr
def test_ocr_queue_pending_without_queue(tmp_path, queueing):
    make, calls = queueing
    path = tmp_path / "scan.pdf"
    two_page_scan(path)
    make().convert(path)

    # Without a queue, the pending record is ignored, and pages missing from the OCR store are OCR'd.
    data = make(queue=False).convert(path)

    assert data["items"][0]["flags"] == ["ocr", "ocr"]
    assert len(calls) == 2


@requires_ocr
def test_ocr_queue_pending_file_gone(tmp_path, queueing):
    make, calls = queueing
    path = tmp_path / "scan.pdf"
    two_page_scan(path)
    first = make()
    first.convert(path)
    [(queued, _)] = first.ocr_queue
    queued.unlink()

    # The queued copy was removed, so the file is converted again, which copies it again.
    again = make()
    again.convert(path)

    assert again.ocr_queue == [(queued, [0, 1])]
    assert queued.exists()
    assert len(calls) == 2


def test_stored_ocr_pages_without_ocr_dir():
    assert Converter().stored_ocr_pages("0" * 64) == set()


@requires_ocr
def test_ocr_queue_links_files_and_copies_members(tmp_path):
    path = tmp_path / "scan.pdf"
    scanned_pdf(path)
    archive = tmp_path / "scans.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.write(path, "member.pdf")
    other = tmp_path / "other.pdf"
    scanned_pdf(other, rotate=90)
    converter = Converter(ocr_dir=tmp_path / "ocr", ocr_queue_dir=tmp_path / "queue")

    converter.convert(other)
    converter.convert(archive)
    [(linked, _), (copied, _)] = converter.ocr_queue

    # The file stays in place, so it's linked. The archive member is deleted after conversion, so it's copied.
    assert linked.is_symlink()
    assert linked.resolve() == other.resolve()
    assert not copied.is_symlink()
    assert copied.read_bytes() == path.read_bytes()


@pytest.mark.skipif(not shutil.which("tesseract"), reason="Tesseract is not installed")
@pytest.mark.parametrize("ocr_dir", [None, "ocr"])
def test_ocr_without_models(tmp_path, monkeypatch, ocr_dir):
    path = tmp_path / "scan.pdf"
    scanned_pdf(path)
    models = tmp_path / "tessdata"
    models.mkdir()
    monkeypatch.setenv("TESSDATA_PREFIX", str(models))

    converter = Converter(cache_dir=tmp_path / "cache", ocr_dir=ocr_dir and tmp_path / ocr_dir)
    data = converter.convert(path)

    message = f"Tesseract has no pol or osd model in {models} (see nutcracker --check)"
    assert data["errors"] == [f"scan.pdf: UnavailableError: {message}"]
    assert not list((tmp_path / "cache").rglob("*.json"))
