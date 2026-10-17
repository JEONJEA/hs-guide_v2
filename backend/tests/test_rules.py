from pathlib import Path
import pytest
import yaml
from hsu_guide.api.errors import ApiError
from hsu_guide.api.models import ChatRequest, Filters, Clarification
from hsu_guide.chat.graph import ChatGraph
from hsu_guide.retrieval.rules import clarification_for
from hsu_guide.evaluation.runner import criteria_match

DATA = Path(__file__).resolve().parents[1] / "evaluation/datasets"
CASES = [
    c
    for path in sorted(DATA.glob("*.yaml"))
    for c in yaml.safe_load(path.read_text(encoding="utf-8-sig"))["cases"]
    if "expectedCriteria" in c or c["expectedStatus"] == "FILTER_CONFLICT"
]


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_frozen_criteria(case, settings, resolver):
    graph = ChatGraph(settings, resolver, None, None, None, None)
    req = ChatRequest(question=case["question"], filters=Filters.model_validate(case.get("filters") or {}))
    if case["expectedStatus"] == "FILTER_CONFLICT":
        with pytest.raises(ApiError) as error:
            graph.prepared(req)
        assert error.value.code == "QUERY_FILTER_CONFLICT"
        return
    criteria, question, original = graph.prepared(req)
    answers = case.get("followUpAnswers") or ([case["followUpAnswer"]] if case.get("followUpAnswer") else [])
    for answer in answers:
        missing = clarification_for(original, criteria)
        if not missing:
            break
        req = ChatRequest(
            question=answer,
            clarification=Clarification(
                original_question=original,
                missing_fields=missing[1],
                resolved_filters=Filters.model_validate(criteria.model_dump()),
            ),
        )
        criteria, question, original = graph.prepared(req)
    assert criteria_match(criteria, case.get("expectedCriteria", {}))


@pytest.mark.parametrize(
    "question,department",
    [
        ("사복23학번졸업학점", "사회복지학"),
        ("21학번컴공졸업학점", "컴퓨터공학부"),
        ("IT경영학과 21학번 졸업요건", "IT경영학"),
        ("문화경영학과 졸업요건", None),
        ("국제경제학 21학번 졸업요건", "국제경제학"),
    ],
)
def test_department_boundaries(question, department, resolver):
    assert resolver.resolve(question).department == department


@pytest.mark.parametrize(
    "question",
    [
        "10년 동안 휴학하면 복학 언제 가능해?",
        "2025년부터 시작된 제도야?",
        "2025년부터 시행된 수강신청 제도야?",
        "2023년 입학 성적조회 언제야",
    ],
)
def test_duration_and_policy_year_are_not_calendar_year(question, resolver):
    assert resolver.resolve(question).academic_year is None


def test_application_channel_is_not_ranked_as_physical_location():
    from hsu_guide.retrieval.rules import search_intent

    intent = search_intent("휴학 신청은 어디서 하는지 알려줘")
    assert not intent["asksLocation"]
    assert "인트라넷" in intent["facet"]
    assert search_intent("휴학 신청할 부서의 건물 위치 알려줘")["asksLocation"]


def test_graduation_clarification_explains_scope_then_requests_only_missing_field(resolver):
    message, missing = clarification_for("사회복지학 졸업학점", resolver.resolve("사회복지학 졸업학점"))
    assert missing == ["admissionYear"]
    assert "\n\n" in message
    assert "입학 연도(학번)를 알려 주세요." in message
    message, missing = clarification_for("졸업요건", resolver.resolve("졸업요건"))
    assert missing == ["department", "admissionYear"]
    assert "학과와 입학 연도(학번)를 알려 주세요." in message
