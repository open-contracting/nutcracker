Nutcracker |release|
====================

.. include:: ../README.rst

The spotted nutcracker opens hard shells, stores thousands of seeds and remembers where every one is, even under snow. The library does the same: it opens PDFs, scans and nested archives, and caches what it extracts, keyed so that it finds it again.

Installation
------------

.. code-block:: bash

   pip install opencontracting-nutcracker

PDFs and images are read with `pypdfium2 <https://pypdfium2.readthedocs.io/>`__ (BSD-3-Clause and Apache-2.0, a 4 MB wheel) and Pillow, or with `PyMuPDF <https://pymupdf.readthedocs.io/>`__ (AGPL or a commercial licence, a 69 MB wheel), which the ``pymupdf`` extra installs:

.. code-block:: bash

   pip install opencontracting-nutcracker[pymupdf]

pypdfium2 is used, unless ``pdf_backend="pymupdf"`` (``--pdf-backend pymupdf`` on the command line) chooses PyMuPDF. The two libraries' words differ on about 9% of pages, by little (under 0.2% of pages are less than 90% alike): mostly spacing, and the order of text on the same line, like a link drawn apart from its sentence. So cached conversions are keyed by the library used.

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
   * - `unrar <https://www.rarlab.com/rar_add.htm>`__ (RARLAB's)
     - RAR archives, if 7-Zip can't decompress them (Homebrew's and Ubuntu's 7-Zip have no RAR codecs)
   * - `The Unarchiver <https://theunarchiver.com/command-line>`__ (``unar``)
     - RAR archives, if neither 7-Zip nor unrar can decompress them
   * - `LibreOffice <https://www.libreoffice.org>`__ (``soffice``)
     - .doc, .rtf, .odt, .ods
   * - ``textutil`` (macOS)
     - .doc, .rtf, .odt, .ods, without LibreOffice

Without LibreOffice or ``textutil``, .rtf and .odt files are converted with pandoc, and .doc and .ods files fail to convert. ``textutil``'s text differs from LibreOffice's: it has Word's field codes (like ``PAGE \* MERGEFORMAT``) and page headers, and tab-separated tables instead of HTML tables. For .ods files, it writes each cell on its own line, as displayed (like ``1,234.56 zł`` and ``23.5%``), instead of a sheet's rows as tab-separated values (like ``1234.56`` and ``0.235``).Install LibreOffice on macOS, too, for the same text on every platform. To keep using ``textutil`` where LibreOffice is installed, set ``office_converter="textutil"`` (``--office-converter textutil`` on the command line).

Installing the tools
~~~~~~~~~~~~~~~~~~~~

After installing, ``nutcracker --check`` reports what's missing (see `Usage`_).

On Ubuntu 24.04 or Debian:

.. code-block:: bash

   sudo apt-get update
   sudo apt-get install --no-install-recommends 7zip libreoffice-calc-nogui libreoffice-writer-nogui pandoc tesseract-ocr tesseract-ocr-pol unar unrar
   pip install opencontracting-nutcracker

``tesseract-ocr`` includes the orientation model. ``unrar`` is in Ubuntu's multiverse component (Debian's non-free). Ubuntu's own Python refuses ``pip install`` outside a virtual environment. On GitHub's Ubuntu runners, the ``apt-get install`` takes about 30 seconds.

On macOS, with `Homebrew <https://brew.sh>`__:

.. code-block:: bash

   brew install pandoc sevenzip tesseract unar
   brew install --cask libreoffice
   curl -sSfL -o "$(brew --prefix)/share/tessdata/pol.traineddata" https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/pol.traineddata
   pip install opencontracting-nutcracker

LibreOffice takes about 800 MB. Without it, ``textutil`` converts .doc, .rtf, .odt and .ods files (see above). Homebrew's ``tesseract-lang`` also installs the Polish model, with every other language. Ubuntu's ``tesseract-ocr-pol``, Homebrew's ``tesseract-lang`` and the ``curl`` command install the same model (tessdata_fast). Homebrew's ``rar`` cask, which includes unrar, is disabled; download unrar from `RARLAB <https://www.rarlab.com/download.htm>`__ instead, if wanted.

On Windows, with `Chocolatey <https://chocolatey.org>`__:

.. code-block:: bash

   choco install 7zip pandoc
   pip install opencontracting-nutcracker

Windows is tested with 7-Zip, pandoc, PyMuPDF and pypdfium2 only. Tesseract's Windows installer lacks the Polish model, and The Unarchiver has no Windows command. Chocolatey's 7-Zip decompresses RAR archives itself.

