"""Apply the measured 800/80 setting to the explicitly authorized local v2 DB.

Creates a full pg_dump backup first. Prepares all documents before replacing
chunks in a single transaction, reusing the existing ingestion and store code.
"""
import argparse
import hashlib
import json
import subprocess
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from hsu_guide.api.models import Metadata
from hsu_guide.config.settings import PROJECT_ROOT, Settings
from hsu_guide.documents.store import DocumentStore
from hsu_guide.evaluation.chunk_experiment import connect, public_fingerprint, save_json
from hsu_guide.services import build_services


OUTPUT = PROJECT_ROOT / "docs/evaluation/local-reindex-800-80"


def local_settings():
    settings = Settings.load()
    url = urlsplit(settings.db_url)
    if (url.hostname, url.port, url.path) != ("127.0.0.1", 5433, "/hsu_guide_v2"):
        raise RuntimeError("This operation is restricted to local 127.0.0.1:5433/hsu_guide_v2")
    return settings


def links_fingerprint(conn):
    return conn.execute("""SELECT count(*) AS count,
        md5(coalesce(string_agg(md5(row_to_json(l)::text), '' ORDER BY l.id), '')) AS hash
        FROM public.official_links l""").fetchone()


def inventory(settings):
    with connect(settings) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        fingerprint = public_fingerprint(conn)
        documents = conn.execute("SELECT * FROM public.documents ORDER BY id").fetchall()
        links = links_fingerprint(conn)
    if len(documents) != 13 or any(d["status"] != "READY" for d in documents):
        raise RuntimeError("Expected the reviewed 13 READY documents; corpus changed")
    pdf_root = (PROJECT_ROOT / "docs/pdf").resolve()
    for d in documents:
        path = (pdf_root / d["original_file_name"]).resolve()
        if not path.is_relative_to(pdf_root) or hashlib.sha256(path.read_bytes()).hexdigest() != d["file_hash"].strip():
            raise RuntimeError(f"Original PDF mismatch for document {d['id']}")
    return fingerprint, documents, links


def backup():
    settings = local_settings()
    before, documents, links = inventory(settings)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    if (OUTPUT / "before.json").exists():
        raise RuntimeError("A backup record already exists; inspect it before repeating this operation")
    backup_dir = PROJECT_ROOT / "ops/backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = backup_dir / f"hsu_guide_v2-before-800-80-{stamp}.dump"
    with path.open("wb") as stream:
        subprocess.run(["docker", "exec", "hsu-guide-v2-postgres-1", "pg_dump", "-U", settings.db_username,
                        "-d", "hsu_guide_v2", "-Fc"], stdout=stream, check=True)
    with path.open("rb") as stream:
        subprocess.run(["docker", "exec", "-i", "hsu-guide-v2-postgres-1", "pg_restore", "--list"],
                       stdin=stream, stdout=subprocess.DEVNULL, check=True)
    after, _, _ = inventory(settings)
    if before != after:
        raise RuntimeError("Source changed while the backup was being created")
    report = {"createdAt": datetime.now(timezone.utc).isoformat(), "database": "127.0.0.1:5433/hsu_guide_v2",
              "configurationBefore": {"maxTokens": settings.max_tokens, "overlapTokens": settings.overlap_tokens,
                                      "topK": settings.top_k, "embeddingModel": settings.embedding_model,
                                      "dimensions": settings.dimensions},
              "sourceBefore": before, "linksBefore": links,
              "backupPath": str(path), "backupBytes": path.stat().st_size,
              "backupSha256": hashlib.sha256(path.read_bytes()).hexdigest(),
              "documents": documents}
    save_json(OUTPUT / "before.json", report)
    print(json.dumps({k: report[k] for k in ("database", "sourceBefore", "backupPath", "backupBytes")}))


class TransactionDatabase:
    def __init__(self, conn):
        self.conn = conn

    @contextmanager
    def connection(self):
        yield self.conn


