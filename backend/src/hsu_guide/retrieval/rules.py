import re
import unicodedata
from hsu_guide.api.models import Criteria, Filters, DocumentType
from hsu_guide.api.errors import conflict

SEPARATORS = "·ㆍ•∙⦁‧._-"


def normalize(value):
    return re.sub(r"[\s·ㆍ•∙⦁‧._-]+", "", unicodedata.normalize("NFKC", value or "").lower())


class Departments:
    def __init__(self, settings):
        self.names = {normalize(d): re.sub(r"\s+", " ", d.strip()) for d in settings.departments}
        canon = self.names.copy()
        for row in settings.department_aliases:
            target = canon.get(normalize(row["department"]))
            if target is None:
                raise ValueError("Unknown department alias target")
            for alias in row["aliases"]:
                key = normalize(alias)
                if key in self.names and self.names[key] != target:
                    raise ValueError("Duplicate department alias")
                self.names[key] = target
        self.longest = sorted(self.names, key=len, reverse=True)

    def canonicalize(self, value):
        if not value or not value.strip():
            return None
        key = normalize(value)
        if key not in self.names and key.endswith("학과") and key[:-1] in self.names:
            return self.names[key[:-1]]
        return self.names.get(key, re.sub(r"\s+", " ", value.strip()))

    def names_of(self, department):
        return sorted(k for k, v in self.names.items() if v == department)

    def mentioned(self, question):
        compact, spaces, space = "", [], False
        for char in unicodedata.normalize("NFKC", question or "").lower():
            if char.isspace():
                space = True
            elif char not in SEPARATORS:
                compact += char
                spaces.append(space)
                space = False

        def break_before(pos):
            return pos < len(spaces) and spaces[pos]

        def left(start):
            if start == 0 or break_before(start) or not compact[start - 1].isalnum():
                return True
            token = start
            while token > 0 and not break_before(token) and compact[token - 1].isalnum():
                token -= 1
            return (
                re.fullmatch(
                    r"(?:저는|나는|전|난|아니|학과는|전공은)?(?:\d{2,4}학번(?:인데|이고|인|이요|입니다)?)?",
                    compact[token:start],
                )
                is not None
            )

        def right(end):
            for suffix in ("", "과", "학과", "학부", "전공", "계열"):
                for particle in (
                    "",
                    "이요",
                    "요",
                    "입니다",
                    "인데요",
                    "인데",
                    "이고",
                    "이야",
                    "예요",
                    "이에요",
                    "은",
                    "는",
                    "이",
                    "가",
                    "을",
                    "를",
                    "의",
                    "도",
                    "와",
                    "과",
                    "랑",
                    "이랑",
                    "에서",
                    "으로",
                    "로",
                    "에",
                    "야",
                ):
                    ending = suffix + particle
                    if not compact.startswith(ending, end):
                        continue
                    after = end + len(ending)
                    if (
                        after == len(compact)
                        or break_before(after)
                        or not compact[after].isalpha()
                        or re.match(
                            r"졸업|전공학점|전공필수|전화|연락처|수업|학적|학번|학생|편입|복수전공|부전공|장학|휴학|복학",
                            compact[after:],
                        )
                    ):
                        return True
            return False

        found = []
        for name in self.longest:
            pos = 0
            while (start := compact.find(name, pos)) >= 0:
                end = start + len(name)
                if not any(a < end and start < b for a, b, _ in found) and left(start) and right(end):
                    found.append((start, end, self.names[name]))
                pos = start + 1
        return list(dict.fromkeys(x[2] for x in sorted(found)))


YEAR = r"(?<!\d)((?:19|20|21)\d{2}|\d{2})(?!\d)"
ADMISSION = re.compile(
    YEAR + r"\s*(?:학번|(?:학년도|년도|년)?\s*(?:에\s*)?(?:신|편)?입학(?!식)(?:년도|연도|년)?)"
)
QUERY_YEAR = re.compile(YEAR + r"\s*(학년도|년도|년)")


def year_number(value):
    n = int(value)
    return n if len(value) == 4 else n + (2000 if n <= 79 else 1900)


def single(values, field):
    values = list(dict.fromkeys(values))
    if len(values) > 1:
        raise conflict(field, f"질문에 서로 다른 {field} 조건이 포함되어 있습니다.")
    return values[0] if values else None


