"""
실패를 사람에게 보낸다 — 웹훅 하나로.

## 왜 표준 라이브러리만 쓰는가

보내는 쪽이 둘이다: DAG 작업과, 밖에서 도는 배포 검증. DAG 작업은 **이 저장소의 의존성을 쓸 수
없다**(오케스트레이터 환경이 따로다 — `requirements-airflow.txt` 참고). 그래서 두 쪽이 같은
코드를 쓰려면 표준 라이브러리로만 만들어야 한다. 같은 일을 두 벌 만들면 한쪽만 고쳐진다.

## 보내기 실패가 작업을 실패시키지 않는다

알림은 **결과를 알리는 수단**이고 결과 자체가 아니다. 웹훅이 죽었다고 수집 회차를 실패로
기록하면, 고칠 곳이 아닌 곳에 빨간불이 켜지고 "수집이 실패했다"는 거짓이 이력에 남는다.
그래서 보내기 결과를 **값으로 돌려준다** — 부르는 쪽이 로그에 남기고 넘어간다.

## 한 눈에 읽히게 보내되, 평문도 함께 보낸다

받는 쪽이 디스코드면 색과 제목이 붙은 상자(embed)로 읽는 것이 훨씬 빠르다 — 실패인지 경고인지
성공인지를 글을 읽기 전에 안다. 그런데 상자만 보내면 **그 모양을 모르는 받는 쪽에는 아무것도
보이지 않는다.** 그래서 한 줄 평문을 함께 보낸다: 상자를 아는 쪽은 상자로 읽고, 모르는 쪽은 그
한 줄로 읽는다. 받는 쪽을 바꿀 때 이 모듈을 고치지 않아도 된다.

## 주소가 없으면 조용히 꺼진다 — 그 사실을 말한다

주소를 넣지 않은 환경(로컬, CI)에서 알림을 시도하면 매번 실패가 쌓인다. 그래서 주소가 비면
아무것도 하지 않는다. 다만 **꺼진 것과 보낸 것을 구별해서 돌려준다** — 구별하지 않으면 "실패가
없다"와 "알림이 꺼져 있었다"를 읽는 사람이 가를 수 없고, 꺼진 줄 모르고 조용한 화면을 믿게 된다.
"""

from __future__ import annotations

import http.client
import json
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from logging import Logger
from typing import Final

from scripts.orchestration import error_events, repair_events, trace
from scripts.orchestration.diagnostics import NEWLINE, IncidentReport, exception_report, redact
from scripts.orchestration.error_events import ErrorEvents
from scripts.orchestration.incidents import record

#: 받는 쪽이 한 번에 받는 글의 길이 상한. 넘기면 보내기가 거절된다.
#:
#: 자르는 쪽을 택한 이유: 길다는 이유로 **아무것도 보내지 않는 쪽**이 더 나쁘다. 실패가
#: 열세 소스에서 한꺼번에 나면 그 글이 길어지는데, 그때가 바로 알림이 필요한 순간이다.
MAX_CONTENT = 1900

#: 잘렸다는 사실을 남기는 꼬리. 잘린 글을 전부로 읽으면 남은 실패를 못 본다.
TRUNCATION_MARK: Final = "\n… (줄임)"

#: 한 줄 안에서 자를 때 쓰는 표시 — **개행이 없다.**
#:
#: 개행이 든 표시를 한 줄에 붙이면 그 줄이 두 줄로 쪼개지고, 받는 쪽 모양을 만드는 자리에서
#: "여러 줄이면 첫 줄을 머리말로 올린다"는 규칙이 걸려 **본문이 표시 몇 글자만 남는다.**
#: 실제로 5000자 한 줄을 넣으면 본문이 6자가 되어 3000자 가까이 조용히 사라졌다.
INLINE_TRUNCATION_MARK: Final = " … (줄임)"

#: 보내기에 쓰는 제한 시간(초). 오래 매달려 있으면 작업이 끝나지 않는다.
TIMEOUT_SECONDS: Final = 10


class Delivery(Enum):
    """보내기 결과."""

    SENT = "sent"
    #: 주소가 없어 보내지 않았다. 실패가 아니다.
    DISABLED = "disabled"
    #: 보내려 했으나 실패했다. **부르는 쪽을 실패시키지 않는다.**
    FAILED = "failed"


@dataclass(frozen=True)
class LinkBases:
    """알림마다 붙는 **찾아갈 자리**의 뿌리 주소 — 오케스트레이터 화면, n8n 화면, 저장소.

    ## 왜 보낼 곳에 함께 두는가

    링크를 부르는 자리마다 붙이게 하면, 새 알림을 더한 사람이 붙이는 것을 잊고 그 알림만
    "어디를 봐야 하는지" 모르는 알림이 된다. 보내는 길목(`notify`)은 하나이므로, 뿌리 주소를
    보낼 곳에 실어 두면 **모든 알림이 같은 자리를 저절로 단다.**

    값은 읽지 않고 **받는다** — 오케스트레이터는 `dags/_config.py`, 컨테이너는 `Settings`,
    기계 감시는 그 기계의 환경 파일이 각자의 "한 곳"에서 읽어 넘긴다.
    """

    airflow: str = ""
    n8n: str = ""
    repo: str = ""

    @classmethod
    def of(cls, source: object) -> LinkBases:
        """설정 묶음(`Settings`처럼 `airflow_base_url`·`n8n_base_url`·`repo_base_url`을 가진 것)에서.

        이름으로 꺼내는 이유: 이 모듈은 저장소 설정을 불러올 수 없다(머리말 — 오케스트레이터
        환경에는 그 의존성이 없다). 그래서 모양만 맞으면 받는다.
        """
        return cls(
            airflow=str(getattr(source, "airflow_base_url", "") or ""),
            n8n=str(getattr(source, "n8n_base_url", "") or ""),
            repo=str(getattr(source, "repo_base_url", "") or ""),
        )

    @classmethod
    def from_mapping(cls, values: Mapping[str, str]) -> LinkBases:
        """환경 파일을 읽은 사전에서 — 기계 감시처럼 설정 계층 없이 도는 자리가 쓴다."""
        return cls(
            airflow=values.get("AIRFLOW_BASE_URL", ""),
            n8n=values.get("N8N_BASE_URL", ""),
            repo=values.get("REPO_BASE_URL", ""),
        )

    def homes(self) -> tuple[tuple[str, str, str], ...]:
        """(이름, 주소, 설정 키) — 알림 끝에 붙는 순서 그대로."""
        return (
            ("Airflow", self.airflow.strip().rstrip("/"), "AIRFLOW_BASE_URL"),
            ("n8n", self.n8n.strip().rstrip("/"), "N8N_BASE_URL"),
            ("저장소", self.repo.strip().rstrip("/"), "REPO_BASE_URL"),
        )


