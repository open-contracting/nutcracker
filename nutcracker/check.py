"""Report the tools that are installed, and how each format is converted with them."""

from nutcracker import OUTPUT_VERSION, archive, archive_tools, libreoffice_version, pdf, textutil_version, tools, word
from nutcracker.exceptions import ConversionError
from nutcracker.util import ARCHIVES, CONVERTIBLE, IMAGES, which


def ocr_problem():
    """Return why OCR is unavailable and how to fix it, or ``None`` if Tesseract and its models are installed."""
    effect = "so PDF pages without a text layer, and images, fail, unless OCR is off (--no-ocr)."
    if not which("tesseract"):
        return f"Tesseract isn't installed, {effect}"
    try:
        folder = pdf.tessdata()
    except (ConversionError, TypeError):
        return f"Tesseract doesn't run, {effect}"
    if missing := [lang for lang in pdf.MODELS if not (folder / f"{lang}.traineddata").is_file()]:
        names = " and ".join(f"{lang}.traineddata" for lang in missing)
        copy = "".join(f", copy {lang}.traineddata there from {folder}" for lang in pdf.MODELS if lang not in missing)
        return (
            f"Tesseract has no {' or '.join(missing)} model in {folder}, {effect} Install "
            f"{'it' if len(missing) == 1 else 'them'} with a package manager (like tesseract-ocr-pol or "
            f"tesseract-lang), or download {names} from https://github.com/tesseract-ocr/tessdata_fast to a new "
            f"folder{copy}, and set TESSDATA_PREFIX to the new folder."
        )
    return None


def check(pdf_backend=None, office_converter=None):
    """
    Return the installed tools, how each format is converted, and what fails or differs for lack of a tool.

    :returns: a dict with ``output_version``; ``tools``, the version of each tool, or ``None`` if not installed;
        ``formats``, the tools that convert each format, or ``None`` if it fails; ``problems``, what fails; and
        ``notes``, what converts differently than on other platforms
    :param pdf_backend: the PDF backend's name (default: pypdfium2)
    :param office_converter: the office converter's name (default: LibreOffice if installed, else textutil)
    """
    found = {
        key: value
        for key, value in tools(ocr=True, pdf_backend_name=pdf_backend, office_converter_name=office_converter).items()
        if key != "nutcracker"
    }
    # tools() has no archive tools, and only the office converter that's used.
    found |= archive_tools()
    found["libreoffice"] = libreoffice_version()
    found["textutil"] = textutil_version()
    problems = []
    try:
        office = word.office_converter(office_converter)
    except ConversionError as e:
        office = None
        problems.append(f"{e}, so .doc and .ods files fail.")
    has = {key: value is not None for key, value in found.items()}
    rar = has["7-zip"] and archive.rar_codecs()
    reader = found["pdf"].split()[0] if found["pdf"] else None

    if office == "libreoffice":
        doc = rtf = "libreoffice, pandoc" if has["pandoc"] else None
        ods = "libreoffice, openpyxl"
    elif office == "textutil":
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

    if not reader:
        name = pdf_backend or "pypdfium2"
        problems.append(
            f"The {name} PDF backend isn't installed, so PDFs and images fail. Run: {pdf.REQUIREMENTS[name][1]}"
        )
    if not has["ocr"] and (problem := ocr_problem()):
        problems.append(problem)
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
    if not office and not office_converter:
        problems.append("Neither textutil nor LibreOffice is installed, so .doc and .ods files fail.")
    elif office == "libreoffice" and not has["pandoc"]:
        problems.append("LibreOffice converts .doc, .rtf and .odt files to .docx for pandoc, which isn't installed.")

    notes = []
    if office == "textutil":
        notes.append(
            "textutil converts .doc, .rtf, .odt and .ods files. Its text differs from LibreOffice's, which is used "
            "by default where installed."
        )

    return {"output_version": OUTPUT_VERSION, "tools": found, "formats": formats, "problems": problems, "notes": notes}
