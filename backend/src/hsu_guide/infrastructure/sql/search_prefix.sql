WITH scored_chunks AS (
    SELECT dc.id AS chunk_id,
           dc.chunk_index,
           d.id AS document_id,
           dc.content,
           dc.heading,
           dc.page_start,
           dc.page_end,
           d.title AS document_title,
           d.source_url,
           d.document_type,
           d.admission_year_from,
           d.admission_year_to,
           dc.embedding <=> CAST(%(embedding)s AS vector) AS distance
    FROM document_chunks dc
    JOIN documents d ON d.id = dc.document_id
    WHERE d.status = 'READY'
      AND coalesce(dc.metadata ->> 'searchable', 'true') <> 'false'
