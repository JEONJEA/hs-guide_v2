from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from threading import Barrier, Event, Lock
from types import SimpleNamespace

import pytest

from hsu_guide.api.errors import ApiError
from hsu_guide.config.settings import PROJECT_ROOT
from hsu_guide.ingestion import pdf


@pytest.fixture
def pdfium_probe(monkeypatch):
    probe = SimpleNamespace(
        gate=None, failure=None, entered=Event(), release=Event(),
        second_precheck=Event(), overlap=Event(), active=0, peak=0, created=0, prechecks=0,
    )
    guard = Lock()

    def structure(*args):
        with guard:
            probe.prechecks += 1
            if probe.prechecks == 2:
                probe.second_precheck.set()
        return nullcontext(SimpleNamespace(doc=SimpleNamespace(encryption=False)))

    class Document:
        def __init__(self, content):
            with guard:
                self.first = probe.created == 0
                probe.created += 1
                probe.active += 1
                probe.peak = max(probe.peak, probe.active)
                if probe.active > 1:
                    probe.overlap.set()
            try:
                self.visit("open")
            except Exception:
                self.finish()
                raise

        def visit(self, stage):
            if self.first and probe.gate == stage:
                probe.entered.set()
                if not probe.release.wait(5):
                    raise RuntimeError("Test did not release the PDFium operation")
            if probe.failure == stage:
                probe.failure = None
                raise RuntimeError("Synthetic PDFium failure")

        def finish(self):
            with guard:
                probe.active -= 1

        def __enter__(self):
            return self

        def __exit__(self, *args):
            try:
                self.visit("document_close")
            finally:
                self.finish()

        def __len__(self):
            return 1

        def __getitem__(self, index):
            return Page(self)

    class Page:
        def __init__(self, document):
            self.document = document

        def get_textpage(self):
            return Text(self.document)

        def close(self):
            self.document.visit("page_close")

    class Text:
        def __init__(self, document):
            self.document = document

        def get_text_bounded(self, **kwargs):
            self.document.visit("read")
            return "Document evidence"

        def close(self):
            self.document.visit("text_close")

    monkeypatch.setattr(pdf.pdfplumber, "open", structure)
    monkeypatch.setattr(pdf.pdfium, "PdfDocument", Document)
    return probe


PDFIUM_STAGES = ["open", "read", "text_close", "page_close", "document_close"]


@pytest.mark.parametrize("stage", PDFIUM_STAGES)
def test_pdfium_serializes_creation_extraction_and_cleanup(pdfium_probe, stage):
    probe = pdfium_probe
    probe.gate = stage
    content = b"x" * pdf.FAST_PDF_THRESHOLD
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(pdf.extract, content)
        try:
            assert probe.entered.wait(5), "First request did not reach the gated operation"
            second = executor.submit(pdf.extract, content)
            assert probe.second_precheck.wait(5), "Second request did not reach extraction"
            assert not probe.overlap.wait(0.2), "PDFium document lifetimes overlapped"
        finally:
            probe.release.set()
        expected = [pdf.Page(1, "Document evidence")]
        assert first.result(timeout=5) == expected
        assert second.result(timeout=5) == expected
    assert probe.peak == 1 and probe.active == 0


@pytest.mark.parametrize("stage", PDFIUM_STAGES)
def test_pdfium_failure_releases_lock_for_next_request(pdfium_probe, stage):
    probe = pdfium_probe
    probe.failure = stage
    content = b"x" * pdf.FAST_PDF_THRESHOLD
    with pytest.raises(ApiError) as error:
        pdf.extract(content)
    assert error.value.status == 422 and error.value.code == "PDF_TEXT_UNAVAILABLE"
    with ThreadPoolExecutor(max_workers=1) as executor:
        assert executor.submit(pdf.extract, content).result(timeout=5) == [pdf.Page(1, "Document evidence")]
    assert probe.active == 0


def test_small_pdf_does_not_wait_for_pdfium(pdfium_probe, monkeypatch):
    probe = pdfium_probe
    probe.gate = "read"
    expected = [pdf.Page(1, "Small PDF evidence")]
    monkeypatch.setattr(pdf, "_extract_pdfplumber", lambda content: expected)
    with ThreadPoolExecutor(max_workers=2) as executor:
        large = executor.submit(pdf.extract, b"x" * pdf.FAST_PDF_THRESHOLD)
        try:
            assert probe.entered.wait(5)
            assert executor.submit(pdf.extract, b"small").result(timeout=5) == expected
            assert not large.done()
        finally:
            probe.release.set()
        assert large.result(timeout=5) == [pdf.Page(1, "Document evidence")]


def test_actual_guidebook_concurrent_results_match_serial_extraction():
    content = (PROJECT_ROOT / "docs/pdf/2026 신편입생 대학생활 가이드북 - 내지(최종) 게시.pdf").read_bytes()
    expected = pdf.extract(content)
    assert len(expected) == 112
    start = Barrier(2)

    def extract_together():
        start.wait(timeout=5)
        return pdf.extract(content)

    with ThreadPoolExecutor(max_workers=2) as executor:
        requests = [executor.submit(extract_together) for _ in range(2)]
        assert all(request.result(timeout=30) == expected for request in requests)
