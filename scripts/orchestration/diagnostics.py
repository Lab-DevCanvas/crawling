"""
사고 하나를 **읽을 수 있는 보고**로 바꾼다 — 요약과 전문을 함께.

## 왜 이 모듈이 필요한가

알림이 "종료 코드 1로 끝났다"만 말하던 시기가 있었다. 그 글로는 **무엇을 고쳐야 하는지 알 수
없어서** 사람이 기계에 접속해 로그를 뒤져야 했고, 그 수고 때문에 알림을 봐도 미루게 된다.
알림의 값은 "손을 쓸 수 있는가"에서 나온다.

그래서 보고를 두 겹으로 만든다:

- **요약**: 종류·메시지·터진 자리·부른 경로·사슬. 받는 쪽 상자에 들어가는 크기로, 읽는 즉시
  어디를 볼지 정할 수 있어야 한다.
- **전문**: 손대지 않은 역추적과 실행 출력 전부. 길이 때문에 상자에 들어가지 않으므로 **파일로
  첨부한다** — 자르면 하필 잘린 자리가 원인일 수 있다.

## 왜 표준 라이브러리만 쓰는가

보내는 쪽이 셋이다(오케스트레이터 작업, 배포 러너, 서버). 앞의 둘은 이 저장소의 의존성을 쓸 수
없다(`requirements-airflow.txt`). 같은 일을 두 벌 만들면 한쪽만 고쳐지고, 그 실패는 "어떤
알림에는 역추적이 없다"로만 드러난다.

## 가리기 규칙을 두 벌로 만들지 않는다

역추적에는 접속 문자열이나 열쇠가 실릴 수 있다. 이 저장소에는 이미 그것을 지우는 자리가 있다
(`src/shared/secret_scrub.py`) — 설정에 들어 있는 **실제 값**을 알고, 인코딩된 꼴까지 잡는다.
다만 그것은 설정 라이브러리를 쓰므로 오케스트레이터 환경에서 불러올 수 없다.

그래서 이 모듈은 가리는 함수를 **인자로 받는다.** 서버는 그 한 벌을 넘기고, 오케스트레이터는
여기 있는 표준 라이브러리 판(`redact`)을 쓴다. 규칙을 베껴 두면 한쪽만 고쳐지고, 그 실패는
"어떤 알림에서는 접속 문자열이 그대로 나간다"로만 드러난다.

## 가리기는 보안 경계가 아니다

가린다는 이유로 **내용을 지우지 않는다** — 알림이 빈약해지는 쪽이 더 큰 손해라고 정해져 있다.
그래서 이 가리기는 사고 방지용이고, 빠뜨릴 수 있다. 받는 채널을 공개된 곳에 두어서는 안 된다는
뜻이기도 하다.
"""

from __future__ import annotations

import hashlib
import re
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Final

#: 가린 자리에 적는 글자. 지우지 않고 **가렸다는 사실을 남긴다** — 빈 자리는 "값이 없었다"로
#: 읽히고, 그러면 없는 설정을 찾느라 시간을 쓴다.
MASK: Final = "***가림***"

#: 이름만 보고 가릴 열쇠말. 값의 모양이 아니라 **이름**으로 판단한다 — 모양으로 찾으면 평범한
#: 식별자를 가리거나 열쇠를 놓친다.
SECRET_KEYWORDS: Final[tuple[str, ...]] = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "authorization",
    "cookie",
    "credential",
    "private_key",
    "access_key",
    # 공공데이터 쪽 열쇠 이름. 이 저장소가 실제로 쓰는 이름이고, 그 요청 주소는 역추적에
    # **질의 문자열째로** 실린다 — `GET https://…/getList?serviceKey=…`. `api_key`류만
    # 적어 두면 이 이름이 걸리지 않는다.
    "servicekey",
    "service_key",
    # 맨 `key`와 머리말 꼴. 측정해서 넣었다 — 가려지지 않던 두 모양이
    # `…?key=<열쇠>`(질의 문자열)와 `x-goog-api-key: <열쇠>`(머리말)였고, 둘 다 이 저장소가
    # 실제로 만드는 모양이다. 그 글자는 역추적에 실려 모델 제공자에게까지 간다.
    "key",
)

