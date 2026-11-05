# PDF 페이지 추출 및 구조 우선 Chunking 설계

- 작성일: 2026-09-30
- 대상 단계: PDF 페이지별 텍스트 추출, Chunking
- 상태: 구현 완료
- 상위 문서: `docs/SPEC.md`, `docs/PLAN.md`

## 1. 목적

등록된 텍스트형 PDF에서 페이지 번호를 잃지 않고 텍스트를 추출한 뒤, 검색과 출처 표시에 사용할 결정적 chunk를 만든다. 이 단계는 embedding 생성이나 DB 저장을 수행하지 않는다. 후속 ingestion 단계가 그대로 연결할 수 있는 도메인 모델과 인터페이스를 제공하는 것이 범위다.

성공 조건은 다음과 같다.

- 추출 페이지 번호는 PDF의 실제 페이지와 같은 1-based 값이다.
- 휴학·복학처럼 문장 중심인 문서, 항목이 많은 수강신청 문서, 복잡한 표가 있는 졸업학점 문서에서 추출 결과를 확인한다.
- 암호화, 손상, 이미지 전용 PDF는 원인을 구분할 수 있는 안전한 예외로 실패한다.
- 제목과 본문을 가능한 한 같은 chunk에 두며, 모든 chunk는 500 토큰 이하이다.
- 50 토큰 이내의 overlap, 페이지 범위, 문서 metadata를 보존한다.
- 같은 입력과 같은 설정은 항상 같은 chunk 목록을 만든다.

## 2. 범위와 비범위

### 포함

- Apache PDFBox를 이용한 페이지별 텍스트 추출
- 추출 텍스트의 최소한의 결정적 정규화
- 이미지 전용 또는 실질적인 텍스트가 없는 PDF 판정
- 제목·조항, 문단, 문장, 토큰 순서로 경계를 선택하는 chunker
- 토큰 수, overlap, 알고리즘 버전 설정
- chunk에 페이지 범위와 문서 metadata 복사
- 합성 PDF 및 실제 `docs/` PDF를 이용한 자동·수동 검증
- 복잡한 표에서 확인된 추출 한계 문서화

### 제외

- OCR 실행
- 범용 표 구조 복원 또는 셀 좌표 보존
- 반복 머리글·바닥글 자동 삭제
- embedding 생성과 OpenAI 호출
- `document_chunks` 저장과 문서 상태 전이
- `POST /api/documents`에 추출·chunking을 연결하는 작업

## 3. 선택한 접근과 근거

`TokenTextSplitter`에 전체 텍스트를 바로 넘기지 않고, 프로젝트 전용 구조 우선 chunker를 구현한다. 먼저 제목·조항과 문단 경계를 보존하고, 제한을 넘는 경우에만 문장과 토큰 경계로 더 나눈다.

이 접근은 단순 토큰 분할보다 구현량은 많지만 다음 요구를 직접 만족한다.

- 제목과 본문의 결합을 제어할 수 있다.
- 텍스트 조각마다 원본 페이지를 추적해 여러 페이지 범위를 정확히 계산할 수 있다.
- chunk 생성 규칙과 알고리즘 버전을 명시적으로 고정할 수 있다.
- 추후 evaluation 결과에 따라 제목 판정이나 경계 우선순위만 독립적으로 조정할 수 있다.

토큰 수는 Spring AI의 `JTokkitTokenCountEstimator`와 `CL100K_BASE` encoding으로 계산한다. 이 값은 OpenAI 계열 모델의 정확한 과금 토큰 수를 보장하기 위한 것이 아니라, chunk 크기를 일관되게 제한하기 위한 로컬 기준이다.

## 4. 구성요소와 공개 계약

### 4.1 PDF 추출

패키지는 `com.hanshin.hsu_guide.ingestion.pdf`를 사용한다.

```java
public record ExtractedPage(int pageNumber, String text) {
}

public interface PdfTextExtractor {
    List<ExtractedPage> extract(byte[] pdfBytes);
}
```

`PdfBoxTextExtractor`는 문서를 한 번 열고, `PDFTextStripper`의 시작·끝 페이지를 같은 값으로 설정해 각 페이지를 순서대로 추출한다. 결과 목록에는 빈 개별 페이지도 포함한다. 그래야 뒤쪽 페이지의 번호가 당겨지지 않는다.

