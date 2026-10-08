"""
raw DTO 레지스트리 — source 문자열 → 그 소스의 typed dataclass.

역할/범위: `RawRepository`(src/infra/repositories/raw_repository.py)가 `find_many_typed()` 등에서
저장된 dict를 다시 dataclass로 복원할 때 이 맵을 참조한다. 이 폴더의 각 파일이 "이 소스가 raw
컬렉션에 실제로 어떤 필드를 저장하는지"를 코드/타입으로 명시한다. 신규 collector를 추가할 때는 이
폴더에 `<source>.py` 파일 하나를 추가하고 여기 등록한다(`docs/collector-integration.md` 체크리스트).

docstring의 JSON 예시(사람이 읽기 좋음)와 이 dataclass(IDE/타입체커가 읽기 좋음)는 같은 정보를
서로 다른 형태로 중복 문서화한 것이다 — 하나를 고치면 반드시 다른 하나도 맞춰 고친다.
"""

from src.core.types.persistence.raw.allcon import AllconRaw
from src.core.types.persistence.raw.allforyoung import AllforyoungRaw
from src.core.types.persistence.raw.applyhome import ApplyhomeRaw
from src.core.types.persistence.raw.bokjiro import BokjiroRaw
from src.core.types.persistence.raw.campuspick import CampuspickContestRaw
from src.core.types.persistence.raw.campuspick_activity import CampuspickActivityRaw
from src.core.types.persistence.raw.data_go_kr import DataGoKrRaw
from src.core.types.persistence.raw.jobkorea import JobkoreaRaw
from src.core.types.persistence.raw.lh_apply import LhApplyRaw
from src.core.types.persistence.raw.linkareer import LinkareerContestRaw
from src.core.types.persistence.raw.linkareer_activity import LinkareerActivityRaw
from src.core.types.persistence.raw.saramin import SaraminRaw
from src.core.types.persistence.raw.youthcenter import YouthcenterRaw

RAW_DTO_MAP: dict[str, type] = {
    "bokjiro": BokjiroRaw,
    "youthcenter": YouthcenterRaw,
    "linkareer": LinkareerContestRaw,
    "allcon": AllconRaw,
    "campuspick": CampuspickContestRaw,
    "data_go_kr": DataGoKrRaw,
    "saramin": SaraminRaw,
    "jobkorea": JobkoreaRaw,
    "linkareer_activity": LinkareerActivityRaw,
    "campuspick_activity": CampuspickActivityRaw,
    "allforyoung": AllforyoungRaw,
    "applyhome": ApplyhomeRaw,
    "lh_apply": LhApplyRaw,
}

__all__ = [
    "RAW_DTO_MAP",
    "AllconRaw",
    "AllforyoungRaw",
    "ApplyhomeRaw",
    "BokjiroRaw",
    "CampuspickContestRaw",
    "CampuspickActivityRaw",
    "DataGoKrRaw",
    "JobkoreaRaw",
    "LhApplyRaw",
    "LinkareerContestRaw",
    "LinkareerActivityRaw",
    "SaraminRaw",
    "YouthcenterRaw",
]
