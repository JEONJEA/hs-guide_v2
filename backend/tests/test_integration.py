from hashlib import sha256
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from hsu_guide.api.app import create_app
from hsu_guide.api.errors import ApiError
from hsu_guide.api.models import Metadata
from hsu_guide.ingestion.pdf import inspect_pdf, extract
from hsu_guide.ingestion.chunking import Draft
from hsu_guide.services import build_services

pytestmark = pytest.mark.integration


def test_temporary_index_shadows_source_and_preserves_every_public_row(services, search_corpus):
    from dataclasses import replace
    from hsu_guide.evaluation.chunk_experiment import temporary_index, public_fingerprint, connect
    from hsu_guide.retrieval.store import SearchStore
    from hsu_guide.retrieval.rules import Departments
    from hsu_guide.api.models import Criteria

    settings = services.db.settings
    with connect(settings) as conn:
        before = public_fingerprint(conn)
        doc = conn.execute("SELECT * FROM public.documents ORDER BY id LIMIT 1").fetchone()
    drafts = [(doc["id"], Draft("isolated evidence", "isolated", 1, 1, 0, 10, {}))]
    with temporary_index(settings, [{"row": doc}], drafts, [search_corpus]) as db:
        assert db.query("SELECT count(*) AS n FROM document_chunks")[0]["n"] == 1
        assert db.query("SELECT count(*) AS n FROM public.document_chunks")[0]["n"] > 1
        search = SearchStore(db, replace(settings, top_k=1), Departments(settings))
        found = search.search("evidence", Criteria(), search_corpus)
        assert len(found) == 1 and found[0].content.endswith("isolated evidence")
        assert found[0].chunk_id == 1
        assert db.query("SHOW transaction_read_only")[0]["transaction_read_only"] == "on"
    with connect(settings) as conn:
        assert public_fingerprint(conn) == before


def synthetic_pdf(text="Test evidence"):
    stream = f"BT /F1 12 Tf 40 100 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    result = b"%PDF-1.4\n"
    offsets = [0]
    for i, obj in enumerate(objects, 1):
        offsets.append(len(result))
        result += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    start = len(result)
    result += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(
        f"{off:010d} 00000 n \n".encode() for off in offsets[1:]
    )
    return result + f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode()


class FakeModels:
    def __init__(self):
        self.fail = False

    def embed_documents(self, texts):
        if self.fail:
            raise ApiError(503, "EMBEDDING_UNAVAILABLE", "test failure")
        return [[1.0] + [0.0] * 1535 for _ in texts]


@pytest.fixture
def services(db_settings):
    services = build_services(db_settings)
    services.db.open()
    services.documents.models = FakeModels()
    try:
        yield services
    finally:
        services.db.close()


@pytest.fixture
def search_corpus(services):
    # Fixed vectors make SQL filtering/ranking reproducible without an API call or
    # the service corpus. Six closer calendar rows can fill the entire Top-K.
    query_vector = [1.0] + [0.0] * 1535
    guide_vector = [0.8, 0.6] + [0.0] * 1534
    examples = [
        (
            Metadata(title="졸업학점 2019~2022", document_type="GRADUATION_REQUIREMENTS",
                     category="졸업", source_url="https://www.hs.ac.kr/",
                     admission_year_from=2019, admission_year_to=2022),
            ["컴퓨터공학부 졸업학점 130학점"], query_vector,
        ),
        (
            Metadata(title="졸업학점 2023~2025", document_type="GRADUATION_REQUIREMENTS",
                     category="졸업", source_url="https://www.hs.ac.kr/",
                     admission_year_from=2023, admission_year_to=2025),
            ["컴퓨터공학부 졸업학점 130학점"], query_vector,
        ),
        (
            Metadata(title="2026 대학생활 가이드북", document_type="STUDENT_LIFE_GUIDE",
                     category="대학생활", source_url="https://www.hs.ac.kr/", academic_year=2026),
            ["기숙사 입사비: 715,000원"], guide_vector,
        ),
        (
            Metadata(title="2026 정시 모집요강", document_type="ADMISSION_GUIDE",
                     category="입학", source_url="https://www.hs.ac.kr/", academic_year=2026),
            ["정시 원서접수 기간 안내"], guide_vector,
        ),
        (
            Metadata(title="2026 학사일정", document_type="ACADEMIC_GUIDE",
                     category="학사일정", source_url="https://www.hs.ac.kr/", academic_year=2026),
            [f"학사일정 일반 행사 {i}" for i in range(6)], query_vector,
        ),
    ]
    for metadata, texts, vector in examples:
        store = services.documents.store
        row = store.claim(metadata, "fixture.pdf", sha256(metadata.title.encode()).hexdigest())
        chunks = [
            Draft(text, text, i + 1, i + 1, i, 20, metadata.model_dump(mode="json", by_alias=True))
            for i, text in enumerate(texts)
        ]
        store.complete(row["id"], row["processing_attempt"], len(texts), chunks, [vector] * len(texts))
    return query_vector


