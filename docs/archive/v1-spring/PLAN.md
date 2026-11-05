# Implementation Plan: HS Guide MVP

> **아카이브 (v1 Spring 구현 기준)** — 2026-09-30~10-05 Java·Spring Boot 백엔드 시절의 기록이며 내용은 당시 그대로 보존한다. Python 전환은 [MIGRATION_PLAN.md](../../MIGRATION_PLAN.md), 현재 계약은 [SPEC.md](../../SPEC.md)·[SPEC_V2.md](../../SPEC_V2.md)를 본다.

- 상태: 확인된 검색 회귀·제도 혼동·표 행 범위 보완 및 후속 검증 완료
- 최종 수정일: 2026-10-01
- 상위 의도: [INTENT.md](../../INTENT.md)
- 구현 계약: [SPEC.md](../../SPEC.md)

## 1. 현재 상태

아래는 2026-09-30 착수 당시 기록이다. 현재는 ingestion·검색·답변·문서 관리 UI까지 구현했고 최신 보완 상태는 9절에 기록한다.

- `backend/`
  - Java 25 toolchain
  - Spring Boot 4.1.1
  - Spring AI 2.0.1, Web MVC, JDBC, Flyway와 PostgreSQL 드라이버
  - `HsuGuideApplication`, context load 및 pgvector 통합 테스트
- `frontend/`
  - 구현 파일 없음
- `docs/`
  - 본 intent/spec/plan 문서
  - 휴학, 복학, 수강신청, 시험 및 성적, 장학제도, 학번 구간별 졸업학점, 신·편입생 가이드북과 2026 정시 모집요강 PDF 9개 (다전공길잡이는 텍스트가 깨져 Phase 8 이후 제외)
  - 9개 PDF의 공식 원본 URL과 문서 수준 metadata는 `docs/document-metadata.yaml`에 정리됨
  - 표 문서의 상세 텍스트 추출 품질과 학과별 chunk metadata는 아직 검증되지 않음
- Docker Compose 기반 PostgreSQL 18 + pgvector 0.8.6과 Phase 1 migration이 구성되어 있다.
- multipart 문서 등록·목록 API, metadata 검증, SHA-256 중복 방지, Problem Details와 Swagger 문서가 구성되어 있다.
- PDF 본문 처리, ingestion, 검색, 답변 API와 evaluation은 아직 없다.

## 2. 작업 원칙

- 각 단계는 실행 가능한 작은 결과와 검증 증거를 남긴다.
- ingestion과 chat 흐름을 한 번에 구현하지 않고 추출, chunking, 저장, 검색, 생성 순으로 연결한다.
- OpenAI를 호출하지 않는 테스트를 기본 테스트로 유지한다.
- 외부 모델을 사용하는 평가와 비용이 발생하는 실행은 별도 profile 또는 task로 분리한다.
- 새로운 설정값에는 기본값, 환경변수 이름과 검증 규칙을 문서화한다.
- 구현 과정에서 명세와 다른 결정이 필요하면 코드와 함께 `SPEC.md`와 이 계획을 갱신한다.

## 3. 단계별 구현 계획

### Phase 0. 기술 호환성 및 기준선 확인

목표: Java 25, Spring Boot 4.1.1, 선택할 Spring AI 버전과 pgvector 조합이 실제로 빌드 가능한지 가장 먼저 확인한다.

작업:

1. 현재 Gradle wrapper와 `./gradlew test` 기준선을 확인한다.
2. Spring AI BOM 또는 명시 버전을 조사하고 Spring Boot 4.1.1 호환성을 검증한다.
3. embedding 모델과 chat model 후보를 정하고 vector 차원을 기록한다.
4. 로컬 환경변수 이름을 정한다.
   - `OPENAI_API_KEY`
   - `HSU_OPENAI_CHAT_MODEL`
   - `HSU_OPENAI_EMBEDDING_MODEL`
   - DB 접속 정보
5. 결정 결과를 `backend/README.md` 또는 루트 `README.md`에 기록한다.

예상 변경 파일:

- `backend/build.gradle`
- `backend/src/main/resources/application.yaml`
- `backend/src/test/resources/application-test.yaml`
- `README.md` 또는 `backend/README.md`

검증:

```powershell
Set-Location backend
.\gradlew.bat clean test
```

완료 조건:

- 정확한 Spring AI 버전이 고정되어 있다.
- Java 25에서 애플리케이션 context와 기본 테스트가 통과한다.
- 모델 이름과 vector 차원 결정이 문서에 남아 있다.

위험 및 대응:

- Spring Boot 4.1.1과 Spring AI 호환 문제가 확인되면 임의로 여러 버전을 섞지 않는다. 호환 가능한 조합을 결정하고 `SPEC.md`의 기술 버전 계약을 먼저 수정한다.

### Phase 1. PostgreSQL + pgvector 로컬 인프라

목표: 빈 데이터베이스를 한 명령으로 실행하고 애플리케이션이 vector 기능을 확인할 수 있게 한다.

작업:

