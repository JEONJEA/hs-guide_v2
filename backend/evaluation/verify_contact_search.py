"""Read-only contact checks. Offline by default; --live sends exactly three chats."""

import argparse
from contextlib import redirect_stdout
from datetime import datetime, timezone
from hashlib import sha256
from io import StringIO
import json
import logging
from pathlib import Path
import re
from time import perf_counter

import httpx
import pdfplumber

from hsu_guide.api.models import ChatRequest
from hsu_guide.config.settings import PROJECT_ROOT, Settings
from hsu_guide.services import build_services


# Expected values are evaluation labels from the original PDF, never runtime rules.
CASES = [
    ("SW중심대학사업운영팀", 2, ["0691", "0692", "0693", "0694", "0695"], [
        "SW 중심대학 전화번호 알려줘", "SW중심대학 전화번호 알려줘",
        "sw 중심 대학 사업단 연락처 좀 알려주세요", "SW중심대학사업단의 전화번호가 뭐야?",
        "ＳＷ 중심 대학 사업단 전화 번호가 뭐예요?", "SW중심대학전화번호알려줘",
        "SW 중심대학 사업 운영 팀 전화번호 알려줘",
    ]),
    ("RISE사업단", 2, ["0225", "0226"], [
        "RISE 사업단 전화번호 알려줘", "rise사업단에 연락하려면?", "RISE 사업단 연락처 좀 알려주세요",
    ]),
    ("교양교육센터", 6, ["0732", "0733"], [
        "교양 교육 센터 연락처 알려줘", "교양교육센터의 전화번호가 뭐야?",
        "교양 교육 센터의 연락처가 어떻게 되나요?",
    ]),
    ("인권센터", 2, ["0807", "0825"], [
        "인권 센터 전화번호 알려줘", "인권센터 번호 좀 알려줄 수 있어?", "인권센터의 연락처 알려주세요",
    ]),
    ("학생복지팀_국가장학금", 6, ["0042"], [
        "학생 복지팀 국가 장학금 문의처 알려줘", "국가장학금 전화번호 알려줘",
        "학생복지팀의 국가장학금 연락처가 뭐예요?",
    ]),
    ("교무팀_수업", 3, ["0024", "0025"], [
        "교무팀 수강신청 문의 전화 알려주세요", "교무 팀 수업 연락처 알려줘", "교무팀의 수강신청 전화번호가 뭐야?",
    ]),
    ("학생복지팀_보건실", 6, ["0775"], [
        "보건실 전화번호 알려줘", "보건실은 어디에 있어요?", "보건실 건물 위치랑 실번호 알려줘",
        "보건실 몇 층에 있어요?", "보건실 찾아가려면?",
    ]),
    ("학생상담센터", 6, ["0769", "0770"], [
        "학생 상담 센터 연락처 알려줘", "학생상담센터의 전화번호가 뭐야?", "상담센터 번호 알려주세요",
    ]),
    ("감사실", 2, ["0111"], ["감사 실 전화번호 알려줘", "감사실 연락처가 어떻게 되나요?"]),
    ("생활관_담당", 6, ["0171", "0172"], ["생활관 전화번호 알려줘", "생활 관 연락처 좀 알려주세요"]),
]


def compact(value):
    return "".join(value.split())


def fingerprint(db):
    return db.query("""SELECT (SELECT count(*) FROM documents) AS documents,
        count(*) AS chunks, md5(string_agg(id::text || content || embedding::text, '' ORDER BY id)) AS hash
        FROM document_chunks""")[0]


def offline(output):
    # No embedding client is called. A fixed unrelated vector stresses lexical recovery.
    settings = Settings.load()
    services = build_services(settings)
    services.db.open()
    rows = []
    original = PROJECT_ROOT / "docs/pdf/교내 전화번호.pdf"
    logging.getLogger("pdfminer").setLevel(logging.ERROR)
    try:
        before = fingerprint(services.db)
        with pdfplumber.open(original) as pdf:
            for label, page, extensions, questions in CASES:
                numbers = {"031-379-" + extension for extension in extensions}
                text = compact(pdf.pages[page - 1].extract_text())
                assert all(number in text for number in numbers), (label, "PDF label mismatch")
                for question in questions:
                    criteria, query, _ = services.chat.prepared(ChatRequest(question=question))
                    started = perf_counter()
                    with redirect_stdout(StringIO()):
                        chunks = services.search.search(query, criteria, [1.0] + [0.0] * (settings.dimensions - 1))
                    selected = [c for c in chunks if c.document_type == "PHONE_DIRECTORY" and
                                compact(label) in compact(c.content)]
                    evidence = "\n".join(c.content for c in selected)
                    passed = bool(selected) and all(number in evidence for number in numbers)
                    rows.append(dict(question=question, label=label, passed=passed,
                                     expectedNumbers=sorted(numbers), physicalPage=page,
                                     matchingChunkIds=[c.chunk_id for c in selected],
                                     searchMillis=round((perf_counter() - started) * 1000, 2),
                                     chunks=[dict(id=c.chunk_id, heading=c.heading, content=c.content,
                                                  page=c.page_start, score=c.score) for c in chunks]))
        after = fingerprint(services.db)
        report = dict(timestamp=datetime.now(timezone.utc).isoformat(), mode="offline-fixed-vector",
                      apiCalls=0, chunking=dict(maxTokens=settings.max_tokens, overlap=settings.overlap_tokens),
                      pdfSha256=sha256(original.read_bytes()).hexdigest(), before=before, after=after,
                      unchanged=before == after, total=len(rows), passed=sum(r["passed"] for r in rows), cases=rows)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({k: report[k] for k in ("mode", "apiCalls", "total", "passed", "unchanged")}, ensure_ascii=False))
        return report["passed"] == report["total"] and report["unchanged"]
    finally:
        services.db.close()


def live(output):
    rows = []
    # Independent requests through the actual user-facing backend, no retries.
    with httpx.Client(timeout=90) as client:
        for label, page, extensions, questions in CASES[:3]:
            question = questions[0]
            response = client.post("http://127.0.0.1:8081/api/chat", json={"question": question})
            response.raise_for_status()
            body = response.json()
            numbers = {"031-379-" + extension for extension in extensions}
            answer = body["answer"]
            actual = set(re.findall(r"031-379-\d{4}", answer))
            has_source = any(s["document"] == "교내 전화번호" and s["pageStart"] <= page <= s["pageEnd"]
                             for s in body["sources"])
            format_ok = all(len(re.findall(r"031-379-\d{4}", line)) <= 1 for line in answer.splitlines())
            passed = body["status"] == "ANSWERED" and actual == numbers and has_source and format_ok
            rows.append(dict(question=question, label=label, expectedNumbers=sorted(numbers), passed=passed,
                             validSource=has_source, onePhonePerLine=format_ok,
                             traceId=response.headers.get("x-trace-id"), response=body))
            # Save each completed request immediately, even if a later one fails.
            output.write_text(json.dumps(dict(timestamp=datetime.now(timezone.utc).isoformat(),
                                             mode="live-server", completed=len(rows),
                                             passed=sum(r["passed"] for r in rows), cases=rows),
                                        ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(dict(mode="live-server", total=len(rows), passed=sum(r["passed"] for r in rows))))
    return all(r["passed"] for r in rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    raise SystemExit(0 if (live(args.output) if args.live else offline(args.output)) else 1)
