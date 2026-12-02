from contextlib import asynccontextmanager
from functools import partial
from datetime import datetime, timezone
from http import HTTPStatus
from uuid import uuid4
import logging
import json
import threading
from time import perf_counter
import anyio
import psycopg
from psycopg_pool import PoolTimeout
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import ValidationError
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from hsu_guide.api.errors import ApiError
from hsu_guide.api.models import (
    ChatRequest,
    ChatResponse,
    Metadata,
    DocumentType,
    DocumentRegistration,
    DocumentSummary,
)
from hsu_guide.config.settings import PROJECT_ROOT, Settings
from hsu_guide.services import build_services

logger = logging.getLogger(__name__)
MAX_REQUEST = 21 * 1024 * 1024
STUDENT_LIFE_GUIDE_PDF = (
    PROJECT_ROOT / "docs" / "pdf" / "2026 신편입생 대학생활 가이드북 - 내지(최종) 게시.pdf"
)


def multipart_schema(metadata=False, document_type=False):
    properties = {"file": {"type": "string", "format": "binary"}}
    required = ["file"]
    if metadata:
        metadata_schema = Metadata.model_json_schema(by_alias=True)
        definitions = metadata_schema.pop("$defs", {})

        def inline(schema):
            if isinstance(schema, dict):
                if "$ref" in schema:
                    return inline(definitions[schema["$ref"].rsplit("/", 1)[-1]])
                return {key: inline(value) for key, value in schema.items()}
            if isinstance(schema, list):
                return [inline(value) for value in schema]
            return schema

        properties["metadata"] = inline(metadata_schema)
        properties["metadata"]["example"] = {
            "title": "휴학 안내",
            "documentType": "ACADEMIC_GUIDE",
            "category": "학적",
            "sourceUrl": "https://www.hs.ac.kr/kor/4929/subview.do",
        }
        required.append("metadata")
    if document_type:
        properties["documentType"] = {"type": "string", "enum": [str(t) for t in DocumentType]}
    return {
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {"type": "object", "required": required, "properties": properties},
                    "encoding": {"metadata": {"contentType": "application/json"}} if metadata else {},
                }
            },
        }
    }


class TooLarge(Exception):
    pass


def problem(status, code, message, path, trace_id, **extra):
    return JSONResponse(
        status_code=status,
        media_type="application/problem+json",
        content={
            "type": "https://hsu-guide.local/problems/" + code.lower().replace("_", "-"),
            "title": HTTPStatus(status).phrase,
            "status": status,
            "detail": message,
            "instance": path,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "code": code,
            "message": message,
            "path": path,
            "traceId": trace_id,
            **extra,
        },
    )


class RequestMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        trace_id = str(uuid4())
        scope.setdefault("state", {})["trace_id"] = trace_id
        size, start, started = 0, perf_counter(), False

        async def traced(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                message.setdefault("headers", []).append((b"x-trace-id", trace_id.encode()))
            await send(message)

        async def limited():
            nonlocal size
            message = await receive()
            if message["type"] == "http.request":
                size += len(message.get("body", b""))
                if size > MAX_REQUEST:
                    raise TooLarge()
            return message

        try:
            headers = dict(scope.get("headers", []))
            try:
                length = int(headers.get(b"content-length", b"0"))
            except ValueError:
                length = 0
            if length > MAX_REQUEST:
                raise TooLarge()
            await self.app(scope, limited, traced)
        except TooLarge:
            if started:
                raise
            response = problem(
                413, "FILE_TOO_LARGE", "업로드 요청 크기 제한을 초과했습니다.", scope["path"], trace_id
            )
            await response(scope, receive, traced)
        except Exception as error:
            if started:
                raise
            logger.error("Request failed; traceId=%s class=%s", trace_id, type(error).__name__)
            response = problem(
                500,
                "INTERNAL_SERVER_ERROR",
                "요청을 처리하는 중 오류가 발생했습니다.",
                scope["path"],
                trace_id,
            )
            await response(scope, receive, traced)
        finally:
            logger.info(
                "Request; traceId=%s method=%s path=%s millis=%s",
                trace_id,
                scope["method"],
                scope["path"],
                round((perf_counter() - start) * 1000),
            )


def create_app(settings=None, services=None):
    settings = settings or Settings.load()
    services = services or build_services(settings)

    @asynccontextmanager
    async def lifespan(app):
        stop = threading.Event()
        try:
            await anyio.to_thread.run_sync(partial(services.db.open, validate=False))
            if settings.db_validate_on_start:
                await anyio.to_thread.run_sync(services.db.validate)
            folder_sync = getattr(services, "folder_sync", None)
            if settings.auto_sync_enabled and folder_sync is not None:
                # Background so requests are served while new PDFs are embedded. Shutdown does not wait for
                # the file in progress; an interrupted PROCESSING row is retried after its 30-minute lease.
                threading.Thread(
                    target=folder_sync.run, kwargs={"stop": stop}, name="pdf-folder-sync", daemon=True
                ).start()
            yield
        finally:
            stop.set()
            await anyio.to_thread.run_sync(services.db.close)

    app = FastAPI(
        title="HS Guide v2",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/swagger-ui.html",
        openapi_url="/v3/api-docs",
    )
    app.state.services = services
    app.add_middleware(RequestMiddleware)

    def error_response(request, status, code, message, **extra):
        return problem(
            status, code, message, request.url.path, getattr(request.state, "trace_id", ""), **extra
        )

    @app.exception_handler(TooLarge)
    async def request_too_large(request, error):
        return error_response(request, 413, "FILE_TOO_LARGE", "업로드 요청 크기 제한을 초과했습니다.")

    @app.exception_handler(ApiError)
    async def api_error(request, error):
        return error_response(request, error.status, error.code, error.message, **error.extra)

    @app.exception_handler(RequestValidationError)
    @app.exception_handler(ValidationError)
    async def validation(request, error):
        if any(
            e["type"] in ("json_invalid", "enum", "int_parsing", "date_from_datetime_parsing", "model_type")
            for e in error.errors()
        ):
            return error_response(
                request, 400, "MALFORMED_REQUEST", "요청 JSON의 형식이나 값이 올바르지 않습니다."
            )
        issues = [
            {"field": ".".join(str(p) for p in e["loc"] if p != "body"), "message": e["msg"]}
            for e in error.errors()
        ]
        return error_response(
            request, 400, "VALIDATION_FAILED", "요청 값이 올바르지 않습니다.", errors=issues
        )

    @app.exception_handler(psycopg.Error)
    @app.exception_handler(PoolTimeout)
    async def database_error(request, error):
        logger.warning("Database request failed: %s", type(error).__name__)
        return error_response(
            request, 503, "DATABASE_UNAVAILABLE", "문서 저장소를 일시적으로 사용할 수 없습니다."
        )

    @app.exception_handler(HTTPException)
    async def http_error(request, error):
        return error_response(
            request,
            error.status_code,
            "NOT_FOUND" if error.status_code == 404 else "MALFORMED_REQUEST",
            "요청한 경로나 요청 형식을 확인해 주세요.",
        )

    @app.exception_handler(Exception)
    async def unexpected(request, error):
        logger.error(
            "Request failed; traceId=%s class=%s",
            getattr(request.state, "trace_id", ""),
            type(error).__name__,
        )
        return error_response(
            request, 500, "INTERNAL_SERVER_ERROR", "요청을 처리하는 중 오류가 발생했습니다."
        )

    @app.get("/health")
    def health():
        services.db.validate()
        return {"status": "UP"}

    @app.get("/swagger-ui", include_in_schema=False)
    def swagger_redirect():
        return RedirectResponse("/swagger-ui.html")

    @app.post("/api/chat", response_model=ChatResponse)
    def chat(body: ChatRequest, request: Request):
        return services.chat.answer(body, request.state.trace_id)

    @app.get("/api/documents", response_model=list[DocumentSummary])
    def documents():
        return services.documents.store.list()

    @app.api_route(
        "/api/documents/2026-student-life-guide.pdf", methods=["GET", "HEAD"], include_in_schema=False
    )
    def student_life_guide_pdf():
        if not STUDENT_LIFE_GUIDE_PDF.is_file():
            raise ApiError(404, "NOT_FOUND", "대학생활 가이드북 PDF를 찾을 수 없습니다.")
        return FileResponse(
            STUDENT_LIFE_GUIDE_PDF,
            media_type="application/pdf",
            filename=STUDENT_LIFE_GUIDE_PDF.name,
            content_disposition_type="inline",
        )

    async def read_form(request, require_metadata=False):
        if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
            raise ApiError(415, "UNSUPPORTED_MEDIA_TYPE", "multipart/form-data 요청이 필요합니다.")
        try:
            form = await request.form(max_files=2, max_fields=8, max_part_size=MAX_REQUEST)
        except TooLarge:
            raise
        except Exception as error:
            raise ApiError(400, "MALFORMED_MULTIPART", "multipart 요청을 읽을 수 없습니다.") from error
        try:
            file = form.get("file")
            if not isinstance(file, UploadFile):
                raise ApiError(400, "MISSING_REQUEST_PART", "필수 multipart 항목이 없습니다: file")
            content = await file.read(20 * 1024 * 1024 + 1)
            metadata = None
            if require_metadata:
                raw = form.get("metadata")
                if raw is None:
                    raise ApiError(400, "MISSING_REQUEST_PART", "필수 multipart 항목이 없습니다: metadata")
                if isinstance(raw, UploadFile):
                    if (raw.content_type or "").split(";")[0].lower() != "application/json":
                        raise ApiError(
                            415, "UNSUPPORTED_MEDIA_TYPE", "metadata part는 application/json이어야 합니다."
                        )
                    raw = await raw.read()
                try:
                    metadata = Metadata.model_validate(
                        json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
                    )
                except (ValueError, TypeError) as error:
                    if isinstance(error, ValidationError):
                        raise error
                    raise ApiError(
                        400, "MALFORMED_REQUEST", "요청 JSON의 형식이나 값이 올바르지 않습니다."
                    ) from error
            return content, file.filename, file.content_type, metadata, form.get("documentType")
        finally:
            await form.close()

    @app.post(
        "/api/documents",
        status_code=201,
        response_model=DocumentRegistration,
        openapi_extra=multipart_schema(metadata=True),
    )
    async def register(request: Request):
        content, name, kind, metadata, _ = await read_form(request, True)
        return await anyio.to_thread.run_sync(services.documents.register, content, name, kind, metadata)

    @app.post(
        "/api/documents/{id}/retry", response_model=DocumentRegistration, openapi_extra=multipart_schema()
    )
    async def retry(id: int, request: Request):
        content, name, kind, _, _ = await read_form(request)
        return await anyio.to_thread.run_sync(services.documents.retry, id, content, name, kind)

    @app.post(
        "/api/documents/{id}/reindex",
        response_model=DocumentRegistration,
        openapi_extra=multipart_schema(document_type=True),
    )
    async def reindex(id: int, request: Request):
        content, name, kind, _, new_kind = await read_form(request)
        try:
            new_kind = DocumentType(new_kind) if new_kind else None
        except ValueError:
            raise ApiError(400, "INVALID_PARAMETER", "문서 유형이 올바르지 않습니다.")
        return await anyio.to_thread.run_sync(services.documents.reindex, id, content, name, kind, new_kind)

    return app
