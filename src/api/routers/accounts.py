"""
`/accounts` 라우터 — 지금 로그인한 계정과 그 프로필.

역할/범위: HTTP 계약만 정의한다. 무엇이 자격 판정에 쓰이는지, 받지 않는 값이 무엇인지,
완성도를 어떻게 세는지는 `src/core/services/account/profile.py`가 갖는다. 설계 전체는
`docs/accounts-and-auth.md`.

## 경로에 계정 식별자를 두지 않는다

`/accounts/{account_id}/profile`로 두면 "남의 식별자를 넣으면 어떻게 되는가"를 모든 경로에서
확인해야 하고, 한 곳을 빠뜨리면 그 경로로 남의 프로필이 읽힌다. `me`로 고정하면 대상은 항상
토큰이 말하는 계정이고 그 검사가 아예 필요 없다. 운영자가 남의 프로필을 봐야 할 요구가 생기면
그때 별도 경로를 두고 그 자리에서만 역할을 확인한다.

## 인증은 기능 스위치와 무관하다

이 라우터는 스위치가 꺼져 있어도 인증을 요구한다 — "누구의 프로필인가"가 없으면 애초에 동작할
수 없기 때문이다. 스위치는 **기존 엔드포인트의 보호**만 켜고 끈다
(`src/api/auth/dependencies.py`).
"""

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, Request, Response

from src.api.auth.cookies import clear_tokens, clear_visitor
from src.api.auth.dependencies import (
    AuthenticatedCaller,
    require_caller,
    require_statistics_operator,
)
from src.api.deps import (
    get_account_service,
    get_activity_service,
    get_profile_service,
    get_withdrawal_service,
    get_workspace_service,
)
from src.api.presenters.account_presenter import (
    to_account_read,
    to_eligibility_facts,
    to_member_home,
    to_preferences,
    to_profile_delete_response,
    to_profile_read,
)
from src.api.presenters.workspace_presenter import to_fit_history, to_fit_stats, to_workspace_read
from src.api.responses.accounts import (
    ACCOUNT_RESPONSES,
    FIT_STATS_RESPONSES,
    PROFILE_RESPONSES,
    PROFILE_WRITE_RESPONSES,
    WORKSPACE_WRITE_RESPONSES,
)
from src.api.schemas.account import (
    AccountRead,
    AccountUpdate,
    MemberHomeRead,
    ProfileDeleteResponse,
    ProfileRead,
    ProfileUpdate,
)
from src.api.schemas.workspace import (
    FitAction,
    FitCounts,
    FitHistory,
    FitStats,
    WorkspaceRead,
    WorkspaceUpdate,
)
from src.api.services.account_service import AccountService
from src.api.services.activity_service import ActivityService
from src.api.services.request_analytics import absorb_conversations
from src.core.services.account.profile import ProfileService, reject_forbidden_fields
from src.core.services.account.withdrawal import WithdrawalService
from src.core.services.account.workspace import WorkspaceService
from src.shared.config import get_settings

router = APIRouter(prefix="/accounts", tags=["accounts"])


async def reject_forbidden_profile_input(
    request: Request,
    # **인증을 하위 의존성으로 받는다.** 라우트의 `dependencies=[...]`는 함수 시그니처의
    # 의존성보다 **먼저** 해석되므로, 이것 없이는 인증 없는 요청이 바디 검사에 먼저 닿아 401이
    # 아니라 400을 받는다 — 익명 호출자가 받지 않는 값의 목록을 알게 된다(실제로 그랬다).
    _caller: AuthenticatedCaller = Depends(require_caller),
) -> None:
    """받지 않기로 한 이름이 섞여 있으면 **검증 전에** 거절한다(400).

    스키마의 `extra="forbid"`만으로도 저장은 막힌다. 그런데 그 경로의 응답은 "알 수 없는 필드"
    (422)이고, 그러면 보낸 쪽은 **이름을 고치면 되는 줄로 읽는다.** 받지 않기로 한 값은 이름을
    고쳐도 받지 않으므로 다른 말로 거절해야 한다.

    의존성으로 둔 이유: FastAPI가 바디를 검증하기 전에 돌아야 이 응답이 나온다. 라우터 함수
    안에 두면 422가 먼저 나가 이 검사가 한 번도 실행되지 않는다(그 상태는 테스트가 통과하는
    동안에도 유지된다).

    중첩된 묶음까지 본다 — 자격 사실과 선호가 각자 객체이므로 윗단만 보면 그 안에 섞인 이름이
    그대로 통과한다.
    """
    try:
        body = await request.json()
    except ValueError:
        # 바디가 JSON이 아니면 그 실패는 FastAPI의 검증이 말하게 둔다 — 여기서 먼저 거절하면
        # 같은 실패에 두 가지 응답이 생긴다.
        return
    _reject_recursively(body)


