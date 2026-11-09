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

# 기계의 실행 로그 보관 정책. 컨테이너 로그를 journald로 보내고 journald가 1개월까지만 둔다.
#
# 왜 Docker 기본 로그가 아닌가: 크기로만 회전해 "얼마나 오래"를 보장하지 못하고, 컨테이너를 교체하면
# 로그가 함께 사라진다. 2026-10-31 OOM의 전후 로그가 그렇게 없어져 원인을 커널 기록으로 되짚어야 했다.
# 크기 상한을 함께 두는 이유: 1개월 안에도 디스크를 다 쓸 수 있고, 그러면 다음 배포가 빌드 중에 실패한다.
# 쓰는 곳은 원격 명령 안이라 한 줄로 둔다.
LOG_RETENTION_REMOTE_COMMAND="sudo mkdir -p /etc/systemd/journald.conf.d && printf '[Journal]\\nStorage=persistent\\nMaxRetentionSec=1month\\nSystemMaxUse=500M\\n' | sudo tee /etc/systemd/journald.conf.d/taco-retention.conf >/dev/null && sudo systemctl restart systemd-journald"

wait_for_docker() {
  local vm_name="$1" zone="$2" attempts="${3:-30}" attempt

  for attempt in $(seq 1 "$attempts"); do
    if gcloud compute ssh --quiet "$vm_name" --zone="$zone" \
        --command='command -v docker >/dev/null' >/dev/null 2>&1; then
      echo "  준비됨 (시도 ${attempt}회)"
      return 0
    fi
    sleep 10
  done

  echo "  기다림이 끝났는데도 Docker가 없다 — startup-script가 실패했을 수 있다." >&2
  echo "  확인: gcloud compute ssh $vm_name --zone=$zone --command='sudo journalctl -u google-startup-scripts --no-pager | tail -20'" >&2
  return 1
}
