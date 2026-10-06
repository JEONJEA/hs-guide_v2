# PDF Embedding 및 원자적 Ingestion 설계

- 작성일: 2026-09-30
- 대상 단계: Phase 5 — Embedding 및 원자적 ingestion
- 상태: 승인됨
- 상위 문서: `docs/SPEC.md`, `docs/PLAN.md`

## 1. 목적

`POST /api/documents`로 받은 PDF를 페이지별로 추출하고, 검색 가능한 chunk로 나눈 뒤, OpenAI embedding과 함께 PostgreSQL `document_chunks`에 저장한다. 성공한 문서는 `READY` 상태와 실제 페이지·chunk 수를 반환하고, 실패한 문서는 검색 가능한 부분 chunk 없이 `FAILED`로 남긴다.

이 설계가 만족해야 할 결과는 다음과 같다.

- 등록 성공 응답은 `201 Created`, `READY`, `pageCount`, `chunkCount`를 포함한다.
- `READY` 문서는 하나 이상의 embedding 완료 chunk를 가진다.
- 추출, chunking, embedding 또는 최종 저장이 실패하면 검색 가능한 chunk는 0개다.
- 실패 원인은 비밀정보나 PDF 본문을 포함하지 않는 안전한 문자열로 `failure_reason`에 기록한다.
- 기본 테스트는 OpenAI API key와 실제 네트워크 호출 없이 통과한다.
- 같은 파일 hash의 재등록은 문서 상태와 관계없이 `409 Conflict`로 거부한다.

## 2. 범위와 비범위

### 포함

- 기존 `PdfTextExtractor`와 `DocumentChunker`를 문서 등록 흐름에 연결
- Spring AI `EmbeddingModel`을 감싸는 프로젝트 adapter
- 설정 가능한 크기의 embedding batch 처리
- embedding 개수와 차원 검증
- `document_chunks` JDBC batch 저장
- `PROCESSING → READY` 및 `PROCESSING → FAILED` 상태 전이
- 성공 확정 시 chunk 저장과 `READY` 전이의 원자성
- PDF 추출 실패와 embedding 실패의 Problem Details 응답
- 합성 PDF, 가짜 embedding과 실제 PostgreSQL을 사용하는 통합 테스트
- Swagger 문서의 실제 동기 처리 계약 반영

### 제외

- 비동기 작업 큐, polling API와 stuck `PROCESSING` 복구 작업
- OCR과 표 구조 복원
- 원본 PDF 바이너리 영구 저장
- 실패한 같은 hash 문서의 자동 재처리 또는 덮어쓰기
- vector 유사도 검색과 metadata filter
- 실제 OpenAI 호출을 기본 테스트에 포함하는 작업

프로세스가 비정상 종료되면 `PROCESSING` 문서가 남을 수 있다. 이를 탐지하고 재처리하는 작업은 비동기 ingestion을 도입할 때 별도 설계한다.

## 3. 선택한 접근

동기 orchestration과 분리된 짧은 DB transaction을 사용한다.

1. 요청 thread가 PDF를 검증하고 byte, hash, 원본 파일명을 확보한다.
2. 짧은 독립 transaction에서 `PROCESSING` 문서를 생성한다.
3. DB transaction 밖에서 페이지 추출, chunking, batch embedding을 수행한다.
4. 하나의 최종 transaction에서 모든 chunk를 저장하고 문서를 `READY`로 바꾼다.
5. 3~4단계가 실패하면 별도의 transaction에서 해당 문서의 chunk를 제거하고 `FAILED`와 안전한 실패 사유를 기록한 뒤 API 오류를 반환한다.

이 구조는 외부 OpenAI 호출 동안 DB transaction과 connection을 점유하지 않으며, 성공 시 chunk와 상태를 함께 확정한다. 전체 과정을 한 transaction으로 감싸는 방식은 외부 호출 시간이 transaction 시간으로 이어지고 rollback 시 `FAILED` 문서를 남길 수 없어 사용하지 않는다. 비동기 방식은 현재 `POST` 성공 시 `READY`를 반환한다는 상위 API 계약을 바꾸므로 이 단계에서는 사용하지 않는다.

## 4. 구성요소와 책임

### 4.1 등록 orchestration

`DocumentService`는 HTTP DTO를 직접 처리하는 현재 역할을 유지하되, 실제 ingestion 순서를 조정하는 application service가 된다.

- `PdfFileInspector`: 파일명, content type, PDF signature, 파싱 가능 여부와 hash를 검증한다. 추출 단계가 같은 파일을 다시 읽지 않도록 검사 결과에 PDF byte를 함께 전달한다.
- `PdfTextExtractor`: PDF byte를 1-based `ExtractedPage` 목록으로 변환한다.
- `DocumentChunker`: 페이지 목록과 정규화된 문서 metadata를 `DocumentChunkDraft` 목록으로 변환한다.
- `ChunkEmbeddingClient`: chunk 본문 목록을 같은 순서의 embedding 목록으로 변환하는 application port다.
- `DocumentIngestionStore`: 문서 상태와 chunk 저장의 transaction 경계를 제공하는 persistence port다.

