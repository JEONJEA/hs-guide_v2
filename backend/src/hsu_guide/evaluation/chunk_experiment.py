"""Real chunking/embedding experiments using the production SearchStore SQL.

Only session-local pg_temp tables are written. Public tables are read in a
repeatable-read, read-only snapshot; no ingestion/reindex/migration is invoked.
"""
from collections import Counter
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import datetime, timezone
import csv
import hashlib
import json
from pathlib import Path
import platform
import random
import re
from statistics import mean, median
from time import perf_counter
from types import SimpleNamespace

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
import yaml

from hsu_guide.api.errors import ApiError
from hsu_guide.api.models import Metadata
from hsu_guide.config.settings import Settings
from hsu_guide.evaluation.runner import (
    criteria_match, expected_source, prepare_retrieval, retrieval_metrics, source_pattern,
)
from hsu_guide.ingestion.chunking import Chunker
from hsu_guide.ingestion.pdf import extract
from hsu_guide.retrieval.store import SearchStore, enrich, PREFIX, SUFFIX
from hsu_guide.retrieval.rules import Departments
from hsu_guide.services import build_services

SIZES = (200, 400, 500, 600, 800)
OVERLAPS = (0, 10, 20)
TOP_K = (1, 3, 5, 10)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def save_json(path, value):
    # Replace atomically so interrupted runs cannot leave a valid-looking partial file.
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    temporary.replace(path)


def load_cases(directory):
    paths = sorted(directory.glob("*.yaml"))
    if not paths:
        raise ValueError("No evaluation datasets found")
    cases, datasets, keys = [], [], set()
    for path in paths:
        items = yaml.safe_load(path.read_text(encoding="utf-8-sig"))["cases"]
        datasets.append({"file": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                         "caseCount": len(items)})
        for case in items:
            key = path.stem + "/" + case["id"]
            if key in keys:
                raise ValueError(f"Duplicate case: {key}")
            keys.add(key)
            cases.append(case | {"caseKey": key, "dataset": path.name})
    return cases, datasets


def audit_cases(cases):
    """Inspect labels BEFORE any API request. Preserve all legacy ground truth."""
    weak, constrained, excluded = [], [], []
    for case in cases:
        sources = case.get("expectedSources") or []
        if case["expectedStatus"] == "ANSWERED" and not sources:
            raise ValueError(f"ANSWERED case has no evidence: {case['caseKey']}")
        if not sources:
            excluded.append({"caseKey": case["caseKey"], "expectedStatus": case["expectedStatus"]})
        for i, source in enumerate(sources):
            if not source.get("document") or not source.get("pages") or any(
                not isinstance(p, int) or p < 1 for p in source["pages"]
            ):
                raise ValueError(f"Invalid evidence location: {case['caseKey']}")
            for field in ("headingPattern", "contentPattern"):
                if source.get(field):
                    re.compile(source_pattern(source[field]))
            if not source.get("headingPattern") and not source.get("contentPattern"):
                weak.append({"caseKey": case["caseKey"], "sourceIndex": i, **source})
        if sources and all(s.get("headingPattern") or s.get("contentPattern") for s in sources):
            constrained.append(case["caseKey"])
    return {
        "caseCount": len(cases), "relevanceCaseCount": len(cases) - len(excluded),
        "expectedStatuses": dict(Counter(c["expectedStatus"] for c in cases)),
        "patternConstrainedCaseKeys": constrained, "pageOnlySources": weak,
        "excludedFromRelevance": excluded,
        "judgment": "Suitable for legacy evidence-location comparison, not a semantic answer-quality benchmark.",
        "limitations": [
            "Page-only labels can count unrelated text on the same page; larger chunks may benefit.",
            "Regex evidence must match within one retrieved chunk; evidence split across chunks may fail.",
            "Recall denominator is unique evidence groups, not the number of generated relevant chunks.",
            "No-source cases retain retrieval timings where resolvable, but have null relevance metrics.",
            "Pattern-constrained subset is reported separately without modifying the 102 cases.",
        ],
    }


def connect(settings):
    return psycopg.connect(settings.db_url, user=settings.db_username, password=settings.db_password,
                           connect_timeout=5, row_factory=dict_row)


