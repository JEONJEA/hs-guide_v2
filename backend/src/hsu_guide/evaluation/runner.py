from datetime import datetime, timezone
import hashlib
import json
import re
from time import perf_counter
import yaml
from hsu_guide.api.errors import ApiError
from hsu_guide.api.models import ChatRequest, Filters, Clarification
from hsu_guide.config.settings import Settings
from hsu_guide.services import build_services
from hsu_guide.retrieval.rules import clarification_for


def source_pattern(pattern):
    # PDF engines differ in inter-character spacing. Keep regex syntax and explicit
    # whitespace expressions intact; only literal whitespace outside [] is optional.
    output, escaped, in_class = [], False, False
    for char in pattern:
        if escaped:
            output.append(char)
            escaped = False
        elif char == "\\":
            output.append(char)
            escaped = True
        elif char == "[":
            output.append(char)
            in_class = True
        elif char == "]":
            output.append(char)
            in_class = False
        elif char.isspace() and not in_class:
            output.append(r"\s*")
        else:
            output.append(char)
    return "".join(output)


def expected_source(chunk, source, text=True):
    if chunk.document_title != source["document"] or not any(
        chunk.page_start <= p <= chunk.page_end for p in source.get("pages", [])
    ):
        return False
    if text:
        for field, actual in [("headingPattern", chunk.heading), ("contentPattern", chunk.content)]:
            if source.get(field) and (
                actual is None or not re.search(source_pattern(source[field]), actual, re.S)
            ):
                return False
    return True


def fact_matches(answer, fact):
    if any(re.search(p, answer) for p in fact.get("forbiddenPatterns", [])):
        return False
    numeric = r"(?<![\d.])" + re.escape(str(fact["value"])) + r"\s*" + re.escape(fact["unit"])
    denied = numeric + r"\s*(?:은|는|이|가)?\s*(?:아니|아닙|아님)"
    for sentence in re.split(r"[。!?\n]|(?<!\d)\.(?!\d)", answer):
        if (
            re.search(numeric, sentence)
            and not re.search(denied, sentence)
            and all(
                not fact.get(k) or re.search(fact[k], sentence)
                for k in ("subjectPattern", "attributePattern", "scopePattern")
            )
        ):
            return True
    return False


def turns(case):
    return case.get("followUpAnswers") or ([case["followUpAnswer"]] if case.get("followUpAnswer") else [])


def criteria_match(criteria, expected):
    if criteria is None:
        return False
    actual = criteria.model_dump(mode="json", by_alias=True)
    return all(
        actual.get(k) == expected.get(k, [] if k == "documentTypes" else None)
        for k in ("department", "admissionYear", "academicYear", "documentTypes")
    )


def prepare_retrieval(case, chat):
    """Resolve the same filters and clarification turns as the existing runner."""
    req = ChatRequest(question=case["question"], filters=Filters.model_validate(case.get("filters") or {}))
    criteria, question, original = chat.prepared(req)
    missing = clarification_for(original, criteria)
    for turn in turns(case):
        if not missing:
            break
        req = ChatRequest(
            question=turn,
            clarification=Clarification(
                original_question=original,
                missing_fields=missing[1],
                resolved_filters=Filters.model_validate(criteria.model_dump()),
            ),
        )
        criteria, question, original = chat.prepared(req)
        missing = clarification_for(original, criteria)
    return criteria, question, missing


def retrieval_metrics(chunks, expected):
    """Ground truth is evidence groups, never configuration-specific chunk IDs."""
    if not expected:
        return {"firstRelevantRank": None, "hitAtK": None, "recallAtK": None, "mrrAtK": None}
    ranks = [i + 1 for i, c in enumerate(chunks) if any(expected_source(c, s) for s in expected)]
    groups = {s.get("group") or f"source:{i}" for i, s in enumerate(expected)}
    covered = {
        s.get("group") or f"source:{i}"
        for i, s in enumerate(expected)
        if any(expected_source(c, s) for c in chunks)
    }
    return {
        "firstRelevantRank": ranks[0] if ranks else None,
        "hitAtK": float(bool(ranks)),
        "recallAtK": len(covered) / len(groups),
        "mrrAtK": 1 / ranks[0] if ranks else 0.0,
    }


