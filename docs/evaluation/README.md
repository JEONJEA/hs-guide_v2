# RAG Evaluation

Python Chunk Size / Overlap 비교 실험은 [CHUNK_EXPERIMENT.md](CHUNK_EXPERIMENT.md)를 본다.
기존 102문항을 재사용하고 운영 테이블을 변경하지 않으며, 60개 조합의 실제 검색 지표와 시간을 CSV/JSON으로 저장한다.

고정된 질문 세트로 HS Guide의 조건 해석, 검색, 답변 생성을 측정한다. 계약은 [SPEC.md 9장](../SPEC.md#9-evaluation-계약)을 따른다.

Python 전환(2026-10-06) 이후 기록은 [Python 전환 검증](V2_VALIDATION.md), [로컬 재색인 800/80 검색 평가](local-reindex-800-80/README.md), [답변 형식·검색 개선 검증 요약](20261017-answer-format-and-search.md), [청킹 설정 비교 실험](chunk-experiment/analysis.md)을 본다. 아래 문단부터 이어지는 `20261001-*` 보고서와 `results/`의 원자료는 Java·Spring 백엔드(v1) 시절 기록이다.

v1 시절 최신 보완은 [교내 전화번호 후속 보완](20261001-phone-directory-followup.md)(위치·동의어·답변 형식·재색인 화면·출처 URL)이다. 그 앞은 [교내 전화번호 검색·답변 개선](20261001-phone-directory.md), 그 직전은 [제도 시작 시점·적용 연도 구분](20261001-policy-start-year.md)이다. 직전 전체 실행은 [수정 후 55문항 재평가](20261001-full-reevaluation.md), 표 보완은 [표 행 구분·답변 표현 검증](20261001-answer-presentation.md)을 본다. 앞선 전체 실행은 [55문항·실제 화면 검증](20261001-final-validation.md), 검색 보완 내역은 [검색 문맥·내용 오답 보완](20261001-context-fix.md)을 본다. 아래의 기존 결과 요약 표는 단계별 과거 기록이다.

추가 데이터셋 `hsu-rag-context-regression.yaml`(7문항), `hsu-rag-context-holdout.yaml`(6문항), `hsu-rag-table-regression.yaml`(3문항)은 본문 근거를 검사한다. 개별 실행은 `--dataset evaluation/datasets/hsu-rag-context-regression.yaml`처럼 파일을 지정한다.

`hsu-rag-answer-presentation.yaml`(6문항)은 계열 전체 질문의 별도 전공 행 누락과 답변의 내부 용어 노출을 검사한다. 특정 전공, 3턴 학과 정정, 명시 조건의 회귀 사례도 포함한다.

`hsu-rag-policy-start-year.yaml`(4문항)은 다전공 의무화의 시작 시점과 특정 학번의 적용 여부를 구분하는지 검사한다.

`hsu-rag-phone-directory.yaml`(v3, 21문항)은 교내 전화번호 PDF의 기관·업무 행 검색, 실번호를 내선번호로 부르지 않는지, 같은 업무의 여러 번호, 일반·전공별 학적 담당 구분, 원문에 없는 기관의 거부를 검사한다. 처음 10문항은 v1과 같고, `followup-2` 태그 11문항은 위치·동의어·비연락처 질문이다. `forbiddenAnswerPatterns`로 `소속:`/`업무명:` 필드 표기(줄 맨 앞·줄 중간)와 `|`를 형식 위반으로 따로 집계한다(v2는 줄 맨 앞만 검사). 원인과 결과는 [교내 전화번호 검색·답변 개선](20261001-phone-directory.md)을 본다.

`expectedSources`에 선택적으로 `headingPattern`과 `contentPattern` 정규식을 지정할 수 있다. 지정하면 문서·페이지와 함께 해당 chunk의 제목·본문도 일치해야 검색 근거로 센다. 여러 근거가 모두 필요한 질문은 서로 다른 `group`을 지정한다. 인용 정확도는 여전히 문서·페이지 단위이며, 패턴 통과가 의미적 정답을 보장하지 않는다. 기존 45+10문항은 비교를 위해 그대로 보존했다.

## 실행

로컬 PostgreSQL(`docker compose up -d`)에 문서와 임베딩이 등록되어 있어야 한다. `OPENAI_API_KEY` 등은 셸 환경변수나 저장소 루트의 `.env`에서 읽는다. `backend/`에서 실행한다.

```powershell
Set-Location backend

# 모델 호출 없는 조건 해석 평가
.\.venv\Scripts\python.exe -m hsu_guide.cli evaluate --mode rules --all

# 조건 해석 + 질문 embedding + pgvector 검색 (OpenAI embedding 호출)
.\.venv\Scripts\python.exe -m hsu_guide.cli evaluate --mode retrieval --all

# 검색 지표 + 답변 생성까지 전체 흐름 (LLM 포함)
.\.venv\Scripts\python.exe -m hsu_guide.cli evaluate --mode full --all

# 데이터셋 하나만 실행
.\.venv\Scripts\python.exe -m hsu_guide.cli evaluate --mode full --dataset evaluation/datasets/hsu-rag-holdout.yaml
```

| 옵션 | 기본값 | 설명 |
|---|---|---|
| `--mode` | `retrieval` | `rules`, `retrieval` 또는 `full` |
| `--dataset` | `evaluation/datasets/hsu-rag-eval.yaml` | 다른 데이터셋 파일 경로 |
| `--all` | 없음 | `evaluation/datasets/`의 YAML 전체를 순서대로 실행 |
| `--output` | `../docs/evaluation/v2-results` | 보고서 출력 폴더 |

결과는 `v2-results/<실행시각>-<데이터셋>-<mode>.json`(전체 원자료)과 `.md`(사람이 읽는 요약)로 저장된다. 두 파일에는 실행 시각, 데이터셋 sha256, chat·embedding 모델, embedding 차원, Top-K, 최소 점수, chunking 설정이 함께 기록된다. v1(Gradle `ragEvaluation`) 시절 결과는 `results/`에 그대로 보존한다.

`full` 모드는 조건이 충분하고 검색 근거가 있는 문항에서 chat model을 호출한다. 생성 결과는 실행마다 달라질 수 있으므로 모델이나 prompt를 비교할 때는 같은 데이터셋으로 여러 번 실행해 비교한다. 청킹 설정 비교는 `hsu_guide.cli chunk-experiment`로 별도 실행하며 [CHUNK_EXPERIMENT.md](CHUNK_EXPERIMENT.md)에 설명한다.

## 데이터셋

기본 데이터셋은 [`backend/evaluation/datasets/hsu-rag-eval.yaml`](../../backend/evaluation/datasets/hsu-rag-eval.yaml)이며 같은 폴더의 YAML 9개를 `--all`로 함께 실행한다. 정답 페이지는 PDF 원문을 사람이 확인해 지정했다.

```yaml
- id: grad-korean-literature-2025
  category: VERSION_CONFLICT          # SIMPLE_FACT, MULTI_DOCUMENT, FILTER, VERSION_CONFLICT, CLARIFICATION,
                                      # NO_ANSWER, EXACT_TERM, ABBREVIATION, PROMPT_INJECTION
  question: "2025학번 한국어문학 졸업요건에서 단일전공 전공학점은 몇 학점이야?"
  filters: {}                         # 선택: API 요청의 명시 filters
  expectedCriteria:                   # 선택: 조건 해석 기대값. 적지 않은 필드는 "비어 있어야 함"
    department: "한국어문학"
    admissionYear: 2025
    documentTypes: [GRADUATION_REQUIREMENTS]
  expectedStatus: ANSWERED            # ANSWERED | INSUFFICIENT_EVIDENCE | NEEDS_CLARIFICATION | FILTER_CONFLICT
  alsoAcceptable: []                  # 함께 정답으로 인정할 상태
  expectedSources:                    # 문서 제목 + 1-based 페이지
    - { document: "계열·전공별 최소 전공 이수학점 현황(2023~2025학번)", pages: [3] }
  expectedKeywords: ["48"]            # ANSWERED 답변에 모두 포함되어야 함(공백 무시)
  forbiddenPhrases: []                # 답변에 나오면 안 되는 문구
  followUpAnswer: "21학번이요"         # 선택: 두 턴 문항. 첫 턴이 NEEDS_CLARIFICATION이면 clarification과 함께 보내고, 기대값은 마지막 턴에 적용
  tags: [known-gap-...]               # 현재 코드가 아직 만족하지 못하는 목표 동작
```

- 같은 `group`을 가진 출처는 같은 근거의 대체 위치다. 예를 들어 휴학 6학기 제한은 `휴학 안내` p1과 가이드북 p40 중 하나만 찾으면 된다.
- 문서 제목은 [`document-metadata.yaml`](../document-metadata.yaml)의 `title`과 같아야 한다. 단위 테스트와 러너 시작 시점에 모두 검사한다.
- `known-gap-*` 문항은 지금 실패하는 것이 정상이다. 목표 동작을 먼저 고정해 두고, 개선 후 통과하는지 확인하는 용도다.

## 지표 정의

| 지표 | 정의 |
|---|---|
| Hit@1 / Hit@K | 정답 chunk가 1위 / Top-K 안에 있는 문항 비율. 정답 chunk는 문서 제목이 같고 페이지 범위가 기대 페이지와 겹치는 chunk다. |
| MRR | 첫 정답 chunk 순위의 역수 평균(없으면 0) |
| Recall@K | 근거 그룹 중 Top-K가 하나 이상 찾은 그룹의 비율, 문항 평균. SPEC 9.5 게이트에 사용한다. |
| 판독 불가 chunk 비율 | Top-K chunk 중 공백을 뺀 글자에서 한글 음절 비율이 10% 미만인 chunk의 비율 |
| 조건 해석 정확도 | `expectedCriteria`가 있는 문항에서 학과·입학년도·학년도·문서유형이 모두 일치한 비율. `FILTER_CONFLICT` 문항은 충돌 예외가 발생했는지로 판정한다. |
| 추가 질문 성공률 | `NEEDS_CLARIFICATION` 문항이 실제로 추가 질문을 반환한 비율(retrieval 모드는 결정 규칙으로 예측) |
| 상태 정확도 | 실제 상태가 `expectedStatus` 또는 `alsoAcceptable`에 속한 비율 |
| 핵심어 충족률 | `ANSWERED`가 기대되고 핵심어가 있는 문항에서 모든 핵심어가 답변에 포함된 비율. 허용된 거부는 제외한다. |
| 인용 유효성 | 반환된 출처 중 실제 READY chunk의 (문서, 페이지 범위)와 일치하는 비율 |
| 출처 정확도 | 답변 문항별로 반환 출처 중 기대 출처에 해당하는 비율의 평균 |
| 거부 성공률 / 잘못된 거부율 | 근거 없음 문항의 `INSUFFICIENT_EVIDENCE` 비율 / 답해야 하는 문항이 거부된 비율 |
| 점수 분포 | 첫 정답 chunk의 cosine similarity와 근거 없음 문항의 최고 점수. 관련도 임계값을 정할 때 쓴다. |

핵심어 충족은 숫자가 **어느 열의 값인지**까지는 판정하지 못한다. 표 문항은 `.md` 상세의 답변과 출처를 사람이 함께 확인한다(SPEC 9.3 source support 수동 판정).

## v1(Spring) 시절 기록

아래 결과 요약부터 2026-10-01 보완 상태까지는 Java·Spring 백엔드 시절의 기록이며 내용은 당시 그대로 둔다. `PdfBoxTextExtractor`, `JdbcVectorSearchStore` 같은 클래스명과 Gradle 명령은 현재 Python 코드에 없다. 같은 문제를 Python에서 어떻게 다루는지는 [SPEC_V2.md](../SPEC_V2.md)와 [Python 전환 검증](V2_VALIDATION.md)을 본다.

### 결과 요약

| 지표 | 기준선 (수정 전) | 1차 수정 | 판독성·모집요강 | 현재 (정규화·후속 대화) |
|---|---|---|---|---|
| 문항 / 문서 / chunk | 33 / 9 / 750 | 33 / 9 / 623 | 36 / 9 / 510 | 43 / 9 / 510 |
| Hit@1 | 0.630 | 0.852 | 0.833 | **0.892** |
| Hit@5 / Recall@5 | 0.852 | 1.000 | 1.000 | 1.000 |
| MRR | 0.735 | 0.920 | 0.908 | **0.939** |
| 판독 불가 chunk 비율 (Top-5) | 0.052 | 0.000 | 0.000 | 0.000 |
| 조건 해석 정확도 | 0.967 | 0.970 | 0.972 | **1.000** |
| 추가 질문 / 필터 충돌 감지 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 |
| 상태 정확도 | 0.788 | 0.970 (재실행 0.939) | 0.972 | **1.000** |
| 핵심어 충족률 | 0.783 | 0.957 | 0.923 | **0.970** |
| 인용 유효성 / 존재하지 않는 출처 | 1.000 / 0건 | 1.000 / 0건 | 1.000 / 0건 | 1.000 / 0건 |
| 출처 정확도 | 0.896 | 0.924 | 0.966 | **0.973** |
| 근거 없음 거부 성공률 | 1.000 | 1.000 | 1.000 | 1.000 |
| 답해야 하는 질문의 잘못된 거부율 | 0.231 | 0.000 (재실행 0.038) | 0.000 | 0.000 |
| 졸업요건 5문항: 정답 숫자 + 정답 학번 페이지 | 0/5 | 5/5 (재실행 5/5) | 5/5 | **5/5** |
| chat 지연 p50 / p95 | 4.7 / 18.5s | 4.9 / 13.2s | 7.0 / 16.6s | 6.9 / 15.9s |

- 기준선: [retrieval](results/20260930-210939-retrieval.md), [full](results/20260930-211529-full.md). 커밋 `b58b2df`, `heading-paragraph-v1`.
- 1차 수정: [full](results/20260930-214436-full.md). `heading-paragraph-v2`. 추출·필터·졸업학점 표 수정.
- 판독성·모집요강: [full](results/20260930-223932-full.md). `heading-paragraph-v3`. 다전공 길잡이 제외, 2026 정시 모집요강 추가, 등록 시 판독성 검사, 날짜 줄 heading 오인식 수정.
- 조건 정규화: [full](results/20260930-230205-full.md). 두 자리 학번과 학과 별칭 해석. 줄임말 문항 4개 추가(40문항). 재색인 없음.
- 당시 기준선: [full](results/20260930-234002-full.md). 추가 질문 후속 흐름(`clarification` 왕복). 두 턴 문항 3개 추가(43문항).
- 공통 설정: `gpt-5-mini`, `text-embedding-3-small`(1536), Top-K 5, 최소 점수 0.0.
- 문서와 문항이 바뀌었으므로 열 사이 비교는 추세만 본다. 판독성·모집요강 열에서 핵심어 충족률이 낮아진 것은 새로 추가한 모집요강 문항(`admission-practical-exam-venue`) 때문이다.

SPEC 9.5 품질 게이트 4개는 모든 실행에서 통과했다. 그러나 기준선은 게이트를 통과하면서도 졸업요건 답변이 모두 틀렸다. 게이트만으로는 답변 품질을 판단할 수 없어서, 표 문항은 답변과 출처를 사람이 함께 확인한다.

당시 남은 실패는 한 문항이었다.
- `admission-practical-exam-venue`: 실기고사 일시는 답했지만 장소(한울관)가 빠졌다. 장소는 p8 전형일정 표에만 있는데, p11 실기고사 안내 chunk 세 개가 Top-5를 차지해 p8이 밀려났다. 답이 여러 페이지에 나뉜 질문에서 나타나는 검색 한계다.

1차 수정의 재실행에서는 `double-major-eligibility`가 한 번 거부됐다. "언제부터"가 신청 기간과 신청 자격 중 무엇을 묻는지 모호해 생성 단계에서 답이 갈린 것으로 보인다.

새 문서가 들어오면서 생긴 좋은 변화도 있다. 리스타트장학금은 장학제도 안내·가이드북과 모집요강이 대상을 다르게 적었는데, 현재 답변은 두 정의를 모두 제시한다(SPEC 8.1 충돌 규정 명시).

### 수정한 문제

#### 1. 가이드북 32쪽에서 이전 쪽 텍스트가 중복 추출됨

`2026 신·편입생 대학생활 가이드북`은 펼침면 구조라 32/112쪽이 옆 페이지의 글자를 페이지 밖(x < 0)에 함께 담고 있다. PDFBox `PDFTextStripper`가 이 글자까지 추출해 **N쪽 내용이 N+1쪽 번호로 한 번 더 저장됐다**(중복 chunk 94개). 출처 페이지가 어긋날 수 있었고, 같은 내용이 Top-5 두 자리를 차지했다.

수정: `PdfBoxTextExtractor`가 CropBox 밖에 중심이 있는 글자를 버린다. 가이드북 chunk는 444개에서 319개로 줄었고, 남은 중복 1건은 원문 한 페이지에 같은 일정 문구가 두 번 나오는 경우다.

#### 2. 문서 유형 키워드가 정답 문서를 걸러냄

"규정"은 `REGULATION`, "복수전공"·"다전공"은 `MAJOR_GUIDE` 강제 필터로 바뀌었다. 그런데 `REGULATION` 문서는 없고, `MAJOR_GUIDE` 문서는 텍스트가 깨져 있어 답할 수 있는 질문 3개가 거부됐다.

수정: 질문 키워드로 거는 문서 유형 필터는 졸업요건만 남겼다. 명시적 `filters.documentTypes`는 그대로 필터로 쓴다. 장학금 문항은 가이드북 p60도 같은 내용을 담고 있어 대체 정답으로 추가했다.

#### 3. 졸업학점 표에서 다른 학번 표로 답함

수정 전에는 `full` 모드 세 번의 실행에서 졸업요건 5문항 중 정답 숫자를 정답 학번 페이지만 인용해 답한 경우가 한 번도 없었다. 원인은 셋이었다.

- **잘못된 heading.** 목록 기호 패턴 `[가-힣][.)]`이 "함.  ※자격증관"을 heading으로 잡아 2023~2025 문서의 모든 chunk 앞에 붙였다.
- **표 제목이 chunk 중간에 묻힘.** `(별표 1-21) … (2021학번부터 적용)`이 heading으로 인식되지 않아 chunk가 페이지를 넘나들며 두 학번의 표를 섞었다.
- **입학년도 필터가 문서 단위.** 한 PDF에 학번별 표가 페이지마다 있어 필터로 페이지를 가를 수 없었고, 벡터 유사도도 학번을 구분하지 못했다.

수정:
- 목록 기호는 가나다 순서 기호만 인정한다.
- 별표 제목을 heading으로 인식해 표마다 chunk를 나누고, 모든 chunk 앞에 학번이 들어간 제목을 붙인다.
- heading의 `N학번부터 적용`으로 chunk 단위 적용 학번을 저장하고(예: 2019~2022 문서 p3 → 2021~2021), 검색 시 chunk 단위로도 입학년도를 거른다.
- 2023~2025 표 헤더에 병합 셀 설명(숫자가 6개인 행은 계열공통학점이 생략된 것)을 추가했다.

chunking 규칙이 바뀌어 알고리즘 버전을 `heading-paragraph-v2`로 올리고 9개 문서를 모두 재색인했다. 재색인 전 DB는 `tmp/db-backups/`에 백업했다.

#### 4. 판독 불가 PDF가 READY로 등록됨

`2025 전공소개 책자 - 다전공 길잡이`는 글꼴에 유니코드 매핑이 없어 chunk 233개의 한글 비율이 0.1%였다. 공식 게시글에서 다시 받은 파일도 해시가 같아서 해결되지 않았고, 문서를 제외했다. 기존 `NO_TEXT` 검사는 글자가 하나라도 있으면 통과시켰다.

수정: 추출 원문에서 깨진 문자(공백이 아닌 제어문자, `·`을 뺀 Latin-1 기호, 사용자 정의 영역, `U+FFFD`)의 비율이 20%를 넘으면 `UNREADABLE_TEXT`로 거부한다. 문서 상태는 `FAILED`, 실패 사유는 `PDF_TEXT_UNREADABLE`, 응답은 422다. 이 문서의 깨진 문자 비율은 61%였고, 등록된 정상 문서 9개는 모두 0.3% 이하였다. 한글 비율 대신 깨진 문자 비율을 쓰기 때문에 영어 문서는 거부하지 않는다.

#### 5. 모집요강 등록이 503으로 실패함

2026 정시 모집요강 p7의 글머리 기호(심볼 글꼴)가 PDFBox에서 NUL(`U+0000`)로 추출됐다. PostgreSQL `text` 컬럼은 NUL을 저장하지 못해 chunk 저장이 `DataIntegrityViolationException`으로 실패했고, 이 오류가 DB 장애(503)로 분류됐다.

수정: 텍스트 정규화에서 줄바꿈과 탭을 제외한 제어문자를 공백으로 바꾼다. 판독성 검사는 정규화 전 원문으로 계산한다.

#### 6. 날짜 줄을 제목으로 오인식함

`12. 31(수) 18:00까지` 같은 날짜 줄이 번호 목록 제목 패턴에 걸려, 원서접수 기간이 chunk 경계에서 쪼개졌다. 쪼개진 뒤쪽 chunk마다 날짜 조각이 제목처럼 붙었다.

수정: 목록 번호는 1~2자리이고 번호 바로 뒤에 숫자가 오지 않을 때만 제목으로 본다. 알고리즘 버전을 `heading-paragraph-v3`로 올려 전체를 재색인했다.

#### 7. 줄임말과 두 자리 학번을 해석하지 못함

"21학번 컴공"은 학과와 입학년도를 모두 인식하지 못해 추가 질문으로 빠졌다(`abbreviation-cs-21`).

수정:
- `21학번`, `21년도 입학`, `19년에 입학`, `26학년도`처럼 두 자리 연도를 네 자리로 바꾼다. 00~79는 2000년대, 80~99는 1900년대다. 네 자리 연도 안의 숫자나 `12학점`, `3월 입학식`은 연도로 보지 않는다.
- `hsu.retrieval.department-aliases`에 학생들이 쓰는 이름을 정식 학과명에 연결한다(예: 컴공·컴퓨터공학과 → 컴퓨터공학부, 사복 → 사회복지학, AI·SW학 → AI·SW계열). 별칭은 질문 속 부분 문자열로 찾으므로 "국문"(중국문화), "영문"(영문 이름), "한국사"(한국사회)처럼 다른 단어 안에 흔히 들어가는 짧은 별칭은 넣지 않는다. 별칭이 사전에 없는 학과를 가리키거나 다른 학과와 겹치면 앱이 시작할 때 실패한다.
- 학과명 비교에서 `·` 외에 `•`, `∙`, `⦁`, `‧`도 무시해 `AI SW`, `AI•SW`, `AISW`를 같은 이름으로 본다.
- 명시 필터의 별칭(`filters.department: 컴공`)과 질문의 정식 이름은 충돌로 보지 않는다.

평가에 줄임말 문항 4개를 추가했다. 줄임말 5문항이 모두 정답 학번 페이지를 1위로 찾고 정답 숫자로 답했다. "졸업요건"이라는 단어가 없는 질문(`abbreviation-cs-20-without-keyword`)도 chunk 단위 입학년도 필터로 2020학번 표를 찾았다.

#### 운영 메모: 재색인 후 인덱스 비대화

문서 삭제·재등록을 반복하자 chunk 510개에 HNSW 인덱스가 31MB, 테이블이 40MB까지 커졌고, vector search p50이 28ms에서 401ms로 느려졌다. `REINDEX TABLE document_chunks; VACUUM ANALYZE document_chunks;` 후 인덱스는 4MB, p50은 49ms로 돌아왔다. 대량 재색인 뒤에는 이 명령을 함께 실행한다. 위 표의 판독성·모집요강 열 지연 시간은 REINDEX 전에 측정한 값이다.

### 남은 문제

#### 답이 여러 페이지에 나뉜 질문 — 중간

"정시 실기고사는 언제, 어디서 봐?"는 일시가 p8·p11에, 장소(한울관)가 p8 전형일정 표에만 있다. p11 실기고사 안내 chunk 세 개가 Top-5를 차지해 장소가 답변에서 빠진다(`admission-practical-exam-venue`). Top-K 확대나 같은 문서의 인접 페이지 보강을 평가로 비교해 볼 수 있다.

#### 학과 사전에 없는 학과 — 2026-10-04 보완

기존 27개 이름의 사전에서는 `독일어문화학`, `IT경영학`, `한중문화콘텐츠학과`를 인식하지 못했고 `IT경영학과`를 `경영학`으로 오인식했다. 2019~2025학번 졸업학점표 7쪽에 나온 이름을 대조해 사전을 보강하고, 이름 앞뒤 문맥을 검사해 미등록 이름의 부분 문자열 매칭을 제한했다. 개편 전후 이름은 별도로 보존한다. 이 수정은 조건 해석의 보완이며 새 학과 질문의 생성 답변 정확도까지 검증했다는 뜻은 아니다.

#### 표 헤더 선택이 학번 범위에 하드코딩됨 — 낮음

`JdbcVectorSearchStore`는 문서의 입학년도 범위(2019~2022, 2023~2025)로 표 열 설명을 고른다. 2026학번 이후 졸업학점 문서를 추가하면 설명이 붙지 않는다. 설명을 문서 metadata로 옮기는 방안을 검토한다.

#### 관련도 임계값 — 정보

첫 정답 chunk 점수의 최솟값(0.391)이 근거 없음 문항의 최고 점수(0.424)보다 낮아, 임계값으로 둘을 나눌 수 없다. 근거 없음 3문항은 모두 LLM 단계에서 올바르게 거부됐으므로 `HSU_RETRIEVAL_MIN_SCORE=0.0`을 유지한다. (현재 Python 기본값은 0.3이며 근거는 [청킹 실험 보고서](chunk-experiment/analysis.md)에 있다.)

### 알려진 한계

- Token 사용량은 아직 수집하지 않는다([v1 PLAN](../archive/v1-spring/PLAN.md) Phase 10).
- 생성 결과는 실행마다 달라진다. 수정 후 결과는 두 번 실행해 확인했다.
- 회귀 45문항과 홀드아웃 10문항은 SPEC의 시작 규모(20~30개)를 넘는다. 유형별 문항 수가 적어 문항 하나에 비율이 크게 움직인다.

### 2026-10-01 보완 및 재평가 상태

수정 전 비교 기준은 [45문항 보고서](results/20261001-002356-full.md)다. 사용자 승인 후 수정된 코드로 [회귀 45문항](results/20261001-102206-full.md)과 [별도 검증 10문항](results/20261001-102421-full.md)을 실행했다. 조건 해석은 모두 일치했지만 기대 상태는 50/55이며, 별도로 내용 오답도 발견했다. [원문 대조 기록](20261001-manual-review.md)에 검색 회귀와 다음 수정 순서를 정리했다. 자동 게이트 통과는 답변 의미 정확도 통과가 아니다.

홀드아웃은 `backend/evaluation/datasets/hsu-rag-holdout.yaml`에 별도로 고정했다. 학과 정정 3턴, 중간 학번 보존, 명시 filters, 띄어쓰기 없는 부전공, 이전 학번 공통 안내, 미등록 학번, 잘못된 전제를 포함한다.

```powershell
# 당시 명령: .\gradlew.bat ragEvaluation -Pmode=full '-Pdataset=src/evaluation/resources/hsu-rag-holdout.yaml'
.\.venv\Scripts\python.exe -m hsu_guide.cli evaluate --mode full --dataset evaluation/datasets/hsu-rag-holdout.yaml
```

`followUpAnswers: ["아니 사복이요", "23학번"]`으로 여러 턴을 표현한다. `expectedFacts` 예시는 다음과 같다.

```yaml
expectedFacts:
  - label: "컴퓨터공학부 단일전공 72"
    subjectPattern: "컴퓨터공학부|컴공"
    attributePattern: "단일전공"
    scopePattern: "2021|21학번"
    value: "72"
    unit: "학점"
```

설정한 패턴들이 같은 문장에 나타나고 값·단위가 일치해야 한다. 숫자 경계, 일부 직접 부정문과 `forbiddenPatterns`도 검사한다. 표현이 다른 정답을 실패 처리할 수 있고 모든 부정·예외·관계를 이해하지 못하므로 의미 정확도로 부르지 않는다. 페이지 겹침·출처 존재·핵심어 포함과 분리해 보고하고 실패 답변은 원문과 비교한다. 복수전공/부전공 신청 시기 혼동은 [범위 검토 기록](../GUIDE_SCOPE_REVIEW.md)을 기준으로 수동 확인한다.

보고서에는 사실 검사 결과, 단계별 지연과 공급자가 반환한 생성 input/output token을 남긴다. token 합계는 기록된 생성 응답만의 합이며 embedding이나 실패한 호출의 청구량까지 포함하지 않는다. 회귀 데이터의 일반 졸업요건 문항 `expectedCriteria.documentTypes`는 안내 문서도 허용하는 계약에 맞춰 비웠으며 질문과 정답 페이지는 유지했다.

실제 평가에는 평가 질문과 조건을 OpenAI embedding API에 보내고, 답변 생성에는 질문·조건 및 검색한 공식 PDF 본문 일부와 출처를 OpenAI chat API에 보낸다. 실제 학생 대화나 저장소 소스코드는 평가 입력이 아니다. API 사용 요금이 발생한다.
