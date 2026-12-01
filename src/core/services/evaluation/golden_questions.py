"""
평가 질문 선언을 읽어 질문 50건을 만든다 — `pipelines/evaluation_questions.toml`의 유일한
해석 지점.

역할/범위: 선언을 읽고(빠진 의도와 덮이지 않은 프로필을 거절하고) 질문 레코드를 만든다. 담는
일은 저장소가, 프로필 선언은 같은 폴더 `profiles.py`가 소유한다. 구성과 그 근거는 선언 파일의
머리말에 있다.

## 식별자가 결정적이어야 한다

질문 식별자를 돌릴 때마다 새로 만들면 **같은 질문이 회차마다 다른 항목**이 되고, 그러면 어제
매긴 판정이 오늘의 질문에 붙지 않는다. 그래서 `{묶음}:{이름}` 꼴로 선언에서 결정적으로
만든다 — 선언의 이름을 바꾸는 것은 질문을 버리고 새로 쓰는 일이고, 그 사실이 식별자에 드러난다.

## 왜 교차를 코드가 만드는가

공통 질문 넷과 프로필 여덟의 교차는 32건이고, 그것을 선언에 손으로 적으면 프로필을 하나
더할 때 네 줄을 더 적어야 한다 — 그리고 한 줄을 빠뜨리면 그 프로필은 공통 질문 하나를 영원히
받지 못하면서 선언은 정상으로 보인다. 교차는 코드가 만들고, 선언은 **교차할 것**만 적는다.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Final

from src.core.services.evaluation.profiles import EvaluationProfile, get_profiles
from src.core.types.golden import Question
from src.shared.config.settings import CRAWLING_ROOT
from src.shared.errors.base import AppError

DEFAULT_QUESTIONS_PATH: Final = CRAWLING_ROOT / "pipelines" / "evaluation_questions.toml"

#: 생성 파이프라인이 만든 질문의 작성자 이름. 사람이 쓴 질문과 **표에서 구별되어야** 한다 —
#: 구별되지 않으면 "사람이 쓴 질문과 기계가 만든 질문의 결과가 다른가"를 나중에 물을 수 없다.
MACHINE_AUTHOR: Final = "생성 파이프라인"


class QuestionDeclarationError(AppError):
    """선언을 읽을 수 없다. 설정 오류이므로 회차를 거절한다."""

    status_code = 500
    code = "EVALUATION_QUESTION_DECLARATION"


@dataclass(frozen=True)
class QuestionTemplate:
    """선언에 적힌 질문 하나."""

    name: str
    text: str
    intent: str
    profile_id: str | None = None
    expects_empty: bool = False
    gating: bool = True


def _require_text(table: Mapping[str, Any], *, where: str) -> tuple[str, str]:
    text = str(table.get("text", "")).strip()
    intent = str(table.get("intent", "")).strip()
    if not text:
        raise QuestionDeclarationError(f"{where}에 text가 없다")
    if not intent:
        raise QuestionDeclarationError(
            f"{where}에 intent가 없다 — 판정이 갈릴 때 그 갈림이 질문의 모호함인지 판단의"
            " 차이인지 가릴 수 없다"
        )
    return text, intent


def _common(document: Mapping[str, Any]) -> tuple[QuestionTemplate, ...]:
    rows = document.get("common", ())
    if not rows:
        raise QuestionDeclarationError(
            "공통 질문이 없다 — 같은 질문을 프로필마다 돌리는 것이 이 묶음의 핵심이고,"
            " 그것이 없으면 프로필이 검색에 닿는지 확인할 수 없다"
        )
    templates: list[QuestionTemplate] = []
    seen: set[str] = set()
    for row in rows:
        name = str(row.get("id", "")).strip()
        if not name:
            raise QuestionDeclarationError("공통 질문에 id가 없다")
        if name in seen:
            raise QuestionDeclarationError(
                f"공통 질문 id가 중복이다: {name} — 중복되면 교차에서 같은 식별자가 두 번"
                " 나오고, 지표가 그 질문을 두 번 세어 평균을 왜곡한다"
            )
        seen.add(name)
        text, intent = _require_text(row, where=f"공통 질문 '{name}'")
        templates.append(QuestionTemplate(name=name, text=text, intent=intent))
    return tuple(templates)


def _per_profile(
    document: Mapping[str, Any],
    profiles: Mapping[str, EvaluationProfile],
) -> tuple[QuestionTemplate, ...]:
    """프로필별 맞춤 질문. **선언된 프로필 전부를 덮어야 한다.**

    덮지 않은 프로필을 허용하면 그 프로필은 맞춤 질문을 영원히 받지 못하면서 선언은 정상으로
    보인다 — 프로필을 하나 더하고 질문을 잊는 것이 가장 흔한 실수다.
    """
    rows = document.get("per_profile", {})
    missing = sorted(set(profiles) - set(rows))
    if missing:
        raise QuestionDeclarationError(
            f"맞춤 질문이 없는 프로필: {', '.join(missing)}"
            " — 그 프로필은 명시된 조건을 적용하는지 확인받지 못한다"
        )
    unknown = sorted(set(rows) - set(profiles))
    if unknown:
        raise QuestionDeclarationError(
            f"선언에 없는 프로필의 맞춤 질문: {', '.join(unknown)}"
            " — 그 질문은 어떤 프로필로도 돌지 않는다"
        )
    templates: list[QuestionTemplate] = []
    for profile_id in profiles:
        table = rows[profile_id]
        text, intent = _require_text(table, where=f"'{profile_id}'의 맞춤 질문")
        templates.append(
            QuestionTemplate(
                name=profile_id,
                text=text,
                intent=intent,
                profile_id=profile_id,
                expects_empty=bool(table.get("expects_empty", False)),
                gating=bool(table.get("gating", True)),
            )
        )
    return tuple(templates)


def _boundary(
    document: Mapping[str, Any],
    profiles: Mapping[str, EvaluationProfile],
) -> tuple[QuestionTemplate, ...]:
    templates: list[QuestionTemplate] = []
    seen: set[str] = set()
    for row in document.get("boundary", ()):
        name = str(row.get("id", "")).strip()
        if not name:
            raise QuestionDeclarationError("경계 질문에 id가 없다")
        if name in seen:
            raise QuestionDeclarationError(f"경계 질문 id가 중복이다: {name}")
        seen.add(name)
        text, intent = _require_text(row, where=f"경계 질문 '{name}'")
        profile_id = str(row.get("profile", "")).strip() or None
        if profile_id is not None and profile_id not in profiles:
            raise QuestionDeclarationError(
                f"경계 질문 '{name}'이 선언에 없는 프로필 '{profile_id}'을 가리킨다"
            )
        templates.append(
            QuestionTemplate(
                name=name,
                text=text,
                intent=intent,
                profile_id=profile_id,
                expects_empty=bool(row.get("expects_empty", False)),
                gating=bool(row.get("gating", True)),
            )
        )
    return tuple(templates)


def question_id(group: str, name: str, profile_id: str | None = None) -> str:
    """결정적인 질문 식별자(머리말 참고)."""
    if profile_id and group == "common":
        return f"common:{name}:{profile_id}"
    return f"{group}:{name}"


def compose(
    path: Path | None = None,
    profiles: Mapping[str, EvaluationProfile] | None = None,
) -> tuple[Question, ...]:
    """선언과 프로필에서 질문 레코드를 만든다.

    상태를 `draft`로 두지 않는다 — 승급 규칙을 걷어냈으므로 초안으로 태어나면 아무도 올려
    주지 않아 평가가 영원히 그 질문을 읽지 못한다. 대신 **출처를 적어**(`origin="machine"`)
    사람이 표에서 기계가 만든 행을 가릴 수 있게 한다.
    """
    target = path or DEFAULT_QUESTIONS_PATH
    try:
        document = tomllib.loads(target.read_text(encoding="utf-8"))
    except OSError as error:
        raise QuestionDeclarationError(f"질문 선언을 읽을 수 없다: {target}") from error
    except tomllib.TOMLDecodeError as error:
        raise QuestionDeclarationError(f"질문 선언의 TOML이 깨졌다: {target} — {error}") from error

    declared = dict(profiles) if profiles is not None else get_profiles()
    composed: list[Question] = []
    for template in _common(document):
        for profile_id in declared:
            composed.append(
                Question(
                    question_id=question_id("common", template.name, profile_id),
                    text=template.text,
                    intent=f"{template.intent} (프로필: {declared[profile_id].label})",
                    author=MACHINE_AUTHOR,
                    status="approved",
                    gating=template.gating,
                    expects_empty=template.expects_empty,
                    profile_id=profile_id,
                    origin="machine",
                )
            )
    for group, templates in (
        ("profile", _per_profile(document, declared)),
        ("boundary", _boundary(document, declared)),
    ):
        for template in templates:
            composed.append(
                Question(
                    question_id=question_id(group, template.name),
                    text=template.text,
                    intent=template.intent,
                    author=MACHINE_AUTHOR,
                    status="approved",
                    gating=template.gating,
                    expects_empty=template.expects_empty,
                    profile_id=template.profile_id,
                    origin="machine",
                )
            )
    return tuple(composed)


@lru_cache(maxsize=1)
def get_questions() -> tuple[Question, ...]:
    """기본 경로의 선언으로 만든 질문. 과정 중에 파일이 바뀌지 않으므로 한 번만 만든다."""
    return compose()
