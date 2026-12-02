import shutil
import subprocess
import zipfile

import pytest

from nutcracker import archive

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

requires_pandoc = pytest.mark.skipif(not shutil.which("pandoc"), reason="pandoc is not installed")
requires_7zip = pytest.mark.skipif(not shutil.which(archive.seven_zip()), reason="7-Zip is not installed")


requires_rar = pytest.mark.skipif(
    not shutil.which(archive.seven_zip())
    or not (shutil.which("unrar") or shutil.which("unar") or archive.rar_codecs()),
    reason="7-Zip, or a RAR decompressor (7-Zip's RAR codecs, unrar or The Unarchiver), is not installed",
)
requires_word = pytest.mark.skipif(
    not any(shutil.which(command) for command in ("textutil", "soffice", "libreoffice")),
    reason="textutil and LibreOffice are not installed",
)
requires_textutil = pytest.mark.skipif(not shutil.which("textutil"), reason="textutil is not installed")
requires_libreoffice = pytest.mark.skipif(
    not any(shutil.which(command) for command in ("soffice", "libreoffice")), reason="LibreOffice is not installed"
)


def has_polish_ocr():
    if not shutil.which("tesseract"):
        return False
    result = subprocess.run(["tesseract", "--list-langs"], capture_output=True, check=False)
    return b"\npol" in result.stdout


requires_ocr = pytest.mark.skipif(not has_polish_ocr(), reason="Tesseract or its Polish model is not installed")


def write_docx(path, body, numbering=None, styles=None):
    """Write a minimal docx with the given w:body content, and optional numbering and styles parts."""
    rels = [("rId1", "styles", "styles.xml")] if styles else []
    if numbering:
        rels.append(("rId2", "numbering", "numbering.xml"))
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            "</Types>",
        )
        z.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Target="word/document.xml" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"/>'
            "</Relationships>",
        )
        z.writestr(
            "word/_rels/document.xml.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(
                f'<Relationship Id="{rid}" Target="{target}" '
                f'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/{kind}"/>'
                for rid, kind, target in rels
            )
            + "</Relationships>",
        )
        z.writestr("word/document.xml", f'<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>')
        if numbering:
            z.writestr("word/numbering.xml", f'<w:numbering xmlns:w="{W}">{numbering}</w:numbering>')
        if styles:
            z.writestr("word/styles.xml", f'<w:styles xmlns:w="{W}">{styles}</w:styles>')