1. pgvector가 포함된 PostgreSQL 이미지로 `compose.yaml`을 작성한다.
2. health check, volume과 개발용 DB 계정을 설정한다.
3. Flyway를 추가하고 `vector` extension을 활성화하는 migration을 작성한다.
4. `documents`, `document_chunks` 테이블과 index를 생성한다.
5. embedding vector 차원이 설정과 migration에서 일치하는지 시작 시 검증한다.
6. Testcontainers 또는 별도 통합 테스트 DB 전략을 결정한다.

예상 변경 파일:

- `compose.yaml`
- `.env.example`
- `backend/build.gradle`
- `backend/src/main/resources/application.yaml`
- `backend/src/main/resources/db/migration/V1__enable_vector.sql`
- `backend/src/main/resources/db/migration/V2__create_documents.sql`
- `backend/src/main/resources/db/migration/V3__create_document_chunks.sql`
- `backend/src/test/.../DatabaseMigrationIntegrationTest.java`

검증:

```powershell
docker compose up -d
docker compose ps
Set-Location backend
.\gradlew.bat test
```

완료 조건:

- 새 DB에서 migration이 자동 적용된다.
- `vector` extension과 vector 컬럼이 존재한다.
- 테스트 데이터의 vector 거리 정렬을 통합 테스트로 확인한다.

위험 및 대응:

- vector index는 데이터가 매우 적을 때 성능 의미가 작다. 정확성을 먼저 검증하고 index 종류 및 파라미터는 실제 데이터 분포를 본 뒤 조정한다.

### Phase 2. 문서 도메인과 등록 API 골격

목표: PDF 처리 전에도 문서 metadata의 입력, 검증, 상태와 목록 응답 계약을 고정한다.

작업:

1. Document entity/model, status와 document type을 정의한다.
2. 등록 metadata DTO와 목록/상세 응답 DTO를 정의한다.
3. Bean Validation으로 제목, URL, 연도 범위와 파일 제한을 검증한다.
4. SHA-256 등 안정적인 file hash를 계산하고 중복 등록을 막는다.
5. Problem Details 기반 전역 예외 처리를 추가한다.
6. Swagger/OpenAPI에 multipart 요청과 응답 예시를 노출한다.
7. 아직 ingestion이 연결되지 않은 부분은 명시적 서비스 인터페이스로 분리한다.

예상 패키지/파일:

- `backend/src/main/java/com/hanshin/hsu_guide/document/api/`
- `backend/src/main/java/com/hanshin/hsu_guide/document/application/`
- `backend/src/main/java/com/hanshin/hsu_guide/document/domain/`
- `backend/src/main/java/com/hanshin/hsu_guide/document/infrastructure/`
- `backend/src/main/java/com/hanshin/hsu_guide/common/error/`
- `backend/src/test/java/com/hanshin/hsu_guide/document/`

검증:

- 유효한 multipart metadata 요청 테스트
- PDF가 아닌 파일, 누락 metadata, 잘못된 연도와 URL 거부 테스트
- 동일 hash 중복 등록 `409` 테스트
- 목록 최신순 및 민감/대용량 필드 미노출 테스트

완료 조건:

- `/api/documents`의 요청·응답과 오류 형태가 `SPEC.md`와 일치한다.
- OpenAPI UI에서 multipart 구조를 확인할 수 있다.

### Phase 3. 페이지별 PDF 추출

목표: 실제 샘플 PDF에서 페이지 번호가 보존된 텍스트를 얻는다.

구현 상태 (2026-09-30): 이번 단계의 추출 범위 완료. PDFBox 페이지별 추출, `ENCRYPTED`/`CORRUPTED`/`NO_TEXT` 실패 분류와 실제 문서 회귀 테스트를 추가했다. 표 추출 관찰 결과는 [PDF_EXTRACTION_OBSERVATIONS.md](./PDF_EXTRACTION_OBSERVATIONS.md)에 기록했다. 업로드 크기 제한은 기존 20MB 정책을 사용하며, 별도 최대 페이지 수 정책과 API ingestion 연결은 후속 단계에서 다룬다.

작업:

1. PDFBox 기반 `PdfTextExtractor` adapter를 추가한다.
2. 페이지별 결과 모델을 정의한다.
3. 암호화, 빈 문서, 텍스트 레이어 없음과 파싱 오류를 구분한다.
4. 파일 크기와 최대 페이지 수 설정을 추가한다.
5. 학사편람, 학칙, 교육과정 표가 있는 문서 등 3종 이상의 샘플로 추출 결과를 눈으로 검토한다.
6. 테스트 fixture는 재배포 가능한 작은 합성 PDF 또는 사용 허가가 명확한 파일로 구성한다.

예상 패키지/파일:

- `backend/src/main/java/com/hanshin/hsu_guide/ingestion/pdf/`
- `backend/src/test/java/com/hanshin/hsu_guide/ingestion/pdf/`
- `backend/src/test/resources/fixtures/`

검증:

- 첫 페이지와 마지막 페이지 번호가 1-based로 보존되는지 확인
- 특정 문장이 기대 페이지에 포함되는지 확인
- 손상·암호화·스캔 PDF가 안전하게 실패하는지 확인

