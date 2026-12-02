# 초기 등록 문서 목록

- 검증일: 2026-09-30
- 대상: `docs/` 아래 PDF 9개 (2026 정시 모집요강은 2026-09-30 추가). 이후 추가된 PDF는 `docs/pdf/`와 manifest를 기준으로 한다.
- 제외: `2025 한신대학교 다전공길잡이(전공소개 책자) - 최종.pdf`. 글꼴에 유니코드 매핑이 없어 추출 텍스트가 깨지므로 저장소와 manifest에서 뺐다([평가 결과](./evaluation/README.md#남은-문제)). 텍스트 레이어가 정상인 원본을 구하면 다시 등록한다.
- 기계 판독용 manifest: [`document-metadata.yaml`](./document-metadata.yaml)

## 정리 원칙

- `sourceUrl`은 한신대학교가 제공하는 공식 웹 페이지, 게시글 또는 직접 PDF URL만 사용한다.
- PDF나 공식 게시 페이지에서 확인할 수 없는 연도와 시행일은 `null`로 둔다.
- `academicYear`와 `admissionYearFrom`/`admissionYearTo`를 서로 대신 사용하지 않는다.
- `department: null`은 전교 공통 문서뿐 아니라 한 문서에 여러 학과가 함께 실려 단일 학과를 지정할 수 없는 경우에도 사용한다.
- `# auto-generated` 주석이 붙은 항목은 서버가 LLM으로 추출해 덧붙인 초안이다. 위 원칙에 맞게 값을 확인하고 `sourceUrl`을 공식 원본으로 고친 뒤 주석을 지운다([자동 등록 계약](SPEC.md#pdf-폴더-자동-등록-2026-12-02)).
- 졸업학점 PDF는 전 학부·전공의 표를 함께 담고 있다. 문서 전체를 `컴퓨터공학부`로 표시하지 않고, 이후 chunking 단계에서 표의 학과별 chunk에 학과 metadata를 부여한다.

## 문서별 적용 범위

| 파일 | 문서 범위 | 학과 범위 | 학번 범위 | 학년도 | 공식 원본 |
|---|---|---|---|---:|---|
| `휴학.pdf` | 휴학 종류·신청·취소·관련 규정 | 전교 공통 | 구분 없음 | 미상 | [휴학](https://www.hs.ac.kr/kor/4929/subview.do) |
| `복학.pdf` | 복학 신청·군휴학 복학·관련 규정 | 전교 공통 | 구분 없음 | 미상 | [복학](https://www.hs.ac.kr/kor/4930/subview.do) |
| `수강신청.pdf` | 수강신청·변경·포기·폐강 기준 | 전교 공통 | 일부 규정에 2017학번 구분이 있으나 문서 전체 적용 범위는 아님 | 미상 | [수강신청](https://www.hs.ac.kr/kor/4914/subview.do) |
| `시험 및 성적.pdf` | 시험·성적평가·성적열람 | 전교 공통 | 구분 없음 | 미상 | [시험 및 성적](https://www.hs.ac.kr/kor/4919/subview.do) |
| `장학제도.pdf` | 교내·교외장학 및 신청 제한 | 전교 공통 | 구분 없음 | 미상 | [장학제도](https://www.hs.ac.kr/kor/4946/subview.do) |
| `graduateCredit(졸업학점2019~2022학번).pdf` | 학부·전공별 최소 전공 이수학점 | 복수 학부·전공 | 2019~2022 | 해당 없음 | [공식 PDF](https://portal.hs.ac.kr/sites/kor/files/graduateCredit%28%EC%A1%B8%EC%97%85%ED%95%99%EC%A0%902019~2022%ED%95%99%EB%B2%88%29.pdf) |
| `graduateCredit(졸업학점2023~2025학번).pdf` | 계열·전공별 최소 전공 이수학점 | 복수 계열·전공 | 2023~2025 | 해당 없음 | [공식 PDF](https://www.hs.ac.kr/sites/kor/files/graduateCredit%28%EC%A1%B8%EC%97%85%ED%95%99%EC%A0%902023~2025%ED%95%99%EB%B2%88%29.pdf) |
| `2026 신편입생 대학생활 가이드북 - 내지(최종) 게시.pdf` | 2026 신·편입생 대학생활 안내 | 전교 공통 | chunk별 적용: 검토된 공통 안내는 제한 없음, 나머지는 2026 ([범위 검토](GUIDE_SCOPE_REVIEW.md)) | 2026 | [공식 게시글](https://www.hs.ac.kr/bbs/kor/24/153131/artclView.do) |
| `2026_한신대_정시신입생_모집요강.pdf` | 2026 정시 전형·일정·수능 반영·전형료·장학·전공배정 안내 | 전교 공통 | 2026 신입생 | 2026 | [입학처 공식 PDF](https://ent.hs.ac.kr/upload_data/mojib/RF(0)_250910101242.pdf) |

## 임시 documentType 값

Phase 2의 enum을 만들 때 아래 값을 그대로 사용하거나 명시적으로 migration한다.

| 값 | 의미 |
|---|---|
| `ACADEMIC_GUIDE` | 학적·수업 관련 공식 상시 안내 |
| `SCHOLARSHIP_GUIDE` | 장학제도 안내 |
| `GRADUATION_REQUIREMENTS` | 입학학번별 졸업 이수학점 표 |
| `MAJOR_GUIDE` | 전공 및 다전공 소개 책자 |
| `STUDENT_LIFE_GUIDE` | 신·편입생 대학생활 안내서 |
| `ADMISSION_GUIDE` | 신입생 모집요강 |

## 후속 구현 시 주의사항

졸업학점 두 문서는 페이지 하나가 학번 하나의 표이고, 한 페이지 안에 여러 학과가 함께 있다. 문서 metadata의 `department`만 chunk에 단순 복사하면 학과 filter가 작동하지 않는다. Phase 4에서 표의 행 또는 학과 블록별로 chunk를 만들고 각 chunk에 해당 학과명을 별도로 부여해야 한다.

예를 들어 2019학번 표에서 컴퓨터공학부 행을 추출한 chunk는 다음처럼 세분화할 수 있다.

```yaml
documentTitle: 학부·전공별 최소 전공 이수학점 현황(2019~2022학번)
department: 컴퓨터공학부
admissionYearFrom: 2019
admissionYearTo: 2019
pageStart: 1
pageEnd: 1
```

같은 방식으로 2020~2022 페이지의 컴퓨터공학부 또는 후속 학제의 해당 전공 chunk를 각 페이지의 실제 표기와 학번에 맞춰 생성한다.

`effectiveFrom`과 `effectiveTo`는 등록 문서 모두 공식 원문에서 확정할 수 없었다. PDF 생성일이나 게시일은 시행일이 아니므로 대신 입력하지 않았다.