In a coding agent's cloud environment
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Cloud environments for coding agents run Ubuntu, and allow ``apt-get`` and ``pip`` by default. Put the Ubuntu commands above (with ``sudo`` if the script doesn't run as root):

-  **Claude Code on the web**: in the environment's `setup script <https://code.claude.com/docs/en/cloud-environments>`__, which runs as root on Ubuntu 24.04. An environment is cached if its setup script finishes in about five minutes.
-  **OpenAI Codex**: in the environment's `setup script <https://learn.chatgpt.com/docs/environments/cloud-environment>`__. The agent has no internet access by default, but the setup script does.
-  **GitHub Copilot coding agent**: in the ``copilot-setup-steps`` job of ``.github/workflows/copilot-setup-steps.yml`` (`documentation <https://docs.github.com/en/copilot/how-tos/use-copilot-agents/coding-agent/customize-the-agent-environment>`__):

   .. code-block:: yaml

      on: workflow_dispatch
      jobs:
        copilot-setup-steps:
          runs-on: ubuntu-latest
          steps:
            - uses: actions/setup-python@v7
              with:
                python-version: '3.14'
            - run: |
                sudo apt-get update
                sudo apt-get install --no-install-recommends 7zip libreoffice-calc-nogui libreoffice-writer-nogui pandoc tesseract-ocr tesseract-ocr-pol unar unrar
                pip install opencontracting-nutcracker

In claude.ai's code execution sandbox, Nutcracker runs, and .7z and .rar archives need 7-Zip and unrar installed. As tested on 2026-12-01, with code execution and network access to package managers enabled (other accounts' settings may differ), the sandbox had Python 3.13, pypdfium2, Pillow, click, openpyxl and xlrd; Tesseract 5.3.4 with the Polish and orientation models; LibreOffice 24.2 and pandoc 3.1; ``pip install`` from PyPI (with ``--break-system-packages``); and ``apt-get install`` from Ubuntu. It had no 7-Zip, unrar or unar. 7-Zip and unrar install, for the conversation only, with:

.. code-block:: bash

   apt-get update
   apt-get install --no-install-recommends 7zip unrar

Run ``nutcracker --check`` there to see what's available.

In the Claude API's code execution sandbox, Nutcracker runs, and OCR in Polish needs its model uploaded. As tested on 2026-12-01, the sandbox had Python 3.11, pypdfium2, Pillow, click, openpyxl and xlrd; Tesseract 5.3.0 with only the English and orientation models; LibreOffice 7.4 (which converts only with its headless backend, as Nutcracker runs it), pandoc 2.17, 7-Zip (without RAR codecs) and unrar; and no internet access. So, upload Nutcracker's wheel with the Files API and ``pip install --no-deps`` it. For OCR in Polish, also upload ``pol.traineddata`` (it lands in ``/files/input/<id>/``) from `tessdata_fast <https://github.com/tesseract-ocr/tessdata_fast>`__ (4.8 MB), and put it in a folder with the sandbox's orientation model, which is the same as tessdata_fast's:

