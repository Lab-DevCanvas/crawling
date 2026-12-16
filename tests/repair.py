"""자동 수정 고리 시험이 함께 쓰는 실행 설정."""

from __future__ import annotations

from pathlib import Path

from scripts.orchestration.auto_repair import Launch


def launch_at(folder: Path) -> Launch:
    """오케스트레이터 쪽 기록만 `folder`에 두는 설정. 기계 쪽 경로는 운영의 기본값과 같다."""
    return Launch(
        event_ledger=str(folder / "events.jsonl"),
        event_marker=str(folder / "events.read"),
        attempt_file=str(folder / "attempts.json"),
        republish_file=str(folder / "republished.json"),
        delivery_file=str(folder / "delivery.json"),
        big_model="big",
        small_model="small",
        model_timeout=60,
        task_timeout=3600,
        vm="collector",
        zone="us-central1-a",
        project="p",
        workspace="/opt/taco/repair-workspace",
        io_dir="/opt/taco/repair-io",
        env_file="/opt/taco/repair.env",
        loop_image="taco-repair-loop",
        run_as="1000:1000",
        memory_limit="900m",
    )
