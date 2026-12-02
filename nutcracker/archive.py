"""Extract the members of archives, including split and nested archives, and repair their names."""

import os
import re
import shutil
import struct
import tempfile
import zipfile
import zlib
from pathlib import Path, PurePosixPath

from nutcracker.exceptions import ConversionError
from nutcracker.util import ARCHIVES, CONVERTIBLE, run, which

# Only a guard against filling the disk: skipping a nested archive would lose everything in it.
MAX_MEMBER_BYTES = 2_000_000_000
# Archives in Polish tender documents nest at most 4 deep.
MAX_DEPTH = 5
POLISH_LETTERS = set("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ")
# Bytes that 7-Zip and some archivers couldn't decode, each escaped as U+EF00 + byte.
ESCAPED = re.compile("[-]+")
# The Info-ZIP Unicode Path extra field's ID.
UNICODE_PATH = 0x7075


def seven_zip():
    """Return 7-Zip's command: ``7zz`` (7-Zip's own build), else ``7z`` (p7zip, or 7-Zip on Windows)."""
    return which("7zz", "7z") or "7zz"


def rar_codecs():
    """Return whether 7-Zip can decompress RAR archives. Some builds, like Homebrew's and Debian's, can't."""
    try:
        result = run([seven_zip(), "i"], timeout=60)
    except ConversionError:
        return False
    return b"Rar5" in result.stdout.partition(b"Codecs:")[2]


def safe_member(name):
    """Return whether a member's name is relative, without ``..``, drive letters or control characters."""
    p = PurePosixPath(name.replace("\\", "/"))
    return (
        not p.is_absolute()
        and ".." not in p.parts
        and not re.match(r"[A-Za-z]:", name)
        and not any(ord(c) < 32 or ord(c) == 127 for c in name)
    )


def unescape(name):
    """
    Decode the bytes that 7-Zip and some archivers escape as U+EF00 + byte, when they can't decode a name.

    Each run of escaped bytes is decoded as UTF-8, else as cp852, ISO-8859-2 or Windows-1250, whichever yields the most
    Polish letters. The rest of the name is already decoded.
    """

    def decode(match):
        raw = bytes(ord(c) - 0xEF00 for c in match.group())
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            decoded = [raw.decode(encoding, "replace") for encoding in ("cp852", "iso-8859-2", "cp1250")]
            return max(decoded, key=lambda s: sum(c in POLISH_LETTERS for c in s))

    return ESCAPED.sub(decode, name)


def zip_name(raw, flags, extra=b""):
    """
    Decode a ZIP member's name from its bytes, general purpose flags and extra field, as in the central directory.

    The name is UTF-8 if the UTF-8 flag is set; else, the Info-ZIP Unicode Path field's name, if any; else, UTF-8 if
    valid (macOS archivers don't set the flag); else, cp852 (Polish Windows archivers).
    """
    if flags & 0x800:
        return unescape(raw.decode("utf-8", "replace"))
    position = 0
    while position + 4 <= len(extra):
        kind, length = struct.unpack("<HH", extra[position : position + 4])
        data = extra[position + 4 : position + 4 + length]
        # The field applies only if written for this name (version 1, with the name's CRC-32). Some archivers fill it
        # with the name's bytes read as cp437, which is wrong for Polish names.
        if kind == UNICODE_PATH and len(data) > 5 and data[0] == 1 and data[1:5] == struct.pack("<I", zlib.crc32(raw)):
            try:
                name = data[5:].decode("utf-8")
            except UnicodeDecodeError:
                break
            if name != raw.decode("cp437"):
                return unescape(name.replace("\\", "/"))
            break
        position += 4 + length
    try:
        return unescape(raw.decode("utf-8"))
    except UnicodeDecodeError:
        return raw.decode("cp852")


def zip_info_name(info):
    """Decode a :class:`zipfile.ZipInfo`'s name with :func:`zip_name`."""
    return zip_name(
        info.orig_filename.encode("utf-8" if info.flag_bits & 0x800 else "cp437"), info.flag_bits, info.extra
    )


def zip_is_dir(info):
    """Return whether a :class:`zipfile.ZipInfo` is a directory, by its name or its DOS or Unix attributes."""
    return (
        info.orig_filename.endswith(("/", "\\"))
        or bool(info.external_attr & 0x10)
        or bool(info.external_attr >> 16 & 0o040000)
    )


def member_title(name):
    """
    Repair a member name as listed by 7-Zip: unescape its bytes, or decode it as UTF-8 if it was read as cp852.

    7z stores names in Unicode, but a name that another tool mangled before packing can be UTF-8 read as cp852.
    """
    if ESCAPED.search(name):
        return unescape(name)
    try:
        return name.encode("cp852").decode("utf-8")
    except UnicodeError:
        return name