application service는 chunk가 비어 있으면 embedding을 호출하지 않고 처리 불가능 PDF로 실패시킨다. extractor의 `NO_TEXT`도 같은 API 오류 범주로 변환한다.

### 4.2 Embedding adapter

`SpringAiChunkEmbeddingClient`가 Spring AI `EmbeddingModel`을 감싼다. application 계층은 Spring AI 타입을 알지 않는다.

```java
public interface ChunkEmbeddingClient {
    List<float[]> embed(List<String> contents);
}
```

adapter는 입력을 `hsu.ingestion.embedding-batch-size` 단위로 나누고 `EmbeddingModel.embed(List<String>)`를 호출한다. 각 batch 결과와 전체 결과에 다음 조건을 검증한다.

- 결과 수가 입력 수와 같다.
- 각 vector가 null이 아니다.
- 각 vector 길이가 `hsu.embedding.dimensions`와 같다.
- 모든 원소가 유한한 수다.

검증 실패는 저장 전에 ingestion 실패로 처리한다. chunk 순서와 embedding 순서는 API 입력 순서를 기준으로 결합한다.

OpenAI Java client의 자체 재시도는 0으로 끄고, project adapter의 Spring Retry 정책 하나만 사용한다. 그래야 SDK retry와 application retry가 곱해지지 않으며 총 시도 횟수와 backoff를 고정할 수 있다.

```yaml
spring:
  ai:
    openai:
      embedding:
        max-retries: 0
hsu:
  ingestion:
    embedding-max-attempts: 3
    embedding-retry-initial-interval: 500ms
    embedding-retry-multiplier: 2.0
    embedding-retry-max-interval: 3s
```

네트워크 I/O, HTTP 408·409·429와 5xx 같은 일시적 오류만 재시도한다. 인증 오류와 잘못된 요청은 한 번만 시도한다.

### 4.3 저장 adapter와 transaction

저장 port는 다음 세 연산을 제공한다.

```java
public interface DocumentIngestionStore {
    RegisteredDocument createProcessing(DocumentCreateCommand command);
    RegisteredDocument complete(long documentId, int pageCount,
                                  List<EmbeddedDocumentChunk> chunks);
    void fail(long documentId, String failureReason);
}
```

- `createProcessing`: 새 transaction에서 문서를 `PROCESSING`으로 insert한다.
- `complete`: 새 transaction에서 chunk 전체를 batch insert하고 문서를 `READY`로 update한다. 반환값은 실제 페이지·chunk 수를 가진다.
- `fail`: 새 transaction에서 해당 문서의 chunk를 방어적으로 삭제하고 `FAILED`, `failure_reason`을 기록한다.

`complete`는 대상 문서가 `PROCESSING`일 때만 성공한다. update된 행 수가 1이 아니면 전체 transaction을 실패시킨다. chunk insert 또는 상태 update 중 하나라도 실패하면 둘 다 rollback된다.

각 `EmbeddedDocumentChunk`는 기존 draft 정보와 `float[] embedding`을 가진다. JDBC adapter는 metadata를 Jackson으로 JSON 직렬화해 `?::jsonb`로, vector를 pgvector text 형식으로 직렬화해 `?::vector`로 저장한다. 현재 migration의 `vector(1536)`과 시작 시 차원 검증은 유지한다.

## 5. 데이터 흐름

성공 흐름은 다음과 같다.

```text
multipart request
  → metadata validation
  → PDF inspection + SHA-256
  → duplicate check / PROCESSING insert
  → page extraction
  → chunking with document metadata
  → batched embedding
  → [transaction] chunk batch insert + READY update
  → 201 Created
```

`ChunkMetadata`는 요청 metadata에서 한 번 생성해 모든 chunk에 복사한다. `pageStart`, `pageEnd`, `chunkIndex`, `heading`, `tokenCount`, chunking algorithm version을 보존한다. algorithm version은 검색·재색인 진단에 필요하므로 JSON metadata에도 포함한다.

실패 흐름은 다음과 같다.

```text
PROCESSING document
  → extraction / chunking / embedding / final DB failure
  → [new transaction] chunk delete + FAILED update
  → Problem Details response
```

최종 DB 자체가 사용할 수 없어 `fail`도 실패한 경우에는 원래 실패를 보존해서 기록하고, API에는 DB 사용 불가 오류를 반환한다. 이 경우 상태를 확정하지 못했다는 사실을 server log에 남기며 PDF 본문, API key, 전체 embedding은 기록하지 않는다.

## 6. 중복 및 상태 규칙

- `file_hash` unique constraint가 최종 중복 방어선이다.
- 사전 `existsByFileHash` 검사는 빠른 사용자 오류를 위한 것이며 race condition의 정합성을 담당하지 않는다.
- concurrent insert의 unique violation은 기존과 같이 `DuplicateDocumentException`으로 변환한다.
- `FAILED` 문서도 같은 hash 재등록을 막는다. 재시도가 필요하면 향후 명시적인 재처리 API를 설계한다.
- 정상 상태 전이는 `PROCESSING → READY` 또는 `PROCESSING → FAILED`뿐이다.
- `READY`와 `FAILED` 문서는 이 등록 흐름에서 다시 변경하지 않는다.

