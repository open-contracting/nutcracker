"""Command-line interface."""

import json
import sys
from pathlib import Path

import click

from nutcracker import Converter, render
from nutcracker import check as checks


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
@click.option("--check", is_flag=True, help="Report the installed tools and how each format is converted, and exit.")
@click.option("--json", "as_json", is_flag=True, help="With --check, report as JSON.")
def main(file, parts, no_ocr, cache_dir, ocr_dir, check, as_json):
    """
    Convert FILE to text, and print it.

    If FILE is an archive, print each member's text after a "# member" line. If FILE is the entry point of a split
    archive, PARTS are its other volumes. Errors are printed to standard error.

    With --check, report the tools found and what fails without the missing ones. The exit status is 1 if anything
    fails.
    """
    if check:
        report(as_json)
    if file is None:
        raise click.UsageError("Missing argument 'FILE'.")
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


def report(as_json):
    """Print the tools found, how each format is converted, and the problems and notes, and exit."""
    result = checks.check()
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
