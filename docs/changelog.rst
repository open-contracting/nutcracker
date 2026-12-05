Changelog
=========

0.0.10 (2026-12-05)
-------------------

Fixed
~~~~~

-  A tool that the operating system refuses to run (``PermissionError``) is treated as not installed, instead of stopping the conversion or ``nutcracker --check``. Python raises this error, for example, when a command isn't found and a folder in ``PATH`` isn't readable, as in ChatGPT's sandbox.
-  A page to OCR fails with ``UnavailableError``, which says which of Tesseract's models are missing, if Tesseract lacks the Polish or orientation model, instead of with a ``FileNotFoundError`` about a temporary file (or, with ``ocr_dir``, about the model).

0.0.9 (2026-12-03)
------------------

Changed
~~~~~~~

-  Tables in files converted by pandoc (.docx, .docm, .pptx, .html, and .doc, .rtf and .odt unless converted by ``textutil``) are written as HTML, with each cell's text as plain text, instead of as grid tables. A grid table's lines are as wide as its widest cell's longest paragraph, so a table with long paragraphs had lines thousands of characters wide, mostly spaces. In a sample corpus, the text of documents with tables was 71% shorter. In tests of looking up cells, rows and columns in a sample of those documents, Claude Sonnet answered as well, and Claude Haiku as well or better, with 13% fewer tokens.
-  Conversions cached by earlier versions of files converted by pandoc, including through LibreOffice, are converted again, as their output changed (see above and below).

Fixed
~~~~~

-  A Word list whose first item is below the top level counts the skipped parent levels at their start values, as Word does, so the list's next item at a parent level is numbered after them instead of restarting.
-  The wheel no longer installs a top-level ``docs`` package of the documentation's files.
-  Processes that share a cache directory and convert the same file at once don't fail with ``FileNotFoundError``, if one moves a conversion cached by 0.0.6 or earlier, or removes a pending conversion, while another reads it.

0.0.8 (2026-12-03)
------------------

Fixed
~~~~~

-  Conversions cached by 0.0.6 or earlier, and moved to the new layout by 0.0.7, are converted again if they're of Word files (.docx, and .doc, .rtf and .odt converted with LibreOffice) or spreadsheets, whose output changed in 0.0.7. 0.0.7 recorded them with its own versions of the steps, instead of the versions that converted them. Conversions cached by 0.0.7 of such files are also converted again, once.

0.0.7 (2026-12-02)
------------------

Added
~~~~~

-  Text deleted and inserted with Word's tracked changes is wrapped in ``[usunięto: …]`` and ``[dodano: …]``, instead of the changes being accepted, so that a document published with its amendments shown keeps them. Moved text is wrapped in ``[przeniesiono stąd: …]`` where it was, and ``[przeniesiono tutaj: …]`` where it is, so that it isn't read as removed and added. Text inserted and then deleted, which is in neither version, is left out. Cached conversions of .docx files, and of .doc, .rtf and .odt files converted with LibreOffice, are converted again.
-  Struck-through cells in spreadsheets (.xlsx, .xlsm, .xls and .ods), and struck-through text within cells, are wrapped in ``[skreślono: …]``, instead of reading as current values. Cached conversions of spreadsheets are converted again.

Changed
~~~~~~~

-  Cached conversions record the steps that each file, or archive member, went through (like pandoc, LibreOffice, ``textutil``, the PDF library or Tesseract), with the versions of Nutcracker's step and of its tool, instead of having the tools' versions in their key. So a new version of a tool, or a change to one of Nutcracker's steps, converts again only the files that went through it, including only those members of an archive, instead of every archive. A fallback, like LibreOffice for an .xls file that xlrd can't read, is recorded as a step. The key has the files' names and contents and the options (OCR, the PDF library and the office converter). ``OUTPUT_VERSION`` (4) now versions the cache's layout, and ``STEPS`` versions each step.
-  Conversions cached by 0.0.6 or earlier (``OUTPUT_VERSION`` 3) are moved to the new layout when their files are converted, without converting them again. Their errors are converted again, once, as an error's member isn't recorded: for example, an archive's members that failed with 0.0.6 because of the fixes below.
-  Once a file's queued pages are OCR'd, only the archive's members with those pages are converted again, not its other members.
-  If LibreOffice doesn't finish converting a .doc, .rtf, .odt or .ods file in time, the file is converted with ``textutil``, if installed, unless ``office_converter="libreoffice"``. Otherwise, the failure (:class:`~nutcracker.exceptions.TimeoutConversionError`) is cached, with LibreOffice's version, so that it's tried again once LibreOffice is updated, instead of on every conversion. LibreOffice 26.8.3 loops forever on some .doc files, like a JEDZ form.

Fixed
~~~~~

-  With pypdfium2, a PDF page that has characters outside Unicode's Basic Multilingual Plane (like mathematical italic letters) and struck-through words is converted, instead of failing to be cached. PDFium gives such a character as two UTF-16 halves, which are now joined.
-  With pypdfium2, an MPO image (like an iPhone's JPEG) is read as its first frame (the photo), instead of failing on the depth map that follows.
-  An .xls file that xlrd can't read (it fails on some files' strings) is converted with LibreOffice, if installed.

