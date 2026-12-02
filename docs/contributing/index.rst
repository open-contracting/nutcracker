Contributing
============

Setup
-----

Set up the git pre-commit hook:

.. code-block:: bash

   pip install pre-commit
   pre-commit install

Install the command-line tools listed in :doc:`../index`. Tests that need a missing tool are skipped.

Run the tests:

.. code-block:: bash

   pip install -e .[pdf,test]
   pytest -W error

Change the output
-----------------

A change that can give different output for the same input (in :meth:`~nutcracker.Converter.convert`'s items, errors or skipped members) must increment the version of the step that it changes, in ``STEPS`` in ``nutcracker/__init__.py``, which invalidates the cached conversions of the files that went through that step. A new step needs ``use()`` (from ``nutcracker.util``) where it runs. A change to the cache's layout must increment ``OUTPUT_VERSION``, which invalidates every cached conversion. A release that doesn't change the output keeps them.

A change to how pages are OCR'd (like the resolution) must increment ``OCR_VERSION`` in ``nutcracker/pdf.py``, which invalidates the OCR store. Otherwise, the OCR store's folder name must stay the same for the same tools.
