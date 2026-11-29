Changelog
=========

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
