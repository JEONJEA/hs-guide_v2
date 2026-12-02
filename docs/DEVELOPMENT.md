# 개발 환경 상세 안내

프로젝트 소개와 기본 실행 순서는 [README](../README.md)를 참고하세요. 이 문서는 DB 초기화·복제, 환경변수, API 계약과 검색 로그를 설명합니다.

## DB 초기화와 기존 데이터 복제

기본 연결은 `127.0.0.1:5433/hsu_guide_v2`입니다. Docker Compose 프로젝트와 볼륨은 v2 전용이며, 저장소 파일을 다른 PC로 복사해도 DB 데이터가 자동으로 따라오지는 않습니다.

아래 명령은 의존성 설치와 `.env` 설정, 대상 DB 실행을 마친 뒤 프로젝트 루트의 PowerShell에서 실행합니다.

### 빈 DB 초기화

```powershell
.\backend\.venv\Scripts\python.exe -m hsu_guide.cli db upgrade
```

이 명령은 빈 DB에 기존 V1~V9 SQL과 이후 Alembic 마이그레이션을 적용하고 공식 링크 6개를 등록합니다. PDF 문서와 임베딩은 자동으로 채워지지 않습니다.

마이그레이션 이력이 없는 기존 스키마가 있으면 과거 데이터 보정 SQL을 재실행하지 않고 중단합니다. baseline이 완료된 DB에서는 아직 적용하지 않은 이후 마이그레이션만 실행합니다.

### 기존 DB 컨테이너에서 복제

다음 예시는 기존 컨테이너 이름이 `hsu-guide-postgres-1`인 경우입니다. 실제 원본 컨테이너 이름에 맞춰 `--source-container`를 지정합니다.

```powershell
.\backend\.venv\Scripts\python.exe -m hsu_guide.cli db clone --source-container hsu-guide-postgres-1
.\backend\.venv\Scripts\python.exe -m hsu_guide.cli db baseline
.\backend\.venv\Scripts\python.exe -m hsu_guide.cli db upgrade
.\backend\.venv\Scripts\python.exe -m hsu_guide.cli db check
```

`clone`은 원본 컨테이너에서 읽기 전용 `pg_dump`를 실행해 v2 DB에 복원합니다. 대상 DB에 `documents` 테이블이 이미 있으면 덮어쓰지 않습니다. 복제는 빈 대상 DB에 수행하므로 복제 전에 `db upgrade`로 테이블을 생성하지 않습니다.

복제와 baseline이 완료된 DB에서는 `clone`과 `baseline`을 다시 실행할 필요가 없습니다. 이후 변경은 `db upgrade`로 적용하고 `db check`로 확인합니다. 마이그레이션 명령은 이름이 `hsu_guide_v2`로 시작하는 DB에만 적용됩니다.

## 환경변수와 기본 설정

[.env.example](../.env.example)을 기준으로 프로젝트 루트 `.env`를 구성합니다. `HSU_DB_URL`은 `postgresql://` 형식을 사용하며, Compose의 DB 이름·포트·계정과 일치해야 합니다.

