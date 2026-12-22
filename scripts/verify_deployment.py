"""
배포된 서버(GCP VM)의 상시 검증 스크립트 — GitHub Actions 스케줄(`.github/workflows/server-verify.yml`)에서
매일 실행된다. VM 내부 cron이 아니라 외부(GitHub Actions)에서 돌리는 이유: VM 자체가 죽으면 VM 내부
검증도 함께 멈추므로, 외부에서 감시해야 "서버가 죽었다"는 사실 자체를 알 수 있다(cron/README.md 참고).

검증 항목(하드 실패 — 하나라도 실패하면 non-zero exit):
  1. **공개 경로를 가진 컨테이너마다** health가 200을 응답하는지(오케스트레이터 스케줄러
     상태도 함께 본다). 컨테이너 목록의 단일 출처는 `src/shared/config/containers.py`다 —
     하나를 더하면 이 점검이 저절로 그것까지 두드린다. 숫자를 박아 두면 새 컨테이너가 아예
     뜨지 않아도 이 검증이 초록으로 끝난다.
  1-1. 프론트 검색 프록시를 거쳐 RAG 입력 검증 응답이 오는지
  2. common_activities에 최근 N시간 이내 last_seen_at을 가진 문서가 있는지(데이터가 계속 쌓이는지)
  2-1. **소스마다** 최근 수집 회차가 망가지지 않았는지 — 전체 합계는 소스 하나가 죽은 것을 가리지 못한다
  3. common_activities/raw_<source> 각각에 저장 레벨 중복(동일 upsert 키 두 건 이상)이 없는지
     — RawRepository/ActivityRepository의 upsert 로직 + DB 유니크 인덱스가 정말 작동하는지 실측 검증

  5. 이름이 붙은 주소의 인증서가 **아직 넉넉히 남아 있는지** — 만료는 조용히 다가오고, 지난
     순간 브라우저가 사이트를 통째로 거절한다. 자동 갱신이 걸려 있어도 그것이 멈춘 것을
     알아챌 수단이 이것뿐이다. 이름이 설정되지 않은 환경에서는 건너뛴다.

정보성 점검(실패시켜도 워크플로 자체를 실패로 만들지 않음 — 로그로만 남긴다):
  4. 서로 다른 source인데 제목이 흡사한 문서가 있는지(교차 출처 의미적 중복 후보) — also_available_on
     기반 자동 병합은 아직 미구현이므로(src/core/types/persistence/common_activity.py 참고) 여기서는 "몇 건이나
     있는지 보고"만 한다.

실행법:
    cd <저장소 루트>
    python scripts/verify_deployment.py
필요 환경변수: API_BASE_URL(검증 대상 서버 — 기본값은 지금 배포된 주소), MONGODB_URI(항목 2/3/4).
둘 다 `Settings`(src/shared/config/settings.py)가 읽는 키이고 기본값이 있으므로, 다른 서버나
다른 DB를 보려면 그 두 키만 환경변수로 덮어쓴다(.env.example 참고).
"""

import socket
import ssl
import sys
from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

# `python scripts/verify_deployment.py`로 직접 실행하면 sys.path[0]이 이 파일이 있는 scripts/
# 디렉터리가 되어 `from src...` import가 실패한다(cwd와 무관하게 항상 재현됨 — GitHub Actions
# 워크플로가 실제로 이렇게 호출한다). scripts/run_collectors.py 등 다른 스크립트와 동일한 관례로
# 저장소 루트를 sys.path 맨 앞에 추가한다 — 이게 없으면 check_storage_duplicates()의
# SOURCE_REGISTRY 대조가 조용히 실패한다.
CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

# 설정은 Settings 단일 진입점으로만 읽는다(AGENTS.md 하드 규칙, scripts/check_env_access.py가
# 강제). sys.path에 저장소 루트를 넣은 뒤라야 import할 수 있어 여기서 읽는다.
from scripts.orchestration.notifications import (  # noqa: E402
    LinkBases,
    WebhookTarget,
    notify,
    readiness,
)
from src.collectors.registry import SOURCE_REGISTRY  # noqa: E402
from src.shared.config import get_settings  # noqa: E402
from src.shared.config.containers import CONTAINERS  # noqa: E402

_settings = get_settings()
API_BASE_URL = _settings.api_base_url
MONGODB_URI = _settings.mongodb_uri

# 크롤링은 KST 12:00/18:00(UTC 03:00/09:00)에 실행된다(cron/README.md). 외부 검증은 두 번째
# 실행 이후인 KST 19:00에 돌며, 스케줄 지연/재시도 여유를 감안해 "최근 30시간 이내 갱신"을 본다.
FRESHNESS_WINDOW_HOURS = 30

#: 인증서가 이 일수보다 적게 남았으면 실패로 다룬다.
#:
#: **왜 20일인가**: 자동 갱신은 만료 30일 전부터 시도한다. 그보다 짧게 잡으면 갱신이 멈춘 것을
#: 알아챌 여유가 없고, 그보다 길게 잡으면 **갱신이 정상인 동안에도 매일 실패가 온다** — 그러면
#: 사람이 알림을 무시하게 되어 감시가 없는 것과 같아진다. 20일은 그 사이다.
CERTIFICATE_MIN_DAYS = 20


