# Intent: HS Guide — 한신대학교 학사정보 RAG 기반 AI Assistant

- 작성자: HS Guide 프로젝트 팀
- 상태: Draft
- 최종 수정일: 2026-12-02
- 후속 문서: [SPEC.md](./SPEC.md), [SPEC_V2.md](./SPEC_V2.md), [MIGRATION_PLAN.md](./MIGRATION_PLAN.md), [PDF 폴더 자동 등록 계획](./plans/2026-12-02-pdf-auto-ingest.md)
- v1(Spring) 구현 계획: [archive/v1-spring/PLAN.md](./archive/v1-spring/PLAN.md)

## 1. 문제 (Problem)

한신대학교의 학사정보는 학사편람, 학칙, 교육과정, 수강신청 안내, 휴학·복학 안내, 학사 공지 등 여러 공개 문서에 나뉘어 있다. 학생이 졸업요건이나 휴학 가능 기간처럼 자신의 상황에 맞는 정보를 찾으려면 문서의 위치를 먼저 알아야 하고, 긴 PDF 안에서 관련 조항과 표를 직접 찾아 서로 비교해야 한다.

일반적인 LLM에 질문하면 빠르게 답을 받을 수 있지만, 한신대학교의 실제 규정이 아닌 일반 지식이나 추측이 섞일 수 있다. 답변이 맞더라도 어떤 문서와 페이지를 근거로 했는지 확인하기 어렵다. 특히 학사 규정과 교육과정은 연도, 시행 기간, 입학년도와 학과에 따라 적용 대상이 달라질 수 있어 단순한 의미 유사도 검색만으로는 과거 문서나 다른 학과의 규정이 검색될 수 있다.

이 프로젝트의 문제는 단순히 학사정보 검색 화면이 없다는 것이 아니다. 공개 문서가 답변으로 변환되는 전 과정, 즉 문서 추출, chunking, embedding, vector search, metadata filtering, grounded generation, 출처 검증과 evaluation을 직접 구현하고 품질을 측정할 수 있는 작은 학습용 시스템이 필요하다는 것이다.

## 2. 기대 결과 (Proposed outcome)

한신대학교가 공개한 10~20개의 학사 관련 PDF를 등록하고, 사용자가 자연어로 질문하면 시스템이 관련 문서 조각을 검색하여 그 내용만을 근거로 답변한다.

완성된 시스템은 다음 상태를 목표로 한다.

- PDF의 페이지 정보를 보존한 채 텍스트를 추출하고 검색 가능한 단위로 분할한다.
- 각 문서와 chunk에 연도, 학과, 문서 유형, 적용 입학년도, 시행 기간, 페이지 등의 metadata를 보존한다.
- 질문과 의미적으로 가까운 chunk를 검색하되, 질문에 포함된 학과·연도·입학년도 등의 조건으로 잘못된 규정이 섞이는 것을 줄인다.
- 답변은 검색된 문서 내용만을 근거로 작성하며, 사용한 문서명과 페이지를 함께 제공한다.
- 출처 정보는 LLM의 자유 생성 결과를 그대로 신뢰하지 않고 실제 검색된 chunk와 연결하여 검증한다.
- 답변할 근거가 부족하거나 적용 기준을 결정할 정보가 부족하면 이를 명확하게 알리고 추측하지 않는다.
- 20~30개의 대표 질문으로 retrieval, grounded generation, 근거 부족 응답, 응답 시간과 토큰 사용량을 평가한다.
- 최소한의 웹 화면에서 문서 등록·목록 확인·질문·답변·출처 확인이 가능하다.
- PDF 없이 등록된 공식 홈페이지를 안내하며, 대상이 모호하면 이름을 추가로 묻는다. 홈페이지 안내는 임베딩·생성 모델을 호출하지 않는다.
- 운영자가 PDF마다 화면에서 metadata를 입력하지 않아도 된다. `docs/pdf/`에 PDF를 넣으면 서버 시작 시 자동으로 등록된다. metadata manifest(`document-metadata.yaml`)에 항목이 없으면 LLM이 본문에서 metadata 초안을 추출해 manifest에 기록하고, 사람은 그 값을 확인하고 고친다.

