import builtins
from types import SimpleNamespace

import pytest

from hsu_guide.api.errors import ApiError
from hsu_guide.api.models import Criteria
from hsu_guide.chat.graph import ChatGraph
from hsu_guide.retrieval.store import METRICS, SearchStore


class SearchDatabase:
    def __init__(self, rows=(), metrics=("vector_cosine_ops",)):
        self.rows = rows
        self.metrics = metrics
        self.calls = []

    def query(self, sql, params=None):
        self.calls.append((sql, params))
        if sql == METRICS:
            return [{"metric": metric} for metric in self.metrics]
        return [row.copy() for row in self.rows]


def row(index, score, content="청크 첫 줄\n청크 둘째 줄"):
    return dict(
        chunk_id=100 + index, chunk_index=index, document_id=1,
        content=content, heading="안내", page_start=1, page_end=1,
        document_title="졸업 안내.pdf", source_url="https://www.hs.ac.kr/",
        document_type="GRADUATION_REQUIREMENTS",
        admission_year_from=2019, admission_year_to=2022,
        distance=1 - score, score=score,
    )


def test_retrieve_prints_actual_embedding_query_raw_chunks_and_flushes(settings, capsys, monkeypatch):
    db = SearchDatabase([row(i, 0.987654 - i / 10) for i in range(5)])
    search = SearchStore(db, settings, None)
    embedded = []
    flushes = []

    def embed_query(query):
        embedded.append(query)
        return [1.0] + [0.0] * (settings.dimensions - 1)

    def immediate_print(*args, **kwargs):
        flushes.append(kwargs.get("flush"))
        builtins.print(*args, **kwargs)

    monkeypatch.setattr("hsu_guide.retrieval.store.print", immediate_print, raising=False)
    graph = SimpleNamespace(models=SimpleNamespace(embed_query=embed_query), search=search)
    query = "컴공 졸업학점 알려줘\n21학번"
    result = ChatGraph.retrieve(graph, {"question": query, "criteria": Criteria()})
    output = capsys.readouterr().out
    assert embedded == [query]
    assert f"[RAG 검색]\n  query: {embedded[0]}\n  결과: 검색 5건\n" in output
    assert "  [1] score=0.9877 | source=졸업 안내.pdf | chunk=0\n" in output
    assert "  [5] score=0.5877 | source=졸업 안내.pdf | chunk=4\n" in output
    assert "      청크 첫 줄\n      청크 둘째 줄" in output
    assert "[표 숫자 열 구조]" not in output
    assert result["chunks"][0].content.startswith("[표 숫자 열 구조]")
    assert result["chunks"][0].chunk_index == 0
    assert flushes == [True]
    assert db.calls[0][0] == METRICS
    assert db.calls[1][1]["topK"] == 5


def test_empty_results_are_printed(settings, capsys):
    search = SearchStore(SearchDatabase(), settings, None)
    assert search.search("휴학 안내", Criteria(), [1.0] * settings.dimensions) == []
    assert capsys.readouterr().out == "[RAG 검색]\n  query: 휴학 안내\n  결과: 검색 0건\n"


@pytest.mark.parametrize("metrics", [
    ("vector_l2_ops",), ("vector_ip_ops",),
    ("vector_cosine_ops", "vector_l2_ops"), ("unknown_ops",),
])
def test_non_cosine_index_is_reported_before_search_or_conversion(settings, capsys, metrics):
    db = SearchDatabase([row(0, 0.8)], metrics)
    search = SearchStore(db, settings, None)
    with pytest.raises(ApiError) as error:
        search.search("휴학 안내", Criteria(), [1.0] * settings.dimensions)
    assert error.value.code == "VECTOR_METRIC_UNSUPPORTED"
    output = capsys.readouterr().out
    assert "cosine이 아닙니다" in output
    assert all(metric in output for metric in metrics if metric != "vector_cosine_ops")
    assert "score=" not in output
    assert len(db.calls) == 1


def test_cosine_search_without_an_index_is_allowed(settings):
    search = SearchStore(SearchDatabase([row(0, 0.8)], metrics=()), settings, None)
    assert search.search("휴학 안내", Criteria(), [1.0] * settings.dimensions)[0].score == 0.8
