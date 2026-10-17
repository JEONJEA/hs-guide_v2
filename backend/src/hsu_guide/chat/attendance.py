from datetime import date
import re
from hsu_guide.api.models import ChatResponse, Source, RetrievalSummary, Clarification, Choice, Filters


def compact(question):
    return re.sub(r"\s+", "", question or "").lower()


def is_limit(question):
    text = compact(question)
    return bool(
        re.search(r"결석|빠지|빠져|빠질|빠졌|빼먹|빼면|안가|안들|출석미달|출석실격", text)
        and re.search(r"몇|얼마|f|에프|낙제|실격|미달|가능|허용|까지", text)
    )


def different(text):
    return "시간" in text and bool(re.search(r"달라|다르|다른", text))


SELECTION = re.compile(
    r"(?:(?:일주일|매주|주)(?:에)?)?[0-9한두]+(?:번|회)?(?:야|이야|예요|이에요|이요|요)?[.!?]*"
)


class Attendance:
    def __init__(self, db, settings):
        self.db, self.settings = db, settings

    def evidence(self):
        sql = r"""SELECT d.title, d.source_url, c.page_start, c.page_end, c.content
        FROM documents d JOIN document_chunks c ON c.document_id = d.id
        WHERE d.status = 'READY'
          AND d.source_url ~ '^https?://(www[.]|portal[.])?hs[.]ac[.]kr/kor/(4916|4919)/subview[.]do([?#].*)?$'
          AND d.department IS NULL AND d.admission_year_from IS NULL AND d.admission_year_to IS NULL
          AND (d.effective_from IS NULL OR d.effective_from <= %(date)s)
          AND (d.effective_to IS NULL OR d.effective_to >= %(date)s)
          AND coalesce(c.metadata ->> 'searchable', 'true') <> 'false'
          AND c.metadata ->> 'admissionYearFrom' IS NULL AND c.metadata ->> 'admissionYearTo' IS NULL
        ORDER BY CASE WHEN strpos(d.source_url, '/4916/') > 0 THEN 0 ELSE 1 END, d.created_at DESC, c.chunk_index"""
        for row in self.db.query(sql, {"date": date.today()}):
            text = compact(row["content"])
            if (
                "수업시간" in text
                and re.search(r"3/4이상(?:을)?(?:수강|출석)", text)
                and ("출석실격" in text or "학기말시험" in text)
            ):
                return Source(
                    document=row["title"],
                    source_url=row["source_url"],
                    page_start=row["page_start"],
                    page_end=row["page_end"],
                )
        return None

    def try_answer(self, question, filters, follow_up):
        text = compact(question)
        continuing = (
            follow_up
            and is_limit(follow_up.original_question)
            and (SELECTION.fullmatch(text) or different(text))
        )
        if not continuing and not is_limit(question):
            return None
        original = follow_up.original_question if continuing else question
        source = self.evidence()
        if source is None:
            return ChatResponse(
                answer="등록된 출결 문서에서 계산에 필요한 출석 기준을 확인할 수 없습니다.",
                status="INSUFFICIENT_EVIDENCE",
                retrieval=RetrievalSummary(top_k=1, returned_chunk_count=0),
            )
        common = dict(sources=[source], retrieval=RetrievalSummary(top_k=1, returned_chunk_count=1))
        if different(text):
            return ChatResponse(
                answer=(
                    "수업마다 시간이 다르면 결석 횟수만으로 계산할 수 없습니다.\n\n"
                    "• 출석 기준: 한 학기 총 수업시간의 75% 이상\n"
                    "• 출석 실격: 결석한 시간의 합이 총 수업시간의 25%를 초과하는 경우\n\n"
                    "강의계획서의 총 수업시간과 실제 결석 시간을 기준으로 확인해 주세요."
                ),
                status="ANSWERED",
                **common,
            )
        weekly = None
        m = re.search(r"(?:일주일|매주|주)(?:에)?([12한두])(?:번|회)", text)
        if m:
            weekly = 1 if m[1] in ("1", "한") else 2
        elif continuing:
            if re.fullmatch(r"(?:1|한)(?:번|회)?(?:야|이야|예요|이에요|이요|요)?[.!?]*", text):
                weekly = 1
            elif re.fullmatch(r"(?:2|두)(?:번|회)?(?:야|이야|예요|이에요|이요|요)?[.!?]*", text):
                weekly = 2
        weeks = self.settings.semester_weeks
        if weekly is None:
            return ChatResponse(
                answer=(
                    "주에 몇 번 수업하나요? 아래에서 선택해 주세요.\n\n"
                    f"{weeks}주 동안 매번 수업시간이 같은 경우를 기준으로 계산합니다."
                ),
                status="NEEDS_CLARIFICATION",
                clarification=Clarification(
                    original_question=original,
                    missing_fields=["weeklySessions"],
                    resolved_filters=filters or Filters(),
                    choices=[
                        Choice(label=x, value=x) for x in ("주 1회", "주 2회", "수업시간이 서로 달라요")
                    ],
                ),
                **common,
            )
        total = weeks * weekly
        allowed = total // 4
        return ChatResponse(
            answer=(
                f"주 {weekly}회, {weeks}주 동안 매번 같은 시간으로 진행되는 수업은 "
                f"{allowed + 1}회 결석부터 출석 실격(성적 불인정)에 해당합니다.\n\n"
                f"• 총 수업: {total}회\n"
                f"• 최소 출석: {total - allowed}회\n"
                f"• 최대 결석: {allowed}회\n\n"
                "공식 기준은 총 수업시간의 75% 이상 출석입니다. "
                "실제 수업 주수나 회차별 시간이 다르면 결과가 달라질 수 있습니다."
            ),
            status="ANSWERED",
            **common,
        )
