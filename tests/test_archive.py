import base64
import io
import struct
import subprocess
import sys
import zipfile
import zlib

import pytest

from nutcracker import Converter, archive
from nutcracker.archive import list_7z, member_title, safe_member, seven_zip, zip_listing, zip_name
from nutcracker.exceptions import ConversionError
from tests import requires_7zip, requires_rar


def zip_bytes(members):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for name, content in members.items():
            z.writestr(name, content)
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("plain.txt", "plain.txt"),
        # A UTF-8 name read as cp852 by zip_name().
        ("Za┼é─ůcznik.pdf", "Załącznik.pdf"),
        # Bytes that 7-Zip couldn't decode, as U+EF00 + byte: UTF-8.
        ("Zacznik.pdf", "Załącznik.pdf"),
        # Windows-1250 bytes.
        ("Zacznik.pdf", "Załącznik.pdf"),
    ],
)
def test_member_title(name, expected):
    assert member_title(name) == expected


def unicode_path(name, raw, version=1):
    data = bytes([version]) + struct.pack("<I", zlib.crc32(raw)) + name.encode()
    return struct.pack("<HH", 0x7075, len(data)) + data


@pytest.mark.parametrize(
    ("raw", "flags", "extra", "expected"),
    [
        ("Załącznik.pdf".encode(), 0x800, b"", "Załącznik.pdf"),
        # UTF-8, with a Windows-1250 byte escaped as U+EF00 + byte.
        ("Załączniki/Nowobatycka.pdf".encode(), 0x800, b"", "Załączniki/Nowobałtycka.pdf"),
        # UTF-8 without the flag, from macOS archivers.
        ("Załącznik.pdf".encode(), 0, b"", "Załącznik.pdf"),
        # cp852, from Polish Windows archivers.
        ("Załącznik.pdf".encode("cp852"), 0, b"", "Załącznik.pdf"),
        # The Unicode Path field, with backslashes.
        (b"Zacznik.pdf", 0, unicode_path("dir\\Załącznik.pdf", b"Zacznik.pdf"), "dir/Załącznik.pdf"),
        # The Unicode Path field, for another name.
        ("Załącznik.pdf".encode("cp852"), 0, unicode_path("Other.pdf", b"other"), "Załącznik.pdf"),
        # The Unicode Path field, filled with the name read as cp437.
        (
            "Załącznik.pdf".encode("cp852"),
            0,
            unicode_path("Załącznik.pdf".encode("cp852").decode("cp437"), "Załącznik.pdf".encode("cp852")),
            "Załącznik.pdf",
        ),
    ],
)
def test_zip_name(raw, flags, extra, expected):
    assert zip_name(raw, flags, extra) == expected


def test_zip_listing_directories(tmp_path):
    path = tmp_path / "a.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("dir/", "")
        z.writestr("windows\\", "")
        info = zipfile.ZipInfo("dos")
        info.external_attr = 0x10
        z.writestr(info, "")
        z.writestr("dir/a.txt", "Text")

    with zipfile.ZipFile(path) as z:
        assert [name for name, *_ in zip_listing(z)] == ["dir/a.txt"]


def test_zip(tmp_path):
    path = tmp_path / "a.zip"
    path.write_bytes(
        zip_bytes(
            {
                "dir/one.txt": "One",
                "two.dwg": "",
                "~$lock.docx": "",
                "__MACOSX/._one.txt": "",
                "../escape.txt": "",
                "inner.zip": zip_bytes({"three.txt": "Three"}),
            }
        )
    )

    data = Converter().convert(path)

    assert data["items"] == [
        {"member": "dir/one.txt", "pages": ["One"], "flags": [""]},
        {"member": "inner.zip/three.txt", "pages": ["Three"], "flags": [""]},
    ]
    assert data["skipped"] == ["two.dwg"]
    assert data["errors"] == ["../escape.txt: unsafe path"]


def test_zip_cp852(tmp_path):
    path = tmp_path / "a.zip"
    path.write_bytes(zip_bytes({"ZaXXcznik.txt": "Text"}).replace(b"ZaXX", "Załą".encode("cp852")))

    with zipfile.ZipFile(path) as z:
        assert [name for name, *_ in zip_listing(z)] == ["Załącznik.txt"]

    data = Converter().convert(path)

    assert data["items"][0]["member"] == "Załącznik.txt"


@requires_7zip
def test_list_7z_zip_cp852(tmp_path):
    path = tmp_path / "a.zip"
    path.write_bytes(zip_bytes({"ZaXXcznik.txt": "Text"}).replace(b"ZaXX", "Załą".encode("cp852")))

    members, _ = list_7z(path)

    assert [(name, size) for name, size, *_ in members] == [("Załącznik.txt", 4)]


def test_too_deep(tmp_path):
    content = zip_bytes({"a.txt": "Text"})
    for _ in range(5):
        content = zip_bytes({"n.zip": content})
    path = tmp_path / "a.zip"
    path.write_bytes(content)

    data = Converter().convert(path)

    assert data["items"] == []
    assert data["errors"] == ["n.zip/n.zip/n.zip/n.zip/n.zip: nested too deep"]


@requires_7zip
def test_unreadable(tmp_path):
    path = tmp_path / "a.7z"
    path.write_bytes(b"not an archive")

    data = Converter().convert(path)

    assert data["errors"][0].startswith("a.7z: unreadable archive (7zz exit ")