def metadata():
    return Metadata(
        title="v2-test-" + str(uuid4()),
        document_type="GUIDE",
        category="test",
        source_url="https://www.hs.ac.kr/",
    )


@pytest.mark.parametrize("kind,question,text,heading", [
    ("PHONE_DIRECTORY", "미래 사업단 전화번호 알려줘",
     "소속: 미래사업운영팀\n업무명: 담당\n전화번호: 031-379-1234", "미래사업운영팀 > 담당"),
    ("GUIDE", "복수 전공 신청 기간 알려줘", "복수전공 신청기간 안내", "복수전공 > 신청 기간"),
])
def test_lexical_matching_keeps_document_chunk_and_date_filters(services, search_corpus, kind, question, text, heading):
    from datetime import date
    from hsu_guide.api.models import Criteria

    store = services.documents.store
    common = dict(document_type=kind, category="안내", source_url="https://www.hs.ac.kr/")
    specs = [
        ({}, {}),
        ({"department": "다른학과"}, {}),
        ({"admission_year_from": 2025}, {}),
        ({}, {"admissionYearFrom": 2025}),
        ({"academic_year": 2025}, {}),
        ({}, {"academicYear": 2025}),
        ({"effective_to": date(2025, 12, 31)}, {}),
        ({"effective_from": date(2027, 1, 1)}, {}),
        ({}, {"searchable": False}),
    ]
    valid_id = None
    for index, (doc_fields, chunk_fields) in enumerate(specs):
        meta = Metadata(title=f"연락처 필터 {index}", **common, **doc_fields)
        document = store.claim(meta, "fixture.pdf", sha256(meta.title.encode()).hexdigest())
        draft = Draft(text, heading, 1, 1, 0, 25, chunk_fields)
        # Similarity zero: a valid lexical contact survives the vector cutoff.
        store.complete(document["id"], document["processing_attempt"], 1, [draft], [[0.0, 1.0] + [0.0] * 1534])
        if index == 0:
            valid_id = document["id"]
    criteria = Criteria(department="컴퓨터공학부", admission_year=2024, academic_year=2026,
                        reference_date=date(2026, 10, 17))
    found = services.search.search(question, criteria, search_corpus)
    contacts = [chunk for chunk in found if chunk.document_type == kind]
    assert [chunk.document_id for chunk in contacts] == [valid_id]
    assert found[0].score == 0
    criteria.document_types = ["ACADEMIC_GUIDE"]
    assert all(chunk.document_type == "ACADEMIC_GUIDE" for chunk in
               services.search.search(question, criteria, search_corpus))


