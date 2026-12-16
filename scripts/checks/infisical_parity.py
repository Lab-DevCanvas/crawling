"""저장소가 기대하는 비밀값 키가 Infisical에 다 있는지 판정한다.

역할/범위: 비밀값의 단일 출처가 Infisical이 되면 **키 하나가 빠져도 아무것도 터지지 않는다.**
그 키를 요구하는 기능만 조용히 꺼진 채 배포가 성공한다 — 수집 소스 하나가 빠지거나, 정제 배치가
돌지 않거나, 관계형 저장소 쓰기가 멈춘 상태로. 전부 "실패"가 아니라 "조용한 축소"로 나타나서
사람이 알아채기 어렵다. 그래서 기계가 본다.

**기대하는 키의 단일 출처는 `.env.example`이다.** 그 파일은 이미 `Settings` 필드와 1:1로 맞춰져
있고(그 규칙은 `docs/secrets-and-config.md`가 소유한다), 주석 처리된 줄은 기본값을 쓰는 선택
항목이라 Infisical에 없어도 된다. 목록을 여기 또 적지 않는 이유는 두 벌이 되면 어긋나기 때문이다.
"""

from __future__ import annotations

import re
from pathlib import Path

from scripts.infisical import Credentials, empty_keys, fetch_secrets, login, missing_keys
from src.shared.config import Settings
from src.shared.config.readiness import declared_env_keys, non_app_env_keys

#: 검사하는 환경. 로컬 개발과 배포 서버가 쓰는 둘만 본다 — 쓰지 않는 환경이 비어 있는 것은
#: 문제가 아니고, 그것까지 위반으로 보면 검사가 늘 빨간불이 된다.
CHECKED_ENVIRONMENTS: tuple[str, ...] = ("dev", "prod")

