# PDF Extraction and Structure-First Chunking Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** PDFBox로 1-based 페이지 텍스트를 안전하게 추출하고, 문서 구조와 페이지·metadata를 보존하는 500/50 토큰 chunk를 결정적으로 생성한다.

**Architecture:** `ingestion.pdf`는 PDF bytes를 `List<ExtractedPage>`로 바꾸고 실패 원인을 타입으로 반환한다. `ingestion.chunk`는 구조 파싱, 토큰 제한 분할, chunk 조립을 분리하고 `HeadingParagraphChunker`가 이를 조합해 저장 전 단계의 `DocumentChunkDraft`를 만든다.

**Tech Stack:** Java 25, Spring Boot 4.1.1, Apache PDFBox 3.0.8, Spring AI 2.0.1 `JTokkitTokenCountEstimator`, JUnit 5, AssertJ, Gradle Wrapper

**Spec:** `docs/superpowers/specs/2026-09-30-pdf-extraction-chunking-design.md`

## Global Constraints

- 추출 페이지 번호는 PDF와 같은 1-based 값이며 빈 중간 페이지도 결과에 남긴다.
- 텍스트 정규화는 CRLF/CR을 LF로, NBSP를 일반 공백으로 바꾸고 줄 끝·페이지 바깥 공백만 제거한다.
- 암호화 PDF는 `ENCRYPTED`, 손상·0페이지 PDF는 `CORRUPTED`, 문자·숫자 텍스트가 전혀 없는 문서는 `NO_TEXT`로 실패한다.
- OCR, 범용 표 복원, 반복 머리글·바닥글 삭제, embedding, DB 저장, API 연결은 이 계획의 범위가 아니다.
- chunk 최대 크기는 500 토큰, overlap 상한은 50 토큰, 알고리즘 버전은 `heading-paragraph-v1`이다.
- 토큰 계산은 `CL100K_BASE`를 지정한 `JTokkitTokenCountEstimator`를 사용한다.
- 모든 chunk의 최종 `content`를 다시 계산한 값이 `tokenCount`와 같고 500 이하이어야 한다.
- 새 제목 경계에서는 이전 제목 영역의 overlap을 적용하지 않는다.
- 입력 페이지 번호는 1부터 연속 증가해야 하며 같은 입력·metadata·설정은 record 값까지 같은 결과를 만든다.
- 현재 workspace에는 `.git`이 없다. 각 commit 단계는 먼저 `git rev-parse --is-inside-work-tree`를 확인하고, false이면 파일을 손대지 않은 채 “Git 저장소 아님”으로 기록하고 다음 단계로 진행한다.

## Review Focus

- null 또는 0-byte PDF 입력은 런타임 NPE 대신 `CORRUPTED`로 실패해야 한다. Task 1의 `rejects_null_and_empty_pdf_bytes_as_corrupted`가 고정한다.
- 중간 빈 페이지가 있는 PDF는 뒤 페이지 번호를 당기지 않아야 한다. Task 1의 `preserves_blank_page_and_one_based_page_numbers`가 고정한다.
- 단일 문장과 제목이 500 토큰보다 길고 한글 supplementary code point를 포함해도 문자가 손상되지 않아야 한다. Task 4의 `splits_oversized_text_on_code_point_boundaries_within_limit`가 고정한다.
- 제목 전환 직전에 chunk가 찬 경우 이전 절 overlap이 새 절에 섞이지 않아야 한다. Task 5의 `does_not_carry_overlap_across_heading_boundary`가 고정한다.
- 빈 목록, null metadata, 중복·누락·역순 페이지 번호는 조용한 오염 대신 정의된 결과나 명확한 예외를 내야 한다. Task 5의 `validates_page_sequence_and_required_metadata`가 고정한다.

---

### Task 1: 페이지별 PDF 추출기와 실패 모델