정규화는 의미나 레이아웃 단서를 과도하게 바꾸지 않는 범위로 제한한다.

- CRLF와 CR은 LF로 통일한다.
- NBSP는 일반 공백으로 바꾼다.
- 각 줄의 끝 공백과 페이지 텍스트 바깥쪽 공백을 제거한다.
- 본문 내부 줄바꿈과 빈 줄은 보존한다.
- 머리글, 바닥글, 페이지 번호처럼 보이는 텍스트도 이 단계에서는 삭제하지 않는다.

### 4.2 추출 실패

`PdfExtractionException`은 호출자가 원인을 분기할 수 있도록 다음 failure type을 가진다.

- `ENCRYPTED`: 암호가 필요하거나 암호화되어 지원하지 않는 PDF
- `CORRUPTED`: PDFBox가 열거나 읽지 못하는 손상·비정상 PDF
- `NO_TEXT`: 페이지는 있으나 문서 전체에 문자 또는 숫자 텍스트가 하나도 없는 이미지 전용 PDF

페이지가 0개인 문서는 `CORRUPTED`로 처리한다. 일부 페이지만 비어 있는 경우에는 실패하지 않고 해당 페이지를 빈 문자열로 반환한다. 모든 페이지의 추출 결과에서 유니코드 문자·숫자가 하나도 없을 때만 `NO_TEXT`로 판정한다. OCR은 시도하지 않는다.

기존 `PdfFileInspector`와 추출기의 책임은 구분한다. Inspector는 업로드 형식·크기·서명·기본 파싱과 hash를 검증하고, Extractor는 실제 페이지 텍스트 결과를 만든다. 이번 단계에서는 API 흐름을 바꾸지 않으므로 두 구성요소의 중복 PDF 열기는 후속 ingestion 연결 단계에서 함께 최적화한다.

### 4.3 Chunking

패키지는 `com.hanshin.hsu_guide.ingestion.chunk`를 사용한다.

```java
public interface DocumentChunker {
    List<DocumentChunkDraft> chunk(
            List<ExtractedPage> pages,
            ChunkMetadata metadata
    );
}
```

`ChunkMetadata`는 검색에 필요한 문서 단위 값을 타입이 있는 불변 record로 보존한다.

- `documentType`
- `category`
- `department`
- `academicYear`
- `admissionYearFrom`
- `admissionYearTo`
- `effectiveFrom`
- `effectiveTo`
- `revision`
- `sourceUrl`

`DocumentChunkDraft`는 다음 필드를 가진 불변 record다.

- `content`
- `heading`
- `pageStart`
- `pageEnd`
- `chunkIndex`
- `tokenCount`
- `metadata`
- `algorithmVersion`

DB의 `documentId`, chunk id와 embedding은 후속 저장 단계가 추가한다.

## 5. Chunk 생성 알고리즘

### 5.1 설정

초기 설정은 다음과 같다.

```yaml
hsu:
  chunking:
    max-tokens: 500
    overlap-tokens: 50
    algorithm-version: heading-paragraph-v1
```

`max-tokens`는 양수여야 하고, `overlap-tokens`는 0 이상이며 `max-tokens`보다 작아야 한다. 설정이 유효하지 않으면 애플리케이션 시작 시 실패한다.

### 5.2 구조 단위 생성

각 `ExtractedPage`를 원본 페이지 번호를 가진 작은 text unit으로 변환한다.

경계 우선순위는 다음과 같다.

1. 제목 또는 조항 경계
2. 빈 줄로 구분된 문단
3. 문장 경계
4. 유니코드 code point 경계에서의 토큰 제한 분할

제목 판정은 보수적인 정규식과 길이 규칙을 사용한다.

- `제1장`, `제2절`, `제42조`, `제42조의2`처럼 장·절·관·조 형태인 독립 줄
- `1.`, `1.2`, `가.`, `(1)` 등으로 시작하는 짧은 독립 줄
- 종결 문장부호가 없고 40자 이하이며, 바로 뒤에 본문이 있는 독립 줄

모호한 긴 문장은 제목으로 승격하지 않는다. 감지한 제목은 이후 제목이 나오기 전까지 현재 heading으로 유지한다.

