import re


def phone_answer(answer):
    output, block, bullet = [], [], ""

    def inline(line):
        if "|" not in line and re.match(r"^\s*(?:[-*•]\s*)?(?:전화번호|실번호)\s*:", line):
            return line
        line = re.sub(r"(?<=\S)\s*[,/]?\s*(?:소속|업무명)\s*:\s*", " ", line)
        m = re.search(r"\s*,?\s*전화번호\s*:\s*([^,\s]+)\s*(?:[,|]\s*실번호\s*:\s*([^,\s]+))?\s*$", line)
        if m and m.start() != 0:
            line = line[: m.start()] + (
                f" 전화번호는 {m[1]}이고, 실번호는 {m[2]}입니다." if m[2] else f" 전화번호는 {m[1]}입니다."
            )
        return re.sub(r"\s*\|\s*", ", ", line) if re.search(r"\d{2,3}-\d{3,4}-\d{4}|실번호", line) else line

    def flush():
        if not block:
            return
        rows, row = [], {"org": None, "duty": None, "numbers": []}
        for line in block:
            for part in re.split(r"\s*\|\s*", line.strip()):
                m = re.fullmatch(r"(소속|업무명|전화번호|실번호)\s*:\s*(.*)", part.strip())
                if not m or not m[2].strip():
                    continue
                label, value = m[1], m[2].strip()
                if (label == "소속" and any((row["org"], row["duty"], row["numbers"]))) or (
                    label == "업무명" and (row["duty"] or row["numbers"])
                ):
                    rows.append(row)
                    row = {"org": row["org"] if label == "업무명" else None, "duty": None, "numbers": []}
                if label == "소속":
                    row["org"] = value
                elif label == "업무명":
                    row["duty"] = value
                elif label == "전화번호":
                    row["numbers"].append([value, None])
                elif row["numbers"] and row["numbers"][-1][1] is None:
                    row["numbers"][-1][1] = value
                else:
                    row["numbers"].append([None, value])
        rows.append(row)
        block.clear()
        for row in rows:
            subject = " ".join(x for x in (row["org"], row["duty"]) if x)
            pairs = row["numbers"]
            if not pairs:
                if subject:
                    output.append(inline(bullet + subject))
            elif len(pairs) == 1:
                p, room = pairs[0]
                sentence = (
                    f"전화번호는 {p}이고, 실번호는 {room}입니다."
                    if p and room
                    else f"전화번호는 {p}입니다."
                    if p
                    else f"실번호는 {room}입니다."
                )
                output.append(inline(bullet + (subject + " " if subject else "") + sentence))
            else:
                output.append(inline(bullet + (subject + " " if subject else "") + "번호는 다음과 같습니다."))
                for p, room in pairs:
                    output.append(
                        "- "
                        + (
                            f"전화번호 {p}, 실번호 {room}"
                            if p and room
                            else f"전화번호 {p}"
                            if p
                            else f"실번호 {room}"
                        )
                    )

    for line in answer.split("\n"):
        m = re.fullmatch(r"(\s*(?:[-*•]\s*)?)((?:소속|업무명|전화번호|실번호)\s*:.*)", line)
        if m and (block or re.match(r"(?:소속|업무명)\s*:", m[2])):
            if not block:
                bullet = m[1].strip() + " " if m[1].strip() else ""
            block.append(m[2])
        else:
            flush()
            output.append(inline(line))
    flush()
    return "\n".join(output)
