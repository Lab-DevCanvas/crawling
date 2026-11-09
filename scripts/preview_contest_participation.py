"""공개 목록 또는 재구성한 raw JSON 표본에서 참가 장소·방식의 명시 근거만 읽는 오프라인 실험.

실행: python -m scripts.preview_contest_participation <목록 JSON> [...]
추출·집계는 이 모듈 안에서만 수행하며 원장이나 사용자 점수에 쓰지 않는다.
"""

import argparse
import json
import re
from pathlib import Path

from scripts.console import force_utf8_output

STAGE = r"전\s*과정|예선|본선|결선|행사|대회|교육|활동"
VENUE = re.compile(rf"(?P<stage>{STAGE})?\s*장소\s*[:：]\s*(?P<value>.+)")
MODE = re.compile(
    rf"(?P<stage>{STAGE})(?:을|를|은|는)?\s*(?:진행\s*방식\s*)?[:：]?\s*"
    r"(?P<mode>온라인|오프라인|비대면|대면)(?:으로|로)?\s*(?:진행|개최)"
)
STOP = re.compile(
    r"접수|문의|우편|제출처|주최|사무국|거주|추후|미정|예정지|선택|취소|하지\s*않|불가"
)


# 참가자의 행동과 방식이 함께 명시된 경우만 채택한다. 결과 발표·작품 심사·홍보물은 제외한다.
ATTENDANCE = (
    (r"(?P<stage>본선|결선|예선)\s*[-:：·]?\s*현장\s*(?:발표|경연)", "오프라인"),
    (r"현장\s*(?P<stage>예선|본선|결선|경연)", "오프라인"),
    (r"(?P<stage>경연)\s*현장에서\s*(?:조리|발표|연주)", "오프라인"),
    (r"(?P<stage>(?:본선|예선|결선)\s*(?:OT|발표(?: 및 심사)?))\s*\(오프라인\)", "오프라인"),
    (r"(?P<stage>전 일정)\s*참석", "오프라인"),
    (r"오프라인\s*(?P<stage>해커톤)", "오프라인"),
    (r"온라인\s*(?P<stage>(?:사전)?교육|멘토링)", "온라인"),
    (r"(?P<stage>온라인 발표)", "온라인"),
    (r"(?P<stage>최종 PT 심사)\s*\(오프라인 발표\)", "오프라인"),
    (r"(?P<stage>2차 대면심사)\s*\(모형 또는 시뮬레이션 발표\)", "오프라인"),
)
EXCLUDE_MODE = re.compile(
    r"상영|전시|관람|참관|결과\s*공지|제공|홍보|시상품|수상작|결과\s*발표|투표"
    r"|할 수 있|될 수 있|하지 않|생략|않습니다|아닙니다|없습니다"
)


def attendance(line: str, previous: str) -> list[dict[str, str]]:
    if STOP.search(line) or EXCLUDE_MODE.search(line):
        return []
    result = []
    for pattern, value in ATTENDANCE:
        if match := re.search(pattern, line):
            stage = match["stage"]
            if stage == "전 일정" and "오프라인 집중 프로그램" not in line:
                continue
            if stage == "온라인 발표" and not re.search(
                r"Zoom|줌|화상|온라인\s*발표\s*평가", line, re.I
            ):
                continue
            result.append(dict(kind="방식", stage=stage, value=value, quote=line))
    if (header := re.fullmatch(r"[■●\s]*(예선|본선|결선)(?: 및 시상)?", previous.strip())) and (
        mode := re.fullmatch(r"일시\s*[:：][^,]+,\s*(온라인|오프라인)", line)
    ):
        result.append(
            dict(kind="방식", stage=header[1], value=mode[1], quote=previous.strip() + "\n" + line)
        )
    return result


