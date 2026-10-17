from hsu_guide.api.models import AnswerDraft, ChatRequest
from hsu_guide.chat.graph import ChatGraph
from hsu_guide.retrieval.store import Chunk
from hsu_guide.links.service import OfficialLinks, intent
from hsu_guide.chat.formatting import phone_answer
from hsu_guide.chat.attendance import Attendance as AttendanceService
from dataclasses import replace


class Db:
    def query(self, *args):
        return [
            dict(
                id=1,
                title="SW중심대학사업단 홈페이지",
                canonical_url="https://swuniv.hs.ac.kr/",
                link_type="HOMEPAGE",
                aliases=["SW", "SW사업단", "SW중심대학"],
                category="사업단",
            ),
            dict(
                id=2,
                title="IPP사업단 홈페이지",
                canonical_url="https://ipp.hs.ac.kr/index.do",
                link_type="HOMEPAGE",
                aliases=["IPP", "IPP사업단"],
                category="사업단",
            ),
        ]


class Models:
    def __init__(self, ids=None):
        self.calls = 0
        self.ids = ["S1"] if ids is None else ids

    def embed_query(self, question):
        self.calls += 1
        return [1.0]

    def generate(self, *args):
        self.calls += 1
        return AnswerDraft(
            decision="ANSWERED", answer="문서의 안내입니다. (S1)", cited_source_ids=self.ids
        ), {}


class Search:
    def search(self, *args):
        return [Chunk(1, 1, "문서 안내", "안내", 1, 1, "안내문", "https://www.hs.ac.kr/", "GUIDE", 0, 1, 0)]


class Attendance:
    def try_answer(self, *args):
        return None


def build(settings, resolver, ids=None):
    models = Models(ids)
    return ChatGraph(
        settings, resolver, Search(), models, OfficialLinks(Db(), settings), Attendance()
    ), models


def test_pure_link_and_followup_do_not_call_models(settings, resolver):
    graph, models = build(settings, resolver)
    first = graph.answer(ChatRequest(question="사업단 홈페이지 알려줘"))
    assert first.status == "NEEDS_CLARIFICATION" and len(first.clarification.choices) == 2
    second = graph.answer(ChatRequest(question="SW사업단", clarification=first.clarification))
    assert second.status == "ANSWERED" and second.links[0].url == "https://swuniv.hs.ac.kr/"
    assert second.sources == [] and models.calls == 0


def test_clarification_corrections_persist_without_model_call(settings, resolver):
    graph, models = build(settings, resolver)
    first = graph.answer(ChatRequest(question="컴공 졸업학점 알려줘"))
    second = graph.answer(ChatRequest(question="아니 사복이요", clarification=first.clarification))
    assert second.status == "NEEDS_CLARIFICATION"
    assert second.clarification.resolved_filters.department == "사회복지학"
    assert models.calls == 0
    prepared = graph.prepared(ChatRequest(question="23학번", clarification=second.clarification))[0]
    assert prepared.department == "사회복지학" and prepared.admission_year == 2023


def test_unknown_citation_is_rejected(settings, resolver):
    graph, _ = build(settings, resolver, ["S99"])
    response = graph.answer(ChatRequest(question="휴학 안내"))
    assert response.status == "INSUFFICIENT_EVIDENCE" and response.sources == []


def test_valid_citation_is_assembled_from_actual_chunk(settings, resolver):
    graph, _ = build(settings, resolver)
    response = graph.answer(ChatRequest(question="휴학 안내"))
    assert response.status == "ANSWERED" and response.sources[0].document == "안내문"
    assert "S1" not in response.answer


def test_link_url_host_and_alias_boundaries(settings):
    links = OfficialLinks(Db(), settings)
    assert links.try_answer("fakeSW홈페이지 알려줘", None).status == "INSUFFICIENT_EVIDENCE"
    assert not links.safe({"canonical_url": "https://swuniv.hs.ac.kr.evil.test/"})
    assert not links.safe({"canonical_url": "https://name@swuniv.hs.ac.kr/"})
    assert not links.safe({"canonical_url": "https://swuniv.hs.ac.kr:8443/"})
    assert intent("SW사업단 신청 마감일과 홈페이지 링크 알려줘") == "CONTENT_WITH_LINK"