0.0.6 (2026-12-01)
------------------

Added
~~~~~

-  :meth:`nutcracker.Converter.stored_ocr_pages` returns the indexes of a file's pages in the OCR store.

Changed
~~~~~~~

-  With ``ocr_queue_dir`` and ``cache_dir``, a file whose pages are queued for OCR isn't converted again until their OCR is saved: converting it again queues the pages still missing, and returns its earlier text. So a restart before the OCR finishes doesn't repeat the conversions. Once the pages' OCR is saved (or without ``ocr_queue_dir``), the file is converted, and cached.
-  With ``ocr_queue_dir``, a file with pages to OCR is linked into the queue, instead of copied, unless it's an archive member, which is deleted after conversion. A linked file must stay in place until its pages are OCR'd.
-  Tesseract runs with one OpenMP thread (``OMP_THREAD_LIMIT=1``), unless ``OMP_THREAD_LIMIT`` is set. Tesseract built with OpenMP, like Ubuntu's, starts a thread per core. On 16 scanned pages in Ubuntu 24.04 with 8 cores, 4 OCR processes in parallel took 6.5 s instead of 43–47 s; one process took 22 s instead of 20 s. The text is the same.

0.0.5 (2026-12-01)
------------------

Added
~~~~~

-  :func:`nutcracker.pdf_text` returns the text layer of each of a PDF's pages, from its path or bytes, without OCR or markers. It raises :class:`~nutcracker.exceptions.ConversionError` if the PDF can't be read.
-  ``Converter(extract_threads=…)`` and ``--extract-threads`` (or ``NUTCRACKER_EXTRACT_THREADS``) set the number of threads with which 7-Zip extracts an archive.

Changed
~~~~~~~

-  7-Zip extracts archives with one thread, by default. With a thread for each of 8 cores, it took up to 1.6 GB of memory for a 7z archive, instead of 37 MB, and was about 3 times faster only on 7z archives compressed with several threads.

0.0.4 (2026-12-01)
------------------

Most of this release prepares Nutcracker for hosted environments where an agent runs it, like Claude Code on the web and Claude's code execution sandbox. PDFs are read with a library that the sandbox has and whose licence is permissive. The command can report which tools are missing, takes its folders from environment variables, and documents enough in its help for an agent to use it without other docs. Text from word processors no longer depends on whether it was converted on macOS or Linux.

Added
~~~~~

-  ``nutcracker --check`` (with ``--json``) and :func:`nutcracker.check.check` report the installed tools, which tools convert each format, and what fails without the missing ones. The exit status is 1 if a format fails. If Tesseract lacks the Polish or orientation model, it says how to add it, with a package manager or with ``TESSDATA_PREFIX``.
-  ``nutcracker --help`` describes the formats, the output's markers, the tools that formats need, exit statuses and caching.
-  The ``NUTCRACKER_CACHE_DIR``, ``NUTCRACKER_OCR_DIR``, ``NUTCRACKER_PDF_BACKEND`` and ``NUTCRACKER_OFFICE_CONVERTER`` environment variables set the command's ``--cache-dir``, ``--ocr-dir``, ``--pdf-backend`` and ``--office-converter`` options. They don't affect the Python API.
-  ``Converter(pdf_backend="pymupdf")`` and ``--pdf-backend pymupdf`` read PDFs and images with PyMuPDF, which the ``pymupdf`` extra installs.
-  ``Converter(office_converter="textutil")`` and ``--office-converter textutil`` convert .doc, .rtf, .odt and .ods files with ``textutil`` even where LibreOffice is installed, for example to keep matching text converted earlier with ``textutil``. A chosen office converter that isn't installed is an error.
-  RAR archives that 7-Zip can't decompress (Homebrew's and Ubuntu's 7-Zip have no RAR codecs) are extracted with RARLAB's unrar, if installed, before The Unarchiver. The Claude API's code execution sandbox has unrar, not The Unarchiver.

Changed
~~~~~~~

-  **Breaking:** PDFs and images are read with pypdfium2 and Pillow, which are now dependencies, instead of PyMuPDF (AGPL or a commercial licence, a 69 MB wheel). Their words differ from PyMuPDF's on about 9% of pages, by little (under 0.2% of pages are less than 90% alike), mostly in spacing and in the order of text on the same line: for example, a space after a superscript (``m2 "``), or a dash inside a word. Like PyMuPDF, pypdfium2 extracts the visible text of form fields, free-text annotations and stamps (like "Dokument podpisany przez …" in an e-signature box), and leaves out text off the page.
-  **Breaking:** .doc, .rtf, .odt and .ods files are converted with LibreOffice if installed, also on macOS, and with ``textutil`` only if not, so that the text is the same on every platform. Compared with LibreOffice's:

   -  ``textutil``'s text has Word's field codes, like ``PAGE \* MERGEFORMAT``, ``SHAPE \* MERGEFORMAT`` and ``HYPERLINK "https://…"``, and the page header on every page, like "Załącznik nr 9 do SWZ, znak: MWZ3.27.141.2023".
   -  ``textutil``'s tables are tab-separated, whereas LibreOffice's text goes through .docx and pandoc, whose tables are grid tables (``+---+`` and ``|``), and which keeps list numbers, like ``1)``.

