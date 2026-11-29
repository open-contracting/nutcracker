"""Extract the members of archives, including split and nested archives, and repair their names."""

import re
import shutil
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from nutcracker.exceptions import ConversionError
from nutcracker.util import ARCHIVES, CONVERTIBLE, run, which

# Only a guard against filling the disk: skipping a nested archive would lose everything in it.
MAX_MEMBER_BYTES = 2_000_000_000
# Archives in Polish tender documents nest at most 4 deep.
MAX_DEPTH = 5
POLISH_LETTERS = set("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ")


def seven_zip():
    """Return 7-Zip's command: ``7zz`` (7-Zip's own build), else ``7z`` (p7zip, or 7-Zip on Windows)."""
    return which("7zz", "7z") or "7zz"


def safe_member(name):
    """Return whether a member's name is relative, without ``..``, drive letters or control characters."""
    p = PurePosixPath(name.replace("\\", "/"))
    return (
        not p.is_absolute()
        and ".." not in p.parts
        and not re.match(r"[A-Za-z]:", name)
        and not any(ord(c) < 32 or ord(c) == 127 for c in name)
    )


def zip_name(info):
    """Decode a ZIP member's name; ZIPs without the UTF-8 flag are usually from Polish Windows (cp852)."""
    if info.flag_bits & 0x800:
        return info.filename
    try:
        return info.filename.encode("cp437").decode("cp852")
    except UnicodeError:
        return info.filename


def member_title(name):
    """
    Repair a member name stored without the UTF-8 flag, as listed by :func:`zip_name` or :func:`list_7z`.

    7-Zip maps each byte it can't decode to U+EF00 + byte; :func:`zip_name` reads UTF-8 names from macOS archivers as
    cp852. The bytes are cp852 in ZIPs from Polish Windows, but ISO-8859-2 or Windows-1250 in names that another tool
    mangled before packing (7z stores names in Unicode): the encoding that yields the most Polish letters wins.
    """
    if any(0xEF80 <= ord(c) <= 0xEFFF for c in name):
        raw = b"".join(bytes([ord(c) - 0xEF00]) if 0xEF80 <= ord(c) <= 0xEFFF else c.encode() for c in name)
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            decoded = [raw.decode(encoding, "replace") for encoding in ("cp852", "iso-8859-2", "cp1250")]
            return max(decoded, key=lambda s: sum(c in POLISH_LETTERS for c in s))
    try:
        return name.encode("cp852").decode("utf-8")
    except UnicodeError:
        return name


def zip_listing(z):
    """Return ``(name, size, CRC, ZipInfo)`` for each file in a :class:`zipfile.ZipFile`, in directory order."""
    return [
        (zip_name(i), i.file_size, f"{i.CRC:08X}", i)
        for i in z.infolist()
        if not i.is_dir() and not i.filename.endswith("\\")  # Windows archivers' directories
    ]


def list_7z(entry):
    """
    List an archive's files with 7-Zip.

    :returns: a list of ``(name, size, name as listed, CRC)`` and a description of 7-Zip's exit status
    """
    result = run([seven_zip(), "l", "-ba", "-slt", "-pnone", str(entry)])
    members, block = [], {}
    for line in [*result.stdout.decode("utf-8", "replace").splitlines(), ""]:
        if not line.strip():
            if block.get("Path") and block.get("Folder") != "+":
                members.append((block["Path"], int(block.get("Size") or 0), block["Path"], block.get("CRC") or ""))
            block = {}
        elif " = " in line:
            key, value = line.split(" = ", 1)
            block[key] = value
    return members, f"7zz exit {result.returncode}"


def wanted_member(name, size, state, prefix):
    base = PurePosixPath(name.replace("\\", "/")).name
    suffix = PurePosixPath(base).suffix.lower()
    if not safe_member(name):
        state["errors"].append(f"{prefix}{name}: unsafe path")
    elif base.startswith(("~$", "._")) or "__MACOSX/" in name:
        pass
    elif suffix not in CONVERTIBLE and suffix not in ARCHIVES:
        state["skipped"].append(f"{prefix}{name}")
    elif size > MAX_MEMBER_BYTES:
        state["errors"].append(f"{prefix}{name}: over {MAX_MEMBER_BYTES // 1_000_000} MB")
    else:
        return True
    return False


def extract_members(entry, out, state, prefix, split):
    """Extract the wanted members of an archive as out/<n><suffix>, returning (display name, path) pairs."""
    if entry.suffix.lower() == ".zip" and not split:
        try:
            with zipfile.ZipFile(entry) as z:
                infos = [i for i in z.infolist() if not i.is_dir()]
                pairs = []
                for n, info in enumerate(infos):
                    name = zip_name(info)
                    if not wanted_member(name, info.file_size, state, prefix):
                        continue
                    path = out / f"{n}{PurePosixPath(name).suffix.lower()}"
                    try:
                        with z.open(info) as src, path.open("wb") as dst:
                            shutil.copyfileobj(src, dst)
                    except (RuntimeError, NotImplementedError, zipfile.BadZipFile, OSError) as e:
                        state["errors"].append(f"{prefix}{name}: {type(e).__name__}: {e}"[:300])
                        continue
                    pairs.append((name, path))
                return pairs
        except (zipfile.BadZipFile, NotImplementedError, OSError):
            pass  # e.g. Deflate64 or a damaged directory: let 7-Zip try
    members, error = list_7z(entry)
    if not members:
        state["errors"].append(f"{prefix or entry.name}: unreadable archive ({error})")
        return []
    wanted = [(name, raw) for name, size, raw, _ in members if wanted_member(name, size, state, prefix)]
    if not wanted:
        return []
    listfile = out / ".members"
    listfile.write_text("\n".join(raw for _, raw in wanted), encoding="utf-8")
    target = out / ".x"
    command = [seven_zip(), "x", "-y", "-bd", "-pnone", "-spd", f"-o{target}", str(entry), f"@{listfile}"]
    result = run(command, timeout=1800)
    if result.returncode:
        # 7-Zip can't decompress RAR 7's compression method; The Unarchiver can.
        try:
            fallback = run(["unar", "-q", "-f", "-D", "-p", "none", "-o", str(target), str(entry)], timeout=1800)
            unar = f"unar exit {fallback.returncode}" if fallback.returncode else None
        except ConversionError as e:
            unar = str(e)
        if unar:
            state["errors"].append(f"{prefix or entry.name}: 7zz exit {result.returncode}, {unar}")
    pairs = []
    root = target.resolve()
    for n, (name, raw) in enumerate(wanted):
        extracted = target / raw
        # A link, or a member under a linked folder, can reach a file outside the archive.
        if extracted.is_symlink() or not extracted.resolve().is_relative_to(root):
            state["errors"].append(f"{prefix}{name}: symbolic link")
            continue
        if extracted.is_file():
            path = out / f"{n}{PurePosixPath(name).suffix.lower()}"
            extracted.rename(path)
            pairs.append((name, path))
    return pairs


def expand_archive(entry, tmp, state, depth, prefix, *, split=False):
    """Yield (member name, path) for convertible members, recursing into nested archives."""
    out = Path(tempfile.mkdtemp(dir=tmp))
    for name, path in extract_members(entry, out, state, prefix, split):
        if path.suffix.lower() in ARCHIVES:
            if depth < MAX_DEPTH:
                yield from expand_archive(path, tmp, state, depth + 1, f"{prefix}{name}/")
            else:
                state["errors"].append(f"{prefix}{name}: nested too deep")
        else:
            yield f"{prefix}{name}", path