완료 조건:

- 페이지별 텍스트와 page number를 안정적으로 반환한다.
- 표가 있는 초기 문서의 한계가 기록되어 있다.

### Phase 4. Chunking 및 metadata 전파

목표: 검색 가능한 chunk를 만들고 원문 적용 정보와 페이지를 잃지 않는다.

구현 상태 (2026-09-30): 저장 전 chunk 생성 범위 완료. `maxTokens=500`, `overlapTokens=50`, `algorithmVersion=heading-paragraph-v1`을 기본값으로 사용하며(Phase 8 평가 후 별표 제목 heading, 가나다 목록 기호 제한과 chunk 단위 적용 학번을 추가해 `heading-paragraph-v2`로, 날짜 줄 제목 오인식을 고쳐 `heading-paragraph-v3`로 변경) 제목·문단·문장·토큰 경계, 페이지 범위, metadata 전파와 결정성을 테스트한다. `documentId`와 embedding 부착 및 `document_chunks` 저장은 Phase 5에서 수행한다.

작업:

1. `ChunkingProperties`에 최대 토큰, overlap과 알고리즘 버전을 정의한다.
2. 제목·조항·문단 경계를 우선하는 `DocumentChunker`를 구현한다.
3. 여러 페이지에 걸친 chunk의 `pageStart`, `pageEnd`를 계산한다.
4. Document metadata를 chunk 검색 metadata로 정규화한다.
5. 너무 짧은 빈 조각, 반복 머리글·바닥글과 긴 표에 대한 정책을 테스트한다.
6. chunk preview를 테스트 또는 개발 로그에서 확인할 수 있게 한다. 전체 원문을 운영 로그로 남기지는 않는다.

예상 패키지/파일:

- `backend/src/main/java/com/hanshin/hsu_guide/ingestion/chunk/`
- `backend/src/test/java/com/hanshin/hsu_guide/ingestion/chunk/`

검증:

- 조항 제목과 본문이 분리되지 않는 사례
- 최대 크기와 overlap 경계 사례
- 페이지 경계를 넘는 사례
- metadata 누락 및 정규화 사례

완료 조건:

- 같은 입력과 설정으로 같은 chunk가 생성된다.
- 모든 chunk에 document id, index, page 범위와 metadata가 존재한다.

### Phase 5. Embedding 및 원자적 ingestion 완성

목표: 등록한 PDF가 embedding을 포함한 검색 가능 데이터로 완전히 저장되거나, 부분 데이터 없이 실패한다.

작업:

1. Spring AI `EmbeddingModel`을 감싼 프로젝트 adapter를 작성한다.
2. chunk를 embedding API 제한에 맞춰 batch 처리한다.
3. Document와 DocumentChunk 저장 adapter를 구현한다.
4. 등록 흐름을 `extract → chunk → embed → store`로 연결한다.
5. 상태를 `PROCESSING → READY` 또는 `FAILED`로 전이한다.
6. 실패 시 검색 가능한 부분 chunk가 남지 않도록 transaction/보상 정책을 구현한다.
7. OpenAI timeout, rate limit과 일시 장애의 제한적 재시도를 추가한다.
8. Mock embedding adapter로 기본 통합 테스트를 작성한다.

예상 패키지/파일:

- `backend/src/main/java/com/hanshin/hsu_guide/ai/embedding/`
- `backend/src/main/java/com/hanshin/hsu_guide/ingestion/application/`
- `backend/src/main/java/com/hanshin/hsu_guide/document/infrastructure/persistence/`
- `backend/src/test/java/com/hanshin/hsu_guide/ingestion/`

검증:

- 합성 PDF 등록 후 예상 chunk 수와 vector 존재 확인
- embedding 실패 후 검색 가능한 chunk가 0개인지 확인
- 같은 파일 재등록이 `409`인지 확인
- 실제 OpenAI smoke test는 별도 profile에서 한 건만 실행

완료 조건:

- `POST /api/documents`가 `READY` 문서와 chunk 수를 반환한다.
- `GET /api/documents`에서 등록 결과가 보인다.
- 기본 테스트는 OpenAI key 없이 통과한다.

구현 상태 (2026-09-30): 완료. 등록 요청에서 페이지 추출 → 구조 우선 chunking → batch embedding → chunk 저장을 동기로 수행한다. embedding batch 기본값은 64이다. OpenAI SDK 자체 재시도는 0으로 끄고 adapter에서 일시적 네트워크·408·409·429·5xx 오류만 총 3회 시도한다(500ms 시작, 배수 2, 최대 3초). 외부 embedding 호출은 DB transaction 밖에서 실행하고, chunk 전체 저장과 `READY` 전이는 하나의 transaction으로 확정한다. 처리 실패 시 별도 transaction이 chunk를 제거하고 문서를 `FAILED`로 기록하며, 보상 저장까지 실패하면 503과 안전한 trace/document ID 로그를 남긴다. 기본 통합 테스트는 결정적 1536차원 test embedding을 사용해 OpenAI 네트워크 호출 없이 READY/FAILED, 무부분저장, 중복 409와 vector 저장을 검증한다.

