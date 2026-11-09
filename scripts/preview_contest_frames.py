"""공모전 단계별 장소·행동 구조화 실험. 운영 데이터에는 쓰지 않는다.

실행: python -m scripts.preview_contest_frames <공고 목록 API 응답 JSON>
출력: 원문에서 단계별로 분리한 행동·장소와 인용. 둘 중 하나만 있으면 방식을 보류한다.
"""

import argparse
import json
import re
from pathlib import Path

from scripts.console import force_utf8_output

STAGES = r"본선|예선|결선|포럼|교육|경연|시상식|전시|대회"
STAGE = re.compile(STAGES)
PLACE = re.compile(r"(?:장소\s*[:：]\s*|\d+월\s*\d+일\([^)]*\)\s*)(?P<place>.+)$")
ACTION = re.compile(
    r"연주\s*필수|필수\s*참여|참여해야|참가팀.{0,10}항공료|불참.{0,12}수상.{0,4}취소|"
    r"참가자별로.{0,60}발표진행|사업 구상을.{0,12}발표|팀당\s*\d+분|"
    r"공연해야|발표해야|참석해야"
)
SECTION = re.compile(r"^(?:[■●□]|\d+[.)]\s)")
EXCLUDED = re.compile(r"문의|접수처|제출처|주최|심사위원 회의|선택 참여|희망자|취소된 행사")


def frames(text: str) -> list[dict]:
    """보수적으로 공고 단위 대회와 본선을 구분한다. 미상 장소를 기관명으로 대체하지 않는다."""
    grouped: dict[str, dict] = {}
    section = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        explicit = STAGE.search(line)
        if SECTION.match(line):
            section = explicit[0] if explicit else ""
        stage = explicit[0] if explicit else section
        if EXCLUDED.search(line) or re.search(r"참여하지 않아도|필수 참여가 아니|참석 면제", line):
            continue
        loc = PLACE.search(line)
        action = ACTION.search(line)
        if not stage or not (loc or action):
            continue
        record = grouped.setdefault(stage, {"stage": stage, "venues": [], "actions": []})
        if loc and not re.search(r"추후|미정|온라인|비대면|화상|우편|https?://", loc["place"]):
            if re.search(r"장소\s*[:：]", line) or re.search(
                r"공원|회관|센터|체육관|강당|대학교", loc["place"]
            ):
                record["venues"].append({"value": loc["place"], "quote": line})
        if action:
            record["actions"].append({"value": action[0], "quote": line})
    for r in grouped.values():
        r["mode"] = "오프라인" if r["venues"] and r["actions"] else None
    return list(grouped.values())


def main() -> None:
    force_utf8_output()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    for item in json.loads(parser.parse_args().input.read_text(encoding="utf-8"))["items"]:
        print(
            json.dumps(
                {"id": item["id"], "frames": frames(item.get("summary") or "")}, ensure_ascii=False
            )
        )


if __name__ == "__main__":
    main()
