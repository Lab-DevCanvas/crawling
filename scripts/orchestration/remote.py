"""다른 기계에서 명령을 돌리는 한 곳 — 그리고 **보낼 수 있는 모양의 울타리**.

역할/범위: 오케스트레이터는 일을 자기가 하지 않고 **그 일이 돌아야 하는 기계에 시킨다.** 여기서는
"어느 기계에, 무엇을 보내는가"만 다룬다. 무엇을 할지는 부르는 쪽(`containers`·`indexing`)이 정한다.

## 왜 울타리가 필요한가

보내는 명령은 원격에서 **셸을 거쳐** 실행된다. 그래서 인자에 셸이 뜻을 갖는 글자가 섞이면 보내려던
것과 다른 것이 돌 수 있다. 지금은 사람이 쓴 값만 들어가지만, **그것을 지키는 것이 아무것도
없었다** — 소스 이름이나 프로필 이름이 어디선가 설정값으로 들어오게 되는 순간 조용히 위험해진다.
전환 뒤에는 그 기계가 사용자 경로까지 들고 있을 수 있어 더 중요하다.

막는 방식은 **위험한 모양을 거절**하는 쪽이다. 미리 정한 명령만 허용하는 쪽은 더 단단하지만, 새
명령을 들 때마다 목록에 등록해야 하고 그 등록을 빠뜨리면 **정상 작업이 막힌다** — 이 저장소에는
등록을 빠뜨려 생긴 결함이 이미 많았다.

## 왜 한 곳인가

같은 감싸기가 색인과 수집 두 갈래에서 필요하다. 베껴 두면 한쪽에만 울타리가 생기고, 그러면
울타리가 없는 쪽으로 똑같은 위험이 그대로 남는다.
"""

from __future__ import annotations

import shlex
from collections.abc import Sequence
from dataclasses import dataclass

#: 인자에 들어오면 거절하는 글자들.
#:
#: 전부 셸에게 **"여기서 명령이 갈라진다"**는 뜻을 갖는다. 보내려던 명령 하나가 여럿이 되거나,
#: 다른 명령의 출력으로 바뀌거나, 파일을 덮어쓰게 되는 길이다.
FORBIDDEN_CHARACTERS: tuple[str, ...] = (
    ";",  # 명령을 잇는다
    "&",  # 뒤로 돌리거나 잇는다
    "|",  # 다른 명령으로 흘려보낸다
    "`",  # 명령 치환(옛 꼴)
    "$(",  # 명령 치환
    ">",  # 파일을 덮어쓴다
    "<",  # 파일을 읽어 넣는다
    "\n",  # 줄을 바꿔 다음 명령을 만든다
    "\r",
)


class RemoteCommandRefused(ValueError):
    """보낼 수 없는 모양이라 거절했다.

    예외로 올리는 이유: 조용히 지우거나 바꿔 보내면 **보내려던 것과 다른 일이 돈다.** 그 회차는
    성공으로 끝나면서 결과만 틀리므로 알아채기 어렵다. 멈추는 쪽이 낫다.
    """


@dataclass(frozen=True)
class RemoteHost:
    """일이 돌아야 하는 기계. 이름·구역·프로젝트는 기계에 매인 값이라 배선이 넣어 준다.

    **비어 있으면 "이 기계"**를 뜻한다(`is_elsewhere` 참고) — 기계를 옮기는 결정이 코드 변경이
    아니라 설정 변경이 되게 하려는 것이다.
    """

    project: str
    zone: str
    name: str

    @property
    def is_elsewhere(self) -> bool:
        """다른 기계에 보내야 하는가. 이름이 비면 이 기계에서 돈다."""
        return bool(self.name.strip())


#: 거절 사유에 적을 앞뒤 글자 수. 인자 전체를 적으면 알림이 앞부분만 싣고 잘려, 정작 문제의 글자가
#: 어디서 왔는지 보이지 않는다.
CONTEXT_CHARS = 80


def fence(arguments: Sequence[str]) -> None:
    """원격으로 보낼 수 없는 모양이면 거절한다."""
    for position, argument in enumerate(arguments):
        for forbidden in FORBIDDEN_CHARACTERS:
            at = argument.find(forbidden)
            if at >= 0:
                around = argument[max(at - CONTEXT_CHARS, 0) : at + CONTEXT_CHARS]
                raise RemoteCommandRefused(
                    f"원격으로 보낼 수 없는 글자가 {position + 1}번째 인자에 있다({forbidden!r}): "
                    f"…{around!r}… — 셸이 그 자리에서 명령을 갈라 보내려던 것과 다른 일이 돈다. "
                    f"부르는 쪽이 그 값을 부호화해 보내야 한다"
                )


def as_remote_shell(arguments: Sequence[str]) -> str:
    """인자 목록을 원격 셸에 보낼 한 줄로 바꾼다.

    울타리를 **먼저** 지나게 한다. 인용만 하고 보내면 지금은 안전하지만, 인용을 한 겹 벗기는
    자리가 생기는 날 조용히 뚫린다 — 그때 이 자리를 다시 찾아 고치는 일을 사람이 기억해야 한다.
    """
    fence(arguments)
    return shlex.join(arguments)


def build_remote_command(host: RemoteHost, inner: str) -> list[str]:
    """원격 기계에서 `inner`를 실행하는 명령.

    자격 증명을 이 저장소가 들고 있지 않다. 접속은 클라우드 제공자의 신원 체계를 거치므로
    오케스트레이터 기계에 **접속 키 파일을 두지 않는다** — 권한은 그 기계의 신원에 붙고,
    회수도 그쪽에서 한다. 키 파일을 두는 방식과 달리 회수가 한 곳에서 끝난다.
    """
    return [
        "gcloud",
        "compute",
        "ssh",
        f"--project={host.project}",
        f"--zone={host.zone}",
        "--quiet",
        host.name,
        f"--command={inner}",
    ]


def wherever(host: RemoteHost, arguments: Sequence[str]) -> list[str]:
    """그 일이 돌아야 하는 곳에서 돌릴 명령.

    기계 이름이 비면 **이 기계에서** 그대로 돌리고, 있으면 그 기계에 보낸다. 부르는 쪽에 분기가
    생기지 않게 여기서 가른다 — 배선에 판단이 쌓이는 것을 막는 규칙과도 맞는다.

    이 기계에서 돌 때는 목록을 그대로 돌려준다(셸을 거치지 않으므로 인용이 필요 없고, 따라서
    울타리도 필요 없다). 다른 기계로 보낼 때만 셸 한 줄로 바꾸고 울타리를 지난다.
    """
    if not host.is_elsewhere:
        return list(arguments)
    return build_remote_command(host, as_remote_shell(arguments))