# 제목 아래 같은 단계 안에서만 행동과 전달 방식을 연결한다. 빈 줄이나 새 제목을 넘지 않는다.
SECTION = re.compile(
    r"^[■●□\[（(]*\s*(본선|예선|결선|교육|멘토링|설명회)(?:\s+(?:심사|평가|프로그램))?\s*[)）\]]*$"
)
ACTIONS = (
    ("강의", r"(?:강의|교육).{0,32}(?:필수.{0,4}(?:수료|이수|수강)|이수.{0,16}필수)"),
    ("멘토링", r"멘토링"),
    ("설명회", r"설명회|조 추첨"),
    ("평가", r"(?:참가팀|진출팀).{0,25}(?:현장평가|현장 평가)"),
    ("발표", r"(?:참가팀|진출팀|참가자).{0,20}(?:발표|경연)"),
)
DELIVERY = re.compile(r"온라인|오프라인|현장|화상|비대면")
CITY_SCHEDULE = re.compile(
    r"(?P<stage>본선|예선|결선)\s*(?P<action>참가팀 OT|대회|경연|발표)\s*[:：]"
    r"[^/]*\d[^/]*/\s*(?:서울|부산|대전|대구|인천|광주|울산|세종)(?:시)?\s*$"
)


def contextual_modes(lines: list[str]) -> list[dict[str, str]]:
    facts = []
    header = ""
    paragraph: list[str] = []
    for raw in lines:
        line = raw.strip()
        if SECTION.fullmatch(line):
            header, paragraph = line, []
            continue
        if not line or line.startswith(("■", "●", "□", "[")):
            header, paragraph = "", []
        if (
            not line
            or STOP.search(line)
            or EXCLUDE_MODE.search(line)
            or re.search(r"심사위원|선택사항|선택 참여|권장|대신|예시|관계자|경품|당첨", line)
        ):
            paragraph = []
            continue
        candidate = line
        # 방식만 적힌 줄은 단계 제목과 직전 행동 문장이 모두 있을 때만 결합한다.
        if (
            header
            and paragraph
            and re.fullmatch(r"(?:진행 방식|방식)\s*[:：]\s*(온라인|오프라인|화상|비대면)", line)
        ):
            candidate = paragraph[-1] + "\n" + line
        paragraph.append(line)
        if match := CITY_SCHEDULE.search(line):
            facts.append(
                dict(
                    kind="방식",
                    stage=match["stage"],
                    action=match["action"],
                    value="오프라인",
                    quote=line,
                )
            )
            continue
        for action, pattern in ACTIONS:
            if not re.search(pattern, candidate):
                continue
            modes = {
                ("오프라인" if m in {"오프라인", "현장"} else "온라인")
                for m in DELIVERY.findall(candidate)
            }
            if len(modes) != 1:
                continue
            stage_match = re.search(r"예선|본선|결선", header or candidate.split(":", 1)[0])
            stage = stage_match[0] if stage_match else action
            facts.append(
                dict(
                    kind="방식",
                    stage=stage,
                    action=action,
                    value=modes.pop(),
                    quote=(header + "\n" if header else "") + candidate,
                )
            )
            break
    return facts


# 독립된 문단은 단계명이 일치할 때만 결합한다. 이름 없는 장소는 바로 앞의 행사 제목만 상속한다.
PAIR_STAGE = r"예선|본선|결선|경연|대회|교육|포럼|시상식"
PAIR_VENUE = re.compile(
    rf"^[^가-힣a-zA-Z0-9]*(?P<stage>{PAIR_STAGE})?\s*장소\s*[:：]\s*(?P<place>.+)$"
)
PAIR_ACTION = re.compile(
    r"필수\s*(?:참여|참석)|(?:참가팀|진출팀).{0,20}(?:항공료|숙박|발표\s*진행)|"
    r"참가자별로.{0,45}발표\s*진행|불참.{0,15}수상.{0,6}취소|현장에서.{0,10}(?:경연|조리|발표)"
)


