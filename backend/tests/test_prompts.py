import json
from pathlib import Path
from types import SimpleNamespace

import tiktoken
import pytest

from hsu_guide.api.models import AnswerDraft, Criteria
from hsu_guide.infrastructure.ai import Models
from hsu_guide.retrieval.store import Chunk


CHAT = Path(__file__).resolve().parents[1] / "src/hsu_guide/chat"


def test_examples_have_local_evidence_and_valid_drafts():
    examples = json.loads((CHAT / "prompt_examples.json").read_text(encoding="utf-8"))
    assert len(examples) == 10
    assert len({e["id"] for e in examples}) == 10
    for example in examples:
        draft = AnswerDraft.model_validate(example["output"])
        ids = {s["sourceId"] for s in example["input"]["sources"]}
        assert ids and all(x.startswith("EX") for x in ids)
        assert set(draft.cited_source_ids) <= ids
        assert bool(draft.cited_source_ids) == (draft.decision == "ANSWERED")
        assert not any(x in draft.answer for x in ids)
        for location in example["provenance"]:
            assert (CHAT.parents[3] / location["path"]).is_file()
            assert location["pages"] and all(p > 0 for p in location["pages"])


def test_generate_keeps_examples_out_of_actual_request_and_preserves_usage(settings):
    captured = []
    expected = AnswerDraft(decision="ANSWERED", answer="감사실: 031-379-0111", cited_source_ids=["S1"])

    class Generator:
        def invoke(self, messages):
            captured.extend(messages)
            return {"parsed": expected, "raw": SimpleNamespace(usage_metadata={"input_tokens": 17})}

    models = Models(settings)
    models.settings = SimpleNamespace(api_key="test-key")
    models._answer = Generator()
    chunk = Chunk(1, 1, "감사실_담당 031-379-0111", "감사실", 2, 2,
                  "교내 전화번호", "https://www.hs.ac.kr/", "PHONE_DIRECTORY", 0, 1, 0)
    draft, metrics = models.generate("감사실 연락처 알려줘", Criteria(), [chunk])
    assert draft is expected and metrics["inputTokens"] == 17 and metrics["outputTokens"] is None
    assert len(captured) == 2 and captured[0].type == "system" and captured[1].type == "human"
    system = captured[0].content
    assert "EX02_S1" in system and "031-379-0691" in system
    assert "provenance" not in system and "docs/pdf/" not in system
    actual = json.loads(captured[1].content)
    assert actual["question"] == "감사실 연락처 알려줘"
    assert actual["sources"] == [dict(sourceId="S1", document="교내 전화번호", pageStart=2,
                                     pageEnd=2, heading="감사실", content="감사실_담당 031-379-0111")]
    assert "EX02_S1" not in captured[1].content and "031-379-0691" not in captured[1].content


def test_example_token_budget():
    examples = json.loads((CHAT / "prompt_examples.json").read_text(encoding="utf-8"))
    public = [{k: e[k] for k in ("id", "input", "output")} for e in examples]
    # Use the tokenizer already required by ingestion; model-specific accounting
    # is recorded in the evaluation report without adding a download to this test.
    assert len(tiktoken.get_encoding("cl100k_base").encode(json.dumps(public, ensure_ascii=False))) <= 6000


@pytest.mark.parametrize("example_id,fields", [
    ("F05", {"1학기 성적조회·이의신청 및 정정 기간": "6월 26일~6월 29일",
             "2학기 성적조회·이의신청 및 정정 기간": "12월 24일~12월 28일"}),
    ("F07", {"질병 예외": "4주 이상", "임신·출산·육아휴학": "예외", "군입대휴학": "예외",
             "일반휴학 신청 시점": "2학기"}),
    ("F08", {"단일전공 계열공통": "9학점", "단일전공 전공학점": "48학점", "단일전공 합계": "57학점",
             "다전공 제1전공 계열공통": "6학점", "다전공 제1전공 전공학점": "33학점",
             "다전공 제2전공 전공학점": "36학점", "총 졸업학점": "130학점"}),
    ("F09", {"신청 기간": "수강신청 기간", "신청 대상": "재학생", "신청 가능한 성적": "C+ 이하",
             "제출서류": "확인되지 않습니다"}),
])
def test_multi_item_examples_separate_fields_and_preserve_values(example_id, fields):
    examples = json.loads((CHAT / "prompt_examples.json").read_text(encoding="utf-8"))
    answer = next(e["output"]["answer"] for e in examples if e["id"] == example_id)
    lines = answer.splitlines()
    for label, value in fields.items():
        matching = [line for line in lines if line.startswith(f"• {label}:")]
        assert len(matching) == 1, label
        assert value in matching[0]
        assert sum(f"{other}:" in matching[0] for other in fields) == 1
    if example_id == "F07":
        assert "종합병원 진단서" in answer and "심의" in answer


def test_single_fact_examples_remain_short_without_forced_lists():
    examples = json.loads((CHAT / "prompt_examples.json").read_text(encoding="utf-8"))
    location = next(e["output"]["answer"] for e in examples if e["id"] == "F04")
    assert location == "학생복지팀은 경삼관 2층에 있습니다."


def test_component_question_example_keeps_documented_overall_total_without_explicit_total_request():
    examples = json.loads((CHAT / "prompt_examples.json").read_text(encoding="utf-8"))
    example = next(e for e in examples if e["id"] == "F08")
    assert "졸업학점" not in example["input"]["question"]
    assert "전공" in example["input"]["question"]
    assert "졸업학점 130학점" in example["input"]["sources"][0]["content"]
    assert example["output"]["answer"].splitlines()[-1] == "• 총 졸업학점: 130학점"
