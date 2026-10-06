from dataclasses import dataclass, replace
from collections import Counter
from datetime import date
import re
import tiktoken
from hsu_guide.ingestion.pdf import Page


@dataclass
class Unit:
    text: str
    heading: str | None
    start: int
    end: int
    boundary: bool = False


@dataclass
class Draft:
    content: str
    heading: str | None
    page_start: int
    page_end: int
    chunk_index: int
    token_count: int
    metadata: dict


def section(text):
    return bool(re.fullmatch(r"\d{1,2}\.\s*(?![\s\d])\S.*", text)) and not text.endswith(">")


def subheading(text):
    return bool(re.match(r"^(?:\d{1,2}\)|[가나다라마바사아자차카타파하][.)]|\(\d{1,2}\)).*$", text))


def heading(text):
    if re.fullmatch(r"제\s*\d+\s*(?:장|절|관|조)(?:\s*의\s*\d+)?(?:\s*\([^)]*\))?(?:\s+.*)?", text):
        return True
    if re.fullmatch(r"\(\s*별표\s*\d+(?:\s*-\s*\d+)*\s*\)\s*\S.*", text):
        return len(text) <= 80
    return (
        len(text) <= 40
        and not re.search(r"[.!。！:]$", text)
        and bool(
            re.fullmatch(
                r"(?:\d{1,2}[.)]|\d{1,2}(?:\.\d+)+|[가나다라마바사아자차카타파하][.)]|\(\d{1,2}\))\s*(?!\d)\S.*",
                text,
            )
        )
    )


def units(pages):
    result, active, root = [], None, None
    for page in pages:
        paragraph = []

        def flush():
            if paragraph:
                result.append(Unit("\n".join(paragraph), active, page.number, page.number))
                paragraph.clear()

        for text in page.text.split("\n"):
            text = text.strip()
            if not text:
                flush()
            elif heading(text):
                flush()
                if section(text):
                    root, active = text, text
                elif root and (subheading(text) or text.endswith(">")):
                    if result and result[-1].boundary and result[-1].text == root:
                        result.pop()
                    active = root + " > " + text
                else:
                    root, active = None, text
                result.append(Unit(active, active, page.number, page.number, True))
            else:
                paragraph.append(text)
        flush()
    return result