@dataclass(frozen=True)
class WebhookTarget:
    """보낼 곳. 주소가 비면 꺼진 것이다."""

    url: str
    #: 모든 알림 끝에 붙는 뿌리 주소. 비어 있으면 "비어 있다"고 적는다(`home_lines`).
    bases: LinkBases = field(default_factory=LinkBases)
    #: 실패 알림을 오류 추적의 사건으로도 남길 곳. 비면 남기지 않는다. API 서버는 비워 둔다 — 자기
    #: 구현이 예외 객체에서 더 자세한 사건을 이미 남긴다.
    errors: ErrorEvents = field(default_factory=ErrorEvents)

    @classmethod
    def of(cls, source: object, *, url: str = "") -> WebhookTarget:
        """설정 묶음에서 보낼 곳·찾아갈 자리·사건을 남길 곳을 함께 만든다."""
        return cls(
            url=url or str(getattr(source, "failure_webhook_url", "") or ""),
            bases=LinkBases.of(source),
            errors=ErrorEvents.of(source),
        )

    @property
    def enabled(self) -> bool:
        return bool(self.url.strip())


class Severity(Enum):
    """그 알림이 **무엇인가.** 색과 머리말이 여기서 나온다.

    왜 값으로 두는가: 색을 부르는 쪽에서 정하게 하면 자리마다 다른 색이 붙고, 그러면 색이
    아무 뜻도 갖지 않는다 — 받는 사람이 색을 보고 판단할 수 없게 된다.
    """

    #: 사람이 손을 써야 한다.
    FAILURE = "failure"
    #: 알아야 하지만 회차는 끝났다(미뤄짐, 포기, 큐에 남음).
    WARNING = "warning"
    #: 끝났다는 사실만 알린다.
    SUCCESS = "success"


#: 심각도별 상자 색과 앞머리.
#:
#: 글자를 함께 두는 이유: 색을 못 보는 경우(평문으로 읽는 받는 쪽, 색각 차이)에도 **같은 구분이
#: 전달되어야** 한다. 색만 두면 그 구분이 일부 사람에게 사라진다.
_PRESENTATION: Final[dict[Severity, tuple[int, str]]] = {
    Severity.FAILURE: (0xD93025, "[실패]"),
    Severity.WARNING: (0xF9AB00, "[경고]"),
    Severity.SUCCESS: (0x1E8E3E, "[완료]"),
}

#: 상자 본문의 길이 상한.
#:
#: `MAX_CONTENT`와 숫자가 다른 이유: 받는 쪽이 평문과 상자에 **서로 다른 상한**을 둔다. 같은
#: 것에 숫자가 둘인 것이 아니라, 서로 다른 두 제약이다.
MAX_DESCRIPTION: Final = 3900


def _truncated(body: str, limit: int, mark: str = TRUNCATION_MARK) -> str:
    """상한을 넘기면 자르고 **잘렸다는 사실을 남긴다.**

    자르는 쪽을 택한 이유는 `MAX_CONTENT`에 적혀 있다 — 길다는 이유로 아무것도 보내지 않는
    쪽이 더 나쁘다.
    """
    if len(body) <= limit:
        return body
    return body[: limit - len(mark)] + mark


def home_lines(bases: LinkBases, lines: Sequence[str]) -> list[str]:
    """알림 끝에 붙일 뿌리 주소 줄들.

    **이미 본문에 그 시스템의 주소가 있으면 다시 적지 않는다** — 회차 보고는 그 회차의 화면
    주소를 이미 들고 있고, 같은 곳을 두 번 적으면 어느 것이 그 회차인지 헷갈린다. 비어 있는
    주소는 지우지 않고 **비어 있다고** 적는다(이유는 `Link` 머리말). 본문이 이미 그 키 이름을
    말했으면(회차 보고의 빈 링크 줄) 다시 적지 않는다.
    """
    text = NEWLINE.join(lines)
    written: list[str] = []
    for label, url, key in bases.homes():
        if url and url in text:
            continue
        if not url and key in text:
            continue
        written.append(
            f"- {label}: {url}"
            if url
            else f"- {label}: 주소 설정이 비어 있다({key}를 비밀값 저장소에 넣으면 링크가 붙는다)"
        )
    return ["**찾아갈 자리**", *written] if written else []


def build_content(title: str, lines: list[str]) -> str:
    """평문으로 읽는 받는 쪽에 보낼 글."""
    return _truncated("\n".join([f"**{title}**", *lines]), MAX_CONTENT)


