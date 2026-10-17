      AND d.document_type = 'PHONE_DIRECTORY'
)
SELECT chunk_id, chunk_index, document_id, content, heading, page_start, page_end,
       document_title, source_url, document_type,
       admission_year_from, admission_year_to,
       distance, 1.0 - distance AS score
FROM scored_chunks
WHERE distance IS NOT NULL
