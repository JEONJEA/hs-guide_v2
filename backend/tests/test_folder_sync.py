from datetime import date
from hashlib import sha256
from threading import Event
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient

from hsu_guide.api.app import create_app
from hsu_guide.api.errors import ApiError
from hsu_guide.api.models import ExtractedMetadata, Metadata
from hsu_guide.config.settings import Settings
from hsu_guide.documents.folder_sync import FolderSync, append_manifest, load_manifest
from test_integration import synthetic_pdf

MANIFEST_HEAD = (
    "# reviewed manifest\r\n"
    "# null means unknown\r\n"
    "\r\n"
    "- title: 휴학 안내\r\n"
    "  originalFileName: known.pdf\r\n"
    "  documentType: ACADEMIC_GUIDE\r\n"
    "  category: 학적\r\n"
    "  department: null\r\n"
    "  sourceUrl: https://www.hs.ac.kr/kor/4929/subview.do\r\n"
)


def known_metadata(**changes):
    values = dict(
        title="휴학 안내", document_type="ACADEMIC_GUIDE", category="학적",
        source_url="https://www.hs.ac.kr/kor/4929/subview.do",
    )
    return Metadata(**(values | changes))


def db_row(metadata, status="READY", id=1):
    return {"id": id, "status": status, **metadata.model_dump(), "file_hash": "x", "page_count": 1}


class FakeStore:
    def __init__(self):
        self.rows = {}

    def find_by_hash(self, file_hash):
        return self.rows.get(file_hash)


class FakeDocuments:
    def __init__(self):
        self.store = FakeStore()
        self.calls = []
        self.error = None

    def register(self, content, filename, content_type, metadata):
        self.calls.append(("register", filename, metadata))
        if self.error:
            raise self.error

    def reprocess(self, id, content, metadata):
        self.calls.append(("reprocess", id, metadata))


class FakeModels:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = 0

    def extract_metadata(self, text, filename):
        self.calls += 1
        if self.fail:
            raise ApiError(503, "METADATA_EXTRACTION_UNAVAILABLE", "test")
        assert "Folder" in text
        return ExtractedMetadata(
            title="자동 추출 문서", document_type="NOTICE", category="공지", department=None,
            academic_year=2027, admission_year_from=None, admission_year_to=None,
            effective_from="2027-03-01", effective_to=None, revision=None,
        )


@pytest.fixture
def folder(tmp_path):
    pdf_dir = tmp_path / "pdf"
    pdf_dir.mkdir()
    manifest = tmp_path / "manifest.yaml"
    manifest.write_bytes(MANIFEST_HEAD.encode("utf-8"))
    settings = Settings(pdf_dir=pdf_dir, metadata_manifest=manifest, default_source_url="https://www.hs.ac.kr/")
    documents, models = FakeDocuments(), FakeModels()
    return SimpleNamespace(
        pdf_dir=pdf_dir, manifest=manifest, settings=settings, documents=documents, models=models,
        sync=FolderSync(documents, models, settings),
    )


def add_pdf(folder, name, text="Folder evidence"):
    content = synthetic_pdf(text)
    (folder.pdf_dir / name).write_bytes(content)
    return sha256(content).hexdigest()


def outcome(report):
    return {r.file: (r.action, r.reason) for r in report.results}


def test_manifest_entry_is_registered_and_unchanged_ready_document_is_skipped(folder):
    file_hash = add_pdf(folder, "known.pdf")
    report = folder.sync.run()
    assert outcome(report) == {"known.pdf": ("registered", "NEW")}
    assert folder.documents.calls == [("register", "known.pdf", known_metadata())]

    folder.documents.store.rows[file_hash] = db_row(known_metadata())
    assert outcome(folder.sync.run()) == {"known.pdf": ("skipped", "UP_TO_DATE")}
    assert len(folder.documents.calls) == 1 and folder.models.calls == 0


def test_changed_manifest_reprocesses_ready_document(folder):
    file_hash = add_pdf(folder, "known.pdf")
    folder.documents.store.rows[file_hash] = db_row(known_metadata(category="수업"), id=7)
    report = folder.sync.run()
    assert outcome(report) == {"known.pdf": ("reprocessed", "MANIFEST_CHANGED")}
    assert report.results[0].detail == "category"
    assert folder.documents.calls == [("reprocess", 7, known_metadata())]


@pytest.mark.parametrize("status", ["FAILED", "PROCESSING"])
def test_failed_or_processing_document_goes_through_register(folder, status):
    file_hash = add_pdf(folder, "known.pdf")
    folder.documents.store.rows[file_hash] = db_row(known_metadata(), status=status)
    assert outcome(folder.sync.run()) == {"known.pdf": ("registered", "RETRY_" + status)}
    folder.documents.error = ApiError(409, "DUPLICATE_DOCUMENT", "busy")
    assert outcome(folder.sync.run()) == {"known.pdf": ("skipped", "IN_PROGRESS_OR_DUPLICATE")}


def test_document_registered_from_screen_keeps_its_metadata(folder):
    file_hash = add_pdf(folder, "screen.pdf")
    folder.documents.store.rows[file_hash] = db_row(known_metadata(title="화면 등록"))
    assert outcome(folder.sync.run()) == {"screen.pdf": ("skipped", "REGISTERED_WITHOUT_MANIFEST")}
    assert folder.models.calls == 0 and folder.documents.calls == []
    assert folder.manifest.read_bytes() == MANIFEST_HEAD.encode("utf-8")


