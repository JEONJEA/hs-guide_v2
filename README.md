# HS Guide v2

한신대학교 공식 학사 문서를 바탕으로 질문에 답하고, 답변의 근거가 되는 문서와 페이지를 함께 제공하는 RAG 기반 학사정보 안내 서비스입니다.

## 목차

1. [프로젝트 소개](#1-프로젝트-소개)
2. [개발 배경과 목적](#2-개발-배경과-목적)
3. [주요 기능](#3-주요-기능)
4. [서비스 화면](#4-서비스-화면)
5. [기술 스택](#5-기술-스택)
6. [시스템 구조와 처리 흐름](#6-시스템-구조와-처리-흐름)
7. [코드 구조](#7-코드-구조)
8. [실행 방법](#8-실행-방법)
9. [테스트와 평가](#9-테스트와-평가)

## 1. 프로젝트 소개

HS Guide는 학생이 학사 규정을 자연어로 질문하고, 자신의 상황에 적용되는 내용을 출처와 함께 확인할 수 있도록 만든 웹 서비스입니다. 등록된 공식 PDF에서 관련 내용을 검색한 뒤 그 내용을 근거로 답변합니다.

학과나 입학년도 등 적용 조건이 부족하면 추가 질문으로 필요한 정보를 확인합니다. 답변할 근거가 없는 경우에는 등록된 문서에서 확인할 수 없다고 안내합니다. 공식 홈페이지 안내는 별도로 등록된 URL을 사용합니다.

v2는 기존 Spring 백엔드의 기능과 API 계약을 Python으로 옮긴 버전입니다. React 화면과 PostgreSQL·pgvector 스키마를 유지하면서 FastAPI, LangChain, LangGraph로 API와 질문 처리 흐름을 구현했습니다.

## 2. 개발 배경과 목적

한신대학교의 학사정보는 학사편람, 학칙, 교육과정, 휴학·복학 안내 등 여러 문서에 나뉘어 있습니다. 학생이 필요한 정보를 찾으려면 문서의 위치를 알아야 하고, 긴 PDF 안에서 관련 조항과 표를 직접 확인해야 합니다. 같은 주제라도 학과, 입학년도, 시행 기간에 따라 적용 규정이 달라질 수 있습니다.

이 프로젝트는 이러한 정보를 질문으로 찾고, 답변의 근거까지 확인할 수 있도록 하는 것을 목표로 합니다. 개발 과정에서는 RAG의 각 단계가 검색과 답변 품질에 어떤 영향을 주는지 직접 구현하고 평가합니다.

- **정보 접근:** 여러 공식 문서에 흩어진 학사정보를 자연어 질문으로 검색합니다.
- **적용 조건 구분:** 학과·입학년도·학년도·시행 기간을 반영해 질문에 맞는 근거를 찾습니다.
- **출처 확인:** 답변에 사용한 문서명과 페이지를 제공하고, 실제 검색 결과와 인용을 연결합니다.
- **구현과 평가:** PDF 추출, 청킹, 임베딩, 검색, 답변 생성, 인용 검증을 구현하고 단계별 품질을 측정합니다.

## 3. 주요 기능

| 기능 | 설명 |
|---|---|
| 근거 기반 학사정보 답변 | 등록된 공식 PDF에서 관련 내용을 검색해 답변합니다. |
| 출처 표시와 인용 검증 | 문서명·페이지·공식 원본 URL을 표시하고, 모델의 인용이 검색 결과에 존재하는지 검사합니다. |
| 적용 조건 검색 | 학과, 입학년도, 학년도, 문서 유형, 시행 기간 등으로 검색 대상을 구분합니다. |
| 추가 질문과 조건 정정 | 부족한 조건을 묻고, 후속 입력에서 전달한 조건이나 정정을 반영합니다. |
| 공식 홈페이지 안내 | 등록된 기관·학과·학사 시스템의 공식 링크를 안내하고, 대상이 모호하면 추가로 묻습니다. |
| 출결 계산 | 공식 출결 근거를 확인한 뒤 주당 수업 횟수에 따라 계산합니다. |
| 학교 문의 안내 | 문서에서 답을 찾지 못했거나 비슷한 질문·추가 질문이 3번 이상 반복되면 대표번호와 교내 전화번호 페이지를 안내합니다. |
| 문서 관리 | PDF와 적용 조건을 등록하고 처리 상태를 확인하며, 실패한 처리의 재시도와 원본 PDF 재색인을 지원합니다. |

## 4. 서비스 화면

| 화면 | 경로 | 사용 흐름 |
|---|---|---|
| 학사정보 채팅 | `/` | 질문 입력 → 필요한 조건 추가 입력 → 답변 및 출처 확인 |
| 문서 관리 | `/documents` | PDF·메타데이터 등록 → 처리 상태 확인 → 필요 시 재시도 또는 재색인 |

채팅 화면은 답변, 추가 질문, 근거 부족 상태를 구분해 보여줍니다. 출처 카드에는 문서명과 페이지가 표시되며, 원본 URL이 있으면 해당 공식 페이지로 이동할 수 있습니다. 공식 홈페이지를 요청한 경우에는 바로가기 링크를 제공합니다.

근거 부족 답변 아래에는 학교 대표번호와 교내 전화번호 페이지 링크를 함께 표시합니다. 답변은 받았지만 비슷한 질문을 3번 이상 반복하거나, 같은 질문에 대한 추가 질문이 3번 이상 이어진 경우에도 같은 안내를 표시해 사람에게 문의할 수 있게 합니다.

문서 관리 화면에서는 문서 유형, 학과, 적용 입학년도, 시행 기간 등의 메타데이터를 입력합니다. 등록 문서는 `PROCESSING`, `READY`, `FAILED` 상태로 표시됩니다.

## 5. 기술 스택

| 영역 | 기술 | 역할 |
|---|---|---|
| 프론트엔드 | React 19, Vite | 채팅 및 문서 관리 화면 |
| 백엔드 API | Python, FastAPI, Uvicorn, Pydantic | HTTP 요청 처리, 요청·응답 검증, API 문서 |
| 질문 처리 흐름 | LangGraph | 공식 링크·출결·조건 확인·검색·답변 생성의 분기와 실행 순서 |
| 모델 연동 | LangChain, OpenAI API | 질문·문서 임베딩과 검색 근거 기반 답변 생성 |
| 저장 및 검색 | PostgreSQL, pgvector, psycopg | 문서·청크·메타데이터 저장, 벡터 검색 |
| PDF 처리 | pdfplumber, PDFium, tiktoken | 페이지별 텍스트 추출과 토큰 기준 청킹 |
| DB 마이그레이션 | Alembic | 스키마 변경과 기존 스키마의 이력 관리 |
| 개발 및 검증 | Docker Compose, pytest, Ruff | 로컬 DB 실행, 테스트, 정적 검사 |

## 6. 시스템 구조와 처리 흐름

```mermaid
flowchart LR
    User[사용자] --> UI[React 화면]
    UI --> API[FastAPI]
    API --> Documents[문서 등록 처리]
    API --> Chat[LangGraph 질문 처리]
    Documents --> DB[(PostgreSQL · pgvector)]
    Chat --> DB
    Documents --> AI[OpenAI API]
    Chat --> AI
```

### 문서 등록

```text
PDF + 메타데이터 등록 (문서 관리 화면)
또는 docs/pdf/에 PDF 추가 후 서버 시작 (메타데이터는 manifest, 없으면 LLM 추출)
  → 파일 검증 및 페이지별 텍스트 추출
  → 제목·문단을 고려한 청킹
  → 임베딩 생성
  → 문서·청크·메타데이터·벡터 저장
```

문서와 청크에는 물리 페이지, 학과, 연도, 적용 입학년도, 시행 기간 등의 정보를 보존합니다. 재색인에서는 새 청크와 임베딩이 모두 준비된 뒤 기존 청크를 교체하며, 처리에 실패하면 기존 검색 데이터를 유지합니다.

### 질문 처리

```text
질문 입력
  → 공식 링크 요청 확인
  → 출결 계산 요청 확인
  → 적용 조건 및 후속 입력 해석
  → 관련 문서 검색
  → 검색 근거를 사용한 답변 생성
  → 인용 검증
  → 답변·출처·추가 질문·링크 응답
```

공식 링크나 출결 요청은 해당 분기에서 처리하고, 필요한 조건이 부족하거나 근거가 없으면 그 단계에서 응답합니다. 공식 링크 안내와 출결 계산은 모델을 호출하지 않습니다. 조건 해석은 Python 규칙으로 처리하고, 임베딩과 답변 생성은 LangChain을 통해 모델을 호출합니다.

검색은 적용 조건을 반영한 코사인 검색에 정규화한 주제·학과·제목·본문 일치와 복합 질문의 근거 확보를 함께 사용합니다. 기본 설정은 **청크 최대 800토큰, overlap 80토큰, Top-K 5, 벡터 검색 최소 유사도 0.3**입니다. 충분한 이름·주제·요청 항목 일치가 확인되는 근거와 전화번호표 행은 최소 코사인 점수 밖에서도 선택될 수 있으며, 표시하는 점수는 실제 코사인 값입니다. 선택 근거는 [청킹 실험 보고서](docs/evaluation/chunk-experiment/analysis.md), 현재 검색 계약과 검증은 [답변 형식·검색 개선 검증 요약](docs/evaluation/20261017-answer-format-and-search.md)에 정리했습니다.

후속 질문에 필요한 조건은 클라이언트가 다음 요청에 함께 전달합니다. 서버의 그래프 상태는 요청 안에서 유지합니다. 서버는 대화 이력을 저장하지 않으므로, 비슷한 질문이나 추가 질문의 반복 여부는 클라이언트가 자신의 대화 목록으로 판단해 학교 문의 안내를 표시합니다.

## 7. 코드 구조

```text
hs-guide_v2/
├── backend/
│   ├── src/hsu_guide/
│   │   ├── api/             # API, 요청·응답 모델, 오류 처리
│   │   ├── chat/            # 질문 처리 그래프, 출결 계산, 답변 형식
│   │   ├── ingestion/       # PDF 추출과 청킹
│   │   ├── retrieval/       # 검색과 적용 조건 해석
│   │   ├── documents/       # 문서 등록, 처리 상태, 재색인
│   │   ├── links/           # 공식 링크 조회와 대상 해석
│   │   ├── infrastructure/  # DB, SQL, 모델 연동, 데이터 복제
│   │   ├── config/          # 환경변수와 기본 설정
│   │   ├── evaluation/      # 평가 실행과 청킹 실험
│   │   ├── services.py      # 서비스 구성과 의존성 연결
│   │   └── cli.py           # 서버, DB, 평가 명령
│   ├── migrations/         # 기존 SQL 및 Alembic 마이그레이션
│   ├── evaluation/datasets/ # 평가 데이터셋
│   └── tests/              # 단위·통합 테스트
├── frontend/
│   └── src/
│       ├── App.jsx         # 채팅 화면
│       ├── contact.js      # 학교 문의 안내 조건과 연락처
│       ├── Documents.jsx   # 문서 관리 화면
│       └── api/            # 백엔드 API 호출
├── docs/
│   ├── pdf/                # 원본 PDF
│   ├── evaluation/         # 평가 및 실험 보고서
│   └── archive/v1-spring/  # 초기 Spring 구현 시절의 계획·설정·기록
├── ops/                    # 개발 서버 실행 및 운영 스크립트
└── compose.yaml            # 로컬 PostgreSQL·pgvector 구성
```

질문 처리 흐름은 [chat/graph.py](backend/src/hsu_guide/chat/graph.py), 적용 조건 해석은 [retrieval/rules.py](backend/src/hsu_guide/retrieval/rules.py), 검색은 [retrieval/store.py](backend/src/hsu_guide/retrieval/store.py)에서 확인할 수 있습니다. 문서 등록 흐름은 [documents/service.py](backend/src/hsu_guide/documents/service.py), API 진입점은 [api/app.py](backend/src/hsu_guide/api/app.py)입니다.

## 8. 실행 방법

### 준비 사항

- Python 3.12~3.14
- 프론트엔드 의존성을 설치하고 Vite를 실행할 수 있는 Node.js와 npm
- Docker 및 Docker Compose
- PDF 등록과 일반 문서 기반 답변에 사용할 OpenAI API 키

기본 포트는 백엔드 `8081`, 프론트엔드 `5174`, DB `5433`이며 DB 이름은 `hsu_guide_v2`입니다. 아래 명령은 프로젝트 루트의 PowerShell에서 실행합니다.

### 환경 설정과 백엔드 실행

```powershell
# 환경 설정 파일이 없을 때 생성
if (-not (Test-Path -LiteralPath '.env')) {
    Copy-Item -LiteralPath '.env.example' -Destination '.env'
}
```

루트 `.env`에 DB 연결 정보와 `OPENAI_API_KEY`를 입력한 뒤 실행합니다.

```powershell
# 백엔드 의존성 설치
.\backend\setup.ps1

# 로컬 DB 실행
docker compose up -d --wait

# 빈 DB 초기화 또는 마이그레이션 이력이 있는 DB의 이후 변경 적용
.\backend\.venv\Scripts\python.exe -m hsu_guide.cli db upgrade

# DB 연결·스키마·데이터 수 확인
.\backend\.venv\Scripts\python.exe -m hsu_guide.cli db check

# 백엔드 실행
.\backend\run.ps1
```

마이그레이션 이력이 없는 기존 DB를 가져오는 경우에는 [DB 복제와 baseline 절차](docs/DEVELOPMENT.md#db-초기화와-기존-데이터-복제)를 먼저 확인하세요.

### 프론트엔드 실행

다른 PowerShell 터미널에서 프로젝트 루트를 기준으로 실행합니다.

```powershell
Set-Location frontend
npm ci
npm run dev
```

| 확인 항목 | 주소 |
|---|---|
| 채팅 화면 | http://127.0.0.1:5174/ |
| 문서 관리 | http://127.0.0.1:5174/documents |
| Swagger | http://127.0.0.1:8081/swagger-ui.html |
| OpenAPI | http://127.0.0.1:8081/v3/api-docs |
| 상태 확인 | http://127.0.0.1:8081/health |

### 초기 문서 등록

새 DB에는 공식 링크 6개가 등록됩니다. PDF 문서는 백엔드를 시작하면 `docs/pdf/`에서 자동으로 등록되며, 임베딩을 만드는 동안에도 서버는 요청을 받습니다. 메타데이터는 [문서 메타데이터](docs/document-metadata.yaml)의 같은 파일명 항목을 쓰고, 항목이 없는 PDF는 LLM이 추출한 초안을 그 파일 끝에 덧붙입니다. 추가된 항목의 `sourceUrl`과 값은 직접 확인해 고쳐 주세요. 자세한 동작과 점검 명령은 [PDF 폴더 자동 등록](docs/DEVELOPMENT.md#pdf-폴더-자동-등록)을 참고하세요.

문서 관리 화면에서 PDF와 메타데이터를 직접 등록하는 방법도 그대로 쓸 수 있습니다.

설치와 DB 준비를 마친 뒤에는 `ops/start-dev.ps1`로 두 서버를 숨김 창에서 함께 실행할 수 있습니다. 로그와 PID는 `ops/runtime/`에 저장합니다.

환경변수, API 계약, 검색 로그, DB 복제 절차는 [개발 환경 상세 안내](docs/DEVELOPMENT.md)에 정리했습니다.

## 9. 테스트와 평가

### 테스트 실행

프로젝트 루트에서 PowerShell로 실행합니다.

```powershell
Set-Location backend

# 규칙·API·실제 PDF·격리 DB 테스트 (PostgreSQL 실행 필요)
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check src migrations tests

# DB 서버 없이 단위 테스트만 실행
.\.venv\Scripts\python.exe -m pytest -q -m "not integration"
```

통합 테스트는 무작위 이름의 `hsu_guide_v2_test_*` DB를 생성해 실행하고 종료 시 제거합니다. DB 생성 권한과 pgvector가 필요하며, 기본 Compose 환경은 이를 충족합니다. 테스트는 OpenAI API 키 없이 실행할 수 있습니다. 자세한 DB 연결 조건은 [통합 테스트 환경](docs/DEVELOPMENT.md#통합-테스트-환경)을 참고하세요.

### 단계별 평가

`backend/`에서 다음 명령을 실행합니다. 평가 데이터셋은 9개, 총 126문항입니다. 이 중 `hsu-rag-answer-format.yaml`(24문항)은 2026-10-17 답변 형식 검증용으로 추가한 것이며, 아래 대표 평가 기록은 그 이전 8개·102문항 기준입니다.

```powershell
# 모델 호출 없는 조건 해석 평가
.\.venv\Scripts\python.exe -m hsu_guide.cli evaluate --mode rules --all

# 실제 임베딩을 사용하는 검색 평가
.\.venv\Scripts\python.exe -m hsu_guide.cli evaluate --mode retrieval --all

# 실제 답변 모델까지 호출하는 전체 평가
.\.venv\Scripts\python.exe -m hsu_guide.cli evaluate --mode full --all
```

검색·전체 평가는 문서와 실제 임베딩이 등록된 DB에서 실행하며, API 사용량이 발생합니다. 결과는 `docs/evaluation/v2-results/`에 JSON과 Markdown으로 저장합니다. 자동 핵심어·패턴 검사는 의미 정확도와 구분해 해석합니다.

### 대표 평가 기록

2026-10-10 기록된 로컬 재색인 및 검색 평가 결과입니다. 원본 PDF 13개에 800토큰·overlap 80토큰·Top-K 5를 적용했습니다.

| 항목 | 결과 |
|---|---|
| 문서 / 청크 수 | 13개 / 691개 |
| 검색 평가 자동 통과 | 101/102문항, 실행 오류 0건 |
| Hit@5 / Recall@5 | 98.91% / 98.91% |
| MRR@5 | 0.9130 |

검색 지표는 정답 근거가 있는 92문항을 대상으로 계산했습니다. 이 실행에서는 답변 생성 모델을 호출하지 않았으며, 결과는 검색 품질에 대한 기록입니다. 상세 조건과 실패 사례는 [로컬 재색인 평가 보고서](docs/evaluation/local-reindex-800-80/README.md)에서 확인할 수 있습니다.

- [청킹 설정 비교와 선택 근거](docs/evaluation/chunk-experiment/analysis.md)
- [Python 전환 검증 및 답변 평가 기록 · 2026-10-06](docs/evaluation/V2_VALIDATION.md)
- [평가 문서 안내](docs/evaluation/README.md)
- [v2 구현 계약](docs/SPEC_V2.md)
- [Python 전환 계획](docs/MIGRATION_PLAN.md)
