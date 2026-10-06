# Document Ingestion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 등록된 PDF를 페이지 추출, 구조 우선 chunking, batch embedding, 원자적 PostgreSQL 저장까지 동기 처리하고 성공 시 `READY` 문서와 실제 페이지·chunk 수를 반환한다.

**Architecture:** `DocumentService`가 transaction 밖에서 ingestion을 orchestration하고, `ChunkEmbeddingClient`가 Spring AI를 격리한다. `DocumentIngestionStore`의 `REQUIRES_NEW` 연산이 `PROCESSING` 생성, chunk 전체 저장과 `READY` 확정, 실패 보상을 각각 짧은 transaction으로 수행한다.

**Tech Stack:** Java 25, Spring Boot 4.1.1, Spring AI 2.0.1, Apache PDFBox 3.0.8, Spring JDBC, PostgreSQL 18 + pgvector 0.8.6, Flyway, JUnit 5, Mockito, AssertJ, MockMvc, Testcontainers, Gradle Wrapper

**Spec:** `docs/superpowers/specs/2026-09-30-document-ingestion-design.md`

## Global Constraints

- `POST /api/documents`는 동기 처리하며 성공 시 `201 Created`, `READY`, `pageCount`, `chunkCount`를 반환한다.
- OpenAI embedding 호출은 DB transaction 밖에서 수행한다.
- chunk 전체 insert와 `PROCESSING → READY` update는 하나의 transaction에서 함께 commit 또는 rollback한다.
- 실패 보상은 별도 transaction에서 chunk를 제거하고 문서를 `FAILED`로 바꾼다.
- 같은 file hash는 `PROCESSING`, `READY`, `FAILED` 상태와 관계없이 `409 Conflict`다.
- embedding batch 기본값은 64, vector 차원은 1536이다.
- OpenAI SDK retry는 0이며 adapter의 단일 retry 정책이 총 3회, 500ms 시작, 배수 2, 최대 3초를 적용한다.
- PDF 본문, API key, provider 응답 본문과 전체 vector를 오류 응답이나 로그에 기록하지 않는다.
- 기본 테스트는 실제 OpenAI 네트워크 호출 없이 통과한다.
- 비동기 queue, OCR, vector 검색, 실패 문서 재처리 API는 범위 밖이다.
- 현재 workspace에는 `.git`이 없다. 각 commit 단계는 `git rev-parse --is-inside-work-tree`가 false이면 `.superpowers/sdd/2026-09-30-document-ingestion/progress.md`에 검증 결과만 기록한다.

## Review Focus

- embedding 결과 수가 입력보다 적거나 많으면 chunk와 잘못 결합하지 말고 `EmbeddingFailureException`으로 실패해야 한다. Task 1의 `rejects_result_count_mismatch`가 고정한다.
- 1536이 아닌 차원, null vector, NaN 또는 Infinity가 포함된 vector는 DB에 도달하지 않아야 한다. Task 1의 `rejects_invalid_vectors_before_persistence`가 고정한다.
- 두 번째 chunk insert가 실패하면 첫 번째 chunk와 `READY` update도 함께 rollback되어야 한다. Task 2의 `rolls_back_all_chunks_and_ready_transition_when_batch_insert_fails`가 고정한다.
- ingestion 실패를 기록하는 DB 보상까지 실패해도 최초 처리 예외를 보존하고 보상 예외를 suppressed로 남겨야 한다. Task 3의 `preserves_original_failure_when_failure_transition_also_fails`가 고정한다.
- 동시에 같은 hash를 등록하면 unique constraint 위반을 노출하지 않고 둘 중 하나만 생성되며 다른 요청은 `409`여야 한다. Task 4의 `rejects_duplicate_hash_after_first_document_is_ready`와 기존 repository constraint 검증이 고정한다.

---

### Task 1: Batch Embedding Port와 Spring AI Adapter