### Phase 6. Metadata filter resolver와 vector retrieval

목표: 질문 조건에 맞는 문서 집합에서 Top-K chunk를 검색한다.

작업:

1. `ChatRequest.filters`와 내부 `QueryCriteria`를 정의한다.
2. 학과 사전, 4자리 연도와 학번 표현을 처리하는 결정적 resolver를 작성한다.
3. 명시 filter, 질문 추출 조건과 충돌 검증 규칙을 구현한다.
4. 학과 공통 문서 포함, 입학년도 범위와 시행 기간 SQL/filter를 구현한다.
5. 질문 embedding과 Top-K vector 검색을 연결한다.
6. score/distance를 통일된 내부 의미로 변환한다.
7. 관련도 threshold는 설정 가능하게 만들되 평가 전 임의의 품질 보장을 주장하지 않는다.
8. 개발 진단용 retrieval 결과 DTO를 내부 또는 개발 profile에 제공한다.

예상 패키지/파일:

- `backend/src/main/java/com/hanshin/hsu_guide/chat/api/`
- `backend/src/main/java/com/hanshin/hsu_guide/retrieval/`
- `backend/src/test/java/com/hanshin/hsu_guide/retrieval/`

검증:

- 학과 전용 문서 + 전교 공통 문서 검색
- 입학년도 범위의 시작/끝 경계값
- 종료일 없는 시행 기간
- 과거·현재 문서가 함께 있을 때 filter 적용 전후 결과 비교
- 정답 chunk의 Top-K 순위 확인

완료 조건:

- 실제 pgvector 쿼리로 Top-K 결과가 안정적으로 정렬된다.
- 검색 결과마다 실제 문서와 페이지 metadata가 있다.
- 같은 질문에 metadata filter 적용 전후 차이를 테스트로 설명할 수 있다.

구현 상태 (2026-09-30): 완료. `ChatRequest.filters`와 내부 `QueryCriteria`를 분리하고, 설정 기반 학과 사전 및 4자리 학번·입학 연도·학년도·대표 문서 유형을 결정적으로 추출한다. 명시 필터와 질문 조건이 다르거나 질문에 복수 조건이 있으면 `QUERY_FILTER_CONFLICT`로 처리한다. SQL은 `READY` 문서만 대상으로 전교 공통+지정 학과, 입학년도 양 끝 경계, 학년도, 시행 시작·종료일, 문서 유형을 적용한다. 질문은 ingestion과 같은 embedding adapter로 벡터화하며 pgvector cosine distance(`<=>`)를 `score = 1 - distance`로 변환해 설정 가능한 Top-K와 최소 점수로 제한한다. 검색 결과에는 chunk/document ID, 본문·제목, 문서명·원본 URL, 페이지 범위, distance와 score가 포함된다. 단위 테스트와 실제 pgvector Testcontainers 통합 테스트로 필터 전후 결과, 정렬 및 threshold를 검증했다.

### Phase 7. Grounded answer와 검증된 출처

목표: 검색 결과만으로 답변하고 모델이 존재하지 않는 출처를 만들 수 없게 한다.

작업:

1. system/context/question 경계가 있는 prompt template을 작성한다.
2. 검색 chunk에 요청 범위 내 source id를 부여한다.
3. Spring AI chat model adapter와 구조화 출력 DTO를 구현한다.
4. cited chunk id가 retrieval 집합의 부분집합인지 검사한다.
5. 검증된 DB metadata로 sources를 조립하고 중복 제거한다.
6. 검색 결과 없음, threshold 미달, 인용 없음과 구조화 출력 실패 시 fallback을 구현한다.
7. 입학년도 등 조건이 부족한 대표 질문에 `NEEDS_CLARIFICATION`을 반환하는 규칙을 추가한다.
8. prompt injection 형태의 질문과 문서 본문을 테스트한다.

예상 패키지/파일:

- `backend/src/main/java/com/hanshin/hsu_guide/chat/application/`
- `backend/src/main/java/com/hanshin/hsu_guide/chat/prompt/`
- `backend/src/main/java/com/hanshin/hsu_guide/chat/citation/`
- `backend/src/main/java/com/hanshin/hsu_guide/ai/chat/`
- `backend/src/test/java/com/hanshin/hsu_guide/chat/`

검증:

- 정상 답변과 하나 이상의 유효 출처 반환
- 모델이 가짜 chunk id를 반환했을 때 차단
- 같은 문서·페이지 출처 중복 제거
- 검색 근거 없음 시 고정 문구와 빈 sources 반환
- 적용 조건 부족 시 clarification 반환
- 모델이 문서에 없는 내용을 보완하도록 유도하는 질문 거부

완료 조건:

- `POST /api/chat`의 세 상태 `ANSWERED`, `INSUFFICIENT_EVIDENCE`, `NEEDS_CLARIFICATION`이 계약대로 동작한다.
- API가 반환한 모든 source를 DB의 검색 chunk까지 역추적할 수 있다.