-  LibreOffice runs with its headless backend (``SAL_USE_VCLPLUGIN=svp``), as in Anthropic's skills.
-  Cached conversions are invalidated (``OUTPUT_VERSION`` 3). Their key has the PDF library used, instead of PyMuPDF's version; the office converter used, instead of the versions of both LibreOffice and ``textutil``, so that installing LibreOffice where ``textutil`` is chosen, or a macOS update where LibreOffice is used, doesn't invalidate them; and no archive tool (7-Zip, unrar, The Unarchiver), as their versions don't change the extracted files. A file's key has only the tools its format needs (an archive's has all of them), so that, for example, a new pandoc doesn't invalidate cached PDFs.
-  A conversion that failed because a tool isn't installed or doesn't finish in time (:class:`~nutcracker.exceptions.UnavailableError`, previously a ``ConversionError``) isn't cached, so that it's tried again once the tool is installed. Other failures, like a corrupt file's, are cached.

Removed
~~~~~~~

-  **Breaking:** the ``pdf`` extra. To keep reading PDFs with PyMuPDF, install the ``pymupdf`` extra and set ``pdf_backend="pymupdf"``.

Fixed
~~~~~

-  On Windows, members of 7z and RAR archives with non-ASCII names are converted, instead of skipped: 7-Zip lists them in UTF-8, instead of the console's code page. Their names have forward slashes, as on other platforms.
-  OCR works with a ``TESSDATA_PREFIX`` folder that has only the models, without Tesseract's ``configs`` folder. The text is the same.
-  PDF pages with thousands of annotations convert in a fraction of a second, instead of minutes: only strike-out annotations are loaded.
-  A word whose box is over 1.5 times as tall as its font size (or, if that's unknown, 3 times as tall as the page's median word) isn't marked as struck through, as the line that crosses it is likely a border or a grid line. Such boxes are wrong: for example, PyMuPDF measures some fonts' words as 5 lines tall, and a drawing's grid references (B, C, D, E, F down its edge) can be read as one word. A large heading's box is as tall as its font size, so a strike through it is still marked. The output version is the same as 0.0.4a1's (3), whose limit was 2 times, so conversions cached with 0.0.4a1 aren't invalidated.

0.0.3 (2026-11-29)
------------------

Added
~~~~~

-  :func:`~nutcracker.archive.zip_info_name` decodes a ZIP member's name from a ``ZipInfo``.

Changed
~~~~~~~

-  **Breaking:** :func:`~nutcracker.archive.zip_name` takes the name's bytes, flags and extra field, as in a central directory, instead of a ``ZipInfo``.
-  Cached conversions are invalidated (``OUTPUT_VERSION`` 2), as member names change.

Fixed
~~~~~

Archive members are named as their archivers meant, and only files are listed as members.

-  ZIP member names are decoded from the Info-ZIP Unicode Path field, and as UTF-8 without the UTF-8 flag.
-  Bytes that an archiver escaped as U+EF00 + byte are decoded on their own, by :func:`~nutcracker.archive.unescape`, instead of with the rest of the name, which could garble it.
-  ZIPs read by 7-Zip (split ZIPs, and ZIPs that ``zipfile`` can't read) take their members' names from the central directory, if readable. 7-Zip reads names without the UTF-8 flag as cp437.
-  :func:`~nutcracker.archive.list_7z`'s names are repaired by :func:`~nutcracker.archive.member_title`, so :meth:`~nutcracker.Converter.convert` reports members' final names.
-  ZIP directories are recognized by their DOS or Unix attributes and by trailing backslashes, as well as by trailing slashes, instead of being reported as skipped members.

0.0.2 (2026-11-29)
------------------

Changed
~~~~~~~

-  Cached conversions are keyed by an output version, instead of the package's version, so that a release that doesn't change the output keeps them. This release keeps 0.0.1's.

Security
~~~~~~~~

-  Members of 7z and RAR archives that are symbolic links, or under linked folders, are reported as errors, instead of converted. A link could bring a local file's text into the output.
-  Members whose names have drive letters or control characters are reported as unsafe, instead of extracted. On Windows, a name like ``C:/…`` could be written outside the extraction folder.

0.0.1 (2026-11-29)
------------------

First release, extracted from an internal repository. Its output is the same, except:

-  A failure of pandoc or ``textutil`` is reported as ``ConversionError``, not ``RuntimeError``.
-  An error message names the file instead of giving its path, and has no temporary paths, so that it doesn't vary between machines or runs.
-  Without ``textutil``, .doc, .rtf, .odt and .ods files are converted with LibreOffice, else pandoc (.rtf and .odt).
-  If 7-Zip's ``7zz`` command isn't installed, ``7z`` is used.
-  If ``unar`` isn't installed, its absence is reported, instead of stopping the conversion.