#: `이름=값` 또는 `"이름": "값"` 꼴에서 값을 집는다. 열쇠말이 이름 **안에** 있으면 걸린다
#: (`MONGODB_PASSWORD`도 `password`로 잡힌다).
_NAME_PATTERN: Final = "|".join(SECRET_KEYWORDS)
#: 값 앞에 붙는 인증 방식 이름. **값과 함께 지우지 않는다** — 그 이름은 비밀이 아니고, 남겨
#: 두면 "어떤 방식으로 인증했는가"를 알 수 있다. 값만 가린다.
#:
#: 이것이 없으면 `Authorization=Bearer <열쇠>`에서 `Bearer`만 가려지고 **열쇠가 그대로
#: 남는다** — 값이 공백에서 끊기기 때문이다.
_SCHEME_WORDS: Final = ("bearer", "basic", "token", "digest")

#: 이름은 **그 낱말의 첫 글자에서만** 맞춰 본다. 가운데 글자마다 다시 맞춰 보면 띄어쓰기 없는 긴 글
#: 하나를 가리는 데 분 단위가 걸리고, 그동안 프로세스 전체가 멈춘다.
_ASSIGNMENT = re.compile(
    r"(?<![A-Za-z0-9_.-])(?=[A-Za-z0-9_.-]*(?:" + _NAME_PATTERN + r"))"
    r"(?P<lead>[A-Za-z0-9_.-]+"
    r"[\"']?\s*[:=]\s*)(?P<quote>[\"']?)"
    r"(?P<scheme>(?:" + "|".join(_SCHEME_WORDS) + r")\s+)?"
    r"(?P<value>[^\s,;)\]}]+?)(?P=quote)(?=[\s,;)\]}]|$)",
    re.IGNORECASE,
)

#: `스킴://사용자:비밀@호스트` 꼴의 비밀 부분. 접속 문자열이 역추적에 그대로 실리는 가장 흔한 길.
_URL_CREDENTIALS = re.compile(
    r"(?P<scheme>[a-zA-Z][a-zA-Z0-9+.-]{0,31}://)(?P<user>[^/\s:@]{1,256}):[^/\s@]{1,512}@"
)

#: 이 길이 미만의 비밀값은 글자 그대로 치환하지 않는다. 짧은 값은 평범한 글에도 흔히 들어 있어
#: **본문을 알아볼 수 없게** 만든다 — 가리려다 보고를 망치는 쪽이 더 나쁘다.
MIN_LITERAL_SECRET: Final = 8


def redact(text: str, secrets: tuple[str, ...] = ()) -> str:
    """내보낼 글에서 비밀로 보이는 것을 가린다.

    세 겹으로 본다: 지금 설정에 들어 있는 **실제 값**(부르는 쪽이 넘긴다), 이름이 열쇠말인
    `이름=값`, 그리고 접속 문자열의 비밀 부분. 앞쪽이 가장 정확하다 — 이름 없이 본문에 박힌
    값은 그 길로만 걸린다.
    """
    masked = text
    literals = {one.strip() for one in secrets if one and one.strip()}
    for secret in sorted(literals, key=len, reverse=True):
        if len(secret) >= MIN_LITERAL_SECRET:
            masked = masked.replace(secret, MASK)
    masked = _URL_CREDENTIALS.sub(
        lambda found: f"{found.group('scheme')}{found.group('user')}:{MASK}@", masked
    )
    return _ASSIGNMENT.sub(_mask_assignment, masked)


def _mask_assignment(found: re.Match[str]) -> str:
    quote = found.group("quote")
    scheme = found.group("scheme") or ""
    return f"{found.group('lead')}{quote}{scheme}{MASK}{quote}"


#: 요약에 적는 호출 경로의 칸 수 상한. 넘기면 **가운데를 줄인다** — 시작과 끝이 둘 다 필요해서
#: 한쪽을 버릴 수 없다(어디서 시작해 어디서 터졌는가가 요약의 알맹이다).
MAX_FRAMES: Final = 14

#: 요약 한 줄의 길이 상한. 받는 쪽 상자에 들어가야 한다.
MAX_SUMMARY_LINE: Final = 300

#: 호출 경로 줄의 길이 상한 — **다른 줄보다 넉넉히 둔다.**
#:
#: 경로는 칸 수로 이미 묶여 있다(`MAX_FRAMES`). 그런데 다른 줄과 같은 상한을 쓰면 그 줄이
#: 글자 수에서 다시 잘리고, 잘린 자리가 하필 **가운데를 줄였다는 표시**였다 — 그러면 경로가
#: 처음부터 그만큼이었던 것처럼 보인다.
MAX_PATH_LINE: Final = 1400

#: 첨부 전문의 길이 상한. 받는 쪽이 받는 파일 크기보다 훨씬 작게 둔다 — 역추적 하나가
#: 이보다 길어지는 일은 사실상 없고, 반복 출력(같은 줄 수천 개)으로 커지는 쪽만 막는다.
MAX_FULL_TEXT: Final = 180_000

