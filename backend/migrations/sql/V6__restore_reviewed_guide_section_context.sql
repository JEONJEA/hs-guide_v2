-- Reviewed PDF pp. 36-41. Preserve content, embeddings, chunk IDs and original heading;
-- only enrich the heading presented to retrieval/generation. No external API calls.
WITH roots AS (
    SELECT c.document_id, c.chunk_index, c.heading,
           lead(c.chunk_index) OVER (PARTITION BY c.document_id ORDER BY c.chunk_index) AS next_index
    FROM document_chunks c JOIN documents d ON d.id = c.document_id
    WHERE d.source_url = 'https://www.hs.ac.kr/bbs/kor/24/153131/artclView.do'
      AND d.academic_year = 2026 AND c.page_start BETWEEN 36 AND 41
      AND c.heading IN ('4. 기타', '5. 계절학기', '1. 전공배정', '2. 성적 평가',
                        '3. 복수전공 및 융합전공', '4. 부전공', '5. 특화전공',
                        '6. 마이크로전공', '7. 전공 변경(전과(부))', '8. 휴학', '9. 복학', '10. 학사정보 안내')
)
UPDATE document_chunks c
SET heading = roots.heading || ' > ' || coalesce(c.heading, ''),
    metadata = c.metadata || jsonb_build_object('originalHeading', c.heading, 'contextVersion', 'reviewed-guide-v1')
FROM roots
WHERE c.document_id = roots.document_id AND c.chunk_index > roots.chunk_index
  AND (roots.next_index IS NULL OR c.chunk_index < roots.next_index)
  AND c.page_end <= 41;

UPDATE document_chunks c
SET metadata = c.metadata || jsonb_build_object('searchable', false, 'contextVersion', 'reviewed-guide-v1')
FROM documents d
WHERE c.document_id = d.id
  AND d.source_url = 'https://www.hs.ac.kr/bbs/kor/24/153131/artclView.do'
  AND d.academic_year = 2026 AND c.page_start BETWEEN 36 AND 41
  AND btrim(c.content) = btrim(c.heading)
  AND c.heading ~ '^[0-9]{1,2}\. ';

-- The extractor retained this heading in the body but did not detect the missing space after '1.'.
UPDATE document_chunks c
SET heading = '1.다전공 의무화란 ?',
    metadata = c.metadata || jsonb_build_object('originalHeading', c.heading, 'contextVersion', 'reviewed-guide-v1')
FROM documents d
WHERE c.document_id = d.id
  AND d.source_url = 'https://www.hs.ac.kr/bbs/kor/24/153131/artclView.do'
  AND d.academic_year = 2026 AND c.page_start >= 16 AND c.page_end <= 17
  AND c.content LIKE '%2025학년도 신입생부터%' AND c.content LIKE '%다전공 이수가 필수%';