**Files:**
- Create: `backend/src/main/java/com/hanshin/hsu_guide/ingestion/pdf/ExtractedPage.java`
- Create: `backend/src/main/java/com/hanshin/hsu_guide/ingestion/pdf/PdfTextExtractor.java`
- Create: `backend/src/main/java/com/hanshin/hsu_guide/ingestion/pdf/PdfExtractionFailure.java`
- Create: `backend/src/main/java/com/hanshin/hsu_guide/ingestion/pdf/PdfExtractionException.java`
- Create: `backend/src/main/java/com/hanshin/hsu_guide/ingestion/pdf/PdfBoxTextExtractor.java`
- Test: `backend/src/test/java/com/hanshin/hsu_guide/ingestion/pdf/PdfBoxTextExtractorTest.java`

**Interfaces:**
- Consumes: PDF bytes accepted by Apache PDFBox 3.0.8.
- Produces: `record ExtractedPage(int pageNumber, String text)`, `interface PdfTextExtractor { List<ExtractedPage> extract(byte[] pdfBytes); }`, `enum PdfExtractionFailure { ENCRYPTED, CORRUPTED, NO_TEXT }`, and `PdfExtractionException.failure()`.

- [ ] **Step 1: Write failing happy-path and page-preservation tests**

  Add `extracts_each_page_in_one_based_order` and `preserves_blank_page_and_one_based_page_numbers`. Generate PDFs in memory with PDFBox; assert exact page numbers `[1, 2, 3]`, meaningful text on pages 1 and 3, and `""` on page 2. Add text containing CRLF-like line breaks and NBSP where practical, then assert the normalization contract without collapsing internal newlines.

- [ ] **Step 2: Run the happy-path tests and verify RED**

  Run: `Set-Location backend; .\gradlew.bat test --tests "com.hanshin.hsu_guide.ingestion.pdf.PdfBoxTextExtractorTest.extracts_each_page_in_one_based_order" --tests "com.hanshin.hsu_guide.ingestion.pdf.PdfBoxTextExtractorTest.preserves_blank_page_and_one_based_page_numbers"`

  Expected: FAIL because `PdfBoxTextExtractor` and its result contract do not exist.

- [ ] **Step 3: Implement the extraction contract and minimal happy path**

  Implement `PdfBoxTextExtractor.extract(byte[])`. Open once with `Loader.loadPDF`, use one `PDFTextStripper`, set `startPage == endPage == pageNumber` for each 1-based page, normalize only the values in Global Constraints, preserve empty pages, and close `PDDocument` with try-with-resources.

- [ ] **Step 4: Run the happy-path tests and verify GREEN**

  Run the command from Step 2.

  Expected: both tests PASS.

- [ ] **Step 5: Write failing failure-classification tests**

  Add `rejects_encrypted_pdf`, `rejects_corrupted_pdf`, `rejects_image_only_pdf`, and `rejects_null_and_empty_pdf_bytes_as_corrupted`. Assert `PdfExtractionException.failure()` equals `ENCRYPTED`, `CORRUPTED`, `NO_TEXT`, and `CORRUPTED` respectively. Build the encrypted and image-only fixtures in memory; do not add binary fixtures to the repository.

- [ ] **Step 6: Run failure tests and verify RED**

  Run: `Set-Location backend; .\gradlew.bat test --tests "com.hanshin.hsu_guide.ingestion.pdf.PdfBoxTextExtractorTest.rejects*"`

  Expected: FAIL because failure classification and the all-pages text check are incomplete.

- [ ] **Step 7: Implement minimal failure classification**

  Catch PDFBox password/encryption failures before generic `IOException`, map unreadable bytes and 0 pages to `CORRUPTED`, and after all pages are extracted require at least one Unicode letter or digit across the document or throw `NO_TEXT`. Preserve causes for diagnostics without including document content in exception messages.

- [ ] **Step 8: Run the extractor test class**

  Run: `Set-Location backend; .\gradlew.bat test --tests "com.hanshin.hsu_guide.ingestion.pdf.PdfBoxTextExtractorTest"`

  Expected: all tests PASS.