def query_years(question):
    admissions = list(ADMISSION.finditer(question))
    admission = single([year_number(m[1]) for m in admissions], "admissionYear")
    academic = []
    asks_date = bool(
        re.search(
            r"일정|기간|날짜|언제|며칠|몇월|마감|개강|종강|졸업식|입학식|등록일|납부일|신청일",
            re.sub(r"\s+", "", question),
        )
    )
    for m in QUERY_YEAR.finditer(question):
        if any(a.start() <= m.start() < a.end() for a in admissions):
            continue
        following = re.sub(r"\s+", "", question[m.end() :])
        if m[2] != "학년도" and (
            not asks_date
            or re.match(r"^(?:간|동안|째|차|정도|이상|이하|미만|넘게)", following)
            or re.match(
                r"^(?:부터는|부터|이후|에는|에)?(?:시작|시행|개정|신설|도입|변경|폐지|의무화|적용된|적용됐)",
                following,
            )
        ):
            continue
        academic.append(year_number(m[1]))
    return admission, single(academic, "academicYear")


class FilterResolver:
    def __init__(self, departments):
        self.departments = departments

    def resolve(self, question, explicit=None):
        explicit = explicit or Filters()
        department = single(self.departments.mentioned(question), "department")
        admission, academic = query_years(question)
        stated = self.departments.canonicalize(explicit.department)

        def merge(name, a, b):
            if a is not None and b is not None and a != b:
                raise conflict(name)
            return a if a is not None else b

        compact = re.sub(r"\s+", "", question)
        other = any(
            w in compact
            for w in (
                "부전공",
                "다전공",
                "마이크로전공",
                "융합전공",
                "논문",
                "인증",
                "시험",
                "봉사",
                "증명",
                "신청",
                "장학",
            )
        )
        types = (
            []
            if other
            else (
                [DocumentType.GRADUATION_REQUIREMENTS]
                if "전공학점" in compact or ("졸업" in compact and "학점" in compact)
                else []
            )
        )
        if explicit.document_types:
            if types and not set(types) & set(explicit.document_types):
                raise conflict("documentTypes")
            types = list(dict.fromkeys(explicit.document_types))
        return Criteria(
            department=merge("department", stated, department),
            admission_year=merge("admissionYear", explicit.admission_year, admission),
            academic_year=merge("academicYear", explicit.academic_year, academic),
            document_types=types,
        )


def clarification_for(question, criteria):
    text = re.sub(r"\s+", "", question)
    if not (
        "졸업요건" in text
        or "졸업조건" in text
        or DocumentType.GRADUATION_REQUIREMENTS in criteria.document_types
    ):
        return None
    missing = []
    if criteria.department is None:
        missing.append("department")
    if criteria.admission_year is None:
        missing.append("admissionYear")
    if not missing:
        return None
    subject = (
        "학과와 입학 연도(학번)"
        if len(missing) == 2
        else "학과"
        if missing[0] == "department"
        else "입학 연도(학번)"
    )
    return (
        f"정확한 졸업요건을 확인하려면 {subject}를 알려주세요."
        if subject != "학과"
        else "정확한 졸업요건을 확인하려면 학과를 알려주세요.",
        missing,
    )


