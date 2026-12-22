"""공개 수집 필드와 본문의 명시적 활동 장소·진행 방식만 정규화한다."""

import re

from src.core.services.refinement.value_normalization import REGION_CODES, normalize_regions

_PLACE = re.compile(
    r"(?<!\w)("
    + "|".join(map(re.escape, sorted([*REGION_CODES, "수도권"], key=len, reverse=True)))
    + r")(?:전체)?(?!\w)"
)
_VENUE = re.compile(
    r"(?:전체)?(?:(?:활동|진행|수업|교육|강의|학습|행사|근무|모임|개최)(?:지역|장소)|근무지|장소)"
)
_FORMAT = re.compile(
    r"(?:전체)?(?:활동|진행|수업|교육|강의|학습|근무|운영|참여|세미나진행)(?:방식|형태|방법)"
)
_WHOLE = re.compile(
    r"(?:전체\s*|모든\s*)?(?:활동|교육|강의|수업|근무|과정)(?:은|는|을|를)?\s*(?:100%|전면|모두)\s*(.+)"
)
_PHASE = re.compile(r"신청|접수|서류|면접|예선|본선|결선|시상|심사|설명회|오리엔테이션")
_UNCERTAIN = re.compile(r"미정|협의|필요\s*시|추후|제외|이외|불가|아님|아닌|변동|미확정")


def _mode(value: str) -> str | None:
    if re.search(r"선택|택\s*1|또는|예정|온라인몰|온라인\s*판매|중심|주로", value):
        return None
    if re.search(r"온\s*[·ㆍ/+\-]?\s*오프라인|하이브리드|혼합형", value):
        return "HYBRID"
    online = re.search(r"온라인|비대면|재택|화상|zoom", value, re.I)
    offline = re.search(r"오프라인|(?<!비)대면", value)
    if online and offline:
        return "HYBRID" if re.search(r"병행|혼합|격주|교차|[+&]", value) else None
    return "ONLINE" if online else "OFFLINE" if offline else None


def _places(value: str) -> list[str]:
    if _UNCERTAIN.search(value) or _PHASE.search(value):
        return []
    if re.search(r"전국|지역\s*제한\s*없|지역\s*무관", value):
        return ["NATIONWIDE"]
    return normalize_regions(_PLACE.findall(value))


def activity_fields(content: dict) -> dict:
    """같은 입력을 신규 수집과 기존 공고 보충에 쓴다. 상충하는 장소나 방식은 비워 둔다."""
    locations = []
    modes = set()
    for fact in content.get("facts") or []:
        if fact.get("key") in ("location", "regions", "region"):
            locations.append(_places(fact["value"]))
    for line in (content.get("description") or "").splitlines():
        clean = re.sub(r"^[\W_ㆍ]+", "", line)
        whole = _WHOLE.fullmatch(clean)
        parts = re.split(r"[:：]", clean, maxsplit=1)
        if whole:
            value = whole[1]
            venue = False
        elif len(parts) == 2:
            key = re.sub(r"\s+", "", parts[0])
            venue = bool(_VENUE.fullmatch(key))
            if not venue and not _FORMAT.fullmatch(key):
                continue
            value = parts[1]
        else:
            continue
        if _PHASE.search(value) or _UNCERTAIN.search(value):
            continue
        mode = _mode(value)
        if mode:
            modes.add(mode)
        if venue or mode == "OFFLINE":
            locations.append(_places(value))
    result: dict = {}
    if len(modes) == 1:
        result["activity_mode"] = next(iter(modes))
    specific = [codes for codes in locations if codes and "NATIONWIDE" not in codes]
    if specific:
        if all(set(codes) == set(specific[0]) for codes in specific):
            result["activity_regions"] = specific[0]
    elif ["NATIONWIDE"] in locations:
        result["activity_regions"] = ["NATIONWIDE"]
    return result