- [ ] **Step 9: Commit when Git is available**

  ```powershell
  git add backend/src/main/java/com/hanshin/hsu_guide/ingestion/pdf backend/src/test/java/com/hanshin/hsu_guide/ingestion/pdf/PdfBoxTextExtractorTest.java
  git commit -m "feat: extract PDF text by page"
  ```

### Task 2: 실제 한신대학교 PDF 회귀검증과 표 관찰 기록

**Files:**
- Create: `backend/src/test/java/com/hanshin/hsu_guide/ingestion/pdf/RealPdfTextExtractionTest.java`
- Create: `docs/PDF_EXTRACTION_OBSERVATIONS.md`

**Interfaces:**
- Consumes: Task 1의 `PdfTextExtractor.extract(byte[])`와 저장소 루트 `docs/*.pdf`.
- Produces: 실제 문서의 페이지·문구 회귀 테스트와 표 추출의 보장 범위/한계 기록.

- [ ] **Step 1: Write real-document page assertions**

  테스트 실행 위치가 `backend/`임을 기준으로 `Path.of("..", "docs", fileName)`을 사용한다. 다음을 개별 테스트로 고정한다.

  - `extracts_leave_and_return_sentences_from_actual_pages`: `휴학.pdf` 1페이지에 `일반휴학은 1년 또는 1학기 단위로 실시하되`와 `6학기`, `복학.pdf` 1페이지에 `휴학자는 그 기간 만료 후 복학해야 합니다`가 포함된다.
  - `extracts_course_registration_heading_from_page_two`: `수강신청.pdf` 2페이지에 `폐강기준`이 포함된다.
  - `extracts_2019_to_2022_graduation_table_values_from_page_one`: 해당 문서 1페이지에 `컴퓨터공학부`, `72`, `36`, `130`이 각각 포함된다.
  - `preserves_year_pages_in_2023_to_2025_graduation_document`: 결과가 3페이지이고 각 페이지가 각각 `2023`, `2024`, `2025`를 포함한다.

- [ ] **Step 2: Run the actual-document tests**

  Run: `Set-Location backend; .\gradlew.bat test --tests "com.hanshin.hsu_guide.ingestion.pdf.RealPdfTextExtractionTest"`

  Expected: all assertions PASS. 실패하면 PDFBox의 실제 출력만 확인해 공백 차이에 강한 짧은 의미 구절로 assertion을 조정하되 페이지 번호와 숫자 의미는 약화하지 않는다.

- [ ] **Step 3: Document extraction observations**

  `docs/PDF_EXTRACTION_OBSERVATIONS.md`에 문서명, 확인 페이지, 확인 문구/값, 관찰 결과를 표로 기록한다. 졸업학점 표는 학과명·숫자·페이지는 추출되지만 병합 셀과 다단 헤더의 행·열 관계는 보장하지 않는다고 명시하고, OCR과 표 전용 추출은 이번 범위 밖이라고 적는다.

- [ ] **Step 4: Verify the report matches executable assertions**

  Run: `rg -n "휴학|복학|폐강기준|컴퓨터공학부|2019|2023|행.열|OCR" docs/PDF_EXTRACTION_OBSERVATIONS.md backend/src/test/java/com/hanshin/hsu_guide/ingestion/pdf/RealPdfTextExtractionTest.java`

  Expected: 각 보장과 한계가 테스트 또는 문서에 한 번 이상 나타난다.

- [ ] **Step 5: Commit when Git is available**

  ```powershell
  git add backend/src/test/java/com/hanshin/hsu_guide/ingestion/pdf/RealPdfTextExtractionTest.java docs/PDF_EXTRACTION_OBSERVATIONS.md
  git commit -m "test: verify extraction against source PDFs"
  ```

### Task 3: Chunk 모델, 설정과 토큰 계산 계약