### 5.3 병합과 분할

- 현재 heading과 뒤따르는 첫 본문 unit은 가능한 한 같은 chunk에 넣는다.
- unit을 추가했을 때 500 토큰을 넘지 않으면 현재 chunk에 병합한다.
- 추가하면 제한을 넘는 경우 현재 chunk를 확정하고 새 chunk를 시작한다.
- 단일 문단이 500 토큰을 넘으면 문장 단위로 나눈다.
- 단일 문장도 제한을 넘으면 code point 경계를 이진 탐색하여 500 토큰 이하의 가장 긴 prefix로 반복 분할한다. 서로게이트 쌍이나 조합 중인 code unit 중간을 자르지 않는다.
- 제목 자체가 긴 예외 상황에서도 같은 제한 분할을 적용하며 빈 chunk는 만들지 않는다.

토큰 수에는 최종 `content`에 실제로 포함된 heading과 overlap 텍스트가 모두 포함된다. 따라서 `tokenCount <= maxTokens`가 항상 성립한다.

### 5.4 Overlap

새 chunk는 직전 chunk의 본문 끝에서 최대 50 토큰을 이어받는다.

- 먼저 마지막 문장이나 문단 경계에서 50 토큰 이하인 가장 긴 suffix를 선택한다.
- 적절한 구조 경계가 없으면 code point 경계에서 50 토큰 이하인 가장 긴 suffix를 선택한다.
- overlap과 새 본문을 합쳐 500 토큰을 넘는 경우 새 본문 공간을 우선하고 overlap을 더 줄인다.
- overlap으로 복제된 text unit의 원본 페이지도 페이지 범위 계산에 포함한다.
- 새 heading이 시작되는 경계에서는 이전 절의 overlap을 넣지 않는다. 서로 다른 조항의 내용을 섞지 않는 것이 기계적인 overlap보다 우선한다.

따라서 50은 목표 상한이며, 제목 경계 또는 공간 부족 때문에 실제 overlap은 더 작거나 0일 수 있다.

### 5.5 페이지와 index

- `pageStart`는 chunk에 포함된 원본 unit의 최소 페이지 번호다.
- `pageEnd`는 최대 페이지 번호다.
- 페이지 경계를 넘어 병합할 수 있으며, 이때 두 값을 모두 보존한다.
- `chunkIndex`는 결과 순서대로 0부터 증가한다.
- 입력 페이지는 1부터 연속 증가해야 한다. null, 중복, 역순, 0 이하 페이지 번호는 잘못된 입력으로 거부한다.
- 내용이 없는 페이지는 chunk를 만들지 않지만 다음 페이지 번호를 바꾸지 않는다.

### 5.6 결정성

알고리즘은 현재 시간, locale 기본값, hash iteration 순서나 외부 모델 호출을 사용하지 않는다. 모든 정규식과 정렬, tokenizer encoding은 코드에서 고정한다. 같은 페이지 목록, metadata, 설정과 알고리즘 버전은 record 값까지 동일한 결과를 만든다.

## 6. 데이터 흐름

```text
PDF bytes
  -> PdfBoxTextExtractor
  -> List<ExtractedPage>
  -> HeadingParagraphChunker + ChunkMetadata
  -> List<DocumentChunkDraft>
  -> (후속 단계) embedding 및 document_chunks 저장
```

이번 단계의 출력은 순수한 메모리 모델이다. 따라서 PDF 추출과 chunking을 각각 단위 테스트할 수 있고, 후속 단계에서는 인터페이스를 조합하기만 하면 된다.

## 7. 테스트와 검증

### 7.1 합성 PDF 테스트

테스트 안에서 PDFBox로 작은 PDF를 만들어 다음을 검증한다.

- 두 페이지의 문장이 각각 페이지 1, 2로 추출된다.
- 중간 빈 페이지가 있어도 다음 페이지 번호가 유지된다.
- 암호화 PDF는 `ENCRYPTED`로 실패한다.
- 잘린 바이트나 임의 바이트는 `CORRUPTED`로 실패한다.
- 이미지만 있는 PDF는 `NO_TEXT`로 실패한다.

### 7.2 Chunker 단위 테스트

