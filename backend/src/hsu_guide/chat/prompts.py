import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def build_system_prompt() -> str:
    rules = (ROOT / "system_prompt.txt").read_text(encoding="utf-8").strip()
    examples = json.loads((ROOT / "prompt_examples.json").read_text(encoding="utf-8"))
    public = [{key: example[key] for key in ("id", "input", "output")} for example in examples]
    return rules + "\n\n" + (
        "<answer_format_examples>\n"
        "다음 예시는 문체와 배치를 보여 주는 입력·출력 쌍입니다. 현재 질문의 근거가 아닙니다.\n"
        "각 input의 sources와 output의 인용은 그 예시 안에서만 유효합니다.\n"
        "실제 답변의 사실·번호·날짜·학점·URL·인용은 마지막 실제 user message의 sources만 사용하세요.\n"
        "예시의 EX로 시작하는 sourceId를 실제 답변에 인용하거나, 예시 정보로 부족한 근거를 채우지 마세요.\n"
        "내용 유형이 맞는 예시의 배치를 따르되, 자료에 없는 항목은 만들지 마세요.\n"
        + json.dumps(public, ensure_ascii=False, separators=(",", ":"))
        + "\n</answer_format_examples>\n"
        + "최종 답변 배치: 독립 항목이 2개 이상이면 각 항목을 반드시 별도 목록 줄로 표시하세요. "
        "여러 수치·기준을 한 문단으로 합치지 마세요. 단일 사실은 짧은 문장으로 답하고, "
        "조건·예외와 시작일~종료일의 관계는 유지하세요."
    )


SYSTEM = build_system_prompt()