@requires_7zip
def test_split_7z(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "doc.txt").write_bytes(b"x" * 20000)
    (source / "skip.dwg").write_text("")
    store = tmp_path / "store"
    store.mkdir()
    subprocess.run(
        [seven_zip(), "a", "-mx0", "-v8k", str(store / "a.7z"), "doc.txt", "skip.dwg"],
        cwd=source,
        capture_output=True,
        check=True,
    )
    volumes = sorted(store.iterdir())
    assert len(volumes) > 1
    # Files in a store can have prefixes, like 001__, which their names omit.
    for i, volume in enumerate(volumes):
        volume.rename(store / f"{i:03d}__{volume.name}")
    entry, *parts = sorted(store.iterdir())
    names = {p: p.name.split("__", 1)[1] for p in (entry, *parts)}

    data = Converter().convert(entry, parts, names=names)

    assert data["errors"] == []
    assert data["skipped"] == ["skip.dwg"]
    assert data["items"] == [{"member": "doc.txt", "pages": ["x" * 20000], "flags": [""]}]


# A RAR5 archive, made by RAR 7.23 with -m3, of "Załączniki/Opis przedmiotu zamówienia.txt".
RAR = base64.b64decode(
    "UmFyIRoHAQDz4YLrCwEFBwAGAQGAgIAA4TBwRUoCAwuvAASqC6SDAjyBxFWAAwEsWmHFgsSFY3puaWtpL09waXMgcHJ6ZWRtaW90"
    "dSB6YW3Ds3dpZW5pYS50eHQKAxMtzwxrvXSiH8O1LCQEQvpCiuwJkD70UEUOHwocbAGZs26M9A8yz1LF8nX/WQdMcEX3zsIqCYvA"
    "Ief9OSQCAwsAAQDtgwGAAAEMWmHFgsSFY3puaWtpCgMTLc8Ma/75oB8dd1ZRAwUEAA=="
)


@requires_rar
def test_rar(tmp_path):
    path = tmp_path / "a.rar"
    path.write_bytes(RAR)

    data = Converter(tmp_dir=tmp_path / "tmp").convert(path)

    assert data["errors"] == []
    assert data["items"] == [
        {
            "member": "Załączniki/Opis przedmiotu zamówienia.txt",
            "pages": ["Zamawiający wymaga dostawy. " * 50],
            "flags": [""],
        }
    ]


@requires_7zip
def test_rar_fallbacks_fail(tmp_path, monkeypatch):
    path = tmp_path / "a.rar"
    path.write_bytes(RAR)
    run = archive.run

    def failing(args, **kwargs):
        if args[0] == "unar":
            raise ConversionError("unar is not installed")
        if args[0] == "unrar" or args[1] == "x":
            return subprocess.CompletedProcess(args, 2)
        return run(args, **kwargs)

    which = archive.which
    monkeypatch.setattr(archive, "run", failing)
    monkeypatch.setattr(archive, "which", lambda *commands: "unrar" if commands == ("unrar",) else which(*commands))

    data = Converter(tmp_dir=tmp_path / "tmp").convert(path)

    assert data["items"] == []
    assert data["errors"] == ["a.rar: 7zz exit 2, unrar exit 2, unar is not installed"]


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("dir/a.pdf", True),
        ("/etc/passwd", False),
        ("dir/../../a.pdf", False),
        ("..\\a.pdf", False),
        ("C:/a.pdf", False),
        ("C:a.pdf", False),
        ("a\nb.pdf", False),
    ],
)
def test_safe_member(name, expected):
    assert safe_member(name) is expected


def seven_zip_with_link(tmp_path, target):
    source = tmp_path / "source"
    source.mkdir()
    (source / "real.txt").write_text("real text")
    (source / "link.txt").symlink_to(target)
    path = tmp_path / "a.7z"
    subprocess.run(
        [seven_zip(), "a", "-snl", str(path), "real.txt", "link.txt"], cwd=source, capture_output=True, check=True
    )
    return path


@requires_7zip
@pytest.mark.skipif(sys.platform == "win32", reason="creating symbolic links needs privileges on Windows")
def test_symbolic_link(tmp_path):
    path = seven_zip_with_link(tmp_path, "real.txt")

    data = Converter(tmp_dir=tmp_path / "tmp").convert(path)

    assert data["items"] == [{"member": "real.txt", "pages": ["real text"], "flags": [""]}]
    assert data["errors"] == ["link.txt: symbolic link"]


@requires_7zip
@pytest.mark.skipif(sys.platform == "win32", reason="creating symbolic links needs privileges on Windows")
def test_symbolic_link_outside(tmp_path):
    local = tmp_path / "local.txt"
    local.write_text("local text")
    # 7-Zip refuses to extract this link, but The Unarchiver, its fallback, doesn't.
    path = seven_zip_with_link(tmp_path, "../" * 40 + str(local).lstrip("/"))

    data = Converter(tmp_dir=tmp_path / "tmp").convert(path)

    assert {"member": "real.txt", "pages": ["real text"], "flags": [""]} in data["items"]
    assert not any("local text" in page for item in data["items"] for page in item["pages"])


@requires_7zip
@pytest.mark.parametrize("threads", [1, 2])
def test_7z_extract_threads(tmp_path, threads):
    source = tmp_path / "source"
    source.mkdir()
    (source / "doc.txt").write_text("text")
    subprocess.run([seven_zip(), "a", str(tmp_path / "a.7z"), "doc.txt"], cwd=source, capture_output=True, check=True)

    data = Converter(extract_threads=threads).convert(tmp_path / "a.7z")

    assert data["errors"] == []
    assert data["items"] == [{"member": "doc.txt", "pages": ["text"], "flags": [""]}]
