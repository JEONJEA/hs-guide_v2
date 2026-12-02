"""Register PDFs dropped into the configured folder (SPEC.md "PDF 폴더 자동 등록").

Runs once at server start (or via `hsu-guide ingest`). Metadata comes from the manifest
(docs/document-metadata.yaml); a PDF without an entry gets an LLM-extracted draft that is
appended to the manifest for a person to review.
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import date
import logging

import psycopg
import yaml
from pydantic import ValidationError

from hsu_guide.api.errors import ApiError
from hsu_guide.api.models import Metadata
from hsu_guide.ingestion.pdf import extract, inspect_pdf

logger = logging.getLogger(__name__)

CONTENT_TYPE = "application/pdf"
EXTRACT_PAGES = 3
EXTRACT_MAX_CHARS = 8000

REGISTERED = "registered"
EXTRACTED = "extracted"
REPROCESSED = "reprocessed"
SKIPPED = "skipped"
FAILED = "failed"


@dataclass
class FileResult:
    file: str
    action: str
    reason: str
    detail: str = ""


@dataclass
class SyncReport:
    dry_run: bool = False
    results: list = field(default_factory=list)

    def add(self, file, action, reason, detail=""):
        self.results.append(FileResult(file, action, reason, detail))

    def counts(self):
        counter = Counter(r.action for r in self.results)
        return {a: counter.get(a, 0) for a in (REGISTERED, EXTRACTED, REPROCESSED, SKIPPED, FAILED)}

    @property
    def failed(self):
        return [r for r in self.results if r.action == FAILED]


def load_manifest(path):
    """Return ({originalFileName: Metadata}, {originalFileName: error reason})."""
    if not path.exists():
        logger.warning("Metadata manifest not found: %s", path)
        return {}, {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    if not isinstance(raw, list):
        raise ValueError("Metadata manifest must be a YAML list")
    entries, errors, seen = {}, {}, Counter()
    for item in raw:
        name = item.get("originalFileName") if isinstance(item, dict) else None
        if not isinstance(name, str) or not name.strip():
            logger.warning("Manifest entry without originalFileName ignored")
            continue
        name = name.strip()
        seen[name] += 1
        try:
            entries[name] = Metadata.model_validate(item)
        except ValidationError:
            errors[name] = "MANIFEST_INVALID"
    for name, count in seen.items():
        if count > 1:
            entries.pop(name, None)
            errors[name] = "MANIFEST_DUPLICATE"
    return entries, errors


def manifest_entry(file_name, metadata):
    data = metadata.model_dump(mode="json", by_alias=True)
    entry = {"title": data.pop("title"), "originalFileName": file_name}
    if data.get("revision") is None:
        data.pop("revision", None)
    entry.update(data)
    return entry


def append_manifest(path, file_name, metadata, today=None):
    """Append one reviewed-later entry without rewriting existing entries or comments."""
    existing = path.read_bytes() if path.exists() else b""
    newline = "\r\n" if b"\r\n" in existing else "\n"
    body = yaml.safe_dump(
        [manifest_entry(file_name, metadata)], allow_unicode=True, sort_keys=False, default_flow_style=False
    )
    text = (
        f"\n# auto-generated {(today or date.today()).isoformat()}: 확인 필요 "
        "(LLM 추출값. sourceUrl은 기본값이므로 공식 원본 URL로 고친다. 확인 후 이 주석을 지운다.)\n"
        + body
    )
    if existing and not existing.endswith(b"\n"):
        text = "\n" + text
    with path.open("ab") as file:
        file.write(text.replace("\n", newline).encode("utf-8"))


def metadata_diff(saved_row, metadata):
    stored = Metadata.model_validate(dict(saved_row)).model_dump()
    wanted = metadata.model_dump()
    return [Metadata.model_fields[k].alias or k for k in wanted if stored.get(k) != wanted[k]]


def failure_reason(error):
    if isinstance(error, ApiError):
        return error.extra.get("failureReason", error.code)
    if isinstance(error, ValidationError):
        return "METADATA_INVALID"
    if isinstance(error, OSError):
        return "FILE_UNREADABLE"
    if isinstance(error, psycopg.Error):
        return "DATABASE_UNAVAILABLE"
    return "SYNC_FAILED"


class FolderSync:
    def __init__(self, documents, models, settings):
        self.documents = documents
        self.store = documents.store
        self.models = models
        self.settings = settings

    def pdfs(self):
        folder = self.settings.pdf_dir
        if not folder.is_dir():
            logger.warning("PDF folder not found: %s", folder)
            return []
        return sorted(
            (p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"), key=lambda p: p.name
        )

    def run(self, dry_run=False, stop=None):
        """Never raises: every problem is logged and reported, so server start-up is not affected."""
        report = SyncReport(dry_run=dry_run)
        try:
            manifest, errors = load_manifest(self.settings.metadata_manifest)
            for path in self.pdfs():
                if stop is not None and stop.is_set():
                    logger.info("PDF folder sync stopped before %s", path.name)
                    break
                try:
                    self.process(path, manifest, errors, report)
                except Exception as error:
                    report.add(path.name, FAILED, failure_reason(error), type(error).__name__)
        except Exception as error:
            report.add("", FAILED, "SYNC_ABORTED", type(error).__name__)
        self.log_summary(report)
        return report

    def process(self, path, manifest, errors, report):
        name = path.name
        if name in errors:
            report.add(name, FAILED, errors[name])
            return
        content = path.read_bytes()
        _, file_hash = inspect_pdf(content, name, CONTENT_TYPE)
        metadata = manifest.get(name)
        saved = self.store.find_by_hash(file_hash)
        if metadata is None:
            self.without_manifest(path, content, saved, report)
            return
        if saved is None:
            self.register(name, content, metadata, REGISTERED, "NEW", report)
            return
        if saved["status"] == "READY":
            changed = metadata_diff(saved, metadata)
            if not changed:
                report.add(name, SKIPPED, "UP_TO_DATE")
                return
            if not report.dry_run:
                self.documents.reprocess(saved["id"], content, metadata)
            report.add(name, REPROCESSED, "MANIFEST_CHANGED", ",".join(changed))
            return
        # FAILED or PROCESSING: register() retries failed/expired attempts and rejects active ones with 409.
        self.register(name, content, metadata, REGISTERED, "RETRY_" + saved["status"], report)

    def without_manifest(self, path, content, saved, report):
        name = path.name
        if saved is not None:
            # Registered from the document screen; the database keeps its metadata.
            report.add(name, SKIPPED, "REGISTERED_WITHOUT_MANIFEST")
            return
        if not self.settings.auto_metadata_enabled:
            report.add(name, SKIPPED, "NOT_IN_MANIFEST")
            return
        if report.dry_run:
            report.add(name, EXTRACTED, "NOT_IN_MANIFEST")
            return
        metadata = self.extract_metadata(name, content)
        append_manifest(self.settings.metadata_manifest, name, metadata)
        logger.info("Manifest entry appended for review: %s", name)
        self.register(name, content, metadata, EXTRACTED, "NOT_IN_MANIFEST", report)

    def extract_metadata(self, name, content):
        pages = extract(content)[:EXTRACT_PAGES]
        text = "\n\n".join(f"[{p.number}쪽]\n{p.text}" for p in pages if p.text.strip())[:EXTRACT_MAX_CHARS]
        if not text.strip():
            raise ApiError(422, "PDF_TEXT_UNAVAILABLE", "PDF에서 metadata를 추출할 텍스트를 찾을 수 없습니다.")
        draft = self.models.extract_metadata(text, name)
        return Metadata.model_validate(
            draft.model_dump(by_alias=True) | {"sourceUrl": self.settings.default_source_url}
        )

    def register(self, name, content, metadata, action, reason, report):
        if report.dry_run:
            report.add(name, action, reason)
            return
        try:
            self.documents.register(content, name, CONTENT_TYPE, metadata)
        except ApiError as error:
            if error.status == 409:
                report.add(name, SKIPPED, "IN_PROGRESS_OR_DUPLICATE")
                return
            raise
        report.add(name, action, reason)
        logger.info("PDF registered from folder: file=%s action=%s", name, action)

    def log_summary(self, report):
        counts = report.counts()
        logger.info(
            "PDF folder sync %s: %s",
            "dry-run" if report.dry_run else "done",
            " ".join(f"{k}={v}" for k, v in counts.items()),
        )
        for result in report.failed:
            logger.warning(
                "PDF folder sync failure: file=%s reason=%s error=%s", result.file, result.reason, result.detail
            )
