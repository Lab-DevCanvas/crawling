#!/usr/bin/env bash
# 기계가 **명령을 받을 수 있고 Docker가 들어 있는지** 확인될 때까지 기다린다.
#
# 배포 스크립트가 `source`해서 쓴다 — 직접 실행하지 않는다.
#
# 왜 고정 시간 대기를 쓰지 않는가: 전에는 `sleep 60`이었다. 그 숫자는 "보통 그 정도면 끝난다"는
# 짐작이고, 설치가 **실패했을 때도 똑같이 60초가 지난다.** 그래서 배포는 멈추지 않고 다음 단계로
# 갔고, 거기서 `docker: command not found`가 났다 — 원인(설치 실패)과 증상(다음 단계 실패)이
# 서로 다른 단계에 떨어져 있으면 읽는 사람이 설치를 의심하지 않는다.
#
# 여기서 기다리는 것은 두 가지다. 기계가 SSH를 받는 것과, Docker가 실제로 있는 것. 둘을 한
# 호출로 묻는다 — SSH만 확인하면 설치 중인 기계를 준비됐다고 부른다.

wait_for_docker() {
  local vm_name="$1" zone="$2" attempts="${3:-30}" attempt

  for attempt in $(seq 1 "$attempts"); do
    if gcloud compute ssh --quiet "$vm_name" --zone="$zone" \
        --command='command -v docker >/dev/null' >/dev/null 2>&1; then
      echo "  준비됨 (시도 $attempt회)"
      return 0
    fi
    sleep 10
  done

  echo "  기다림이 끝났는데도 Docker가 없다 — startup-script가 실패했을 수 있다." >&2
  echo "  확인: gcloud compute ssh $vm_name --zone=$zone --command='sudo journalctl -u google-startup-scripts --no-pager | tail -20'" >&2
  return 1
}
