"""질문 묶음을 **읽는 방식**들과 그 등록표.

## 왜 등록표인가

조합을 갈아끼우는 자리와 같은 이유다 — 선언에 적은 이름이 그대로 분기이므로 "읽는 방식을
만들었는데 아무도 쓰지 않는다"가 불가능하고, 모르는 이름은 **그 자리에서 거절된다.** 조용히
빈 묶음으로 떨어지면 시험이 "차이 없음"을 말하고, 그것은 조합이 같다는 뜻으로 읽힌다.

## 저장소에서 읽는 방식은 여기 없다

파일을 읽는 것은 순수 함수지만 데이터베이스에서 읽는 것은 저장소 구현이 필요하다. 그쪽은
**조립 지점**(배치 스크립트)이 끼운다 — 이 모듈이 저장소를 알게 되면 도메인이 저장 기술을
알게 된다.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from pathlib import Path

from src.core.types.evaluation_dataset import DatasetQuestion
from src.shared.errors.base import AppError


class DatasetError(AppError):
    """질문 묶음을 읽을 수 없다. 설정 오류이므로 회차를 거절한다."""

    http_status = 500
    code = "EVALUATION_DATASET"


#: 파일에서 읽을 때 한 줄이 가져야 하는 칸. `expected_ids`는 없어도 된다(라벨 없는 묶음).
_REQUIRED_FIELDS = ("id", "question")

#: 가장 높은 등급. 3은 "바로 그 공고", 2는 "맞는 공고", 1은 "관련은 있으나 맞지 않음"이다.
MAX_GRADE = 3


def _grades(raw: object, number: int) -> dict[str, int] | None:
    """공고별 등급. 범위를 벗어난 값 하나가 순위 점수 전체를 틀리게 하므로 거절한다."""
    if raw is None:
        return None
    if not isinstance(raw, dict) or not all(
        type(grade) is int and 0 <= grade <= MAX_GRADE for grade in raw.values()
    ):
        raise DatasetError(f"{number}번째 줄의 grades가 0~{MAX_GRADE}의 정수표가 아니다")
    return {str(item): grade for item, grade in raw.items()}


def parse_jsonl(lines: Iterable[str]) -> tuple[DatasetQuestion, ...]:
    """한 줄에 한 질문인 파일을 읽는다.

    왜 JSONL인가: 외부에서 받은 데이터셋이 보통 그 모양이고, 한 줄이 깨져도 **어느 줄인지**
    말할 수 있다. 한 덩어리 JSON이면 그 파일 전체가 통째로 읽히지 않는다.

    빈 줄과 `#`로 시작하는 줄은 건너뛴다 — 사람이 주석을 달아 둔 묶음을 거절하지 않는다.
    """
    questions: list[DatasetQuestion] = []
    seen: set[str] = set()
    for number, raw in enumerate(lines, start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as error:
            raise DatasetError(f"{number}번째 줄을 읽을 수 없다: {error.msg}") from error
        if not isinstance(row, dict):
            raise DatasetError(f"{number}번째 줄이 객체가 아니다")
        missing = [field for field in _REQUIRED_FIELDS if not str(row.get(field, "")).strip()]
        if missing:
            raise DatasetError(f"{number}번째 줄에 {', '.join(missing)}이 없다")
        identifier = str(row["id"]).strip()
        if identifier in seen:
            # 같은 식별자가 두 번 있으면 지표가 그 질문을 두 번 센다.
            raise DatasetError(f"{number}번째 줄의 id가 중복이다: {identifier}")
        seen.add(identifier)
        expected = row.get("expected_ids")
        questions.append(
            DatasetQuestion(
                id=identifier,
                text=str(row["question"]).strip(),
                # **없는 것과 빈 것을 가른다**: 없으면 "아직 모른다", 빈 목록이면 "하나도
                # 나오지 않아야 한다".
                expected_ids=None if expected is None else tuple(str(one) for one in expected),
                grades=_grades(row.get("grades"), number),
            )
        )
    if not questions:
        raise DatasetError("질문이 하나도 없다 — 빈 묶음은 '차이 없음'으로 읽혀 위험하다")
    return tuple(questions)


def load_from_file(path: Path) -> tuple[DatasetQuestion, ...]:
    """저장소 안의 JSONL 묶음을 읽는다."""
    if not path.is_file():
        raise DatasetError(f"질문 묶음 파일이 없다: {path}")
    return parse_jsonl(path.read_text(encoding="utf-8").splitlines())


#: 읽는 방식의 등록표 — 선언의 `kind`가 이 이름이어야 한다.
#:
#: `golden-db`가 여기 없는 이유는 머리말에 있다. 그 방식은 조립 지점이 끼운다.
FILE_KINDS: dict[str, Callable[[Path], tuple[DatasetQuestion, ...]]] = {
    "jsonl": load_from_file,
}

#: 저장소에서 읽는 방식의 이름. 조립 지점이 이 이름을 보고 저장소 구현을 끼운다.
REPOSITORY_KIND = "golden-db"


def known_kinds() -> tuple[str, ...]:
    """선언에 적을 수 있는 읽는 방식 전부."""
    return tuple(sorted({*FILE_KINDS, REPOSITORY_KIND}))
