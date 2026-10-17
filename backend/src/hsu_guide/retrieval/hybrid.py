"""Grounded lexical evidence selection alongside cosine retrieval.

The vocabulary describes academic concepts/facets, never questions, answers or
corpus identifiers. All rows have already passed the shared SQL scope filters.
"""

from dataclasses import dataclass
import re

from hsu_guide.retrieval.contacts import CONTACT_INTENT, PARTICLES, contact_terms, name_key
from hsu_guide.retrieval.rules import normalize, search_intent


TOPICS = (
    ("복수전공",), ("부전공",), ("다전공",), ("융합전공",),
    ("마이크로전공",), ("특화전공",), ("휴학",), ("복학",),
    ("전과",), ("계절학기",), ("실기고사", "실기시험"),
    ("생활관", "기숙사"), ("원서접수",),
)


@dataclass
class Plan:
    topics: list[tuple[str, ...]]
    facets: list[str]
    degree: bool
    department_terms: list[str]
    location_terms: list[set[str]]
    dated: bool
    named_qualifiers: list[set[str]]

    @property
    def active(self):
        return bool(self.topics or self.degree or self.location_terms)


def query_plan(question, criteria, departments):
    text = normalize(question)
    degree = bool(re.search(r"졸업(?:요건|조건|학점)|전공(?:최소)?(?:이수)?학점", text))
    topics = [group for group in TOPICS if any(word in text for word in group)]
    facets = []
    if re.search(r"의무|필수|꼭|반드시", text):
        facets.append(r"의무|필수")
    if re.search(r"취소|포기", text):
        facets.append(r"취소|포기")
    if re.search(r"출력|뽑|내야|제출|어디서|방법|절차|어떻게", text):
        facets.append(r"출력|제출|인트라넷|홈페이지|학부생서비스|신청방법|신청절차")
    if re.search(r"결과|조회|메뉴", text):
        facets.append(r"결과조회|결과확인|처리결과|조회메뉴")
    if not (degree and not topics) and re.search(r"언제부터|몇학기|몇학년|자격|조건", text):
        facets.append(r"신청자격|신청조건|학기이상|학년이상")
    if re.search(r"언제|기간|시기|날짜|일정|며칠|부터|까지", text):
        facets.append(r"신청기간|고사일|시험일|일정|기간|이내|까지")
    if re.search(r"입사비|생활관비|기숙사비|관비|비용|금액|얼마", text):
        facets.append(r"입사비|생활관비|기숙사비|관비|비용|금액")
    physical = search_intent(question)["asksLocation"] or bool(re.search(r"건물|몇층|찾아가", text))
    contact = bool(CONTACT_INTENT.search(text))
    location_terms = []
    if physical and not contact:
        facets.append(r"위치|장소|고사장|주소|건물|[가-힣]+관\d*층")
        if not topics and not degree:
            location_terms = contact_terms(question, departments)
    dept_terms = []
    if criteria.department:
        dept_terms = [normalize(criteria.department)]
        if departments:
            dept_terms += [normalize(x) for x in departments.names_of(criteria.department)]
    qualifiers = []
    for word in re.findall(r"[가-힣a-zA-Z·]+", question):
        name = normalize(word)
        for particle in PARTICLES:
            if name.endswith(particle) and len(name) - len(particle) >= 2:
                name = name[:-len(particle)]
                break
        if re.fullmatch(r".+(?:대학교|대학|학과|학부|센터|사업단)", name):
            if not any(topic in name for group in topics for topic in group):
                variants = {name}
                if departments:
                    for department in departments.mentioned(name):
                        variants.update(normalize(alias) for alias in departments.names_of(department))
                        variants.add(normalize(department))
                qualifiers.append(variants)
    if contact:
        # Phone questions retain the dedicated directory matching path.
        return Plan([], [], False, [], [], False, [])
    # A policy question needs narrative rules rather than a numeric credit table.
    degree = degree and not topics and not re.search(r"논문|인증|시험|봉사|증명|신청|장학", text)
    return Plan(topics, facets, degree, list(set(dept_terms)), location_terms,
                criteria.academic_year is not None, qualifiers)


def select_evidence(rows, plan, top_k):
    if not plan.active:
        return []
    candidates = []
    for row in rows:
        body = name_key(row["content"])
        heading = name_key(row["heading"] or "")
        grounded_text = body + heading + name_key(row["document_title"])
        if any(not any(name in grounded_text for name in group) for group in plan.named_qualifiers):
            continue
        topic_body = [any(word in body for word in group) for group in plan.topics]
        topic_head = [any(word in heading for word in group) for group in plan.topics]
        if plan.degree:
            if row["document_type"] != "GRADUATION_REQUIREMENTS":
                continue
            if plan.department_terms and not any(term in body for term in plan.department_terms):
                continue
        elif plan.topics:
            if not any(topic_body):
                continue
        elif plan.location_terms:
            if not all(any(term in body for term in group) for group in plan.location_terms):
                continue
        facet_body = [bool(re.search(pattern, body)) for pattern in plan.facets]
        facet_head = [bool(re.search(pattern, heading)) for pattern in plan.facets]
        if plan.facets and not any(facet_body):
            continue
        if plan.location_terms and row["document_type"] == "PHONE_DIRECTORY":
            continue
        lexical = sum(topic_body) + 3 * sum(topic_head) + sum(facet_body) + 2 * sum(facet_head)
        candidates.append((row, lexical, topic_body, topic_head, facet_body, facet_head))
    if not candidates:
        return []
    # Reciprocal ranks combine textual relevance and cosine without changing score.
    cosine = sorted(candidates, key=lambda c: (c[0]["distance"], c[0]["chunk_id"]))
    lexical = sorted(candidates, key=lambda c: (-c[1], c[0]["distance"], c[0]["chunk_id"]))
    ranks = {c[0]["chunk_id"]: 1 / (60 + i) for i, c in enumerate(cosine, 1)}
    for i, c in enumerate(lexical, 1):
        ranks[c[0]["chunk_id"]] += 2 / (60 + i)
    ordered = sorted(candidates, key=lambda c: (-ranks[c[0]["chunk_id"]], c[0]["chunk_id"]))
    selected, seen = [], set()

    def choose(pool):
        if pool and len(selected) < top_k:
            best = max(pool, key=lambda c: (c[1], ranks[c[0]["chunk_id"]], -c[0]["chunk_id"]))
            if best[0]["chunk_id"] not in seen:
                selected.append(best[0])
                seen.add(best[0]["chunk_id"])

    # Reserve evidence for each queried topic and requested facet. This is a
    # coverage constraint, not a stored answer or a larger output context.
    for topic in range(len(plan.topics)):
        for facet in range(max(1, len(plan.facets))):
            pool = [c for c in candidates if c[2][topic] and (not plan.facets or c[4][facet])]
            if not plan.dated:
                narrative = [c for c in pool if c[0]["document_type"] != "ACADEMIC_GUIDE"]
                pool = narrative or pool
            in_heading = [c for c in pool if c[3][topic]]
            choose(in_heading or pool)
    if not plan.topics:
        for facet in range(len(plan.facets)):
            choose([c for c in candidates if c[4][facet]])
    for c in ordered:
        if len(selected) >= top_k:
            break
        if c[0]["chunk_id"] not in seen:
            selected.append(c[0])
            seen.add(c[0]["chunk_id"])
    return selected
