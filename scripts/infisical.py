"""Infisical에서 비밀값을 받아오는 로직.

역할/범위: 로그인과 조회(네트워크)와, 받은 값을 어디에 어떤 모양으로 내보낼지(순수 함수)를
나눠 갖는다. 네트워크가 필요한 부분과 아닌 부분을 가른 이유는 **후자를 테스트로 고정할 수
있기 때문**이다 — 마스킹을 빠뜨리거나 키 비교를 틀리는 쪽이 실제 사고로 이어진다.

CLI 진입점은 두 개다(둘 다 이 모듈을 쓴다):
  - `scripts/export_infisical_env.py` — 배포가 쓸 값을 실행 환경으로 내보낸다.
  - `scripts/check_infisical_parity.py` — 저장소가 기대하는 키가 Infisical에 다 있는지 본다.

**자격증명이 없으면 두 CLI 모두 실패가 아니라 건너뛴다.** 포크 PR이나 Infisical을 쓰지 않는
환경에서도 나머지가 그대로 돌아야 하고, 그 상태가 정상이기 때문이다.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass

API_ROOT = "https://app.infisical.com/api"
_TIMEOUT_SECONDS = 25

#: 우리가 누구인지 밝히는 이름. 비워 두면 표준 라이브러리의 기본 이름(`Python-urllib/…`)이 나가고,
#: Infisical 앞단의 봇 차단이 그 이름을 403(`error code: 1010`)으로 거절한다 — 자격증명은 멀쩡한데
#: 배포·비밀값 갱신·서버 검증이 한꺼번에 멈춘다.
USER_AGENT = "taco-secrets/1.0"


class InfisicalError(RuntimeError):
    """Infisical 호출이 실패했다. 메시지는 사람이 바로 고칠 수 있는 말로 적는다."""


#: 응답 본문에 이 조각이 있으면 원인을 집어 알려준다.
#:
#: 자격증명 발급 화면에는 **사용 횟수 제한**이 있다. 작게 잡으면 몇 번 쓰고 조용히 죽는데, 그때
#: 돌아오는 말은 "접근 거부"라서 자격증명이 틀린 것으로 읽힌다 — 실제로 그렇게 한 번 헤맸다.
#: CI는 푸시마다, 배포는 배포마다 한 번씩 쓰므로 제한을 두면 반드시 소진된다.
_HINTS: dict[str, str] = {
    "usage limit": (
        "자격증명의 **사용 횟수 제한이 소진됐다.** 새 Client Secret을 만들 때 사용 횟수를 "
        "제한 없음으로 두어야 한다 — CI는 푸시마다, 배포는 배포마다 한 번씩 쓴다."
    ),
    "error code: 1010": (
        "자격증명 문제가 아니다 — Infisical 앞단이 **요청의 이름(User-Agent)**을 막았다. "
        "`scripts/infisical.py`의 USER_AGENT를 볼 것."
    ),
    "Unauthorized": "자격증명이 거부됐다 — 프로젝트 권한과 Client ID/Secret 짝이 맞는지 확인할 것.",
}


def explain_failure(message: str, body: str) -> str:
    """실패 메시지에 원인 추정을 덧붙인다. 해당 없으면 원문 그대로."""
    for fragment, hint in _HINTS.items():
        if fragment.lower() in body.lower():
            return f"{message}\n    짚어 보면: {hint}"
    return message


@dataclass(frozen=True)
class Credentials:
    """부트스트랩 자격증명. 셋 중 하나라도 비면 Infisical 경로가 꺼진 것으로 본다."""

    project_id: str
    client_id: str
    client_secret: str

    @property
    def configured(self) -> bool:
        return bool(self.project_id and self.client_id and self.client_secret)


def _request(
    url: str, *, data: bytes | None = None, token: str | None = None, method: str | None = None
) -> dict:
    headers = {"Content-Type": "application/json", "User-Agent": USER_AGENT}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT_SECONDS) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        body = error.read()[:300].decode("utf-8", "replace")
        raise InfisicalError(
            explain_failure(f"Infisical이 HTTP {error.code}로 거부했다: {body}", body)
        ) from error
    except OSError as error:  # 네트워크 자체가 안 되는 경우
        raise InfisicalError(f"Infisical에 접속할 수 없다: {error}") from error


def login(credentials: Credentials) -> str:
    """Machine Identity로 로그인해 접근 토큰을 받는다."""
    payload = json.dumps(
        {"clientId": credentials.client_id, "clientSecret": credentials.client_secret}
    ).encode()
    response = _request(f"{API_ROOT}/v1/auth/universal-auth/login", data=payload)
    token = response.get("accessToken")
    if not token:
        raise InfisicalError("로그인 응답에 접근 토큰이 없다 — 자격증명을 확인할 것")
    return str(token)


def fetch_secrets(token: str, project_id: str, environment: str) -> dict[str, str]:
    """한 환경의 비밀값 전체를 이름→값으로 받는다."""
    url = (
        f"{API_ROOT}/v3/secrets/raw"
        f"?workspaceId={project_id}&environment={environment}&secretPath=%2F"
    )
    response = _request(url, token=token)
    return {item["secretKey"]: item["secretValue"] for item in response.get("secrets", [])}


def store_secret(token: str, project_id: str, environment: str, name: str, value: str) -> None:
    """비밀값 하나를 **덮어쓴다.** 돌려주는 것은 없고, 거절되면 던진다.

    쓰는 자리를 여기 하나로 두는 이유: 부르는 쪽마다 요청 모양을 적으면 그중 하나가 `type`을
    빠뜨리거나 경로를 달리 적는 날이 오고, 그 어긋남은 **값이 조용히 다른 자리에 들어가는**
    모습으로 드러난다. 그때 읽는 쪽은 예전 값을 계속 읽는다.

    확인을 부르는 쪽에 맡기지 않는다 — 쓰고 나서 되읽어 같은 값인지 보는 일까지 여기서 한다.
    자동으로 도는 갱신에서 "썼다고 했는데 안 들어간" 경우가 가장 비싸다.
    """
    payload = json.dumps(
        {
            "workspaceId": project_id,
            "environment": environment,
            "secretPath": "/",
            "secretValue": value,
            "type": "shared",
        }
    ).encode()
    url = f"{API_ROOT}/v3/secrets/raw/{name}"
    # **고치기를 먼저 해 본다.** 만들기(POST)는 이미 있는 이름을 400으로 거절하고, 자동으로 도는
    # 갱신이 고치는 것은 거의 언제나 **이미 있는** 값이다. 없을 때만 만든다.
    try:
        _request(url, data=payload, token=token, method="PATCH")
    except InfisicalError:
        _request(url, data=payload, token=token, method="POST")
    if fetch_secrets(token, project_id, environment).get(name) != value:
        raise InfisicalError(f"{name}을 썼는데 되읽은 값이 다르다 — 쓰이지 않았다")


def mask_lines(secrets: dict[str, str]) -> list[str]:
    """실행 로그에서 값을 가리라고 지시하는 줄.

    **값을 실행 환경으로 내보내기 전에 먼저 출력해야 한다.** Infisical에서 받은 값은 CI가
    등록된 비밀값으로 알지 못하므로 자동으로 가려지지 않는다 — 이 지시 없이 내보내면 어느
    단계가 값을 그대로 찍는 순간 로그에 남는다.

    빈 값은 가리라고 지시하지 않는다. 빈 문자열을 가리게 하면 로그의 모든 줄바꿈 자리가
    치환돼 로그를 읽을 수 없게 된다.

    **그 로그를 읽는 쪽이 GitHub Actions일 때만 낸다.** `::add-mask::<값>`은 Actions에게만
    지시이고, 그 밖에서는 **값을 그대로 찍는 줄**이다. 사람이 손으로 돌리거나 에이전트가
    환경을 확인하려고 돌리면, 가리려고 만든 장치가 값을 터미널·기록으로 내보내는 가장 확실한
    길이 된다(실제로 그렇게 샜다). 여기서 막는다 — 부르는 쪽마다 기억하게 하면 언젠가 한 곳이
    잊는다.
    """
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return []
    return [f"::add-mask::{value}" for value in secrets.values() if value]


def env_file_lines(secrets: dict[str, str]) -> list[str]:
    """실행 환경 파일에 쓸 줄. 값에 줄바꿈이 있어도 깨지지 않는 구분자 형식을 쓴다.

    `KEY=value` 한 줄짜리로 쓰면 값 안의 줄바꿈이 그 뒤를 전부 망가뜨린다. 지금 쓰는 값에는
    줄바꿈이 없지만, 나중에 인증서나 개인키가 들어오면 조용히 깨지는 자리다.
    """
    lines: list[str] = []
    for key in sorted(secrets):
        delimiter = f"__{key}_EOF__"
        lines.extend([f"{key}<<{delimiter}", secrets[key], delimiter])
    return lines


def empty_keys(
    expected: set[str], secrets: dict[str, str], declared_absent: dict[str, str]
) -> list[str]:
    """저장소에 **있지만 값이 빈** 키.

    키 존재만 보던 것으로는 이 상태를 볼 수 없었다. 그런데 빈 값은 "없음"과 결과가 같다 — 그 키를
    쓰는 기능만 조용히 꺼진 채 배포가 성공한다. 오히려 더 나쁘다: 키가 보이니 **넣었다고 믿게**
    된다.

    `declared_absent`에 등록된 키는 비어 있는 것이 정상이므로 보지 않는다.
    """
    return sorted(
        key
        for key in expected & set(secrets)
        if key not in declared_absent and not secrets[key].strip()
    )


def missing_keys(
    expected: set[str], present: set[str], declared_absent: dict[str, str]
) -> list[str]:
    """Infisical에 있어야 하는데 없는 키.

    `declared_absent`는 "아직 구하지 못해 비어 있는 것이 정상"인 키와 그 이유다. 그것까지
    위반으로 보면 검사가 늘 빨간불이 되어 사람이 무시하기 시작하고, 그러면 **진짜로 빠진 키도
    함께 묻힌다.** 이유를 적게 한 것은 "임시로 넣어 둔 예외"가 영구히 남는 것을 막기 위함이다.
    """
    return sorted(key for key in expected - present if key not in declared_absent)