**Files:**
- Create: `backend/src/main/java/com/hanshin/hsu_guide/ingestion/embedding/ChunkEmbeddingClient.java`
- Create: `backend/src/main/java/com/hanshin/hsu_guide/ingestion/embedding/EmbeddingFailureException.java`
- Create: `backend/src/main/java/com/hanshin/hsu_guide/ingestion/embedding/IngestionProperties.java`
- Create: `backend/src/main/java/com/hanshin/hsu_guide/ingestion/embedding/EmbeddingConfiguration.java`
- Create: `backend/src/main/java/com/hanshin/hsu_guide/ingestion/embedding/SpringAiChunkEmbeddingClient.java`
- Modify: `backend/src/main/resources/application.yaml`
- Modify: `backend/src/test/resources/application-test.yaml`
- Test: `backend/src/test/java/com/hanshin/hsu_guide/ingestion/embedding/SpringAiChunkEmbeddingClientTest.java`

**Interfaces:**
- Consumes: Spring AI `EmbeddingModel.embed(List<String>)`, `hsu.ingestion.embedding-batch-size`, and `hsu.embedding.dimensions`.
- Produces: `interface ChunkEmbeddingClient { List<float[]> embed(List<String> contents); }`, validated vectors in input order, and `EmbeddingFailureException` for provider or validation failure.

- [ ] **Step 1: Write failing batching and ordering tests**

  Add `embeds_contents_in_configured_batches_and_preserves_order` and `returns_empty_without_calling_model`. With batch size 2 and five inputs, assert model calls contain `[0..1]`, `[2..3]`, `[4]`, and returned vectors preserve all five positions. Empty input returns `List.of()` and makes zero model calls.

- [ ] **Step 2: Run Task 1 happy-path tests and verify RED**

  Run: `Set-Location backend; .\gradlew.bat test --tests "com.hanshin.hsu_guide.ingestion.embedding.SpringAiChunkEmbeddingClientTest.embeds_contents_in_configured_batches_and_preserves_order" --tests "com.hanshin.hsu_guide.ingestion.embedding.SpringAiChunkEmbeddingClientTest.returns_empty_without_calling_model"`

  Expected: FAIL because the embedding port and adapter do not exist.

- [ ] **Step 3: Implement the port, properties, configuration and minimal adapter**

  Define `IngestionProperties(@Min(1) int embeddingBatchSize)` with prefix `hsu.ingestion`. Implement `SpringAiChunkEmbeddingClient(EmbeddingModel model, int batchSize, int expectedDimensions)` and `List<float[]> embed(List<String> contents)` using stable consecutive sublists. `EmbeddingConfiguration` enables the properties and constructs the port bean.

- [ ] **Step 4: Run the happy-path tests and verify GREEN**

  Run the command from Step 2.

  Expected: both tests PASS.

- [ ] **Step 5: Write failing result-validation tests**

  Add `rejects_result_count_mismatch`, `rejects_invalid_vectors_before_persistence`, and `wraps_provider_failure_without_exposing_provider_message`. Assert count mismatch, null, 1535-length, NaN and Infinity vectors throw `EmbeddingFailureException`. Assert the public exception message is the fixed safe message `문서 embedding을 생성할 수 없습니다.` and does not contain a simulated provider secret.

- [ ] **Step 6: Run validation tests and verify RED**

  Run: `Set-Location backend; .\gradlew.bat test --tests "com.hanshin.hsu_guide.ingestion.embedding.SpringAiChunkEmbeddingClientTest.rejects*" --tests "com.hanshin.hsu_guide.ingestion.embedding.SpringAiChunkEmbeddingClientTest.wraps*"`

  Expected: FAIL because adapter validation and safe exception wrapping are incomplete.

- [ ] **Step 7: Implement vector validation and retry configuration**

  Validate output count, non-null vectors, exact dimension and `Float.isFinite` before returning any batch result. Wrap runtime provider failures in `EmbeddingFailureException` without copying the provider message. Add `hsu.ingestion.embedding-batch-size: ${HSU_EMBEDDING_BATCH_SIZE:64}` and exact `spring.ai.retry` values from Global Constraints.

- [ ] **Step 8: Run Task 1 tests and configuration context test**

  Run: `Set-Location backend; .\gradlew.bat test --tests "com.hanshin.hsu_guide.ingestion.embedding.*" --tests "com.hanshin.hsu_guide.HsuGuideApplicationTests"`

  Expected: PASS; context binds batch size 64 without a real OpenAI call.