def test_registered_failure_retry_and_atomic_reindex(services):
    pdf = synthetic_pdf(str(uuid4()))
    docs = services.documents
    m = metadata()
    docs.models.fail = True
    with pytest.raises(ApiError):
        docs.register(pdf, "test.pdf", "application/pdf", m)
    saved = [d for d in docs.store.list() if d["title"] == m.title][0]
    assert saved["status"] == "FAILED" and saved["chunkCount"] == 0 and saved["retryable"]
    docs.models.fail = False
    ready = docs.retry(saved["id"], pdf, "test.pdf", "application/pdf")
    assert ready["status"] == "READY" and ready["chunkCount"] > 0
    with pytest.raises(ApiError) as error:
        docs.register(pdf, "test.pdf", "application/pdf", m)
    assert error.value.status == 409
    old = services.db.query(
        "SELECT id,content FROM document_chunks WHERE document_id=%(id)s", {"id": ready["id"]}
    )
    docs.models.fail = True
    with pytest.raises(ApiError):
        docs.reindex(ready["id"], pdf, "test.pdf", "application/pdf")
    assert (
        services.db.query(
            "SELECT id,content FROM document_chunks WHERE document_id=%(id)s", {"id": ready["id"]}
        )
        == old
    )
    docs.models.fail = False
    assert docs.reindex(ready["id"], pdf, "test.pdf", "application/pdf")["status"] == "READY"
    assert (
        services.db.query(
            "SELECT id,content FROM document_chunks WHERE document_id=%(id)s", {"id": ready["id"]}
        )
        != old
    )


def test_expired_worker_cannot_overwrite_new_attempt(services):
    pdf = synthetic_pdf(str(uuid4()))
    filename, file_hash = inspect_pdf(pdf, "test.pdf", "application/pdf")
    m = metadata()
    store = services.documents.store
    old = store.claim(m, filename, file_hash)
    with services.db.connection() as conn:
        conn.execute(
            "UPDATE documents SET processing_started_at=CURRENT_TIMESTAMP-INTERVAL '31 minutes' WHERE id=%s",
            (old["id"],),
        )
    new = store.claim(m, filename, file_hash)
    assert new["id"] == old["id"] and new["processing_attempt"] == old["processing_attempt"] + 1
    chunks = services.documents.chunker.chunk(extract(pdf), m)
    vectors = FakeModels().embed_documents([c.content for c in chunks])
    with pytest.raises(ApiError):
        store.complete(old["id"], old["processing_attempt"], 1, chunks, vectors)
    store.fail(old["id"], old["processing_attempt"], "old error")
    assert store.find(new["id"])["status"] == "PROCESSING"
    assert store.complete(new["id"], new["processing_attempt"], 1, chunks, vectors)["status"] == "READY"


def test_vector_sql_filters_and_rank(services, search_corpus):
    criteria = services.resolver.resolve("21학번 컴공 졸업학점")
    criteria.reference_date = None
    chunks = services.search.search("21학번 컴공 졸업학점", criteria, search_corpus)
    assert chunks and all(c.document_type == "GRADUATION_REQUIREMENTS" for c in chunks)
    assert all("2019~2022" in c.document_title for c in chunks)


def test_http_contract_multipart_and_size(db_settings, services):
    db_settings.db_validate_on_start = False
    app = create_app(db_settings, services)
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/api/documents").json() == []
        bad = client.post("/api/chat", json={"question": " "})
        assert bad.status_code == 400 and bad.json()["code"] == "VALIDATION_FAILED"
        assert bad.json()["traceId"] == bad.headers["x-trace-id"]
        pure = client.post("/api/chat", json={"question": "SW중심대학 홈페이지 알려줘"})
        assert (
            pure.status_code == 200 and pure.json()["status"] == "ANSWERED" and pure.json()["sources"] == []
        )
        assert (
            client.post(
                "/api/chat", json={"question": "21학번 졸업학점", "filters": {"admissionYear": 2023}}
            ).status_code
            == 400
        )
        response = client.post(
            "/api/documents",
            files={
                "file": ("test.pdf", synthetic_pdf(str(uuid4())), "application/pdf"),
                "metadata": ("blob", metadata().model_dump_json(by_alias=True), "application/json"),
            },
        )
        assert response.status_code == 201 and response.json()["status"] == "READY"
        assert "createdAt" in response.json()
        missing = client.post(
            "/api/documents", files={"file": ("test.pdf", synthetic_pdf(), "application/pdf")}
        )
        assert missing.status_code == 400 and missing.json()["code"] == "MISSING_REQUEST_PART"
        too_big = client.post(
            "/api/documents", content=b"x", headers={"Content-Length": str(22 * 1024 * 1024)}
        )
        assert too_big.status_code == 413
        listed = client.get("/api/documents").json()
        assert len(listed) == 1 and listed[0]["id"] == response.json()["id"]