#: 비어 있는 것이 **지금은 정상**인 키와 그 이유.
#:
#: 이유를 함께 적게 한 것은 "임시로 넣어 둔 예외"가 영구히 남는 것을 막기 위함이다. 값을 구하면
#: Infisical에 넣고 여기서 지운다 — 지우지 않으면 그 키가 빠진 것을 검사가 영원히 눈감아 준다.
DECLARED_ABSENT: dict[str, str] = {
    # --- 자동 수정 고리: 자격증명을 사람이 만든다 (2026-12-12) ---
    "CLAUDE_CODE_OAUTH_TOKEN": (
        "자동 수정 고리의 구독 자격증명이다. prod에는 2026-12-15에 들어왔다(1년짜리 장기 "
        "토큰, `claude setup-token`이 만든 것). **dev에는 넣지 않는다** — 개발 환경이 같은 "
        "값을 들면 손으로 돌려 본 고리가 같은 구독 한도를 깎고, 둘의 사용량을 가를 수 없다. "
        "다른 기능은 이 값을 보지 않는다"
    ),
    "GH_TOKEN": (
        "자동 수정 고리가 가지를 밀고 병합하는 GitHub 토큰이다. prod에는 2026-12-17에 등록했다. "
        "**dev에는 넣지 않는다** — 손으로 실행한 고리가 main에 병합하면 운영에 "
        "배포된다"
    ),
    # --- 마케팅 자동화: 사람이 플랫폼 콘솔에서 받아 오는 중이다 (2026-12-01) ---
    #
    # 코드는 섰다 — 선정·조판·게시·알림과 선언·틀까지. 비어 있는 것은 **플랫폼이 내주는
    # 값들**이고, 그것은 사람이 각 개발자 콘솔에서 하나씩 받아야 한다. 넷 중 셋은 앱 심사를
    # 통과해야 발급되므로 한꺼번에 채워지지 않는다.
    #
    # 그래서 **없다고 기동이 막히지 않는다.** 비어 있는 플랫폼은 회차가 건너뛰고 알린다 —
    # 받아 온 순서대로 켜 나갈 수 있어야 하기 때문이다. 아래 항목은 **넣으면 지울 것**이다.
    "MARKETING_DRY_RUN": (
        "전체 브레이크다. prod에는 2026-12-15에 `false`를 넣었다(아직 기계에 닿지 않았다 — "
        "배포해야 닿는다). **dev에 없는 것이 안전한 상태**다 — 코드의 기본값이 참이라 값이 "
        "없으면 아무것도 바깥에 올라가지 않는다"
    ),
    "NOTION_TOKEN": (
        "올린 글을 바깥 일지에 남기는 토큰이다. prod에는 들어 있다. **dev에 넣지 않는다** — "
        "같은 토큰을 dev에 두면 개발 회차가 운영 표에 줄을 쓰고, 그러면 그 표가 '무엇이 실제로 "
        "올라갔는가'를 더 이상 말하지 못한다. dev에서 일지를 시험하려면 별도의 표와 토큰을 "
        "만들어 그때 이 항목을 고칠 것"
    ),
    "MARKETING_GOOGLE_AI_API_KEY": (
        "마케팅 글을 쓰는 모델의 키다. 검색이 쓰는 키와 달라야 한도가 나뉜다. 넣으면 이 항목을 지울 것"
    ),
    "N8N_MARKETING_WEBHOOK_URL": (
        "n8n에 발행 워크플로를 넣은 뒤 그 화면이 알려 주는 주소다. 넣으면 이 항목을 지울 것"
    ),
    "N8N_WEBHOOK_SECRET": (
        "아무 긴 무작위 글자면 된다. n8n 컨테이너와 오케스트레이터가 같은 값을 들고 있어야 한다."
        " 넣으면 이 항목을 지울 것"
    ),
    # --- Instagram·Threads: prod에 2026-12-15에 들어왔다 ---
    #
    # **dev에는 넣지 않는다.** 이 넷은 실제 계정에 글을 올리는 값이라, 개발 환경이 같은 값을
    # 들고 있으면 손으로 돌려 본 회차가 진짜 계정에 글을 남긴다. dev에서 발행을 시험하려면
    # 시험용 계정과 토큰을 따로 만들어 그때 이 항목을 고칠 것.
    "MARKETING_INSTAGRAM_ACCESS_TOKEN": (
        "prod에는 들어왔다(만료 없는 시스템 사용자 토큰). dev에는 넣지 않는다 — 실제 계정에 "
        "올리는 값이다"
    ),
    "MARKETING_INSTAGRAM_ACCOUNT_ID": (
        "prod에는 들어왔다. dev에는 넣지 않는다 — 실제 계정의 식별자다"
    ),
    "MARKETING_THREADS_ACCESS_TOKEN": (
        "prod에는 들어왔다(장기 토큰, 약 60일). **갱신하지 않으면 그때 조용히 멈춘다** — "
        "갱신 구현은 아직 없다. dev에는 넣지 않는다 — 실제 계정에 올리는 값이다"
    ),
    "MARKETING_THREADS_USER_ID": ("prod에는 들어왔다. dev에는 넣지 않는다 — 실제 계정의 식별자다"),
    "MARKETING_LINKEDIN_ACCESS_TOKEN": (
        "개발 등급 승인 뒤 표준 등급까지 통과해야 발급된다. 넣으면 이 항목을 지울 것"
    ),
    "MARKETING_LINKEDIN_AUTHOR_URN": ("글쓴이 식별자다(사람 또는 조직). 넣으면 이 항목을 지울 것"),
    "MARKETING_X_API_KEY": (
        "X는 심사가 아니라 건당 과금이라 유료 등급에 가입하면 바로 받는다. 넣으면 이 항목을 지울 것"
    ),
    "MARKETING_X_API_SECRET": (
        "앱 키와 짝을 이루는 비밀값이다. 유료 등급 가입 화면에서 함께 내준다. "
        "넣으면 이 항목을 지울 것"
    ),
    "MARKETING_X_ACCESS_TOKEN": (
        "그 앱이 **어느 계정으로** 글을 쓰는지를 정하는 값이다. 올릴 계정에서 따로 발급한다. "
        "넣으면 이 항목을 지울 것"
    ),
    "MARKETING_X_ACCESS_SECRET": (
        "계정 토큰과 짝을 이루는 비밀값이다. 네 값이 모두 있어야 서명이 선다. "
        "넣으면 이 항목을 지울 것"
    ),
    # --- 작업대에서 평가 회차를 깨우는 길: 값이 아직 없다 (2026-11-25) ---
    #
    # 코드는 섰다 — 허용 목록·설정·구현·화면까지. 비어 있는 것은 **자격증명 하나**이고, 그것은
    # 사람만 만들 수 있다: 오케스트레이터에 로그인 계정을 정해 그 값을 비밀값 저장소에 넣는
    # 일이다. 기동 때 생성되는 무작위 비밀번호를 쓰지 않는 이유는 그 값이 상태 폴더가 사라지면
    # 바뀌고, **바뀐 사실이 아무 곳에도 드러나지 않는다**는 것이다.
    #
    # 비어 있으면 그 기능만 꺼진다. 화면의 버튼이 "깨울 수 없다"를 그대로 보이고, 사람은
    # 오케스트레이터 화면에서 직접 누른다 — 조용히 성공을 돌려주지 않는다.
    #
    # 값을 넣으면 **이 세 줄을 지운다.** 지우지 않으면 "켰다고 생각했는데 값이 없는" 상태를
    # 검사가 영원히 눈감아 준다 — 이 저장소는 그렇게 AI 검색이 꺼진 채 돈 적이 있다.
    "ORCHESTRATOR_API_URL": (
        "사설망의 내부 주소다. 사람이 그 기계의 주소를 확인해 넣는다 — 바깥 주소는 고정이 "
        "아니므로 쓰지 않는다. 넣으면 이 항목을 지울 것"
    ),
    "ORCHESTRATOR_API_USER": (
        "오케스트레이터의 로그인 계정 이름이다. 사람이 정해 넣는다. 넣으면 이 항목을 지울 것"
    ),
    "ORCHESTRATOR_API_PASSWORD": (
        "오케스트레이터의 로그인 비밀이다. 기동 때 생성되는 무작위 값에 의존하지 않고 사람이 "
        "정한 값을 넣는다. 넣으면 이 항목을 지울 것"
    ),
    "SEARCH_TRACE_MONGODB_URI": (
        "별도 쓰기 연결을 지정할 때만 쓰는 선택 값이다. 비면 MONGODB_URI를 사용하며, "
        "RAG Compose는 내부 MongoDB 주소를 직접 주입한다"
    ),
    # --- 브라우저를 상대하는 로그인(코드 흐름): 값이 아직 없다 ---
    #
    # 이 서버가 사용자를 구글로 보내고 돌아오는 것을 직접 받는 길을 열어 두었지만, 그 길에
    # 필요한 값은 **사람만 만들 수 있다** — 제공자 콘솔에서 비밀을 발급하고 콜백 주소를
    # 등록하는 일이다. 비어 있으면 그 길만 꺼지고, ID 토큰을 받는 길은 그대로 돈다.
    #
    # 값을 넣으면 **그 줄을 지운다.** 지우지 않으면 "로그인을 켰다고 생각했는데 값이 없는"
    # 상태를 검사가 영원히 눈감아 준다 — 이 저장소는 그렇게 AI 검색이 꺼진 채 돈 적이 있다.
    #
    # 얻는 방법은 `.env.example`의 각 키 위에 적혀 있다.
    "GOOGLE_OAUTH_CLIENT_SECRET": (
        "제공자 콘솔에서 사람이 발급해야 하는 비밀이다. 비면 코드 흐름만 꺼지고 ID 토큰 "
        "경로는 그대로 돈다. 넣으면 이 항목을 지울 것"
    ),
    "GOOGLE_OAUTH_REDIRECT_URI": (
        "이 서버의 콜백 주소를 제공자 콘솔에 등록한 뒤 같은 값을 넣는다 — 한 글자라도 다르면 "
        "제공자가 교환을 거절한다. 주소가 정해지면 이 항목을 지울 것"
    ),
    "OAUTH_SUCCESS_REDIRECT": (
        "로그인 뒤 돌려보낼 화면이 아직 없다(프런트에 로그인 화면이 없다). 정해지면 이 항목을 "
        "지울 것"
    ),
    "OAUTH_COOKIE_CROSS_SITE": (
        "토큰 쿠키를 다른 출처에 보낼지 여부다. 켜려면 이 서버가 HTTPS여야 한다 — 평문에서 "
        "켜면 브라우저가 쿠키를 저장하지 않아 로그인이 조용히 실패한다. HTTPS를 붙인 뒤 "
        "`true`를 넣고 이 항목을 지울 것"
    ),
    # --- 실패 알림: 받을 주소를 아직 정하지 않았다 ---
    #
    # 주소가 비면 알림이 꺼지고, 꺼진 사실은 준비 상태 보고가 말한다
    # (`python scripts/check_env_readiness.py` → "실패 알림  꺼짐(값 없음)"). 그래서 비어 있는
    # 것이 **지금의 정상**이다. 주소를 넣으면 바로 켜지고, 그때 이 줄을 지운다 — 지우지 않으면
    # "알림을 켰다고 생각했는데 주소가 없는" 상태를 검사가 영원히 눈감아 준다.
    "FAILURE_WEBHOOK_URL": (
        "받을 주소를 아직 정하지 않았다. 비면 알림이 꺼지고 그 사실은 준비 상태 보고에 나타난다. "
        "주소를 넣으면 바로 켜지므로 그때 이 항목을 지울 것"
    ),
    # --- 오류 추적과 제품 분석: 사람이 계정을 만들어야 나오는 값이다 (2026-12-16) ---
    #
    # **prod에만 넣는다.** dev에 넣으면 개발자가 손으로 부른 요청과 개발 중의 오류가 운영 수치에
    # 섞인다. 만드는 순서는 docs/product-analytics.md 9절이 소유한다.
    "SENTRY_DSN": (
        "Sentry 프로젝트를 아직 만들지 않았다. 비면 오류 추적만 꺼진다. prod에 넣은 뒤에는 "
        "사유를 'dev에는 넣지 않는다'로 고칠 것"
    ),
    "SENTRY_ORG_SLUG": (
        "Sentry 조직의 주소 이름이다. 비면 알림에 사건 링크가 빠진다. prod에 넣은 뒤에는 "
        "사유를 'dev에는 넣지 않는다'로 고칠 것"
    ),
    "POSTHOG_API_KEY": (
        "PostHog 프로젝트를 아직 만들지 않았다. 비면 제품 분석만 꺼진다. prod에 넣은 뒤에는 "
        "사유를 'dev에는 넣지 않는다'로 고칠 것"
    ),
    "POSTHOG_HOST": (
        "기본값(미국 지역)이 있는 선택 값이다. 유럽 지역에 프로젝트를 만들었을 때만 prod에 넣는다"
    ),
    # --- AI 검색 계열: 그 기능을 꺼두기로 했으므로 비어 있는 것이 **현재의 정상**이다 ---
    #
    # 켜기로 결정하면 값을 넣고 여기서 지운다. 지우지 않으면 "켰다고 생각했는데 값이 없는" 상태를
    # 검사가 영원히 눈감아 준다 — 실제로 그렇게 서버에서 꺼진 채 돌고 있었다.
    # 어느 값이 어느 기능을 켜는지는 src/shared/config/readiness.py가 소유한다.
    "AI_SEARCH_ENABLED": (
        "AI 검색을 꺼두기로 했다. 켜려면 이 값과 GOOGLE_AI_STUDIO_API_KEY를 함께 넣고 "
        "두 항목을 여기서 지울 것"
    ),
    "GOOGLE_AI_STUDIO_API_KEY": (
        "AI 검색을 꺼둔 상태라 호출 수단이 필요하지 않다. 비용이 드는 값이므로 켜기로 "
        "결정할 때 함께 넣는다"
    ),
    "AI_VECTOR_ENABLED": "벡터 검색을 꺼두기로 했다. AI 검색을 켠 뒤에 판단할 항목이다",
    "AI_POSTGRES_DSN": "벡터 저장소를 아직 쓰지 않는다. 벡터 검색을 켤 때 함께 넣는다",
    "AI_RERANK_ENABLED": "재정렬을 꺼두기로 했다. AI 검색을 켠 뒤에 판단할 항목이다",
    "GOOGLE_CLOUD_PROJECT": "재정렬을 꺼둔 상태라 필요하지 않다. 그 기능을 켤 때 함께 넣는다",
    "AI_INDEX_EVENTS_ENABLED": (
        "AI 검색을 꺼둔 상태라 색인을 따라가게 할 대상이 없다. AI 검색을 켤 때 함께 판단한다"
    ),
    # --- 계정·인증·인가 ---
    #
    # 서명 비밀값·제공자 식별자·인가 스위치는 **2026-10-13에 dev·prod 양쪽에 들어갔다**(그래서
    # 여기서 지웠다). 남은 것은 첫 운영자 이메일 하나다.
    "OPERATOR_EMAILS": (
        "배포 환경의 첫 운영자를 아직 정하지 않았다. 정해서 넣을 때 이 항목을 지울 것 — "
        "비어 있으면 그 환경에는 운영자가 하나도 생기지 않고, 인가 스위치를 켜면 운영자용 "
        "엔드포인트를 **아무도** 쓸 수 없다(역할을 받을 사람이 없다)"
    ),
    # 운영자 보호 스위치는 **끈 것이 지금의 정상**이다(docs/accounts-and-auth.md). 켜기로
    # 결정하면 값을 넣고 여기서 지운다 — 지우지 않으면 "켰다고 생각했는데 꺼진" 상태를 검사가
    # 영원히 눈감아 준다.
    "ANTHROPIC_API_KEY": (
        "AI 호출 수단을 아직 구하지 못했다. 비어 있으면 정제 배치가 꺼진 채로 수집만 돈다 — "
        "값을 구하면 Infisical에 넣고 이 항목을 지울 것"
    ),
}

