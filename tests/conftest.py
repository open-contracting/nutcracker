import pytest


@pytest.fixture(params=["pymupdf", "pypdfium2"])
def pdf_backend(request):
    return request.param
