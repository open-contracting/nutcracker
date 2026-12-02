"""Command-line interface."""

import json
import sys
from pathlib import Path

import click

from nutcracker import Converter, pdf, render, word
from nutcracker import check as checks
from nutcracker.exceptions import ConversionError


@click.command()
@click.argument("file", required=False, type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.argument("parts", nargs=-1, type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--no-ocr", is_flag=True, help="Don't OCR pages without a text layer, or images.")
@click.option(
    "--cache-dir",
    type=click.Path(file_okay=False, path_type=Path),
    envvar="NUTCRACKER_CACHE_DIR",
    show_envvar=True,
    help="Cache conversions here.",
)
@click.option(
    "--ocr-dir",
    type=click.Path(file_okay=False, path_type=Path),
    envvar="NUTCRACKER_OCR_DIR",
    show_envvar=True,
    help="Store OCR text here.",
)
@click.option(
    "--pdf-backend",
    type=click.Choice(list(pdf.BACKENDS)),
    envvar="NUTCRACKER_PDF_BACKEND",
    show_envvar=True,
    help="Read PDFs and images with this library (default: pypdfium2).",
)
@click.option(
    "--office-converter",
    type=click.Choice(list(word.OFFICE_CONVERTERS)),
    envvar="NUTCRACKER_OFFICE_CONVERTER",
    show_envvar=True,
    help="Convert .doc, .rtf, .odt and .ods files with this program (default: LibreOffice if installed, else "
    "textutil).",
)
@click.option(
    "--extract-threads",
    type=click.IntRange(min=1),
    default=1,
    envvar="NUTCRACKER_EXTRACT_THREADS",
    show_envvar=True,
    show_default=True,
    help="Extract archives with this many 7-Zip threads. Each can take hundreds of megabytes of memory.",
)
@click.option("--check", is_flag=True, help="Report the installed tools and how each format is converted, and exit.")
@click.option("--json", "as_json", is_flag=True, help="With --check, report as JSON.")
def main(file, parts, no_ocr, cache_dir, ocr_dir, pdf_backend, office_converter, extract_threads, check, as_json):
    """
    Convert FILE to text, and print it.

    FILE can be a PDF; an image (OCR'd); a Word (.docx, .docm, .doc), OpenDocument (.odt, .ods), RTF, HTML, PowerPoint
    (.pptx), Excel (.xlsx, .xlsm, .xls), XML or text file; or an archive (.zip, .7z, .rar, or a split archive's first
    volume, whose other volumes are PARTS). Archives are opened recursively, and each member's text is printed after a
    "# member" line. Members in other formats, like CAD drawings, are skipped.

    \b
    Markers in the text:
      [page N]              before each page, if there are many
      [page N: ocr]         before a page whose text is from OCR, which can misread characters
      [page N: no text]     before a page without text, like a scan with OCR off (--no-ocr)
      [page N: drawing]     before a page larger than A3 without text, like a technical drawing
      [skreślono: ...]      around struck-through (deleted) text
      [usunięto: ...]       around text deleted with Word's tracked changes
      [dodano: ...]         around text inserted with Word's tracked changes
      [przeniesiono stąd: ...], [przeniesiono tutaj: ...]   around text moved with Word's tracked changes
      ## Sheet: NAME        before each sheet of a spreadsheet
      [previous row repeated N times], [truncated after N of M rows]   in long sheets

    Errors ("error: ...") and skipped members ("skipped: ...") are printed to standard error. The exit status is 0 if
    everything converted, 1 if any file or member failed (the others are still printed), and 2 for a usage error.

    Some formats need command-line tools: pandoc, Tesseract (with its pol and osd models), 7-Zip, LibreOffice or
    textutil, and unrar or The Unarchiver. Run "nutcracker --check" to see which are installed and which formats fail
    without them, and add --json for a report that a script can read. Its exit status is 1 if any format fails.

    With --cache-dir, conversions are cached by the files' contents and the tools' versions. With --ocr-dir, OCR text
    is stored by page, and reused if the file is renamed or repacked. A large archive with scans can take minutes to
    convert, so set both to avoid repeating the work.
    """  # noqa: D301 # click's \b (a backspace) stops it rewrapping a paragraph
    if check:
        report(as_json, pdf_backend, office_converter)
    if file is None:
        raise click.UsageError("Missing argument 'FILE'.")
    try:
        converter = Converter(
            cache_dir=cache_dir,
            ocr_dir=ocr_dir,
            ocr=not no_ocr,
            pdf_backend=pdf_backend,
            office_converter=office_converter,
            extract_threads=extract_threads,
        )
    except ConversionError as e:
        raise click.UsageError(str(e)) from e
    data = converter.convert(file, parts)
    for item in data["items"]:
        header = f"# {item['member']}" if item["member"] else None
        click.echo(render(item["pages"], item["flags"], header), nl=False)
    for error in data["errors"]:
        click.echo(f"error: {error}", err=True)
    for skipped in data["skipped"]:
        click.echo(f"skipped: {skipped}", err=True)
    sys.exit(1 if data["errors"] else 0)


def report(as_json, pdf_backend=None, office_converter=None):
    """Print the tools found, how each format is converted, and the problems and notes, and exit."""
    result = checks.check(pdf_backend, office_converter)
    if as_json:
        click.echo(json.dumps(result, indent=2))
    else:
        click.echo(f"Output version: {result['output_version']}\n\nTools:")
        for name, version in result["tools"].items():
            click.echo(f"  {name}: {version or 'not installed'}")
        click.echo("\nFormats:")
        for suffix, converter in result["formats"].items():
            click.echo(f"  {suffix}: {converter or 'fails'}")
        for heading in ("problems", "notes"):
            if result[heading]:
                click.echo(f"\n{heading.capitalize()}:")
                for line in result[heading]:
                    click.echo(f"  - {line}")
    sys.exit(1 if result["problems"] else 0)


if __name__ == "__main__":
    main()
