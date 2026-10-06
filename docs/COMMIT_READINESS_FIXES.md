# 커밋 준비 후속 수정

- 상태: 2026-10-06 구현 및 최종 검증 완료. 이번 리뷰에서 지적한 문제의 잔여 작업 없음.
- 범위: 시작 시 DB 검증 옵션과 연결 풀 초기화 분리, 독립 DB 기반 통합 테스트, 새 환경 실행 안내 정리.
- 검증 계획: 시작 시 검증 true/false 및 실패 시 자원 정리, 매 테스트 새 DB 마이그레이션·테스트 데이터 준비, 전체 pytest·Ruff·프론트 빌드.
- 개발 DB 검사 기준: documents 13개, document_chunks 787개, official_links 2개.
- 개발 DB SHA-256: documents `48313f25346a4fd04f460ea9eee22af1854a96ea1598637e64ee74aa6bf5cde2`, document_chunks `2ecf65bc489c4a0c28bdf8635afd010902beac1e2c43401559d3fda948e918dc`, official_links `1329a295defd9e476c182ccbe4631fd2d3a071f4b380cbaeff393c836b835f22`.
- 완료된 검사: DB·API 수명주기·통합·마이그레이션 테스트 17개 통과, Ruff 통과, 프론트 Vite 빌드 통과.
- 전체 테스트: 서비스 DB 주소를 존재하지 않는 `hsu_guide_v2_uninitialized_commit_check`로 지정하고 157개 통과(16.65초). PostgreSQL 관리 DB만 사용해 통합 테스트의 서비스 DB 의존성을 제거했음을 확인.
- DB 없는 단위 테스트: 접속 불가능한 포트 1로 지정하고 `pytest -m "not integration"` 실행, 144개 통과·통합 테스트 13개 제외(12.37초).
- 개발 DB 사후 검사: 3개 테이블 모두 수정 전 전체 행 SHA-256과 일치. 테스트 DB 잔여 0개. CLI `db check` 정상.
- 테스트 DB는 각 테스트에서 생성·초기화·제거하며 서비스 DB를 읽거나 변경하지 않는다. 검색 테스트는 자체 문서와 고정 벡터로 SQL 필터·Top-K 순위를 확인한다.
- README의 환경 파일 준비·빈 DB 초기화·복제 절차·DB 없이 실행 가능한 테스트 안내와 `.env.example`의 검증 옵션 설명을 갱신했다. `README.md`의 `.\run.ps1` 표기는 이미 정상이라 유지했다.
- 연결 풀은 항상 초기화하고 옵션이 true일 때만 시작 시 스키마를 검증한다. 시작 검증 및 기본 `Database.open()` 검증 실패 시 연결 풀을 닫는다. true/false 모두 실제 DB에서 `/health`와 문서 목록 응답을 검증했다.
- 기존 PDFium 수정도 전체 테스트에 포함됐다. 모델 API를 사용하는 검색·전체 평가는 이번 수정에서 재실행하지 않았다.
- 소스·테스트·문서 수정 완료. 스테이징·커밋은 실행하지 않았다.
