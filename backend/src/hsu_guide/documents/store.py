from pathlib import Path
from psycopg.types.json import Jsonb
from hsu_guide.api.errors import ApiError

SQL = Path(__file__).resolve().parents[1] / "infrastructure/sql"
INSERT = (SQL / "insert_document.sql").read_text(encoding="utf-8")
SUMMARIES = (SQL / "document_summaries.sql").read_text(encoding="utf-8")
CHUNK = (SQL / "insert_chunk.sql").read_text(encoding="utf-8")
KEYS = (
    "title",
    "original_file_name",
    "document_type",
    "category",
    "department",
    "academic_year",
    "admission_year_from",
    "admission_year_to",
    "effective_from",
    "effective_to",
    "revision",
    "source_url",
    "file_hash",
)
METADATA_KEYS = tuple(k for k in KEYS if k not in ("original_file_name", "file_hash"))


def camel(name):
    parts = name.split("_")
    return parts[0] + "".join(p.title() for p in parts[1:])


def registration(row, count=0):
    return dict(
        id=row["id"],
        title=row["title"],
        status=row["status"],
        pageCount=row["page_count"],
        chunkCount=count,
        createdAt=row["created_at"],
    )


class DocumentStore:
    def __init__(self, db):
        self.db = db

    def list(self):
        return [{camel(k): v for k, v in row.items()} for row in self.db.query(SUMMARIES)]

    def find(self, id):
        rows = self.db.query("SELECT * FROM documents WHERE id = %(id)s", {"id": id})
        if not rows:
            raise ApiError(404, "NOT_FOUND", "문서를 찾을 수 없습니다.")
        return rows[0]

    def find_by_hash(self, file_hash):
        rows = self.db.query("SELECT * FROM documents WHERE file_hash = %(hash)s", {"hash": file_hash})
        return rows[0] if rows else None

    def claim(self, metadata, filename, file_hash):
        data = metadata.model_dump() | {"original_file_name": filename, "file_hash": file_hash}
        with self.db.connection() as conn:
            row = conn.execute(INSERT, tuple(data[k] for k in KEYS)).fetchone()
            if not row:
                raise ApiError(409, "DUPLICATE_DOCUMENT", "동일한 PDF가 이미 등록되었거나 처리 중입니다.")
            conn.execute("DELETE FROM document_chunks WHERE document_id = %s", (row["id"],))
            return row

    def insert(self, conn, id, chunks, vectors):
        if not chunks or len(chunks) != len(vectors):
            raise ValueError("Invalid chunks and embeddings")
        params = [
            (
                id,
                c.chunk_index,
                c.content,
                c.heading,
                c.page_start,
                c.page_end,
                c.token_count,
                Jsonb(c.metadata),
                "[" + ",".join(str(v) for v in vec) + "]",
            )
            for c, vec in zip(chunks, vectors)
        ]
        with conn.cursor() as cursor:
            cursor.executemany(CHUNK, params)

    def complete(self, id, attempt, page_count, chunks, vectors):
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT id FROM documents WHERE id = %s AND processing_attempt = %s AND status = 'PROCESSING' AND processing_started_at >= CURRENT_TIMESTAMP - INTERVAL '30 minutes' FOR UPDATE",
                (id, attempt),
            ).fetchone()
            if not row:
                raise ApiError(
                    409, "PROCESSING_ATTEMPT_EXPIRED", "문서 처리 시도가 만료되었거나 교체되었습니다."
                )
            self.insert(conn, id, chunks, vectors)
            row = conn.execute(
                "UPDATE documents SET status='READY',page_count=%s,failure_reason=NULL WHERE id=%s RETURNING *",
                (page_count, id),
            ).fetchone()
            return registration(row, len(chunks))

    def replace(self, id, metadata, page_count, chunks, vectors):
        """Swap a READY document's metadata and chunks in one transaction."""
        data = metadata.model_dump()
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT id FROM documents WHERE id=%s AND status='READY' FOR UPDATE", (id,)
            ).fetchone()
            if not row:
                raise ApiError(409, "DOCUMENT_NOT_READY", "검색 가능한 READY 문서만 재색인할 수 있습니다.")
            conn.execute("DELETE FROM document_chunks WHERE document_id=%s", (id,))
            self.insert(conn, id, chunks, vectors)
            row = conn.execute(
                "UPDATE documents SET "
                + ",".join(f"{k}=%s" for k in METADATA_KEYS)
                + ",page_count=%s WHERE id=%s RETURNING *",
                (*(data[k] for k in METADATA_KEYS), page_count, id),
            ).fetchone()
            return registration(row, len(chunks))

    def fail(self, id, attempt, reason):
        with self.db.connection() as conn:
            row = conn.execute(
                "UPDATE documents SET status='FAILED',failure_reason=%s,page_count=NULL WHERE id=%s AND status='PROCESSING' AND processing_attempt=%s RETURNING id",
                (reason, id, attempt),
            ).fetchone()
            if row:
                conn.execute("DELETE FROM document_chunks WHERE document_id=%s", (id,))