이 결과를 통해 프로젝트 참여자는 RAG를 라이브러리의 한 번의 호출로 사용하는 데서 그치지 않고, 각 단계의 입력·출력과 실패 원인을 설명할 수 있어야 한다.

## 3. 영향 범위 (Affected users and systems)

### 사용자

- 한신대학교 학사 규정을 확인하려는 학생
- 등록 문서와 검색 결과를 점검하는 프로젝트 개발자
- chunking, retrieval, generation 품질을 평가하는 프로젝트 개발자 또는 리뷰어

### 영향을 받는 시스템

- Python 백엔드 (FastAPI, LangChain, LangGraph)
  - 문서 등록 및 목록 API
  - PDF 텍스트 추출과 chunking
  - embedding 생성과 vector 저장
  - metadata filtering과 similarity search
  - grounded answer 생성과 출처 조립
  - evaluation 실행과 결과 기록
- PostgreSQL 및 pgvector
  - 문서, chunk, metadata, embedding 저장
  - vector similarity 및 metadata 조건 검색
- OpenAI API
  - 질문과 문서 chunk의 embedding 생성
  - 검색된 context를 근거로 한 답변 생성
- React 프런트엔드
  - 문서 등록과 목록 확인
  - 질문 입력, 답변과 출처 표시
- Docker Compose 기반 로컬 개발 환경

## 4. 제약 조건 (Constraints)

### 프로젝트 범위

- 핵심 학습 목표의 우선순위는 `RAG > Evaluation > Tracing`이다.
- 초기 데이터는 한신대학교가 공개한 학사 관련 문서 10~20개로 제한한다.
- 공개 문서만 사용하고, 개인정보나 비공개 학사정보는 수집·저장하지 않는다.
- 학사 내용 답변은 등록된 문서에서 검색된 내용만 근거로 한다. 홈페이지 안내는 별도로 등록한 공식 URL을 반환한다.
- 공식 링크는 페이지 이동을 돕는 정보이며, 그 웹페이지의 규정이나 신청 기간을 읽었다는 근거로 사용하지 않는다.
- 문서에서 확인할 수 없는 내용은 추측하지 않고 `등록된 한신대학교 문서에서 확인할 수 없습니다.`라고 응답한다.
- 연도만으로 최신성을 판단하지 않는다. 입학년도, 학과, 문서 유형과 시행 기간처럼 실제 적용 대상을 구분할 수 있는 metadata를 고려한다.
- 출처는 실제 검색된 문서와 페이지에 연결되어야 하며 LLM이 임의의 문서명이나 페이지를 만들 수 없어야 한다.
- LLM이 추출한 문서 metadata는 추정값이다. 원문에서 확실하지 않은 값은 `null`로 두고, 사람이 manifest에서 확인하고 고친다. manifest가 metadata의 기준이며, 추출 metadata를 답변 근거로 쓰지 않는다.

### 기술 제약

- 백엔드는 Python 3.12~3.14, FastAPI, LangChain, LangGraph를 사용한다. 초기 구현(2026-09-30~10-05)은 Java 25·Spring Boot·Spring AI였으며 2026-10-06 Python으로 전환했다.
- LLM과 embedding은 OpenAI 모델을 사용한다.
- 저장소는 PostgreSQL과 pgvector를 사용한다.
- 로컬 인프라는 Docker 및 Docker Compose로 실행한다.
- 테스트는 pytest를 기본으로 하며 API 문서는 Swagger/OpenAPI로 확인한다.
- 프런트엔드는 React를 사용하되 RAG 동작 확인에 필요한 최소 화면만 구현한다.
- 모델 호출은 LangChain, 질문 처리 흐름은 LangGraph로 통일하고 다른 LLM 프레임워크를 중복 도입하지 않는다.
- API 키와 비밀정보를 저장소에 커밋하지 않는다.

### 명시적인 비범위

