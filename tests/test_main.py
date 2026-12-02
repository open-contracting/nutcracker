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


def test_help():
    result = CliRunner().invoke(main, ["--help"])

    assert result.exit_code == 0
    # Click keeps the markers' lines as written.
    assert "\n    [skreślono: ...]      around struck-through (deleted) text\n" in result.stdout
    assert "NUTCRACKER_CACHE_DIR" in result.stdout


def test_extract_threads(monkeypatch, tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("Text")
    threads = []
    monkeypatch.setattr("nutcracker.__main__.Converter", lambda **kwargs: threads.append(kwargs["extract_threads"]))

    CliRunner(env={"NUTCRACKER_EXTRACT_THREADS": "2"}).invoke(main, [str(path)])
    CliRunner().invoke(main, [str(path)])

    assert threads == [2, 1]


def test_extract_threads_invalid(tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("Text")

    result = CliRunner().invoke(main, [str(path), "--extract-threads", "0"])

    assert result.exit_code == 2
