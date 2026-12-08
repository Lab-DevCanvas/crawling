"""고장 하나에 대한 **수정안(diff)을 쓰게 한다.** 모델을 부르는 유일한 자리.

## 키가 없으면 꺼진다 — 그리고 그 사실을 말한다

키가 비면 수정안을 만들지 않고 "꺼져 있다"를 값으로 돌려준다. 분석(역추적에서 손댈 파일과 돌릴
시험을 고르는 일)은 모델을 쓰지 않으므로 키 없이도 그대로 돈다 — 꺼지는 것은 **고치는 글을 쓰는
일**뿐이다. 켜는 방법은 비밀값 저장소에 키를 넣는 것 하나다.

## 왜 보내는 양에 상한이 있는가

예산이 월 3만원이고(설계안 D-2) 비용은 보내는 글의 길이에 거의 비례한다. 상한이 없으면 한 건의
어려운 장애가 한 달 예산을 쓴다. 그래서 **파일 수와 파일당 크기**에 숫자를 건다. 상한에 걸려
잘렸다는 사실은 프롬프트에 적어 보낸다 — 모델이 "파일 전체를 봤다"고 가정하면 엉뚱한 자리를
고친다.

## 왜 diff만 받는가

줄 단위 변경을 받으면 **무엇을 바꿨는지 기계가 판정할 수 있다**(`guard.py`). 고친 파일 전체를
받으면 그 판정이 어려워지고, 시험·관문을 건드렸는지 보려면 결국 diff를 다시 만들어야 한다.

## 왜 규칙을 프롬프트에도 적는가

규칙은 `guard.py`가 **코드로** 막는다. 프롬프트의 글은 그것을 대신하지 않는다 — 다만 적어 두면
거절될 수정안을 만드는 횟수가 줄고, 그 횟수가 그대로 돈이다.
"""

from __future__ import annotations

import asyncio
import pathlib
from dataclasses import dataclass
from typing import Any, Final

from src.infra.ai_endpoints import generative_url, post_json
from src.shared.config import Settings
from src.shared.errors.ai_search import AIProviderError

#: 모델에 함께 보내는 소스 파일 수. 역추적은 터진 자리부터 정렬돼 있으므로 위에서 자른다.
MAX_FILES: Final = 3

#: 파일 하나에서 보내는 글자 수. 한 파일이 길다고 그 파일만 예산을 다 쓰지 않게 막는다.
MAX_CHARS_PER_FILE: Final = 8000

#: 받는 글의 상한. diff 하나가 이보다 길면 그 수정은 고장 수정이 아니라 설계 변경이다.
MAX_OUTPUT_TOKENS: Final = 4000

RULES: Final = """너는 이 저장소의 고장 하나를 고치는 **최소 수정안**을 쓴다.

반드시 지킬 것:
- 답은 **통합 diff(unified diff)만** 낸다. 설명·머리말·코드블록 표시를 쓰지 않는다.
- 경로는 `--- a/<저장소 기준 경로>` / `+++ b/<저장소 기준 경로>` 꼴로 적는다.
- 고치는 파일은 최대 10개. 적을수록 좋다.
- `tests/`의 **기존 줄을 지우거나 고치지 않는다.** 재현 시험을 더하는 것은 환영한다.
- `scripts/checks/`·`scripts/check_*`·`.github/workflows/`·`pyproject.toml`·`migrations/`
  ·`src/core/types/persistence/`·`deploy/`·`scripts/selfheal/`는 **건드리지 않는다.**
- 스키마나 저장된 데이터의 모양을 바꿔야 한다고 판단되면, diff 대신 한 줄로
  `SCHEMA_CHANGE_NEEDED: <이유>`만 낸다.
- 원인을 알 수 없으면 추측으로 고치지 말고 한 줄로 `UNKNOWN: <무엇이 더 필요한가>`만 낸다."""

#: 모델이 "못 고친다"를 말하는 두 글자. 이 글자로 끝나면 diff가 아니므로 적용하지 않는다.
REFUSALS: Final[tuple[str, ...]] = ("SCHEMA_CHANGE_NEEDED", "UNKNOWN")


@dataclass(frozen=True)
class Proposal:
    """수정안 하나, 또는 **왜 만들지 않았는가**."""

    diff: str
    model: str
    note: str

    @property
    def usable(self) -> bool:
        return bool(self.diff.strip()) and not self.diff.startswith(REFUSALS)


def _excerpt(path: pathlib.Path) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        return f"(읽지 못했다: {error.strerror})"
    if len(text) <= MAX_CHARS_PER_FILE:
        return text
    return text[:MAX_CHARS_PER_FILE] + "\n… (길어서 잘랐다 — 이 파일의 뒷부분은 보지 못했다)"


def build_prompt(*, traceback_text: str, suspects: list[str], repo_root: pathlib.Path) -> str:
    """보낼 글. 역추적 + 손댈 파일의 앞부분 + 규칙."""
    parts = [RULES, "", "## 역추적", traceback_text.strip()]
    for relative in suspects[:MAX_FILES]:
        parts += ["", f"## 파일: {relative}", _excerpt(repo_root / relative)]
    if len(suspects) > MAX_FILES:
        left = ", ".join(suspects[MAX_FILES:])
        parts += ["", f"## 보내지 않은 파일(글이 길어서): {left}"]
    return "\n".join(parts)


async def _ask(prompt: str, settings: Settings) -> str:
    url = generative_url(
        settings.google_generative_base_url, settings.selfheal_model, "generateContent"
    )
    payload: dict[str, Any] = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0, "maxOutputTokens": MAX_OUTPUT_TOKENS},
    }
    answer = await post_json(
        url,
        payload,
        headers={"x-goog-api-key": settings.selfheal_model_api_key},
        timeout=settings.selfheal_timeout_seconds,
        provider="google",
    )
    candidates = answer.get("candidates") or []
    if not candidates:
        return ""
    parts = candidates[0].get("content", {}).get("parts") or []
    return "".join(str(part.get("text", "")) for part in parts).strip()


def propose(
    *,
    traceback_text: str,
    suspects: list[str],
    repo_root: pathlib.Path,
    settings: Settings,
    ask=None,
) -> Proposal:
    """수정안 하나. 키가 없으면 **부르지 않고** 그 사실을 돌려준다.

    `ask`를 받을 수 있게 한 이유: 이 함수의 판단(상한·거절 글자·키 없음)을 **네트워크 없이**
    시험할 수 있어야 한다. 기본값은 실제 호출이다.
    """
    if not settings.selfheal_model_api_key.strip():
        return Proposal(diff="", model=settings.selfheal_model, note="키가 없어 꺼져 있다")
    if not suspects:
        return Proposal(
            diff="", model=settings.selfheal_model, note="손댈 파일이 없다 — 부르지 않았다"
        )

    prompt = build_prompt(traceback_text=traceback_text, suspects=suspects, repo_root=repo_root)
    caller = ask or (lambda text: asyncio.run(_ask(text, settings)))
    try:
        answer = caller(prompt)
    except AIProviderError as error:
        return Proposal(diff="", model=settings.selfheal_model, note=f"모델 호출 실패: {error}")

    if not answer:
        return Proposal(diff="", model=settings.selfheal_model, note="모델이 빈 답을 줬다")
    if answer.startswith(REFUSALS):
        return Proposal(diff="", model=settings.selfheal_model, note=answer.splitlines()[0])
    return Proposal(diff=answer, model=settings.selfheal_model, note="수정안을 받았다")