def test_phone_field_blocks_become_sentences():
    text = phone_answer("소속: 학생지원처\n업무명: 보건실\n전화번호: 031-379-0775 | 실번호: 17106")
    assert text == "학생지원처 보건실 전화번호는 031-379-0775이고, 실번호는 17106입니다."


def test_phone_student_blocks_preserve_labels_numbers_and_spacing():
    text = ("센터 연락처입니다.\n\n담당\n• 전화번호: 031-379-0691\n  실번호: 18421-1\n\n"
            "일반연구원\n• 전화번호: 031-379-0692\n  실번호: 18423")
    assert phone_answer(text) == text
    assert phone_answer(phone_answer(text)) == text


def test_single_phone_block_does_not_become_a_sentence():
    text = "보건실 연락처입니다.\n\n전화번호: 031-379-0775\n실번호: 17106"
    assert phone_answer(text) == text


def test_grouped_full_phone_numbers_and_non_phone_text_are_preserved():
    text = ("SW중심대학사업운영팀 연락처입니다.\n\n담당\n• 031-379-0691\n\n"
            "그 밖에 등록된 연락처\n• 일반연구원: 031-379-0692, 031-379-0694, 031-379-0693\n"
            "• 연구교수: 031-379-0695")
    assert phone_answer(text) == text
    assert phone_answer("2학기 신청은 기간 내에 해 주세요.") == "2학기 신청은 기간 내에 해 주세요."


def test_legacy_multiple_phone_pairs_do_not_cross_rooms_or_drop_numbers():
    text = ("소속: 미래혁신본부\n업무명: 운영팀 일반연구원\n"
            "전화번호: 031-379-0692 | 실번호: 18423\n"
            "전화번호: 031-379-0694 | 실번호: 18421-1")
    output = phone_answer(text)
    assert "전화번호 031-379-0692, 실번호 18423" in output
    assert "전화번호 031-379-0694, 실번호 18421-1" in output
    assert "|" not in output and "소속:" not in output
    assert phone_answer(output) == output


class AttendanceDb:
    def query(self, *args):
        return [dict(title="출결", source_url="https://www.hs.ac.kr/kor/4916/subview.do",
                     page_start=1, page_end=1,
                     content="한 학기 수업시간 수의 3/4이상 수강하지 않으면 출석실격입니다.")]


def test_attendance_layout_preserves_calculation_and_clarification(settings):
    attendance = AttendanceService(AttendanceDb(), replace(settings, semester_weeks=15))
    first = attendance.try_answer("몇 번 결석하면 출석실격이야?", None, None)
    assert first.status == "NEEDS_CLARIFICATION"
    assert "\n\n" in first.answer
    assert first.clarification.missing_fields == ["weeklySessions"]
    assert [c.value for c in first.clarification.choices] == ["주 1회", "주 2회", "수업시간이 서로 달라요"]
    result = attendance.try_answer("주 2회", None, first.clarification)
    assert result.status == "ANSWERED" and len(result.sources) == 1
    assert "8회 결석부터" in result.answer
    assert "• 총 수업: 30회" in result.answer
    assert "• 최소 출석: 23회" in result.answer
    assert "• 최대 결석: 7회" in result.answer
    assert "75%" in result.answer and "15주" in result.answer and "같은 시간" in result.answer


def test_different_class_lengths_keep_hour_based_condition(settings):
    attendance = AttendanceService(AttendanceDb(), settings)
    result = attendance.try_answer("수업시간이 다르면 몇 번 결석할 수 있어?", None, None)
    assert result.status == "ANSWERED" and "\n\n" in result.answer
    assert "75%" in result.answer and "25%를 초과" in result.answer
    assert "총 수업시간" in result.answer and "결석 시간" in result.answer


def test_link_copy_has_a_separate_action_without_model_calls(settings, resolver):
    graph, models = build(settings, resolver)
    result = graph.answer(ChatRequest(question="SW사업단 홈페이지 알려줘"))
    assert "\n\n" in result.answer
    assert result.status == "ANSWERED" and len(result.links) == 1
    assert result.sources == [] and models.calls == 0


def test_link_clarification_without_choices_does_not_offer_empty_buttons(settings):
    class EmptyDb:
        def query(self, *args):
            return []

    result = OfficialLinks(EmptyDb(), settings).try_answer("홈페이지 알려줘", None)
    assert result.status == "NEEDS_CLARIFICATION" and result.clarification.choices == []
    assert "이름을 알려 주세요" in result.answer
    assert "선택" not in result.answer