def stage_pairs(lines: list[str]) -> list[dict[str, str]]:
    venues: dict[str, list[str]] = {}
    actions: dict[str, list[str]] = {}
    section = ""
    heading_quote = ""
    for raw in lines:
        line = raw.strip()
        heading = re.fullmatch(
            rf"[^가-힣]*({PAIR_STAGE})(?:\s*(?:개최|진행 방식|일정|안내))?\s*[:：]?", line
        )
        if heading:
            section, heading_quote = heading[1], line
            continue
        if not line or re.match(r"^(?:[■●□]|\d+[.)])", line):
            section = heading_quote = ""
        venue = PAIR_VENUE.fullmatch(line)
        if venue:
            stage = venue["stage"] or section
            place = venue["place"]
            if stage and not re.search(
                r"온라인|오프라인|비대면|화상|추후|미정|미확정|접수|https?://|줌|zoom", place, re.I
            ):
                venues.setdefault(stage, []).append(
                    line if venue["stage"] else heading_quote + "\n" + line
                )
            continue
        if not PAIR_ACTION.search(line) or re.search(
            r"선택사항|희망자|선택 참여|권장|심사위원|참석하지 않아도", line
        ):
            continue
        stages = set(re.findall(PAIR_STAGE, line))
        if not stages and section:
            stages.add(section)
        if len(stages) == 1:
            stage = stages.pop()
            actions.setdefault(stage, []).append(
                line if stage in line else heading_quote + "\n" + line
            )
    return [
        dict(
            kind="방식",
            stage=stage,
            value="오프라인",
            action=actions[stage][0],
            venue_quote=quotes[0],
            action_quote=actions[stage][0],
            quote=quotes[0] + " / " + actions[stage][0],
        )
        for stage, quotes in venues.items()
        if stage in actions
    ]


def evidence(body: str) -> list[dict[str, str]]:
    """단계와 근거를 보존한다. 장소명만으로 행정구역이나 필수 방문을 추정하지 않는다."""
    result = []
    lines = body.splitlines()
    for i, raw in enumerate(lines):
        line = raw.strip().lstrip("■●▪•-* ").strip()
        result.extend(attendance(line, lines[i - 1] if i else ""))
        venue = VENUE.fullmatch(line)
        if venue and not STOP.search(line):
            stage = venue["stage"]
            if not stage:
                # 바로 앞의 단계 제목(또는 그 다음 일정 한 줄)만 상속한다.
                prior = lines[max(0, i - 2) : i]
                if prior and re.match(r"^\s*[-▪]?\s*(?:일시|일정)\s*[:：]", prior[-1]):
                    prior = prior[:-1]
                header = prior[-1].strip() if prior else ""
                m = re.fullmatch(
                    rf"[■📍\s]*(?P<s>{STAGE})(?:\s*(?:행사 안내|개요|일정 및 장소|운영))?", header
                )
                stage = m["s"] if m else None
            if stage:
                result.append(
                    dict(
                        kind="장소",
                        stage=stage,
                        value=venue["value"].split(", 그 외")[0],
                        quote=line,
                    )
                )
            if stage and re.search(r"[,，]\s*그 외 일정은 모두 온라인\s*$", line):
                result.append(dict(kind="방식", stage="그 외 일정", value="온라인", quote=line))
        for clause in re.split(r"[.!?;\n]", line):
            if STOP.search(clause.replace("결과물 제출", "")) or EXCLUDE_MODE.search(clause):
                continue
            for m in MODE.finditer(clause):
                result.append(
                    dict(kind="방식", stage=m["stage"], value=m["mode"], quote=clause.strip())
                )
    for fact in [*contextual_modes(lines), *stage_pairs(lines)]:
        if not any(
            item["kind"] == "방식"
            and item["quote"] == fact["quote"]
            and item["value"] == fact["value"]
            for item in result
        ):
            result.append(fact)
    return result


def main() -> None:
    force_utf8_output()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path)
    rows = {}
    for path in parser.parse_args().files:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(payload, list):
            for raw in payload:
                source = raw["source"]
                if source not in {"allcon", "linkareer"}:
                    raise ValueError(f"지원하지 않는 raw 출처: {source}")
                native = raw["contest_id" if source == "allcon" else "activity_id"]
                key = f"{source}:{native}"
                rows[key] = dict(
                    id=key, source=source, title=raw["title"], summary=raw.get("detail_text")
                )
            continue
        for row in payload["items"]:
            if row["category"] == "contest":
                rows[row["id"]] = row
    for row in rows.values():
        print(
            json.dumps(
                {
                    "id": row["id"],
                    "source": row["source"],
                    "title": row["title"],
                    "facts": evidence(row["summary"] or ""),
                },
                ensure_ascii=False,
            )
        )


if __name__ == "__main__":
    main()