| 변수 | 기본값 또는 용도 |
|---|---|
| `HSU_DB_URL` | `postgresql://127.0.0.1:5433/hsu_guide_v2` |
| `HSU_DB_NAME` / `HSU_DB_PORT` | `hsu_guide_v2` / `5433` |
| `HSU_DB_USERNAME` / `HSU_DB_PASSWORD` | 로컬 Compose 기본 계정 `hsu_guide` / `hsu_guide` |
| `HSU_DB_VALIDATE_ON_START` | `true` |
| `OPENAI_API_KEY` | 서버에서 사용하는 API 키 |
| `HSU_OPENAI_CHAT_MODEL` | `gpt-6-luna` |
| `HSU_OPENAI_EMBEDDING_MODEL` | `text-embedding-3-small` |
| `HSU_OPENAI_EMBEDDING_DIMENSIONS` | `1536` |
| `HSU_RETRIEVAL_TOP_K` / `HSU_RETRIEVAL_MIN_SCORE` | `5` / `0.3` |
| `HSU_CHAT_MAX_COMPLETION_TOKENS` | `3000` |
| `HSU_ATTENDANCE_SEMESTER_WEEKS` | `15` |
| `HSU_CHUNKING_MAX_TOKENS` / `HSU_CHUNKING_OVERLAP_TOKENS` | `800` / `80` |
| `HSU_INGESTION_AUTO_SYNC_ENABLED` | `true`. 서버 시작 시 PDF 폴더 자동 등록 |
| `HSU_INGESTION_PDF_DIR` / `HSU_INGESTION_METADATA_MANIFEST` | `docs/pdf` / `docs/document-metadata.yaml` (프로젝트 루트 기준) |
| `HSU_INGESTION_AUTO_METADATA_ENABLED` | `true`. manifest에 없는 PDF의 metadata를 LLM으로 추출 |
| `HSU_INGESTION_DEFAULT_SOURCE_URL` | `https://www.hs.ac.kr/`. 추출 항목에 넣는 임시 출처 URL |

청킹 등 `.env.example`에 없는 선택 설정도 루트 `.env`에 추가할 수 있습니다. 기본값과 학과 사전·별칭·링크 허용 호스트는 [config/defaults.yaml](../backend/src/hsu_guide/config/defaults.yaml), 설정 로딩과 검증은 [config/settings.py](../backend/src/hsu_guide/config/settings.py)에 있습니다.

임베딩 차원을 바꾸려면 설정 변경과 함께 스키마 변경 및 전체 재색인이 필요합니다. 현재 스키마와 설정 검증은 1536차원을 기준으로 합니다.

`HSU_DB_VALIDATE_ON_START=false`는 시작 시 스키마 검증만 생략합니다. 연결 풀 초기화는 항상 수행하며 `/health`는 이 옵션과 관계없이 스키마를 검사합니다.

## API 계약

| Method | 경로 | 기능 |
|---|---|---|
| POST | `/api/chat` | 근거 기반 답변, 추가 질문, 출결, 공식 링크 |
| GET | `/api/documents` | 문서 목록·처리 상태 |
| POST | `/api/documents` | PDF와 JSON metadata 등록 |
| POST | `/api/documents/{id}/retry` | 실패·만료된 처리 재시도 |
| POST | `/api/documents/{id}/reindex` | READY 문서의 원본 PDF 재색인 |

채팅 JSON은 `answer`, `status`, `sources`, `retrieval`, `clarification`, `links`를 포함합니다. 추가 질문에서는 직전 `clarification`을 다음 요청에 함께 보냅니다. HTTP 오류는 Problem Details와 `code`, `message`, `path`, `timestamp`, `traceId`를 반환합니다.

요청·응답 모델은 [api/models.py](../backend/src/hsu_guide/api/models.py), 실제 API 스키마는 실행 중인 백엔드의 `/swagger-ui.html`과 `/v3/api-docs`에서 확인합니다.

### PDF 등록과 재색인

파일 제한은 20MB, 전체 요청 제한은 21MB입니다. 청크의 기본 최대 크기는 800토큰, overlap은 80토큰입니다.

페이지·제목·문단, 전화번호 행, 학사일정 이벤트와 적용 연도 보정을 유지합니다. 큰 PDF는 PDFium, 작은 표·안내 PDF는 pdfplumber로 추출하며 페이지 범위를 보존합니다. 추출기 차이로 재색인 후 청크 경계가 원본 Java 구현과 완전히 같지는 않습니다.

재색인은 등록된 원본 PDF와 동일한 파일을 사용합니다. 새 청크와 임베딩을 모두 준비한 뒤 교체하며 실패 시 기존 청크를 보존합니다. 메타데이터 기준은 [document-metadata.yaml](document-metadata.yaml)을 참고하세요.

