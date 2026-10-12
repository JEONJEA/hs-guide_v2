# HSU Guide v2

한신대학교 공식 PDF와 등록된 공식 링크를 근거로 답하는 Python 백엔드입니다.
기존 React 화면과 PostgreSQL·pgvector 스키마를 유지하며,
FastAPI, LangChain, LangGraph로 API와 질문 처리 흐름을 구현했습니다.

## 현재 구성

- backend/: Python 3.12 이상, FastAPI/Uvicorn, Pydantic, LangChain, LangGraph.
- frontend/: 기존 React/Vite 소스. 개발 포트와 API 프록시를 v2로 변경했습니다.
- docs/pdf/: 원본 PDF 14개.
- backend/evaluation/datasets/: 기존 평가 데이터 8개.
- backend/migrations/sql/: 기존 V1~V9 SQL 원문. 이후 변경은 migrations/versions/의 Alembic 마이그레이션으로 적용합니다.
- docs/reference/spring/: 이전 설정과 실행 안내 원본.
- docs/evaluation/v2-results/: Python 검증 결과.

기본 연결은 백엔드 8081, 프론트 5174, DB 5433입니다.
DB 이름은 hsu_guide_v2이고 Docker Compose 프로젝트/볼륨도 v2 전용입니다.

기본 청킹은 800토큰, overlap 80토큰(10%), 검색 Top-K는 5입니다.
기존 102문항의 실제 비교 결과와 추천 근거는 [청킹 실험 보고서](docs/evaluation/chunk-experiment/analysis.md)를 봅니다.

## 실행

프로젝트 루트에서 PowerShell로 실행합니다. 아래는 새 환경에서 빈 DB를 초기화하는 순서입니다.
기존 데이터를 복제하려면 `db upgrade` 대신 아래의 복제·baseline 절차를 사용합니다.
현재처럼 복제와 baseline이 완료된 DB에서는 `db upgrade`로 이후 마이그레이션을 적용하고 `db check`로 확인합니다.

```powershell
# 환경 설정 파일이 없을 때만 생성하고 DB 설정·OPENAI_API_KEY를 입력합니다.
if (-not (Test-Path -LiteralPath '.env')) { Copy-Item -LiteralPath '.env.example' -Destination '.env' }

# 처음 설치할 때 (Python 3.12 이상 필요)
.\backend\setup.ps1

# DB 실행
docker compose up -d --wait

# 빈 DB 초기화 또는 기존 DB의 이후 마이그레이션 적용
.\backend\.venv\Scripts\python.exe -m hsu_guide.cli db upgrade

# DB 연결·스키마·데이터 수 확인
.\backend\.venv\Scripts\python.exe -m hsu_guide.cli db check

# 백엔드 실행
cd backend
.\run.ps1
```

새 DB에는 공식 링크 6개(SW중심대학사업단, IPP사업단, AI·SW학, 이러닝센터/LMS, 종합정보시스템, 컴퓨터공학부)가 등록되며 PDF 문서와 임베딩은 자동으로 채워지지 않습니다.
문서 관리 화면에서 `docs/pdf/`의 PDF를 등록하고, 적용 조건은 `docs/document-metadata.yaml`을 참고합니다.
실제 PDF 등록과 일반 문서 기반 답변에는 OpenAI API 키가 필요합니다.

다른 터미널에서 프론트를 실행합니다.

```powershell
Set-Location frontend
npm ci
npm run dev
```

- 화면: http://127.0.0.1:5174/
- 문서 관리: http://127.0.0.1:5174/documents
- Swagger: http://127.0.0.1:8081/swagger-ui.html
- OpenAPI: http://127.0.0.1:8081/v3/api-docs
- 상태 확인: http://127.0.0.1:8081/health

설치가 끝난 현재 작업 환경에서는 ops/start-dev.ps1로 두 서버를 숨김 창에서 함께 실행할 수 있습니다.
로그와 PID는 ops/runtime/에 저장합니다.

## 새 DB와 기존 데이터 복제

현재 작업 DB에는 기존 문서·청크·임베딩·공식 링크가 복제되어 있습니다.
폴더와 compose.yaml만 다른 PC로 복사하면 이 데이터가 자동으로 따라오지는 않습니다.

