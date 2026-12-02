from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Literal
from urllib.parse import urlsplit
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel


class Model(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class DocumentType(StrEnum):
    ACADEMIC_HANDBOOK = "ACADEMIC_HANDBOOK"
    ACADEMIC_GUIDE = "ACADEMIC_GUIDE"
    REGULATION = "REGULATION"
    CURRICULUM = "CURRICULUM"
    NOTICE = "NOTICE"
    GUIDE = "GUIDE"
    SCHOLARSHIP_GUIDE = "SCHOLARSHIP_GUIDE"
    GRADUATION_REQUIREMENTS = "GRADUATION_REQUIREMENTS"
    MAJOR_GUIDE = "MAJOR_GUIDE"
    STUDENT_LIFE_GUIDE = "STUDENT_LIFE_GUIDE"
    ADMISSION_GUIDE = "ADMISSION_GUIDE"
    PHONE_DIRECTORY = "PHONE_DIRECTORY"


Year = Annotated[int, Field(ge=1900, le=2200)]


class Filters(Model):
    department: str | None = Field(default=None, max_length=200)
    admission_year: Year | None = None
    academic_year: Year | None = None
    document_types: list[DocumentType] = Field(default_factory=list)

    @field_validator("document_types", mode="before")
    @classmethod
    def null_list(cls, value):
        return value or []


class Criteria(Filters):
    reference_date: date | None = None


class Choice(Model):
    label: str = Field(min_length=1, max_length=100)
    value: str = Field(min_length=1, max_length=100)


class Clarification(Model):
    original_question: str = Field(min_length=1, max_length=2000)
    missing_fields: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(
        default_factory=list, max_length=8
    )
    resolved_filters: Filters | None = None
    choices: list[Choice] = Field(default_factory=list, max_length=8)

    @field_validator("missing_fields", "choices", mode="before")
    @classmethod
    def null_list(cls, value):
        return value or []


class ChatRequest(Model):
    question: str = Field(min_length=1, max_length=2000)
    filters: Filters | None = None
    clarification: Clarification | None = None

    @field_validator("question")
    @classmethod
    def not_blank(cls, value):
        if not value.strip():
            raise ValueError("질문을 입력해 주세요.")
        return value


class Source(Model):
    document: str
    page_start: int
    page_end: int
    source_url: str


class Link(Model):
    id: int
    title: str
    url: str


class RetrievalSummary(Model):
    top_k: int
    returned_chunk_count: int


class ChatResponse(Model):
    answer: str
    status: Literal["ANSWERED", "INSUFFICIENT_EVIDENCE", "NEEDS_CLARIFICATION"]
    sources: list[Source] = Field(default_factory=list)
    retrieval: RetrievalSummary
    clarification: Clarification | None = None
    links: list[Link] = Field(default_factory=list)


class AnswerDraft(Model):
    decision: Literal["ANSWERED", "INSUFFICIENT_EVIDENCE"]
    answer: str
    cited_source_ids: list[str]


class Metadata(Model):
    title: str = Field(min_length=1, max_length=255)
    document_type: DocumentType
    category: str = Field(min_length=1, max_length=100)
    department: str | None = Field(default=None, max_length=200)
    academic_year: Year | None = None
    admission_year_from: Year | None = None
    admission_year_to: Year | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    revision: str | None = Field(default=None, max_length=100)
    source_url: str = Field(min_length=1, max_length=2048)

    @field_validator("title", "category", "department", "revision")
    @classmethod
    def strings(cls, value, info):
        if value is not None:
            if any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in value):
                raise ValueError("제어문자를 포함할 수 없습니다.")
            value = value.strip()
            if not value and info.field_name in ("title", "category"):
                raise ValueError("필수 값을 입력해 주세요.")
            return value or None
        return value

    @field_validator("source_url")
    @classmethod
    def http_url(cls, value):
        value = value.strip()
        u = urlsplit(value)
        if u.scheme.lower() not in ("http", "https") or not u.hostname:
            raise ValueError("공식 원본 URL은 유효한 http 또는 https URL이어야 합니다.")
        return value

    @model_validator(mode="after")
    def ranges(self):
        if (
            self.admission_year_from
            and self.admission_year_to
            and self.admission_year_to < self.admission_year_from
        ):
            raise ValueError("적용 입학년도 종료값은 시작값 이상이어야 합니다.")
        if self.effective_from and self.effective_to and self.effective_to < self.effective_from:
            raise ValueError("시행 종료일은 시작일 이후여야 합니다.")
        return self


class ExtractedMetadata(Model):
    """LLM output for folder ingestion. Every field is required-but-nullable for strict JSON schema;
    the values are validated again through Metadata before use."""

    title: str
    document_type: DocumentType
    category: str
    department: str | None
    academic_year: int | None
    admission_year_from: int | None
    admission_year_to: int | None
    effective_from: str | None
    effective_to: str | None
    revision: str | None


class DocumentRegistration(Model):
    id: int
    title: str
    status: Literal["PROCESSING", "READY", "FAILED"]
    page_count: int | None
    chunk_count: int
    created_at: datetime


class DocumentSummary(Model):
    id: int
    title: str
    document_type: DocumentType
    category: str
    department: str | None
    academic_year: int | None
    status: Literal["PROCESSING", "READY", "FAILED"]
    chunk_count: int
    source_url: str
    created_at: datetime
    original_file_name: str
    admission_year_from: int | None
    admission_year_to: int | None
    effective_from: date | None
    effective_to: date | None
    revision: str | None
    failure_reason: str | None
    retryable: bool
