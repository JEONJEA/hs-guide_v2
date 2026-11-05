# HS Guide v2 Python 이전 계획

- 작성일: 2026-10-06 (Asia/Seoul)
- 대상: C:/Users/전제서/study/hs-guide_v2
- 원본: C:/Users/전제서/study/hs-guide
- 현재 단계: Python 구현·DB 복제·프론트 연결 및 비교 검증 완료

## 1. 목표와 범위

기존 React 프론트와 PostgreSQL·pgvector의 데이터 계약을 유지하고,
Spring Boot 백엔드를 Python, FastAPI, LangChain, LangGraph로 재구현한다.
API의 경로, JSON 필드, 상태, 오류, 문서 처리 규칙과 검색·답변 동작을 유지한다.
기존 프로젝트의 파일과 DB는 변경하지 않는다.

사용자의 진행 요청에 따라 Python 서버, Docker v2 DB, 백업·복원, 실제 모델 평가를 구현·실행했다.
검증 원자료는 docs/evaluation/v2-results/에 기록한다.

## 2. 현재 준비된 자료

사용자가 복사한 자료:

- frontend/: 기존 소스, 정적 이미지, package.json, package-lock.json, Vite 설정.
  node_modules/와 dist/도 존재하지만 의존성 설치와 빌드는 잠금 파일 기준으로 재현한다.
- docs/pdf/: 원본과 동일한 PDF 13개.
- docs/document-metadata.yaml: 원본 문서 메타데이터.
- 루트 .env, .env.example, compose.yaml, .gitignore: 원본과 동일한 초기 설정.

추가 복사한 자료:

- backend/evaluation/datasets/: 평가 데이터 YAML 8개.
- backend/migrations/sql/: 기존 Flyway SQL V1~V9 원문.
- docs/archive/v1-spring/reference/spring/application.yaml: Spring 설정 원문.
- docs/archive/v1-spring/reference/spring/README.md: 기존 실행·기능 설명 원문.
- docs/의 기존 Markdown 문서 및 평가 결과 JSON:
  명세, 의도, 구현 계획, PDF 추출·문서 범위 검토와 평가 증거를 보존한다.

기존 Spring 구현 계획(PLAN.md)과 당시 기록은 docs/archive/v1-spring/에 보존했고, docs/SPEC.md와 docs/INTENT.md는 Python 기준으로 갱신했다.
이전 작업은 이 MIGRATION_PLAN.md를 기준으로 수행하고,
Python 구현에 따라 현재 명세와 실행 안내를 별도로 갱신한다.
복사한 자료의 과거 경로와 Gradle 실행 예시는 참고 자료이며 현재 실행 명령이 아니다.

## 3. Python 구성

backend/
  pyproject.toml
  uv.lock
  src/hsu_guide/
    api/
    chat/
    retrieval/
    ingestion/
    documents/
    links/
    infrastructure/
    config/
  evaluation/
    datasets/
    runner/
  migrations/
    sql/
    versions/
  tests/

역할:

- FastAPI/Uvicorn: HTTP 서버와 API.
- Pydantic: 요청·응답, 설정, 생성 답변 스키마 검증.
- LangChain/OpenAI 연동: 질문·청크 임베딩, 프롬프트와 구조화 답변 생성.
- LangGraph: 채팅 단계, 조건 분기, 요청 안의 처리 상태 연결.
- psycopg와 pgvector: 기존 테이블과 SQL에 연결.
- Alembic: 기존 SQL을 반영한 Python 마이그레이션 관리.
- Python PDF 추출기: 원본 PDF의 읽기 순서·페이지·CropBox 비교 후 선정.
- tiktoken: 기존 토큰 인코딩과 청크 크기 기준을 비교해 이전.

Python과 라이브러리 버전은 구현 착수 시 로컬 런타임·호환성을 확인하고
pyproject.toml과 uv.lock에 고정한다.

## 4. 단계별 이전

### 단계 1 — 실행 설정과 API 계약

1. Python 패키지, 서버 엔트리포인트, 설정 로더를 만든다.
2. .env의 모델·임베딩·검색 설정을 유지하고 JDBC URL은 Python 접속 형식으로 변환한다.
3. Spring 설정 원문의 학과 사전·별칭, 허용 호스트, 청크 크기,
   임베딩 배치·재시도, 출결 학기 주수 등을 Python 설정으로 이전한다.
4. 다음 API의 요청·응답 스키마와 오류 처리를 구현한다.
   - POST /api/chat
   - GET /api/documents
   - POST /api/documents
   - POST /api/documents/{id}/retry
   - POST /api/documents/{id}/reindex