- [ ] **Step 9: Commit or record checkpoint**

  If Git is available, commit `feat: add validated batch embedding adapter`. Otherwise record Task 1 test evidence in the execution ledger.

---

### Task 2: 원자적 Document/Chunk Persistence

**Files:**
- Create: `backend/src/main/java/com/hanshin/hsu_guide/ingestion/application/EmbeddedDocumentChunk.java`
- Create: `backend/src/main/java/com/hanshin/hsu_guide/ingestion/application/DocumentIngestionStore.java`
- Modify: `backend/src/main/java/com/hanshin/hsu_guide/document/domain/DocumentRepository.java`
- Modify: `backend/src/main/java/com/hanshin/hsu_guide/document/infrastructure/JdbcDocumentRepository.java`
- Test: `backend/src/test/java/com/hanshin/hsu_guide/document/infrastructure/JdbcDocumentIngestionStoreIntegrationTest.java`

**Interfaces:**
- Consumes: `DocumentCreateCommand`, `DocumentChunkDraft`, one 1536-dimensional `float[]` per draft, existing `documents` and `document_chunks` schema.
- Produces: `record EmbeddedDocumentChunk(DocumentChunkDraft draft, float[] embedding)` and `DocumentIngestionStore.createProcessing`, `complete`, `fail`; `DocumentRepository` retains only hash existence and summary reads.

- [ ] **Step 1: Write failing PROCESSING and READY persistence tests**

  Add `creates_processing_document_in_its_own_transaction` and `stores_all_chunks_and_completes_document_atomically`. Assert create returns `PROCESSING`, null page count and zero chunks. Complete with two distinct drafts, then assert `READY`, page count 2, chunk count 2, ordered content/page/index/heading/token fields, JSON metadata including `algorithmVersion`, and `vector_dims(embedding) = 1536`.

- [ ] **Step 2: Run persistence happy-path tests and verify RED**

  Run: `Set-Location backend; .\gradlew.bat test --tests "com.hanshin.hsu_guide.document.infrastructure.JdbcDocumentIngestionStoreIntegrationTest.creates_processing_document_in_its_own_transaction" --tests "com.hanshin.hsu_guide.document.infrastructure.JdbcDocumentIngestionStoreIntegrationTest.stores_all_chunks_and_completes_document_atomically"`

  Expected: FAIL because the ingestion store and embedded chunk type do not exist.

- [ ] **Step 3: Implement transaction-separated store operations**

  Add exact signatures:

  ```java
  RegisteredDocument createProcessing(DocumentCreateCommand command);
  RegisteredDocument complete(long documentId, int pageCount, List<EmbeddedDocumentChunk> chunks);
  void fail(long documentId, String failureReason);
  ```

  Implement them in `JdbcDocumentRepository` with `@Transactional(propagation = Propagation.REQUIRES_NEW)`. `complete` requires positive page count and non-empty chunks, serializes normalized chunk metadata plus `algorithmVersion` with Jackson, batch inserts via `?::jsonb` and `?::vector`, and conditionally updates only a `PROCESSING` row to `READY` while clearing `failure_reason`.

- [ ] **Step 4: Run persistence happy-path tests and verify GREEN**

  Run the command from Step 2.

  Expected: both tests PASS.

- [ ] **Step 5: Write failing atomicity and failure-transition tests**

  Add `rolls_back_all_chunks_and_ready_transition_when_batch_insert_fails` using duplicate chunk indexes, `marks_processing_document_failed_and_removes_chunks`, and `does_not_transition_non_processing_document`. Assert failed completion leaves status `PROCESSING`, page count null and zero chunks; `fail` writes the supplied safe reason and leaves zero chunks; READY cannot transition to FAILED.

- [ ] **Step 6: Run persistence failure tests and verify RED**

  Run: `Set-Location backend; .\gradlew.bat test --tests "com.hanshin.hsu_guide.document.infrastructure.JdbcDocumentIngestionStoreIntegrationTest.rolls*" --tests "com.hanshin.hsu_guide.document.infrastructure.JdbcDocumentIngestionStoreIntegrationTest.marks*" --tests "com.hanshin.hsu_guide.document.infrastructure.JdbcDocumentIngestionStoreIntegrationTest.does_not*"`

  Expected: FAIL until conditional status transitions, rollback and cleanup are complete.

