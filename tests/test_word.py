import subprocess
import sys

import pytest

from nutcracker import Converter, word
from nutcracker.exceptions import TimeoutConversionError
from nutcracker.util import UNAVAILABLE, run, use
from nutcracker.word import format_number, level_label
from tests import requires_pandoc, requires_textutil, requires_word, write_docx

NUMBERING = """
<w:abstractNum w:abstractNumId="0">
  <w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/></w:lvl>
  <w:lvl w:ilvl="1"><w:start w:val="1"/><w:numFmt w:val="lowerLetter"/><w:lvlText w:val="%2)"/></w:lvl>
</w:abstractNum>
<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>
"""


def paragraph(text, ilvl=None):
    num_pr = "" if ilvl is None else f'<w:pPr><w:numPr><w:ilvl w:val="{ilvl}"/><w:numId w:val="1"/></w:numPr></w:pPr>'
    return f"<w:p>{num_pr}<w:r><w:t>{text}</w:t></w:r></w:p>"


@pytest.mark.parametrize(
    ("n", "fmt", "expected"),
    [
        (3, "decimal", "3"),
        (3, "decimalZero", "03"),
        (3, "lowerLetter", "c"),
        (28, "lowerLetter", "bb"),
        (14, "upperRoman", "XIV"),
        (1994, "lowerRoman", "mcmxciv"),
        (0, "lowerRoman", "0"),
        (1, "bullet", ""),
        (2, "ordinal", "2"),
    ],
)
def test_format_number(n, fmt, expected):
    assert format_number(n, fmt) == expected


def test_level_label_legal():
    levels = {
        0: {"fmt": "upperRoman", "start": 1, "legal": False},
        1: {"fmt": "lowerLetter", "start": 1, "legal": True, "text": "%1.%2."},
    }

    assert level_label(levels[1], levels, {0: 2, 1: 3}) == "2.3."


@requires_pandoc
def test_docx_lists(tmp_path):
    path = tmp_path / "lists.docx"
    body = paragraph("Intro") + paragraph("One", 0) + paragraph("Sub", 1) + paragraph("Sub", 1) + paragraph("Two", 0)
    body += paragraph("Sub again", 1)
    write_docx(path, body, numbering=NUMBERING)

    data = Converter().convert(path)

    assert data["errors"] == []
    assert data["items"][0]["pages"][0].split("\n\n") == [
        "Intro",
        "1. One",
        "a) Sub",
        "b) Sub",
        "2. Two",
        "a) Sub again\n",
    ]


@requires_pandoc
def test_docx_list_starting_below_level_0(tmp_path):
    path = tmp_path / "lists.docx"
    levels = "".join(
        f'<w:lvl w:ilvl="{i}"><w:start w:val="1"/><w:numFmt w:val="decimal"/>'
        f'<w:lvlText w:val="{".".join(f"%{j + 1}" for j in range(i + 1))}{"." if i == 0 else ""}"/></w:lvl>'
        for i in range(3)
    )
    numbering = "".join(f'<w:abstractNum w:abstractNumId="{i}">{levels}</w:abstractNum>' for i in range(2))
    numbering += "".join(f'<w:num w:numId="{i + 1}"><w:abstractNumId w:val="{i}"/></w:num>' for i in range(2))
    body = "".join(
        f'<w:p><w:pPr><w:numPr><w:ilvl w:val="{ilvl}"/><w:numId w:val="{num_id}"/></w:numPr></w:pPr>'
        f"<w:r><w:t>{text}</w:t></w:r></w:p>"
        for text, num_id, ilvl in [("A", 1, 0), ("B", 1, 1), ("C", 2, 2), ("D", 2, 1), ("E", 2, 2), ("F", 2, 0)]
    )
    write_docx(path, body, numbering=numbering)

    data = Converter().convert(path)

    assert data["items"][0]["pages"][0].split("\n\n") == ["1. A", "1.1 B", "1.1.1 C", "1.2 D", "1.2.1 E", "2. F\n"]


