import zipfile

from click.testing import CliRunner

from nutcracker.__main__ import main


def test_file(tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("Text")

    result = CliRunner().invoke(main, [str(path), "--no-ocr", "--cache-dir", str(tmp_path / "cache")])

    assert result.exit_code == 0
    assert result.stdout == "Text\n"


def test_cache_dir_envvar(tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("Text")
    cache = tmp_path / "cache"

    result = CliRunner(env={"NUTCRACKER_CACHE_DIR": str(cache)}).invoke(main, [str(path), "--no-ocr"])

    assert result.exit_code == 0
    assert result.stdout == "Text\n"
    assert list(cache.glob("conversion/*/*.json"))


def test_archive(tmp_path):
    path = tmp_path / "a.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("a.txt", "One")
        z.writestr("b.xml", "<b>")
        z.writestr("c.dwg", "")

    result = CliRunner().invoke(main, [str(path)])

    assert result.exit_code == 1
    assert result.stdout == "# a.txt\nOne\n"
    assert result.stderr == "error: b.xml: ParseError: no element found: line 1, column 3\nskipped: c.dwg\n"
