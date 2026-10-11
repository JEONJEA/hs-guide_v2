)
SELECT chunk_id, chunk_index, document_id, content, heading, page_start, page_end,
       document_title, source_url, document_type,
       admission_year_from, admission_year_to,
       distance, 1.0 - distance AS score
FROM scored_chunks
WHERE distance IS NOT NULL
  AND 1.0 - distance >= %(minScore)s
ORDER BY distance ASC, chunk_id ASC
LIMIT %(topK)s