**Files:**
- Create: `backend/src/main/java/com/hanshin/hsu_guide/ingestion/chunk/ChunkMetadata.java`
- Create: `backend/src/main/java/com/hanshin/hsu_guide/ingestion/chunk/DocumentChunkDraft.java`
- Create: `backend/src/main/java/com/hanshin/hsu_guide/ingestion/chunk/DocumentChunker.java`
- Create: `backend/src/main/java/com/hanshin/hsu_guide/ingestion/chunk/ChunkTokenCounter.java`
- Create: `backend/src/main/java/com/hanshin/hsu_guide/ingestion/chunk/JTokkitChunkTokenCounter.java`
- Create: `backend/src/main/java/com/hanshin/hsu_guide/ingestion/chunk/ChunkingProperties.java`
- Create: `backend/src/main/java/com/hanshin/hsu_guide/ingestion/chunk/ChunkingConfiguration.java`
- Modify: `backend/src/main/resources/application.yaml`
- Test: `backend/src/test/java/com/hanshin/hsu_guide/ingestion/chunk/ChunkingContractTest.java`
- Modify: `backend/src/test/java/com/hanshin/hsu_guide/HsuGuideApplicationTests.java`

**Interfaces:**
- Consumes: `List<ExtractedPage>`, existing `DocumentType`, Spring configuration, and `JTokkitTokenCountEstimator`.
- Produces: `DocumentChunker.chunk(List<ExtractedPage>, ChunkMetadata)`, immutable `DocumentChunkDraft`, validated `ChunkingProperties`, and `ChunkTokenCounter.count(String)`.

- [ ] **Step 1: Write failing model and validation tests**

  Add tests that construct a complete `ChunkMetadata`, verify all nullable values survive record equality, and verify `DocumentChunkDraft` rejects blank content, null metadata, blank algorithm version, negative index/token count, page numbers below 1, and `pageEnd < pageStart`. Add property tests for `maxTokens=500`, `overlapTokens=50`, `algorithmVersion="heading-paragraph-v1"`, plus rejection of non-positive maximum, negative overlap, overlap greater than or equal to maximum, and blank version.

- [ ] **Step 2: Run contract tests and verify RED**

  Run: `Set-Location backend; .\gradlew.bat test --tests "com.hanshin.hsu_guide.ingestion.chunk.ChunkingContractTest"`

  Expected: FAIL because the contracts do not exist.

- [ ] **Step 3: Implement immutable contracts**

  Define `ChunkMetadata` with the ten fields in the spec using `DocumentType`, `Integer`, `LocalDate`, and `String`. Define `DocumentChunkDraft(String content, String heading, int pageStart, int pageEnd, int chunkIndex, int tokenCount, ChunkMetadata metadata, String algorithmVersion)` and its invariant checks. Define `DocumentChunker` and `ChunkTokenCounter` interfaces with the signatures in Interfaces.

- [ ] **Step 4: Implement settings and CL100K token counter**

  Define `@ConfigurationProperties(prefix = "hsu.chunking")` `ChunkingProperties(int maxTokens, int overlapTokens, String algorithmVersion)` with Jakarta validation plus the cross-field invariant. Implement `JTokkitChunkTokenCounter` by constructing `JTokkitTokenCountEstimator(EncodingType.CL100K_BASE)` and delegating `count`. Add `ChunkingConfiguration` with `@EnableConfigurationProperties(ChunkingProperties.class)` and a `ChunkTokenCounter` bean; the `DocumentChunker` bean is added in Task 5.

- [ ] **Step 5: Add exact application defaults and context assertion**

  Under `hsu.chunking` in `application.yaml`, add environment-overridable values with defaults `500`, `50`, and `heading-paragraph-v1`. Autowire `ChunkingProperties` in `HsuGuideApplicationTests` and assert those three resolved values.

- [ ] **Step 6: Run focused contract and context tests**

  Run: `Set-Location backend; .\gradlew.bat test --tests "com.hanshin.hsu_guide.ingestion.chunk.ChunkingContractTest" --tests "com.hanshin.hsu_guide.HsuGuideApplicationTests"`

  Expected: all tests PASS and the application context binds the exact defaults.