- 회원가입, 로그인, OAuth, JWT
- 관리자 권한 체계
- 실시간 채팅, WebSocket
- Agent와 Tool Calling
- 복잡한 프런트엔드와 디자인 시스템
- Kubernetes와 MSA
- 비공개 학사 시스템 또는 학생 개인 데이터 연동
- 초기 버전의 OCR 중심 스캔 문서 지원
- 대규모 문서 수집기 또는 웹 크롤러. 폴더 자동 등록은 로컬 `docs/pdf/` 폴더만 서버 시작 시 한 번 읽는다.
- PDF 폴더의 실시간·주기적 감시

## 5. 열린 질문 (Open questions)

다음 항목은 구현 전에 확정하거나 첫 번째 데이터 실험 결과를 보고 결정한다.

1. 현재 `docs/`에 있는 PDF 9개의 목록과 공식 원본 URL은 `document-metadata.yaml`에 정리했다. MVP 평가를 위해 추가할 초기 등록 대상 문서 1~11개는 무엇인가?
2. 졸업요건처럼 입학년도별로 다른 규정의 적용 범위를 원본 문서에서 어떤 기준으로 판별하고 metadata로 입력할 것인가?
3. 문서 metadata는 업로드 사용자가 직접 입력할 것인가, 파일명과 본문에서 일부 자동 추출할 것인가?
   - 2026-12-02 결정: 문서 등록 화면은 직접 입력을 유지한다. 폴더 자동 등록은 manifest 항목을 우선 쓰고, 항목이 없을 때만 LLM으로 본문에서 추출해 manifest에 기록한다. 공식 원본 URL은 본문에서 알 수 없으므로 설정된 기본 URL을 넣고 사람이 고친다.
4. 표가 많은 교육과정 PDF에서 텍스트 추출 결과가 의미를 보존하지 못할 때 어느 수준까지 보정할 것인가?
5. 초기 chunking의 기준과 최대 크기, overlap은 얼마로 시작할 것인가?
6. embedding 모델과 vector 차원, chat model은 어떤 비용·품질 기준으로 선택할 것인가?
7. 문서 등록을 요청-응답 안에서 완료하는 동기 방식으로 시작할지, 처리 상태를 반환하는 비동기 방식으로 시작할지 결정해야 한다.
   - 2026-12-02 결정: 문서 등록 API는 동기 방식을 유지한다. 폴더 자동 등록은 서버 시작 후 백그라운드에서 처리하고, 결과는 문서 목록의 상태(`PROCESSING`/`READY`/`FAILED`)와 로그로 확인한다.
8. 관련도 하한값은 evaluation 데이터의 점수 분포를 본 뒤 어느 값으로 정할 것인가?
9. vector search만으로 부족한 정확한 숫자·조항 검색을 위해 hybrid search를 어느 시점에 도입할 것인가?
10. 답변에 필요한 입학년도나 학과가 누락된 경우, 즉시 근거 부족으로 답할지 추가 정보가 필요하다고 안내할지 사용자 경험 원칙을 확정해야 한다.
11. evaluation 품질 목표를 최초 기준선 측정 후 어느 수준으로 확정할 것인가?
12. 등록된 문서를 내리거나 같은 파일명의 새 버전으로 교체하는 방법은 무엇인가? 문서 삭제 API가 필요하며, 폴더에 PDF가 남아 있으면 다음 시작 때 다시 등록되는 문제와 함께 정해야 한다([후속 작업](./plans/2026-12-02-pdf-auto-ingest.md#9-후속-작업-문서-삭제-api)).

## 문서 작성 기준

이 문서는 구현 세부사항보다 문제와 의도를 보존한다. 기술 계약은 `SPEC.md`와 `SPEC_V2.md`, Python 전환 작업 순서는 `MIGRATION_PLAN.md`에서 관리한다. v1(Spring) 시절 작업 순서는 `archive/v1-spring/PLAN.md`에 보존한다. 프로젝트의 목표나 범위가 바뀔 때 이 문서를 먼저 갱신한다.

참고한 문서 체계:

- [The AI-native SDLC playbook — Anthropic](https://claude.com/blog/the-ai-native-sdlc-playbook)
- [intent.md 작성법과 AI 네이티브 SDLC 플레이북 사용 예시](https://www.digitalmarketer.co.kr/insights/intent-md-ai-native-sdlc-playbook-guide)