#: 줄을 잇는 글자. 글자 그대로 적지 않는 이유는 없다 — 이 이름은 아래 두 함수가 같은 것으로
#: 잇는다는 사실을 한 자리에 묶기 위한 것이다.
NEWLINE: Final = chr(10)

#: 경로를 저장소 기준으로 줄일 때 자르는 표지. 절대 경로를 그대로 적으면 줄이 길어지고
#: 기계마다 다른 글이 된다 — 같은 고장이 기계마다 다르게 보인다.
_REPO_MARKER: Final = "/crawling/"


def _short(value: str, limit: int = MAX_SUMMARY_LINE) -> str:
    one = " ".join(value.split())
    return one if len(one) <= limit else one[: limit - 1] + "…"


@dataclass(frozen=True)
class IncidentReport:
    """사고 하나의 보고.

    `signature`가 따로 있는 이유: 같은 고장이 반복될 때 사람이 **같은 것인지** 알아야 한다.
    제목은 같아도 터진 자리가 다를 수 있고, 반대로 메시지가 달라도 같은 자리일 수 있다.
    """

    summary: list[str]
    full: str
    #: 같은 고장을 묶는 짧은 글자 — 종류와 터진 자리에서 나온다.
    signature: str
    #: 첨부 파일 이름. 받는 쪽에서 내려받아 열 이름이다.
    filename: str = "incident.txt"
    context: tuple[str, ...] = field(default_factory=tuple)


def _spot(filename: str, lineno: int | None, name: str) -> str:
    path = filename.replace("\\", "/")
    if _REPO_MARKER in path:
        path = path.split(_REPO_MARKER)[-1]
    return f"{path}:{lineno} {name}"


def _frames(exc: BaseException) -> list[str]:
    """부른 자리부터 터진 자리까지 — **위에서 아래로**.

    이 줄이 요구의 알맹이다. 역추적의 마지막 몇 줄만 보내던 때에는 "어디서 터졌는가"만 알 수
    있었고 **어디서 시작해 어떻게 거기 닿았는가**가 없었다. 원인은 보통 경로에 있다.
    """
    spots = [
        _spot(frame.filename, frame.lineno, frame.name)
        for frame in traceback.extract_tb(exc.__traceback__)
    ]
    if len(spots) <= MAX_FRAMES:
        return spots
    keep = MAX_FRAMES // 2
    return [*spots[:keep], f"… 가운데 {len(spots) - MAX_FRAMES}칸 줄임 …", *spots[-keep:]]


def _chain(exc: BaseException) -> list[BaseException]:
    """`raise ... from ...`과 처리 중 발생한 예외의 사슬 — 가까운 것부터.

    `__context__`까지 따라가는 이유: `from`을 적지 않고 다시 올린 예외가 흔하고, 그때 원인은
    `__context__`에만 있다. 그것을 빠뜨리면 **겉의 예외만 보이고 원인이 사라진다.**
    """
    chain: list[BaseException] = []
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        current = current.__cause__ or current.__context__
    return chain


def _sent_by_the_server(exc: BaseException) -> str:
    """서버가 **실제로 보낸** 분류 필드 — 없으면 빈 글자.

    왜 이것을 붙이는가: `database removed`는 우리 DB가 한 말이 아니라 사이에 있는 연결
    풀러가 한 말인데, 그 문장만 보면 "DB가 사라졌다"로 읽힌다(2026-12-10 오후에 그렇게
    읽혔고, DB는 살아 있었다).

    그렇다고 "풀러가 끊었다"는 **설명을 적지 않는다.** 그 해석은 틀릴 수 있고, 틀린 설명은
    읽는 사람을 원문보다 더 헷갈리게 한다. 대신 서버가 보낸 등급(`FATAL`)과 분류
    코드(`08P01`)를 **그대로** 앞에 둔다 — 사람이 쓴 말이 아니라 기계가 보낸 값이고,
    그 코드 하나로 이것이 연결 계층의 고장임이 드러난다.

    드라이버를 import하지 않는다: 이 모듈은 표준 라이브러리만 쓴다(오케스트레이터 환경에
    이 저장소의 의존성이 없다). 예외가 스스로 들고 있는 이름만 읽는다.
    """
    marks: list[str] = []
    diagnostic = getattr(exc, "diag", None)
    for name in ("severity_nonlocalized", "severity"):
        severity = getattr(diagnostic, name, None)
        if isinstance(severity, str) and severity:
            marks.append(severity)
            break
    for name in ("sqlstate", "pgcode"):
        state = getattr(exc, name, None)
        if isinstance(state, str) and state:
            marks.append(state)
            break
    return " ".join(marks)