def test_malformed_json_and_openapi_shapes(db_settings, services):
    db_settings.db_validate_on_start = False
    with TestClient(create_app(db_settings, services)) as client:
        response = client.post("/api/chat", content="{broken", headers={"Content-Type": "application/json"})
        assert response.status_code == 400 and response.json()["code"] == "MALFORMED_REQUEST"
        spec = client.get("/v3/api-docs").json()
        schema = spec["paths"]["/api/documents"]["post"]["requestBody"]["content"]["multipart/form-data"][
            "schema"
        ]
        assert schema["required"] == ["file", "metadata"]
        assert schema["properties"]["metadata"]["type"] == "object"
        assert "sourceUrl" in schema["properties"]["metadata"]["required"]
        assert "DocumentRegistration" in spec["components"]["schemas"]
        assert "DocumentSummary" in spec["components"]["schemas"]


def test_chunked_request_limit_without_content_length(db_settings, services):
    db_settings.db_validate_on_start = False
    with TestClient(create_app(db_settings, services)) as client:

        def body():
            yield b'--boundary\r\nContent-Disposition: form-data; name="file"; filename="big.pdf"\r\nContent-Type: application/pdf\r\n\r\n'
            for _ in range(22):
                yield b"x" * (1024 * 1024)
            yield b"\r\n--boundary--\r\n"

        response = client.post(
            "/api/documents",
            content=body(),
            headers={"Content-Type": "multipart/form-data; boundary=boundary"},
        )
        assert response.status_code == 413 and response.json()["code"] == "FILE_TOO_LARGE"


@pytest.mark.parametrize(
    "question, source_kind, phrase",
    [
        ("2026학년도 1학기 기숙사 입사비는 얼마야?", "STUDENT_LIFE_GUIDE", "715,000"),
        ("2026학년도 정시 원서접수 기간은 언제야?", "ADMISSION_GUIDE", "원서접수"),
    ],
)
def test_topic_evidence_survives_closer_unrelated_vectors(
    services, search_corpus, question, source_kind, phrase
):
    criteria = services.resolver.resolve(question)
    chunks = services.search.search(question, criteria, search_corpus)
    assert len(chunks) == services.search.settings.top_k == 5
    assert chunks[0].document_type == source_kind and phrase in chunks[0].content
    assert chunks[0].score == pytest.approx(0.8)
    assert all(c.score == pytest.approx(1.0) for c in chunks[1:])


def test_cosine_distance_score_and_chunk_index(services, search_corpus):
    from hsu_guide.api.models import Criteria

    chunks = services.search.search(
        "기숙사 입사비", Criteria(document_types=["STUDENT_LIFE_GUIDE"]), search_corpus
    )
    assert len(chunks) == 1
    assert chunks[0].distance == pytest.approx(0.2)
    assert chunks[0].score == pytest.approx(0.8)
    assert chunks[0].chunk_index == 0


def test_top_five_are_selected_and_sorted_by_cosine_similarity(services):
    from math import sqrt
    from hsu_guide.api.models import Criteria

    scores = [0.2, 0.95, 0.4, 0.9, 0.1, 0.8, 0.7]
    m = metadata()
    store = services.documents.store
    document = store.claim(m, "test.pdf", sha256(m.title.encode()).hexdigest())
    drafts = [Draft(f"안내 {i}", "안내", 1, 1, i, 10, {}) for i in range(len(scores))]
    vectors = [[score, sqrt(1 - score ** 2)] + [0.0] * 1534 for score in scores]
    store.complete(document["id"], document["processing_attempt"], 1, drafts, vectors)
    chunks = services.search.search("안내", Criteria(), [1.0] + [0.0] * 1535)
    assert len(chunks) == 5
    assert [c.score for c in chunks] == pytest.approx([0.95, 0.9, 0.8, 0.7, 0.4])
    assert [c.chunk_index for c in chunks] == [1, 3, 5, 6, 2]


