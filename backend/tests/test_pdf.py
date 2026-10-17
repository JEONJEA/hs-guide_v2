import pytest
from hsu_guide.api.errors import ApiError
from hsu_guide.config.settings import PROJECT_ROOT
from hsu_guide.ingestion.pdf import Page, extract, inspect_pdf
from hsu_guide.ingestion.chunking import Chunker, heading


def test_calendar_dates_stay_with_event_and_physical_pages(settings):
    chunks = Chunker(settings).chunk(
        [
            Page(1, "학사일정\n2027 년\n06-25 (금) ~ 06-28 (월)"),
            Page(2, "성적조회·이의신청 및 정정기간\n07-06 (화) ~ 07-08 (목)\n복학,휴학기간"),
        ],
        {"documentType": "ACADEMIC_GUIDE"},
    )
    assert len(chunks) == 2
    assert "기간: 2027-06-25 ~ 2027-06-28" in chunks[0].content
    assert (chunks[0].page_start, chunks[0].page_end) == (1, 2)
    assert "07-06" not in chunks[0].content


def test_calendar_winter_year_rollover(settings):
    chunks = Chunker(settings).chunk(
        [Page(1, "학사일정\n2027 년\n12-14 (화) ~ 01-05 (수)\n겨울계절학기\n12-24 (금)\n성탄절")],
        {"documentType": "ACADEMIC_GUIDE"},
    )
    assert "2027-12-14 ~ 2028-01-05" in chunks[0].content


def test_admission_scope_and_unicode_token_limit(settings):
    chunker = Chunker(settings)
    text = (
        "(별표 1-23) 졸업학점(2023학번부터 적용)\n"
        + "한국어로 된 긴 본문입니다. " * 300
        + "\n(별표 1-24) 졸업학점(2024학번부터 적용)\n새로운 표입니다."
    )
    chunks = chunker.chunk(
        [Page(1, text)],
        {"documentType": "GRADUATION_REQUIREMENTS", "admissionYearFrom": 2023, "admissionYearTo": 2025},
    )
    assert len(chunks) > 2 and all(c.token_count <= settings.max_tokens for c in chunks)
    assert chunks[0].metadata["admissionYearTo"] == 2023
    assert chunks[-1].metadata["admissionYearFrom"] == 2024
    assert "\ufffd" not in "".join(c.content for c in chunks)
    assert not heading("2025. 12. 29(월)")


def test_invalid_pdf_signature_and_type():
    with pytest.raises(ApiError) as e:
        inspect_pdf(b"not pdf", "fake.pdf", "application/pdf")
    assert e.value.code == "INVALID_PDF"


def test_actual_phone_directory_rows_pages_and_numbers(settings):
    pages = extract((PROJECT_ROOT / "docs/pdf/교내 전화번호.pdf").read_bytes())
    assert len(pages) == 17
    chunks = Chunker(settings).chunk(pages, {"documentType": "PHONE_DIRECTORY"})
    rows = {c.heading: c for c in chunks if c.metadata["algorithmVersion"] == "phone-directory-row-v1"}
    assert len(rows) > 100
    c = rows["학생지원처 > 학생복지팀_보건실"]
    assert c.page_start == 6 and "031-379-0775 | 실번호: 17106" in c.content
    c = rows["교무혁신처 > 수업담당: 국제관계학, 공공인재빅더에터융합학, AI빅데이터비즈니스"]
    assert (c.page_start, c.page_end) == (4, 5)


@pytest.mark.parametrize("name", ["학사일정_2026년.pdf", "학사일정_2027년.pdf"])
def test_actual_calendars_use_event_chunker(name, settings):
    chunks = Chunker(settings).chunk(
        extract((PROJECT_ROOT / "docs/pdf" / name).read_bytes()), {"documentType": "ACADEMIC_GUIDE"}
    )
    assert len(chunks) == (57 if "2026" in name else 11)
    assert all(c.metadata["algorithmVersion"] == "academic-calendar-event-v1" for c in chunks)
    if "2026" in name:
        grades = [c for c in chunks if "성적조회" in c.content]
        assert len(grades) == 2
        assert "2026-06-26 ~ 2026-06-29" in grades[0].content
        assert "2026-12-24 ~ 2026-12-28" in grades[1].content
    else:
        assert not any("성적조회" in c.content for c in chunks)


def test_large_guidebook_page_boundaries_and_reviewed_scope(settings):
    path = PROJECT_ROOT / "docs/pdf/2026 신편입생 대학생활 가이드북 - 내지(최종) 게시.pdf"
    pages = extract(path.read_bytes())
    assert len(pages) == 112
    assert "휴학" in pages[39].text
    assert "2025학년도 신입생부터" in pages[15].text or "2025학년도 신입생부터" in pages[16].text
    chunks = Chunker(settings).chunk(
        pages,
        {
            "documentType": "STUDENT_LIFE_GUIDE",
            "academicYear": 2026,
            "sourceUrl": "https://www.hs.ac.kr/bbs/kor/24/153131/artclView.do",
        },
    )
    assert all(c.token_count <= settings.max_tokens for c in chunks)
    assert any(
        c.metadata["admissionYearFrom"] == 2025 and c.metadata["admissionYearTo"] is None
        for c in chunks
        if 16 <= c.page_start <= 17
    )
    assert all(
        c.metadata["admissionYearFrom"] is None for c in chunks if 38 <= c.page_start <= c.page_end <= 41
    )


def test_inline_subheading_with_fact_remains_searchable(settings):
    pages = [
        Page(i + 1, "6. 마이크로전공\n2) 신청자격 : 2개 학기 이상 이수 중인 재학생" if i == 38 else "")
        for i in range(39)
    ]
    chunks = Chunker(settings).chunk(
        pages,
        {
            "documentType": "STUDENT_LIFE_GUIDE",
            "academicYear": 2026,
            "sourceUrl": "https://www.hs.ac.kr/bbs/kor/24/153131/artclView.do",
        },
    )
    evidence = [c for c in chunks if "2개 학기" in c.content]
    assert evidence and all(c.metadata.get("searchable", True) for c in evidence)
