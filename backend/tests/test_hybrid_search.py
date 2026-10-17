import pytest

from hsu_guide.api.models import Criteria
from hsu_guide.retrieval.rules import Departments
from hsu_guide.retrieval.store import SearchStore
from test_retrieval import SearchDatabase, row


class EvidenceDatabase(SearchDatabase):
    def __init__(self, candidates, rows=()):
        super().__init__(rows)
        self.candidates = candidates

    def query(self, sql, params=None):
        if "FROM scored_chunks" in sql and "LIMIT %(topK)s" not in sql:
            self.calls.append((sql, params))
            return [r.copy() for r in self.candidates]
        return super().query(sql, params)


def evidence(index, text, heading, kind="STUDENT_LIFE_GUIDE", score=0.1):
    r = row(index, score, text)
    r.update(document_type=kind, heading=heading)
    return r


@pytest.mark.parametrize("question", [
    "소프트웨어 23학번 전공\n이수학점 알려줘", "23학번 소프트웨어 최소 전공 이수 학점",
    "컴공 21학번 전공 이수학점", "사복 23학번 전공 최소 이수학점",
])
def test_common_major_credit_phrases_resolve_to_credit_table(resolver, question):
    assert resolver.resolve(question).document_types == ["GRADUATION_REQUIREMENTS"]


@pytest.mark.parametrize("question", ["컴공 21학번 졸업요건 알려줘", "컴퓨터공학부 2021학번 졸업 조건 알려줘", "컴퓨터공학과 21학번 졸업요건 알려줘"])
def test_named_degree_row_is_recovered_over_closer_irrelevant_documents(settings, question):
    target = evidence(10, "컴퓨터공학부 전공 60 졸업 130", "전공 이수학점", "GRADUATION_REQUIREMENTS")
    db = EvidenceDatabase([target], [evidence(i, "후기졸업일 안내", "학사일정") for i in range(5)])
    found = SearchStore(db, settings, Departments(settings)).search(
        question, Criteria(department="컴퓨터공학부", admission_year=2021), [1.] * settings.dimensions)
    assert found[0].chunk_id == 110
    assert found[0].score == 0.1


def test_compound_question_preserves_time_and_low_cosine_venue_evidence(settings):
    targets = [evidence(10, "실기고사일 일정 안내", "실기고사일", score=0.8),
               evidence(11, "실기고사 장소: 미래관", "전형 일정", score=0.15)]
    db = EvidenceDatabase(targets, [targets[0]] + [evidence(i, "실기고사 시간 배정", "실기고사 시간", score=0.9) for i in range(4)])
    found = SearchStore(db, settings, Departments(settings)).search("실기시험 날짜와 장소 알려줘", Criteria(), [1.] * settings.dimensions)
    assert {110, 111} <= {c.chunk_id for c in found}


def test_comparison_keeps_each_topic_period(settings):
    targets = [evidence(10, "부전공 신청 기간은 별도 공지", "부전공 > 신청 기간"),
               evidence(11, "복수전공 신청 기간 안내", "복수전공 > 신청 기간")]
    db = EvidenceDatabase(targets, [evidence(i, "복수전공 중도포기", "복수전공 > 포기", score=0.99) for i in range(5)])
    found = SearchStore(db, settings, Departments(settings)).search("복수 전공과 부전공 신청 시기 비교해줘", Criteria(), [1.] * settings.dimensions)
    assert {110, 111} <= {c.chunk_id for c in found}


def test_physical_location_prefers_building_description_over_phone_rows(settings):
    target = evidence(10, "위치: 미래관 2층\n새로운지원센터", "학생 지원")
    phones = [evidence(i, "소속: 새로운지원센터\n업무명: 담당\n전화번호: 031-379-1234 | 실번호: 1111",
                       "새로운지원센터 > 담당", "PHONE_DIRECTORY", .9) for i in range(5)]
    db = EvidenceDatabase([target] + phones, phones)
    found = SearchStore(db, settings, Departments(settings)).search("새로운 지원센터 건물 위치 알려줘", Criteria(), [1.] * settings.dimensions)
    assert found[0].chunk_id == 110


def test_unmatched_specific_topic_does_not_promote_unrelated_low_similarity_rows(settings):
    originals = [row(i, .9) for i in range(5)]
    db = EvidenceDatabase([evidence(10, "다른 안내", "실기고사일")], originals)
    found = SearchStore(db, settings, Departments(settings)).search("가짜시험 장소 알려줘", Criteria(), [1.] * settings.dimensions)
    assert [c.chunk_id for c in found] == [r["chunk_id"] for r in originals]


def test_result_lookup_keeps_menu_path_over_generic_topic_headings(settings):
    target = evidence(10, "복학 결과조회: 인트라넷 > 학적 > 복학결과조회", None)
    distractions = [evidence(i, "복학 승인 안내", "복학 > 승인", score=.9) for i in range(5)]
    db = EvidenceDatabase([target] + distractions, distractions)
    found = SearchStore(db, settings, Departments(settings)).search("복학 결과조회는 어느 메뉴에서 해?", Criteria(), [1.] * settings.dimensions)
    assert 110 in {c.chunk_id for c in found}


def test_general_period_comparison_keeps_narrative_rules_for_each_topic(settings):
    targets = [evidence(10, "휴학 신청 기간 안내", "휴학 > 신청 기간"),
               evidence(11, "복학 신청 기간 안내", "복학 > 신청 기간")]
    dates = [evidence(i, "복학,휴학기간: 날짜 공지", "복학,휴학기간", "ACADEMIC_GUIDE", .9) for i in range(5)]
    db = EvidenceDatabase(targets + dates, dates)
    found = SearchStore(db, settings, Departments(settings)).search("휴학과 복학 신청은 각각 언제 해야 해?", Criteria(), [1.] * settings.dimensions)
    assert {110, 111} <= {c.chunk_id for c in found}


@pytest.mark.parametrize("question", ["생활관 전화번호 알려줘", "생활관 번호 알려줘", "생활관 문의처 알려줘", "생활관에 연락하려면?"])
def test_contact_only_keeps_phone_evidence_even_when_topic_has_many_guide_rows(settings, question):
    phone = evidence(10, "소속: 생활관\n업무명: 담당\n전화번호: 031-379-1234", "생활관 > 담당", "PHONE_DIRECTORY", .1)
    guides = [evidence(i, "생활관 안내", "생활관 소개", score=.9) for i in range(5)]
    db = EvidenceDatabase([phone] + guides, guides)
    found = SearchStore(db, settings, Departments(settings)).search(question, Criteria(), [1.] * settings.dimensions)
    assert found[0].chunk_id == 110


@pytest.mark.parametrize("institution", ["가짜대학교", "다른대학교", "없는지원센터"])
def test_unknown_named_institution_cannot_bypass_cosine_cutoff(settings, institution):
    low = evidence(10, "기숙사 입사비 안내", "기숙사 > 입사비", score=.01)
    originals = [row(i, .9) for i in range(5)]
    db = EvidenceDatabase([low], originals)
    found = SearchStore(db, settings, Departments(settings)).search(f"{institution} 기숙사 입사비 알려줘", Criteria(), [1.] * settings.dimensions)
    assert 110 not in {c.chunk_id for c in found}
