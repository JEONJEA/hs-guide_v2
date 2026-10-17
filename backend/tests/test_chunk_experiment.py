from types import SimpleNamespace

import pytest

from hsu_guide.config.settings import BACKEND_ROOT
from hsu_guide.evaluation.chunk_experiment import (
    audit_cases, load_cases, recommend, summarize,
)
from hsu_guide.evaluation.runner import expected_source, retrieval_metrics


def chunk(id, page, text):
    return SimpleNamespace(chunk_id=id, document_title="Guide", page_start=page, page_end=page,
                           heading="Leave", content=text)


def test_relevance_uses_evidence_groups_and_ignores_chunk_ids():
    sources = [{"document": "Guide", "pages": [1], "contentPattern": "4 weeks", "group": "leave"},
               {"document": "Guide", "pages": [2], "contentPattern": "4 weeks", "group": "leave"},
               {"document": "Guide", "pages": [3], "contentPattern": "approval", "group": "approval"}]
    chunks = [chunk(20, 1, "unrelated"), chunk(9001, 2, "4weeks"), chunk(300, 2, "4 weeks")]
    metrics = retrieval_metrics(chunks, sources)
    assert metrics == {"firstRelevantRank": 2, "hitAtK": 1.0, "recallAtK": 0.5, "mrrAtK": 0.5}
    assert retrieval_metrics([chunk(99999, 3, "approval")], sources)["recallAtK"] == 0.5
    assert not expected_source(chunk(1, 4, "4weeks"), sources[0])
    assert retrieval_metrics([], sources)["mrrAtK"] == 0.0
    assert retrieval_metrics([], [])["hitAtK"] is None


def test_all_102_original_cases_are_audited_without_changing_labels():
    cases, datasets = load_cases(BACKEND_ROOT / "evaluation/datasets")
    originals = {
        "hsu-rag-answer-presentation.yaml", "hsu-rag-context-holdout.yaml",
        "hsu-rag-context-regression.yaml", "hsu-rag-eval.yaml", "hsu-rag-holdout.yaml",
        "hsu-rag-phone-directory.yaml", "hsu-rag-policy-start-year.yaml", "hsu-rag-table-regression.yaml",
    }
    assert originals <= {d["file"] for d in datasets}
    cases = [c for c in cases if c["dataset"] in originals]
    audit = audit_cases(cases)
    assert audit["caseCount"] == 102
    assert audit["relevanceCaseCount"] == 92
    assert len(audit["excludedFromRelevance"]) == 10
    assert len(audit["pageOnlySources"]) == 76
    assert len({c["caseKey"] for c in cases}) == 102


def test_invalid_labels_fail_before_any_embedding():
    with pytest.raises(ValueError, match="no evidence"):
        audit_cases([{"caseKey": "bad", "expectedStatus": "ANSWERED"}])
    with pytest.raises(ValueError, match="location"):
        audit_cases([{"caseKey": "bad", "expectedStatus": "ANSWERED",
                      "expectedSources": [{"document": "Guide", "pages": [0]}]}])


def test_metrics_denominator_excludes_unlabeled_but_counts_misses():
    results = [dict(caseKey="hit", criteriaCorrect=True, queryEmbeddingMillis=100, searchMillis=2,
                    searchMillisSamples=[1, 3], responseMillis=102,
                    **retrieval_metrics([chunk(10, 1, "evidence")], [{"document": "Guide", "pages": [1]}])),
               dict(caseKey="miss", criteriaCorrect=True, queryEmbeddingMillis=200, searchMillis=4,
                    searchMillisSamples=[3, 5], responseMillis=204,
                    **retrieval_metrics([], [{"document": "Guide", "pages": [1]}])),
               dict(caseKey="unlabeled", criteriaCorrect=True, searchMillis=None,
                    **retrieval_metrics([], []))]
    summary = summarize(results, 200, 10, 5, 123, ["miss"])
    assert summary["caseCount"] == 3
    assert summary["relevanceCaseCount"] == 2
    assert summary["hitAtK"] == summary["recallAtK"] == summary["mrrAtK"] == 0.5
    assert summary["patternHitAtK"] == 0.0
    assert summary["meanSearchMillis"] == 3
    assert summary["meanResponseMillis"] == 153


def test_recommendation_holds_k_fixed_and_does_not_reward_timing_noise():
    base = dict(chunkSize=200, overlapPercent=0, topK=5, recallAtK=1.0, hitAtK=1.0,
                mrrAtK=0.9, meanSearchMillis=2.0, chunkCount=100)
    rows = [base, base | {"chunkSize": 800, "chunkCount": 50, "meanSearchMillis": 2.5},
            base | {"topK": 10, "mrrAtK": 1.0},
            base | {"chunkSize": 400, "mrrAtK": 0.8, "meanSearchMillis": 0.1}]
    assert recommend(rows)["selected"]["chunkSize"] == 800


