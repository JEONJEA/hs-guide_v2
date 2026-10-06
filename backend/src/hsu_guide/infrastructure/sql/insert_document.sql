INSERT INTO documents (
    title, original_file_name, document_type, category, department,
    academic_year, admission_year_from, admission_year_to,
    effective_from, effective_to, revision, source_url, file_hash, status
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'PROCESSING')
ON CONFLICT (file_hash) DO UPDATE SET
    title = EXCLUDED.title, original_file_name = EXCLUDED.original_file_name,
    document_type = EXCLUDED.document_type, category = EXCLUDED.category,
    department = EXCLUDED.department, academic_year = EXCLUDED.academic_year,
    admission_year_from = EXCLUDED.admission_year_from, admission_year_to = EXCLUDED.admission_year_to,
    effective_from = EXCLUDED.effective_from, effective_to = EXCLUDED.effective_to,
    revision = EXCLUDED.revision, source_url = EXCLUDED.source_url,
    status = 'PROCESSING', failure_reason = NULL, page_count = NULL,
    processing_attempt = documents.processing_attempt + 1, processing_started_at = CURRENT_TIMESTAMP
WHERE documents.status = 'FAILED'
   OR (documents.status = 'PROCESSING' AND documents.processing_started_at < CURRENT_TIMESTAMP - INTERVAL '30 minutes')
RETURNING id, title, status, page_count, created_at, processing_attempt