- [ ] **Step 7: Commit when Git is available**

  ```powershell
  git add backend/src/main/java/com/hanshin/hsu_guide/ingestion/chunk backend/src/main/resources/application.yaml backend/src/test/java/com/hanshin/hsu_guide/ingestion/chunk/ChunkingContractTest.java backend/src/test/java/com/hanshin/hsu_guide/HsuGuideApplicationTests.java
  git commit -m "feat: define chunking contracts and settings"
  ```

### Task 4: 구조 파서와 토큰 제한 text unit 분할

**Files:**
- Create: `backend/src/main/java/com/hanshin/hsu_guide/ingestion/chunk/TextUnit.java`
- Create: `backend/src/main/java/com/hanshin/hsu_guide/ingestion/chunk/HeadingDetector.java`
- Create: `backend/src/main/java/com/hanshin/hsu_guide/ingestion/chunk/StructuralTextParser.java`
- Create: `backend/src/main/java/com/hanshin/hsu_guide/ingestion/chunk/TokenBoundTextSplitter.java`
- Test: `backend/src/test/java/com/hanshin/hsu_guide/ingestion/chunk/StructuralTextParserTest.java`
- Test: `backend/src/test/java/com/hanshin/hsu_guide/ingestion/chunk/TokenBoundTextSplitterTest.java`

**Interfaces:**
- Consumes: Task 1의 `ExtractedPage`, Task 3의 `ChunkTokenCounter`와 `ChunkingProperties`.
- Produces: package-private `TextUnit(String text, String heading, int pageStart, int pageEnd, boolean headingBoundary)`, `boolean HeadingDetector.isHeading(String line, String nextNonBlankLine)`, `List<TextUnit> StructuralTextParser.parse(List<ExtractedPage> pages)`, `List<TextUnit> TokenBoundTextSplitter.split(TextUnit unit, int maxTokens)`, and `List<TextUnit> TokenBoundTextSplitter.suffix(List<TextUnit> units, int maxTokens)`.

- [ ] **Step 1: Write failing structure parsing tests**

  Add `keeps_article_heading_with_following_paragraph`, `recognizes_numbered_and_short_standalone_headings`, `does_not_promote_long_sentence_to_heading`, and `preserves_source_page_on_every_unit`. Use headings `제42조 졸업요건`, `1. 수강신청`, and `폐강기준`; assert the detected heading is carried by following units until the next heading and that the new heading unit has `headingBoundary=true`.

- [ ] **Step 2: Run parser tests and verify RED**

  Run: `Set-Location backend; .\gradlew.bat test --tests "com.hanshin.hsu_guide.ingestion.chunk.StructuralTextParserTest"`

  Expected: FAIL because parser classes do not exist.

- [ ] **Step 3: Implement heading detection and structural parsing**

  Implement the three heading classes from the spec: Korean chapter/article pattern, numbered short line, and a standalone line of at most 40 code points with no terminal sentence punctuation and a following body line. Split paragraphs on one or more blank lines, keep page number on every unit, and retain the active heading until another heading boundary.

- [ ] **Step 4: Run parser tests and verify GREEN**

  Run the command from Step 2.

  Expected: all parser tests PASS.

- [ ] **Step 5: Write failing token-bound splitting tests**

  Add `prefers_sentence_boundaries_for_oversized_paragraph`, `splits_oversized_text_on_code_point_boundaries_within_limit`, and `returns_longest_suffix_not_exceeding_overlap_limit`. Assert every result is nonblank, retains heading/page metadata, is at most 500 tokens, concatenates back to the original non-overlap text after separator normalization, and does not contain an unpaired surrogate. Include a supplementary Unicode code point in the oversized input.

- [ ] **Step 6: Run splitter tests and verify RED**

  Run: `Set-Location backend; .\gradlew.bat test --tests "com.hanshin.hsu_guide.ingestion.chunk.TokenBoundTextSplitterTest"`

  Expected: FAIL because token splitting is not implemented.