#: 가리는 함수 — 글 하나를 받아 가린 글을 돌려준다.
Scrubber = Callable[[str], str]


def exception_report(
    exc: BaseException,
    *,
    scrub: Scrubber = redact,
    context: tuple[str, ...] = (),
) -> IncidentReport:
    """예외 하나를 보고로 바꾼다.

    사슬의 **가장 깊은 쪽**을 터진 자리로 삼는다 — 겉의 예외는 보통 감싸기이고, 고칠 곳은
    원인 쪽에 있다. 그런데 겉의 예외도 같이 적는다: 어느 계층이 그것을 어떻게 바꿨는지가
    경로의 일부다.
    """
    chain = _chain(exc)
    deepest = chain[-1]
    frames = _frames(deepest) or _frames(exc)
    where = frames[-1] if frames else "자리 알 수 없음"
    lines = [
        _short(
            f"종류: {type(exc).__name__}"
            + ("" if deepest is exc else f" ← {type(deepest).__name__}")
        ),
        # 메시지 줄은 **받은 말 그대로** 둔다. 앞에 붙는 것은 설명이 아니라 서버가 보낸
        # 등급·코드다(`FATAL 08P01: database removed`).
        _short(
            "메시지: "
            + (f"{sent}: " if (sent := _sent_by_the_server(deepest)) else "")
            + (str(deepest) or str(exc) or "(없음)")
        ),
        _short(f"터진 자리: {where}"),
    ]
    if len(chain) > 1:
        lines.append(_short("사슬: " + " ← ".join(type(one).__name__ for one in chain)))
    if frames:
        lines.append(_short("부른 경로: " + " → ".join(frames), MAX_PATH_LINE))
    body = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    full = scrub(NEWLINE.join([*context, "", body]))[:MAX_FULL_TEXT]
    return IncidentReport(
        # **여기서 다시 줄이지 않는다.** 줄마다 알맞은 상한으로 이미 줄여 두었고, 여기서 한
        # 번 더 줄이면 경로 줄이 짧은 상한에 걸려 **가운데를 줄였다는 표시까지 잘린다** —
        # 그러면 경로가 처음부터 그만큼이었던 것처럼 보인다.
        summary=[scrub(line) for line in lines],
        full=full,
        signature=_signature(type(deepest).__name__, where),
        filename="traceback.txt",
        context=tuple(context),
    )


def _signature(kind: str, where: str) -> str:
    digest = hashlib.sha256(f"{kind}|{where}".encode()).hexdigest()[:10]
    return f"{kind}:{digest}"


#: 실행 출력의 **끝**에서 요약에 끌어올리는 줄 수. 끝을 쓰는 이유: 실패 사유는 보통 마지막에
#: 적힌다. 전문은 첨부에 그대로 있으므로 이 수는 "요약에 몇 줄까지 보일까"만 정한다.
OUTPUT_TAIL_LINES: Final = 8


def command_report(
    *,
    command: str,
    exit_code: int,
    stdout: str,
    stderr: str,
    scrub: Scrubber = redact,
    context: tuple[str, ...] = (),
) -> IncidentReport:
    """다른 기계에서 돌린 명령의 실패를 보고로 바꾼다.

    ## 왜 이것이 따로 필요한가

    원격 실행의 실패는 **이 프로세스의 예외가 아니다** — 종료 코드와 두 출력만 있다. 그래서
    역추적을 만들 수 없고, 대신 그 출력이 유일한 증거다. 그것을 버리던 것이 "종료 코드 1로
    끝났다"만 오던 원인이었다.

    표준 오류를 먼저 보는 이유: 파이썬은 역추적을 그쪽에 쓴다. 컨테이너 안에서 터진 예외의
    역추적이 통째로 거기 들어 있고, 그것이 사실상 이 보고의 역추적이다.
    """
    tail = [line for line in (stderr or stdout).strip().splitlines() if line.strip()]
    lines = [f"종료 코드: {exit_code}", f"명령: {_short(scrub(command))}"]
    if tail:
        lines.append("")
        lines.extend(_short(scrub(line)) for line in tail[-OUTPUT_TAIL_LINES:])
    full = scrub(
        NEWLINE.join(
            [
                *context,
                f"명령: {command}",
                f"종료 코드: {exit_code}",
                "",
                "--- 표준 출력 ---",
                stdout.strip() or "(없음)",
                "",
                "--- 표준 오류 ---",
                stderr.strip() or "(없음)",
            ]
        )
    )[:MAX_FULL_TEXT]
    marker = tail[-1] if tail else f"exit:{exit_code}"
    return IncidentReport(
        summary=lines,
        full=full,
        signature=_signature("CommandFailure", _short(marker, 120)),
        filename="command-output.txt",
        context=tuple(context),
    )