구현 상태 (2026-09-30): 완료. `POST /api/chat`이 결정적 조건 해석과 pgvector 검색을 호출하고, 검색 chunk에 요청 범위의 `S1..Sn` ID를 부여한 뒤 Spring AI/OpenAI strict JSON Schema 구조화 출력으로 답변 초안을 생성한다. 고정 system message와 JSON 직렬화된 user/context 경계를 사용하며 문서 본문을 신뢰하지 않는 데이터로 취급한다. 서버는 `ANSWERED` 초안의 모든 인용 ID가 실제 검색 집합에 있는지 검사하고, DB의 문서명·페이지·공식 URL로 출처를 조립하며 같은 문서·페이지를 중복 제거한다. 검색 결과 없음, 모델의 근거 부족 판단, 빈·가짜 인용과 구조화 출력 실패는 고정 `INSUFFICIENT_EVIDENCE`로 처리하고, 졸업요건 질문에 학과 또는 입학 연도가 없으면 embedding/LLM 호출 전에 `NEEDS_CLARIFICATION`을 반환한다. provider 장애는 원문을 노출하지 않는 503 Problem Details로 구분한다. Mock 모델과 실제 pgvector Testcontainers 통합 테스트로 세 상태, 출처 검증, prompt injection 격리, 오류와 Swagger 계약을 검증했다.

### Phase 8. Evaluation 기준선

목표: 감각이 아니라 고정 질문과 지표로 RAG 품질을 설명한다.

작업:

1. 공식 문서와 페이지를 사람이 검증한 20~30개 평가 사례를 작성한다.
2. 질문 유형을 단순 사실, 복수 문서, metadata 충돌, 근거 없음, clarification, prompt injection으로 나눈다.
3. retrieval-only runner를 먼저 구현한다.
4. Hit@1, Recall@5, MRR과 filter 정확도를 계산한다.
5. generation runner에서 기대 키워드, 인용 유효성, 거부율과 latency/token을 기록한다.
6. 결과를 JSON과 사람이 읽는 Markdown summary로 저장한다.
7. 최초 vector-only 기준선을 보존한다.
8. 실패 사례를 extraction, chunking, filtering, ranking, generation 중 하나로 분류한다.
9. threshold를 정답·오답 score 분포로 조정한다.
10. 필요성이 확인될 때만 hybrid search 또는 reranking 개선 intent/spec를 작성한다.

예상 파일:

- `backend/src/evaluation/resources/hsu-rag-eval.yaml`
- `backend/src/evaluation/java/com/hanshin/hsu_guide/evaluation/`
- `backend/build.gradle`의 별도 source set/task
- `docs/evaluation/README.md`
- `docs/evaluation/results/`의 요약 결과

검증:

```powershell
Set-Location backend
.\gradlew.bat test
.\gradlew.bat ragEvaluation
```

완료 조건:

- 같은 설정과 데이터셋으로 평가를 재실행할 수 있다.
- 모델, prompt, chunking 버전, Top-K와 filter 설정이 결과에 포함된다.
- 존재하지 않는 문서나 페이지를 출처로 반환한 사례가 0건이다.
- 품질 게이트 결과와 대표 실패 사례가 문서화된다.

구현 상태 (2026-09-30): 기준선 측정 완료. `evaluation` source set과 `ragEvaluation` task(`-Pmode=retrieval|full`)를 추가했다. 러너는 실제 조건 해석기, 질문 embedding, pgvector 검색과 `ChatService`를 그대로 호출한다. 사람이 PDF 원문으로 정답 페이지를 확인한 33문항(9개 유형)으로 Hit@1, Hit@K, MRR, 근거 그룹 기준 Recall@K, 조건 해석 정확도, 상태 정확도, 핵심어 충족률, 인용 유효성, 출처 정확도, 거부율, 점수 분포와 단계별 latency를 JSON·Markdown으로 기록한다. 기준선은 Recall@5 0.852, 인용 유효성 100%, 거부 성공률 1.0으로 SPEC 9.5 게이트를 통과했다. 그러나 졸업학점 표 답변 오류, 가이드북 펼침면 텍스트 중복 추출, 문서 유형 키워드 과필터, 다전공 길잡이 판독 불가 문제가 드러났다.

후속 수정 (2026-09-30): CropBox 밖 글자 제외, 질문 키워드 문서 유형 필터를 졸업요건으로 한정, 별표 제목 heading 인식과 가나다 목록 기호 제한, heading 기반 chunk 단위 적용 학번과 chunk 단위 입학년도 필터를 적용했다. chunking 버전을 `heading-paragraph-v2`로 올려 전체를 재색인했다. 수정 후 Hit@1 0.852, Recall@5 1.000, MRR 0.920, 상태 정확도 0.970, 핵심어 충족률 0.957이며 졸업요건 5문항 모두 정답 학번 페이지로 답한다. 다전공 길잡이 판독성 검사, 줄임말 해석, token 사용량 수집은 남아 있다. 상세 결과는 [evaluation/README.md](../../evaluation/README.md)에 있다.