def build_payload(
    title: str,
    lines: list[str],
    severity: Severity,
    *,
    trace_id: str = "",
    signature: str = "",
    tail: Sequence[str] = (),
) -> dict[str, object]:
    """보낼 몸통 — 상자와 평문을 **함께** 담되, 같은 글을 두 번 적지 않는다.

    평문은 한 줄로 줄인다. 상자를 아는 받는 쪽에서는 그 한 줄이 상자 위에 짧게 붙고, 모르는
    쪽에서는 그것만 보인다. 자세한 내용은 상자 본문에 둔다.

    ## 왜 상자에 제목을 다시 적지 않는가

    전에는 평문과 상자가 **같은 제목을 각각** 들고 있었다. 받는 쪽은 둘을 위아래로 나란히
    보여 주므로 화면에는 같은 줄이 두 번 찍혔고, 실제로 그것이 "알림이 똑같은 말을 두 번
    한다"는 모습으로 보였다. 그 반복은 읽는 사람의 눈에 **내용이 없다**는 인상을 준다.

    그래서 제목은 평문 한 줄이 갖고, 상자는 **알맹이만** 갖는다. 평문 한 줄에 첫 사유를 함께
    붙이는 이유: 상자를 보여 주지 않는 받는 쪽에서도 "무엇이 왜"까지는 읽혀야 한다.

    꼬리말에 식별자를 적는 이유: 그 글자로 기계 안의 로그와 감사 기록을 찾는다. 알림만으로
    상황을 파악한다는 목표는 **찾아갈 손잡이**가 함께 와야 성립한다.
    """
    color, prefix = _PRESENTATION[severity]
    headline = f"{prefix} {title}"
    body = list(lines)
    # 첫 줄을 평문으로 **올려 보낸다**(상자에서는 뺀다). 둘 다 들고 있으면 받는 쪽이 평문과
    # 상자를 위아래로 보여 주므로 그 줄이 화면에 두 번 찍힌다 — 실제로 그렇게 보였고, 그
    # 반복은 읽는 사람에게 "알림이 같은 말을 두 번 한다"는 인상을 준다.
    #
    # 줄이 하나뿐이면 올리지 않는다: 상자 본문이 비면 받는 쪽이 그 상자를 거절한다.
    #
    # **들어갈 때만 올린다.** 올린 줄은 상자에서 빠지고 평문은 `MAX_CONTENT`에서 잘리므로,
    # 긴 줄을 올리면 그 줄의 뒷부분이 어디에도 남지 않는다 — 플랫폼이 거절 사유를 길게
    # 돌려준 날 실제로 그 사유의 뒷부분이 사라졌다(2500자 줄이 1900자로 잘렸다).
    first = body[0].strip() if body else ""
    promoted = f"{headline} — {first}"
    if len(body) > 1 and first and len(promoted) <= MAX_CONTENT:
        headline = promoted
        body = body[1:]
    footer = " · ".join(
        part for part in (f"추적 {trace_id}" if trace_id else "", signature) if part
    )
    # 꼬리(찾아갈 자리)는 머리말 올리기 **뒤에** 붙인다 — 앞에 섞이면 본문이 한 줄뿐인 알림에서
    # "찾아갈 자리"라는 소제목이 머리말로 올라간다. 본문이 길어 잘려도 꼬리는 남긴다: 잘린
    # 알림일수록 찾아갈 곳이 필요하다.
    tail_text = NEWLINE.join(tail)
    room = MAX_DESCRIPTION - (len(tail_text) + 1 if tail_text else 0)
    main = _truncated(NEWLINE.join(body) or title, room)
    embed: dict[str, object] = {
        "description": NEWLINE.join(part for part in (main, tail_text) if part),
        "color": color,
    }
    if footer:
        embed["footer"] = {"text": _truncated(footer, 2000)}
    return {"content": _truncated(headline, MAX_CONTENT), "embeds": [embed]}


@dataclass(frozen=True)
class Attachment:
    """알림과 함께 보내는 파일 하나.

    ## 왜 첨부인가

    역추적과 실행 출력은 상자의 길이 상한에 들어가지 않는다. 잘라 보내면 **하필 잘린 자리가
    원인**일 수 있고, 그러면 알림을 읽고도 기계에 접속해야 한다 — 그 수고를 없애는 것이 이
    알림의 목적이었다.

    글자만 담는다(이진 파일을 담지 않는다): 보낼 것이 로그와 역추적뿐이고, 이진을 허용하면
    이 자리가 "무엇이든 보내는 통로"가 되어 비밀값이 섞여 나갈 길이 늘어난다.
    """

    name: str
    text: str

    def encoded(self) -> bytes:
        return self.text.encode("utf-8")


#: 보내는 쪽을 밝히는 이름. **이것이 없으면 받는 쪽이 거절한다.**
#:
#: 실제로 그랬다: 이 저장소의 알림은 한 번도 도착한 적이 없었다. 받는 쪽 앞단(CDN)이 기본
#: `User-Agent`를 막아 `HTTP 403 error code 1010`으로 거절했고, 보내는 쪽은 그것을 "보내기
#: 실패"로만 기록했다 — 수집·배포·검증의 모든 알림이 조용히 사라졌고, 채널이 비어 있어서
#: 사람은 "알릴 일이 없었다"로 읽었다.
#:
#: 이름에 저장소·사람·연락처를 적지 않는다. 받는 쪽이 요구하는 것은 "자동 클라이언트임을
#: 밝히는 이름"이고, 그 이상은 바깥에 내보낼 이유가 없다.
USER_AGENT: Final = "alert-relay/1.0"


#: 받는 쪽이 "지금은 너무 많다"고 돌려줄 때의 상태 코드.
TOO_MANY_REQUESTS: Final = 429

#: 받는 쪽이 거절했을 때 다시 보내는 횟수.
#:
#: ## 왜 다시 보내야 하는가
#:
#: 이 저장소는 **묶지 않고 전부 보내기로** 정했다 — 사건을 하나도 놓지 않는 쪽을 택했다. 그
#: 선택의 대가가 이것이다: 의존 하나가 죽으면 같은 실패가 몰아치고, 받는 쪽이 속도 제한으로
#: 거절하기 시작한다. 거절을 "보내기 실패"로만 적으면 **전부 보내기로 한 결정이 전부 잃기로
#: 바뀐다.**
#:
#: 그래서 거절을 받으면 받는 쪽이 말해 준 시간만큼 기다렸다가 다시 보낸다. 묶기는 보내는 쪽의
#: 판단이고 이것은 받는 쪽의 요구라 성격이 다르다 — 사건은 그대로 다 나간다.
RETRY_LIMIT: Final = 3

#: 한 건에 기다릴 수 있는 시간의 총합(초). 넘기면 포기한다 — 알림 하나 때문에 회차가 끝나지
#: 않으면, 고치려던 문제보다 큰 문제가 된다.
MAX_RETRY_WAIT_SECONDS: Final = 8.0

#: 받는 쪽이 기다릴 시간을 말해 주지 않을 때 기다리는 시간(초).
DEFAULT_RETRY_WAIT_SECONDS: Final = 1.0


