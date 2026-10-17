"""Grade saved answers only. This script never invokes a model or embeddings."""

import argparse
import json
from pathlib import Path

from hsu_guide.evaluation.layout import atomic_item_check


CASES = {
    "user-reported/reported-software-23-major-credits": [
        {"label": "single-common", "patterns": [r"단일\s*전공", r"계열\s*공통", r"(?<![\d.])36\s*학점"]},
        {"label": "single-major", "patterns": [r"단일\s*전공", r"전공", r"(?<![\d.])24\s*학점"]},
        {"label": "single-total", "patterns": [r"단일\s*전공", r"합계|총", r"(?<![\d.])60\s*학점"]},
        {"label": "multi-first-common", "patterns": [r"다전공|복수전공", r"제?\s*1\s*전공", r"계열\s*공통", r"(?<![\d.])15\s*학점"]},
        {"label": "multi-first-major", "patterns": [r"다전공|복수전공", r"제?\s*1\s*전공", r"(?<![\d.])24\s*학점"]},
        {"label": "multi-second", "patterns": [r"다전공|복수전공", r"제?\s*2\s*전공", r"(?<![\d.])36\s*학점"]},
        {"label": "graduation", "patterns": [r"졸업", r"(?<![\d.])130\s*학점"]},
    ],
    "hsu-rag-context-regression/context-practical-time-and-venue": [
        {"label": "exam-date", "patterns": [r"(?<![\d.])(?:1월\s*9일|2026[./-]\s*0?1[./-]\s*0?9(?!\d))"]},
        {"label": "exam-place", "patterns": [r"한울관"]},
    ],
    "hsu-rag-answer-format/format-retake-combined": [
        {"label": "grade-limit", "patterns": [r"A0"]},
        {"label": "repeat-limit", "patterns": [r"^(?!.*(?:예외|제외|적용되지)).*(?<![\d.])2\s*회", r"횟수|제한|초과|최대|재수강"]},
        {"label": "repeat-exception", "patterns": [r"필수\s*과목", r"예외|제외|적용되지"]},
    ],
}


def main(path):
    report = json.loads(path.read_text(encoding="utf-8"))
    results = []
    for case in report["cases"]:
        if case["key"] not in CASES or "liveResponse" not in case:
            continue
        check = atomic_item_check(case["liveResponse"]["answer"], CASES[case["key"]])
        results.append(dict(key=case["key"], answer=case["liveResponse"]["answer"],
                            factualChecksPassed=case["liveChecks"]["passed"], layout=check,
                            passed=case["liveChecks"]["passed"] and check["passed"]))
    out = dict(apiCalls=0, total=len(results), passed=sum(r["passed"] for r in results), cases=results)
    path.with_name("atomic-layout.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "cases"}))
    return len(results) == len(CASES) and all(r["passed"] for r in results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    raise SystemExit(0 if main(args.path) else 1)
