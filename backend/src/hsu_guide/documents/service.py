import logging
import psycopg
from hsu_guide.api.errors import ApiError
from hsu_guide.api.models import Metadata
from hsu_guide.ingestion.pdf import inspect_pdf, extract

logger = logging.getLogger(__name__)


class Documents:
    def __init__(self, store, chunker, models):
        self.store, self.chunker, self.models = store, chunker, models

    def prepare(self, content, metadata):
        pages = extract(content)
        chunks = self.chunker.chunk(pages, metadata)
        if not chunks:
            raise ApiError(422, "PDF_TEXT_UNAVAILABLE", "PDF에서 검색 가능한 텍스트를 찾을 수 없습니다.")
        vectors = self.models.embed_documents([c.content for c in chunks])
        return len(pages), chunks, vectors

    def register(self, content, filename, content_type, metadata):
        filename, file_hash = inspect_pdf(content, filename, content_type)
        row = self.store.claim(metadata, filename, file_hash)
        try:
            count, chunks, vectors = self.prepare(content, metadata)
            return self.store.complete(row["id"], row["processing_attempt"], count, chunks, vectors)
        except Exception as error:
            reason = (
                error.extra.get("failureReason", error.code)
                if isinstance(error, ApiError)
                else "DATABASE_UNAVAILABLE"
                if isinstance(error, psycopg.Error)
                else "INGESTION_FAILED"
            )
            try:
                self.store.fail(row["id"], row["processing_attempt"], reason)
            except Exception as compensation:
                logger.error(
                    "Document failure persistence failed; id=%s error=%s",
                    row["id"],
                    type(compensation).__name__,
                )
                raise ApiError(
                    503, "DATABASE_UNAVAILABLE", "문서 처리 실패 상태를 저장하지 못했습니다."
                ) from compensation
            raise

    def original(self, id, content, filename, content_type):
        saved = self.store.find(id)
        filename, file_hash = inspect_pdf(content, filename, content_type)
        if saved["file_hash"].strip() != file_hash:
            raise ApiError(
                400,
                "INVALID_PDF",
                "처음 등록했던 것과 동일한 내용의 PDF가 아닙니다. 같은 PDF를 선택해 주세요.",
            )
        return saved, filename

    def retry(self, id, content, filename, content_type):
        saved, filename = self.original(id, content, filename, content_type)
        return self.register(content, filename, content_type, Metadata.model_validate(saved))

    def reindex(self, id, content, filename, content_type, kind=None):
        saved, _ = self.original(id, content, filename, content_type)
        if saved["status"] != "READY":
            raise ApiError(409, "DOCUMENT_NOT_READY", "검색 가능한 READY 문서만 재색인할 수 있습니다.")
        metadata = Metadata.model_validate(saved)
        if kind:
            metadata.document_type = kind
        return self.reprocess(id, content, metadata)

    def reprocess(self, id, content, metadata):
        """Rebuild a READY document's chunks with new metadata; on failure the old data stays."""
        count, chunks, vectors = self.prepare(content, metadata)
        return self.store.replace(id, metadata, count, chunks, vectors)
