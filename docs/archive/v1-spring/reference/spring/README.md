# HS Guide

한신대학교 공식 문서를 근거로 학사 질문에 답하고, 답변에 사용한 문서와 페이지를 함께 보여주는 RAG MVP입니다. 등록된 공식 홈페이지는 PDF 없이 바로 안내합니다. 구현 범위와 단계는 [`docs/PLAN.md`](../../PLAN.md), 계약은 [`docs/SPEC.md`](../../../../SPEC.md)를 기준으로 합니다.

현재 초기 등록 대상 PDF 9개의 적용 범위와 공식 출처는 [`docs/INITIAL_DOCUMENTS.md`](../../../../INITIAL_DOCUMENTS.md), 기계 판독용 값은 [`docs/document-metadata.yaml`](../../../../document-metadata.yaml)에 정리되어 있습니다.

## 기술 기준선

2026-09-30 기준 Phase 0에서 다음 조합을 고정했습니다.

| 항목 | 선택 | 근거 |
|---|---|---|
| Java | 25 | 현재 Gradle toolchain 및 로컬 LTS 런타임 |
| Gradle | 9.7.1 | 저장소의 Gradle wrapper |
| Spring Boot | 4.1.1 | 현재 프로젝트 기준선 |
| Spring AI | 2.0.1 | Spring Boot 4.0.x/4.1.x를 지원하는 최신 GA 유지보수 릴리스 |
| Chat model | `gpt-6-luna` | 비용 민감한 대량 요청용 기본 모델. 근거 기반 답변 품질은 평가 데이터셋으로 확인 |
| Embedding model | `text-embedding-3-small` | 저비용 검색 기준선, 다국어 embedding 지원 |
| Vector 차원 | 1536 | `text-embedding-3-small`의 기본 출력 차원. 이후 pgvector migration도 반드시 이 값과 일치해야 함 |

Spring AI 2.0.1은 Maven Central의 BOM으로 고정했습니다. milestone인 Spring AI 2.1 계열은 Spring Boot 4.2 기준이므로 현재 조합에는 사용하지 않습니다.

참고한 공식 문서:

- [Spring AI Getting Started](https://docs.spring.io/spring-ai/reference/getting-started.html)
- [Spring AI OpenAI Chat](https://docs.spring.io/spring-ai/reference/api/chat/openai-chat.html)
- [Spring AI OpenAI Embeddings](https://docs.spring.io/spring-ai/reference/api/embeddings/openai-embeddings.html)
- [OpenAI Embeddings Guide](https://developers.openai.com/api/docs/guides/embeddings)

## 환경변수

| 이름 | 필수 | 기본값 | 규칙 |
|---|---:|---|---|
| `OPENAI_API_KEY` | 실행 시 필수 | 없음 | 서버에서만 주입하며 저장소나 로그에 기록하지 않음 |
| `HSU_OPENAI_CHAT_MODEL` | 선택 | `gpt-6-luna` | 모델 변경 후 고정 평가 질문으로 답변 품질 확인 |
| `HSU_OPENAI_EMBEDDING_MODEL` | 선택 | `text-embedding-3-small` | 변경 시 기존 vector 전체 재색인 필요 |
| `HSU_OPENAI_EMBEDDING_DIMENSIONS` | 선택 | `1536` | 모델 출력 및 DB `vector(N)`과 같아야 함 |
| `HSU_RETRIEVAL_TOP_K` | 선택 | `5` | metadata 필터 적용 후 반환할 최대 chunk 수 |
| `HSU_RETRIEVAL_MIN_SCORE` | 선택 | `0.0` | cosine similarity(`1 - distance`) 하한값; 평가 결과에 따라 조정 |
| `HSU_CHAT_MAX_COMPLETION_TOKENS` | 선택 | `3000` | 내부 추론을 포함한 구조화 답변 생성의 최대 completion token 수 |
| `HSU_DB_URL` | 선택 | `jdbc:postgresql://localhost:5432/hsu_guide` | PostgreSQL JDBC URL |
| `HSU_DB_USERNAME` | 선택 | `hsu_guide` | 로컬 개발 DB 사용자 |
| `HSU_DB_PASSWORD` | 선택 | `hsu_guide` | 로컬 개발 기본값이며 배포 환경에서는 반드시 교체 |

모델 이름이나 embedding 차원을 바꿀 때는 설정만 바꾸지 말고 migration, 저장된 vector, 평가 결과의 모델 식별자를 함께 갱신해야 합니다.

## 로컬 PostgreSQL + pgvector

Docker Compose는 PostgreSQL 18과 pgvector 0.8.6이 포함된 `pgvector/pgvector:0.8.6-pg18` 이미지를 사용합니다. DB 포트는 외부에 공개하지 않고 로컬 호스트(`127.0.0.1`)에만 바인딩합니다.

기본 개발 설정으로 실행:

```powershell
docker compose up -d
docker compose ps
```

`docker compose ps`에서 `postgres`가 `healthy`가 되면 DB를 사용할 수 있습니다. 다른 계정이나 포트가 필요하면 `.env.example`을 `.env`로 복사한 뒤 값을 변경합니다. `.env`는 Git 추적 대상에서 제외되어 있습니다.

애플리케이션을 시작하면 Flyway가 다음 migration을 순서대로 자동 적용합니다.

1. `vector` extension 활성화
2. 문서 metadata용 `documents` 테이블 생성
3. 페이지·heading·JSON metadata·`vector(1536)`를 저장하는 `document_chunks` 테이블과 cosine HNSW index 생성
4. 처리 시도 번호·시작 시각을 추가해 실패 및 중단 문서의 재처리 지원
5. 검토한 2026 대학생활 가이드북 구간의 입학 연도 범위 보정 (embedding 유지)
6. 검토한 가이드북 구간의 제도별 상위 제목 복원 및 제목만 있는 chunk의 검색 제외 (본문·embedding 유지)
7. 교내 전화번호 문서 출처 URL의 추적 파라미터 제거
8. PDF와 별도로 공식 링크를 저장하는 `official_links` 테이블 생성
9. SW중심대학사업단과 IPP사업단 홈페이지 초기 등록

```powershell
$env:OPENAI_API_KEY = '실제 키'
Set-Location backend
$env:GRADLE_USER_HOME = Join-Path (Resolve-Path ..) '.gradle-local'
.\gradlew.bat bootRun
```

시작 시 설정의 `HSU_OPENAI_EMBEDDING_DIMENSIONS`와 DB 컬럼의 `vector(N)`이 다르면 애플리케이션이 즉시 실패합니다. embedding 모델이나 차원을 변경하려면 기존 데이터를 재색인하고 migration도 함께 변경해야 합니다.

DB만 중지할 때는 `docker compose down`을 사용합니다. 저장 데이터를 함께 지우는 `docker compose down -v`는 완전 초기화가 필요할 때만 사용합니다.

## 문서 등록 API

문서 API는 PDF와 metadata를 받아 페이지별 텍스트 추출, 구조 기반 chunking, embedding 생성과 pgvector 저장을 동기로 수행합니다. 모든 chunk 저장이 끝난 문서만 `READY`가 되며, 실패 시 부분 chunk를 제거하고 문서를 `FAILED`로 기록합니다.

연도와 날짜 목록이 있는 학사일정 PDF는 일정별로 날짜와 일정명을 함께 저장합니다. 페이지 경계에서도 두 항목을 이어 붙이고, 본문의 개강일로 확인된 학기와 달력 연도를 각 조각에 보존합니다. 성적조회·성적확인·성적열람의 기간 질문은 학사일정의 해당 행을 우선 검색하며, 지정한 연도와 학기를 반영합니다. 기존 학사일정 문서에는 같은 PDF로 재색인을 실행해야 새 조각 구조가 적용됩니다.

| Method | 경로 | 설명 |
|---|---|---|
| `POST` | `/api/documents` | `file` PDF와 JSON `metadata` multipart 등록 |
| `GET` | `/api/documents` | 문서 목록·실패 사유·재시도 가능 여부 조회 |
| `POST` | `/api/documents/{id}/retry` | 원래 PDF의 `file` part만 다시 보내 기존 조건으로 재처리 |

애플리케이션 실행 후 다음 주소에서 multipart 요청 구조와 응답을 직접 확인할 수 있습니다.

- Swagger UI: `http://localhost:8080/swagger-ui.html`
- OpenAPI JSON: `http://localhost:8080/v3/api-docs`

등록 요청의 `file` part는 파일명 확장자, `application/pdf` content type, 파일 시작의 `%PDF-` 시그니처와 PDFBox 구조 파싱을 모두 검사합니다. 암호화됐거나 페이지가 없는 파일도 거부합니다. 동일 바이너리의 문서가 `READY`이거나 처리 시작 후 30분 이내면 `409 Conflict`를 반환합니다. `FAILED` 또는 30분을 넘긴 `PROCESSING`은 같은 문서 ID로 다시 처리할 수 있습니다. 재시도 API는 SHA-256으로 원래 PDF인지 확인하며 적용 조건을 보존합니다. 처리 시도 번호와 DB 잠금으로 동시 재시도 및 이전 작업의 늦은 완료가 새 결과를 덮어쓰지 못하게 합니다. metadata 검증 또는 PDF 형식 오류는 RFC Problem Details 형식으로 반환되며 `code`, `message`, `path`, `timestamp`, `traceId`를 포함합니다.

현재 업로드 제한은 파일 20MB, 전체 multipart 요청 21MB입니다. PDF 구조 파싱, 본문 추출과 텍스트 레이어 검사는 등록 과정에서 수행됩니다.

## 채팅 API

`POST /api/chat`은 질문에서 학과·입학 연도·학년도·문서 유형을 해석하고 metadata filter와 pgvector Top-K 검색을 적용합니다. `21학번` 같은 두 자리 학번과 `컴공` 같은 학과 별칭도 해석하며, 별칭은 `application.yaml`의 `hsu.retrieval.department-aliases`에서 관리합니다. 검색된 chunk만 구조화된 답변 모델에 전달하며, 모델이 반환한 `S1` 형식의 인용 ID를 서버가 실제 검색 결과와 대조한 후 DB의 문서명·페이지·공식 URL로 출처를 구성합니다.

학과 사전은 2019~2025학번 졸업학점표의 학부·전공·계열 이름을 반영합니다. `IT경영학과`는 `IT경영학`으로 해석하고, `문화경영학과`처럼 미등록 이름의 일부를 `경영학`으로 확정하지 않습니다. 조사와 `사복23학번`, `21학번컴공졸업학점` 같은 붙여 쓴 표현도 지원합니다. 개편 전후 이름은 근거 없이 같은 학과로 합치지 않습니다.

일정 질문의 `2027년`, `27년도`, `2027학년도`는 성적조회뿐 아니라 수강신청·개강·종강·등록·휴복학 기간에도 연도 조건으로 적용합니다. `2023년에 입학했는데 2027년 수강신청 언제야`에서는 입학 연도 2023과 조회 연도 2027을 분리합니다. 수업·휴학의 기간이나 제도 시행 시점을 나타내는 표현은 일정 연도로 중복 해석하지 않습니다. 조건 해석은 외부 모델 호출 없이 처리합니다.

```json
{
  "question": "2021학번 컴퓨터공학부 졸업학점을 알려줘",
  "filters": {
    "department": "컴퓨터공학부",
    "admissionYear": 2021,
    "academicYear": null,
    "documentTypes": ["GRADUATION_REQUIREMENTS"]
  }
}
```

응답 상태는 다음 세 가지입니다.

- `ANSWERED`: 검증된 PDF 출처가 있는 내용 답변 또는 등록된 공식 링크 안내
- `INSUFFICIENT_EVIDENCE`: 검색 결과가 없거나 답변·인용을 검증할 수 없음
- `NEEDS_CLARIFICATION`: 적용 조건이나 공식 링크 대상이 부족함

`NEEDS_CLARIFICATION` 응답에는 `clarification`(원래 질문, 빠진 조건, 해석한 조건)이 들어 있습니다. 학생의 다음 입력과 함께 이 값을 그대로 보내면 서버가 원래 질문에 이어 처리합니다. 서버는 대화를 저장하지 않습니다. 정정된 조건은 다음 턴에도 유지하고 최종 조건을 모델에 별도로 전달합니다. 일반 졸업요건·부전공 질문은 안내 문서도 검색하며, 졸업학점표에 한정할 수 있는 질문에만 자동 문서 유형 필터를 적용합니다.

```json
{
  "question": "21학번이요",
  "clarification": {
    "originalQuestion": "컴공 졸업요건 알려줘",
    "missingFields": ["admissionYear"],
    "resolvedFilters": { "department": "컴퓨터공학부", "documentTypes": [] }
  }
}
```

`sources`에는 실제 검색된 chunk에서 조립한 문서명, `pageStart`, `pageEnd`와 `sourceUrl`만 반환됩니다. 같은 문서·페이지 범위는 중복 제거됩니다. 검색된 문서 본문은 신뢰하지 않는 데이터로 user message에 격리하며, system message 변경 지시는 따르지 않도록 구성합니다.

### PDF 없는 공식 링크 안내

| 질문 예시 | 동작 |
|---|---|
| `sW중심대학 홈페이지 어디야?` | SW 공식 홈페이지 반환 |
| `한신대 IPP 사업단 링크 알려줘` | IPP 공식 홈페이지 반환 |
| `사업단 홈페이지 알려줘` | SW·IPP 대상 선택지 제공 |
| `SW사업단 신청 마감일과 홈페이지 링크 알려줘` | PDF 검색으로 내용 답변을 만들고 공식 링크 첨부 |
| `SW사업단 방문 주소 알려줘` | 기존 문서 검색 |

초기 URL은 [SW중심대학사업단](https://swuniv.hs.ac.kr/)과 [IPP사업단](https://ipp.hs.ac.kr/index.do)입니다. 사용자가 제공한 URL이며, 서버는 실시간 접속 확인이나 웹페이지 본문 수집을 수행하지 않습니다.

링크 요청은 임베딩 전에 로컬 규칙으로 분류합니다. 순수 링크 질문은 질문 임베딩·생성 모델 호출 없이 활성 링크의 제목·별칭을 조회합니다. 링크 전용 응답은 `sources: []`, `links: [{id, title, url}]`, `retrieval: {topK: 0, returnedChunkCount: 0}`입니다. 모든 응답에 `links` 배열을 반환하며 관련 링크가 없으면 빈 배열입니다. 혼합 질문의 내용은 PDF 근거가 있어야 답변할 수 있습니다.

대상이 모호하면 `missingFields: ["linkTarget"]`과 `choices`를 반환합니다. 선택한 제목을 다음 `question`에 넣고 직전 `clarification`을 함께 보내면 DB에서 다시 조회합니다. 선택지의 URL을 신뢰하지 않습니다.

링크를 추가하려면 `official_links`에 제목, `canonical_url`, `link_type`, `aliases`를 등록합니다. 유형은 `HOMEPAGE`, `INFORMATION`, `APPLICATION`이며, 여러 항목에 같은 별칭이 있으면 추가 질문합니다. `is_active=false`로 비활성화하고 수정 시 `updated_at=CURRENT_TIMESTAMP`도 갱신합니다. `last_verified_at`은 실제 URL을 확인한 경우에만 기록합니다. 허용 호스트는 `application.yaml`의 `hsu.links.allowed-hosts`에서 관리하며, HTTPS와 정확한 호스트 일치를 확인한 링크만 반환합니다. 새 기관을 등록할 때 호스트도 추가해야 합니다.

공식 링크에는 PDF 파일, 청크, 임베딩이 필요하지 않습니다. 현재 등록 방식은 Flyway migration 또는 관리 SQL이며, 링크 관리 화면은 없습니다. 질문 분류는 규칙 기반이므로 새로운 표현이 필요하면 `OfficialLinkQueryParser`를 보완합니다.

## RAG 평가

회귀 평가 45문항과 별도 홀드아웃 10문항으로 조건 해석, 검색, 답변 품질을 측정합니다. 페이지 일치와 핵심어 포함은 의미 정확도와 구분하며, 홀드아웃에는 대상·항목·값·단위 사실 검사를 추가했습니다. 로컬 DB에 문서가 등록되어 있어야 하며, `OPENAI_API_KEY`는 셸 환경변수나 루트 `.env`에서 읽습니다.

```powershell
Set-Location backend
$env:GRADLE_USER_HOME = Join-Path (Resolve-Path ..) '.gradle-local'
.\gradlew.bat ragEvaluation              # 검색까지 측정 (OpenAI embedding 호출)
.\gradlew.bat ragEvaluation -Pmode=full  # ChatService 전체 흐름 포함
.\gradlew.bat ragEvaluation -Pmode=full '-Pdataset=src/evaluation/resources/hsu-rag-holdout.yaml'
```

결과는 `docs/evaluation/results/`에 JSON과 Markdown으로 저장됩니다. 데이터셋 형식, 지표 정의, 현재 기준선과 발견한 문제는 [`docs/evaluation/README.md`](../../../../evaluation/README.md)를 참고하세요.

마지막 코드 기준의 55문항 전체 평가와 실제 브라우저 등록·재처리 검증은 [`최종 검증 기록`](../../../../evaluation/20261001-final-validation.md)에 있습니다. 자동 지표는 통과했지만 실제 화면의 일시적 잘못된 거부와 계열 전체 질문의 표 행 누락도 기록했습니다.

## 프런트엔드 (챗봇·문서 관리)

### 출결 횟수 선택과 계산

`몇 번부터 빠져야 F야?` 같은 결석 한도 질문은 `주 1회`, `주 2회` 버튼으로 수업 횟수를 선택합니다.
기본 15주와 회차별 동일 수업시간을 화면에 명시하며, 각각 총 15회 중 최소 12회 출석(4회 결석부터 실격),
총 30회 중 최소 23회 출석(8회 결석부터 실격)으로 계산합니다. `수업시간이 서로 달라요`를 선택하면
횟수 계산 대신 총 수업시간의 75% 출석 기준을 안내합니다. `HSU_ATTENDANCE_SEMESTER_WEEKS`로 기본 주수를 바꿀 수 있습니다.

출결 경로는 일상 표현을 서버에서 분류하고 PostgreSQL에 등록된 공식 출결/시험 안내의 실제 본문과 출처를 조회합니다.
현재 유효하고 검색 가능한 문서에 `3/4 이상 출석·수강` 규정이 있어야 계산하며, 근거가 없으면 답변을 보류합니다.
임베딩·생성 모델 호출은 없습니다. 문서의 규정은 계산 근거이고, 15주는 서비스의 계산 가정입니다.

API는 기존 `NEEDS_CLARIFICATION`에 `missingFields: ["weeklySessions"]`와 `choices: [{label, value}]`를 반환합니다.
버튼의 `value`를 다음 `question`으로, 직전 `clarification`을 함께 보내면 원래 질문에 이어 계산합니다.
요청 처리 중에는 버튼을 비활성화하고, 답변이 완료되거나 새 질문으로 전환하면 이전 선택 버튼을 숨깁니다.
클라이언트가 보낸 선택지·출처를 계산 근거로 신뢰하지 않으며, 선택할 때도 DB의 공식 근거를 다시 확인합니다.

백엔드를 `8080` 포트로 실행한 뒤 Vite 개발 서버를 띄웁니다. `/api` 요청은 `8080`으로 프록시됩니다.

```powershell
Set-Location frontend
npm install
npm run dev
```

`http://127.0.0.1:5173`에서 우측 하단 버튼으로 챗봇을 엽니다. 호스트는 `package.json`의 `dev` 스크립트에 들어 있습니다. PowerShell에서 `npm run dev -- --host ...`처럼 인자를 넘기면 `--`가 전달되지 않아 `vite 127.0.0.1`(루트 폴더로 해석)로 실행되고 모든 요청이 404가 되므로 그렇게 실행하지 않습니다.

- `/documents`에서 PDF 등록, 적용 조건 입력, 처리 상태·실패 사유 확인 및 같은 PDF 재처리를 할 수 있습니다. 처리 중에는 목록을 5초마다 갱신합니다. 원본 PDF는 서버에 보관하지 않으므로 재시도할 때 다시 선택해야 합니다.
- 답변 요청은 최대 60초 기다리며, 15초가 넘으면 오래 걸린다는 안내를 표시합니다.
- 오류는 시간 초과, 연결 오류, 질문 처리 불가(400), 서비스 일시 중단(503)으로 구분해 표시하고, 일시적 오류에는 다시 시도 버튼을 둡니다.
- `NEEDS_CLARIFICATION` 응답의 `clarification`을 저장해 다음 입력에 함께 보냅니다. "새 질문으로 묻기"를 누르면 보내지 않습니다.
- 백엔드 없이 화면만 확인할 때는 `frontend/.env.example`을 `.env.local`로 복사하고 `VITE_DEMO_MODE=true`로 바꿉니다. 이때 데모 응답은 출처 없이 "데모 응답"으로 표시됩니다.

## 백엔드 검증

Windows PowerShell:

```powershell
Set-Location backend
$env:GRADLE_USER_HOME = Join-Path (Resolve-Path ..) '.gradle-local'
.\gradlew.bat clean test
```

테스트 profile은 외부 호출에 사용되지 않는 가짜 API key를 사용합니다. 기본 테스트는 실제 OpenAI key가 없어도 동작하며 네트워크 모델 호출을 수행하지 않습니다. Docker 실행이 필수이며, 사용할 수 없으면 DB 테스트를 생략하지 않고 실패합니다. Testcontainers가 격리된 pgvector DB를 만들고 Flyway migration, `vector(1536)` 타입과 테스트 vector의 cosine 거리 정렬까지 검증합니다.
