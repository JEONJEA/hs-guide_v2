import builtins
from types import SimpleNamespace

import pytest

from hsu_guide.api.errors import ApiError
from hsu_guide.api.models import Criteria
from hsu_guide.chat.graph import ChatGraph
from hsu_guide.retrieval.store import METRICS, SearchStore
from hsu_guide.retrieval.rules import Departments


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


class ContactDatabase(SearchDatabase):
    def __init__(self, contacts, rows=()):
        super().__init__(rows)
        self.contacts = contacts

    def query(self, sql, params=None):
        if sql != METRICS and "LIMIT %(topK)s" not in sql:
            self.calls.append((sql, params))
            return [item.copy() for item in self.contacts]
        return super().query(sql, params)


def contact_row(index, organization, duty="담당", score=0.1):
    result = row(index, score, f"소속: {organization}\n업무명: {duty}\n전화번호: 031-379-1234")
    result.update(document_type="PHONE_DIRECTORY", heading=f"{organization} > {duty}")
    return result


@pytest.mark.parametrize("question, organization, duty", [
    ("SW 중심대학 전화번호 알려줘", "SW중심대학사업운영팀", "담당"),
    ("sw중심대학사업단 연락처 좀 알려주세요", "SW중심대학사업운영팀", "담당"),
    ("ＳＷ 중심 대학 사업단 전화 번호가 뭐예요?", "SW중심대학사업운영팀", "담당"),
    ("SW중심대학전화번호알려줘", "SW중심대학사업운영팀", "담당"),
    ("SW 중심대학 사업 운영팀 전화번호 알려줘", "SW중심대학사업운영팀", "담당"),
    ("새로운 사업 운영 팀 연락처 알려줘", "새로운사업운영팀", "담당"),
    ("RISE 사업단 전화번호 알려줘", "RISE사업단", "담당"),
    ("rise사업단에 연락하려면?", "RISE사업단", "담당"),
    ("교양 교육 센터의 연락처가 어떻게 되나요?", "교양교육센터", "담당"),
    ("인권센터 번호 좀 알려줄 수 있어?", "인권센터", "담당"),
    ("학생 복지팀 국가 장학금 문의처 알려줘", "학생복지팀", "국가장학금"),
    ("교무팀 수강신청 문의 전화 알려주세요", "교무팀", "수업"),
    ("보건실은 어디에 있어요?", "보건실", "담당"),
    ("보건실 건물 알려줘", "보건실", "담당"),
    ("보건실 몇 층?", "보건실", "담당"),
    ("보건실 몇 층에 있어요?", "보건실", "담당"),
    ("보건실 찾아가려면?", "보건실", "담당"),
])
def test_contact_names_override_vector_misses_without_entity_hardcoding(settings, question, organization, duty):
    target = contact_row(10, organization, duty)
    db = ContactDatabase([target, contact_row(11, "무관한센터")], [row(i, 0.99) for i in range(5)])
    found = SearchStore(db, settings, Departments(settings)).search(
        question, Criteria(), [1.0] * settings.dimensions
    )
    assert found[0].chunk_id == target["chunk_id"]
    assert found[0].score == 0.1  # Keep the real cosine score even below min_score.
    assert len(found) == settings.top_k


@pytest.mark.parametrize("question", [
    "가짜인권센터 전화번호 알려줘", "다른 교양교육센터 연락처", "전화번호 알려줘", "휴학 신청 방법 알려줘",
])
def test_unmatched_or_non_contact_question_retains_vector_results(settings, question):
    originals = [row(i, 0.99) for i in range(5)]
    db = ContactDatabase([contact_row(10, "인권센터"), contact_row(11, "교양교육센터")], originals)
    found = SearchStore(db, settings, Departments(settings)).search(question, Criteria(), [1.0] * settings.dimensions)
    assert [item.chunk_id for item in found] == [item["chunk_id"] for item in originals]


def test_contact_rows_are_deduplicated_and_all_matching_duties_are_kept(settings):
    targets = [contact_row(i, "새로운사업운영팀", duty, 0.8 - i / 10)
               for i, duty in enumerate(["담당", "일반연구원", "연구교수"])]
    db = ContactDatabase(targets, [targets[0], row(20, 0.99), row(21, 0.98)])
    found = SearchStore(db, settings, Departments(settings)).search(
        "새로운 사업단 연락처 알려줘", Criteria(), [1.0] * settings.dimensions
    )
    assert [item.chunk_id for item in found] == [100, 101, 102, 120, 121]


def test_spaced_single_character_team_name_does_not_match_parent_organization(settings):
    targets = [contact_row(10, "교무혁신처", "수업담당"), contact_row(11, "교무혁신처", "교무팀_수업")]
    db = ContactDatabase(targets, [row(0, 0.99)])
    found = SearchStore(db, settings, Departments(settings)).search(
        "교무 팀 수업 연락처 알려줘", Criteria(), [1.0] * settings.dimensions
    )
    assert found[0].chunk_id == 111
    assert 110 not in [item.chunk_id for item in found]


@pytest.mark.parametrize("question", ["수강신청 어디서 해?", "장학금 신청 어디에서 하나요?", "휴학 신청은 어디서 해요?"])
def test_where_to_perform_procedure_does_not_promote_directory_rows(settings, question):
    originals = [row(i, 0.99) for i in range(5)]
    db = ContactDatabase([contact_row(10, "교무팀", "수업"), contact_row(11, "학생복지팀", "장학")], originals)
    found = SearchStore(db, settings, Departments(settings)).search(question, Criteria(), [1.0] * settings.dimensions)
    assert [item.chunk_id for item in found] == [item["chunk_id"] for item in originals]