- [ ] **Step 7: Implement rollback-safe completion and failure compensation**

  Require exactly one row from conditional status updates. Let any insert or update exception roll back `complete`. In `fail`, delete chunks and update only `status = 'PROCESSING'` in the same new transaction. Keep the database unique constraint as the race-safe duplicate guard.

- [ ] **Step 8: Run all Task 2 and migration tests**

  Run: `Set-Location backend; .\gradlew.bat test --tests "com.hanshin.hsu_guide.document.infrastructure.*" --tests "com.hanshin.hsu_guide.DatabaseMigrationIntegrationTest"`

  Expected: PASS, including the existing cosine-distance test.

- [ ] **Step 9: Commit or record checkpoint**

  If Git is available, commit `feat: persist document chunks atomically`. Otherwise record Task 2 test evidence in the execution ledger.

---

### Task 3: 등록 Orchestration과 실패 보상

**Files:**
- Modify: `backend/src/main/java/com/hanshin/hsu_guide/document/application/InspectedPdf.java`
- Modify: `backend/src/main/java/com/hanshin/hsu_guide/document/application/PdfFileInspector.java`
- Modify: `backend/src/main/java/com/hanshin/hsu_guide/document/application/DocumentService.java`
- Create: `backend/src/main/java/com/hanshin/hsu_guide/document/application/PdfTextUnavailableException.java`
- Create: `backend/src/main/java/com/hanshin/hsu_guide/document/application/DocumentEmbeddingUnavailableException.java`
- Test: `backend/src/test/java/com/hanshin/hsu_guide/document/application/DocumentServiceTest.java`

**Interfaces:**
- Consumes: `PdfTextExtractor.extract(byte[])`, `DocumentChunker.chunk(List<ExtractedPage>, ChunkMetadata)`, `ChunkEmbeddingClient.embed(List<String>)`, and Task 2 store operations.
- Produces: `DocumentService.register(MultipartFile, DocumentMetadataRequest)` returning only a completed `READY` document or throwing a typed sanitized exception after failure compensation; `InspectedPdf` carries defensive PDF bytes.

- [ ] **Step 1: Write failing successful orchestration test**

  Add `registers_document_through_extract_chunk_embed_and_complete`. Stub a two-page inspected PDF, extracted pages, two drafts and two vectors. Verify exact call order `createProcessing → extract → chunk → embed → complete`, verify `ChunkMetadata` matches every normalized request field, and assert returned status/page/chunk counts are `READY`, 2 and 2.

- [ ] **Step 2: Run the success test and verify RED**

  Run: `Set-Location backend; .\gradlew.bat test --tests "com.hanshin.hsu_guide.document.application.DocumentServiceTest.registers_document_through_extract_chunk_embed_and_complete"`

  Expected: FAIL because `DocumentService` still stops at PROCESSING.

- [ ] **Step 3: Implement the success path without a service-wide transaction**

  Remove `@Transactional` from `register`. Extend `InspectedPdf` to carry PDF bytes with defensive construction/access. Build `DocumentCreateCommand` and `ChunkMetadata` from the normalized request, create PROCESSING, extract pages, create chunks, embed chunk contents, pair drafts and vectors by index, then call `complete(documentId, pages.size(), embeddedChunks)`.

- [ ] **Step 4: Run the success test and verify GREEN**

  Run the command from Step 2.

  Expected: PASS.

- [ ] **Step 5: Write failing compensation and exception tests**

  Add `marks_failed_when_pdf_has_no_text`, `marks_failed_when_embedding_fails`, `marks_failed_when_completion_fails`, `does_not_mark_failed_when_processing_insert_fails`, `rejects_duplicate_before_extraction`, and `preserves_original_failure_when_failure_transition_also_fails`. Assert fixed failure reasons, no downstream calls after each failure, and that a compensation exception is attached with `addSuppressed` while the original exception type remains primary.