def test_new_pdf_without_manifest_is_extracted_appended_and_registered(folder):
    add_pdf(folder, "new.pdf")
    assert outcome(folder.sync.run()) == {"new.pdf": ("extracted", "NOT_IN_MANIFEST")}
    _, name, metadata = folder.documents.calls[0]
    assert name == "new.pdf" and metadata.source_url == "https://www.hs.ac.kr/"
    assert metadata.effective_from == date(2027, 3, 1)

    raw = folder.manifest.read_bytes()
    assert raw.startswith(MANIFEST_HEAD.encode("utf-8")) and b"\n" not in raw.replace(b"\r\n", b"")
    text = raw.decode("utf-8")
    assert "# auto-generated" in text and "# null means unknown" in text
    entries, errors = load_manifest(folder.manifest)
    assert errors == {} and entries["new.pdf"] == metadata and "known.pdf" in entries

    # The next start uses the appended entry instead of calling the model again.
    folder.documents.store.rows[sha256((folder.pdf_dir / "new.pdf").read_bytes()).hexdigest()] = db_row(metadata)
    assert outcome(folder.sync.run())["new.pdf"] == ("skipped", "UP_TO_DATE")
    assert folder.models.calls == 1


def test_extraction_failure_writes_nothing_and_other_files_continue(folder):
    folder.sync.models = FakeModels(fail=True)
    add_pdf(folder, "a-new.pdf")
    add_pdf(folder, "known.pdf")
    assert outcome(folder.sync.run()) == {
        "a-new.pdf": ("failed", "METADATA_EXTRACTION_UNAVAILABLE"),
        "known.pdf": ("registered", "NEW"),
    }
    assert folder.manifest.read_bytes() == MANIFEST_HEAD.encode("utf-8")


def test_auto_metadata_disabled_skips_unknown_pdf(folder):
    folder.settings.auto_metadata_enabled = False
    add_pdf(folder, "new.pdf")
    assert outcome(folder.sync.run()) == {"new.pdf": ("skipped", "NOT_IN_MANIFEST")}
    assert folder.models.calls == 0


def test_invalid_and_duplicate_manifest_entries_fail_only_their_files(folder):
    with folder.manifest.open("a", encoding="utf-8", newline="") as f:
        f.write("- title: 중복\r\n  originalFileName: known.pdf\r\n  documentType: GUIDE\r\n"
                "  category: 기타\r\n  sourceUrl: https://www.hs.ac.kr/\r\n"
                "- title: 잘못됨\r\n  originalFileName: bad.pdf\r\n  documentType: NOPE\r\n"
                "  category: 기타\r\n  sourceUrl: https://www.hs.ac.kr/\r\n")
    for name in ("known.pdf", "bad.pdf"):
        add_pdf(folder, name)
    assert outcome(folder.sync.run()) == {
        "bad.pdf": ("failed", "MANIFEST_INVALID"),
        "known.pdf": ("failed", "MANIFEST_DUPLICATE"),
    }
    assert folder.documents.calls == []


def test_unreadable_pdf_is_reported_and_does_not_stop_the_run(folder):
    (folder.pdf_dir / "broken.pdf").write_bytes(b"not a pdf")
    add_pdf(folder, "known.pdf")
    result = outcome(folder.sync.run())
    assert result["broken.pdf"] == ("failed", "INVALID_PDF") and result["known.pdf"][0] == "registered"


def test_dry_run_changes_nothing(folder):
    known_hash = add_pdf(folder, "known.pdf")
    add_pdf(folder, "new.pdf", "Folder other")
    folder.documents.store.rows[known_hash] = db_row(known_metadata(title="예전 제목"))
    report = folder.sync.run(dry_run=True)
    assert outcome(report) == {
        "known.pdf": ("reprocessed", "MANIFEST_CHANGED"),
        "new.pdf": ("extracted", "NOT_IN_MANIFEST"),
    }
    assert folder.documents.calls == [] and folder.models.calls == 0
    assert folder.manifest.read_bytes() == MANIFEST_HEAD.encode("utf-8")


def test_stop_signal_ends_before_next_file(folder):
    add_pdf(folder, "known.pdf")
    stop = Event()
    stop.set()
    assert folder.sync.run(stop=stop).results == []


def test_missing_folder_and_manifest_are_not_errors(tmp_path):
    settings = Settings(pdf_dir=tmp_path / "none", metadata_manifest=tmp_path / "none.yaml")
    report = FolderSync(FakeDocuments(), FakeModels(), settings).run()
    assert report.results == []


def test_append_manifest_keeps_lf_files_lf_and_round_trips(tmp_path):
    path = tmp_path / "m.yaml"
    path.write_bytes(b"- title: a\n  originalFileName: a.pdf\n  documentType: GUIDE\n  category: x\n"
                     b"  sourceUrl: https://www.hs.ac.kr/")
    metadata = known_metadata(admission_year_from=2026, admission_year_to=2026)
    append_manifest(path, "b.pdf", metadata, today=date(2026, 12, 2))
    raw = path.read_bytes()
    assert b"\r\n" not in raw and b"# auto-generated 2026-12-02" in raw
    loaded = yaml.safe_load(raw)
    assert loaded[1]["originalFileName"] == "b.pdf" and "revision" not in loaded[1]
    assert load_manifest(path)[0]["b.pdf"] == metadata


class SpyDatabase:
    def open(self, *, validate=True):
        pass

    def validate(self):
        pass

    def close(self):
        pass


@pytest.mark.parametrize("enabled", [True, False])
def test_app_start_runs_folder_sync_only_when_enabled(enabled):
    started = Event()

    class Sync:
        def run(self, stop=None):
            started.set()

    services = SimpleNamespace(db=SpyDatabase(), folder_sync=Sync())
    with TestClient(create_app(Settings(auto_sync_enabled=enabled), services)):
        assert started.wait(2) is enabled