#: `.env.example`에서 "주석 처리되지 않은" 키만 뽑는다.
_ACTIVE_KEY = re.compile(r"^([A-Z][A-Z0-9_]*)=", re.MULTILINE)

#: 부트스트랩 자격증명은 Infisical에 있을 수 없다 — 그것을 받으려면 이 값들이 먼저 필요하다.
_BOOTSTRAP_PREFIX = "INFISICAL_"


def expected_keys(repo_root: Path) -> set[str]:
    """Infisical에 있어야 하는 키 이름."""
    text = (repo_root / ".env.example").read_text(encoding="utf-8")
    return {key for key in _ACTIVE_KEY.findall(text) if not key.startswith(_BOOTSTRAP_PREFIX)}


def unknown_keys(present: set[str], known: set[str]) -> list[str]:
    """비밀값 저장소에 있는데 **코드가 모르는** 키.

    한 방향만 보면(저장소가 요구하는 키가 거기 있는가) 반대쪽을 놓친다 — 이름을 바꾸거나 기능을
    지운 뒤 저장소에 남은 값은 아무도 쓰지 않는데 계속 거기 있다. 쓰이지 않는 비밀값은 그 자체가
    노출 면적이고, "이 값이 왜 있는지" 아는 사람이 없어지면 지우지도 못한다.
    """
    return sorted(present - known)


