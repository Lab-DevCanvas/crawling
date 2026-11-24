"""
가상 사용자 프로필 선언을 읽고 검색이 받는 모양으로 바꾼다 —
`pipelines/evaluation_profiles.toml`의 유일한 해석 지점.

역할/범위: 선언을 읽고(구간과 구체값을 **대조해** 거절하고), 그것을 검색 API가 받는 평면
프로필로 옮긴다. 왜 둘을 적는지는 선언 파일의 머리말이, 평가가 이것으로 무엇을 재는지는
docs/evaluation-design.md 4.1.3절이 소유한다.

## 왜 `src/shared/config/`가 아닌가

`dataset_catalog.py`와 같은 이유다 — 이 선언은 **평가 배치만** 읽고, 검증이 계정 도메인의
구간 enum을 알아야 한다. 바닥(`src/shared`)에 두면 바닥이 도메인을 알게 되고, 그것은 이
저장소가 검사로 막는 방향이다.

## 구간이 자격의 의미를 소유하고, 구체값은 요청을 만든다

계정은 생년월일과 금액을 받지 않는다 — 구간으로 받는다. 그런데 검색 API가 받는 프로필은
평면 정밀값이라(`age: int`, `income: float`) 구간만으로는 요청을 만들 수 없다. 그래서 선언이
둘을 적고 **이 모듈이 대조한다.** 어긋나면 거절한다: "26세인데 구간은 30대"인 프로필이
조용히 돌면, 그 프로필로 잰 자격 판정은 무엇을 재는지 알 수 없다.

구체값을 구간에서 **만들지 않는** 이유: 만들면 없는 정밀도를 발명하고, 구간 하나에 대표값
하나를 박으면 그 대표값이 경계 조건을 전부 가린다(만 19~34세 조건에 25를 넣으면 경계가
측정되지 않는다).

## 비어 있는 값을 채우지 않는다

거주지나 소득을 비워 둔 프로필이 일부러 있다. 그것을 기본값으로 채우면 티켓이 요구한
`자격 확인 필요` 판정이 영원히 나오지 않고, "정보가 부족할 때 추정해서 단정하는가"를 재지
못한다. 그래서 비어 있으면 **비운 채로** 넘긴다.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Final

from src.core.types.account.enums import (
    ActivityMode,
    AgeBand,
    EducationStage,
    EmploymentStatus,
    IncomeBand,
)
from src.core.types.ai_search import SearchProfile
from src.shared.config.settings import CRAWLING_ROOT
from src.shared.errors.base import AppError

DEFAULT_PROFILES_PATH: Final = CRAWLING_ROOT / "pipelines" / "evaluation_profiles.toml"

#: 연령대가 덮는 나이의 범위. 상한이 없는 구간은 `None`이다.
#:
#: 이 표가 `AgeBand`의 이름에서 자동으로 나오지 않는 이유: 이름은 `AGE_25_29`처럼 범위를
#: 담고 있지만 `UNDER_19`·`OVER_39`는 그렇지 않고, 이름을 파싱해 숫자를 꺼내면 **이름을
#: 바꾸는 일이 조용히 판정을 바꾼다.** 표로 적으면 그 연결이 보인다.
AGE_BOUNDS: Final[dict[AgeBand, tuple[int, int | None]]] = {
    AgeBand.UNDER_19: (0, 18),
    AgeBand.AGE_19_24: (19, 24),
    AgeBand.AGE_25_29: (25, 29),
    AgeBand.AGE_30_34: (30, 34),
    AgeBand.AGE_35_39: (35, 39),
    AgeBand.OVER_39: (40, None),
}

#: 소득구간이 덮는 **기준 중위소득 비율**의 범위.
#:
#: `UNDISCLOSED`는 여기 없다 — 밝히지 않은 것은 어떤 비율도 아니고, 범위를 주면 그 값이
#: 요청에 실려 "밝히지 않음"이 특정 소득으로 바뀐다.
INCOME_BOUNDS: Final[dict[IncomeBand, tuple[int, int | None]]] = {
    IncomeBand.NONE: (0, 0),
    IncomeBand.UNDER_MEDIAN_60: (0, 60),
    IncomeBand.UNDER_MEDIAN_100: (0, 100),
    IncomeBand.UNDER_MEDIAN_150: (0, 150),
    IncomeBand.OVER_MEDIAN_150: (151, None),
}

#: 학력·고용 상태를 검색이 읽는 낱말로. 조건 판정이 프로필 값을 **문자열로** 맞추므로,
#: 그 낱말이 정제가 뽑는 조건의 낱말과 같아야 한다.
#:
#: 지금 자격 규칙은 비어 있어(정제 배치가 돌지 않았다) 이 매핑이 판정을 바꾸지 않는다.
#: 그래도 적어 두는 이유: 비워 두면 규칙이 생기는 날 **아무 낱말도 맞지 않아** 모든 자격이
#: `확인 필요`로 떨어지고, 그 상태가 정상처럼 보인다.
EDUCATION_WORDS: Final[dict[EducationStage, str]] = {
    EducationStage.HIGH_SCHOOL_OR_BELOW: "고졸이하",
    EducationStage.ENROLLED_UNDERGRADUATE: "대학재학",
    EducationStage.LEAVE_OF_ABSENCE: "휴학",
    EducationStage.UNDERGRADUATE_GRADUATED: "대학졸업",
    EducationStage.ENROLLED_GRADUATE: "대학원재학",
    EducationStage.GRADUATE_GRADUATED: "대학원졸업",
}

EMPLOYMENT_WORDS: Final[dict[EmploymentStatus, str]] = {
    EmploymentStatus.STUDENT: "학생",
    EmploymentStatus.UNEMPLOYED: "미취업",
    EmploymentStatus.EMPLOYED: "재직",
    EmploymentStatus.SELF_EMPLOYED: "자영업",
    EmploymentStatus.PREPARING: "취업준비",
}


class ProfileDeclarationError(AppError):
    """선언을 읽을 수 없다. 설정 오류이므로 회차를 거절한다."""

    status_code = 500
    code = "EVALUATION_PROFILE_DECLARATION"


@dataclass(frozen=True)
class EvaluationProfile:
    """가상 사용자 하나."""

    profile_id: str
    #: 사람이 표에서 읽는 한 줄. 없으면 어느 프로필로 잰 결과인지 숫자만 보고는 모른다.
    label: str
    #: 이 프로필로 무엇을 드러내려는가. 질문의 의도와 같은 이유로 필수다.
    intent: str
    age_band: AgeBand | None = None
    age: int | None = None
    residence_regions: tuple[str, ...] = ()
    education_stage: EducationStage | None = None
    employment_status: EmploymentStatus | None = None
    income_band: IncomeBand | None = None
    income_ratio: int | None = None
    interest_categories: tuple[str, ...] = ()
    activity_mode: ActivityMode | None = None

    def to_search_profile(self) -> SearchProfile:
        """검색 API가 받는 평면 프로필.

        비어 있는 값은 **비운 채로** 넘긴다(머리말). 지역은 거주지의 첫 코드를 쓴다 — 검색이
        받는 칸이 하나이기 때문이고, 둘 이상을 적은 프로필에서 나머지가 버려지는 것은 그
        프로필의 선언이 감당해야 하는 한계다.
        """
        return SearchProfile(
            age=self.age,
            region=self.residence_regions[0] if self.residence_regions else None,
            education=(EDUCATION_WORDS[self.education_stage] if self.education_stage else None),
            employment=(
                EMPLOYMENT_WORDS[self.employment_status] if self.employment_status else None
            ),
            income=float(self.income_ratio) if self.income_ratio is not None else None,
        )


def _enum(kind, raw: object, name: str, field: str):
    """선언의 글자를 enum으로. 모르는 값은 거절한다.

    조용히 None으로 떨어뜨리지 않는 이유: 오타 하나가 "그 조건이 없는 프로필"을 만들고, 그
    프로필로 잰 자격 판정은 전부 `확인 필요`가 되면서 정상으로 보인다.
    """
    try:
        return kind(str(raw))
    except ValueError:
        allowed = ", ".join(sorted(member.value for member in kind))
        raise ProfileDeclarationError(
            f"프로필 '{name}'의 {field} 값이 '{raw}'다 — 허용되는 값: {allowed}"
        ) from None


def _within(
    value: int | None,
    bounds: tuple[int, int | None] | None,
    *,
    name: str,
    field: str,
) -> None:
    """구체값이 선언한 구간 안에 있는지 대조한다.

    구간만 적고 구체값을 비워 두는 것은 허용한다 — 그 프로필은 그 칸을 모르는 사용자이고,
    모르는 것을 모른 채로 두는 것이 이 평가가 재려는 것 중 하나다. 반대로 구체값만 적고
    구간을 비워 두는 것도 허용한다: 구간은 계정 저장의 모양이고, 그것을 적지 않은 프로필은
    자격 판정의 의미를 선언하지 않은 것이다.
    """
    if value is None or bounds is None:
        return
    low, high = bounds
    if value < low or (high is not None and value > high):
        limit = f"{low}~{high}" if high is not None else f"{low} 이상"
        raise ProfileDeclarationError(
            f"프로필 '{name}'의 {field} 값 {value}가 선언한 구간({limit}) 밖이다"
            " — 구간과 구체값이 어긋나면 그 프로필로 잰 자격 판정은 무엇을 재는지 알 수 없다"
        )


def _profile(name: str, table: Mapping[str, Any]) -> EvaluationProfile:
    for required in ("label", "intent"):
        if not str(table.get(required, "")).strip():
            raise ProfileDeclarationError(
                f"프로필 '{name}'에 {required}가 없다 — 어느 프로필로 잰 결과인지,"
                " 무엇을 드러내려는지 모르면 그 숫자를 해석할 수 없다"
            )
    age_band = _enum(AgeBand, table["age_band"], name, "age_band") if "age_band" in table else None
    income_band = (
        _enum(IncomeBand, table["income_band"], name, "income_band")
        if "income_band" in table
        else None
    )
    age = int(table["age"]) if "age" in table else None
    income_ratio = int(table["income_ratio"]) if "income_ratio" in table else None
    _within(age, AGE_BOUNDS.get(age_band) if age_band else None, name=name, field="age")
    _within(
        income_ratio,
        INCOME_BOUNDS.get(income_band) if income_band else None,
        name=name,
        field="income_ratio",
    )
    if income_band is IncomeBand.UNDISCLOSED and income_ratio is not None:
        raise ProfileDeclarationError(
            f"프로필 '{name}'은 소득을 밝히지 않는다고 선언했는데 income_ratio가 적혀 있다"
            " — 그 값이 요청에 실리면 '밝히지 않음'이 특정 소득으로 바뀐다"
        )
    return EvaluationProfile(
        profile_id=name,
        label=str(table["label"]),
        intent=str(table["intent"]),
        age_band=age_band,
        age=age,
        residence_regions=tuple(str(code) for code in table.get("residence_regions", ())),
        education_stage=(
            _enum(EducationStage, table["education_stage"], name, "education_stage")
            if "education_stage" in table
            else None
        ),
        employment_status=(
            _enum(EmploymentStatus, table["employment_status"], name, "employment_status")
            if "employment_status" in table
            else None
        ),
        income_band=income_band,
        income_ratio=income_ratio,
        interest_categories=tuple(
            str(category)
            for category in table.get("interest_categories", ())
        ),
        activity_mode=(
            _enum(ActivityMode, table["activity_mode"], name, "activity_mode")
            if "activity_mode" in table
            else None
        ),
    )


def load_profiles(path: Path | None = None) -> dict[str, EvaluationProfile]:
    """선언 파일을 읽는다. 적힌 순서를 보존한다 — 표의 순서가 흔들리면 차이가 읽히지 않는다."""
    target = path or DEFAULT_PROFILES_PATH
    try:
        document = tomllib.loads(target.read_text(encoding="utf-8"))
    except OSError as error:
        raise ProfileDeclarationError(f"프로필 선언을 읽을 수 없다: {target}") from error
    except tomllib.TOMLDecodeError as error:
        raise ProfileDeclarationError(f"프로필 선언의 TOML이 깨졌다: {target} — {error}") from error
    tables = document.get("profiles", {})
    if not tables:
        raise ProfileDeclarationError(
            f"{target}에 프로필이 하나도 없다 — 프로필 없이 돌린 회차는 사용자마다 답이"
            " 달라지는지를 재지 못한다"
        )
    return {name: _profile(name, table) for name, table in tables.items()}


@lru_cache(maxsize=1)
def get_profiles() -> dict[str, EvaluationProfile]:
    """기본 경로의 선언. 과정 중에 파일이 바뀌지 않으므로 한 번만 읽는다."""
    return load_profiles()