def reindex():
    settings = local_settings()
    if (settings.max_tokens, settings.overlap_tokens, settings.top_k) != (800, 80, 5):
        raise RuntimeError("Expected effective configuration 800 tokens / overlap 80 / K=5")
    recorded = json.loads((OUTPUT / "before.json").read_text(encoding="utf-8"))
    backup_path = Path(recorded["backupPath"])
    if hashlib.sha256(backup_path.read_bytes()).hexdigest() != recorded["backupSha256"]:
        raise RuntimeError("Backup missing or changed")
    before, documents, links_before = inventory(settings)
    if before != recorded["sourceBefore"] or links_before != recorded["linksBefore"]:
        raise RuntimeError("Local corpus changed since backup; aborting before any write")
    services = build_services(settings)
    services.db.open()
    prepared = []
    try:
        for d in documents:
            filename = d["original_file_name"]
            content = (PROJECT_ROOT / "docs/pdf" / filename).read_bytes()
            saved, _ = services.documents.original(d["id"], content, filename, "application/pdf")
            page_count, chunks, vectors = services.documents.prepare(content, Metadata.model_validate(saved))
            if page_count != d["page_count"]:
                raise RuntimeError("Original page count changed")
            prepared.append((d, page_count, chunks, vectors))
            print(f"Prepared {len(prepared)}/13: id={d['id']}, chunks={len(chunks)}", flush=True)
        total_chunks = sum(len(chunks) for _, _, chunks, _ in prepared)
        if total_chunks != 691:
            raise RuntimeError("Chunk count differs from the measured recommendation")
        # All API work completed successfully before any DB replacement.
        with connect(settings) as conn:
            conn.execute("SELECT id FROM public.documents ORDER BY id FOR UPDATE").fetchall()
            if public_fingerprint(conn) != before or links_fingerprint(conn) != links_before:
                raise RuntimeError("Concurrent source modification detected; replacement aborted")
            store = DocumentStore(TransactionDatabase(conn))
            for d, count, chunks, vectors in prepared:
                store.replace(d["id"], d["document_type"], count, chunks, vectors)
            after = public_fingerprint(conn)
            links_after = links_fingerprint(conn)
            if after["documents_hash"] != before["documents_hash"] or links_after != links_before:
                raise RuntimeError("Document metadata or official links changed; rolling back")
            rows = conn.execute("""SELECT document_id,chunk_index,content,heading,page_start,page_end,
                token_count,metadata,vector_dims(embedding) AS dimensions
                FROM public.document_chunks ORDER BY document_id,chunk_index""").fetchall()
            expected = [(d["id"], c) for d, _, chunks, _ in prepared for c in chunks]
            if len(rows) != total_chunks:
                raise RuntimeError("Stored chunk count mismatch; rolling back")
            for actual, (doc_id, c) in zip(rows, expected, strict=True):
                fields = {"document_id": doc_id, "chunk_index": c.chunk_index, "content": c.content,
                          "heading": c.heading, "page_start": c.page_start, "page_end": c.page_end,
                          "token_count": c.token_count, "metadata": c.metadata, "dimensions": settings.dimensions}
                if actual != fields:
                    raise RuntimeError("Stored chunk content or metadata mismatch; rolling back")
            report = {"createdAt": datetime.now(timezone.utc).isoformat(), "status": "committed",
                      "database": recorded["database"], "maxTokens": 800, "overlapTokens": 80, "topK": 5,
                      "embeddingModel": settings.embedding_model, "dimensions": settings.dimensions,
                      "sourceBefore": before, "sourceAfter": after, "documentMetadataUnchanged": True,
                      "officialLinksUnchanged": True, "backupPath": recorded["backupPath"],
                      "documentEmbeddingTokens": sum(c.token_count for _, _, chunks, _ in prepared for c in chunks),
                      "documents": [{"id": d["id"], "title": d["title"], "pageCount": count,
                                     "chunkCount": len(chunks)} for d, count, chunks, _ in prepared]}
        # The context manager has committed the single transaction at this point.
        save_json(OUTPUT / "reindex.json", report)
        print(json.dumps({k: report[k] for k in ("status", "sourceBefore", "sourceAfter",
                                                "documentEmbeddingTokens")}), flush=True)
    finally:
        services.db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["backup", "reindex"])
    args = parser.parse_args()
    backup() if args.action == "backup" else reindex()