@requires_pandoc
def test_docx_strikethrough(tmp_path):
    path = tmp_path / "strike.docx"
    write_docx(
        path,
        "<w:p><w:r><w:t xml:space='preserve'>Kept </w:t></w:r>"
        "<w:r><w:rPr><w:strike/></w:rPr><w:t xml:space='preserve'>removed </w:t></w:r>"
        "<w:bookmarkStart w:id='0' w:name='x'/>"
        "<w:r><w:rPr><w:rStyle w:val='Struck'/></w:rPr><w:t>text</w:t></w:r>"
        "<w:r><w:t xml:space='preserve'> kept.</w:t></w:r></w:p>",
        styles="<w:style w:type='character' w:styleId='Struck'><w:rPr><w:strike/></w:rPr></w:style>",
    )

    data = Converter().convert(path)

    assert data["items"][0]["pages"] == ["Kept [skreślono: removed text] kept.\n"]


@requires_pandoc
def test_docx_tracked_changes(tmp_path):
    path = tmp_path / "tracked.docx"
    write_docx(
        path,
        "<w:p><w:r><w:t xml:space='preserve'>Within </w:t></w:r>"
        "<w:del w:id='1' w:author='a'><w:r><w:delText xml:space='preserve'>14 </w:delText></w:r></w:del>"
        "<w:bookmarkStart w:id='0' w:name='x'/>"
        "<w:del w:id='2' w:author='a'><w:r><w:delText>days</w:delText></w:r></w:del>"
        "<w:ins w:id='3' w:author='a'><w:r><w:t>30</w:t></w:r>"
        "<w:del w:id='4' w:author='b'><w:r><w:delText xml:space='preserve'> or 40</w:delText></w:r></w:del></w:ins>"
        "<w:ins w:id='5' w:author='a'><w:r><w:t xml:space='preserve'> days</w:t></w:r></w:ins>"
        "<w:r><w:t xml:space='preserve'> of </w:t></w:r>"
        "<w:moveFromRangeStart w:id='6' w:name='move1'/>"
        "<w:moveFrom w:id='7' w:author='a'><w:r><w:t xml:space='preserve'>the </w:t></w:r></w:moveFrom>"
        "<w:moveFrom w:id='8' w:author='a'><w:r><w:t>contract</w:t></w:r></w:moveFrom>"
        "<w:moveFromRangeEnd w:id='6'/>"
        "<w:r><w:t>.</w:t></w:r></w:p>"
        "<w:p><w:moveToRangeStart w:id='9' w:name='move1'/>"
        "<w:moveTo w:id='10' w:author='a'><w:r><w:t>the contract</w:t></w:r></w:moveTo>"
        "<w:moveToRangeEnd w:id='9'/></w:p>",
    )

    data = Converter().convert(path)

    assert data["items"][0]["pages"][0].split("\n\n") == [
        "Within [usunięto: 14 days][dodano: 30 days] of [przeniesiono stąd: the contract].",
        "[przeniesiono tutaj: the contract]\n",
    ]


@requires_pandoc
def test_malformed_docx(tmp_path):
    path = tmp_path / "empty.docx"
    path.write_bytes(b"")

    data = Converter().convert(path)

    assert data["items"] == []
    assert data["errors"][0].startswith("empty.docx: ConversionError: ")


@requires_word
@requires_pandoc
def test_rtf_strikethrough(tmp_path):
    path = tmp_path / "strike.rtf"
    path.write_text(r"{\rtf1\ansi Kept {\strike removed} kept.\par}")

    data = Converter().convert(path)

    assert data["items"][0]["pages"] == ["Kept [skreślono: removed] kept.\n"]


@requires_word
@requires_pandoc
def test_rtf(tmp_path):
    path = tmp_path / "plain.rtf"
    path.write_text(r"{\rtf1\ansi Plain text.\par}")

    data = Converter().convert(path)

    assert data["items"][0]["pages"] == ["Plain text.\n"]


@requires_word
@requires_pandoc
def test_odt(tmp_path):
    rtf = tmp_path / "plain.rtf"
    rtf.write_text(r"{\rtf1\ansi Plain text.\par}")
    path = tmp_path / "plain.odt"
    subprocess.run(["pandoc", "-o", str(path), str(rtf)], check=True)

    data = Converter().convert(path)

    assert data["items"][0]["pages"] == ["Plain text.\n"]