#: 소스마다 다른 기준을 둘 자리. 적지 않은 소스는 위 기본 창을 쓴다.
#:
#: **왜 비워 두는가**: 지금은 열세 소스가 모두 같은 주기로 돈다. 드물게 올라오는 소스가
#: 있다면 여기에 그 소스만 더 긴 창을 적는다 — 전부 같은 기준으로 묶으면 그 소스 때문에
#: 매일 실패가 오고, 그러면 사람이 알림을 무시하게 되어 **감시가 없는 것과 같아진다.**
SOURCE_FRESHNESS_HOURS: dict[str, int] = {}


class VerificationFailure(Exception):
    pass


def check_rag_proxy() -> None:
    """빈 요청으로 프론트·TLS·서버 인증을 검증한다. 검색과 모델 호출은 시작하지 않는다."""
    try:
        response = httpx.post(
            "https://integrated-information-portal.vercel.app/api/ai/search",
            json={},
            timeout=15,
            follow_redirects=False,
        )
    except httpx.HTTPError as exc:
        raise VerificationFailure(f"RAG 프론트 연결 실패: {type(exc).__name__}") from None
    if response.status_code == 422:
        try:
            body = response.json()
        except ValueError:
            body = None
        if (
            isinstance(body, dict)
            and body.get("instance") == "/ai/search"
            and body.get("code") == "REQUEST_VALIDATION_FAILED"
            and "body.message" in str(body.get("detail"))
        ):
            print("[OK] RAG 프론트 연결")
            return
    raise VerificationFailure(f"RAG 프록시 입력 검증 응답 불일치: HTTP {response.status_code}")


def check_health() -> None:
    """공개 경로를 가진 컨테이너마다 health를 두드린다(머리말 1번).

    하나가 실패해도 나머지를 계속 두드린 뒤에 한꺼번에 올린다 — 작업대가 죽은 것과 운영 API가
    죽은 것은 손 쓸 곳이 다르고, 먼저 터진 것만 보고하면 다른 하나의 상태를 모른 채 고치게 된다.
    """
    broken: list[str] = []
    for container in CONTAINERS:
        if container.public_path is None:
            continue
        if container.loopback_only:
            # **바깥에서 두드릴 수 없는 것을 두드리지 않는다.** 이 컨테이너는 기계의 루프백에만
            # 묶여 있어(`loopback_only`), 이 검증이 보는 주소에는 그 경로가 없다 — 운영 API의
            # 포트로 물으면 404, nginx로 물으면 TLS가 없어 301이다. 그래서 이 점검은 컨테이너가
            # 멀쩡해도 **반드시 실패**했다. 거짓 실패는 놓친 실패만큼 해롭다: 이 검증 결과로
            # 배포를 되돌리는 자리가 있어서(자동 수정 고리), 멀쩡한 배포가 되돌려진다.
            #
            # 기동 직후의 상태는 배포 스크립트가 **그 기계에서** 루프백으로 확인한다. 이 검증이
            # 메우지 못하는 것은 "뜬 뒤에 죽은 경우"이고, 그것은 기계 안에서 묻지 않으면 알 수
            # 없다 — 이 검증에는 그 수단(ssh)이 없다.
            print(f"[건너뜀] {container.name} — 기계의 루프백에만 열려 있어 바깥에서 닿지 않는다")
            continue
        path = f"{container.public_path.rstrip('/')}/health"
        try:
            resp = httpx.get(f"{API_BASE_URL}{path}", timeout=10)
        except httpx.HTTPError as exc:
            broken.append(f"{container.name} {path} 요청 실패: {exc!r}")
            continue
        if resp.status_code != 200:
            broken.append(
                f"{container.name} {path}가 200이 아님: {resp.status_code} {resp.text[:120]}"
            )
            continue
        print(f"[OK] {path} -> 200 ({container.name})")
    if broken:
        raise VerificationFailure(" / ".join(broken))


def certificate_expiry(not_after: str) -> datetime:
    """인증서가 말하는 만료 시각.

    `notAfter`는 항상 UTC로 온다. 시간대를 붙이지 않으면 남은 기간 계산이 **이 기계의 지역
    시간과 섞여**, 시차만큼 틀린 값으로 판정하게 된다.
    """
    return datetime.strptime(not_after, "%b %d %H:%M:%S %Y %Z").replace(tzinfo=UTC)


def refuse_expiring_certificate(hostname: str, expires_at: datetime, now: datetime) -> None:
    """남은 기간이 기준보다 짧으면 실패로 다룬다.

    `now`를 받는 이유: 시간에 따라 답이 달라지는 판정을 시험할 수 있어야 한다. 안에서 현재
    시각을 읽으면 그 판정은 **실제로 만료가 가까워질 때까지 한 번도 확인되지 않는다.**
    """
    remaining = expires_at - now
    if remaining < timedelta(days=CERTIFICATE_MIN_DAYS):
        raise VerificationFailure(
            f"{hostname}의 인증서가 {remaining.days}일 남았다(기준 {CERTIFICATE_MIN_DAYS}일) — "
            f"자동 갱신이 멈췄을 수 있다. 확인: systemctl status api-cert-renew.timer"
        )
    print(f"[OK] {hostname} 인증서 {remaining.days}일 남음 (만료 {expires_at:%Y-%m-%d})")