#: 사유 표 한 줄의 길이 상한. 요약 한 줄과 같은 자리에 쓰이므로 같은 값을 쓴다 — 따로 두면
#: 어떤 줄은 상자에서 잘리고 어떤 줄은 살아남아, 길이가 내용의 함수가 아니라 자리의 함수가 된다.
MAX_REASON_LINE: Final = MAX_SUMMARY_LINE


def failure_lines(kinds: object, truncated: object) -> list[str]:
    """실패 사유 표를 **사람이 읽는 줄들**로 바꾼다 — 알림 전부가 쓰는 한 자리.

    ## 왜 여기인가

    이 서식은 색인 배선 안에 색인 전용으로 살았다. 그러면 같은 모양을 쓰려는 다음 알림(수집·
    마케팅·자동 수정)이 자기 모듈에 베껴 적고, 베낀 것은 한쪽만 고쳐진다 — 그 어긋남은 "어떤
    알림에는 단계가 없다"로만 드러난다. 담는 모양은 저장소 코드가 소유하고
    (`src/core/services/search_failures.py`), **보이는 모양은 여기가 소유한다.** 두 모듈이
    서로를 불러올 수 없어서(오케스트레이터 환경에는 저장소 의존성이 없다) 자리가 갈린 것이고,
    갈린 자리마다 하나씩만 있어야 한다.

    ## 한 줄에 무엇을 적는가

    종류 · 단계 · 건수 · 메시지 · 표본. **단계와 메시지가 이 함수가 생긴 이유다** — 전에는
    "실패함"에서 끝나 어디를 볼지 정할 수 없었다.

    받는 모양을 `object`로 느슨하게 두는 이유: 이 표는 오케스트레이터 작업 사이를 건너오며
    타입이 지워진다. 모양이 어긋난 값을 **버리고 빈 묶음을 돌려주지 않는다** — 빈 묶음은
    "실패가 없었다"로 읽히므로, 읽을 수 없는 칸만 건너뛰고 읽은 것은 싣는다.
    """
    lines: list[str] = []
    for one in kinds if isinstance(kinds, list) else ():
        if not isinstance(one, dict):
            continue
        head = f"- {one.get('kind', '?')} ({one.get('stage', '?')} 단계) {one.get('count', 0)}건"
        if message := str(one.get("message") or ""):
            head += f" — {message}"
        if samples := [str(s) for s in one.get("samples") or ()]:
            head += f" 예: {', '.join(samples)}"
        lines.append(_short(head, MAX_REASON_LINE))
    # 잘린 사실을 적는다. 적지 않으면 읽는 사람이 **이게 전부라고 믿는다.**
    if isinstance(truncated, int) and truncated:
        lines.append(f"- 그 밖에 {truncated}종류가 더 있다(요약에서 잘렸다)")
    return lines


def reason_report(
    *,
    lead: list[str],
    sections: list[tuple[str, list[str]]],
    signature_kind: str,
    signature_mark: str,
    filename: str,
    context: tuple[str, ...] = (),
) -> IncidentReport:
    """수치와 사유만 있는 사건을 보고로 바꾼다 — **역추적이 없는** 사건용.

    `exception_report`·`command_report`와 나란히 두는 셋째 길이다. 앞의 둘은 증거가 역추적이나
    실행 출력이지만, 포기처럼 "회차가 정상으로 끝났는데 사람이 손대야 하는" 사건에는 그 둘이
    없다. 증거가 수치와 사유 표뿐이고, 그래도 **상자에 들어가지 않는 양**이 된다.

    `lead`는 상자에 **끝까지 남는 본론**이고, `sections`는 넘칠 때 첨부로 밀려나는 겹들이다.
    아무것도 버리지 않는다 — 상자에 못 들어간 것은 전문 파일에 그대로 있다. 버리는 쪽을 고르면
    "알림은 짧지만 사후 조회도 못 하는" 상태가 되고, 그것은 이 모듈이 생긴 이유와 반대다.
    """
    full_lines: list[str] = [*context, *lead]
    for heading, body in sections:
        if not body:
            continue
        full_lines.extend(["", f"--- {heading} ---", *body])
    return IncidentReport(
        summary=[_short(line) for line in lead],
        full=NEWLINE.join(full_lines)[:MAX_FULL_TEXT],
        signature=_signature(signature_kind, _short(signature_mark, 120)),
        filename=filename,
        context=tuple(context),
    )