@requires_pandoc
@pytest.mark.parametrize("suffix", [".rtf", ".odt"])
def test_without_word_converters(tmp_path, monkeypatch, suffix):
    monkeypatch.setattr("nutcracker.word.which", lambda *_: None)
    rtf = tmp_path / "plain.rtf"
    rtf.write_text(r"{\rtf1\ansi Plain text.\par}")
    path = tmp_path / f"a{suffix}"
    subprocess.run(["pandoc", "-o", str(path), str(rtf)], check=True)

    data = Converter().convert(path)

    assert data["items"][0]["pages"] == ["Plain text.\n"]


def test_doc_without_word_converters(tmp_path, monkeypatch):
    monkeypatch.setattr("nutcracker.word.which", lambda *_: None)
    path = tmp_path / "a.doc"
    path.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")

    data = Converter().convert(path)

    assert data["errors"] == [
        "a.doc: UnavailableError: textutil (macOS) or LibreOffice is needed to convert .doc files"
    ]


@requires_pandoc
def test_html(tmp_path):
    path = tmp_path / "page.htm"
    path.write_text("<html><body><h1>Title</h1><p>Body</p></body></html>")

    data = Converter().convert(path)

    assert data["items"][0]["pages"] == ["Title\n\nBody\n"]


def test_run_cache_timeout():
    token = UNAVAILABLE.set(False)
    try:
        with pytest.raises(TimeoutConversionError, match=r"didn't finish in 0\.1 s"):
            run([sys.executable, "-c", "import time; time.sleep(5)"], timeout=0.1, cache_timeout=True)
        assert not UNAVAILABLE.get()
    finally:
        UNAVAILABLE.reset(token)


@pytest.fixture
def libreoffice_timeout(monkeypatch):
    calls = []

    def convert_libreoffice(path, tmp, fmt):
        use("libreoffice")
        calls.append(path.suffix)
        raise TimeoutConversionError("soffice didn't finish in 600 s")

    monkeypatch.setattr(word, "convert_libreoffice", convert_libreoffice)
    monkeypatch.setattr(word, "office_converter", lambda name=None: name or "libreoffice")
    return calls


@requires_textutil
@requires_pandoc
def test_libreoffice_timeout_textutil(tmp_path, libreoffice_timeout):
    path = tmp_path / "plain.rtf"
    path.write_text(r"{\rtf1\ansi Plain text.\par}")
    converter = Converter(cache_dir=tmp_path / "cache")

    data = converter.convert(path)

    assert data["items"][0]["pages"] == ["Plain text.\n"]
    assert converter.convert(path) == data
    assert libreoffice_timeout == [".rtf"]


def test_libreoffice_timeout_cached(tmp_path, libreoffice_timeout):
    path = tmp_path / "plain.rtf"
    path.write_text(r"{\rtf1\ansi Plain text.\par}")
    converter = Converter(cache_dir=tmp_path / "cache", office_converter="libreoffice")

    data = converter.convert(path)

    assert data["errors"] == ["plain.rtf: TimeoutConversionError: soffice didn't finish in 600 s"]
    assert converter.convert(path) == data
    assert libreoffice_timeout == [".rtf"]


@requires_pandoc
def test_pandoc_tables_html(tmp_path):
    path = tmp_path / "tables.md"
    path.write_text(
        """Before.[^1]

+-------+---------------------+
| Name  | Value               |
+=======+=====================+
| A & B | x < y\\              |
|       | next, H~2~O         |
+-------+---------------------+
| Merged across               |
+-------+---------------------+
| C     | One.                |
|       | Same paragraph.     |
|       |                     |
|       | After.[^2]          |
+-------+---------------------+

[^1]: First.
[^2]: Second.
"""
    )

    pages, _ = word.convert_pandoc(path, "markdown")

    assert pages == [
        """Before.[1]

<table>
<thead>
<tr>
<th>Name</th>
<th>Value</th>
</tr>
</thead>
<tbody>
<tr>
<td>A & B</td>
<td>x < y
next, H₂O</td>
</tr>
<tr>
<td colspan="2">Merged across</td>
</tr>
<tr>
<td>C</td>
<td>One. Same paragraph.

After.[2]</td>
</tr>
</tbody>
</table>

[1] First.

[2] Second.
"""
    ]
