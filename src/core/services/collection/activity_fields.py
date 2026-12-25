"""공개 수집 필드와 본문의 활동 장소·진행 문맥에서 확인한 참여 방식만 정규화한다."""

import re
from dataclasses import dataclass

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


_POSTER_LABEL = re.compile(
    r"^(활동|진행|교육|수업|강의|모임|행사|개최|근무|운영)(방식|형태|장소)[:：|｜\-]?(.*)$"
)
_POSTER_TITLE = re.compile(
    r"(?:무료[·ㆍ]?)?(?:온라인라이브|(?:온[·ㆍ/]?오프라인)?하이브리드워크[숍샵]|"
    r"(?:온라인|오프라인|비대면|대면|온[·ㆍ/]?오프라인)(?:특강|워크[숍샵]|세미나|부트캠프))"
)
_POSTER_ADDRESS = re.compile(r"(?:로|길)\d+(?:-\d+)?.*(?:학원|센터|대학교|캠퍼스|교육관)")


def _poster_modes(lines: list[str]) -> set[str]:
    """표의 바로 다음 줄까지만 연결한다. 주소나 단독 온라인 표기는 근거가 아니다."""
    modes: set[str] = set()
    pending = ""
    for line in lines:
        compact = re.sub(r"\s+", "", line).strip("•●■◆▶[]【】-:：|｜")
        label = _POSTER_LABEL.fullmatch(compact)
        key, value = pending, compact
        pending = ""
        if label:
            key, value = label[1] + label[2], label[3]
            if not value:
                pending = key
                continue
        if not key and not _POSTER_TITLE.fullmatch(value):
            continue
        if (
            _PHASE.search(value)
            or _UNCERTAIN.search(value)
            or re.search(
                r"수료|검사|테스트|발표|전형|상담|채널|홍보|마케팅|플랫폼|콘텐츠|채용|결제|제작|경험|판매|직무|우대|선택|가능|예정|불참|미참여|행사장소|지원",
                value,
            )
        ):
            continue
        if key and not re.match(
            r"(?:100%|전면|모두)?(?:온라인|오프라인|비대면|대면|온[·ㆍ/]?오프라인|하이브리드|재택근무|화상회의|zoom|구글미트)",
            value,
            re.I,
        ):
            if (
                key.endswith("장소")
                and not _SKIP.search(value)
                and not re.search(r"온라인|비대면|가상|화상|원격|메타버스", value)
                and (_ROOM.search(value) or _POSTER_ADDRESS.search(value))
            ):
                modes.add("OFFLINE")
            continue
        mode = _mode(value)
        if mode:
            modes.add(mode)
    return modes


_SITE = re.compile(
    r"캠퍼스|대학교|연수원|교육원|교육센터|교육관|훈련원|학원|[가-힣0-9]{1,30}(?:로|길)\s*\d+"
)
_SITE_LABEL = re.compile(
    r"^(활동|교육|강의|수업|모임|개최|행사|근무|진행)\s*(장소|주소|장)(?:\s*[:：|｜]\s*|\s+)(.+)$"
)


def _venue_lines(lines: list[str]) -> list[str]:
    """주소와 표에서 다음 줄로 이어지는 장소를 같은 형식으로 읽는다."""
    result = []
    pending = ""
    for line in lines:
        clean = re.sub(r"^[\W_ㆍ]+", "", line).strip()
        match = _SITE_LABEL.fullmatch(clean)
        if match:
            result.append(f"{match[1]}장소: {match[3]}")
        elif (
            pending
            and not re.search(r"[:：]|홈페이지|문의|기관명|주최|지원|접수|신청", clean)
            and (_SITE.search(clean) or _ROOM.search(clean))
        ):
            result.append(f"{pending}: {clean}")
        else:
            result.append(line)
        key = re.sub(r"[\s:：|｜]", "", clean)
        pending = key if key.endswith("장소") and key != "장소" and _VENUE.fullmatch(key) else ""
    return result