.. code-block:: bash

   mkdir ~/tessdata
   cp /files/input/*/pol.traineddata /usr/share/tesseract-ocr/5/tessdata/osd.traineddata ~/tessdata/
   export TESSDATA_PREFIX=~/tessdata

Usage
-----

From the command line, print a file's text:

.. code-block:: bash

   nutcracker path/to/file.pdf

Or an archive's text, with a ``# member`` line before each member:

.. code-block:: bash

   nutcracker path/to/archive.zip

Check which tools are installed, how each format is converted, and what fails without the missing tools:

.. code-block:: bash

   nutcracker --check

With ``--json``, the report is JSON: ``tools`` (each tool's version, or ``null``), ``formats`` (the tools that convert each suffix, or ``null`` if it fails), ``problems`` and ``notes``. The exit status is 1 if anything fails. An agent's skill can run it first, and tell the user what to install.

Run ``nutcracker --help`` for options. It describes the formats, the output's markers, the tools that formats need, exit statuses and caching, so that an agent can use the command from it alone. Without installing, run ``uvx --from opencontracting-nutcracker nutcracker --help``.

The ``NUTCRACKER_CACHE_DIR``, ``NUTCRACKER_OCR_DIR``, ``NUTCRACKER_PDF_BACKEND``, ``NUTCRACKER_OFFICE_CONVERTER`` and ``NUTCRACKER_EXTRACT_THREADS`` environment variables set the ``--cache-dir``, ``--ocr-dir``, ``--pdf-backend``, ``--office-converter`` and ``--extract-threads`` options, for example to point an agent's skill at a persistent folder. They don't affect the Python API.

From Python:

.. code-block:: python

   from nutcracker import Converter, render

   converter = Converter(cache_dir="cache", ocr_dir="cache/ocr")
   data = converter.convert("archive.zip")
   for item in data["items"]:
       print(render(item["pages"], item["flags"], header=f"# {item['member']}"))
   for error in data["errors"]:
       print(error)

To read only a PDF's text layer, for example from a crawler, :func:`~nutcracker.pdf_text` takes a path or bytes, and returns each page's text, without OCR or markers.

A file that fails to convert is left out of ``items``, and its error is reported in ``errors``. Members of archives in formats that aren't converted (like CAD drawings) are reported in ``skipped``.

How files are converted
~~~~~~~~~~~~~~~~~~~~~~~

PDF
  Each page's text layer is extracted. A page up to A3 without a text layer, or with little text under an image that covers it (a scan under a stamp), is OCR'd at 300 dpi; if Tesseract's orientation detection suggests a rotation, the more confident reading is kept. Struck-through words are wrapped in ``[skreślono: …]``. A larger page without text is flagged as a ``drawing``, and a page without text as ``no text``.
Images
  OCR'd like PDF pages.
Word (.docx, .docm)
  Converted by pandoc, after list numbers are made literal (as Word displays them), tracked changes are marked (see below), and struck-through text is wrapped in ``[skreślono: …]``. Tables are written as HTML, with each cell's text as plain text, like the rest of the document. Footnotes are numbered in order and written at the end, including those in tables. The same applies to .pptx and .html files.
Word (.doc), RTF, OpenDocument text (.odt)
  Converted to .docx by LibreOffice, then as .docx. Without LibreOffice, converted by ``textutil``, unless it has struck-through text, in which case ``textutil`` converts it to .docx first. If LibreOffice doesn't finish in 10 minutes (it loops forever on some files), converted by ``textutil`` if installed, unless ``office_converter="libreoffice"``. The same applies to .ods files. Tracked changes are marked only if LibreOffice converts the file, and a .doc file's moves (at least, in a .doc that LibreOffice writes) are marked as deletions and insertions. ``textutil`` accepts tracked changes, except in an .rtf file, whose deleted text it keeps, unmarked.
Spreadsheets (.xlsx, .xlsm, .xls, .ods)
  One page per sheet, with tab-separated cells. Struck-through cells, and struck-through text within cells, are wrapped in ``[skreślono: …]``, except text within an .xlsx cell stored as an inline string, as openpyxl writes it (Excel doesn't). Runs of identical rows are collapsed, and sheets are truncated after 5,000 rows.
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
``[usunięto: …]``
  Around text deleted with Word's tracked changes, as in a document that shows its amendments. *Usunięto* is Polish for "deleted".
``[dodano: …]``
  Around text inserted with Word's tracked changes. *Dodano* is Polish for "added".
``[przeniesiono stąd: …]``, ``[przeniesiono tutaj: …]``
  Around text moved with Word's tracked changes, where it was and where it is. *Przeniesiono stąd* and *przeniesiono tutaj* are Polish for "moved from here" and "moved here".
``## Sheet: NAME``
  Before each sheet of a spreadsheet.
``[previous row repeated N times]``
  After a row that is repeated, instead of its repetitions.
``[truncated after N of M rows]``
  At the end of a sheet with more than 5,000 rows (after collapsing repeated rows).

Caching
~~~~~~~

With ``cache_dir``, a conversion is cached by the files' names and contents (SHA-256), and the options (OCR, the PDF library and the office converter). Its record has the steps that each file, or archive member, went through, like pandoc or Tesseract, with the versions of Nutcracker's step and of the tool or library. A cached conversion is used if each of its files went through the current versions of its steps. Otherwise, it's converted again, but only an archive's members whose steps changed: for example, a new pandoc reconverts an archive's .docx members, not its PDFs, and a fallback (like LibreOffice for an .xls file that xlrd can't read) is recorded as a step of its own. The archive tools aren't steps, as their versions don't change the extracted files. A conversion that failed because a tool isn't installed or doesn't finish in time isn't cached, so that it's tried again once the tool is installed, except a LibreOffice timeout, which is tried again once LibreOffice is updated.

Conversions cached by Nutcracker 0.0.6 or earlier are moved to this layout when their files are converted, without converting them again, with steps that their formats go through. Their errors are converted again, once.

With ``ocr_dir``, OCR text is stored by page, by the file's content and by the versions of Tesseract, its models and MuPDF. A file keeps its OCR text if it is renamed or repacked in another archive.

To OCR many files in parallel, set ``ocr_queue_dir`` and convert the files: pages missing from the OCR store are queued in :attr:`~nutcracker.Converter.ocr_queue` instead of OCR'd. Then, OCR them in parallel with :meth:`~nutcracker.Converter.ocr_pages` and :meth:`~nutcracker.Converter.save_ocr`, and convert the files again without ``ocr_queue_dir``. With ``cache_dir``, converting a file again before its pages' OCR is saved, for example after a restart, only queues the pages still missing, without converting the file.

.. toctree::
   :caption: Contents

   api/index
   contributing/index
   changelog

Copyright (c) 2026 Open Contracting Partnership, released under the BSD license
