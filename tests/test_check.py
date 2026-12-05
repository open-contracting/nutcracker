import json
import sys

import pytest
from click.testing import CliRunner

from nutcracker import check
from nutcracker.__main__ import main

NOTHING = dict.fromkeys(
    ("nutcracker", "ocr", "pandoc", "7-zip", "unar", "textutil", "libreoffice", "pdf", "openpyxl", "xlrd")
)


@pytest.fixture
def installed(monkeypatch, tmp_path):
    def setup(*, rar=False, models=(), **found):
        for lang in models:
            (tmp_path / f"{lang}.traineddata").touch()
        monkeypatch.setattr(check, "which", found.get)
        monkeypatch.setattr(check.pdf, "tessdata", lambda: tmp_path)
        programs = {"soffice": found.get("libreoffice"), "textutil": found.get("textutil")}
        monkeypatch.setattr(check, "tools", lambda **_: NOTHING | found)
        monkeypatch.setattr(check, "textutil_version", lambda: found.get("textutil"))
        monkeypatch.setattr(check, "libreoffice_version", lambda: found.get("libreoffice"))
        monkeypatch.setattr(
            check, "archive_tools", lambda: {key: found.get(key) for key in ("7-zip", "unrar", "unar")}
        )
        monkeypatch.setattr(
            check.word, "which", lambda *commands: next(filter(None, map(programs.get, commands)), None)
        )
        monkeypatch.setattr(check.archive, "rar_codecs", lambda: rar)

    return setup


def test_nothing(installed):
    installed()

    result = check.check()

    assert "nutcracker" not in result["tools"]
    assert {suffix for suffix, converter in result["formats"].items() if converter} == {
        ".txt",
        ".xml",
        ".xlsx",
        ".xlsm",
        ".xls",
        ".zip",
    }
    assert len(result["problems"]) == 5
    assert result["notes"] == []


def test_linux(installed):
    installed(**{"ocr": "v1", "pandoc": "3", "7-zip": "23", "unar": "1", "libreoffice": "24", "pdf": "pymupdf 2.1"})

    result = check.check()

    assert result["formats"][".doc"] == "libreoffice, pandoc"
    assert result["formats"][".ods"] == "libreoffice, openpyxl"
    assert result["formats"][".rar"] == "7-zip, unar"
    assert result["formats"][".jpg"] == "pymupdf, tesseract"
    assert result["problems"] == []
    assert result["notes"] == []


@pytest.mark.parametrize(
    ("found", "rar", "expected"),
    [
        ({"7-zip": "26"}, True, "7-zip"),
        ({"7-zip": "26", "unar": "1"}, False, "7-zip, unar"),
        ({"7-zip": "26"}, False, None),
        ({"7-zip": "26", "unrar": "7", "unar": "1"}, False, "7-zip, unrar"),
        ({"unar": "1"}, False, None),
    ],
)
def test_rar(installed, found, rar, expected):
    installed(rar=rar, **found)

    result = check.check()

    assert result["formats"][".rar"] == expected
    assert any("RAR" in problem or "7-Zip isn't" in problem for problem in result["problems"]) == (expected is None)


def test_libreoffice_before_textutil(installed):
    installed(pandoc="3", textutil="26", libreoffice="26")

    result = check.check()

    assert result["formats"][".doc"] == "libreoffice, pandoc"
    assert result["notes"] == []


def test_textutil_without_libreoffice(installed):
    installed(pandoc="3", textutil="26")

    result = check.check()

    assert result["formats"][".doc"] == "textutil"
    assert len(result["notes"]) == 1


def test_rtf_without_office_converter(installed):
    installed(pandoc="3")

    result = check.check()

    assert result["formats"][".rtf"] == "pandoc"
    assert result["formats"][".doc"] is None


def test_command(installed):
    installed()

    result = CliRunner().invoke(main, ["--check", "--json"])

    assert result.exit_code == 1
    assert json.loads(result.stdout)["formats"][".pdf"] is None


def test_command_text(installed):
    installed(**{"ocr": "v1", "pandoc": "3", "7-zip": "26", "textutil": "26", "pdf": "pymupdf 2.1"}, rar=True)

    result = CliRunner().invoke(main, ["--check"])

    assert result.exit_code == 0
    assert "  .doc: textutil\n" in result.stdout
    assert "  unar: not installed\n" in result.stdout


def test_command_without_file():
    result = CliRunner().invoke(main, [])

    assert result.exit_code == 2
    assert "Missing argument 'FILE'." in result.stderr


def test_textutil_chosen(installed):
    installed(pandoc="3", textutil="26", libreoffice="26")

    result = check.check(office_converter="textutil")

    assert result["formats"][".doc"] == "textutil"
    assert len(result["notes"]) == 1


def test_office_converter_not_installed(installed):
    installed(pandoc="3", textutil="26")

    result = check.check(office_converter="libreoffice")

    assert result["formats"][".doc"] is None
    assert "The libreoffice office converter isn't installed, so .doc and .ods files fail." in result["problems"]


def test_tesseract_not_installed(installed):
    installed(**{"pandoc": "3", "7-zip": "26", "libreoffice": "24", "pdf": "pypdfium2 5"}, rar=True)

    result = check.check()

    assert result["formats"][".pdf"] == "pypdfium2"
    assert result["formats"][".jpg"] is None
    assert result["problems"] == [
        "Tesseract isn't installed, so PDF pages without a text layer, and images, fail, unless OCR is off (--no-ocr)."
    ]


def test_tesseract_without_polish(installed, tmp_path):
    installed(
        **{"tesseract": "/usr/bin/tesseract", "pandoc": "3", "7-zip": "26", "libreoffice": "24", "pdf": "pypdfium2 5"},
        rar=True,
        models=("eng", "osd"),
    )

    result = check.check()

    assert len(result["problems"]) == 1
    assert result["problems"][0].startswith(f"Tesseract has no pol model in {tmp_path}, so PDF pages")
    assert "set TESSDATA_PREFIX to the new folder." in result["problems"][0]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no execute permission")
def test_command_not_executable(monkeypatch, tmp_path):
    # A command that the OS refuses to run, like a file without execute permission in PATH, isn't installed.
    for name in ("7zz", "unar", "unrar"):
        (tmp_path / name).touch()
    monkeypatch.setenv("PATH", str(tmp_path))

    result = check.check()

    assert result["tools"]["7-zip"] is None
    assert result["formats"][".7z"] is None