def public_fingerprint(conn):
    # Covers ALL rows, including original embeddings and status/processing metadata.
    return conn.execute("""SELECT
        (SELECT count(*) FROM public.documents) AS documents,
        (SELECT count(*) FROM public.document_chunks) AS chunks,
        (SELECT md5(coalesce(string_agg(md5(row_to_json(d)::text), '' ORDER BY d.id), ''))
         FROM public.documents d) AS documents_hash,
        (SELECT md5(coalesce(string_agg(md5(row_to_json(c)::text), '' ORDER BY c.id), ''))
         FROM public.document_chunks c) AS chunks_hash""").fetchone()


def snapshot_corpus(settings, pdf_dir):
    with connect(settings) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        before = public_fingerprint(conn)
        documents = conn.execute("SELECT * FROM public.documents WHERE status='READY' ORDER BY id").fetchall()
        database_info = conn.execute("SELECT version() AS version, current_database() AS database").fetchone()
        vector_version = conn.execute("SELECT extversion FROM pg_extension WHERE extname='vector'").fetchone()
    if not documents:
        raise ValueError("The source database has no READY documents")
    corpus, inventory = [], []
    root = pdf_dir.resolve()
    for row in documents:
        path = (root / row["original_file_name"]).resolve()
        if not path.is_relative_to(root):
            raise ValueError("PDF path escapes corpus directory")
        content = path.read_bytes()
        file_hash = hashlib.sha256(content).hexdigest()
        if file_hash != row["file_hash"].strip():
            raise ValueError(f"Original PDF hash mismatch: {row['title']}")
        pages = extract(content)
        if len(pages) != row["page_count"]:
            raise ValueError(f"Page count differs from registered original: {row['title']}")
        metadata = Metadata.model_validate(row)
        corpus.append({"row": row, "metadata": metadata, "pages": pages})
        inventory.append({"id": row["id"], "filename": path.name, "sha256": file_hash,
                          "pageCount": len(pages), "metadata": metadata.model_dump(mode="json", by_alias=True)})
        print(f"Original verified: {row['id']} ({len(pages)} pages)", flush=True)
    return corpus, inventory, before, database_info | {"pgvector": vector_version["extversion"]}


def validate_locations(cases, inventory):
    by_title = {d["metadata"]["title"]: d for d in inventory}
    if len(by_title) != len(inventory):
        raise ValueError("Duplicate corpus titles make expectedSources ambiguous")
    for case in cases:
        for source in case.get("expectedSources", []):
            doc = by_title.get(source["document"])
            if not doc or any(p > doc["pageCount"] for p in source["pages"]):
                raise ValueError(f"Unknown document/page: {case['caseKey']}")


class SessionSearchDatabase:
    """Pin SearchStore's unmodified queries to one connection and its temp tables."""
    def __init__(self, conn):
        self.conn = conn

    def query(self, sql, params=None):
        return self.conn.execute(sql, params or {}).fetchall()


@contextmanager
def temporary_index(settings, corpus, drafts, vectors):
    # CTAS omits source defaults, sequences and identity generators entirely.
    # Explicit pg_temp targets guarantee that setup cannot write public tables.
    with connect(settings) as conn:
        conn.execute("CREATE TEMP TABLE documents AS SELECT * FROM public.documents WITH NO DATA")
        conn.execute("CREATE TEMP TABLE document_chunks AS SELECT * FROM public.document_chunks WITH NO DATA")
        conn.execute("SET search_path TO pg_temp, public")
        conn.execute("CREATE INDEX ON pg_temp.document_chunks (document_id)")
        conn.execute("CREATE INDEX ON pg_temp.document_chunks USING gin (metadata)")
        conn.execute("CREATE INDEX ON pg_temp.document_chunks USING hnsw (embedding vector_cosine_ops)")
        conn.commit()
        # PostgreSQL allows DML on already-created temporary tables in read-only
        # transactions. Accidental DML on a permanent table is rejected by the DB.
        conn.execute("SET TRANSACTION READ ONLY")
        assert conn.execute("SELECT 'documents'::regclass::oid = 'pg_temp.documents'::regclass::oid AS ok"
                            ).fetchone()["ok"]
        assert conn.execute("SELECT 'document_chunks'::regclass::oid = 'pg_temp.document_chunks'::regclass::oid AS ok"
                            ).fetchone()["ok"]
        with conn.cursor() as cur:
            for doc in corpus:
                r = doc["row"]
                cur.execute("""INSERT INTO pg_temp.documents
                    (id,title,document_type,source_url,department,academic_year,
                     admission_year_from,admission_year_to,effective_from,effective_to,status)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'READY')""",
                    tuple(r[k] for k in ("id", "title", "document_type", "source_url", "department",
                                        "academic_year", "admission_year_from", "admission_year_to",
                                        "effective_from", "effective_to")))
            cur.executemany("""INSERT INTO pg_temp.document_chunks
                (id,document_id,chunk_index,content,heading,page_start,page_end,token_count,metadata,embedding)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::vector)""", [
                    (i + 1, doc_id, c.chunk_index, c.content, c.heading, c.page_start, c.page_end,
                     c.token_count, Jsonb(c.metadata), "[" + ",".join(map(str, v)) + "]")
                    for i, ((doc_id, c), v) in enumerate(zip(drafts, vectors, strict=True))
                ])
        conn.execute("ANALYZE pg_temp.documents")
        conn.execute("ANALYZE pg_temp.document_chunks")
        yield SessionSearchDatabase(conn)
        # Session exit drops both temporary tables and all temporary indexes.