5. JSON의 camelCase 필드, null 처리, 상태 enum,
   Problem Details와 HTTP 상태 코드를 기존 구현에 맞춘다.
6. multipart의 file과 JSON metadata 파트를 그대로 처리한다.
   파일 20MB와 전체 요청 21MB 제한도 유지한다.

완료 기준:
기존 프론트가 보내는 요청을 동일한 형식으로 처리하고,
검증 오류·서비스 장애 등의 응답 계약이 기존과 일치한다.

### 단계 2 — DB 연결과 데이터 준비

1. 현재 DB 스키마·확장·임베딩 모델과 차원을 확인한다.
2. V1~V9의 SQL과 데이터 보정 효과를 검토한다.
   빈 DB 초기화와 기존 DB 복제의 마이그레이션 경로를 구분한다.
3. 기존 데이터를 백업하고 별도 v2 DB에 복원한다.
   문서, 청크, 벡터, 공식 링크 및 관련 DB 이력을 보존한다.
4. 복제 DB에는 과거 데이터 보정 SQL을 무조건 다시 실행하지 않는다.
   Alembic 기준 버전 설정은 스키마 확인 후 복제 DB에 적용한다.
5. 시작 시 vector 차원과 설정의 일치를 검증한다.
6. LangChain 기본 벡터 저장소의 새 테이블 생성 대신,
   현재 document_chunks 스키마에 맞는 검색·저장 어댑터를 사용한다.

기본 병행 실행 포트:
- 기존 백엔드 8080, v2 백엔드 8081.
- 기존 프론트 5173, v2 프론트 5174.
- 기존 DB 5432, v2 DB 5433.

실제 기존 .env와 실행 상태를 확인해 사용 중인 포트를 먼저 확인한다.
v2는 별도 Compose 프로젝트와 DB 볼륨을 사용한다.
새 서버는 기본적으로 복제 DB에 연결하고 DB URL은 설정으로 교체 가능하게 한다.

완료 기준:
동일 스키마·동일 데이터의 복제 DB를 조회할 수 있고,
기존 DB의 내용이 변경되지 않는다.

### 단계 3 — 조건 해석과 검색

기존 청크·벡터를 이용해 PDF 재처리 없이 검색부터 이전한다.

- 학과 사전, 별칭, 조사와 붙여 쓴 표현.
- 입학 연도, 학년도, 제도 시행 시점의 구분.
- 명시적 필터와 질문 해석의 충돌·정정.
- 문서 유형, 시행 기간, 입학 연도 범위 필터.
- cosine similarity, Top-K와 최소 점수.
- 학사일정, 전화번호, 졸업학점과 검토된 표의 순위·본문 보정.

기존 JDBC SQL과 Java 규칙을 Python으로 옮기고
LangChain에서 사용할 검색 어댑터로 감싼다.

완료 기준:
동일 조건·동일 질의 벡터에서 검색 순위와 필터 결과를 비교하고,
기존 데이터셋의 검색 근거를 유지한다.

### 단계 4 — LangChain과 LangGraph 채팅

기존 ChatService의 우선순위를 유지한다.

질문 입력
  → 공식 링크 요청 처리
  → 출결 질문 처리
  → 조건 및 clarification 후속 입력 해석
  → 조건 부족이면 NEEDS_CLARIFICATION 반환
  → 임베딩과 검색
  → 검색 근거 부족이면 INSUFFICIENT_EVIDENCE 반환
  → LangChain으로 구조화 답변 생성
  → 인용 ID·답변 검증
  → 실제 청크에서 출처 조립
  → 전화번호 답변 형식 보정, 관련 공식 링크 첨부
  → 응답

- 링크만 묻는 질문은 임베딩·생성 모델 호출 없이 처리한다.
- 혼합 질문은 PDF 근거와 관련 링크를 함께 반환한다.
- 출결 계산은 기존 규칙과 공식 근거 확인 절차를 이전한다.
- 조건 해석과 계산 규칙은 Python 함수로 구현하고 그래프 노드에서 호출한다.
- clarification은 클라이언트가 전달하는 기존 형식을 사용한다.
- 그래프 상태는 요청 안에서 관리하며 대화 저장용 DB 테이블을 추가하지 않는다.
- 정정한 조건이 기존 조건을 덮어쓰는 규칙을 유지한다.
- sources는 검증된 실제 검색 결과의 문서·페이지·URL로만 만든다.
- 프롬프트의 검색 본문과 지시문을 분리하고 출력 스키마를 검증한다.
- 시간, 토큰 수, 검색 건수와 traceId 관측 정보를 유지한다.