빈 DB를 새로 초기화할 때:

```powershell
.\backend\.venv\Scripts\python.exe -m hsu_guide.cli db upgrade
```

이 명령은 V1~V9와 이후 마이그레이션을 빈 DB에 한 번 적용하고 공식 링크 6개를 등록합니다.
마이그레이션 이력이 없는 기존 스키마가 있으면 과거 데이터 보정 SQL을 재실행하지 않고 중단합니다.
baseline이 완료된 DB에서는 아직 적용하지 않은 이후 마이그레이션만 실행합니다.

기존 DB 컨테이너의 데이터를 빈 v2 DB로 가져올 때:

```powershell
.\backend\.venv\Scripts\python.exe -m hsu_guide.cli db clone --source-container hsu-guide-postgres-1
.\backend\.venv\Scripts\python.exe -m hsu_guide.cli db baseline
.\backend\.venv\Scripts\python.exe -m hsu_guide.cli db upgrade
```

clone은 기존 컨테이너에서 읽기 전용 pg_dump를 실행해 v2 DB에 복원합니다.
대상 DB에 documents 테이블이 이미 있으면 덮어쓰지 않습니다.
현재 DB는 복제와 baseline이 완료되어 있으므로 clone과 baseline을 다시 실행할 필요가 없습니다.
마이그레이션 명령은 이름이 hsu_guide_v2로 시작하는 DB에만 적용됩니다.

## API 계약

| Method | 경로 | 기능 |
|---|---|---|
| POST | /api/chat | 근거 기반 답변, 추가 질문, 출결, 공식 링크 |
| GET | /api/documents | 문서 목록·처리 상태 |
| POST | /api/documents | PDF와 JSON metadata 등록 |
| POST | /api/documents/{id}/retry | 실패·만료된 처리 재시도 |
| POST | /api/documents/{id}/reindex | READY 문서의 원본 PDF 재색인 |

채팅 JSON의 answer, status, sources, retrieval, clarification, links를 유지합니다.
추가 질문에서는 직전 clarification을 다음 요청에 함께 보냅니다.
HTTP 오류는 Problem Details와 code/message/path/timestamp/traceId를 반환합니다.

파일 제한은 20MB, 전체 요청은 21MB이며 청크는 기본 500토큰/50토큰 overlap입니다.
페이지·제목·문단, 전화번호 행, 학사일정 이벤트와 적용 연도 보정을 유지합니다.
큰 PDF는 PDFium, 작은 표·안내 PDF는 pdfplumber로 추출하며 페이지 범위를 보존합니다.
추출기가 달라져 재색인 후 청크 경계가 원본 Java 구현과 완전히 같지는 않습니다.
현재 기본 DB는 기존 청크와 임베딩을 보존합니다.

## LangGraph 흐름

공식 링크 → 출결 → 조건·후속 입력 해석 → 검색 → 답변 생성 → 인용 검증 → 응답 조립

조건이 부족하거나 근거가 없으면 해당 단계에서 응답합니다.
순수 링크와 출결 계산은 모델을 호출하지 않습니다.
조건 해석과 계산은 Python 규칙으로 처리하고, 모델 호출은 LangChain을 사용합니다.
그래프 상태는 요청 안에서 유지하며 서버에 대화 저장용 테이블을 추가하지 않습니다.

## 설정

.env.example을 기준으로 프로젝트 루트 .env를 구성합니다.
기존 환경변수 이름을 유지하되 HSU_DB_URL은 postgresql:// 형식을 사용합니다.

| 변수 | 기본값 |
|---|---|
| HSU_DB_URL | postgresql://127.0.0.1:5433/hsu_guide_v2 |
| HSU_DB_NAME / HSU_DB_PORT | hsu_guide_v2 / 5433 |
| HSU_DB_USERNAME / HSU_DB_PASSWORD | 로컬 Compose 설정 |
| HSU_DB_VALIDATE_ON_START | true |
| OPENAI_API_KEY | 서버에서 사용하는 실제 API 키 |
| HSU_OPENAI_CHAT_MODEL | gpt-6-luna |
| HSU_OPENAI_EMBEDDING_MODEL | text-embedding-3-small |
| HSU_OPENAI_EMBEDDING_DIMENSIONS | 1536 |
| HSU_RETRIEVAL_TOP_K / HSU_RETRIEVAL_MIN_SCORE | 5 / 0.3 |
| HSU_CHAT_MAX_COMPLETION_TOKENS | 3000 |
| HSU_ATTENDANCE_SEMESTER_WEEKS | 15 |
| HSU_CHUNKING_MAX_TOKENS / HSU_CHUNKING_OVERLAP_TOKENS | 500 / 50 |