후속 수정 2 (2026-09-30): 판독 불가 다전공 길잡이를 제외하고, 등록 시 깨진 문자 비율 검사(`UNREADABLE_TEXT`, 422, `PDF_TEXT_UNREADABLE`)를 추가했다. 2026 정시 모집요강(`ADMISSION_GUIDE`)을 추가하면서 NUL 글머리 기호 저장 실패와 날짜 줄 heading 오인식을 고쳤고, `heading-paragraph-v3`로 전체를 재색인했다. 36문항 기준 상태 정확도 0.972, Recall@5 1.000, 출처 정확도 0.966이며 졸업요건 5문항은 계속 정답이다. 줄임말 해석과 token 사용량 수집이 남아 있다.

질문 조건 정규화 (2026-09-30): 두 자리 학번·학년도 해석, 설정 기반 학과 별칭 사전, `AI SW`·`AI•SW` 등 구분자 통합, 명시 filter 별칭과 질문 정식 이름의 동일 취급을 추가했다. 줄임말 문항을 4개 추가한 40문항 기준 조건 해석 정확도 1.000, 상태 정확도 1.000, Hit@1 0.882, 출처 정확도 0.980이다. 학과 사전 자체가 27개 이름뿐이라 `IT경영학` 등 일부 학과를 인식하지 못하는 문제와 여러 페이지에 나뉜 답의 검색 한계가 남아 있다.

추가 질문 후속 흐름 (2026-09-30): 서버에 대화 상태를 두지 않고, `NEEDS_CLARIFICATION` 응답에 `clarification`(원래 질문, 빠진 조건, 해석한 조건)을 담아 클라이언트가 다음 요청에 그대로 돌려보내게 했다. 새 입력의 조건이 이전 조건을 채우거나 정정하고, 조건이 없는 입력은 새 질문으로 처리한다. 검색과 답변 생성에는 원래 질문과 새 입력을 함께 쓴다. `ChatService.prepare()`를 평가 러너와 공유하도록 정리하고, 평가 데이터셋에 두 턴 문항(`followUpAnswer`) 3개를 추가했다. 43문항 기준 상태 정확도 1.000, 조건 해석 1.000, Hit@1 0.892이다. SPEC 13장은 플로팅 챗봇과 브라우저 전용 대화 내역 기준으로 개정했다.

### Phase 9. 최소 React UI

목표: RAG 흐름을 시연하고 사람이 검색 근거를 점검할 수 있는 최소 화면을 제공한다.

작업:

1. React 프로젝트를 초기화하고 API base URL 환경 설정을 추가한다.
2. PDF 및 metadata 등록 form을 구현한다.
3. 등록 문서 목록과 상태를 표시한다.
4. 질문과 선택 filter form을 구현한다.
5. 답변 상태에 따라 정상 답변, 근거 부족과 추가 정보 요청을 구분해 표시한다.
6. 출처의 문서명, 페이지와 공식 URL을 표시한다.
7. 개발 모드에서 retrieval chunk와 score를 펼쳐 볼 수 있게 한다.
8. loading, validation, API 오류 상태를 처리한다.

예상 파일:

- `frontend/package.json`
- `frontend/src/api/`
- `frontend/src/features/documents/`
- `frontend/src/features/chat/`
- `frontend/src/App.*`
- `frontend/.env.example`

검증:

- 문서 1건 등록 후 목록 반영
- 질문 후 답변과 출처 표시
- 근거 부족·clarification·서버 오류 화면 확인
- production build 성공

완료 조건:

- 사용자가 브라우저에서 핵심 4개 기능을 끝까지 실행할 수 있다.
- 프런트엔드는 OpenAI API key를 알지 못한다.

### Phase 10. 관찰 가능성, 문서화와 최종 검증

목표: 프로젝트를 다른 개발자가 실행하고 RAG 처리 과정을 설명할 수 있게 마무리한다.

작업:

1. 요청 추적 id와 단계별 latency를 기록한다.
2. token usage가 제공되면 안전하게 집계한다.
3. 전체 prompt와 원문을 로그에 남기지 않는지 점검한다.
4. README에 환경 설정, 실행, 문서 등록, 질문과 evaluation 절차를 작성한다.
5. Swagger/OpenAPI endpoint와 예시를 정리한다.
6. Docker Compose부터 프런트엔드까지 clean setup을 검증한다.
7. 비밀정보, 실제 API key와 불필요한 원본 파일이 commit 대상에 없는지 확인한다.
8. 최종 evaluation 결과와 알려진 한계를 기록한다.

예상 변경 파일:

- `README.md`
- `.gitignore`
- `backend/src/main/resources/application.yaml`
- 관찰 가능성 관련 backend package
- `docs/evaluation/`

완료 조건:

- 새 환경에서 README만 보고 실행할 수 있다.
- `SPEC.md`의 완료 조건을 모두 검증한 체크리스트가 남아 있다.
- 알려진 한계가 숨겨지지 않고 다음 개선 후보로 기록되어 있다.