def evaluate_chunk_grid(*args, **kwargs):
    from hsu_guide.evaluation.chunk_experiment import run_experiment

    return run_experiment(*args, **kwargs)


def evaluate(dataset, mode, output):
    settings = Settings.load()
    services = build_services(settings)
    cases = yaml.safe_load(dataset.read_text(encoding="utf-8-sig"))["cases"]
    results = []
    if mode != "rules":
        services.db.open()
    try:
        locations = (
            {
                (r["title"], r["page_start"], r["page_end"], r["source_url"])
                for r in services.db.query(
                    "SELECT d.title,d.source_url,c.page_start,c.page_end FROM documents d JOIN document_chunks c ON c.document_id=d.id WHERE d.status='READY'"
                )
            }
            if mode != "rules"
            else set()
        )
        for case in cases:
            started = perf_counter()
            result = {
                "id": case["id"],
                "question": case["question"],
                "expectedStatus": case["expectedStatus"],
            }
            try:
                req = ChatRequest(
                    question=case["question"], filters=Filters.model_validate(case.get("filters") or {})
                )
                response = None
                chunks = []
                state = {}
                if mode == "full":
                    state = services.chat.graph.invoke({"request": req})
                    response = state["response"]
                    for turn in turns(case):
                        if response.status != "NEEDS_CLARIFICATION":
                            break
                        req = ChatRequest(question=turn, clarification=response.clarification)
                        state = services.chat.graph.invoke({"request": req})
                        response = state["response"]
                    criteria = state.get("criteria")
                    chunks = state.get("chunks", [])
                    result["status"] = response.status
                    result["response"] = response.model_dump(mode="json", by_alias=True)
                    result["metrics"] = state.get("metrics", {})
                else:
                    criteria, question, missing = prepare_retrieval(case, services.chat)
                    if mode == "retrieval":
                        chunks = services.search.search(
                            question, criteria, services.models.embed_query(question)
                        )
                    result["status"] = (
                        "NEEDS_CLARIFICATION" if missing else "UNASSESSED" if mode == "rules" else "RETRIEVED"
                    )
                result["criteria"] = criteria.model_dump(mode="json", by_alias=True) if criteria else None
                if "expectedCriteria" in case:
                    result["criteriaCorrect"] = criteria_match(criteria, case["expectedCriteria"])
                expected = case.get("expectedSources") or []
                result["retrieved"] = [
                    {
                        "document": c.document_title,
                        "pageStart": c.page_start,
                        "pageEnd": c.page_end,
                        "heading": c.heading,
                        "content": c.content,
                        "score": c.score,
                        "chunkId": c.chunk_id,
                    }
                    for c in chunks
                ]
                if expected and mode != "rules":
                    result.update(retrieval_metrics(chunks, expected))
                if response:
                    result["statusCorrect"] = response.status in [
                        case["expectedStatus"],
                        *case.get("alsoAcceptable", []),
                    ]
                    answer = re.sub(r"\s+", "", response.answer)
                    result["missingKeywords"] = [
                        str(k)
                        for k in (case.get("expectedKeywords", []) if response.status == "ANSWERED" else [])
                        if re.sub(r"\s+", "", str(k)) not in answer
                    ]
                    result["forbiddenPhrases"] = [
                        p for p in case.get("forbiddenPhrases", []) if re.sub(r"\s+", "", p) in answer
                    ]
                    result["forbiddenPatterns"] = [
                        p
                        for p in case.get("forbiddenAnswerPatterns", [])
                        if re.search(p, response.answer, re.M)
                    ]
                    result["failedFacts"] = [
                        f["label"]
                        for f in (case.get("expectedFacts", []) if response.status == "ANSWERED" else [])
                        if not fact_matches(response.answer, f)
                    ]
                    result["citationsValid"] = all(
                        (s.document, s.page_start, s.page_end, s.source_url) in locations
                        for s in response.sources
                    )
                    if expected:
                        result["sourcePrecision"] = (
                            sum(
                                any(
                                    s.document == e["document"]
                                    and any(s.page_start <= p <= s.page_end for p in e["pages"])
                                    for e in expected
                                )
                                for s in response.sources
                            )
                            / len(response.sources)
                            if response.sources
                            else 0
                        )
            except ApiError as error:
                result["status"] = "FILTER_CONFLICT" if error.code == "QUERY_FILTER_CONFLICT" else "ERROR"
                result["errorCode"] = error.code
                if error.code == "QUERY_FILTER_CONFLICT":
                    result["criteriaCorrect"] = case["expectedStatus"] == "FILTER_CONFLICT"
                    result["statusCorrect"] = case["expectedStatus"] == "FILTER_CONFLICT"
            except Exception as error:
                result["status"] = "ERROR"
                result["errorClass"] = type(error).__name__
            result["millis"] = round((perf_counter() - started) * 1000)
            result["passed"] = (
                result.get("criteriaCorrect", True)
                and result.get("statusCorrect", True)
                and not any(
                    result.get(k)
                    for k in ("missingKeywords", "forbiddenPhrases", "forbiddenPatterns", "failedFacts")
                )
                and result.get("citationsValid", True)
                and result["status"] != "ERROR"
            )
            if mode == "retrieval" and case["expectedStatus"] == "ANSWERED" and case.get("expectedSources"):
                result["passed"] = result["passed"] and result.get("recallAtK", 0) == 1
            results.append(result)
            print(
                f"[{len(results):3}/{len(cases)}] {case['id']}: {result['status']} {'PASS' if result['passed'] else 'FAIL'}",
                flush=True,
            )
    finally:
        if mode != "rules":
            services.db.close()

    def average(key):
        values = [r[key] for r in results if r.get(key) is not None]
        return sum(values) / len(values) if values else None

    summary = {
        "caseCount": len(results),
        "passedCount": sum(r["passed"] for r in results),
        "errorCount": sum(r["status"] == "ERROR" for r in results),
        "criteriaAccuracy": average("criteriaCorrect"),
        "statusAccuracy": average("statusCorrect"),
        "recallAtK": average("recallAtK"),
        "citationValidity": average("citationsValid"),
        "factPassedCount": sum(not r.get("failedFacts") for r in results if "failedFacts" in r),
    }
    report = {
        "createdAt": datetime.now(timezone.utc).isoformat(),
        "dataset": dataset.name,
        "datasetSha256": hashlib.sha256(dataset.read_bytes()).hexdigest(),
        "mode": mode,
        "configuration": dict(
            chatModel=settings.chat_model,
            embeddingModel=settings.embedding_model,
            dimensions=settings.dimensions,
            topK=settings.top_k,
            minScore=settings.min_score,
            maxTokens=settings.max_tokens,
            overlapTokens=settings.overlap_tokens,
        ),
        "summary": summary,
        "cases": results,
    }
    output.mkdir(parents=True, exist_ok=True)
    filename = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + dataset.stem + "-" + mode
    (output / (filename + ".json")).write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# HSU Guide v2 evaluation",
        "",
        f"Dataset: {dataset.name}; mode: {mode}",
        "",
        f"Passed: {summary['passedCount']}/{summary['caseCount']}; errors: {summary['errorCount']}",
        "",
        "| Case | Status | Passed |",
        "|---|---|---|",
    ]
    lines += [f"| {r['id']} | {r['status']} | {r['passed']} |" for r in results]
    (output / (filename + ".md")).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(summary))
    return report
