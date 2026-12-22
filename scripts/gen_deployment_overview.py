"""배포 구조 문서를 선언에서 만든다.

실행:
    python scripts/gen_deployment_overview.py        # docs/deployment-overview.md를 다시 쓴다
    python scripts/gen_deployment_overview.py --check # 어긋났는지만 본다(CI가 쓰는 길)

로직: 이 파일. 읽는 것은 둘이다 — 기계의 책임·입구·흐름은 `deploy/topology.toml`이, 어떤
컨테이너가 어느 기계에서 도는지는 `src/shared/config/containers.py`가 갖는다.

## 왜 생성물인가

구조 설명이 손으로 쓴 문서에만 있으면 **코드가 바뀔 때 문서만 늙는다.** 컨테이너를 하나 더
띄우면 코드와 배포는 그것을 알지만 문서는 모르고, 그 문서를 읽은 사람이 없는 컨테이너를 찾는다.
생성하면 어긋남이 **드리프트 검사에서** 드러난다.

## 적지 않는 것

IP·호스트 이름·접속 명령은 문서에 넣지 않는다. 기계는 **역할**로 부른다 — 처음 보는 사람이
알아야 하는 것은 "무엇이 어디서 돌고 누가 누구를 부르는가"이고, 접속 상세는 운영 문서와 비밀값
저장소가 갖는다.
"""

from __future__ import annotations

import argparse
import sys
import tomllib
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402
from src.shared.config.containers import CONTAINERS, on_machine  # noqa: E402

force_utf8_output()

DECLARATION = CRAWLING_ROOT / "deploy" / "topology.toml"
#: 생성 대상. 선언이 같은 경로를 적고 있는지는 시험이 본다.
OUTPUT = CRAWLING_ROOT / "docs" / "deployment-overview.md"

_HEADER = """# 배포 구조 — 무엇이 어디서 돌고, 누가 누구를 부르는가

> 버전: {version} · 최종 갱신: {updated}
> 역할/범위: **자동 생성 문서다**(`python scripts/gen_deployment_overview.py`). 손으로 고치지
> 않는다 — 기계의 책임·입구·흐름은 [`deploy/topology.toml`](../deploy/topology.toml)이, 어떤
> 컨테이너가 어느 기계에서 도는지는 [`src/shared/config/containers.py`](../src/shared/config/containers.py)가
> 소유한다. 접속 정보·명령·주소는 여기 적지 않는다(운영 문서와 비밀값 저장소가 갖는다).

이 문서는 **처음 오는 사람이 먼저 읽는 지도**다. "이 기능을 고치려면 어디를 봐야 하는가"에
답하는 것이 목적이고, 어떻게 배포하는지는 [배포 가이드](./deployment-gcp.md)가, 왜 그렇게
지었는지는 각 설계 문서가 갖는다.
"""


def _declaration() -> dict[str, object]:
    if not DECLARATION.is_file():
        raise SystemExit(f"구조 선언이 없다: {DECLARATION}")
    return tomllib.loads(DECLARATION.read_text(encoding="utf-8"))


def _machine_section(machine_id: str, body: dict[str, object]) -> list[str]:
    """기계 하나 — 역할, 책임, 입구, 들고 있는 데이터, 그 위에서 도는 컨테이너."""
    running = on_machine(machine_id)
    lines = [
        f"\n## {body.get('role', machine_id)}",
        "",
        str(body.get("responsibility", "")).strip(),
        "",
        f"- **바깥에서 들어오는 길**: {body.get('inbound', '없다')}",
        f"- **들고 있는 데이터**: {body.get('owns_data', '없다')}",
        "",
    ]
    if not running:
        # 컨테이너 없는 기계를 **조용히 그리지 않는다.** 선언과 코드가 어긋난 상태이고, 그
        # 어긋남이 문서에 "비어 있는 기계"로 보여야 한다.
        lines.append("> 이 기계에서 도는 컨테이너가 코드 목록에 없다 — 선언과 코드가 어긋났다.")
        return lines
    lines += ["| 도는 것 | 바깥에서 닿는 경로 | 메모리 상한 |", "|---|---|---|"]
    for container in running:
        reachable = container.public_path or "없다(이 기계 안에서만)"
        if container.loopback_only and container.public_path:
            reachable = f"{container.public_path} (앞단을 거쳐야만)"
        limit = container.memory_env or "선언하지 않음"
        lines.append(f"| {_describe(container)} | {reachable} | {limit} |")
    return lines