- [ ] **Step 6: Run compensation tests and verify RED**

  Run: `Set-Location backend; .\gradlew.bat test --tests "com.hanshin.hsu_guide.document.application.DocumentServiceTest.marks*" --tests "com.hanshin.hsu_guide.document.application.DocumentServiceTest.does_not*" --tests "com.hanshin.hsu_guide.document.application.DocumentServiceTest.rejects*" --tests "com.hanshin.hsu_guide.document.application.DocumentServiceTest.preserves*"`

  Expected: FAIL because errors are not translated and compensated yet.

- [ ] **Step 7: Implement safe failure mapping and compensation**

  Map `PdfExtractionException` and an empty draft list to `PdfTextUnavailableException`; map `EmbeddingFailureException` to `DocumentEmbeddingUnavailableException`; preserve `DataAccessException` for the existing 503 handler. After PROCESSING exists, catch runtime processing failures, call `fail(id, safeReason)`, attach any compensation failure as suppressed, and rethrow the original mapped failure. Do not compensate duplicate or createProcessing failures.

- [ ] **Step 8: Run all DocumentService and existing PDF/chunk tests**

  Run: `Set-Location backend; .\gradlew.bat test --tests "com.hanshin.hsu_guide.document.application.*" --tests "com.hanshin.hsu_guide.ingestion.pdf.*" --tests "com.hanshin.hsu_guide.ingestion.chunk.*"`

  Expected: PASS with no behavior regression in extraction or chunking.

- [ ] **Step 9: Commit or record checkpoint**

  If Git is available, commit `feat: orchestrate synchronous document ingestion`. Otherwise record Task 3 test evidence in the execution ledger.

---

### Task 4: API 오류·Swagger·PostgreSQL 통합 계약

**Files:**
- Modify: `backend/src/main/java/com/hanshin/hsu_guide/common/error/ApiErrorHandler.java`
- Modify: `backend/src/main/java/com/hanshin/hsu_guide/document/api/DocumentController.java`
- Modify: `backend/src/test/java/com/hanshin/hsu_guide/document/api/DocumentApiErrorIntegrationTest.java`
- Modify: `backend/src/test/java/com/hanshin/hsu_guide/document/api/DocumentApiIntegrationTest.java`

**Interfaces:**
- Consumes: Task 3 typed exceptions and Task 1 `ChunkEmbeddingClient` override in tests.
- Produces: `PDF_TEXT_UNAVAILABLE`/422 and `EMBEDDING_UNAVAILABLE`/503 Problem Details; Swagger documents 201/400/409/413/422/503; successful POST and GET expose actual READY state and chunk count.

- [ ] **Step 1: Write failing API success and persistence assertions**

  Replace the blank synthetic PDF helper with text-bearing PDFBox pages. Change `registersPdfAsProcessingAndListsIt` to `registersPdfAsReadyStoresChunksAndListsIt`; override `ChunkEmbeddingClient` with a deterministic, no-network 1536-dimensional fake. Assert `READY`, page count 2, positive chunk count, GET parity, ordered stored chunk fields, JSON metadata, and `vector_dims = 1536`.

- [ ] **Step 2: Run the API success test and verify RED**

  Run: `Set-Location backend; .\gradlew.bat test --tests "com.hanshin.hsu_guide.document.api.DocumentApiIntegrationTest.registersPdfAsReadyStoresChunksAndListsIt"`

  Expected: FAIL against the current PROCESSING-only API behavior.

- [ ] **Step 3: Connect test embedding override and update successful API contract**

  Provide a deterministic primary test bean or Spring test bean override for `ChunkEmbeddingClient`; it must return one unique finite 1536-vector per input without contacting OpenAI. Update success assertions and keep response DTO fields unchanged.

- [ ] **Step 4: Run the API success test and verify GREEN**

  Run the command from Step 2.

  Expected: PASS and database assertions show persisted chunks.

