from hsu_guide.evaluation.layout import atomic_item_check
from pathlib import Path
import runpy
import pytest


def test_paragraph_with_correct_facts_does_not_pass_as_atomic_layout():
    items = [{"label": "amount", "patterns": ["금액", "100원"]},
             {"label": "period", "patterns": ["기간", "1월 1일~1월 3일"]}]
    check = atomic_item_check("금액은 100원이고 기간은 1월 1일~1월 3일입니다.", items)
    assert not check["passed"]


def test_two_fields_on_one_bullet_do_not_pass():
    items = [{"label": "amount", "patterns": ["금액", "100원"]},
             {"label": "period", "patterns": ["기간", "1월 1일~1월 3일"]}]
    check = atomic_item_check("• 금액: 100원, 기간: 1월 1일~1월 3일", items)
    assert not check["passed"] and check["mergedItems"]


def test_separate_fields_preserve_date_range_and_condition():
    items = [{"label": "amount", "patterns": ["금액", "100원"]},
             {"label": "period", "patterns": ["기간", "1월 1일~1월 3일"]}]
    check = atomic_item_check("안내입니다.\n\n• 금액: 100원(재학생 기준)\n• 기간: 1월 1일~1월 3일", items)
    assert check["passed"]


@pytest.mark.parametrize("key,answer", [
    ("hsu-rag-answer-format/format-retake-combined",
     "• 재수강 최고 성적: A0\n• 동일과목 재수강 횟수 제한: 12회\n• 필수과목: 횟수 제한의 예외"),
    ("user-reported/reported-software-23-major-credits",
     "• 단일전공 계열공통: 136학점\n• 단일전공 전공학점: 124학점\n• 단일전공 합계: 160학점\n"
     "• 다전공 제1전공 계열공통: 115학점\n• 다전공 제1전공 전공학점: 124학점\n"
     "• 다전공 제2전공 전공학점: 136학점\n• 총 졸업학점: 1130학점"),
    ("hsu-rag-context-regression/context-practical-time-and-venue",
     "• 날짜: 2026.1.99\n• 장소: 한울관"),
])
def test_live_probe_checks_reject_numeric_substrings(key, answer):
    specs = runpy.run_path(str(Path(__file__).parents[1] / "evaluation/check_atomic_answers.py"))["CASES"]
    assert not atomic_item_check(answer, specs[key])["passed"]
