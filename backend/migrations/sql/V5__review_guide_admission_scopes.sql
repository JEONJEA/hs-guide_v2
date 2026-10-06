-- Keep existing embeddings: only applicability metadata changes. Rules match ReviewedGuideScope.
UPDATE documents SET admission_year_from = NULL, admission_year_to = NULL
WHERE source_url = 'https://www.hs.ac.kr/bbs/kor/24/153131/artclView.do' AND academic_year = 2026;

UPDATE document_chunks c SET metadata = c.metadata || jsonb_build_object(
    'admissionYearFrom', CASE
        WHEN c.page_start >= 38 AND c.page_end <= 41 THEN NULL
        WHEN c.page_start = 37 AND c.page_end = 37 AND
             (c.heading LIKE '2. 성적 평가%' OR c.heading LIKE '1) 성적평가%'
              OR c.heading LIKE '2) 예외 적용%' OR c.heading LIKE '3. 복수전공%') THEN NULL
        WHEN c.page_start >= 16 AND c.page_end <= 17 AND c.content LIKE '%2025학년도 신입생부터%'
             AND c.content NOT LIKE '%2026학번 신입생 입학%' THEN 2025
        ELSE 2026 END,
    'admissionYearTo', CASE
        WHEN c.page_start >= 38 AND c.page_end <= 41 THEN NULL
        WHEN c.page_start = 37 AND c.page_end = 37 AND
             (c.heading LIKE '2. 성적 평가%' OR c.heading LIKE '1) 성적평가%'
              OR c.heading LIKE '2) 예외 적용%' OR c.heading LIKE '3. 복수전공%') THEN NULL
        WHEN c.page_start >= 16 AND c.page_end <= 17 AND c.content LIKE '%2025학년도 신입생부터%'
             AND c.content NOT LIKE '%2026학번 신입생 입학%' THEN NULL
        ELSE 2026 END)
FROM documents d WHERE c.document_id = d.id
AND d.source_url = 'https://www.hs.ac.kr/bbs/kor/24/153131/artclView.do' AND d.academic_year = 2026;