- [ ] **Step 7: Implement sentence-first, code-point-safe token splitting**

  Split oversized paragraphs on deterministic sentence terminators and newline boundaries first. For a still-oversized segment, binary-search Unicode code point offsets for the longest nonblank prefix whose counted size is at most `maxTokens`; always advance by at least one code point or throw an explicit invalid-configuration error. Implement suffix selection with the same counter and boundary preference.

- [ ] **Step 8: Run Task 4 tests**

  Run: `Set-Location backend; .\gradlew.bat test --tests "com.hanshin.hsu_guide.ingestion.chunk.StructuralTextParserTest" --tests "com.hanshin.hsu_guide.ingestion.chunk.TokenBoundTextSplitterTest"`

  Expected: all tests PASS.

- [ ] **Step 9: Commit when Git is available**

  ```powershell
  git add backend/src/main/java/com/hanshin/hsu_guide/ingestion/chunk backend/src/test/java/com/hanshin/hsu_guide/ingestion/chunk/StructuralTextParserTest.java backend/src/test/java/com/hanshin/hsu_guide/ingestion/chunk/TokenBoundTextSplitterTest.java
  git commit -m "feat: parse document structure for chunking"
  ```

### Task 5: Chunk 조립, overlap, wiring과 최종 검증

**Files:**
- Create: `backend/src/main/java/com/hanshin/hsu_guide/ingestion/chunk/HeadingParagraphChunker.java`
- Modify: `backend/src/main/java/com/hanshin/hsu_guide/ingestion/chunk/ChunkingConfiguration.java`
- Test: `backend/src/test/java/com/hanshin/hsu_guide/ingestion/chunk/HeadingParagraphChunkerTest.java`
- Modify: `docs/PLAN.md`
- Modify: `docs/superpowers/specs/2026-09-30-pdf-extraction-chunking-design.md`

**Interfaces:**
- Consumes: Tasks 3-4의 `DocumentChunker`, `StructuralTextParser`, `TokenBoundTextSplitter`, `ChunkTokenCounter`, `ChunkingProperties`, `DocumentChunkDraft`, and `ChunkMetadata`.
- Produces: configured `DocumentChunker` bean and deterministic `List<DocumentChunkDraft>` ready for the later embedding/storage phase.

- [ ] **Step 1: Write failing basic assembly tests**

  Add `keeps_heading_and_first_body_in_same_chunk`, `never_exceeds_max_tokens_and_reports_exact_count`, `assigns_zero_based_indexes`, and `copies_metadata_and_algorithm_version_to_every_chunk`. Use a small test configuration where useful, plus one test with the production 500/50 values.

- [ ] **Step 2: Run basic assembly tests and verify RED**

  Run: `Set-Location backend; .\gradlew.bat test --tests "com.hanshin.hsu_guide.ingestion.chunk.HeadingParagraphChunkerTest.keeps_heading_and_first_body_in_same_chunk" --tests "com.hanshin.hsu_guide.ingestion.chunk.HeadingParagraphChunkerTest.never_exceeds_max_tokens_and_reports_exact_count" --tests "com.hanshin.hsu_guide.ingestion.chunk.HeadingParagraphChunkerTest.assigns_zero_based_indexes" --tests "com.hanshin.hsu_guide.ingestion.chunk.HeadingParagraphChunkerTest.copies_metadata_and_algorithm_version_to_every_chunk"`

  Expected: FAIL because the assembler does not exist.

- [ ] **Step 3: Implement minimal structural assembly**

  Parse pages, split any oversized unit, then greedily append units while the final rendered content remains within `maxTokens`. Render the active heading once in `content` when it is not already the unit text; set the separate `heading` field to the active value. Finalize nonblank chunks with exact token count, 0-based index, copied metadata and algorithm version.

- [ ] **Step 4: Run basic assembly tests and verify GREEN**

  Run the command from Step 2.

  Expected: all four tests PASS.

