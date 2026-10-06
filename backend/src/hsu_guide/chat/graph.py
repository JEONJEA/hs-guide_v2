from datetime import date
from time import perf_counter
from typing import TypedDict
import logging
import re
from langgraph.graph import StateGraph, START, END
from hsu_guide.api.models import ChatRequest, ChatResponse, RetrievalSummary, Clarification, Filters
from hsu_guide.retrieval.rules import clarification_for
from hsu_guide.chat.formatting import phone_answer

logger = logging.getLogger(__name__)
INSUFFICIENT = "등록된 한신대학교 문서에서 확인할 수 없습니다."


class State(TypedDict, total=False):
    request: ChatRequest
    trace_id: str
    response: ChatResponse
    criteria: object
    question: str
    original: str
    chunks: list
    draft: object
    metrics: dict


class ChatGraph:
    def __init__(self, settings, resolver, search, models, links, attendance):
        self.settings, self.resolver, self.search = settings, resolver, search
        self.models, self.links, self.attendance = models, links, attendance
        g = StateGraph(State)
        for name in ("link", "attendance_node", "prepare", "retrieve", "generate", "validate", "finalize"):
            g.add_node(name, getattr(self, name))
        g.add_edge(START, "link")
        g.add_conditional_edges("link", lambda s: END if s.get("response") else "attendance_node")
        g.add_conditional_edges("attendance_node", lambda s: "finalize" if s.get("response") else "prepare")
        g.add_conditional_edges("prepare", lambda s: "finalize" if s.get("response") else "retrieve")
        g.add_conditional_edges("retrieve", lambda s: "finalize" if s.get("response") else "generate")
        g.add_edge("generate", "validate")
        g.add_edge("validate", "finalize")
        g.add_edge("finalize", END)
        self.graph = g.compile()

    def answer(self, request, trace_id="-"):
        return self.graph.invoke({"request": request, "trace_id": trace_id})["response"]

    def link(self, state):
        req = state["request"]
        response = self.links.try_answer(req.question, req.clarification)
        return {"response": response} if response else {}

    def attendance_node(self, state):
        req = state["request"]
        response = self.attendance.try_answer(req.question, req.filters, req.clarification)
        return {"response": response} if response else {}

    def prepared(self, req):
        stated = self.resolver.resolve(req.question, req.filters)
        criteria, question, original = stated, req.question, req.question
        if req.clarification and any((stated.department, stated.admission_year, stated.academic_year)):
            follow = req.clarification
            previous = (
                self.resolver.resolve("후속 질문", follow.resolved_filters)
                if follow.resolved_filters
                else self.resolver.resolve(follow.original_question)
            )
            criteria = stated.model_copy(
                update={
                    "department": stated.department or previous.department,
                    "admission_year": stated.admission_year or previous.admission_year,
                    "academic_year": stated.academic_year or previous.academic_year,
                    "document_types": stated.document_types or previous.document_types,
                }
            )
            question, original = follow.original_question + "\n" + req.question, follow.original_question
        criteria.reference_date = date.today()
        return criteria, question, original

    def prepare(self, state):
        criteria, question, original = self.prepared(state["request"])
        result = {"criteria": criteria, "question": question, "original": original}
        clarification = clarification_for(original, criteria)
        if clarification:
            message, missing = clarification
            result["response"] = ChatResponse(
                answer=message,
                status="NEEDS_CLARIFICATION",
                retrieval=RetrievalSummary(top_k=self.settings.top_k, returned_chunk_count=0),
                clarification=Clarification(
                    original_question=original,
                    missing_fields=missing,
                    resolved_filters=Filters.model_validate(criteria.model_dump()),
                ),
            )
        return result

    def insufficient(self, count):
        return ChatResponse(
            answer=INSUFFICIENT,
            status="INSUFFICIENT_EVIDENCE",
            retrieval=RetrievalSummary(top_k=self.settings.top_k, returned_chunk_count=count),
        )

    def retrieve(self, state):
        start = perf_counter()
        vector = self.models.embed_query(state["question"])
        embedded = perf_counter()
        chunks = self.search.search(state["question"], state["criteria"], vector)
        result = dict(
            chunks=chunks,
            metrics=dict(
                embeddingMillis=round((embedded - start) * 1000),
                searchMillis=round((perf_counter() - embedded) * 1000),
            ),
        )
        if not chunks:
            result["response"] = self.insufficient(0)
        return result

    def generate(self, state):
        draft, metrics = self.models.generate(state["question"], state["criteria"], state["chunks"])
        return {"draft": draft, "metrics": state["metrics"] | metrics}

    def validate(self, state):
        draft, chunks = state.get("draft"), state["chunks"]
        invalid = self.insufficient(len(chunks))
        if (
            draft is None
            or draft.decision != "ANSWERED"
            or not draft.answer.strip()
            or len(draft.answer) > 4000
            or not draft.cited_source_ids
        ):
            return {"response": invalid}
        lookup = {f"S{i + 1}": c for i, c in enumerate(chunks)}
        ids = list(dict.fromkeys(x.strip() for x in draft.cited_source_ids))
        if any(x not in lookup for x in ids):
            return {"response": invalid}
        answer = re.sub(
            r"[^\S\n]*(?:\(\s*S\d+(?:\s*,\s*S\d+)*\s*\)|\[\s*S\d+(?:\s*,\s*S\d+)*\s*])",
            "",
            draft.answer,
            flags=re.I,
        ).strip()
        if not answer:
            return {"response": invalid}
        sources, seen = [], set()
        for source_id in ids:
            c = lookup[source_id]
            key = (c.document_id, c.page_start, c.page_end)
            if key not in seen:
                seen.add(key)
                sources.append(c.source())
        if any(lookup[x].document_type == "PHONE_DIRECTORY" for x in ids):
            answer = phone_answer(answer)
        return {
            "response": ChatResponse(
                answer=answer,
                status="ANSWERED",
                sources=sources,
                retrieval=RetrievalSummary(top_k=self.settings.top_k, returned_chunk_count=len(chunks)),
            )
        }

    def finalize(self, state):
        req = state["request"]
        question = req.question
        if req.clarification:
            stated = self.resolver.resolve(req.question, req.filters)
            if (
                any((stated.department, stated.admission_year, stated.academic_year))
                or "weeklySessions" in req.clarification.missing_fields
            ):
                question = req.clarification.original_question + "\n" + question
        response = state["response"].model_copy(update={"links": self.links.related(question)})
        logger.info(
            "Chat completed; traceId=%s status=%s chunks=%s metrics=%s",
            state.get("trace_id", "-"),
            response.status,
            response.retrieval.returned_chunk_count,
            state.get("metrics", {}),
        )
        return {"response": response}
