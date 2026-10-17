"""Audit all datasets with cached query embeddings; generation is explicitly capped."""

import argparse
from contextlib import redirect_stdout
from datetime import datetime, timezone
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import re
from unittest.mock import patch

import yaml

from hsu_guide.api.errors import ApiError
from hsu_guide.api.models import ChatRequest, Filters
from hsu_guide.config.settings import PROJECT_ROOT, Settings
from hsu_guide.evaluation.chunk_experiment import connect, public_fingerprint
from hsu_guide.evaluation.runner import (
    criteria_match, fact_matches, retrieval_metrics, turns,
)
from hsu_guide.retrieval.store import SearchStore
from hsu_guide.services import build_services


USER_CASE = dict(
    id="reported-software-23-major-credits", category="USER_REPORTED",
    question="소프트웨어 23학번 전공\n이수학점 알려줘", expectedStatus="ANSWERED",
    expectedCriteria=dict(department="AI·SW계열", admissionYear=2023,
                          documentTypes=["GRADUATION_REQUIREMENTS"]),
    expectedSources=[dict(document="계열·전공별 최소 전공 이수학점 현황(2023~2025학번)",
                          pages=[1], contentPattern=r"소프트웨어[\s\S]*24\s+60")],
    expectedKeywords=["24", "60"],
    expectedFacts=[
        dict(label="전공학점 24", attributePattern="전공", value="24", unit="학점"),
        dict(label="계열공통 36", attributePattern=r"계열\s*공통", value="36", unit="학점"),
        dict(label="단일전공 합계 60", attributePattern=r"단일\s*전공|합계|총", value="60", unit="학점"),
    ],
)


def save(path, value):
    pending = path.with_suffix(path.suffix + ".tmp")
    pending.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    pending.replace(path)


def prepare(case, chat):
    request = ChatRequest(question=case["question"], filters=Filters.model_validate(case.get("filters") or {}))
    for index in range(len(turns(case)) + 1):
        state = {"request": request}
        for node in (chat.link, chat.attendance_node, chat.prepare):
            state.update(node(state))
            if state.get("response"):
                break
        response = state.get("response")
        if response is None or response.status != "NEEDS_CLARIFICATION" or index == len(turns(case)):
            return state
        request = ChatRequest(question=turns(case)[index], clarification=response.clarification)
    raise AssertionError("Unreachable")


def chunks_json(chunks):
    return [dict(id=c.chunk_id, document=c.document_title, page=c.page_start, heading=c.heading,
                 content=c.content, score=c.score) for c in chunks]


def answer_checks(response, case, locations):
    answer = re.sub(r"\s+", "", response.answer)
    checks = dict(
        statusCorrect=response.status in [case["expectedStatus"], *case.get("alsoAcceptable", [])],
        missingKeywords=[str(k) for k in case.get("expectedKeywords", [])
                         if re.sub(r"\s+", "", str(k)) not in answer],
        forbiddenPhrases=[p for p in case.get("forbiddenPhrases", []) if re.sub(r"\s+", "", p) in answer],
        forbiddenPatterns=[p for p in case.get("forbiddenAnswerPatterns", []) if re.search(p, response.answer, re.M)],
        failedFacts=[f["label"] for f in case.get("expectedFacts", []) if not fact_matches(response.answer, f)],
        citationsValid=all((s.document, s.page_start, s.page_end, s.source_url) in locations for s in response.sources),
        expectedSourceCited=(
            any(s.document == expected["document"] and
                any(s.page_start <= p <= s.page_end for p in expected["pages"])
                for s in response.sources for expected in case.get("expectedSources", []))
            if response.status == "ANSWERED" and case.get("expectedSources") else None
        ),
    )
    checks["passed"] = (checks["statusCorrect"] and checks["citationsValid"] and
                        checks["expectedSourceCited"] is not False and
                        not any(checks[k] for k in ("missingKeywords", "forbiddenPhrases", "forbiddenPatterns", "failedFacts")))
    return checks


