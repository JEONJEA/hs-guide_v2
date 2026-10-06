SELECT d.id, d.title, d.document_type, d.category, d.department,
       d.academic_year, d.status, d.source_url, d.created_at,
       d.original_file_name, d.admission_year_from, d.admission_year_to, d.effective_from, d.effective_to,
       d.revision, d.failure_reason,
       (d.status = 'FAILED' OR (d.status = 'PROCESSING' AND d.processing_started_at < CURRENT_TIMESTAMP - INTERVAL '30 minutes')) AS retryable,
       (SELECT count(*) FROM document_chunks dc WHERE dc.document_id = d.id) AS chunk_count
FROM documents d
ORDER BY d.created_at DESC, d.id DESC