def _fact_fields(facts: list[dict]) -> tuple[list[list[str]], set[str | None]]:
    """출처가 칸으로 나눠 준 장소와 활동 방식."""
    locations, modes = [], set()
    for fact in facts:
        if fact.get("key") not in ("location", "regions", "region"):
            continue
        locations.append(_places(fact["value"]))
        if fact.get("label") in ("근무지", "활동지역") and re.fullmatch(
            rf"(?:{_REMOTE}|{_LOCAL}|{_BOTH}|재택근무)", fact["value"].strip(), re.I
        ):
            modes.add(_mode(fact["value"]))
    return locations, modes


@dataclass(frozen=True)
class _VenueLine:
    """장소나 방식을 말하는 본문 한 줄."""

    value: str
    #: `장소:`처럼 앞에 붙은 이름. 없으면 비어 있다.
    key: str = ""
    names_venue: bool = False
    #: 이름표 없이 문장으로 말한 것. 방식만 믿고 장소로는 쓰지 않는다.
    is_statement: bool = False

    def is_physical(self) -> bool:
        """사람이 가야 하는 곳을 적었는가."""
        return bool(
            self.names_venue
            and self.key != "장소"
            and self.key.endswith("장소")
            and (_ROOM.search(self.value) or _SITE.search(self.value))
            and not _SKIP.search(self.value)
            and not _NOT_A_PLACE.search(self.value)
        )


#: 장소 칸에 적혔지만 가야 하는 곳이 아닌 것.
_NOT_A_PLACE = re.compile(
    r"가상|메타버스|온라인|비\s*대면|원격|화상|홈페이지|사이트|https?://|문의|주최|수강권|플랫폼"
)


def _read_line(line: str) -> _VenueLine | None:
    """한 줄을 읽는다. 장소나 방식을 말하지 않거나 확실하지 않으면 `None`이다."""
    clean = re.sub(r"^[\W_ㆍ]+", "", line)
    parts = re.split(r"[:：]", clean, maxsplit=1)
    key = re.sub(r"\s+", "", parts[0]) if len(parts) == 2 else ""
    if whole := _WHOLE.fullmatch(clean):
        found = _VenueLine(whole[1], key)
    elif _VENUE.fullmatch(key) or _FORMAT.fullmatch(key):
        found = _VenueLine(parts[1], key, names_venue=bool(_VENUE.fullmatch(key)))
    elif not _PHASE.search(clean) and _STATEMENT.search(clean):
        found = _VenueLine(clean, key, is_statement=True)
    else:
        return None
    return None if _PHASE.search(found.value) or _UNCERTAIN.search(found.value) else found


def _agreed_regions(locations: list[list[str]]) -> list[str] | None:
    """말한 곳마다 같은 지역이면 그 지역. 서로 다르면 비워 둔다."""
    specific = [codes for codes in locations if codes and "NATIONWIDE" not in codes]
    if specific:
        agreed = all(set(codes) == set(specific[0]) for codes in specific)
        return specific[0] if agreed else None
    return ["NATIONWIDE"] if ["NATIONWIDE"] in locations else None


def activity_fields(content: dict) -> dict:
    """같은 입력을 신규 수집과 기존 공고 보충에 쓴다. 상충하는 장소나 방식은 비워 둔다."""
    locations, modes = _fact_fields(content.get("facts") or [])
    lines = (content.get("description") or "").splitlines()
    found = [one for line in _venue_lines(lines) if (one := _read_line(line))]
    for one in found:
        mode = _mode(one.value)
        if mode:
            modes.add(mode)
        if one.names_venue or (not one.is_statement and mode == "OFFLINE"):
            locations.append(_places(one.value))
    if not modes and any(one.is_physical() for one in found):
        modes.add("OFFLINE")
    if not modes:
        modes.update(_poster_modes(lines))
    result: dict = {}
    if len(modes) == 1:
        result["activity_mode"] = next(iter(modes))
    if regions := _agreed_regions(locations):
        result["activity_regions"] = regions
    return result
