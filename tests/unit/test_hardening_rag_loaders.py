# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Ingestion stays inside what it was pointed at, and OCR has a ceiling.

``load_directory`` is given a folder and should index that folder: a symbolic
link inside it must not pull in a file from somewhere else unless the caller
asks. The OCR fallback for scanned PDFs renders and reads pages, so the
number of pages and the size of the file it accepts are bounded, with
parameters to raise the bounds.

Everything runs under ``tmp_path``. The PDF tests use stand-ins for the
rendering and OCR libraries, so no page is rendered and nothing is installed.
"""

from __future__ import annotations

import pathlib
import sys
import types
from typing import Any

import pytest

from locus.rag.loaders import load_directory
from locus.rag.multimodal import PDFProcessor


# ------------------------------------------------------------ load_directory


def _symlink(link: pathlib.Path, target: pathlib.Path) -> None:
    """Create ``link`` -> ``target``, or skip where the platform does not allow it."""
    try:
        link.symlink_to(target, target_is_directory=target.is_dir())
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symbolic links are not available here: {exc}")


@pytest.fixture
def corpus(tmp_path: pathlib.Path) -> pathlib.Path:
    """A folder to ingest, next to a folder that is not part of it."""
    root = tmp_path / "corpus"
    root.mkdir()
    (root / "note.md").write_text("inside the corpus")
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "private.txt").write_text("outside the corpus")
    return root


def _contents(documents: list[Any]) -> list[str]:
    return sorted(document.content for document in documents)


def test_a_linked_file_outside_the_folder_is_not_loaded(corpus: pathlib.Path) -> None:
    _symlink(corpus / "linked.txt", corpus.parent / "elsewhere" / "private.txt")

    assert _contents(load_directory(corpus)) == ["inside the corpus"]


def test_a_linked_folder_outside_the_folder_is_not_loaded(corpus: pathlib.Path) -> None:
    _symlink(corpus / "linked", corpus.parent / "elsewhere")

    assert _contents(load_directory(corpus, glob="*/*")) == []
    assert _contents(load_directory(corpus)) == ["inside the corpus"]


def test_a_glob_that_climbs_out_of_the_folder_loads_nothing_from_outside(
    corpus: pathlib.Path,
) -> None:
    assert _contents(load_directory(corpus, glob="../elsewhere/*")) == []


def test_a_link_that_stays_inside_the_folder_is_loaded(corpus: pathlib.Path) -> None:
    _symlink(corpus / "alias.md", corpus / "note.md")

    assert _contents(load_directory(corpus)) == ["inside the corpus", "inside the corpus"]


def test_links_are_followed_when_asked(corpus: pathlib.Path) -> None:
    _symlink(corpus / "linked.txt", corpus.parent / "elsewhere" / "private.txt")

    loaded = load_directory(corpus, follow_symlinks=True)

    assert _contents(loaded) == ["inside the corpus", "outside the corpus"]


def test_a_folder_reached_through_a_link_is_still_its_own_root(tmp_path: pathlib.Path) -> None:
    """Pointing the loader at a link to a folder loads that folder."""
    real = tmp_path / "real"
    real.mkdir()
    (real / "note.txt").write_text("the real folder")
    _symlink(tmp_path / "shortcut", real)

    assert _contents(load_directory(tmp_path / "shortcut")) == ["the real folder"]


# ------------------------------------------------------------------- PDF OCR


class _FakeRenderer:
    """Stands in for ``pdf2image``: a document of ``pages`` pages, rendered on request."""

    def __init__(self, pages: int) -> None:
        self.pages = pages
        self.spans: list[tuple[int | None, int | None]] = []

    def convert_from_bytes(
        self, data: bytes, first_page: int | None = None, last_page: int | None = None
    ) -> list[str]:
        self.spans.append((first_page, last_page))
        first = first_page or 1
        last = min(last_page or self.pages, self.pages)
        return [f"page {number}" for number in range(first, last + 1)]


@pytest.fixture
def scanned_pdf(monkeypatch: pytest.MonkeyPatch) -> _FakeRenderer:
    """A 500-page scan: no text layer, a renderer and an OCR engine that count calls."""
    renderer = _FakeRenderer(pages=500)
    pdf2image = types.ModuleType("pdf2image")
    pdf2image.convert_from_bytes = renderer.convert_from_bytes  # type: ignore[attr-defined]
    pytesseract = types.ModuleType("pytesseract")
    pytesseract.image_to_string = lambda image: f"text of {image}"  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "pdf2image", pdf2image)
    monkeypatch.setitem(sys.modules, "pytesseract", pytesseract)
    # No text layer: both text extractors are absent, so the OCR fallback runs.
    monkeypatch.setitem(sys.modules, "pypdf", None)
    monkeypatch.setitem(sys.modules, "PyPDF2", None)
    return renderer


PDF_BYTES = b"%PDF-1.4 stand-in"


def _pages_read(text: str) -> int:
    return text.count("text of page ")


async def test_ocr_reads_a_bounded_number_of_pages_by_default(scanned_pdf: _FakeRenderer) -> None:
    from locus.rag.multimodal import DEFAULT_MAX_OCR_PAGES

    result = await PDFProcessor().process(PDF_BYTES)

    assert result.metadata["extraction_method"] == "ocr"
    assert _pages_read(result.text) == DEFAULT_MAX_OCR_PAGES
    assert scanned_pdf.pages > DEFAULT_MAX_OCR_PAGES
    assert result.metadata["ocr_pages"] == DEFAULT_MAX_OCR_PAGES
    assert result.metadata["ocr_page_limit_reached"] is True


async def test_ocr_never_renders_the_whole_document_at_once(scanned_pdf: _FakeRenderer) -> None:
    await PDFProcessor().process(PDF_BYTES)

    assert scanned_pdf.spans, "the renderer was asked for pages"
    for first, last in scanned_pdf.spans:
        assert first is not None
        assert last is not None
        assert 0 <= last - first < 16


async def test_the_page_bound_can_be_lowered_and_raised(scanned_pdf: _FakeRenderer) -> None:
    few = await PDFProcessor(max_ocr_pages=3).process(PDF_BYTES)
    assert _pages_read(few.text) == 3
    assert few.text.startswith("--- Page 1 ---")
    assert "--- Page 3 ---" in few.text

    everything = await PDFProcessor(max_ocr_pages=1000).process(PDF_BYTES)
    assert _pages_read(everything.text) == 500
    assert everything.metadata["ocr_pages"] == 500
    assert "ocr_page_limit_reached" not in everything.metadata


async def test_the_page_bound_can_be_set_for_one_call(scanned_pdf: _FakeRenderer) -> None:
    result = await PDFProcessor().process(PDF_BYTES, max_ocr_pages=2)

    assert _pages_read(result.text) == 2


async def test_a_file_over_the_size_bound_is_not_sent_to_ocr(scanned_pdf: _FakeRenderer) -> None:
    result = await PDFProcessor(max_ocr_bytes=8).process(PDF_BYTES)

    assert scanned_pdf.spans == []
    assert result.metadata["extraction_method"] == "failed"
    assert "max_ocr_bytes" in result.metadata["ocr_skipped"]

    raised = await PDFProcessor(max_ocr_bytes=8).process(PDF_BYTES, max_ocr_bytes=1024)
    assert raised.metadata["extraction_method"] == "ocr"


@pytest.mark.parametrize("kwargs", [{"max_ocr_pages": 0}, {"max_ocr_bytes": -1}])
def test_bounds_must_be_positive(kwargs: dict[str, int]) -> None:
    with pytest.raises(ValueError, match="max_ocr_"):
        PDFProcessor(**kwargs)


class _FakeEmbedder:
    """Returns a fixed vector per text, so nothing is sent anywhere."""

    async def embed_documents(self, texts: list[str]) -> list[Any]:
        return [types.SimpleNamespace(embedding=[1.0, 0.0, 0.0]) for _ in texts]


async def test_the_retriever_passes_the_bounds_on(scanned_pdf: _FakeRenderer) -> None:
    from locus.rag.retriever import RAGRetriever
    from locus.rag.stores.memory import InMemoryVectorStore

    store = InMemoryVectorStore(dimension=3)
    retriever = RAGRetriever(embedder=_FakeEmbedder(), store=store)

    (doc_id,) = await retriever.add_pdf(PDF_BYTES, chunk=False, max_ocr_pages=2)

    stored = await store.get(doc_id)
    assert stored is not None
    assert _pages_read(stored.content) == 2
    assert stored.metadata["ocr_page_limit_reached"] is True
