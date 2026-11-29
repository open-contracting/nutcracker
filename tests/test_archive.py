import io
import subprocess
import zipfile

import pytest

from nutcracker import Converter
from nutcracker.archive import member_title, seven_zip, zip_listing
from tests import requires_7zip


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
