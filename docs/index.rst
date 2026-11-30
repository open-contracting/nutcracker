Nutcracker |release|
====================

.. include:: ../README.rst

The spotted nutcracker opens hard shells, stores thousands of seeds and remembers where every one is, even under snow. The library does the same: it opens PDFs, scans and nested archives, and caches what it extracts, keyed so that it finds it again.

Installation
------------

.. code-block:: bash

   pip install opencontracting-nutcracker[pdf]

The ``pdf`` extra installs `PyMuPDF <https://pymupdf.readthedocs.io/>`__, which is needed to convert PDFs and images. PyMuPDF is licensed under the AGPL, so it is optional.

Nutcracker calls these command-line tools, if installed:

.. list-table::
   :header-rows: 1

   * - Tool
     - Converts
   * - `pandoc <https://pandoc.org>`__
     - .docx, .docm, .pptx, .html, .htm (and .odt, .rtf, as below)
   * - `Tesseract <https://tesseract-ocr.github.io>`__, with the Polish (``pol``) and orientation (``osd``) models
     - PDF pages without a text layer, and images
   * - `7-Zip <https://www.7-zip.org>`__ (``7zz`` or ``7z``)
     - .7z, .rar, split archives, and ZIPs that Python can't read
   * - `The Unarchiver <https://theunarchiver.com/command-line>`__ (``unar``)
     - RAR archives that 7-Zip can't decompress
   * - ``textutil`` (macOS)
     - .doc, .rtf, .odt, .ods
   * - `LibreOffice <https://www.libreoffice.org>`__ (``soffice``)
     - .doc, .rtf, .odt, .ods, without ``textutil``

Without ``textutil`` or LibreOffice, .rtf and .odt files are converted with pandoc, and .doc and .ods files fail to convert. The output of ``textutil`` and of LibreOffice differ, so the same .doc file can yield different text on macOS and Linux.

Usage
-----

From the command line, print a file's text:

.. code-block:: bash

   nutcracker path/to/file.pdf

Or an archive's text, with a ``# member`` line before each member:

.. code-block:: bash

   nutcracker path/to/archive.zip

Run ``nutcracker --help`` for options. The ``NUTCRACKER_CACHE_DIR`` and ``NUTCRACKER_OCR_DIR`` environment variables set the ``--cache-dir`` and ``--ocr-dir`` options, for example to point an agent's skill at a persistent folder. They don't affect the Python API.

From Python:

.. code-block:: python

   from nutcracker import Converter, render

   converter = Converter(cache_dir="cache", ocr_dir="cache/ocr")
   data = converter.convert("archive.zip")
   for item in data["items"]:
       print(render(item["pages"], item["flags"], header=f"# {item['member']}"))
   for error in data["errors"]:
       print(error)

A file that fails to convert is left out of ``items``, and its error is reported in ``errors``. Members of archives in formats that aren't converted (like CAD drawings) are reported in ``skipped``.

How files are converted
~~~~~~~~~~~~~~~~~~~~~~~

PDF
  Each page's text layer is extracted. A page up to A3 without a text layer, or with little text under an image that covers it (a scan under a stamp), is OCR'd at 300 dpi; if Tesseract's orientation detection suggests a rotation, the more confident reading is kept. Struck-through words are wrapped in ``[skreślono: …]``. A larger page without text is flagged as a ``drawing``, and a page without text as ``no text``.
Images
  OCR'd like PDF pages.
Word (.docx, .docm)
  Converted by pandoc, after list numbers are made literal (as Word displays them) and struck-through text is wrapped in ``[skreślono: …]``.
Word (.doc), RTF, OpenDocument text (.odt)
  Converted by ``textutil``, unless it has struck-through text, in which case it is converted to .docx first.
Spreadsheets (.xlsx, .xlsm, .xls, .ods)
  One page per sheet, with tab-separated cells. Runs of identical rows are collapsed, and sheets are truncated after 5,000 rows.
XML
  The text content, joined by spaces.
Text
  Decoded as UTF-8, else Windows-1250, else ISO-8859-1.

A file whose content doesn't match its extension (like a PDF named .doc) is converted according to its content.

Output
~~~~~~

:meth:`~nutcracker.Converter.convert` returns each file's text by page (by sheet, for a spreadsheet), with a flag for each page. :func:`~nutcracker.render` joins the pages into one text. Markers are written into the text, so that its reader, whether a person or a language model, can tell OCR'd, missing, deleted and omitted text from the rest:

``[page N]``
  Before each page, if the file has more than one.
``[page N: ocr]``
  Before a page whose text is from OCR, which can misread characters.
``[page N: no text]``
  Before a page without text, like a blank page or a scan that wasn't OCR'd.
``[page N: drawing]``
  Before a page larger than A3 without text, like a technical drawing.
``[skreślono: …]``
  Around struck-through text: deleted, but still visible. *Skreślono* is Polish for "struck out".
``## Sheet: NAME``
  Before each sheet of a spreadsheet.
``[previous row repeated N times]``
  After a row that is repeated, instead of its repetitions.
``[truncated after N of M rows]``
  At the end of a sheet with more than 5,000 rows (after collapsing repeated rows).

Caching
~~~~~~~

With ``cache_dir``, a conversion is cached by the files' names and contents (SHA-256), whether OCR is on, Nutcracker's output version, and the versions of the tools and libraries that shape its output. A new version of any of these is a cache miss. The output version changes only with releases that can change the output.

With ``ocr_dir``, OCR text is stored by page, by the file's content and by the versions of Tesseract, its models and MuPDF. A file keeps its OCR text if it is renamed or repacked in another archive.

To OCR many files in parallel, set ``ocr_queue_dir`` and convert the files: pages missing from the OCR store are queued in :attr:`~nutcracker.Converter.ocr_queue` instead of OCR'd. Then, OCR them in parallel with :meth:`~nutcracker.Converter.ocr_pages` and :meth:`~nutcracker.Converter.save_ocr`, and convert the files again without ``ocr_queue_dir``.

.. toctree::
   :caption: Contents

   api/index
   contributing/index
   changelog

Copyright (c) 2026 Open Contracting Partnership, released under the BSD license
