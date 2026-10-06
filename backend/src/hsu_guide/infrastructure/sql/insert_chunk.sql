INSERT INTO document_chunks (
    document_id, chunk_index, content, heading,
    page_start, page_end, token_count, metadata, embedding
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::vector)
