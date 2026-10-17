"""Match directory labels without depending on an institution or its phone numbers."""

import re
import unicodedata

from hsu_guide.retrieval.rules import normalize, search_intent


INTENT = re.compile(r"전화|연락|번호|내선|직통|문의|어디|위치|장소|건물|몇층|찾아가")
CONTACT_INTENT = re.compile(r"전화|연락|번호|내선|직통|문의")
REQUEST = re.compile(
    r"알려\s*(?:줄\s*수\s*(?:있어(?:요)?|있나요)|주세요|줄래(?:요)?|줘(?:요)?)"
    r"|어떻게\s*(?:되나요|돼(?:요)?)|연락\s*하려면|찾아\s*주세요|찾아줘"
)
LABELS = re.compile(
    r"전화\s*번호|연락처|문의처|내선\s*번호|실\s*번호|전화|번호|내선|직통|문의"
    r"|어디(?:에|서)?|위치|장소|건물|몇\s*층|찾아가(?:려면)?"
)
STOP = set(
    "좀 알려 주세요 뭐야 뭐예요 뭐에요 뭔가요 무엇 어떻게 되나요 돼 있어 있어요 있나요 "
    "교내 학교 우리 한신대 한신대학교 담당 담당자 부서 담당부서 곳 연락 "
    "가 을 를 의 은 는 에 와 도 랑 해 해요".split()
)
PARTICLES = ("에서는", "에서", "으로", "한테", "이랑", "랑", "은", "는", "이", "가", "을", "를", "의", "도", "와", "로", "에")


def name_key(value):
    # A generic organization suffix equivalence; no institution names or IDs.
    return normalize(value).replace("사업운영팀", "사업단")


def contact_terms(question, departments):
    text = unicodedata.normalize("NFKC", question or "").lower()
    if not INTENT.search(normalize(text)):
        return []
    # 'Where do I apply?' asks for a procedure, not a physical office location.
    physical = search_intent(text)["asksLocation"] or bool(re.search(r"건물|몇\s*층|찾아가", text))
    if not CONTACT_INTENT.search(normalize(text)) and not physical:
        return []
    text = re.sub(r"사업\s*운영\s*팀", "사업단", text)
    text = LABELS.sub(" ", REQUEST.sub(" ", text))
    groups = []
    for word in re.findall(r"[가-힣a-z0-9·]+", text):
        term = name_key(word)
        if term in STOP:
            continue
        for particle in PARTICLES:
            if term.endswith(particle) and len(term) - len(particle) >= 2:
                term = term[:-len(particle)]
                break
        if not term or term in STOP:
            continue
        variants = {term}
        variants.update({"장학금": ["장학"], "수강": ["수업"], "수강신청": ["수업"]}.get(term, []))
        if departments:
            for department in departments.mentioned(word):
                variants.update(name_key(name) for name in departments.names_of(department))
        groups.append(variants)
    return groups


def matching_contacts(rows, terms):
    if not terms:
        return []
    matches = []
    for row in rows:
        # Labels distinguish actual directory rows from introductions and footers.
        fields = re.findall(r"^(?:소속|업무명):\s*([^\n]+)", row["content"], re.MULTILINE)
        if len(fields) < 2 or "전화번호:" not in row["content"]:
            continue
        key = name_key(" ".join(fields))
        if all(any(variant in key for variant in group) for group in terms):
            matches.append(row)
    return sorted(matches, key=lambda row: (row["distance"], row["chunk_id"]))