def prepared_cases(cases, chat):
    result = []
    for case in cases:
        row = {"case": case}
        try:
            criteria, question, missing = prepare_retrieval(case, chat)
            row.update(criteria=criteria, question=question,
                       status="NEEDS_CLARIFICATION" if missing else "RETRIEVED",
                       criteriaCorrect=criteria_match(criteria, case["expectedCriteria"])
                       if "expectedCriteria" in case else None)
        except ApiError as error:
            if error.code != "QUERY_FILTER_CONFLICT":
                raise
            row.update(status="FILTER_CONFLICT", criteriaCorrect=case["expectedStatus"] == "FILTER_CONFLICT")
        if case.get("expectedSources") and row["status"] != "RETRIEVED":
            raise ValueError(f"Labeled retrieval case is not searchable: {case['caseKey']}")
        result.append(row)
    return result


def availability(cases, corpus, drafts):
    docs = {d["row"]["id"]: d["row"] for d in corpus}
    candidates = [SimpleNamespace(
        document_title=docs[doc_id]["title"], page_start=c.page_start, page_end=c.page_end,
        heading=c.heading, content=enrich(c.content, docs[doc_id]["document_type"],
                                       docs[doc_id]["admission_year_from"], docs[doc_id]["admission_year_to"]),
    ) for doc_id, c in drafts if c.metadata.get("searchable", True) is not False]
    failures = []
    for case in cases:
        sources = case.get("expectedSources") or []
        groups = {s.get("group") or f"source:{i}" for i, s in enumerate(sources)}
        covered = {s.get("group") or f"source:{i}" for i, s in enumerate(sources)
                   if any(expected_source(c, s) for c in candidates)}
        if groups - covered:
            failures.append({"caseKey": case["caseKey"], "missingGroups": sorted(groups - covered)})
    # Missing groups are kept in the evaluation denominator, never silently dropped.
    return failures


def summarize(results, size, overlap, k, chunk_count, constrained):
    labeled = [r for r in results if r["hitAtK"] is not None]
    strict = [r for r in labeled if r["caseKey"] in constrained]
    measured = [r for r in results if r.get("searchMillis") is not None]
    samples = [s for r in measured for s in r["searchMillisSamples"]]
    row = {"chunkSize": size, "overlapPercent": overlap, "overlapTokens": size * overlap // 100,
           "topK": k, "chunkCount": chunk_count, "caseCount": len(results),
           "relevanceCaseCount": len(labeled), "timedCaseCount": len(measured), "searchSampleCount": len(samples)}
    for name in ("hitAtK", "recallAtK", "mrrAtK"):
        row[name] = mean(r[name] for r in labeled) if labeled else None
        row["pattern" + name[0].upper() + name[1:]] = mean(r[name] for r in strict) if strict else None
    row.update(patternCaseCount=len(strict),
               meanSearchMillis=mean(samples) if samples else None,
               medianSearchMillis=median(samples) if samples else None,
               meanQueryEmbeddingMillis=mean(r["queryEmbeddingMillis"] for r in measured) if measured else None,
               meanResponseMillis=mean(r["responseMillis"] for r in measured) if measured else None,
               criteriaAccuracy=mean(r["criteriaCorrect"] for r in results if r.get("criteriaCorrect") is not None))
    return row


