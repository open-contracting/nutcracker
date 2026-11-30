"""Report the tools that are installed, and how each format is converted with them."""

from nutcracker import OUTPUT_VERSION, archive, textutil_version, tools
from nutcracker.util import ARCHIVES, CONVERTIBLE, IMAGES


def check(pdf_backend=None):
    """
    Return the installed tools, how each format is converted, and what fails or differs for lack of a tool.

    :returns: a dict with ``output_version``; ``tools``, the version of each tool, or ``None`` if not installed;
        ``formats``, the tools that convert each format, or ``None`` if it fails; ``problems``, what fails; and
        ``notes``, what converts differently than on other platforms
    :param pdf_backend: the PDF backend's name (default: the first installed)
    """
    found = {key: value for key, value in tools(ocr=True, pdf_backend_name=pdf_backend).items() if key != "nutcracker"}
    found.setdefault("unrar", None)
    # tools() omits textutil if LibreOffice is installed, as it is then unused.
    found["textutil"] = textutil_version()
    has = {key: value is not None for key, value in found.items()}
    rar = has["7-zip"] and archive.rar_codecs()
    reader = found["pdf"].split()[0] if found["pdf"] else None

    if has["libreoffice"]:
        doc = rtf = "libreoffice, pandoc" if has["pandoc"] else None
        ods = "libreoffice, openpyxl"
    elif has["textutil"]:
        doc = rtf = ods = "textutil"
    else:
        doc = ods = None
        rtf = "pandoc" if has["pandoc"] else None

    formats = {}
    for suffix in sorted(CONVERTIBLE | ARCHIVES):
        if suffix == ".pdf":
            converter = (f"{reader}, tesseract" if has["ocr"] else reader) if reader else None
        elif suffix in IMAGES:
            converter = f"{reader}, tesseract" if reader and has["ocr"] else None
        elif suffix in {".docx", ".docm", ".pptx", ".html", ".htm"}:
            converter = "pandoc" if has["pandoc"] else None
        elif suffix in {".rtf", ".odt"}:
            converter = rtf
        elif suffix == ".doc":
            converter = doc
        elif suffix == ".ods":
            converter = ods
        elif suffix in {".xlsx", ".xlsm"}:
            converter = "openpyxl"
        elif suffix == ".xls":
            converter = "xlrd"
        elif suffix == ".zip":
            converter = "python, 7-zip" if has["7-zip"] else "python"
        elif suffix == ".rar":
            if rar or not has["7-zip"]:
                converter = "7-zip" if rar else None
            else:
                converter = "7-zip, unrar" if has["unrar"] else "7-zip, unar" if has["unar"] else None
        elif suffix in ARCHIVES:
            converter = "7-zip" if has["7-zip"] else None
        else:
            converter = "python"
        formats[suffix] = converter

    problems = []
    if not reader:
        problems.append(
            f"The {pdf_backend} PDF backend isn't installed, so PDFs and images fail."
            if pdf_backend
            else "Neither pypdfium2 nor PyMuPDF is installed, so PDFs and images fail. "
            "Run: pip install pypdfium2 pillow"
        )
    if not has["ocr"]:
        problems.append(
            "Tesseract, or its Polish (pol) or orientation (osd) model, isn't installed, so PDF pages without a text "
            "layer, and images, fail, unless OCR is off (--no-ocr)."
        )
    if not has["pandoc"]:
        problems.append("pandoc isn't installed, so .docx, .docm, .pptx, .html and .htm files fail.")
    if not has["7-zip"]:
        problems.append(
            "7-Zip isn't installed, so .7z, .rar and split archives fail, as do ZIPs that Python can't read."
        )
    elif not rar and not has["unrar"] and not has["unar"]:
        problems.append(
            "This 7-Zip has no RAR codecs, and neither unrar nor The Unarchiver (unar) is installed, so compressed "
            "RAR archives fail."
        )
    if not has["textutil"] and not has["libreoffice"]:
        problems.append("Neither textutil nor LibreOffice is installed, so .doc and .ods files fail.")
    elif has["libreoffice"] and not has["pandoc"]:
        problems.append("LibreOffice converts .doc, .rtf and .odt files to .docx for pandoc, which isn't installed.")

    notes = []
    if has["textutil"] and not has["libreoffice"]:
        notes.append(
            "textutil converts .doc, .rtf, .odt and .ods files, as LibreOffice isn't installed. Its text differs from "
            "LibreOffice's, which is used where installed."
        )

    return {"output_version": OUTPUT_VERSION, "tools": found, "formats": formats, "problems": problems, "notes": notes}
