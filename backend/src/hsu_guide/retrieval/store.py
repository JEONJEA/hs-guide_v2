from pathlib import Path
from dataclasses import dataclass
import math
import re
from hsu_guide.api.models import Source
from hsu_guide.api.errors import ApiError
from hsu_guide.retrieval.contacts import contact_terms, matching_contacts
from hsu_guide.retrieval.hybrid import query_plan, select_evidence

SQL_ROOT = Path(__file__).resolve().parents[1] / "infrastructure/sql"
PREFIX = (SQL_ROOT / "search_prefix.sql").read_text(encoding="utf-8")
SUFFIX = (SQL_ROOT / "search_suffix.sql").read_text(encoding="utf-8")
CONTACT_SUFFIX = (SQL_ROOT / "search_contacts_suffix.sql").read_text(encoding="utf-8")
EVIDENCE_SUFFIX = (SQL_ROOT / "search_evidence_suffix.sql").read_text(encoding="utf-8")
METRICS = """SELECT DISTINCT opc.opcname AS metric
    FROM pg_index i
    CROSS JOIN LATERAL unnest(i.indclass::oid[], i.indkey::smallint[])
        AS key(opclass_oid, attnum)
    JOIN pg_opclass opc ON opc.oid = key.opclass_oid
    JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = key.attnum
    WHERE i.indrelid = to_regclass('document_chunks')
      AND i.indisvalid AND a.attname = 'embedding'"""


@dataclass
class Chunk:
    chunk_id: int
    document_id: int
    content: str
    heading: str | None
    page_start: int
    page_end: int
    document_title: str
    source_url: str
    document_type: str
    distance: float
    score: float
    chunk_index: int

    def source(self):
        return Source(
            document=self.document_title,
            page_start=self.page_start,
            page_end=self.page_end,
            source_url=self.source_url,
        )


def print_results(question, rows):
    lines = ["[RAG 검색]", f"  query: {question}", f"  결과: 검색 {len(rows)}건"]
    for rank, row in enumerate(rows, 1):
        lines.append(
            f"  [{rank}] score={row['score']:.4f} | source={row['document_title']}"
            f" | chunk={row['chunk_index']}"
        )
        lines.extend("      " + line for line in row["content"].split("\n"))
    print("\n".join(lines), flush=True)


def enrich(content, kind, from_year, to_year):
    if kind != "GRADUATION_REQUIREMENTS" or from_year is None or to_year is None:
        return content
    if from_year >= 2019 and to_year <= 2022:
        return "[표 숫자 열 구조]\n단일전공 전공학점 | 복수전공 전공학점 | 졸업학점\n\n" + content
    if from_year >= 2023 and to_year <= 2025:
        if "(2024학번부터 적용)" in content:
            row = r"((?:\d+\s+){6}\d+)"
            pattern = (
                r"AI·SW\s*계열\s*AI·\s*SW\s*AI·SW학\s*소프트웨어\s*"
                + row
                + r"\s*인공지능\s*데이터사이언스\s*XR콘텐츠\s*지능형IoT\s*휴먼머신인터랙션\s*AI시스템반도체학\s*"
                + row
            )

            def restored(m):
                def labeled(major, values):
                    columns = [
                        "단일전공 계열공통학점",
                        "단일전공 전공학점",
                        "단일전공 합계",
                        "다전공 제1전공 계열공통학점",
                        "다전공 제1전공 전공학점",
                        "다전공 제2전공 전공학점",
                        "졸업학점",
                    ]
                    return (
                        major + ": " + "; ".join(f"{col} {n}학점" for col, n in zip(columns, values.split()))
                    )

                return (
                    "AI·SW계열에는 AI·SW학과 AI시스템반도체학의 두 기준이 있습니다.\nAI·SW학 (세부전공 공통 행: 소프트웨어·인공지능·데이터사이언스·XR콘텐츠·지능형IoT·휴먼머신인터랙션): "
                    + " ".join(m[1].split())
                    + "\n"
                    + labeled("AI·SW학", m[1])
                    + "\nAI시스템반도체학 (별도 행): "
                    + " ".join(m[2].split())
                    + "\n"
                    + labeled("AI시스템반도체학", m[2])
                )

            content = re.sub(pattern, restored, content)
        return (
            "[표 숫자 열 구조]\n단일전공 계열공통학점 | 단일전공 전공학점 | 단일전공 합계 | 다전공 제1전공 계열공통학점 | 다전공 제1전공 전공학점 | 다전공 제2전공 전공학점 | 졸업학점\n※ 단일전공 계열공통학점은 같은 계열의 여러 전공이 한 칸을 공유한다. 숫자가 6개인 행은 첫 칸(계열공통학점)이 생략된 것이므로 첫 숫자가 단일전공 전공학점이고 둘째 숫자가 단일전공 합계이다.\n\n"
            + content
        )
    return content