class Chunker:
    def __init__(self, settings):
        self.settings = settings
        self.encoding = tiktoken.get_encoding("cl100k_base")

    def count(self, text):
        return len(self.encoding.encode(text, disallowed_special=()))

    def prefix(self, text, budget, suffix=False):
        low, high, best = 0, len(text), ""
        while low <= high:
            n = (low + high) // 2
            value = text[len(text) - n :] if suffix else text[:n]
            if self.count(value) <= budget:
                best, low = value, n + 1
            else:
                high = n - 1
        return best

    def split(self, unit, budget):
        if self.count(unit.text) <= budget:
            return [unit]
        result, current = [], ""
        sentences = re.split(r"(?<=[.!?。！？])\s+", unit.text)
        for sentence in sentences:
            candidate = current + " " + sentence if current else sentence
            if self.count(candidate) <= budget:
                current = candidate
                continue
            if current:
                result.append(current)
                current = ""
            while self.count(sentence) > budget:
                part = self.prefix(sentence, budget)
                if not part:
                    raise ValueError("Heading leaves no content budget")
                result.append(part)
                sentence = sentence[len(part) :]
            current = sentence
        if current:
            result.append(current)
        return [replace(unit, text=t, boundary=unit.boundary and i == 0) for i, t in enumerate(result)]

    def render(self, parts):
        first = parts[0]
        body = "\n\n".join(p.text for p in parts)
        if (
            not first.boundary
            and first.heading
            and self.count(first.heading + "\n\n") < self.settings.max_tokens
        ):
            return first.heading + "\n\n" + body
        return body

    def suffix(self, previous, budget):
        selected, text = [], ""
        for unit in reversed([p for p in previous if not p.boundary]):
            candidate = unit.text + "\n\n" + text if text else unit.text
            if self.count(candidate) <= budget:
                selected.insert(0, unit)
                text = candidate
                continue
            if selected:
                break
            sentences = re.split(r"(?<=[.!?。！？])\s+", unit.text)
            best = ""
            if len(sentences) > 1:
                for s in reversed(sentences):
                    candidate = s + " " + best if best else s
                    if self.count(candidate) > budget:
                        break
                    best = candidate
            if not best:
                best = self.prefix(unit.text, budget, suffix=True)
            if best.strip():
                selected.append(replace(unit, text=best, boundary=False))
            break
        return selected

    def draft(self, content, title, start, end, metadata, algorithm=None):
        tokens = self.count(content)
        if tokens > self.settings.max_tokens:
            raise ValueError("Chunk token limit exceeded")
        data = metadata.copy()
        data["algorithmVersion"] = algorithm or self.settings.algorithm_version
        return Draft(content, title, start, end, 0, tokens, data)

    def paragraphs(self, pages, metadata):
        expanded, result, current = [], [], []
        for unit in units(pages):
            budget = self.settings.max_tokens
            if not unit.boundary and unit.heading and self.count(unit.heading + "\n\n") < budget:
                budget -= self.count(unit.heading + "\n\n")
            while True:
                split = self.split(unit, budget)
                if unit.boundary and len(split) > 1:
                    split = [replace(p, boundary=True) for p in split]
                if all(self.count(self.render([p])) <= self.settings.max_tokens for p in split):
                    break
                budget -= 1
                if budget < 1:
                    raise ValueError("Heading leaves no content budget")
            expanded.extend(split)

        def emit(parts):
            result.append(
                self.draft(
                    self.render(parts),
                    parts[0].heading,
                    min(p.start for p in parts),
                    max(p.end for p in parts),
                    metadata,
                )
            )

        for unit in expanded:
            if unit.boundary and current:
                emit(current)
                current = []
            if not current or self.count(self.render(current + [unit])) <= self.settings.max_tokens:
                current.append(unit)
            else:
                emit(current)
                overlap = []
                if not unit.boundary and current[0].heading == unit.heading:
                    for budget in range(self.settings.overlap_tokens, 0, -1):
                        overlap = self.suffix(current, budget)
                        if overlap and self.count(self.render(overlap + [unit])) <= self.settings.max_tokens:
                            break
                        overlap = []
                current = overlap + [unit]
        if current:
            emit(current)
        self.scopes(result, metadata)
        return result

    def scopes(self, chunks, metadata):
        def start_year(c):
            m = re.search(r"(?<!\d)((?:19|20|21)\d{2})\s*학번\s*부터\s*적용", c.heading or "")
            return int(m[1]) if m else None

        starts = sorted(set(start_year(c) for c in chunks if start_year(c) is not None))
        for c in chunks:
            start = start_year(c)
            if start is not None:
                low = max(start, metadata.get("admissionYearFrom") or start)
                nexts = [y for y in starts if y > start]
                uppers = ([nexts[0] - 1] if nexts else []) + (
                    [metadata["admissionYearTo"]] if metadata.get("admissionYearTo") else []
                )
                high = min(uppers) if uppers else None
                if high is None or high >= low:
                    c.metadata.update(admissionYearFrom=low, admissionYearTo=high)
            if (
                metadata.get("sourceUrl") != "https://www.hs.ac.kr/bbs/kor/24/153131/artclView.do"
                or metadata.get("academicYear") != 2026
            ):
                continue
            title = c.heading or ""
            common = (
                38 <= c.page_start
                and c.page_end <= 41
                or c.page_start == c.page_end == 37
                and title.startswith(("2. 성적 평가", "1) 성적평가", "2) 예외 적용", "3. 복수전공"))
            )
            low, high = (None, None) if common else (2026, 2026)
            if (
                not common
                and 16 <= c.page_start
                and c.page_end <= 17
                and "2025학년도 신입생부터" in c.content
                and "2026학번 신입생 입학" not in c.content
            ):
                low, high = 2025, None
            c.metadata.update(admissionYearFrom=low, admissionYearTo=high)
            if (
                36 <= c.page_start <= 41
                and c.content.strip() == title.strip()
                and re.match(r"^\d{1,2}\. ", title)
                and " > " not in title
            ):
                c.metadata.update(searchable=False, contextVersion="reviewed-guide-v1")

    def calendar(self, pages, metadata):
        if not pages or "학사일정" not in pages[0].text:
            return None
        year_match = re.search(r"^\s*[◀<]?\s*((?:19|20|21)\d{2})\s*년\s*[▶>]?\s*$", pages[0].text, re.M)
        if not year_match:
            return None
        year = int(year_match[1])
        if metadata.get("academicYear") not in (None, year):
            return None
        date_pattern = re.compile(
            r"^(\d{2})-(\d{2})\s*(?:\([^)]*\))?(?:\s*[~∼～]\s*(\d{2})-(\d{2})\s*(?:\([^)]*\))?)?$"
        )
        events, current, done = [], None, False

        def finish():
            if current:
                if not current["title"]:
                    raise ValueError("Missing calendar event title")
                events.append(current.copy())

        try:
            for p in pages:
                for raw in p.text.split("\n"):
                    text = raw.strip()
                    if not text:
                        continue
                    if text.startswith(("개인정보처리방침", "Copyright")):
                        finish()
                        current = None
                        done = True
                        break
                    m = date_pattern.fullmatch(text)
                    if m or re.fullmatch(r"(?:[1-9]|1[0-2])월", text):
                        finish()
                        current = None
                        if m:
                            start = date(year, int(m[1]), int(m[2]))
                            end = date(year, int(m[3]), int(m[4])) if m[3] else start
                            if end < start:
                                end = end.replace(year=year + 1)
                            current = dict(
                                start=start, end=end, title="", page_start=p.number, page_end=p.number
                            )
                    elif current:
                        current["title"] += (" " if current["title"] else "") + text
                        current["page_end"] = p.number
                if done:
                    break
            finish()
            if len(events) < 2:
                return None
            result, semester = [], None
            metadata = metadata | {"academicYear": year}
            for event in events:
                m = re.search(r"([12])\s*학기\s*(?:개강|수업시작)", event["title"])
                if m:
                    semester = int(m[1])
                title = (
                    f"{year}년 학사일정 > "
                    + (f"{semester}학기 > " if semester else "")
                    + f"{event['start'].month}월 > {event['title']}"
                )
                content = (
                    title
                    + f"\n일정: {event['title']}\n기간: {event['start']}"
                    + (f" ~ {event['end']}" if event["end"] != event["start"] else "")
                )
                result.append(
                    self.draft(
                        content,
                        title,
                        event["page_start"],
                        event["page_end"],
                        metadata,
                        "academic-calendar-event-v1",
                    )
                )
            return result
        except ValueError:
            return None

    def phone(self, pages, metadata):
        if metadata.get("documentType") != "PHONE_DIRECTORY":
            return None
        phone = re.compile(r"(?<![\d-])0\d{1,2}-\d{3,4}-\d{4}(?![\d-])")
        labels, lines, before, after = None, [], {}, {}

        def header(text):
            tokens = text.split(" ")
            return (
                not phone.search(text)
                and "전화번호" in text
                and len(tokens) >= 4
                and all(len(t) <= 6 and re.fullmatch(r"[가-힣]+", t) for t in tokens)
            )

        def append(mapping, page, text):
            mapping.setdefault(page, []).append(text)

        for p in pages:
            for text in p.text.split("\n"):
                text = " ".join(text.split())
                if not text:
                    continue
                if labels is None:
                    tokens = text.split(" ")
                    if header(text) and len(tokens) == 4 and "전화" in tokens[2]:
                        labels = tokens
                    else:
                        append(before, p.number, text)
                elif not header(text):
                    lines.append((text, p.number))
        if labels is None:
            return None

        def furniture(text):
            return bool(re.search(re.escape(labels[2]) + r"\s*:", text))

        delimited, current = [], []
        for line in lines:
            current.append(line)
            if phone.search(line[0]) or furniture(line[0]):
                delimited.append(current)
                current = []
        if current:
            delimited.append(current)
        counts = Counter(seg[0][0].split(" ")[0] for seg in delimited)
        known = {k for k, v in counts.items() if v > 1} | {
            seg[0][0].split(" ")[0] for seg in delimited if phone.search(seg[0][0])
        }
        segments = []
        for seg in delimited:
            current = []
            for line in seg:
                is_known = line[0].split(" ")[0] in known
                if is_known and current:
                    segments.append(current)
                    current = []
                current.append((*line, is_known))
            if current:
                segments.append(current)
        rows, ended = [], False
        for seg in segments:
            if ended or any(furniture(line[0]) for line in seg):
                ended = True
                for text, page, _ in seg:
                    append(after, page, text)
            elif seg[0][2] or any(phone.search(line[0]) for line in seg):
                org = seg[0][0].split(" ")[0]
                duty = seg[0][0][len(org) :].strip()
                number, room = None, None
                for text, _, _ in seg[1:]:
                    if number is not None:
                        break
                    m = phone.search(text)
                    if m:
                        duty += text[: m.start()]
                        number = m[0]
                        room = text[m.end() :].strip()
                    else:
                        duty += text
                if number is None:
                    m = phone.search(duty)
                    if m:
                        number = m[0]
                        room = duty[m.end() :].strip()
                        duty = duty[: m.start()]
                duty = duty.strip()
                if number is None:
                    parts = duty.rsplit(" ", 1)
                    if len(parts) == 2 and re.fullmatch(r"\d+(?:-\d+)*", parts[1]):
                        duty, room = parts
                rows.append(
                    dict(
                        org=org,
                        duty=duty or None,
                        phone=number,
                        room=room or None,
                        start=seg[0][1],
                        end=seg[-1][1],
                    )
                )
            elif rows:
                row = rows[-1]
                row["duty"] = (row["duty"] or "") + "".join(line[0] for line in seg)
                row["end"] = seg[-1][1]
            else:
                for text, page, _ in seg:
                    append(before, page, text)
        if not rows:
            return None
        result = self.paragraphs(
            [Page(p.number, "\n".join(before.get(p.number, []))) for p in pages], metadata
        )
        groups = []
        for row in rows:
            if groups and (groups[-1][0]["org"], groups[-1][0]["duty"]) == (row["org"], row["duty"]):
                groups[-1].append(row)
            else:
                groups.append([row])
        for group in groups:
            first = group[0]
            title = first["org"] + (" > " + first["duty"] if first["duty"] else "")
            root = (
                labels[0]
                + ": "
                + first["org"]
                + ("\n" + labels[1] + ": " + first["duty"] if first["duty"] else "")
            )

            def render(parts):
                text = root
                for row in parts:
                    fields = []
                    if row["phone"]:
                        fields.append(labels[2] + ": " + row["phone"])
                    if row["room"]:
                        fields.append(labels[3] + ": " + row["room"])
                    if fields:
                        text += "\n" + ("- " if len(parts) > 1 else "") + " | ".join(fields)
                return text

            current = []
            for row in group:
                if current and self.count(render(current + [row])) > self.settings.max_tokens:
                    result.append(
                        self.draft(
                            render(current),
                            title,
                            min(r["start"] for r in current),
                            max(r["end"] for r in current),
                            metadata,
                            "phone-directory-row-v1",
                        )
                    )
                    current = []
                current.append(row)
            result.append(
                self.draft(
                    render(current),
                    title,
                    min(r["start"] for r in current),
                    max(r["end"] for r in current),
                    metadata,
                    "phone-directory-row-v1",
                )
            )
        result += self.paragraphs(
            [Page(p.number, "\n".join(after.get(p.number, []))) for p in pages], metadata
        )
        return result

    def chunk(self, pages, metadata):
        if any(p.number != i + 1 for i, p in enumerate(pages)):
            raise ValueError("Page numbers must be consecutive from 1")
        data = (
            metadata.model_dump(mode="json", by_alias=True) if hasattr(metadata, "model_dump") else metadata
        )
        result = self.phone(pages, data)
        if result is None:
            result = self.calendar(pages, data)
        if result is None:
            result = self.paragraphs(pages, data)
        for i, c in enumerate(result):
            c.chunk_index = i
        return result