def certificate_host(base_url: str) -> str | None:
    """그 주소에서 인증서를 볼 호스트. 평문이면 볼 것이 없으므로 `None`이다."""
    if not base_url.startswith("https://"):
        return None
    return base_url.removeprefix("https://").split("/", 1)[0]


def check_certificate() -> None:
    """이름이 붙은 주소의 인증서가 넉넉히 남아 있는지 본다.

    주소가 `https`가 아니면 건너뛴다 — 평문으로 서비스되는 환경에서는 볼 인증서가 없고, 거기서
    실패시키면 그 환경의 검증이 통째로 빨간불이 된다.
    """
    host = certificate_host(API_BASE_URL)
    if host is None:
        print(f"[건너뜀] 인증서 — 주소가 평문이다({API_BASE_URL})")
        return

    hostname, _, port = host.partition(":")
    context = ssl.create_default_context()
    with socket.create_connection((hostname, int(port or 443)), timeout=10) as raw:
        with context.wrap_socket(raw, server_hostname=hostname) as tls:
            certificate = tls.getpeercert() or {}

    not_after = certificate.get("notAfter")
    if not isinstance(not_after, str):
        raise VerificationFailure(f"{hostname}의 인증서에서 만료 시각을 읽지 못했다")
    refuse_expiring_certificate(hostname, certificate_expiry(not_after), datetime.now(UTC))


def check_data_freshness(db) -> None:
    cutoff = datetime.now(UTC) - timedelta(hours=FRESHNESS_WINDOW_HOURS)
    recent_count = db["common_activities"].count_documents({"last_seen_at": {"$gte": cutoff}})
    total_count = db["common_activities"].count_documents({})
    if recent_count == 0:
        raise VerificationFailure(
            f"common_activities에 최근 {FRESHNESS_WINDOW_HOURS}시간 이내 갱신된 문서가 0건 — "
            f"크롤링 cron이 멈췄거나 실패하고 있을 가능성(전체 문서 수: {total_count})"
        )
    print(
        f"[OK] common_activities 최근 {FRESHNESS_WINDOW_HOURS}시간 내 갱신 {recent_count}건 (전체 {total_count}건)"
    )


def source_freshness_window(source: str) -> timedelta:
    """그 소스가 갱신돼 있어야 하는 창."""
    return timedelta(hours=SOURCE_FRESHNESS_HOURS.get(source, FRESHNESS_WINDOW_HOURS))


_FINISHED_STATUSES = ("completed", "partial", "failed")


def _round_finished_at(record: dict) -> datetime | None:
    moment = record.get("finished_at") or record.get("updated_at")
    return _as_utc(moment) if isinstance(moment, datetime) else None


def _latest_round(records: Iterable[dict], source: str, since: datetime) -> dict | None:
    """그 소스의 창 안 가장 최근 회차. `source="all"` 기록은 모든 소스에 걸린다.

    전체 실행을 한 건으로 남긴 기록이 소스마다 걸리는 규칙의 근거는
    `scripts/record_pipeline_run.py` 머리말이 소유한다.
    """
    best: tuple[datetime, dict] | None = None
    for record in records:
        if record.get("source") not in (source, "all"):
            continue
        if record.get("status") not in _FINISHED_STATUSES:
            continue
        finished = _round_finished_at(record)
        if finished is None or finished < since:
            continue
        if best is None or finished > best[0]:
            best = (finished, record)
    return best[1] if best else None


def _round_breakage(record: dict) -> str | None:
    """회차 하나가 망가졌다고 볼 사유. 건강하면(0건이어도) `None`."""
    if record.get("status") == "failed":
        return "최근 회차 실패"
    result = record.get("result")
    if not isinstance(result, dict):
        return None
    failed, stored = result.get("failed"), result.get("raw_count")
    if isinstance(failed, int) and isinstance(stored, int) and failed > 0 and stored == 0:
        return f"항목 {failed}건 실패, 저장 0건"
    return None


def _stored_nothing(record: dict) -> bool:
    result = record.get("result")
    return isinstance(result, dict) and result.get("raw_count") == 0