def _reject_recursively(value: Any) -> None:
    if isinstance(value, dict):
        reject_forbidden_fields(value)
        for nested in value.values():
            _reject_recursively(nested)
    elif isinstance(value, list):
        for nested in value:
            _reject_recursively(nested)


@router.get("/me", response_model=AccountRead, responses=ACCOUNT_RESPONSES)
async def get_my_account(
    caller: AuthenticatedCaller = Depends(require_caller),
    service: AccountService = Depends(get_account_service),
) -> AccountRead:
    """지금 로그인한 계정. 역할도 여기서 읽는다.

    토큰에 역할을 싣지 않는 이유: 싣으면 권한을 뺏어도 만료까지 그 토큰이 운영자로 남는다.
    """
    return to_account_read(await service.get_account(caller.account_id))


@router.get("/me/home", response_model=MemberHomeRead, responses=PROFILE_RESPONSES)
async def get_my_home(
    response: Response,
    caller: AuthenticatedCaller = Depends(require_caller),
    accounts: AccountService = Depends(get_account_service),
    profiles: ProfileService = Depends(get_profile_service),
    activities: ActivityService = Depends(get_activity_service),
) -> MemberHomeRead:
    """홈 초기화에 필요한 본인 정보와 추천 후보를 한 번에 읽는다."""
    response.headers["Cache-Control"] = "private, no-store"
    account = await accounts.get_account(caller.account_id)
    profile = await profiles.get(caller.account_id)
    data = await asyncio.to_thread(
        activities.member_candidates,
        caller.account_id,
        profile.updated_at.isoformat(),
        profile.preferences.interest_categories,
    )
    return to_member_home(account, profile, data)


@router.get("/me/profile", response_model=ProfileRead, responses=PROFILE_RESPONSES)
async def get_my_profile(
    caller: AuthenticatedCaller = Depends(require_caller),
    service: ProfileService = Depends(get_profile_service),
) -> ProfileRead:
    """프로필을 읽는다. 아직 만들지 않았으면 **빈 프로필**이 나온다(없음도 정상 상태다)."""
    return to_profile_read(await service.get(caller.account_id))


@router.put(
    "/me/profile",
    response_model=ProfileRead,
    responses=PROFILE_WRITE_RESPONSES,
    dependencies=[Depends(reject_forbidden_profile_input)],
)
async def save_my_profile(
    payload: ProfileUpdate,
    caller: AuthenticatedCaller = Depends(require_caller),
    service: ProfileService = Depends(get_profile_service),
) -> ProfileRead:
    """프로필을 **통째로** 바꾼다.

    부분 수정이 아닌 이유: 부분 수정은 "비운 것"과 "안 보낸 것"을 가릴 수 없고, 그러면 사용자가
    지운 값이 남는다. 보내지 않은 묶음은 빈 값으로 저장된다.
    """
    profile = await service.save(
        caller.account_id,
        eligibility_facts=to_eligibility_facts(payload.eligibility_facts),
        preferences=to_preferences(payload.preferences),
    )
    return to_profile_read(profile)


@router.delete("/me/profile", response_model=ProfileDeleteResponse, responses=PROFILE_RESPONSES)
async def delete_my_profile(
    caller: AuthenticatedCaller = Depends(require_caller),
    service: ProfileService = Depends(get_profile_service),
) -> ProfileDeleteResponse:
    """프로필만 지운다 — 계정과 세션은 남는다(탈퇴는 아직 범위 밖이다)."""
    return to_profile_delete_response(await service.delete(caller.account_id))