### PDF 폴더 자동 등록

서버를 시작하면 `docs/pdf/`의 PDF를 백그라운드에서 한 번 확인합니다. 계약은 [SPEC.md](SPEC.md#pdf-폴더-자동-등록-2026-12-02)를 따릅니다.

- [document-metadata.yaml](document-metadata.yaml)에 `originalFileName`이 같은 항목이 있으면 그 값으로 등록합니다. 이미 `READY`이고 값이 같으면 건너뜁니다.
- 항목이 없고 DB에도 없으면 LLM이 앞 3페이지에서 metadata를 추출해 manifest 끝에 `# auto-generated` 주석과 함께 덧붙인 뒤 등록합니다. `sourceUrl`은 임시 기본값이므로 공식 원본 URL로 고치고, 값을 확인한 뒤 주석을 지웁니다.
- 항목은 없지만 DB에 같은 PDF가 있으면(문서 화면으로 등록한 경우) DB 값을 그대로 둡니다.
- `READY` 문서의 manifest 값을 고치고 서버를 다시 시작하면 그 문서의 청크와 임베딩을 다시 만듭니다.
- 결과는 문서 목록 화면의 상태와 서버 로그의 `PDF folder sync done: registered=… extracted=… reprocessed=… skipped=… failed=…`로 확인합니다.

같은 동기화를 수동으로 실행하거나, DB·manifest를 바꾸지 않고 결과만 미리 볼 수 있습니다. 기능을 처음 켜기 전에는 점검 모드로 manifest와 DB 차이를 확인하세요. `reprocessed`로 나오는 문서는 다음 시작 때 재처리됩니다.

```powershell
cd backend
uv run hsu-guide ingest --dry-run
uv run hsu-guide ingest
```

## 검색과 로그

벡터 검색은 코사인 거리(`<=>`)의 오름차순을 기본으로 하며, `score = 1 - distance`로 코사인 유사도를 계산합니다. 기본 Top-K는 5, 최소 점수는 0.3입니다. 학과·연도·문서 유형 등의 필터와 제도·학사일정·전화번호 순위 보정을 함께 적용합니다.

검색 전에 실제 임베딩 인덱스의 거리 지표를 확인하고, cosine이 아닌 지표가 있으면 변환하지 않고 오류를 알립니다. 인덱스가 없는 경우에는 `<=>`로 직접 코사인 거리를 계산합니다.

검색 직후 실제 임베딩에 전달한 질의 문자열과 결과를 표준 출력에 `print(..., flush=True)`로 출력합니다. `chunk`는 문서 내 `chunk_index`이며 0부터 시작합니다. 본문은 보충 설명을 붙이기 전 DB에 저장된 원문입니다.

```text
[RAG 검색]
  query: 휴학 신청 방법 알려줘
  결과: 검색 5건
  [1] score=0.8123 | source=학사 안내.pdf | chunk=12
      청크 본문
...
```

위 로그는 형식 예시입니다.

## 통합 테스트 환경

통합 테스트는 `.env`의 DB 연결 주소·계정으로 PostgreSQL의 `postgres` 관리 DB에 접속합니다. 계정에 DB 생성 권한이 필요하고 서버에 pgvector가 설치되어 있어야 합니다. 기본 Compose 환경은 이를 충족합니다.

각 테스트는 무작위 이름의 `hsu_guide_v2_test_*` DB를 생성하고 V1~V9와 이후 마이그레이션을 적용한 뒤, 필요한 테스트 문서와 고정 벡터를 준비합니다. 종료 시 해당 테스트 DB를 제거합니다.

개발 DB 초기화·기존 문서 복제·OpenAI API 키 없이 전체 테스트를 실행할 수 있습니다. 검색·전체 모델 평가는 별도로 문서와 실제 임베딩이 등록된 DB에서 실행합니다. 테스트와 평가 명령은 [README의 테스트와 평가](../README.md#9-테스트와-평가)를 참고하세요.