학과 사전·별칭과 링크 허용 호스트는 backend/src/hsu_guide/config/defaults.yaml에 있습니다.
임베딩 차원을 바꾸려면 설정 변경과 함께 스키마 변경·전체 재색인이 필요합니다.
`HSU_DB_VALIDATE_ON_START=false`는 시작 시 스키마 검증만 생략합니다.
연결 풀 초기화는 항상 수행하며 `/health`는 이 옵션과 관계없이 스키마를 검사합니다.

RAG 검색은 코사인 거리(`<=>`)의 오름차순으로 상위 5건을 가져오며,
`score = 1 - distance`로 코사인 유사도를 계산합니다. 학과·연도·문서 유형 등의
필터와 최소 점수 조건(score ≥ 0.3)은 계속 적용됩니다. 검색 전에 실제 임베딩 인덱스의 거리
지표를 확인하고, cosine이 아닌 지표가 있으면 변환하지 않고 오류를 알립니다.
인덱스가 없는 경우에는 `<=>`로 직접 코사인 거리를 계산합니다.

검색 직후 실제 임베딩에 전달한 질의 문자열과 결과를 표준 출력에
`print(..., flush=True)`로 즉시 출력합니다. `chunk`는 문서 내 `chunk_index`이며
0부터 시작합니다. 본문은 보충 설명을 붙이기 전 DB에 저장된 원문입니다.

```text
[RAG 검색]
  query: 휴학 신청 방법 알려줘
  결과: 검색 5건
  [1] score=0.8123 | source=학사 안내.pdf | chunk=12
      청크 본문
...
```

## 검증과 평가

```powershell
Set-Location backend

# 모델 호출 없는 규칙·API·실제 PDF·격리 DB 테스트 (PostgreSQL 실행 필요)
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check src migrations tests

# DB 서버 없이 규칙·PDF·API 수명주기 단위 테스트만 실행
.\.venv\Scripts\python.exe -m pytest -q -m "not integration"

# 모델 호출 없이 조건 해석 평가
.\.venv\Scripts\python.exe -m hsu_guide.cli evaluate --mode rules --all

# 실제 임베딩을 사용하는 검색 평가
.\.venv\Scripts\python.exe -m hsu_guide.cli evaluate --mode retrieval --all

# 실제 답변 모델까지 호출하는 전체 평가
.\.venv\Scripts\python.exe -m hsu_guide.cli evaluate --mode full --all
```

통합 테스트는 `.env`의 DB 연결 주소·계정으로 PostgreSQL의 `postgres` 관리 DB에 접속합니다.
계정에 DB 생성 권한이 필요하고 서버에 pgvector가 설치되어 있어야 합니다. 기본 Compose 환경은 이를 충족합니다.
각 테스트는 무작위 이름의 `hsu_guide_v2_test_*` DB를 생성하고 V1~V9와 이후 마이그레이션을 적용한 뒤,
필요한 테스트 문서와 고정 벡터를 준비합니다. 종료 시 해당 테스트 DB를 제거합니다.
개발 DB 초기화·기존 문서 복제·OpenAI API 키 없이 전체 테스트를 실행할 수 있습니다.

검색·전체 모델 평가는 문서와 실제 임베딩이 등록된 DB에서 실행합니다.

모델 평가는 API 사용량이 발생합니다. 결과는 docs/evaluation/v2-results/에 JSON과 Markdown으로 저장합니다.
기존 Java 평가 결과는 docs/evaluation/results/에 보존합니다.
자동 핵심어·패턴 검사는 의미 정확도와 구분해 해석합니다.

자세한 구현 범위는 docs/MIGRATION_PLAN.md와 docs/SPEC_V2.md를 확인하세요.