def find_violations(repo_root: Path, credentials: Credentials) -> list[str]:
    expected = expected_keys(repo_root)
    # 기능 선언이 요구하는 키도 함께 본다. `.env.example`은 "이 저장소가 아는 키"를 말할 뿐
    # "어느 기능이 그 값을 필요로 하는가"는 말하지 않는다 — 그쪽은 기능 선언이 소유한다.
    expected |= declared_env_keys()
    # `Settings` 필드가 **아닌데도** 코드가 아는 키가 있다: 앱 밖의 환경이 쓰는 값이다(배포
    # 스크립트의 스위치, Compose가 조립에 쓰는 변수, 오케스트레이터가 읽는 값). 그것들은 앱
    # 설정이 아니므로 `Settings`에 필드를 만들 수 없고(만들면 아무도 읽지 않는 필드가
    # 생긴다), 그렇다고 "모르는 키"도 아니다
    # — 선언 파일이 그 목록을 갖는다. 선언에 없는 키는 그대로 모르는 키로 본다.
    known = {name.upper() for name in Settings.model_fields} | non_app_env_keys()
    token = login(credentials)
    violations: list[str] = []
    for environment in CHECKED_ENVIRONMENTS:
        secrets = fetch_secrets(token, credentials.project_id, environment)
        present = set(secrets)
        for key in unknown_keys(present, known):
            violations.append(
                f"환경 '{environment}'의 `{key}`를 코드가 모른다 — "
                f"이름을 바꿨거나 기능을 지운 뒤 남은 값이면 저장소에서 지우고, "
                f"쓸 값이면 Settings에 필드를 더할 것"
            )
        for key in missing_keys(expected, present, DECLARED_ABSENT):
            violations.append(
                f"환경 '{environment}'에 `{key}`가 없다 — "
                f".env.example이 요구하는 키다. Infisical에 넣거나, 비어 있는 것이 정상이면 "
                f"scripts/checks/infisical_parity.py의 DECLARED_ABSENT에 이유와 함께 등록할 것"
            )
        for key in empty_keys(expected, secrets, DECLARED_ABSENT):
            violations.append(
                f"환경 '{environment}'의 `{key}`가 비어 있다 — 키는 있으나 값이 없어 그 기능만 "
                f"조용히 꺼진 채 배포가 성공한다. 값을 넣거나, 비어 있는 것이 정상이면 "
                f"DECLARED_ABSENT에 이유와 함께 등록할 것"
            )
    return violations
