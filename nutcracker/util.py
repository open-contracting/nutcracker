"""Helpers, and the formats that this package converts."""

import contextvars
import hashlib
import re
import shutil
import subprocess

from nutcracker.exceptions import TimeoutConversionError, UnavailableError

ARCHIVES = {".zip", ".7z", ".rar", ".001"}
#: Images are OCR'd like pages without a text layer.
IMAGES = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp"}
#: The suffixes of the files that :meth:`nutcracker.Converter.convert` converts, other than archives.
CONVERTIBLE = {".pdf", ".docx", ".docm", ".doc", ".rtf", ".odt", ".xlsx", ".xlsm", ".xls", ".ods", ".html", ".htm"}
CONVERTIBLE |= {".xml", ".txt", ".pptx"} | IMAGES

WORD_RE = re.compile(r"[^\W\d_]{3,}")


#: Whether a tool that the current conversion needs was unavailable. Such a conversion isn't cached, so that it's
#: tried again once the tool is installed.
UNAVAILABLE = contextvars.ContextVar("unavailable", default=False)
# The steps (keys of nutcracker.STEPS) that a file's conversion goes through, if they're being recorded.
STEPS_USED = contextvars.ContextVar("steps_used", default=None)


def use(*steps):
    """Record steps that shape the output of the file being converted."""
    if (used := STEPS_USED.get()) is not None:
        used.update(steps)


def unavailable(message):
    """Return an :class:`~nutcracker.exceptions.UnavailableError` to raise, and mark the conversion as not to cache."""
    UNAVAILABLE.set(True)
    return UnavailableError(message)


def run(args, timeout=600, *, cache_timeout=False, **kwargs):
    """
    Run a command and return its result, or raise :class:`~nutcracker.exceptions.UnavailableError`.

    :param cache_timeout: raise :class:`~nutcracker.exceptions.TimeoutConversionError` on a timeout, to cache it
    """
    try:
        return subprocess.run(  # noqa: S603 # converters called in this package
            args, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL, check=False, **kwargs
        )
    except FileNotFoundError as e:
        raise unavailable(f"{args[0]} is not installed") from e
    # Raised if the command isn't executable, or isn't found and a folder in PATH isn't readable.
    except PermissionError as e:
        raise unavailable(f"{args[0]} can't be run: {e.strerror}") from e
    except subprocess.TimeoutExpired as e:
        message = f"{args[0]} didn't finish in {timeout} s"
        raise (TimeoutConversionError(message) if cache_timeout else unavailable(message)) from e


def which(*commands):
    """Return the first of the commands that is installed, or ``None``."""
    return next((command for command in commands if shutil.which(command)), None)


def words(text):
    """Return the number of words of three or more letters."""
    return len(WORD_RE.findall(text))


def file_digest(path):
    """Return a file's SHA-256 as a hexadecimal string."""
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def link(source, destination):
    """Make ``destination`` a symbolic link to ``source``, or a hard link or copy if symbolic links are disallowed."""
    try:
        destination.symlink_to(source.absolute())
    except OSError:
        try:
            destination.hardlink_to(source)
        except OSError:
            shutil.copyfile(source, destination)