@router.get("/me/workspace", response_model=WorkspaceRead, responses=PROFILE_RESPONSES)
async def get_my_workspace(
    caller: AuthenticatedCaller = Depends(require_caller),
    service: WorkspaceService = Depends(get_workspace_service),
) -> WorkspaceRead:
    """로그인한 계정의 저장 목록·지원 계획·채팅을 읽는다."""
    return to_workspace_read(await service.get(caller.account_id))


@router.put("/me/workspace", response_model=WorkspaceRead, responses=WORKSPACE_WRITE_RESPONSES)
async def save_my_workspace(
    payload: WorkspaceUpdate,
    request: Request,
    caller: AuthenticatedCaller = Depends(require_caller),
    service: WorkspaceService = Depends(get_workspace_service),
) -> WorkspaceRead:
    """다른 탭의 변경을 덮어쓰지 않고 본인 작업공간을 저장한다."""
    saved = await service.save(
        caller.account_id, payload.revision, payload.data.model_dump(mode="json")
    )
    absorb_conversations(request, [one.id for one in payload.data.conversations])
    return to_workspace_read(saved)


@router.patch("/me", response_model=AccountRead, responses=PROFILE_WRITE_RESPONSES)
async def update_my_account(
    payload: AccountUpdate,
    caller: AuthenticatedCaller = Depends(require_caller),
    service: AccountService = Depends(get_account_service),
) -> AccountRead:
    """본인의 표시용 닉네임을 변경한다."""
    return to_account_read(await service.rename(caller.account_id, payload.nickname))


@router.delete("/me", status_code=204, responses=ACCOUNT_RESPONSES)
async def delete_my_account(
    response: Response,
    caller: AuthenticatedCaller = Depends(require_caller),
    service: WithdrawalService = Depends(get_withdrawal_service),
) -> None:
    """본인의 계정·프로필·스냅샷·작업공간과 모든 세션을 삭제한다."""
    await service.withdraw(caller.account_id)
    clear_tokens(response, cross_site=get_settings().oauth_cookie_cross_site)
    # 지운 계정의 번호로 앞으로의 방문이 이어지지 않게 한다.
    clear_visitor(response, cross_site=get_settings().oauth_cookie_cross_site)


@router.get("/me/fit-history", response_model=FitHistory, responses=WORKSPACE_WRITE_RESPONSES)
async def get_fit_history(
    caller: AuthenticatedCaller = Depends(require_caller),
    service: WorkspaceService = Depends(get_workspace_service),
) -> FitHistory:
    """본인의 최근 추천 행동과 저장 시각을 반환한다."""
    return to_fit_history(await service.history(caller.account_id))


@router.post("/me/fit-history", response_model=FitHistory, responses=WORKSPACE_WRITE_RESPONSES)
async def record_fit_action(
    payload: FitAction,
    caller: AuthenticatedCaller = Depends(require_caller),
    service: WorkspaceService = Depends(get_workspace_service),
) -> FitHistory:
    """본인의 공고 행동 한 건을 서버 시각으로 반영한다."""
    return to_fit_history(await service.history(caller.account_id, payload.model_dump()))


@router.post("/me/fit-counts", status_code=204, response_model=None, responses=PROFILE_RESPONSES)
async def count_fit(
    payload: FitCounts,
    caller: AuthenticatedCaller = Depends(require_caller),
    service: WorkspaceService = Depends(get_workspace_service),
) -> None:
    """인증 후 공고와 계정 식별자 없이 추천 화면의 일별 합계를 갱신한다."""
    await service.count(payload.model_dump())


@router.get("/fit-stats", response_model=FitStats, responses=FIT_STATS_RESPONSES)
async def get_fit_stats(
    operator: AuthenticatedCaller = Depends(require_statistics_operator),
    service: WorkspaceService = Depends(get_workspace_service),
) -> FitStats:
    """운영자 전용 한국 날짜 기준 최근 30일 추천 집계."""
    return to_fit_stats(await service.stats(), await service.coverage())