def _describe(container: object) -> str:
    """컨테이너를 **무슨 일을 하는가**로 적는다 — 이름만 적으면 처음 보는 사람에게 뜻이 없다."""
    app = getattr(container, "app", None)
    if getattr(container, "name", None) == "taco-redis":
        return "Redis 공개 공고 캐시"
    if app == "src.api.main:app":
        return "공개 API(검색·조회)"
    if app == "src.api.workbench:app":
        return "평가 작업대(인증 없음 · 앞단 뒤)"
    if getattr(container, "port", None) == 8080:
        return "오케스트레이터 화면과 스케줄러"
    return "배치·워커(요청을 받지 않는다)"


def _flow_section(flows: list[dict[str, object]]) -> list[str]:
    lines = [
        "\n## 무엇이 무엇을 깨우는가",
        "",
        '컨테이너 목록은 "무엇이 있는가"를 말하지만 "왜 그 시각에 도는가"를 말하지 않는다.',
        "",
    ]
    for flow in flows:
        lines += [
            f"### {flow.get('name', '')}",
            "",
            f"- **깨우는 것**: {flow.get('trigger', '')}",
            f"- **지나는 길**: {flow.get('path', '')}",
            "",
            str(flow.get("note", "")).strip(),
            "",
        ]
    return lines


def render() -> str:
    raw = _declaration()
    # 선언을 **읽은 모양 그대로** 쓰지 않고 좁혀 둔다 — 빈 선언이나 모양이 다른 선언에서
    # 생성기가 터지면, 고치는 사람은 생성기를 들여다보며 시간을 쓴다.
    machines_raw = raw.get("machines")
    machines: dict[str, dict[str, object]] = machines_raw if isinstance(machines_raw, dict) else {}
    flows_raw = raw.get("flows")
    flows: list[dict[str, object]] = flows_raw if isinstance(flows_raw, list) else []
    version = "1.1"
    updated = _updated(raw)
    lines = [_HEADER.format(version=version, updated=updated).rstrip()]
    for machine_id, body in machines.items():
        lines += _machine_section(machine_id, body)
    lines += _flow_section(flows)
    lines += [
        "\n## 이 문서가 소유하지 않는 것",
        "",
        "| 알고 싶은 것 | 문서 |",
        "|---|---|",
        "| 배포·되돌리기·기계 운영 | [deployment-gcp.md](./deployment-gcp.md) |",
        "| 회차를 깨우는 일과 조합을 바꿔 돌리는 절차 | [airflow-operations.md](./airflow-operations.md) |",
        "| 검색이 무엇을 하는가 | [ai-search.md](./ai-search.md) |",
        "| 조합을 갈아끼우는 절차 | [rag-variants-guide.md](./rag-variants-guide.md) |",
        "| 폴더와 계층의 책임 | [directory-structure.md](./directory-structure.md) |",
        "",
    ]
    return "\n".join(lines)


def _updated(raw: dict[str, object]) -> str:
    """갱신일은 **선언이 갖는다.**

    파일의 수정 시각에서 뽑던 때는 새로 체크아웃한 기계에서 날짜가 달라져, 같은 내용인데
    드리프트로 보였다(CI에서 그렇게 걸렸다). 구조가 바뀐 날을 사람이 적는 쪽이 맞다 — 그 날짜가
    "이 문서를 믿어도 되는 시점"이다.
    """
    meta = raw.get("meta")
    updated = meta.get("updated") if isinstance(meta, dict) else None
    if not isinstance(updated, str) or not updated.strip():
        raise SystemExit(f"{DECLARATION.name}의 `[meta] updated`가 없다 — 갱신일을 적을 것")
    return updated.strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="배포 구조 문서를 선언에서 만든다")
    parser.add_argument("--check", action="store_true", help="다시 쓰지 않고 어긋났는지만 본다")
    args = parser.parse_args(argv)

    rendered = render()
    if args.check:
        current = OUTPUT.read_text(encoding="utf-8") if OUTPUT.is_file() else ""
        if current == rendered:
            print("[gen_deployment_overview] 문서가 선언과 같다")
            return 0
        print(
            "[gen_deployment_overview] 문서가 선언과 어긋났다 — "
            "`python scripts/gen_deployment_overview.py`로 다시 생성할 것",
            file=sys.stderr,
        )
        return 1
    OUTPUT.write_text(rendered, encoding="utf-8")
    print(f"[gen_deployment_overview] {OUTPUT.name}을 다시 썼다(컨테이너 {len(CONTAINERS)}개)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
