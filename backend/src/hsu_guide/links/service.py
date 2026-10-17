import re
import unicodedata
from urllib.parse import urlsplit
from hsu_guide.api.models import ChatResponse, RetrievalSummary, Link, Choice, Clarification, Filters

LINK = re.compile(
    r"홈페이지|웹사이트|웹페이지|사이트|웹주소|url|링크|신청페이지|접수페이지|안내페이지|바로가기|접속|어디(?:서|로)들어가"
)
CONTENT = re.compile(
    r"마감|기한|기간|일정|자격|조건|졸업요건|졸업학점|몇(?:학점|번|회|학기|점)|얼마|언제|가능|할수|신청|모집|방법|어떻게|절차|준비서류|필요서류|제출서류|지원대상|모집대상|혜택|규정|설명|내용|무슨일|어떤(?:일|프로그램|지원)|뭐하는|하는일|뭐야|뭔가|무엇|위치|건물|방문|전화번호|연락처|로그인(?:오류|실패|안)"
)


def normalized(text):
    return unicodedata.normalize("NFKC", text or "").lower()


def compact(text):
    return re.sub(r"\s+", "", normalized(text))


def navigation(text):
    return re.sub(
        r"(?:홈페이지|웹사이트|사이트|링크|url|웹주소)(?:주소)?(?:가|는|은|이)?(?:뭐야|뭔가|무엇)", "", text
    )


def intent(question):
    text = compact(question)
    if not LINK.search(text):
        return "NONE"
    content = re.sub(r"(?:신청|접수)(?:링크|페이지|사이트)|어떻게(?:들어가|접속)", "", navigation(text))
    return "CONTENT_WITH_LINK" if CONTENT.search(content) else "LINK_ONLY"


def requested_type(question):
    text = compact(question)
    if re.search(r"신청(?:링크|페이지|사이트)|접수(?:링크|페이지|사이트)", text):
        return "APPLICATION"
    return "HOMEPAGE" if "홈페이지" in text else None


def unspecified(question):
    text = re.sub(
        r"공식|홈페이지|웹사이트|웹페이지|사이트|웹주소|url|링크|바로가기|접속|주소|알려(?:주세요|줘|줄래|주시겠어요)|찾아(?:주세요|줘)|보여(?:주세요|줘)|어디서들어가|어디로들어가|어디인가요|어디예요|어디야|어디|어떻게|주세요|해줘|좀|줘|요|인가|가|를|은|는|의|이|도|[^\w]",
        "",
        navigation(compact(question)),
    )
    return text in ("", "사업단")


def target_reply(question):
    text = compact(question)
    return (
        len(text) <= 100
        and not CONTENT.search(text)
        and not re.search(r"알려|언제|어떻게|왜|몇|학번|학점|결석|휴학|복학", text)
    )


class OfficialLinks:
    def __init__(self, db, settings):
        self.db, self.settings = db, settings

    def safe(self, row):
        try:
            url = urlsplit(row["canonical_url"])
            return (
                url.scheme.lower() == "https"
                and url.hostname
                and url.hostname.lower() in self.settings.allowed_hosts
                and url.username is None
                and url.port in (None, 443)
            )
        except ValueError:
            return False

    def matches(self, question, row):
        text = re.sub(r"https?://\S+", " ", normalized(question))
        for alias in [row["title"], *row["aliases"]]:
            if not alias.strip():
                continue
            name = r"\s*".join(re.escape(c) for c in compact(alias))
            right = r"(?=$|[^\w]|(?:홈페이지|사이트|링크|url|주소|접속|바로가기)|(?:이요|이에요|예요|요|은|는|이|가|을|를|의|도|에|이랑|랑)(?=$|[^\w]|홈페이지|사이트|링크))"
            if re.search(r"(?<![\w])" + name + right, text):
                return True
        return False

    def lookup(self, question, kind):
        rows = self.db.query(
            "SELECT id, title, canonical_url, link_type, aliases, description, category FROM official_links WHERE is_active = TRUE ORDER BY title, id"
        )
        rows = [r for r in rows if self.safe(r) and (kind is None or kind == r["link_type"])]
        matched = [r for r in rows if self.matches(question, r)]
        if matched:
            return ("MATCHED" if len(matched) == 1 else "AMBIGUOUS"), matched
        if unspecified(question):
            return "MISSING_TARGET", [
                r for r in rows if "사업단" not in compact(question) or r["category"] == "사업단"
            ]
        return "NOT_FOUND", []

    @staticmethod
    def to_links(rows):
        return [Link(id=r["id"], title=r["title"], url=r["canonical_url"]) for r in rows]

    def try_answer(self, question, follow_up):
        continuing = (
            follow_up
            and "linkTarget" in follow_up.missing_fields
            and intent(follow_up.original_question) == "LINK_ONLY"
            and intent(question) == "NONE"
            and target_reply(question)
        )
        if not continuing and intent(question) != "LINK_ONLY":
            return None
        original = follow_up.original_question if continuing else question
        state, rows = self.lookup(question, requested_type(original))
        retrieval = RetrievalSummary(top_k=0, returned_chunk_count=0)
        if state == "MATCHED":
            return ChatResponse(
                answer=rows[0]["title"] + "입니다.\n\n아래 공식 바로가기를 눌러 주세요.",
                status="ANSWERED",
                retrieval=retrieval,
                links=self.to_links(rows),
            )
        if state == "NOT_FOUND":
            return ChatResponse(
                answer="요청하신 홈페이지나 페이지를 등록된 공식 링크에서 찾지 못했습니다.",
                status="INSUFFICIENT_EVIDENCE",
                retrieval=retrieval,
            )
        choices = [Choice(label=r["title"], value=r["title"]) for r in rows if len(r["title"]) <= 100][:8]
        return ChatResponse(
            answer=(
                "어느 기관이나 페이지의 링크를 찾으시나요?\n\n"
                + ("이름을 알려 주거나 아래에서 선택해 주세요." if choices else "이름을 알려 주세요.")
            ),
            status="NEEDS_CLARIFICATION",
            retrieval=retrieval,
            clarification=Clarification(
                original_question=original,
                missing_fields=["linkTarget"],
                resolved_filters=Filters(),
                choices=choices,
            ),
        )

    def related(self, question):
        if intent(question) != "CONTENT_WITH_LINK":
            return []
        state, rows = self.lookup(question, requested_type(question))
        return self.to_links(rows) if state == "MATCHED" else []