## 7. 오류 계약

기존 Problem Details 형식을 유지하고 다음 오류를 추가한다.

| 상황 | HTTP | code | 저장 상태 |
|---|---:|---|---|
| 요청 전 PDF 형식·암호화·손상 검증 실패 | 400 | `INVALID_PDF` | 문서 미생성 |
| 텍스트가 없거나 추출할 수 없음 | 422 | `PDF_TEXT_UNAVAILABLE` | `FAILED` |
| embedding provider 일시 장애·결과 이상 | 503 | `EMBEDDING_UNAVAILABLE` | `FAILED` |
| 중복 hash | 409 | `DUPLICATE_DOCUMENT` | 기존 문서 유지 |
| PROCESSING 생성 전 DB 장애 | 503 | `DATABASE_UNAVAILABLE` | 문서 미생성 |
| 최종 저장 DB 장애 | 503 | `DATABASE_UNAVAILABLE` | 가능한 경우 `FAILED`, chunk 0개 |

클라이언트 응답과 `failure_reason`은 원인 분류와 짧은 설명만 포함한다. provider 응답 본문, stack trace, API key, PDF 본문은 노출하지 않는다.

## 8. API와 설정 변경

`POST /api/documents`의 요청 형식과 `201` 응답 DTO는 바꾸지 않는다. 의미만 임시 `PROCESSING` 등록에서 완전한 동기 ingestion으로 변경한다.

```json
{
  "id": 1,
  "title": "컴퓨터공학부 졸업학점",
  "status": "READY",
  "pageCount": 12,
  "chunkCount": 34,
  "createdAt": "2026-09-30T12:00:00+09:00"
}
```

추가 설정은 다음과 같다.

```yaml
hsu:
  ingestion:
    embedding-batch-size: ${HSU_EMBEDDING_BATCH_SIZE:64}
    embedding-max-attempts: ${HSU_EMBEDDING_MAX_ATTEMPTS:3}
    embedding-retry-initial-interval: ${HSU_EMBEDDING_RETRY_INITIAL_INTERVAL:500ms}
    embedding-retry-multiplier: ${HSU_EMBEDDING_RETRY_MULTIPLIER:2.0}
    embedding-retry-max-interval: ${HSU_EMBEDDING_RETRY_MAX_INTERVAL:3s}
```

batch 크기는 1 이상이어야 한다. 기존 `hsu.embedding.dimensions`, chunking 설정과 multipart 20MB 제한은 그대로 사용한다.

Swagger 설명은 extraction, chunking, embedding과 저장이 요청 안에서 완료되며 성공 시 `READY`를 반환한다는 내용으로 수정한다. GET 목록은 기존 DTO를 유지하고 DB의 실제 chunk 수를 보여준다.

## 9. 테스트 전략

### 단위 테스트

- embedding adapter가 설정한 batch 경계대로 호출한다.
- 여러 batch의 결과 순서를 보존한다.
- 결과 개수 불일치, 잘못된 차원과 NaN/Infinity를 거부한다.
- document metadata가 `ChunkMetadata`로 정확히 정규화된다.
- 추출·chunking·embedding 실패가 올바른 application 예외로 변환된다.

### application service 테스트

- 성공 시 `createProcessing → extract → chunk → embed → complete` 순서로 호출한다.
- 각 처리 단계 실패 시 `fail`을 호출하고 `complete`를 호출하지 않는다.
- PROCESSING 생성 실패 시 `fail`을 호출하지 않는다.
- 중복 문서는 추출과 embedding 전에 거부한다.

### PostgreSQL 통합 테스트

- 합성 텍스트 PDF 등록 후 응답이 `READY`이고 페이지·chunk 수가 정확하다.
- 저장된 vector 차원이 1536이고 chunk index, 페이지 범위, metadata가 일치한다.
- GET 목록의 chunk 수가 실제 저장 수와 같다.
- embedding 실패 후 문서는 `FAILED`이고 chunk는 0개다.
- 최종 chunk 저장 실패 시 chunk와 `READY` update가 모두 rollback된다.
- 같은 파일 재등록은 `409`다.

테스트 profile은 가짜 `ChunkEmbeddingClient` 또는 mock `EmbeddingModel`을 사용한다. 같은 입력에는 결정적인 1536차원 vector를 반환하며 네트워크를 사용하지 않는다. 실제 OpenAI smoke test는 기본 test task에서 제외하고 별도 profile로만 실행한다.

## 10. 완료 조건

- `POST /api/documents`가 실제 PDF를 처리해 `READY`, 페이지 수와 chunk 수를 반환한다.
- `document_chunks`에 본문, 페이지 범위, 순번, 제목, metadata와 1536차원 embedding이 저장된다.
- 어떤 처리 단계가 실패해도 해당 문서의 검색 가능한 부분 chunk가 남지 않는다.
- `GET /api/documents`가 실제 상태와 chunk 수를 반환한다.
- API 오류와 Swagger 문서가 새 동작을 설명한다.
- 전체 기본 테스트가 OpenAI API key와 외부 호출 없이 통과한다.