def _multipart(
    payload: dict[str, object], attachments: tuple[Attachment, ...]
) -> tuple[str, bytes]:
    """몸통과 파일들을 한 요청에 담는다.

    손으로 조립하는 이유: 이 모듈은 표준 라이브러리만 쓴다(머리말 참고). 표준 라이브러리에는
    multipart를 만드는 자리가 없다.

    경계 글자를 무작위로 만드는 이유: 그 글자가 본문 어딘가에 실제로 들어 있으면 받는 쪽이
    파일을 그 자리에서 끊는다. 역추적에는 무엇이든 들어올 수 있으므로 고정값을 쓸 수 없다.
    """
    boundary = f"----taco{uuid.uuid4().hex}"
    parts: list[bytes] = []
    marker = f"--{boundary}\r\n".encode()
    parts.append(marker)
    parts.append(b'Content-Disposition: form-data; name="payload_json"\r\n')
    parts.append(b"Content-Type: application/json\r\n\r\n")
    parts.append(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    parts.append(b"\r\n")
    for index, attachment in enumerate(attachments):
        parts.append(marker)
        disposition = (
            f'Content-Disposition: form-data; name="files[{index}]"; '
            f'filename="{attachment.name}"\r\n'
        )
        parts.append(disposition.encode("utf-8"))
        parts.append(b"Content-Type: text/plain; charset=utf-8\r\n\r\n")
        parts.append(attachment.encoded())
        parts.append(b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return f"multipart/form-data; boundary={boundary}", b"".join(parts)


def _post(url: str, payload: dict[str, object], attachments: tuple[Attachment, ...] = ()) -> None:
    if attachments:
        content_type, body = _multipart(payload, attachments)
    else:
        content_type = "application/json"
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(  # noqa: S310 - 주소는 배포 환경이 넣는 값이다
        url,
        data=body,
        headers={"Content-Type": content_type, "User-Agent": USER_AGENT},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS):  # noqa: S310
        return


#: 받는 쪽의 5xx부터는 다시 보낸다.
SERVER_ERROR: Final = 500

#: 받는 쪽이 0초를 말했을 때 실제로 기다리는 시간. 0으로 다시 보내면 같은 거절을 받는다.
MIN_RETRY_WAIT_SECONDS: Final = 1.0


def _retry_after(error: urllib.error.HTTPError) -> float:
    """받는 쪽이 말해 준 대기 시간(초). 말해 주지 않았으면 기본값."""
    header = error.headers.get("Retry-After") if error.headers else None
    try:
        return max(float(header or DEFAULT_RETRY_WAIT_SECONDS), 0.0)
    except (TypeError, ValueError):
        return DEFAULT_RETRY_WAIT_SECONDS


def notify(
    target: WebhookTarget,
    title: str,
    lines: list[str],
    severity: Severity = Severity.FAILURE,
    *,
    attachments: tuple[Attachment, ...] = (),
    trace_id: str = "",
    signature: str = "",
    track: bool | None = None,
    sleep=time.sleep,
) -> Delivery:
    """알림을 보낸다. **예외를 올리지 않는다** — 이유는 머리말에 있다.

    실패 알림은 오류 추적의 사건으로도 남고 그 주소가 본문에 붙는다(`error_events.py`). `track`을
    주면 심각도와 관계없이 그 값을 따른다 — 경고로 보내지만 고장인 것(멈춘 컨테이너)이 있고, 경고이지만
    고장이 아닌 것(하루 요약)이 있다. 웹훅 주소가 비어 있어도 사건은 남긴다: 둘은 서로의 전제가 아니다.

    심각도의 기본값이 실패인 이유: 지금 부르는 자리가 전부 실패를 알리고, 기본값이 그보다
    약하면 **실제 실패가 경고로 보이는** 쪽으로 조용히 기울어진다.

    기다리는 함수를 인자로 받는 이유: 시험이 실제로 기다리면 그 시험이 느려지고, 느린 시험은
    결국 지워진다.
    """
    # **여기서 가린다.** 비밀값을 지우는 자리를 보내는 길목 하나로 둔다.
    #
    # 왜 부르는 쪽에 맡기지 않는가: 맡겨 봤고, 세 길 중 둘이 잊었다. 사고 보고만 가리기를
    # 지나갔고, 발행 회차의 보고와 침묵 알림은 그대로 나갔다 — 그 보고에는 상대 서버가
    # 돌려준 메시지가 실리고, 그 메시지에는 요청 주소가 질의 문자열째로 들어온다.
    #
    # 잊어서 새는 쪽과 두 번 가려서 손해 보는 쪽 중, 두 번 가리는 쪽을 고른다(이미 가려진
    # 글을 다시 가려도 바뀌는 것이 없다).
    # 뿌리 주소는 **보내는 길목에서** 붙인다 — 부르는 자리에 맡기면 새 알림이 잊는다.
    tail = [redact(line) for line in home_lines(target.bases, [title, *lines])]
    safe_lines = [redact(line) for line in lines]
    # 붙임도 가린다. 가리기가 **길목 하나**라고 적어 두고 실제로는 몸통만 덮고 있었다 —
    # 발행 회차의 붙임에는 보고 전문이 들어가고, 그 전문에는 어떤 예외든 그 글자 그대로
    # 실린다(접속 문자열을 든 드라이버 오류가 그 자리에 온다). 같은 글자가 몸통에서는
    # 가려지고 붙임에서는 그대로 나가던 상태였다.
    safe_files = tuple(Attachment(name=one.name, text=redact(one.text)) for one in attachments)
    # 사건의 주소는 **맨 위**에 둔다. 본문이 상한에 걸려 잘려도 이 줄은 남아야 한다.
    if severity is Severity.FAILURE if track is None else track:
        tracked = error_events.record(
            target.errors,
            redact(title),
            safe_lines,
            files=[(one.name, one.text) for one in safe_files],
            trace_id=trace_id,
            signature=signature,
            reuse=track is None,
        )
        safe_lines = [*safe_lines[:1], *tracked, *safe_lines[1:]]
    if not target.enabled:
        return Delivery.DISABLED
    payload = build_payload(
        redact(title), safe_lines, severity, trace_id=trace_id, signature=signature, tail=tail
    )
    waited = 0.0
    for attempt in range(RETRY_LIMIT):
        try:
            _post(target.url.strip(), payload, safe_files)
        except urllib.error.HTTPError as error:
            # 거절된 응답도 **닫는다.** 닫지 않으면 거절 한 번에 소켓 하나가 남고, 하루에
            # 여러 번 거절되는 상태(키가 틀렸다, 한도를 넘었다)가 그대로 누적된다.
            error.close()
            # 429만 다시 보내던 자리. 받는 쪽의 5xx는 **일시적인 쪽이 보통**인데 한 번에
            # 포기했다 — 그러면 그 순간의 사건이 아무에게도 가지 않는다("하나도 놓지 않는다"가
            # 깨지는 자리다). 4xx는 다시 보내도 같은 답이 오므로 그대로 포기한다.
            retryable = error.code == TOO_MANY_REQUESTS or error.code >= SERVER_ERROR
            if not retryable or attempt == RETRY_LIMIT - 1:
                return Delivery.FAILED
            pause = _retry_after(error)
            # 받는 쪽이 **남은 예산보다 긴 시간**을 말하면 포기한다. 예산만큼만 기다렸다가 다시
            # 보내면 같은 거절을 받을 것이 뻔하고, 그 사이 회차는 알림 하나에 붙들린다 —
            # 고치려던 문제보다 큰 문제가 된다.
            # 0초를 **포기로 읽지 않는다.** 받는 쪽이 1초 미만 버킷을 0으로 적으면
            # "다시 보내도 된다"는 뜻인데, 그것을 치명으로 읽어 알림을 버렸다.
            #
            # 0일 때만 바닥을 쓴다. 0.01초처럼 **작지만 말해 준 값**을 늘리면 그 말을 무시하는
            # 것이 되고, 받는 쪽이 아는 자기 사정을 보내는 쪽이 덮어쓰는 셈이다.
            if pause <= 0:
                pause = MIN_RETRY_WAIT_SECONDS
            if waited + pause > MAX_RETRY_WAIT_SECONDS:
                return Delivery.FAILED
            waited += pause
            sleep(pause)
        # `HTTPException`을 함께 잡는 이유: 응답을 받는 중에 연결이 끊기면
        # (`BadStatusLine`·`IncompleteRead`) 그 예외는 `OSError`가 **아니다.** 그러면 이
        # 함수가 "예외를 올리지 않는다"는 약속을 깨고 부르는 쪽을 통째로 멈춘다 — 발행 회차에서는
        # 그 멈춤이 보고와 쪽지를 건너뛰게 만들어, 올라간 글이 한 번 더 올라가는 데까지 간다.
        except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException):
            return Delivery.FAILED
        else:
            return Delivery.SENT
    return Delivery.FAILED


def notify_incident(
    target: WebhookTarget,
    title: str,
    report: IncidentReport,
    severity: Severity = Severity.FAILURE,
    *,
    trace_id: str = "",
    lead: list[str] | None = None,
    sleep=time.sleep,
) -> Delivery:
    """사고 보고 하나를 보낸다 — 요약은 상자에, 전문은 **파일로**.

    `lead`가 맨 앞에 오는 이유: 평문 한 줄(상자를 보여 주지 않는 받는 쪽이 읽는 유일한 줄)에
    **첫 줄**이 붙는다. 사람이 적은 사유가 "종류: KeyError"보다 먼저 와야 그 한 줄이 쓸모 있다.

    이 함수가 있는 이유: 요약과 전문을 가르고 첨부 이름을 붙이는 일이 부르는 자리마다 똑같이
    반복된다. 자리마다 적으면 어느 자리에서는 전문을 빠뜨리게 되고, 그 자리의 알림만 전과
    똑같이 쓸모없어진다 — 그 실패는 그 자리의 고장이 날 때까지 드러나지 않는다.
    """
    return notify(
        target,
        title,
        [*(lead or []), *report.summary],
        severity,
        attachments=(Attachment(name=report.filename, text=report.full),),
        trace_id=trace_id,
        signature=report.signature,
        sleep=sleep,
    )


def history_lines(
    report: IncidentReport | None,
    title: str,
    *,
    dag: str = "",
    task: str = "",
    trace_id: str = "",
) -> list[str]:
    """이 고장이 **몇 번째인지** 적어 둔 한 줄(처음이면 빈 목록).

    여기서 세는 이유: 알림을 보내는 모든 자리가 이 모듈을 지난다. 부르는 자리마다 세면 어느
    자리의 고장만 세어지지 않고, 그 누락은 "왜 저 알림에는 횟수가 없지"로만 드러난다.

    지문이 없는 사고(예외를 꺼내지 못한 경우)는 세지 않는다 — 묶을 기준이 없으면 숫자가
    "알림이 몇 통 왔나"가 되고, 그것은 이미 채널이 말해 준다.
    """
    if report is None:
        return []
    occurrence = record(
        signature=report.signature, title=title, dag=dag, task=task, trace_id=trace_id
    )
    return [occurrence.headline] if occurrence.headline else []


class AlreadyReported(RuntimeError):
    """이 실패는 **이미 알렸다** — 작업을 실패로 올리기만 하면 된다.

    ## 왜 보통 예외와 갈라야 하는가

    판정하는 작업은 알림을 보낸 **뒤에** 실패로 올린다(먼저 올리면 그 자리에서 끝나 알림이
    나가지 않는다). 그런데 그 올림이 작업을 실패시키므로 `on_failure_callback`도 깨어나고,
    그쪽이 같은 실패를 **두 번째로** 알린다.

    두 번 오는 것보다 나쁜 것은 두 번째 글이 **사실과 다르다**는 점이다: 그쪽은
    "판정까지 가지 못했다"고 적는데, 방금 판정이 돌아 첫 알림을 보냈다. 받는 사람은 같은
    고장을 두 개로 읽거나, 둘 중 어느 쪽이 맞는지 가리는 데 시간을 쓴다.

    그래서 표식을 예외의 **종류**로 둔다. 글자를 맞춰 보는 쪽(사유가 같은지)은 사유 문장을
    고치는 날 조용히 깨진다.
    """


def fail_with_alert(
    target: WebhookTarget,
    title: str,
    reason: str,
    logger: Logger,
    *,
    report: IncidentReport | None = None,
    trace_id: str = "",
    dag: str = "",
    task: str = "",
    event: dict | None = None,
) -> None:
    """사유가 있으면 **보내고 나서** 실패로 올린다. 없으면 아무것도 하지 않는다.

    ## 왜 이 순서가 한 곳에 있어야 하는가

    순서를 틀리면 알림이 나가지 않는다 — 먼저 올리면 그 작업이 그 자리에서 끝난다. 그런데 이
    순서는 **판정하는 모든 자리에서 반복된다**(수집·색인·전수 색인). 자리마다 적으면 자리마다
    틀릴 수 있고, 그걸 막으려면 자리마다 검사를 둬야 한다.

    여기 두면 **한 곳만 맞으면 된다.** 부르는 쪽은 사유를 만들고 넘기기만 하므로 배선에 분기가
    생기지 않는다 — 배선에 판단이 쌓이는 것을 막는 규칙과도 맞는다.

    보내기 결과를 로그에 남기는 이유: 주소가 비면 조용히 꺼지므로, 꺼진 줄 모르고 "실패가
    없다"고 읽는 일을 막아야 한다.

    올리는 예외가 `AlreadyReported`인 이유: 이 올림이 작업을 실패시켜
    `on_failure_callback`을 깨우고, 표식이 없으면 그쪽이 같은 실패를 두 번째로 알린다.

    사고 보고를 받을 수 있게 한 이유: 사유 한 줄은 **무엇이 실패했는가**만 말한다. 왜 실패했는지
    (그 기계에서 터진 역추적, 실행 출력)는 보고가 들고 있고, 그것이 붙지 않으면 알림을 받고도
    기계에 접속해야 한다.
    """
    if not reason:
        return
    # 기계용 이벤트를 **같은 자리에서** 발행한다. 판정하는 작업은 실패를 예외로 올리지 않고
    # 문장으로 알리므로, 발행이 예외 경로에만 있으면 고치려던 고장이 기계에 영원히 도달하지
    # 않는다. 문구를 되읽는 대신 부르는 쪽이 아는 사실을 값으로 받는다 — 문구 파싱은 문구를
    # 다듬는 날 조용히 깨진다.
    if event:
        repair_events.publish({**event, "trace_id": trace_id, "dag": dag or "", "task": task or ""})
    lead = [reason, *history_lines(report, title, dag=dag, task=task, trace_id=trace_id)]
    if report is None:
        delivery = notify(target, title, lead, trace_id=trace_id)
    else:
        delivery = notify_incident(target, title, report, lead=lead, trace_id=trace_id)
    log_incident(logger, title, lead, report, trace_id=trace_id, delivery=delivery)
    raise AlreadyReported(reason)


def log_incident(
    logger: Logger,
    title: str,
    lines: list[str],
    report: IncidentReport | None,
    *,
    trace_id: str,
    delivery: Delivery,
) -> None:
    """알림으로 나간 것과 **같은 내용을 작업 로그에도** 남긴다.

    ## 왜 두 곳에 같은 글을 적는가

    "한 사실 한 소유자"의 예외처럼 보이지만 아니다 — 사실의 소유자는 보고(`IncidentReport`)
    하나이고, 이것은 그 하나를 **두 경로로 내보내는** 일이다.

    그 두 경로가 둘 다 필요한 이유는 보는 사람이 다르기 때문이다. 오케스트레이터 화면과 기계의
    컨테이너 로그는 **작업 로그만** 보여 준다. 전문을 알림에만 실으면 화면을 보는 사람은 "종료
    코드 1로 끝났다"까지만 읽고, 알림을 못 본 사람은 사유에 닿을 길이 아예 없다.

    실제로 그랬다: 색인 회차가 아홉 번 실패하는 동안 화면에는 사유가 한 줄도 없었고, 진짜
    사유(`cd: … Permission denied`)는 **디스코드 첨부에만** 있었다. 화면을 보는 운영자와 알림을
    받는 사람이 서로 다른 것을 알고 있는 상태가 나흘 이어졌다.

    ## 왜 ERROR인가, 왜 한 덩어리인가

    수준을 낮추면 운영 로그 설정에서 걸러질 수 있다 — 사람이 손을 써야 하는 일이므로 그 수준이
    맞다. 그리고 전문을 여러 줄로 나눠 적으면 로그 수집이 **한 사고를 여러 기록으로 쪼갠다**.
    한 번의 호출로 한 덩어리를 적어 그 사고가 화면에서 한 묶음으로 보이게 한다.

    추적 식별자와 지문을 머리에 적는 이유: 알림에 적힌 그 글자로 화면의 이 자리를 찾아야 한다.
    글자가 한쪽에만 있으면 둘을 이을 수 없다.
    """
    head = f"[사고] {title} · 추적 {trace_id or trace.UNKNOWN} · 알림 {delivery.value}"
    body = [head, *lines]
    if report is not None:
        body += [f"지문 {report.signature}", *report.summary, "--- 전문 ---", report.full]
    logger.error(NEWLINE.join(body))


def crash_alert(target: WebhookTarget, logger: Logger, *, publish: bool = True):
    """작업이 **예외로 죽을 때** 보낼 콜백을 만든다.

    ## 왜 판정만으로 부족한가

    알림이 판정 작업 안에만 있으면, **판정이 돌지 않는 실패는 아무 알림도 내지 않는다.** 앞
    작업이 예외로 죽으면 판정은 기본 규칙(앞이 전부 성공해야 돈다)에 따라 건너뛰어지고, 그러면
    보낼 자리가 사라진다.

    그 경로로 죽는 것이 오히려 **더 심한 실패**다: 접속 수단이 없거나 인증이 끊겼거나 제한
    시간을 넘긴 경우이고, 판정 실패(수집 결과가 나빴다)보다 손을 써야 할 일이 크다. 가장 큰
    실패 부류가 알림 밖에 있었다.

    `publish=False`로 부르는 자리: 자동 수정 고리 자신의 배선이다. 자기 실패를 발행하면 다음
    회차가 **자기 집행부를 수리 대상으로 집는다** — 고치려는 고장과 고치는 도구가 같아지는
    상태이고, 그 회차는 울타리에 걸리거나 더 나쁘게는 걸리지 않는다. 사람에게 가는 알림은
    그대로 나간다.

    오케스트레이터가 이 함수를 작업 맥락과 함께 부른다. 그 맥락에서 꺼내는 것은 **작업 이름과
    터진 예외**뿐이다 — 더 꺼내면 오케스트레이터 판 올림에 따라 깨지고, 깨진 알림은 안 오는
    알림과 같다.

    ## 왜 예외 객체까지 꺼내는가

    전에는 이름만 꺼내고 "자세한 사유는 그 작업의 로그에 있다"고 적어 보냈다. 그 글은 **알림을
    쓸모없게 만든다**: 받는 사람이 할 수 있는 일이 "로그를 보러 가라"뿐이고, 그러면 알림이 하는
    일은 깨우기뿐이다. 그런데 터진 예외는 맥락에 이미 들어 있다 — 역추적을 만들 재료가 그 자리에
    있는데도 버리고 있었다.

    꺼내지 못하면 **전처럼 보낸다.** 맥락의 모양이 바뀐 날 알림이 통째로 사라지는 쪽이 더 나쁘다.
    """

    def send(context: object) -> None:
        task_id, dag_id = _identify(context)
        title = f"{dag_id} 작업이 죽었다"
        lead = f"작업 `{task_id}`가 예외로 끝났다 — 판정까지 가지 못했다."
        trace_id = _trace_of(context, dag_id)
        # 그 회차의 화면으로 바로 가는 줄. 붙으면 끝의 "찾아갈 자리"는 Airflow를 다시 적지 않는다.
        run_url = _run_url(target.bases, context, dag_id)
        where = [f"- Airflow 회차: {run_url}"] if run_url else []
        error = _raised(context)
        if isinstance(error, AlreadyReported):
            # 판정하는 작업이 **이미 알렸다.** 여기서 또 보내면 같은 고장이 두 개로 보이고,
            # 더 나쁘게는 이 자리의 글이 "판정까지 가지 못했다"라 사실과 다르다.
            #
            # 로그에는 한 줄 남긴다 — 알림이 오지 않은 것과 **보내지 않기로 한 것**을 나중에
            # 가릴 수 있어야 한다. 그 구분이 없으면 "왜 알림이 하나뿐인가"를 다시 조사한다.
            logger.info(
                "%s: 판정이 이미 알렸으므로 죽음 알림을 보내지 않는다 (추적 %s)",
                f"{dag_id}.{task_id}",
                trace_id or "없음",
            )
            return
        # 같은 사실을 **기계용 경로로도** 낸다. 사람에게는 아래의 문장으로, 자동 수정 고리에게는
        # 값으로 — 문구를 다듬는 날 고리가 조용히 깨지는 것을 막는다(`repair_events` 머리말).
        # 발행이 실패해도 여기서 멈추지 않는다: 이 자리는 실패를 알리는 길 위다.
        if error is not None and publish:
            repair_events.publish(
                repair_events.from_exception(error, trace_id=trace_id, dag=dag_id, task=task_id)
            )
        report = (
            None
            if error is None
            else exception_report(error, context=(f"작업: {dag_id}.{task_id}", f"추적: {trace_id}"))
        )
        counted = history_lines(report, title, dag=dag_id, task=task_id, trace_id=trace_id)
        if report is None:
            delivery = notify(
                target,
                title,
                [lead, "맥락에서 예외를 꺼내지 못했다 — 그 작업의 로그를 본다.", *where],
                trace_id=trace_id,
            )
        else:
            delivery = notify_incident(
                target, title, report, lead=[lead, *counted, *where], trace_id=trace_id
            )
        # 화면이 보는 자리에도 같은 것을 남긴다 — 이유는 `log_incident`에 있다. 작성 도구가
        # 죽은 작업의 예외를 따로 적어 주기는 하지만, **그것은 이 프로세스에서 터진 예외**이고
        # 원격에서 터진 사유나 추적 식별자는 거기 없다.
        log_incident(logger, title, [lead, *counted], report, trace_id=trace_id, delivery=delivery)

    return send


def _raised(context: object) -> BaseException | None:
    """맥락에 담긴 터진 예외. 작성 도구가 실패 콜백에 넣어 준다.

    글자로 들어오는 판도 있어 그 경우는 **예외가 아닌 것으로** 본다 — 글자에서 역추적을 만들 수
    없고, 억지로 감싸면 "이 코드가 터뜨린 예외"처럼 보이는 거짓 역추적이 나간다.
    """
    if not isinstance(context, dict):
        return None
    raised = context.get("exception")
    return raised if isinstance(raised, BaseException) else None


def _run_url(bases: LinkBases, context: object, dag_id: str) -> str:
    """그 회차의 Airflow 화면 주소. 뿌리 주소나 회차 식별자가 없으면 빈 글자."""
    base = bases.airflow.strip().rstrip("/")
    if not base or not isinstance(context, dict):
        return ""
    run = context.get("run_id") or getattr(context.get("dag_run"), "run_id", "")
    if not run:
        return ""
    return f"{base}/dags/{dag_id}/runs/{urllib.parse.quote(str(run), safe='')}"


def _trace_of(context: object, dag_id: str) -> str:
    """이 회차의 추적 식별자 — 기계 안의 로그와 같은 글자여야 한다."""
    if not isinstance(context, dict):
        return trace.UNKNOWN
    run = context.get("run_id") or getattr(context.get("dag_run"), "run_id", "")
    return trace.trace_for_run(dag_id, str(run)) if run else trace.UNKNOWN


def _identify(context: object) -> tuple[str, str]:
    """작업 맥락에서 작업·DAG 이름을 꺼낸다. 꺼내지 못해도 **보내기는 한다.**

    이름을 못 읽었다는 이유로 알림을 포기하면, 맥락의 모양이 바뀐 날 알림이 통째로 사라진다 —
    그 사실은 아무것도 실패시키지 않으므로 아무도 모른다.
    """
    if isinstance(context, dict):
        instance = context.get("task_instance")
        task_id = getattr(instance, "task_id", "") or str(context.get("task", "알 수 없음"))
        dag_id = getattr(instance, "dag_id", "") or str(context.get("dag", "알 수 없음"))
        return str(task_id), str(dag_id)
    return "알 수 없음", "알 수 없음"


def readiness(target: WebhookTarget) -> str:
    """지금 알림이 켜져 있는지 사람이 읽을 한 줄.

    꺼진 이유를 **준비 상태로 내보내는** 이유: 주소가 비면 조용히 꺼지므로, 꺼진 줄 모르고
    "실패가 없다"고 읽을 수 있다. 조용한 화면이 둘 중 무엇인지 말해 주는 자리가 필요하다.
    """
    if target.enabled:
        return "알림: 켜짐"
    return "알림: 꺼짐 — 받을 주소가 설정되지 않았다. 설정하면 다시 켜진다"


# ── 자동화 내역 보고 ────────────────────────────────────────────────────────────
#
# 사람 손 없이 돈 일은 **돌았다는 사실 자체가 전달되지 않는다.** 실패만 알리면 성공한 자동화는
# 아무 흔적도 남기지 않고, 그러면 "요즘 저게 아직 도는가"를 아무도 확신하지 못한다.
#
# 그래서 알림 하나로 **무슨 작업이 무슨 내용으로 진행됐는지**까지 읽히게 한다. 셋이 필요하다:
# 요약(사람이 읽을 몇 줄), 찾아갈 링크(실행 기록·저장소), 그리고 전문(첨부 파일). 요약만 보내면
# 다시 로그를 열어야 하고, 전문만 보내면 읽히지 않는다.


@dataclass(frozen=True)
class Link:
    """찾아갈 자리 하나. 주소가 없으면 **없다고 말한다** — 조용히 빠지지 않는다.

    왜 빈 링크를 지우지 않는가: 링크가 없는 이유는 둘이다(그 작업에 그런 기록이 없다 / 주소
    설정이 빠졌다). 조용히 지우면 둘이 같아 보이고, 설정이 빠진 것을 아무도 고치지 않는다.
    """

    label: str
    url: str
    #: 주소가 없을 때 적을 말. 비면 그 줄을 아예 쓰지 않는다(그 작업에 그 기록이 없는 경우).
    absent: str = ""

    def line(self) -> str:
        if self.url.strip():
            return f"- {self.label}: {self.url.strip()}"
        if self.absent.strip():
            return f"- {self.label}: {self.absent.strip()}"
        return ""


def link_lines(links: Sequence[Link]) -> list[str]:
    """링크 묶음을 알림에 들어갈 줄들로. 하나도 없으면 빈 목록."""
    written = [line for line in (link.line() for link in links) if line]
    return ["**찾아갈 자리**", *written] if written else []


def _chunks(lines: Sequence[str], limit: int) -> list[str]:
    """줄들을 받는 쪽 상한에 맞게 **여러 덩어리로 나눈다.**

    자르지 않고 나누는 이유: 자동화 내역은 "무엇을 했는지"의 목록이고, 그 목록의 뒤쪽을 자르면
    **올라간 글 하나가 알림에서 사라진다.** 그 사라짐은 아무것도 실패시키지 않으므로 아무도
    모른다. 길면 메시지를 더 보내는 쪽이 싸다.

    한 줄이 혼자서 상한을 넘으면 그 줄만은 자른다 — 나눌 자리가 없다.
    """
    chunks: list[str] = []
    current: list[str] = []
    length = 0
    for line in lines:
        piece = line if len(line) <= limit else _truncated(line, limit, INLINE_TRUNCATION_MARK)
        if current and length + len(piece) + 1 > limit:
            chunks.append(NEWLINE.join(current))
            current, length = [], 0
        current.append(piece)
        length += len(piece) + 1
    if current:
        chunks.append(NEWLINE.join(current))
    return chunks


def automation_report(
    target: WebhookTarget,
    logger: Logger,
    *,
    title: str,
    lines: Sequence[str],
    links: Sequence[Link] = (),
    attachments: Sequence[Attachment] = (),
    severity: Severity = Severity.SUCCESS,
    trace_id: str = "",
) -> bool:
    """사람 손 없이 돈 일 하나를 보고한다. 보냈으면 참.

    부르는 쪽이 지켜야 하는 하나: **실제로 무슨 일이 일어났을 때만 부른다.** 아무것도 하지
    않은 회차(키가 없어 꺼져 있었다, 시험 실행이었다)까지 보고하면 받는 사람은 며칠 안에 이
    알림을 읽지 않게 되고, 그러면 정작 올라간 글도 묻힌다.

    첨부는 첫 메시지에만 붙는다 — 전문은 한 벌이면 되고, 나뉜 뒤 메시지는 요약의 뒷부분이다.
    """
    if not target.enabled and severity is not Severity.FAILURE:
        return False
    body = [*lines, *link_lines(links)]
    parts = _chunks(body, MAX_DESCRIPTION) or [title]
    sent = False
    for index, part in enumerate(parts):
        suffix = "" if len(parts) == 1 else f" ({index + 1}/{len(parts)})"
        delivery = notify(
            target,
            f"{title}{suffix}",
            part.split(NEWLINE),
            severity,
            attachments=tuple(attachments) if index == 0 else (),
            # 추적 식별자를 **모든 조각에** 싣는다. 나뉜 메시지 가운데 하나만 들고 있으면,
            # 뒤쪽 조각을 본 사람이 같은 회차의 기록으로 돌아갈 길이 없다.
            trace_id=trace_id,
            # 나뉜 조각마다 사건을 만들면 고장 하나가 조각 수만큼 세어진다.
            track=None if index == 0 else False,
        )
        if delivery is Delivery.SENT:
            sent = True
        else:
            # 보내지 못한 것을 **기록은 한다.** 알림이 못 나간 회차는 화면상 조용한 회차와
            # 구별되지 않으므로, 기계 안에는 흔적이 남아야 한다.
            logger.warning("자동화 보고를 보내지 못했다: %s (%s)", title, delivery.name)
    return sent
