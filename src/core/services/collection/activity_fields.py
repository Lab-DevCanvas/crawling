"""공개 수집 필드와 본문의 활동 장소·진행 문맥에서 확인한 참여 방식만 정규화한다."""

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


_REMOTE = r"온라인|비\s*대면|재택|화상(?:회의|수업|강의)?|zoom|구글\s*미트|google\s*meet|원격(?:근무|수업|교육)"
_LOCAL = r"오프라인|(?<!비)대면|현장(?:\s*참석|\s*참여|\s*실습)|출근\s*필수"
_BOTH = r"온\s*[·ㆍ/+\-]?\s*오프라인|하이브리드|혼합형"
_ACTIVITY = r"활동|교육|수업|강의|근무|멘토링|모임|세미나|워크숍|실습|회의|프로그램"
_STATEMENT = re.compile(
    rf"(?<!\w)(?:(?:{_ACTIVITY})(?:은|는|을|를|이|가)?\s*(?:전부|모두|전면|100%)?\s*)?"
    rf"(?:{_BOTH}|{_REMOTE}|{_LOCAL})(?:\s*\([^)]{{1,30}}\))?\s*"
    rf"(?:(?:으로|로|에서)\s*(?:진행|운영|실시|참여|개최|근무)|"
    rf"(?:{_ACTIVITY})(?:을|를|이|가)?\s*(?:진행|운영|실시|필수|개최|참석|참여)|"
    rf"(?:{_ACTIVITY})\s*[.!]?$|진행|운영|실시|병행)",
    re.I,
)
_SKIP = re.compile(
    r"선택|택\s*1|또는|예정|온라인몰|온라인\s*판매|중심|주로|가능|희망|우대|선호|선착순|취소|없음|않|아니|필요시|변경|지원|전형|선발|사전|결제|투표|제출|등록|모집|발대식|해단식|수료식|예시"
)
_ROOM = re.compile(r"강의실|교육장|회의실|세미나실|강당|실습실|공연장|[0-9]+(?:층|호실)")


def _mode(value: str) -> str | None:
    if _SKIP.search(value):
        return None
    if re.search(_BOTH, value):
        return "HYBRID"
    online = re.search(_REMOTE, value, re.I)
    offline = re.search(_LOCAL, re.sub(r"비\s*대면", "", value))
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
            if fact.get("label") in ("근무지", "활동지역") and re.fullmatch(
                rf"(?:{_REMOTE}|{_LOCAL}|{_BOTH}|재택근무)", fact["value"].strip(), re.I
            ):
                modes.add(_mode(fact["value"]))
    physical = False
    for line in (content.get("description") or "").splitlines():
        clean = re.sub(r"^[\W_ㆍ]+", "", line)
        whole = _WHOLE.fullmatch(clean)
        parts = re.split(r"[:：]", clean, maxsplit=1)
        key = re.sub(r"\s+", "", parts[0]) if len(parts) == 2 else ""
        statement = False
        if whole:
            value = whole[1]
            venue = False
        elif _VENUE.fullmatch(key) or _FORMAT.fullmatch(key):
            venue = bool(_VENUE.fullmatch(key))
            value = parts[1]
        elif not _PHASE.search(clean) and _STATEMENT.search(clean):
            statement = True
            value = clean
            venue = False
        else:
            continue
        if _PHASE.search(value) or _UNCERTAIN.search(value):
            continue
        mode = _mode(value)
        if (
            venue
            and key != "장소"
            and key.endswith("장소")
            and _ROOM.search(value)
            and not _SKIP.search(value)
            and not re.search(r"가상|메타버스|온라인|비\s*대면|원격|화상", value)
        ):
            physical = True
        if mode:
            modes.add(mode)
        if venue or (not statement and mode == "OFFLINE"):
            locations.append(_places(value))
    result: dict = {}
    if physical and not modes:
        modes.add("OFFLINE")
    if len(modes) == 1:
        result["activity_mode"] = next(iter(modes))
    specific = [codes for codes in locations if codes and "NATIONWIDE" not in codes]
    if specific:
        if all(set(codes) == set(specific[0]) for codes in specific):
            result["activity_regions"] = specific[0]
    elif ["NATIONWIDE"] in locations:
        result["activity_regions"] = ["NATIONWIDE"]
    return result
