from hsu_guide.api.models import AnswerDraft, ChatRequest
from hsu_guide.chat.graph import ChatGraph
from hsu_guide.retrieval.store import Chunk
from hsu_guide.links.service import OfficialLinks, intent
from hsu_guide.chat.formatting import phone_answer


class Db:
    def query(self, *args):
        return [
            dict(
                id=1,
                title="SW중심대학사업단 홈페이지",
                canonical_url="https://swuniv.hs.ac.kr/",
                link_type="HOMEPAGE",
                aliases=["SW", "SW사업단", "SW중심대학"],
                category="사업단",
            ),
            dict(
                id=2,
                title="IPP사업단 홈페이지",
                canonical_url="https://ipp.hs.ac.kr/index.do",
                link_type="HOMEPAGE",
                aliases=["IPP", "IPP사업단"],
                category="사업단",
            ),
        ]


class Models:
    def __init__(self, ids=None):
        self.calls = 0
        self.ids = ["S1"] if ids is None else ids

    def embed_query(self, question):
        self.calls += 1
        return [1.0]

    def generate(self, *args):
        self.calls += 1
        return AnswerDraft(
            decision="ANSWERED", answer="문서의 안내입니다. (S1)", cited_source_ids=self.ids
        ), {}


class Search:
    def search(self, *args):
        return [Chunk(1, 1, "문서 안내", "안내", 1, 1, "안내문", "https://www.hs.ac.kr/", "GUIDE", 0, 1, 0)]


class Attendance:
    def try_answer(self, *args):
        return None


def build(settings, resolver, ids=None):
    models = Models(ids)
    return ChatGraph(
        settings, resolver, Search(), models, OfficialLinks(Db(), settings), Attendance()
    ), models


def test_pure_link_and_followup_do_not_call_models(settings, resolver):
    graph, models = build(settings, resolver)
    first = graph.answer(ChatRequest(question="사업단 홈페이지 알려줘"))
    assert first.status == "NEEDS_CLARIFICATION" and len(first.clarification.choices) == 2
    second = graph.answer(ChatRequest(question="SW사업단", clarification=first.clarification))
    assert second.status == "ANSWERED" and second.links[0].url == "https://swuniv.hs.ac.kr/"
    assert second.sources == [] and models.calls == 0


def test_clarification_corrections_persist_without_model_call(settings, resolver):
    graph, models = build(settings, resolver)
    first = graph.answer(ChatRequest(question="컴공 졸업학점 알려줘"))
    second = graph.answer(ChatRequest(question="아니 사복이요", clarification=first.clarification))
    assert second.status == "NEEDS_CLARIFICATION"
    assert second.clarification.resolved_filters.department == "사회복지학"
    assert models.calls == 0
    prepared = graph.prepared(ChatRequest(question="23학번", clarification=second.clarification))[0]
    assert prepared.department == "사회복지학" and prepared.admission_year == 2023


def test_unknown_citation_is_rejected(settings, resolver):
    graph, _ = build(settings, resolver, ["S99"])
    response = graph.answer(ChatRequest(question="휴학 안내"))
    assert response.status == "INSUFFICIENT_EVIDENCE" and response.sources == []


def test_valid_citation_is_assembled_from_actual_chunk(settings, resolver):
    graph, _ = build(settings, resolver)
    response = graph.answer(ChatRequest(question="휴학 안내"))
    assert response.status == "ANSWERED" and response.sources[0].document == "안내문"
    assert "S1" not in response.answer


def test_link_url_host_and_alias_boundaries(settings):
    links = OfficialLinks(Db(), settings)
    assert links.try_answer("fakeSW홈페이지 알려줘", None).status == "INSUFFICIENT_EVIDENCE"
    assert not links.safe({"canonical_url": "https://swuniv.hs.ac.kr.evil.test/"})
    assert not links.safe({"canonical_url": "https://name@swuniv.hs.ac.kr/"})
    assert not links.safe({"canonical_url": "https://swuniv.hs.ac.kr:8443/"})
    assert intent("SW사업단 신청 마감일과 홈페이지 링크 알려줘") == "CONTENT_WITH_LINK"


def test_phone_field_blocks_become_sentences():
    text = phone_answer("소속: 학생지원처\n업무명: 보건실\n전화번호: 031-379-0775 | 실번호: 17106")
    assert text == "학생지원처 보건실 전화번호는 031-379-0775이고, 실번호는 17106입니다."