- 제목과 첫 본문이 같은 chunk에 존재한다.
- 모든 `tokenCount`와 재계산한 토큰 수가 일치하고 500 이하이다.
- 500 토큰을 넘는 문단과 문장이 안전하게 분리된다.
- 일반 경계에서 overlap이 생기며 50 토큰을 넘지 않는다.
- 새 제목 경계에서는 이전 제목의 overlap이 섞이지 않는다.
- 여러 페이지 내용이 한 chunk에 합쳐질 때 페이지 범위가 정확하다.
- metadata 값과 null이 손실 없이 모든 chunk에 복사된다.
- 같은 입력을 두 번 실행한 결과가 완전히 같다.
- 잘못된 페이지 순서와 잘못된 설정은 명확한 예외로 실패한다.

### 7.3 실제 문서 회귀 테스트

저장소의 다음 문서를 직접 읽는 테스트를 둔다.

- `docs/휴학.pdf`: 1페이지에서 일반휴학 기간 관련 문장을 확인한다.
- `docs/복학.pdf`: 1페이지에서 휴학 기간 만료 후 복학 안내 문장을 확인한다.
- `docs/수강신청.pdf`: 2페이지에서 `폐강기준` 제목과 내용을 확인한다.
- `docs/graduateCredit(졸업학점2019~2022학번).pdf`: 1페이지에서 컴퓨터공학부와 졸업학점 숫자가 추출되는지 확인한다.
- `docs/graduateCredit(졸업학점2023~2025학번).pdf`: 세 페이지의 학번 연도 텍스트가 각 페이지에 존재하는지 확인한다.

실제 문구 assertion은 PDF의 의미 있는 짧은 구절을 사용하되 불필요하게 전체 줄 배치에 결합하지 않는다.

### 7.4 표 품질 기록

졸업학점 PDF는 셀 값 자체는 추출되지만, 병합 셀과 다단 헤더 때문에 단순 텍스트 순서만으로 행·열 관계를 완전히 복원할 수 없다. 이번 단계에서는 숫자와 학과명이 추출되고 페이지 출처가 보존되는지까지만 보장한다. 표의 정확한 행·열 의미가 retrieval 평가에서 문제를 일으키면 문서별 전처리 또는 표 전용 추출을 별도 설계한다.

## 8. 문서 및 설정 변경

예상 변경 범위는 다음과 같다.

- `backend/src/main/java/com/hanshin/hsu_guide/ingestion/pdf/`
- `backend/src/main/java/com/hanshin/hsu_guide/ingestion/chunk/`
- `backend/src/test/java/com/hanshin/hsu_guide/ingestion/pdf/`
- `backend/src/test/java/com/hanshin/hsu_guide/ingestion/chunk/`
- `backend/src/main/resources/application.yaml`
- `docs/PLAN.md`
- 표 추출 관찰 결과를 기록할 문서

DB migration과 API 응답 계약은 이번 단계에서 변경하지 않는다.

## 9. 완료 기준

- 페이지 번호가 1부터 실제 PDF와 일치한다.
- 실제 일반 문장, 항목형 문서와 표 문서의 대표 텍스트 assertion이 통과한다.
- 암호화·손상·이미지 전용 PDF가 원인별로 안전하게 실패한다.
- 제목과 첫 본문이 불필요하게 분리되지 않는다.
- 모든 chunk가 500 토큰 이하이고 overlap이 50 토큰을 넘지 않는다.
- 여러 페이지 chunk의 범위와 문서 metadata가 보존된다.
- 같은 입력과 설정에서 동일한 chunk가 생성된다.
- 전체 기본 테스트가 통과한다.
- 표 추출 한계가 문서화된다.

## 10. 구현 검증

2026-09-30에 다음 명령으로 깨끗한 전체 백엔드 테스트를 실행했다.

```powershell
Set-Location backend
.\gradlew.bat clean test
```

결과는 `BUILD SUCCESSFUL`이며 10개 test suite의 52개 테스트가 실행되었다. 실패, 오류와 skip은 모두 0건이다. 이 검증은 페이지 추출과 저장 전 chunk 생성까지를 대상으로 하며, embedding 생성, DB 저장과 문서 등록 API 연결은 포함하지 않는다.