def zip_listing(z):
    """Return ``(name, size, CRC, ZipInfo)`` for each file in a :class:`zipfile.ZipFile`, in directory order."""
    return [(zip_info_name(i), i.file_size, f"{i.CRC:08X}", i) for i in z.infolist() if not zip_is_dir(i)]


def list_7z(entry):
    """
    List an archive's files with 7-Zip.

    :returns: a list of ``(name, size, name as listed, CRC)``, with names repaired by :func:`member_title`, and a
        description of 7-Zip's exit status
    """
    # On Windows, 7-Zip writes in the console's code page unless told to use UTF-8.
    result = run([seven_zip(), "l", "-ba", "-slt", "-sccUTF-8", "-pnone", str(entry)])
    members, block = [], {}
    for line in [*result.stdout.decode("utf-8", "replace").splitlines(), ""]:
        if not line.strip():
            if block.get("Path") and block.get("Folder") != "+":
                path = block["Path"]
                # On Windows, 7-Zip separates folders with backslashes.
                title = member_title(path.replace(os.sep, "/"))
                members.append((title, int(block.get("Size") or 0), path, block.get("CRC") or ""))
            block = {}
        elif " = " in line:
            key, value = line.split(" = ", 1)
            block[key] = value
    if entry.suffix.lower() == ".zip":
        members = central_directory_names(entry, members)
    return members, f"7zz exit {result.returncode}"


def central_directory_names(entry, members):
    """
    Rename a ZIP's members as listed by 7-Zip with :func:`zip_name`, if the central directory is readable.

    7-Zip reads names without the UTF-8 flag as cp437. A split ZIP's central directory is in its last volume, the .zip.
    The listings pair by position, and must agree on sizes and on CRCs (7-Zip can omit an empty file's).
    """
    try:
        with zipfile.ZipFile(entry) as z:
            listed = zip_listing(z)
    except (zipfile.BadZipFile, NotImplementedError, OSError):
        return members
    if len(listed) != len(members) or any(
        size != m[1] or (m[3] and crc != m[3].upper()) for (_, size, crc, _), m in zip(listed, members, strict=True)
    ):
        return members
    return [(name, *m[1:]) for (name, *_), m in zip(listed, members, strict=True)]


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


def extract_members(entry, out, state, prefix, split, threads=1):
    """Extract the wanted members of an archive as out/<n><suffix>, returning (display name, path) pairs."""
    if entry.suffix.lower() == ".zip" and not split:
        try:
            with zipfile.ZipFile(entry) as z:
                pairs = []
                for n, (name, size, _, info) in enumerate(zip_listing(z)):
                    if not wanted_member(name, size, state, prefix):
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
    # 7-Zip reserves about 250 MB of memory per thread to decompress an LZMA2 stream in parallel.
    command = [seven_zip(), "x", "-y", "-bd", "-pnone", "-spd", "-scsUTF-8", f"-mmt{threads}", f"-o{target}"]
    command += [str(entry), f"@{listfile}"]
    result = run(command, timeout=1800)
    if result.returncode:
        # Some 7-Zip builds, like Homebrew's and Debian's, list RAR archives but can't decompress them. RARLAB's unrar
        # names files as 7-Zip lists them. The Unarchiver decomposes accented letters (NFD), which only a file system
        # that ignores normalization, like APFS, matches.
        errors = [f"7zz exit {result.returncode}"]
        fallbacks = [["unar", "-q", "-f", "-D", "-p", "none", "-o", str(target), str(entry)]]
        if which("unrar"):
            fallbacks.insert(0, ["unrar", "x", "-y", "-o+", "-p-", "-idq", str(entry), f"{target}{os.sep}"])
        for fallback in fallbacks:
            try:
                returncode = run(fallback, timeout=1800).returncode
            except ConversionError as e:
                errors.append(str(e))
                continue
            if not returncode:
                break
            errors.append(f"{fallback[0]} exit {returncode}")
        else:
            state["errors"].append(f"{prefix or entry.name}: {', '.join(errors)}")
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


def expand_archive(entry, tmp, state, depth, prefix, *, split=False, threads=1):
    """Yield (member name, path) for convertible members, recursing into nested archives."""
    out = Path(tempfile.mkdtemp(dir=tmp))
    for name, path in extract_members(entry, out, state, prefix, split, threads):
        if path.suffix.lower() in ARCHIVES:
            if depth < MAX_DEPTH:
                yield from expand_archive(path, tmp, state, depth + 1, f"{prefix}{name}/", threads=threads)
            else:
                state["errors"].append(f"{prefix}{name}: nested too deep")
        else:
            yield f"{prefix}{name}", path
