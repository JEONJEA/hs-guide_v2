# PDFium 동시 호출 수정

- 요청: 등록·재처리·재색인의 PDFium 동시 호출 문제 수정.
- 상태: 2026-10-06 구현 및 검증 완료.
- 수정 방식: 프로세스 공통 잠금으로 PDFium 문서 생성부터 모든 객체 종료까지 보호.
- 검증: 동시 진입 방지, 예외 후 잠금 해제, 작은 PDF 독립 처리, 실제 가이드북 동시 추출 결과 비교, 전체 pytest 및 Ruff.
- 완료된 검사: 전체 백엔드 테스트 151개 통과(20.84초), PDF 테스트 21개 통과, Ruff 통과.
- 추가 회귀 테스트 12개: 동시 생성·추출·텍스트/페이지/문서 종료 보호 5개, 각 단계 예외 후 다음 요청 성공 5개, 작은 PDF 독립 처리 1개, 실제 가이드북 동시 추출 1개.
- 실제 112쪽 가이드북의 두 동시 추출 결과가 단독 추출 결과와 페이지 번호·본문 전체에서 일치.
- 잠금을 비활성화한 대조 검사에서는 생성·추출·객체 종료 단계 5개 모두 동시 진입을 탐지해 실패. 실제 PDFium을 대역으로 교체해 안전하게 검사했고 소스의 잠금은 유지.
- 파일: `backend/src/hsu_guide/ingestion/pdf.py`, `backend/tests/test_pdf_concurrency.py`.
- 본문 정규화는 PDFium 객체를 모두 종료하고 잠금을 해제한 뒤 수행. 임베딩·DB 저장은 잠금 밖에서 실행.
- 이번 요청의 잔여 작업 없음. 스테이징·커밋은 실행하지 않음.
- 앞선 전체 리뷰의 나머지 수정 상태는 `COMMIT_READINESS_FIXES.md`에 기록.
- 검증 명령:

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
.\.venv\Scripts\ruff.exe check --no-cache src migrations tests
```

큰 PDF 추출은 프로세스 안에서 순차 실행되며, 각 서버 프로세스는 독립된 잠금을 사용한다.
