from pathlib import Path
from time import perf_counter, sleep
import json
import logging
import math
from langchain_openai import ChatOpenAI, OpenAIEmbeddings
from langchain_core.messages import SystemMessage, HumanMessage
from hsu_guide.api.models import AnswerDraft
from hsu_guide.api.errors import ApiError

SYSTEM = (Path(__file__).resolve().parents[1] / "chat/system_prompt.txt").read_text(encoding="utf-8")
logger = logging.getLogger(__name__)


class Models:
    def __init__(self, settings):
        self.settings = settings
        self._embeddings = None
        self._answer = None

    def embeddings(self):
        if not self.settings.api_key:
            raise ApiError(503, "EMBEDDING_UNAVAILABLE", "임베딩 서비스를 일시적으로 사용할 수 없습니다.")
        if self._embeddings is None:
            self._embeddings = OpenAIEmbeddings(
                model=self.settings.embedding_model,
                dimensions=self.settings.dimensions,
                api_key=self.settings.api_key,
                max_retries=0,
                request_timeout=45,
                check_embedding_ctx_length=False,
            )
        return self._embeddings

    def embed_query(self, text):
        try:
            return self.embeddings().embed_query(text)
        except ApiError:
            raise
        except Exception as error:
            logger.warning("Query embedding failed: %s", type(error).__name__)
            raise ApiError(
                503, "EMBEDDING_UNAVAILABLE", "질문 임베딩 서비스를 일시적으로 사용할 수 없습니다."
            ) from error

    def embed_documents(self, texts):
        vectors = []
        size = self.settings.embedding_batch_size
        for offset in range(0, len(texts), size):
            batch = texts[offset : offset + size]
            for attempt in range(self.settings.embedding_max_attempts):
                try:
                    embedded = self.embeddings().embed_documents(batch)
                    if len(embedded) != len(batch) or any(
                        len(v) != self.settings.dimensions or any(not math.isfinite(n) for n in v)
                        for v in embedded
                    ):
                        raise ValueError("Invalid embedding result")
                    vectors.extend(embedded)
                    break
                except Exception as error:
                    if attempt + 1 == self.settings.embedding_max_attempts:
                        logger.warning("Document embedding failed: %s", type(error).__name__)
                        raise ApiError(
                            503,
                            "EMBEDDING_UNAVAILABLE",
                            "문서 임베딩 서비스를 일시적으로 사용할 수 없습니다.",
                        ) from error
                    sleep(
                        min(
                            self.settings.embedding_retry_initial
                            * self.settings.embedding_retry_multiplier**attempt,
                            self.settings.embedding_retry_max,
                        )
                    )
        return vectors

    def generate(self, question, criteria, chunks):
        if not self.settings.api_key:
            raise ApiError(
                503, "ANSWER_GENERATION_UNAVAILABLE", "답변 생성 서비스를 일시적으로 사용할 수 없습니다."
            )
        if self._answer is None:
            model = ChatOpenAI(
                model=self.settings.chat_model,
                api_key=self.settings.api_key,
                max_completion_tokens=self.settings.max_completion_tokens,
                max_retries=0,
                timeout=55,
            )
            self._answer = model.with_structured_output(
                AnswerDraft, method="json_schema", strict=True, include_raw=True
            )
        conditions = {}
        for name, value in [
            ("학과·계열", criteria.department),
            ("입학 연도", criteria.admission_year),
            ("학년도", criteria.academic_year),
            ("기준일", str(criteria.reference_date) if criteria.reference_date else None),
        ]:
            if value is not None:
                conditions[name] = value
        payload = {
            "question": question,
            "최종 적용 조건": conditions,
            "sources": [
                dict(
                    sourceId=f"S{i + 1}",
                    document=c.document_title,
                    pageStart=c.page_start,
                    pageEnd=c.page_end,
                    heading=c.heading,
                    content=c.content,
                )
                for i, c in enumerate(chunks)
            ],
        }
        started = perf_counter()
        try:
            result = self._answer.invoke(
                [SystemMessage(content=SYSTEM), HumanMessage(content=json.dumps(payload, ensure_ascii=False))]
            )
        except Exception as error:
            logger.warning("Answer generation failed: %s", type(error).__name__)
            raise ApiError(
                503, "ANSWER_GENERATION_UNAVAILABLE", "답변 생성 서비스를 일시적으로 사용할 수 없습니다."
            ) from error
        raw = result.get("raw")
        usage = getattr(raw, "usage_metadata", None) or {}
        return result.get("parsed"), dict(
            generationMillis=round((perf_counter() - started) * 1000),
            inputTokens=usage.get("input_tokens"),
            outputTokens=usage.get("output_tokens"),
        )