- [ ] **Step 5: Write failing 422, 503, duplicate and OpenAPI tests**

  Add `returns_unprocessable_entity_and_failed_status_for_image_only_pdf`, `returns_service_unavailable_and_failed_status_when_embedding_fails`, and rename/extend duplicate coverage to `rejects_duplicate_hash_after_first_document_is_ready`. Extend the OpenAPI test to assert response entries `422` and `503` and a description that states synchronous READY completion. Extend the MVC error test with controllers throwing both new typed exceptions and assert sanitized code/message/detail/traceId.

- [ ] **Step 6: Run new error-contract tests and verify RED**

  Run: `Set-Location backend; .\gradlew.bat test --tests "com.hanshin.hsu_guide.document.api.DocumentApiIntegrationTest.returns*" --tests "com.hanshin.hsu_guide.document.api.DocumentApiIntegrationTest.rejects_duplicate_hash_after_first_document_is_ready" --tests "com.hanshin.hsu_guide.document.api.DocumentApiIntegrationTest.publishesMultipartContractInOpenApi" --tests "com.hanshin.hsu_guide.document.api.DocumentApiErrorIntegrationTest"`

  Expected: FAIL until handlers and Swagger annotations include the new contract.

- [ ] **Step 7: Implement typed Problem Details and Swagger updates**

  Add handlers mapping `PdfTextUnavailableException` to 422/`PDF_TEXT_UNAVAILABLE` and `DocumentEmbeddingUnavailableException` to 503/`EMBEDDING_UNAVAILABLE`. Update the operation description to say the request completes extraction, chunking, embedding and storage synchronously and returns READY. Add 422 and 503 response annotations.

- [ ] **Step 8: Run all API tests and verify GREEN**

  Run: `Set-Location backend; .\gradlew.bat test --tests "com.hanshin.hsu_guide.document.api.*"`

  Expected: PASS; no test performs a real OpenAI request.

- [ ] **Step 9: Commit or record checkpoint**

  If Git is available, commit `feat: expose completed document ingestion API`. Otherwise record Task 4 test evidence in the execution ledger.

---

### Task 5: 문서화와 전체 회귀 검증

**Files:**
- Modify: `docs/PLAN.md`
- Modify: `backend/src/test/java/com/hanshin/hsu_guide/HsuGuideApplicationTests.java`
- Create during execution: `.superpowers/sdd/2026-09-30-document-ingestion/progress.md`

**Interfaces:**
- Consumes: all contracts from Tasks 1–4.
- Produces: Phase 5 implementation status, configuration binding assertions, and clean full-suite evidence.

- [ ] **Step 1: Add failing configuration contract assertions**

  Inject `IngestionProperties` in `HsuGuideApplicationTests` and assert `embeddingBatchSize() == 64`. Assert `ChunkEmbeddingClient` is present without invoking it.

- [ ] **Step 2: Run the context test and verify RED if configuration is incomplete**

  Run: `Set-Location backend; .\gradlew.bat test --tests "com.hanshin.hsu_guide.HsuGuideApplicationTests"`

  Expected: PASS only if Task 1 configuration is fully wired; otherwise fix the smallest missing binding or bean registration.

- [ ] **Step 3: Update implementation status documentation**

  Mark Phase 5 implemented in `docs/PLAN.md` with the exact synchronous flow, batch size 64, Spring AI retry values, failure statuses, transaction guarantee, and no-network test strategy. Do not mark Phase 6 retrieval work complete.

- [ ] **Step 4: Run the complete test suite from a clean state**

  Run: `Set-Location backend; .\gradlew.bat clean test --rerun-tasks`

  Expected: `BUILD SUCCESSFUL`, zero failures/errors/skips, database vector distance tests still pass, and logs contain no attempted OpenAI HTTP request.

- [ ] **Step 5: Inspect XML test evidence and final data invariants**

  Read `backend/build/test-results/test/TEST-*.xml`; record suite/test/failure/error/skip totals. Confirm every new integration-test cleanup deletes from `documents` so FK cascade also removes chunks. Run the ingestion integration class once more if the aggregate report does not make its execution clear.

- [ ] **Step 6: Commit or record final checkpoint**

  If Git is available, commit `docs: record completed document ingestion phase`. Otherwise complete the execution ledger with per-task RED/GREEN commands and final suite totals.