def run(output, cache_path, generate_keys, cap, preflight_only=False, require_cache=False, baseline_path=None):
    if len(generate_keys) > cap or cap > 5:
        raise ValueError("Generation budget exceeds the user's five-question cap")
    output.mkdir(parents=True, exist_ok=True)
    if generate_keys and not preflight_only and ((output / "results.json").exists() or (output / "progress.json").exists()):
        raise ValueError("This output already contains an audit; refusing to repeat paid generations")
    settings = Settings.load()
    services = build_services(settings)
    services.db.open()
    cases, states, results = [], {}, []
    datasets = []
    paths = sorted((PROJECT_ROOT / "backend/evaluation/datasets").glob("*.yaml"))
    for path in paths:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8-sig"))["cases"]
        datasets.append(dict(file=path.name, sha256=sha256(path.read_bytes()).hexdigest(), count=len(loaded)))
        cases.extend(c | {"key": path.stem + "/" + c["id"]} for c in loaded)
    cases.append(USER_CASE | {"key": "user-reported/" + USER_CASE["id"]})
    if not set(generate_keys) <= {c["key"] for c in cases}:
        raise ValueError("Unknown generation case key")
    generation_count = 0
    baseline_results = ({c["key"]: c for c in json.loads(baseline_path.read_text(encoding="utf-8"))["cases"]}
                        if baseline_path else {})
    try:
        with connect(settings) as conn:
            before = public_fingerprint(conn)
        locations = {(r["title"], r["page_start"], r["page_end"], r["source_url"]) for r in services.db.query(
            "SELECT d.title,d.source_url,c.page_start,c.page_end FROM documents d JOIN document_chunks c ON c.document_id=d.id WHERE d.status='READY'"
        )}
        for case in cases:
            result = dict(key=case["key"], question=case["question"], expectedStatus=case["expectedStatus"])
            try:
                state = prepare(case, services.chat)
                states[case["key"]] = state
                criteria = state.get("criteria")
                result["criteria"] = criteria.model_dump(mode="json", by_alias=True) if criteria else None
                result["criteriaCorrect"] = criteria_match(criteria, case["expectedCriteria"]) if "expectedCriteria" in case else None
                if state.get("response"):
                    response = state["response"]
                    result.update(localResponse=response.model_dump(mode="json", by_alias=True),
                                  localChecks=answer_checks(response, case, locations))
                else:
                    result["embeddingQuestion"] = state["question"]
            except ApiError as error:
                status = "FILTER_CONFLICT" if error.code == "QUERY_FILTER_CONFLICT" else "ERROR"
                result.update(localStatus=status, localPassed=status == case["expectedStatus"], errorCode=error.code)
            results.append(result)

        namespace = dict(model=settings.embedding_model, dimensions=settings.dimensions)
        cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else namespace | {"vectors": {}}
        if any(cache.get(k) != v for k, v in namespace.items()):
            raise ValueError("Embedding cache model/dimension mismatch")
        questions = list(dict.fromkeys(r["embeddingQuestion"] for r in results if "embeddingQuestion" in r))
        missing = [q for q in questions if q not in cache["vectors"]]
        print(json.dumps(dict(total=len(cases), uniqueQueries=len(questions), embeddingTextsToSend=len(missing),
                              generationCap=cap, generationSelections=generate_keys)), flush=True)
        if preflight_only:
            save(output / "audit-preflight.json", dict(cases=results, uniqueQueries=len(questions),
                                                      embeddingTextsToSend=len(missing), apiCalls=0))
            return
        if missing:
            if require_cache:
                raise ValueError(f"Refusing API call: {len(missing)} questions missing from required cache")
            # One batch, no automatic retries; cache survives future audits.
            vectors = services.models.embeddings().embed_documents(missing)
            if len(vectors) != len(missing) or any(len(v) != settings.dimensions for v in vectors):
                raise ValueError("Unexpected embedding shape")
            cache["vectors"].update(zip(missing, vectors))
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            save(cache_path, cache)
        save(output / "case-labels.json", dict(datasets=datasets, userReportedCase=USER_CASE))
        for case, result in zip(cases, results):
            if "embeddingQuestion" not in result:
                continue
            state = states[case["key"]]
            vector = cache["vectors"][state["question"]]
            with redirect_stdout(StringIO()):
                chunks = services.search.search(state["question"], state["criteria"], vector)
                # Optional cosine-only comparison; paid query vectors are reused.
                with patch("hsu_guide.retrieval.store.contact_terms", return_value=[]), patch(
                    "hsu_guide.retrieval.store.select_evidence", return_value=[]
                ):
                    baseline = SearchStore(services.db, settings, services.search.departments).search(
                        state["question"], state["criteria"], vector)
            expected = case.get("expectedSources") or []
            metrics = retrieval_metrics(chunks, expected)
            old_metrics = retrieval_metrics(baseline, expected)
            if case["key"] in baseline_results:
                old_metrics = baseline_results[case["key"]].get("retrieval", old_metrics)
            assessed = case["expectedStatus"] == "ANSWERED" and bool(expected)
            result.update(retrieved=chunks_json(chunks),
                          baselineRetrieved=(baseline_results[case["key"]].get("retrieved", [])
                                             if case["key"] in baseline_results else chunks_json(baseline)),
                          retrieval=metrics, baselineRetrieval=old_metrics,
                          retrievalAssessed=assessed,
                          retrievalPassed=metrics["recallAtK"] == 1 if assessed else None,
                          baselineRetrievalPassed=old_metrics["recallAtK"] == 1 if assessed else None)
            if case["key"] in generate_keys:
                state["chunks"] = chunks
                state["metrics"] = {}
                try:
                    if chunks:
                        if generation_count >= cap:
                            raise ValueError("Generation cap reached")
                        generation_count += 1
                        result["generationAttempted"] = True
                        save(output / "progress.json", dict(cases=results, attemptedGenerationCalls=generation_count))
                        state.update(services.chat.generate(state))
                        state.update(services.chat.validate(state))
                    else:
                        state["response"] = services.chat.insufficient(0)
                    state.update(services.chat.finalize(state))
                    result.update(liveResponse=state["response"].model_dump(mode="json", by_alias=True),
                                  liveChecks=answer_checks(state["response"], case, locations),
                                  liveMetrics=state.get("metrics", {}))
                except ApiError as error:
                    result.update(liveError=error.code, liveChecks=dict(passed=False))
            save(output / "progress.json", dict(cases=results, attemptedGenerationCalls=generation_count))
            print(f"{case['key']}: retrieval={result['retrievalPassed']} baseline={result['baselineRetrievalPassed']}"
                  f" live={result.get('liveChecks', {}).get('passed', 'NOT_RUN')}", flush=True)
        with connect(settings) as conn:
            after = public_fingerprint(conn)
        assessed = [r for r in results if r.get("retrievalAssessed")]
        live = [r for r in results if "liveChecks" in r]
        summary = dict(total=len(results), legacyCount=102, answerFormatCount=24, userReportedCount=1,
                       criteriaAssessed=sum(r.get("criteriaCorrect") is not None for r in results),
                       criteriaFailures=[r["key"] for r in results if r.get("criteriaCorrect") is False],
                       retrievalAssessed=len(assessed), retrievalPassed=sum(r["retrievalPassed"] for r in assessed),
                       baselineRetrievalPassed=sum(r["baselineRetrievalPassed"] for r in assessed),
                       retrievalRegressions=[r["key"] for r in assessed if r["baselineRetrievalPassed"] and not r["retrievalPassed"]],
                       retrievalImprovements=[r["key"] for r in assessed if not r["baselineRetrievalPassed"] and r["retrievalPassed"]],
                       retrievalFailures=[r["key"] for r in assessed if not r["retrievalPassed"]],
                       uniqueQueries=len(questions), embeddingTextsSent=len(missing),
                       attemptedGenerationCalls=generation_count, liveAssessed=len(live),
                       livePassed=sum(r["liveChecks"]["passed"] for r in live),
                       usageRecordedRuns=sum(r.get("liveMetrics", {}).get("inputTokens") is not None for r in live),
                       generationInputTokens=sum(r.get("liveMetrics", {}).get("inputTokens") or 0 for r in live),
                       generationOutputTokens=sum(r.get("liveMetrics", {}).get("outputTokens") or 0 for r in live),
                       publicDatabaseUnchanged=before == after)
        report = dict(timestamp=datetime.now(timezone.utc).isoformat(), datasets=datasets,
                      configuration=dict(chatModel=settings.chat_model, **namespace, topK=settings.top_k,
                                         minScore=settings.min_score, maxTokens=settings.max_tokens,
                                         overlapTokens=settings.overlap_tokens),
                      comparison=(f"Current versus saved pre-change results: {baseline_path}" if baseline_path else
                                  "Current versus cosine-only; same corpus/vector/criteria."),
                      queryCacheSha256=sha256(cache_path.read_bytes()).hexdigest(), before=before, after=after,
                      summary=summary, cases=results)
        save(output / "results.json", report)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    finally:
        services.db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=PROJECT_ROOT / "ops/runtime/regression-query-embeddings.json")
    parser.add_argument("--generate", action="append", default=[])
    parser.add_argument("--generation-cap", type=int, default=0)
    parser.add_argument("--preflight-only", action="store_true")
    parser.add_argument("--require-cache", action="store_true")
    parser.add_argument("--baseline-results", type=Path)
    args = parser.parse_args()
    run(args.output, args.cache, args.generate, args.generation_cap, args.preflight_only,
        args.require_cache, args.baseline_results)
