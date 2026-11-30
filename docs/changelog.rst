Changelog
=========

0.0.4 (Unreleased)
------------------

-  PDFs and images are read with pypdfium2 and Pillow, which are now dependencies, instead of PyMuPDF, whose AGPL licence and 69 MB wheel kept it optional. PyMuPDF can still be chosen with ``Converter(pdf_backend="pymupdf")`` or ``--pdf-backend pymupdf``, and installed with the ``pymupdf`` extra. **Breaking:** the ``pdf`` extra is removed, and PDFs' text differs on about 8% of pages, mostly in spacing and order. Cached conversions are keyed by the library used, instead of by PyMuPDF's version.
-  .doc, .rtf, .odt and .ods files are converted with LibreOffice if installed, also on macOS, and with ``textutil`` only if not, so that the text is the same on every platform. ``textutil``'s text has Word's field codes and page headers. Cached conversions are invalidated (``OUTPUT_VERSION`` 3). The cache key has ``textutil``'s version (macOS's) only if LibreOffice isn't installed, so that a macOS update doesn't invalidate cached conversions.
-  LibreOffice runs with its headless backend (``SAL_USE_VCLPLUGIN=svp``), as in Anthropic's skills.
-  RAR archives that 7-Zip can't decompress are extracted with RARLAB's unrar, if installed, before The Unarchiver. Its version is part of the cache key only if it's installed.
-  ``nutcracker --help`` describes the formats, the output's markers, the tools that formats need, exit statuses and caching.
-  ``nutcracker --check`` (with ``--json``) and :func:`nutcracker.check.check` report the installed tools, how each format is converted, and what fails without the missing tools.
-  The ``NUTCRACKER_CACHE_DIR`` and ``NUTCRACKER_OCR_DIR`` environment variables set the command's ``--cache-dir`` and ``--ocr-dir`` options.
-  On Windows, members of 7z and RAR archives with non-ASCII names are converted, instead of skipped. 7-Zip lists them in UTF-8, instead of the console's code page. Their names have forward slashes, like on other platforms.
-  PDF pages with thousands of annotations convert in a fraction of a second, instead of minutes. Only strike-out annotations are loaded.

0.0.3 (2026-11-29)
------------------

-  ZIP member names are decoded with :func:`~nutcracker.archive.zip_name`, which takes the name's bytes, flags and extra field, as in a central directory, and :func:`~nutcracker.archive.zip_info_name`, which takes a ``ZipInfo``. It reads the Info-ZIP Unicode Path field, and UTF-8 names without the UTF-8 flag. ``zip_name`` took a ``ZipInfo``.
-  Bytes that an archiver escaped as U+EF00 + byte are decoded on their own, by :func:`~nutcracker.archive.unescape`, instead of with the rest of the name, which could garble it.
-  ZIPs read by 7-Zip (split ZIPs, and ZIPs that ``zipfile`` can't read) take their members' names from the central directory, if readable. 7-Zip reads names without the UTF-8 flag as cp437.
-  :func:`~nutcracker.archive.list_7z`'s names are repaired by :func:`~nutcracker.archive.member_title`, so :meth:`~nutcracker.Converter.convert` reports members' final names.
-  ZIP directories are recognized by their DOS or Unix attributes and by trailing backslashes, as well as by trailing slashes, instead of being reported as skipped members.
-  Cached conversions are invalidated (``OUTPUT_VERSION`` 2), as member names change.

0.0.2 (2026-11-29)
------------------

-  Members of 7z and RAR archives that are symbolic links, or under linked folders, are reported as errors, instead of converted. A link could bring a local file's text into the output.
-  Members whose names have drive letters or control characters are reported as unsafe.
-  Cached conversions are keyed by an output version, instead of the package's version, so that a release that doesn't change the output keeps them. This release keeps 0.0.1's.

0.0.1 (2026-11-29)
------------------

First release, with the per-file conversion of ``evals/scripts/build_corpus.py`` in the oecd-poland repository. Its output is the same, except:

-  A failure of pandoc or ``textutil`` is reported as ``ConversionError``, not ``RuntimeError``.
-  An error message names the file instead of giving its path, and has no temporary paths, so that it doesn't vary between machines or runs.
-  Without ``textutil``, .doc, .rtf, .odt and .ods files are converted with LibreOffice, else pandoc (.rtf and .odt).
-  If 7-Zip's ``7zz`` command isn't installed, ``7z`` is used.
-  If ``unar`` isn't installed, its absence is reported, instead of stopping the conversion.
