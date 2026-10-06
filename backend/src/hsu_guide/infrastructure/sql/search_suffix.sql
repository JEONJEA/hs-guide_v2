)
SELECT chunk_id, document_id, content, heading, page_start, page_end,
       document_title, source_url, document_type,
       admission_year_from, admission_year_to,
       distance, 1.0 - distance AS score
FROM scored_chunks
WHERE distance IS NOT NULL
  AND 1.0 - distance >= %(minScore)s
ORDER BY
    (CASE WHEN %(generalGraduation)s AND document_type = 'GRADUATION_REQUIREMENTS'
                AND %(rankingDepartment)s <> '' AND strpos(content, %(rankingDepartment)s) > 0 THEN 8 ELSE 0 END
     + CASE WHEN coalesce(heading, '') ~ %(topic)s THEN 4 WHEN content ~ %(topic)s THEN 1 ELSE 0 END
     + CASE WHEN coalesce(heading, '') ~ %(topic)s AND heading ~ %(facet)s THEN 3
            WHEN content ~ %(topic)s AND content ~ %(facet)s THEN 2 ELSE 0 END
     + CASE WHEN %(asksLocation)s AND content ~ %(topic)s
                AND content ~ '장소|위치|주소|캠퍼스' THEN 6 ELSE 0 END
     + CASE WHEN %(calendarQuestion)s AND document_title ~ '학사[[:space:]]*일정'
                AND content ~ %(calendarTopic)s THEN 40
                + CASE WHEN coalesce(heading, '') ~ %(calendarSemester)s THEN 20 ELSE 0 END
            ELSE 0 END
     + {phoneDirectoryMatch}) DESC,
    distance ASC, chunk_id ASC
LIMIT %(topK)s