## 4. 단계 의존 관계

```text
Phase 0 호환성 확인
  ↓
Phase 1 DB/pgvector
  ↓
Phase 2 문서 API 골격
  ↓
Phase 3 PDF 추출
  ↓
Phase 4 Chunking
  ↓
Phase 5 Embedding/Ingestion
  ↓
Phase 6 Retrieval
  ↓
Phase 7 Grounded Answer
  ↓
Phase 8 Evaluation
  ↓
Phase 9 React UI
  ↓
Phase 10 문서화/최종 검증
```

Phase 9의 화면 골격은 Phase 2 이후 일부 병행할 수 있지만, 검색·답변 UI의 계약은 Phase 7 API가 안정된 후 확정한다. Tracing은 Phase 10까지 미루되 각 단계의 시간 측정 경계는 처음부터 유지한다.

## 5. 테스트 실행 전략

| 계층 | 외부 의존성 | 기본 CI 포함 | 목적 |
|---|---|---:|---|
| 단위 테스트 | 없음 | O | chunking, filtering, prompt, citation 규칙 |
| DB 통합 테스트 | 격리된 PostgreSQL/pgvector | O | migration, vector 검색, metadata 조건 |
| Mock AI 통합 테스트 | Mock adapter | O | ingestion/chat 전체 흐름 |
| OpenAI smoke test | 실제 OpenAI | X | 모델 연결과 응답 형식 확인 |
| RAG evaluation | 실제 DB와 OpenAI | 수동/별도 job | 품질·성능 비교 |

각 Phase가 끝날 때 최소한 기본 테스트를 다시 실행한다. 실제 OpenAI 호출 실패를 제품 로직 실패와 혼동하지 않도록 별도 task와 결과 파일을 사용한다.

## 6. 주요 위험과 대응 순서

| 위험 | 탐지 방법 | 우선 대응 |
|---|---|---|
| 표의 행·열이 깨짐 | 샘플 페이지와 추출 텍스트 수동 비교 | 표 문서 chunking 보정 또는 문서별 전처리 |
| 정답이 여러 chunk로 분리됨 | Recall@5 실패 사례와 chunk preview | heading/문단 경계 및 크기 조정 |
| 과거 규정 검색 | filter 전후 결과 비교 | 입학년도·시행 기간 metadata 보강 |
| 정확한 숫자·조항 검색 실패 | keyword 질문군의 MRR 하락 | hybrid search 실험 |
| LLM이 가짜 출처 생성 | citation validator 테스트 | 검색 id 부분집합 검증 및 fallback |
| 문서에 없는 답변 생성 | 근거 없음 평가군 | threshold, prompt, 유효 인용 필수화 |
| 업로드 요청 timeout | 실제 10~20개 문서 ingestion 시간 | 비동기 전환을 별도 spec 변경으로 결정 |
| embedding 모델 변경 | 시작 시 차원 불일치 | 재색인 명령과 모델 버전 기록 |
| 비용 증가 | token과 호출 수 기록 | batch 크기, context 크기와 평가 실행 횟수 조절 |

## 7. MVP 체크리스트

- [x] 기술 버전과 embedding 차원 고정
- [x] Docker Compose 및 pgvector migration
- [x] 문서 metadata와 중복 방지
- [x] 페이지별 PDF 추출
- [x] 조항·문단 기반 chunking (저장 연결 제외)
- [x] embedding과 원자적 저장
- [x] metadata filter + vector Top-K 검색
- [x] grounded prompt와 구조화 출력
- [x] 서버 측 citation 검증
- [x] 근거 부족 및 clarification 처리
- [x] 문서 등록/목록 Swagger 확인
- [x] chat Swagger 확인
- [x] 회귀 evaluation 45문항 및 별도 홀드아웃 10문항
- [x] 기존 retrieval/generation/performance 기준선과 생성 token·단계별 시간 기록 구현
- [x] 이번 수정 후 실제 모델 회귀·홀드아웃 실행 및 주요 실패 원문 대조
- [x] 평가에서 확인한 검색 회귀·제도 혼동·근거 없는 부정 결론 수정 및 재검증
- [x] React 챗봇 및 문서 등록·목록·재처리 UI
- [x] README·API 계약·검토 범위 갱신 및 비밀정보 추적 여부 점검

## 8. 계획 변경 규칙

- 목표와 비범위가 바뀌면 `INTENT.md`를 먼저 변경한다.
- API, 데이터 모델, 품질 게이트 또는 핵심 정책이 바뀌면 `SPEC.md`를 먼저 변경한다.
- 파일, 구현 순서, 위험 또는 검증 방법이 바뀌면 코드와 같은 변경 단위에서 `PLAN.md`를 갱신한다.
- 단순히 일정이 늦어졌다는 이유로 evaluation, 출처 검증 또는 근거 부족 처리를 생략하지 않는다.

## 9. 최종 검토 보완 (2026-10-01)