- [ ] **Step 5: Write failing overlap, page-range and validation tests**

  Add these tests:

  - `adds_at_most_configured_overlap_within_total_limit`: adjacent same-heading chunks share a nonblank suffix/prefix and overlap is at most 50 tokens.
  - `does_not_carry_overlap_across_heading_boundary`: text from `제1조` is absent from the first `제2조` chunk except if it appears in the new source itself.
  - `preserves_page_range_including_overlap`: a chunk using source text from pages 12 and 13 reports `pageStart=12`, `pageEnd=13`.
  - `is_deterministic_for_same_input_and_settings`: two results compare equal as lists of records.
  - `validates_page_sequence_and_required_metadata`: empty page list returns an empty list; null list, null page, null metadata, page 0, duplicate, missing, and descending page numbers throw `IllegalArgumentException` with no partial result.

- [ ] **Step 6: Run the new tests and verify RED**

  Run: `Set-Location backend; .\gradlew.bat test --tests "com.hanshin.hsu_guide.ingestion.chunk.HeadingParagraphChunkerTest"`

  Expected: at least the overlap and page-sequence tests FAIL.

- [ ] **Step 7: Implement overlap, page range and input validation**

  Carry a suffix of at most `overlapTokens` only between chunks with the same active heading, shrink it if final content would exceed `maxTokens`, and include overlap units in min/max page calculation. Validate the complete input before producing output. Preserve encounter order and avoid unordered maps/sets in result construction.

- [ ] **Step 8: Wire the application bean**

  Add a `DocumentChunker` bean in `ChunkingConfiguration` that constructs `StructuralTextParser`, `TokenBoundTextSplitter`, and `HeadingParagraphChunker` from `ChunkingProperties` and `ChunkTokenCounter`. Extend `HsuGuideApplicationTests` to assert that `DocumentChunker` is available.

- [ ] **Step 9: Run all ingestion tests and context test**

  Run: `Set-Location backend; .\gradlew.bat test --tests "com.hanshin.hsu_guide.ingestion.*" --tests "com.hanshin.hsu_guide.HsuGuideApplicationTests"`

  Expected: PDF synthetic tests, all actual-document assertions, all chunker tests, and application context PASS.

- [ ] **Step 10: Update phase documentation**

  In `docs/PLAN.md`, mark page extraction and chunking complete only after Step 9 passes, record the exact 500/50/version defaults, and link `docs/PDF_EXTRACTION_OBSERVATIONS.md`. In the design spec, change 상태 from `검토 대기` to `구현 완료` and add a short verification section containing the final test command and result count; do not claim DB/API ingestion is connected.

- [ ] **Step 11: Run the complete backend suite**

  Run: `Set-Location backend; .\gradlew.bat clean test`

  Expected: Gradle `BUILD SUCCESSFUL`, 0 failed tests, and no skipped ingestion tests. Capture the exact test count from `backend/build/test-results/test/*.xml` for the final report.

- [ ] **Step 12: Review generated changes and source PDF hygiene**

  Run: `rg --files tmp/pdfs backend/build docs | Sort-Object` and inspect the changed-file list. Remove only the three known generated previews `tmp/pdfs/leave-page-1.png`, `tmp/pdfs/registration-page-1.png`, and `tmp/pdfs/graduation-page-1.png` after resolving each absolute path under the workspace; never remove source PDFs. Confirm no extracted full document text, secret, or generated binary was added to source directories.

- [ ] **Step 13: Commit when Git is available**

  ```powershell
  git add backend/src/main/java/com/hanshin/hsu_guide/ingestion/chunk backend/src/test/java/com/hanshin/hsu_guide/ingestion/chunk/HeadingParagraphChunkerTest.java backend/src/test/java/com/hanshin/hsu_guide/HsuGuideApplicationTests.java docs/PLAN.md docs/superpowers/specs/2026-09-30-pdf-extraction-chunking-design.md
  git commit -m "feat: add deterministic structure-first chunking"
  ```
