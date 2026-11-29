Changelog
=========

0.0.1 (Unreleased)
------------------

First release, with the per-file conversion of ``evals/scripts/build_corpus.py`` in the oecd-poland repository. Its output is the same, except:

-  A failure of pandoc or ``textutil`` is reported as ``ConversionError``, not ``RuntimeError``.
-  An error message names the file instead of giving its path, and has no temporary paths, so that it doesn't vary between machines or runs.
-  Without ``textutil``, .doc, .rtf, .odt and .ods files are converted with LibreOffice, else pandoc (.rtf and .odt).
-  If 7-Zip's ``7zz`` command isn't installed, ``7z`` is used.
-  If ``unar`` isn't installed, its absence is reported, instead of stopping the conversion.