완료 기준:
세 응답 상태, 후속 질문, 공식 링크, 출결, 인용 검증이
기존 API 계약과 주요 사례에 맞게 동작한다.

### 단계 5 — PDF ingestion과 문서 상태

1. docs/pdf/를 입력 경로로 사용한다.
   document-metadata.yaml의 originalFileName을 이 폴더에서 찾는다.
2. 실제 PDF로 Python 추출기의 페이지·읽기 순서·CropBox 동작을 비교한다.
3. 손상·암호화·텍스트 없음·깨진 문자 비율과 제어문자 정리를 이전한다.
4. 제목·문단·토큰 제한, overlap, 학사일정·전화번호 청크와
   검토된 문서 구간·입학 연도 범위 보정을 이전한다.
5. 등록·재처리·재색인의 저장 로직을 구현한다.
   - SHA-256 중복과 원본 파일 확인.
   - PROCESSING/READY/FAILED 및 30분 처리 임대 규칙.
   - 처리 시도 번호와 행 잠금을 통한 동시 처리 제어.
   - 실패한 신규 처리의 부분 청크 제거.
   - 재색인 성공 시 원자적 청크 교체, 실패 시 기존 청크 보존.
6. 외부 모델 호출 동안 긴 DB 트랜잭션을 유지하지 않는다.

완료 기준:
PDF 13개의 페이지·청크·핵심 사실을 비교하고,
등록 실패·동시 재시도·재색인 실패의 데이터 무결성을 확인한다.
비교가 끝나기 전 기존 문서를 일괄 재색인하지 않는다.

### 단계 6 — 프론트 연결과 평가

1. v2 Vite 포트와 API 프록시를 v2 서버에 연결한다.
2. 문서 목록·등록·재처리·재색인과 채팅 후속 입력을 화면에서 확인한다.
3. 평가 데이터 YAML 8개를 읽는 Python 러너를 구현한다.
4. 기본 45문항, 홀드아웃 10문항과 추가 회귀 데이터셋을 실행한다.
5. 학사일정, 공식 링크와 출결은 기존 Java 사례와 검증 기록을 기준으로 보완한다.
6. 기존 평가 결과는 비교 기준으로 보존하고 v2 결과를 별도 위치에 저장한다.
7. 모델 호출 없는 규칙·API·DB 테스트와 실제 모델 평가를 구분한다.
   모델 평가는 구현 검증 단계에 실행하고 사용량을 기록한다.

완료 기준:
응답 상태, 조건, 주요 값·단위, 근거 문서·페이지와 데이터 무결성에
설명되지 않은 회귀가 없다.
LLM 답변 문장의 완전한 일치를 완료 기준으로 삼지 않는다.
추출·검색 차이가 있으면 원인과 영향, 보완 결과를 기록한다.

### 단계 7 — 실행 문서와 독립 실행 정리

- Python용 README와 실행·마이그레이션·문서 등록·평가 명령을 작성한다.
- .env.example과 .gitignore를 Python 프로젝트에 맞춘다.
- 의존성 잠금 파일과 v2 Compose 설정으로 설치를 재현한다.
- 새 환경에서 초기화하는 경로와 기존 데이터를 복원하는 경로를 문서화한다.
- 기존 프로젝트를 참조하지 않아도 v2를 설치하고 실행할 수 있게 한다.

## 5. 주요 위험과 대응

- PDF 추출 차이: 기존 청크로 채팅 이전을 먼저 끝내고,
  실제 PDF 비교를 통해 청크와 페이지 정확도를 확인한다.
- 검색 동작 차이: 일반적인 vector search로 대체하지 않고
  기존 SQL·규칙·순위 보정을 옮긴다.
- DB 이력 차이: 기존 Flyway 이력을 보존하고
  복제 DB의 기준 상태를 확인한 뒤 Python 마이그레이션을 적용한다.
- 프론트 호환성: Pydantic·FastAPI 기본 응답에 의존하지 않고
  기존 JSON과 오류 계약을 명시적으로 맞춘다.

## 6. 구현 완료 산출물

- 독립 실행 가능한 Python/FastAPI 백엔드.
- LangChain 모델·임베딩 연동과 LangGraph 채팅 흐름.
- 기존 프론트와 동일한 API 계약.
- 기존 스키마·데이터를 유지한 v2 DB와 초기화·복원 절차.
- 기존 문서 처리·검색·답변 로직을 재현한 구현.
- 잠금 파일, 실행 안내, 테스트·평가 비교 보고서.
