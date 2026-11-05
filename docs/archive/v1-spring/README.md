# v1 (Spring) 구현 기록 아카이브

2026-09-30부터 2026-10-05까지 Java 25·Spring Boot·Spring AI로 구현하던 시기의 계획, 설계, 수정 기록이다. 내용은 당시 그대로 보존하며 현재 Python 구현의 기준이 아니다. 현재 계약은 [SPEC.md](../../SPEC.md)와 [SPEC_V2.md](../../SPEC_V2.md), Python 전환 과정은 [MIGRATION_PLAN.md](../../MIGRATION_PLAN.md)를 본다.

| 문서 | 내용 |
|---|---|
| [PLAN.md](PLAN.md) | Phase 0~7 단계별 구현 계획과 당시 구현 상태, 2026-10-01~05 보완 기록 |
| [PDF_EXTRACTION_OBSERVATIONS.md](PDF_EXTRACTION_OBSERVATIONS.md) | PDFBox 기준 PDF 텍스트 추출 관찰 결과 (현재는 pdfplumber·PDFium 사용) |
| [FINAL_REVIEW_VALIDATION.md](FINAL_REVIEW_VALIDATION.md) | 2026-10-01 최종 검토 보완 검증 기록 |
| [PDFIUM_CONCURRENCY_FIX.md](PDFIUM_CONCURRENCY_FIX.md) | 2026-10-06 PDFium 동시 호출 수정 메모 |
| [COMMIT_READINESS_FIXES.md](COMMIT_READINESS_FIXES.md) | 2026-10-06 커밋 준비 후속 수정 메모 |
| [plans/2026-10-05-official-links.md](plans/2026-10-05-official-links.md) | 공식 링크 안내 기능 구현 기록 (Java 클래스 기준) |
| [reference/spring/README.md](reference/spring/README.md) | Spring 백엔드의 실행·기능 설명 원문 |
| [reference/spring/application.yaml](reference/spring/application.yaml) | Spring 설정 원문. 기능 설정은 `backend/src/hsu_guide/config/defaults.yaml`로 이전됨 |
| [superpowers/](superpowers/) | 2026-09-30 문서 등록·PDF 추출/청킹 설계와 작업 계획 |

Spring 시절 평가 보고서(`docs/evaluation/20261001-*.md`)와 Java 평가 결과(`docs/evaluation/results/`)는 평가 기록의 연속성을 위해 `docs/evaluation/`에 그대로 둔다.
