# 로컬 추천 설정 적용 결과

로컬 `127.0.0.1:5433/hsu_guide_v2`에 800토큰 / overlap 80토큰(10%) / Top-K 5를 적용했다.
배포 DB에 연결하지 않았다. 전체 DB 백업을 만든 뒤 공식 PDF 13개의 원본 해시를 확인했다.
기존 ingestion 준비 함수와 DocumentStore.replace를 재사용했다. 모든 문서의 임베딩이 준비된 후 한 트랜잭션에서 기존 청크를 교체했다.

| 항목 | 결과 |
|---|---|
| 문서 수 | 13개 유지 |
| 청크 수 | 787 → 691 |
| 문서 메타데이터 / 공식 링크 | 변경 없음 |
| 설정 | 800토큰 / overlap 80 / K=5 |
| 임베딩 모델 / 차원 | text-embedding-3-small / 1536 유지 |
| 백엔드 / 문서 API | UP / 13개·691개 확인 |
| 기존 검색 평가 | 101/102 통과, 실행 오류 0 |
| Hit@5 / Recall@5 / MRR@5 | 98.91% / 98.91% / 0.9130 |
| 추천 실험과 일치 | 문항별 지표 및 Top-5 문서·페이지·제목·본문 집합 모두 일치 |
| 관련 단위 테스트 | 124개 통과 |

검색 지표의 분모는 정답 근거가 있는 92문항이다. 추가 질문·근거 없음·필터 충돌을 포함한 102문항을 모두 처리했다. 답변 생성 모델은 호출하지 않았다.

실패한 1문항은 기존 실험과 같은 `phone-guard-course-registration-method` ('수강신청 방법 알려줘')이다. 지정 정답 문서가 검색 순위 밖인 기존 사례이며 새 회귀는 없다.

3문항은 Top-5 내부의 일부 순서가 달랐다. 반환된 청크 집합과 첫 정답 순위, Hit/Recall/MRR는 같았다. 세부 사례는 summary.json의 rankingDifferenceCases에 기록했다.

원자료는 `retrieval/`의 데이터셋별 JSON/Markdown, 집계는 [summary.json](summary.json)에 있다.
적용 전후 데이터 해시는 [reindex.json](reindex.json)에 보존했다.

설정 파일은 루트 `.env`, `backend/src/hsu_guide/config/defaults.yaml`, `backend/src/hsu_guide/config/settings.py`에 반영했다. 새 설정으로 로컬 백엔드를 시작했다.

백업: `C:\Users\전제서\study\hs-guide_v2\ops\backups\hsu_guide_v2-before-800-80-20261010T145414Z.dump`. 이 파일은 Git에서 제외하는 `ops/backups/`에 저장했다.
