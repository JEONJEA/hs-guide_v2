# 공식 링크 기능 검증 기록

실행일: 2026-10-05 (Asia/Seoul)

## 결과 요약

| 확인 항목 | 결과 |
|---|---|
| 전체 백엔드 자동 테스트 | 40개 클래스, 368개 테스트 통과 |
| 실패 / 오류 / 건너뜀 | 0 / 0 / 0 |
| 실제 로컬 서버 HTTP 확인 | 9개 요청 모두 통과 |
| 프런트엔드 프로덕션 빌드 | 성공 (Vite 7.3.6) |

자동 테스트는 Testcontainers가 만든 별도 PostgreSQL/pgvector DB를 사용했다. 임베딩·답변 생성은 테스트 어댑터로 대체했다. 실제 OpenAI API는 호출하지 않았다. HTTP 확인은 기존 개발 DB와 포트 18080의 임시 백엔드를 사용했으며, 모델에는 사용할 수 없는 임시 키를 설정하고 링크 전용 경로만 요청했다.

## 실행 명령과 결과 파일

저장소 루트 PowerShell:

```powershell
$env:GRADLE_USER_HOME = Join-Path (Get-Location) '.gradle-local'
.\backend\gradlew.bat -p backend test -PhsuBuildDir=build-links --offline --no-daemon
```

결과는 `BUILD SUCCESSFUL in 1m 2s`였다. `backend/build-links/test-results/test/TEST-*.xml`의 40개 파일을 합산해 테스트 368개, 실패·오류·건너뜀 각각 0개를 확인했다. HTML 보고서는 `backend/build-links/reports/tests/test/index.html`이다. 생성 결과는 Git에 포함하지 않는다.

프런트엔드에서 `npm run build`를 실행해 33개 모듈을 처리하고 프로덕션 번들을 생성했다.

## 자동 테스트에서 확인한 동작

### 공식 링크 서비스: 5개 통과

- 대소문자, 띄어쓰기, 조사와 붙여 쓴 표현으로 SW·IPP의 저장된 URL을 조회한다.
- 대상을 지정하지 않으면 선택지를 제공하고 `IPP사업단이요` 같은 후속 입력을 처리한다. 새 학사 질문이나 학번 입력은 내용 처리로 넘긴다.
- 방문 주소·기관 위치·마감일·업무 설명 등 내용 질문을 링크 전용 응답으로 처리하지 않는다.
- 다른 이름에 포함된 별칭이나 허용되지 않은 호스트를 공식 링크로 반환하지 않는다.
- 같은 별칭의 후보가 여러 개면 임의로 하나를 선택하지 않고 추가 질문한다.

### 채팅 API 통합 테스트: 19개 통과

이번 기능 관련 4개 테스트에서 아래 동작을 확인했다.

- SW·IPP 링크 요청은 `ANSWERED`, 빈 `sources`, 저장된 `links`, 검색 `topK=0`을 반환한다. 임베딩·답변 생성 호출 카운터는 각각 0이다.
- 대상 추가 질문에는 `linkTarget`과 선택지 2개가 있으며, 후속 입력 시 DB를 다시 조회한다. 항목을 비활성화한 후 같은 요청을 보내면 링크를 반환하지 않는다.
- 마감일과 홈페이지를 함께 묻는 질문은 PDF 출처와 공식 링크를 모두 반환한다. 테스트 임베딩·생성 어댑터는 각각 1회 호출된다.
- 미등록 기관은 근거 부족으로 처리하며 링크를 만들지 않는다. 방문 주소 질문은 기존 임베딩 검색 경로를 사용한다.

나머지 API 테스트에서도 학과·학번 추가 질문, 출결 계산, 연도 필터, 검증된 PDF 출처 반환, 잘못된 인용 차단, 입력·필터 오류와 공급자 장애 처리 등 기존 동작이 통과했다.

관련 회귀 검사 중 `ChatServiceTest` 9개, `AttendanceAssistantTest` 5개, `CitationValidatorTest` 6개, `QueryFilterResolverTest` 18개와 `DatabaseMigrationIntegrationTest` 3개도 모두 통과했다. migration 검사는 격리 DB에 V1~V9가 적용되고 `official_links`가 생성되는 것을 포함한다.

## 실제 로컬 서버 HTTP 확인: 9개 통과

`POST http://127.0.0.1:18080/api/chat`으로 JSON 요청을 전송했다.

| 요청 | 확인한 결과 |
|---|---|
| `sW중심대학 홈페이지 어디야?` | `ANSWERED`, `https://swuniv.hs.ac.kr/` |
| `SW 중심 사업단 사이트 알려줘` | 같은 SW URL |
| `한신대 IPP 사업단 링크 알려줘` | `ANSWERED`, `https://ipp.hs.ac.kr/index.do` |
| `사업단 홈페이지 어디야?` | `NEEDS_CLARIFICATION`, SW·IPP 선택지 2개 |
| `IPP사업단이요` + 직전 clarification | IPP URL |
| SW 선택지의 실제 `value` + 직전 clarification | SW URL |
| `미등록기관 홈페이지 알려줘` | `INSUFFICIENT_EVIDENCE`, 빈 `links` |
| `SW사업단 신청 링크 알려줘` | 등록된 신청 페이지가 없어 근거 부족. 홈페이지로 대체하지 않음 |
| `https://ipp.evil.example 홈페이지 알려줘` | 근거 부족. 사용자 URL의 `ipp`를 기관 별칭으로 사용하지 않음 |

성공한 링크 응답에서 `sources=[]`, `links` 1개, `retrieval.topK=0`, `retrieval.returnedChunkCount=0`도 확인했다. 검증에 사용한 임시 서버는 종료했다.

## 개발 DB 및 확인 범위

테스트 후 기존 개발 DB의 문서 13개, 청크 787개와 활성 공식 링크 2개를 확인했다.

이번 결과는 요청 분기, DB 조회, API 계약과 기존 회귀 동작의 성공을 의미한다. 혼합 질문의 실제 마감일 정확성이나 실제 OpenAI 답변 품질은 테스트 어댑터를 사용한 결과에서 판단할 수 없다. 공식 사이트의 접속 상태, 브라우저에서 카드 클릭과 화면 배치는 이번 검증 범위에 포함하지 않았다.
