"""Command-line interface."""

import sys
from pathlib import Path

import click

from nutcracker import Converter, render


@click.command()
@click.argument("file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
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
def main(file, parts, no_ocr, cache_dir, ocr_dir):
    """
    Convert FILE to text, and print it.

    If FILE is an archive, print each member's text after a "# member" line. If FILE is the entry point of a split
    archive, PARTS are its other volumes. Errors are printed to standard error.
    """
    converter = Converter(cache_dir=cache_dir, ocr_dir=ocr_dir, ocr=not no_ocr)
    data = converter.convert(file, parts)
    for item in data["items"]:
        header = f"# {item['member']}" if item["member"] else None
        click.echo(render(item["pages"], item["flags"], header), nl=False)
    for error in data["errors"]:
        click.echo(f"error: {error}", err=True)
    for skipped in data["skipped"]:
        click.echo(f"skipped: {skipped}", err=True)
    sys.exit(1 if data["errors"] else 0)


if __name__ == "__main__":
    main()