def recommend(rows, primary_k=5):
    candidates = [r for r in rows if r["topK"] == primary_k]
    if not candidates:
        return None
    # Accuracy first: Recall, Hit, MRR. Treat <=1 ms SQL differences as timing noise.
    quality = max((r["recallAtK"], r["hitAtK"], r["mrrAtK"]) for r in candidates)
    tied = [r for r in candidates if (r["recallAtK"], r["hitAtK"], r["mrrAtK"]) == quality]
    fastest = min(r["meanSearchMillis"] for r in tied)
    near = [r for r in tied if r["meanSearchMillis"] <= fastest + 1.0]
    chosen = min(near, key=lambda r: (r["chunkCount"], r["overlapPercent"], r["chunkSize"]))
    return {"primaryTopK": primary_k, "selected": chosen, "accuracyTiedSettings": len(tied),
            "policy": "Maximize Recall, then Hit, then MRR at fixed K; within 1 ms of fastest, minimize chunks.",
            "scope": "Provisional recommendation for legacy evidence-location labels on this corpus; not answer quality."}


def write_comparison(output, manifest, reports, status):
    rows = sorted([r for report in reports for r in report["summary"]],
                  key=lambda r: (r["chunkSize"], r["overlapPercent"], r["topK"]))
    complete = status == "complete"
    report = manifest | {"status": status, "completedConfigurations": len(reports), "summary": rows,
                         "recommendation": recommend(rows) if complete else None,
                         "documentEmbeddingTokens": sum(r["documentEmbeddingTokens"] for r in reports),
                         "queryEmbeddingTokens": sum(r["queryEmbeddingTokens"] for r in reports)}
    save_json(output / "comparison.json", report)
    if rows:
        with (output / "comparison.csv").open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    lines = ["# Chunk Size / Overlap 실제 검색 실험", "", f"상태: {status}; 완료 설정: {len(reports)}/15", "",
             "검색 지표 분모는 정답 근거가 있는 92문항이다. 전체 102문항의 처리 결과는 설정별 JSON에 있다.",
             "응답 시간은 질문 임베딩 1회 + 각 K의 SQL 검색 평균이다. SQL 검색은 warm-up 후 반복 측정했다.",
             "Top-K 4종은 SQL을 각각 실행하며, 동일 질문 벡터와 질문 임베딩 시간을 설정 내부에서 공유한다.",
             "운영 테이블은 읽기 전용이며, 모든 실험 청크와 인덱스는 세션 임시 테이블이다.", "",
             "| Size | Overlap | K | Chunks | Hit@K | Recall@K | MRR@K | 검색 ms | 응답 ms |", 
             "|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for r in rows:
        lines.append(f"| {r['chunkSize']} | {r['overlapPercent']}% | {r['topK']} | {r['chunkCount']} | "
                     f"{r['hitAtK']:.4f} | {r['recallAtK']:.4f} | {r['mrrAtK']:.4f} | "
                     f"{r['meanSearchMillis']:.3f} | {r['meanResponseMillis']:.3f} |")
    if report["recommendation"]:
        chosen = report["recommendation"]["selected"]
        lines += ["", f"추천(K=5): {chosen['chunkSize']}토큰 / {chosen['overlapPercent']}% overlap.",
                  report["recommendation"]["policy"]]
    lines += ["", "## 판정 한계", "", *[f"- {s}" for s in manifest["audit"]["limitations"]], "",
              "각 설정의 `unmatchableEvidence`는 새 청크 전체에도 패턴이 일치하지 않는 근거 그룹이다.",
              "해당 문항을 분모에서 제거하지 않는다. 본문 패턴이 없는 문항은 의미적 정확도를 보장하지 않는다.",
              "`patternHitAtK/RecallAtK/MrrAtK`는 모든 출처에 패턴이 있는 고정 부분집합의 보조 지표다."]
    (output / "comparison.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report


def run_experiment(dataset_dir, pdf_dir, output, *, repeats=3, seed=20261010, audit_only=False,
                   resume=False, settings=None):
    if repeats < 1:
        raise ValueError("repeats must be positive")
    settings = settings or Settings.load()
    output.mkdir(parents=True, exist_ok=True)
    cases, datasets = load_cases(dataset_dir)
    audit = audit_cases(cases)
    if len(cases) != 102:
        raise ValueError(f"Expected the existing 102 cases, found {len(cases)}")
    save_json(output / "dataset-audit.json", audit | {"datasets": datasets})
    corpus, inventory, before, database_info = snapshot_corpus(settings, pdf_dir)
    validate_locations(cases, inventory)
    services = build_services(settings)  # DB pool remains closed; only chat.prepared and Models are used.
    prepared = prepared_cases(cases, services.chat)
    configurations, plans = {}, []
    for size in SIZES:
        for overlap in OVERLAPS:
            configured = replace(settings, max_tokens=size, overlap_tokens=size * overlap // 100)
            chunker = Chunker(configured)
            drafts = [(doc["row"]["id"], c) for doc in corpus
                      for c in chunker.chunk(doc["pages"], doc["metadata"])]
            key = f"size-{size}-overlap-{overlap}"
            configurations[key] = drafts
            plans.append({"key": key, "chunkSize": size, "overlapPercent": overlap,
                          "chunkCount": len(drafts), "documentEmbeddingTokens": sum(c.token_count for _, c in drafts),
                          "unmatchableEvidence": availability(cases, corpus, drafts),
                          "algorithmCounts": dict(Counter(c.metadata["algorithmVersion"] for _, c in drafts))})
    query_tokens = sum(Chunker(settings).count(p["question"]) for p in prepared if p["status"] == "RETRIEVED")
    code_files = [Path(__file__), Path(__file__).with_name("runner.py"),
                  Path(__file__).parents[1] / "ingestion/chunking.py",
                  Path(__file__).parents[1] / "ingestion/pdf.py",
                  Path(__file__).parents[1] / "retrieval/store.py",
                  Path(__file__).parents[1] / "retrieval/rules.py",
                  Path(__file__).parents[1] / "chat/graph.py",
                  Path(__file__).parents[1] / "infrastructure/ai.py"]
    provenance = {str(p.relative_to(Path(__file__).parents[1])): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in code_files}
    protocol = {"sizes": SIZES, "overlapPercent": OVERLAPS, "topK": TOP_K, "repeats": repeats, "seed": seed,
                "embeddingModel": settings.embedding_model, "dimensions": settings.dimensions,
                "minScore": settings.min_score, "algorithm": settings.algorithm_version,
                "departments": settings.departments, "departmentAliases": settings.department_aliases,
                "preparedQueries": [{"caseKey": p["case"]["caseKey"], "question": p.get("question"),
                                     "criteria": p["criteria"].model_dump(mode="json") if p.get("criteria") else None}
                                    for p in prepared],
                "provenance": provenance, "searchSqlSha256": digest(PREFIX + SUFFIX),
                "timing": "perf_counter, warm cache, one query embedding per case per config, each K searched independently"}
    fingerprint = digest({"protocol": protocol, "datasets": datasets, "corpus": inventory})
    manifest = {"createdAt": datetime.now(timezone.utc).isoformat(), "fingerprint": fingerprint,
                "protocol": protocol, "datasets": datasets, "corpus": inventory, "audit": audit,
                "plans": plans, "sourceBefore": before, "environment": database_info | {"python": platform.python_version()},
                "plannedDocumentEmbeddingTokens": sum(p["documentEmbeddingTokens"] for p in plans),
                "plannedQueryEmbeddingTokens": query_tokens * len(plans)}
    if (output / "manifest.json").exists():
        previous = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
        if previous["fingerprint"] != fingerprint:
            raise ValueError("Output belongs to a different corpus/protocol/code; use a new directory")
        if not resume and not audit_only:
            raise ValueError("Output already exists; use --resume or a new directory")
    save_json(output / "manifest.json", manifest)
    print(f"Preflight: {len(cases)} cases, {len(inventory)} documents; "
          f"document tokens={manifest['plannedDocumentEmbeddingTokens']}, "
          f"query tokens={manifest['plannedQueryEmbeddingTokens']}", flush=True)
    if audit_only:
        return manifest | {"status": "audit-only"}
    if not settings.api_key:
        raise ValueError("OPENAI_API_KEY is required for real measurements")
    reports, status = [], "running"
    order = plans.copy()
    random.Random(seed).shuffle(order)
    manifest["configurationOrder"] = [p["key"] for p in order]
    save_json(output / "manifest.json", manifest)
    write_comparison(output, manifest, reports, status)
    try:
        for plan in order:
            path = output / (plan["key"] + ".json")
            if resume and path.exists():
                saved = json.loads(path.read_text(encoding="utf-8"))
                if saved.get("fingerprint") != fingerprint or saved.get("status") != "complete":
                    raise ValueError("Invalid resume checkpoint")
                reports.append(saved)
                write_comparison(output, manifest, reports, status)
                continue
            print(f"[{len(reports) + 1}/15] {plan['key']}: embedding {plan['chunkCount']} chunks", flush=True)
            start = perf_counter()
            drafts = configurations[plan["key"]]
            vectors = services.models.embed_documents([c.content for _, c in drafts])
            embedding_millis = (perf_counter() - start) * 1000
            results = {k: [] for k in TOP_K}
            configured = replace(settings, max_tokens=plan["chunkSize"],
                                 overlap_tokens=plan["chunkSize"] * plan["overlapPercent"] // 100)
            rng = random.Random(seed)
            items = prepared.copy()
            rng.shuffle(items)
            with temporary_index(configured, corpus, drafts, vectors) as db:
                stores = {k: SearchStore(db, replace(configured, top_k=k), Departments(settings)) for k in TOP_K}
                for number, item in enumerate(items, 1):
                    case = item["case"]
                    base = {"caseKey": case["caseKey"], "id": case["id"], "dataset": case["dataset"],
                            "question": case["question"], "expectedStatus": case["expectedStatus"],
                            "status": item["status"], "criteriaCorrect": item["criteriaCorrect"],
                            "criteria": item["criteria"].model_dump(mode="json", by_alias=True)
                            if item.get("criteria") else None}
                    if item["status"] != "RETRIEVED":
                        for k in TOP_K:
                            results[k].append(base | retrieval_metrics([], []) | {"searchMillis": None})
                        continue
                    started = perf_counter()
                    vector = services.models.embed_query(item["question"])
                    query_millis = (perf_counter() - started) * 1000
                    k_order = list(TOP_K)
                    rng.shuffle(k_order)
                    for k in k_order:
                        store = stores[k]
                        warm = store.search(item["question"], item["criteria"], vector)
                        samples, chunks = [], warm
                        for _ in range(repeats):
                            started = perf_counter()
                            chunks = store.search(item["question"], item["criteria"], vector)
                            samples.append((perf_counter() - started) * 1000)
                            if [c.chunk_id for c in chunks] != [c.chunk_id for c in warm]:
                                raise ValueError("Ranking changed between repeated searches")
                        results[k].append(base | retrieval_metrics(chunks, case.get("expectedSources") or []) | {
                            "resolvedQuestion": item["question"], "queryEmbeddingMillis": query_millis,
                            "searchMillis": mean(samples), "searchMillisSamples": samples,
                            "responseMillis": query_millis + mean(samples),
                            "retrieved": [asdict(c) for c in chunks],
                        })
                    if number % 20 == 0:
                        print(f"  {plan['key']}: {number}/102 cases", flush=True)
            report = plan | {"fingerprint": fingerprint, "status": "complete", "embeddingMillis": embedding_millis,
                             "queryEmbeddingTokens": query_tokens,
                             "casesByTopK": {str(k): results[k] for k in TOP_K},
                             "summary": [summarize(results[k], plan["chunkSize"], plan["overlapPercent"], k,
                                                   len(drafts), audit["patternConstrainedCaseKeys"]) for k in TOP_K]}
            save_json(path, report)
            reports.append(report)
            write_comparison(output, manifest, reports, status)
        status = "complete"
    except BaseException as error:
        status = "interrupted" if isinstance(error, KeyboardInterrupt) else "failed"
        manifest["error"] = {"class": type(error).__name__, "code": getattr(error, "code", None)}
        raise
    finally:
        try:
            with connect(settings) as conn:
                conn.execute("SET TRANSACTION READ ONLY")
                after = public_fingerprint(conn)
            manifest["sourceAfter"] = after
            manifest["sourceUnchanged"] = before == after
            if before != after:
                status = "source-changed"
        finally:
            final = write_comparison(output, manifest, reports, status)
    if status != "complete":
        raise RuntimeError("Source data changed during the experiment; inspect comparison.json")
    return final