def classify_source_freshness(
    rounds: Iterable[dict],
    latest: dict[str, datetime],
    now: datetime,
    known: Iterable[str],
) -> tuple[list[str], list[str], list[str]]:
    """소스별 최근 회차 기록을 (망가진 것, 새 항목이 없던 것, 기록이 없는 것)으로 가른다.

    `rounds`는 `crawl_jobs` 기록(`source`, `status`, `finished_at`, `result`), `latest`는 원장의
    소스별 마지막 갱신 시각이다. 저장소를 모르는 순수 함수라 기록을 손으로 지어 시험한다.

    ## 왜 원장이 늘었는지가 아니라 회차가 무엇을 보고했는지 보는가

    "새 문서가 안 들어왔다"는 두 상태를 구별하지 못한다. 수집이 **성공했지만 사이트에 새것이
    없던** 소스는 건강하고, 수집이 **실패했거나 돌지 않은** 소스는 망가졌다. 잡코리아는 오늘자
    신입공채 달력에서 `시작` 항목만 수집하는데, 현재 날짜에는 `시작`이 하나도 없고 `마감`만
    있다. 요청은 성공하고 파서도 맞게 읽지만 원장은 늘지 않는다. 이것을 실패로 두면 거짓
    경보가 매일 울리고, 사람이 알림을 무시하게 되어 **진짜 고장도 같이 무시된다.**

    망가진 것은 셋뿐이다: 최근 회차가 실패했다 / 창 안에 회차가 없다(아무도 시도하지 않았다) /
    항목은 받았는데 실패가 있고 하나도 저장하지 못했다. 성공한 회차가 0건을 저장한 것은
    "새 항목이 없던 소스"로 따로 알리되 실패시키지 않는다.

    ## 왜 기록이 없는 것을 따로 두는가

    회차 기록도 원장 기록도 한 번도 없는 소스는 멈춘 것이 아니라 **아직 돈 적 없음**일 수 있다
    (새로 등록한 소스, 처음 배포). 그것을 실패로 두면 소스를 더하는 작업마다 실패가 따라오고,
    사람이 알림을 무시하게 된다. 그래서 경고로만 알린다. 원장에는 있는데 창 안에 회차가 없으면
    시도 자체가 없었던 것이라 망가진 쪽이다.
    """
    records = list(rounds)
    broken: list[str] = []
    empty: list[str] = []
    never: list[str] = []
    for source in sorted(known):
        window = source_freshness_window(source)
        record = _latest_round(records, source, now - window)
        if record is None:
            if source in latest:
                hours = int(window.total_seconds() // 3600)
                broken.append(f"{source}(최근 {hours}시간 안에 수집 회차 기록 없음)")
            else:
                never.append(source)
            continue
        reason = _round_breakage(record)
        if reason is not None:
            broken.append(f"{source}({reason})")
        elif _stored_nothing(record):
            empty.append(source)
    return broken, empty, never


def fetch_recent_rounds(db, known: Iterable[str], now: datetime) -> list[dict]:
    """가장 긴 창 안의 끝난 회차 기록. 가려내는 일은 순수 함수가 한다."""
    names = list(known)
    longest = max(
        [source_freshness_window(source) for source in names] + [timedelta(0)],
        default=timedelta(0),
    )
    cursor = db["crawl_jobs"].find(
        {
            "source": {"$in": [*names, "all"]},
            "status": {"$in": list(_FINISHED_STATUSES)},
            "updated_at": {"$gte": now - longest},
        },
        {"source": 1, "status": 1, "finished_at": 1, "updated_at": 1, "result": 1},
    )
    return list(cursor)


def latest_seen_by_source(db) -> dict[str, datetime]:
    """소스별 마지막 갱신 시각 — **시간대를 붙여서** 돌려준다.

    저장소 드라이버는 기본 설정에서 시간대가 없는 시각을 돌려준다. 그것을 시간대가 있는 "지금"과
    비교하면 **비교 자체가 터진다**(`can't compare offset-naive and offset-aware datetimes`).
    위의 원장 전체 검사는 비교를 저장소에 맡겨서 이 문제를 피했는데, 소스별 검사는 파이썬에서
    비교하므로 여기서 맞춰야 한다.

    테스트가 이것을 잡지 못했다 — 항상 시간대가 붙은 값을 직접 넘겼기 때문이다. 즉 **밖에서 도는
    감시가 배포된 뒤에야 터질 상태**였고, 그 감시는 "아무것도 돌지 않는 것"을 알려 줄 유일한
    수단이다.
    """
    rows = db["common_activities"].aggregate(
        [{"$group": {"_id": "$source", "seen": {"$max": "$last_seen_at"}}}]
    )
    return {
        row["_id"]: _as_utc(row["seen"])
        for row in rows
        if isinstance(row.get("_id"), str) and isinstance(row.get("seen"), datetime)
    }


def _as_utc(moment: datetime) -> datetime:
    """시간대가 없는 시각에 UTC를 붙인다. 이미 있으면 그대로.

    저장소는 UTC로 저장한다 — 시간대 정보만 빠져 있으므로 붙이는 것이 값을 바꾸지 않는다.
    """
    if moment.tzinfo is None:
        return moment.replace(tzinfo=UTC)
    return moment


def check_source_freshness(db) -> None:
    """소스마다 수집이 돌았고 망가지지 않았는지 본다."""
    now = datetime.now(UTC)
    broken, empty, never = classify_source_freshness(
        fetch_recent_rounds(db, SOURCE_REGISTRY, now),
        latest_seen_by_source(db),
        now,
        SOURCE_REGISTRY,
    )
    if never:
        # 실패로 두지 않는 이유는 위 함수의 머리말에 있다.
        print(f"[경고] 원장에 한 번도 들어온 적 없는 소스: {', '.join(never)}")
    if empty:
        print(f"[정보] 새 항목이 없던 소스: {', '.join(empty)}")
    if broken:
        raise VerificationFailure(
            f"수집이 망가진 소스 {len(broken)}개: {', '.join(broken)} — "
            f"그 소스의 수집이 실패하고 있거나 대상 사이트 구조가 바뀐 것일 수 있다"
        )
    print(f"[OK] 소스별 수집 회차 확인 {len(SOURCE_REGISTRY) - len(never)}개 모두 정상")


#: 소스의 최근 문서 중 요약이 빈 문서가 이 비율을 넘으면 실패로 다룬다.
SUMMARY_GAP_MAX_RATIO = 0.2

#: 이 건수보다 적게 수집한 소스는 비율을 판정하지 않는다. 한두 건으로 판정하면 흔들린다.
SUMMARY_GAP_MIN_DOCUMENTS = 10


def summary_gaps(counts: dict[str, tuple[int, int]]) -> list[str]:
    """요약이 비어 있는 비율이 높은 소스. `counts`는 소스별 (전체, 요약 빈 문서).

    수집이 돌아도 요약이 전부 비면 사용자에게는 제목만 보인다. 갱신 시각만 보는 점검은 이 상태를
    정상으로 넘긴다 — 복지로가 실제로 그 상태로 한 달 넘게 지나갔다.
    """
    return sorted(
        f"{source}({empty}/{total})"
        for source, (total, empty) in counts.items()
        if total >= SUMMARY_GAP_MIN_DOCUMENTS and empty / total > SUMMARY_GAP_MAX_RATIO
    )


def check_source_summaries(db) -> None:
    """최근 갱신된 문서의 요약이 소스마다 채워져 있는지 본다."""
    since = datetime.now(UTC) - timedelta(hours=FRESHNESS_WINDOW_HOURS)
    rows = db["common_activities"].aggregate(
        [
            {"$match": {"last_seen_at": {"$gte": since}}},
            {
                "$group": {
                    "_id": "$source",
                    "total": {"$sum": 1},
                    "empty": {
                        "$sum": {
                            "$cond": [
                                {"$gt": [{"$strLenCP": {"$ifNull": ["$summary", ""]}}, 0]},
                                0,
                                1,
                            ]
                        }
                    },
                }
            },
        ]
    )
    gaps = summary_gaps({row["_id"]: (row["total"], row["empty"]) for row in rows})
    if gaps:
        raise VerificationFailure(f"요약이 비어 있는 문서가 많은 소스: {', '.join(gaps)}")
    print("[OK] 소스별 최근 문서의 요약 확인")


#: 순환 수집 소스에서 이 일수보다 오래 갱신되지 않은 문서가 이 비율을 넘으면 순환이 멈춘 것이다.
ROTATION_MAX_AGE_DAYS: dict[str, int] = {"bokjiro": 14}
ROTATION_STALE_MAX_RATIO = 0.1


def rotation_stalled(total: int, stale: int) -> bool:
    """순환이 멈췄는가. 원천에서 사라진 항목은 갱신되지 않으므로 전부가 아니라 비율을 본다."""
    return total > 0 and stale / total > ROTATION_STALE_MAX_RATIO


def check_rotation(db) -> None:
    """한도 때문에 나눠 받는 소스의 항목이 차례로 갱신되는지 본다.

    소스 전체 갱신 시각만 보면 앞쪽 항목만 계속 갱신되고 나머지가 굳어도 정상으로 보인다.
    """
    now = datetime.now(UTC)
    for source, days in ROTATION_MAX_AGE_DAYS.items():
        collection = db[f"raw_{source}"]
        total = collection.count_documents({})
        stale = collection.count_documents({"last_seen_at": {"$lt": now - timedelta(days=days)}})
        if rotation_stalled(total, stale):
            raise VerificationFailure(
                f"{source}: {days}일 넘게 갱신되지 않은 문서가 {stale}/{total}건이다 — 순환이 멈췄다"
            )
    print("[OK] 순환 수집 소스의 갱신 주기 확인")


#: 소스별로 상세에서 와야 하는 필드와 최근 문서 중 채워져야 할 최소 비율.
#:
#: 원문 구조가 바뀌면 수집은 성공하는데 필드 하나만 조용히 비는 일이 생긴다. 링커리어 지역이 실제로
#: 그렇게 비었고, 상태·요약·갱신 시각 어느 점검에도 걸리지 않았다. 채움률이 원래 낮은 필드는 낮게 둔다.
DETAIL_FIELD_FLOORS: dict[str, dict[str, float]] = {
    "bokjiro": {"service_content": 0.8, "target_detail": 0.8},
    "linkareer": {"targets": 0.5, "benefits": 0.5},
    "linkareer_activity": {"categories": 0.5, "regions": 0.1},
    "campuspick": {"detail_text": 0.5},
    "campuspick_activity": {"detail_text": 0.5},
    "allforyoung": {"description": 0.5},
    "allcon": {"host": 0.5},
}


def detail_field_gaps(
    floors: dict[str, float], total: int, filled: dict[str, int], source: str
) -> list[str]:
    """최소 비율에 못 미치는 필드. 건수가 적으면 판정하지 않는다."""
    if total < SUMMARY_GAP_MIN_DOCUMENTS:
        return []
    return [
        f"{source}.{field}({filled.get(field, 0)}/{total})"
        for field, floor in floors.items()
        if filled.get(field, 0) / total < floor
    ]


def check_detail_fields(db) -> None:
    """최근 저장한 원본에 상세 필드가 실제로 들어 있는지 본다."""
    since = datetime.now(UTC) - timedelta(hours=FRESHNESS_WINDOW_HOURS)
    gaps: list[str] = []
    for source, floors in DETAIL_FIELD_FLOORS.items():
        collection = db[f"raw_{source}"]
        recent = {"last_seen_at": {"$gte": since}}
        total = collection.count_documents(recent)
        filled = {
            field: collection.count_documents(
                {**recent, field: {"$nin": [None, "", []], "$exists": True}}
            )
            for field in floors
        }
        gaps += detail_field_gaps(floors, total, filled, source)
    if gaps:
        raise VerificationFailure(
            f"상세 필드가 비어 있다: {', '.join(gaps)} — 원문 구조가 바뀌었을 수 있다"
        )
    print("[OK] 소스별 상세 필드 채움률 확인")


def scheduler_problem(health: dict) -> str | None:
    """오케스트레이터 상태 응답에서 문제를 찾는다. 없으면 `None`.

    triggerer는 보지 않는다. 유예 작업이 없어 일부러 띄우지 않으므로 늘 unhealthy다.
    """
    status = (health.get("scheduler") or {}).get("status")
    if status != "healthy":
        return f"스케줄러 상태가 {status!r}다 — 예정 회차가 돌지 않는다"
    return None


def check_orchestrator() -> None:
    """스케줄러가 살아 있는지 본다. 수집 시각 점검은 최대 30시간 늦게 알린다."""
    url = _settings.airflow_health_url
    if not url:
        print("[경고] AIRFLOW_HEALTH_URL이 없어 오케스트레이터 점검을 건너뛴다")
        return
    response = httpx.get(url, timeout=15)
    response.raise_for_status()
    problem = scheduler_problem(response.json())
    if problem:
        raise VerificationFailure(problem)
    print("[OK] 오케스트레이터 스케줄러 정상")


#: 감사 기록이 이 시간 안에 하나라도 있어야 한다. 요청 경계까지 남기므로 서버가 살아서
#: 응답하는 동안에는 반드시 쌓인다 — 비어 있으면 **기록하는 길이 끊긴 것**이다.
AUDIT_SILENCE_HOURS = 26


def check_audit_trail(db) -> None:
    """감사 기록이 **지금도 쌓이는지** 밖에서 본다.

    ## 왜 이 점검이 필요한가

    이 저장소는 "알리는 길이 조용히 끊긴" 상태를 실제로 겪었다. 알림이 한 번도 도착하지 않는
    동안 채널이 비어 있어서 사람은 "알릴 일이 없었다"로 읽었다. 기록도 같은 부류의 고장을
    가질 수 있다 — 기록을 남기는 쪽이 모든 실패를 삼키도록 **일부러** 지어져 있기 때문이다
    (기록 때문에 멀쩡한 기능이 죽는 쪽이 더 나쁘다).

    삼키는 설계의 대가가 이것이다: 기록이 비는 것을 **밖에서** 확인해 줄 자리가 필요하다.
    기계 안에서 보면 그 기계가 죽었을 때 점검도 함께 멈춘다.

    빈 것을 실패로 보는 이유: 요청 경계까지 남기므로, 서버가 살아서 응답하는 동안에는 기록이
    쌓인다. 하루가 넘도록 하나도 없다면 회차가 없었던 것이 아니라 길이 끊긴 것이다.

    ## 한 번도 쓰이지 않은 것과 멈춘 것을 가른다

    이 점검은 **배포되지 않은 코드보다 먼저 돌 수 있다.** 이 저장소의 상시 검증은 저장소의
    최신 코드로 도는데 서버에는 아직 옛 버전이 서 있는 구간이 있고, 그때 이 컬렉션은 아예
    없다. 그 상태를 실패로 보면 **내 배포 순서 때문에 없는 고장을 알리게 된다** — 실제로 그렇게
    한 번 빨간불이 켜지고 이슈가 열렸다.

    그래서 컬렉션이 없으면 경고로만 남긴다. 한 번이라도 쓰인 뒤에 조용해지는 것은 다른
    사실이고, 그쪽은 실패로 본다.
    """
    if "audit_events" not in db.list_collection_names():
        print("[경고] 감사 기록 컬렉션이 아직 없다 — 그 기능이 배포되기 전이면 정상이다")
        return
    since = datetime.now(UTC) - timedelta(hours=AUDIT_SILENCE_HOURS)
    recent = db["audit_events"].count_documents({"at": {"$gte": since}}, limit=1)
    if not recent:
        raise VerificationFailure(
            f"감사 기록이 최근 {AUDIT_SILENCE_HOURS}시간 동안 하나도 없다 — "
            f"기록을 남기는 길이 끊겼을 수 있다(관측·감사 정책 참고)"
        )
    print("[OK] 감사 기록이 쌓이고 있다")


# 버전 이력 컬렉션 이름의 접미사 — `RawRepository.__init__()`이 `raw_{source}_versions`로 만든다.
_VERSION_SUFFIX = "_versions"


def partition_raw_collections(names: list[str]) -> tuple[list[str], list[str]]:
    """컬렉션 이름 목록을 (최신본 `raw_<source>`, 버전 이력 `raw_<source>_versions`)로 가른다.

    두 종류는 **불변식이 서로 다르다** — 최신본은 `source_native_id`가 유일해야 하지만, 이력은
    같은 `source_native_id`로 여러 건이 쌓이는 것이 정상이다. 이름 앞자리(`raw_`)만 보고 한꺼번에
    훑으면 이력 컬렉션까지 유일성 검사에 걸려, 정상 동작이 매일 실패로 보고된다(실제로 그랬다).

    순수 함수로 떼어 둔 이유는 이 분류가 실제 DB 없이 검증돼야 하기 때문이다 —
    `tests/unit/test_verify_deployment.py`가 고정한다.
    """
    raw: list[str] = []
    versions: list[str] = []
    for name in sorted(names):
        if not name.startswith("raw_"):
            continue
        (versions if name.endswith(_VERSION_SUFFIX) else raw).append(name)
    return raw, versions


def check_storage_duplicates(db) -> None:
    pipeline = [
        {
            "$group": {
                "_id": {"source": "$source", "source_native_id": "$source_native_id"},
                "count": {"$sum": 1},
            }
        },
        {"$match": {"count": {"$gt": 1}}},
    ]
    dupes = list(db["common_activities"].aggregate(pipeline))
    if dupes:
        sample = dupes[:5]
        raise VerificationFailure(
            f"common_activities에 (source, source_native_id) 중복 {len(dupes)}건 발견 — "
            f"upsert 로직 또는 유니크 인덱스가 깨졌을 가능성. 예시: {sample}"
        )
    print("[OK] common_activities에 저장 레벨(source, source_native_id) 중복 없음")

    raw_collections, version_collections = partition_raw_collections(db.list_collection_names())

    # 정보성 — SOURCE_REGISTRY에 등록된 소스인데 raw_<source> 컬렉션이 아예 없으면(오타/마이그레이션
    # 누락 가능성) 로그로만 알려준다. 이름 패턴만으로 스캔하면 이런 누락은 조용히 지나칠 수 있다.
    try:
        from src.collectors.registry import SOURCE_REGISTRY

        expected = {f"raw_{source}" for source in SOURCE_REGISTRY}
        missing = sorted(expected - set(raw_collections))
        if missing:
            print(f"[INFO] SOURCE_REGISTRY에는 있지만 raw_* 컬렉션이 아직 없는 소스: {missing}")
    except Exception as e:
        print(f"[WARN] SOURCE_REGISTRY 대조 중 오류(무시): {e}")

    for coll_name in raw_collections:
        pipeline = [
            {"$group": {"_id": "$source_native_id", "count": {"$sum": 1}}},
            {"$match": {"count": {"$gt": 1}}},
        ]
        dupes = list(db[coll_name].aggregate(pipeline))
        if dupes:
            raise VerificationFailure(
                f"{coll_name}에 source_native_id 중복 {len(dupes)}건 발견: {dupes[:5]}"
            )
    print(f"[OK] raw_<source> 컬렉션({len(raw_collections)}개) 모두 source_native_id 중복 없음")

    # 버전 이력 컬렉션은 **같은 native_id로 여러 건이 쌓이는 것이 정상**이다(그것이 이력의
    # 존재 이유다 — `RawRepository._ensure_indexes()`가 이 컬렉션에만 유니크가 아닌 인덱스를
    # 만드는 것과 같은 사실). 그래서 여기서 검사하는 불변식은 "native_id가 유일한가"가 아니라
    # **"같은 native_id 안에서 version이 겹치지 않는가"**다 — 겹치면 롤백이 어느 버전을 복원할지
    # 결정할 수 없게 된다.
    for coll_name in version_collections:
        pipeline = [
            {
                "$group": {
                    "_id": {"native_id": "$source_native_id", "version": "$version"},
                    "count": {"$sum": 1},
                }
            },
            {"$match": {"count": {"$gt": 1}}},
        ]
        dupes = list(db[coll_name].aggregate(pipeline))
        if dupes:
            raise VerificationFailure(
                f"{coll_name}에 (source_native_id, version) 중복 {len(dupes)}건 발견 — "
                f"같은 항목의 같은 버전이 두 번 보존됐다는 뜻이라 롤백이 어느 쪽을 복원할지 "
                f"결정할 수 없다: {dupes[:5]}"
            )
    print(
        f"[OK] raw_<source>_versions 컬렉션({len(version_collections)}개) 모두 "
        "(source_native_id, version) 중복 없음"
    )


def report_cross_source_semantic_duplicates(db) -> None:
    """정보성 점검 — 실패시키지 않는다. also_available_on 자동 병합 미구현 상태를 실측으로 보여준다."""
    docs = list(db["common_activities"].find({}, {"title": 1, "source": 1}))
    by_title: dict[str, set[str]] = defaultdict(set)
    for doc in docs:
        normalized = (doc.get("title") or "").strip().lower()
        if normalized:
            by_title[normalized].add(doc.get("source", ""))

    candidates = {title: sources for title, sources in by_title.items() if len(sources) > 1}
    if candidates:
        print(
            f"[INFO] 제목이 동일한데 source가 다른 문서 그룹 {len(candidates)}개 발견 — "
            "교차 출처 의미적 중복 후보(자동 병합 미구현, 알려진 한계). 예시 최대 5개:"
        )
        for title, sources in list(candidates.items())[:5]:
            print(f'       - "{title}" : {sorted(sources)}')
    else:
        print("[INFO] 현재 데이터에서 제목이 동일한 교차 출처 후보는 발견되지 않음")


def main() -> None:
    failures: list[str] = []

    # DB를 보지 않는 점검. 같은 모양으로 돌려 하나가 실패해도 다른 하나가 돌게 한다 —
    # 인증서가 만료돼 health가 실패하면 그 원인(인증서)이 함께 보여야 한다.
    for reachable_check in (check_health, check_certificate, check_orchestrator, check_rag_proxy):
        try:
            reachable_check()
        except VerificationFailure as e:
            failures.append(str(e))
            print(f"[FAIL] {e}")
        except Exception as e:  # noqa: BLE001 — 점검 하나의 사고가 나머지를 멈추게 하지 않는다
            failures.append(f"{reachable_check.__name__} 실행 중 예상치 못한 오류: {e}")
            print(f"[FAIL] {reachable_check.__name__}: {e}")

    # MONGODB_URI는 Settings가 기본값(로컬 Mongo)을 갖고 있어 "설정되지 않음" 상태가 없다.
    # 연결에 실패하면 그것 자체가 하드 실패다 — 배포 검증에서 DB를 못 보는 상태를 조용히 건너뛰면
    # "통과했다"는 결과가 아무것도 보장하지 않게 된다.
    try:
        from pymongo import MongoClient

        # MONGODB_URI 경로에 DB 이름이 없는 경우(팀 표준 형식, .env.example 참고)
        # get_default_database()가 ConfigurationError를 던진다 — Settings의 기본 DB 이름으로 대체한다.
        # serverSelectionTimeoutMS를 짧게 줘서 Mongo가 죽어있을 때 기본 30초 대기 없이 바로 실패한다.
        client: MongoClient = MongoClient(MONGODB_URI, serverSelectionTimeoutMS=8000)
        try:
            db = client.get_default_database()
        except Exception:
            db = client[_settings.mongodb_db_name]
        client.admin.command("ping")  # 연결 자체를 여기서 확정적으로 검증
    except Exception as e:
        failures.append(f"MongoDB 연결 실패: {e}")
        print(f"[FAIL] MongoDB 연결 실패: {e}")
        db = None

    if db is not None:
        # VerificationFailure(우리가 던지는 하드 실패)뿐 아니라 pymongo가 던질 수 있는 다른
        # 예외(타임아웃, 인증 실패 등)도 잡아 "[FAIL] ..."로 명시적으로 보고한다 — 처리되지 않은
        # traceback으로 죽으면 report_cross_source_semantic_duplicates의 방어적 설계와
        # 일관성이 깨진다.
        for check in (
            check_data_freshness,
            check_source_freshness,
            check_source_summaries,
            check_rotation,
            check_detail_fields,
            check_storage_duplicates,
            check_audit_trail,
        ):
            try:
                check(db)
            except VerificationFailure as e:
                failures.append(str(e))
                print(f"[FAIL] {e}")
            except Exception as e:
                failures.append(f"{check.__name__} 실행 중 예상치 못한 오류: {e}")
                print(f"[FAIL] {check.__name__} 실행 중 예상치 못한 오류: {e}")

        try:
            report_cross_source_semantic_duplicates(db)
        except Exception as e:  # 정보성 점검은 절대 하드 실패로 번지면 안 됨
            print(f"[WARN] 정보성 점검 중 오류(무시): {e}")

    if failures:
        print(f"\n{len(failures)}개 항목 실패:")
        for f in failures:
            print(f" - {f}")
        # DAG의 판정과 **같은 경로로** 보낸다. 두 벌을 만들면 한쪽만 고쳐진다.
        #
        # 종료 코드로 알리는 수단(예정 실행이 여는 이슈)은 그대로 둔다 — 웹훅이 죽어도 그쪽은
        # 남아야 한다. 둘 중 하나가 꺼져도 알림이 아예 사라지지 않는 구성이다.
        target = WebhookTarget(url=_settings.failure_webhook_url, bases=LinkBases.of(_settings))
        print(readiness(target))
        print(f"알림 전송: {notify(target, '배포 서버 검증 실패', failures).value}")
        sys.exit(1)

    print("\n모든 필수 검증 통과")


if __name__ == "__main__":
    main()
