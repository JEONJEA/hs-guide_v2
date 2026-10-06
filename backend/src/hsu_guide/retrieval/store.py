from pathlib import Path
from dataclasses import dataclass
import math
import re
from hsu_guide.api.models import Source
from hsu_guide.retrieval.rules import search_intent, calendar_query, phone_query

SQL_ROOT = Path(__file__).resolve().parents[1] / "infrastructure/sql"
PREFIX = (SQL_ROOT / "search_prefix.sql").read_text(encoding="utf-8")
SUFFIX = (SQL_ROOT / "search_suffix.sql").read_text(encoding="utf-8")
HEADING = "regexp_replace(lower(coalesce(dc.heading, '')), '[[:space:]·ㆍ•∙⦁‧._-]+', '', 'g')"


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

    def source(self):
        return Source(
            document=self.document_title,
            page_start=self.page_start,
            page_end=self.page_end,
            source_url=self.source_url,
        )


def matched_groups(groups, column, prefix, params):
    counts = []
    for i, group in enumerate(groups):
        alternatives = []
        for j, term in enumerate(group):
            key = f"{prefix}{i}_{j}"
            params[key] = term
            alternatives.append(f"strpos({column}, %({key})s) > 0")
        counts.append("CASE WHEN " + " OR ".join(alternatives) + " THEN 1 ELSE 0 END")
    return "(" + " + ".join(counts) + ")" if counts else "0"


def location_pattern(term):
    spaced = "[[:space:]·._-]*".join(c if c.isalnum() else "\\" + c for c in term)
    return r"위치[^\n]*(\n[[:space:]]*)?" + spaced + "|" + spaced + r"[^\n]*위치"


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

    def phone_bonus(self, question, params):
        contact, location, groups = phone_query(question, self.departments)
        demoted = "CASE WHEN document_type = 'PHONE_DIRECTORY' THEN -100 ELSE 0 END"
        if contact:
            return (
                "CASE WHEN document_type = 'PHONE_DIRECTORY' THEN 25 * "
                + matched_groups(groups, "search_heading", "phoneTerm", params)
                + " ELSE 0 END"
                if groups
                else "0"
            )
        organizations = []
        if location:
            for group in groups:
                p = {}
                matches = matched_groups([group], "search_heading", "term", p)
                query = f"SELECT EXISTS (SELECT 1 FROM (SELECT {HEADING} AS search_heading FROM document_chunks dc JOIN documents d ON d.id = dc.document_id WHERE d.status = 'READY' AND d.document_type = 'PHONE_DIRECTORY') rows WHERE {matches} > 0) AS found"
                if self.db.query(query, p)[0]["found"]:
                    organizations.append(group)
        if not organizations:
            return demoted
        matches = matched_groups(organizations, "search_heading", "placeTerm", params)
        evidence = []
        for i, group in enumerate(organizations):
            for j, term in enumerate(group):
                name = f"placeEvidence{i}_{j}"
                params[name] = location_pattern(term)
                evidence.append(f"lower(content) ~ %({name})s")
        return f"CASE WHEN document_type = 'PHONE_DIRECTORY' THEN (CASE WHEN {matches} > 0 THEN 10 * {matches} ELSE -100 END) WHEN {' OR '.join(evidence)} THEN 40 ELSE 0 END"

    def search(self, question, criteria, vector):
        if len(vector) != self.settings.dimensions or any(not math.isfinite(v) for v in vector):
            raise ValueError("Invalid embedding dimensions or values")
        params = dict(
            embedding="[" + ",".join(str(v) for v in vector) + "]",
            topK=self.settings.top_k,
            minScore=self.settings.min_score,
            rankingDepartment=criteria.department or "",
        )
        params.update(search_intent(question))
        params.update(calendar_query(question))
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
        sql += SUFFIX.replace("{phoneDirectoryMatch}", self.phone_bonus(question, params))
        rows = self.db.query(sql, params)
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