def search_intent(question):
    text = re.sub(r"\s+", "", question or "")
    topics = [
        w
        for w in (
            "복수전공",
            "부전공",
            "다전공",
            "융합전공",
            "특화전공",
            "마이크로전공",
            "휴학",
            "복학",
            "전과",
            "계절학기",
            "실기고사",
        )
        if w in text
    ]
    # Calendar rows added to the corpus can otherwise displace the guide's fee and admissions evidence.
    # These are topic matches, not hard filters or stored answers.
    if re.search(r"기숙사|생활관|입사비", text):
        topics.append("기숙사|생활관|입사비")
    if "원서접수" in text:
        topics.append("원서접수")
    procedure = "신청" in text and bool(re.search(r"어디|어떻게|방법|절차", text))
    if procedure and "수강신청" in text:
        topics.append("수강신청")
    facets = []
    if procedure:
        facets.append("신청[[:space:]]*(방법|절차)|홈페이지|인트라넷|학부생서비스")
    if re.search(r"입사비|생활관비|기숙사비|관비", text):
        facets.append("입사비|생활관비|기숙사비|관비")
    if re.search(r"언제|기간|시기|몇학년|자격|조건", text):
        facets.append(r"(?<!수강)신청[[:space:]]*(기간|자격)|신청학과")
    if re.search(r"필수|의무|꼭|반드시", text):
        facets.append("의무|필수")
    if re.search(r"학점|이수", text):
        facets.append("이수학점")
    if re.search(r"포기|취소", text):
        facets.append("포기|취소")
    general = (
        ("졸업요건" in text or "졸업조건" in text)
        and not topics
        and not re.search(r"논문|인증|시험|봉사|증명|신청|장학", text)
    )
    return {
        "topic": "|".join(topics) or "a^",
        "facet": "|".join(facets) or "a^",
        "generalGraduation": general,
        "asksLocation": bool(re.search(r"어디|장소|위치|주소", text))
        and (not procedure or bool(re.search(r"장소|위치|주소|건물|방문", text))),
    }


def calendar_query(question):
    text = re.sub(r"\s+", "", question or "")
    topic = "a^"
    if re.search(r"언제|기간|일정|날짜|며칠|몇월|부터|까지", text):
        if re.search(r"성적조회|성적확인|성적열람|성적발표|성적나오|성적정정", text) or (
            "성적" in text and "이의신청" in text
        ):
            topic = "성적[[:space:]]*조회|이의신청|정정기간"
        elif "성적입력" in text:
            topic = "성적[[:space:]]*입력"
        elif re.search(r"기말고사|기말시험", text):
            topic = "기말[[:space:]]*(고사|시험)"
        elif re.search(r"중간고사|중간시험", text):
            topic = "중간[[:space:]]*(고사|시험)"
    semester = re.search(r"([12])학기", text)
    return {
        "calendarQuestion": topic != "a^",
        "calendarTopic": topic,
        "calendarSemester": semester[1] + "[[:space:]]*학기" if semester else "a^",
    }


PHONE_STOP = set(
    "전화 전화번호 번호 연락처 실번호 내선 내선번호 직통 직통번호 알려줘 알려주세요 알려줄래 알려 줘 주세요 뭐야 뭐예요 뭐에요 뭔가요 무엇 어디 어디야 어디서 어딘지 어디예요 어딘가요 어딨어 위치 장소 건물 찾아가 찾아가려면 가려면 있는지 있는 어떻게 되나요 돼 있어 있나요 있어요 몇 층 몇층 좀 해당 문의 문의처 연결 교내 학교 우리 한신대 한신대학교 담당 담당자 부서 담당부서 곳".split()
)


def phone_query(question, departments):
    contact = bool(re.search(r"전화|연락처|번호|내선|직통|문의|담당|부서", question or ""))
    location = bool(re.search(r"어디|위치|장소|건물|몇\s*층|찾아가", question or ""))
    groups = []
    if contact or location:
        for word in re.split(r"[^가-힣ㄱ-ㅎㅏ-ㅣa-zA-Z0-9·()]+", question):
            term = normalize(word)
            for particle in (
                "에서",
                "으로",
                "이랑",
                "한테",
                "랑",
                "은",
                "는",
                "이",
                "가",
                "을",
                "를",
                "의",
                "도",
                "와",
                "로",
                "에",
            ):
                if term.endswith(particle) and len(term) - len(particle) >= 2:
                    term = term[: -len(particle)]
                    break
            if len(term) < 2 or term in PHONE_STOP or re.search(r"전화|연락처|번호|내선|직통", term):
                continue
            alts = [term] + {"장학금": ["장학"], "수강": ["수업"], "수강신청": ["수업"]}.get(term, [])
            for dept in departments.mentioned(word):
                for name in departments.names_of(dept):
                    alts.append(normalize(name))
                    if name.endswith("학") and len(name) > 2:
                        alts.append(normalize(name[:-1]))
            for suffix in ("학과", "과"):
                if term.endswith(suffix) and len(term) - len(suffix) >= 2:
                    alts.append(term[: -len(suffix)])
            alts = list(dict.fromkeys(alts))
            if not any(set(alts) <= set(g) for g in groups):
                groups.append(alts)
    return contact, location and not contact, groups