class SearchStore:
    def __init__(self, db, settings, departments):
        self.db, self.settings, self.departments = db, settings, departments

    def validate_metric(self):
        # Without an index, the explicit <=> query still computes cosine distance.
        metrics = {row["metric"] for row in self.db.query(METRICS)}
        unsupported = metrics - {"vector_cosine_ops"}
        if unsupported:
            message = (
                "벡터DB의 거리 지표가 cosine이 아닙니다: "
                + ", ".join(sorted(unsupported))
                + ". 코사인 유사도로 변환하지 않고 검색을 중단했습니다."
            )
            print(f"[RAG 검색] {message}", flush=True)
            raise ApiError(503, "VECTOR_METRIC_UNSUPPORTED", message)

    def search(self, question, criteria, vector):
        if len(vector) != self.settings.dimensions or any(not math.isfinite(v) for v in vector):
            raise ValueError("Invalid embedding dimensions or values")
        self.validate_metric()
        params = dict(
            embedding="[" + ",".join(str(v) for v in vector) + "]",
            topK=self.settings.top_k,
            minScore=self.settings.min_score,
        )
        sql = PREFIX
        if criteria.department:
            sql += (
                " AND (d.department IS NULL OR lower(btrim(d.department)) = lower(btrim(%(department)s)))\n"
            )
            params["department"] = criteria.department
        if criteria.admission_year:
            params["admissionYear"] = criteria.admission_year
            sql += " AND (d.admission_year_from IS NULL OR d.admission_year_from <= %(admissionYear)s) AND (d.admission_year_to IS NULL OR d.admission_year_to >= %(admissionYear)s) AND (dc.metadata ->> 'admissionYearFrom' IS NULL OR (dc.metadata ->> 'admissionYearFrom')::int <= %(admissionYear)s) AND (dc.metadata ->> 'admissionYearTo' IS NULL OR (dc.metadata ->> 'admissionYearTo')::int >= %(admissionYear)s)\n"
        if criteria.academic_year:
            params["academicYear"] = criteria.academic_year
            sql += " AND (d.academic_year IS NULL OR d.academic_year = %(academicYear)s) AND (dc.metadata ->> 'academicYear' IS NULL OR (dc.metadata ->> 'academicYear')::int = %(academicYear)s)\n"
        if criteria.reference_date:
            params["referenceDate"] = criteria.reference_date
            sql += " AND (d.effective_from IS NULL OR d.effective_from <= %(referenceDate)s) AND (d.effective_to IS NULL OR d.effective_to >= %(referenceDate)s)\n"
        if criteria.document_types:
            params["documentTypes"] = [str(x) for x in criteria.document_types]
            sql += " AND d.document_type = ANY(%(documentTypes)s)\n"
        rows = self.db.query(sql + SUFFIX, params)
        plan = query_plan(question, criteria, self.departments)
        evidence = select_evidence(self.db.query(sql + EVIDENCE_SUFFIX, params), plan, self.settings.top_k) if plan.active else []
        terms = contact_terms(question, self.departments)
        contacts = []
        if terms:
            contacts = matching_contacts(self.db.query(sql + CONTACT_SUFFIX, params), terms)
        selected, seen = [], set()
        for row in evidence + contacts + rows:
            if row["chunk_id"] not in seen:
                selected.append(row)
                seen.add(row["chunk_id"])
        rows = selected[:self.settings.top_k]
        print_results(question, rows)
        chunks = []
        for row in rows:
            row["content"] = enrich(
                row["content"],
                row["document_type"],
                row.pop("admission_year_from"),
                row.pop("admission_year_to"),
            )
            chunks.append(Chunk(**row))
        return chunks
