-- The 교내 전화번호 document was registered with a tracking query string (utm_source=chatgpt.com) on its
-- official page URL. Only that parameter is removed; the URL had no other parameters. Chunks keep a copy
-- of sourceUrl in metadata, so it changes with the document. Content, embeddings and chunk IDs are kept.
UPDATE documents
SET source_url = 'https://www.hs.ac.kr/kor/4986/subview.do'
WHERE source_url = 'https://www.hs.ac.kr/kor/4986/subview.do?utm_source=chatgpt.com';

UPDATE document_chunks
SET metadata = jsonb_set(metadata, '{sourceUrl}', to_jsonb('https://www.hs.ac.kr/kor/4986/subview.do'::text))
WHERE metadata ->> 'sourceUrl' = 'https://www.hs.ac.kr/kor/4986/subview.do?utm_source=chatgpt.com';