@pytest.mark.parametrize("opclass", ["vector_l2_ops", "vector_ip_ops"])
def test_actual_non_cosine_index_stops_search(services, search_corpus, opclass):
    from hsu_guide.api.models import Criteria

    # services uses the random test database created by db_settings.
    with services.db.connection() as conn:
        conn.execute("DROP INDEX document_chunks_embedding_hnsw_idx")
        conn.execute(f"CREATE INDEX ON document_chunks USING hnsw (embedding {opclass})")
    with pytest.raises(ApiError) as error:
        services.search.search("휴학 안내", Criteria(), search_corpus)
    assert error.value.code == "VECTOR_METRIC_UNSUPPORTED"
    assert opclass in error.value.message


def test_invalid_metadata_encoding_returns_bad_request(db_settings, services):
    db_settings.db_validate_on_start = False
    with TestClient(create_app(db_settings, services)) as client:
        response = client.post(
            "/api/documents",
            files={
                "file": ("test.pdf", synthetic_pdf(), "application/pdf"),
                "metadata": ("blob", b"\xff", "application/json"),
            },
        )
        assert response.status_code == 400 and response.json()["code"] == "MALFORMED_REQUEST"


def test_internal_errors_preserve_trace_header_without_exposing_details(db_settings, services):
    db_settings.db_validate_on_start = False

    def broken_list():
        raise RuntimeError("private internal detail")

    services.documents.store.list = broken_list
    with TestClient(create_app(db_settings, services)) as client:
        response = client.get("/api/documents")
        assert response.status_code == 500
        assert response.headers["x-trace-id"] == response.json()["traceId"]
        assert "private internal detail" not in response.text


@pytest.mark.parametrize("validate_on_start", [True, False])
def test_app_opens_its_own_pool_with_either_startup_validation_option(db_settings, validate_on_start):
    db_settings.db_validate_on_start = validate_on_start
    app = create_app(db_settings)
    db = app.state.services.db
    assert db.pool.closed
    with TestClient(app) as client:
        assert not db.pool.closed
        assert client.get("/health").json() == {"status": "UP"}
        assert client.get("/api/documents").json() == []
    assert db.pool.closed


def test_folder_reprocess_swaps_metadata_and_chunks_or_keeps_old_on_failure(services):
    pdf = synthetic_pdf(str(uuid4()))
    docs = services.documents
    m = metadata()
    ready = docs.register(pdf, "folder.pdf", "application/pdf", m)
    file_hash = sha256(pdf).hexdigest()
    assert docs.store.find_by_hash(file_hash)["id"] == ready["id"]
    assert docs.store.find_by_hash("0" * 64) is None

    def chunk_meta():
        return services.db.query(
            "SELECT metadata FROM document_chunks WHERE document_id=%(id)s ORDER BY chunk_index",
            {"id": ready["id"]},
        )

    before = chunk_meta()
    changed = m.model_copy(update={"category": "변경", "academic_year": 2027})
    docs.models.fail = True
    with pytest.raises(ApiError):
        docs.reprocess(ready["id"], pdf, changed)
    assert docs.store.find(ready["id"])["category"] == m.category and chunk_meta() == before

    docs.models.fail = False
    assert docs.reprocess(ready["id"], pdf, changed)["status"] == "READY"
    row = docs.store.find(ready["id"])
    assert (row["category"], row["academic_year"]) == ("변경", 2027)
    assert all(c["metadata"]["category"] == "변경" for c in chunk_meta())