- 일반 졸업요건/부전공의 과도한 유형 필터를 완화하고 clarification 조건 확인은 유지했다.
- 여러 후속 턴에서 정정된 학과·학번을 보존하고 모델 입력에 최종 조건을 전달한다.
- 검토한 가이드북 공통 구간의 적용 학번을 보정했다. V5는 기존 embedding을 유지한다.
- FAILED 및 30분 이상 중단된 PROCESSING을 원본 PDF로 재처리하며 동시 요청·오래된 처리 결과를 DB에서 차단한다.
- `/documents`에서 등록·상태·실패 사유·재처리를 제공한다.
- 생성 token·단계별 시간, 여러 턴 평가와 사실 검사, 10개 홀드아웃을 추가했다.
- 기본 테스트는 Docker가 필요하며 DB 통합 검증을 자동 생략하지 않는다. 외부 모델은 호출하지 않는다.
- 사용자 승인 후 실제 OpenAI 55문항 평가를 완료했다. [원문 대조](../../evaluation/20261001-manual-review.md)에서 검색 회귀와 자동 게이트가 놓친 내용 오답을 확인했으며, 답변 품질을 최종 통과로 처리하지 않는다.
- 후속으로 상위 제목 보존, 기존 문서의 V6 문맥 보정, 제도명/학과/질문 항목 순위 보정, 근거 없는 부정 결론 방지, 서비스·평가 검색 경로 통일을 반영했다. 동일 55문항과 더 엄격한 7문항 및 새로운 6문항을 검증했다. 세부 결과와 표 보정은 [후속 검증](../../evaluation/20261001-context-fix.md)을 따른다.
- 최종 코드의 55문항 전체 재생성과 실제 브라우저 채팅·문서 등록 실패 및 재처리 성공을 [최종 검증 기록](../../evaluation/20261001-final-validation.md)에 남겼다. 자동 게이트는 통과했지만 잘못된 거부의 반복 측정, 넓은 계열 질문의 별도 표 행 누락, 답변의 내부 용어 노출은 다음 보완 대상이다.
- 이후 사용자가 선택한 표 행 누락·내부 용어 노출 보완을 반영했다. [표 행 구분·답변 표현 검증](../../evaluation/20261001-answer-presentation.md)에 변경 내용과 집중 평가 결과를 기록했다. 잘못된 거부의 원인 추적 확장은 사용자 요청에 따라 보류했다.
- 수정 후 [55문항 재평가](../../evaluation/20261001-full-reevaluation.md)에서 자동 기준을 통과했으며, 추가로 발견한 시작 연도 서술 오류는 [제도 시작 시점·적용 연도 구분](../../evaluation/20261001-policy-start-year.md) 규칙과 4문항으로 보완했다. 학점 단위 표시는 사용자 요청에 따라 유지했다.

## 10. 학과·일정 연도 조건 보완 (2026-10-04)

- 졸업학점표 두 PDF의 7쪽을 대조해 학과·전공·계열 사전을 보강한다. `DepartmentDictionary`는 공백·조사·학번을 고려하면서 미등록 이름의 부분 문자열을 학과로 확정하지 않도록 한다.
- `QueryYears`로 입학 연도·일정 조회 연도 해석을 분리한다. `AcademicCalendarQuery`의 성적·시험 순위 보정 여부가 연도 추출을 결정하지 않도록 한다.
- 원문에 없는 이름 간 동등성, 새 SQL 필터, DB migration, 문서 재색인은 도입하지 않는다.
- 수정 전 실패를 확인한 단위 테스트, 실제 설정 사전 테스트, 모델을 대체한 PostgreSQL API 통합 테스트를 수행한다. 기존 RAG 데이터셋의 조건 해석도 모델 호출 없이 회귀 검사한다.
- 검증 기록은 [학과·연도 조건 검증](../../evaluation/20261004-query-filters.md)에 남긴다. 실제 OpenAI 임베딩·생성 평가와 구분해 보고한다.

## 11. PDF 없는 공식 링크 안내 (2026-10-05)

- V8 `official_links` 테이블과 V9 SW·IPP 홈페이지 초기 데이터를 추가한다. 기존 문서와 벡터는 수정하지 않는다.
- `link` 패키지에서 JDBC 조회, 로컬 요청 분류, 별칭 매칭, 허용 호스트 확인을 처리한다.
- 순수 링크 질문은 임베딩 전에 응답하고, 모호한 대상에는 `linkTarget` 추가 질문과 DB 후보 선택지를 제공한다.
- 채팅 API의 `links` 배열과 React의 공식 바로가기 카드를 연결한다. 혼합 질문의 내용에는 기존 PDF 근거 검증을 적용한다.
- 서비스·API·migration 회귀 검사 코드를 추가했다. 사용자 테스트 요청 후 전체 자동 테스트 368개와 실제 로컬 서버 링크 요청 9개가 통과했으며 프런트엔드 빌드도 성공했다. [공식 링크 검증 기록](../../evaluation/20261005-official-links-validation.md)에 확인 범위와 결과를 남겼다.
- 상세 설계와 적용 상태는 [공식 링크 구현 기록](plans/2026-10-05-official-links.md)을 따른다.
